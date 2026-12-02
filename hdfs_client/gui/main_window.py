import concurrent.futures
import datetime
import html
import json
import os
import posixpath
import shutil
import subprocess
import sys
import tempfile

import requests
from PySide6.QtCore import QDir, QSettings, Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox,
                               QFileDialog, QFileSystemModel, QFrame, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QProgressBar, QPushButton,
                               QSplitter, QStackedWidget, QStyle, QTabWidget, QTextEdit, QTreeWidgetItem, QVBoxLayout,
                               QWidget)

from ..autodiscover import apply_discovery_to_profile, detected_containers_map, discover_docker_environment
from ..commands import TRANSFER_IDS, format_size
from ..console import run_terminal_line, tool_terminal_spec
from ..core import ConnectionFailed, FileSystem, HdfsError
from ..core.errors import from_remote
from ..diagnostics import run_checks
from ..ecosystem import ALL_BY_ID
from ..logger import AppLogger
from ..memo import MemoStore, default_memo_dir
from ..profile import load_profiles, make_fs, save_profiles
from .branding import logo_icon, logo_label, set_windows_app_id
from .command_panel import CommandPalette, CommandPanel, PermWidget
from .dashboard_tab import DashboardTab
from .docker_tab import DockerTab
from .memo_tab import MemoDirectoryTab
from .preview import DOC_EXTS, FilePreviewDialog, PREVIEW_DOC_LIMIT, PREVIEW_TEXT_LIMIT
from .settings_tab import SettingsTab
from .terminal_widget import TerminalWidget
from .tool_workspace import ToolManagerWidget, _CompactStack
from .widgets import (APP_QSS, DroppableHdfsTree, DroppableHostTree, ResultTable, TransferCancelled, TransfersPanel,
                      octal_to_rwx, set_role)
from .workers import Task

PROTECTED = {"/", "/user", "/tmp"}
COLORS = {"info": "#cbd5e1", "ok": "#4ec97b", "error": "#ff6b6b"}
human = format_size


class _DismissibleBanner(QFrame):
    """Top alert banner with a close (×) button and QLabel-compatible text() / setText() API."""

    def __init__(self, text: str = "", parent=None):
        super().__init__(parent)
        self.setObjectName("alertBanner")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 4, 6, 4)
        lay.setSpacing(8)
        self._label = QLabel(text)
        self._label.setWordWrap(True)
        self._label.setStyleSheet("background:transparent;border:none;padding:0;")
        self.close_btn = QPushButton("×")
        self.close_btn.setToolTip("Dismiss message")
        self.close_btn.setAccessibleName("Close alert banner")
        self.close_btn.setFixedSize(22, 22)
        self.close_btn.setCursor(Qt.PointingHandCursor)
        self.close_btn.clicked.connect(self.hide)
        lay.addWidget(self._label, 1)
        lay.addWidget(self.close_btn, 0, Qt.AlignVCenter)
        self.set_theme("warn")

    def text(self) -> str:
        return self._label.text()

    def setText(self, text: str):
        self._label.setText(text)

    def set_theme(self, kind: str = "warn"):
        if kind == "error":
            self.setStyleSheet(
                "QFrame#alertBanner{background:#7f1d1d;border-radius:4px;}"
                "QFrame#alertBanner QLabel{color:#fecaca;font-weight:bold;background:transparent;border:none;}"
                "QFrame#alertBanner QPushButton{background:transparent;color:#fecaca;border:1px solid #b91c1c;"
                "border-radius:3px;font-weight:bold;padding:0;}"
                "QFrame#alertBanner QPushButton:hover{background:#991b1b;color:#ffffff;}"
            )
        else:
            self.setStyleSheet(
                "QFrame#alertBanner{background:#ffb300;border-radius:4px;}"
                "QFrame#alertBanner QLabel{color:#111827;font-weight:500;background:transparent;border:none;}"
                "QFrame#alertBanner QPushButton{background:transparent;color:#111827;border:1px solid #b45309;"
                "border-radius:3px;font-weight:bold;padding:0;}"
                "QFrame#alertBanner QPushButton:hover{background:#d97706;color:#ffffff;}"
            )


class _HdfsTreeItem(QTreeWidgetItem):
    """QTreeWidgetItem supporting numeric size/mtime sorting in the HDFS tree."""

    def __lt__(self, other):
        tree = self.treeWidget()
        col = tree.sortColumn() if tree else 0
        if col == 1:
            return (self.data(0, Qt.UserRole + 4) or -1) < (other.data(0, Qt.UserRole + 4) or -1)
        if col == 4:
            return (self.data(0, Qt.UserRole + 5) or 0) < (other.data(0, Qt.UserRole + 5) or 0)
        return (self.text(col) or "").lower() < (other.text(col) or "").lower()


