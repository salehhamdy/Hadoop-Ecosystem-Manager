"""Embedded interactive terminal widget for HDFS and container commands."""
import html
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from ..console import SHORT_COMMANDS

_COMPLETIONS = sorted(SHORT_COMMANDS | {"hdfs", "hadoop", "docker"})


class TerminalWidget(QWidget):
    command_submitted = Signal(str)

    def __init__(self, hdfs_paths_provider=None):
        super().__init__()
        self._hdfs_paths_provider = hdfs_paths_provider
        self._history: list[str] = []
        self._hist_idx: int = 0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setAccessibleName("Terminal output")
        self.output.setStyleSheet("background:#141414;color:#e6e6e6;font-family:Consolas,monospace")
        self.output.setPlainText("HDFS Terminal ready. Type 'help' for built-in commands, 'hdfs ...' for Hadoop CLI, or '!<cmd>' for container shell.")
        lay.addWidget(self.output, 1)

        row = QHBoxLayout()
        prompt = QLabel("hdfs>")
        prompt.setStyleSheet("font-family:Consolas,monospace;color:#7ee2a8;font-weight:bold")
        self.input = QLineEdit()
        self.input.setAccessibleName("Terminal command input")
        self.input.setStyleSheet("font-family:Consolas,monospace")
        self.input.setPlaceholderText("Type any command (e.g. ls /, du /user, hdfs dfs -df -h, !ls /etc/hadoop, help)…")
        self.input.returnPressed.connect(self._submit)
        self.input.installEventFilter(self)
        self.run_btn = QPushButton("Run")
        self.run_btn.clicked.connect(self._submit)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear)
        for w in (prompt, self.input, self.run_btn, self.clear_btn):
            row.addWidget(w)
        lay.addLayout(row)

    def eventFilter(self, obj, event):
        if obj is self.input and event.type() == event.Type.KeyPress:
            key = event.key()
            if key == Qt.Key_Up and self._history:
                self._hist_idx = max(0, self._hist_idx - 1)
                self.input.setText(self._history[self._hist_idx])
                return True
            if key == Qt.Key_Down and self._history:
                self._hist_idx = min(len(self._history), self._hist_idx + 1)
                self.input.setText(self._history[self._hist_idx] if self._hist_idx < len(self._history) else "")
                return True
            if key == Qt.Key_Tab:
                text = self.input.text()
                if " " not in text.lstrip():
                    prefix = text.strip().lower()
                    matches = [c for c in _COMPLETIONS if c.startswith(prefix)]
                    if len(matches) == 1:
                        self.input.setText(matches[0] + " ")
                    elif matches:
                        self.append_output("  ".join(matches))
                elif self._hdfs_paths_provider:
                    head, _, last = text.rpartition(" ")
                    matches = [p for p in self._hdfs_paths_provider() if p.startswith(last)]
                    if len(matches) == 1:
                        self.input.setText(f"{head} {matches[0]}")
                    elif matches:
                        common = os.path.commonprefix(matches)
                        if len(common) > len(last):
                            self.input.setText(f"{head} {common}")
                        self.append_output("  ".join(matches[:20]))
                return True
        return super().eventFilter(obj, event)

    def _submit(self):
        line = self.input.text().strip()
        if not line:
            return
        if not self._history or self._history[-1] != line:
            self._history.append(line)
        self._hist_idx = len(self._history)
        self.input.clear()
        if line.lower() == "clear":
            self.clear()
            return
        self.command_submitted.emit(line)

    def _append_html(self, snippet: str):
        self.output.moveCursor(QTextCursor.End)
        self.output.appendHtml(snippet)
        self.output.moveCursor(QTextCursor.End)

    def append_command(self, cmd: str):
        self._append_html(f'<span style="color:#7ee2a8"><b>hdfs&gt;</b> {html.escape(cmd)}</span>')

    def append_output(self, text: str):
        if text:
            self.output.appendPlainText(text)
            self.output.moveCursor(QTextCursor.End)

    def append_error(self, text: str):
        self._append_html(f'<span style="color:#ff8f99">{html.escape(text)}</span>')

    def clear(self):
        self.output.clear()

    def focus_input(self):
        self.input.setFocus()
