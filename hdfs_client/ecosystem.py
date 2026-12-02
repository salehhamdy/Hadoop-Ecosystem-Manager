"""Hadoop ecosystem command catalog across 19 tools with live Docker/HTTP execution and 5-part CLI guides."""
import json
import shlex
import subprocess
from urllib.parse import quote as _urlquote

import requests

from .commands import COMMANDS, Command, Param, format_command_reference
from .core.errors import HdfsError

TOOLS: tuple[str, ...] = (
    "HDFS",
    "YARN",
    "MapReduce",
    "Hive",
    "Spark",
    "HBase",
    "Kafka",
    "ZooKeeper",
    "Sqoop",
    "Flume",
    "Oozie",
    "Pig",
    "Impala",
    "Presto / Trino",
    "Airflow",
    "Ambari / Cloudera Manager",
    "Elasticsearch",
    "Logstash",
    "Other / Custom",
)


def _q(v) -> str:
    return shlex.quote(str(v or ""))


def _exec_container(profile, container: str, args: list[str], tool_name: str, cli_preview: str) -> str:
    if not getattr(profile, "docker", False):
        raise HdfsError(
            f"Live execution for {tool_name} requires a local Docker profile.",
            f"Click 'Copy CLI' to run on your cluster:\n{cli_preview}",
        )
    container = profile.resolve_container(container) if hasattr(profile, "resolve_container") else container
    try:
        r = subprocess.run(["docker", "exec", container, *args], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired) as e:
        raise HdfsError(f"Failed to run {tool_name} in '{container}': {e}", "Make sure Docker Desktop is running.") from e
    out = "\n".join(part for part in (r.stdout.strip(), r.stderr.strip()) if part)
    if r.returncode != 0:
        if "No such container" in out or "is not running" in out:
            raise HdfsError(
                f"Container '{container}' is not running.",
                f"Start a {tool_name} container or click 'Copy CLI' to run on your cluster:\n{cli_preview}",
            )
        raise HdfsError(f"{tool_name} command failed (exit {r.returncode}): {out}")
    return out or "(done)"


def _http_exec(url: str, method: str = "GET", tool_name: str = "Elasticsearch", cli_preview: str = "") -> str:
    try:
        r = requests.request(method, url, timeout=10)
    except requests.RequestException as e:
        raise HdfsError(
            f"{tool_name} HTTP request failed: {e}",
            f"Verify {tool_name} is running (check Docker tab or Settings → Auto-Detect Docker), or run:\n{cli_preview}",
        ) from e
    body = r.text.strip()
    try:
        body = json.dumps(r.json(), indent=2)
    except ValueError:
        pass
    if r.status_code >= 400:
        raise HdfsError(f"{tool_name} returned HTTP {r.status_code}: {body or r.reason}")
    return body or f"HTTP {r.status_code} OK"


def _cmd(id: str, tool: str, category: str, label: str, description: str, params: tuple[Param, ...],
         to_cli, flags_help: str, example: str, gotchas: str, risk: str = "safe",
         container: str = "", args_fn=None, exec_fn=None) -> Command:
    if exec_fn is not None:
        def _exec(fs, profile, p, cb=None):
            return exec_fn(fs, profile, p, to_cli(p))
    elif args_fn is not None:
        def _exec(fs, profile, p, cb=None):
            return _exec_container(profile, container, args_fn(p), tool, to_cli(p))
    else:
        def _exec(fs, profile, p, cb=None):
            return (
                "Note: No local container is configured for this tool in bigdata-lab — copy and run the CLI command on your cluster.\n\n"
                + format_command_reference(ALL_BY_ID[id], p)
            )
    return Command(
        id=id, label=label, category=category, description=description, params=params,
        risk=risk, execute=_exec, to_cli=to_cli, tool=tool,
        flags_help=flags_help, example=example, gotchas=gotchas, container=container,
    )


def _spark_submit_args(p):
    args = ["/spark/bin/spark-submit", "--master", p.get("master") or "spark://spark-master:7077",
            "--deploy-mode", p.get("deploy_mode") or "client"]
    if p.get("executor_memory"):
        args += ["--executor-memory", str(p["executor_memory"])]
    if p.get("num_executors"):
        args += ["--num-executors", str(p["num_executors"])]
    args.append(str(p.get("app") or ""))
    if p.get("app_args"):
        args += shlex.split(str(p["app_args"]), posix=False)
    return args


def _kafka_consume_args(p):
    args = ["/opt/kafka/bin/kafka-console-consumer.sh",
            "--bootstrap-server", p.get("bootstrap") or "kafka:9092",
            "--topic", p.get("topic") or "events",
            "--max-messages", str(int(p.get("max_messages") or 10)),
            "--timeout-ms", "5000"]
    if p.get("from_beginning"):
        args.append("--from-beginning")
    return args


def _airflow_trigger_args(p):
    args = ["airflow", "dags", "trigger", str(p.get("dag_id") or "")]
    if str(p.get("conf") or "").strip():
        args += ["--conf", str(p["conf"]).strip()]
    return args


