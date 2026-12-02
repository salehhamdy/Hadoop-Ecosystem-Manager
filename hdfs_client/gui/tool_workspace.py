"""Dynamic per-tool manager & Cluster Dashboard displayed beside the Host pane."""
import json
import os
import socket
import subprocess

import requests
from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QGridLayout, QHBoxLayout, QHeaderView, QLabel,
                               QPushButton, QStackedWidget, QTabWidget, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from ..commands import format_size
from ..ecosystem import TOOLS, commands_for_tool

_STATUS_STYLES = {
    "Running": "background:#1e3a2f;color:#7ee2a8;border:1px solid #356e52;padding:2px 8px;border-radius:4px;",
    "Degraded": "background:#3f3216;color:#ffd26a;border:1px solid #8a6a1f;padding:2px 8px;border-radius:4px;",
    "Stopped": "background:#2a2d35;color:#cbd5e1;border:1px solid #454a57;padding:2px 8px;border-radius:4px;",
    "Error": "background:#471d22;color:#ff8f99;border:1px solid #9e3340;padding:2px 8px;border-radius:4px;",
    "Not detected": "background:#22252c;color:#9ca3af;border:1px solid #353944;padding:2px 8px;border-radius:4px;",
}


def _run_cmd(args: list[str], timeout: int = 8) -> tuple[int, str]:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        out = "\n".join(p for p in (r.stdout.strip(), r.stderr.strip()) if p)
        return r.returncode, out
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def fetch_docker_containers() -> dict[str, dict]:
    """Single-pass Docker inspection returning {name: {state, status, ports, image, project, id}}."""
    rc, out = _run_cmd(
        [
            "docker", "ps", "-a", "--format",
            '{{.Names}}|{{.State}}|{{.Status}}|{{.Ports}}|{{.Image}}|{{.Label "com.docker.compose.project"}}|{{.ID}}',
        ],
        timeout=6,
    )
    if rc != 0:
        return {}
    res = {}
    for line in out.splitlines():
        parts = line.split("|", 6)
        if len(parts) >= 4:
            name, state, status, ports = parts[:4]
            image = parts[4].strip() if len(parts) > 4 else ""
            project = parts[5].strip() if len(parts) > 5 else ""
            cid = parts[6].strip() if len(parts) > 6 else ""
            res[name.strip()] = {
                "state": state.strip().lower(),
                "status": status.strip(),
                "ports": ports.strip(),
                "image": image,
                "project": project,
                "id": cid,
            }
    return res


def probe_hdfs_summary(profile, docker_map: dict[str, dict]) -> dict:
    info = {"status": "Stopped", "detail": "NameNode unreachable", "used": 0, "total": 0, "live": 0, "httpfs": False}
    try:
        r = requests.get(f"{profile.webhdfs_url}/jmx?qry=Hadoop:service=NameNode,name=NameNodeInfo", timeout=3)
        beans = r.json().get("beans") or []
        if beans:
            b = beans[0]
            live = json.loads(b["LiveNodes"]) if isinstance(b.get("LiveNodes"), str) else (b.get("LiveNodes") or {})
            missing = int(b.get("NumberOfMissingBlocks", 0))
            safe = bool(b.get("Safemode"))
            info.update(used=int(b.get("Used", 0)), total=int(b.get("Total", 0)), live=len(live))
            try:
                hr = requests.get(f"{profile.httpfs_url}/webhdfs/v1/?op=LISTSTATUS&user.name={profile.user}", timeout=2)
                info["httpfs"] = hr.status_code == 200
            except requests.RequestException:
                pass
            if safe:
                info["status"] = "Degraded"
                info["detail"] = f"Safe Mode ON · {len(live)} DNs"
            elif missing > 0 or len(live) == 0:
                info["status"] = "Degraded"
                info["detail"] = f"{len(live)} DNs · {missing} missing blocks"
            else:
                info["status"] = "Running"
                tname = "HttpFS" if info["httpfs"] else "WebHDFS"
                info["detail"] = f"{len(live)} DNs · {format_size(info['used'])} / {format_size(info['total'])} · {tname}"
            return info
    except (requests.RequestException, ValueError, KeyError):
        pass
    nn = docker_map.get(profile.namenode_container)
    if nn and nn["state"] != "running":
        info["detail"] = f"Container '{profile.namenode_container}' is {nn['state']}"
    elif not nn:
        info["status"] = "Not detected"
    return info


def probe_spark(profile, docker_map: dict[str, dict]) -> dict:
    spark_c = profile.service_container("spark", "spark-master") if hasattr(profile, "service_container") else "spark-master"
    spark_p = profile.service_port("spark", 8080) if hasattr(profile, "service_port") else 8080
    url = f"http://{profile.host}:{spark_p}/json/"
    try:
        r = requests.get(url, timeout=3)
        data = r.json()
        if "workers" in data and "activeapps" in data:
            alive = data.get("aliveworkers", len(data.get("workers", [])))
            cores_used, cores = data.get("coresused", 0), data.get("cores", 0)
            mem_used, mem = data.get("memoryused", 0), data.get("memory", 0)
            active = data.get("activeapps", [])
            completed = data.get("completedapps", [])
            st = "Running" if alive > 0 else "Degraded"
            return {
                "status": st,
                "detail": f"{alive} worker(s) · {len(active)} active app(s) · {cores_used}/{cores} cores",
                "summary": f"Workers: {alive} | Cores: {cores_used}/{cores} | Memory: {mem_used}/{mem} MB | Active: {len(active)}",
                "workers": data.get("workers", []),
                "apps": [("Active", a) for a in active] + [("Completed", a) for a in completed[:15]],
                "ui_url": f"http://{profile.host}:{spark_p}",
            }
    except (requests.RequestException, ValueError):
        pass
    c = docker_map.get(spark_c)
    state = "Stopped" if (c and c["state"] != "running") else ("Error" if c else "Not detected")
    detail = f"{spark_c} is {c['state']}" if c else f"No Spark Standalone Master on :{spark_p}"
    return {"status": state, "detail": detail, "summary": detail, "workers": [], "apps": [], "ui_url": f"http://{profile.host}:{spark_p}"}


