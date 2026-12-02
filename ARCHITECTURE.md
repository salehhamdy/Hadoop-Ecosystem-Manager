# HDFS Client — Architecture Reference

This document describes the internal architecture, module boundaries, data flows, command schema, threading model, error handling strategy, and extension points of **HDFS Client**.

---

## 1. High-Level Architecture

HDFS Client follows a strict **four-layer architecture** separating Qt presentation widgets from domain services, protocol adapters, and the external Docker/Hadoop runtime.

```mermaid
flowchart TD
    User["User (GUI & Keyboard)"] --> UI

    subgraph UI["UI Layer (PySide6 / Qt 6)"]
        MW["MainWindow (Shell, Layout & Connection Bar)"]
        EXP["Dual-Pane Explorer (DroppableHostTree + DroppableHdfsTree)"]
        CP["CommandPanel (Dynamic Forms, CLI Preview, Saved Favorites)"]
        DOCK["Bottom Dock (Output, ResultTable, TransfersPanel, TerminalWidget, Log)"]
        TABS["Control Tabs (DashboardTab, DockerTab, ToolManagerWidget, MemoDirectoryTab, SettingsTab)"]
    end

    UI -->|"Task (QThreadPool)"| SVC

    subgraph SVC["Service & Domain Layer"]
        FS["FileSystem (core/filesystem.py)"]
        CMD["Command & Ecosystem Registry (commands.py + ecosystem.py)"]
        CON["Console Parser & Router (console.py)"]
        PROF["Profile & Auto-Discovery (profile.py + autodiscover.py)"]
        OBS["Observability (logger.py, memo.py, diagnostics.py)"]
    end

    SVC --> ADP

    subgraph ADP["Adapter Layer"]
        HTTPFS["HttpFs / WebHdfs REST Adapter (core/webhdfs.py)"]
        DOCKER["Docker CLI Adapter (subprocess docker exec/ps/inspect)"]
        REST["Service HTTP Probes (requests: Spark, Airflow, ES, Logstash, JMX)"]
    end

    subgraph EXT["Docker / Hadoop Ecosystem Layer"]
        HDFS["HttpFS (:14000) / NameNode WebHDFS (:9870) & DataNodes"]
        CONT["Ecosystem Containers (Spark, Kafka, Hive, Airflow, ES, Logstash, YARN…)"]
    end

    HTTPFS --> HDFS
    DOCKER --> CONT
    REST --> CONT
```

---

## 2. Component Breakdown

### 2.1 UI Layer (`hdfs_client/gui/`)

| Component | File & Class | Responsibilities |
| :--- | :--- | :--- |
| **Main Window & Connection Bar** | `main_window.py` → `MainWindow` | Top-level `QMainWindow` shell; owns the Connection/Profile Bar (`profile_box`, `user_edit`, `connect_btn`, `disconnect_btn`, `test_btn`, `palette_btn`, `terminal_btn`, `health_chip`, `status`), dismissible Safe Mode banner, 6 top-level `QTabWidget` views, `QThreadPool` task lifecycle, `QSettings` persistence, and global shortcuts. |
| **Dual-Pane Explorer** | `main_window.py` + `widgets.py` → `DroppableHostTree`, `DroppableHdfsTree` | Left pane wraps `QFileSystemModel` (`QTreeView`) with live filter & hidden-file toggle; right pane is a lazy-loaded `QTreeWidget` displaying Name, Size, Owner, Permission, and Modified. Both implement custom `dragEnterEvent`, `dragMoveEvent`, `dropEvent`, and `mimeData` (`application/x-hdfs-paths` / `text/uri-list`) for bidirectional drag-and-drop. |
| **Ecosystem Command Panel** | `command_panel.py` → `CommandPanel`, `CommandPalette`, `PermWidget`, `_CliPreviewEdit`, `_HdfsBrowseDialog` | Renders dynamic `QFormLayout` widgets from `Command.params`, `Custom criteria` input, word-wrapping editable CLI preview, `Copy CLI` & `→ Terminal` buttons, `Recent…` & persistent `Saved…` favorites, risk badge, and 5-part reference guide. `CommandPalette` provides `Ctrl+K` fuzzy search. |
| **Bottom Dock** | `widgets.py` (`ResultTable`, `TransfersPanel`), `terminal_widget.py` (`TerminalWidget`), `main_window.py` (`output_view`, `log_view`) | 5-tab dock: formatted plain text (**Output**), sortable/exportable file table (**Table**), live cancellable transfer queue (**Transfers**), tool-aware console with adaptive prompts, history & Tab completion (**Terminal**), and filterable/exportable session log (**Log**). |
| **Cluster & Control Tabs** | `dashboard_tab.py` (`DashboardTab`), `tool_workspace.py` (`ToolManagerWidget`), `docker_tab.py` (`DockerTab`), `memo_tab.py` (`MemoDirectoryTab`), `settings_tab.py` (`SettingsTab`), `preview.py` (`FilePreviewDialog`) | Concise & 20-tile Full Dashboards, per-tool live managers & HTTP/TCP probes, Compose-grouped Docker manager, day-grouped MemoDirectory viewer, live-wired Settings editor, and multi-format inline File Preview dialog. |

