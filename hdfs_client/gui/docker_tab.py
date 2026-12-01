"""Dedicated Docker Container & Compose Manager tab."""
import os
import subprocess
import sys

from PySide6.QtCore import QItemSelectionModel, Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QSplitter,
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from .branding import logo_label
from .tool_workspace import fetch_docker_containers
from .widgets import set_role

_CARD_QSS = "QFrame#dockerPanel{background:#1d2026;border:1px solid #2c313a;border-radius:10px;}"
_TABLE_QSS = (
    "QTableWidget{background:#1d2026;border:1px solid #2c313a;border-radius:8px;gridline-color:#262a33;"
    "selection-background-color:#263248;}"
    "QHeaderView::section{background:#181b20;color:#9aa3af;border:none;border-bottom:1px solid #2c313a;"
    "padding:6px 8px;font-size:11px;font-weight:bold;}"
    "QTableWidget::item{padding:5px 8px;border-bottom:1px solid #262a33;}"
)

_STATE_COLOR = {
    "running": "#34d399",
    "restarting": "#fbbf24",
    "paused": "#fbbf24",
    "exited": "#9aa3af",
    "created": "#9aa3af",
    "dead": "#f87171",
}


class DockerTab(QWidget):
    """Top-level Docker manager for starting, stopping, inspecting, and launching containers."""

    containers_action_requested = Signal(list, str)  # (container_names, "start"|"stop"|"restart"|"logs")
    compose_action_requested = Signal(str, str)      # (compose_file, "up"|"down")
    use_container_requested = Signal(str)            # container_name

    def __init__(self, run_async, is_live_provider=None, parent=None):
        super().__init__(parent)
        self._run_async = run_async
        self._is_live = is_live_provider or (lambda: True)
        self._in_flight = False
        self._seq = 0
        self._containers: dict[str, dict] = {}

        self.setObjectName("dockerTab")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setStyleSheet("QWidget#dockerTab{background:#14161a;}")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # -- Header -----------------------------------------------------------
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        hdr.addWidget(logo_label(28, badge=True))

        titles = QVBoxLayout()
        titles.setSpacing(1)
        t_lbl = QLabel("<b>Docker Containers</b>")
        t_lbl.setStyleSheet("color:#e8eaed;background:transparent;font-size:17px;border:none;")
        self.subtitle_lbl = QLabel("Click Refresh to list Docker containers")
        self.subtitle_lbl.setStyleSheet("color:#9aa3af;background:transparent;font-size:12px;border:none;")
        titles.addWidget(t_lbl)
        titles.addWidget(self.subtitle_lbl)
        hdr.addLayout(titles, 1)

        self.start_btn = QPushButton("Start selected")
        set_role(self.start_btn, "primary")
        self.start_btn.setToolTip("Select stopped container(s) in the table below to start")
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(lambda: self._emit_selected("start"))

        self.stop_btn = QPushButton("Stop selected")
        set_role(self.stop_btn, "danger")
        self.stop_btn.setToolTip("Select running container(s) in the table below to stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(lambda: self._emit_selected("stop"))

        self.restart_btn = QPushButton("Restart")
        self.restart_btn.setToolTip("Select container(s) in the table below to restart")
        self.restart_btn.setEnabled(False)
        self.restart_btn.clicked.connect(lambda: self._emit_selected("restart"))

        self.logs_btn = QPushButton("Logs")
        self.logs_btn.setToolTip("Select one container in the table below to view logs")
        self.logs_btn.setEnabled(False)
        self.logs_btn.clicked.connect(lambda: self._emit_selected("logs"))

        self.start_all_btn = QPushButton("Start all stopped")
        self.start_all_btn.setEnabled(False)
        self.start_all_btn.clicked.connect(self._start_all_stopped)

        self.stop_all_btn = QPushButton("Stop all running")
        set_role(self.stop_all_btn, "danger")
        self.stop_all_btn.setEnabled(False)
        self.stop_all_btn.clicked.connect(self._stop_all_running)

        self.launch_desktop_btn = QPushButton("Launch Docker Desktop")
        self.launch_desktop_btn.setToolTip("Start Docker Desktop if the Docker daemon is not running")
        self.launch_desktop_btn.clicked.connect(self._launch_docker_desktop)
        self.launch_desktop_btn.hide()

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh)

        for w in (self.start_btn, self.stop_btn, self.restart_btn, self.logs_btn,
                  self.start_all_btn, self.stop_all_btn, self.launch_desktop_btn, self.refresh_btn):
            hdr.addWidget(w)
        root.addLayout(hdr)

        # -- Filter & Compose Bar ---------------------------------------------
        ctrl_card = QFrame()
        ctrl_card.setObjectName("dockerPanel")
        ctrl_card.setStyleSheet(_CARD_QSS)
        cv = QVBoxLayout(ctrl_card)
        cv.setContentsMargins(12, 10, 12, 10)
        cv.setSpacing(8)

        frow = QHBoxLayout()
        frow.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Filter containers by name, image, status, or port…")
        self.search_edit.textChanged.connect(self._render_table)

        self.state_box = QComboBox()
        self.state_box.addItems(["All states", "Running", "Stopped"])
        self.state_box.currentIndexChanged.connect(self._render_table)

        frow.addWidget(self.search_edit, 1)
        frow.addWidget(self.state_box)
        cv.addLayout(frow)

        crow = QHBoxLayout()
        crow.setSpacing(8)
        clbl = QLabel("Compose file:")
        clbl.setStyleSheet("color:#9aa3af;background:transparent;border:none;")
        self.compose_edit = QLineEdit()
        self.compose_edit.setPlaceholderText("Select a docker-compose.yml to launch or stop a full stack…")
        self.compose_browse_btn = QPushButton("Browse…")
        self.compose_browse_btn.clicked.connect(self._browse_compose)
        self.compose_up_btn = QPushButton("Compose Up (-d)")
        set_role(self.compose_up_btn, "primary")
        self.compose_up_btn.clicked.connect(lambda: self._emit_compose("up"))
        self.compose_down_btn = QPushButton("Compose Down")
        set_role(self.compose_down_btn, "danger")
        self.compose_down_btn.clicked.connect(lambda: self._emit_compose("down"))
        for w in (clbl, self.compose_edit, self.compose_browse_btn, self.compose_up_btn, self.compose_down_btn):
            crow.addWidget(w, 1 if w is self.compose_edit else 0)
        cv.addLayout(crow)
        root.addWidget(ctrl_card)

        # -- Split: Containers Table + Inline Output/Logs ---------------------
        split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(5)

        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Container", "State", "Status", "Image", "Ports"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.table.verticalHeader().setVisible(False)
        self.table.setShowGrid(False)
        self.table.setStyleSheet(_TABLE_QSS)
        self.table.itemSelectionChanged.connect(self._update_buttons)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._open_menu)
        thdr = self.table.horizontalHeader()
        thdr.setStretchLastSection(True)
        thdr.setSectionResizeMode(0, QHeaderView.Interactive)
        thdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        thdr.setSectionResizeMode(2, QHeaderView.Interactive)
        thdr.setSectionResizeMode(3, QHeaderView.Interactive)
        thdr.setSectionResizeMode(4, QHeaderView.Stretch)
        self.table.setColumnWidth(0, 180)
        self.table.setColumnWidth(2, 180)
        self.table.setColumnWidth(3, 210)
        split.addWidget(self.table)

        log_box = QFrame()
        log_box.setObjectName("dockerPanel")
        log_box.setStyleSheet(_CARD_QSS)
        lv = QVBoxLayout(log_box)
        lv.setContentsMargins(10, 8, 10, 8)
        lv.setSpacing(6)
        lbar = QHBoxLayout()
        self.log_title = QLabel("<b>Docker Output / Logs</b>")
        self.log_title.setStyleSheet("color:#e8eaed;background:transparent;border:none;")
        clear_btn = QPushButton("Clear")
        clear_btn.clicked.connect(lambda: self.log_view.clear())
        lbar.addWidget(self.log_title)
        lbar.addStretch()
        lbar.addWidget(clear_btn)
        lv.addLayout(lbar)

        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setPlaceholderText("Select container(s) and click Start, Stop, Restart, or Logs — output appears here.")
        self.log_view.setStyleSheet("background:#14161a;color:#e5e7eb;border:1px solid #2c313a;font-family:Consolas,monospace;")
        lv.addWidget(self.log_view, 1)
        split.addWidget(log_box)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([420, 170])
        root.addWidget(split, 1)

        self._detect_default_compose()
        self._render_table()

    # -- public API -----------------------------------------------------------
    def refresh(self):
        if self._in_flight:
            return
        if not self._is_live():
            self.subtitle_lbl.setText("Offline / test mode — connect a Docker profile to list containers")
            self._render_table()
            return

        self._in_flight = True
        self._seq += 1
        seq = self._seq
        self.refresh_btn.setEnabled(False)
        self.refresh_btn.setText("Refreshing…")

        def done(dmap: dict[str, dict]):
            self._in_flight = False
            self.refresh_btn.setEnabled(True)
            self.refresh_btn.setText("Refresh")
            if seq == self._seq:
                self.set_containers(dmap)

        def fail(e):
            self._in_flight = False
            self.refresh_btn.setEnabled(True)
            self.refresh_btn.setText("Refresh")
            self.subtitle_lbl.setText(f"Docker probe error: {e}")
            self.launch_desktop_btn.setVisible(sys.platform == "win32")

        self._run_async(fetch_docker_containers, done, fail)

    def set_containers(self, dmap: dict[str, dict]):
        self._containers = dict(dmap or {})
        total = len(self._containers)
        running = sum(1 for v in self._containers.values() if v.get("state") == "running")
        stopped = total - running
        if total == 0:
            self.subtitle_lbl.setText("No Docker containers found (or Docker daemon is not running)")
            self.launch_desktop_btn.setVisible(sys.platform == "win32")
        else:
            self.subtitle_lbl.setText(f"{running} running · {stopped} stopped · {total} total container(s)")
            self.launch_desktop_btn.hide()
        self._render_table()

    def _launch_docker_desktop(self):
        exe = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Docker", "Docker", "Docker Desktop.exe")
        if os.path.isfile(exe):
            try:
                subprocess.Popen([exe])
                self.show_output("Docker Desktop", f"Launching {exe}…\nWait a few seconds for the engine to start, then click Refresh.")
                return
            except OSError as e:
                self.show_output("Docker Desktop error", str(e))
                return
        self.show_output("Docker Desktop", f"Could not find Docker Desktop at {exe}. Start Docker manually and click Refresh.")

    def show_output(self, title: str, text: str):
        self.log_title.setText(f"<b>{title}</b>")
        self.log_view.setPlainText(text or "(no output)")

    def selected_containers(self) -> list[str]:
        rows = sorted({idx.row() for idx in self.table.selectionModel().selectedIndexes()})
        out = []
        for r in rows:
            it = self.table.item(r, 0)
            if it and it.text() and not it.text().startswith("("):
                out.append(it.text())
        return out

    # -- internal helpers -----------------------------------------------------
    def _detect_default_compose(self):
        pkg_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        candidates = [
            os.path.join(os.getcwd(), "docker-compose.yml"),
            os.path.join(os.getcwd(), "docker", "docker-compose.yml"),
            os.path.join(pkg_root, "docker-compose.yml"),
            os.path.join(pkg_root, "docker", "docker-compose.yml"),
            os.path.join(os.path.dirname(pkg_root), "1", "docker-compose.yml"),
        ]
        for path in candidates:
            if os.path.isfile(path):
                self.compose_edit.setText(path)
                break

    def _browse_compose(self):
        start_dir = os.path.dirname(self.compose_edit.text().strip()) or os.getcwd()
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Docker Compose file", start_dir, "Docker Compose (*.yml *.yaml);;All files (*.*)"
        )
        if path:
            self.compose_edit.setText(path)

    def _render_table(self, *_):
        prev_sel = set(self.selected_containers())
        q = self.search_edit.text().strip().lower()
        want = self.state_box.currentText()
        items = []
        for name, info in sorted(
            self._containers.items(),
            key=lambda kv: (0 if kv[1].get("state") != "running" else 1, kv[0].lower()),
        ):
            st = (info.get("state") or "unknown").lower()
            if want == "Running" and st != "running":
                continue
            if want == "Stopped" and st == "running":
                continue
            row_vals = (name, st, info.get("status", ""), info.get("image", ""), info.get("ports", ""))
            if q and not any(q in v.lower() for v in row_vals):
                continue
            items.append(row_vals)

        self.table.setRowCount(0)
        if not items:
            self.table.setRowCount(1)
            msg = "(no matching containers)" if self._containers else "(no Docker containers listed — click Refresh)"
            it = QTableWidgetItem(msg)
            it.setForeground(QColor("#9aa3af"))
            self.table.setItem(0, 0, it)
            for c in range(1, 5):
                self.table.setItem(0, c, QTableWidgetItem(""))
        else:
            self.table.setRowCount(len(items))
            sel_model = self.table.selectionModel()
            for r, vals in enumerate(items):
                for c, val in enumerate(vals):
                    it = QTableWidgetItem(val)
                    if c == 1:
                        it.setForeground(QColor(_STATE_COLOR.get(val, "#9aa3af")))
                    self.table.setItem(r, c, it)
                if vals[0] in prev_sel:
                    sel_model.select(
                        self.table.model().index(r, 0),
                        QItemSelectionModel.Select | QItemSelectionModel.Rows,
                    )
        self._update_buttons()

    def _update_buttons(self):
        sel = self.selected_containers()
        has_sel = bool(sel)
        sel_states = [(self._containers.get(c) or {}).get("state", "") for c in sel]
        self.start_btn.setEnabled(any(s != "running" for s in sel_states))
        self.stop_btn.setEnabled(any(s == "running" for s in sel_states))
        self.restart_btn.setEnabled(has_sel)
        self.logs_btn.setEnabled(len(sel) == 1)
        has_stopped = any(v.get("state") != "running" for v in self._containers.values())
        has_running = any(v.get("state") == "running" for v in self._containers.values())
        self.start_all_btn.setEnabled(has_stopped)
        self.stop_all_btn.setEnabled(has_running)

    def _emit_selected(self, action: str):
        sel = self.selected_containers()
        if not sel:
            return
        if action == "logs":
            self.containers_action_requested.emit([sel[0]], "logs")
            return
        if action == "start":
            sel = [c for c in sel if (self._containers.get(c) or {}).get("state") != "running"]
        elif action == "stop":
            sel = [c for c in sel if (self._containers.get(c) or {}).get("state") == "running"]
        if sel:
            self.containers_action_requested.emit(sel, action)

    def _start_all_stopped(self):
        stopped = sorted(n for n, v in self._containers.items() if v.get("state") != "running")
        if stopped:
            self.containers_action_requested.emit(stopped, "start")

    def _stop_all_running(self):
        running = sorted(n for n, v in self._containers.items() if v.get("state") == "running")
        if running:
            self.containers_action_requested.emit(running, "stop")

    def _emit_compose(self, action: str):
        path = self.compose_edit.text().strip()
        if not path or not os.path.isfile(path):
            self.show_output("Compose error", "Select a valid docker-compose.yml file first.")
            return
        self.compose_action_requested.emit(path, action)

    def _on_double_click(self, row: int, _col: int):
        it = self.table.item(row, 0)
        if not it or not it.text() or it.text().startswith("("):
            return
        name = it.text()
        state = (self._containers.get(name) or {}).get("state", "")
        self.containers_action_requested.emit([name], "logs" if state == "running" else "start")

    def _open_menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        it = self.table.item(row, 0)
        if not it or not it.text() or it.text().startswith("("):
            return
        name = it.text()
        sel = self.selected_containers()
        targets = sel if name in sel else [name]
        label_suffix = f" ({len(targets)})" if len(targets) > 1 else f" ({name})"

        m = QMenu(self)
        m.addAction(f"Start{label_suffix}").triggered.connect(lambda: self.containers_action_requested.emit(targets, "start"))
        m.addAction(f"Stop{label_suffix}").triggered.connect(lambda: self.containers_action_requested.emit(targets, "stop"))
        m.addAction(f"Restart{label_suffix}").triggered.connect(lambda: self.containers_action_requested.emit(targets, "restart"))
        m.addAction(f"View logs ({name})").triggered.connect(lambda: self.containers_action_requested.emit([name], "logs"))
        m.addSeparator()
        m.addAction(f"Run shell command in {name}").triggered.connect(lambda: self.use_container_requested.emit(name))
        m.addAction("Copy container name").triggered.connect(lambda: QApplication.clipboard().setText(name))
        m.exec(self.table.viewport().mapToGlobal(pos))
