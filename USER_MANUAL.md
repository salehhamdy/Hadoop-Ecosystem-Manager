<p align="center">
  <img src="assets/logo.svg" alt="Hadoop Ecosystem Manager logo" width="76">
</p>

<h1 align="center">Hadoop Ecosystem Manager — User Manual</h1>

Welcome to the **Hadoop Ecosystem Manager** (`hdfs_client`) user manual. This guide explains how to install, configure, connect, and use every workspace, tool manager, previewer, dashboard, terminal, and memory feature in the application.

---

## Table of Contents

1. [Installation & Launch](#1-installation--launch)
2. [Connection Bar & Profiles](#2-connection-bar--profiles)
3. [Workspace Tab (Host & HDFS Browser)](#3-workspace-tab-host--hdfs-browser)
4. [Rich File & Folder Preview](#4-rich-file--folder-preview)
5. [Ecosystem Tool & Command Panel](#5-ecosystem-tool--command-panel)
6. [Dynamic Tool Manager](#6-dynamic-tool-manager)
7. [Bottom Tabs (Output, Table, Transfers, Terminal, Log)](#7-bottom-tabs-output-table-transfers-terminal-log)
8. [Dashboard Tabs (Dashboard Conc & Full Dash)](#8-dashboard-tabs-dashboard-conc--full-dash)
9. [Docker Tab](#9-docker-tab)
10. [MemoDirectory Tab](#10-memodirectory-tab)
11. [Settings Tab](#11-settings-tab)
12. [Keyboard Shortcuts](#12-keyboard-shortcuts)
13. [Troubleshooting](#13-troubleshooting)

---

## 1. Installation & Launch

### Prerequisites
- Python **3.11+**
- Install core dependencies:
  ```bash
  pip install PySide6 requests
  ```
- Optional (for `.parquet` preview):
  ```bash
  pip install pyarrow
  ```

### Starting the Application
From the repository root, run:
```bash
python -m hdfs_client
```
(Or run `hdfs-client` directly if installed with `pip install -e .`.)

---

## 2. Connection Bar & Profiles

The top bar stays visible across all six top-level tabs (**Workspace**, **Dashboard Conc**, **Full Dash**, **Docker**, **MemoDirectory**, **Settings**):

- **Profile**: Selects a connection profile from `~/.hdfs_client/profiles.json`. If no file exists, a default `local-docker` profile is provided:
  - `host`: `localhost`
  - `port` (WebHDFS / NameNode UI): `9870`
  - `httpfs_port`: `14000`
  - `user`: `root`
  - `transport`: `auto` (tries HttpFS first; falls back to WebHDFS with DataNode host-map rewriting)
  - `docker`: `true`, `namenode_container`: `namenode`
- **User**: Override the acting HDFS username before connecting. (When set to `root`, the status bar shows `Warning: root user`.)
- **Connect / Disconnect**: Connects to HDFS, loads the `/` directory tree, updates the cluster health chip (`Healthy · N DNs`, `Safe Mode`, or `Degraded`), and logs `[connected]` / `[disconnected]` directly in the Terminal and MemoDirectory.
- **Test connection**: Runs diagnostics (Docker reachability, NameNode container state, published port, WebHDFS HTTP 200, Safe Mode check, and HttpFS/WebHDFS transfer path) and prints actionable hints to **Output**.
- **Commands (`Ctrl+K`)**: Opens the global Command Palette searching all 107 commands across 17 tools.
- **Terminal (`Ctrl+T`)**: Focuses the embedded Terminal tab.

### Custom Profiles
Create or edit `~/.hdfs_client/profiles.json` to add remote or non-Docker clusters:
```json
[
  {
    "name": "prod-cluster",
    "host": "namenode.example.com",
    "port": 9870,
    "httpfs_port": 14000,
    "user": "hdfs",
    "transport": "auto",
    "docker": false,
    "namenode_container": "",
    "host_map": {}
  }
]
```

---

## 3. Workspace Tab (Host & HDFS Browser)

The **Workspace** tab contains three resizable horizontal panes above the resizable bottom tabs:

1. **Host Pane (left)**:
   - Navigate local folders via the path bar (`Enter` to jump), **Up**, **Home**, **Open…**, or double-clicking a folder.
   - Toggle **Show hidden** to show/hide dotfiles and filter visible items with **Filter…**.
   - Click **Preview** (or press `Space`) to inspect any local file or folder.
   - Right-click for **Preview**, **Upload to HDFS**, **Open in Explorer**, and **Copy path**.
2. **Transfer Strip (center, visible in HDFS mode)**:
   - **Upload →**: Uploads the selected Host file into the selected HDFS directory.
   - **← Download**: Downloads the selected HDFS file into the current Host folder.
   - You can also **drag and drop** files directly between the Host and HDFS trees.
3. **HDFS Pane (middle, when Tool = HDFS)**:
   - Browse `/`, expand folders lazily, sort by `Name`, `Size`, `Owner`, `Permission`, or `Modified`, and filter with **Filter…**.
   - Toolbar actions: **Preview**, **Refresh (`F5`)**, **New folder**, **Rename (`F2`)**, **Delete (`Del`)**.
   - Double-click an HDFS file to open **Preview**; double-click the **Permission** column to open the interactive 3×3 UNIX permission editor (`rwx` / octal).
   - Right-click any HDFS item for quick actions (`stat`, `du`, `count`, `head`, `tail`, `checksum`, `blocks`, `merge`, `getmerge`, `chmod`, `chown`, `setrep`, `cp`, `mv`, `rm`).

---

## 4. Rich File & Folder Preview

Open Preview via the **Preview** button, `Space`, context menu, or double-clicking an HDFS file.

Supported formats:
- **Folders (Host & HDFS)**: Lists child entries with type, size, and modified date; double-click any child item to drill in.
- **PDF (`.pdf`)**: Interactive QtPdf viewer with **Prev / Next** page controls and zoom (`-`, `100%`, `+`).
- **Excel (`.xlsx`)**: Multi-sheet selector and table grid with full Unicode/Arabic support.
- **Word (`.docx`)**: Extracts paragraph text cleanly.
- **Spreadsheets / Delimited (`.csv`, `.tsv`)**: Structured sortable table view.
- **Parquet (`.parquet`)**: Schema and tabular preview (requires `pyarrow`).
- **Markdown (`.md`, `.markdown`)**: Rendered rich view with a **Raw** toggle.
- **Archives (`.zip`, `.jar`, `.tar`, `.tgz`) & Gzip (`.gz`)**: Lists archive contents or previews decompressed `.gz` text.
- **Images**: Zoomable viewer (`Fit`, `100%`, `-`, `+`).
- **Plain Text & Binary**: Encoding switcher (`Auto`, `UTF-8`, `UTF-16`, `Windows-1256 (Arabic)`, `Windows-1252`, `Hex`), `Ctrl+F` find/filter bar, and **Load more** (increments up to 4 MiB for large files).
- **Open externally**: Launches Host files directly or downloads HDFS files to a temporary folder and opens them in your OS default app.

---

## 5. Ecosystem Tool & Command Panel

Located on the right side of the **Workspace** tab:

- **Tool selector**: Switch between **HDFS** and 16 other Hadoop ecosystem tools (`YARN`, `MapReduce`, `Hive`, `Spark`, `HBase`, `Kafka`, `ZooKeeper`, `Sqoop`, `Flume`, `Oozie`, `Pig`, `Impala`, `Presto / Trino`, `Airflow`, `Ambari / Cloudera Manager`, `Other / Custom`).
- **Recent… dropdown**: Quickly re-select previously executed commands (persisted across sessions).
- **Filter & Category**: Filter the 107 commands by keyword or category.
- **Dynamic parameter form**: Auto-fills selected Host/HDFS paths via **Use selection** and builds a live **CLI Preview** with one-click **Copy CLI**.
- **Safety badges**: Every command is tagged `SAFE`, `CAUTION`, or `DESTRUCTIVE`. Destructive operations and actions targeting protected paths (`/`, `/user`, `/tmp`) require explicit confirmation, and deleting `/` is blocked.
- **5-Part Guide**: Shows Full command, What it does, Important flags, Practical example (**Use example**), and Variations & gotchas (**Explain**).
- **Run command (`Ctrl+Enter`)**: Executes HDFS commands over HttpFS/WebHDFS, Docker-backed Spark/Kafka/Airflow/Custom commands via `docker exec`, or prints a ready-to-run CLI guide for reference-only remote cluster tools.

---

## 6. Dynamic Tool Manager

When you change **Tool** in the Command Panel away from `HDFS`, the middle pane automatically switches to a tool-specific manager beside the Host pane:

- **Spark**: Probes Spark Standalone Master (`:8080/json/`), displays live worker/core/memory summary, Applications & Workers tables, **Open Spark UI**, **Use Host File** (auto-fills `spark-submit`), and **Master Logs**.
- **Kafka**: Lists KRaft broker status, topics, consumer groups, and Kafka UI link (`:8085`), with quick actions to create/inspect topics.
- **Airflow**: Probes `:8088/health` (metadatabase & scheduler status), lists DAGs, and opens the Airflow Web UI.
- **Other / Custom**: Displays all Docker containers with **Start**, **Stop**, **Restart**, and **View logs** actions (Stop/Restart ask for confirmation).
- **Reference tools (YARN, Hive, MapReduce, HBase, etc.)**: Displays probe status and clickable command rows that populate the Command Panel.

---

## 7. Bottom Tabs (Output, Table, Transfers, Terminal, Log)

- **Output**: Plain-text output from commands, diagnostics, guides, and container logs.
- **Table**: Sortable, filterable tabular listing for `ls` and `find` results; double-click rows to open folders/preview files, or click **Export CSV…**.
- **Transfers**: Live queue for uploads, downloads, copies, `merge`, and `getmerge` showing progress bar, transfer speed, status, **Cancel selected**, and **Clear finished**.
- **Terminal (`Ctrl+T`)**:
  - Short HDFS commands: `ls /`, `du /user`, `stat /path`, `head /path`, `put`, `get`, `merge`, `getmerge`, `mkdir`, `rm`, `blocks`, `report`, `help`, `clear`.
  - Switch tools: `/tool spark`, `/tool kafka`, `/tool hdfs`.
  - Direct CLI routing (Docker profiles): `hdfs dfs ...`, `spark-submit ...`, `kafka-topics ...`, `airflow ...`, or `!<shell cmd>` inside the NameNode container.
  - Supports `Up`/`Down` history and `Tab` completion for commands and known HDFS paths.
- **Log**: Rotating persistent log at `~/.hdfs_client/logs/hdfs_client.log` with level filter (`All`, `Info`, `OK`, `Error`), keyword search, **Open log folder**, and export to `.log`, `.txt`, `.json`, or `.csv`.

---

## 8. Dashboard Tabs (Dashboard Conc & Full Dash)

Switch to the **Dashboard** tab for a full-page overview of your cluster:

- **Header**: Active profile/user/transport summary, reachable service count, last-updated timestamp, **Auto-refresh** (`Off`, `5s`, `15s`, `30s` — automatically pauses when the tab is hidden), **Test connection**, **Run command (`Ctrl+K`)**, and **Refresh**.
- **Two Dashboard tabs**:
  - **Dashboard Conc**: Concise view showing the 5 core services (`HDFS`, `Spark`, `Kafka`, `Airflow`, `Jupyter`) plus a collapsible **Other ecosystem tools (12)** drawer.
  - **Full Dash**: Expanded ecosystem view showing all **16 Hadoop ecosystem services + Jupyter + Custom** in one unified grid by default.
  - **Left-click** any tile to jump to that tool in **Workspace**.
  - **Right-click** any tile to **Manage in Workspace**, **Open Web UI**, or run Docker **Start / Stop / Restart / View logs**.
- **Key Metrics**: 4 clickable summary cards (**HDFS capacity**, **Spark cluster**, **Kafka**, **Airflow**) with progress bars and status colors paired with text labels.
- **Running Applications & Active Transfers**: Combines live Spark applications and active HDFS file transfers.
- **Pipelines & Recent Commands**: Displays Airflow DAGs alongside recent commands/alerts (double-click or right-click to **Re-run** or **Copy CLI**).

---

## 9. Docker Tab

Switch to the **Docker** tab to manage and launch Docker containers directly from inside the app without leaving the workbench:

- **Grouped container tree & `Detected` badges**: Automatically groups containers by Docker Compose stack (e.g., `bigdata-lab`, `german_articles`) with collapsible child rows alongside standalone containers (`neo4j`), and marks every auto-configured container in the **`Detected`** column (`✓ HDFS (:9870)`, `✓ DataNode`, `✓ Spark (:8080)`, etc.).
- **Inline row actions & parallel stack logs**: Every Compose stack and container row includes direct **▶ Start**, **■ Stop**, **↻ Restart**, and **Logs** buttons right in the `Actions` column — no row selection required. Stack-level **Logs** fetches container logs concurrently in parallel.
- **Filter**: Search by stack name, container name, image, status, or port (matching stacks auto-expand), and filter by state (`All states`, `Running`, `Stopped`).
- **Multi-select & bulk controls**: Select one or more stacks/containers and click **Start selected**, **Stop selected**, **Restart**, or **Logs**, or use **Start all stopped** / **Stop all running**. Double-click a stopped container to start it, or a running container to view its logs inline.
- **Docker Compose**: Pick any `docker-compose.yml` via **Browse…** (remembered across sessions) and run **Compose Up (`-d`)** or **Compose Down** with inline output.
- **Auto-Configure Docker**: Click **Auto-Configure** in the Docker tab (or **Auto-Detect Docker** in **Settings**) — or leave *Auto-detect & configure Docker containers automatically* enabled in **Settings** (on by default) — to automatically discover any Hadoop, HttpFS, DataNode, Spark, Kafka, Airflow, Jupyter, YARN, Hive, HBase, ZooKeeper, or Trino containers and configure their container names, published ports, and DataNode `host_map` without manually editing config files.
- **Launch Docker Desktop**: If the Docker daemon is stopped on Windows, click **Launch Docker Desktop** right in the Docker header, wait a few seconds, and click **Refresh**.
- **Terminal Docker CLI**: You can also run `docker ps -a`, `docker start <container>`, or `docker compose up -d` directly from the embedded **Terminal (`Ctrl+T`)**.

---

## 10. MemoDirectory Tab

**MemoDirectory** is a persistent, chronological long-term memory timeline stored as UTF-8 **Newline-delimited JSON (`.ndjson`)** files grouped by day inside the `memo/` directory (`memo/YYYY-MM-DD.ndjson`).

- **Automatic capture**: Records connections, disconnects, diagnostics, commands, terminal runs, file actions (`mkdir`, `rename`, `delete`, previews, log exports), transfers, and container tasks with exact `YYYY-MM-DD HH:MM:SS` timestamps and outcomes (`OK`, `INFO`, `WARN`, `ERROR`).
- **Manual capture**: Click **+ Add memory** to log a `Decision`, `Conversation`, `Task`, `Outcome`, `Action`, or `File` entry with a title and optional detail.
- **Search & filter**: Filter newest-to-oldest entries by keyword, type, time period (`All time`, `Today`, `Last 7 days`, `Last 30 days`, or `Custom range` with calendar date pickers), and outcome.
- **Export**: Click **Export…** to save the filtered memory timeline as `.ndjson`, Markdown (`.md`), `.json`, or `.csv`.
- **Context menu**: Right-click any memory card to copy its summary or full detail.

---

## 11. Settings Tab

The **Settings** tab uses a two-column layout with a sticky left navigation bar and auto-saving controls:

- **User**: Set your **Display name** (updates the initials avatar and status bar), **HDFS user** (shows an amber warning when running as `root`), **Start folder in HDFS** (automatically opened after connecting), or click **Clear history** to clear recent commands.
- **Connection**: Switch, create (**+ New**), or **Delete** connection profiles (`~/.hdfs_client/profiles.json`), edit Host / WebHDFS / HttpFS ports and NameNode container, pick **Transport** (`auto` / `httpfs` / `webhdfs`), toggle **Docker integration** and **Auto-detect & configure Docker containers**, choose the **Connection heartbeat** (`Off` / `5s` / `10s` / `30s`), run **Auto-Detect Docker**, inspect the **Auto-detected containers** table, and run **Test connection**.
- **Appearance**: Adjust **Density** (`Comfortable` / `Compact`), **Text size** (`Small` / `Medium` / `Large`), and **Show hidden files in the Host pane**.
- **Commands and safety**: Toggle destructive confirmations, live CLI preview visibility, and root user status warnings, and add or remove (`×`) **Protected paths** (`/` is always protected).
- **Dashboard & paths**: Configure **Auto-refresh** (`Auto: Off` / `5s` / `15s` / `30s`), **Startup tab**, default `docker-compose.yml` path, and open **MemoDirectory** or **Log** folders.
- **Notifications & Keyboard shortcuts**: Toggle command, transfer, and disconnect alert banners, view all shortcuts, or click **Reset to defaults**.

---

## 12. Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+K` | Open global Command Palette |
| `Ctrl+T` | Focus embedded Terminal |
| `Ctrl+Enter` | Run current command in Command Panel |
| `Ctrl+L` | Focus Host or HDFS path bar |
| `Space` | Preview selected Host or HDFS file/folder |
| `F5` | Refresh HDFS directory tree |
| `F2` | Rename selected HDFS item |
| `Delete` | Delete selected HDFS item (with confirmation) |
| `Ctrl+F` | Focus Find/Filter bar inside Preview dialog |

---

## 13. Troubleshooting

- **NameNode Safe Mode banner appears**: Writes are blocked until HDFS leaves safe mode. Click **`×`** to dismiss the banner, or wait for DataNodes to register — the banner clears automatically once NameNode reports healthy.
- **Uploads/downloads fail with DataNode hostname errors in Docker**: Ensure HttpFS is running on port `14000` (with `transport: "auto"` or `"httpfs"`), or configure `host_map` in `~/.hdfs_client/profiles.json` to map internal DataNode `host:port` pairs to `localhost:<published_port>`.
- **Spark / Kafka / Airflow commands report container not running**: Start the corresponding container from the **Dashboard** tile right-click menu or **Other / Custom** Docker manager, or click **Copy CLI** to execute the command on a remote cluster.
- **Parquet preview unavailable**: Install `pyarrow` (`pip install pyarrow`) and reopen the preview.
- **Windows taskbar shows Python icon**: Launch via `python -m hdfs_client.gui.main_window` in a fresh window (if previously pinned under `python.exe`, unpin the old shortcut so Windows picks up the explicit AppUserModelID icon).