### 2.2 Service & Domain Layer (`hdfs_client/`)

| Service | Module & Key Symbols | Responsibilities |
| :--- | :--- | :--- |
| **HDFS Service** | `core/filesystem.py` → `FileSystem`, `FileStatus` | High-level filesystem API wrapping transport calls: `ls`, `stat`, `exists`, `du`, `find`, `head`, `tail`, `open`, `put`, `get`, `getmerge`, `merge`, `cp`, `mv`, `append`, `mkdir`, `rmdir`, `touch`, `rm`, `concat`, `truncate`, `chmod`, `chown`, `set_replication`, `checksum`, `blocks`. |
| **Command & Ecosystem Service** | `commands.py` (`Command`, `Param`, `COMMANDS`, `validate_params`), `ecosystem.py` (`TOOLS`, `ECOSYSTEM_COMMANDS`, `ALL_COMMANDS`, `ALL_BY_ID`) | Single source of truth for all 19 tools and their parameter schemas, CLI builders (`to_cli`), 5-part help text (`format_command_reference`), and executors (`execute`). |
| **Terminal Service** | `console.py` → `run_terminal_line`, `TOOL_TERMINAL`, `_DIRECT_CONTAINERS`, `_exec_in_container` | Tokenizes interactive commands (`shlex`), dispatches built-in HDFS short commands, routes ecosystem CLIs to their target Docker containers, runs host `curl` / `docker` passthrough, and translates missing/stopped container errors into actionable hints. |
| **Profile & Discovery Service** | `profile.py` (`Profile`, `load_profiles`, `save_profiles`, `make_transport`, `make_fs`), `autodiscover.py` (`discover_docker_environment`, `discover_from_containers`, `apply_discovery_to_profile`) | Manages JSON profile storage, selects HttpFS vs WebHDFS transport (`auto` mode), and inspects `docker ps` + batched `docker inspect` to map container names, ports, and DataNode `host_map` automatically. |
| **Logging, Memo & Diagnostics** | `logger.py` (`AppLogger`), `memo.py` (`MemoStore`), `diagnostics.py` (`run_checks`) | Persists timestamped logs (`.log`/`.txt`/`.json`/`.csv`), day-partitioned JSONL activity history (`~/.hdfs_client/memo/`), and 6-step connectivity diagnostics. |

### 2.3 Adapter Layer

| Adapter | Location | Responsibilities |
| :--- | :--- | :--- |
| **HttpFS & WebHDFS Adapter** | `core/webhdfs.py` → `WebHdfs`, `HttpFs` | Low-level HTTP transport over `requests.Session`. Handles `user.name` query injection, exponential-backoff retries on transient failures, WebHDFS `307` redirect rewriting via `host_map`, chunked streaming uploads/downloads with progress callbacks, and JSON `RemoteException` parsing into typed `HdfsError` subclasses. |
| **Docker CLI Adapter** | `ecosystem.py` (`_exec_container`), `console.py` (`_exec_in_container`), `commands.py` (`_docker_hdfs`), `tool_workspace.py` (`_run_cmd`, `fetch_docker_containers`) | Wraps `subprocess.run(["docker", ...])` with explicit timeouts, UTF-8 decoding, container-name resolution via `Profile.resolve_container()`, and structured error mapping. |
| **Ecosystem HTTP / TCP Probes** | `ecosystem.py` (`_http_exec`), `tool_workspace.py` (`probe_hdfs_summary`, `probe_spark`, `probe_kafka`, `probe_airflow`, `probe_generic_tool`) | Queries JMX, Spark Master JSON, Kafka UI, Airflow `/health`, YARN metrics, Trino `/v1/info`, ZooKeeper `ruok`, Elasticsearch `:9200`, and Logstash `:9600`. |

