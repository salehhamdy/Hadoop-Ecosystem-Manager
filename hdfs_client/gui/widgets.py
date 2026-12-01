"""Reusable PySide6 styling, result table, transfer queue, and drag-and-drop trees."""
import csv
import datetime
import json
import os
import threading
import time

from PySide6.QtCore import QMimeData, Qt, QUrl, Signal
from PySide6.QtWidgets import (QAbstractItemView, QFileDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu,
                               QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QTreeView, QTreeWidget,
                               QVBoxLayout, QWidget)

from ..commands import format_size
from .preview import (DOC_EXTS, FilePreviewDialog, IMAGE_EXTS, PREVIEW_DOC_LIMIT, PREVIEW_TEXT_LIMIT,
                      format_hex_preview)

_MIME_HDFS = "application/x-hdfs-paths"

APP_QSS = """
QMainWindow, QDialog { background: #181a1f; color: #e5e7eb; }
QLabel { color: #e5e7eb; }
QPushButton {
    background: #262930; color: #e5e7eb; border: 1px solid #3a3f4a;
    border-radius: 4px; padding: 4px 10px;
}
QPushButton:hover { background: #303540; }
QPushButton:disabled { color: #6b7280; background: #202227; border-color: #2c3038; }
QPushButton[role="primary"] {
    background: #2563eb; color: #ffffff; border: 1px solid #1d4ed8; font-weight: bold;
}
QPushButton[role="primary"]:hover { background: #1d4ed8; }
QPushButton[role="primary"]:disabled { background: #1e3a6d; color: #9ca3af; border-color: #1e3a6d; }
QPushButton[role="caution"] {
    background: #3b2d12; color: #fde68a; border: 1px solid #d97706; font-weight: bold;
}
QPushButton[role="caution"]:hover { background: #4d3a16; }
QPushButton[role="danger"] {
    background: #3d181d; color: #fca5a5; border: 1px solid #dc2626; font-weight: bold;
}
QPushButton[role="danger"]:hover { background: #522026; }
QPushButton[role="danger"]:disabled { background: #261b1d; color: #6b7280; border-color: #3a2729; }
QLineEdit, QComboBox, QSpinBox, QPlainTextEdit, QTextEdit, QTreeView, QTreeWidget, QTableWidget, QListWidget {
    background: #14161a; color: #e5e7eb; border: 1px solid #32363f; border-radius: 4px;
}
QHeaderView::section {
    background: #20232a; color: #cbd5e1; border: none; border-right: 1px solid #2e323b; padding: 4px 6px;
}
QTabBar::tab {
    background: #20232a; color: #9ca3af; padding: 5px 12px; border-top-left-radius: 4px; border-top-right-radius: 4px;
}
QTabBar::tab:selected { background: #2a2e38; color: #ffffff; border-bottom: 2px solid #2563eb; }
QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus,
QTreeView:focus, QTreeWidget:focus, QTableWidget:focus, QCheckBox:focus, QPlainTextEdit:focus, QTextEdit:focus {
    border: 1px solid #4ea1ff;
}
QSplitter::handle { background: #262a33; }
QSplitter::handle:hover { background: #4ea1ff; }
QSplitter::handle:horizontal { width: 5px; }
QSplitter::handle:vertical { height: 5px; }
"""


def set_role(widget: QWidget, role: str):
    widget.setProperty("role", role)
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)


def octal_to_rwx(perm: str) -> str:
    s = str(perm or "").strip()
    digits = s[-3:] if len(s) in (3, 4) else ""
    if len(digits) == 3 and all(c in "01234567" for c in digits):
        rwx = "".join(
            ("r" if int(d) & 4 else "-") + ("w" if int(d) & 2 else "-") + ("x" if int(d) & 1 else "-")
            for d in digits
        )
        return f"{rwx} ({s})"
    return s


class TransferCancelled(Exception):
    """Raised inside a progress callback when the user cancels a transfer."""


class _SortItem(QTableWidgetItem):
    def __init__(self, text: str, sort_val=None):
        super().__init__(text)
        self._sort_val = text.lower() if sort_val is None else sort_val

    def __lt__(self, other):
        if isinstance(other, _SortItem):
            try:
                return self._sort_val < other._sort_val
            except TypeError:
                pass
        return (self.text() or "").lower() < (other.text() or "").lower()


