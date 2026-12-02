"""Interactive terminal command parser and executor."""
import shlex
import subprocess

from .commands import BY_ID, validate_params
from .core.errors import HdfsError
from .ecosystem import TOOLS

SHORT_COMMANDS = {
    "ls", "stat", "du", "df", "count", "head", "cat", "tail", "text", "find", "checksum", "test",
    "put", "get", "getmerge", "merge", "movefromlocal", "movetolocal", "cp", "mv", "append",
    "mkdir", "rmdir", "touch", "touchz", "rm", "concat", "truncate", "expunge",
    "chmod", "chown", "setrep", "getfacl",
    "blocks", "report", "cluster_report", "fsck", "safemode",
    "help", "clear",
}

_DIRECT_CONTAINERS = {
    "spark-submit": ("spark-master", ["/spark/bin/spark-submit"]),
    "spark-sql": ("spark-master", ["/spark/bin/spark-sql"]),
    "spark-shell": ("spark-master", ["/spark/bin/spark-shell"]),
    "kafka-topics": ("kafka", ["/opt/kafka/bin/kafka-topics.sh"]),
    "kafka-topics.sh": ("kafka", ["/opt/kafka/bin/kafka-topics.sh"]),
    "kafka-consumer-groups": ("kafka", ["/opt/kafka/bin/kafka-consumer-groups.sh"]),
    "kafka-consumer-groups.sh": ("kafka", ["/opt/kafka/bin/kafka-consumer-groups.sh"]),
    "kafka-console-consumer": ("kafka", ["/opt/kafka/bin/kafka-console-consumer.sh"]),
    "kafka-console-consumer.sh": ("kafka", ["/opt/kafka/bin/kafka-console-consumer.sh"]),
    "kafka-configs": ("kafka", ["/opt/kafka/bin/kafka-configs.sh"]),
    "kafka-configs.sh": ("kafka", ["/opt/kafka/bin/kafka-configs.sh"]),
    "airflow": ("airflow-webserver", ["airflow"]),
    "yarn": ("resourcemanager", ["yarn"]),
    "mapred": ("namenode", ["mapred"]),
    "hive": ("hive-server", ["hive"]),
    "beeline": ("hive-server", ["beeline"]),
    "hbase": ("hbase-master", ["hbase"]),
    "sqoop": ("namenode", ["sqoop"]),
    "flume-ng": ("flume", ["flume-ng"]),
    "oozie": ("oozie", ["oozie"]),
    "pig": ("namenode", ["pig"]),
    "impala-shell": ("impala", ["impala-shell"]),
    "trino": ("trino", ["trino"]),
    "presto": ("trino", ["presto"]),
    "zkcli.sh": ("zookeeper", ["zkCli.sh"]),
    "logstash": ("logstash", ["logstash"]),
    "logstash-plugin": ("logstash", ["logstash-plugin"]),
}