### 2.4 Data & Configuration Layout

```text
~/.hdfs_client/
├── profiles.json          # Saved Connection Profiles (host, ports, transport, host_map, services)
├── logs/
│   └── hdfs_client.log    # Rotating session log
└── memo/
    └── YYYY-MM-DD.jsonl   # Day-partitioned MemoDirectory audit entries
```

Qt `QSettings("hdfs_client", "desktop")` stores window geometry, splitter states, `recent_commands`, `saved_commands_json`, `prefs_json`, and `protected_paths_json`.

---

## 3. Data Flow Diagrams

### 3.1 File Upload Flow (Host → HDFS)

```mermaid
sequenceDiagram
    participant U as User
    participant UI as MainWindow / TransfersPanel
    participant W as Task (QThreadPool)
    participant FS as FileSystem.put()
    participant T as HttpFs / WebHdfs
    participant H as HttpFS (:14000) / HDFS

    U->>UI: Click Upload or Drop local file
    UI->>UI: start_transfer() creates row + cancel Event
    UI->>W: Submit Task(fn) to QThreadPool
    W->>FS: fs.put(local, remote, progress_cb)
    FS->>T: PUT /webhdfs/v1/<remote>?op=CREATE
    T->>H: Stream 1 MiB chunks (with redirect rewrite if WebHDFS)
    loop Every chunk
        FS-->>W: progress_cb(done, total)
        W-->>UI: signals.progress (queued to GUI thread)
        UI->>UI: Update progress bar (or abort if cancel_ev set)
    end
    H-->>T: HTTP 201 Created
    W-->>UI: signals.ok
    UI->>UI: finish_transfer("Done") + refresh HDFS dir + record Memo
```

### 3.2 Command Execution Flow (CommandPanel / Terminal → Container or REST)

```mermaid
sequenceDiagram
    participant U as User
    participant CP as CommandPanel
    participant MW as MainWindow
    participant W as Task (QThreadPool)
    participant EX as ecosystem / console
    participant D as Docker / REST Endpoint

    U->>CP: Pick Tool, Command, Params, Custom Criteria
    CP->>CP: Build live CLI Preview & validate_params()
    alt Click "Run command"
        CP->>MW: run_requested(cmd, params)
        MW->>W: Task(cmd.execute)
    else Click "→ Terminal"
        CP->>MW: send_to_terminal_requested(cli)
        MW->>W: Task(run_terminal_line)
    end
    W->>EX: Resolve container via Profile.resolve_container()
    EX->>D: docker exec <container> ... OR HTTP request
    D-->>EX: stdout / stderr / JSON response
    EX-->>W: Output string (or raises HdfsError with hint)
    W-->>MW: signals.ok / signals.err
    MW->>MW: Render in Output/Terminal + Log + MemoDirectory
```

### 3.3 HDFS Browse Flow

```mermaid
sequenceDiagram
    participant U as User
    participant T as DroppableHdfsTree
    participant W as Task (QThreadPool)
    participant FS as FileSystem.ls()
    participant H as HttpFS / WebHDFS

    U->>T: Expand folder node (e.g. /data)
    T->>W: Request children for /data
    W->>FS: fs.ls("/data")
    FS->>H: GET /webhdfs/v1/data?op=LISTSTATUS&user.name=root
    H-->>FS: JSON FileStatuses.FileStatus[]
    FS-->>W: list[FileStatus]
    W-->>T: signals.ok(entries)
    T->>T: Populate QTreeWidgetItem rows (Name, Size, Owner, Perm, Modified)
```

---

## 4. Declarative Command Registry Schema