def probe_kafka(profile, docker_map: dict[str, dict]) -> dict:
    kafka_c = profile.service_container("kafka", "kafka") if hasattr(profile, "service_container") else "kafka"
    kafka_p = profile.service_port("kafka", 9094) if hasattr(profile, "service_port") else 9094
    kui_c = profile.service_container("kafka-ui", "kafka-ui") if hasattr(profile, "service_container") else "kafka-ui"
    kui_p = profile.service_port("kafka-ui", 8085) if hasattr(profile, "service_port") else 8085
    kc = docker_map.get(kafka_c)
    kui = docker_map.get(kui_c)
    topics: list[str] = []
    groups: list[str] = []
    ui_info = ""

    if kui and kui["state"] == "running":
        try:
            r = requests.get(f"http://{profile.host}:{kui_p}/api/clusters", timeout=2)
            if r.status_code == 200 and isinstance(r.json(), list):
                ui_info = f"Kafka UI up ({len(r.json())} cluster)"
        except (requests.RequestException, ValueError):
            pass

    if kc and kc["state"] == "running" and getattr(profile, "docker", False):
        rc, out = _run_cmd(["docker", "exec", kafka_c, "/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", f"{kafka_c}:9092", "--list"], timeout=10)
        if rc == 0:
            topics = [ln.strip() for ln in out.splitlines() if ln.strip()]
        rc_g, out_g = _run_cmd(["docker", "exec", kafka_c, "/opt/kafka/bin/kafka-consumer-groups.sh", "--bootstrap-server", f"{kafka_c}:9092", "--list"], timeout=10)
        if rc_g == 0:
            groups = [ln.strip() for ln in out_g.splitlines() if ln.strip()]
        ui_txt = ui_info or ("Kafka UI stopped" if kui and kui["state"] != "running" else "Kafka UI off")
        return {
            "status": "Running",
            "detail": f"KRaft broker up · {len(topics)} topic(s) · {len(groups)} group(s) · {ui_txt}",
            "topics": topics,
            "groups": groups,
            "ui_running": bool(kui and kui["state"] == "running"),
            "ui_url": f"http://{profile.host}:{kui_p}",
        }
    tcp_ok = False
    try:
        with socket.create_connection((profile.host, kafka_p), timeout=1.5):
            tcp_ok = True
    except OSError:
        pass
    if tcp_ok:
        return {"status": "Running", "detail": f"Broker reachable at {profile.host}:{kafka_p}", "topics": [], "groups": [], "ui_running": False, "ui_url": f"http://{profile.host}:{kui_p}"}
    st = "Stopped" if kc else "Not detected"
    return {"status": st, "detail": f"{kafka_c} container is {kc['state']}" if kc else "Kafka broker not detected",
            "topics": [], "groups": [], "ui_running": False, "ui_url": f"http://{profile.host}:{kui_p}"}


def probe_airflow(profile, docker_map: dict[str, dict]) -> dict:
    web_c = profile.service_container("airflow", "airflow-webserver") if hasattr(profile, "service_container") else "airflow-webserver"
    web_p = profile.service_port("airflow", 8088) if hasattr(profile, "service_port") else 8088
    web = docker_map.get(web_c)
    sched = docker_map.get("airflow-scheduler")
    dags: list[dict] = []
    try:
        r = requests.get(f"http://{profile.host}:{web_p}/health", timeout=3)
        data = r.json()
        if "metadatabase" in data:
            db_ok = (data.get("metadatabase") or {}).get("status") == "healthy"
            sched_st = (data.get("scheduler") or {}).get("status") or "unknown"
            sched_up = bool(sched and sched["state"] == "running") or sched_st == "healthy"
            if web and web["state"] == "running" and getattr(profile, "docker", False):
                rc, out = _run_cmd(["docker", "exec", web_c, "airflow", "dags", "list", "-o", "json"], timeout=15)
                if rc == 0 and out.startswith("["):
                    try:
                        dags = json.loads(out)
                    except ValueError:
                        pass
            status = "Running" if (db_ok and sched_up) else "Degraded"
            detail = f"DB: {'ok' if db_ok else 'err'} · Scheduler: {'running' if sched_up else 'stopped'} · {len(dags)} DAG(s)"
            return {
                "status": status,
                "detail": detail,
                "db_healthy": db_ok,
                "scheduler_up": sched_up,
                "dags": dags,
                "ui_url": f"http://{profile.host}:{web_p}",
            }
    except (requests.RequestException, ValueError):
        pass
    st = "Stopped" if web else "Not detected"
    return {"status": st, "detail": f"{web_c} is {web['state']}" if web else "Airflow webserver not detected",
            "db_healthy": False, "scheduler_up": False, "dags": [], "ui_url": f"http://{profile.host}:{web_p}"}