TOOL_TERMINAL: dict[str, dict] = {
    "HDFS": {
        "prompt": "hdfs>",
        "color": "#7ee2a8",
        "container": "namenode",
        "placeholder": "Type HDFS commands (e.g. ls /, du /user, hdfs dfs -df -h, !ls /etc/hadoop, help)…",
        "welcome": "HDFS Terminal ready. Type 'help' for built-in commands, 'hdfs ...' for Hadoop CLI, or '!<cmd>' for container shell.",
        "completions": ("hdfs", "hadoop"),
    },
    "YARN": {
        "prompt": "yarn>",
        "color": "#fbbf24",
        "container": "resourcemanager",
        "placeholder": "Type YARN commands (e.g. yarn application -list, yarn node -list, !<cmd>, help)…",
        "welcome": "YARN Terminal ready. Type 'yarn ...' commands, '/tool <name>' to switch tools, or '!<cmd>' for container shell.",
        "completions": ("yarn", "hadoop"),
    },
    "MapReduce": {
        "prompt": "mapred>",
        "color": "#fbbf24",
        "container": "namenode",
        "placeholder": "Type MapReduce commands (e.g. mapred job -list, hadoop jar ..., !<cmd>, help)…",
        "welcome": "MapReduce Terminal ready. Type 'mapred ...' or 'hadoop jar ...' commands, or '!<cmd>' for container shell.",
        "completions": ("mapred", "hadoop"),
    },
    "Hive": {
        "prompt": "hive>",
        "color": "#f59e0b",
        "container": "hive-server",
        "placeholder": "Type Hive commands (e.g. beeline -e 'SHOW DATABASES', hive -e ..., !<cmd>, help)…",
        "welcome": "Hive Terminal ready. Type 'beeline ...' / 'hive ...' commands, or '!<cmd>' for container shell.",
        "completions": ("hive", "beeline"),
    },
    "Spark": {
        "prompt": "spark>",
        "color": "#60a5fa",
        "container": "spark-master",
        "placeholder": "Type Spark commands (e.g. spark-submit ..., spark-sql -e 'SELECT 1', !ls /spark, help)…",
        "welcome": "Spark Terminal ready. Type 'spark-submit ...', 'spark-sql ...', or '!<cmd>' for spark-master shell.",
        "completions": ("spark-submit", "spark-sql", "spark-shell"),
    },
    "HBase": {
        "prompt": "hbase>",
        "color": "#f97316",
        "container": "hbase-master",
        "placeholder": "Type HBase commands (e.g. hbase shell, hbase hbck, !<cmd>, help)…",
        "welcome": "HBase Terminal ready. Type 'hbase ...' commands or '!<cmd>' for container shell.",
        "completions": ("hbase",),
    },
    "Kafka": {
        "prompt": "kafka>",
        "color": "#38bdf8",
        "container": "kafka",
        "placeholder": "Type Kafka commands (e.g. kafka-topics --bootstrap-server kafka:9092 --list, !ls /opt/kafka, help)…",
        "welcome": "Kafka Terminal ready. Type 'kafka-topics ...', 'kafka-consumer-groups ...', or '!<cmd>' for kafka shell.",
        "completions": ("kafka-topics", "kafka-consumer-groups", "kafka-console-consumer", "kafka-configs"),
    },
    "ZooKeeper": {
        "prompt": "zk>",
        "color": "#a3e635",
        "container": "zookeeper",
        "placeholder": "Type ZooKeeper commands (e.g. zkCli.sh ls /, !<cmd>, help)…",
        "welcome": "ZooKeeper Terminal ready. Type 'zkCli.sh ...' commands or '!<cmd>' for container shell.",
        "completions": ("zkCli.sh",),
    },
    "Sqoop": {
        "prompt": "sqoop>",
        "color": "#34d399",
        "container": "namenode",
        "placeholder": "Type Sqoop commands (e.g. sqoop list-databases ..., sqoop import ..., !<cmd>, help)…",
        "welcome": "Sqoop Terminal ready. Type 'sqoop ...' commands or '!<cmd>' for container shell.",
        "completions": ("sqoop",),
    },
    "Flume": {
        "prompt": "flume>",
        "color": "#2dd4bf",
        "container": "flume",
        "placeholder": "Type Flume commands (e.g. flume-ng version, !<cmd>, help)…",
        "welcome": "Flume Terminal ready. Type 'flume-ng ...' commands or '!<cmd>' for container shell.",
        "completions": ("flume-ng",),
    },
    "Oozie": {
        "prompt": "oozie>",
        "color": "#818cf8",
        "container": "oozie",
        "placeholder": "Type Oozie commands (e.g. oozie admin -status, oozie jobs, !<cmd>, help)…",
        "welcome": "Oozie Terminal ready. Type 'oozie ...' commands or '!<cmd>' for container shell.",
        "completions": ("oozie",),
    },
    "Pig": {
        "prompt": "pig>",
        "color": "#f472b6",
        "container": "namenode",
        "placeholder": "Type Pig commands (e.g. pig -version, pig script.pig, !<cmd>, help)…",
        "welcome": "Pig Terminal ready. Type 'pig ...' commands or '!<cmd>' for container shell.",
        "completions": ("pig",),
    },
    "Impala": {
        "prompt": "impala>",
        "color": "#c084fc",
        "container": "impala",
        "placeholder": "Type Impala commands (e.g. impala-shell -q 'SHOW DATABASES', !<cmd>, help)…",
        "welcome": "Impala Terminal ready. Type 'impala-shell ...' commands or '!<cmd>' for container shell.",
        "completions": ("impala-shell",),
    },
    "Presto / Trino": {
        "prompt": "trino>",
        "color": "#e879f9",
        "container": "trino",
        "placeholder": "Type Trino commands (e.g. trino --execute 'SHOW CATALOGS', !<cmd>, help)…",
        "welcome": "Presto / Trino Terminal ready. Type 'trino ...' commands or '!<cmd>' for container shell.",
        "completions": ("trino", "presto"),
    },
    "Airflow": {
        "prompt": "airflow>",
        "color": "#a78bfa",
        "container": "airflow-webserver",
        "placeholder": "Type Airflow commands (e.g. airflow dags list, airflow info, !airflow db check, help)…",
        "welcome": "Airflow Terminal ready. Type 'airflow ...' commands or '!<cmd>' for airflow-webserver shell.",
        "completions": ("airflow",),
    },
    "Ambari / Cloudera Manager": {
        "prompt": "ambari>",
        "color": "#fb7185",
        "container": "ambari",
        "placeholder": "Type Ambari / Docker commands (e.g. docker ps -a, !<cmd>, help)…",
        "welcome": "Ambari / CM Terminal ready. Type 'docker ...' or '!<cmd>' commands.",
        "completions": ("docker", "curl"),
    },
    "Elasticsearch": {
        "prompt": "es>",
        "color": "#00bfb3",
        "container": "elasticsearch",
        "placeholder": "Type Elasticsearch commands (e.g. curl -s http://localhost:9200/_cluster/health?pretty, !<cmd>, help)…",
        "welcome": "Elasticsearch Terminal ready. Type 'curl -s http://localhost:9200/...' REST calls or '!<cmd>' for elasticsearch shell.",
        "completions": ("curl",),
    },
    "Logstash": {
        "prompt": "logstash>",
        "color": "#f0a500",
        "container": "logstash",
        "placeholder": "Type Logstash commands (e.g. logstash --config.test_and_exit -f ..., curl -s http://localhost:9600/_node/stats, !<cmd>)…",
        "welcome": "Logstash Terminal ready. Type 'logstash ...', 'logstash-plugin ...', 'curl http://localhost:9600/...', or '!<cmd>'.",
        "completions": ("logstash", "logstash-plugin", "curl"),
    },
    "Other / Custom": {
        "prompt": "docker>",
        "color": "#60a5fa",
        "container": "namenode",
        "placeholder": "Type Docker or shell commands (e.g. docker ps -a, docker logs namenode, !<cmd>, help)…",
        "welcome": "Docker / Custom Terminal ready. Type 'docker ...' commands, '/tool <name>' to switch tools, or '!<cmd>' for shell.",
        "completions": ("docker",),
    },
}


