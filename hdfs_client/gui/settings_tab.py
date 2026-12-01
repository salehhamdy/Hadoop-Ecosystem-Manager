"""Dedicated Settings tab for connection profiles, refresh intervals, Docker, and paths."""
import os

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QFormLayout, QFrame, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QPushButton, QScrollArea, QSpinBox, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

from ..autodiscover import detected_service_rows
from .branding import logo_label
from .widgets import set_role

_CARD_QSS = "QFrame#settingsCard{background:#1d2026;border:1px solid #2c313a;border-radius:10px;}"
_TABLE_QSS = (
    "QTableWidget{background:#14161a;border:1px solid #2c313a;border-radius:6px;gridline-color:#262a33;}"
    "QHeaderView::section{background:#181b20;color:#9aa3af;border:none;border-bottom:1px solid #2c313a;"
    "padding:5px 8px;font-size:11px;font-weight:bold;}"
    "QTableWidget::item{padding:4px 8px;border-bottom:1px solid #262a33;}"
)
_LBL_QSS = "color:#9aa3af;font-size:11px;font-weight:bold;letter-spacing:0.6px;background:transparent;border:none;"
_TEXT_QSS = (
    "QCheckBox{color:#e8eaed;background:transparent;border:none;spacing:8px;}"
    "QCheckBox::indicator{width:15px;height:15px;border:1px solid #4b5563;border-radius:3px;background:#14161a;}"
    "QCheckBox::indicator:checked{background:#2563eb;border-color:#2563eb;}"
)
_SUB_QSS = "color:#9aa3af;font-size:12px;background:transparent;border:none;"


