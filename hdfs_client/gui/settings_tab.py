"""Modern Settings screen modeled after Settings.dc.html with sticky sidebar, pill toggles, and segmented controls."""
import os
import re

from PySide6.QtCore import QRectF, Qt, QUrl, Signal
from PySide6.QtGui import QBrush, QColor, QDesktopServices, QPainter
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QComboBox, QFileDialog, QFrame, QGridLayout,
                               QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
                               QScrollArea, QSizePolicy, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)

from ..autodiscover import detected_service_rows
from ..profile import Profile
from .widgets import set_role

_URL_RE = re.compile(r"^https?://[^\s/:]+(:\d{1,5})?(/\S*)?$")

_SEC_QSS = "QFrame#settingsSec{background:#1d2026;border:1px solid #2c313a;border-radius:12px;}"
_DIV_QSS = "QFrame#settingsDiv{background:#2c313a;max-height:1px;min-height:1px;border:none;}"
_INP_QSS = (
    "QLineEdit,QComboBox,QSpinBox{background:#14161a;color:#e8eaed;border:1px solid #3a414d;"
    "border-radius:8px;padding:6px 10px;min-height:22px;}"
    "QLineEdit:focus,QComboBox:focus,QSpinBox:focus{border:1px solid #4f8cff;}"
)
_BTN_QSS = (
    "QPushButton{background:#2a2f38;color:#e8eaed;border:1px solid #3a414d;border-radius:8px;"
    "padding:7px 14px;font-weight:600;min-height:20px;}"
    "QPushButton:hover{background:#343a46;border-color:#4b5563;}"
)
_DANGER_OUTLINE_QSS = (
    "QPushButton{background:transparent;color:#f87171;border:1px solid #ef4444;border-radius:8px;"
    "padding:7px 14px;font-weight:600;min-height:20px;}"
    "QPushButton:hover{background:#3d181d;color:#fecaca;}"
)
_CHIP_QSS = (
    "QLabel{background:#14161a;color:#e8eaed;border:1px solid #3a414d;border-radius:12px;"
    "padding:4px 12px;font-family:Consolas,monospace;font-size:12px;}"
)
_KBD_QSS = (
    "QLabel{background:#14161a;color:#e8eaed;border:1px solid #3a414d;border-radius:6px;"
    "padding:4px 10px;font-family:Consolas,monospace;font-size:12px;}"
)
_TABLE_QSS = (
    "QTableWidget{background:#14161a;border:1px solid #2c313a;border-radius:8px;gridline-color:#262a33;}"
    "QHeaderView::section{background:#181b20;color:#9aa3af;border:none;border-bottom:1px solid #2c313a;"
    "padding:6px 8px;font-size:11px;font-weight:bold;}"
    "QTableWidget::item{padding:5px 8px;border-bottom:1px solid #262a33;}"
)


class _ToggleSwitch(QAbstractButton):
    """44x24 pill toggle switch matching Settings.dc.html."""

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(bool(checked))
        self.setFixedSize(44, 24)
        self.setCursor(Qt.PointingHandCursor)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track_color = QColor("#2563eb") if self.isChecked() else QColor("#3a414d")
        p.setPen(Qt.NoPen)
        p.setBrush(QBrush(track_color))
        p.drawRoundedRect(QRectF(0, 0, 44, 24), 12, 12)
        knob_x = 22.0 if self.isChecked() else 2.0
        p.setBrush(QBrush(QColor("#ffffff")))
        p.drawEllipse(QRectF(knob_x, 2.0, 20.0, 20.0))
        p.end()