def tool_terminal_spec(tool: str) -> dict:
    return TOOL_TERMINAL.get(tool) or TOOL_TERMINAL["HDFS"]


def resolve_tool(query: str) -> str | None:
    q = (query or "").strip()
    if not q:
        return None
    if q.isdigit():
        idx = int(q) - 1
        return TOOLS[idx] if 0 <= idx < len(TOOLS) else None
    ql = q.lower()
    for t in TOOLS:
        if t.lower() == ql:
            return t
    for t in TOOLS:
        if ql in t.lower():
            return t
    return None

_MUTATING_HDFS_FLAGS = {
    "-mkdir", "-rmdir", "-put", "-copyFromLocal", "-moveFromLocal", "-moveToLocal", "-rm", "-mv",
    "-cp", "-touch", "-touchz", "-chmod", "-chown", "-chgrp", "-setrep", "-setfacl",
    "-appendToFile", "-truncate", "-concat",
}

_NO_FS_CMDS = {"report", "cluster_report", "df", "fsck", "safemode", "expunge", "balancer", "snapshot", "quota"}


def help_text() -> str:
    return "\n".join([
        "Built-in HDFS commands:",
        "  ls [-R] [path]                   List directory",
        "  stat <path>                      Show file/folder metadata",
        "  du [path] | count [path] | df    Disk usage, counts/quotas, and free space",
        "  head|cat <path> [bytes]          Preview start of file (default 65536 B)",
        "  text <path> [bytes]              Read plain text or decompress .gz/.bz2/.zip",
        "  tail <path> [bytes]              Preview end of file",
        "  test <flag> <path>               Check path (-e|-d|-f|-s|-z)",
        "  find [path] [pattern]            Find files matching glob (e.g. find / *.csv)",
        "  checksum <path>                  Show HDFS file checksum",
        "  mkdir [-p] <path> | rmdir <dir>  Create folder or remove empty folder",
        "  touch|touchz <path>              Create 0-byte file or update timestamp",
        "  put [-f] <local> <remote>        Upload host file to HDFS",
        "  get <remote> <local>             Download HDFS file to host",
        "  getmerge [-nl] <src> <local>     Merge HDFS folder/files into one Host file",
        "  merge [-f] <src> <target>        Merge HDFS folder/files into one HDFS file",
        "  moveFromLocal / moveToLocal      Move file between Host and HDFS",
        "  cp [-f] <src> <dst> | mv <s> <d> Copy or move/rename within HDFS",
        "  append <remote> <text...>        Append UTF-8 text to file",
        "  rm [-r|-R] <path>                Permanently delete file or folder",
        "  chmod / chown / setrep / getfacl Permissions, owner, replication, ACLs",
        "  concat <target> <src...>         Concatenate source files into target",
        "  truncate <len> <path>            Truncate file to byte length",
        "  blocks <path>                    Inspect block locations (WebHDFS)",
        "  report | fsck | safemode | expunge  Cluster status, fsck, safe mode, trash",
        "  clear | help                     Clear terminal or show this help",
        "",
        "Container passthrough (Docker profiles):",
        "  /tool [name|number]          List or switch Hadoop Ecosystem tool",
        "  hdfs ... / hadoop ...        Run native Hadoop CLI in NameNode container",
        "  spark-submit / spark-sql ... Run Spark CLI in spark-master container",
        "  kafka-topics ...             Run Kafka CLI in kafka container",
        "  airflow ...                  Run Airflow CLI in airflow-webserver container",
        "  !<command>                   Run shell command in NameNode container",
    ])