ECOSYSTEM_COMMANDS: list[Command] = [
    # -- Spark (live in spark-master) ----------------------------------------
    _cmd(
        "spark_submit", "Spark", "Jobs", "Submit Spark application",
        "Submit a Python or JAR Spark job to the Spark cluster.",
        (
            Param("app", "App path (.py or .jar)", "local_path", default="/opt/spark-apps/job.py"),
            Param("master", "Master URL", "text", default="spark://spark-master:7077"),
            Param("deploy_mode", "Deploy mode", "choice", default="client", choices=("client", "cluster")),
            Param("executor_memory", "Executor memory", "text", default="1G", required=False),
            Param("num_executors", "Num executors", "text", default="", required=False),
            Param("app_args", "Application arguments", "text", default="", required=False),
        ),
        lambda p: (
            f"/spark/bin/spark-submit --master {_q(p.get('master'))} --deploy-mode {p.get('deploy_mode') or 'client'} "
            + (f"--executor-memory {_q(p['executor_memory'])} " if p.get("executor_memory") else "")
            + (f"--num-executors {_q(p['num_executors'])} " if p.get("num_executors") else "")
            + f"{_q(p.get('app'))}"
            + (f" {p['app_args']}" if p.get("app_args") else "")
        ),
        "--master: cluster manager (spark://..., yarn, local[*]); --deploy-mode: client vs cluster; --packages: Maven coords.",
        "/spark/bin/spark-submit --master spark://spark-master:7077 /opt/spark-apps/wordcount.py",
        "In Spark standalone, paths inside the container must exist under /opt/spark-apps (mounted from ./spark/apps).",
        container="spark-master", args_fn=_spark_submit_args,
    ),
    _cmd(
        "spark_sql", "Spark", "SQL", "Run Spark SQL query",
        "Execute a one-shot SQL statement with Spark SQL.",
        (
            Param("query", "SQL query", "text", default="SELECT 1 AS ok"),
            Param("master", "Master URL", "text", default="spark://spark-master:7077"),
        ),
        lambda p: f"/spark/bin/spark-sql --master {_q(p.get('master'))} -e {_q(p.get('query'))}",
        "-e: inline SQL query; -f: run .sql file; --conf spark.sql.warehouse.dir=...: warehouse location.",
        "/spark/bin/spark-sql --master spark://spark-master:7077 -e 'SHOW DATABASES'",
        "Hive metastore tables require hive-site.xml or `--enable-hive-support`.",
        container="spark-master",
        args_fn=lambda p: ["/spark/bin/spark-sql", "--master", p.get("master") or "spark://spark-master:7077", "-e", p.get("query") or "SELECT 1"],
    ),
    _cmd(
        "spark_version", "Spark", "Cluster", "Show Spark version",
        "Display the Spark and Scala/Hadoop build version on spark-master.",
        (),
        lambda p: "/spark/bin/spark-submit --version",
        "--version: prints version banner to stderr without starting a SparkContext.",
        "/spark/bin/spark-submit --version",
        "Spark prints `--version` output on stderr rather than stdout.",
        container="spark-master",
        args_fn=lambda p: ["/spark/bin/spark-submit", "--version"],
    ),
    _cmd(
        "spark_shell", "Spark", "Interactive", "Launch Scala spark-shell",
        "Build the interactive Scala Spark REPL command.",
        (Param("master", "Master URL", "text", default="spark://spark-master:7077"),),
        lambda p: f"/spark/bin/spark-shell --master {_q(p.get('master'))}",
        "--master: target master; --jars: comma-separated extra JARs; --driver-memory: driver heap.",
        "docker exec -it spark-master /spark/bin/spark-shell --master spark://spark-master:7077",
        "Interactive REPLs need a TTY (`docker exec -it`), so copy and run in an external terminal.",
    ),
    _cmd(
        "pyspark_cmd", "Spark", "Interactive", "Launch PySpark REPL",
        "Build an interactive PySpark command with optional Maven packages.",
        (
            Param("master", "Master URL", "text", default="spark://spark-master:7077"),
            Param("packages", "Maven packages (optional)", "text", default="", required=False),
        ),
        lambda p: (
            f"pyspark --master {_q(p.get('master'))}"
            + (f" --packages {_q(p['packages'])}" if p.get("packages") else "")
        ),
        "--packages: download Maven artifacts (e.g. org.apache.spark:spark-sql-kafka-0-10_2.12:3.3.0).",
        "docker exec -it jupyter pyspark --master spark://spark-master:7077",
        "Use the `jupyter` container or `docker exec -it` since `pyspark` requires an interactive TTY.",
    ),

    # -- Kafka (live in kafka) -----------------------------------------------
    _cmd(
        "kafka_topics_list", "Kafka", "Topics", "List Kafka topics",
        "List all topics on the Kafka cluster.",
        (Param("bootstrap", "Bootstrap server", "text", default="kafka:9092"),),
        lambda p: f"/opt/kafka/bin/kafka-topics.sh --bootstrap-server {_q(p.get('bootstrap'))} --list",
        "--bootstrap-server: broker host:port; --exclude-internal: hide __consumer_offsets.",
        "/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --list",
        "Kafka 3.x (KRaft) no longer accepts `--zookeeper`; always use `--bootstrap-server`.",
        container="kafka",
        args_fn=lambda p: ["/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", p.get("bootstrap") or "kafka:9092", "--list"],
    ),
    _cmd(
        "kafka_topics_create", "Kafka", "Topics", "Create Kafka topic",
        "Create a new Kafka topic with the given partitions and replication factor.",
        (
            Param("topic", "Topic name", "text", default="demo-topic"),
            Param("partitions", "Partitions", "int", default=1),
            Param("replication", "Replication factor", "int", default=1),
            Param("bootstrap", "Bootstrap server", "text", default="kafka:9092"),
        ),
        lambda p: (
            f"/opt/kafka/bin/kafka-topics.sh --bootstrap-server {_q(p.get('bootstrap'))} "
            f"--create --topic {_q(p.get('topic'))} --partitions {int(p.get('partitions') or 1)} "
            f"--replication-factor {int(p.get('replication') or 1)}"
        ),
        "--if-not-exists: avoid error if topic exists; --config retention.ms=...: per-topic overrides.",
        "/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --create --topic orders --partitions 3 --replication-factor 1",
        "Replication factor cannot exceed the number of brokers (1 in bigdata-lab).",
        container="kafka",
        args_fn=lambda p: [
            "/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", p.get("bootstrap") or "kafka:9092",
            "--create", "--topic", str(p.get("topic")),
            "--partitions", str(int(p.get("partitions") or 1)),
            "--replication-factor", str(int(p.get("replication") or 1)),
        ],
    ),
    _cmd(
        "kafka_topics_describe", "Kafka", "Topics", "Describe Kafka topic",
        "Show partition leaders, replicas, ISR, and overrides for a topic.",
        (
            Param("topic", "Topic name", "text", default="demo-topic"),
            Param("bootstrap", "Bootstrap server", "text", default="kafka:9092"),
        ),
        lambda p: f"/opt/kafka/bin/kafka-topics.sh --bootstrap-server {_q(p.get('bootstrap'))} --describe --topic {_q(p.get('topic'))}",
        "--under-replicated-partitions / --unavailable-partitions find unhealthy partitions.",
        "/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --describe --topic orders",
        "Check that `Isr` matches `Replicas`; missing ISR replicas indicate broker lag or failure.",
        container="kafka",
        args_fn=lambda p: ["/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", p.get("bootstrap") or "kafka:9092", "--describe", "--topic", str(p.get("topic"))],
    ),
    _cmd(
        "kafka_topics_delete", "Kafka", "Topics", "Delete Kafka topic",
        "Permanently delete a Kafka topic and its log segments.",
        (
            Param("topic", "Topic name", "text", default=""),
            Param("bootstrap", "Bootstrap server", "text", default="kafka:9092"),
        ),
        lambda p: f"/opt/kafka/bin/kafka-topics.sh --bootstrap-server {_q(p.get('bootstrap'))} --delete --topic {_q(p.get('topic'))}",
        "--if-exists: avoid failure if topic is already gone.",
        "/opt/kafka/bin/kafka-topics.sh --bootstrap-server kafka:9092 --delete --topic old-topic",
        "Requires `delete.topic.enable=true` (enabled by default on Kafka 3.x).",
        risk="destructive", container="kafka",
        args_fn=lambda p: ["/opt/kafka/bin/kafka-topics.sh", "--bootstrap-server", p.get("bootstrap") or "kafka:9092", "--delete", "--topic", str(p.get("topic"))],
    ),
    _cmd(
        "kafka_groups_list", "Kafka", "Consumer Groups", "List consumer groups",
        "List all consumer group IDs known to the cluster.",
        (Param("bootstrap", "Bootstrap server", "text", default="kafka:9092"),),
        lambda p: f"/opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server {_q(p.get('bootstrap'))} --list",
        "--state: filter by Stable, Empty, Dead.",
        "/opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --list",
        "Only groups with committed offsets or active members appear.",
        container="kafka",
        args_fn=lambda p: ["/opt/kafka/bin/kafka-consumer-groups.sh", "--bootstrap-server", p.get("bootstrap") or "kafka:9092", "--list"],
    ),
    _cmd(
        "kafka_groups_describe", "Kafka", "Consumer Groups", "Describe consumer group lag",
        "Inspect current offset, log-end-offset, and lag per partition for a group.",
        (
            Param("group", "Group ID", "text", default=""),
            Param("bootstrap", "Bootstrap server", "text", default="kafka:9092"),
        ),
        lambda p: f"/opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server {_q(p.get('bootstrap'))} --describe --group {_q(p.get('group'))}",
        "--members / --state show consumer assignments; --reset-offsets rewinds offsets.",
        "/opt/kafka/bin/kafka-consumer-groups.sh --bootstrap-server kafka:9092 --describe --group analytics-cg",
        "Always stop consumers before running `--reset-offsets --execute`.",
        container="kafka",
        args_fn=lambda p: ["/opt/kafka/bin/kafka-consumer-groups.sh", "--bootstrap-server", p.get("bootstrap") or "kafka:9092", "--describe", "--group", str(p.get("group"))],
    ),
    _cmd(
        "kafka_consume_sample", "Kafka", "Messages", "Consume sample messages",
        "Read up to N messages from a topic (5s timeout so the GUI never hangs).",
        (
            Param("topic", "Topic name", "text", default=""),
            Param("max_messages", "Max messages", "int", default=10),
            Param("from_beginning", "From beginning", "bool", default=True, required=False),
            Param("bootstrap", "Bootstrap server", "text", default="kafka:9092"),
        ),
        lambda p: (
            f"/opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server {_q(p.get('bootstrap'))} "
            f"--topic {_q(p.get('topic'))} --max-messages {int(p.get('max_messages') or 10)} "
            f"{'--from-beginning ' if p.get('from_beginning') else ''}--timeout-ms 5000"
        ),
        "--from-beginning: read from earliest offset; --property print.key=true: show keys; --max-messages: stop after N.",
        "/opt/kafka/bin/kafka-console-consumer.sh --bootstrap-server kafka:9092 --topic orders --from-beginning --max-messages 5",
        "Always pass `--max-messages` or `--timeout-ms` in non-interactive runs so the consumer exits.",
        container="kafka", args_fn=_kafka_consume_args,
    ),
    _cmd(
        "kafka_configs_describe", "Kafka", "Topics", "Describe topic config",
        "Show dynamic broker/topic configuration overrides (e.g. retention.ms).",
        (
            Param("topic", "Topic name", "text", default=""),
            Param("bootstrap", "Bootstrap server", "text", default="kafka:9092"),
        ),
        lambda p: f"/opt/kafka/bin/kafka-configs.sh --bootstrap-server {_q(p.get('bootstrap'))} --entity-type topics --entity-name {_q(p.get('topic'))} --describe",
        "--alter --add-config k=v changes config live without broker restart.",
        "/opt/kafka/bin/kafka-configs.sh --bootstrap-server kafka:9092 --entity-type topics --entity-name orders --describe",
        "Pass `--all` to see default values alongside dynamic overrides.",
        container="kafka",
        args_fn=lambda p: [
            "/opt/kafka/bin/kafka-configs.sh", "--bootstrap-server", p.get("bootstrap") or "kafka:9092",
            "--entity-type", "topics", "--entity-name", str(p.get("topic")), "--describe",
        ],
    ),

    # -- Airflow (live in airflow-webserver) ---------------------------------
    _cmd(
        "airflow_dags_list", "Airflow", "DAGs", "List Airflow DAGs",
        "List all parsed DAGs in the Airflow metadata database.",
        (),
        lambda p: "airflow dags list",
        "-o json|yaml|table changes output format; -S subdir scans a specific folder.",
        "airflow dags list -o table",
        "New DAG files take up to `dag_dir_list_interval` seconds to appear.",
        container="airflow-webserver", args_fn=lambda p: ["airflow", "dags", "list"],
    ),
    _cmd(
        "airflow_dags_trigger", "Airflow", "DAGs", "Trigger DAG run",
        "Manually enqueue a DAG run with optional JSON `dag_run.conf`.",
        (
            Param("dag_id", "DAG ID", "text", default=""),
            Param("conf", "JSON conf (optional)", "text", default="", required=False),
        ),
        lambda p: f"airflow dags trigger {_q(p.get('dag_id'))}" + (f" --conf {_q(p['conf'])}" if str(p.get("conf") or "").strip() else ""),
        "-c/--conf: JSON dict passed to tasks; -e/--exec-date: logical execution date.",
        "airflow dags trigger etl_hdfs_to_spark --conf '{\"date\":\"2026-11-30\"}'",
        "If the DAG is paused, `trigger` creates a queued run that stays queued until unpaused.",
        risk="caution", container="airflow-webserver", args_fn=_airflow_trigger_args,
    ),
    _cmd(
        "airflow_dags_state", "Airflow", "DAGs", "Pause / unpause DAG",
        "Pause or unpause scheduling for an Airflow DAG.",
        (
            Param("action", "Action", "choice", default="unpause", choices=("unpause", "pause")),
            Param("dag_id", "DAG ID", "text", default=""),
        ),
        lambda p: f"airflow dags {p.get('action') or 'unpause'} {_q(p.get('dag_id'))}",
        "unpause enables scheduled + triggered runs; pause halts new task scheduling.",
        "airflow dags unpause etl_hdfs_to_spark",
        "Pausing a DAG does not kill tasks already running.",
        risk="caution", container="airflow-webserver",
        args_fn=lambda p: ["airflow", "dags", p.get("action") or "unpause", str(p.get("dag_id"))],
    ),
    _cmd(
        "airflow_tasks_list", "Airflow", "DAGs", "List tasks in DAG",
        "Show all task IDs (and tree structure) defined in a DAG.",
        (Param("dag_id", "DAG ID", "text", default=""),),
        lambda p: f"airflow tasks list {_q(p.get('dag_id'))}",
        "-t/--tree displays upstream/downstream dependency hierarchy.",
        "airflow tasks list etl_hdfs_to_spark --tree",
        "Use `airflow tasks test <dag> <task> <date>` to debug one task locally without DB state.",
        container="airflow-webserver",
        args_fn=lambda p: ["airflow", "tasks", "list", str(p.get("dag_id"))],
    ),
    _cmd(
        "airflow_runs_list", "Airflow", "Runs", "List DAG runs",
        "Show recent execution runs and states for a DAG.",
        (Param("dag_id", "DAG ID", "text", default=""),),
        lambda p: f"airflow dags list-runs -d {_q(p.get('dag_id'))}",
        "-d/--dag-id filters by DAG; --state filters running/failed/success.",
        "airflow dags list-runs -d etl_hdfs_to_spark",
        "Use `--no-backfill` if you only want scheduled/manual runs.",
        container="airflow-webserver",
        args_fn=lambda p: ["airflow", "dags", "list-runs", "-d", str(p.get("dag_id"))],
    ),
    _cmd(
        "airflow_db_check", "Airflow", "Admin", "Check Airflow DB",
        "Verify connectivity to Airflow's Postgres metadata database.",
        (),
        lambda p: "airflow db check",
        "Exits 0 if Postgres accepts queries and schema is reachable.",
        "airflow db check",
        "Run `airflow db migrate` after Airflow upgrades.",
        container="airflow-webserver", args_fn=lambda p: ["airflow", "db", "check"],
    ),
    _cmd(
        "airflow_info", "Airflow", "Admin", "Airflow environment info",
        "Display Airflow version, executor, SQLAlchemy URI, and paths.",
        (),
        lambda p: "airflow info",
        "--anonymize redacts passwords/hosts when sharing bug reports.",
        "airflow info --anonymize",
        "Safe read-only diagnostic command.",
        container="airflow-webserver", args_fn=lambda p: ["airflow", "info"],
    ),

    # -- YARN ----------------------------------------------------------------
    _cmd(
        "yarn_app_list", "YARN", "Applications", "List YARN applications",
        "List running or finished YARN applications by state.",
        (Param("state", "App states", "choice", default="RUNNING", choices=("RUNNING", "ALL", "FINISHED", "FAILED", "KILLED")),),
        lambda p: f"yarn application -list -appStates {p.get('state') or 'RUNNING'}",
        "-appStates: RUNNING, ACCEPTED, FINISHED, FAILED, KILLED, ALL; -appTypes: SPARK, MAPREDUCE.",
        "yarn application -list -appStates RUNNING -appTypes SPARK",
        "Without `-appStates ALL`, finished apps are hidden.",
    ),
    _cmd(
        "yarn_app_status", "YARN", "Applications", "Get application status",
        "Show tracking URL, state, user, queue, and resource usage for an application.",
        (Param("app_id", "Application ID", "text", default="application_0000_0001"),),
        lambda p: f"yarn application -status {_q(p.get('app_id'))}",
        "-status prints progress, diagnostics, and ApplicationMaster RPC info.",
        "yarn application -status application_1700000000_0001",
        "Use `yarn application -movetoqueue <id> -queue <q>` to move a running app.",
    ),
    _cmd(
        "yarn_app_kill", "YARN", "Applications", "Kill YARN application",
        "Forcefully terminate a running YARN application.",
        (Param("app_id", "Application ID", "text", default="application_0000_0001"),),
        lambda p: f"yarn application -kill {_q(p.get('app_id'))}",
        "-kill sends SIGTERM/SIGKILL via ResourceManager to the ApplicationMaster.",
        "yarn application -kill application_1700000000_0001",
        "Killed apps lose uncommitted outputs unless checkpointed.",
        risk="destructive",
    ),
    _cmd(
        "yarn_logs", "YARN", "Logs", "Fetch aggregated YARN logs",
        "Download aggregated stdout/stderr logs for a finished or running app.",
        (
            Param("app_id", "Application ID", "text", default="application_0000_0001"),
            Param("container_id", "Container ID (optional)", "text", default="", required=False),
        ),
        lambda p: (
            f"yarn logs -applicationId {_q(p.get('app_id'))}"
            + (f" -containerId {_q(p['container_id'])}" if p.get("container_id") else "")
        ),
        "-log_files stderr|stdout filters log types; -am -1 fetches only the ApplicationMaster log.",
        "yarn logs -applicationId application_1700000000_0001 -log_files stderr",
        "Requires `yarn.log-aggregation-enable=true` in `yarn-site.xml`.",
    ),
    _cmd(
        "yarn_node_list", "YARN", "Cluster", "List YARN NodeManagers",
        "Show active, unhealthy, or decommissioned YARN worker nodes.",
        (Param("all_nodes", "Include inactive nodes", "bool", default=False, required=False),),
        lambda p: f"yarn node -list {'-all' if p.get('all_nodes') else ''}".strip(),
        "-all shows LOST/UNHEALTHY/DECOMMISSIONED nodes; -states filters specific states.",
        "yarn node -list -all",
        "Pair with `yarn node -status <nodeId>` to check memory/vcore headroom.",
    ),
    _cmd(
        "yarn_queue_status", "YARN", "Cluster", "Inspect YARN queue status",
        "Show capacity, used capacity, and max capacity for a scheduler queue.",
        (Param("queue", "Queue name", "text", default="default"),),
        lambda p: f"yarn queue -status {_q(p.get('queue'))}",
        "-status displays current load and preemption settings.",
        "yarn queue -status root.default",
        "CapacityScheduler often requires the `root.` prefix depending on Hadoop version.",
    ),

    # -- MapReduce -----------------------------------------------------------
    _cmd(
        "mr_jar", "MapReduce", "Jobs", "Run MapReduce JAR",
        "Submit a compiled MapReduce JAR job via `hadoop jar`.",
        (
            Param("jar", "JAR file", "local_path", default="hadoop-mapreduce-examples.jar"),
            Param("main_class", "Main class", "text", default="wordcount"),
            Param("input_path", "Input path (HDFS)", "hdfs_path", default="/input"),
            Param("output_path", "Output path (HDFS)", "hdfs_path", default="/output"),
        ),
        lambda p: (
            f"hadoop jar {_q(p.get('jar'))} {p.get('main_class')} "
            + (
                f"{_q(p.get('input_path'))} {_q(p.get('output_path'))}"
                if (p.get("input_path") or p.get("output_path"))
                else str(p.get("args") or "/input /output")
            )
        ),
        "`-D mapreduce.job.reduces=N` overrides reducer count; `-libjars` ships extra JARs.",
        "hadoop jar $HADOOP_HOME/share/hadoop/mapreduce/hadoop-mapreduce-examples-*.jar wordcount /in /out",
        "Output HDFS directory must NOT exist beforehand or the job fails with FileAlreadyExistsException.",
    ),
    _cmd(
        "mr_job_list", "MapReduce", "Jobs", "List MapReduce jobs",
        "List running or historical MapReduce jobs.",
        (Param("all_jobs", "Include completed jobs", "bool", default=False, required=False),),
        lambda p: f"mapred job -list {'all' if p.get('all_jobs') else ''}".strip(),
        "`all` returns completed/failed jobs as well as currently running ones.",
        "mapred job -list all",
        "Prefer `yarn application -list -appTypes MAPREDUCE` on modern YARN clusters.",
    ),
    _cmd(
        "mr_job_status", "MapReduce", "Jobs", "MapReduce job status",
        "Inspect map/reduce progress and counters for a MapReduce job ID.",
        (Param("job_id", "Job ID", "text", default="job_0000_0001"),),
        lambda p: f"mapred job -status {_q(p.get('job_id'))}",
        "-history prints detailed task timing and counters after completion.",
        "mapred job -status job_1700000000_0001",
        "Needs MapReduce JobHistory Server running for completed jobs.",
    ),
    _cmd(
        "mr_job_kill", "MapReduce", "Jobs", "Kill MapReduce job",
        "Terminate a running MapReduce job.",
        (Param("job_id", "Job ID", "text", default="job_0000_0001"),),
        lambda p: f"mapred job -kill {_q(p.get('job_id'))}",
        "-kill-task / -fail-task target a single task attempt.",
        "mapred job -kill job_1700000000_0001",
        "For new workloads, prefer Spark over raw MapReduce.",
        risk="destructive",
    ),

    # -- Hive ----------------------------------------------------------------
    _cmd(
        "hive_beeline_query", "Hive", "SQL", "Run query via Beeline",
        "Connect to HiveServer2 over JDBC using Beeline (recommended modern Hive CLI).",
        (
            Param("jdbc", "JDBC URL", "text", default="jdbc:hive2://localhost:10000/default"),
            Param("user", "User", "text", default="hive"),
            Param("query", "HiveQL query", "text", default="SHOW TABLES;"),
        ),
        lambda p: f"beeline -u {_q(p.get('jdbc'))} -n {_q(p.get('user'))} -e {_q(p.get('query'))}",
        "-u: HiveServer2 JDBC URL; -n: username; -e: inline query; --outputformat=csv2: clean CSV output.",
        "beeline -u 'jdbc:hive2://hiveserver2:10000/default' -n hive -e 'SELECT count(*) FROM events;'",
        "Beeline replaces the deprecated `hive` CLI; quote the JDBC URL when it contains `;auth=...`.",
    ),
    _cmd(
        "hive_beeline_file", "Hive", "SQL", "Run .hql script via Beeline",
        "Execute a `.hql` script file with `--hivevar` substitutions.",
        (
            Param("jdbc", "JDBC URL", "text", default="jdbc:hive2://localhost:10000/default"),
            Param("file", "Script path (.hql)", "local_path", default="transform.hql"),
            Param("hivevar", "hivevar (k=v, optional)", "text", default="", required=False),
        ),
        lambda p: (
            f"beeline -u {_q(p.get('jdbc'))} -f {_q(p.get('file'))}"
            + (f" --hivevar {p['hivevar']}" if str(p.get("hivevar") or "").strip() else "")
        ),
        "-f: SQL file; --hivevar k=v: pass `${hivevar:k}` parameters.",
        "beeline -u 'jdbc:hive2://localhost:10000/default' -f etl.hql --hivevar dt=2026-11-30",
        "Use `SET hive.execution.engine=tez;` or Spark instead of legacy MR.",
    ),
    _cmd(
        "hive_cli_query", "Hive", "Legacy", "Run legacy hive -e",
        "Run a query using the legacy direct-metastore `hive` CLI.",
        (Param("query", "HiveQL query", "text", default="SHOW DATABASES;"),),
        lambda p: f"hive -e {_q(p.get('query'))}",
        "-S: silent mode (suppresses progress logs); -f: file; --hiveconf k=v: config override.",
        "hive -S -e 'SHOW TABLES' > tables.txt",
        "Legacy `hive` CLI bypasses HiveServer2 authorization/Ranger; prefer `beeline`.",
    ),
    _cmd(
        "hive_msck_repair", "Hive", "Maintenance", "Repair Hive table partitions",
        "Discover new HDFS partition directories and register them in the Hive Metastore.",
        (
            Param("jdbc", "JDBC URL", "text", default="jdbc:hive2://localhost:10000/default"),
            Param("table", "Table name", "text", default="events"),
        ),
        lambda p: f"beeline -u {_q(p.get('jdbc'))} -e {_q('MSCK REPAIR TABLE ' + str(p.get('table')) + ';')}",
        "SYNC PARTITIONS (Hive 3+/Spark) also drops deleted partitions.",
        "beeline -u 'jdbc:hive2://localhost:10000' -e 'MSCK REPAIR TABLE raw.events;'",
        "Slow on tables with 100k+ partitions; prefer `ALTER TABLE ... ADD PARTITION` in pipelines.",
    ),

    # -- HBase ---------------------------------------------------------------
    _cmd(
        "hbase_list", "HBase", "Tables", "List HBase tables",
        "List all tables via `hbase shell` non-interactively.",
        (),
        lambda p: "echo \"list\" | hbase shell -n",
        "-n/--noninteractive: exits immediately with non-zero status on error.",
        "echo \"list\" | hbase shell -n",
        "HBase shell uses Ruby syntax; quote table and column names.",
    ),
    _cmd(
        "hbase_scan", "HBase", "Data", "Scan HBase table",
        "Read up to N rows from an HBase table.",
        (
            Param("table", "Table name", "text", default="events"),
            Param("limit", "Row limit", "int", default=10),
        ),
        lambda p: f"echo \"scan '{p.get('table')}', {{LIMIT => {int(p.get('limit') or 10)}}}\" | hbase shell -n",
        "STARTROW / STOPROW restrict key range; COLUMNS => ['cf:col'] projects columns.",
        "echo \"scan 'users', {LIMIT => 5, STARTROW => 'u_100'}\" | hbase shell -n",
        "Never run unbounded `scan` on large production tables without `LIMIT` or `STARTROW`.",
    ),
    _cmd(
        "hbase_describe", "HBase", "Tables", "Describe HBase table",
        "Inspect column families, compression, TTL, and bloom filters.",
        (Param("table", "Table name", "text", default="events"),),
        lambda p: f"echo \"describe '{p.get('table')}'\" | hbase shell -n",
        "Shows `COMPRESSION`, `VERSIONS`, `TTL`, and `BLOCKCACHE` per column family.",
        "echo \"describe 'events'\" | hbase shell -n",
        "Use SNAPPY or ZSTD compression and ROW bloom filters on read-heavy tables.",
    ),
    _cmd(
        "hbase_put", "HBase", "Data", "Put cell into HBase",
        "Write or overwrite a single cell (`table`, `row`, `cf:col`, `value`).",
        (
            Param("table", "Table name", "text", default="events"),
            Param("row", "Row key", "text", default="row1"),
            Param("column", "Column (cf:qual)", "text", default="cf:val"),
            Param("value", "Cell value", "text", default="hello"),
        ),
        lambda p: f"echo \"put '{p.get('table')}', '{p.get('row')}', '{p.get('column')}', '{p.get('value')}'\" | hbase shell -n",
        "Optional 5th argument sets explicit epoch timestamp in milliseconds.",
        "echo \"put 'users', 'u1', 'profile:name', 'Alice'\" | hbase shell -n",
        "For bulk loads into HBase, generate HFiles with Spark/MR (`HFileOutputFormat2`) instead of looping `put`.",
        risk="caution",
    ),
    _cmd(
        "hbase_hbck", "HBase", "Admin", "Check HBase consistency (hbck)",
        "Inspect region assignments and HDFS/meta consistency.",
        (),
        lambda p: "hbase hbck",
        "On HBase 2.x use `hbase hbck -j hbase-hbck2.jar ...` for repair actions.",
        "hbase hbck",
        "Legacy HBase 1.x repair flags (`-fixAssignments`) were removed in HBase 2.x.",
    ),

    # -- ZooKeeper -----------------------------------------------------------
    _cmd(
        "zk_ls", "ZooKeeper", "ZNodes", "List ZooKeeper znodes",
        "List child znodes under a path via `zkCli.sh`.",
        (
            Param("server", "ZK ensemble", "text", default="localhost:2181"),
            Param("path", "ZNode path", "text", default="/"),
        ),
        lambda p: f"zkCli.sh -server {_q(p.get('server'))} ls {_q(p.get('path') or '/')}",
        "-s: also print stat metadata (czxid, mtime, numChildren).",
        "zkCli.sh -server zk1:2181 ls /hbase/rs",
        "Wrap `echo 'ls /' | zkCli.sh -server ...` in older ZK 3.4 where positional commands are unsupported.",
    ),
    _cmd(
        "zk_get", "ZooKeeper", "ZNodes", "Get znode value",
        "Read the payload and stat metadata of a znode.",
        (
            Param("server", "ZK ensemble", "text", default="localhost:2181"),
            Param("path", "ZNode path", "text", default="/zookeeper/config"),
        ),
        lambda p: f"zkCli.sh -server {_q(p.get('server'))} get -s {_q(p.get('path'))}",
        "-s: include version, ephemeralOwner, and dataLength.",
        "zkCli.sh -server zk1:2181 get -s /hadoop-ha/mycluster/ActiveBreadCrumb",
        "Useful for checking active NameNode/ResourceManager HA locks.",
    ),
    _cmd(
        "zk_create", "ZooKeeper", "ZNodes", "Create znode",
        "Create a persistent (or sequential/ephemeral) znode.",
        (
            Param("server", "ZK ensemble", "text", default="localhost:2181"),
            Param("path", "ZNode path", "text", default="/test-node"),
            Param("data", "Value", "text", default="ok", required=False),
        ),
        lambda p: f"zkCli.sh -server {_q(p.get('server'))} create {_q(p.get('path'))} {_q(p.get('data'))}",
        "-e: ephemeral (deleted on disconnect); -s: sequential.",
        "zkCli.sh -server zk1:2181 create /app/flag ready",
        "Parent znodes must exist first (no automatic `-p`).",
        risk="caution",
    ),
    _cmd(
        "zk_stat", "ZooKeeper", "Cluster", "ZooKeeper 4-letter word check",
        "Query ZooKeeper server mode, latency, and connections using `ruok`/`stat`.",
        (
            Param("host", "ZK host", "text", default="localhost"),
            Param("port", "ZK port", "int", default=2181),
        ),
        lambda p: f"echo stat | nc {_q(p.get('host'))} {int(p.get('port') or 2181)}",
        "`ruok` returns `imok`; `mntr` emits Prometheus/monitoring key-values.",
        "echo mntr | nc zk1 2181",
        "ZooKeeper 3.5+ requires `4lw.commands.whitelist=stat,ruok,mntr` in `zoo.cfg`.",
    ),

    # -- Sqoop ---------------------------------------------------------------
    _cmd(
        "sqoop_import", "Sqoop", "Ingest", "Import RDBMS table to HDFS/Hive",
        "Parallel JDBC import from MySQL/Postgres/Oracle into HDFS (Parquet/Avro/Text).",
        (
            Param("connect", "JDBC connect URL", "text", default="jdbc:mysql://db:3306/app"),
            Param("user", "DB user", "text", default="readonly"),
            Param("table", "Source table", "text", default="orders"),
            Param("target_dir", "HDFS target dir", "hdfs_path", default="/user/root/orders"),
            Param("mappers", "Num mappers", "int", default=4),
        ),
        lambda p: (
            f"sqoop import --connect {_q(p.get('connect'))} --username {_q(p.get('user'))} -P "
            f"--table {_q(p.get('table'))} --target-dir {_q(p.get('target_dir'))} "
            f"-m {int(p.get('mappers') or 4)} --as-parquetfile"
        ),
        "-P: prompt password (never hardcode); -m: parallel mappers; --split-by: numeric split key; --as-parquetfile.",
        "sqoop import --connect jdbc:postgresql://pg:5432/db --username etl -P --table sales --target-dir /data/sales -m 4 --as-parquetfile",
        "Tables without a primary key need `--split-by <col>` or `-m 1`. Note: Apache Sqoop is retired; consider Spark JDBC for new pipelines.",
    ),
    _cmd(
        "sqoop_export", "Sqoop", "Export", "Export HDFS data to RDBMS",
        "Export delimited HDFS files back into an RDBMS table.",
        (
            Param("connect", "JDBC connect URL", "text", default="jdbc:mysql://db:3306/app"),
            Param("user", "DB user", "text", default="etl"),
            Param("table", "Target table", "text", default="orders_summary"),
            Param("export_dir", "HDFS export dir", "hdfs_path", default="/user/root/out"),
        ),
        lambda p: (
            f"sqoop export --connect {_q(p.get('connect'))} --username {_q(p.get('user'))} -P "
            f"--table {_q(p.get('table'))} --export-dir {_q(p.get('export_dir'))} --batch"
        ),
        "--batch: group inserts; --staging-table: atomic load; --update-key: upsert mode.",
        "sqoop export --connect jdbc:mysql://db:3306/app --username etl -P --table kpi --export-dir /out/kpi --staging-table kpi_stage",
        "Target table must already exist in the RDBMS and match column order/types.",
        risk="caution",
    ),
    _cmd(
        "sqoop_list_tables", "Sqoop", "Inspect", "List RDBMS tables",
        "Verify JDBC connectivity and list accessible tables.",
        (
            Param("connect", "JDBC connect URL", "text", default="jdbc:mysql://db:3306/app"),
            Param("user", "DB user", "text", default="readonly"),
        ),
        lambda p: f"sqoop list-tables --connect {_q(p.get('connect'))} --username {_q(p.get('user'))} -P",
        "--password-file hdfs:///secrets/db.pass avoids interactive prompt in Oozie/Airflow.",
        "sqoop list-tables --connect jdbc:mysql://mysql:3306/retail --username root -P",
        "Ensure the vendor JDBC driver JAR is placed in `$SQOOP_HOME/lib`.",
    ),
    _cmd(
        "sqoop_eval", "Sqoop", "Inspect", "Run SQL check via Sqoop",
        "Run a quick test SQL query against the source database before importing.",
        (
            Param("connect", "JDBC connect URL", "text", default="jdbc:mysql://db:3306/app"),
            Param("user", "DB user", "text", default="readonly"),
            Param("query", "SQL query", "text", default="SELECT COUNT(*) FROM orders"),
        ),
        lambda p: f"sqoop eval --connect {_q(p.get('connect'))} --username {_q(p.get('user'))} -P --query {_q(p.get('query'))}",
        "--query for SELECT; --e for DDL/DML.",
        "sqoop eval --connect jdbc:mysql://mysql:3306/retail --username etl -P --query 'SELECT MIN(id), MAX(id) FROM orders'",
        "Use only for quick ad-hoc checks; not meant for large result sets.",
    ),

    # -- Flume ---------------------------------------------------------------
    _cmd(
        "flume_agent", "Flume", "Agent", "Start Flume agent",
        "Launch an Apache Flume ingestion agent from a properties config file.",
        (
            Param("name", "Agent name", "text", default="a1"),
            Param("conf_dir", "Config directory", "local_path", default="/etc/flume/conf"),
            Param("conf_file", "Config file", "local_path", default="/etc/flume/conf/flume.conf"),
        ),
        lambda p: f"flume-ng agent --name {_q(p.get('name'))} --conf {_q(p.get('conf_dir'))} --conf-file {_q(p.get('conf_file'))} -Dflume.root.logger=INFO,console",
        "--name must match the agent prefix in `flume.conf`; `-Dflume.monitoring.type=http` exposes metrics.",
        "flume-ng agent --name a1 --conf conf --conf-file conf/hdfs-sink.conf -Dflume.root.logger=INFO,console",
        "Use `file` channel instead of `memory` channel when data loss on agent restart is unacceptable.",
    ),
    _cmd(
        "flume_avro_client", "Flume", "Test", "Send test file to Flume Avro source",
        "Stream a local file into a running Flume Avro source to verify sink delivery.",
        (
            Param("host", "Avro host", "text", default="localhost"),
            Param("port", "Avro port", "int", default=44444),
            Param("file", "Input file", "local_path", default="/var/log/test.log"),
        ),
        lambda p: f"flume-ng avro-client -H {_q(p.get('host'))} -p {int(p.get('port') or 44444)} -F {_q(p.get('file'))}",
        "-H host; -p port; -F file to stream.",
        "flume-ng avro-client -H flume-host -p 44444 -F ./sample.log",
        "For high-throughput streaming pipelines, Kafka + Spark Structured Streaming is generally preferred over Flume.",
    ),

    # -- Oozie ---------------------------------------------------------------
    _cmd(
        "oozie_job_run", "Oozie", "Workflows", "Submit & run Oozie workflow",
        "Submit and start an Oozie workflow/coordinator from `job.properties`.",
        (
            Param("oozie_url", "Oozie URL", "text", default="http://localhost:11000/oozie"),
            Param("config", "job.properties path", "local_path", default="job.properties"),
        ),
        lambda p: f"oozie job -oozie {_q(p.get('oozie_url'))} -config {_q(p.get('config'))} -run",
        "-run combines `-submit` + `-start`; `-dryrun` validates XML without executing.",
        "oozie job -oozie http://oozie:11000/oozie -config ./etl/job.properties -run",
        "Remember `oozie.wf.application.path` inside `job.properties` points to an HDFS path, not local disk.",
    ),
    _cmd(
        "oozie_job_info", "Oozie", "Workflows", "Inspect Oozie job status",
        "Show workflow actions, external IDs, and error codes for an Oozie job.",
        (
            Param("oozie_url", "Oozie URL", "text", default="http://localhost:11000/oozie"),
            Param("job_id", "Job ID", "text", default="0000001-261130-oozie-W"),
        ),
        lambda p: f"oozie job -oozie {_q(p.get('oozie_url'))} -info {_q(p.get('job_id'))}",
        "-log prints server-side workflow log; -definition prints workflow XML.",
        "oozie job -oozie http://oozie:11000/oozie -info 0000001-261130-oozie-W",
        "Check `External ID` to trace the underlying YARN/Spark/MR job.",
    ),
    _cmd(
        "oozie_job_kill", "Oozie", "Workflows", "Kill Oozie job",
        "Kill a running Oozie workflow, coordinator, or bundle.",
        (
            Param("oozie_url", "Oozie URL", "text", default="http://localhost:11000/oozie"),
            Param("job_id", "Job ID", "text", default="0000001-261130-oozie-W"),
        ),
        lambda p: f"oozie job -oozie {_q(p.get('oozie_url'))} -kill {_q(p.get('job_id'))}",
        "-suspend pauses without killing; -resume continues.",
        "oozie job -oozie http://oozie:11000/oozie -kill 0000001-261130-oozie-W",
        "For new scheduling on Hadoop/Spark, Airflow is usually preferred over Oozie.",
        risk="destructive",
    ),
    _cmd(
        "oozie_jobs_list", "Oozie", "Workflows", "List Oozie jobs",
        "List recent workflows or coordinators filtered by status.",
        (
            Param("oozie_url", "Oozie URL", "text", default="http://localhost:11000/oozie"),
            Param("jobtype", "Job type", "choice", default="wf", choices=("wf", "coord", "bundle")),
            Param("filter", "Filter (e.g. status=RUNNING)", "text", default="status=RUNNING", required=False),
        ),
        lambda p: (
            f"oozie jobs -oozie {_q(p.get('oozie_url'))} -jobtype {p.get('jobtype') or 'wf'}"
            + (f" -filter {_q(p['filter'])}" if p.get("filter") else "")
        ),
        "-len N controls page size; -filter supports user=..., name=..., status=....",
        "oozie jobs -oozie http://oozie:11000/oozie -jobtype wf -filter 'status=FAILED' -len 20",
        "Case-sensitive status values: RUNNING, SUCCEEDED, FAILED, KILLED.",
    ),

    # -- Pig -----------------------------------------------------------------
    _cmd(
        "pig_run_file", "Pig", "Scripts", "Run Pig Latin script",
        "Execute a `.pig` script on MapReduce/Tez or in local mode.",
        (
            Param("mode", "Execution mode", "choice", default="mapreduce", choices=("mapreduce", "tez", "local")),
            Param("script", "Script path (.pig)", "local_path", default="transform.pig"),
            Param("param", "Parameter (-param k=v)", "text", default="", required=False),
        ),
        lambda p: (
            f"pig -x {p.get('mode') or 'mapreduce'} "
            + (f"-param {p['param']} " if str(p.get("param") or "").strip() else "")
            + _q(p.get("script"))
        ),
        "-x: mapreduce | tez | local; -param k=v: substitute `$k`; -c: syntax check only.",
        "pig -x tez -param input=/raw/events transform.pig",
        "Pig is legacy; prefer Spark SQL / PySpark or Hive for new batch transformations.",
    ),
    _cmd(
        "pig_exec_inline", "Pig", "Scripts", "Run inline Pig statement",
        "Execute a one-line Pig Latin expression via `-e`.",
        (
            Param("mode", "Execution mode", "choice", default="local", choices=("local", "mapreduce", "tez")),
            Param("expr", "Pig expression", "text", default="fs -ls /"),
        ),
        lambda p: f"pig -x {p.get('mode') or 'local'} -e {_q(p.get('expr'))}",
        "-e runs inline statements without creating a `.pig` file.",
        "pig -x mapreduce -e \"A = LOAD '/data/in.tsv'; DUMP A;\"",
        "Use `ILLUSTRATE` in Grunt shell to sample intermediate schemas cheaply.",
    ),
    _cmd(
        "pig_check_syntax", "Pig", "Scripts", "Check Pig script syntax",
        "Parse and validate a `.pig` script without submitting a cluster job.",
        (Param("script", "Script path (.pig)", "local_path", default="transform.pig"),),
        lambda p: f"pig -c {_q(p.get('script'))}",
        "-c/--check validates syntax and parameter substitution.",
        "pig -c -param dt=2026-11-30 transform.pig",
        "Still resolves `REGISTER` JAR paths at check time.",
    ),

    # -- Impala --------------------------------------------------------------
    _cmd(
        "impala_query", "Impala", "SQL", "Run Impala SQL query",
        "Execute a low-latency analytic query via `impala-shell`.",
        (
            Param("host", "Impala daemon host:port", "text", default="localhost:21000"),
            Param("query", "SQL query", "text", default="SHOW TABLES;"),
            Param("delimited", "CSV/delimited output", "bool", default=False, required=False),
        ),
        lambda p: (
            f"impala-shell -i {_q(p.get('host'))} "
            + ("-B --output_delimiter=',' " if p.get("delimited") else "")
            + f"-q {_q(p.get('query'))}"
        ),
        "-i: impalad host; -q: inline SQL; -B: raw delimited mode (great for scripts); --ssl / -k: TLS & Kerberos.",
        "impala-shell -i impalad1:21000 -B --output_delimiter=',' -q 'SELECT count(*) FROM events' -o out.csv",
        "Impala caches Hive Metastore metadata; run `INVALIDATE METADATA` after external Spark/Hive writes.",
    ),
    _cmd(
        "impala_file", "Impala", "SQL", "Run .sql file via impala-shell",
        "Execute a SQL script file with `--var` variable substitution.",
        (
            Param("host", "Impala daemon host:port", "text", default="localhost:21000"),
            Param("file", "SQL file", "local_path", default="query.sql"),
            Param("var", "Variable (--var=k=v, optional)", "text", default="", required=False),
        ),
        lambda p: (
            f"impala-shell -i {_q(p.get('host'))} -f {_q(p.get('file'))}"
            + (f" --var={p['var']}" if str(p.get("var") or "").strip() else "")
        ),
        "-f: SQL file; --var=k=v sets `${var:k}` placeholders.",
        "impala-shell -i impalad1:21000 -f report.sql --var=dt=2026-11-30",
        "Use Parquet + Snappy for best Impala scan performance.",
    ),
    _cmd(
        "impala_invalidate", "Impala", "Maintenance", "Refresh / invalidate Impala metadata",
        "Sync Impala's catalog cache with HDFS/Hive Metastore changes.",
        (
            Param("host", "Impala daemon host:port", "text", default="localhost:21000"),
            Param("table", "Table (blank = global)", "text", default="events", required=False),
        ),
        lambda p: (
            f"impala-shell -i {_q(p.get('host'))} -q "
            + _q(f"REFRESH {p['table']};" if str(p.get("table") or "").strip() else "INVALIDATE METADATA;")
        ),
        "`REFRESH <table>` incrementally loads new files; global `INVALIDATE METADATA` reloads the entire catalog.",
        "impala-shell -i impalad1:21000 -q 'REFRESH default.events;'",
        "Avoid global `INVALIDATE METADATA` on large clusters — prefer per-table `REFRESH`.",
        risk="caution",
    ),

    # -- Presto / Trino ------------------------------------------------------
    _cmd(
        "trino_query", "Presto / Trino", "SQL", "Run Trino / Presto SQL query",
        "Execute a federated SQL query using the `trino` CLI.",
        (
            Param("server", "Coordinator URL", "text", default="http://localhost:8080"),
            Param("catalog", "Catalog", "text", default="hive"),
            Param("schema", "Schema", "text", default="default"),
            Param("query", "SQL query", "text", default="SHOW TABLES"),
        ),
        lambda p: (
            f"trino --server {_q(p.get('server'))} --catalog {_q(p.get('catalog'))} "
            f"--schema {_q(p.get('schema'))} --execute {_q(p.get('query'))}"
        ),
        "--execute: inline SQL; --output-format CSV|JSON|TSV; --user: acting user.",
        "trino --server http://trino:8080 --catalog hive --schema default --output-format CSV_HEADER --execute 'SELECT * FROM events LIMIT 10'",
        "Do NOT put a trailing `;` inside `--execute` for a single statement in older Presto/Trino versions.",
    ),
    _cmd(
        "trino_file", "Presto / Trino", "SQL", "Run SQL file via Trino CLI",
        "Run a `.sql` script file against a Trino/Presto coordinator.",
        (
            Param("server", "Coordinator URL", "text", default="http://localhost:8080"),
            Param("catalog", "Catalog", "text", default="hive"),
            Param("file", "SQL file", "local_path", default="query.sql"),
        ),
        lambda p: f"trino --server {_q(p.get('server'))} --catalog {_q(p.get('catalog'))} --file {_q(p.get('file'))}",
        "--file executes statements from disk; --progress prints live stage progress.",
        "trino --server http://trino:8080 --catalog iceberg --file transform.sql",
        "Use `hive` or `iceberg` catalog when reading HDFS tables.",
    ),
    _cmd(
        "trino_explain", "Presto / Trino", "SQL", "Explain Trino query plan",
        "Inspect the distributed logical/distributed execution plan for a query.",
        (
            Param("server", "Coordinator URL", "text", default="http://localhost:8080"),
            Param("catalog", "Catalog", "text", default="hive"),
            Param("query", "SQL query", "text", default="SELECT count(*) FROM events"),
        ),
        lambda p: f"trino --server {_q(p.get('server'))} --catalog {_q(p.get('catalog'))} --execute {_q('EXPLAIN (TYPE DISTRIBUTED) ' + str(p.get('query')))}",
        "`EXPLAIN ANALYZE` actually runs the query and reports real CPU/rows per stage.",
        "trino --server http://trino:8080 --catalog hive --execute 'EXPLAIN (TYPE DISTRIBUTED) SELECT count(*) FROM events'",
        "Look for broadcast vs partitioned joins and full-table scans without partition pruning.",
    ),

    # -- Ambari / Cloudera Manager -------------------------------------------
    _cmd(
        "ambari_server_ctl", "Ambari / Cloudera Manager", "Ambari", "Ambari server/agent control",
        "Check status, start, stop, or restart the Ambari server or agent.",
        (
            Param("component", "Component", "choice", default="ambari-server", choices=("ambari-server", "ambari-agent")),
            Param("action", "Action", "choice", default="status", choices=("status", "start", "stop", "restart")),
        ),
        lambda p: f"sudo {p.get('component') or 'ambari-server'} {p.get('action') or 'status'}",
        "Requires root/sudo on the Ambari host.",
        "sudo ambari-server status",
        "Restarting `ambari-server` does not interrupt running HDFS/YARN services.",
        risk="caution",
    ),
    _cmd(
        "ambari_api_service", "Ambari / Cloudera Manager", "Ambari", "Ambari REST service control",
        "Query or start/stop a Hadoop service via the Ambari REST API.",
        (
            Param("host", "Ambari URL", "text", default="http://localhost:8080"),
            Param("cluster", "Cluster name", "text", default="mycluster"),
            Param("service", "Service (HDFS/YARN/HIVE)", "text", default="HDFS"),
            Param("user", "Admin user", "text", default="admin"),
        ),
        lambda p: f"curl -u {_q(p.get('user'))} -H 'X-Requested-By: ambari' {_q(str(p.get('host')).rstrip('/') + '/api/v1/clusters/' + str(p.get('cluster')) + '/services/' + str(p.get('service')))}",
        "`X-Requested-By: ambari` header is required on all mutating Ambari API requests.",
        "curl -u admin -H 'X-Requested-By: ambari' -X PUT -d '{\"ServiceInfo\":{\"state\":\"STARTED\"}}' http://ambari:8080/api/v1/clusters/c1/services/HDFS",
        "Ambari 2.x is mostly seen on legacy Hortonworks (HDP) clusters.",
    ),
    _cmd(
        "cm_api_clusters", "Ambari / Cloudera Manager", "Cloudera Manager", "Cloudera Manager API clusters",
        "Query clusters and service health from the Cloudera Manager REST API.",
        (
            Param("host", "CM URL", "text", default="http://localhost:7180"),
            Param("user", "CM user", "text", default="admin"),
            Param("api_ver", "API version", "text", default="v40"),
        ),
        lambda p: f"curl -u {_q(p.get('user'))} {_q(str(p.get('host')).rstrip('/') + '/api/' + str(p.get('api_ver')) + '/clusters')}",
        "Use `/api/version` first to confirm the highest API version supported by your CM server.",
        "curl -s -u admin http://cm-host:7180/api/v40/clusters | jq .",
        "Use HTTPS port `7183` with `-k` or CA cert when Auto-TLS is enabled.",
    ),
    _cmd(
        "cm_server_status", "Ambari / Cloudera Manager", "Cloudera Manager", "Cloudera Manager systemd service",
        "Check or restart `cloudera-scm-server` or `cloudera-scm-agent`.",
        (
            Param("unit", "Service unit", "choice", default="cloudera-scm-server", choices=("cloudera-scm-server", "cloudera-scm-agent")),
            Param("action", "Action", "choice", default="status", choices=("status", "start", "stop", "restart")),
        ),
        lambda p: f"sudo systemctl {p.get('action') or 'status'} {p.get('unit') or 'cloudera-scm-server'}",
        "Agent runs on every cluster node; server runs on the management node.",
        "sudo systemctl status cloudera-scm-agent",
        "Check `/var/log/cloudera-scm-server/cloudera-scm-server.log` if the web UI port 7180 refuses connections.",
        risk="caution",
    ),

    # -- Elasticsearch (live HTTP REST on :9200) -----------------------------
    _cmd(
        "es_cluster_health", "Elasticsearch", "Cluster", "Cluster health",
        "Check Elasticsearch cluster health status (green/yellow/red), nodes, and shard counts.",
        (Param("url", "Elasticsearch URL", "text", default="http://localhost:9200"),),
        lambda p: f"curl -s {_q(str(p.get('url') or 'http://localhost:9200').rstrip('/') + '/_cluster/health?pretty')}",
        "`?level=indices` or `?level=shards` drills down into unassigned shards.",
        "curl -s 'http://localhost:9200/_cluster/health?pretty'",
        "Single-node dev clusters report `yellow` when replica shards are >= 1 — set `number_of_replicas: 0` for green.",
        container="elasticsearch",
        exec_fn=lambda _fs, _prof, p, cli: _http_exec(
            str(p.get("url") or "http://localhost:9200").rstrip("/") + "/_cluster/health?pretty",
            "GET", "Elasticsearch", cli,
        ),
    ),
    _cmd(
        "es_list_indices", "Elasticsearch", "Indices", "List indices",
        "List all Elasticsearch indices with health, status, document counts, and store size.",
        (
            Param("url", "Elasticsearch URL", "text", default="http://localhost:9200"),
            Param("pattern", "Index pattern (optional)", "text", default="", required=False),
        ),
        lambda p: (
            f"curl -s {_q(str(p.get('url') or 'http://localhost:9200').rstrip('/') + '/_cat/indices' + ('/' + str(p['pattern']).strip() if str(p.get('pattern') or '').strip() else '') + '?v&s=index')}"
        ),
        "`?v` adds column headers; `s=store.size:desc` sorts by largest index first.",
        "curl -s 'http://localhost:9200/_cat/indices?v&s=store.size:desc'",
        "Hidden system indices starting with `.` (e.g. `.kibana`) are omitted unless `expand_wildcards=all` is passed.",
        container="elasticsearch",
        exec_fn=lambda _fs, _prof, p, cli: _http_exec(
            str(p.get("url") or "http://localhost:9200").rstrip("/")
            + "/_cat/indices"
            + (f"/{_urlquote(str(p['pattern']).strip(), safe='*,_-')}" if str(p.get("pattern") or "").strip() else "")
            + "?v&s=index",
            "GET", "Elasticsearch", cli,
        ),
    ),
    _cmd(
        "es_search", "Elasticsearch", "Query", "Search documents",
        "Run a quick Lucene query-string search against an Elasticsearch index.",
        (
            Param("url", "Elasticsearch URL", "text", default="http://localhost:9200"),
            Param("index", "Index name or pattern", "text", default="_all"),
            Param("query", "Query string (q=)", "text", default="*:*"),
            Param("size", "Max hits", "int", default=10),
        ),
        lambda p: (
            f"curl -s {_q(str(p.get('url') or 'http://localhost:9200').rstrip('/') + '/' + str(p.get('index') or '_all').strip() + '/_search?q=' + _urlquote(str(p.get('query') or '*:*'), safe=':*') + '&size=' + str(int(p.get('size') or 10)) + '&pretty')}"
        ),
        "`q=field:value` uses Lucene syntax; `size=N` limits returned hits; `sort=field:desc` orders results.",
        "curl -s 'http://localhost:9200/logs-*/_search?q=level:ERROR&size=20&pretty'",
        "Default `index.max_result_window` is 10,000; use `search_after` or PIT for deep pagination.",
        container="elasticsearch",
        exec_fn=lambda _fs, _prof, p, cli: _http_exec(
            str(p.get("url") or "http://localhost:9200").rstrip("/")
            + f"/{_urlquote(str(p.get('index') or '_all').strip(), safe='*,_-')}/_search"
            + f"?q={_urlquote(str(p.get('query') or '*:*'), safe=':*')}&size={int(p.get('size') or 10)}&pretty",
            "GET", "Elasticsearch", cli,
        ),
    ),
    _cmd(
        "es_count", "Elasticsearch", "Query", "Count documents",
        "Return the exact document count for an Elasticsearch index (optionally filtered by query).",
        (
            Param("url", "Elasticsearch URL", "text", default="http://localhost:9200"),
            Param("index", "Index name or pattern", "text", default="_all"),
            Param("query", "Optional query (q=)", "text", default="", required=False),
        ),
        lambda p: (
            f"curl -s {_q(str(p.get('url') or 'http://localhost:9200').rstrip('/') + '/' + str(p.get('index') or '_all').strip() + '/_count?pretty' + ('&q=' + _urlquote(str(p['query']).strip(), safe=':*') if str(p.get('query') or '').strip() else ''))}"
        ),
        "Fast metadata/filter count without fetching `_source` payloads.",
        "curl -s 'http://localhost:9200/events/_count?pretty&q=status:500'",
        "Reflects refreshed segments; call `/<index>/_refresh` right after bulk writes if you need immediate visibility.",
        container="elasticsearch",
        exec_fn=lambda _fs, _prof, p, cli: _http_exec(
            str(p.get("url") or "http://localhost:9200").rstrip("/")
            + f"/{_urlquote(str(p.get('index') or '_all').strip(), safe='*,_-')}/_count?pretty"
            + (f"&q={_urlquote(str(p['query']).strip(), safe=':*')}" if str(p.get("query") or "").strip() else ""),
            "GET", "Elasticsearch", cli,
        ),
    ),
    _cmd(
        "es_delete_index", "Elasticsearch", "Indices", "Delete index",
        "Permanently delete an Elasticsearch index and all of its documents.",
        (
            Param("url", "Elasticsearch URL", "text", default="http://localhost:9200"),
            Param("index", "Index name", "text", default="test-index"),
        ),
        lambda p: f"curl -s -X DELETE {_q(str(p.get('url') or 'http://localhost:9200').rstrip('/') + '/' + str(p.get('index') or '').strip() + '?pretty')}",
        "`-X DELETE /<index>` drops the index immediately.",
        "curl -s -X DELETE 'http://localhost:9200/logs-2026-01?pretty'",
        "Irreversible unless a snapshot repository is configured; avoid wildcards like `_all` or `*`.",
        risk="destructive", container="elasticsearch",
        exec_fn=lambda _fs, _prof, p, cli: _http_exec(
            str(p.get("url") or "http://localhost:9200").rstrip("/")
            + f"/{_urlquote(str(p.get('index') or '').strip(), safe='_-')}",
            "DELETE", "Elasticsearch", cli,
        ),
    ),

    # -- Logstash (container CLI + :9600 monitoring API) ---------------------
    _cmd(
        "logstash_config_test", "Logstash", "Pipelines", "Test pipeline config",
        "Validate a Logstash pipeline `.conf` file for syntax errors without starting ingestion.",
        (Param("config", "Pipeline config path", "local_path", default="/usr/share/logstash/pipeline/logstash.conf"),),
        lambda p: f"logstash --config.test_and_exit -f {_q(p.get('config'))}",
        "`-t` / `--config.test_and_exit` parses input/filter/output blocks and exits 0 if valid.",
        "logstash --config.test_and_exit -f /usr/share/logstash/pipeline/logstash.conf",
        "Always run config test before reloading a production pipeline to avoid crashing active workers.",
        container="logstash",
        args_fn=lambda p: ["logstash", "--config.test_and_exit", "-f", str(p.get("config") or "")],
    ),
    _cmd(
        "logstash_run_pipeline", "Logstash", "Pipelines", "Run pipeline config",
        "Execute a Logstash pipeline config file (optionally with auto-reload on config edits).",
        (
            Param("config", "Pipeline config path", "local_path", default="/usr/share/logstash/pipeline/logstash.conf"),
            Param("reload", "Auto-reload on change", "bool", default=True, required=False),
        ),
        lambda p: (
            f"logstash -f {_q(p.get('config'))}"
            + (" --config.reload.automatic" if p.get("reload") else "")
        ),
        "`-f <path>` loads a pipeline file or folder; `-e '<inline>'` runs an inline pipeline; `--config.reload.automatic` hot-reloads.",
        "logstash -f /usr/share/logstash/pipeline/logstash.conf --config.reload.automatic",
        "Long-running pipelines stay attached in the foreground; use `docker compose up -d logstash` for background ingestion.",
        risk="caution", container="logstash",
        args_fn=lambda p: [
            "logstash", "-f", str(p.get("config") or ""),
            *(["--config.reload.automatic"] if p.get("reload") else []),
        ],
    ),
    _cmd(
        "logstash_node_stats", "Logstash", "Monitoring", "Node & pipeline stats",
        "Fetch live Logstash JVM, event throughput, and per-pipeline metrics from the `:9600` monitoring API.",
        (Param("url", "Logstash API URL", "text", default="http://localhost:9600"),),
        lambda p: f"curl -s {_q(str(p.get('url') or 'http://localhost:9600').rstrip('/') + '/_node/stats/pipelines?pretty')}",
        "`/_node/stats/pipelines` shows events in/out/filtered; `/_node/stats/jvm` inspects heap pressure.",
        "curl -s 'http://localhost:9600/_node/stats/pipelines?pretty'",
        "Logstash exposes its monitoring API on port `9600` by default (separate from Beats input port `5044`).",
        container="logstash",
        exec_fn=lambda _fs, _prof, p, cli: _http_exec(
            str(p.get("url") or "http://localhost:9600").rstrip("/") + "/_node/stats/pipelines?pretty",
            "GET", "Logstash", cli,
        ),
    ),
    _cmd(
        "logstash_list_plugins", "Logstash", "Plugins", "List installed plugins",
        "List all installed Logstash input, filter, codec, and output plugins.",
        (Param("group", "Plugin group (optional)", "choice", default="all", choices=("all", "input", "filter", "output", "codec")),),
        lambda p: (
            "logstash-plugin list"
            + (f" --group {p['group']}" if p.get("group") and p["group"] != "all" else "")
        ),
        "`--group input|filter|output|codec` filters by plugin type; `--verbose` prints exact versions.",
        "logstash-plugin list --group output",
        "Requires a running Logstash container (`logstash`) for live execution.",
        container="logstash",
        args_fn=lambda p: [
            "logstash-plugin", "list",
            *(["--group", str(p["group"])] if p.get("group") and p["group"] != "all" else []),
        ],
    ),

    # -- Other / Custom (live in any bigdata-lab container) ------------------
    _cmd(
        "custom_docker_cmd", "Other / Custom", "Container Shell", "Run command in Docker container",
        "Execute any custom CLI command inside a running bigdata-lab container.",
        (
            Param("container", "Container name", "text", default="namenode"),
            Param("command", "Shell command", "text", default="hdfs version"),
        ),
        lambda p: f"docker exec {_q(p.get('container'))} bash -c {_q(p.get('command'))}",
        "Targets any running container (`namenode`, `spark-master`, `kafka`, `airflow-webserver`, `jupyter`, etc.).",
        "docker exec jupyter bash -c 'python --version'",
        "Runs non-interactively (`bash -c`), so avoid commands that wait for keyboard input.",
        risk="caution", container="namenode",
        args_fn=lambda p: ["bash", "-c", str(p.get("command") or "")],
    ),
]