class MainWindow(QMainWindow):
    def __init__(self, profiles=None, fs_factory=make_fs, checks=run_checks, host_root=None, log_path=None,
                 use_settings: bool = True, memo_path: str | None = None):
        super().__init__()
        set_windows_app_id()
        self.setWindowTitle("HDFS Client")
        icon = logo_icon()
        self.setWindowIcon(icon)
        if QApplication.instance() is not None:
            QApplication.instance().setWindowIcon(icon)
        self.resize(1380, 860)
        self.setStyleSheet(APP_QSS)
        self.profiles = profiles or load_profiles()
        self.fs_factory, self.checks = fs_factory, checks
        self.fs: FileSystem | None = None
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(6)
        self._tasks = set()
        self._mgr_pool = QThreadPool(self)
        self._mgr_pool.setMaxThreadCount(4)
        self._mgr_tasks = set()
        self._closed = False
        self._health_in_flight = False
        self._health_timer = QTimer(self)
        self._health_timer.setInterval(5000)
        self._health_timer.timeout.connect(self._check_connection_alive)
        self._use_settings = use_settings
        self.preview_dialog: FilePreviewDialog | None = None
        self._preview_seq = 0
        self._preview_tmp: str | None = None
        self._activity_feed: list[dict] = []
        self.logger = AppLogger(log_path)
        self._memo_tmp: str | None = None
        if memo_path:
            resolved_memo = memo_path
        elif use_settings:
            resolved_memo = default_memo_dir()
        elif log_path:
            resolved_memo = os.path.join(os.path.dirname(os.path.abspath(log_path)), "memo")
        else:
            self._memo_tmp = tempfile.mkdtemp(prefix="hdfs_memo_")
            resolved_memo = os.path.join(self._memo_tmp, "memo")
        self.memo = MemoStore(resolved_memo)

        root = QWidget()
        self.setCentralWidget(root)
        lay = QVBoxLayout(root)

        # -- Connection bar ---------------------------------------------------
        bar = QHBoxLayout()
        self.brand_logo = logo_label(24, badge=True)
        bar.addWidget(self.brand_logo)
        self.profile_box = QComboBox()
        self.profile_box.addItems([p.name for p in self.profiles])
        self.user_edit = QLineEdit(self.profiles[0].user)
        self.user_edit.setMaximumWidth(120)
        self.connect_btn = QPushButton("Connect")
        set_role(self.connect_btn, "primary")
        self.disconnect_btn = QPushButton("Disconnect")
        self.disconnect_btn.setEnabled(False)
        self.disconnect_btn.setToolTip("Disconnect from HDFS")
        self.test_btn = QPushButton("Test connection")
        self.palette_btn = QPushButton("Commands (Ctrl+K)")
        self.terminal_btn = QPushButton("Terminal (Ctrl+T)")
        self.health_chip = QLabel("Cluster: --")
        self.health_chip.setStyleSheet("padding:2px 8px;border-radius:4px;background:#262930;color:#9ca3af")
        self.status = QPushButton("● Disconnected")
        self.status.setFlat(True)
        self.status.setCursor(Qt.PointingHandCursor)
        self.status.setToolTip("Click to run connection diagnostics")
        self.status.setStyleSheet("color:#ff6b6b;border:none;font-weight:bold")
        for w in (QLabel("Profile"), self.profile_box, QLabel("User"), self.user_edit,
                  self.connect_btn, self.disconnect_btn, self.test_btn, self.palette_btn, self.terminal_btn):
            bar.addWidget(w)
        bar.addStretch()
        bar.addWidget(self.health_chip)
        bar.addWidget(self.status)
        lay.addLayout(bar)

        self.banner = _DismissibleBanner("NameNode is in safe mode: writes will fail until DataNodes register.")
        self.banner.hide()
        lay.addWidget(self.banner)

        # -- Main split: (Host | transfer strip | HDFS) + CommandPanel --------
        self.main_split = QSplitter(Qt.Horizontal)
        self.main_split.setChildrenCollapsible(False)
        self.main_split.setHandleWidth(5)
        self.split = QSplitter(Qt.Horizontal)
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(5)

        root_dir = host_root or QDir.homePath()
        self.host_model = QFileSystemModel()
        self.host_model.setRootPath(root_dir)
        self.host_tree = DroppableHostTree()
        self.host_tree.setModel(self.host_model)
        self.host_tree.setRootIndex(self.host_model.index(root_dir))
        self.host_tree.setExpandsOnDoubleClick(False)
        self.host_tree.setTextElideMode(Qt.ElideMiddle)
        self.host_tree.doubleClicked.connect(self._on_host_double_click)
        self.host_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.host_tree.customContextMenuRequested.connect(self._open_host_menu)
        self.host_tree.hideColumn(2)  # hide Type; keep Name, Size, Modified
        hh = self.host_tree.header()
        hh.setStretchLastSection(False)
        hh.setSectionResizeMode(0, QHeaderView.Stretch)
        hh.setSectionResizeMode(1, QHeaderView.Interactive)
        hh.setSectionResizeMode(3, QHeaderView.Interactive)
        self.host_tree.setColumnWidth(1, 78)
        self.host_tree.setColumnWidth(3, 122)

        self.host_path_edit = QLineEdit(root_dir)
        self.host_path_edit.setMinimumWidth(80)
        self.host_path_edit.setAccessibleName("Host folder path")
        self.host_path_edit.returnPressed.connect(self._jump_host_path)
        self.host_up_btn = QPushButton("Up")
        self.host_up_btn.setToolTip("Go to parent host folder")
        self.host_up_btn.clicked.connect(self._host_up)
        self.host_home_btn = QPushButton("Home")
        self.host_home_btn.setToolTip("Go to home folder")
        self.host_home_btn.clicked.connect(lambda: self._open_host_dir(QDir.homePath()))
        self.host_browse_btn = QPushButton("Open…")
        self.host_browse_btn.setToolTip("Choose any host folder")
        self.host_browse_btn.clicked.connect(self._browse_host_dir)
        self.host_preview_btn = QPushButton("Preview")
        self.host_preview_btn.setEnabled(False)
        self.host_preview_btn.setToolTip("Preview selected Host file or folder (Space)")
        self.host_preview_btn.clicked.connect(lambda: self.preview_host())
        self.host_filter = QLineEdit()
        self.host_filter.setPlaceholderText("Filter…")
        self.show_hidden_cb = QCheckBox("Show hidden")
        host_bar = QVBoxLayout()
        host_bar.setContentsMargins(0, 0, 0, 0)
        host_bar.setSpacing(4)
        host_top = QHBoxLayout()
        host_top.addWidget(QLabel("<b>Host</b>"))
        host_top.addWidget(self.host_path_edit, 1)
        for w in (self.host_up_btn, self.host_home_btn, self.host_browse_btn):
            host_top.addWidget(w)
        host_bot = QHBoxLayout()
        host_bot.addWidget(self.host_preview_btn)
        host_bot.addWidget(self.host_filter, 1)
        host_bot.addWidget(self.show_hidden_cb)
        host_bar.addLayout(host_top)
        host_bar.addLayout(host_bot)

        self.hdfs_tree = DroppableHdfsTree()
        self.hdfs_tree.setHeaderLabels(["Name", "Size", "Owner", "Permission", "Modified"])
        self.hdfs_tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.hdfs_tree.setIndentation(14)
        self.hdfs_tree.setSortingEnabled(True)
        self.hdfs_tree.sortByColumn(0, Qt.AscendingOrder)
        hdr = self.hdfs_tree.header()
        hdr.setStretchLastSection(False)
        hdr.setMinimumSectionSize(44)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        for c, w in ((1, 60), (2, 52), (3, 102), (4, 110)):
            hdr.setSectionResizeMode(c, QHeaderView.Interactive)
            self.hdfs_tree.setColumnWidth(c, w)
        self.hdfs_tree.itemExpanded.connect(self._expand)
        self.hdfs_tree.itemDoubleClicked.connect(self._on_hdfs_double_click)
        self.hdfs_tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.hdfs_tree.customContextMenuRequested.connect(self._open_hdfs_menu)

        self.buttons = {}
        for label, fn in (("Upload →", self.upload), ("← Download", self.download), ("Preview", lambda: self.preview_hdfs()),
                          ("New folder", self.mkdir), ("Rename", self.rename), ("Delete", self.delete), ("Refresh", self.refresh)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            b.setEnabled(False)
            self.buttons[label] = b
        set_role(self.buttons["Delete"], "danger")
        self.buttons["Upload →"].setToolTip("Upload selected Host file into HDFS")
        self.buttons["← Download"].setToolTip("Download selected HDFS file to Host")
        self.buttons["Preview"].setToolTip("Preview selected HDFS file or folder (Space)")
        self.buttons["Rename"].setToolTip("Rename selected HDFS item (F2)")
        self.buttons["Delete"].setToolTip("Delete selected HDFS item (Del)")
        self.buttons["Refresh"].setToolTip("Refresh HDFS tree (F5)")

        self.hdfs_path_edit = QLineEdit("/")
        self.hdfs_path_edit.setMinimumWidth(80)
        self.hdfs_path_edit.setAccessibleName("HDFS path")
        self.hdfs_path_edit.returnPressed.connect(self._jump_hdfs_path)
        self.hdfs_filter = QLineEdit()
        self.hdfs_filter.setPlaceholderText("Filter…")
        self.hdfs_filter.textChanged.connect(self._apply_hdfs_filter)

        hdfs_bar = QVBoxLayout()
        hdfs_bar.setContentsMargins(0, 0, 0, 0)
        hdfs_bar.setSpacing(4)
        hdfs_top = QHBoxLayout()
        hdfs_top.addWidget(QLabel("<b>HDFS</b>"))
        hdfs_top.addWidget(self.hdfs_path_edit, 1)
        hdfs_top.addWidget(self.buttons["Preview"])
        hdfs_top.addWidget(self.buttons["Refresh"])
        hdfs_bot = QHBoxLayout()
        hdfs_bot.addWidget(self.hdfs_filter, 1)
        for w in (self.buttons["New folder"], self.buttons["Rename"], self.buttons["Delete"]):
            hdfs_bot.addWidget(w)
        hdfs_bar.addLayout(hdfs_top)
        hdfs_bar.addLayout(hdfs_bot)

        host_pane = self._pane_with_bar(host_bar, self.host_tree)
        host_pane.setMinimumWidth(260)
        self.hdfs_pane = self._pane_with_bar(hdfs_bar, self.hdfs_tree)

        self.tool_manager = ToolManagerWidget(
            run_async=self._run_manager_async,
            profile_provider=self.current_profile,
            local_path_provider=self._selected_host_path,
            is_live_provider=lambda: bool(self.current_profile().docker) or self.fs_factory is make_fs,
        )
        self.workspace_stack = _CompactStack()
        self.workspace_stack.setMinimumWidth(280)
        self.workspace_stack.addWidget(self.hdfs_pane)
        self.workspace_stack.addWidget(self.tool_manager)

        self.xfer_strip = QWidget()
        self.xfer_strip.setFixedWidth(104)
        xfer_lay = QVBoxLayout(self.xfer_strip)
        xfer_lay.setContentsMargins(2, 0, 2, 0)
        xfer_lay.addStretch()
        xfer_lay.addWidget(self.buttons["Upload →"])
        xfer_lay.addWidget(self.buttons["← Download"])
        xfer_lay.addStretch()

        self.split.addWidget(host_pane)
        self.split.addWidget(self.xfer_strip)
        self.split.addWidget(self.workspace_stack)
        self.split.setStretchFactor(0, 4)
        self.split.setStretchFactor(1, 0)
        self.split.setStretchFactor(2, 6)
        self.split.setSizes([340, 104, 496])

        self.cmd_panel = CommandPanel(
            get_hdfs_path=lambda: self.selected_hdfs()[0] or "/",
            get_local_path=self._selected_host_path,
            fs_provider=lambda: self.fs,
            known_hdfs_paths=self._known_hdfs_paths,
        )
        self.cmd_panel.setMinimumWidth(300)
        self.cmd_panel.run_requested.connect(self.execute_command)
        self.cmd_panel.guide_requested.connect(self._show_guide)
        self.cmd_panel.example_copied.connect(lambda ex: self.log(f"Copied example: {ex}", "info"))
        self.cmd_panel.tool_changed.connect(self._on_tool_changed)
        self.cmd_panel.send_to_terminal_requested.connect(self._send_cli_to_terminal)
        self.cmd_panel.saved_commands_changed.connect(self._persist_saved_commands)

        self.tool_manager.select_command_requested.connect(self.cmd_panel.select_command)
        self.tool_manager.run_command_requested.connect(self._run_from_manager)
        self.tool_manager.switch_tool_requested.connect(self._switch_from_manager)
        self.tool_manager.container_action_requested.connect(self._container_action)
        self.tool_manager.open_url_requested.connect(lambda u: QDesktopServices.openUrl(QUrl(u)))

        self.main_split.addWidget(self.split)
        self.main_split.addWidget(self.cmd_panel)
        self.main_split.setStretchFactor(0, 2)
        self.main_split.setStretchFactor(1, 1)
        self.main_split.setSizes([900, 440])

        # -- Bottom tabs ------------------------------------------------------
        self.bottom_tabs = QTabWidget()
        self.output_view = QPlainTextEdit()
        self.output_view.setReadOnly(True)
        self.output_view.setPlaceholderText("Run a command or click Explain to see output here.")
        self.output_view.setStyleSheet("font-family:Consolas,monospace")

        self.result_table = ResultTable()
        self.result_table.path_activated.connect(self._on_table_activated)
        self.transfers = TransfersPanel()
        self.terminal = TerminalWidget(hdfs_paths_provider=self._known_hdfs_paths)
        self.terminal.command_submitted.connect(self.run_terminal)

        log_tab = QWidget()
        log_lay = QVBoxLayout(log_tab)
        log_lay.setContentsMargins(0, 4, 0, 0)
        log_bar = QHBoxLayout()
        self.log_filter = QComboBox()
        self.log_filter.addItems(["All", "Info", "OK", "Error"])
        self.log_filter.currentTextChanged.connect(lambda _: self._rerender_log())
        self.log_search = QLineEdit()
        self.log_search.setPlaceholderText("Search log…")
        self.log_search.setMaximumWidth(180)
        self.log_search.textChanged.connect(lambda _: self._rerender_log())
        self.export_log_btn = QPushButton("Export log…")
        self.export_log_btn.clicked.connect(lambda: self.export_log())
        self.open_log_dir_btn = QPushButton("Open log folder")
        self.open_log_dir_btn.clicked.connect(self._open_log_dir)
        self.clear_log_btn = QPushButton("Clear")
        self.clear_log_btn.clicked.connect(self._clear_log)
        log_path_lbl = QLabel(self.logger.path)
        log_path_lbl.setStyleSheet("color:#9aa0a6;font-size:11px")
        for w in (QLabel("Level"), self.log_filter, self.log_search, self.export_log_btn,
                  self.open_log_dir_btn, self.clear_log_btn):
            log_bar.addWidget(w)
        log_bar.addStretch()
        log_bar.addWidget(log_path_lbl)
        log_lay.addLayout(log_bar)
        self.log_view = QTextEdit()
        self.log_view.setReadOnly(True)
        log_lay.addWidget(self.log_view)

        self.bottom_tabs.addTab(self.output_view, "Output")
        self.bottom_tabs.addTab(self.result_table, "Table")
        self.bottom_tabs.addTab(self.transfers, "Transfers")
        self.bottom_tabs.addTab(self.terminal, "Terminal")
        self.bottom_tabs.addTab(log_tab, "Log")
        self.bottom_tabs.setMinimumHeight(110)

        self.vert_split = QSplitter(Qt.Vertical)
        self.vert_split.setChildrenCollapsible(False)
        self.vert_split.setHandleWidth(5)
        self.vert_split.addWidget(self.main_split)
        self.vert_split.addWidget(self.bottom_tabs)
        self.vert_split.setStretchFactor(0, 3)
        self.vert_split.setStretchFactor(1, 1)
        self.vert_split.setSizes([580, 220])

        self._startup_tab_name = "Workspace"
        self._heartbeat_ms = 5000
        self._auto_discover = True
        self._prefs = {
            "display_name": "HDFS User",
            "start_dir": "/",
            "density": "Comfortable",
            "text_size": "Medium",
            "root_warn": True,
            "confirm_destructive": True,
            "show_preview": True,
            "notif_cmd": True,
            "notif_xfer": True,
            "notif_down": True,
        }
        self.dashboard_tab = DashboardTab(
            run_async=self._run_manager_async,
            profile_provider=self.current_profile,
            is_live_provider=lambda: bool(self.current_profile().docker) or self.fs_factory is make_fs,
            transfers_provider=self.transfers.active_transfers,
            full_mode=False,
        )
        self.full_dashboard_tab = DashboardTab(
            run_async=self._run_manager_async,
            profile_provider=self.current_profile,
            is_live_provider=lambda: bool(self.current_profile().docker) or self.fs_factory is make_fs,
            transfers_provider=self.transfers.active_transfers,
            full_mode=True,
        )
        for dash in (self.dashboard_tab, self.full_dashboard_tab):
            dash.switch_tool_requested.connect(self._switch_from_dashboard)
            dash.test_connection_requested.connect(self._test_connection_from_dashboard)
            dash.open_palette_requested.connect(self.open_palette)
            dash.container_action_requested.connect(self._container_action)
            dash.open_url_requested.connect(lambda u: QDesktopServices.openUrl(QUrl(u)))
            dash.rerun_command_requested.connect(self._rerun_from_dashboard)

        self.docker_tab = DockerTab(
            run_async=self._run_manager_async,
            is_live_provider=lambda: bool(self.current_profile().docker) or self.fs_factory is make_fs,
        )
        self.docker_tab.containers_action_requested.connect(self._containers_action)
        self.docker_tab.compose_action_requested.connect(self._compose_action)
        self.docker_tab.use_container_requested.connect(self._use_container_from_docker)
        self.docker_tab.auto_detect_requested.connect(lambda: self.auto_detect_docker(silent=False))

        self.memo_tab = MemoDirectoryTab(self.memo)
        self.settings_tab = SettingsTab(self.profiles, self.memo.dir_path, self.logger.path, sorted(PROTECTED))
        self.settings_tab.back_to_dashboard_requested.connect(lambda: self.view_tabs.setCurrentWidget(self.dashboard_tab))
        self.settings_tab.profile_saved.connect(self._on_profile_saved)
        self.settings_tab.profiles_list_changed.connect(self._on_profiles_list_changed)
        self.settings_tab.settings_applied.connect(self._on_settings_applied)
        self.settings_tab.reset_requested.connect(self._on_settings_reset)
        self.settings_tab.auto_detect_requested.connect(lambda: self.auto_detect_docker(silent=False))
        self.settings_tab.test_connection_requested.connect(self._test_connection_from_dashboard)
        self.settings_tab.clear_history_requested.connect(self._clear_command_history)
        self.settings_tab.protected_paths_changed.connect(self._on_protected_paths_changed)

        self.view_tabs = QTabWidget()
        self.view_tabs.addTab(self.vert_split, "Workspace")
        self.view_tabs.addTab(self.dashboard_tab, "Dashboard Conc")
        self.view_tabs.addTab(self.full_dashboard_tab, "Full Dash")
        self.view_tabs.addTab(self.docker_tab, "Docker")
        self.view_tabs.addTab(self.memo_tab, "MemoDirectory")
        self.view_tabs.addTab(self.settings_tab, "Settings")
        self.view_tabs.currentChanged.connect(self._on_view_tab_changed)
        lay.addWidget(self.view_tabs, 1)

        # -- Status bar -------------------------------------------------------
        sb = self.statusBar()
        self.sel_status = QLabel("No selection")
        self.user_status = QLabel("")
        self.conn_status = QLabel("Disconnected")
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(180)
        self.progress.hide()
        sb.addWidget(self.sel_status, 1)
        sb.addPermanentWidget(self.progress)
        sb.addPermanentWidget(self.user_status)
        sb.addPermanentWidget(self.conn_status)

        # -- Signals & shortcuts ----------------------------------------------
        self.connect_btn.clicked.connect(self.connect_)
        self.disconnect_btn.clicked.connect(self.disconnect_)
        self.test_btn.clicked.connect(self.test_connection)
        self.status.clicked.connect(self.test_connection)
        self.palette_btn.clicked.connect(self.open_palette)
        self.terminal_btn.clicked.connect(self.focus_terminal)
        self.profile_box.currentIndexChanged.connect(self._on_top_profile_changed)
        self.user_edit.textChanged.connect(lambda _: self._update_status_bar())

        self.hdfs_tree.currentItemChanged.connect(lambda *_: self._on_selection_changed())
        self.hdfs_tree.itemSelectionChanged.connect(self._on_selection_changed)
        self.host_tree.selectionModel().currentChanged.connect(lambda *_: self._on_selection_changed())
        self.host_tree.hdfs_dropped.connect(self._on_hdfs_dropped)
        self.hdfs_tree.local_files_dropped.connect(self._on_local_dropped)

        self.host_model.directoryLoaded.connect(lambda p: self._apply_host_filter(self.host_model.index(p)))
        self.host_model.rowsInserted.connect(lambda parent, *_: self._apply_host_filter(parent))
        self.host_tree.expanded.connect(self._apply_host_filter)
        self.host_filter.textChanged.connect(lambda _: self._apply_host_filter(self.host_tree.rootIndex()))
        self.show_hidden_cb.toggled.connect(lambda _: self._apply_host_filter(self.host_tree.rootIndex()))

        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.open_palette)
        QShortcut(QKeySequence("Ctrl+T"), self, activated=self.focus_terminal)
        QShortcut(QKeySequence("Ctrl+L"), self, activated=self._focus_path_bar)
        QShortcut(QKeySequence("F5"), self, activated=self.refresh)
        QShortcut(QKeySequence("F2"), self, activated=self.rename)
        del_sc = QShortcut(QKeySequence(Qt.Key_Delete), self.hdfs_tree, activated=self.delete)
        del_sc.setContext(Qt.WidgetShortcut)
        hdfs_prev_sc = QShortcut(QKeySequence(Qt.Key_Space), self.hdfs_tree, activated=lambda: self.preview_hdfs())
        hdfs_prev_sc.setContext(Qt.WidgetShortcut)
        host_prev_sc = QShortcut(QKeySequence(Qt.Key_Space), self.host_tree, activated=lambda: self.preview_host())
        host_prev_sc.setContext(Qt.WidgetShortcut)

        self._restore_settings()
        self._apply_host_filter(self.host_tree.rootIndex())
        self.docker_tab.set_detected_map(detected_containers_map(self.current_profile()))
        self._update_status_bar()
        if self._use_settings and self._auto_discover and self.fs_factory is make_fs:
            QTimer.singleShot(600, lambda: self.auto_detect_docker(silent=True))

    @staticmethod
    def _pane_with_bar(bar_layout, widget):
        box = QWidget()
        v = QVBoxLayout(box)
        v.setContentsMargins(0, 0, 0, 0)
        v.addLayout(bar_layout)
        v.addWidget(widget, 1)
        return box

    # -- settings -------------------------------------------------------------
    def _restore_settings(self):
        if not self._use_settings:
            return
        s = QSettings("hdfs_client", "desktop")
        if g := s.value("geometry"):
            self.restoreGeometry(g)
        if ms := s.value("main_split"):
            self.main_split.restoreState(ms)
        if sp := s.value("split"):
            self.split.restoreState(sp)
        if vs := s.value("vert_split"):
            self.vert_split.restoreState(vs)
        sp_sizes = self.split.sizes()
        if len(sp_sizes) == 3 and (sp_sizes[0] < 240 or sp_sizes[2] < 260):
            self.split.setSizes([340, 104, 496])
        ms_sizes = self.main_split.sizes()
        if len(ms_sizes) == 2 and (ms_sizes[0] < 540 or ms_sizes[1] < 280):
            self.main_split.setSizes([900, 440])
        self.show_hidden_cb.setChecked(s.value("show_hidden", False, type=bool))
        last_prof = s.value("profile", "")
        if last_prof and (idx := self.profile_box.findText(last_prof)) >= 0:
            self.profile_box.setCurrentIndex(idx)
        if rc := s.value("recent_commands"):
            self.cmd_panel.set_recent_commands([rc] if isinstance(rc, str) else list(rc))
        if saved_raw := s.value("saved_commands_json", "", type=str):
            try:
                loaded_saved = json.loads(saved_raw)
                if isinstance(loaded_saved, list):
                    self.cmd_panel.set_saved_commands(loaded_saved)
            except ValueError:
                pass
        last_dir = s.value("host_dir", "")
        if last_dir and os.path.isdir(last_dir):
            self._open_host_dir(last_dir)
        last_compose = s.value("docker_compose_file", "")
        if last_compose and os.path.isfile(last_compose):
            self.docker_tab.compose_edit.setText(last_compose)
        hb = s.value("heartbeat_ms", 5000, type=int)
        self._heartbeat_ms = hb if hb in (0, 5000, 10000, 30000) else 5000
        if self._heartbeat_ms > 0:
            self._health_timer.setInterval(self._heartbeat_ms)
        ar = s.value("dashboard_auto_refresh", 0, type=int)
        if 0 <= ar < self.dashboard_tab.auto_refresh_box.count():
            self.dashboard_tab.auto_refresh_box.setCurrentIndex(ar)
            self.full_dashboard_tab.auto_refresh_box.setCurrentIndex(ar)
        st_tab = s.value("startup_tab", "Workspace", type=str)
        self._startup_tab_name = st_tab or "Workspace"
        self._auto_discover = s.value("auto_discover", True, type=bool)
        if prefs_raw := s.value("prefs_json", "", type=str):
            try:
                loaded = json.loads(prefs_raw)
                if isinstance(loaded, dict):
                    self._prefs.update({k: v for k, v in loaded.items() if k in self._prefs})
            except ValueError:
                pass
        if prot_raw := s.value("protected_paths_json", "", type=str):
            try:
                prot = json.loads(prot_raw)
                if isinstance(prot, list) and prot:
                    cleaned = {"/"} | {("/" + str(x).strip().lstrip("/")) for x in prot if str(x).strip()}
                    PROTECTED.clear()
                    PROTECTED.update(cleaned)
                    self.settings_tab.set_protected_paths(sorted(PROTECTED))
            except ValueError:
                pass
        self._apply_live_prefs()
        for i in range(self.view_tabs.count()):
            if self.view_tabs.tabText(i) == self._startup_tab_name:
                self.view_tabs.setCurrentIndex(i)
                break

    def _save_settings(self):
        if not self._use_settings:
            return
        s = QSettings("hdfs_client", "desktop")
        s.setValue("geometry", self.saveGeometry())
        s.setValue("main_split", self.main_split.saveState())
        s.setValue("split", self.split.saveState())
        s.setValue("vert_split", self.vert_split.saveState())
        s.setValue("show_hidden", self.show_hidden_cb.isChecked())
        s.setValue("profile", self.profile_box.currentText())
        s.setValue("host_dir", self.host_model.rootPath())
        s.setValue("recent_commands", self.cmd_panel.recent_commands())
        s.setValue("saved_commands_json", json.dumps(self.cmd_panel.saved_commands()))
        s.setValue("docker_compose_file", self.docker_tab.compose_edit.text().strip())
        s.setValue("heartbeat_ms", self._heartbeat_ms)
        s.setValue("dashboard_auto_refresh", self.dashboard_tab.auto_refresh_box.currentIndex())
        s.setValue("startup_tab", self._startup_tab_name)
        s.setValue("auto_discover", self._auto_discover)
        s.setValue("prefs_json", json.dumps(self._prefs))
        s.setValue("protected_paths_json", json.dumps(sorted(PROTECTED)))

    # -- host & hdfs filtering ------------------------------------------------
    def _apply_host_filter(self, parent_idx):
        if not parent_idx.isValid():
            return
        show_hidden = self.show_hidden_cb.isChecked()
        q = self.host_filter.text().strip().lower()
        rows = self.host_model.rowCount(parent_idx)
        for row in range(rows):
            idx = self.host_model.index(row, 0, parent_idx)
            name = idx.data() or ""
            hide = (not show_hidden and name.startswith(".")) or (bool(q) and q not in name.lower())
            self.host_tree.setRowHidden(row, parent_idx, hide)

    def _open_host_dir(self, path: str):
        p = os.path.abspath(os.path.expanduser(path))
        if os.path.isdir(p):
            self.host_path_edit.setText(p)
            self.host_model.setRootPath(p)
            self.host_tree.setRootIndex(self.host_model.index(p))
            self._apply_host_filter(self.host_tree.rootIndex())
        else:
            self.log(f"Host folder not found: {p}", "error")

    def _on_host_double_click(self, idx):
        path = self.host_model.filePath(idx)
        if path and os.path.isdir(path):
            self._open_host_dir(path)
        elif path and os.path.isfile(path):
            self.preview_host(path)

    def _browse_host_dir(self):
        chosen = QFileDialog.getExistingDirectory(self, "Open host folder", self.host_model.rootPath())
        if chosen:
            self._open_host_dir(chosen)

    def _open_host_menu(self, pos):
        idx = self.host_tree.indexAt(pos)
        if not idx.isValid():
            return
        path = self.host_model.filePath(idx)
        m = QMenu(self)
        if os.path.isdir(path):
            m.addAction("Open folder").triggered.connect(lambda: self._open_host_dir(path))
            m.addAction("Preview folder").triggered.connect(lambda: self.preview_host(path))
        else:
            if os.path.isfile(path):
                m.addAction("Preview").triggered.connect(lambda: self.preview_host(path))
            if self.fs:
                m.addAction("Upload to HDFS").triggered.connect(lambda: (self.host_tree.setCurrentIndex(idx), self.upload()))
        m.addAction("Open in Explorer").triggered.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
        m.addAction("Copy path").triggered.connect(lambda: QApplication.clipboard().setText(path))
        m.exec(self.host_tree.viewport().mapToGlobal(pos))

    def _jump_host_path(self):
        self._open_host_dir(self.host_path_edit.text().strip())

    def _host_up(self):
        cur = self.host_model.rootPath()
        parent = os.path.dirname(cur)
        if parent and parent != cur and os.path.isdir(parent):
            self._open_host_dir(parent)

    def _apply_hdfs_filter(self):
        q = self.hdfs_filter.text().strip().lower()

        def walk(item):
            for i in range(item.childCount()):
                ch = item.child(i)
                name = ch.text(0).lower()
                if name != "…":
                    ch.setHidden(bool(q) and q not in name and ch.childCount() == 0)
                    walk(ch)

        for i in range(self.hdfs_tree.topLevelItemCount()):
            walk(self.hdfs_tree.topLevelItem(i))

    def _jump_hdfs_path(self):
        target = "/" + self.hdfs_path_edit.text().strip().lstrip("/")
        if self.fs:
            self.cmd_panel.select_command("ls", {"path": target})
            self.execute_command(ALL_BY_ID["ls"], self.cmd_panel.current_values())

    def _focus_path_bar(self):
        if self.host_tree.hasFocus():
            self.host_path_edit.setFocus()
            self.host_path_edit.selectAll()
        else:
            self.hdfs_path_edit.setFocus()
            self.hdfs_path_edit.selectAll()

    # -- logging & status -----------------------------------------------------
    def _append_log_html(self, ts_full, level, msg):
        ts_short = ts_full.split(" ")[-1]
        color = COLORS.get(level, COLORS["info"])
        self.log_view.append(f'<span style="color:{color}">[{ts_short}] {html.escape(msg)}</span>')

    def _rerender_log(self):
        self.log_view.clear()
        q = self.log_search.text().strip().lower()
        for ts, lvl, msg in self.logger.filtered(self.log_filter.currentText()):
            if not q or q in msg.lower() or q in lvl:
                self._append_log_html(ts, lvl, msg)

    def log(self, msg, level="info"):
        ts, lvl, text = self.logger.write(msg, level)
        want = self.log_filter.currentText().lower()
        q = self.log_search.text().strip().lower()
        if want in ("all", lvl) and (not q or q in text.lower() or q in lvl):
            self._append_log_html(ts, lvl, text)

    def export_log(self, dest_path=None):
        if not dest_path:
            dest_path, _ = QFileDialog.getSaveFileName(
                self, "Export log", os.path.join(QDir.homePath(), "hdfs_client.log"),
                "Log file (*.log);;Text file (*.txt);;JSON (*.json);;CSV (*.csv)",
            )
        if not dest_path:
            return 0
        count = self.logger.export(dest_path, self.log_filter.currentText())
        self.log(f"Exported {count} log entry(s) to {dest_path}", "ok")
        self._record_memo("file", f"Exported log ({count} entries)", detail=dest_path, outcome="ok", target=dest_path)
        return count

    def _open_log_dir(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(os.path.abspath(self.logger.path))))

    def _clear_log(self):
        self.logger.clear()
        self.log_view.clear()

    # -- async runner & lifecycle ---------------------------------------------
    def run(self, fn, ok=None, label="", progress=False, err=None):
        t = Task(fn)
        self._tasks.add(t)

        def done():
            self._tasks.discard(t)
            if not self._closed:
                self.progress.hide()

        def on_ok(res):
            done()
            if self._closed:
                return
            if label:
                self.log(f"{label}: done", "ok")
            if ok:
                ok(res)

        def on_err(e):
            done()
            if self._closed:
                return
            hint = getattr(e, "hint", "")
            self.log(f"{label or 'Error'}: {e}" + (f" — {hint}" if hint else ""), "error")
            if type(e).__name__ == "SafeMode":
                self.banner.setText("NameNode is in safe mode: writes will fail until DataNodes register.")
                self.banner.set_theme("warn")
                self.banner.show()
            elif isinstance(e, ConnectionFailed) and self.fs is not None:
                self._handle_connection_lost(str(e))
            if err:
                err(e)

        def on_progress(d, n):
            if not self._closed:
                self.progress.setMaximum(1000)
                self.progress.setValue(int(d * 1000 / max(n, 1)))

        t.signals.ok.connect(on_ok)
        t.signals.err.connect(on_err)
        if progress:
            self.progress.setValue(0)
            self.progress.show()
            t.signals.progress.connect(on_progress)
        self.pool.start(t)
        return t

    def closeEvent(self, event):
        self._closed = True
        self._health_timer.stop()
        self._save_settings()
        self.dashboard_tab.stop_refresh()
        self.full_dashboard_tab.stop_refresh()
        if self.preview_dialog is not None:
            self.preview_dialog.close()
        self.transfers.cancel_all_active()
        self.pool.waitForDone(3000)
        self._mgr_pool.waitForDone(3000)
        if self._preview_tmp:
            shutil.rmtree(self._preview_tmp, ignore_errors=True)
        self.host_tree.setModel(None)
        self.host_model.deleteLater()
        self.logger.close()
        self.memo.close()
        if self._memo_tmp:
            shutil.rmtree(self._memo_tmp, ignore_errors=True)
        super().closeEvent(event)

    def _need_fs(self):
        if not self.fs:
            self.log("Not connected", "error")
        return self.fs

    # -- connection & health --------------------------------------------------
    def current_profile(self):
        p = self.profiles[self.profile_box.currentIndex()]
        p.user = self.user_edit.text().strip() or p.user
        return p

    def test_connection(self):
        p = self.current_profile()
        self.view_tabs.setCurrentWidget(self.vert_split)
        self.output_view.setPlainText(f"Testing connection to {p.name} ({p.webhdfs_url})…")
        self.bottom_tabs.setCurrentWidget(self.output_view)

        def work(_):
            return self.checks(p)

        def show(res):
            lines = [f"Connection diagnostics ({p.name} · user={p.user}):"]
            for c in res:
                line = f"{'✓' if c.ok else '✗'} {c.name}" + (f" ({c.detail})" if c.detail else "") + ("" if c.ok else f" — {c.hint}")
                lines.append(line)
                self.log(line, "ok" if c.ok else "error")
                if c.name == "NameNode is out of safe mode":
                    self.banner.setVisible(not c.ok)
            lines.append("")
            all_ok = bool(res and all(c.ok for c in res))
            lines.append(f"All {len(res)} check(s) passed." if all_ok else "Failed: see hint above.")
            self.output_view.setPlainText("\n".join(lines))
            self.bottom_tabs.setCurrentWidget(self.output_view)
            self._record_memo(
                "connection",
                f"Diagnostics: {p.name}",
                detail="\n".join(lines[1:-2]),
                outcome="ok" if all_ok else "error",
                tool="HDFS",
                target=p.webhdfs_url,
            )

        self.run(work, show, "Test connection", err=lambda e: (
            self.output_view.setPlainText(f"Test connection error: {e}"),
            self._record_memo("connection", f"Diagnostics failed: {p.name}", detail=str(e), outcome="error", tool="HDFS", target=p.webhdfs_url),
        ))

    def _apply_health_chip(self, res):
        if res is None:
            return
        safe, n_live, missing = res
        if safe:
            self.health_chip.setText("Cluster: Safe Mode")
            self.health_chip.setStyleSheet("padding:2px 8px;border-radius:4px;background:#3f3216;color:#ffd26a")
        else:
            if "safe mode" in self.banner.text().lower():
                self.banner.hide()
            if missing > 0 or n_live == 0:
                self.health_chip.setText(f"Cluster: Degraded ({n_live} DNs)")
                self.health_chip.setStyleSheet("padding:2px 8px;border-radius:4px;background:#471d22;color:#ff8f99")
            else:
                self.health_chip.setText(f"Cluster: Healthy · {n_live} DNs")
                self.health_chip.setStyleSheet("padding:2px 8px;border-radius:4px;background:#1e3a2f;color:#7ee2a8")

    def _refresh_health(self):
        p = self.current_profile()
        if p.port == 1 or self.fs_factory is not make_fs:
            return

        def work(_):
            r = requests.get(f"{p.webhdfs_url}/jmx?qry=Hadoop:service=NameNode,name=NameNodeInfo", timeout=3)
            r.raise_for_status()
            beans = r.json().get("beans") or []
            if not beans:
                return None
            b = beans[0]
            live = json.loads(b["LiveNodes"]) if isinstance(b.get("LiveNodes"), str) else (b.get("LiveNodes") or {})
            return bool(b.get("Safemode")), len(live), int(b.get("NumberOfMissingBlocks", 0))

        self.run(work, self._apply_health_chip, err=lambda _: self.health_chip.setText("Cluster: Offline"))

    def _check_connection_alive(self):
        if self._closed or self.fs is None or self._health_in_flight:
            return
        fs = self.fs
        p = self.current_profile()
        live_jmx = p.port != 1 and self.fs_factory is make_fs
        self._health_in_flight = True

        def work(_):
            tr = getattr(fs, "t", None)
            if tr is not None and hasattr(tr, "url"):
                try:
                    r = requests.get(tr.url("/", "GETFILESTATUS"), timeout=3, allow_redirects=False)
                except requests.RequestException as e:
                    raise ConnectionFailed(f"HDFS unreachable ({e.__class__.__name__})") from e
                if r.status_code >= 400:
                    try:
                        body = r.json()
                    except ValueError:
                        body = None
                    r.close()
                    raise from_remote(r.status_code, body)
                r.close()
            else:
                fs.stat("/")

            if not live_jmx:
                return None
            try:
                jr = requests.get(f"{p.webhdfs_url}/jmx?qry=Hadoop:service=NameNode,name=NameNodeInfo", timeout=3)
                jr.raise_for_status()
                beans = jr.json().get("beans") or []
                if not beans:
                    return None
                b = beans[0]
                live = json.loads(b["LiveNodes"]) if isinstance(b.get("LiveNodes"), str) else (b.get("LiveNodes") or {})
                return bool(b.get("Safemode")), len(live), int(b.get("NumberOfMissingBlocks", 0))
            except requests.RequestException as e:
                raise ConnectionFailed(f"NameNode unreachable ({e.__class__.__name__})") from e

        t = Task(work)
        self._mgr_tasks.add(t)

        def on_ok(res):
            self._mgr_tasks.discard(t)
            self._health_in_flight = False
            if not self._closed and self.fs is fs:
                self._apply_health_chip(res)

        def on_err(e):
            self._mgr_tasks.discard(t)
            self._health_in_flight = False
            if not self._closed and self.fs is fs and isinstance(e, (ConnectionFailed, requests.RequestException)):
                self._handle_connection_lost(str(e))

        t.signals.ok.connect(on_ok)
        t.signals.err.connect(on_err)
        self._mgr_pool.start(t)

    def _handle_connection_lost(self, reason: str):
        if self._closed or self.fs is None:
            return
        self._health_timer.stop()
        self.transfers.cancel_all_active()
        sess = getattr(getattr(self.fs, "t", None), "session", None)
        if sess is not None:
            try:
                sess.close()
            except Exception:
                pass
        self.fs = None
        self.hdfs_tree.clear()
        self.hdfs_path_edit.setText("/")
        self.status.setText("● Connection lost")
        self.status.setStyleSheet("color:#ff6b6b;border:none;font-weight:bold")
        self.health_chip.setText("Cluster: Offline")
        self.health_chip.setStyleSheet("padding:2px 8px;border-radius:4px;background:#471d22;color:#ff8f99")
        self.banner.setText(f"Connection lost: {reason} — Start the cluster/container and click Connect.")
        self.banner.set_theme("error")
        if self._prefs.get("notif_down", True):
            self.banner.show()
        self._update_button_states()
        self._update_status_bar()
        p = self.current_profile()
        self.terminal.append_error(f"[connection lost] {p.name}: {reason}")
        self._record_feed(f"Connection lost: {p.name} ({reason})", "error")
        self._record_memo("connection", f"Connection lost: {p.name}", detail=reason, outcome="error", tool="HDFS", target=p.webhdfs_url)
        self.log(f"Connection lost: {reason}", "error")

    def connect_(self):
        p = self.current_profile()
        auto_disc = bool(self._auto_discover and self.fs_factory is make_fs)

        def work(_):
            disc_summary = []
            if auto_disc:
                disc = discover_docker_environment()
                disc_summary = apply_discovery_to_profile(p, disc)
            fs = self.fs_factory(p)
            fs.ls("/")
            return fs, disc_summary

        def ok(payload):
            fs, disc_summary = payload
            if disc_summary:
                if self._use_settings:
                    try:
                        save_profiles(self.profiles)
                    except OSError:
                        pass
                self.log("Auto-configured Docker: " + " · ".join(disc_summary), "ok")
                self.docker_tab.set_detected_map(detected_containers_map(p))
            self.banner.setText("NameNode is in safe mode: writes will fail until DataNodes register.")
            self.banner.set_theme("warn")
            self.banner.hide()
            self.fs = fs
            tname = getattr(fs.t, "transport_name", type(fs.t).__name__)
            self.status.setText(f"● Connected ({p.user} · {tname})")
            self.status.setStyleSheet("color:#4ec97b;border:none;font-weight:bold")
            self.terminal.append_output(f"[connected] {p.name} ({p.user} · {tname} · {p.webhdfs_url})")
            self._record_feed(f"Connected to {p.name} ({tname})", "ok")
            self._record_memo("connection", f"Connected to {p.name}", detail=f"user={p.user} · transport={tname} · {p.webhdfs_url}", outcome="ok", tool="HDFS", target=p.webhdfs_url)
            self._update_status_bar()
            self._update_button_states()
            self.refresh()
            sdir = "/" + (self._prefs.get("start_dir") or "/").strip().lstrip("/")
            if sdir != "/":
                self._open_start_dir(sdir)
            self._refresh_health()
            if self._heartbeat_ms > 0:
                self._health_timer.setInterval(self._heartbeat_ms)
                self._health_timer.start()

        self.run(work, ok, f"Connect to {p.name}",
                 err=lambda e: (self.terminal.append_error(f"[connect failed] {p.name}: {e}"),
                                self._record_feed(f"Connect failed: {p.name} ({e})", "error"),
                                self._record_memo("connection", f"Connect failed: {p.name}", detail=str(e), outcome="error", tool="HDFS", target=p.webhdfs_url)))

    def disconnect_(self):
        if self.fs is None:
            return
        self._health_timer.stop()
        self.transfers.cancel_all_active()
        sess = getattr(getattr(self.fs, "t", None), "session", None)
        if sess is not None:
            try:
                sess.close()
            except Exception:
                pass
        self.fs = None
        self.banner.hide()
        self.hdfs_tree.clear()
        self.hdfs_path_edit.setText("/")
        self.status.setText("● Disconnected")
        self.status.setStyleSheet("color:#ff6b6b;border:none;font-weight:bold")
        self.health_chip.setText("Cluster: --")
        self.health_chip.setStyleSheet("padding:2px 8px;border-radius:4px;background:#262930;color:#9ca3af")
        self._update_button_states()
        self._update_status_bar()
        self.terminal.append_output(f"[disconnected] {self.current_profile().name}")
        self._record_feed(f"Disconnected from {self.current_profile().name}", "ok")
        self._record_memo("connection", f"Disconnected from {self.current_profile().name}", outcome="info", tool="HDFS")
        self.log("Disconnected from HDFS", "info")

    def _open_start_dir(self, sdir: str):
        if not self.fs:
            return
        self.hdfs_path_edit.setText(sdir)
        fs = self.fs

        def work(_):
            return fs.ls(sdir)

        def ok(entries):
            if self._closed or self.fs is not fs:
                return
            self.hdfs_path_edit.setText(sdir)
            self.result_table.show_entries(entries)

        self.run(work, ok, err=lambda _: None)

    # -- tree & selection -----------------------------------------------------
    def refresh(self):
        if not self._need_fs():
            return
        self.hdfs_tree.clear()
        root = self._item("/", "/", True)
        self.hdfs_tree.addTopLevelItem(root)
        root.setExpanded(True)
        self._update_button_states()

    def _item(self, path, name, is_dir, st=None):
        perm_txt = octal_to_rwx(st.permission) if st else ""
        mtime_txt = datetime.datetime.fromtimestamp(st.mtime_ms / 1000).strftime("%Y-%m-%d %H:%M") if st else ""
        it = _HdfsTreeItem([name, "" if is_dir or not st else human(st.length), st.owner if st else "", perm_txt, mtime_txt])
        it.setIcon(0, self.style().standardIcon(QStyle.SP_DirIcon if is_dir else QStyle.SP_FileIcon))
        it.setData(0, Qt.UserRole, path)
        it.setData(0, Qt.UserRole + 1, is_dir)
        it.setData(0, Qt.UserRole + 3, st.permission if st else "")
        it.setData(0, Qt.UserRole + 4, -1 if is_dir or not st else st.length)
        it.setData(0, Qt.UserRole + 5, st.mtime_ms if st else 0)
        if is_dir:
            it.addChild(_HdfsTreeItem(["…"]))
            it.setData(0, Qt.UserRole + 2, False)
        else:
            it.setForeground(0, QColor("#dddddd"))
        return it

    def _expand(self, item):
        if item.data(0, Qt.UserRole + 1) and not item.data(0, Qt.UserRole + 2):
            self._load(item)

    def _load(self, item):
        fs = self.fs
        if fs is None:
            return
        path = item.data(0, Qt.UserRole)
        item.setData(0, Qt.UserRole + 2, True)

        def fill(entries):
            if self._closed or self.fs is not fs:
                return
            try:
                if item.treeWidget() is None:
                    return
                self.hdfs_tree.setSortingEnabled(False)
                item.takeChildren()
                for st in sorted(entries, key=lambda s: (not s.is_dir, s.name.lower())):
                    item.addChild(self._item(st.path, st.name, st.is_dir, st))
                self.hdfs_tree.setSortingEnabled(True)
            except RuntimeError:
                return
            self._apply_hdfs_filter()
            if path != "/" or self.hdfs_path_edit.text().strip() in ("", "/"):
                self.result_table.show_entries(entries)

        self.run(lambda _: fs.ls(path), fill, f"ls {path}")

    def _known_hdfs_paths(self) -> list[str]:
        out = []

        def walk(it):
            p = it.data(0, Qt.UserRole)
            if p:
                out.append(p)
            for i in range(it.childCount()):
                walk(it.child(i))

        for i in range(self.hdfs_tree.topLevelItemCount()):
            walk(self.hdfs_tree.topLevelItem(i))
        return sorted(set(out))

    def selected_hdfs(self):
        it = self.hdfs_tree.currentItem()
        return (it.data(0, Qt.UserRole), it.data(0, Qt.UserRole + 1), it) if it else (None, None, None)

    def _hdfs_dir(self):
        path, is_dir, _ = self.selected_hdfs()
        if path is None:
            return "/"
        return path if is_dir else posixpath.dirname(path)

    def _reload_dir(self, path):
        it = self.hdfs_tree.currentItem()
        target = it if it and it.data(0, Qt.UserRole) == path else None
        if target is None and it and it.parent() is not None and it.parent().data(0, Qt.UserRole) == path:
            target = it.parent()
        if target is None:
            self.refresh()
        else:
            self._load(target)

    def _selected_host_path(self):
        idx = self.host_tree.currentIndex()
        return self.host_model.filePath(idx) if idx.isValid() else ""

    def _on_selection_changed(self):
        path, _, _ = self.selected_hdfs()
        if path:
            self.hdfs_path_edit.setText(path)
        self.cmd_panel.sync_selection(path, self._selected_host_path())
        self._update_button_states()
        self._update_status_bar()

    def _update_button_states(self):
        connected = self.fs is not None
        self.disconnect_btn.setEnabled(connected)
        path, is_dir, _ = self.selected_hdfs()
        local = self._selected_host_path()
        self.host_preview_btn.setEnabled(bool(local) and os.path.exists(local))
        self.buttons["Preview"].setEnabled(connected and path is not None)
        self.buttons["New folder"].setEnabled(connected)
        self.buttons["Refresh"].setEnabled(connected)
        self.buttons["Upload →"].setEnabled(connected and bool(local) and os.path.isfile(local))
        self.buttons["← Download"].setEnabled(connected and path is not None and not is_dir)
        self.buttons["Rename"].setEnabled(connected and path is not None and path != "/")
        self.buttons["Delete"].setEnabled(connected and path is not None)

    def _update_status_bar(self):
        items = self.hdfs_tree.selectedItems()
        if items:
            total = sum(max(0, it.data(0, Qt.UserRole + 4) or 0) for it in items)
            self.sel_status.setText(f"Selected: {len(items)} item(s) ({human(total)})")
        else:
            self.sel_status.setText("No selection")
        p = self.current_profile()
        dname = (self._prefs.get("display_name") or "").strip()
        dtag = f" ({dname})" if dname and dname != "HDFS User" else ""
        if p.user == "root" and self._prefs.get("root_warn", True):
            self.user_status.setText(f"Warning: root user{dtag}")
            self.user_status.setStyleSheet("color:#ffd26a;padding:0 8px")
        else:
            self.user_status.setText(f"User: {p.user}{dtag}")
            self.user_status.setStyleSheet("color:#9ca3af;padding:0 8px")
        if self.fs:
            tname = getattr(self.fs.t, "transport_name", type(self.fs.t).__name__)
            self.conn_status.setText(f"{tname} · {p.webhdfs_url}")
            self.settings_tab.set_connection_status(True, p.user, tname)
            for dash in (self.dashboard_tab, self.full_dashboard_tab):
                dash.set_connection_info(p.name, p.user, tname, True)
        else:
            self.conn_status.setText(f"Disconnected · {p.webhdfs_url}")
            self.settings_tab.set_connection_status(False)
            for dash in (self.dashboard_tab, self.full_dashboard_tab):
                dash.set_connection_info(p.name, p.user, "Disconnected", False)

    # -- palette, terminal, guide, commands -----------------------------------
    def open_palette(self):
        dlg = CommandPalette(self)
        if dlg.exec() and dlg.selected_command():
            cid = dlg.selected_command().id
            self.cmd_panel.record_recent(cid)
            self.cmd_panel.select_command(cid)
            self.view_tabs.setCurrentWidget(self.vert_split)

    def focus_terminal(self):
        self.view_tabs.setCurrentWidget(self.vert_split)
        self.bottom_tabs.setCurrentWidget(self.terminal)
        self.terminal.focus_input()

    def _show_guide(self, text: str):
        self.output_view.setPlainText(text)
        self.bottom_tabs.setCurrentWidget(self.output_view)

    def _on_table_activated(self, path: str, is_dir: bool):
        if is_dir and self.fs:
            self.cmd_panel.select_command("ls", {"path": path})
            self.execute_command(ALL_BY_ID["ls"], self.cmd_panel.current_values())
        else:
            self.cmd_panel.select_command("head", {"path": path})
            self.execute_command(ALL_BY_ID["head"], self.cmd_panel.current_values())

    def _on_hdfs_double_click(self, item, col):
        if not self.fs:
            return
        if col != 3:
            if not item.data(0, Qt.UserRole + 1):
                self.preview_hdfs(item.data(0, Qt.UserRole))
            return
        path = item.data(0, Qt.UserRole)
        cur_perm = item.data(0, Qt.UserRole + 3) or "755"
        dlg = QDialog(self)
        dlg.setWindowTitle(f"Permissions — {path}")
        v = QVBoxLayout(dlg)
        pw = PermWidget(cur_perm)
        v.addWidget(pw)
        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(dlg.accept)
        btns.rejected.connect(dlg.reject)
        v.addWidget(btns)
        if dlg.exec() == QDialog.Accepted:
            perm = pw.value()
            self.run(lambda _: self.fs.chmod(path, perm), lambda _: self._reload_dir(posixpath.dirname(path) or "/"),
                     f"chmod {perm} {path}")

    def _run_manager_async(self, fn, ok, err=None):
        t = Task(lambda _: fn())
        self._mgr_tasks.add(t)

        def finish():
            self._mgr_tasks.discard(t)

        def on_ok(res):
            finish()
            if not self._closed:
                ok(res)

        def on_err(e):
            finish()
            if not self._closed:
                self.log(f"Manager error: {e}", "error")
                if err:
                    err(e)

        t.signals.ok.connect(on_ok)
        t.signals.err.connect(on_err)
        self._mgr_pool.start(t)

    def _on_tool_changed(self, tool: str):
        if tool == "HDFS":
            self.xfer_strip.show()
            self.workspace_stack.setCurrentWidget(self.hdfs_pane)
        else:
            self.xfer_strip.hide()
            self.workspace_stack.setCurrentWidget(self.tool_manager)
            self.tool_manager.set_tool(tool)
        p = self.current_profile()
        raw_c = tool_terminal_spec(tool).get("container") or p.namenode_container
        resolved_c = p.resolve_container(raw_c) if hasattr(p, "resolve_container") else raw_c
        self.terminal.set_tool(tool, container=resolved_c)

    def open_dashboard(self):
        if self.view_tabs.currentWidget() is self.dashboard_tab:
            self.view_tabs.setCurrentWidget(self.vert_split)
        else:
            self.view_tabs.setCurrentWidget(self.dashboard_tab)

    def open_docker(self):
        if self.view_tabs.currentWidget() is self.docker_tab:
            self.view_tabs.setCurrentWidget(self.vert_split)
        else:
            self.view_tabs.setCurrentWidget(self.docker_tab)

    def open_memo_directory(self):
        if self.view_tabs.currentWidget() is self.memo_tab:
            self.view_tabs.setCurrentWidget(self.vert_split)
        else:
            self.view_tabs.setCurrentWidget(self.memo_tab)

    def _on_view_tab_changed(self, _idx: int):
        cur = self.view_tabs.currentWidget()
        for dash in (self.dashboard_tab, self.full_dashboard_tab):
            is_dash = cur is dash
            if is_dash:
                self._update_status_bar()
                dash.set_recent_feed(self._activity_feed)
            dash.on_tab_visible(is_dash)
        if cur is self.docker_tab:
            self.docker_tab.refresh()
        if cur is self.memo_tab:
            self.memo_tab.refresh()
        if cur is self.settings_tab:
            self.settings_tab.sync_from_state(
                self.profile_box.currentIndex(),
                self._heartbeat_ms,
                self.dashboard_tab.auto_refresh_box.currentIndex(),
                self._startup_tab_name,
                self.docker_tab.compose_edit.text().strip(),
                self.show_hidden_cb.isChecked(),
                self._auto_discover,
                extra=self._prefs,
            )

    def auto_detect_docker(self, silent: bool = False):
        """Scan local Docker containers and auto-configure the active profile with zero manual edits."""
        p = self.current_profile()
        if not silent:
            self.docker_tab.show_output("Auto-Configure Docker", "Scanning local Docker containers…")
            self.settings_tab.status_lbl.setText("Scanning Docker containers…")

        def done(disc: dict):
            summary = apply_discovery_to_profile(p, disc)
            if summary:
                if self._use_settings:
                    try:
                        save_profiles(self.profiles)
                    except OSError as e:
                        self.log(f"Could not save profiles.json: {e}", "error")
                msg = " · ".join(summary)
                self.settings_tab.sync_from_state(
                    self.profile_box.currentIndex(),
                    self._heartbeat_ms,
                    self.dashboard_tab.auto_refresh_box.currentIndex(),
                    self._startup_tab_name,
                    self.docker_tab.compose_edit.text().strip(),
                    self.show_hidden_cb.isChecked(),
                    self._auto_discover,
                )
                self.settings_tab.status_lbl.setText(f"Auto-configured {len(summary)} item(s)")
                self.docker_tab.set_detected_map(detected_containers_map(p))
                self._update_status_bar()
                if not silent:
                    self.docker_tab.show_output("Auto-Configured Docker Profile", "\n".join(f"✓ {line}" for line in summary))
                    self.log(f"Auto-configured Docker profile '{p.name}': {msg}", "ok")
                    self._record_feed(f"Auto-configured Docker ({len(summary)} services)", "ok")
                    self._record_memo("decision", f"Auto-configured Docker: {p.name}", detail="\n".join(summary), outcome="ok", tool="Docker", target=p.webhdfs_url)
                    if self.view_tabs.currentWidget() is self.docker_tab:
                        self.docker_tab.refresh()
                    for dash in (self.dashboard_tab, self.full_dashboard_tab):
                        if self.view_tabs.currentWidget() is dash:
                            dash.refresh()
            elif not silent:
                hint = "No operable Hadoop/ecosystem Docker containers found. Start Docker Desktop or containers first."
                self.docker_tab.show_output("Auto-Configure Docker", hint)
                self.settings_tab.status_lbl.setText("No operable containers detected")
                self.log(hint, "info")

        def fail(e):
            if not silent:
                self.docker_tab.show_output("Auto-Configure Docker (failed)", str(e))
                self.settings_tab.status_lbl.setText(f"Auto-detect failed: {e}")

        self._run_manager_async(discover_docker_environment, done, fail)

    def _on_profile_saved(self, idx: int, fields: dict):
        if not (0 <= idx < len(self.profiles)):
            return
        p = self.profiles[idx]
        for k, v in fields.items():
            if hasattr(p, k):
                setattr(p, k, v)
        if idx == self.profile_box.currentIndex():
            self.user_edit.setText(p.user)
        if self._use_settings:
            try:
                save_profiles(self.profiles)
            except OSError as e:
                self.log(f"Could not save profiles.json: {e}", "error")
        self._update_status_bar()
        self.log(f"Saved profile {p.name} ({p.host}:{p.port}, transport={p.transport})", "ok")
        self._record_memo("decision", f"Updated profile: {p.name}", detail=f"{p.host}:{p.port} · httpfs:{p.httpfs_port} · user={p.user}", outcome="ok", tool="Settings")

    def _on_top_profile_changed(self, idx: int):
        if not (0 <= idx < len(self.profiles)):
            return
        p = self.profiles[idx]
        self.user_edit.setText(p.user)
        self.docker_tab.set_detected_map(detected_containers_map(p))
        self._update_status_bar()
        if self.view_tabs.currentWidget() is self.settings_tab:
            self.settings_tab.sync_from_state(
                idx, self._heartbeat_ms, self.dashboard_tab.auto_refresh_box.currentIndex(),
                self._startup_tab_name, self.docker_tab.compose_edit.text().strip(),
                self.show_hidden_cb.isChecked(), self._auto_discover, extra=self._prefs,
            )

    def _on_profiles_list_changed(self, active_idx: int):
        self.profile_box.blockSignals(True)
        self.profile_box.clear()
        for p in self.profiles:
            self.profile_box.addItem(p.name)
        idx = max(0, min(active_idx, len(self.profiles) - 1))
        self.profile_box.setCurrentIndex(idx)
        self.profile_box.blockSignals(False)
        self.user_edit.setText(self.profiles[idx].user)
        self.docker_tab.set_detected_map(detected_containers_map(self.profiles[idx]))
        if self._use_settings:
            try:
                save_profiles(self.profiles)
            except OSError as e:
                self.log(f"Could not save profiles.json: {e}", "error")
        self._save_settings()
        self._update_status_bar()

    def _apply_live_prefs(self):
        self.cmd_panel.set_preview_visible(bool(self._prefs.get("show_preview", True)))
        sz = {"Small": "12px", "Medium": "13px", "Large": "15px"}.get(str(self._prefs.get("text_size", "Medium")), "13px")
        compact = str(self._prefs.get("density", "Comfortable")) == "Compact"
        row_qss = "QTreeView::item,QTreeWidget::item,QTableWidget::item{padding:1px 4px;}" if compact else ""
        self.setStyleSheet(APP_QSS + f"\nQMainWindow,QDialog{{font-size:{sz};}}\n{row_qss}")

    def _on_settings_applied(self, payload: dict):
        self._heartbeat_ms = int(payload.get("heartbeat_ms", 5000))
        if self._heartbeat_ms > 0:
            self._health_timer.setInterval(self._heartbeat_ms)
            if self.fs is not None:
                self._health_timer.start()
        else:
            self._health_timer.stop()
        ar_idx = int(payload.get("auto_refresh_idx", 0))
        for dash in (self.dashboard_tab, self.full_dashboard_tab):
            if 0 <= ar_idx < dash.auto_refresh_box.count():
                dash.auto_refresh_box.setCurrentIndex(ar_idx)
        self._startup_tab_name = payload.get("startup_tab") or "Workspace"
        cpath = (payload.get("compose_file") or "").strip()
        if cpath:
            self.docker_tab.compose_edit.setText(cpath)
        self.show_hidden_cb.setChecked(bool(payload.get("show_hidden", False)))
        if "auto_discover" in payload:
            self._auto_discover = bool(payload["auto_discover"])
        for k in list(self._prefs):
            if k in payload:
                self._prefs[k] = payload[k]
        self._apply_live_prefs()
        self._update_status_bar()
        self._save_settings()
        self.log("Applied and saved application settings", "ok")

    def _on_settings_reset(self):
        PROTECTED.clear()
        PROTECTED.update({"/", "/user", "/tmp"})
        self.settings_tab.set_protected_paths(sorted(PROTECTED))
        self._on_settings_applied({
            "heartbeat_ms": 5000,
            "auto_refresh_idx": 0,
            "startup_tab": "Workspace",
            "compose_file": self.docker_tab.compose_edit.text().strip(),
            "show_hidden": False,
            "auto_discover": True,
            "display_name": "HDFS User",
            "start_dir": "/",
            "density": "Comfortable",
            "text_size": "Medium",
            "root_warn": True,
            "confirm_destructive": True,
            "show_preview": True,
            "notif_cmd": True,
            "notif_xfer": True,
            "notif_down": True,
        })

    def _clear_command_history(self):
        self.cmd_panel.set_recent_commands([])
        self._save_settings()
        self.log("Cleared command history", "info")

    def _on_protected_paths_changed(self, paths: list[str]):
        PROTECTED.clear()
        PROTECTED.update({"/" } | set(paths))
        self._save_settings()
        self.log(f"Protected paths updated: {', '.join(sorted(PROTECTED))}", "info")

    def _record_memo(self, entry_type: str, title: str, detail: str = "", outcome: str = "ok", tool: str = "", target: str = ""):
        if self._closed:
            return
        self.memo.record(entry_type, title, detail=detail, outcome=outcome, tool=tool, target=target)
        if self.view_tabs.currentWidget() is self.memo_tab:
            self.memo_tab.refresh()

    def _switch_from_dashboard(self, tool: str):
        self.view_tabs.setCurrentWidget(self.vert_split)
        self._switch_from_manager(tool)

    def _test_connection_from_dashboard(self):
        self.view_tabs.setCurrentWidget(self.vert_split)
        self.test_connection()

    def _rerun_from_dashboard(self, cid: str, params: dict, _cli: str):
        self.view_tabs.setCurrentWidget(self.vert_split)
        self._run_from_manager(cid, params)

    def _record_feed(self, text: str, status: str = "ok", cmd_id: str = "", params: dict | None = None, cli: str = ""):
        entry = {
            "text": text,
            "status": status,
            "time": datetime.datetime.now().strftime("%H:%M"),
            "cmd_id": cmd_id,
            "params": dict(params or {}),
            "cli": cli or text,
        }
        self._activity_feed.insert(0, entry)
        del self._activity_feed[30:]
        self.dashboard_tab.set_recent_feed(self._activity_feed)
        self.full_dashboard_tab.set_recent_feed(self._activity_feed)

    def _switch_from_manager(self, tool: str):
        if tool == "HDFS" and self.cmd_panel.current_tool() == "HDFS":
            self._on_tool_changed("HDFS")
        else:
            self.cmd_panel.select_tool(tool)

    def _run_from_manager(self, cid: str, overrides: dict):
        self.cmd_panel.select_command(cid, overrides)
        if cid in ALL_BY_ID:
            self.execute_command(ALL_BY_ID[cid], self.cmd_panel.current_values())

    def _container_action(self, container: str, action: str):
        p = self.current_profile()
        if not getattr(p, "docker", False):
            return self.log("Docker container controls require a Docker profile.", "error")
        self._containers_action([container], action, inline_logs=False)

    def _containers_action(self, containers: list[str], action: str, inline_logs: bool = True):
        targets = [c.strip() for c in containers if c and c.strip()]
        if not targets:
            return
        names_txt = ", ".join(targets)
        if action in ("stop", "restart") and self._prefs.get("confirm_destructive", True):
            r = QMessageBox.warning(
                self, f"Container {action}",
                f"{action.title()} Docker container(s):\n{names_txt}?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if r != QMessageBox.Yes:
                return
        def work(_):
            if action == "logs" and len(targets) > 1:
                def _fetch_one(name: str) -> str:
                    res = subprocess.run(
                        ["docker", "logs", "--tail", "40", name],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20,
                    )
                    out = "\n".join(part for part in (res.stdout.strip(), res.stderr.strip()) if part)
                    body = out if res.returncode == 0 else f"(error: {out or res.returncode})"
                    return f"===== {name} =====\n{body or '(no output)'}"

                with concurrent.futures.ThreadPoolExecutor(max_workers=min(6, len(targets))) as ex:
                    chunks = list(ex.map(_fetch_one, targets))
                return "\n\n".join(chunks)
            args = ["docker", "logs", "--tail", "200", targets[0]] if action == "logs" else ["docker", action, *targets]
            res = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60)
            out = "\n".join(part for part in (res.stdout.strip(), res.stderr.strip()) if part)
            if res.returncode != 0:
                raise HdfsError(f"docker {action} {names_txt} failed: {out}", "Make sure Docker Desktop is running.")
            return out or f"Container(s) {names_txt}: {action} completed."

        def ok(out):
            if action == "logs":
                title_target = targets[0] if len(targets) == 1 else f"{len(targets)} containers ({', '.join(targets[:3])}{'…' if len(targets) > 3 else ''})"
                if inline_logs and self.view_tabs.currentWidget() is self.docker_tab:
                    self.docker_tab.show_output(f"Logs · {title_target}", out)
                else:
                    self.output_view.setPlainText(out)
                    self.bottom_tabs.setCurrentWidget(self.output_view)
                    self.view_tabs.setCurrentWidget(self.vert_split)
                self._record_memo("task", f"Viewed logs: {title_target}", outcome="ok", tool="Docker", target=names_txt)
            else:
                self.log(out, "ok")
                self.docker_tab.show_output(f"docker {action} {names_txt}", out)
                self._record_feed(f"docker {action} {names_txt}", "ok")
                self._record_memo("task", f"Container {action}: {names_txt}", detail=out, outcome="ok", tool="Docker", target=names_txt)
                if self.view_tabs.currentWidget() is self.docker_tab:
                    self.docker_tab.refresh()
                self.tool_manager.refresh()
                for dash in (self.dashboard_tab, self.full_dashboard_tab):
                    if self.view_tabs.currentWidget() is dash:
                        dash.refresh()

        def on_err(e):
            self.docker_tab.show_output(f"docker {action} {names_txt} (failed)", str(e))
            self._record_memo("task", f"Container {action} failed: {names_txt}", detail=str(e), outcome="error", tool="Docker", target=names_txt)

        self.run(work, ok, f"docker {action} {names_txt}", err=on_err)

    def _compose_action(self, compose_file: str, action: str):
        if action == "down" and self._prefs.get("confirm_destructive", True):
            r = QMessageBox.warning(
                self, "Docker Compose Down",
                f"Stop and remove containers defined in:\n{compose_file}?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if r != QMessageBox.Yes:
                return
        args = ["docker", "compose", "-f", compose_file, "up", "-d"] if action == "up" else ["docker", "compose", "-f", compose_file, "down"]
        self.docker_tab.show_output(f"docker compose {action}", f"Running {' '.join(args)}…")

        def work(_):
            res = subprocess.run(args, capture_output=True, text=True, timeout=180)
            out = "\n".join(part for part in (res.stdout.strip(), res.stderr.strip()) if part)
            if res.returncode != 0:
                raise HdfsError(f"docker compose {action} failed: {out}", "Make sure Docker Desktop is running.")
            return out or f"docker compose {action} completed."

        def ok(out):
            self.log(f"docker compose {action}: done", "ok")
            self.docker_tab.show_output(f"docker compose {action}", out)
            self._record_feed(f"docker compose {action} ({os.path.basename(compose_file)})", "ok")
            self._record_memo("task", f"Docker Compose {action}", detail=f"{compose_file}\n{out[:300]}", outcome="ok", tool="Docker", target=compose_file)
            if self.view_tabs.currentWidget() is self.docker_tab:
                self.docker_tab.refresh()
            self.tool_manager.refresh()
            for dash in (self.dashboard_tab, self.full_dashboard_tab):
                if self.view_tabs.currentWidget() is dash:
                    dash.refresh()

        def on_err(e):
            self.docker_tab.show_output(f"docker compose {action} (failed)", str(e))
            self._record_memo("task", f"Docker Compose {action} failed", detail=f"{compose_file} · {e}", outcome="error", tool="Docker", target=compose_file)

        self.run(work, ok, f"docker compose {action}", err=on_err)

    def _use_container_from_docker(self, container: str):
        self.view_tabs.setCurrentWidget(self.vert_split)
        self.cmd_panel.select_command("custom_docker_cmd", {"container": container})

    def _ensure_preview_dialog(self) -> FilePreviewDialog:
        if self.preview_dialog is None:
            self.preview_dialog = FilePreviewDialog(self)
            self.preview_dialog.open_external_requested.connect(self._open_preview_external)
            self.preview_dialog.load_more_requested.connect(self._on_preview_load_more)
            self.preview_dialog.open_child_requested.connect(self._on_preview_child)
        if self.preview_dialog.isMinimized():
            self.preview_dialog.showNormal()
        self.preview_dialog.show()
        self.preview_dialog.raise_()
        self.preview_dialog.activateWindow()
        return self.preview_dialog

    def _on_preview_load_more(self, source: str, path: str, next_limit: int):
        if source == "HDFS":
            self.preview_hdfs(path, max_bytes=next_limit)
        elif source == "Host":
            self.preview_host(path, max_bytes=next_limit)

    def _on_preview_child(self, source: str, path: str):
        if source == "HDFS":
            self.preview_hdfs(path)
        elif source == "Host":
            self.preview_host(path)

    def _open_preview_external(self, source: str, path: str):
        if source == "Host" and path and os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
            return
        if source == "HDFS" and self._need_fs():
            self._preview_tmp = self._preview_tmp or tempfile.mkdtemp(prefix="hdfs_preview_")
            name = os.path.basename(path) or "preview.bin"
            dest = os.path.join(self._preview_tmp, f"{self._preview_seq}_{name}")

            def work(_):
                self.fs.get(path, dest)
                return dest

            self.run(work, lambda local: QDesktopServices.openUrl(QUrl.fromLocalFile(local)), f"open {path}")

    def preview_hdfs(self, path: str | None = None, max_bytes: int | None = None):
        if not self._need_fs():
            return
        if path is None:
            path, _, _ = self.selected_hdfs()
            if path is None:
                return self.log("Select an HDFS file or folder to preview", "error")
        self._preview_seq += 1
        seq = self._preview_seq
        dlg = self._ensure_preview_dialog()
        dlg.set_loading("HDFS", path)

        def work(_):
            st = self.fs.stat(path)
            if st.is_dir:
                entries = sorted(self.fs.ls(path), key=lambda e: (not e.is_dir, e.name.lower()))
                items = [
                    (
                        e.name,
                        "Folder" if e.is_dir else "File",
                        "-" if e.is_dir else human(e.length),
                        datetime.datetime.fromtimestamp(e.mtime_ms / 1000).strftime("%Y-%m-%d %H:%M") if e.mtime_ms else "",
                        e.path,
                    )
                    for e in entries
                ]
                total_bytes = sum(0 if e.is_dir else e.length for e in entries)
                return "dir", items, total_bytes
            ext = os.path.splitext(path)[1].lower()
            if max_bytes is None and ext in DOC_EXTS:
                if st.length > PREVIEW_DOC_LIMIT:
                    return "too_large", b"", st.length
                if st.length == 0:
                    return "ok", b"", 0
                return "ok", self.fs.head(path, st.length), st.length
            if st.length == 0:
                return "ok", b"", 0
            limit = max_bytes or PREVIEW_TEXT_LIMIT
            return "ok", self.fs.head(path, min(limit, st.length)), st.length

        def ok(res):
            if seq == self._preview_seq and self.preview_dialog is not None:
                kind, payload, total = res
                if kind == "dir":
                    self.preview_dialog.set_folder_content("HDFS", path, payload, total)
                elif kind == "too_large":
                    self.preview_dialog.set_too_large("HDFS", path, total)
                else:
                    self.preview_dialog.set_content("HDFS", path, payload, total_size=total)
                self._record_memo("file", f"Previewed HDFS {os.path.basename(path) or path}", detail=f"{path} ({human(total)})", outcome="info", tool="HDFS", target=path)

        def err(e):
            if seq == self._preview_seq and self.preview_dialog is not None:
                self.preview_dialog.set_error("HDFS", path, str(e))
                self._record_memo("file", f"Preview HDFS failed: {path}", detail=str(e), outcome="error", tool="HDFS", target=path)

        self.run(work, ok, f"preview {path}", err=err)

    def preview_host(self, path: str | None = None, max_bytes: int | None = None):
        target = path or self._selected_host_path()
        if not target or not os.path.exists(target):
            return self.log("Select a Host file or folder to preview", "error")
        self._preview_seq += 1
        seq = self._preview_seq
        dlg = self._ensure_preview_dialog()
        dlg.set_loading("Host", target)

        def work(_):
            if os.path.isdir(target):
                items = []
                total_bytes = 0
                with os.scandir(target) as it:
                    raw = sorted(it, key=lambda e: (not e.is_dir(), e.name.lower()))
                for entry in raw:
                    try:
                        st = entry.stat()
                        is_d = entry.is_dir()
                        sz = 0 if is_d else st.st_size
                        total_bytes += sz
                        mod = datetime.datetime.fromtimestamp(st.st_mtime).strftime("%Y-%m-%d %H:%M")
                        items.append((entry.name, "Folder" if is_d else "File", "-" if is_d else human(sz), mod, entry.path))
                    except OSError:
                        pass
                return "dir", items, total_bytes
            total = os.path.getsize(target)
            ext = os.path.splitext(target)[1].lower()
            if max_bytes is not None:
                limit = max_bytes
            elif ext in DOC_EXTS:
                if total > PREVIEW_DOC_LIMIT:
                    return "too_large", b"", total
                limit = PREVIEW_DOC_LIMIT
            else:
                limit = PREVIEW_TEXT_LIMIT
            with open(target, "rb") as f:
                data = f.read(limit)
            return "ok", data, total

        def ok(res):
            if seq == self._preview_seq and self.preview_dialog is not None:
                kind, payload, total = res
                if kind == "dir":
                    self.preview_dialog.set_folder_content("Host", target, payload, total, local_path=target)
                elif kind == "too_large":
                    self.preview_dialog.set_too_large("Host", target, total)
                else:
                    self.preview_dialog.set_content("Host", target, payload, total_size=total, local_path=target)
                self._record_memo("file", f"Previewed Host {os.path.basename(target) or target}", detail=f"{target} ({human(total)})", outcome="info", tool="Host", target=target)

        def err(e):
            if seq == self._preview_seq and self.preview_dialog is not None:
                self.preview_dialog.set_error("Host", target, str(e))
                self._record_memo("file", f"Preview Host failed: {target}", detail=str(e), outcome="error", tool="Host", target=target)

        self.run(work, ok, f"preview {os.path.basename(target) or target}", err=err)

    def _persist_saved_commands(self, items: list[dict]):
        if not self._use_settings:
            return
        s = QSettings("hdfs_client", "desktop")
        s.setValue("saved_commands_json", json.dumps(items))

    def _send_cli_to_terminal(self, cli: str):
        cmd = (cli or "").strip()
        if not cmd:
            return
        self.focus_terminal()
        self.run_terminal(cmd)

    def run_terminal(self, line: str):
        self.terminal.append_command(line)
        self.log(f"[terminal] > {line}", "info")
        p = self.current_profile()

        def on_ok(res):
            out, refresh = res
            if out:
                self.terminal.append_output(out)
            if out.startswith("Switched tool to: "):
                tool = out.split(": ", 1)[1].strip()
                self.cmd_panel.select_tool(tool)
            if refresh and self.fs:
                self.refresh()
            self._record_feed(line, "ok", cli=line)
            kind = "conversation" if (line.startswith("/tool") or line.strip().lower() in ("help", "?")) else "command"
            self._record_memo(kind, f"Terminal: {line}", detail=(out or "")[:400], outcome="ok", tool="Terminal")

        def on_err(e):
            hint = getattr(e, "hint", "")
            self.terminal.append_error(f"{e}" + (f" — {hint}" if hint else ""))
            self._record_feed(f"{line} · {e}", "error", cli=line)
            self._record_memo("command", f"Terminal error: {line}", detail=f"{e}" + (f" — {hint}" if hint else ""), outcome="error", tool="Terminal")

        active_tool = self.cmd_panel.current_tool()
        self.run(lambda cb: run_terminal_line(line, self.fs, p, cb, tool=active_tool), on_ok, f"terminal: {line}", err=on_err)

    def _run_transfer(self, direction: str, src: str, dst: str, fn, on_ok=None, label="", on_done_any=None):
        row_id, cancel_ev = self.transfers.start_transfer(direction, src, dst)
        self.dashboard_tab.refresh_transfers_only()
        self.full_dashboard_tab.refresh_transfers_only()

        def work(cb):
            def wrapped_cb(done, total):
                if cancel_ev.is_set():
                    raise TransferCancelled("Cancelled by user")
                cb(done, total)
            return fn(wrapped_cb)

        def ok_cb(res):
            self.transfers.finish_transfer(row_id, "Done")
            self.dashboard_tab.refresh_transfers_only()
            self.full_dashboard_tab.refresh_transfers_only()
            if self._prefs.get("notif_xfer", True):
                self.statusBar().showMessage(f"Transfer finished: {os.path.basename(src) or src} → {dst}", 4000)
            self._record_memo("transfer", f"{direction}: {os.path.basename(src) or src} → {dst}", detail=f"{src} → {dst}", outcome="ok", tool="HDFS", target=dst)
            if on_done_any:
                on_done_any()
            if on_ok:
                on_ok(res)

        def err_cb(e):
            cancelled = isinstance(e, TransferCancelled)
            self.transfers.finish_transfer(
                row_id, "Cancelled" if cancelled else "Failed",
                "" if cancelled else str(e),
            )
            self.dashboard_tab.refresh_transfers_only()
            self.full_dashboard_tab.refresh_transfers_only()
            self._record_memo(
                "transfer",
                f"{direction} {'cancelled' if cancelled else 'failed'}: {os.path.basename(src) or src}",
                detail=f"{src} → {dst}" + ("" if cancelled else f" · {e}"),
                outcome="warn" if cancelled else "error",
                tool="HDFS",
                target=dst,
            )
            if on_done_any:
                on_done_any()

        t = self.run(work, ok=ok_cb, label=label or f"{direction} {src}", progress=True, err=err_cb)
        t.signals.progress.connect(lambda d, n, r=row_id: self.transfers.update_progress(r, d, n))

    def execute_command(self, cmd, params):
        if cmd.tool == "HDFS" and cmd.id not in ("cluster_report", "fsck", "safemode") and not self._need_fs():
            return
        self.cmd_panel.record_recent(cmd.id)
        target = str(params.get("path") or params.get("src") or "").strip()
        if cmd.id == "rm" and target == "/":
            return self.log("Refusing to delete /", "error")
        is_protected_mut = cmd.id in ("rm", "mv", "truncate", "concat") and target in PROTECTED
        if is_protected_mut or (cmd.risk == "destructive" and self._prefs.get("confirm_destructive", True)):
            warn = "\n\nThis is a PROTECTED path." if target in PROTECTED else ""
            r = QMessageBox.warning(
                self, cmd.label,
                f"Run {cmd.label} ({cmd.id}) on:\n{target or '(target)'}{warn}\n\nThis action cannot be undone.",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if r != QMessageBox.Yes:
                return
        p = self.current_profile()
        self.cmd_panel.set_busy(True)

        if cmd.id in ("put", "get", "cp", "getmerge", "merge", "move_from_local", "move_to_local"):
            src = str(params.get("local") if cmd.id in ("put", "move_from_local") else (params.get("remote") if cmd.id in ("get", "move_to_local") else params.get("src")))
            dst = str(params.get("remote") if cmd.id in ("put", "move_from_local") else (params.get("local") if cmd.id in ("get", "getmerge", "move_to_local") else (params.get("target") if cmd.id == "merge" else params.get("dst"))))

            def after_xfer(res):
                if res:
                    self.output_view.setPlainText(str(res))
                if cmd.mutates_parent and self.fs:
                    self.refresh()
                self._record_feed(cmd.to_cli(params), "ok", cmd.id, params, cmd.to_cli(params))

            self._run_transfer(cmd.id.upper(), src, dst, lambda cb: cmd.execute(self.fs, p, params, cb),
                               on_ok=after_xfer, label=cmd.to_cli(params),
                               on_done_any=lambda: self.cmd_panel.set_busy(False))
            return

        def work(cb):
            entries = None
            if cmd.id == "ls":
                entries = self.fs.ls(params["path"], recursive=bool(params.get("recursive")))
            elif cmd.id == "find":
                entries = self.fs.find(params["path"], params.get("pattern") or "*")
            return cmd.execute(self.fs, p, params, cb), entries

        def on_done(res):
            self.cmd_panel.set_busy(False)
            cli = cmd.to_cli(params)
            self._record_feed(cli, "ok", cmd.id, params, cli)
            text, entries = res
            detail = f"{cli}\n{str(text)[:300]}" if text else cli
            self._record_memo("command", f"{cmd.label} ({cmd.id})", detail=detail, outcome="ok", tool=cmd.tool, target=target)
            if self._prefs.get("notif_cmd", True):
                self.statusBar().showMessage(f"Completed: {cli}", 4000)
            if text:
                self.output_view.setPlainText(str(text))
                self.bottom_tabs.setCurrentWidget(self.output_view)
            if entries is not None:
                self.result_table.show_entries(entries)
                self.bottom_tabs.setCurrentWidget(self.result_table)
            if cmd.mutates_parent and self.fs:
                self.refresh()

        def on_cmd_err(e):
            self.cmd_panel.set_busy(False)
            cli = cmd.to_cli(params)
            self._record_feed(f"{cli} · {e}", "error", cmd.id, params, cli)
            self._record_memo("command", f"{cmd.label} failed ({cmd.id})", detail=f"{cli} · {e}", outcome="error", tool=cmd.tool, target=target)

        self.run(work, on_done, cmd.to_cli(params), progress=(cmd.id in TRANSFER_IDS), err=on_cmd_err)

    def build_hdfs_menu(self, path: str, is_dir: bool) -> QMenu:
        menu = QMenu(self)
        quick = ("stat", "du", "count", "head", "tail", "checksum", "blocks")
        if is_dir:
            host_dir = self._selected_host_path()
            host_dir = host_dir if os.path.isdir(host_dir) else (os.path.dirname(host_dir) or QDir.homePath())
            specs = [
                ("Preview folder", "_preview_dir", {"path": path}),
                ("Details (stat)", "stat", {"path": path}),
                ("Disk usage (du)", "du", {"path": path}),
                ("Count / quotas (count)", "count", {"path": path}),
                ("Find files…", "find", {"path": path}),
                ("New folder…", "mkdir", {"path": posixpath.join(path, "new_folder")}),
                ("Upload here…", "put", {"remote": posixpath.join(path, os.path.basename(self._selected_host_path()) or "file")}),
                ("Merge folder to Host (-getmerge)…", "getmerge", {"src": path, "local": os.path.join(host_dir, (posixpath.basename(path) or "merged") + ".txt")}),
                ("Merge folder into HDFS file…", "merge", {"src": path, "target": posixpath.join(path, "merged.txt")}),
                ("Permissions (chmod)…", "chmod", {"path": path}),
                ("Owner (chown)…", "chown", {"path": path}),
                ("Rename / move…", "mv", {"src": path, "dst": path}),
                ("Remove empty folder (rmdir)…", "rmdir", {"path": path}),
                ("Delete…", "rm", {"path": path, "recursive": True}),
            ]
        else:
            host_dir = self._selected_host_path()
            host_dir = host_dir if os.path.isdir(host_dir) else (os.path.dirname(host_dir) or QDir.homePath())
            specs = [
                ("Preview (head)", "head", {"path": path}),
                ("Tail", "tail", {"path": path}),
                ("Details (stat)", "stat", {"path": path}),
                ("Checksum", "checksum", {"path": path}),
                ("Block locations", "blocks", {"path": path}),
                ("Download…", "get", {"remote": path, "local": os.path.join(host_dir, posixpath.basename(path))}),
                ("Copy…", "cp", {"src": path, "dst": path + "_copy"}),
                ("Rename / move…", "mv", {"src": path, "dst": path}),
                ("Permissions (chmod)…", "chmod", {"path": path}),
                ("Owner (chown)…", "chown", {"path": path}),
                ("Replication (setrep)…", "setrep", {"path": path}),
                ("Delete…", "rm", {"path": path, "recursive": False}),
            ]
        for label, cid, overrides in specs:
            act = menu.addAction(label)
            if cid == "_preview_dir" or (not is_dir and cid == "head"):
                act.triggered.connect(lambda _=False, p=path: self.preview_hdfs(p))
            elif cid in quick:
                act.triggered.connect(lambda _=False, c=cid, o=overrides: (
                    self.cmd_panel.select_command(c, o),
                    self.execute_command(ALL_BY_ID[c], self.cmd_panel.current_values()),
                ))
            else:
                act.triggered.connect(lambda _=False, c=cid, o=overrides: self.cmd_panel.select_command(c, o))
        menu.addSeparator()
        copy_act = menu.addAction("Copy path")
        copy_act.triggered.connect(lambda: QApplication.clipboard().setText(path))
        return menu

    def _open_hdfs_menu(self, pos):
        item = self.hdfs_tree.itemAt(pos)
        if not item:
            return
        path = item.data(0, Qt.UserRole)
        is_dir = bool(item.data(0, Qt.UserRole + 1))
        self.build_hdfs_menu(path, is_dir).exec(self.hdfs_tree.viewport().mapToGlobal(pos))

    # -- drag & drop handlers -------------------------------------------------
    def _on_local_dropped(self, files: list, dest_dir: str):
        if not self._need_fs():
            return
        for local in files:
            remote = posixpath.join(dest_dir, os.path.basename(local))
            self._run_transfer("PUT", local, remote,
                               lambda cb, lc=local, rm=remote: self.fs.put(lc, rm, overwrite=False, progress=cb),
                               on_ok=lambda _, d=dest_dir: self._reload_dir(d),
                               label=f"Upload {os.path.basename(local)} → {remote}")

    def _on_hdfs_dropped(self, paths: list, dest_dir: str):
        if not self._need_fs():
            return
        for remote in paths:
            local = os.path.join(dest_dir, posixpath.basename(remote))
            self._run_transfer("GET", remote, local,
                               lambda cb, rm=remote, lc=local: self.fs.get(rm, lc, progress=cb),
                               label=f"Download {remote} → {local}")

    # -- actions --------------------------------------------------------------
    def upload(self):
        if not self._need_fs():
            return
        local = self._selected_host_path()
        if not local or not os.path.isfile(local):
            return self.log("Select a file in the Host pane to upload (folders not supported yet)", "error")
        self.cmd_panel.record_recent("put")
        dest_dir = self._hdfs_dir()
        remote = posixpath.join(dest_dir, os.path.basename(local))
        self._run_transfer("PUT", local, remote,
                           lambda cb: self.fs.put(local, remote, overwrite=False, progress=cb),
                           on_ok=lambda _: self._reload_dir(dest_dir),
                           label=f"Upload {os.path.basename(local)} → {remote}")

    def download(self):
        if not self._need_fs():
            return
        path, is_dir, _ = self.selected_hdfs()
        if path is None or is_dir:
            return self.log("Select a file in the HDFS pane to download", "error")
        self.cmd_panel.record_recent("get")
        base = self._selected_host_path() or QDir.homePath()
        folder = base if os.path.isdir(base) else os.path.dirname(base)
        local = os.path.join(folder, posixpath.basename(path))
        self._run_transfer("GET", path, local,
                           lambda cb: self.fs.get(path, local, progress=cb),
                           label=f"Download {path} → {local}")

    def mkdir(self):
        if not self._need_fs():
            return
        parent = self._hdfs_dir()
        name, ok = QInputDialog.getText(self, "New folder", f"Folder name in {parent}:")
        if ok and name.strip():
            self.cmd_panel.record_recent("mkdir")
            path = posixpath.join(parent, name.strip())
            self.run(
                lambda _: self.fs.mkdir(path),
                lambda _: (self._reload_dir(parent), self._record_memo("file", f"Created folder {path}", outcome="ok", tool="HDFS", target=path)),
                f"mkdir {path}",
            )

    def rename(self):
        path, _, _ = self.selected_hdfs()
        if not self._need_fs() or path is None or path == "/":
            return
        name, ok = QInputDialog.getText(self, "Rename", "New name:", text=posixpath.basename(path))
        if ok and name.strip() and name != posixpath.basename(path):
            self.cmd_panel.record_recent("mv")
            parent = posixpath.dirname(path)
            dst = posixpath.join(parent, name.strip())
            self.run(
                lambda _: self.fs.mv(path, dst),
                lambda _: (self._reload_dir(parent), self._record_memo("file", f"Renamed {path} → {dst}", outcome="ok", tool="HDFS", target=dst)),
                f"mv {path} {dst}",
            )

    def delete(self):
        path, is_dir, _ = self.selected_hdfs()
        if not self._need_fs() or path is None:
            return
        if path == "/":
            return self.log("Refusing to delete /", "error")
        if path in PROTECTED or self._prefs.get("confirm_destructive", True):
            warn = "\n\nThis is a PROTECTED path." if path in PROTECTED else ""
            what = "folder and everything in it" if is_dir else "file"
            r = QMessageBox.warning(self, "Delete", f"Permanently delete {what}?\n{path}{warn}\n\nHDFS trash is not used.",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if r != QMessageBox.Yes:
                return
        self.cmd_panel.record_recent("rm")
        parent = posixpath.dirname(path)
        self.run(
            lambda _: self.fs.rm(path, recursive=bool(is_dir)),
            lambda _: (self._reload_dir(parent), self._record_memo("file", f"Deleted {path}", detail="recursive" if is_dir else "file", outcome="warn", tool="HDFS", target=path)),
            f"rm {path}",
        )


def main():
    set_windows_app_id()
    app = QApplication(sys.argv)
    app.setWindowIcon(logo_icon())
    w = MainWindow()
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
