"""Dynamic command forms, 3x3 permission grid, and Ctrl+K command palette."""
import posixpath

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut, QTextCursor, QTextOption
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFormLayout,
                               QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPlainTextEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget)

from ..commands import Command, format_command_reference, validate_params
from ..ecosystem import ALL_BY_ID, ALL_COMMANDS, TOOLS, categories_for_tool, commands_for_tool
from .widgets import set_role

_RISK_STYLES = {
    "safe": "background:#1e3a2f;color:#7ee2a8;border:1px solid #356e52;padding:2px 6px;border-radius:3px;",
    "caution": "background:#3f3216;color:#ffd26a;border:1px solid #8a6a1f;padding:2px 6px;border-radius:3px;",
    "destructive": "background:#471d22;color:#ff8f99;border:1px solid #9e3340;padding:2px 6px;border-radius:3px;",
}


class PermWidget(QWidget):
    """3x3 UNIX permission checkbox grid synced bidirectionally with an octal text box."""

    changed = Signal()

    def __init__(self, default="755"):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(2)
        for col, h in enumerate(("R", "W", "X"), start=1):
            lbl = QLabel(h)
            lbl.setAlignment(Qt.AlignCenter)
            grid.addWidget(lbl, 0, col)
        self._boxes = []
        for row, who in enumerate(("Owner", "Group", "Others"), start=1):
            grid.addWidget(QLabel(who), row, 0)
            row_boxes = []
            for col in range(3):
                cb = QCheckBox()
                cb.setAccessibleName(f"{who} {('Read', 'Write', 'Execute')[col]}")
                cb.stateChanged.connect(self._from_boxes)
                grid.addWidget(cb, row, col + 1, Qt.AlignCenter)
                row_boxes.append(cb)
            self._boxes.append(row_boxes)
        lay.addLayout(grid)

        self.octal_edit = QLineEdit()
        self.octal_edit.setMaximumWidth(60)
        self.octal_edit.setPlaceholderText("755")
        self.octal_edit.setAccessibleName("Octal permissions")
        self.octal_edit.textEdited.connect(self._from_text)
        lay.addWidget(self.octal_edit)
        lay.addStretch()
        self.set_value(default)

    def value(self) -> str:
        return self.octal_edit.text().strip()

    def set_value(self, octal: str):
        s = str(octal or "755").strip()
        self.octal_edit.blockSignals(True)
        self.octal_edit.setText(s)
        self.octal_edit.blockSignals(False)
        self._sync_boxes(s)

    def _sync_boxes(self, octal: str):
        digits = octal[-3:] if len(octal) >= 3 else ""
        if len(digits) == 3 and all(c in "01234567" for c in digits):
            for r, ch in enumerate(digits):
                val = int(ch)
                for c, bit in enumerate((4, 2, 1)):
                    cb = self._boxes[r][c]
                    cb.blockSignals(True)
                    cb.setChecked(bool(val & bit))
                    cb.blockSignals(False)

    def _from_boxes(self):
        digits = []
        for row in self._boxes:
            val = (4 if row[0].isChecked() else 0) + (2 if row[1].isChecked() else 0) + (1 if row[2].isChecked() else 0)
            digits.append(str(val))
        prefix = self.octal_edit.text().strip()
        out = (prefix[0] if len(prefix) == 4 and prefix[0] in "01234567" else "") + "".join(digits)
        self.octal_edit.blockSignals(True)
        self.octal_edit.setText(out)
        self.octal_edit.blockSignals(False)
        self.changed.emit()

    def _from_text(self, text):
        self._sync_boxes(text.strip())
        self.changed.emit()