def _tokenize(line: str) -> list[str]:
    try:
        raw = shlex.split(line, posix=False)
    except ValueError as e:
        raise HdfsError(f"Parse error: {e}", "Check for unclosed quotes.") from e
    out = []
    for tok in raw:
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ('"', "'"):
            out.append(tok[1:-1])
        else:
            out.append(tok)
    return out


def _missing_container_hint(container: str, args: list[str], stopped: bool = False) -> str:
    cmd0 = (args[0] if args else "").lower()
    parts = [
        "Open the Docker tab to start it" if stopped else "Start this service in the Docker tab",
        "or click Settings → Auto-Detect Docker to map your running containers.",
    ]
    if cmd0 in ("beeline", "hive") or "hive" in container.lower():
        parts.append("Tip: for HiveQL without a Hive container, try `spark-sql -e \"...\"` on spark-master.")
    elif cmd0 == "yarn" or "resourcemanager" in container.lower():
        parts.append("Tip: if your stack uses Spark Standalone instead of YARN, use `spark-submit` or the Spark tool.")
    return " ".join(parts)


def _exec_in_container(profile, container: str, args: list[str]) -> str:
    if not getattr(profile, "docker", False):
        raise HdfsError(
            "Raw hdfs/hadoop/ecosystem CLI & ! commands require a Docker profile.",
            "Use built-in short commands like `ls /`, `du /`, `mkdir /dir` for remote clusters.",
        )
    container = profile.resolve_container(container) if hasattr(profile, "resolve_container") else container
    try:
        r = subprocess.run(["docker", "exec", container, *args],
                           capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HdfsError(f"Failed to run docker exec: {e}", "Make sure Docker Desktop is running.") from e
    out = "\n".join(part for part in (r.stdout.strip(), r.stderr.strip()) if part)
    if r.returncode != 0:
        if "No such container" in out:
            raise HdfsError(
                f"Container '{container}' was not found.",
                _missing_container_hint(container, args, stopped=False),
            )
        if "is not running" in out:
            raise HdfsError(
                f"Container '{container}' is stopped (not running).",
                _missing_container_hint(container, args, stopped=True),
            )
        raise HdfsError(f"Command failed (exit {r.returncode}): {out}")
    return out or "(done)"


def _docker_exec(profile, args: list[str]) -> str:
    return _exec_in_container(profile, profile.namenode_container, args)


def _split_flags(args: list[str], allowed: set[str]):
    flags, pos = set(), []
    for a in args:
        if a in allowed:
            flags.add(a)
        elif a.startswith("-") and len(a) > 1 and a[1:].isalpha() and set(a[1:]) <= {f[1:] for f in allowed if len(f) == 2}:
            for ch in a[1:]:
                flags.add(f"-{ch}")
        else:
            pos.append(a)
    return flags, pos


def _need(pos, idx, usage):
    if idx >= len(pos):
        raise HdfsError(f"Missing argument. Usage: {usage}")
    return pos[idx]


def _parse_builtin(tokens: list[str]):
    cmd, args = tokens[0].lower(), tokens[1:]
    if cmd == "ls":
        fl, pos = _split_flags(args, {"-r", "-R"})
        return "ls", {"path": pos[0] if pos else "/", "recursive": bool(fl)}
    if cmd == "stat":
        return "stat", {"path": _need(args, 0, "stat <path>")}
    if cmd == "du":
        return "du", {"path": args[0] if args else "/"}
    if cmd == "df":
        _, pos = _split_flags(args, {"-h"})
        return "df", {"path": pos[0] if pos else "/"}
    if cmd == "count":
        _, pos = _split_flags(args, {"-q", "-h", "-v"})
        return "count", {"path": pos[0] if pos else "/"}
    if cmd == "text":
        path = _need(args, 0, "text <path> [max_bytes]")
        return "text", {"path": path, "max_bytes": int(args[1]) if len(args) > 1 else 262144}
    if cmd == "test":
        flag = args[0] if args and args[0].startswith("-") else "-e"
        path = _need(args, 1 if args and args[0].startswith("-") else 0, "test [-e|-d|-f|-s|-z] <path>")
        return "test_path", {"check": flag, "path": path}
    if cmd == "getmerge":
        fl, pos = _split_flags(args, {"-n", "-nl", "-s"})
        return "getmerge", {
            "src": _need(pos, 0, "getmerge [-nl] <src> <local>"),
            "local": _need(pos, 1, "getmerge [-nl] <src> <local>"),
            "add_nl": True if not fl or "-n" in fl or "-nl" in fl else False,
            "skip_empty": "-s" in fl,
        }
    if cmd == "merge":
        fl, pos = _split_flags(args, {"-f", "-n"})
        return "merge", {
            "src": _need(pos, 0, "merge [-f] <src> <target>"),
            "target": _need(pos, 1, "merge [-f] <src> <target>"),
            "overwrite": "-f" in fl,
            "add_nl": True,
            "replication": 1,
        }
    if cmd == "movefromlocal":
        fl, pos = _split_flags(args, {"-f"})
        return "move_from_local", {
            "local": _need(pos, 0, "moveFromLocal [-f] <local> <remote>"),
            "remote": _need(pos, 1, "moveFromLocal [-f] <local> <remote>"),
            "overwrite": "-f" in fl,
        }
    if cmd == "movetolocal":
        return "move_to_local", {
            "remote": _need(args, 0, "moveToLocal <remote> <local>"),
            "local": _need(args, 1, "moveToLocal <remote> <local>"),
        }
    if cmd == "rmdir":
        return "rmdir", {"path": _need(args, 0, "rmdir <path>")}
    if cmd == "expunge":
        return "expunge", {"immediate": "-immediate" in args}
    if cmd == "getfacl":
        fl, pos = _split_flags(args, {"-r", "-R"})
        return "getfacl", {"path": _need(pos, 0, "getfacl [-R] <path>"), "recursive": bool(fl)}
    if cmd in ("head", "cat"):
        path = _need(args, 0, f"{cmd} <path> [max_bytes]")
        try:
            n = int(args[1]) if len(args) > 1 else 65536
        except ValueError as e:
            raise HdfsError(f"{cmd}: invalid byte count '{args[1]}'.") from e
        return "head", {"path": path, "max_bytes": n}
    if cmd == "tail":
        path = _need(args, 0, "tail <path> [max_bytes]")
        try:
            n = int(args[1]) if len(args) > 1 else 65536
        except ValueError as e:
            raise HdfsError(f"tail: invalid byte count '{args[1]}'.") from e
        return "tail", {"path": path, "max_bytes": n}
    if cmd == "find":
        return "find", {"path": args[0] if args else "/", "pattern": args[1] if len(args) > 1 else "*"}
    if cmd == "checksum":
        return "checksum", {"path": _need(args, 0, "checksum <path>")}
    if cmd == "mkdir":
        _, pos = _split_flags(args, {"-p"})
        return "mkdir", {"path": _need(pos, 0, "mkdir [-p] <path>")}
    if cmd in ("touch", "touchz"):
        return "touch", {"path": _need(args, 0, f"{cmd} <path>")}
    if cmd == "put":
        fl, pos = _split_flags(args, {"-f"})
        return "put", {"local": _need(pos, 0, "put [-f] <local> <remote>"),
                       "remote": _need(pos, 1, "put [-f] <local> <remote>"),
                       "overwrite": "-f" in fl, "replication": 1}
    if cmd == "get":
        return "get", {"remote": _need(args, 0, "get <remote> <local>"),
                       "local": _need(args, 1, "get <remote> <local>")}
    if cmd == "cp":
        fl, pos = _split_flags(args, {"-f"})
        return "cp", {"src": _need(pos, 0, "cp [-f] <src> <dst>"),
                      "dst": _need(pos, 1, "cp [-f] <src> <dst>"),
                      "overwrite": "-f" in fl}
    if cmd == "mv":
        return "mv", {"src": _need(args, 0, "mv <src> <dst>"), "dst": _need(args, 1, "mv <src> <dst>")}
    if cmd == "append":
        remote = _need(args, 0, "append <remote> <text...>")
        text = " ".join(args[1:])
        if not text:
            raise HdfsError("Missing text. Usage: append <remote> <text...>")
        return "append", {"remote": remote, "text": text, "local": ""}
    if cmd == "rm":
        fl, pos = _split_flags(args, {"-r", "-R"})
        path = _need(pos, 0, "rm [-r] <path>")
        if path == "/":
            raise HdfsError("Refusing to delete /")
        return "rm", {"path": path, "recursive": bool(fl)}
    if cmd == "chmod":
        fl, pos = _split_flags(args, {"-r", "-R"})
        return "chmod", {"permission": _need(pos, 0, "chmod [-R] <mode> <path>"),
                         "path": _need(pos, 1, "chmod [-R] <mode> <path>"),
                         "recursive": bool(fl)}
    if cmd == "chown":
        fl, pos = _split_flags(args, {"-r", "-R"})
        spec = _need(pos, 0, "chown [-R] <owner[:group]> <path>")
        owner, _, group = spec.partition(":")
        return "chown", {"owner": owner, "group": group,
                         "path": _need(pos, 1, "chown [-R] <owner[:group]> <path>"),
                         "recursive": bool(fl)}
    if cmd == "setrep":
        fl, pos = _split_flags(args, {"-r", "-R"})
        return "setrep", {"replication": _need(pos, 0, "setrep [-R] <rep> <path>"),
                          "path": _need(pos, 1, "setrep [-R] <rep> <path>"),
                          "recursive": bool(fl)}
    if cmd == "concat":
        target = _need(args, 0, "concat <target> <src1> [src2 ...]")
        if len(args) < 2:
            raise HdfsError("Missing sources. Usage: concat <target> <src1> [src2 ...]")
        return "concat", {"target": target, "sources": ",".join(args[1:])}
    if cmd == "truncate":
        return "truncate", {"new_length": _need(args, 0, "truncate <length> <path>"),
                            "path": _need(args, 1, "truncate <length> <path>")}
    if cmd == "blocks":
        return "blocks", {"path": _need(args, 0, "blocks <path>")}
    if cmd in ("report", "cluster_report"):
        return "cluster_report", {}
    if cmd == "fsck":
        return "fsck", {"path": args[0] if args else "/"}
    if cmd == "safemode":
        return "safemode", {"action": args[0] if args else "get"}
    raise HdfsError(
        f"Unknown command '{cmd}'.",
        "Type 'help' for built-in commands, 'hdfs ...' for Hadoop CLI, or '!<cmd>' for container shell.",
    )


def run_terminal_line(line: str, fs, profile, progress_cb=None, tool: str = "HDFS") -> tuple[str, bool]:
    stripped = (line or "").strip()
    if not stripped:
        return "", False
    if stripped.lower() == "help":
        spec = tool_terminal_spec(tool)
        return f"Active tool: {tool} (prompt: {spec['prompt']})\n{spec['welcome']}\n\n" + help_text(), False
    if stripped.lower() == "/tool":
        return "Available tools:\n" + "\n".join(f"  {i}. {t}" for i, t in enumerate(TOOLS, 1)), False
    if stripped.lower().startswith("/tool ") or stripped.lower().startswith("switch to "):
        arg = stripped.split(None, 2)[2] if stripped.lower().startswith("switch to ") else stripped[6:]
        target_tool = resolve_tool(arg)
        if not target_tool:
            raise HdfsError(f"Unknown tool '{arg.strip()}'.", f"Type '/tool' to see all {len(TOOLS)} supported tools.")
        return f"Switched tool to: {target_tool}", False
    if stripped.startswith("!"):
        raw_cmd = stripped[1:].strip()
        if not raw_cmd:
            raise HdfsError("Empty shell command after '!'.")
        target_c = tool_terminal_spec(tool).get("container") or profile.namenode_container
        return _exec_in_container(profile, target_c, ["bash", "-c", raw_cmd]), False

    tokens = _tokenize(stripped)
    head = tokens[0].lower()
    if head == "curl":
        if len(tokens) < 2:
            raise HdfsError("Missing curl URL/arguments.", "Example: curl -s http://localhost:9200/_cluster/health?pretty")
        try:
            r = subprocess.run(["curl", *tokens[1:]], capture_output=True, text=True, timeout=30)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise HdfsError(f"Failed to run curl: {e}", "Ensure curl is installed and the target URL is reachable.") from e
        out = "\n".join(part for part in (r.stdout.strip(), r.stderr.strip()) if part)
        if r.returncode != 0:
            raise HdfsError(
                f"curl failed (exit {r.returncode}): {out}",
                "Verify the service is running in the Docker tab and its port is mapped.",
            )
        return out or "(done)", False
    if head == "docker":
        if len(tokens) < 2:
            raise HdfsError("Missing docker subcommand.", "Example: docker ps -a, docker start namenode, docker compose up -d")
        try:
            r = subprocess.run(["docker", *tokens[1:]], capture_output=True, text=True, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise HdfsError(f"Failed to run docker: {e}", "Make sure Docker Desktop is running.") from e
        out = "\n".join(part for part in (r.stdout.strip(), r.stderr.strip()) if part)
        if r.returncode != 0:
            raise HdfsError(f"docker failed (exit {r.returncode}): {out}")
        return out or "(done)", False
    if head in ("hdfs", "hadoop"):
        out = _docker_exec(profile, tokens)
        mutated = any(t in _MUTATING_HDFS_FLAGS for t in tokens[1:])
        return out, mutated
    if head in _DIRECT_CONTAINERS:
        container, prefix = _DIRECT_CONTAINERS[head]
        return _exec_in_container(profile, container, [*prefix, *tokens[1:]]), False

    cmd_id, params = _parse_builtin(tokens)
    if cmd_id not in _NO_FS_CMDS and fs is None:
        raise HdfsError("Not connected to HDFS.", "Click Connect first, or run `report` / `help`.")
    cmd = BY_ID[cmd_id]
    errs = validate_params(cmd, params)
    if errs:
        raise HdfsError(" ".join(errs))
    out = cmd.execute(fs, profile, params, progress_cb)
    return out, cmd.mutates_parent
