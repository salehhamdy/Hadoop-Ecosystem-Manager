# HDFS Client

**A PySide6 (Qt 6) desktop explorer, command launcher, and cluster control panel for the entire Hadoop & Big Data ecosystem.**

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![GUI](https://img.shields.io/badge/GUI-PySide6%20(Qt6)-41CD52?logo=qt&logoColor=white)
![License](https://img.shields.io/badge/License-MIT-blue)
![Platform](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux-lightgrey)
![Tests](https://img.shields.io/badge/Tests-141%20passing%20%7C%2088.1%25%20cov-brightgreen)

---

## Screenshot / Demo

> *![HDFS Client Main Window](assets/screenshot-placeholder.png)*
>
> **Workspace Overview:** Dark-themed PySide6 desktop interface featuring the **Connection / Profile Bar** at the top (profile selector, user, Connect/Disconnect, Test connection, Ctrl+K Command Palette, Ctrl+T Terminal, live cluster health chip), a **Dual-Pane File Explorer** (Host local filesystem on the left, remote HDFS tree or live Tool Manager in the center), the **Ecosystem Tool & Command Panel** on the right (19 tools, dynamic parameter forms, Custom criteria, wrapping editable CLI Preview with `Copy CLI` & `→ Terminal`, persistent `Saved…` favorites, and 5-part inline command guide), and a 5-tab bottom dock (**Output**, **Table**, **Transfers**, **Terminal**, **Log**).

---

## Features

- **Dual-Pane File Explorer (Host ↔ HDFS):** Browse local and remote HDFS directories side-by-side over **HttpFS** (`:14000`) or **WebHDFS** (`:9870` / `:50070`) with automatic DataNode redirect rewriting, live filters, drag-and-drop upload/download, and inline **File Preview** (Text, CSV/TSV, JSON, Parquet, Gzip/Zip/Tar, Images, PDF, DOCX, Hex).
- **19-Tool Ecosystem Command Launcher:** Dynamic parameter forms, interactive 3×3 UNIX permission grid, live HDFS `Browse…` picker, `Custom criteria` extra flags, wrapping editable **CLI Preview**, one-click **Copy CLI** and **→ Terminal**, persistent **Saved…** command favorites, risk badges (`SAFE` / `CAUTION` / `DESTRUCTIVE`), and 5-part inline guides.
- **Tool-Aware Embedded Terminal:** Prompt (`hdfs>`, `spark>`, `kafka>`, `hive>`, `es>`, `logstash>`, etc.), container target, and `Tab` completions adapt automatically to the active tool, with native `curl` passthrough and friendly missing-container hints.
- **Zero-Config Docker Auto-Discovery:** Automatically detects running and stopped NameNode, HttpFS, DataNodes, Spark, Kafka, Airflow, Jupyter, Elasticsearch, Logstash, and other ecosystem containers and maps their ports into your profile.
- **Dual Dashboards & Docker Stack Manager:**
  - **Dashboard Conc:** Primary lab services, storage metrics, active transfers, and recent activity feed.
  - **Full Dash:** 20-tile ecosystem monitor with auto-refresh (`Off`, `5s`, `15s`, `30s`) and right-click container/Web UI actions.
  - **Docker Tab:** Docker Desktop-style Compose stack grouping with inline `▶ Start`, `■ Stop`, `↻ Restart`, parallel `Logs`, and a **Detected** role column.
- **Observability & Safety:** Persistent **MemoDirectory** timeline, filterable/exportable session **Log**, cancellable **Transfers** queue, 6-step **Test connection** diagnostics, and **Protected Paths** delete guards.

---

## Tech Stack

| Component | Technology |
| :--- | :--- |
| **Desktop GUI** | PySide6 (Qt 6) |
| **Language** | Python 3.10+ |
| **HTTP / REST Client** | `requests` (HttpFS, WebHDFS, JMX, Spark, Airflow, Elasticsearch, Logstash APIs) |
| **Hadoop Transport** | HttpFS REST API (`:14000`, primary) with automatic WebHDFS (`:9870`/`50070`) fallback |
| **Container Runtime** | Docker CLI (`docker ps`, `docker inspect`, `docker exec`, `docker compose`) |
| **Testing & Coverage** | `pytest`, `pytest-qt`, `pytest-cov` (131 offline + 10 live Docker tests) |

---

## Prerequisites

- **Python 3.10+**
- **Docker Desktop** or **Docker Engine** (for local Dockerized clusters; optional for remote clusters)
- A **Hadoop 2.x or 3.x** cluster with **HttpFS** enabled on port `14000` (recommended) or **WebHDFS** enabled on port `9870` (Hadoop 3) / `50070` (Hadoop 2)

---

## Installation

```bash
git clone https://github.com/salehhamdy/Hadoop-Ecosystem-Manager.git
cd Hadoop-Ecosystem-Manager

python -m venv .venv
# Windows (PowerShell): .\.venv\Scripts\Activate.ps1
# macOS / Linux:        source .venv/bin/activate

pip install -r requirements.txt
```

---

## Hadoop Docker Setup

1. **Pull and start your Hadoop container** (or run `docker compose up -d` for your lab stack):
   ```bash
   docker pull apache/hadoop:3
   docker run -d --name namenode \
     -p 9870:9870 -p 14000:14000 -p 9864:9864 \
     apache/hadoop:3
   ```
2. **Start HttpFS** inside the container (if not started automatically by your Compose file):
   ```bash
   docker exec -it namenode hdfs --daemon start httpfs
   # Hadoop 2.x images: docker exec -it namenode httpfs.sh start
   ```
3. **Verify HttpFS connectivity:**
   ```bash
   curl "http://localhost:14000/webhdfs/v1/?op=LISTSTATUS&user.name=root"
   ```
   A JSON payload with `"FileStatuses"` confirms the endpoint is ready.

---

## Running the App

```bash
python -m hdfs_client
```

On startup, HDFS Client checks your local Docker environment (`Auto-Detect Docker`), maps discovered containers/ports onto `local-docker`, and opens ready to **Connect**.

---

## Usage Overview

```text
+---------------------------------------------------------------------------------------------------+
| Profile [local-docker v]  User [root]  [Connect] [Disconnect] [Test] [Ctrl+K] [Ctrl+T] ● Status   |
+---------------------------------------------------------------------------------------------------+
| [Workspace]  [Dashboard Conc]  [Full Dash]  [Docker]  [MemoDirectory]  [Settings]                 |
+-------------------------------+------+------------------------------+-----------------------------+
| Host (Local Filesystem)       |  Up  | HDFS Filesystem              | Ecosystem Tool & Command    |
| Path [C:\Users\...] [Up][Home]|  ->  | Path [/]  [Preview][Refresh] | Tool [HDFS v]  [Recent...v] |
| Filter...        [ ] hidden   |  <-  | Filter... [New][Ren][Del]    | [Saved...v] [★ Save] [✕]    |
|  > data/                      | Down |  > /user                     | Command [ls v]              |
|    sample.csv                 |      |  > /data                     | Path [/] [Browse..] [Use]   |
|                               |      |    events.parquet            | Custom criteria [         ] |
|                               |      |                              | [CLI Preview...] [Copy CLI] |
|                               |      |                              |                  [→ Term  ] |
|                               |      |                              | [5-part Command Guide]      |
|                               |      |                              | [Explain][Example] [  Run ] |
+-------------------------------+------+------------------------------+-----------------------------+
| [Output] [Table] [Transfers] [Terminal] [Log]                                                     |
| hdfs> ls /                                                                                [Run]   |
+---------------------------------------------------------------------------------------------------+
```

- **Browse & Transfer:** Expand folders in **Host** and **HDFS**, drag-and-drop files across panes, press `Space` to preview files inline, or click **Upload →** / **← Download**.
- **Launch Ecosystem Commands:** Pick any of the 19 tools, fill parameters (using **Browse…** for HDFS or local paths), add optional flags in **Custom criteria**, and click **Run command**, **→ Terminal**, or **★ Save**.
- **Monitor & Control Containers:** Use **Dashboard Conc**, **Full Dash**, and **Docker** to check health, inspect logs, and start/stop Compose stacks.

See [USER_MANUAL.md](USER_MANUAL.md) for full step-by-step instructions and worked examples.

---

## Supported Hadoop Ecosystem Tools

| Tool | Prompt | Command Categories |
| :--- | :---: | :--- |
| **HDFS** | `hdfs>` | Browse (`ls`, `stat`, `du`, `df`, `count`, `head`, `tail`, `text`, `find`, `checksum`, `test`), Transfer (`put`, `get`, `getmerge`, `merge`, `moveFromLocal`, `moveToLocal`, `cp`, `mv`, `append`), Manage (`mkdir`, `rmdir`, `touch`, `rm`, `concat`, `truncate`), Permissions (`chmod`, `chown`, `setrep`, `getfacl`, `setfacl`), Admin (`blocks`, `cluster_report`, `fsck`, `safemode`, `expunge`, `snapshot`, `quota`, `balancer`) |
| **YARN** | `yarn>` | Applications (`list`, `status`, `kill`), Logs, NodeManagers, Queues |
| **MapReduce** | `mapred>` | `hadoop jar` (separate `input_path` & `output_path` pickers), Job list/status/kill, History |
| **Hive** | `hive>` | Beeline inline query, HQL file, Show databases/tables, Describe table |
| **Spark** | `spark>` | `spark-submit`, `spark-sql`, `spark-shell`, PySpark, Version |
| **HBase** | `hbase>` | Shell, Table DDL (list/create/describe/drop), Scan/Put/Get, `hbck` |
| **Kafka** | `kafka>` | Topics (list/create/describe/delete), Console consumer, Consumer groups, Configs |
| **ZooKeeper** | `zk>` | `zkCli.sh` node CRUD (`ls`, `get`, `stat`, `create`, `set`, `delete`), Health (`ruok`) |
| **Sqoop** | `sqoop>` | RDBMS import, export, `list-tables`, `eval` |
| **Flume** | `flume>` | Start agent with config, Avro client test |
| **Oozie** | `oozie>` | Submit/run workflow, job info, kill, list jobs |
| **Pig** | `pig>` | Run `.pig` script, inline `-e`, syntax check `-c` |
| **Impala** | `impala>` | Inline SQL, `.sql` file, `REFRESH` / `INVALIDATE METADATA` |
| **Presto / Trino** | `trino>` | Federated SQL query, `.sql` file, Distributed `EXPLAIN` |
| **Airflow** | `airflow>` | List DAGs, trigger DAG, pause/unpause, tasks/runs list, `airflow info` |
| **Ambari / Cloudera Manager** | `ambari>` | Server/agent control, Ambari REST service control, CM clusters API |
| **Elasticsearch** | `es>` | Live `:9200` cluster health, list indices (`_cat/indices`), search, count, delete index |
| **Logstash** | `logstash>` | Pipeline config test, run pipeline, live `:9600` node & pipeline stats, list plugins |
| **Other / Custom** | `docker>` | Run any free-form shell command inside any running Docker container |

---

## Configuration & Profiles

Connection profiles are stored as JSON in `~/.hdfs_client/profiles.json`:

```json
[
  {
    "name": "local-docker",
    "host": "localhost",
    "port": 9870,
    "httpfs_port": 14000,
    "user": "root",
    "transport": "auto",
    "docker": true,
    "namenode_container": "namenode",
    "host_map": {
      "datanode:9864": "localhost:9864",
      "datanode2:9864": "localhost:9865"
    },
    "services": {
      "spark": { "container": "spark-master", "port": 8080, "state": "running" },
      "elasticsearch": { "container": "elasticsearch", "port": 9200, "state": "running" }
    }
  }
]
```

- **UI Preferences & Saved Commands:** Persisted via Qt `QSettings("hdfs_client", "desktop")`.
- **Logs & MemoDirectory:** Stored under `~/.hdfs_client/logs/` and `~/.hdfs_client/memo/`.
- **Auto-Detect Docker:** Click **Settings → Auto-Detect Docker** to populate container names, ports, and `host_map` automatically.

---

## Project Structure

```text
hdfs_client/
├── assets/
│   └── logo.svg                 # Application icon & branding asset
├── hdfs_client/
│   ├── __main__.py              # `python -m hdfs_client` entry point
│   ├── autodiscover.py          # Automatic Docker container & port discovery
│   ├── commands.py              # Core HDFS Command/Param registry, validators & executors
│   ├── console.py               # Tool-aware interactive terminal parser & container router
│   ├── diagnostics.py           # 6-step 'Test connection' health checks
│   ├── ecosystem.py             # 19-tool ecosystem command catalog (Docker + HTTP REST)
│   ├── logger.py                # Rotating session logger with multi-format export
│   ├── memo.py                  # Persistent day-grouped MemoDirectory JSONL store
│   ├── profile.py               # Profile dataclass, JSON persistence & transport factory
│   ├── core/
│   │   ├── errors.py            # Typed HDFS/connection exception hierarchy with hints
│   │   ├── filesystem.py        # High-level FileSystem API (ls, put, get, merge, chmod…)
│   │   └── webhdfs.py           # HttpFs & WebHdfs REST adapters (retries, redirect rewrite)
│   └── gui/
│       ├── branding.py          # App icon & Windows AppUserModelID setup
│       ├── command_panel.py     # Dynamic command forms, CLI preview, Saved favorites, Ctrl+K
│       ├── dashboard_tab.py     # Dashboard Conc & 20-tile Full Dash views
│       ├── docker_tab.py        # Docker Desktop-style Compose stack & container manager
│       ├── main_window.py       # Top-level MainWindow shell, explorer & signal wiring
│       ├── memo_tab.py          # MemoDirectory timeline UI
│       ├── preview.py           # Multi-format inline file & folder preview dialog
│       ├── settings_tab.py      # Profile editor, Auto-Detect Docker & live preferences
│       ├── terminal_widget.py   # Embedded tool-aware terminal widget
│       ├── tool_workspace.py    # Per-tool live managers & service probes
│       ├── widgets.py           # Shared QSS theme, ResultTable, TransfersPanel, drag/drop trees
│       └── workers.py           # QRunnable Task wrapper for non-blocking background execution
├── tests/                       # 141 unit, GUI, probe, and live Docker integration tests
├── ARCHITECTURE.md              # Detailed software architecture & extension guide
├── USER_MANUAL.md               # Complete end-user manual
├── pyproject.toml               # Project & pytest configuration
└── requirements.txt             # Python dependencies
```

---

## Contributing

Contributions are welcome! To add a new ecosystem tool or command:

1. **Register the tool & commands** in `hdfs_client/ecosystem.py`:
   - Add the tool name to `TOOLS` (before `"Other / Custom"`).
   - Add `_cmd(...)` entries to `ECOSYSTEM_COMMANDS` with typed `Param` definitions, `to_cli`, `flags_help`, `example`, `gotchas`, and either `args_fn` (for `docker exec`) or `exec_fn` (for HTTP REST).
2. **Wire Terminal & Auto-Discovery** (optional):
   - Add a prompt entry in `TOOL_TERMINAL` and CLI mapping in `_DIRECT_CONTAINERS` inside `hdfs_client/console.py`.
   - Add container detection rules in `hdfs_client/autodiscover.py` (`_SERVICE_RULES`) and `hdfs_client/profile.py` (`_CONTAINER_TO_SERVICE`).
   - Add a live health probe in `hdfs_client/gui/tool_workspace.py` (`probe_generic_tool`) and a tile in `hdfs_client/gui/dashboard_tab.py` (`FULL_SERVICES`).
3. **Add tests and run the suite:**
   ```bash
   pytest -q --ignore=tests/test_integration.py --ignore=tests/test_live_gui_e2e.py
   ```
   See [ARCHITECTURE.md](ARCHITECTURE.md) for schema details, threading rules, and extension points.

---

## License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.

---

## Author

**Saleh Hamdy** — [@salehhamdy](https://github.com/salehhamdy)  
*Contributions and bug reports welcome via GitHub Issues and Pull Requests.*
