"""Connection profiles and transport selection."""
import json
import os
from dataclasses import asdict, dataclass, field

from .core import FileSystem, HttpFs, WebHdfs


_CONTAINER_TO_SERVICE = {
    "spark-master": "spark",
    "kafka": "kafka",
    "kafka-ui": "kafka-ui",
    "airflow-webserver": "airflow",
    "jupyter": "jupyter",
    "resourcemanager": "yarn",
    "hive-server": "hive",
    "hbase-master": "hbase",
    "zookeeper": "zookeeper",
    "trino": "trino",
    "httpfs": "httpfs",
    "elasticsearch": "elasticsearch",
    "logstash": "logstash",
}


@dataclass
class Profile:
    name: str = "local-docker"
    host: str = "localhost"
    port: int = 9870          # Hadoop 3 NameNode; Hadoop 2 uses 50070
    httpfs_port: int = 14000
    user: str = "root"
    transport: str = "auto"   # auto | httpfs | webhdfs
    docker: bool = True       # enables container checks
    namenode_container: str = "namenode"
    host_map: dict = field(default_factory=lambda: {"datanode:9864": "localhost:9864", "datanode2:9864": "localhost:9865"})
    services: dict = field(default_factory=dict)  # auto-discovered {service_key: {container, port, state}}

    @property
    def webhdfs_url(self):
        return f"http://{self.host}:{self.port}"

    @property
    def httpfs_url(self):
        return f"http://{self.host}:{self.httpfs_port}"

    def service_container(self, key: str, default: str = "") -> str:
        if key == "hdfs":
            return self.namenode_container or default
        entry = (self.services or {}).get(key) or {}
        return entry.get("container") or default

    def service_port(self, key: str, default: int = 0) -> int:
        if key == "hdfs":
            return int(self.port or default)
        if key == "httpfs":
            return int(self.httpfs_port or default)
        entry = (self.services or {}).get(key) or {}
        val = entry.get("port")
        return int(val) if val else int(default)

    def resolve_container(self, default_name: str) -> str:
        if default_name == "namenode":
            return self.namenode_container or default_name
        svc_key = _CONTAINER_TO_SERVICE.get(default_name)
        return self.service_container(svc_key, default_name) if svc_key else default_name


def config_path():
    return os.path.join(os.path.expanduser("~"), ".hdfs_client", "profiles.json")


def load_profiles(path=None):
    path = path or config_path()
    if not os.path.exists(path):
        return [Profile()]
    valid = set(Profile.__dataclass_fields__)
    with open(path) as f:
        return [Profile(**{k: v for k, v in p.items() if k in valid}) for p in json.load(f)]


def save_profiles(profiles, path=None):
    path = path or config_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        json.dump([asdict(p) for p in profiles], f, indent=2)


def make_transport(p):
    """auto: HttpFS if it answers, else WebHDFS with redirect rewriting."""
    if p.transport in ("auto", "httpfs"):
        t = HttpFs(p.httpfs_url, p.user, timeout=3, retries=1)
        try:
            t.json("GET", "/", "LISTSTATUS")
            t.timeout, t.retries = 30, 3
            return t
        except Exception:
            if p.transport == "httpfs":
                raise
    return WebHdfs(p.webhdfs_url, p.user, p.host_map)


def make_fs(p):
    return FileSystem(make_transport(p))
