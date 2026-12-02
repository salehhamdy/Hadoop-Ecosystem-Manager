"""Full-page Hadoop Ecosystem Dashboard tab modeled after Main.dc.html and hadoop-ecosystem-dashboard-design.md."""
import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFrame, QGridLayout, QHBoxLayout,
                               QHeaderView, QLabel, QMenu, QProgressBar, QPushButton, QScrollArea, QSizePolicy,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..commands import format_size
from ..ecosystem import TOOLS
from .branding import logo_label
from .tool_workspace import (fetch_docker_containers, probe_airflow, probe_generic_tool, probe_hdfs_summary,
                             probe_kafka, probe_spark)
from .widgets import set_role

_STATUS_COLOR = {
    "Running": "#34d399",
    "Available": "#34d399",
    "Degraded": "#fbbf24",
    "Stopped": "#9aa3af",
    "Error": "#ff6b6b",
    "Not detected": "#6b7280",
}

_DOT_COLOR = {
    "Running": "#34d399",
    "Available": "#34d399",
    "Degraded": "#fbbf24",
    "Stopped": "#6b7280",
    "Error": "#ff6b6b",
    "Not detected": "#6b7280",
}

PRIMARY_SERVICES: tuple[tuple[str, str, str, int | None, str | None], ...] = (
    # (key, display_name, target_tool, web_port, container_name)
    ("HDFS", "HDFS", "HDFS", 9870, "namenode"),
    ("Spark", "Spark", "Spark", 8080, "spark-master"),
    ("Kafka", "Kafka", "Kafka", 8085, "kafka"),
    ("Airflow", "Airflow", "Airflow", 8088, "airflow-webserver"),
    ("Jupyter", "Jupyter", "Other / Custom", 8888, "jupyter"),
)

# All 16 Hadoop ecosystem services + Jupyter for Full Dash (modeled after Main.dc.html)
FULL_SERVICES: tuple[tuple[str, str, str, int | None, str | None], ...] = (
    ("HDFS", "HDFS", "HDFS", 9870, "namenode"),
    ("YARN", "YARN", "YARN", 8088, "resourcemanager"),
    ("MapReduce", "MapReduce", "MapReduce", 19888, None),
    ("Hive", "Hive", "Hive", 10002, "hive-server"),
    ("Spark", "Spark", "Spark", 8080, "spark-master"),
    ("HBase", "HBase", "HBase", 16010, "hbase-master"),
    ("Kafka", "Kafka", "Kafka", 8085, "kafka"),
    ("ZooKeeper", "ZooKeeper", "ZooKeeper", 2181, "zookeeper"),
    ("Sqoop", "Sqoop", "Sqoop", None, None),
    ("Flume", "Flume", "Flume", None, None),
    ("Oozie", "Oozie", "Oozie", 11000, None),
    ("Pig", "Pig", "Pig", None, None),
    ("Impala", "Impala", "Impala", 25000, None),
    ("Presto / Trino", "Presto / Trino", "Presto / Trino", 8080, "trino"),
    ("Airflow", "Airflow", "Airflow", 8088, "airflow-webserver"),
    ("Ambari / Cloudera Manager", "Ambari / CM", "Ambari / Cloudera Manager", 8080, None),
    ("Elasticsearch", "Elasticsearch", "Elasticsearch", 9200, "elasticsearch"),
    ("Logstash", "Logstash", "Logstash", 9600, "logstash"),
    ("Jupyter", "Jupyter", "Other / Custom", 8888, "jupyter"),
)

_CLI_ONLY_TOOLS = frozenset({"Sqoop", "Pig"})

OTHER_TOOLS: tuple[str, ...] = tuple(
    t for t in TOOLS if t not in {"HDFS", "Spark", "Kafka", "Airflow", "Other / Custom"}
)

_CARD_QSS = (
    "QFrame#dashCard{"
    "background:#1d2026;border:1px solid #2c313a;border-radius:10px;"
    "}"
    "QFrame#dashCard:hover{border-color:#3a4250;}"
)

_CLICK_CARD_QSS = (
    "QFrame#metricCard{"
    "background:#1d2026;border:1px solid #2c313a;border-radius:10px;"
    "}"
    "QFrame#metricCard:hover{border-color:#4f8cff;}"
    "QFrame#metricCard:focus{border:2px solid #4ea1ff;}"
)

_TILE_QSS = (
    "QFrame#svcTile{"
    "background:#14161a;border:1px solid #2c313a;border-radius:8px;"
    "}"
    "QFrame#svcTile:hover{border-color:#4f8cff;}"
    "QFrame#svcTile:focus{border:2px solid #4ea1ff;}"
)

