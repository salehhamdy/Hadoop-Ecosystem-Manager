# Hadoop Ecosystem Manager

A desktop workbench built with **Python** and **PySide6** for managing **HDFS** and the broader **Hadoop ecosystem** (Spark, Kafka, Airflow, Docker, and 13 additional ecosystem tools) over **HttpFS** and **WebHDFS**, featuring a live cluster dashboard, rich file/folder preview, interactive terminal, and a persistent chronological memory log (**MemoDirectory**).

---

## Features

- **Dual-Pane Host & HDFS Browser**: Browse local and HDFS trees side by side with drag-and-drop uploads/downloads, live transfer queue with speed & cancel controls, inline filtering, column sorting, and UNIX permission editing.
- **Smart Transport (`auto`)**: Prefers **HttpFS** (`:14000`) to avoid Docker DataNode redirect issues and falls back automatically to **WebHDFS** (`:9870`) with configurable host-map rewriting.
- **107 Commands Across 17 Ecosystem Tools**:
  - **40 HDFS commands** including `ls`, `stat`, `du`, `df`, `count`, `head`, `tail`, `cat`, `text`, `find`, `checksum`, `put`, `get`, `merge`, `getmerge`, `move_from_local`, `move_to_local`, `cp`, `mv`, `mkdir`, `rmdir`, `rm`, `chmod`, `chown`, `setrep`, `getfacl`, `setfacl`, `blocks`, `fsck`, `safemode`, `snapshot`, `quota`, `balancer`, `expunge`, and `cluster_report`.
  - **16 additional ecosystem tools**: YARN, MapReduce, Hive, Spark, HBase, Kafka, ZooKeeper, Sqoop, Flume, Oozie, Pig, Impala, Presto / Trino, Airflow, Ambari / Cloudera Manager, and Other / Custom — with `Ctrl+K` Command Palette, risk badges (`SAFE` / `CAUTION` / `DESTRUCTIVE`), CLI preview, and 5-part command guides.
- **Dynamic Tool Manager**: Automatically swaps the middle pane when switching tools to inspect live **Spark Standalone** apps/workers, **Kafka** topics/consumer groups, **Airflow** health/DAGs, and **Docker** containers (`Start`, `Stop`, `Restart`, `View logs`).
- **Rich File & Folder Preview**: Preview Host and HDFS folders, `.pdf`, `.xlsx` (multi-sheet), `.docx`, `.csv`/`.tsv`, `.parquet`, `.md` (rendered & raw), `.zip`/`.jar`/`.tar`/`.gz`, images, plain text (with encoding switcher including UTF-8, UTF-16, Windows-1256 Arabic, and Hex), plus `Ctrl+F` search and **Open externally**.
- **Ecosystem Dashboard Tab**: Full-page cluster overview showing live service tiles, collapsible ecosystem tools, 4 key metric cards (HDFS capacity, Spark cluster, Kafka, Airflow), running applications & active transfers, Airflow pipelines, recent commands/alerts, and configurable auto-refresh.
- **MemoDirectory Tab**: Persistent, day-grouped chronological memory stored as UTF-8 **Newline-delimited JSON (`.ndjson`)** inside `memo/`, automatically logging connections, commands, files, transfers, terminal runs, and container tasks, with manual decision/note capture, keyword/type/date-range filters, and `.ndjson` / `.md` / `.json` / `.csv` export.
- **Embedded Terminal (`Ctrl+T`)**: Run short HDFS commands, `hdfs dfs ...`, container-routed `spark-submit` / `kafka-topics` / `airflow`, or `!<cmd>` shell passthrough with command history and tab completion.

---

## Requirements

- **Python 3.11+**
- Required packages:
  - `PySide6`
  - `requests`
- Optional packages:
  - `pyarrow` (for `.parquet` file preview)
- Optional runtime:
  - **Docker** CLI on `PATH` for local Docker diagnostics, live Spark/Kafka/Airflow execution, and container controls.

---

## Installation & Quick Start

```bash
git clone https://github.com/salehhamdy/Hadoop-Ecosystem-Manager.git
cd Hadoop-Ecosystem-Manager
pip install -r requirements.txt
# Or install as a package (adds the `hdfs-client` launcher; include `[parquet]` for Parquet preview):
# pip install -e ".[parquet]"
```

Launch the desktop application:

```bash
python -m hdfs_client.gui.main_window
```

By default, the app loads the `local-docker` profile (`host=localhost`, WebHDFS `:9870`, HttpFS `:14000`, `user=root`, `transport=auto`). Click **Test connection** to run diagnostics, then click **Connect**.

---

## Project Structure

```text
.
├── hdfs_client/
│   ├── core/                # WebHDFS/HttpFS transport, FileSystem operations, error mapping
│   │   ├── errors.py
│   │   ├── filesystem.py
│   │   └── webhdfs.py
│   ├── gui/                 # PySide6 desktop interface
│   │   ├── branding.py      # Vector logo & Windows taskbar AppUserModelID
│   │   ├── command_panel.py # Dynamic command forms, PermWidget, Ctrl+K Command Palette
│   │   ├── dashboard_tab.py # Full-page Hadoop Ecosystem Dashboard tab
│   │   ├── main_window.py   # MainWindow entry point (Workspace | Dashboard | MemoDirectory)
│   │   ├── memo_tab.py      # MemoDirectory day-grouped timeline UI
│   │   ├── preview.py       # Multi-format File & Folder Preview dialog
│   │   ├── terminal_widget.py
│   │   ├── tool_workspace.py # Live probes & dynamic per-tool manager
│   │   ├── widgets.py       # Stylesheet, ResultTable, TransfersPanel, drag-and-drop trees
│   │   └── workers.py       # Background QRunnable worker task
│   ├── commands.py          # 40 HDFS command definitions & parameter validation
│   ├── console.py           # Terminal parser & ecosystem command router
│   ├── diagnostics.py       # 6-step Docker/NameNode/WebHDFS/HttpFS connection checks
│   ├── ecosystem.py         # 17-tool / 107-command catalog with CLI guides
│   ├── logger.py            # Rotating application log with .log/.json/.csv export
│   ├── memo.py              # Persistent UTF-8 NDJSON MemoStore (memo/YYYY-MM-DD.ndjson)
│   └── profile.py           # Profile loader/saver & auto HttpFS/WebHDFS transport factory
├── README.md
├── USER_MANUAL.md
└── LICENSE
```

---

## Documentation

See the full **[User Manual](USER_MANUAL.md)** for detailed instructions on profiles, HDFS operations, file preview, ecosystem tool management, Dashboard monitoring, MemoDirectory, keyboard shortcuts, and troubleshooting.

---

## License

This project is licensed under the **MIT License** — see the [LICENSE](LICENSE) file for details.
