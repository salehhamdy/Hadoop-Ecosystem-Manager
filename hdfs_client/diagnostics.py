"""Step-by-step 'Test connection' with plain-language hints."""
import socket
import subprocess
from dataclasses import dataclass

import requests


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""
    hint: str = ""


def _run(args):
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=10)
        return r.returncode, r.stdout.strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def _tcp(hostport, timeout=2):
    host, _, port = hostport.rpartition(":")
    try:
        socket.create_connection((host, int(port)), timeout).close()
        return True
    except OSError:
        return False


def run_checks(p, run=_run, tcp=_tcp):
    """Stops at the first failing blocking step. `run`/`tcp` are injectable for tests."""
    out = []

    def add(name, ok, detail="", hint=""):
        out.append(Check(name, ok, detail, hint))
        return ok

    if p.docker:
        code, txt = run(["docker", "info", "--format", "{{.ServerVersion}}"])
        if not add("Docker is reachable", code == 0 and bool(txt), txt if code == 0 else "",
                   "Start Docker Desktop (or the docker service) and retry."):
            return out
        code, txt = run(["docker", "ps", "--filter", f"name=^{p.namenode_container}$", "--format", "{{.Status}}"])
        if not add("NameNode container is running", code == 0 and txt.startswith("Up"), txt,
                   f"Start it: docker compose up -d {p.namenode_container}"):
            return out
    if not add(f"Port {p.port} is published", tcp(f"{p.host}:{p.port}"), f"{p.host}:{p.port}",
               "Publish the NameNode UI port (9870 on Hadoop 3, 50070 on Hadoop 2) or fix host/port in the profile."):
        return out
    try:
        r = requests.get(f"{p.webhdfs_url}/webhdfs/v1/?op=LISTSTATUS&user.name={p.user}", timeout=5)
        ok = r.status_code == 200
        add("WebHDFS answers", ok, f"HTTP {r.status_code}", "Make sure dfs.webhdfs.enabled=true and the user name is valid.")
        if not ok:
            return out
    except requests.RequestException as e:
        add("WebHDFS answers", False, e.__class__.__name__, "NameNode is not responding yet. Wait a minute after start and retry.")
        return out
    try:
        beans = requests.get(f"{p.webhdfs_url}/jmx?qry=Hadoop:service=NameNode,name=NameNodeInfo", timeout=5).json()["beans"]
        safe = beans[0].get("Safemode", "")
        add("NameNode is out of safe mode", not safe, safe, "Writes fail in safe mode. Wait for DataNodes to register.")
    except (requests.RequestException, ValueError, KeyError, IndexError):
        pass  # JMX is optional, skip silently
    http_ok = False
    try:
        http_ok = requests.get(f"{p.httpfs_url}/webhdfs/v1/?op=LISTSTATUS&user.name={p.user}", timeout=3).status_code == 200
    except requests.RequestException:
        pass
    if http_ok:
        add("Data transfer path", True, "HttpFS available (no DataNode redirects)")
    else:
        bad = [k for k, v in p.host_map.items() if not tcp(v)]
        add("Data transfer path", bool(p.host_map) and not bad,
            "WebHDFS with redirect rewriting" if p.host_map and not bad else f"unreachable: {bad or 'no host map'}",
            "Publish each DataNode port (e.g. 9864) and list it in the host map, or start HttpFS (port 14000).")
    return out