_TOOL_TO_SERVICE_KEY = {
    "Jupyter": ("jupyter", "jupyter", 8888),
    "YARN": ("yarn", "resourcemanager", 8088),
    "Presto / Trino": ("trino", "trino", 8080),
    "ZooKeeper": ("zookeeper", "zookeeper", 2181),
    "Hive": ("hive", "hive-server", 10002),
    "HBase": ("hbase", "hbase-master", 16010),
    "Oozie": ("oozie", "oozie", 11000),
    "Impala": ("impala", "impala", 25000),
    "Flume": ("flume", "flume", 0),
    "Ambari / Cloudera Manager": ("ambari", "ambari", 8080),
    "Elasticsearch": ("elasticsearch", "elasticsearch", 9200),
    "Logstash": ("logstash", "logstash", 9600),
}


def probe_generic_tool(tool: str, profile, docker_map: dict[str, dict]) -> dict:
    if tool == "Jupyter":
        jc_name = profile.service_container("jupyter", "jupyter") if hasattr(profile, "service_container") else "jupyter"
        jp = profile.service_port("jupyter", 8888) if hasattr(profile, "service_port") else 8888
        jc = docker_map.get(jc_name)
        try:
            r = requests.get(f"http://{profile.host}:{jp}/api/status", timeout=2)
            if r.status_code in (200, 401, 403):
                return {"status": "Running", "detail": f"JupyterLab reachable on :{jp}"}
        except requests.RequestException:
            pass
        return {"status": "Stopped" if jc else "Not detected", "detail": f"{jc_name} container is {jc['state']}" if jc else "Jupyter stopped / not running"}

    if tool == "YARN":
        yp = profile.service_port("yarn", 8088) if hasattr(profile, "service_port") else 8088
        try:
            r = requests.get(f"http://{profile.host}:{yp}/ws/v1/cluster/metrics", timeout=2)
            if "clusterMetrics" in r.json():
                m = r.json()["clusterMetrics"]
                return {"status": "Running", "detail": f"Nodes: {m.get('activeNodes', 0)} · Running apps: {m.get('appsRunning', 0)}"}
        except (requests.RequestException, ValueError):
            pass
        yc = docker_map.get(profile.service_container("yarn", "resourcemanager") if hasattr(profile, "service_container") else "resourcemanager")
        if yc:
            return {"status": "Running" if yc["state"] == "running" else "Stopped", "detail": f"YARN container is {yc['state']}"}
        return {"status": "Not detected", "detail": "ResourceManager REST API not configured (bigdata-lab uses Spark Standalone)"}

    if tool == "Presto / Trino":
        tp = profile.service_port("trino", 8080) if hasattr(profile, "service_port") else 8080
        try:
            r = requests.get(f"http://{profile.host}:{tp}/v1/info", timeout=2)
            d = r.json()
            if "nodeVersion" in d and "coordinator" in d:
                return {"status": "Running", "detail": f"Trino coordinator up (:{tp})"}
        except (requests.RequestException, ValueError):
            pass
        tc = docker_map.get(profile.service_container("trino", "trino") if hasattr(profile, "service_container") else "trino")
        if tc:
            return {"status": "Running" if tc["state"] == "running" else "Stopped", "detail": f"Trino container is {tc['state']}"}
        return {"status": "Not detected", "detail": "Trino coordinator not configured on this cluster"}

    if tool == "ZooKeeper":
        zp = profile.service_port("zookeeper", 2181) if hasattr(profile, "service_port") else 2181
        try:
            with socket.create_connection((profile.host, zp), timeout=1.5) as s:
                s.sendall(b"ruok")
                if b"imok" in s.recv(16):
                    return {"status": "Running", "detail": f"ZooKeeper quorum responded imok (:{zp})"}
        except OSError:
            pass
        zc = docker_map.get(profile.service_container("zookeeper", "zookeeper") if hasattr(profile, "service_container") else "zookeeper")
        if zc:
            return {"status": "Running" if zc["state"] == "running" else "Stopped", "detail": f"ZooKeeper container is {zc['state']}"}
        return {"status": "Not detected", "detail": "Not needed by Kafka KRaft in bigdata-lab"}

    if tool == "Elasticsearch":
        ep = profile.service_port("elasticsearch", 9200) if hasattr(profile, "service_port") else 9200
        try:
            r = requests.get(f"http://{profile.host}:{ep}/_cluster/health", timeout=2)
            d = r.json()
            if "cluster_name" in d and "status" in d:
                es_st = str(d.get("status") or "").lower()
                st = "Degraded" if es_st == "red" else "Running"
                return {
                    "status": st,
                    "detail": f"{d['cluster_name']} ({es_st}) · {d.get('number_of_nodes', 0)} node(s) · {d.get('active_shards', 0)} shard(s) (:{ep})",
                }
        except (requests.RequestException, ValueError):
            pass
        ec = docker_map.get(profile.service_container("elasticsearch", "elasticsearch") if hasattr(profile, "service_container") else "elasticsearch")
        if ec:
            return {"status": "Running" if ec["state"] == "running" else "Stopped", "detail": f"Elasticsearch container is {ec['state']}"}
        return {"status": "Not detected", "detail": f"Elasticsearch REST API not reachable on :{ep}"}

    if tool == "Logstash":
        lp = profile.service_port("logstash", 9600) if hasattr(profile, "service_port") else 9600
        try:
            r = requests.get(f"http://{profile.host}:{lp}/_node/stats/pipelines", timeout=2)
            d = r.json()
            if "pipelines" in d or "version" in d:
                pipes = len(d.get("pipelines") or {})
                ver = d.get("version") or ""
                return {"status": "Running", "detail": f"Logstash {ver} · {pipes} pipeline(s) (:{lp})".strip()}
        except (requests.RequestException, ValueError):
            pass
        lc = docker_map.get(profile.service_container("logstash", "logstash") if hasattr(profile, "service_container") else "logstash")
        if lc:
            return {"status": "Running" if lc["state"] == "running" else "Stopped", "detail": f"Logstash container is {lc['state']}"}
        return {"status": "Not detected", "detail": f"Logstash monitoring API not reachable on :{lp}"}

    if tool in _TOOL_TO_SERVICE_KEY:
        skey, def_c, _ = _TOOL_TO_SERVICE_KEY[tool]
        cname = profile.service_container(skey, def_c) if hasattr(profile, "service_container") else def_c
        cinfo = docker_map.get(cname)
        if cinfo:
            st = "Running" if cinfo["state"] == "running" else "Stopped"
            return {"status": st, "detail": f"{cname} is {cinfo['state']}"}

    return {"status": "Not detected", "detail": f"Reference / remote cluster tool — configure command below or run on cluster"}


