"""Dedicated Docker Container & Compose Manager tab."""
import os
import subprocess
import sys

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QMenu, QPlainTextEdit, QPushButton, QSplitter,
                               QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

from .branding import logo_label
from .tool_workspace import fetch_docker_containers
from .widgets import set_role

_CARD_QSS = "QFrame#dockerPanel{background:#1d2026;border:1px solid #2c313a;border-radius:10px;}"
_TREE_QSS = (
    "QTreeWidget{background:#1d2026;border:1px solid #2c313a;border-radius:8px;outline:none;"
    "selection-background-color:#263248;}"
    "QHeaderView::section{background:#181b20;color:#9aa3af;border:none;border-bottom:1px solid #2c313a;"
    "padding:6px 8px;font-size:11px;font-weight:bold;}"
    "QTreeWidget::item{padding:4px 6px;min-height:28px;border-bottom:1px solid #262a33;}"
    "QTreeWidget::item:selected{background:#263248;}"
)

_ROW_BTN_BASE = "border-radius:4px;padding:2px 8px;font-size:11px;font-weight:bold;min-height:22px;"
_ROW_START_QSS = f"QPushButton{{background:#1e3a6d;color:#bfdbfe;border:1px solid #2563eb;{_ROW_BTN_BASE}}}QPushButton:hover{{background:#2563eb;color:#ffffff;}}"
_ROW_STOP_QSS = f"QPushButton{{background:#3d181d;color:#fca5a5;border:1px solid #dc2626;{_ROW_BTN_BASE}}}QPushButton:hover{{background:#991b1b;color:#ffffff;}}"
_ROW_NEUTRAL_QSS = f"QPushButton{{background:#262930;color:#cbd5e1;border:1px solid #3a3f4a;{_ROW_BTN_BASE}}}QPushButton:hover{{background:#343946;color:#ffffff;}}"

_STATE_COLOR = {
    "running": "#34d399",
    "partial": "#fbbf24",
    "restarting": "#fbbf24",
    "paused": "#fbbf24",
    "exited": "#9aa3af",
    "stopped": "#9aa3af",
    "created": "#9aa3af",
    "dead": "#f87171",
}


