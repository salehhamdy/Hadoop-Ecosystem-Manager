"""Automatic Docker container discovery and zero-config Profile auto-configuration."""
import json
import re
import subprocess

_PORT_RE = re.compile(r"(?:[\d\.\[\]:\*]+):(\d+)->(\d+)/(?:tcp|udp)")

# Service detection rules:
# (service_key, display_label, name_or_image_keywords, exclude_keywords, container_ports, default_port)
_SERVICE_RULES: tuple[tuple[str, str, tuple[str, ...], tuple[str, ...], tuple[int, ...], int | None], ...] = (
    ("spark", "Spark", ("spark-master", "spark_master", "spark"), ("worker", "history", "thrift"), (8080, 7077), 8080),
    ("kafka-ui", "Kafka UI", ("kafka-ui", "kafka_ui", "kafdrop", "akhq"), (), (8080, 8085), 8085),
    ("kafka", "Kafka", ("kafka", "redpanda"), ("kafka-ui", "kafka_ui", "kafdrop", "akhq", "connect", "exporter"), (9094, 9092), 9094),
    ("airflow", "Airflow", ("airflow-webserver", "airflow_webserver", "airflow-web", "airflow-standalone", "airflow-api", "airflow"), ("postgres", "redis", "init", "scheduler", "worker", "triggerer", "flower"), (8080,), 8088),
    ("jupyter", "Jupyter", ("jupyter", "notebook", "jupyterlab"), (), (8888,), 8888),
    ("yarn", "YARN", ("resourcemanager", "yarn-rm", "yarn"), ("nodemanager",), (8088,), 8088),
    ("hive", "Hive", ("hive-server", "hiveserver", "hive"), ("metastore-db", "postgres"), (10002, 10000), 10002),
    ("hbase", "HBase", ("hbase-master", "hbase"), ("regionserver",), (16010,), 16010),
    ("zookeeper", "ZooKeeper", ("zookeeper", "zk"), (), (2181,), 2181),
    ("trino", "Presto / Trino", ("trino", "presto"), ("worker",), (8080,), 8080),
    ("oozie", "Oozie", ("oozie",), (), (11000,), 11000),
    ("impala", "Impala", ("impala",), (), (25000,), 25000),
    ("flume", "Flume", ("flume",), (), (), None),
    ("ambari", "Ambari / CM", ("ambari", "cloudera-manager"), (), (8080,), 8080),
    ("elasticsearch", "Elasticsearch", ("elasticsearch", "elastic", "es01", "es-master"), ("kibana", "exporter", "beats"), (9200,), 9200),
    ("logstash", "Logstash", ("logstash",), ("exporter",), (9600, 5044), 9600),
)


def parse_port_bindings(ports_str: str) -> dict[int, int]:
    """Parse docker ps '{{.Ports}}' into {container_port: host_port}."""
    out: dict[int, int] = {}
    for m in _PORT_RE.finditer(ports_str or ""):
        host_p, cont_p = int(m.group(1)), int(m.group(2))
        out.setdefault(cont_p, host_p)
    return out


def parse_inspect_port_bindings(raw_json: str) -> dict[int, int]:
    """Parse docker inspect '.HostConfig.PortBindings' JSON into {container_port: host_port}."""
    out: dict[int, int] = {}
    if not raw_json or raw_json.strip() in ("null", "{}"):
        return out
    try:
        data = json.loads(raw_json)
    except ValueError:
        return out
    if not isinstance(data, dict):
        return out
    for key, entries in data.items():
        if not entries or not isinstance(entries, list):
            continue
        c_part = str(key).split("/", 1)[0]
        if not c_part.isdigit():
            continue
        for entry in entries:
            hp = (entry or {}).get("HostPort")
            if hp and str(hp).isdigit():
                out.setdefault(int(c_part), int(hp))
                break
    return out


def _container_ports(info: dict) -> dict[int, int]:
    pb = info.get("port_bindings")
    if isinstance(pb, dict) and pb:
        return {int(k): int(v) for k, v in pb.items()}
    return parse_port_bindings(info.get("ports", ""))


def _score_candidate(name: str, info: dict, keywords: tuple[str, ...], excludes: tuple[str, ...],
                     target_ports: tuple[int, ...]) -> int:
    nl = name.lower()
    il = (info.get("image") or "").lower()
    if any(ex in nl for ex in excludes):
        return 0
    score = 0
    for idx, kw in enumerate(keywords):
        bonus = max(1, len(keywords) - idx)
        if nl == kw:
            score += 40 + bonus
            break
        if kw in nl:
            score += 25 + bonus
            break
        if kw in il and not any(ex in il for ex in excludes):
            score += 15 + bonus
            break
    cports = _container_ports(info)
    matched_port = any(tp in cports for tp in target_ports)
    if matched_port:
        score += 12 if score > 0 else 0
    if score > 0 and (info.get("state") or "").lower() == "running":
        score += 10
    return score