_CUSTOM_TILE_QSS = (
    "QFrame#customTile{"
    "background:#14161a;border:1px dashed #3d4554;border-radius:8px;"
    "}"
    "QFrame#customTile:hover{border-color:#4f8cff;}"
    "QFrame#customTile:focus{border:2px solid #4ea1ff;}"
)

_BAR_QSS = (
    "QProgressBar{background:#2c313a;border:none;border-radius:4px;max-height:8px;min-height:8px;text-align:center;}"
    "QProgressBar::chunk{background:#4f8cff;border-radius:4px;}"
)

_TABLE_QSS = (
    "QTableWidget{background:#1d2026;border:none;gridline-color:#262a33;selection-background-color:#263248;}"
    "QHeaderView::section{background:#181b20;color:#9aa3af;border:none;border-bottom:1px solid #2c313a;"
    "padding:6px 8px;font-size:11px;font-weight:bold;}"
    "QTableWidget::item{padding:5px 8px;border-bottom:1px solid #262a33;}"
)


def _lbl_header(text: str) -> QLabel:
    lbl = QLabel(text.upper())
    lbl.setStyleSheet("color:#9aa3af;font-size:11px;font-weight:bold;letter-spacing:0.6px;border:none;background:transparent;")
    return lbl


class _ServiceTile(QFrame):
    """Clickable service status card with colored status indicator and right-click menu."""

    clicked = Signal(str)

    def __init__(self, key: str, title: str, target_tool: str, dashed: bool = False):
        super().__init__()
        self.key = key
        self.target_tool = target_tool
        self.setObjectName("customTile" if dashed else "svcTile")
        self.setStyleSheet(_CUSTOM_TILE_QSS if dashed else _TILE_QSS)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)
        self.setMinimumHeight(74)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.name_lbl = QLabel(f"<b>{title}</b>")
        self.name_lbl.setStyleSheet("color:#e8eaed;font-size:13px;border:none;")
        self.dot_lbl = QLabel("●")
        self.dot_lbl.setStyleSheet("color:#6b7280;font-size:10px;border:none;")
        self.status_lbl = QLabel("" if dashed else "Stopped")
        self.status_lbl.setStyleSheet("color:#9aa3af;font-size:11px;border:none;")
        top.addWidget(self.name_lbl)
        top.addStretch()
        if not dashed:
            top.addWidget(self.dot_lbl)
            top.addWidget(self.status_lbl)
        lay.addLayout(top)

        self.detail_lbl = QLabel("+ Add / manage custom tool" if dashed else "Click Refresh to inspect")
        self.detail_lbl.setWordWrap(True)
        self.detail_lbl.setStyleSheet("color:#9aa3af;font-size:11px;border:none;")
        lay.addWidget(self.detail_lbl)

    def set_state(self, status: str, detail: str):
        dot_c = _DOT_COLOR.get(status, "#6b7280")
        txt_c = _STATUS_COLOR.get(status, "#9aa3af")
        self.dot_lbl.setStyleSheet(f"color:{dot_c};font-size:10px;border:none;")
        self.status_lbl.setText(status)
        self.status_lbl.setStyleSheet(f"color:{txt_c};font-size:11px;font-weight:bold;border:none;")
        self.detail_lbl.setText(detail)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.target_tool)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.target_tool)
            return
        super().keyPressEvent(event)


class _MetricCard(QFrame):
    """Key metric card with large figure, optional progress bar, and clickable drill-down."""

    clicked = Signal(str)

    def __init__(self, title: str, target_tool: str, with_bar: bool = True):
        super().__init__()
        self.target_tool = target_tool
        self.setObjectName("metricCard")
        self.setStyleSheet(_CLICK_CARD_QSS)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.TabFocus)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(6)
        lay.addWidget(_lbl_header(title))

        self.big_lbl = QLabel("--")
        self.big_lbl.setStyleSheet("color:#e8eaed;font-size:24px;font-weight:bold;border:none;")
        lay.addWidget(self.big_lbl)

        self.bar: QProgressBar | None = None
        if with_bar:
            self.bar = QProgressBar()
            self.bar.setRange(0, 100)
            self.bar.setValue(0)
            self.bar.setTextVisible(False)
            self.bar.setStyleSheet(_BAR_QSS)
            lay.addWidget(self.bar)

        self.sub_lbl = QLabel("Waiting for probe")
        self.sub_lbl.setWordWrap(True)
        self.sub_lbl.setStyleSheet("color:#9aa3af;font-size:11px;border:none;")
        lay.addWidget(self.sub_lbl)
        lay.addStretch()

    def set_metric(self, big: str, sub: str, pct: int | None = None, color: str = "#e8eaed"):
        self.big_lbl.setText(big)
        self.big_lbl.setStyleSheet(f"color:{color};font-size:24px;font-weight:bold;border:none;")
        self.sub_lbl.setText(sub)
        if self.bar is not None and pct is not None:
            self.bar.setValue(max(0, min(100, int(pct))))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit(self.target_tool)
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event):
        if event.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Space):
            self.clicked.emit(self.target_tool)
            return
        super().keyPressEvent(event)