class CommandPalette(QDialog):
    """Fuzzy/token search dialog (Ctrl+K) to jump straight to any command."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Command Palette")
        self.resize(560, 380)
        self._chosen: Command | None = None

        lay = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Type a command name, action, or keyword (e.g. chmod, disk, checksum)...")
        self.search.textChanged.connect(self.filter_commands)
        lay.addWidget(self.search)

        self.list = QListWidget()
        self.list.itemActivated.connect(lambda _: self._accept_current())
        lay.addWidget(self.list)

        hint = QLabel("Enter to select · Esc to close")
        hint.setStyleSheet("color:#9aa0a6;font-size:11px")
        lay.addWidget(hint)

        self.search.installEventFilter(self)
        self.filter_commands("")

    def eventFilter(self, obj, event):
        if obj is self.search and event.type() == event.Type.KeyPress:
            if event.key() == Qt.Key_Down:
                row = min(self.list.currentRow() + 1, self.list.count() - 1)
                self.list.setCurrentRow(max(0, row))
                return True
            if event.key() == Qt.Key_Up:
                self.list.setCurrentRow(max(0, self.list.currentRow() - 1))
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                self._accept_current()
                return True
        return super().eventFilter(obj, event)

    def filter_commands(self, query: str):
        tokens = [t for t in query.lower().split() if t]
        self.list.clear()
        for cmd in ALL_COMMANDS:
            hay = f"{cmd.tool} {cmd.id} {cmd.label} {cmd.category} {cmd.description}".lower()
            if all(t in hay for t in tokens):
                it = QListWidgetItem(f"[{cmd.tool} · {cmd.category}] {cmd.label} ({cmd.id}) — {cmd.description}")
                it.setData(Qt.UserRole, cmd)
                self.list.addItem(it)
        if self.list.count():
            self.list.setCurrentRow(0)

    def _accept_current(self):
        it = self.list.currentItem()
        if it is not None:
            self._chosen = it.data(Qt.UserRole)
            self.accept()

    def selected_command(self) -> Command | None:
        return self._chosen


class _CliPreviewEdit(QPlainTextEdit):
    """Multi-line wrapping, editable CLI preview with QLineEdit-compatible text()/setText()."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWordWrapMode(QTextOption.WrapAtWordBoundaryOrAnywhere)
        self.setMinimumHeight(56)
        self.setMaximumHeight(88)
        self.setAccessibleName("Equivalent CLI command")
        self.setToolTip("Full CLI command (wraps from first to last character — editable before Copy CLI)")
        self.setStyleSheet("font-family:Consolas,monospace;background:#1e1e1e;color:#dcdcdc;padding:4px;")

    def text(self) -> str:
        return self.toPlainText().strip()

    def setText(self, value: str):
        self.setPlainText(value or "")

    def cursorPosition(self) -> int:
        return self.textCursor().position()

    def setCursorPosition(self, pos: int):
        cur = self.textCursor()
        cur.setPosition(max(0, min(pos, len(self.toPlainText()))))
        self.setTextCursor(cur)