# Custom/Other needs dynamic container name from params, so bind a dedicated executor on it.
def _exec_custom(fs, profile, params, cb=None):
    container = str(params.get("container") or "namenode").strip()
    raw = str(params.get("command") or "").strip()
    cli = ALL_BY_ID["custom_docker_cmd"].to_cli(params)
    return _exec_container(profile, container, ["bash", "-c", raw], "Other / Custom", cli)


ECOSYSTEM_COMMANDS[-1] = Command(
    id=ECOSYSTEM_COMMANDS[-1].id,
    label=ECOSYSTEM_COMMANDS[-1].label,
    category=ECOSYSTEM_COMMANDS[-1].category,
    description=ECOSYSTEM_COMMANDS[-1].description,
    params=ECOSYSTEM_COMMANDS[-1].params,
    risk=ECOSYSTEM_COMMANDS[-1].risk,
    execute=_exec_custom,
    to_cli=ECOSYSTEM_COMMANDS[-1].to_cli,
    tool="Other / Custom",
    flags_help=ECOSYSTEM_COMMANDS[-1].flags_help,
    example=ECOSYSTEM_COMMANDS[-1].example,
    gotchas=ECOSYSTEM_COMMANDS[-1].gotchas,
    container="",
)

ALL_COMMANDS: list[Command] = [*COMMANDS, *ECOSYSTEM_COMMANDS]
ALL_BY_ID: dict[str, Command] = {c.id: c for c in ALL_COMMANDS}


def commands_for_tool(tool: str) -> list[Command]:
    return [c for c in ALL_COMMANDS if c.tool == tool]


def categories_for_tool(tool: str) -> list[str]:
    seen = []
    for c in commands_for_tool(tool):
        if c.category not in seen:
            seen.append(c.category)
    return seen
