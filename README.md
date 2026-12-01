<p align="center">
  <img src="assets/logo.svg" alt="Hadoop Ecosystem Manager logo" width="96">
</p>

<h1 align="center">Hadoop Ecosystem Manager</h1>
<p align="center"><strong>A desktop workbench for HDFS and the Hadoop ecosystem.</strong><br>
Browse HDFS, preview files and folders, run 107 commands from smart forms, monitor your cluster from one dashboard, and keep a persistent memory timeline.</p>

---

## What it is

**Hadoop Ecosystem Manager** (`hdfs_client`) is a PySide6 desktop application that makes HDFS and Hadoop easier to operate. Instead of memorizing CLI flags, pick a tool and task, fill in a form, inspect the live CLI preview, and run it safely off the UI thread. Built for clusters running in Docker as well as remote WebHDFS/HttpFS clusters.

## Supported tools

HDFS · YARN · MapReduce · Hive · Spark (`spark-shell`, `spark-submit`, PySpark, Spark SQL) · HBase · Kafka · ZooKeeper · Sqoop · Flume · Oozie · Pig · Impala · Presto / Trino · Airflow · Ambari / Cloudera Manager · Other / Custom

## Features

- **Dual-pane explorer**: Host and HDFS trees side by side with drag-and-drop uploads/downloads, inline filtering, column sorting, and interactive 3×3 UNIX permission editing.
- **Smart transport & auto-disconnect detection**: Prefers **HttpFS** (`:14000`) to avoid Docker DataNode redirect issues, falls back to **WebHDFS** (`:9870`) with host-map rewriting, runs 6-step **Test connection** diagnostics, and monitors connection health every 5s to flag stopped containers immediately.
- **107 commands across 17 tools**: Dynamic parameter forms with **Use selection**, live **CLI preview**, **Copy CLI**, `Ctrl+K` **Command Palette**, persistent **Recent…** history, 5-part command guides, and `SAFE` / `CAUTION` / `DESTRUCTIVE` risk badges with protected-path confirmations.
- **40 HDFS operations**: Includes streaming `put`, `get`, `cp`, `merge`, `getmerge`, `move_from_local`, `move_to_local`, `ls`, `stat`, `du`, `df`, `count`, `head`, `tail`, `cat`, `text`, `find`, `checksum`, `blocks`, `chmod`, `chown`, `setrep`, `getfacl`, `setfacl`, `fsck`, `safemode`, `snapshot`, `quota`, `balancer`, `expunge`, and `cluster_report`.
- **Dynamic Tool Manager**: Swaps the middle pane beside Host when switching tools to inspect live **Spark Standalone** apps/workers, **Kafka** topics/groups, **Airflow** health/DAGs, and **Docker** containers (`Start`, `Stop`, `Restart`, `View logs`).
- **Rich File & Folder Preview (`Space`)**: Preview Host and HDFS folders, `.pdf`, `.xlsx` (multi-sheet), `.docx`, `.csv`/`.tsv`, `.parquet`, `.md` (rendered + raw), `.zip`/`.jar`/`.tar`/`.gz`, images (zoom), and text/binary (UTF-8, UTF-16, Windows-1256 Arabic, Hex, `Ctrl+F` search, **Open externally**).
- **Ecosystem Dashboard tab**: Service status tiles, collapsible other ecosystem tools, 4 key metric cards (HDFS capacity, Spark cluster, Kafka, Airflow), running applications & active transfers, Airflow pipelines, recent commands/alerts, and auto-refresh.
- **Docker tab**: Dedicated container manager to list, filter, multi-select **Start / Stop / Restart / View logs**, **Start all stopped**, launch **Docker Desktop**, or run **Docker Compose Up (`-d`) / Down** directly from inside the app.
- **MemoDirectory tab**: Persistent, day-grouped chronological memory saved as UTF-8 **NDJSON** in `memo/YYYY-MM-DD.ndjson`, automatically recording actions, commands, files, transfers, connections, and tasks with manual note/decision capture, search/type/date-range filters, and `.ndjson` / `.md` / `.json` / `.csv` export.
- **Bottom workbench tabs**: **Output**, sortable **Table** (CSV export), **Transfers** queue (progress, speed, cancel), embedded **Terminal (`Ctrl+T`)**, and rotating **Log** (`~/.hdfs_client/logs/hdfs_client.log`).

---

## Quick start

Requirements: **Python 3.11+**, `PySide6`, `requests` (optional: `pyarrow` for Parquet preview, Docker for local container execution).

```bash
git clone https://github.com/salehhamdy/Hadoop-Ecosystem-Manager.git
cd Hadoop-Ecosystem-Manager
pip install -r requirements.txt
# Or install as a package (adds the `hdfs-client` launcher; include `[parquet]` for Parquet preview):
# pip install -e ".[parquet]"

python -m hdfs_client
```

Choose the `local-docker` profile (or configure `~/.hdfs_client/profiles.json`) and click **Connect**.

## User guide

See the full **[User Manual](USER_MANUAL.md)** for step-by-step documentation of every tab, tool manager, preview format, and troubleshooting tip.

**Quick workflow**

1. **Connect**: Pick a profile and user in the top bar and click **Connect** (or **Test connection** to diagnose Docker, NameNode, ports, Safe Mode, and HttpFS/WebHDFS).
2. **Move & preview files**: Select files in Host and click **Upload →** (or drag and drop), select in HDFS and click **← Download**, or press `Space` to preview any file or folder.
3. **Run commands**: Choose a tool and command on the right, fill in parameters, check the risk badge and live CLI preview, and press **Run command (`Ctrl+Enter`)** or **Copy CLI**.
4. **Monitor & recall**: Switch to **Dashboard** for live cluster health and metrics, or **MemoDirectory** to search your chronological history.