def _fill_table(table: QTableWidget, headers: list[str], rows: list[list[str]]):
    table.verticalHeader().setVisible(False)
    table.setRowCount(len(rows))
    table.setColumnCount(len(headers))
    table.setHorizontalHeaderLabels(headers)
    for r, row in enumerate(rows):
        for c, val in enumerate(row):
            table.setItem(r, c, QTableWidgetItem(str(val)))
    hdr = table.horizontalHeader()
    hdr.setSectionResizeMode(QHeaderView.Interactive)
    hdr.setStretchLastSection(True)
    table.resizeColumnsToContents()
    for c in range(max(0, len(headers) - 1)):
        if table.columnWidth(c) > 220:
            table.setColumnWidth(c, 220)


class _CompactStack(QStackedWidget):
    """QStackedWidget whose minimum size never bloats to hidden pages' wide toolbars."""

    def minimumSizeHint(self) -> QSize:
        return QSize(220, 140)


class ToolManagerWidget(QWidget):
    """Dynamic workspace panel beside Host showing live state & actions for the selected ecosystem tool."""

    select_command_requested = Signal(str, dict)
    run_command_requested = Signal(str, dict)
    switch_tool_requested = Signal(str)
    container_action_requested = Signal(str, str)  # container, action ("start"|"stop"|"restart"|"logs")
    open_url_requested = Signal(str)

    def __init__(self, run_async, profile_provider, local_path_provider=None, is_live_provider=None):
        super().__init__()
        self._run_async = run_async
        self._profile = profile_provider
        self._local_path = local_path_provider or (lambda: "")
        self._is_live = is_live_provider or (lambda: True)
        self._current_tool = "HDFS"
        self._seq = 0
        self._docker_map: dict[str, dict] = {}
        self._cache: dict[str, dict] = {}

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.setMinimumWidth(220)
        self.stack = _CompactStack()
        lay.addWidget(self.stack, 1)

        self._build_dashboard_page()
        self._build_spark_page()
        self._build_kafka_page()
        self._build_airflow_page()
        self._build_docker_page()
        self._build_generic_page()

    # -- page builders --------------------------------------------------------
    def _card(self, title: str):
        box = QFrame()
        box.setStyleSheet("QFrame{background:#14161a;border:1px solid #2d323c;border-radius:6px;padding:6px;}")
        v = QVBoxLayout(box)
        v.setContentsMargins(8, 6, 8, 6)
        hdr = QHBoxLayout()
        t = QLabel(f"<b>{title}</b>")
        t.setStyleSheet("border:none")
        badge = QLabel("…")
        hdr.addWidget(t)
        hdr.addStretch()
        hdr.addWidget(badge)
        v.addLayout(hdr)
        detail = QLabel("Click Refresh to probe cluster")
        detail.setWordWrap(True)
        detail.setStyleSheet("color:#9ca3af;border:none;font-size:11px")
        v.addWidget(detail)
        return box, badge, detail

    def _build_dashboard_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 2, 2, 2)
        hdr = QHBoxLayout()
        self.dash_title = QLabel("<b>Cluster & Ecosystem Dashboard</b>")
        self.dash_summary = QLabel("Click Refresh to inspect live services")
        self.dash_summary.setStyleSheet("color:#9ca3af")
        btn = QPushButton("Refresh Dashboard")
        btn.clicked.connect(self.refresh)
        hdr.addWidget(self.dash_title)
        hdr.addWidget(self.dash_summary, 1)
        hdr.addWidget(btn)
        v.addLayout(hdr)

        grid = QGridLayout()
        self._dash_cards: dict[str, tuple[QLabel, QLabel]] = {}
        services = [
            ("HDFS", "HDFS + HttpFS", "HDFS"),
            ("Spark", "Spark Standalone", "Spark"),
            ("Kafka", "Kafka (KRaft)", "Kafka"),
            ("Airflow", "Airflow", "Airflow"),
            ("Jupyter", "JupyterLab (:8888)", "Other / Custom"),
            ("Docker", "All Containers", "Other / Custom"),
        ]
        for i, (key, title, target_tool) in enumerate(services):
            card, badge, detail = self._card(title)
            open_btn = QPushButton(f"Manage {key}")
            open_btn.clicked.connect(lambda _=False, t=target_tool: self.switch_tool_requested.emit(t))
            card.layout().addWidget(open_btn)
            grid.addWidget(card, i // 2, i % 2)
            self._dash_cards[key] = (badge, detail)
        v.addLayout(grid)

        ui_grid = QGridLayout()
        ui_grid.addWidget(QLabel("<b>Web UIs:</b>"), 0, 0)
        ports = [("NameNode :9870", 9870), ("Spark :8080", 8080), ("Kafka UI :8085", 8085),
                 ("Airflow :8088", 8088), ("Jupyter :8888", 8888)]
        for idx, (label, port) in enumerate(ports, start=1):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, p=port: self.open_url_requested.emit(f"http://{self._profile().host}:{p}"))
            ui_grid.addWidget(b, idx // 3, idx % 3)
        v.addLayout(ui_grid)
        v.addStretch()
        self.dash_page = w
        self.stack.addWidget(w)

    def _build_spark_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 2, 2, 2)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("<b>Spark Standalone Manager</b>"))
        self.spark_badge = QLabel("…")
        bar.addWidget(self.spark_badge)
        bar.addStretch()
        self.spark_refresh_btn = QPushButton("Refresh")
        self.spark_refresh_btn.clicked.connect(self.refresh)
        bar.addWidget(self.spark_refresh_btn)
        v.addLayout(bar)

        bar2 = QHBoxLayout()
        self.spark_ui_btn = QPushButton("Open Spark UI")
        self.spark_ui_btn.clicked.connect(lambda: self.open_url_requested.emit(f"http://{self._profile().host}:8080"))
        self.spark_submit_host_btn = QPushButton("Use Host File")
        self.spark_submit_host_btn.clicked.connect(self._spark_use_host)
        self.spark_logs_btn = QPushButton("Master Logs")
        self.spark_logs_btn.clicked.connect(lambda: self.container_action_requested.emit("spark-master", "logs"))
        for b in (self.spark_ui_btn, self.spark_submit_host_btn, self.spark_logs_btn):
            bar2.addWidget(b)
        bar2.addStretch()
        v.addLayout(bar2)

        self.spark_summary = QLabel("Click Refresh to read Spark Master status (:8080)")
        self.spark_summary.setStyleSheet("color:#cbd5e1")
        v.addWidget(self.spark_summary)

        tabs = QTabWidget()
        self.spark_apps_tbl = QTableWidget(0, 5)
        self.spark_apps_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.spark_workers_tbl = QTableWidget(0, 4)
        self.spark_workers_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        tabs.addTab(self.spark_apps_tbl, "Applications")
        tabs.addTab(self.spark_workers_tbl, "Workers")
        v.addWidget(tabs, 1)

        qbar = QHBoxLayout()
        for label, cid in (("Show Spark Version", "spark_version"), ("Run Spark SQL", "spark_sql"),
                           ("Submit App", "spark_submit")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, c=cid: self.select_command_requested.emit(c, {}))
            qbar.addWidget(b)
        qbar.addStretch()
        v.addLayout(qbar)
        self.spark_page = w
        self.stack.addWidget(w)

    def _build_kafka_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 2, 2, 2)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("<b>Kafka (KRaft) Manager</b>"))
        self.kafka_badge = QLabel("…")
        bar.addWidget(self.kafka_badge)
        bar.addStretch()
        self.kafka_refresh_btn = QPushButton("Refresh")
        self.kafka_refresh_btn.clicked.connect(self.refresh)
        bar.addWidget(self.kafka_refresh_btn)
        v.addLayout(bar)

        bar2 = QHBoxLayout()
        self.kafka_create_btn = QPushButton("+ Create Topic")
        self.kafka_create_btn.clicked.connect(lambda: self.select_command_requested.emit("kafka_topics_create", {}))
        self.kafka_ui_btn = QPushButton("Open Kafka UI")
        self.kafka_ui_btn.clicked.connect(lambda: self.open_url_requested.emit(f"http://{self._profile().host}:8085"))
        self.kafka_start_ui_btn = QPushButton("Start Kafka UI")
        self.kafka_start_ui_btn.clicked.connect(lambda: self.container_action_requested.emit("kafka-ui", "start"))
        self.kafka_logs_btn = QPushButton("Broker Logs")
        self.kafka_logs_btn.clicked.connect(lambda: self.container_action_requested.emit("kafka", "logs"))
        for b in (self.kafka_create_btn, self.kafka_ui_btn, self.kafka_start_ui_btn, self.kafka_logs_btn):
            bar2.addWidget(b)
        bar2.addStretch()
        v.addLayout(bar2)

        self.kafka_summary = QLabel("Click Refresh to list Kafka topics and consumer groups")
        self.kafka_summary.setStyleSheet("color:#cbd5e1")
        v.addWidget(self.kafka_summary)

        tabs = QTabWidget()
        self.kafka_topics_tbl = QTableWidget(0, 1)
        self.kafka_topics_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.kafka_topics_tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.kafka_topics_tbl.itemSelectionChanged.connect(self._on_kafka_topic_selected)

        self.kafka_groups_tbl = QTableWidget(0, 1)
        self.kafka_groups_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.kafka_groups_tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.kafka_groups_tbl.itemSelectionChanged.connect(self._on_kafka_group_selected)
        tabs.addTab(self.kafka_topics_tbl, "Topics")
        tabs.addTab(self.kafka_groups_tbl, "Consumer Groups")
        v.addWidget(tabs, 1)

        abar = QHBoxLayout()
        for label, cid, needs_topic in (
            ("Describe Topic", "kafka_topics_describe", True),
            ("Consume Sample", "kafka_consume_sample", True),
            ("Topic Config", "kafka_configs_describe", True),
            ("List Topics", "kafka_topics_list", False),
            ("Delete Topic", "kafka_topics_delete", True),
        ):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, c=cid, nt=needs_topic: self._kafka_action(c, nt))
            abar.addWidget(b)
        abar.addStretch()
        v.addLayout(abar)
        self.kafka_page = w
        self.stack.addWidget(w)

    def _build_airflow_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 2, 2, 2)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("<b>Airflow Manager</b>"))
        self.airflow_badge = QLabel("…")
        self.airflow_sched_badge = QLabel("Scheduler: …")
        bar.addWidget(self.airflow_badge)
        bar.addWidget(self.airflow_sched_badge)
        bar.addStretch()
        self.airflow_refresh_btn = QPushButton("Refresh")
        self.airflow_refresh_btn.clicked.connect(self.refresh)
        bar.addWidget(self.airflow_refresh_btn)
        v.addLayout(bar)

        bar2 = QHBoxLayout()
        self.airflow_start_sched_btn = QPushButton("Start Scheduler")
        self.airflow_start_sched_btn.clicked.connect(lambda: self.container_action_requested.emit("airflow-scheduler", "start"))
        self.airflow_ui_btn = QPushButton("Open Airflow UI")
        self.airflow_ui_btn.clicked.connect(lambda: self.open_url_requested.emit(f"http://{self._profile().host}:8088"))
        self.airflow_logs_btn = QPushButton("Logs")
        self.airflow_logs_btn.clicked.connect(lambda: self.container_action_requested.emit("airflow-webserver", "logs"))
        for b in (self.airflow_start_sched_btn, self.airflow_ui_btn, self.airflow_logs_btn):
            bar2.addWidget(b)
        bar2.addStretch()
        v.addLayout(bar2)

        self.airflow_summary = QLabel("Click Refresh to check Airflow health & DAGs (:8088)")
        self.airflow_summary.setStyleSheet("color:#cbd5e1")
        v.addWidget(self.airflow_summary)

        self.airflow_dags_tbl = QTableWidget(0, 4)
        self.airflow_dags_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.airflow_dags_tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.airflow_dags_tbl.itemSelectionChanged.connect(self._on_airflow_dag_selected)
        v.addWidget(self.airflow_dags_tbl, 1)

        abar = QHBoxLayout()
        for label, cid in (("Trigger DAG", "airflow_dags_trigger"), ("Pause / Unpause", "airflow_dags_state"),
                           ("List Tasks", "airflow_tasks_list"), ("List Runs", "airflow_runs_list"),
                           ("Airflow Info", "airflow_info")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, c=cid: self._airflow_action(c))
            abar.addWidget(b)
        abar.addStretch()
        v.addLayout(abar)
        self.airflow_page = w
        self.stack.addWidget(w)

    def _build_docker_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 2, 2, 2)
        bar = QHBoxLayout()
        bar.addWidget(QLabel("<b>Containers & Custom Shell</b>"))
        self.docker_badge = QLabel("…")
        bar.addWidget(self.docker_badge)
        bar.addStretch()
        btn_ref = QPushButton("Refresh")
        btn_ref.clicked.connect(self.refresh)
        bar.addWidget(btn_ref)
        v.addLayout(bar)

        bar2 = QHBoxLayout()
        for label, act in (("Start", "start"), ("Stop", "stop"), ("Restart", "restart"), ("Logs", "logs")):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, a=act: self._docker_row_action(a))
            bar2.addWidget(b)
        shell_btn = QPushButton("Use Container")
        shell_btn.clicked.connect(self._docker_use_in_panel)
        bar2.addWidget(shell_btn)
        bar2.addStretch()
        v.addLayout(bar2)

        self.docker_tbl = QTableWidget(0, 4)
        self.docker_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.docker_tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.docker_tbl.itemSelectionChanged.connect(self._docker_use_in_panel)
        v.addWidget(self.docker_tbl, 1)
        self.docker_page = w
        self.stack.addWidget(w)

    def _build_generic_page(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(2, 2, 2, 2)
        bar = QHBoxLayout()
        self.gen_title = QLabel("<b>Tool Manager</b>")
        self.gen_badge = QLabel("Not detected")
        bar.addWidget(self.gen_title)
        bar.addWidget(self.gen_badge)
        bar.addStretch()
        v.addLayout(bar)

        bar2 = QHBoxLayout()
        ref = QPushButton("Refresh")
        ref.clicked.connect(self.refresh)
        use_host = QPushButton("Use Host File")
        use_host.clicked.connect(self._generic_use_host)
        bar2.addWidget(ref)
        bar2.addWidget(use_host)
        bar2.addStretch()
        v.addLayout(bar2)

        self.gen_detail = QLabel("")
        self.gen_detail.setWordWrap(True)
        self.gen_detail.setStyleSheet("color:#cbd5e1")
        v.addWidget(self.gen_detail)

        self.gen_tbl = QTableWidget(0, 4)
        self.gen_tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.gen_tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.gen_tbl.cellClicked.connect(self._on_generic_cmd_clicked)
        self.gen_tbl.cellDoubleClicked.connect(self._on_generic_cmd_double)
        v.addWidget(self.gen_tbl, 1)
        self.generic_page = w
        self.stack.addWidget(w)

    # -- helpers & interactions -----------------------------------------------
    def _set_badge(self, lbl: QLabel, status: str):
        lbl.setText(status)
        lbl.setStyleSheet(_STATUS_STYLES.get(status, _STATUS_STYLES["Not detected"]))

    def _selected_first_col(self, tbl: QTableWidget) -> str:
        r = tbl.currentRow()
        if r >= 0 and tbl.item(r, 0):
            return tbl.item(r, 0).text().strip()
        return ""

    def _spark_use_host(self):
        lp = self._local_path()
        if lp and os.path.isfile(lp):
            self.select_command_requested.emit("spark_submit", {"app": lp})
        else:
            self.select_command_requested.emit("spark_submit", {})

    def _on_kafka_topic_selected(self):
        topic = self._selected_first_col(self.kafka_topics_tbl)
        if topic and not topic.startswith("("):
            self.select_command_requested.emit("kafka_topics_describe", {"topic": topic})

    def _on_kafka_group_selected(self):
        grp = self._selected_first_col(self.kafka_groups_tbl)
        if grp and not grp.startswith("("):
            self.select_command_requested.emit("kafka_groups_describe", {"group": grp})

    def _kafka_action(self, cid: str, needs_topic: bool):
        topic = self._selected_first_col(self.kafka_topics_tbl)
        ov = {"topic": topic} if (needs_topic and topic and not topic.startswith("(")) else {}
        self.select_command_requested.emit(cid, ov)

    def _on_airflow_dag_selected(self):
        dag_id = self._selected_first_col(self.airflow_dags_tbl)
        if dag_id and not dag_id.startswith("("):
            self.select_command_requested.emit("airflow_dags_trigger", {"dag_id": dag_id})

    def _airflow_action(self, cid: str):
        dag_id = self._selected_first_col(self.airflow_dags_tbl)
        ov = {"dag_id": dag_id} if (cid != "airflow_info" and dag_id and not dag_id.startswith("(")) else {}
        if cid in ("airflow_info", "airflow_tasks_list", "airflow_runs_list"):
            self.run_command_requested.emit(cid, ov)
        else:
            self.select_command_requested.emit(cid, ov)

    def _docker_row_action(self, action: str):
        c = self._selected_first_col(self.docker_tbl)
        if c:
            self.container_action_requested.emit(c, action)

    def _docker_use_in_panel(self):
        c = self._selected_first_col(self.docker_tbl)
        if c:
            self.select_command_requested.emit("custom_docker_cmd", {"container": c})

    def _generic_use_host(self):
        lp = self._local_path()
        cmds = commands_for_tool(self._current_tool)
        if not cmds:
            return
        cid = cmds[0].id
        if lp and os.path.isfile(lp):
            for c in cmds:
                for p in c.params:
                    if p.kind in ("local_path", "text") and p.name in ("file", "script", "app", "jar", "conf"):
                        self.select_command_requested.emit(c.id, {p.name: lp})
                        return
        self.select_command_requested.emit(cid, {})

    def _on_generic_cmd_clicked(self, row: int, _col: int):
        cmds = commands_for_tool(self._current_tool)
        if 0 <= row < len(cmds):
            self.select_command_requested.emit(cmds[row].id, {})

    def _on_generic_cmd_double(self, row: int, _col: int):
        cmds = commands_for_tool(self._current_tool)
        if 0 <= row < len(cmds):
            self.run_command_requested.emit(cmds[row].id, {})

    # -- public API -----------------------------------------------------------
    def set_tool(self, tool: str):
        self._current_tool = tool
        if tool == "Dashboard":
            self.stack.setCurrentWidget(self.dash_page)
        elif tool == "Spark":
            self.stack.setCurrentWidget(self.spark_page)
        elif tool == "Kafka":
            self.stack.setCurrentWidget(self.kafka_page)
        elif tool == "Airflow":
            self.stack.setCurrentWidget(self.airflow_page)
        elif tool == "Other / Custom":
            self.stack.setCurrentWidget(self.docker_page)
        else:
            self.stack.setCurrentWidget(self.generic_page)
            self.gen_title.setText(f"<b>{tool} Manager</b>")
            cmds = commands_for_tool(tool)
            rows = [[c.label, c.category, c.risk.upper(), c.to_cli({p.name: p.default for p in c.params})] for c in cmds]
            _fill_table(self.gen_tbl, ["Command", "Category", "Risk", "CLI Preview"], rows)
            cached = self._cache.get(tool)
            self._set_badge(self.gen_badge, cached["status"] if cached else "Not detected")
            self.gen_detail.setText(
                cached["detail"] if cached
                else f"Click any {tool} command below to configure it on the right, or double-click to explain/run."
            )

        if self._is_live():
            self.refresh()

    def refresh(self):
        tool = self._current_tool
        p = self._profile()
        self._seq += 1
        seq = self._seq

        def work():
            dmap = fetch_docker_containers() if getattr(p, "docker", False) else {}
            if tool == "Dashboard":
                res = {
                    "hdfs": probe_hdfs_summary(p, dmap),
                    "spark": probe_spark(p, dmap),
                    "kafka": probe_kafka(p, dmap),
                    "airflow": probe_airflow(p, dmap),
                    "jupyter": probe_generic_tool("Jupyter", p, dmap),
                }
                return "Dashboard", dmap, res
            if tool == "Spark":
                return "Spark", dmap, probe_spark(p, dmap)
            if tool == "Kafka":
                return "Kafka", dmap, probe_kafka(p, dmap)
            if tool == "Airflow":
                return "Airflow", dmap, probe_airflow(p, dmap)
            if tool == "Other / Custom":
                return "Other / Custom", dmap, dmap
            return tool, dmap, probe_generic_tool(tool, p, dmap)

        def done(payload):
            if seq != self._seq:
                return
            tname, dmap, data = payload
            self._docker_map = dmap
            if tname == "Dashboard":
                running_c = sum(1 for c in dmap.values() if c["state"] == "running")
                up = sum(1 for k in ("hdfs", "spark", "kafka", "airflow", "jupyter") if data[k]["status"] == "Running")
                self.dash_summary.setText(f"{up} / 5 services healthy · {running_c} Docker container(s) up")
                for key, dkey in (("HDFS", "hdfs"), ("Spark", "spark"), ("Kafka", "kafka"),
                                  ("Airflow", "airflow"), ("Jupyter", "jupyter")):
                    badge, det = self._dash_cards[key]
                    self._set_badge(badge, data[dkey]["status"])
                    det.setText(data[dkey]["detail"])
                dbadge, ddet = self._dash_cards["Docker"]
                self._set_badge(dbadge, "Running" if running_c else "Stopped")
                ddet.setText(f"{running_c} / {len(dmap)} container(s) running" if dmap else "Docker unavailable")
                return

            if tname == "Spark":
                self._cache["Spark"] = data
                self._set_badge(self.spark_badge, data["status"])
                self.spark_summary.setText(data["summary"])
                app_rows = [
                    [a.get("name", ""), st_lbl, a.get("user", ""), str(a.get("cores", 0)), f"{a.get('memoryperslave', 0)} MB"]
                    for st_lbl, a in data.get("apps", [])
                ] or [["(no Spark applications)", "", "", "", ""]]
                _fill_table(self.spark_apps_tbl, ["Application", "State", "User", "Cores", "Mem/Worker"], app_rows)
                w_rows = [
                    [wk.get("id", ""), wk.get("state", ""), f"{wk.get('coresused', 0)}/{wk.get('cores', 0)}",
                     f"{wk.get('memoryused', 0)}/{wk.get('memory', 0)} MB"]
                    for wk in data.get("workers", [])
                ] or [["(no workers registered)", "", "", ""]]
                _fill_table(self.spark_workers_tbl, ["Worker ID", "State", "Cores", "Memory"], w_rows)
                return

            if tname == "Kafka":
                self._cache["Kafka"] = data
                self._set_badge(self.kafka_badge, data["status"])
                self.kafka_summary.setText(data["detail"])
                self.kafka_start_ui_btn.setVisible(not data.get("ui_running", False))
                t_rows = [[t] for t in data.get("topics", [])] or [["(no topics yet — click + Create Topic)"]]
                g_rows = [[g] for g in data.get("groups", [])] or [["(no consumer groups)"]]
                _fill_table(self.kafka_topics_tbl, ["Topic Name"], t_rows)
                _fill_table(self.kafka_groups_tbl, ["Consumer Group ID"], g_rows)
                return

            if tname == "Airflow":
                self._cache["Airflow"] = data
                self._set_badge(self.airflow_badge, data["status"])
                sched_up = bool(data.get("scheduler_up"))
                self._set_badge(self.airflow_sched_badge, "Running" if sched_up else "Stopped")
                self.airflow_sched_badge.setText(f"Scheduler: {'Running' if sched_up else 'Stopped'}")
                self.airflow_start_sched_btn.setVisible(not sched_up)
                self.airflow_summary.setText(data["detail"])
                dag_rows = [
                    [d.get("dag_id", ""), "Paused" if d.get("is_paused") else "Active",
                     str(d.get("owners", "")), d.get("filepath", "")]
                    for d in data.get("dags", [])
                ] or [["(no DAGs found in /opt/airflow/dags)", "", "", ""]]
                _fill_table(self.airflow_dags_tbl, ["DAG ID", "State", "Owners", "File"], dag_rows)
                return

            if tname == "Other / Custom":
                running_c = sum(1 for c in dmap.values() if c["state"] == "running")
                self._set_badge(self.docker_badge, "Running" if running_c else "Stopped")
                self.docker_badge.setText(f"{running_c} / {len(dmap)} running")
                rows = [[n, info["state"], info["status"], info["ports"]] for n, info in sorted(dmap.items())]
                _fill_table(self.docker_tbl, ["Container", "State", "Status", "Ports"], rows or [["(Docker unavailable)", "", "", ""]])
                return

            self._cache[tname] = data
            self._set_badge(self.gen_badge, data["status"])
            self.gen_detail.setText(data["detail"])

        self._run_async(work, done)