class ResultTable(QWidget):
    """Sortable, filterable table for HDFS directory listings and find results."""

    path_activated = Signal(str, bool)

    def __init__(self):
        super().__init__()
        self._entries = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)

        top = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter rows…")
        self.filter_edit.setAccessibleName("Filter table rows")
        self.filter_edit.textChanged.connect(self._apply_filter)
        self.count_label = QLabel("0 items")
        self.count_label.setStyleSheet("color:#9ca3af")
        self.export_btn = QPushButton("Export CSV…")
        self.export_btn.clicked.connect(lambda: self.export_csv())
        top.addWidget(self.filter_edit, 1)
        top.addWidget(self.count_label)
        top.addWidget(self.export_btn)
        lay.addLayout(top)

        self.table = QTableWidget(0, 7)
        self.table.setHorizontalHeaderLabels(["Name", "Path", "Type", "Size", "Owner", "Permission", "Modified"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        for c in (0, 2, 3, 4, 5, 6):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        lay.addWidget(self.table, 1)

    def show_entries(self, entries):
        self._entries = list(entries)
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for st in entries:
            row = self.table.rowCount()
            self.table.insertRow(row)
            mtime = datetime.datetime.fromtimestamp(st.mtime_ms / 1000).strftime("%Y-%m-%d %H:%M")
            items = [
                _SortItem(st.name),
                _SortItem(st.path),
                _SortItem("DIR" if st.is_dir else "FILE"),
                _SortItem("-" if st.is_dir else format_size(st.length), -1 if st.is_dir else st.length),
                _SortItem(st.owner),
                _SortItem(octal_to_rwx(st.permission)),
                _SortItem(mtime, st.mtime_ms),
            ]
            items[0].setData(Qt.UserRole + 1, st.path)
            items[0].setData(Qt.UserRole + 2, st.is_dir)
            for col, it in enumerate(items):
                self.table.setItem(row, col, it)
        self.table.setSortingEnabled(True)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        self._apply_filter(self.filter_edit.text())

    def _apply_filter(self, text: str):
        q = text.strip().lower()
        visible = 0
        for row in range(self.table.rowCount()):
            match = not q or any(q in (self.table.item(row, c).text().lower() if self.table.item(row, c) else "")
                                 for c in range(self.table.columnCount()))
            self.table.setRowHidden(row, not match)
            if match:
                visible += 1
        self.count_label.setText(f"{visible} item(s)")

    def _on_double_click(self, row, _col):
        it = self.table.item(row, 0)
        if it:
            self.path_activated.emit(it.data(Qt.UserRole + 1), bool(it.data(Qt.UserRole + 2)))

    def export_csv(self, dest_path: str | None = None) -> int:
        if not dest_path:
            dest_path, _ = QFileDialog.getSaveFileName(self, "Export table as CSV", "hdfs_listing.csv", "CSV (*.csv)")
        if not dest_path:
            return 0
        written = 0
        with open(dest_path, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["Name", "Path", "Type", "Size", "Owner", "Permission", "Modified"])
            for row in range(self.table.rowCount()):
                if self.table.isRowHidden(row):
                    continue
                w.writerow([self.table.item(row, c).text() for c in range(self.table.columnCount())])
                written += 1
        return written


class TransfersPanel(QWidget):
    """Live transfer queue showing progress, speed, status, and cancel controls."""

    def __init__(self):
        super().__init__()
        self._jobs: dict[int, dict] = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 4, 0, 0)

        bar = QHBoxLayout()
        self.cancel_btn = QPushButton("Cancel selected")
        self.cancel_btn.clicked.connect(self._cancel_selected)
        self.clear_btn = QPushButton("Clear finished")
        self.clear_btn.clicked.connect(self.clear_finished)
        bar.addWidget(self.cancel_btn)
        bar.addWidget(self.clear_btn)
        bar.addStretch()
        lay.addLayout(bar)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(["Direction", "Source", "Destination", "Progress", "Speed", "Status"])
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setContextMenuPolicy(Qt.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self._menu)
        hdr = self.table.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Stretch)
        for c in (0, 3, 4, 5):
            hdr.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        lay.addWidget(self.table, 1)

    def start_transfer(self, direction: str, src: str, dst: str) -> tuple[int, threading.Event]:
        row = self.table.rowCount()
        self.table.insertRow(row)
        self.table.setItem(row, 0, QTableWidgetItem(direction))
        self.table.setItem(row, 1, QTableWidgetItem(src))
        self.table.setItem(row, 2, QTableWidgetItem(dst))
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(0)
        self.table.setCellWidget(row, 3, bar)
        self.table.setItem(row, 4, QTableWidgetItem("--"))
        self.table.setItem(row, 5, QTableWidgetItem("Running"))
        cancel = threading.Event()
        self._jobs[row] = {"cancel": cancel, "t0": time.monotonic(), "bar": bar, "active": True}
        return row, cancel

    def update_progress(self, row_id: int, done: int, total: int):
        job = self._jobs.get(row_id)
        if not job or not job["active"]:
            return
        pct = 100 if total <= 0 else min(100, int(done * 100 / total))
        job["bar"].setValue(pct)
        dt = max(0.05, time.monotonic() - job["t0"])
        self.table.item(row_id, 4).setText(f"{format_size(done / dt)}/s")

    def finish_transfer(self, row_id: int, status: str, detail: str = ""):
        job = self._jobs.get(row_id)
        if not job:
            return
        job["active"] = False
        if status == "Done":
            job["bar"].setValue(100)
        self.table.item(row_id, 5).setText(f"{status}: {detail}" if detail else status)

    def cancel_transfer(self, row_id: int):
        job = self._jobs.get(row_id)
        if job and job["active"]:
            job["cancel"].set()
            self.table.item(row_id, 5).setText("Cancelling…")

    def cancel_all_active(self):
        for row_id in list(self._jobs):
            self.cancel_transfer(row_id)

    def _cancel_selected(self):
        row = self.table.currentRow()
        if row >= 0:
            self.cancel_transfer(row)

    def _menu(self, pos):
        row = self.table.rowAt(pos.y())
        if row < 0:
            return
        m = QMenu(self)
        act = m.addAction("Cancel transfer")
        act.triggered.connect(lambda: self.cancel_transfer(row))
        m.exec(self.table.viewport().mapToGlobal(pos))

    def clear_finished(self):
        if any(j["active"] for j in self._jobs.values()):
            return
        self.table.setRowCount(0)
        self._jobs.clear()

    def active_transfers(self) -> list[dict]:
        """Return currently running transfers formatted for the Dashboard table."""
        out = []
        for row_id, job in sorted(self._jobs.items()):
            if not job.get("active"):
                continue
            dir_it = self.table.item(row_id, 0)
            src_it = self.table.item(row_id, 1)
            dst_it = self.table.item(row_id, 2)
            st_it = self.table.item(row_id, 5)
            direction = dir_it.text() if dir_it else "XFER"
            src_name = os.path.basename((src_it.text() if src_it else "").rstrip("/\\")) or (src_it.text() if src_it else "")
            dst = dst_it.text() if dst_it else ""
            out.append({
                "name": f"{direction}: {src_name} → {dst}" if dst else src_name,
                "tool": "HDFS Transfer",
                "user": "",
                "progress": job["bar"].value() if job.get("bar") else 0,
                "state": st_it.text() if st_it else "Running",
            })
        return out