In `hdfs_client`, commands are defined declaratively via immutable dataclasses (`Command` and `Param` in `hdfs_client/commands.py` and `_cmd(...)` in `hdfs_client/ecosystem.py`). Both Python definitions and equivalent YAML/JSON specs follow the same schema:

### Schema Fields

| Field | Type | Required | Description |
| :--- | :--- | :---: | :--- |
| `id` | `string` | Yes | Globally unique snake_case command identifier (e.g. `spark_submit`, `es_search`). |
| `tool` | `string` | Yes | Tool name matching an entry in `TOOLS` (e.g. `Spark`, `Elasticsearch`). |
| `category` | `string` | Yes | Sub-category shown in the **Category** dropdown (e.g. `Jobs`, `Query`, `Indices`). |
| `label` | `string` | Yes | Human-readable display title in the **Command** dropdown and Palette. |
| `description` | `string` | Yes | One-sentence summary displayed above the parameter form. |
| `risk` | `safe \| caution \| destructive` | No (`safe`) | Controls risk badge color and confirmation prompts. |
| `container` | `string` | No | Default Docker service container name (resolved dynamically via `Profile.resolve_container`). |
| `params` | `Param[]` | Yes | Ordered parameter specs: `{name, label, kind, default, required, choices, help}`. Supported `kind` values: `hdfs_path`, `local_path`, `text`, `int`, `bool`, `choice`, `perm`. |
| `to_cli` | `callable / template` | Yes | Renders the exact shell command string for the **CLI Preview** box. |
| `flags_help` / `example` / `gotchas` | `string` | Yes | Populates the 5-part inline **Command Reference Guide**. |
| `args_fn` / `exec_fn` | `callable` | No | Live executor (`args_fn` for `docker exec`, `exec_fn` for HTTP REST; omit for reference-only guide). |

### Worked Example — `spark_submit`

```yaml
# Conceptual YAML representation of Command/Param in hdfs_client/ecosystem.py
id: spark_submit
tool: Spark
category: Jobs
label: Submit Spark job
description: Submit a PySpark (.py) or Scala/Java (.jar) application to Spark Standalone.
risk: caution
container: spark-master
params:
  - name: master
    label: Master URL
    kind: text
    default: spark://spark-master:7077
  - name: deploy_mode
    label: Deploy mode
    kind: choice
    default: client
    choices: [client, cluster]
  - name: app
    label: Application (.py / .jar)
    kind: local_path
    default: /opt/spark-apps/job.py
  - name: executor_memory
    label: Executor memory
    kind: text
    default: 1g
    required: false
  - name: num_executors
    label: Executors
    kind: text
    default: ""
    required: false
  - name: app_args
    label: App arguments
    kind: text
    default: ""
    required: false
cli_template: >
  spark-submit --master {master} --deploy-mode {deploy_mode}
  [--executor-memory {executor_memory}] [--num-executors {num_executors}]
  {app} {app_args}
```

---

## 5. Threading Model

All network I/O, HTTP REST requests, file transfers, and `docker` subprocesses execute off the Qt main (GUI) thread to keep scrolling, typing, and window repainting at 60 FPS:

1. **Worker Pool (`hdfs_client/gui/workers.py`):**
   - `Task(QRunnable)` wraps any callable `fn(progress_cb)` and runs it on `MainWindow._pool` (`QThreadPool.globalInstance()`).
   - Results and exceptions are marshaled back to the GUI thread exclusively via Qt queued signals on `_Signals(QObject)`: `ok(object)`, `err(object)`, and `progress(object, object)`.
   - `MainWindow._tasks` retains strong Python references to in-flight `Task` instances until completion to prevent premature garbage collection.
2. **Stale-Response Guarding:**
   - Tabs that poll asynchronously (`DashboardTab`, `ToolManagerWidget`, `DockerTab`, `FilePreviewDialog`) increment a monotonic `_seq` counter on every refresh and ignore callbacks whose `seq != self._seq`.
3. **Transfer Cancellation:**
   - `TransfersPanel.start_transfer()` returns `(row_id, threading.Event)`.
   - `MainWindow._run_transfer()` wraps `progress_cb` to check `cancel_ev.is_set()` on every 1 MiB chunk; when set, it raises `TransferCancelled`, aborting the upload/download immediately and updating the row status to `Cancelled`.