class _SegmentedControl(QFrame):
    """Segmented pill selector matching .seg in Settings.dc.html."""

    changed = Signal(int, str)

    def __init__(self, options: list[str], disabled: set[str] | None = None, parent=None):
        super().__init__(parent)
        self.setObjectName("segCtrl")
        self.setStyleSheet("QFrame#segCtrl{background:#14161a;border:1px solid #2c313a;border-radius:10px;}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.setSpacing(4)
        self._options = list(options)
        self._disabled = set(disabled or ())
        self._buttons: list[QPushButton] = []
        self._index = 0
        for i, text in enumerate(self._options):
            b = QPushButton(text)
            b.setCursor(Qt.PointingHandCursor if text not in self._disabled else Qt.ForbiddenCursor)
            b.setEnabled(text not in self._disabled)
            b.clicked.connect(lambda _=False, idx=i: self.setCurrentIndex(idx, emit=True))
            lay.addWidget(b)
            self._buttons.append(b)
        self._refresh_styles()

    def _refresh_styles(self):
        for i, b in enumerate(self._buttons):
            if not b.isEnabled():
                b.setStyleSheet("QPushButton{background:transparent;color:#6b7280;border:none;border-radius:7px;padding:6px 12px;font-weight:600;}")
            elif i == self._index:
                b.setStyleSheet("QPushButton{background:#2563eb;color:#ffffff;border:none;border-radius:7px;padding:6px 12px;font-weight:600;}")
            else:
                b.setStyleSheet(
                    "QPushButton{background:transparent;color:#9aa3af;border:none;border-radius:7px;padding:6px 12px;font-weight:600;}"
                    "QPushButton:hover{color:#e8eaed;background:#1d2026;}"
                )

    def currentIndex(self) -> int:
        return self._index

    def currentText(self) -> str:
        return self._options[self._index] if 0 <= self._index < len(self._options) else ""

    def setCurrentIndex(self, idx: int, emit: bool = False):
        if not (0 <= idx < len(self._options)) or not self._buttons[idx].isEnabled():
            return
        changed = idx != self._index
        self._index = idx
        self._refresh_styles()
        if emit and changed:
            self.changed.emit(idx, self._options[idx])

    def setCurrentText(self, text: str, emit: bool = False):
        for i, opt in enumerate(self._options):
            if opt.lower() == (text or "").lower():
                self.setCurrentIndex(i, emit=emit)
                return


def _divider() -> QFrame:
    f = QFrame()
    f.setObjectName("settingsDiv")
    f.setStyleSheet(_DIV_QSS)
    return f


def _lbl(text: str, style: str = "") -> QLabel:
    w = QLabel(text)
    w.setStyleSheet(f"background:transparent;border:none;{style}")
    return w


class SettingsTab(QWidget):
    """Settings screen modeled after Settings.dc.html with sticky navigation and auto-saving controls."""

    back_to_dashboard_requested = Signal()
    profile_saved = Signal(int, dict)          # (profile_index, updated_fields)
    profiles_list_changed = Signal(int)        # active_profile_index after add/delete
    settings_applied = Signal(dict)            # full settings dict
    reset_requested = Signal()
    auto_detect_requested = Signal()
    test_connection_requested = Signal()
    clear_history_requested = Signal()
    protected_paths_changed = Signal(list)     # list[str]

    def __init__(self, profiles, memo_dir: str, log_path: str, protected_paths: list[str] | None = None, parent=None):
        super().__init__(parent)
        self._profiles = profiles
        self._memo_dir = memo_dir
        self._log_path = log_path
        self._protected_paths = list(protected_paths or ["/", "/user", "/tmp"])
        self._syncing = False

        self.setObjectName("settingsTab")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setStyleSheet("QWidget#settingsTab{background:#14161a;color:#e8eaed;}")

        outer = QVBoxLayout(self)
        outer.setContentsMargins(24, 18, 24, 16)
        outer.setSpacing(18)

        # -- Top Header -------------------------------------------------------
        hdr = QHBoxLayout()
        hdr.setSpacing(16)

        hdr_left = QVBoxLayout()
        hdr_left.setSpacing(4)
        self.back_btn = QPushButton("← Back to dashboard")
        self.back_btn.setFlat(True)
        self.back_btn.setCursor(Qt.PointingHandCursor)
        self.back_btn.setStyleSheet(
            "QPushButton{background:transparent;border:none;color:#9aa3af;text-align:left;padding:0;font-size:13px;}"
            "QPushButton:hover{color:#e8eaed;}"
        )
        self.back_btn.clicked.connect(self.back_to_dashboard_requested.emit)

        title_lbl = _lbl("<b>Settings</b>", "color:#e8eaed;font-size:23px;")
        sub_lbl = _lbl("Changes save automatically.", "color:#9aa3af;font-size:13px;")
        hdr_left.addWidget(self.back_btn, 0, Qt.AlignLeft)
        hdr_left.addWidget(title_lbl)
        hdr_left.addWidget(sub_lbl)
        hdr.addLayout(hdr_left, 1)

        self.status_lbl = _lbl("● All changes saved", "color:#34d399;font-size:13px;")
        self.apply_btn = QPushButton("Save now")
        set_role(self.apply_btn, "primary")
        self.apply_btn.clicked.connect(self._on_apply)
        self.reset_btn = QPushButton("Reset to defaults")
        self.reset_btn.setStyleSheet(_DANGER_OUTLINE_QSS)
        self.reset_btn.setCursor(Qt.PointingHandCursor)
        self.reset_btn.clicked.connect(self._on_reset_clicked)
        hdr.addWidget(self.status_lbl, 0, Qt.AlignBottom)
        hdr.addWidget(self.apply_btn, 0, Qt.AlignBottom)
        hdr.addWidget(self.reset_btn, 0, Qt.AlignBottom)
        outer.addLayout(hdr)

        # -- Body: Left Sticky Nav + Right Scrollable Sections ----------------
        body = QHBoxLayout()
        body.setSpacing(28)

        nav_col = QVBoxLayout()
        nav_col.setContentsMargins(0, 0, 0, 0)
        nav_col.setSpacing(2)
        nav_wrap = QWidget()
        nav_wrap.setFixedWidth(210)
        nav_wrap.setStyleSheet("background:transparent;border:none;")
        nav_wrap.setLayout(nav_col)

        self._nav_buttons: dict[str, QPushButton] = {}
        self._sections: dict[str, QFrame] = {}
        nav_specs = [
            ("user", "User"),
            ("connection", "Connection"),
            ("appearance", "Appearance"),
            ("safety", "Commands and safety"),
            ("dashboard", "Dashboard"),
            ("notifications", "Notifications"),
            ("shortcuts", "Keyboard shortcuts"),
        ]
        for sid, slabel in nav_specs:
            nb = QPushButton(slabel)
            nb.setCursor(Qt.PointingHandCursor)
            nb.clicked.connect(lambda _=False, k=sid: self._scroll_to_section(k))
            nav_col.addWidget(nb)
            self._nav_buttons[sid] = nb
        nav_col.addStretch(1)
        body.addWidget(nav_wrap, 0, Qt.AlignTop)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background:#14161a;border:none;}")

        canvas = QWidget()
        canvas.setObjectName("settingsCanvas")
        canvas.setStyleSheet("QWidget#settingsCanvas{background:#14161a;color:#e8eaed;}" + _INP_QSS)
        self._content_lay = QVBoxLayout(canvas)
        self._content_lay.setContentsMargins(0, 0, 10, 24)
        self._content_lay.setSpacing(20)
        self.scroll.setWidget(canvas)
        body.addWidget(self.scroll, 1)
        outer.addLayout(body, 1)

        # Build all 7 sections from Settings.dc.html
        self._build_user_section()
        self._build_connection_section()
        self._build_appearance_section()
        self._build_safety_section()
        self._build_dashboard_section()
        self._build_notifications_section()
        self._build_shortcuts_section()
        self._content_lay.addStretch(1)

        self._set_active_nav("user")
        self._load_profile_fields(0)

    # -- section builders -----------------------------------------------------
    def _make_section(self, key: str, title: str, subtitle: str) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName("settingsSec")
        card.setStyleSheet(_SEC_QSS)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(22, 20, 22, 18)
        lay.setSpacing(12)
        lay.addWidget(_lbl(f"<b>{title}</b>", "color:#e8eaed;font-size:17px;"))
        lay.addWidget(_lbl(subtitle, "color:#9aa3af;font-size:13px;"))
        self._sections[key] = card
        self._content_lay.addWidget(card)
        return card, lay

    def _add_toggle_row(self, parent_lay: QVBoxLayout, title: str, hint: str, default: bool = False) -> _ToggleSwitch:
        parent_lay.addWidget(_divider())
        row = QHBoxLayout()
        row.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(2)
        left.addWidget(_lbl(f"<b>{title}</b>", "color:#e8eaed;font-size:13px;"))
        if hint:
            h = _lbl(hint, "color:#9aa3af;font-size:12px;")
            h.setWordWrap(True)
            left.addWidget(h)
        sw = _ToggleSwitch(default)
        sw.toggled.connect(lambda _: self._auto_save())
        row.addLayout(left, 1)
        row.addWidget(sw, 0, Qt.AlignVCenter)
        parent_lay.addLayout(row)
        return sw

    def _add_seg_row(self, parent_lay: QVBoxLayout, title: str, hint: str,
                     options: list[str], disabled: set[str] | None = None) -> _SegmentedControl:
        parent_lay.addWidget(_divider())
        row = QHBoxLayout()
        row.setSpacing(16)
        left = QVBoxLayout()
        left.setSpacing(2)
        left.addWidget(_lbl(f"<b>{title}</b>", "color:#e8eaed;font-size:13px;"))
        if hint:
            h = _lbl(hint, "color:#9aa3af;font-size:12px;")
            h.setWordWrap(True)
            left.addWidget(h)
        seg = _SegmentedControl(options, disabled=disabled)
        seg.changed.connect(lambda *_: self._auto_save())
        row.addLayout(left, 1)
        row.addWidget(seg, 0, Qt.AlignVCenter)
        parent_lay.addLayout(row)
        return seg

    def _build_user_section(self):
        _, lay = self._make_section("user", "User", "Who you are in the app and which HDFS user your commands run as.")

        lay.addWidget(_divider())
        av_row = QHBoxLayout()
        av_row.setSpacing(16)
        self.avatar_lbl = QLabel("HC")
        self.avatar_lbl.setFixedSize(54, 54)
        self.avatar_lbl.setAlignment(Qt.AlignCenter)
        self.avatar_lbl.setStyleSheet(
            "background:#2563eb;color:#ffffff;border-radius:27px;font-size:19px;font-weight:700;border:none;"
        )
        name_box = QVBoxLayout()
        name_box.setSpacing(4)
        name_box.addWidget(_lbl("<b>Display name</b>", "color:#e8eaed;font-size:13px;"))
        self.display_name_edit = QLineEdit("HDFS User")
        self.display_name_edit.textChanged.connect(self._update_avatar)
        self.display_name_edit.editingFinished.connect(self._auto_save)
        name_box.addWidget(self.display_name_edit)
        name_box.addWidget(_lbl("Shown in command history and logs.", "color:#9aa3af;font-size:12px;"))
        av_row.addWidget(self.avatar_lbl, 0, Qt.AlignVCenter)
        av_row.addLayout(name_box, 1)
        lay.addLayout(av_row)

        lay.addWidget(_divider())
        g = QGridLayout()
        g.setHorizontalSpacing(16)
        g.setVerticalSpacing(6)
        g.addWidget(_lbl("<b>HDFS user</b>", "color:#e8eaed;font-size:13px;"), 0, 0)
        g.addWidget(_lbl("<b>Start folder in HDFS</b>", "color:#e8eaed;font-size:13px;"), 0, 1)
        self.user_edit = QLineEdit("root")
        self.user_edit.textChanged.connect(self._on_user_text_changed)
        self.user_edit.editingFinished.connect(self._auto_save_profile_and_settings)
        self.start_dir_edit = QLineEdit("/")
        self.start_dir_edit.editingFinished.connect(self._auto_save)
        g.addWidget(self.user_edit, 1, 0)
        g.addWidget(self.start_dir_edit, 1, 1)

        self.root_warn_lbl = _lbl("Files written as root can cause permission problems later.", "color:#fbbf24;font-size:12px;")
        g.addWidget(self.root_warn_lbl, 2, 0)
        g.addWidget(_lbl("Opened after you connect.", "color:#9aa3af;font-size:12px;"), 2, 1)
        lay.addLayout(g)

        lay.addWidget(_divider())
        hist_row = QHBoxLayout()
        hl = QVBoxLayout()
        hl.setSpacing(2)
        hl.addWidget(_lbl("<b>Command history</b>", "color:#e8eaed;font-size:13px;"))
        hl.addWidget(_lbl("Stored on this computer. Clearing it cannot be undone.", "color:#9aa3af;font-size:12px;"))
        self.clear_history_btn = QPushButton("Clear history")
        self.clear_history_btn.setStyleSheet(_DANGER_OUTLINE_QSS)
        self.clear_history_btn.setCursor(Qt.PointingHandCursor)
        self.clear_history_btn.clicked.connect(self._on_clear_history)
        hist_row.addLayout(hl, 1)
        hist_row.addWidget(self.clear_history_btn, 0, Qt.AlignVCenter)
        lay.addLayout(hist_row)
        self._update_avatar(self.display_name_edit.text())

    def _build_connection_section(self):
        _, lay = self._make_section("connection", "Connection", "How the app reaches your cluster and auto-configures Docker.")

        lay.addWidget(_divider())
        g = QGridLayout()
        g.setHorizontalSpacing(14)
        g.setVerticalSpacing(6)
        g.addWidget(_lbl("<b>Profile</b>", "color:#e8eaed;font-size:13px;"), 0, 0)
        g.addWidget(_lbl("<b>NameNode container</b>", "color:#e8eaed;font-size:13px;"), 0, 1)

        self.profile_box = QComboBox()
        for p in self._profiles:
            self.profile_box.addItem(p.name)
        self.profile_box.currentIndexChanged.connect(self._load_profile_fields)
        self.add_profile_btn = QPushButton("+ New")
        self.add_profile_btn.setStyleSheet(_BTN_QSS)
        self.add_profile_btn.setCursor(Qt.PointingHandCursor)
        self.add_profile_btn.setToolTip("Add a new connection profile")
        self.add_profile_btn.clicked.connect(self._on_add_profile)
        self.delete_profile_btn = QPushButton("Delete")
        self.delete_profile_btn.setStyleSheet(_DANGER_OUTLINE_QSS)
        self.delete_profile_btn.setCursor(Qt.PointingHandCursor)
        self.delete_profile_btn.setToolTip("Delete the selected connection profile")
        self.delete_profile_btn.setEnabled(len(self._profiles) > 1)
        self.delete_profile_btn.clicked.connect(self._on_delete_profile)

        prof_pick_row = QHBoxLayout()
        prof_pick_row.setSpacing(6)
        prof_pick_row.addWidget(self.profile_box, 1)
        prof_pick_row.addWidget(self.add_profile_btn, 0)
        prof_pick_row.addWidget(self.delete_profile_btn, 0)

        self.nn_container_edit = QLineEdit("namenode")
        self.nn_container_edit.editingFinished.connect(self._auto_save_profile_and_settings)
        g.addLayout(prof_pick_row, 1, 0)
        g.addWidget(self.nn_container_edit, 1, 1)

        g.addWidget(_lbl("<b>Host</b>", "color:#e8eaed;font-size:13px;"), 2, 0)
        ports_lbl = QHBoxLayout()
        ports_lbl.addWidget(_lbl("<b>WebHDFS port</b>", "color:#e8eaed;font-size:13px;"), 1)
        ports_lbl.addWidget(_lbl("<b>HttpFS port</b>", "color:#e8eaed;font-size:13px;"), 1)
        g.addLayout(ports_lbl, 2, 1)

        self.host_edit = QLineEdit("localhost")
        self.host_edit.textChanged.connect(self._validate_endpoint)
        self.host_edit.editingFinished.connect(self._auto_save_profile_and_settings)
        ports_row = QHBoxLayout()
        ports_row.setSpacing(8)
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.valueChanged.connect(self._validate_endpoint)
        self.port_spin.editingFinished.connect(self._auto_save_profile_and_settings)
        self.httpfs_spin = QSpinBox()
        self.httpfs_spin.setRange(1, 65535)
        self.httpfs_spin.valueChanged.connect(self._validate_endpoint)
        self.httpfs_spin.editingFinished.connect(self._auto_save_profile_and_settings)
        ports_row.addWidget(self.port_spin, 1)
        ports_row.addWidget(self.httpfs_spin, 1)
        g.addWidget(self.host_edit, 3, 0)
        g.addLayout(ports_row, 3, 1)

        self.endpoint_hint_lbl = _lbl("Endpoint: http://localhost:9870 · HttpFS: http://localhost:14000", "color:#9aa3af;font-size:12px;")
        g.addWidget(self.endpoint_hint_lbl, 4, 0, 1, 2)
        lay.addLayout(g)

        self.transport_box = self._add_seg_row(
            lay, "Transport", "Auto prefers HttpFS (avoids DataNode hostname issues in Docker) and falls back to WebHDFS.",
            ["auto", "httpfs", "webhdfs"],
        )
        self.transport_box.changed.connect(lambda *_: self._auto_save_profile_and_settings())

        self.docker_cb = self._add_toggle_row(
            lay, "Enable local Docker integration", "Inspect local containers and enable Docker exec commands.", default=True,
        )
        self.docker_cb.toggled.connect(lambda _: self._auto_save_profile_and_settings())

        self.auto_discover_cb = self._add_toggle_row(
            lay, "Auto-detect & configure Docker containers",
            "Automatically discover NameNode, HttpFS, DataNodes, Spark, Kafka, Airflow, and Jupyter containers without manual edits.",
            default=True,
        )

        self.heartbeat_box = self._add_seg_row(
            lay, "Connection heartbeat", "How often the app checks whether the HDFS cluster is still reachable.",
            ["Off", "5 seconds", "10 seconds", "30 seconds"],
        )
        self.heartbeat_box.setCurrentIndex(1)

        lay.addWidget(_divider())
        det_hdr = QHBoxLayout()
        det_hdr.addWidget(_lbl("<b>Auto-detected containers</b>", "color:#e8eaed;font-size:13px;"))
        det_hdr.addStretch()
        self.auto_detect_btn = QPushButton("Auto-Detect Docker")
        self.auto_detect_btn.setStyleSheet(_BTN_QSS)
        self.auto_detect_btn.setCursor(Qt.PointingHandCursor)
        self.auto_detect_btn.setToolTip("Scan local Docker containers and auto-configure ports, DataNodes, and services")
        self.auto_detect_btn.clicked.connect(self.auto_detect_requested.emit)
        self.save_profile_btn = QPushButton("Save profile")
        set_role(self.save_profile_btn, "primary")
        self.save_profile_btn.clicked.connect(self._on_save_profile)
        det_hdr.addWidget(self.auto_detect_btn)
        det_hdr.addWidget(self.save_profile_btn)
        lay.addLayout(det_hdr)

        self.detected_table = QTableWidget(0, 4)
        self.detected_table.setHorizontalHeaderLabels(["Service", "Container", "Port / Mapping", "State"])
        self.detected_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.detected_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.detected_table.verticalHeader().setVisible(False)
        self.detected_table.setShowGrid(False)
        self.detected_table.setStyleSheet(_TABLE_QSS)
        self.detected_table.setMinimumHeight(135)
        self.detected_table.setMaximumHeight(210)
        dhdr = self.detected_table.horizontalHeader()
        dhdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        dhdr.setSectionResizeMode(1, QHeaderView.Stretch)
        dhdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        dhdr.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        lay.addWidget(self.detected_table)

        lay.addWidget(_divider())
        conn_row = QHBoxLayout()
        self.conn_status_lbl = _lbl("● Disconnected", "color:#9aa3af;font-size:13px;font-weight:600;")
        self.test_conn_btn = QPushButton("Test connection")
        self.test_conn_btn.setStyleSheet(_BTN_QSS)
        self.test_conn_btn.setCursor(Qt.PointingHandCursor)
        self.test_conn_btn.clicked.connect(self.test_connection_requested.emit)
        conn_row.addWidget(self.conn_status_lbl, 1)
        conn_row.addWidget(self.test_conn_btn, 0)
        lay.addLayout(conn_row)

    def _build_appearance_section(self):
        _, lay = self._make_section("appearance", "Appearance", "Make the app comfortable to read.")
        self.theme_seg = self._add_seg_row(
            lay, "Theme", "Only the dark theme is designed so far.", ["Dark", "Light (soon)"], disabled={"Light (soon)"},
        )
        self.density_seg = self._add_seg_row(
            lay, "Density", "Compact fits more rows in the file panes.", ["Comfortable", "Compact"],
        )
        self.text_size_seg = self._add_seg_row(
            lay, "Text size", "", ["Small", "Medium", "Large"],
        )
        self.text_size_seg.setCurrentIndex(1)
        self.show_hidden_cb = self._add_toggle_row(
            lay, "Show hidden files in the Host pane", "Files that start with a dot, such as .config.", default=False,
        )

    def _build_safety_section(self):
        _, lay = self._make_section("safety", "Commands and safety", "Guard rails for commands that change or delete data.")
        self.confirm_destructive_cb = self._add_toggle_row(
            lay, "Confirm destructive commands", "Show a warning prompt before deleting files or stopping containers.", default=True,
        )
        self.show_preview_cb = self._add_toggle_row(
            lay, "Show the command preview", "Display the equivalent CLI line next to every command form.", default=True,
        )
        self.root_warn_cb = self._add_toggle_row(
            lay, "Warn when running as root", "Show a notice in the status bar while connected as root.", default=True,
        )

        lay.addWidget(_divider())
        prow = QHBoxLayout()
        prow.setSpacing(16)
        pl = QVBoxLayout()
        pl.setSpacing(2)
        pl.addWidget(_lbl("<b>Protected paths</b>", "color:#e8eaed;font-size:13px;"))
        pl.addWidget(_lbl("Extra warnings before changing these locations.", "color:#9aa3af;font-size:12px;"))
        prow.addLayout(pl, 1)

        self.chips_box = QWidget()
        self.chips_box.setStyleSheet("background:transparent;border:none;")
        self.chips_lay = QHBoxLayout(self.chips_box)
        self.chips_lay.setContentsMargins(0, 0, 0, 0)
        self.chips_lay.setSpacing(6)
        prow.addWidget(self.chips_box, 0, Qt.AlignVCenter)
        lay.addLayout(prow)
        self._render_protected_chips()

    def _build_dashboard_section(self):
        _, lay = self._make_section("dashboard", "Dashboard & paths", "What the dashboards show, refresh intervals, and local folders.")
        self.auto_refresh_box = self._add_seg_row(
            lay, "Auto-refresh", "Slower intervals reduce load on the cluster.",
            ["Auto: Off", "Auto: 5s", "Auto: 15s", "Auto: 30s"],
        )

        lay.addWidget(_divider())
        st_row = QHBoxLayout()
        stl = QVBoxLayout()
        stl.setSpacing(2)
        stl.addWidget(_lbl("<b>Startup tab</b>", "color:#e8eaed;font-size:13px;"))
        stl.addWidget(_lbl("Which tab opens automatically when you launch the app.", "color:#9aa3af;font-size:12px;"))
        self.startup_tab_box = QComboBox()
        self.startup_tab_box.addItems(["Workspace", "Dashboard Conc", "Full Dash", "Docker", "MemoDirectory"])
        self.startup_tab_box.setMinimumWidth(180)
        self.startup_tab_box.currentIndexChanged.connect(lambda _: self._auto_save())
        st_row.addLayout(stl, 1)
        st_row.addWidget(self.startup_tab_box, 0, Qt.AlignVCenter)
        lay.addLayout(st_row)

        lay.addWidget(_divider())
        g = QGridLayout()
        g.setHorizontalSpacing(8)
        g.setVerticalSpacing(8)
        self.compose_edit = QLineEdit()
        self.compose_edit.setPlaceholderText("Path to docker-compose.yml…")
        self.compose_edit.editingFinished.connect(self._auto_save)
        comp_browse = QPushButton("Browse…")
        comp_browse.setStyleSheet(_BTN_QSS)
        comp_browse.clicked.connect(self._browse_compose)

        self.memo_path_edit = QLineEdit(self._memo_dir)
        self.memo_path_edit.setReadOnly(True)
        open_memo = QPushButton("Open folder")
        open_memo.setStyleSheet(_BTN_QSS)
        open_memo.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self._memo_dir)))

        self.log_path_edit = QLineEdit(self._log_path)
        self.log_path_edit.setReadOnly(True)
        open_log = QPushButton("Open folder")
        open_log.setStyleSheet(_BTN_QSS)
        open_log.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self._log_path))))

        g.addWidget(_lbl("<b>Compose file</b>", "color:#e8eaed;font-size:13px;"), 0, 0)
        g.addWidget(self.compose_edit, 0, 1)
        g.addWidget(comp_browse, 0, 2)
        g.addWidget(_lbl("<b>MemoDirectory</b>", "color:#e8eaed;font-size:13px;"), 1, 0)
        g.addWidget(self.memo_path_edit, 1, 1)
        g.addWidget(open_memo, 1, 2)
        g.addWidget(_lbl("<b>Log file</b>", "color:#e8eaed;font-size:13px;"), 2, 0)
        g.addWidget(self.log_path_edit, 2, 1)
        g.addWidget(open_log, 2, 2)
        g.setColumnStretch(1, 1)
        lay.addLayout(g)

    def _build_notifications_section(self):
        _, lay = self._make_section("notifications", "Notifications", "Choose what you want to hear about.")
        self.notif_cmd_cb = self._add_toggle_row(
            lay, "Command finished", "Log and highlight when a long-running command completes or fails.", default=True,
        )
        self.notif_xfer_cb = self._add_toggle_row(
            lay, "Transfer finished", "Log and record when an upload or download completes.", default=True,
        )
        self.notif_down_cb = self._add_toggle_row(
            lay, "Service goes down", "Show an alert banner when HDFS or a container disconnects.", default=True,
        )

    def _build_shortcuts_section(self):
        _, lay = self._make_section("shortcuts", "Keyboard shortcuts", "Defaults. Custom shortcuts are not set.")
        shortcuts = [
            ("Command palette", "Ctrl + K"),
            ("Terminal", "Ctrl + T"),
            ("Run command", "Ctrl + Enter"),
            ("Focus path bar", "Ctrl + L"),
            ("Preview selected file", "Space"),
            ("Refresh HDFS tree", "F5"),
            ("Rename", "F2"),
            ("Delete", "Del"),
        ]
        for name, keys in shortcuts:
            lay.addWidget(_divider())
            row = QHBoxLayout()
            row.addWidget(_lbl(name, "color:#e8eaed;font-size:13px;"), 1)
            kbd = QLabel(keys)
            kbd.setStyleSheet(_KBD_QSS)
            row.addWidget(kbd, 0)
            lay.addLayout(row)

    # -- navigation & visual helpers ------------------------------------------
    def _set_active_nav(self, active_key: str):
        for key, btn in self._nav_buttons.items():
            if key == active_key:
                btn.setStyleSheet(
                    "QPushButton{background:#1d2026;color:#e8eaed;border:none;border-left:3px solid #4f8cff;"
                    "border-radius:6px;padding:10px 14px;text-align:left;font-weight:600;}"
                )
            else:
                btn.setStyleSheet(
                    "QPushButton{background:transparent;color:#9aa3af;border:none;border-left:3px solid transparent;"
                    "border-radius:6px;padding:10px 14px;text-align:left;font-weight:500;}"
                    "QPushButton:hover{color:#e8eaed;background:#181b20;}"
                )

    def _scroll_to_section(self, key: str):
        self._set_active_nav(key)
        sec = self._sections.get(key)
        if sec is not None:
            self.scroll.verticalScrollBar().setValue(max(0, sec.y() - 12))

    def _update_avatar(self, text: str):
        words = [w for w in (text or "").strip().split() if w]
        initials = ("".join(w[0] for w in words[:2]) if words else "?").upper()
        self.avatar_lbl.setText(initials)

    def _on_user_text_changed(self, text: str):
        self.root_warn_lbl.setVisible((text or "").strip() == "root")

    def _validate_endpoint(self, *_):
        host = self.host_edit.text().strip()
        web_url = f"http://{host}:{self.port_spin.value()}"
        httpfs_url = f"http://{host}:{self.httpfs_spin.value()}"
        ok = bool(host) and bool(_URL_RE.match(web_url))
        if ok:
            self.endpoint_hint_lbl.setText(f"WebHDFS: {web_url}  ·  HttpFS: {httpfs_url}")
            self.endpoint_hint_lbl.setStyleSheet("color:#9aa3af;font-size:12px;background:transparent;border:none;")
        else:
            self.endpoint_hint_lbl.setText("Enter a valid hostname or IP address (for example localhost).")
            self.endpoint_hint_lbl.setStyleSheet("color:#f87171;font-size:12px;background:transparent;border:none;")
            self.status_lbl.setText("● Not saved: fix the host address")
            self.status_lbl.setStyleSheet("color:#fbbf24;font-size:13px;background:transparent;border:none;")

    def _render_protected_chips(self):
        while self.chips_lay.count():
            it = self.chips_lay.takeAt(0)
            w = it.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        for path in self._protected_paths:
            if path == "/":
                chip = QLabel("/")
                chip.setStyleSheet(_CHIP_QSS)
                chip.setToolTip("Root path / is always protected")
                self.chips_lay.addWidget(chip)
            else:
                btn = QPushButton(f"{path}  ×")
                btn.setCursor(Qt.PointingHandCursor)
                btn.setToolTip(f"Click to remove {path} from protected paths")
                btn.setStyleSheet(
                    "QPushButton{background:#14161a;color:#e8eaed;border:1px solid #3a414d;border-radius:12px;"
                    "padding:4px 12px;font-family:Consolas,monospace;font-size:12px;}"
                    "QPushButton:hover{border-color:#ef4444;color:#fca5a5;}"
                )
                btn.clicked.connect(lambda _=False, p=path: self.remove_protected_path(p))
                self.chips_lay.addWidget(btn)
        add_btn = QPushButton("Add path")
        add_btn.setStyleSheet(_BTN_QSS)
        add_btn.setCursor(Qt.PointingHandCursor)
        add_btn.clicked.connect(self._on_add_protected_path)
        self.chips_lay.addWidget(add_btn)

    def set_protected_paths(self, paths: list[str]):
        cleaned = ["/"] + sorted({("/" + p.strip().lstrip("/")) for p in (paths or []) if p and p.strip() and p.strip() != "/"})
        self._protected_paths = cleaned
        self._render_protected_chips()

    def remove_protected_path(self, path: str):
        if path == "/" or path not in self._protected_paths:
            return
        self._protected_paths.remove(path)
        self._render_protected_chips()
        self.protected_paths_changed.emit(list(self._protected_paths))
        self._mark_saved("Saved just now")

    def _on_add_protected_path(self):
        path, ok = QInputDialog.getText(self, "Add protected path", "HDFS path to protect (e.g. /data):")
        if ok and path.strip():
            norm = "/" + path.strip().lstrip("/")
            if norm not in self._protected_paths:
                self._protected_paths.append(norm)
                self._render_protected_chips()
                self.protected_paths_changed.emit(list(self._protected_paths))
                self._mark_saved("Saved just now")

    def _rebuild_profile_combo(self, select_idx: int):
        prev = self._syncing
        self._syncing = True
        try:
            self.profile_box.clear()
            for p in self._profiles:
                self.profile_box.addItem(p.name)
            idx = max(0, min(select_idx, len(self._profiles) - 1))
            self.profile_box.setCurrentIndex(idx)
            self.delete_profile_btn.setEnabled(len(self._profiles) > 1)
        finally:
            self._syncing = prev
        self._load_profile_fields(self.profile_box.currentIndex())

    def _on_add_profile(self):
        name, ok = QInputDialog.getText(self, "New profile", "Profile name (e.g. staging-cluster):")
        if not ok or not name.strip():
            return
        clean = name.strip()
        if any(p.name == clean for p in self._profiles):
            self.status_lbl.setText(f"● Profile '{clean}' already exists")
            self.status_lbl.setStyleSheet("color:#fbbf24;font-size:13px;background:transparent;border:none;")
            return
        cur = self._profiles[self.profile_box.currentIndex()] if self._profiles else Profile()
        new_p = Profile(
            name=clean, host=cur.host, port=cur.port, httpfs_port=cur.httpfs_port,
            user=cur.user, transport=cur.transport, docker=cur.docker,
            namenode_container=cur.namenode_container, host_map=dict(cur.host_map),
        )
        self._profiles.append(new_p)
        new_idx = len(self._profiles) - 1
        self._rebuild_profile_combo(new_idx)
        self.profiles_list_changed.emit(new_idx)
        self._mark_saved(f"Created profile '{clean}'")

    def _on_delete_profile(self):
        if len(self._profiles) <= 1:
            return
        idx = self.profile_box.currentIndex()
        pname = self._profiles[idx].name
        r = QMessageBox.warning(
            self, "Delete profile?",
            f"Delete connection profile '{pname}'?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if r != QMessageBox.Yes:
            return
        del self._profiles[idx]
        next_idx = max(0, idx - 1)
        self._rebuild_profile_combo(next_idx)
        self.profiles_list_changed.emit(next_idx)
        self._mark_saved(f"Deleted profile '{pname}'")

    def _on_clear_history(self):
        r = QMessageBox.warning(
            self, "Clear command history",
            "Clear all recent commands stored on this computer?\nThis cannot be undone.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if r == QMessageBox.Yes:
            self.clear_history_requested.emit()
            self._mark_saved("Command history cleared")

    def _mark_saved(self, text: str = "Saved just now"):
        self.status_lbl.setText(f"● {text}")
        self.status_lbl.setStyleSheet("color:#34d399;font-size:13px;background:transparent;border:none;")

    # -- state sync & persistence ---------------------------------------------
    def set_connection_status(self, connected: bool, user: str = "", transport: str = ""):
        if connected:
            self.conn_status_lbl.setText(f"● Connected · {user} · {transport}")
            self.conn_status_lbl.setStyleSheet("color:#34d399;font-size:13px;font-weight:600;background:transparent;border:none;")
        else:
            self.conn_status_lbl.setText("● Disconnected")
            self.conn_status_lbl.setStyleSheet("color:#9aa3af;font-size:13px;font-weight:600;background:transparent;border:none;")

    def sync_from_state(self, profile_idx: int, heartbeat_ms: int, auto_refresh_idx: int,
                        startup_tab: str, compose_file: str, show_hidden: bool,
                        auto_discover: bool = True, extra: dict | None = None):
        self._syncing = True
        try:
            if self.profile_box.count() != len(self._profiles):
                self._rebuild_profile_combo(profile_idx)
            elif 0 <= profile_idx < self.profile_box.count():
                self.profile_box.setCurrentIndex(profile_idx)
            self.delete_profile_btn.setEnabled(len(self._profiles) > 1)
            self._load_profile_fields(self.profile_box.currentIndex())
            hb_map = {0: 0, 5_000: 1, 10_000: 2, 30_000: 3}
            self.heartbeat_box.setCurrentIndex(hb_map.get(heartbeat_ms, 1))
            self.auto_refresh_box.setCurrentIndex(auto_refresh_idx)
            if (idx := self.startup_tab_box.findText(startup_tab)) >= 0:
                self.startup_tab_box.setCurrentIndex(idx)
            self.compose_edit.setText(compose_file or "")
            self.show_hidden_cb.setChecked(bool(show_hidden))
            self.auto_discover_cb.setChecked(bool(auto_discover))
            if extra:
                if "display_name" in extra:
                    self.display_name_edit.setText(extra["display_name"] or "HDFS User")
                if "start_dir" in extra:
                    self.start_dir_edit.setText(extra["start_dir"] or "/")
                if "density" in extra:
                    self.density_seg.setCurrentText(extra["density"])
                if "text_size" in extra:
                    self.text_size_seg.setCurrentText(extra["text_size"])
                if "root_warn" in extra:
                    self.root_warn_cb.setChecked(bool(extra["root_warn"]))
                if "confirm_destructive" in extra:
                    self.confirm_destructive_cb.setChecked(bool(extra["confirm_destructive"]))
                if "show_preview" in extra:
                    self.show_preview_cb.setChecked(bool(extra["show_preview"]))
                if "notif_cmd" in extra:
                    self.notif_cmd_cb.setChecked(bool(extra["notif_cmd"]))
                if "notif_xfer" in extra:
                    self.notif_xfer_cb.setChecked(bool(extra["notif_xfer"]))
                if "notif_down" in extra:
                    self.notif_down_cb.setChecked(bool(extra["notif_down"]))
        finally:
            self._syncing = False

    def _load_profile_fields(self, idx: int):
        if not (0 <= idx < len(self._profiles)):
            return
        prev = self._syncing
        self._syncing = True
        try:
            p = self._profiles[idx]
            self.host_edit.setText(p.host)
            self.port_spin.setValue(int(p.port))
            self.httpfs_spin.setValue(int(p.httpfs_port))
            self.user_edit.setText(p.user)
            self.transport_box.setCurrentText(p.transport)
            self.docker_cb.setChecked(bool(p.docker))
            self.nn_container_edit.setText(p.namenode_container)
            self._validate_endpoint()
            self._render_detected_table(p)
        finally:
            self._syncing = prev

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
            self._auto_save()

    def _heartbeat_ms(self) -> int:
        return {0: 0, 1: 5_000, 2: 10_000, 3: 30_000}.get(self.heartbeat_box.currentIndex(), 5_000)

    def _collect_payload(self) -> dict:
        return {
            "heartbeat_ms": self._heartbeat_ms(),
            "auto_refresh_idx": self.auto_refresh_box.currentIndex(),
            "startup_tab": self.startup_tab_box.currentText(),
            "compose_file": self.compose_edit.text().strip(),
            "show_hidden": self.show_hidden_cb.isChecked(),
            "auto_discover": self.auto_discover_cb.isChecked(),
            "display_name": self.display_name_edit.text().strip() or "HDFS User",
            "start_dir": self.start_dir_edit.text().strip() or "/",
            "density": self.density_seg.currentText(),
            "text_size": self.text_size_seg.currentText(),
            "root_warn": self.root_warn_cb.isChecked(),
            "confirm_destructive": self.confirm_destructive_cb.isChecked(),
            "show_preview": self.show_preview_cb.isChecked(),
            "notif_cmd": self.notif_cmd_cb.isChecked(),
            "notif_xfer": self.notif_xfer_cb.isChecked(),
            "notif_down": self.notif_down_cb.isChecked(),
        }

    def _auto_save(self):
        if self._syncing:
            return
        self.settings_applied.emit(self._collect_payload())
        self._mark_saved("Saved just now")

    def _auto_save_profile_and_settings(self):
        if self._syncing:
            return
        self._on_save_profile()
        self._auto_save()

    def _on_save_profile(self):
        if not self.host_edit.text().strip():
            self._validate_endpoint()
            return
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
        self._mark_saved(f"Saved profile '{self.profile_box.currentText()}'")

    def _on_apply(self):
        self._on_save_profile()
        self.settings_applied.emit(self._collect_payload())
        self._mark_saved("All changes saved")

    def _on_reset_clicked(self):
        r = QMessageBox.warning(
            self, "Reset all settings?",
            "Theme, density, safety options, notifications, refresh interval and your user details "
            "return to their defaults. Your connection profiles and command history are kept.",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if r == QMessageBox.Yes:
            self.reset_defaults()

    def reset_defaults(self):
        self._syncing = True
        try:
            self.display_name_edit.setText("HDFS User")
            self.start_dir_edit.setText("/")
            self.heartbeat_box.setCurrentIndex(1)
            self.auto_refresh_box.setCurrentIndex(0)
            self.startup_tab_box.setCurrentIndex(0)
            self.density_seg.setCurrentIndex(0)
            self.text_size_seg.setCurrentIndex(1)
            self.show_hidden_cb.setChecked(False)
            self.auto_discover_cb.setChecked(True)
            self.confirm_destructive_cb.setChecked(True)
            self.show_preview_cb.setChecked(True)
            self.root_warn_cb.setChecked(True)
            self.notif_cmd_cb.setChecked(True)
            self.notif_xfer_cb.setChecked(True)
            self.notif_down_cb.setChecked(True)
        finally:
            self._syncing = False
        self.reset_requested.emit()
        self._mark_saved("Settings reset to defaults")