def _table_widget(headers: list[str]) -> QTableWidget:
    tbl = QTableWidget(0, len(headers))
    tbl.setHorizontalHeaderLabels(headers)
    tbl.setEditTriggers(QAbstractItemView.NoEditTriggers)
    tbl.setSelectionBehavior(QAbstractItemView.SelectRows)
    tbl.setSelectionMode(QAbstractItemView.SingleSelection)
    tbl.verticalHeader().setVisible(False)
    tbl.setShowGrid(False)
    tbl.setStyleSheet(_TABLE_QSS)
    hdr = tbl.horizontalHeader()
    hdr.setStretchLastSection(False)
    hdr.setSectionResizeMode(0, QHeaderView.Stretch)
    for c in range(1, len(headers)):
        hdr.setSectionResizeMode(c, QHeaderView.ResizeToContents)
    tbl.setMinimumHeight(140)
    return tbl


class DashboardTab(QWidget):
    """Dedicated top-level Cluster & Hadoop Ecosystem Dashboard tab."""

    switch_tool_requested = Signal(str)
    test_connection_requested = Signal()
    open_palette_requested = Signal()
    container_action_requested = Signal(str, str)  # container, action
    open_url_requested = Signal(str)
    rerun_command_requested = Signal(str, dict, str)  # cmd_id, params, cli

    def __init__(self, run_async, profile_provider, is_live_provider, transfers_provider=None, full_mode: bool = False, parent=None):
        super().__init__(parent)
        self._run_async = run_async
        self._profile = profile_provider
        self._is_live = is_live_provider
        self._transfers_provider = transfers_provider or (lambda: [])
        self.full_mode = bool(full_mode)
        self._tracked_services = FULL_SERVICES if self.full_mode else PRIMARY_SERVICES
        self.setObjectName("dashTab")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setStyleSheet("QWidget#dashTab{background:#14161a;}")

        self._seq = 0
        self._in_flight = False
        self._visible = False
        self._last_spark_apps: list[tuple[str, dict]] = []
        self._recent_feed: list[dict] = []

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timer_fire)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background:#14161a;border:none;}")
        outer.addWidget(self.scroll)

        canvas = QWidget()
        canvas.setObjectName("dashCanvas")
        canvas.setStyleSheet("QWidget#dashCanvas{background:#14161a;color:#e8eaed;}")
        self.scroll.setWidget(canvas)

        root = QVBoxLayout(canvas)
        root.setContentsMargins(18, 16, 18, 18)
        root.setSpacing(14)

        self._build_header(root)
        self._build_services_card(root)
        self._build_metrics_row(root)
        self._build_apps_card(root)
        self._build_bottom_row(root)
        root.addStretch()

        self._apply_offline_state()

    # -- section builders -----------------------------------------------------
    def _build_header(self, root: QVBoxLayout):
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        hdr.addWidget(logo_label(32, badge=True))

        left = QVBoxLayout()
        left.setSpacing(2)
        title_txt = "Hadoop Ecosystem — Full Dashboard" if self.full_mode else "Hadoop Ecosystem Dashboard"
        title = QLabel(f"<b>{title_txt}</b>")
        title.setStyleSheet("color:#e8eaed;font-size:18px;border:none;")
        self.subtitle_lbl = QLabel("Cluster overview · click Refresh to inspect services")
        self.subtitle_lbl.setStyleSheet("color:#9aa3af;font-size:12px;border:none;")
        left.addWidget(title)
        left.addWidget(self.subtitle_lbl)
        hdr.addLayout(left, 1)

        self.updated_lbl = QLabel("Updated --")
        self.updated_lbl.setStyleSheet("color:#9aa3af;font-size:12px;border:none;")
        self.auto_refresh_box = QComboBox()
        self.auto_refresh_box.addItems(["Auto: Off", "Auto: 5s", "Auto: 15s", "Auto: 30s"])
        self.auto_refresh_box.setToolTip("Auto-refresh interval (pauses automatically when Dashboard tab is hidden)")
        self.auto_refresh_box.currentIndexChanged.connect(lambda _: self._reschedule_timer())

        self.test_btn = QPushButton("Test connection")
        self.test_btn.clicked.connect(self.test_connection_requested.emit)
        self.run_cmd_btn = QPushButton("Run command (Ctrl+K)")
        self.run_cmd_btn.clicked.connect(self.open_palette_requested.emit)
        self.refresh_btn = QPushButton("Refresh")
        set_role(self.refresh_btn, "primary")
        self.refresh_btn.clicked.connect(self.refresh)

        for w in (self.updated_lbl, self.auto_refresh_box, self.test_btn, self.run_cmd_btn, self.refresh_btn):
            hdr.addWidget(w)
        root.addLayout(hdr)

    def _build_services_card(self, root: QVBoxLayout):
        card = QFrame()
        card.setObjectName("dashCard")
        card.setStyleSheet(_CARD_QSS)
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)

        top = QHBoxLayout()
        top.addWidget(_lbl_header("Services" if self.full_mode else "Services · Bigdata-Lab & Ecosystem"))
        top.addStretch()

        self.service_tiles: dict[str, _ServiceTile] = {}
        self.other_toggle_btn: QPushButton | None = None
        self.other_grid_box: QWidget | None = None

        if self.full_mode:
            v.addLayout(top)
            grid = QGridLayout()
            grid.setSpacing(10)
            cols = 6
            for idx, (key, title, target_tool, port, container) in enumerate(FULL_SERVICES):
                tile = _ServiceTile(key, title, target_tool)
                if key in _CLI_ONLY_TOOLS:
                    tile.set_state("Available", "CLI tool")
                elif key not in {"HDFS", "Spark", "Kafka", "Airflow", "Jupyter"}:
                    tile.set_state("Not detected", "Click to manage CLI")
                tile.clicked.connect(self.switch_tool_requested.emit)
                tile.setContextMenuPolicy(Qt.CustomContextMenu)
                tile.customContextMenuRequested.connect(
                    lambda pos, t=tile, p=port, c=container: self._open_tile_menu(t, pos, p, c)
                )
                grid.addWidget(tile, idx // cols, idx % cols)
                self.service_tiles[key] = tile
            custom_tile = _ServiceTile("Custom", "Custom", "Other / Custom", dashed=True)
            custom_tile.clicked.connect(self.switch_tool_requested.emit)
            c_idx = len(FULL_SERVICES)
            grid.addWidget(custom_tile, c_idx // cols, c_idx % cols)
            self.service_tiles["Custom"] = custom_tile
            v.addLayout(grid)
        else:
            self.other_toggle_btn = QPushButton(f"Other ecosystem tools ({len(OTHER_TOOLS)}) ▸")
            self.other_toggle_btn.setCheckable(True)
            self.other_toggle_btn.setFlat(True)
            self.other_toggle_btn.setCursor(Qt.PointingHandCursor)
            self.other_toggle_btn.setStyleSheet("color:#9aa3af;font-size:12px;border:none;padding:2px 6px;")
            self.other_toggle_btn.toggled.connect(self._toggle_other_tools)
            top.addWidget(self.other_toggle_btn)
            v.addLayout(top)

            grid = QGridLayout()
            grid.setSpacing(10)
            for col, (key, title, target_tool, port, container) in enumerate(PRIMARY_SERVICES):
                tile = _ServiceTile(key, title, target_tool)
                tile.clicked.connect(self.switch_tool_requested.emit)
                tile.setContextMenuPolicy(Qt.CustomContextMenu)
                tile.customContextMenuRequested.connect(
                    lambda pos, t=tile, p=port, c=container: self._open_tile_menu(t, pos, p, c)
                )
                grid.addWidget(tile, 0, col)
                self.service_tiles[key] = tile
            v.addLayout(grid)

            self.other_grid_box = QWidget()
            self.other_grid_box.setStyleSheet("background:transparent;border:none;")
            og = QGridLayout(self.other_grid_box)
            og.setContentsMargins(0, 4, 0, 0)
            og.setSpacing(10)
            other_items = list(OTHER_TOOLS) + ["Custom"]
            for i, tool_name in enumerate(other_items):
                is_custom = tool_name == "Custom"
                target = "Other / Custom" if is_custom else tool_name
                tile = _ServiceTile(tool_name, tool_name, target, dashed=is_custom)
                if not is_custom:
                    tile.set_state("Available" if tool_name in _CLI_ONLY_TOOLS else "Not detected",
                                   "CLI tool" if tool_name in _CLI_ONLY_TOOLS else "Click to manage CLI")
                tile.clicked.connect(self.switch_tool_requested.emit)
                og.addWidget(tile, i // 5, i % 5)
                self.service_tiles[tool_name] = tile
            self.other_grid_box.hide()
            v.addWidget(self.other_grid_box)

        root.addWidget(card)

    def _build_metrics_row(self, root: QVBoxLayout):
        row = QGridLayout()
        row.setSpacing(12)

        self.metric_hdfs = _MetricCard("HDFS capacity", "HDFS", with_bar=True)
        self.metric_spark = _MetricCard("Spark cluster", "Spark", with_bar=True)
        self.metric_kafka = _MetricCard("Kafka", "Kafka", with_bar=False)
        self.metric_airflow = _MetricCard("Airflow", "Airflow", with_bar=False)

        for col, card in enumerate((self.metric_hdfs, self.metric_spark, self.metric_kafka, self.metric_airflow)):
            card.clicked.connect(self.switch_tool_requested.emit)
            row.addWidget(card, 0, col)
            row.setColumnStretch(col, 1)
        root.addLayout(row)

    def _build_apps_card(self, root: QVBoxLayout):
        card = QFrame()
        card.setObjectName("dashCard")
        card.setStyleSheet(_CARD_QSS)
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(8)
        v.addWidget(_lbl_header("Running applications & active transfers (Spark, HDFS)"))

        self.apps_table = _table_widget(["Name", "Tool", "User", "Progress", "State"])
        v.addWidget(self.apps_table)
        root.addWidget(card)

    def _build_bottom_row(self, root: QVBoxLayout):
        row = QGridLayout()
        row.setSpacing(12)

        pipe_card = QFrame()
        pipe_card.setObjectName("dashCard")
        pipe_card.setStyleSheet(_CARD_QSS)
        pv = QVBoxLayout(pipe_card)
        pv.setContentsMargins(16, 14, 16, 14)
        pv.setSpacing(8)
        pv.addWidget(_lbl_header("Pipelines (Airflow, Oozie, Sqoop, Flume)"))
        self.pipelines_table = _table_widget(["Pipeline / DAG", "Status", "Detail"])
        pv.addWidget(self.pipelines_table)

        feed_card = QFrame()
        feed_card.setObjectName("dashCard")
        feed_card.setStyleSheet(_CARD_QSS)
        fv = QVBoxLayout(feed_card)
        fv.setContentsMargins(16, 14, 16, 14)
        fv.setSpacing(8)
        fv.addWidget(_lbl_header("Recent commands and alerts"))
        self.feed_table = _table_widget(["Event / Command", "Status", "Time"])
        self.feed_table.cellDoubleClicked.connect(self._on_feed_double_click)
        self.feed_table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.feed_table.customContextMenuRequested.connect(self._open_feed_menu)
        fv.addWidget(self.feed_table)

        row.addWidget(pipe_card, 0, 0)
        row.addWidget(feed_card, 0, 1)
        row.setColumnStretch(0, 1)
        row.setColumnStretch(1, 1)
        root.addLayout(row)

    # -- public state & lifecycle ---------------------------------------------
    def set_connection_info(self, profile_name: str, user: str, transport: str, connected: bool):
        conn_txt = f"Connected ({transport})" if connected else "Disconnected"
        reachable = sum(
            1 for k, *_ in self._tracked_services
            if self.service_tiles[k].status_lbl.text() in ("Running", "Available")
        )
        scope = "services" if self.full_mode else "configured services"
        self.subtitle_lbl.setText(
            f"{profile_name} · user: {user} · {conn_txt} · {reachable} of {len(self._tracked_services)} {scope} reachable"
        )

    def set_recent_feed(self, entries: list[dict]):
        self._recent_feed = list(entries)
        self.feed_table.setRowCount(0)
        if not self._recent_feed:
            self._set_empty_row(self.feed_table, "No recent commands yet")
            return
        self.feed_table.setRowCount(len(self._recent_feed))
        for r, item in enumerate(self._recent_feed):
            ev = QTableWidgetItem(item.get("text", ""))
            ev.setData(Qt.UserRole, item)
            st_txt = item.get("status", "ok").upper()
            st = QTableWidgetItem(st_txt)
            st.setForeground(Qt.GlobalColor.red if st_txt == "ERROR" else Qt.GlobalColor.green)
            tm = QTableWidgetItem(item.get("time", ""))
            self.feed_table.setItem(r, 0, ev)
            self.feed_table.setItem(r, 1, st)
            self.feed_table.setItem(r, 2, tm)

    def refresh_transfers_only(self):
        self._render_apps_and_transfers()

    def on_tab_visible(self, visible: bool):
        self._visible = bool(visible)
        if visible:
            self._render_apps_and_transfers()
            self.refresh()
        else:
            self._timer.stop()

    def stop_refresh(self):
        self._visible = False
        self._timer.stop()

    def refresh(self):
        self._render_apps_and_transfers()
        if self._in_flight:
            return
        if not self._is_live():
            self._apply_offline_state()
            self._reschedule_timer()
            return

        self._in_flight = True
        self._seq += 1
        seq = self._seq
        p = self._profile()
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Refreshing…")

        def work():
            dmap = fetch_docker_containers() if getattr(p, "docker", False) else {}
            hdfs = probe_hdfs_summary(p, dmap)
            spark = probe_spark(p, dmap)
            kafka = probe_kafka(p, dmap)
            airflow = probe_airflow(p, dmap)
            jupyter = probe_generic_tool("Jupyter", p, dmap)
            others = {}
            for name in OTHER_TOOLS:
                if name in ("YARN", "ZooKeeper", "Presto / Trino", "Hive", "HBase", "Oozie", "Impala", "Flume",
                            "Ambari / Cloudera Manager", "Elasticsearch", "Logstash"):
                    others[name] = probe_generic_tool(name, p, dmap)
            return {
                "hdfs": hdfs,
                "spark": spark,
                "kafka": kafka,
                "airflow": airflow,
                "jupyter": jupyter,
                "others": others,
                "docker_count": len(dmap),
                "docker_running": sum(1 for v in dmap.values() if v["state"] == "running"),
            }

        def done(res):
            self._in_flight = False
            self.refresh_btn.setEnabled(True)
            self.refresh_btn.setText("Refresh")
            if seq == self._seq:
                self._apply_probe_result(res)
                self._reschedule_timer()

        def fail(e):
            self._in_flight = False
            self.refresh_btn.setEnabled(True)
            self.refresh_btn.setText("Refresh")
            self.subtitle_lbl.setText(f"Probe error: {e}")
            self._reschedule_timer()

        self._run_async(work, done, fail)

    # -- internal helpers -----------------------------------------------------
    def _auto_interval_ms(self) -> int:
        idx = self.auto_refresh_box.currentIndex()
        return {1: 5_000, 2: 15_000, 3: 30_000}.get(idx, 0)

    def _reschedule_timer(self):
        self._timer.stop()
        ms = self._auto_interval_ms()
        if self._visible and ms > 0 and not self._in_flight:
            self._timer.start(ms)

    def _on_timer_fire(self):
        if self._visible and not self.isMinimized() and self._auto_interval_ms() > 0:
            self.refresh()

    def _toggle_other_tools(self, checked: bool):
        self.other_grid_box.setVisible(checked)
        arrow = "▾" if checked else "▸"
        self.other_toggle_btn.setText(f"Other ecosystem tools ({len(OTHER_TOOLS)}) {arrow}")

    def _open_tile_menu(self, tile: _ServiceTile, pos, web_port: int | None, container: str | None):
        prof = self._profile()
        resolved_c = prof.resolve_container(container) if (container and hasattr(prof, "resolve_container")) else container
        port_key = {
            "HDFS": "hdfs", "Spark": "spark", "Kafka": "kafka-ui", "Airflow": "airflow",
            "Jupyter": "jupyter", "YARN": "yarn", "Hive": "hive", "HBase": "hbase",
            "Presto / Trino": "trino", "Oozie": "oozie", "Impala": "impala",
            "Elasticsearch": "elasticsearch", "Logstash": "logstash",
        }.get(tile.key)
        resolved_p = (prof.service_port(port_key, web_port) if (port_key and web_port and hasattr(prof, "service_port")) else web_port)
        m = QMenu(self)
        m.addAction(f"Manage {tile.key} in Workspace").triggered.connect(
            lambda: self.switch_tool_requested.emit(tile.target_tool)
        )
        if resolved_p is not None:
            m.addAction(f"Open Web UI (:{resolved_p})").triggered.connect(
                lambda: self.open_url_requested.emit(f"http://{prof.host}:{resolved_p}")
            )
        if resolved_c:
            m.addSeparator()
            for label, act in (("Start", "start"), ("Stop", "stop"), ("Restart", "restart"), ("View logs", "logs")):
                m.addAction(f"{label} ({resolved_c})").triggered.connect(
                    lambda _=False, c=resolved_c, a=act: self.container_action_requested.emit(c, a)
                )
        m.exec(tile.mapToGlobal(pos))

    def _on_feed_double_click(self, row: int, _col: int):
        it = self.feed_table.item(row, 0)
        data = it.data(Qt.UserRole) if it else None
        if isinstance(data, dict) and data.get("cmd_id"):
            self.rerun_command_requested.emit(data["cmd_id"], data.get("params") or {}, data.get("cli") or "")

    def _open_feed_menu(self, pos):
        row = self.feed_table.rowAt(pos.y())
        if row < 0:
            return
        it = self.feed_table.item(row, 0)
        data = it.data(Qt.UserRole) if it else None
        if not isinstance(data, dict):
            return
        m = QMenu(self)
        if data.get("cmd_id"):
            m.addAction("Re-run command").triggered.connect(
                lambda: self.rerun_command_requested.emit(data["cmd_id"], data.get("params") or {}, data.get("cli") or "")
            )
        cli = data.get("cli") or data.get("text") or ""
        if cli:
            m.addAction("Copy CLI").triggered.connect(lambda: QApplication.clipboard().setText(cli))
        m.exec(self.feed_table.viewport().mapToGlobal(pos))

    @staticmethod
    def _set_empty_row(tbl: QTableWidget, message: str):
        tbl.setRowCount(1)
        it = QTableWidgetItem(message)
        it.setForeground(Qt.GlobalColor.gray)
        tbl.setItem(0, 0, it)
        for c in range(1, tbl.columnCount()):
            tbl.setItem(0, c, QTableWidgetItem(""))

    def _apply_offline_state(self):
        for key, *_ in PRIMARY_SERVICES:
            self.service_tiles[key].set_state("Stopped", "Offline / test mode — connect a live profile to probe")
        self.metric_hdfs.set_metric("--", "Connect or switch to a live profile to probe HDFS", 0, "#9aa3af")
        self.metric_spark.set_metric("Offline", "No live Spark probe in offline mode", 0, "#9aa3af")
        self.metric_kafka.set_metric("Offline", "No live Kafka probe in offline mode", color="#9aa3af")
        self.metric_airflow.set_metric("Offline", "No live Airflow probe in offline mode", color="#9aa3af")
        self._last_spark_apps = []
        self._render_apps_and_transfers()
        self._set_empty_row(self.pipelines_table, "No Airflow DAGs found")
        if self._recent_feed:
            self.set_recent_feed(self._recent_feed)
        else:
            self._set_empty_row(self.feed_table, "No recent commands yet")

    def _apply_probe_result(self, res: dict):
        hdfs = res.get("hdfs") or {}
        spark = res.get("spark") or {}
        kafka = res.get("kafka") or {}
        airflow = res.get("airflow") or {}
        jupyter = res.get("jupyter") or {}

        self.service_tiles["HDFS"].set_state(hdfs.get("status", "Stopped"), hdfs.get("detail", ""))
        self.service_tiles["Spark"].set_state(spark.get("status", "Stopped"), spark.get("detail", ""))
        self.service_tiles["Kafka"].set_state(kafka.get("status", "Stopped"), kafka.get("detail", ""))
        self.service_tiles["Airflow"].set_state(airflow.get("status", "Stopped"), airflow.get("detail", ""))
        self.service_tiles["Jupyter"].set_state(jupyter.get("status", "Stopped"), jupyter.get("detail", ""))

        for name, info in (res.get("others") or {}).items():
            if name in self.service_tiles:
                self.service_tiles[name].set_state(info.get("status", "Not detected"), info.get("detail", ""))

        # Key Metrics: HDFS
        used, total = int(hdfs.get("used", 0) or 0), int(hdfs.get("total", 0) or 0)
        if total > 0:
            pct = int(round(used * 100 / total))
            tname = "HttpFS" if hdfs.get("httpfs") else "WebHDFS"
            self.metric_hdfs.set_metric(
                format_size(used),
                f"of {format_size(total)} · {hdfs.get('live', 0)} DNs · {tname}",
                pct,
                _STATUS_COLOR.get(hdfs.get("status", "Running"), "#e8eaed"),
            )
        else:
            self.metric_hdfs.set_metric(
                hdfs.get("status", "--"),
                hdfs.get("detail", "NameNode unreachable"),
                0,
                _STATUS_COLOR.get(hdfs.get("status", "Stopped"), "#9aa3af"),
            )

        # Key Metrics: Spark
        workers = spark.get("workers") or []
        if spark.get("status") in ("Running", "Degraded"):
            cores_total = sum(int(w.get("cores", 0) or 0) for w in workers)
            cores_used = sum(int(w.get("coresused", 0) or 0) for w in workers)
            pct = int(round(cores_used * 100 / cores_total)) if cores_total > 0 else 0
            self.metric_spark.set_metric(
                f"{cores_used} / {cores_total} cores" if cores_total else spark.get("status", "Running"),
                spark.get("summary") or spark.get("detail", ""),
                pct,
                _STATUS_COLOR.get(spark.get("status", "Running"), "#e8eaed"),
            )
        else:
            self.metric_spark.set_metric(
                spark.get("status", "Stopped"),
                spark.get("detail", "Spark Master unreachable"),
                0,
                _STATUS_COLOR.get(spark.get("status", "Stopped"), "#9aa3af"),
            )

        # Key Metrics: Kafka
        topics = kafka.get("topics") or []
        groups = kafka.get("groups") or []
        k_st = kafka.get("status", "Stopped")
        if k_st == "Running":
            k_big = f"{len(topics)} topics" if topics or groups else "Online"
            self.metric_kafka.set_metric(k_big, kafka.get("detail", ""), color="#34d399")
        else:
            self.metric_kafka.set_metric(k_st, kafka.get("detail", ""), color=_STATUS_COLOR.get(k_st, "#9aa3af"))

        # Key Metrics: Airflow
        a_st = airflow.get("status", "Stopped")
        dags = airflow.get("dags") or []
        a_big = "Healthy" if a_st == "Running" else a_st
        self.metric_airflow.set_metric(a_big, airflow.get("detail", ""), color=_STATUS_COLOR.get(a_st, "#9aa3af"))

        # Applications & Active Transfers
        self._last_spark_apps = list(spark.get("apps") or [])
        self._render_apps_and_transfers()

        # Pipelines (Airflow DAGs)
        self.pipelines_table.setRowCount(0)
        if dags:
            self.pipelines_table.setRowCount(len(dags))
            for r, d in enumerate(dags):
                dag_id = str(d.get("dag_id", ""))
                paused = str(d.get("is_paused", ""))
                st = "Paused" if paused.lower() == "true" else "Active"
                owners = str(d.get("owners", ""))
                self.pipelines_table.setItem(r, 0, QTableWidgetItem(dag_id))
                self.pipelines_table.setItem(r, 1, QTableWidgetItem(st))
                self.pipelines_table.setItem(r, 2, QTableWidgetItem(owners))
        else:
            msg = "No Airflow DAGs found"
            if airflow.get("status") != "Running":
                msg = f"Airflow {airflow.get('status', 'Stopped')} · {airflow.get('detail', '')}"
            self._set_empty_row(self.pipelines_table, msg)

        p = self._profile()
        reachable = sum(
            1 for k, *_ in self._tracked_services
            if self.service_tiles[k].status_lbl.text() in ("Running", "Available")
        )
        scope = "services" if self.full_mode else "configured services"
        dc_note = f" · {res['docker_running']}/{res['docker_count']} containers" if res.get("docker_count") else ""
        self.subtitle_lbl.setText(
            f"{p.name} · user: {p.user} · {reachable} of {len(self._tracked_services)} {scope} reachable{dc_note}"
        )
        self.updated_lbl.setText(f"Updated {datetime.datetime.now().strftime('%H:%M:%S')}")

    def _render_apps_and_transfers(self):
        rows: list[tuple[str, str, str, int | None, str]] = []
        for x in self._transfers_provider():
            rows.append((x.get("name", ""), x.get("tool", "HDFS Transfer"), x.get("user", ""), x.get("progress", 0), x.get("state", "Running")))
        for state, app in self._last_spark_apps[:10]:
            pct = 100 if state == "Completed" else None
            rows.append((
                str(app.get("name") or app.get("id", "")),
                "Spark",
                str(app.get("user") or ""),
                pct,
                state,
            ))

        self.apps_table.setRowCount(0)
        if not rows:
            self._set_empty_row(self.apps_table, "No active applications or transfers")
            return
        self.apps_table.setRowCount(len(rows))
        for r, (name, tool, user, pct, state) in enumerate(rows):
            self.apps_table.setItem(r, 0, QTableWidgetItem(name))
            self.apps_table.setItem(r, 1, QTableWidgetItem(tool))
            self.apps_table.setItem(r, 2, QTableWidgetItem(user))
            if pct is not None:
                bar = QProgressBar()
                bar.setRange(0, 100)
                bar.setValue(int(pct))
                bar.setTextVisible(False)
                bar.setStyleSheet(_BAR_QSS)
                self.apps_table.setCellWidget(r, 3, bar)
            else:
                self.apps_table.setItem(r, 3, QTableWidgetItem("Active" if state == "Active" else "--"))
            st_it = QTableWidgetItem(state)
            st_it.setForeground(Qt.GlobalColor.green if state in ("Running", "Active", "Completed") else Qt.GlobalColor.yellow)
            self.apps_table.setItem(r, 4, st_it)