def _pick_host_port(cports: dict[int, int], preferred_cports: tuple[int, ...], default_port: int | None) -> int | None:
    for cp in preferred_cports:
        if cp in cports:
            return cports[cp]
    if cports:
        return next(iter(cports.values()))
    return default_port


def discover_from_containers(dmap: dict[str, dict]) -> dict:
    """Inspect a container map and infer HDFS + ecosystem container bindings and host_map."""
    items = sorted((dmap or {}).items(), key=lambda kv: kv[0].lower())
    running_count = sum(1 for _, v in items if (v.get("state") or "").lower() == "running")

    # 1. HDFS NameNode
    nn_name, nn_port, nn_best = None, None, 0
    for name, info in items:
        cports = _container_ports(info)
        sc = _score_candidate(name, info, ("namenode", "hdfs-nn", "hadoop-namenode"), ("datanode", "httpfs", "secondary"), (9870, 50070))
        if sc == 0 and (9870 in cports or 50070 in cports) and "httpfs" not in name.lower():
            sc = 18 + (10 if (info.get("state") or "").lower() == "running" else 0)
        if sc > nn_best:
            nn_best = sc
            nn_name = name
            nn_port = cports.get(9870) or cports.get(50070)

    # 2. HttpFS
    httpfs_name, httpfs_port, hf_best = None, None, 0
    for name, info in items:
        cports = _container_ports(info)
        sc = _score_candidate(name, info, ("httpfs",), (), (14000,))
        if sc == 0 and 14000 in cports:
            sc = 20 + (10 if (info.get("state") or "").lower() == "running" else 0)
        if sc > hf_best:
            hf_best = sc
            httpfs_name = name
            httpfs_port = cports.get(14000)

    # 3. DataNodes -> automatic host_map for WebHDFS redirects
    host_map: dict[str, str] = {}
    datanodes: list[str] = []
    for name, info in items:
        cports = _container_ports(info)
        nl = name.lower()
        il = (info.get("image") or "").lower()
        is_dn = ("datanode" in nl or "datanode" in il or 9864 in cports or 50075 in cports) and "namenode" not in nl
        if not is_dn:
            continue
        datanodes.append(name)
        for cp in (9864, 50075):
            if cp in cports:
                hp = cports[cp]
                host_map[f"{name}:{cp}"] = f"localhost:{hp}"
                cid = (info.get("id") or "").strip()
                if cid:
                    host_map[f"{cid[:12]}:{cp}"] = f"localhost:{hp}"

    # 4. Ecosystem services (Spark, Kafka, Kafka UI, Airflow, Jupyter, YARN, Hive, HBase, ZooKeeper, Trino, ...)
    services: dict[str, dict] = {}
    if nn_name:
        services["hdfs"] = {
            "container": nn_name,
            "port": nn_port or 9870,
            "state": (dmap[nn_name].get("state") or "unknown").lower(),
        }
    if httpfs_name:
        services["httpfs"] = {
            "container": httpfs_name,
            "port": httpfs_port or 14000,
            "state": (dmap[httpfs_name].get("state") or "unknown").lower(),
        }

    for key, _label, kws, exs, pref_ports, def_port in _SERVICE_RULES:
        best_name, best_score = None, 0
        for name, info in items:
            if name in (nn_name, httpfs_name):
                continue
            sc = _score_candidate(name, info, kws, exs, pref_ports)
            if sc > best_score:
                best_score = sc
                best_name = name
        if best_name:
            info = dmap[best_name]
            cports = _container_ports(info)
            services[key] = {
                "container": best_name,
                "port": _pick_host_port(cports, pref_ports, def_port),
                "state": (info.get("state") or "unknown").lower(),
            }

    return {
        "namenode_container": nn_name,
        "port": nn_port,
        "httpfs_container": httpfs_name,
        "httpfs_port": httpfs_port,
        "host_map": host_map,
        "datanodes": datanodes,
        "services": services,
        "total_containers": len(items),
        "running_containers": running_count,
    }