**Shortcuts**

| Shortcut | Action |
|---|---|
| `Ctrl+K` | Command palette |
| `Ctrl+T` | Embedded terminal |
| `Ctrl+Enter` | Run command |
| `Ctrl+L` | Focus Host / HDFS path bar |
| `Space` | Preview selected file or folder |
| `F5` | Refresh HDFS tree |
| `F2` | Rename selected item |
| `Del` | Delete selected item |

---

## Architecture

```text
GUI (Workspace | Dashboard | Docker | MemoDirectory)
  → Background Workers (QThreadPool)
  → Command Registry / Ecosystem Catalog / Console Router
  → Core FileSystem & Service Probes
  → Transport (HttpFS → WebHDFS + host_map → Docker exec)
  → Cluster
```

- **Transport**: HttpFS first, then WebHDFS with DataNode redirect rewriting, plus `docker exec` for Spark/Kafka/Airflow/container controls.
- **Command registry**: Single declarative definition per command (parameters, validation, risk level, execution, 5-part CLI guide) shared by the Command Panel, Palette, and Terminal.
- **Off-UI workers**: Every network, file-transfer, preview, and cluster probe runs on worker thread pools so the UI stays responsive.

## Project structure

```text
Hadoop-Ecosystem-Manager/
├── README.md
├── USER_MANUAL.md
├── LICENSE
├── pyproject.toml
├── requirements.txt
├── assets/
│   └── logo.svg
└── hdfs_client/
    ├── __init__.py
    ├── __main__.py           # `python -m hdfs_client` entry point
    ├── commands.py           # 40 HDFS commands & parameter validation
    ├── console.py            # Terminal parser & ecosystem CLI router
    ├── diagnostics.py        # 6-step Docker / NameNode / HttpFS checks
    ├── ecosystem.py          # 17-tool / 107-command catalog & guides
    ├── logger.py             # Rotating log with .log / .json / .csv export
    ├── memo.py               # Persistent UTF-8 NDJSON MemoStore (memo/)
    ├── profile.py            # Profile config & auto transport factory
    ├── core/
    │   ├── errors.py         # Typed HDFS & connection exceptions
    │   ├── filesystem.py     # Streaming FileSystem ops (put/get/merge/...)
    │   └── webhdfs.py        # WebHdfs & HttpFs transports
    └── gui/
        ├── branding.py       # Vector logo & Windows taskbar AppUserModelID
        ├── command_panel.py  # Dynamic forms, PermWidget, Ctrl+K palette
        ├── dashboard_tab.py  # Full-page Hadoop Ecosystem Dashboard tab
        ├── docker_tab.py     # Dedicated Docker container & Compose manager tab
        ├── main_window.py    # MainWindow (Workspace | Dashboard | Docker | MemoDirectory)
        ├── memo_tab.py       # MemoDirectory day-grouped timeline UI
        ├── preview.py        # Multi-format File & Folder Preview dialog
        ├── terminal_widget.py
        ├── tool_workspace.py # Live cluster probes & dynamic per-tool manager
        ├── widgets.py        # Stylesheet, ResultTable, TransfersPanel, trees
        └── workers.py        # QRunnable background task wrapper
```

---

## Color palette

| | Token | Hex | Used for |
|---|---|---|---|
| ![](https://placehold.co/16x16/14161a/14161a.png) | background | `#14161a` | App & dashboard canvas |
| ![](https://placehold.co/16x16/1d2026/1d2026.png) | surface | `#1d2026` | Cards, panes, tiles |
| ![](https://placehold.co/16x16/2c313a/2c313a.png) | border | `#2c313a` | Borders, dividers, bar tracks |
| ![](https://placehold.co/16x16/e8eaed/e8eaed.png) | text | `#e8eaed` | Primary text |
| ![](https://placehold.co/16x16/9aa3af/9aa3af.png) | text-muted | `#9aa3af` | Secondary text, labels |
| ![](https://placehold.co/16x16/4f8cff/4f8cff.png) | accent | `#4f8cff` | Highlights, progress bars |
| ![](https://placehold.co/16x16/2563eb/2563eb.png) | primary | `#2563eb` | Primary buttons |
| ![](https://placehold.co/16x16/34d399/34d399.png) | success | `#34d399` | Running, success |
| ![](https://placehold.co/16x16/fbbf24/fbbf24.png) | warning | `#fbbf24` | Degraded, caution |
| ![](https://placehold.co/16x16/f87171/f87171.png) | danger | `#f87171` | Errors, connection lost |

Status is always paired with an explicit text label rather than color alone.

## Logo

Two stacks of blocks form an **H** — data blocks replicated across the cluster, with the highlighted middle row representing the client bridging them. Source: [`assets/logo.svg`](assets/logo.svg).

## Roadmap

1. Kerberos / SPNEGO authentication and TLS certificate configuration
2. NameNode High Availability (active/standby failover)
3. Saved multi-step workflow templates and favorites
4. Optional light-mode UI theme toggle

## Contributing

Issues and pull requests are welcome. Run the test suite with `pytest` before opening a pull request.

## License

This project is licensed under the **MIT License** — see [LICENSE](LICENSE) for details.