class DroppableHostTree(QTreeView):
    """Host tree accepting HDFS drops for drag-and-drop download."""

    hdfs_dropped = Signal(list, str)

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)

    def dragEnterEvent(self, e):
        if e.mimeData().hasFormat(_MIME_HDFS):
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasFormat(_MIME_HDFS):
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasFormat(_MIME_HDFS):
            paths = json.loads(bytes(e.mimeData().data(_MIME_HDFS)).decode("utf-8"))
            idx = self.indexAt(e.position().toPoint())
            model = self.model()
            base = model.filePath(idx) if idx.isValid() else model.rootPath()
            dest_dir = base if os.path.isdir(base) else os.path.dirname(base)
            self.hdfs_dropped.emit(paths, dest_dir)
            e.acceptProposedAction()
        else:
            super().dropEvent(e)


class DroppableHdfsTree(QTreeWidget):
    """HDFS tree supporting drag out to Host and drop of local files to upload."""

    local_files_dropped = Signal(list, str)

    def __init__(self):
        super().__init__()
        self.setDragEnabled(True)
        self.setAcceptDrops(True)
        self.setDropIndicatorShown(True)
        self.setDragDropMode(QAbstractItemView.DragDrop)

    def mimeData(self, items):
        md = QMimeData()
        paths = [it.data(0, Qt.UserRole) for it in items if it.data(0, Qt.UserRole)]
        md.setData(_MIME_HDFS, json.dumps(paths).encode("utf-8"))
        return md

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragEnterEvent(e)

    def dragMoveEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
        else:
            super().dragMoveEvent(e)

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            files = [u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile() and os.path.isfile(u.toLocalFile())]
            it = self.itemAt(e.position().toPoint())
            target = it.data(0, Qt.UserRole) if it else "/"
            is_dir = bool(it.data(0, Qt.UserRole + 1)) if it else True
            dest_dir = target if is_dir else (target.rsplit("/", 1)[0] or "/")
            if files:
                self.local_files_dropped.emit(files, dest_dir)
            e.acceptProposedAction()
        else:
            super().dropEvent(e)