def discover_docker_environment(timeout: int = 6) -> dict:
    """Query local Docker daemon once (plus batched port inspect for stopped containers) and auto-discover services."""
    try:
        r = subprocess.run(
            [
                "docker", "ps", "-a", "--format",
                '{{.Names}}|{{.State}}|{{.Status}}|{{.Ports}}|{{.Image}}|{{.Label "com.docker.compose.project"}}|{{.ID}}',
            ],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
        )
    except (OSError, subprocess.TimeoutExpired):
        return discover_from_containers({})
    if r.returncode != 0:
        return discover_from_containers({})

    dmap: dict[str, dict] = {}
    need_inspect: list[str] = []
    for line in r.stdout.splitlines():
        parts = line.split("|", 6)
        if len(parts) < 4:
            continue
        name = parts[0].strip()
        ports = parts[3].strip()
        dmap[name] = {
            "state": parts[1].strip().lower(),
            "status": parts[2].strip(),
            "ports": ports,
            "image": parts[4].strip() if len(parts) > 4 else "",
            "project": parts[5].strip() if len(parts) > 5 else "",
            "id": parts[6].strip() if len(parts) > 6 else "",
        }
        if not ports:
            need_inspect.append(name)

    # Stopped containers report empty {{.Ports}}; recover their HostConfig.PortBindings in one fast batched call
    if need_inspect:
        try:
            ir = subprocess.run(
                ["docker", "inspect", "--format", "{{.Name}}|{{json .HostConfig.PortBindings}}", *need_inspect],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
            )
            if ir.returncode == 0:
                for line in ir.stdout.splitlines():
                    if "|" not in line:
                        continue
                    cname, raw = line.split("|", 1)
                    cname = cname.strip().lstrip("/")
                    if cname in dmap:
                        pb = parse_inspect_port_bindings(raw)
                        if pb:
                            dmap[cname]["port_bindings"] = pb
        except (OSError, subprocess.TimeoutExpired):
            pass

    return discover_from_containers(dmap)


def apply_discovery_to_profile(profile, discovery: dict) -> list[str]:
    """Apply discovered Docker containers & ports onto a Profile; return human-readable summary lines."""
    summary: list[str] = []
    if not discovery or discovery.get("total_containers", 0) == 0:
        return summary

    services = discovery.get("services") or {}
    if not services and not discovery.get("datanodes"):
        return summary

    profile.docker = True
    profile.host = profile.host or "localhost"
    profile.transport = "auto"

    if discovery.get("namenode_container"):
        profile.namenode_container = discovery["namenode_container"]
        if discovery.get("port"):
            profile.port = int(discovery["port"])
        summary.append(f"HDFS: {profile.namenode_container} (:{profile.port})")

    if discovery.get("httpfs_port"):
        profile.httpfs_port = int(discovery["httpfs_port"])
        hf_c = discovery.get("httpfs_container") or "httpfs"
        summary.append(f"HttpFS: {hf_c} (:{profile.httpfs_port})")

    if discovery.get("host_map"):
        merged = dict(getattr(profile, "host_map", None) or {})
        merged.update(discovery["host_map"])
        profile.host_map = merged
        summary.append(f"DataNodes: {len(discovery.get('datanodes') or [])} mapped")

    existing_svcs = dict(getattr(profile, "services", None) or {})
    for key, info in services.items():
        existing_svcs[key] = dict(info)
    profile.services = existing_svcs

    label_map = {k: lbl for k, lbl, *_ in _SERVICE_RULES}
    for key, info in services.items():
        if key in ("hdfs", "httpfs"):
            continue
        lbl = label_map.get(key, key)
        port_s = f" (:{info['port']})" if info.get("port") else ""
        summary.append(f"{lbl}: {info['container']}{port_s}")

    return summary


_DISPLAY_LABELS = {
    "hdfs": "HDFS",
    "httpfs": "HttpFS",
    **{k: lbl for k, lbl, *_ in _SERVICE_RULES},
}


def detected_service_rows(profile) -> list[tuple[str, str, str, str]]:
    """Return [(service_label, container_name, port_text, state)] for every auto-detected container on a Profile."""
    rows: list[tuple[str, str, str, str]] = []
    seen_containers: set[str] = set()
    services = getattr(profile, "services", None) or {}
    order = ("hdfs", "httpfs", *(k for k, *_ in _SERVICE_RULES))
    for key in order:
        info = services.get(key)
        if not isinstance(info, dict) or not info.get("container"):
            continue
        cname = str(info["container"])
        port = info.get("port")
        port_txt = f":{port}" if port else "—"
        state = str(info.get("state") or "detected")
        rows.append((_DISPLAY_LABELS.get(key, key), cname, port_txt, state))
        seen_containers.add(cname)

    # Also list mapped DataNode containers from host_map (skip hex container-ID aliases)
    for src, dst in sorted((getattr(profile, "host_map", None) or {}).items()):
        if ":" not in src:
            continue
        cname, cport = src.rsplit(":", 1)
        if cname in seen_containers or (len(cname) == 12 and all(ch in "0123456789abcdef" for ch in cname)):
            continue
        hport = dst.rsplit(":", 1)[-1] if ":" in dst else dst
        rows.append(("DataNode", cname, f"{cport} → :{hport}", "mapped"))
        seen_containers.add(cname)
    return rows


def detected_containers_map(profile) -> dict[str, str]:
    """Return {container_name: 'Role (:port)'} for badging auto-detected containers in DockerTab."""
    out: dict[str, str] = {}
    for label, cname, port_txt, _state in detected_service_rows(profile):
        badge = f"{label} ({port_txt})" if port_txt and port_txt != "—" else label
        out[cname] = badge
    return out

