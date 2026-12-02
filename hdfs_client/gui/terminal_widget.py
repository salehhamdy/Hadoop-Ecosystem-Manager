"""Embedded interactive terminal widget for HDFS and container commands."""
import html
import os

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from ..console import SHORT_COMMANDS, tool_terminal_spec

_BASE_COMPLETIONS = SHORT_COMMANDS | {"hdfs", "hadoop", "docker", "/tool"}


class TerminalWidget(QWidget):
    command_submitted = Signal(str)

    def __init__(self, hdfs_paths_provider=None):
        super().__init__()
        self._hdfs_paths_provider = hdfs_paths_provider
        self._history: list[str] = []
        self._hist_idx: int = 0
        self._tool = "HDFS"
        self._prompt = "hdfs>"
        self._prompt_color = "#7ee2a8"
        self._completions = sorted(_BASE_COMPLETIONS)
        self._is_initial_banner = True

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)

        self.output = QPlainTextEdit()
        self.output.setReadOnly(True)
        self.output.setAccessibleName("Terminal output")
        self.output.setStyleSheet("background:#141414;color:#e6e6e6;font-family:Consolas,monospace")
        lay.addWidget(self.output, 1)

        row = QHBoxLayout()
        self.prompt_lbl = QLabel("hdfs>")
        self.input = QLineEdit()
        self.input.setAccessibleName("Terminal command input")
        self.input.setStyleSheet("font-family:Consolas,monospace")
        self.input.returnPressed.connect(self._submit)
        self.input.installEventFilter(self)
        self.run_btn = QPushButton("Run")
        self.run_btn.clicked.connect(self._submit)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear)
        for w in (self.prompt_lbl, self.input, self.run_btn, self.clear_btn):
            row.addWidget(w)
        lay.addLayout(row)

        self.set_tool("HDFS", announce=False)
        self.output.setPlainText(tool_terminal_spec("HDFS")["welcome"])
        self._is_initial_banner = True

    def set_tool(self, tool: str, container: str = "", announce: bool = True):
        spec = tool_terminal_spec(tool)
        prev = self._tool
        self._tool = tool
        self._prompt = spec["prompt"]
        self._prompt_color = spec["color"]
        self._completions = sorted(_BASE_COMPLETIONS | set(spec.get("completions") or ()))
        self.prompt_lbl.setText(self._prompt)
        self.prompt_lbl.setStyleSheet(f"font-family:Consolas,monospace;color:{self._prompt_color};font-weight:bold")
        self.input.setPlaceholderText(spec["placeholder"])
        if announce and prev != tool:
            c_txt = f" · container: {container}" if container else ""
            if self._is_initial_banner:
                self.output.setPlainText(spec["welcome"])
            else:
                self._append_html(
                    f'<span style="color:#9aa3af">[{html.escape(tool)} terminal active · prompt {html.escape(self._prompt)}{html.escape(c_txt)}]</span>'
                )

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
                    matches = [c for c in self._completions if c.lower().startswith(prefix)]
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
        self._is_initial_banner = False
        self._append_html(
            f'<span style="color:{self._prompt_color}"><b>{html.escape(self._prompt)}</b> {html.escape(cmd)}</span>'
        )

    def append_output(self, text: str):
        if text:
            self._is_initial_banner = False
            self.output.appendPlainText(text)
            self.output.moveCursor(QTextCursor.End)

    def append_error(self, text: str):
        self._is_initial_banner = False
        self._append_html(f'<span style="color:#ff8f99">{html.escape(text)}</span>')

    def clear(self):
        self._is_initial_banner = False
        self.output.clear()

    def focus_input(self):
        self.input.setFocus()
