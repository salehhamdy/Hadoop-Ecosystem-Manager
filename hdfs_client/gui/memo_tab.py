"""MemoDirectory tab: persistent day-grouped chronological memory timeline UI."""
import datetime
import os

from PySide6.QtCore import QDate, Qt, Signal
from PySide6.QtWidgets import (QApplication, QComboBox, QDateEdit, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QMenu, QPushButton, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

from ..memo import MEMO_TYPES, MemoEntry, MemoStore
from .branding import logo_label
from .widgets import set_role

_TYPE_COLORS = {
    "command": ("#4f8cff", "#182842"),
    "file": ("#38bdf8", "#162d3d"),
    "transfer": ("#a78bfa", "#281f42"),
    "connection": ("#34d399", "#17332a"),
    "decision": ("#f59e0b", "#382814"),
    "conversation": ("#ec4899", "#3b182c"),
    "task": ("#2dd4bf", "#143530"),
    "outcome": ("#34d399", "#17332a"),
    "action": ("#9aa3af", "#262a33"),
}

_OUTCOME_ACCENT = {
    "ok": "#34d399",
    "error": "#ff6b6b",
    "warn": "#fbbf24",
    "info": "#4f8cff",
}

_CARD_QSS = "QFrame#memoPanel{background:#1d2026;border:1px solid #2c313a;border-radius:10px;}"


def _format_day_header(day: str) -> str:
    try:
        d = datetime.date.fromisoformat(day)
        today = datetime.date.today()
        if d == today:
            return f"Today · {day}"
        if d == today - datetime.timedelta(days=1):
            return f"Yesterday · {day}"
        return f"{d.strftime('%A')}, {day}"
    except ValueError:
        return day


class _MemoryCard(QFrame):
    """Individual timestamped memory card inside a day group."""

    def __init__(self, entry: MemoEntry):
        super().__init__()
        self.entry = entry
        accent = _OUTCOME_ACCENT.get(entry.outcome, _TYPE_COLORS.get(entry.entry_type, ("#4f8cff", "#182842"))[0])
        self.setObjectName("memCard")
        self.setStyleSheet(
            f"QFrame#memCard{{background:#1d2026;border:1px solid #2c313a;border-left:3px solid {accent};border-radius:8px;}}"
            f"QFrame#memCard:hover{{border-color:#3d4656;border-left-color:{accent};}}"
        )
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._open_menu)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 9, 12, 9)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(8)

        tc, bg = _TYPE_COLORS.get(entry.entry_type, ("#9aa3af", "#262a33"))
        type_pill = QLabel(entry.entry_type.upper())
        type_pill.setStyleSheet(
            f"color:{tc};background:{bg};border:1px solid {tc};border-radius:4px;"
            "padding:1px 6px;font-size:10px;font-weight:bold;"
        )
        top.addWidget(type_pill)

        if entry.tool:
            tool_pill = QLabel(entry.tool)
            tool_pill.setStyleSheet(
                "color:#cbd5e1;background:#262a33;border:1px solid #353b47;border-radius:4px;"
                "padding:1px 6px;font-size:10px;"
            )
            top.addWidget(tool_pill)

        title_lbl = QLabel(entry.title)
        title_lbl.setWordWrap(True)
        title_lbl.setTextInteractionFlags(Qt.TextSelectableByMouse)
        title_lbl.setStyleSheet("color:#e8eaed;background:transparent;font-size:13px;font-weight:bold;border:none;")
        top.addWidget(title_lbl, 1)

        out_c = _OUTCOME_ACCENT.get(entry.outcome, "#9aa3af")
        out_lbl = QLabel(entry.outcome.upper())
        out_lbl.setStyleSheet(f"color:{out_c};background:transparent;font-size:10px;font-weight:bold;border:none;")
        top.addWidget(out_lbl)

        time_txt = entry.timestamp[11:] if len(entry.timestamp) >= 19 else entry.timestamp
        ts_lbl = QLabel(time_txt)
        ts_lbl.setToolTip(entry.timestamp)
        ts_lbl.setStyleSheet("color:#9aa3af;background:transparent;font-family:Consolas,monospace;font-size:11px;border:none;")
        top.addWidget(ts_lbl)
        lay.addLayout(top)

        if entry.detail:
            det = QLabel(entry.detail)
            det.setWordWrap(True)
            det.setTextInteractionFlags(Qt.TextSelectableByMouse)
            det.setStyleSheet("color:#9aa3af;background:transparent;font-size:12px;border:none;padding-left:2px;")
            lay.addWidget(det)

    def _open_menu(self, pos):
        m = QMenu(self)
        m.addAction("Copy summary").triggered.connect(
            lambda: QApplication.clipboard().setText(f"[{self.entry.timestamp}] ({self.entry.entry_type}) {self.entry.title}")
        )
        if self.entry.detail:
            m.addAction("Copy detail").triggered.connect(lambda: QApplication.clipboard().setText(self.entry.detail))
        m.exec(self.mapToGlobal(pos))