class DockerTab(QWidget):
    """Top-level Docker manager grouped by Compose stack with inline Start/Stop/Restart/Logs."""

    containers_action_requested = Signal(list, str)  # (container_names, "start"|"stop"|"restart"|"logs")
    compose_action_requested = Signal(str, str)      # (compose_file, "up"|"down")
    use_container_requested = Signal(str)            # container_name
    auto_detect_requested = Signal()

    def __init__(self, run_async, is_live_provider=None, parent=None):
        super().__init__(parent)
        self._run_async = run_async
        self._is_live = is_live_provider or (lambda: True)
        self._in_flight = False
        self._seq = 0
        self._containers: dict[str, dict] = {}
        self._detected: dict[str, str] = {}
        self._expanded_groups: set[str] = set()
        self.ACTIONS_COL = 6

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
        self.start_btn.setToolTip("Select stopped container(s) or a stack below to start")
        self.start_btn.setEnabled(False)
        self.start_btn.clicked.connect(lambda: self._emit_selected("start"))

        self.stop_btn = QPushButton("Stop selected")
        set_role(self.stop_btn, "danger")
        self.stop_btn.setToolTip("Select running container(s) or a stack below to stop")
        self.stop_btn.setEnabled(False)
        self.stop_btn.clicked.connect(lambda: self._emit_selected("stop"))

        self.restart_btn = QPushButton("Restart")
        self.restart_btn.setToolTip("Select container(s) or a stack below to restart")
        self.restart_btn.setEnabled(False)
        self.restart_btn.clicked.connect(lambda: self._emit_selected("restart"))

        self.logs_btn = QPushButton("Logs")
        self.logs_btn.setToolTip("Select container(s) or a stack below to view logs")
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

        self.auto_detect_btn = QPushButton("Auto-Configure")
        set_role(self.auto_detect_btn, "primary")
        self.auto_detect_btn.setToolTip("Detect operable Docker containers and auto-configure HDFS, HttpFS, DataNodes, and ecosystem services")
        self.auto_detect_btn.clicked.connect(self.auto_detect_requested.emit)

        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh)

        for w in (self.start_btn, self.stop_btn, self.restart_btn, self.logs_btn,
                  self.start_all_btn, self.stop_all_btn, self.launch_desktop_btn, self.auto_detect_btn, self.refresh_btn):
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
        self.search_edit.setPlaceholderText("Filter stacks or containers by name, image, status, or port…")
        self.search_edit.textChanged.connect(self._render_tree)

        self.state_box = QComboBox()
        self.state_box.addItems(["All states", "Running", "Stopped"])
        self.state_box.currentIndexChanged.connect(self._render_tree)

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

        # -- Split: Grouped Containers Tree + Inline Output/Logs --------------
        split = QSplitter(Qt.Vertical)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(5)

        self.tree = QTreeWidget()
        self.tree.setColumnCount(7)
        self.tree.setHeaderLabels(["Name", "State", "Detected", "Status", "Image", "Ports", "Actions"])
        self.tree.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.tree.setRootIsDecorated(True)
        self.tree.setIndentation(18)
        self.tree.setStyleSheet(_TREE_QSS)
        self.tree.itemSelectionChanged.connect(self._update_buttons)
        self.tree.itemDoubleClicked.connect(self._on_double_click)
        self.tree.itemExpanded.connect(self._on_group_toggled)
        self.tree.itemCollapsed.connect(self._on_group_toggled)
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._open_menu)

        thdr = self.tree.header()
        thdr.setStretchLastSection(False)
        thdr.setSectionResizeMode(0, QHeaderView.Interactive)
        thdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        thdr.setSectionResizeMode(2, QHeaderView.Interactive)
        thdr.setSectionResizeMode(3, QHeaderView.Interactive)
        thdr.setSectionResizeMode(4, QHeaderView.Interactive)
        thdr.setSectionResizeMode(5, QHeaderView.Stretch)
        thdr.setSectionResizeMode(6, QHeaderView.Fixed)
        self.tree.setColumnWidth(0, 210)
        self.tree.setColumnWidth(2, 145)
        self.tree.setColumnWidth(3, 175)
        self.tree.setColumnWidth(4, 180)
        self.tree.setColumnWidth(6, 215)
        split.addWidget(self.tree)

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
        self.log_view.setPlaceholderText("Use the inline Start/Stop/Logs buttons on any stack or container — output appears here.")
        self.log_view.setStyleSheet("background:#14161a;color:#e5e7eb;border:1px solid #2c313a;font-family:Consolas,monospace;")
        lv.addWidget(self.log_view, 1)
        split.addWidget(log_box)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 1)
        split.setSizes([420, 170])
        root.addWidget(split, 1)

        self._detect_default_compose()
        self._render_tree()

    # -- public API -----------------------------------------------------------
    def refresh(self):
        if self._in_flight:
            return
        if not self._is_live():
            self.subtitle_lbl.setText("Offline / test mode — connect a Docker profile to list containers")
            self._render_tree()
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

    def set_detected_map(self, detected: dict[str, str]):
        self._detected = dict(detected or {})
        self._update_subtitle()
        self._render_tree()

    def _update_subtitle(self):
        total = len(self._containers)
        running = sum(1 for v in self._containers.values() if v.get("state") == "running")
        stopped = total - running
        if total == 0:
            self.subtitle_lbl.setText("No Docker containers found (or Docker daemon is not running)")
            self.launch_desktop_btn.setVisible(sys.platform == "win32")
        else:
            projects = {v.get("project", "") for v in self._containers.values() if v.get("project")}
            proj_txt = f" · {len(projects)} stack(s)" if projects else ""
            det_count = sum(1 for name in self._containers if name in self._detected)
            det_txt = f" · {det_count} auto-detected" if det_count else ""
            self.subtitle_lbl.setText(f"{running} running · {stopped} stopped · {total} total container(s){proj_txt}{det_txt}")
            self.launch_desktop_btn.hide()

    def set_containers(self, dmap: dict[str, dict]):
        self._containers = dict(dmap or {})
        self._update_subtitle()
        self._render_tree()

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
        seen = set()
        out = []
        for item in self.tree.selectedItems():
            meta = item.data(0, Qt.UserRole)
            if not meta:
                continue
            if meta[0] == "container":
                name = meta[1]
                if name not in seen:
                    seen.add(name)
                    out.append(name)
            elif meta[0] == "group":
                for name in meta[2]:
                    if name not in seen:
                        seen.add(name)
                        out.append(name)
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

    def _on_group_toggled(self, item: QTreeWidgetItem):
        meta = item.data(0, Qt.UserRole)
        if meta and meta[0] == "group":
            if item.isExpanded():
                self._expanded_groups.add(meta[1])
            else:
                self._expanded_groups.discard(meta[1])

    def _make_row_btn(self, text: str, qss: str, tip: str, slot) -> QPushButton:
        btn = QPushButton(text)
        btn.setStyleSheet(qss)
        btn.setToolTip(tip)
        btn.setCursor(Qt.PointingHandCursor)
        btn.setFocusPolicy(Qt.NoFocus)
        btn.clicked.connect(slot)
        return btn

    def _make_actions_widget(self, targets: list[str], running_targets: list[str], is_group: bool, label: str) -> QWidget:
        box = QWidget()
        box.setStyleSheet("background:transparent;border:none;")
        lay = QHBoxLayout(box)
        lay.setContentsMargins(4, 2, 4, 2)
        lay.setSpacing(4)

        if running_targets:
            stop_targets = list(running_targets)
            lay.addWidget(self._make_row_btn(
                "■ Stop", _ROW_STOP_QSS, f"Stop {label}",
                lambda _=False, t=stop_targets: self.containers_action_requested.emit(t, "stop"),
            ))
            lay.addWidget(self._make_row_btn(
                "↻", _ROW_NEUTRAL_QSS, f"Restart {label}",
                lambda _=False, t=list(targets): self.containers_action_requested.emit(t, "restart"),
            ))
        else:
            lay.addWidget(self._make_row_btn(
                "▶ Start", _ROW_START_QSS, f"Start {label}",
                lambda _=False, t=list(targets): self.containers_action_requested.emit(t, "start"),
            ))

        lay.addWidget(self._make_row_btn(
            "Logs", _ROW_NEUTRAL_QSS, f"View logs for {label}",
            lambda _=False, t=list(targets): self.containers_action_requested.emit(t, "logs"),
        ))

        lay.addStretch(1)
        return box

    def _build_container_item(self, name: str, info: dict) -> QTreeWidgetItem:
        st = (info.get("state") or "unknown").lower()
        dot = "●" if st == "running" else "○"
        det = self._detected.get(name, "")
        item = QTreeWidgetItem([
            f"{dot}  {name}",
            st,
            f"✓ {det}" if det else "—",
            info.get("status", ""),
            info.get("image", ""),
            info.get("ports", ""),
            "",
        ])
        item.setData(0, Qt.UserRole, ("container", name))
        item.setForeground(1, QColor(_STATE_COLOR.get(st, "#9aa3af")))
        item.setForeground(2, QColor("#60a5fa" if det else "#6b7280"))
        return item

    def _render_tree(self, *_):
        prev_sel = {
            (m[0], m[1])
            for it in self.tree.selectedItems()
            if (m := it.data(0, Qt.UserRole)) is not None
        }
        q = self.search_edit.text().strip().lower()
        want = self.state_box.currentText()

        # Partition filtered containers into Compose stacks vs standalone rows
        groups: dict[str, list[tuple[str, dict]]] = {}
        standalone: list[tuple[str, dict]] = []
        for name, info in sorted(self._containers.items(), key=lambda kv: kv[0].lower()):
            st = (info.get("state") or "unknown").lower()
            if want == "Running" and st != "running":
                continue
            if want == "Stopped" and st == "running":
                continue
            proj = (info.get("project") or "").strip()
            det = self._detected.get(name, "")
            hay = (name, proj, st, det, info.get("status", ""), info.get("image", ""), info.get("ports", ""))
            if q and not any(q in v.lower() for v in hay):
                continue
            if proj:
                groups.setdefault(proj, []).append((name, info))
            else:
                standalone.append((name, info))

        self.tree.blockSignals(True)
        self.tree.clear()

        if not groups and not standalone:
            msg = "(no matching containers)" if self._containers else "(no Docker containers listed — click Refresh)"
            empty = QTreeWidgetItem([msg, "", "", "", "", "", ""])
            empty.setForeground(0, QColor("#9aa3af"))
            self.tree.addTopLevelItem(empty)
            self.tree.blockSignals(False)
            self._update_buttons()
            return

        bold = QFont()
        bold.setBold(True)

        # Render Compose stack groups (running stacks first, then alphabetical)
        sorted_groups = sorted(
            groups.items(),
            key=lambda kv: (0 if any(i.get("state") == "running" for _, i in kv[1]) else 1, kv[0].lower()),
        )
        for proj, members in sorted_groups:
            names = [n for n, _ in members]
            run_names = [n for n, i in members if i.get("state") == "running"]
            det_names = [n for n in names if n in self._detected]
            n_run, n_tot = len(run_names), len(members)
            if n_run == n_tot:
                gstate, dot = "running", "●"
            elif n_run > 0:
                gstate, dot = "partial", "◐"
            else:
                gstate, dot = "stopped", "○"

            gitem = QTreeWidgetItem([
                f"{dot}  {proj}  ({n_run}/{n_tot})",
                gstate,
                f"✓ {len(det_names)} detected" if det_names else "—",
                f"{n_run} of {n_tot} running",
                "Compose stack",
                "",
                "",
            ])
            gitem.setFont(0, bold)
            gitem.setForeground(1, QColor(_STATE_COLOR.get(gstate, "#9aa3af")))
            gitem.setForeground(2, QColor("#60a5fa" if det_names else "#6b7280"))
            gitem.setForeground(4, QColor("#9aa3af"))
            gitem.setData(0, Qt.UserRole, ("group", proj, names))
            self.tree.addTopLevelItem(gitem)
            self.tree.setItemWidget(gitem, self.ACTIONS_COL, self._make_actions_widget(names, run_names, True, f"stack {proj}"))

            for name, info in members:
                citem = self._build_container_item(name, info)
                gitem.addChild(citem)
                is_run = [name] if info.get("state") == "running" else []
                self.tree.setItemWidget(citem, self.ACTIONS_COL, self._make_actions_widget([name], is_run, False, name))
                if ("container", name) in prev_sel:
                    citem.setSelected(True)

            if ("group", proj) in prev_sel:
                gitem.setSelected(True)
            gitem.setExpanded(bool(q) or proj in self._expanded_groups)

        # Render standalone containers (running first, then alphabetical)
        sorted_standalone = sorted(
            standalone,
            key=lambda kv: (0 if kv[1].get("state") == "running" else 1, kv[0].lower()),
        )
        for name, info in sorted_standalone:
            citem = self._build_container_item(name, info)
            self.tree.addTopLevelItem(citem)
            is_run = [name] if info.get("state") == "running" else []
            self.tree.setItemWidget(citem, self.ACTIONS_COL, self._make_actions_widget([name], is_run, False, name))
            if ("container", name) in prev_sel:
                citem.setSelected(True)

        self.tree.blockSignals(False)
        self._update_buttons()

    def _update_buttons(self):
        sel = self.selected_containers()
        has_sel = bool(sel)
        sel_states = [(self._containers.get(c) or {}).get("state", "") for c in sel]
        self.start_btn.setEnabled(any(s != "running" for s in sel_states))
        self.stop_btn.setEnabled(any(s == "running" for s in sel_states))
        self.restart_btn.setEnabled(has_sel)
        self.logs_btn.setEnabled(has_sel)
        has_stopped = any(v.get("state") != "running" for v in self._containers.values())
        has_running = any(v.get("state") == "running" for v in self._containers.values())
        self.start_all_btn.setEnabled(has_stopped)
        self.stop_all_btn.setEnabled(has_running)

    def _emit_selected(self, action: str):
        sel = self.selected_containers()
        if not sel:
            return
        if action == "logs":
            self.containers_action_requested.emit(sel, "logs")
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

    def _on_double_click(self, item: QTreeWidgetItem, _col: int):
        meta = item.data(0, Qt.UserRole)
        if not meta or meta[0] != "container":
            return
        name = meta[1]
        state = (self._containers.get(name) or {}).get("state", "")
        self.containers_action_requested.emit([name], "logs" if state == "running" else "start")

    def _open_menu(self, pos):
        item = self.tree.itemAt(pos)
        if not item:
            return
        meta = item.data(0, Qt.UserRole)
        if not meta:
            return

        if meta[0] == "group":
            proj, members = meta[1], list(meta[2])
            stopped = [c for c in members if (self._containers.get(c) or {}).get("state") != "running"]
            running = [c for c in members if (self._containers.get(c) or {}).get("state") == "running"]
            m = QMenu(self)
            if stopped:
                m.addAction(f"Start stack {proj} ({len(stopped)} stopped)").triggered.connect(
                    lambda: self.containers_action_requested.emit(stopped, "start")
                )
            if running:
                m.addAction(f"Stop stack {proj} ({len(running)} running)").triggered.connect(
                    lambda: self.containers_action_requested.emit(running, "stop")
                )
            m.addAction(f"Restart stack {proj}").triggered.connect(
                lambda: self.containers_action_requested.emit(members, "restart")
            )
            m.addAction(f"View logs for stack {proj}").triggered.connect(
                lambda: self.containers_action_requested.emit(members, "logs")
            )
            m.exec(self.tree.viewport().mapToGlobal(pos))
            return

        name = meta[1]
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
        m.exec(self.tree.viewport().mapToGlobal(pos))