class _HdfsBrowseDialog(QDialog):
    """Lightweight HDFS path browser (live via fs.ls when connected, or known paths offline)."""

    def __init__(self, start_path: str = "/", fs_provider=None, known_paths_provider=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Browse HDFS Location")
        self.resize(520, 400)
        self._fs_provider = fs_provider or (lambda: None)
        self._known_paths = known_paths_provider or (lambda: [])
        self._selected = "/" + (start_path or "/").strip().lstrip("/")

        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.path_edit = QLineEdit(self._selected)
        self.path_edit.returnPressed.connect(lambda: self._load_dir(self.path_edit.text().strip() or "/"))
        up_btn = QPushButton("Up")
        up_btn.clicked.connect(self._go_up)
        go_btn = QPushButton("Open")
        go_btn.clicked.connect(lambda: self._load_dir(self.path_edit.text().strip() or "/"))
        for w in (self.path_edit, up_btn, go_btn):
            top.addWidget(w, 1 if w is self.path_edit else 0)
        lay.addLayout(top)

        self.info_lbl = QLabel("")
        self.info_lbl.setStyleSheet("color:#9aa3af;font-size:11px;")
        lay.addWidget(self.info_lbl)

        self.list_w = QListWidget()
        self.list_w.itemClicked.connect(self._on_clicked)
        self.list_w.itemDoubleClicked.connect(self._on_double_clicked)
        lay.addWidget(self.list_w, 1)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._accept_selected)
        btns.rejected.connect(self.reject)
        lay.addWidget(btns)

        self._load_dir(self._selected)

    def _go_up(self):
        cur = "/" + self.path_edit.text().strip().lstrip("/")
        parent = posixpath.dirname(cur.rstrip("/")) or "/"
        self._load_dir(parent)

    def _load_dir(self, path: str):
        norm = "/" + (path or "/").strip().lstrip("/")
        self.path_edit.setText(norm)
        self.list_w.clear()
        fs = self._fs_provider()
        if fs is not None:
            try:
                entries = fs.ls(norm)
                self.info_lbl.setText(f"Live HDFS · {len(entries)} item(s) in {norm} (double-click folder to open)")
                for st in sorted(entries, key=lambda s: (not s.is_dir, s.name.lower())):
                    tag = "[DIR] " if st.is_dir else "[FILE]"
                    it = QListWidgetItem(f"{tag}  {st.name}")
                    it.setData(Qt.UserRole, (st.path, bool(st.is_dir)))
                    self.list_w.addItem(it)
                return
            except Exception:
                # If start_path is a file or doesn't exist yet (e.g. /output), browse its parent folder
                parent = posixpath.dirname(norm.rstrip("/")) or "/"
                if parent != norm:
                    try:
                        entries = fs.ls(parent)
                        self.info_lbl.setText(f"Showing parent {parent} ({norm} not created yet)")
                        for st in sorted(entries, key=lambda s: (not s.is_dir, s.name.lower())):
                            tag = "[DIR] " if st.is_dir else "[FILE]"
                            it = QListWidgetItem(f"{tag}  {st.name}")
                            it.setData(Qt.UserRole, (st.path, bool(st.is_dir)))
                            self.list_w.addItem(it)
                        return
                    except Exception:
                        pass
        # Offline / fallback suggestions
        known = sorted(set(["/", "/user", "/user/root", "/input", "/output", "/tmp", *self._known_paths()]))
        self.info_lbl.setText("Not connected to HDFS — choose a known path or type any HDFS path above")
        for p in known:
            it = QListWidgetItem(f"[PATH]  {p}")
            it.setData(Qt.UserRole, (p, False))
            self.list_w.addItem(it)

    def _on_clicked(self, item: QListWidgetItem):
        data = item.data(Qt.UserRole)
        if data:
            self.path_edit.setText(data[0])

    def _on_double_clicked(self, item: QListWidgetItem):
        data = item.data(Qt.UserRole)
        if not data:
            return
        path, is_dir = data
        self.path_edit.setText(path)
        if is_dir:
            self._load_dir(path)
        else:
            self._accept_selected()

    def _accept_selected(self):
        self._selected = "/" + (self.path_edit.text().strip() or "/").lstrip("/")
        self.accept()

    def selected_path(self) -> str:
        return self._selected