---

## 6. Error Handling Strategy

All transport, filesystem, validation, and Docker errors normalize into a typed exception hierarchy in `hdfs_client/core/errors.py`:

- **`HdfsError(message, hint="")`** — Base exception carrying both a concise user-facing error message and an actionable `hint` string.
  - **`ConnectionFailed`** — Network unreachable, DNS resolution failure, or timeout (with retry exhaustion).
  - **`NotFound`** — HTTP `404` / `FileNotFoundException`.
  - **`AlreadyExists`** — HTTP `403`/`500` `FileAlreadyExistsException`.
  - **`PermissionDenied`** — HTTP `403` `AccessControlException` (hint suggests checking the **User** field or `chmod`).
  - **`SafeModeError`** — NameNode in `SafeModeException` (triggers the yellow Safe Mode alert banner).
- **HTTP Retries & Timeouts:** Read-only idempotent calls (`GET`) automatically retry with backoff; mutating calls (`PUT`/`POST`/`DELETE`) fail fast without blind duplication.
- **Docker Container Errors:** `_exec_in_container()` in `console.py` and `_exec_container()` in `ecosystem.py` detect `No such container` and `is not running`, replacing raw Docker daemon errors with actionable hints (Docker tab, Auto-Detect Docker, or tool alternatives such as `spark-sql` for Hive).
- **UI Surfacing:** Errors are never silently swallowed — every failed `Task` logs to `AppLogger`, records a `MemoDirectory` entry, and displays the scrubbed message + hint in the **Terminal**, **Output** tab, or status bar.

---

## 7. Extension Points

### Adding a New Ecosystem Tool
1. Append the tool name to `TOOLS` in `hdfs_client/ecosystem.py`.
2. Add `_cmd(...)` entries to `ECOSYSTEM_COMMANDS` using `args_fn` (container CLI) or `exec_fn` (HTTP REST).
3. Add a prompt/color/container entry to `TOOL_TERMINAL` (and CLI aliases to `_DIRECT_CONTAINERS`) in `hdfs_client/console.py`.
4. Add auto-discovery keywords/ports to `_SERVICE_RULES` in `hdfs_client/autodiscover.py` and `_CONTAINER_TO_SERVICE` in `hdfs_client/profile.py`.
5. Add a live health probe in `hdfs_client/gui/tool_workspace.py` (`probe_generic_tool`) and a tile in `hdfs_client/gui/dashboard_tab.py` (`FULL_SERVICES`).

### Adding a New Execution Transport (e.g., SSH instead of Docker `exec`)
1. Add optional SSH fields (`ssh_host`, `ssh_user`, `ssh_key`) to `Profile` in `hdfs_client/profile.py`.
2. Implement an `_ssh_exec(profile, args)` adapter alongside `_exec_in_container` in `console.py` / `ecosystem.py`, dispatching on `profile.docker` vs `profile.ssh_host`.

### Adding a New Inline Preview Format
1. Add a parser function (e.g. `parse_avro_preview(data: bytes)`) in `hdfs_client/gui/preview.py`.
2. Register the file extension in `FilePreviewDialog.set_content()` and populate either `self.table_view` or `self.text_view`.

---

## 8. Future Roadmap

- **Authentication & Security:** Kerberos (SPNEGO / `requests-gssapi`), Knox gateway bearer tokens, TLS custom CA bundles, and HTTP Basic Auth for Elasticsearch/Airflow/Trino endpoints.
- **SSH Execution Adapter:** Execute YARN, Spark, Hive, and Kafka commands directly on remote clusters over SSH (`paramiko` / system `ssh`) when Docker is not used.
- **Multi-Cluster Split View:** Open multiple cluster tabs simultaneously to copy data or compare schemas between dev, staging, and production clusters.
- **Plugin / External Command Packs:** Load user-defined YAML/JSON command packs from `~/.hdfs_client/plugins/` without modifying source code.
- **Integrated Notebook & SQL Worksheet:** Dedicated multi-line SQL editor tab for Hive/Spark SQL/Trino/Impala with query history, syntax highlighting, and result pagination.
- **Light / High-Contrast Themes:** Theme switcher in **Settings** complementing the default dark theme.