class SettingsTab(QWidget):
    """Top-level Settings tab controlling profile config, heartbeat, auto-refresh, and paths."""

    profile_saved = Signal(int, dict)   # (profile_index, updated_fields)
    settings_applied = Signal(dict)     # {heartbeat_ms, auto_refresh_idx, startup_tab, compose_file, show_hidden, auto_discover}
    reset_requested = Signal()
    auto_detect_requested = Signal()

    def __init__(self, profiles, memo_dir: str, log_path: str, parent=None):
        super().__init__(parent)
        self._profiles = profiles
        self._memo_dir = memo_dir
        self._log_path = log_path

        self.setObjectName("settingsTab")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setStyleSheet("QWidget#settingsTab{background:#14161a;}")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setStyleSheet("QScrollArea{background:#14161a;border:none;}")
        outer.addWidget(scroll)

        canvas = QWidget()
        canvas.setObjectName("settingsCanvas")
        canvas.setStyleSheet("QWidget#settingsCanvas{background:#14161a;color:#e8eaed;}")
        scroll.setWidget(canvas)

        root = QVBoxLayout(canvas)
        root.setContentsMargins(18, 16, 18, 18)
        root.setSpacing(14)

        # -- Header -----------------------------------------------------------
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        hdr.addWidget(logo_label(28, badge=True))
        titles = QVBoxLayout()
        titles.setSpacing(1)
        t_lbl = QLabel("<b>Settings</b>")
        t_lbl.setStyleSheet("color:#e8eaed;background:transparent;font-size:18px;border:none;")
        s_lbl = QLabel("Manage connection profiles, monitoring intervals, Docker Compose path, and storage folders")
        s_lbl.setStyleSheet(_SUB_QSS)
        titles.addWidget(t_lbl)
        titles.addWidget(s_lbl)
        hdr.addLayout(titles, 1)

        self.status_lbl = QLabel("")
        self.status_lbl.setStyleSheet("color:#34d399;font-size:12px;background:transparent;border:none;")
        self.reset_btn = QPushButton("Reset defaults")
        self.reset_btn.clicked.connect(self._on_reset)
        self.apply_btn = QPushButton("Apply && Save")
        set_role(self.apply_btn, "primary")
        self.apply_btn.clicked.connect(self._on_apply)
        for w in (self.status_lbl, self.reset_btn, self.apply_btn):
            hdr.addWidget(w)
        root.addLayout(hdr)

        # -- Section 1: Connection Profile ------------------------------------
        prof_card = self._make_card("Connection profile")
        pf = QFormLayout()
        pf.setLabelAlignment(Qt.AlignRight)
        pf.setHorizontalSpacing(14)
        pf.setVerticalSpacing(8)

        self.profile_box = QComboBox()
        for p in self._profiles:
            self.profile_box.addItem(p.name)
        self.profile_box.currentIndexChanged.connect(self._load_profile_fields)

        self.host_edit = QLineEdit()
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.httpfs_spin = QSpinBox()
        self.httpfs_spin.setRange(1, 65535)
        self.user_edit = QLineEdit()
        self.transport_box = QComboBox()
        self.transport_box.addItems(["auto", "httpfs", "webhdfs"])
        self.docker_cb = QCheckBox("Enable local Docker integration && container checks")
        self.docker_cb.setStyleSheet(_TEXT_QSS)
        self.auto_discover_cb = QCheckBox("Auto-detect && configure Docker containers automatically")
        self.auto_discover_cb.setStyleSheet(_TEXT_QSS)
        self.auto_discover_cb.setChecked(True)
        self.nn_container_edit = QLineEdit()

        pf.addRow("Profile:", self.profile_box)
        pf.addRow("Host:", self.host_edit)
        pf.addRow("WebHDFS port:", self.port_spin)
        pf.addRow("HttpFS port:", self.httpfs_spin)
        pf.addRow("Default user:", self.user_edit)
        pf.addRow("Transport:", self.transport_box)
        pf.addRow("NameNode container:", self.nn_container_edit)
        pf.addRow("", self.docker_cb)
        pf.addRow("", self.auto_discover_cb)
        prof_card.layout().addLayout(pf)

        prow = QHBoxLayout()
        prow.setSpacing(8)
        self.auto_detect_btn = QPushButton("Auto-Detect Docker")
        self.auto_detect_btn.setToolTip("Scan local Docker containers and auto-configure ports, DataNodes, and ecosystem services")
        self.auto_detect_btn.clicked.connect(self.auto_detect_requested.emit)
        prow.addWidget(self.auto_detect_btn)
        prow.addStretch()
        self.save_profile_btn = QPushButton("Save profile")
        set_role(self.save_profile_btn, "primary")
        self.save_profile_btn.clicked.connect(self._on_save_profile)
        prow.addWidget(self.save_profile_btn)
        prof_card.layout().addLayout(prow)

        det_lbl = QLabel("AUTO-DETECTED CONTAINERS")
        det_lbl.setStyleSheet(_LBL_QSS)
        prof_card.layout().addWidget(det_lbl)

        self.detected_table = QTableWidget(0, 4)
        self.detected_table.setHorizontalHeaderLabels(["Service", "Container", "Port / Mapping", "State"])
        self.detected_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.detected_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.detected_table.verticalHeader().setVisible(False)
        self.detected_table.setShowGrid(False)
        self.detected_table.setStyleSheet(_TABLE_QSS)
        self.detected_table.setMinimumHeight(140)
        self.detected_table.setMaximumHeight(220)
        dhdr = self.detected_table.horizontalHeader()
        dhdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        dhdr.setSectionResizeMode(1, QHeaderView.Stretch)
        dhdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        dhdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        prof_card.layout().addWidget(self.detected_table)
        root.addWidget(prof_card)

        # -- Section 2: Monitoring & Dashboards -------------------------------
        mon_card = self._make_card("Monitoring & dashboards")
        mf = QFormLayout()
        mf.setLabelAlignment(Qt.AlignRight)
        mf.setHorizontalSpacing(14)
        mf.setVerticalSpacing(8)

        self.heartbeat_box = QComboBox()
        self.heartbeat_box.addItems(["Off", "5 seconds", "10 seconds", "30 seconds"])
        self.heartbeat_box.setCurrentIndex(1)  # 5s default

        self.auto_refresh_box = QComboBox()
        self.auto_refresh_box.addItems(["Auto: Off", "Auto: 5s", "Auto: 15s", "Auto: 30s"])

        self.startup_tab_box = QComboBox()
        self.startup_tab_box.addItems(["Workspace", "Dashboard Conc", "Full Dash", "Docker", "MemoDirectory"])

        self.show_hidden_cb = QCheckBox("Show hidden dotfiles in Host pane")
        self.show_hidden_cb.setStyleSheet(_TEXT_QSS)

        mf.addRow("Connection heartbeat:", self.heartbeat_box)
        mf.addRow("Dashboard auto-refresh:", self.auto_refresh_box)
        mf.addRow("Startup tab:", self.startup_tab_box)
        mf.addRow("", self.show_hidden_cb)
        mon_card.layout().addLayout(mf)
        root.addWidget(mon_card)

        # -- Section 3: Docker & Storage Paths --------------------------------
        path_card = self._make_card("Docker & storage paths")
        sf = QFormLayout()
        sf.setLabelAlignment(Qt.AlignRight)
        sf.setHorizontalSpacing(14)
        sf.setVerticalSpacing(8)

        comp_row = QHBoxLayout()
        comp_row.setSpacing(6)
        self.compose_edit = QLineEdit()
        self.compose_edit.setPlaceholderText("Path to docker-compose.yml…")
        comp_browse = QPushButton("Browse…")
        comp_browse.clicked.connect(self._browse_compose)
        comp_row.addWidget(self.compose_edit, 1)
        comp_row.addWidget(comp_browse)

        memo_row = QHBoxLayout()
        memo_row.setSpacing(6)
        self.memo_path_edit = QLineEdit(self._memo_dir)
        self.memo_path_edit.setReadOnly(True)
        open_memo_btn = QPushButton("Open folder")
        open_memo_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self._memo_dir)))
        memo_row.addWidget(self.memo_path_edit, 1)
        memo_row.addWidget(open_memo_btn)

        log_row = QHBoxLayout()
        log_row.setSpacing(6)
        self.log_path_edit = QLineEdit(self._log_path)
        self.log_path_edit.setReadOnly(True)
        open_log_btn = QPushButton("Open folder")
        open_log_btn.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self._log_path))))
        log_row.addWidget(self.log_path_edit, 1)
        log_row.addWidget(open_log_btn)

        sf.addRow("Compose file:", comp_row)
        sf.addRow("MemoDirectory:", memo_row)
        sf.addRow("Log file:", log_row)
        path_card.layout().addLayout(sf)
        root.addWidget(path_card)
        root.addStretch(1)

        self._load_profile_fields(0)

    def _make_card(self, title: str) -> QFrame:
        card = QFrame()
        card.setObjectName("settingsCard")
        card.setStyleSheet(_CARD_QSS)
        v = QVBoxLayout(card)
        v.setContentsMargins(16, 14, 16, 14)
        v.setSpacing(10)
        lbl = QLabel(title.upper())
        lbl.setStyleSheet(_LBL_QSS)
        v.addWidget(lbl)
        return card

    def sync_from_state(self, profile_idx: int, heartbeat_ms: int, auto_refresh_idx: int,
                        startup_tab: str, compose_file: str, show_hidden: bool, auto_discover: bool = True):
        if 0 <= profile_idx < self.profile_box.count():
            self.profile_box.setCurrentIndex(profile_idx)
        self._load_profile_fields(self.profile_box.currentIndex())
        hb_map = {0: 0, 5_000: 1, 10_000: 2, 30_000: 3}
        self.heartbeat_box.setCurrentIndex(hb_map.get(heartbeat_ms, 1))
        if 0 <= auto_refresh_idx < self.auto_refresh_box.count():
            self.auto_refresh_box.setCurrentIndex(auto_refresh_idx)
        if (idx := self.startup_tab_box.findText(startup_tab)) >= 0:
            self.startup_tab_box.setCurrentIndex(idx)
        self.compose_edit.setText(compose_file or "")
        self.show_hidden_cb.setChecked(bool(show_hidden))
        self.auto_discover_cb.setChecked(bool(auto_discover))

    def _load_profile_fields(self, idx: int):
        if not (0 <= idx < len(self._profiles)):
            return
        p = self._profiles[idx]
        self.host_edit.setText(p.host)
        self.port_spin.setValue(int(p.port))
        self.httpfs_spin.setValue(int(p.httpfs_port))
        self.user_edit.setText(p.user)
        if (t_idx := self.transport_box.findText(p.transport)) >= 0:
            self.transport_box.setCurrentIndex(t_idx)
        self.docker_cb.setChecked(bool(p.docker))
        self.nn_container_edit.setText(p.namenode_container)
        self._render_detected_table(p)

    def _render_detected_table(self, profile):
        rows = detected_service_rows(profile)
        self.detected_table.setRowCount(0)
        if not rows:
            self.detected_table.setRowCount(1)
            it = QTableWidgetItem("No containers detected yet — click Auto-Detect Docker")
            it.setForeground(QColor("#9aa3af"))
            self.detected_table.setItem(0, 0, it)
            for c in range(1, 4):
                self.detected_table.setItem(0, c, QTableWidgetItem(""))
            return
        self.detected_table.setRowCount(len(rows))
        for r, (svc, cname, port_txt, state) in enumerate(rows):
            it_svc = QTableWidgetItem(svc)
            it_svc.setForeground(QColor("#60a5fa"))
            it_c = QTableWidgetItem(cname)
            it_p = QTableWidgetItem(port_txt)
            it_s = QTableWidgetItem(state)
            it_s.setForeground(QColor("#34d399" if state == "running" else "#9aa3af"))
            self.detected_table.setItem(r, 0, it_svc)
            self.detected_table.setItem(r, 1, it_c)
            self.detected_table.setItem(r, 2, it_p)
            self.detected_table.setItem(r, 3, it_s)

    def _browse_compose(self):
        start_dir = os.path.dirname(self.compose_edit.text().strip()) or os.getcwd()
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Docker Compose file", start_dir, "Docker Compose (*.yml *.yaml);;All files (*.*)"
        )
        if path:
            self.compose_edit.setText(path)

    def _heartbeat_ms(self) -> int:
        return {0: 0, 1: 5_000, 2: 10_000, 3: 30_000}.get(self.heartbeat_box.currentIndex(), 5_000)

    def _on_save_profile(self):
        idx = self.profile_box.currentIndex()
        fields = {
            "host": self.host_edit.text().strip() or "localhost",
            "port": self.port_spin.value(),
            "httpfs_port": self.httpfs_spin.value(),
            "user": self.user_edit.text().strip() or "root",
            "transport": self.transport_box.currentText(),
            "docker": self.docker_cb.isChecked(),
            "namenode_container": self.nn_container_edit.text().strip() or "namenode",
        }
        self.profile_saved.emit(idx, fields)
        self.status_lbl.setText(f"Saved profile '{self.profile_box.currentText()}'")

    def _on_apply(self):
        self._on_save_profile()
        payload = {
            "heartbeat_ms": self._heartbeat_ms(),
            "auto_refresh_idx": self.auto_refresh_box.currentIndex(),
            "startup_tab": self.startup_tab_box.currentText(),
            "compose_file": self.compose_edit.text().strip(),
            "show_hidden": self.show_hidden_cb.isChecked(),
            "auto_discover": self.auto_discover_cb.isChecked(),
        }
        self.settings_applied.emit(payload)
        self.status_lbl.setText("Settings applied and saved")

    def _on_reset(self):
        self.heartbeat_box.setCurrentIndex(1)
        self.auto_refresh_box.setCurrentIndex(0)
        self.startup_tab_box.setCurrentIndex(0)
        self.show_hidden_cb.setChecked(False)
        self.auto_discover_cb.setChecked(True)
        self.reset_requested.emit()
        self.status_lbl.setText("Restored default settings")
