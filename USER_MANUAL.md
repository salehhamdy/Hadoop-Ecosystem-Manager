# HDFS Client — User Manual

**Version:** 2.0  
**Application:** HDFS Client (HDFS Explorer & Hadoop Ecosystem Control Panel)  
**Technology:** Python 3.10+ · PySide6 (Qt 6) · HttpFS / WebHDFS REST API · Docker CLI

---

## Table of Contents

1. [Introduction](#1-introduction)
2. [System Requirements](#2-system-requirements)
3. [Installation & Setup](#3-installation--setup)
4. [Quick Start](#4-quick-start)
5. [UI Walkthrough](#5-ui-walkthrough)
   - [5.1 Connection / Profile Bar](#51-connection--profile-bar)
   - [5.2 Main View Tabs](#52-main-view-tabs)
   - [5.3 Dual-Pane File Explorer](#53-dual-pane-file-explorer)
   - [5.4 Ecosystem Tool & Command Panel](#54-ecosystem-tool--command-panel)
   - [5.5 Bottom Dock: Output, Table, Transfers, Terminal & Log](#55-bottom-dock-output-table-transfers-terminal--log)
   - [5.6 Dashboards, Docker, MemoDirectory & Settings Tabs](#56-dashboards-docker-memodirectory--settings-tabs)
6. [Working with the File Explorer](#6-working-with-the-file-explorer)
   - [6.1 Browsing Host and HDFS Filesystems](#61-browsing-host-and-hdfs-filesystems)
   - [6.2 Uploading Files (Host → HDFS)](#62-uploading-files-host--hdfs)
   - [6.3 Downloading Files (HDFS → Host)](#63-downloading-files-hdfs--host)
   - [6.4 Creating Directories, Renaming & Deleting](#64-creating-directories-renaming--deleting)
   - [6.5 Viewing File Properties, Permissions & Inline Preview](#65-viewing-file-properties-permissions--inline-preview)
   - [6.6 Drag-and-Drop Operations](#66-drag-and-drop-operations)
7. [Using the Ecosystem Command Launcher](#7-using-the-ecosystem-command-launcher)
   - [7.1 Selecting a Tool, Category & Command](#71-selecting-a-tool-category--command)
   - [7.2 Filling Parameters, Custom Criteria & HDFS Browse](#72-filling-parameters-custom-criteria--hdfs-browse)
   - [7.3 Reading, Editing & Sending the CLI Preview](#73-reading-editing--sending-the-cli-preview)
   - [7.4 Saving & Recalling Favorite Commands](#74-saving--recalling-favorite-commands)
   - [7.5 Complete Supported Ecosystem Tools Reference](#75-complete-supported-ecosystem-tools-reference)
   - [7.6 Worked Examples (HDFS, YARN, Spark, Hive, Kafka, Elasticsearch)](#76-worked-examples-hdfs-yarn-spark-hive-kafka-elasticsearch)
8. [Connection Profiles](#8-connection-profiles)
   - [8.1 Using the `local-docker` Profile & Auto-Detect Docker](#81-using-the-local-docker-profile--auto-detect-docker)
   - [8.2 Creating a Custom Remote Profile](#82-creating-a-custom-remote-profile)
   - [8.3 Saving, Switching & Deleting Profiles](#83-saving-switching--deleting-profiles)
9. [Output, Table, Transfers, Terminal & Log](#9-output-table-transfers-terminal--log)
   - [9.1 Reading Command Output & Structured Tables](#91-reading-command-output--structured-tables)
   - [9.2 Using the Tool-Aware Embedded Terminal](#92-using-the-tool-aware-embedded-terminal)
   - [9.3 Monitoring & Cancelling Transfers](#93-monitoring--cancelling-transfers)
   - [9.4 Exporting Logs & Clearing Session History](#94-exporting-logs--clearing-session-history)
10. [Keyboard Shortcuts](#10-keyboard-shortcuts)
11. [Troubleshooting](#11-troubleshooting)
12. [Frequently Asked Questions (FAQ)](#12-frequently-asked-questions-faq)
13. [Glossary](#13-glossary)

---

## 1. Introduction

**HDFS Client** (also known as **HDFS Explorer**) is a cross-platform desktop application built with Python and PySide6 (Qt 6) that gives data engineers, students, and analysts a unified graphical interface for an entire Hadoop and Big Data ecosystem.

Rather than switching between `docker exec`, `hdfs dfs`, `spark-submit`, `beeline`, `kafka-topics.sh`, `curl`, and half a dozen web UIs, HDFS Client combines:

- **A dual-pane file explorer** for browsing your local computer (**Host**) alongside remote **HDFS** directories via **HttpFS** (or WebHDFS with automatic DataNode redirect rewriting).
- **An Ecosystem Tool & Command launcher** covering **19 Big Data tools** (HDFS, YARN, MapReduce, Hive, Spark, HBase, Kafka, ZooKeeper, Sqoop, Flume, Oozie, Pig, Impala, Presto / Trino, Airflow, Ambari / Cloudera Manager, Elasticsearch, Logstash, and Other / Custom) with dynamic forms, live CLI previews, risk badges, and 5-part inline command guides.
- **A tool-aware embedded Terminal** whose prompt, container target, and tab completions adapt automatically to whichever tool you are working with (`hdfs>`, `spark>`, `kafka>`, `hive>`, `es>`, `logstash>`, etc.).
- **Cluster control & observability tabs**: **Dashboard Conc** (concise operational overview), **Full Dash** (20-tile ecosystem monitor), **Docker** (Docker Desktop-style Compose stack manager), **MemoDirectory** (searchable history of commands, transfers, and notes), and **Settings** (profiles, preferences, protected paths, and one-click Docker auto-detection).

### Who Is This Tool For?
- **Learners & Data Engineering Students** running a local Dockerized Hadoop lab who want visual feedback while learning exact CLI syntax via the live **CLI Preview** and **Explain** guide.
- **Data Engineers & Analysts** who routinely upload datasets, inspect Parquet/CSV/JSON/GZ files, submit Spark or MapReduce jobs, check Kafka topics, or query Elasticsearch without memorizing every flag.
- **Cluster Operators** managing multi-container Docker stacks who need one-click container start/stop/logs and instant health diagnostics.

---

## 2. System Requirements

### Software Requirements

| Component | Minimum Requirement | Recommended |
| :--- | :--- | :--- |
| **Operating System** | Windows 10/11, macOS 12+, or Linux (X11/Wayland) | Windows 11 / Ubuntu 22.04+ |
| **Python** | Python 3.10 | Python 3.11 – 3.13 |
| **GUI Runtime** | PySide6 (Qt 6) | Installed via `requirements.txt` |
| **Docker** | Docker Desktop or Docker Engine (for local clusters) | Docker Desktop 4.x with Compose v2 |
| **Hadoop Cluster** | Hadoop 2.x or 3.x with HttpFS (`:14000`) or WebHDFS (`:9870` / `:50070`) | Hadoop 3.x + HttpFS enabled |

### Network Ports

| Service | Default Port | Transport / Purpose |
| :--- | :---: | :--- |
| **HttpFS** | `14000` | Single-endpoint REST gateway to HDFS (no DataNode redirects) |
| **HDFS NameNode WebHDFS / UI** | `9870` (Hadoop 3) / `50070` (Hadoop 2) | WebHDFS REST API & JMX cluster metrics |
| **HDFS DataNode(s)** | `9864`, `9865`, … | Required for WebHDFS direct reads/writes if HttpFS is off |
| **Spark Master Web UI** | `8080` | Spark Standalone cluster status & apps |
| **Kafka / Kafka UI** | `9094` / `8085` | External Kafka broker & Kafka UI |
| **Airflow Webserver** | `8088` | Airflow REST health & DAG UI |
| **JupyterLab** | `8888` | Notebook server status |
| **Elasticsearch** | `9200` | REST API (`/_cluster/health`, `/_cat/indices`, `/_search`) |
| **Logstash** | `9600` (API) / `5044` (Beats) | Monitoring API (`/_node/stats/pipelines`) |
| **YARN / Hive / HBase / Trino / ZooKeeper** | `8088` / `10002` / `16010` / `8080` / `2181` | Optional ecosystem service endpoints |

> [!NOTE]
> **Why HttpFS?** Standard WebHDFS returns HTTP `307 Temporary Redirect` pointing to internal Docker container hostnames (such as `http://datanode:9864`). **HttpFS** proxies all file data through a single port (`14000`), avoiding Docker hostname issues entirely. If HttpFS is not running, HDFS Client automatically falls back to WebHDFS and rewrites DataNode redirects using your profile's `host_map`.

---

## 3. Installation & Setup

### Step 1: Clone the Repository

```bash
git clone https://github.com/salehhamdy/Hadoop-Ecosystem-Manager.git
cd Hadoop-Ecosystem-Manager
```

### Step 2: Create a Virtual Environment & Install Python Dependencies

```bash
python -m venv .venv

# Windows (PowerShell)
.\.venv\Scripts\Activate.ps1

# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

### Step 3: Start Your Dockerized Hadoop Cluster

If you have a `docker-compose.yml` for your Hadoop / Big Data lab:

```bash
docker compose up -d
```

Or pull and start a standalone Hadoop NameNode container with WebHDFS (`9870`) and HttpFS (`14000`) published:

```bash
docker pull apache/hadoop:3
docker run -d --name namenode \
  -p 9870:9870 -p 14000:14000 -p 9864:9864 \
  apache/hadoop:3
```

### Step 4: Enable HttpFS and Expose Port `14000`

Inside your Hadoop container (or via a dedicated `httpfs` service in `docker-compose.yml`), start the HttpFS daemon:

```bash
docker exec -it namenode hdfs --daemon start httpfs
# (On Hadoop 2.x images: docker exec -it namenode httpfs.sh start)
```

Verify HttpFS is responding on port `14000`:

```bash
curl "http://localhost:14000/webhdfs/v1/?op=LISTSTATUS&user.name=root"
```

You should receive a JSON response containing `"FileStatuses": {"FileStatus": [...]}`.

> [!TIP]
> Ensure port `14000:14000` is published in your container's `ports:` section. If HttpFS is not installed in your image, leave **Transport** set to `auto` — HDFS Client will automatically fall back to WebHDFS on port `9870` (or `50070`) and map DataNode ports for you.

### Step 5: Launch HDFS Client

```bash
python -m hdfs_client
```

*(If your distribution includes a `main.py` launcher script at the root, `python main.py` launches the same window.)*

On first launch, if Docker Desktop is running, HDFS Client automatically scans your containers in the background (`Auto-Detect Docker`) and maps NameNode, HttpFS, DataNodes, Spark, Kafka, Airflow, Elasticsearch, Logstash, and other detected services onto your active profile.

---

## 4. Quick Start

Follow these steps to connect to your cluster, browse HDFS, and run your first command in under 2 minutes:

1. **Launch the application** with `python -m hdfs_client`.
2. **Verify your profile** in the top bar: ensure **Profile** is set to `local-docker` and **User** is `root` (or your cluster username).
3. *(Optional)* Click **Test connection** to run step-by-step diagnostics (Docker daemon → NameNode container → Port → WebHDFS → Safe Mode → HttpFS/DataNode path).
4. Click **Connect**.
   - The status indicator on the far right turns green (**`● Connected (HttpFS)`** or **`● Connected (WebHDFS)`**).
   - The **Cluster:** health chip updates with live DataNode count and capacity.
   - The **HDFS** tree populates with `/` and its subdirectories.
5. **Browse HDFS:** Click the expand arrow next to `/` in the **HDFS** pane, or double-click any folder to inspect its contents.
6. **Run your first command:**
   - In the right-hand **Ecosystem Tool & Command** panel, leave **Tool** set to `HDFS`.
   - Select `List directory (ls)` from the command dropdown.
   - Review the live command in the **CLI Preview** box (`hdfs dfs -ls /`).
   - Click **Run command Ctrl+Enter** (or press `Ctrl+Enter`).
   - View the formatted output in the **Output** tab and structured rows in the **Table** tab at the bottom of the window.

---

## 5. UI Walkthrough

The main window is organized into four regions: the **Connection / Profile Bar** (top), the **Main View Tabs** (center workspace), the **Ecosystem Tool & Command Panel** (right), and the **Output / Table / Transfers / Terminal / Log Dock** (bottom).

### 5.1 Connection / Profile Bar

Located across the top of the application window:

| UI Element | Description |
| :--- | :--- |
| **Profile** dropdown | Selects the active connection profile (e.g. `local-docker`, `remote`, or any custom profile created in **Settings**). |
| **User** input | Overrides the acting HDFS username (`user.name` query parameter sent to HttpFS/WebHDFS, default `root`). |
| **Connect** button | Opens a live connection using the selected profile and loads the `/` directory tree. |
| **Disconnect** button | Closes the active session, clears the HDFS tree, and stops background heartbeat polling. |
| **Test connection** button | Runs the 6-step diagnostic check and prints a pass/fail checklist with plain-language hints in **Output**. |
| **Commands (Ctrl+K)** button | Opens the fuzzy **Command Palette** modal to search and jump to any command across all 19 tools. |
| **Terminal (Ctrl+T)** button | Switches to the Workspace view, activates the bottom **Terminal** tab, and focuses the command prompt. |
| **`Cluster: --`** health chip | Displays live cluster summary (`Live DNs · Used/Total`) once connected. |
| **`● Disconnected` / `● Connected`** button | Live connection status indicator (red dot when disconnected, green dot when connected). Clicking it runs **Test connection**. |

> [!WARNING]
> If the NameNode enters **Safe Mode**, a dismissible yellow alert banner appears directly below the Connection Bar (`NameNode is in safe mode: writes will fail until DataNodes register.`). Click `×` to dismiss it for the current session.

---

### 5.2 Main View Tabs

Directly below the Connection Bar, six top-level tabs switch the main content area:

| Tab | Purpose |
| :--- | :--- |
| **Workspace** | The primary dual-pane **Host** + **HDFS** file explorer (or dynamic **Tool Manager** when a non-HDFS tool is selected) alongside the **Ecosystem Tool & Command** panel and bottom dock. |
| **Dashboard Conc** | Concise cluster overview showing primary services (HDFS, Spark, Kafka, Airflow, Jupyter), key metrics, recent activity feed, and active transfers. |
| **Full Dash** | Complete **20-tile** ecosystem dashboard monitoring every supported Hadoop/Big Data service (including Elasticsearch & Logstash), with configurable **Auto** refresh (`Off`, `5s`, `15s`, `30s`) and right-click container actions. |
| **Docker** | Docker Desktop-style container manager grouped by Compose project, with inline `▶ Start`, `■ Stop`, `↻ Restart`, and `Logs` actions, a **Detected** role column, and Compose file controls. |
| **MemoDirectory** | Persistent, searchable audit log of executed commands, file transfers, terminal sessions, and manual notes grouped by day, with JSON/Markdown export. |
| **Settings** | Profile editor (**+ New**, **Delete**, **Save**), **Auto-Detect Docker**, transport/port configuration, protected HDFS paths, and UI behavior preferences. |

---

### 5.3 Dual-Pane File Explorer

Displayed inside the **Workspace** tab when **Tool** is set to `HDFS`:

#### Left Pane — Host (Local) Filesystem
- **Host path bar:** Displays and accepts any local directory path; press `Enter` to jump directly.
- **Up** button: Navigates to the parent local folder.
- **Home** button: Jumps to your OS user home directory.
- **Open…** button: Opens the native OS folder chooser dialog.
- **Preview** button: Opens the inline **File Preview** dialog for the selected local file or folder (`Space`).
- **Filter…** box: Live filename filter for the currently visible local tree.
- **Show hidden** checkbox: Toggles display of dotfiles and hidden OS files.
- **Host tree columns:** `Name`, `Size`, `Date Modified`.

#### Center Transfer Strip
- **Upload →** button: Uploads the selected local file(s) from **Host** into the currently selected **HDFS** folder.
- **← Download** button: Downloads the selected file(s) from **HDFS** into the currently selected **Host** folder.

#### Right Pane — HDFS Filesystem
- **HDFS path bar:** Displays and accepts any HDFS path (e.g. `/user/root/data`); press `Enter` to navigate (`Ctrl+L` to focus).
- **Preview** button: Opens the inline **File Preview** dialog for the selected HDFS file or folder (`Space`).
- **Refresh** button: Reloads the HDFS tree (`F5`).
- **Filter…** box: Live filter across loaded HDFS items.
- **New folder** button: Prompts for a directory name and creates it under the selected HDFS path.
- **Rename** button: Renames or moves the selected HDFS file/folder (`F2`).
- **Delete** button: Permanently deletes the selected HDFS item(s) (`Del`, with confirmation dialog for protected paths).
- **HDFS tree columns:** `Name`, `Size`, `Owner`, `Permission`, `Modified`.

> [!NOTE]
> When you switch the **Tool** dropdown in the right panel away from `HDFS` (for example to `Spark`, `Kafka`, `Airflow`, `Elasticsearch`, or `YARN`), the center HDFS pane smoothly transforms into a dedicated **Tool Manager** displaying live status badges, workers/topics/DAGs/commands, and one-click actions for that tool. Switching **Tool** back to `HDFS` restores the HDFS tree immediately.

---

### 5.4 Ecosystem Tool & Command Panel

Docked on the right side of the **Workspace** tab:

- **Header & Risk Badge:** Shows `SAFE` (green), `CAUTION` (amber), or `DESTRUCTIVE` (red) based on the currently selected command.
- **Tool** dropdown: Selects any of the **19 supported tools** (`HDFS`, `YARN`, `MapReduce`, `Hive`, `Spark`, `HBase`, `Kafka`, `ZooKeeper`, `Sqoop`, `Flume`, `Oozie`, `Pig`, `Impala`, `Presto / Trino`, `Airflow`, `Ambari / Cloudera Manager`, `Elasticsearch`, `Logstash`, `Other / Custom`).
- **Recent…** dropdown: Lists your last 8 executed commands for one-click recall.
- **Saved…** row:
  - **Saved…** dropdown: Persistent list of your bookmarked custom commands (restoring tool, parameters, custom criteria, and exact edited CLI across sessions).
  - **★ Save** button: Saves the current command configuration under a custom favorite name.
  - **✕** button: Removes a saved favorite.
- **Filter commands…** box: Filters commands within the active tool by keyword, ID, or description.
- **Category** & **Command** dropdowns: Narrow commands by category (`All`, `Browse`, `Transfer`, `Admin`, `Query`, etc.) and pick the exact operation.
- **Dynamic Parameter Form:** Renders typed inputs for the chosen command:
  - `hdfs_path` fields include **Browse…** (live HDFS folder/file browser) and **Use sel** (fills from current HDFS tree selection).
  - `local_path` fields include **Browse…** (OS file/folder picker) and **Use sel** (fills from current Host tree selection).
  - `perm` fields render an interactive **3×3 Owner/Group/Others R/W/X checkbox grid** synced bidirectionally with an octal input (`755`).
  - `int`, `bool`, `choice`, and `text` fields validate inputs before execution.
- **Custom criteria** field: Appends any optional extra flags or arguments (e.g. `--outputformat=csv2`, `-D mapreduce.job.reduces=4`) directly to the CLI preview.
- **CLI Preview box & buttons:**
  - Multi-line, word-wrapping, **editable** monospace box showing the exact command from first character to last.
  - **Copy CLI** button: Copies the full command (including custom criteria and manual edits) to the clipboard.
  - **→ Terminal** button: Switches to the embedded **Terminal** tab and executes the exact CLI preview command immediately.
- **5-Part Command Reference Guide:** Read-only guide showing *Full command*, *What it does*, *Important flags*, *Practical example*, and *Variations & gotchas*.
- **Bottom Action Row:**
  - **Explain** button: Sends the full 5-part reference guide to the bottom **Output** tab.
  - **Use example** button: Copies the practical example command to the clipboard.
  - **Run command Ctrl+Enter** button: Validates parameters and executes the command (color-coded to match the risk badge).

---

### 5.5 Bottom Dock: Output, Table, Transfers, Terminal & Log

Five tabs run along the bottom of the **Workspace** view:

| Tab | Description |
| :--- | :--- |
| **Output** | Displays formatted plain-text output from the most recent command, diagnostic report, or **Explain** reference. |
| **Table** | Displays structured tabular results (for commands like `ls`, `find`, `du`) with sortable columns, CSV export, and double-click-to-navigate/preview. |
| **Transfers** | Live queue of uploads and downloads showing direction, source, destination, progress bar, status (`Running`, `Done`, `Cancelled`, `Failed`), right-click **Cancel**, and **Clear finished**. |
| **Terminal** | Interactive, tool-aware command console with color-coded prompts (`hdfs>`, `spark>`, `kafka>`, `hive>`, `es>`, `logstash>`, etc.), `Up`/`Down` command history, `Tab` autocompletion for commands and HDFS paths, `Run`, and `Clear`. |
| **Log** | Persistent session event log with timestamps, severity filter (`All`, `INFO`, `OK`, `WARN`, `ERROR`), **Export log**, **Open folder**, and **Clear**. |

---

### 5.6 Dashboards, Docker, MemoDirectory & Settings Tabs

- **Dashboard Conc:** Displays the 5 primary lab services (**HDFS**, **Spark**, **Kafka**, **Airflow**, **Jupyter**), HDFS storage capacity card, active applications/transfers, and recent command feed. Clicking any card drills straight into that tool in **Workspace**.
- **Full Dash:** Displays a responsive grid of **20 ecosystem tiles** (all 18 named services + Jupyter + `+ Add / manage custom tool`). Right-click any tile to **Manage in Workspace**, **Open Web UI**, or **Start / Stop / Restart / View logs** on its backing container.
- **Docker:** Lists all local containers grouped under their Docker Compose stack headers with inline stack-level and per-container `▶ Start`, `■ Stop`, `↻`, and `Logs` controls, a **Detected** column showing auto-mapped service roles, and an inline log viewer.
- **MemoDirectory:** Searchable, day-grouped timeline of every command, transfer, terminal command, and manual note with category filters and **Export**.
- **Settings:** Sectioned settings page (**Connection & Profiles**, **Auto-Detect Docker**, **Behavior & Safety**, **Protected Paths**) where changes take effect live.

---

## 6. Working with the File Explorer

### 6.1 Browsing Host and HDFS Filesystems

1. **Local browsing (Host pane):**
   - Click the expand arrow next to any folder, or double-click a folder to drill into it.
   - Type a path directly in the **Host** path bar and press `Enter`, or click **Up**, **Home**, or **Open…**.
   - Use **Filter…** to narrow visible entries and toggle **Show hidden** to reveal dotfiles.
2. **Remote browsing (HDFS pane):**
   - Click **Connect** first.
   - Expand folders in the **HDFS** tree to lazy-load children from HttpFS/WebHDFS.
   - Type any HDFS path (e.g. `/user/root`) into the **HDFS** path bar (shortcut: `Ctrl+L`) and press `Enter`.
   - Click **Refresh** (`F5`) at any time to synchronize with external cluster writes.

### 6.2 Uploading Files (Host → HDFS)

**Method A — Transfer Strip Button:**
1. Select the target folder in the **HDFS** pane (e.g. `/data/raw`).
2. Select a file in the **Host** pane.
3. Click **Upload →** in the center strip.
4. Track progress in the bottom **Transfers** tab and status bar.

**Method B — Context Menu or Command Panel:**
- Right-click a file in the **Host** pane and choose **Upload to HDFS**.
- Or select `Upload file (put)` in the **Ecosystem Tool & Command** panel, click **Browse…** for **Local file**, click **Browse…** for **HDFS destination**, toggle **Overwrite** if needed, and click **Run command Ctrl+Enter**.

### 6.3 Downloading Files (HDFS → Host)

1. Select the target local folder in the **Host** pane.
2. Select one or more files in the **HDFS** pane.
3. Click **← Download** (or right-click the HDFS file → **Download to Host**).
4. Monitor transfer progress in the **Transfers** tab.

### 6.4 Creating Directories, Renaming & Deleting

- **Create directory:** Select a parent folder in the **HDFS** pane, click **New folder** (or right-click → **New folder**), enter the folder name, and press `Enter`.
- **Rename / Move:** Select an HDFS item, press `F2` (or click **Rename**), enter the new name or full HDFS path, and confirm.
- **Delete:** Select an HDFS item and press `Del` (or click **Delete**).

> [!WARNING]
> HDFS deletions via HttpFS/WebHDFS bypass HDFS Trash and are **permanent**. Paths listed in **Settings → Protected Paths** (such as `/` and `/user`) always prompt for explicit confirmation, and deleting `/` is blocked outright.

### 6.5 Viewing File Properties, Permissions & Inline Preview

- **Inline Preview (`Space` or double-click a file):**
  - Supports **plain text**, **CSV/TSV** (rendered as a searchable table), **JSON** (pretty-printed), **Parquet** (columnar table preview), **Gzip/Zip/Tar archives** (member table), **Images** (PNG/JPG/GIF/WebP with zoom), **PDF** (page navigation & zoom), **DOCX**, and **hex dump** for binary files.
  - Press `Ctrl+F` inside the preview dialog to search text; click **Copy** or **Open externally** as needed.
- **Permissions (`chmod`):** Double-click the **Permission** column of an HDFS item (or select `Change permissions (chmod)` in the Command Panel) to edit permissions using the interactive **3×3 R/W/X checkbox grid**.
- **Detailed metadata (`stat` / `blocks` / `checksum`):** Right-click any HDFS item for quick actions or run `stat`, `blocks`, or `checksum` from the Command Panel.

### 6.6 Drag-and-Drop Operations

- **Upload by drag-and-drop:** Drag one or more files from the **Host** pane (or directly from Windows Explorer / macOS Finder / Linux file manager) and drop them onto any folder in the **HDFS** tree.
- **Download by drag-and-drop:** Drag one or more items from the **HDFS** tree and drop them onto a folder in the **Host** pane.

---

## 7. Using the Ecosystem Command Launcher

### 7.1 Selecting a Tool, Category & Command

1. Open the **Tool** dropdown in the **Ecosystem Tool & Command** panel and choose a tool (e.g. `Spark`, `Hive`, `Kafka`, `Elasticsearch`, `Logstash`).
2. *(Optional)* Narrow the list using the **Category** dropdown or by typing a keyword into **Filter commands…**.
3. Pick a command from the **Command** dropdown — or press `Ctrl+K` from anywhere in the app to fuzzy-search across all 19 tools at once.

### 7.2 Filling Parameters, Custom Criteria & HDFS Browse

1. Fill in the dynamically generated form fields for the selected command.
2. For any **HDFS path** field (such as MapReduce's separate **Input path** and **Output path** cells), click **Browse…** to open the **Browse HDFS Location** dialog and navigate live HDFS folders, or click **Use sel** to pull the current tree selection.
3. For any **local file/folder** field, click **Browse…** to open the OS file picker.
4. *(Optional)* Type any extra flags or arguments into **Custom criteria** (for example `--outputformat=csv2` or `-D mapreduce.job.reduces=4`). They are appended live to the CLI preview.

### 7.3 Reading, Editing & Sending the CLI Preview

- The **CLI Preview** box displays the **complete command from first to last character** with automatic word wrapping so long commands are never clipped.
- You can **edit the command directly** inside the CLI Preview box before copying or running it.
- Click **Copy CLI** to copy the exact preview text to your clipboard.
- Click **→ Terminal** to jump straight to the bottom **Terminal** tab and execute your exact customized command (including custom criteria and manual edits) immediately.
- Click **Run command Ctrl+Enter** to execute the structured command via the built-in runner (HttpFS/WebHDFS, Docker `exec`, or live HTTP REST).

### 7.4 Saving & Recalling Favorite Commands

If you frequently run the same customized command (such as a recurring `spark-sql` query or `hadoop jar` job with specific paths and flags):

1. Configure your tool, command, parameters, **Custom criteria**, and any direct edits in **CLI Preview**.
2. Click **★ Save** on the **Saved…** row.
3. Enter a memorable label (e.g. `Daily WordCount Job`) and click **OK**.
4. To recall it later — even after restarting the application — open the **Saved…** dropdown and click your favorite. The tool, command, parameters, custom criteria, and exact CLI preview are all restored in one click.
5. Click **✕** beside **★ Save** to remove a favorite you no longer need.

---

### 7.5 Complete Supported Ecosystem Tools Reference

| # | Tool | Terminal Prompt | Execution Mode | Key Command Categories |
| :---: | :--- | :---: | :--- | :--- |
| 1 | **HDFS** | `hdfs>` | Live HttpFS / WebHDFS + Docker `hdfs` | `ls`, `stat`, `du`, `df`, `count`, `head`, `tail`, `text`, `find`, `checksum`, `test`, `put`, `get`, `getmerge`, `merge`, `moveFromLocal`, `moveToLocal`, `cp`, `mv`, `append`, `mkdir`, `rmdir`, `touch`, `rm`, `concat`, `truncate`, `chmod`, `chown`, `setrep`, `getfacl`, `setfacl`, `blocks`, `cluster_report`, `fsck`, `safemode`, `expunge`, `snapshot`, `quota`, `balancer` |
| 2 | **YARN** | `yarn>` | Docker `resourcemanager` / Guide | Application list, status, kill, aggregated logs, NodeManager list, queue status |
| 3 | **MapReduce** | `mapred>` | Docker `namenode` / Guide | `hadoop jar` (separate `input_path` & `output_path` cells), job list, status, kill, history |
| 4 | **Hive** | `hive>` | Docker `hive-server` / Guide | Beeline inline query, HQL file execution, show databases/tables, describe table |
| 5 | **Spark** | `spark>` | Live Docker `spark-master` | `spark-submit` (JAR/PySpark), `spark-sql`, `spark-shell`, PySpark, version |
| 6 | **HBase** | `hbase>` | Docker `hbase-master` / Guide | Shell commands, list/create/describe/drop table, scan, put, get, `hbck` |
| 7 | **Kafka** | `kafka>` | Live Docker `kafka` | Topics list/create/describe/delete, console consumer, consumer groups list/describe, configs |
| 8 | **ZooKeeper** | `zk>` | Docker `zookeeper` / Guide | `zkCli.sh` ls, get, stat, create, set, delete, 4-letter health check (`ruok`) |
| 9 | **Sqoop** | `sqoop>` | Reference / Docker `namenode` | RDBMS import, export, list-tables, eval SQL |
| 10 | **Flume** | `flume>` | Reference / Docker `flume` | Start Flume agent with config file, Avro client test |
| 11 | **Oozie** | `oozie>` | Reference / Docker `oozie` | Workflow/coordinator submit & run, job info, kill, list jobs |
| 12 | **Pig** | `pig>` | Reference / Docker `namenode` | Run `.pig` script (MapReduce/Tez/local), inline `-e`, syntax check `-c` |
| 13 | **Impala** | `impala>` | Reference / Docker `impala` | `impala-shell` inline query, `.sql` file, `REFRESH` / `INVALIDATE METADATA` |
| 14 | **Presto / Trino** | `trino>` | Reference / Docker `trino` | Inline SQL query, `.sql` file, distributed `EXPLAIN` |
| 15 | **Airflow** | `airflow>` | Live Docker `airflow-webserver` | List DAGs, trigger DAG (with JSON conf), pause/unpause, task list, DAG runs, `airflow info` |
| 16 | **Ambari / Cloudera Manager** | `ambari>` | Reference / REST `curl` | Ambari server/agent control, Ambari REST service control, CM clusters API, systemd service |
| 17 | **Elasticsearch** | `es>` | Live HTTP REST (`:9200`) | Cluster health, list indices (`_cat/indices`), search documents, count documents, delete index |
| 18 | **Logstash** | `logstash>` | Live Docker `logstash` + HTTP (`:9600`) | Test pipeline config (`--config.test_and_exit`), run pipeline, node & pipeline stats, list plugins |
| 19 | **Other / Custom** | `docker>` | Live Docker any container | Execute any free-form `bash -c` command inside any running container |

---

### 7.6 Worked Examples (HDFS, YARN, Spark, Hive, Kafka, Elasticsearch)

#### Example 1: HDFS — Recursive Disk Usage Check (`du`)
1. Set **Tool** → `HDFS` and **Command** → `Disk usage (du)`.
2. Click **Browse…** next to **HDFS path** and select `/user/root`.
3. Verify **CLI Preview**: `hdfs dfs -du -h /user/root`.
4. Click **Run command Ctrl+Enter**.
5. Read per-item sizes in **Output** and sortable rows in **Table**.

#### Example 2: YARN — Inspect Running Applications
1. Set **Tool** → `YARN` and **Command** → `List YARN applications (yarn_app_list)`.
2. Set **App states** to `RUNNING` (or `ALL` to include finished jobs).
3. *(Optional)* Add `-appTypes SPARK` in **Custom criteria**.
4. Verify **CLI Preview**: `yarn application -list -appStates RUNNING -appTypes SPARK`.
5. Click **→ Terminal** to execute in `resourcemanager`, or **Copy CLI** to run on a remote YARN cluster.

#### Example 3: Spark — Submit a PySpark Job
1. Set **Tool** → `Spark` and **Command** → `Submit Spark job (spark_submit)`.
2. Confirm **Master URL** is `spark://spark-master:7077` and **Deploy mode** is `client`.
3. Set **Application** to `/opt/spark-apps/wordcount.py` (or click **Use Host File** in the Spark Manager pane).
4. Enter **Executor memory** (`1g`) and **App arguments** (`/input /output`).
5. Click **Run command Ctrl+Enter** and inspect job output in **Output**.

#### Example 4: Hive — Run an Inline HiveQL Query via Beeline
1. Set **Tool** → `Hive` and **Command** → `Run query via Beeline (hive_beeline_query)`.
2. Confirm **JDBC URL** (`jdbc:hive2://localhost:10000/default`) and **User** (`hive`).
3. Enter **HiveQL query**: `SHOW TABLES;`.
4. *(Optional)* Add `--outputformat=csv2` in **Custom criteria**.
5. Click **→ Terminal** (or **Copy CLI**).

> [!TIP]
> If your local Docker stack uses Spark Standalone without a dedicated `hive-server` container, switch **Tool** to `Spark` and use `spark-sql -e "SHOW TABLES;"` — HDFS Client's Terminal automatically suggests this if `hive-server` is not found.

#### Example 5: Kafka — List & Consume Messages from a Topic
1. Set **Tool** → `Kafka`. The center **Kafka Manager** automatically lists live topics and consumer groups.
2. Click a topic in the **Topics** table to pre-fill it, then select `Consume messages (kafka_consume)`.
3. Set **Max messages** to `10` and check **From beginning**.
4. Click **Run command Ctrl+Enter** to stream the first 10 messages into **Output**.

#### Example 6: Elasticsearch — Check Cluster Health & Search an Index
1. Set **Tool** → `Elasticsearch` and **Command** → `Cluster health (es_cluster_health)`.
2. Confirm **Elasticsearch URL** is `http://localhost:9200` and click **Run command Ctrl+Enter** to view live JSON health (`status`, `number_of_nodes`, `active_shards`).
3. Switch **Command** to `Search documents (es_search)`, enter **Index** (`logs-*`), **Query string** (`level:ERROR`), and **Max hits** (`20`), then click **Run command Ctrl+Enter** or **→ Terminal**.

---

## 8. Connection Profiles

Profiles are saved in `~/.hdfs_client/profiles.json` and managed from the **Settings** tab.

### 8.1 Using the `local-docker` Profile & Auto-Detect Docker

The default `local-docker` profile is pre-configured for local Docker clusters:
- **Host:** `localhost`
- **WebHDFS Port:** `9870` · **HttpFS Port:** `14000`
- **Transport:** `auto` (prefers HttpFS on `:14000`, falls back cleanly to WebHDFS on `:9870`)
- **Docker:** Enabled (`namenode` container + DataNode `host_map`)

If your Docker Compose project uses custom container names or remapped host ports (e.g. `19870->9870`, `19200->9200`):
1. Open the **Settings** tab.
2. Click **Auto-Detect Docker** (in the **Auto-Detect Docker** card).
3. HDFS Client inspects all running and stopped containers, automatically updates `namenode_container`, ports, `host_map`, and all discovered ecosystem service bindings (Spark, Kafka, Airflow, Elasticsearch, Logstash, etc.), and saves the profile.

### 8.2 Creating a Custom Remote Profile

1. Open the **Settings** tab.
2. Click **+ New** next to the profile selector and enter a name (e.g. `prod-cluster`).
3. Fill in **Host** (hostname or IP of your NameNode / HttpFS gateway), **WebHDFS Port** (`9870` or `50070`), **HttpFS Port** (`14000`), and **User**.
4. Set **Transport** to `httpfs` (recommended for firewalled clusters) or `auto`.
5. Uncheck **Local Docker cluster** (disables local `docker exec` checks for remote servers).
6. Click **Save**.

### 8.3 Saving, Switching & Deleting Profiles

- **Switch profiles:** Select any saved profile from the **Profile** dropdown in the top Connection Bar (or in **Settings**). If currently connected, click **Disconnect** then **Connect** to switch sessions.
- **Delete a profile:** Open **Settings**, select the profile, and click **Delete** (at least one profile is always retained).

---

## 9. Output, Table, Transfers, Terminal & Log

### 9.1 Reading Command Output & Structured Tables

- **Output tab:** Shows raw formatted text from every command, `Test connection` diagnostics, and **Explain** guides.
- **Table tab:** Automatically populated by listing/search commands (`ls`, `find`, `du`). Click column headers to sort, double-click a directory row to list it, or double-click a file row to preview its contents.

### 9.2 Using the Tool-Aware Embedded Terminal

Press `Ctrl+T` or click **Terminal (Ctrl+T)** to open the embedded terminal:

- **Adaptive prompt:** Automatically switches when you change **Tool** in the Command Panel (`hdfs>`, `yarn>`, `mapred>`, `hive>`, `spark>`, `hbase>`, `kafka>`, `zk>`, `es>`, `logstash>`, `airflow>`, `docker>`).
- **Switch tools from the keyboard:** Type `/tool` to list all 19 tools, or `/tool spark` / `/tool 5` / `switch to elasticsearch` to switch tools directly.
- **Built-in HDFS shortcuts (work on both Docker and remote clusters):** `ls`, `stat`, `du`, `df`, `count`, `head`, `cat`, `tail`, `text`, `find`, `checksum`, `test`, `put`, `get`, `getmerge`, `merge`, `cp`, `mv`, `append`, `mkdir`, `rmdir`, `touch`, `rm`, `chmod`, `chown`, `setrep`, `getfacl`, `blocks`, `report`, `fsck`, `safemode`, `expunge`, `help`, `clear`.
- **Direct container & CLI passthrough:**
  - `hdfs ...` / `hadoop ...` → runs inside your NameNode container.
  - `spark-submit`, `spark-sql`, `kafka-topics`, `airflow`, `beeline`, `yarn`, `logstash`, `logstash-plugin`, `trino`, `hbase`, `zkCli.sh` → automatically routed to the matching service container.
  - `curl ...` → executes directly on the host (ideal for Elasticsearch `:9200`, Logstash `:9600`, and Ambari/CM REST calls).
  - `docker ...` → runs local Docker CLI commands (e.g. `docker ps -a`).
  - `!<shell command>` → runs `bash -c "<cmd>"` inside the currently active tool's container.
- **Tab completion & history:** Press `Tab` to autocomplete command names and HDFS paths; press `Up` / `Down` to cycle through command history.
- **Actionable missing-container hints:** If a container is stopped or absent, the Terminal displays a clear hint pointing to the **Docker** tab, **Settings → Auto-Detect Docker**, or an alternative CLI (such as `spark-sql` when `hive-server` is absent).

### 9.3 Monitoring & Cancelling Transfers

Open the **Transfers** tab to watch active uploads and downloads in real time:
- Right-click any running transfer and choose **Cancel** to abort it cleanly.
- Click **Clear finished** to remove completed, cancelled, or failed rows from the list.

### 9.4 Exporting Logs & Clearing Session History

- **Export session logs:** Open the **Log** tab, optionally filter by severity (`All`, `INFO`, `OK`, `WARN`, `ERROR`), and click **Export log** to save as `.log`, `.txt`, `.json`, or `.csv`. Click **Open folder** to open `~/.hdfs_client/logs/` in your OS file manager.
- **Clear log view:** Click **Clear** in the **Log** tab.
- **Clear recent command history:** Open **Settings → Behavior & Safety** and click **Clear command history**.
- **Search or export long-term history:** Open the **MemoDirectory** tab to filter past commands and transfers across sessions or export them to JSON/Markdown.

---

## 10. Keyboard Shortcuts

| Shortcut | Scope | Action |
| :--- | :--- | :--- |
| `Ctrl+K` | Global | Open the fuzzy **Command Palette** across all 19 tools |
| `Ctrl+T` | Global | Jump to and focus the embedded **Terminal** tab |
| `Ctrl+L` | Global | Focus the **HDFS** path bar (or **Host** path bar) |
| `Ctrl+Enter` | Command Panel | Execute the currently configured command |
| `F5` | Global | Refresh the **HDFS** directory tree |
| `F2` | Global | Rename the selected **HDFS** file or folder |
| `Delete` | HDFS Tree | Delete the selected **HDFS** item(s) |
| `Space` | Host or HDFS Tree | Open inline **File Preview** for the selected file or folder |
| `Ctrl+F` | Preview Dialog | Focus the search bar inside **File Preview** |
| `Up` / `Down` | Terminal / Palette | Cycle command history (Terminal) or move selection (Palette) |
| `Tab` | Terminal | Autocomplete command names and HDFS paths |
| `Enter` | Path Bars / Palette | Navigate to typed path or select highlighted command |
| `Esc` | Dialogs / Palette | Close the open dialog |

---

## 11. Troubleshooting

| Symptom / Error | Likely Cause | Solution |
| :--- | :--- | :--- |
| **HttpFS not reachable (`ConnectionRefusedError` on `:14000`)** | HttpFS daemon is not started or port `14000` is not published. | Run `docker exec <container> hdfs --daemon start httpfs` and confirm `-p 14000:14000`, or set **Transport** to `auto` in **Settings** so HDFS Client falls back to WebHDFS (`:9870`). |
| **`Cannot reach datanode:9864` on upload/download** | Using WebHDFS without HttpFS and DataNode port mapping is missing. | Click **Settings → Auto-Detect Docker** to automatically populate `host_map`, or start HttpFS on port `14000`. |
| **`Permission denied` (`AccessControlException`)** | The **User** field does not own the HDFS directory or lacks write permission. | Set **User** in the Connection Bar to `root` (or the directory owner), or adjust folder permissions with `chmod 755` / `chown`. |
| **`Docker is not running` / `Failed to run docker`** | Docker Desktop / Docker Engine service is stopped or not on `PATH`. | Start Docker Desktop (or click **Launch Docker Desktop** in the **Docker** tab) and verify `docker ps` works in a shell. |
| **`Container '<name>' was not found` or `is stopped`** | Container uses a different name or is exited in Docker. | Open the **Docker** tab to start the container, or click **Settings → Auto-Detect Docker** to map your actual container names. For HiveQL without `hive-server`, use `spark-sql`. |
| **`NameNode is in safe mode`** | Cluster just started and DataNodes have not finished block reporting. | Wait 30–60 seconds, or run `safemode leave` from the **HDFS** Command Panel (`Leave safe mode`) if developing locally. |
| **`command not found` inside container** | The chosen tool binary (e.g. `sqoop`, `pig`, `beeline`, `logstash`) is not installed in that Docker image. | Use **Copy CLI** to run the command on a host/container where that tool is installed, or switch to a tool present in your stack (e.g. `Spark` or `Elasticsearch`). |
| **Elasticsearch / Logstash shows `Not detected` in Full Dash** | Containers are not running or ports `9200` / `9600` are mapped to non-default ports. | Start the containers in the **Docker** tab and click **Settings → Auto-Detect Docker** so HDFS Client picks up custom port mappings. |

---

## 12. Frequently Asked Questions (FAQ)

**Q: Do I have to use Docker to use HDFS Client?**  
No. Create a profile in **Settings** with **Local Docker cluster** unchecked and point **Host** / **Port** to any remote Hadoop cluster exposing HttpFS (`:14000`) or WebHDFS (`:9870` / `:50070`). All HDFS browsing, transfers, previews, and built-in terminal commands work over pure HTTP.

**Q: What is the difference between HttpFS and WebHDFS in this app?**  
HttpFS routes all metadata and file data through a single port (`14000`), which works cleanly through Docker and firewalls. WebHDFS uses the NameNode (`9870`) for metadata and redirects data reads/writes to individual DataNodes (`9864`, `9865`, …). Leaving **Transport** on `auto` tries HttpFS first and falls back to WebHDFS automatically.

**Q: Are my customized commands and profiles saved between sessions?**  
Yes. Profiles are stored in `~/.hdfs_client/profiles.json`, application preferences and **Saved…** favorite commands persist via Qt settings, logs are written to `~/.hdfs_client/logs/`, and **MemoDirectory** history persists in `~/.hdfs_client/memo/`.

**Q: Can I edit a command before running it?**  
Yes. You can append flags via **Custom criteria** or edit the full command directly inside the **CLI Preview** box, then click **→ Terminal** to execute your exact edited command or **Copy CLI** to copy it.

**Q: Does deleting a file move it to HDFS Trash?**  
No. REST deletions via HttpFS/WebHDFS are permanent. Use **Settings → Protected Paths** to guard critical directories like `/`, `/user`, and `/data`.

---

## 13. Glossary

| Term | Definition |
| :--- | :--- |
| **HDFS** | *Hadoop Distributed File System* — a fault-tolerant distributed filesystem that splits large files into fixed-size blocks (typically 128 MB) replicated across cluster nodes. |
| **NameNode** | The master daemon of HDFS that stores the directory tree, file metadata, permissions, and block-to-DataNode mappings. |
| **DataNode** | Worker daemon(s) that store and serve the actual HDFS file data blocks on disk. |
| **HttpFS** | A single-endpoint HTTP REST proxy service (default port `14000`) that exposes full HDFS read/write operations without redirecting clients directly to DataNodes. |
| **WebHDFS** | The native REST API built into the NameNode (`:9870`) and DataNodes (`:9864`) for HTTP access to HDFS. |
| **Safe Mode** | A read-only NameNode startup state during which writes/deletes are blocked until enough DataNodes report healthy block replicas. |
| **Replication Factor** | The number of copies of each file block maintained across DataNodes (commonly `3` in production, `1` in single-node Docker labs). |
| **YARN** | *Yet Another Resource Negotiator* — Hadoop's cluster resource manager and job scheduler (ResourceManager + NodeManagers). |
| **MapReduce** | Batch distributed processing framework that runs parallel `map` and `reduce` tasks over HDFS data (`hadoop jar`). |
| **Spark / PySpark** | Fast in-memory distributed compute engine supporting Python, SQL (`spark-sql`), streaming, and ML workloads on HDFS/Kafka. |
| **Hive / Beeline** | SQL data warehouse layer over HDFS; **Beeline** is the modern JDBC CLI client connecting to HiveServer2. |
| **Kafka** | Distributed event-streaming platform organized into **topics**, **partitions**, and **consumer groups**. |
| **Airflow** | Workflow orchestration platform that schedules and monitors **DAGs** (*Directed Acyclic Graphs*) of data pipelines. |
| **Elasticsearch** | Distributed RESTful search and analytics engine (default port `9200`) storing JSON documents in **indices**. |
| **Logstash** | Server-side data processing pipeline (monitoring API `:9600`) that ingests, transforms, and ships logs/events to destinations such as Elasticsearch or HDFS. |
| **Docker Compose** | Tool for defining and running multi-container Docker stacks (such as a full Big Data lab) from a single YAML file. |