class MemoDirectoryTab(QWidget):
    """Dedicated persistent chronological memory timeline UI."""

    entry_added = Signal()

    def __init__(self, store: MemoStore, parent=None):
        super().__init__(parent)
        self.store = store
        self._limit = 150
        self._last_entries: list[MemoEntry] = []
        self.setObjectName("memoTab")
        self.setAttribute(Qt.WA_StyledBackground, True)
        self.setAutoFillBackground(True)
        self.setStyleSheet("QWidget#memoTab{background:#14161a;}")

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)

        # -- Branded Header ---------------------------------------------------
        hdr = QHBoxLayout()
        hdr.setSpacing(10)
        hdr.addWidget(logo_label(28, badge=True))

        titles = QVBoxLayout()
        titles.setSpacing(1)
        t_lbl = QLabel("<b>MemoDirectory</b>")
        t_lbl.setStyleSheet("color:#e8eaed;font-size:17px;border:none;")
        self.subtitle_lbl = QLabel("Persistent chronological memory · 0 entries")
        self.subtitle_lbl.setStyleSheet("color:#9aa3af;font-size:12px;border:none;")
        titles.addWidget(t_lbl)
        titles.addWidget(self.subtitle_lbl)
        hdr.addLayout(titles, 1)

        self.add_toggle_btn = QPushButton("+ Add memory")
        self.add_toggle_btn.setCheckable(True)
        self.add_toggle_btn.toggled.connect(self._toggle_add_card)
        self.export_btn = QPushButton("Export…")
        self.export_btn.clicked.connect(lambda: self.export_entries())
        self.refresh_btn = QPushButton("Refresh")
        set_role(self.refresh_btn, "primary")
        self.refresh_btn.clicked.connect(self.refresh)
        for w in (self.add_toggle_btn, self.export_btn, self.refresh_btn):
            hdr.addWidget(w)
        root.addLayout(hdr)

        # -- Filter Bar -------------------------------------------------------
        fcard = QFrame()
        fcard.setObjectName("memoPanel")
        fcard.setStyleSheet(_CARD_QSS)
        flay = QHBoxLayout(fcard)
        flay.setContentsMargins(12, 10, 12, 10)
        flay.setSpacing(8)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Search memory by keyword, command, path, tool…")
        self.search_edit.textChanged.connect(self._reset_and_refresh)

        self.type_box = QComboBox()
        self.type_box.addItem("All types", "All")
        for mt in MEMO_TYPES:
            self.type_box.addItem(mt.title(), mt)
        self.type_box.currentIndexChanged.connect(self._reset_and_refresh)

        self.period_box = QComboBox()
        self.period_box.addItems(["All time", "Today", "Last 7 days", "Last 30 days", "Custom range"])
        self.period_box.currentTextChanged.connect(self._on_period_changed)

        today = QDate.currentDate()
        self.date_from = QDateEdit(today.addDays(-7))
        self.date_from.setCalendarPopup(True)
        self.date_from.setDisplayFormat("yyyy-MM-dd")
        self.date_from.dateChanged.connect(self._reset_and_refresh)
        self.date_to = QDateEdit(today)
        self.date_to.setCalendarPopup(True)
        self.date_to.setDisplayFormat("yyyy-MM-dd")
        self.date_to.dateChanged.connect(self._reset_and_refresh)
        self.date_from_lbl = QLabel("From")
        self.date_to_lbl = QLabel("To")
        for w in (self.date_from_lbl, self.date_from, self.date_to_lbl, self.date_to):
            w.hide()

        self.outcome_box = QComboBox()
        self.outcome_box.addItems(["All outcomes", "OK", "Info", "Warn", "Error"])
        self.outcome_box.currentIndexChanged.connect(self._reset_and_refresh)

        flay.addWidget(self.search_edit, 1)
        flay.addWidget(self.type_box)
        flay.addWidget(self.period_box)
        flay.addWidget(self.date_from_lbl)
        flay.addWidget(self.date_from)
        flay.addWidget(self.date_to_lbl)
        flay.addWidget(self.date_to)
        flay.addWidget(self.outcome_box)
        root.addWidget(fcard)

        # -- Collapsible Quick-Add Card ---------------------------------------
        self.add_card = QFrame()
        self.add_card.setObjectName("memoPanel")
        self.add_card.setStyleSheet(_CARD_QSS)
        alay = QHBoxLayout(self.add_card)
        alay.setContentsMargins(12, 10, 12, 10)
        alay.setSpacing(8)

        self.add_type_box = QComboBox()
        for t in ("decision", "conversation", "task", "outcome", "action", "file"):
            self.add_type_box.addItem(t.title(), t)
        self.add_title_edit = QLineEdit()
        self.add_title_edit.setPlaceholderText("Title (decision, note, conversation, task)…")
        self.add_detail_edit = QLineEdit()
        self.add_detail_edit.setPlaceholderText("Optional context / outcome detail…")
        self.add_detail_edit.returnPressed.connect(self._save_manual_entry)
        self.add_save_btn = QPushButton("Save entry")
        set_role(self.add_save_btn, "primary")
        self.add_save_btn.clicked.connect(self._save_manual_entry)

        alay.addWidget(self.add_type_box)
        alay.addWidget(self.add_title_edit, 1)
        alay.addWidget(self.add_detail_edit, 1)
        alay.addWidget(self.add_save_btn)
        self.add_card.hide()
        root.addWidget(self.add_card)

        # -- Timeline Scroll Area ---------------------------------------------
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setStyleSheet("QScrollArea{background:#14161a;border:none;}")

        self.timeline_host = QWidget()
        self.timeline_host.setObjectName("memoTimelineHost")
        self.timeline_host.setStyleSheet("QWidget#memoTimelineHost{background:#14161a;}")
        self.timeline_lay = QVBoxLayout(self.timeline_host)
        self.timeline_lay.setContentsMargins(2, 2, 6, 8)
        self.timeline_lay.setSpacing(8)
        self.scroll.setWidget(self.timeline_host)
        root.addWidget(self.scroll, 1)

        self.refresh()

    # -- interactions ---------------------------------------------------------
    def _toggle_add_card(self, checked: bool):
        self.add_card.setVisible(checked)
        if checked:
            self.add_title_edit.setFocus()

    def _on_period_changed(self, text: str):
        custom = text == "Custom range"
        for w in (self.date_from_lbl, self.date_from, self.date_to_lbl, self.date_to):
            w.setVisible(custom)
        self._reset_and_refresh()

    def _reset_and_refresh(self, *_):
        self._limit = 150
        self.refresh()

    def _save_manual_entry(self):
        title = self.add_title_edit.text().strip()
        if not title:
            self.add_title_edit.setFocus()
            return
        et = self.add_type_box.currentData() or "decision"
        detail = self.add_detail_edit.text().strip()
        self.store.record(et, title, detail=detail, outcome="info", tool="MemoDirectory")
        self.add_title_edit.clear()
        self.add_detail_edit.clear()
        self.add_toggle_btn.setChecked(False)
        self.refresh()
        self.entry_added.emit()

    def _filter_kwargs(self) -> dict:
        oc = self.outcome_box.currentText()
        return {
            "search": self.search_edit.text().strip(),
            "entry_type": self.type_box.currentData() or "All",
            "period": self.period_box.currentText(),
            "date_from": self.date_from.date().toString("yyyy-MM-dd"),
            "date_to": self.date_to.date().toString("yyyy-MM-dd"),
            "outcome": "All" if oc == "All outcomes" else oc.lower(),
        }

    def _clear_timeline(self):
        while self.timeline_lay.count():
            item = self.timeline_lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.hide()
                w.setParent(None)
                w.deleteLater()
        self.timeline_host.update()

    def refresh(self):
        kw = self._filter_kwargs()
        entries = self.store.query(**kw, limit=self._limit)
        total_match = self.store.count(**kw)
        stats = self.store.stats()
        self._last_entries = entries

        self.subtitle_lbl.setText(
            f"Persistent chronological memory · {stats['total']} total ({stats['today']} today across {stats['days']} day(s))"
            + (f" · showing {len(entries)} of {total_match}" if total_match != stats["total"] else "")
        )

        self._clear_timeline()
        if not entries:
            box = QFrame()
            box.setObjectName("memoPanel")
            box.setStyleSheet(_CARD_QSS)
            box.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Minimum)
            bv = QVBoxLayout(box)
            bv.setContentsMargins(28, 36, 28, 36)
            bv.setSpacing(10)
            wm = logo_label(52, badge=True, opacity=0.35)
            bv.addWidget(wm, 0, Qt.AlignHCenter)
            msg = QLabel("No entries match your filters" if stats["total"] else "No memories recorded yet")
            msg.setAlignment(Qt.AlignCenter)
            msg.setStyleSheet("color:#e8eaed;background:transparent;font-size:14px;font-weight:bold;border:none;")
            sub = QLabel("Actions, HDFS operations, terminal runs, transfers, and saved decisions appear here chronologically.")
            sub.setWordWrap(True)
            sub.setAlignment(Qt.AlignCenter)
            sub.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.MinimumExpanding)
            sub.setStyleSheet("color:#9aa3af;background:transparent;font-size:12px;border:none;")
            self.empty_title_lbl = msg
            self.empty_sub_lbl = sub
            bv.addWidget(msg)
            bv.addWidget(sub)
            self.timeline_lay.addWidget(box)
            self.timeline_lay.addStretch()
            return

        for day, day_entries in self.store.grouped_by_day(entries):
            hdr_row = QWidget()
            hdr_row.setStyleSheet("background:transparent;")
            hl = QHBoxLayout(hdr_row)
            hl.setContentsMargins(4, 6, 4, 2)
            hl.setSpacing(8)
            day_lbl = QLabel(f"<b>{_format_day_header(day)}</b>")
            day_lbl.setStyleSheet("color:#e8eaed;background:transparent;font-size:13px;border:none;")
            cnt_lbl = QLabel(f"{len(day_entries)} item(s)")
            cnt_lbl.setStyleSheet(
                "color:#9aa3af;background:#1d2026;border:1px solid #2c313a;border-radius:10px;"
                "padding:1px 8px;font-size:11px;"
            )
            hl.addWidget(day_lbl)
            hl.addWidget(cnt_lbl)
            hl.addStretch()
            self.timeline_lay.addWidget(hdr_row)

            for entry in day_entries:
                self.timeline_lay.addWidget(_MemoryCard(entry))

        if total_match > len(entries):
            more_btn = QPushButton(f"Load more ({total_match - len(entries)} remaining)")
            more_btn.clicked.connect(self._load_more)
            self.timeline_lay.addWidget(more_btn, 0, Qt.AlignHCenter)

        wm_row = QWidget()
        wm_row.setStyleSheet("background:transparent;")
        wl = QHBoxLayout(wm_row)
        wl.setContentsMargins(0, 12, 0, 4)
        wl.setSpacing(6)
        wl.addStretch()
        wl.addWidget(logo_label(18, badge=True, opacity=0.4))
        cap = QLabel("MemoDirectory · HDFS Client long-term memory")
        cap.setStyleSheet("color:#6b7280;background:transparent;font-size:11px;border:none;")
        wl.addWidget(cap)
        wl.addStretch()
        self.timeline_lay.addWidget(wm_row)
        self.timeline_lay.addStretch()

    def _load_more(self):
        self._limit += 150
        self.refresh()

    def export_entries(self, dest_path: str | None = None) -> int:
        if not dest_path:
            dest_path, _ = QFileDialog.getSaveFileName(
                self,
                "Export MemoDirectory",
                os.path.expanduser("~/memo_directory.ndjson"),
                "NDJSON (*.ndjson);;Markdown timeline (*.md);;JSON (*.json);;CSV (*.csv)",
            )
        if not dest_path:
            return 0
        entries = self.store.query(**self._filter_kwargs(), limit=10_000)
        return self.store.export(dest_path, entries)