class CommandPanel(QWidget):
    """Smart task-oriented form generated from the ecosystem command registry."""

    run_requested = Signal(object, dict)
    guide_requested = Signal(str)
    example_copied = Signal(str)
    tool_changed = Signal(str)
    send_to_terminal_requested = Signal(str)
    saved_commands_changed = Signal(list)

    def __init__(self, get_hdfs_path=None, get_local_path=None, fs_provider=None, known_hdfs_paths=None):
        super().__init__()
        self._get_hdfs_path = get_hdfs_path or (lambda: "/")
        self._get_local_path = get_local_path or (lambda: "")
        self._fs_provider = fs_provider or (lambda: None)
        self._known_hdfs_paths = known_hdfs_paths or (lambda: [])
        self._fields: dict[str, tuple] = {}
        self._dirty: set[str] = set()
        self._recent: list[str] = []
        self._saved: list[dict] = []
        self._active_saved_name: str = ""
        self._cmd: Command = ALL_COMMANDS[0]

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 0, 0, 0)

        header = QHBoxLayout()
        header.addWidget(QLabel("<b>Ecosystem Tool & Command</b>"))
        header.addStretch()
        self.risk_badge = QLabel("SAFE")
        header.addWidget(self.risk_badge)
        lay.addLayout(header)

        tool_row = QHBoxLayout()
        tool_row.addWidget(QLabel("Tool"))
        self.tool_box = QComboBox()
        self.tool_box.setAccessibleName("Hadoop ecosystem tool selector")
        self.tool_box.addItems(list(TOOLS))
        self.tool_box.currentIndexChanged.connect(self._on_tool_changed)
        self.recent_box = QComboBox()
        self.recent_box.setAccessibleName("Recent commands")
        self.recent_box.addItem("Recent…", "")
        self.recent_box.currentIndexChanged.connect(self._on_recent_picked)
        tool_row.addWidget(self.tool_box, 2)
        tool_row.addWidget(self.recent_box, 1)
        lay.addLayout(tool_row)

        saved_row = QHBoxLayout()
        saved_row.setContentsMargins(0, 0, 0, 0)
        saved_row.setSpacing(4)
        self.saved_box = QComboBox()
        self.saved_box.setAccessibleName("Saved custom commands")
        self.saved_box.addItem("Saved…", "")
        self.saved_box.currentIndexChanged.connect(self._on_saved_picked)
        self.save_cmd_btn = QPushButton("★ Save")
        self.save_cmd_btn.setToolTip("Save current customized command & criteria as a reusable favorite")
        self.save_cmd_btn.clicked.connect(lambda: self.save_current_command())
        self.del_saved_btn = QPushButton("✕")
        self.del_saved_btn.setMaximumWidth(28)
        self.del_saved_btn.setEnabled(False)
        self.del_saved_btn.setToolTip("Delete a saved favorite command")
        self.del_saved_btn.clicked.connect(lambda: self.delete_saved_command())
        saved_row.addWidget(self.saved_box, 1)
        saved_row.addWidget(self.save_cmd_btn)
        saved_row.addWidget(self.del_saved_btn)
        lay.addLayout(saved_row)

        self.cmd_filter = QLineEdit()
        self.cmd_filter.setPlaceholderText("Filter commands…")
        self.cmd_filter.setAccessibleName("Filter commands")
        self.cmd_filter.textChanged.connect(self._reload_commands)
        lay.addWidget(self.cmd_filter)

        pick = QHBoxLayout()
        self.cat_box = QComboBox()
        self.cat_box.currentIndexChanged.connect(self._reload_commands)
        self.cmd_box = QComboBox()
        self.cmd_box.currentIndexChanged.connect(self._on_command_changed)
        pick.addWidget(self.cat_box, 1)
        pick.addWidget(self.cmd_box, 2)
        lay.addLayout(pick)

        self.desc_label = QLabel()
        self.desc_label.setWordWrap(True)
        self.desc_label.setStyleSheet("color:#b8bec6")
        lay.addWidget(self.desc_label)

        self.form_widget = QWidget()
        self.form = QFormLayout(self.form_widget)
        self.form.setContentsMargins(0, 4, 0, 4)
        lay.addWidget(self.form_widget)

        crit_row = QHBoxLayout()
        crit_row.setContentsMargins(0, 0, 0, 2)
        crit_lbl = QLabel("Custom criteria")
        crit_lbl.setStyleSheet("color:#9aa3af;")
        self.custom_criteria_edit = QLineEdit()
        self.custom_criteria_edit.setPlaceholderText("Optional extra flags/args (e.g. --outputformat=csv2, -D mapreduce.job.reduces=4)…")
        self.custom_criteria_edit.setAccessibleName("Custom command criteria")
        self.custom_criteria_edit.textChanged.connect(self._update_preview)
        crit_row.addWidget(crit_lbl)
        crit_row.addWidget(self.custom_criteria_edit, 1)
        lay.addLayout(crit_row)

        self.err_label = QLabel()
        self.err_label.setWordWrap(True)
        self.err_label.setStyleSheet("color:#ff8f99")
        self.err_label.hide()
        lay.addWidget(self.err_label)

        self.preview_row_widget = QWidget()
        cli_row = QHBoxLayout(self.preview_row_widget)
        cli_row.setContentsMargins(0, 0, 0, 0)
        cli_row.setAlignment(Qt.AlignTop)
        self.cli_preview = _CliPreviewEdit()
        self.copy_btn = QPushButton("Copy CLI")
        self.copy_btn.setToolTip("Copy full CLI command (including custom criteria or edits) to clipboard")
        self.copy_btn.clicked.connect(self._copy_cli)
        self.send_terminal_btn = QPushButton("→ Terminal")
        self.send_terminal_btn.setToolTip("Send & run this exact CLI command directly in the embedded Terminal")
        self.send_terminal_btn.clicked.connect(self._send_to_terminal)
        cli_btns = QVBoxLayout()
        cli_btns.setContentsMargins(0, 0, 0, 0)
        cli_btns.setSpacing(4)
        cli_btns.addWidget(self.copy_btn)
        cli_btns.addWidget(self.send_terminal_btn)
        cli_btns.addStretch()
        cli_row.addWidget(self.cli_preview, 1)
        cli_row.addLayout(cli_btns)
        lay.addWidget(self.preview_row_widget)

        self.guide_view = QPlainTextEdit()
        self.guide_view.setReadOnly(True)
        self.guide_view.setMaximumHeight(135)
        self.guide_view.setAccessibleName("Command reference guide")
        self.guide_view.setStyleSheet("font-family:Consolas,monospace;font-size:11px;background:#181a1d;color:#cfd4da")
        lay.addWidget(self.guide_view)

        actions = QHBoxLayout()
        self.guide_btn = QPushButton("Explain")
        self.guide_btn.setToolTip("Open full command reference in Output tab")
        self.guide_btn.clicked.connect(lambda: self.guide_requested.emit(self.guide_view.toPlainText()))
        self.example_btn = QPushButton("Use example")
        self.example_btn.setToolTip("Copy the practical example command to clipboard")
        self.example_btn.clicked.connect(self._copy_example)
        self.run_btn = QPushButton("Run command  Ctrl+Enter")
        self.run_btn.setToolTip("Execute command (Ctrl+Enter)")
        self.run_btn.setDefault(True)
        self.run_btn.clicked.connect(self._submit)
        actions.addWidget(self.guide_btn)
        actions.addWidget(self.example_btn)
        actions.addStretch()
        actions.addWidget(self.run_btn)
        lay.addLayout(actions)
        lay.addStretch()

        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._submit)
        self._on_tool_changed()

    def _on_recent_picked(self):
        cid = self.recent_box.currentData()
        if cid:
            self.select_command(cid)
            self.recent_box.blockSignals(True)
            self.recent_box.setCurrentIndex(0)
            self.recent_box.blockSignals(False)

    def _render_recent_box(self):
        self.recent_box.blockSignals(True)
        self.recent_box.clear()
        self.recent_box.addItem("Recent…", "")
        for cid in self._recent:
            c = ALL_BY_ID[cid]
            self.recent_box.addItem(f"[{c.tool}] {c.id}", cid)
        self.recent_box.blockSignals(False)

    def _render_saved_box(self):
        self.saved_box.blockSignals(True)
        self.saved_box.clear()
        self.saved_box.addItem(f"Saved… ({len(self._saved)})" if self._saved else "Saved…", "")
        for item in self._saved:
            name = item.get("name", "")
            tool = item.get("tool", "")
            self.saved_box.addItem(f"★ [{tool}] {name}" if tool else f"★ {name}", name)
        self.saved_box.blockSignals(False)
        self.del_saved_btn.setEnabled(bool(self._saved))

    def _on_saved_picked(self):
        name = self.saved_box.currentData()
        if name:
            self.apply_saved_command(name)
            self.saved_box.blockSignals(True)
            self.saved_box.setCurrentIndex(0)
            self.saved_box.blockSignals(False)

    def saved_commands(self) -> list[dict]:
        return [dict(item) for item in self._saved]

    def set_saved_commands(self, items: list[dict]):
        cleaned = []
        for it in items or []:
            if isinstance(it, dict) and str(it.get("name") or "").strip():
                cleaned.append({
                    "name": str(it["name"]).strip(),
                    "tool": str(it.get("tool") or ""),
                    "cmd_id": str(it.get("cmd_id") or ""),
                    "params": dict(it.get("params") or {}),
                    "criteria": str(it.get("criteria") or ""),
                    "cli": str(it.get("cli") or ""),
                })
        self._saved = cleaned[:50]
        self._render_saved_box()

    def save_current_command(self, name: str | None = None) -> dict | None:
        if name is None:
            default_lbl = f"{self._cmd.tool}: {self._cmd.id}"
            chosen, ok = QInputDialog.getText(self, "Save Favorite Command", "Favorite name:", text=default_lbl)
            if not ok or not chosen.strip():
                return None
            name = chosen.strip()
        else:
            name = str(name).strip()
            if not name:
                return None
        entry = {
            "name": name,
            "tool": self.current_tool(),
            "cmd_id": self._cmd.id,
            "params": self.current_values(),
            "criteria": self.custom_criteria_edit.text().strip(),
            "cli": self.cli_preview.text(),
        }
        self._saved = [it for it in self._saved if it["name"].lower() != name.lower()]
        self._saved.insert(0, entry)
        self._saved = self._saved[:50]
        self._active_saved_name = name
        self._render_saved_box()
        self.saved_commands_changed.emit(self.saved_commands())
        return entry

    def apply_saved_command(self, name: str) -> bool:
        target = next((it for it in self._saved if it["name"].lower() == str(name).strip().lower()), None)
        if not target:
            return False
        cid = target.get("cmd_id") or ""
        if cid in ALL_BY_ID:
            self.select_command(cid, target.get("params") or {})
        elif target.get("tool"):
            self.select_tool(target["tool"])
        self.custom_criteria_edit.blockSignals(True)
        self.custom_criteria_edit.setText(target.get("criteria") or "")
        self.custom_criteria_edit.blockSignals(False)
        self._update_preview()
        saved_cli = (target.get("cli") or "").strip()
        if saved_cli and saved_cli != self.cli_preview.text():
            self.cli_preview.setText(saved_cli)
            self.cli_preview.setCursorPosition(0)
        self._active_saved_name = target["name"]
        return True

    def delete_saved_command(self, name: str | None = None) -> bool:
        if not self._saved:
            return False
        if name is None:
            names = [it["name"] for it in self._saved]
            cur_idx = names.index(self._active_saved_name) if self._active_saved_name in names else 0
            chosen, ok = QInputDialog.getItem(self, "Delete Saved Command", "Remove favorite:", names, cur_idx, False)
            if not ok or not chosen:
                return False
            name = chosen
        before = len(self._saved)
        self._saved = [it for it in self._saved if it["name"].lower() != str(name).strip().lower()]
        if len(self._saved) == before:
            return False
        if self._active_saved_name.lower() == str(name).strip().lower():
            self._active_saved_name = ""
        self._render_saved_box()
        self.saved_commands_changed.emit(self.saved_commands())
        return True

    def recent_commands(self) -> list[str]:
        return list(self._recent)

    def set_recent_commands(self, ids: list[str]):
        self._recent = [cid for cid in ids if cid in ALL_BY_ID][:8]
        self._render_recent_box()

    def record_recent(self, cmd_id: str):
        if cmd_id not in ALL_BY_ID:
            return
        self._recent = [cmd_id] + [c for c in self._recent if c != cmd_id]
        self._recent = self._recent[:8]
        self._render_recent_box()

    def set_preview_visible(self, visible: bool):
        self.preview_row_widget.setVisible(bool(visible))

    def set_busy(self, busy: bool):
        self.run_btn.setEnabled(not busy)

    def _copy_example(self):
        ex = self._cmd.example or self.cli_preview.text()
        QApplication.clipboard().setText(ex)
        self.example_copied.emit(ex)

    def current_tool(self) -> str:
        return self.tool_box.currentText()

    def _on_tool_changed(self):
        tool = self.tool_box.currentText()
        self.cat_box.blockSignals(True)
        self.cat_box.clear()
        self.cat_box.addItems(["All", *categories_for_tool(tool)])
        self.cat_box.blockSignals(False)
        self._reload_commands()
        self.tool_changed.emit(tool)

    def _reload_commands(self):
        tool = self.tool_box.currentText()
        cat = self.cat_box.currentText()
        q = self.cmd_filter.text().strip().lower()
        tool_cmds = commands_for_tool(tool)
        items = tool_cmds if cat == "All" else [c for c in tool_cmds if c.category == cat]
        if q:
            items = [c for c in items if q in f"{c.id} {c.label} {c.description}".lower()]
        self.cmd_box.blockSignals(True)
        self.cmd_box.clear()
        for c in items:
            self.cmd_box.addItem(f"{c.label} ({c.id})", c.id)
        self.cmd_box.blockSignals(False)
        self._on_command_changed()

    def _on_command_changed(self):
        cid = self.cmd_box.currentData()
        if not cid or cid not in ALL_BY_ID:
            return
        self._cmd = ALL_BY_ID[cid]
        self._dirty.clear()
        self.custom_criteria_edit.blockSignals(True)
        self.custom_criteria_edit.clear()
        self.custom_criteria_edit.blockSignals(False)
        self.err_label.hide()
        self.desc_label.setText(self._cmd.description)
        self.risk_badge.setText(self._cmd.risk.upper())
        self.risk_badge.setStyleSheet(_RISK_STYLES.get(self._cmd.risk, ""))
        set_role(self.run_btn, {"safe": "primary", "caution": "caution", "destructive": "danger"}.get(self._cmd.risk, "primary"))
        self._rebuild_form()
        self._update_preview()

    def _rebuild_form(self):
        while self.form.rowCount():
            self.form.removeRow(0)
        self._fields.clear()
        for p in self._cmd.params:
            widget, getter, setter, focus_w = self._make_field(p)
            self._fields[p.name] = (p, getter, setter, focus_w)
            if p.kind == "bool":
                self.form.addRow("", widget)
            else:
                self.form.addRow(p.label, widget)

    def _make_field(self, p):
        if p.kind == "hdfs_path":
            row, edit = self._path_row(str(p.default or ""), p.name, is_local=False)
            return row, edit.text, edit.setText, edit
        if p.kind == "local_path":
            row, edit = self._path_row(str(p.default or ""), p.name, is_local=True)
            return row, edit.text, edit.setText, edit
        if p.kind == "perm":
            w = PermWidget(str(p.default or "755"))
            w.changed.connect(self._update_preview)
            return w, w.value, w.set_value, w.octal_edit
        if p.kind == "bool":
            cb = QCheckBox(p.label)
            cb.setChecked(bool(p.default))
            cb.stateChanged.connect(self._update_preview)
            return cb, cb.isChecked, lambda v: cb.setChecked(bool(v)), cb
        if p.kind == "int":
            sb = QSpinBox()
            sb.setRange(0, 2_000_000_000)
            sb.setValue(int(p.default or 0))
            sb.valueChanged.connect(self._update_preview)
            return sb, sb.value, lambda v: sb.setValue(int(v)), sb
        if p.kind == "choice":
            cb = QComboBox()
            cb.addItems(list(p.choices))
            if p.default in p.choices:
                cb.setCurrentText(str(p.default))
            cb.currentTextChanged.connect(self._update_preview)
            return cb, cb.currentText, lambda v: cb.setCurrentText(str(v)), cb
        edit = QLineEdit(str(p.default or ""))
        if p.help:
            edit.setPlaceholderText(p.help)
        edit.textChanged.connect(self._update_preview)
        return edit, edit.text, edit.setText, edit

    def _path_row(self, default, name, is_local):
        box = QWidget()
        h = QHBoxLayout(box)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(4)
        edit = QLineEdit(default)
        edit.textEdited.connect(lambda _: self._dirty.add(name))
        edit.textChanged.connect(self._update_preview)
        h.addWidget(edit, 1)
        browse = QPushButton("Browse…")
        browse.setToolTip("Browse host files" if is_local else "Browse HDFS folders and files")
        browse.clicked.connect(
            (lambda: self._browse_local(edit, name)) if is_local else (lambda: self._browse_hdfs(edit, name))
        )
        h.addWidget(browse)
        pick = QPushButton("Use sel")
        pick.setToolTip("Fill from current tree selection")
        pick.clicked.connect(lambda: self._fill_from_tree(edit, name, is_local))
        h.addWidget(pick)
        return box, edit

    def _browse_local(self, edit, name):
        if name.endswith("_dir"):
            path = QFileDialog.getExistingDirectory(self, "Select host directory")
        elif self._cmd.id == "get":
            path, _ = QFileDialog.getSaveFileName(self, "Save download as")
        else:
            path, _ = QFileDialog.getOpenFileName(self, "Select host file")
        if path:
            self._dirty.add(name)
            edit.setText(path)

    def _browse_hdfs(self, edit, name):
        start = edit.text().strip() or self._get_hdfs_path() or "/"
        dlg = _HdfsBrowseDialog(start, self._fs_provider, self._known_hdfs_paths, self)
        if dlg.exec() == QDialog.Accepted:
            self._dirty.add(name)
            edit.setText(dlg.selected_path())

    def _fill_from_tree(self, edit, name, is_local):
        val = self._get_local_path() if is_local else self._get_hdfs_path()
        if val:
            self._dirty.add(name)
            edit.setText(val)

    def sync_selection(self, hdfs_path: str | None, local_path: str | None):
        for name, (p, _, setter, _) in self._fields.items():
            if name in self._dirty:
                continue
            if p.kind == "hdfs_path" and hdfs_path and name in ("path", "remote", "src", "target", "input_path"):
                setter(hdfs_path)
            elif p.kind == "local_path" and local_path and name in ("local",) and self._cmd.id != "append":
                setter(local_path)
        self._update_preview()

    def current_values(self) -> dict:
        return {name: getter() for name, (_, getter, _, _) in self._fields.items()}

    def current_command(self) -> Command:
        return self._cmd

    def select_tool(self, tool: str):
        idx = self.tool_box.findText(tool)
        if idx >= 0:
            self.tool_box.setCurrentIndex(idx)

    def select_command(self, cmd_id: str, overrides: dict | None = None):
        if cmd_id not in ALL_BY_ID:
            return
        cmd = ALL_BY_ID[cmd_id]
        self.select_tool(cmd.tool)
        self.cat_box.setCurrentIndex(0)  # "All"
        idx = self.cmd_box.findData(cmd_id)
        if idx >= 0:
            self.cmd_box.setCurrentIndex(idx)
        for name, val in (overrides or {}).items():
            if name in self._fields:
                _, _, setter, _ = self._fields[name]
                self._dirty.add(name)
                setter(val)
        self._update_preview()
        if self._fields:
            first_focus = next(iter(self._fields.values()))[3]
            first_focus.setFocus()

    def _update_preview(self):
        vals = self.current_values()
        cli = self._cmd.to_cli(vals)
        extra = self.custom_criteria_edit.text().strip()
        if extra:
            cli = f"{cli} {extra}"
        self.cli_preview.setText(cli)
        self.cli_preview.setCursorPosition(0)
        ref = format_command_reference(self._cmd, vals)
        if extra:
            lines = ref.splitlines()
            if lines and lines[0].startswith("Full command:"):
                lines[0] = f"Full command:     {cli}"
                ref = "\n".join(lines)
        self.guide_view.setPlainText(ref)

    def _copy_cli(self):
        QApplication.clipboard().setText(self.cli_preview.text())

    def _send_to_terminal(self):
        cli = self.cli_preview.text()
        if cli:
            self.record_recent(self._cmd.id)
            self.send_to_terminal_requested.emit(cli)

    def _submit(self):
        vals = self.current_values()
        errs = validate_params(self._cmd, vals)
        if errs:
            self.err_label.setText("\n".join(errs))
            self.err_label.show()
            first_label = errs[0].split(":", 1)[0]
            for _, (p, _, _, focus_w) in self._fields.items():
                if p.label == first_label:
                    focus_w.setFocus()
                    break
            return
        self.err_label.hide()
        self.record_recent(self._cmd.id)
        self.run_requested.emit(self._cmd, vals)
