"""Rich multi-format file & folder preview dialog with lightweight stdlib/PySide6 parsers."""
import csv
import datetime
import gzip
import io
import json
import locale
import os
import posixpath
import tarfile
import xml.etree.ElementTree as ET
import zipfile

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QPointF, Qt, Signal
from PySide6.QtGui import QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QApplication, QCheckBox, QComboBox, QDialog, QHBoxLayout,
                               QHeaderView, QLabel, QLineEdit, QPlainTextEdit, QPushButton, QScrollArea,
                               QStackedWidget, QTableWidget, QTableWidgetItem, QTextBrowser, QVBoxLayout, QWidget)

from ..commands import format_size

try:
    from PySide6.QtPdf import QPdfDocument
    from PySide6.QtPdfWidgets import QPdfView
except ImportError:  # pragma: no cover - QtPdf missing fallback
    QPdfDocument = None
    QPdfView = None

IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp"}
ARCHIVE_EXTS = {".zip", ".jar", ".tar", ".tgz"}
MARKDOWN_EXTS = {".md", ".markdown"}
DOCX_EXTS = {".docx"}
GZIP_EXTS = {".gz"}
TABLE_EXTS = {".xlsx", ".csv", ".tsv", ".parquet"}
DOC_EXTS = IMAGE_EXTS | {".pdf", ".xlsx", ".parquet"} | DOCX_EXTS | ARCHIVE_EXTS | GZIP_EXTS

PREVIEW_TEXT_LIMIT = 65_536
PREVIEW_DOC_LIMIT = 25 * 1024 * 1024
PREVIEW_MAX_BYTES = 4 * 1024 * 1024
PREVIEW_MAX_ROWS = 200

_ENCODINGS = {
    "Auto": None,
    "UTF-8": "utf-8",
    "UTF-16": "utf-16",
    "Windows-1256 (Arabic)": "cp1256",
    "Windows-1252": "cp1252",
    "Hex": "hex",
}


def _tag(elem) -> str:
    return elem.tag.rsplit("}", 1)[-1]


def _col_index(ref: str) -> int:
    idx = 0
    for ch in ref:
        if "A" <= ch.upper() <= "Z":
            idx = idx * 26 + (ord(ch.upper()) - ord("A") + 1)
        else:
            break
    return idx - 1


def format_hex_preview(data: bytes, limit: int = 4096) -> str:
    """Format binary bytes as an offset + hex + ASCII dump up to *limit* bytes."""
    chunk = data[:limit]
    lines = []
    for off in range(0, len(chunk), 16):
        row = chunk[off:off + 16]
        hex_part = " ".join(f"{b:02x}" for b in row).ljust(47)
        ascii_part = "".join(chr(b) if 32 <= b <= 126 else "." for b in row)
        lines.append(f"{off:08x}  {hex_part}  |{ascii_part}|")
    return "\n".join(lines)


def decode_text_bytes(data: bytes, encoding: str | None = None) -> tuple[str | None, str]:
    """Decode bytes into (text, encoding_label) or (None, 'binary') if binary."""
    if not data:
        return "", "empty"
    if encoding == "hex":
        return None, "Hex"
    if encoding:
        return data.decode(encoding, errors="replace"), encoding
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        return data.decode("utf-16", errors="replace"), "UTF-16"
    if data.startswith(b"\xef\xbb\xbf"):
        return data.decode("utf-8-sig", errors="replace"), "UTF-8"
    try:
        text = data.decode("utf-8")
        if "\x00" not in text[:4096]:
            return text, "UTF-8"
    except UnicodeDecodeError:
        pass
    if b"\x00" in data[:4096]:
        return None, "binary"
    enc = locale.getpreferredencoding(False) or "latin-1"
    return data.decode(enc, errors="replace"), enc


def parse_csv_preview(text: str, delimiter: str = ",", max_rows: int = PREVIEW_MAX_ROWS) -> list[list[str]]:
    """Parse delimited text into at most *max_rows* rows."""
    rows: list[list[str]] = []
    for row in csv.reader(io.StringIO(text), delimiter=delimiter):
        rows.append(row)
        if len(rows) >= max_rows:
            break
    return rows


def parse_xlsx_preview(data: bytes, max_rows: int = PREVIEW_MAX_ROWS) -> list[tuple[str, list[list[str]]]]:
    """Parse an .xlsx archive using stdlib zipfile + ElementTree up to *max_rows* non-empty rows per sheet."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        names = set(zf.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            ss_root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in ss_root:
                if _tag(si) == "si":
                    shared.append("".join(el.text or "" for el in si.iter() if _tag(el) == "t"))

        rels: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rels_root = ET.fromstring(zf.read("xl/_rels/workbook.xml.rels"))
            for rel in rels_root:
                rid = rel.attrib.get("Id")
                target = rel.attrib.get("Target")
                if rid and target:
                    norm = target.replace("\\", "/").lstrip("/")
                    if not norm.startswith("xl/"):
                        norm = posixpath.normpath(posixpath.join("xl", norm))
                    rels[rid] = norm

        sheet_entries: list[tuple[str, str]] = []
        if "xl/workbook.xml" in names:
            wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
            for el in wb_root.iter():
                if _tag(el) == "sheet":
                    sname = el.attrib.get("name") or f"Sheet{len(sheet_entries) + 1}"
                    rid = next((v for k, v in el.attrib.items() if k.endswith("}id") or k == "r:id"), "")
                    target = rels.get(rid, "")
                    if target in names:
                        sheet_entries.append((sname, target))
        if not sheet_entries:
            for p in sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml")):
                sheet_entries.append((os.path.splitext(os.path.basename(p))[0], p))

        out: list[tuple[str, list[list[str]]]] = []
        for sname, spath in sheet_entries:
            root = ET.fromstring(zf.read(spath))
            rows: list[list[str]] = []
            for row_el in root.iter():
                if _tag(row_el) != "row":
                    continue
                vals: list[str] = []
                for c in row_el:
                    if _tag(c) != "c":
                        continue
                    ref = c.attrib.get("r", "")
                    col = _col_index(ref) if ref and ref[0].isalpha() else len(vals)
                    if col < 0:
                        col = len(vals)
                    if col >= len(vals):
                        vals.extend([""] * (col - len(vals) + 1))

                    t_attr = c.attrib.get("t", "")
                    v_el = next((ch for ch in c if _tag(ch) == "v"), None)
                    is_el = next((ch for ch in c if _tag(ch) == "is"), None)
                    val = ""
                    if t_attr == "s" and v_el is not None and v_el.text is not None:
                        try:
                            val = shared[int(v_el.text)]
                        except (ValueError, IndexError):
                            val = v_el.text
                    elif t_attr == "inlineStr" and is_el is not None:
                        val = "".join(el.text or "" for el in is_el.iter() if _tag(el) == "t")
                    elif t_attr == "b" and v_el is not None:
                        val = "TRUE" if v_el.text == "1" else "FALSE"
                    elif v_el is not None and v_el.text is not None:
                        val = v_el.text
                    vals[col] = val
                if any(v.strip() for v in vals):
                    rows.append(vals)
                if len(rows) >= max_rows:
                    break
            out.append((sname, rows))
        return out


def parse_docx_preview(data: bytes, max_chars: int = 120_000) -> str:
    """Extract paragraphs and tables from word/document.xml inside a .docx archive."""
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    body = next((el for el in root if _tag(el) == "body"), root)
    lines: list[str] = []
    size = 0
    for child in body:
        t = _tag(child)
        if t == "p":
            txt = "".join(el.text or "" for el in child.iter() if _tag(el) == "t")
            if txt.strip():
                lines.append(txt)
                size += len(txt) + 1
        elif t == "tbl":
            for tr in child:
                if _tag(tr) == "tr":
                    cells = [
                        " ".join("".join(el.text or "" for el in p.iter() if _tag(el) == "t")
                                 for p in tc if _tag(p) == "p").strip()
                        for tc in tr if _tag(tc) == "tc"
                    ]
                    if any(cells):
                        line = " | ".join(cells)
                        lines.append(line)
                        size += len(line) + 1
        if size >= max_chars:
            lines.append("\n… (truncated)")
            break
    return "\n".join(lines) or "(empty document)"


def parse_archive_preview(path: str, data: bytes, max_entries: int = 300) -> tuple[list[str], list[list[str]], int]:
    """List archive entries from .zip/.jar or .tar/.tgz into a table."""
    headers = ["Entry", "Size", "Compressed", "Modified"]
    rows: list[list[str]] = []
    lower = path.lower()
    if lower.endswith((".zip", ".jar")):
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            total = len(infos)
            for info in infos[:max_entries]:
                dt = f"{info.date_time[0]:04d}-{info.date_time[1]:02d}-{info.date_time[2]:02d} {info.date_time[3]:02d}:{info.date_time[4]:02d}"
                rows.append([info.filename, format_size(info.file_size), format_size(info.compress_size), dt])
            return headers, rows, total
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tf:
        members = tf.getmembers()
        total = len(members)
        for m in members[:max_entries]:
            dt = datetime.datetime.fromtimestamp(m.mtime).strftime("%Y-%m-%d %H:%M") if m.mtime else ""
            rows.append([m.name + ("/" if m.isdir() else ""), format_size(m.size), "tar", dt])
        return headers, rows, total


def decompress_gzip_preview(data: bytes, limit: int = PREVIEW_TEXT_LIMIT) -> bytes:
    """Decompress at most *limit* bytes from a .gz payload safely."""
    with gzip.GzipFile(fileobj=io.BytesIO(data)) as gz:
        return gz.read(limit)


def parse_parquet_preview(data: bytes, max_rows: int = PREVIEW_MAX_ROWS) -> tuple[list[str], list[list[str]], int]:
    """Read Parquet schema + up to *max_rows* rows using pyarrow without loading the full table."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pf = pq.ParquetFile(pa.BufferReader(data))
    total_rows = pf.metadata.num_rows
    headers = list(pf.schema_arrow.names)
    rows: list[list[str]] = []
    for batch in pf.iter_batches(batch_size=max_rows):
        d = batch.to_pydict()
        for i in range(min(batch.num_rows, max_rows)):
            rows.append(["" if d[col][i] is None else str(d[col][i]) for col in headers])
        break
    return headers, rows, total_rows


class FilePreviewDialog(QDialog):
    """Non-blocking preview dialog for folders, text, Markdown, DOCX, archives, tables, images, PDFs, and hex."""

    open_external_requested = Signal(str, str)
    load_more_requested = Signal(str, str, int)
    open_child_requested = Signal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.resize(900, 620)
        self._source = ""
        self._path = ""
        self._local_path: str | None = None
        self._raw_data = b""
        self._raw_total = 0
        self._is_folder = False
        self._folder_paths: list[str] = []
        self._sheets: list[tuple[str, list[list[str]]]] = []
        self._orig_pixmap: QPixmap | None = None
        self._img_zoom: float | None = None
        self._pdf_buf: QBuffer | None = None
        self._pdf_doc = QPdfDocument(self) if QPdfDocument else None

        lay = QVBoxLayout(self)

        top = QHBoxLayout()
        self.meta_label = QLabel("")
        self.meta_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.meta_label.setWordWrap(True)
        self.meta_label.setStyleSheet("color:#cbd5e1")
        top.addWidget(self.meta_label, 1)

        self.sheet_box = QComboBox()
        self.sheet_box.currentIndexChanged.connect(self._on_sheet_changed)
        self.sheet_box.hide()
        top.addWidget(self.sheet_box)

        self.encoding_box = QComboBox()
        self.encoding_box.setAccessibleName("Text encoding")
        self.encoding_box.addItems(list(_ENCODINGS))
        self.encoding_box.currentIndexChanged.connect(self._on_encoding_changed)
        self.encoding_box.hide()
        top.addWidget(self.encoding_box)

        self.md_raw_cb = QCheckBox("Raw")
        self.md_raw_cb.toggled.connect(self._on_md_raw_toggled)
        self.md_raw_cb.hide()
        top.addWidget(self.md_raw_cb)

        self.pdf_prev_btn = QPushButton("Prev")
        self.pdf_page_label = QLabel("")
        self.pdf_next_btn = QPushButton("Next")
        self.zoom_out_btn = QPushButton("-")
        self.zoom_fit_btn = QPushButton("Fit W")
        self.zoom_fit_page_btn = QPushButton("Fit Page")
        self.zoom_in_btn = QPushButton("+")
        for w in (self.pdf_prev_btn, self.pdf_page_label, self.pdf_next_btn,
                  self.zoom_out_btn, self.zoom_fit_btn, self.zoom_fit_page_btn, self.zoom_in_btn):
            w.hide()
            top.addWidget(w)
        self.pdf_prev_btn.clicked.connect(lambda: self._step_pdf_page(-1))
        self.pdf_next_btn.clicked.connect(lambda: self._step_pdf_page(1))
        self.zoom_out_btn.clicked.connect(lambda: self._zoom_pdf(1 / 1.25))
        self.zoom_fit_btn.clicked.connect(lambda: self._zoom_pdf("width"))
        self.zoom_fit_page_btn.clicked.connect(lambda: self._zoom_pdf("page"))
        self.zoom_in_btn.clicked.connect(lambda: self._zoom_pdf(1.25))

        self.img_zoom_out_btn = QPushButton("-")
        self.img_zoom_fit_btn = QPushButton("Fit")
        self.img_zoom_100_btn = QPushButton("100%")
        self.img_zoom_in_btn = QPushButton("+")
        for w in (self.img_zoom_out_btn, self.img_zoom_fit_btn, self.img_zoom_100_btn, self.img_zoom_in_btn):
            w.hide()
            top.addWidget(w)
        self.img_zoom_out_btn.clicked.connect(lambda: self._scale_image(0.8))
        self.img_zoom_fit_btn.clicked.connect(lambda: self._scale_image(None))
        self.img_zoom_100_btn.clicked.connect(lambda: self._scale_image(1.0, absolute=True))
        self.img_zoom_in_btn.clicked.connect(lambda: self._scale_image(1.25))
        lay.addLayout(top)

        self.search_bar = QWidget()
        s_lay = QHBoxLayout(self.search_bar)
        s_lay.setContentsMargins(0, 0, 0, 0)
        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Find / filter… (Ctrl+F)")
        self.search_edit.setAccessibleName("Preview search or filter")
        self.search_edit.textChanged.connect(self._on_search_changed)
        self.search_edit.returnPressed.connect(self._find_next)
        self.find_next_btn = QPushButton("Next")
        self.find_next_btn.clicked.connect(self._find_next)
        self.match_label = QLabel("")
        self.match_label.setStyleSheet("color:#9aa0a6;font-size:11px")
        s_lay.addWidget(self.search_edit, 1)
        s_lay.addWidget(self.find_next_btn)
        s_lay.addWidget(self.match_label)
        self.search_bar.hide()
        lay.addWidget(self.search_bar)

        self.stack = QStackedWidget()

        self.text_view = QPlainTextEdit()
        self.text_view.setReadOnly(True)
        self.text_view.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.text_view.setAccessibleName("Preview content")
        self.text_view.setStyleSheet("font-family:Consolas,monospace")
        self.stack.addWidget(self.text_view)

        self.md_view = QTextBrowser()
        self.md_view.setOpenExternalLinks(True)
        self.md_view.setAccessibleName("Rendered Markdown preview")
        self.stack.addWidget(self.md_view)

        self.image_scroll = QScrollArea()
        self.image_scroll.setWidgetResizable(True)
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignCenter)
        self.image_scroll.setWidget(self.image_label)
        self.stack.addWidget(self.image_scroll)

        self.table_view = QTableWidget(0, 0)
        self.table_view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table_view.setAlternatingRowColors(True)
        self.table_view.horizontalHeader().setSectionResizeMode(QHeaderView.Interactive)
        self.table_view.cellDoubleClicked.connect(self._on_table_double_click)
        self.stack.addWidget(self.table_view)

        if QPdfView and self._pdf_doc:
            self.pdf_view = QPdfView()
            self.pdf_view.setDocument(self._pdf_doc)
            self.pdf_view.setPageMode(QPdfView.PageMode.MultiPage)
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            self.pdf_view.pageNavigator().currentPageChanged.connect(self._update_pdf_page_label)
            self.stack.addWidget(self.pdf_view)
        else:
            self.pdf_view = None

        lay.addWidget(self.stack, 1)

        bar = QHBoxLayout()
        self.wrap_cb = QCheckBox("Wrap lines")
        self.wrap_cb.toggled.connect(
            lambda on: self.text_view.setLineWrapMode(QPlainTextEdit.WidgetWidth if on else QPlainTextEdit.NoWrap)
        )
        self.load_more_btn = QPushButton("Load more")
        self.load_more_btn.clicked.connect(self._emit_load_more)
        self.load_more_btn.hide()
        self.copy_btn = QPushButton("Copy")
        self.copy_btn.clicked.connect(self._copy_preview)
        self.open_ext_btn = QPushButton("Open externally")
        self.open_ext_btn.clicked.connect(lambda: self.open_external_requested.emit(self._source, self._path))
        self.open_ext_btn.hide()
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.close)
        bar.addWidget(self.wrap_cb)
        bar.addWidget(self.load_more_btn)
        bar.addStretch()
        bar.addWidget(self.copy_btn)
        bar.addWidget(self.open_ext_btn)
        bar.addWidget(self.close_btn)
        lay.addLayout(bar)

        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)

    def _focus_search(self):
        if self.search_bar.isVisible():
            self.search_edit.setFocus()
            self.search_edit.selectAll()

    def _close_pdf(self):
        if self._pdf_doc:
            self._pdf_doc.close()
        if self._pdf_buf:
            self._pdf_buf.close()
            self._pdf_buf = None

    def closeEvent(self, event):
        self._close_pdf()
        super().closeEvent(event)

    def _update_pdf_page_label(self, page: int):
        if self._pdf_doc and self._pdf_doc.pageCount() > 0:
            self.pdf_page_label.setText(f"Page {page + 1} / {self._pdf_doc.pageCount()}")

    def _step_pdf_page(self, delta: int):
        if not self.pdf_view or not self._pdf_doc:
            return
        nav = self.pdf_view.pageNavigator()
        target = max(0, min(self._pdf_doc.pageCount() - 1, nav.currentPage() + delta))
        nav.jump(target, QPointF(), nav.currentZoom())

    def _zoom_pdf(self, action):
        if not self.pdf_view or not QPdfView:
            return
        if action == "width":
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
            return
        if action == "page":
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitInView)
            return
        base = self.pdf_view.zoomFactor() if self.pdf_view.zoomMode() == QPdfView.ZoomMode.Custom else 1.0
        self.pdf_view.setZoomMode(QPdfView.ZoomMode.Custom)
        self.pdf_view.setZoomFactor(max(0.25, min(4.0, base * float(action))))

    def _scale_image(self, factor: float | None, absolute: bool = False):
        if self._orig_pixmap is None or self._orig_pixmap.isNull():
            return
        pix = self._orig_pixmap
        if factor is None:
            self._img_zoom = None
            if pix.width() > 820 or pix.height() > 500:
                pix = pix.scaled(820, 500, Qt.KeepAspectRatio, Qt.SmoothTransformation)
        else:
            z = float(factor) if absolute else (self._img_zoom or 1.0) * float(factor)
            z = max(0.1, min(6.0, z))
            self._img_zoom = z
            pix = pix.scaled(max(1, int(pix.width() * z)), max(1, int(pix.height() * z)),
                             Qt.KeepAspectRatio, Qt.SmoothTransformation)
        self.image_label.setPixmap(pix)

    def _on_table_double_click(self, row: int, _col: int):
        if not self._is_folder or row >= len(self._folder_paths):
            return
        if self.table_view.item(row, 1) and self.table_view.item(row, 1).text() == "File":
            self.open_child_requested.emit(self._source, self._folder_paths[row])

    def _on_search_changed(self, text: str):
        cur = self.stack.currentWidget()
        if cur is self.table_view:
            q = text.strip().lower()
            total = self.table_view.rowCount()
            vis = 0
            for r in range(total):
                show = not q or any(
                    q in (self.table_view.item(r, c).text().lower() if self.table_view.item(r, c) else "")
                    for c in range(self.table_view.columnCount())
                )
                self.table_view.setRowHidden(r, not show)
                if show:
                    vis += 1
            self.match_label.setText(f"{vis} / {total} rows" if q else f"{total} rows")
        elif cur in (self.text_view, self.md_view):
            self.match_label.setText("")

    def _find_next(self):
        q = self.search_edit.text()
        if not q:
            return
        cur = self.stack.currentWidget()
        if cur in (self.text_view, self.md_view):
            found = cur.find(q)
            if not found:
                cursor = cur.textCursor()
                cursor.movePosition(cursor.MoveOperation.Start)
                cur.setTextCursor(cursor)
                found = cur.find(q)
            self.match_label.setText("" if found else "No match")

    def _copy_preview(self):
        cur = self.stack.currentWidget()
        if cur is self.table_view:
            cols = self.table_view.columnCount()
            hdr = [self.table_view.horizontalHeaderItem(c).text() if self.table_view.horizontalHeaderItem(c) else ""
                   for c in range(cols)]
            lines = ["\t".join(hdr)]
            for r in range(self.table_view.rowCount()):
                if not self.table_view.isRowHidden(r):
                    lines.append("\t".join(
                        self.table_view.item(r, c).text() if self.table_view.item(r, c) else "" for c in range(cols)
                    ))
            QApplication.clipboard().setText("\n".join(lines))
        elif cur is self.md_view:
            QApplication.clipboard().setText(self.md_view.toPlainText())
        else:
            QApplication.clipboard().setText(self.text_view.toPlainText())

    def _emit_load_more(self):
        next_limit = min(max(len(self._raw_data) * 4, PREVIEW_TEXT_LIMIT * 4), PREVIEW_MAX_BYTES)
        self.load_more_requested.emit(self._source, self._path, next_limit)

    def _set_extra_controls(self, sheets=False, pdf=False, img=False, enc=False, md=False,
                            search=False, wrap=False, copy=False, open_ext=False, load_more=False):
        self.sheet_box.setVisible(sheets)
        for w in (self.pdf_prev_btn, self.pdf_page_label, self.pdf_next_btn,
                  self.zoom_out_btn, self.zoom_fit_btn, self.zoom_fit_page_btn, self.zoom_in_btn):
            w.setVisible(pdf)
        for w in (self.img_zoom_out_btn, self.img_zoom_fit_btn, self.img_zoom_100_btn, self.img_zoom_in_btn):
            w.setVisible(img)
        self.encoding_box.setVisible(enc)
        self.md_raw_cb.setVisible(md)
        self.search_bar.setVisible(search)
        if not search:
            self.match_label.setText("")
        self.wrap_cb.setVisible(wrap)
        self.load_more_btn.setVisible(load_more)
        self.copy_btn.setEnabled(copy)
        self.open_ext_btn.setVisible(open_ext)

    def _populate_table(self, rows: list[list[str]], headers: list[str] | None = None):
        if headers is None:
            if len(rows) > 1 and any(cell.strip() for cell in rows[0]):
                headers = [cell or f"Col {i + 1}" for i, cell in enumerate(rows[0])]
                data_rows = rows[1:]
            else:
                data_rows = rows
        else:
            data_rows = rows
        ncols = max([len(headers or [])] + [len(r) for r in data_rows], default=0)
        if not headers:
            headers = [f"Col {i + 1}" for i in range(ncols)]
        elif len(headers) < ncols:
            headers = headers + [f"Col {i + 1}" for i in range(len(headers), ncols)]

        self.table_view.setRowCount(len(data_rows))
        self.table_view.setColumnCount(ncols)
        self.table_view.setHorizontalHeaderLabels(headers)
        for r, row in enumerate(data_rows):
            self.table_view.setRowHidden(r, False)
            for c in range(ncols):
                val = row[c] if c < len(row) else ""
                self.table_view.setItem(r, c, QTableWidgetItem(val))
        self.table_view.resizeColumnsToContents()
        for c in range(ncols):
            if self.table_view.columnWidth(c) > 280:
                self.table_view.setColumnWidth(c, 280)
        self._on_search_changed(self.search_edit.text())

    def _on_sheet_changed(self, idx: int):
        if 0 <= idx < len(self._sheets):
            _, rows = self._sheets[idx]
            self._populate_table(rows)

    def _on_encoding_changed(self):
        if not self._raw_data or self._is_folder:
            return
        if self.stack.currentWidget() is not self.text_view:
            return
        self._render_text_payload()

    def _on_md_raw_toggled(self, raw: bool):
        if not self._raw_data or self._is_folder:
            return
        if raw:
            self.stack.setCurrentWidget(self.text_view)
            self._render_text_payload(md_toggle=True)
        else:
            text, _ = decode_text_bytes(self._raw_data)
            self.md_view.setMarkdown(text or "")
            self.stack.setCurrentWidget(self.md_view)
            self._set_extra_controls(md=True, search=True, copy=True, open_ext=True,
                                     load_more=self._raw_total > len(self._raw_data) and len(self._raw_data) < PREVIEW_MAX_BYTES)

    def _render_text_payload(self, md_toggle: bool = False):
        choice = self.encoding_box.currentText()
        enc_arg = _ENCODINGS.get(choice)
        text, enc = decode_text_bytes(self._raw_data, enc_arg)
        shown = len(self._raw_data)
        total = self._raw_total or shown
        trunc = f" (showing first {format_size(shown)})" if total > shown else ""
        can_more = total > shown and shown < PREVIEW_MAX_BYTES
        base_meta = f"{self._source} · {self._path} · {format_size(total)}{trunc}"

        if not self._raw_data:
            self.meta_label.setText(base_meta)
            self.text_view.setPlainText("(empty file)")
        elif text is None:
            self.meta_label.setText(f"{base_meta} · Binary")
            self.text_view.setPlainText(
                "Binary file — hex preview (first 4 KiB):\n\n"
                + format_hex_preview(self._raw_data, 4096)
                + "\n\nTip: choose an encoding above or click 'Open externally' to open in its default app."
            )
        else:
            ext = os.path.splitext(self._path)[1].lower()
            if ext == ".json" and total <= shown and choice == "Auto":
                try:
                    text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
                except ValueError:
                    pass
            self.meta_label.setText(f"{base_meta} · {enc}" if enc not in ("UTF-8", "empty") else base_meta)
            self.text_view.setPlainText(text)
        self._set_extra_controls(enc=True, md=md_toggle, search=True, wrap=True, copy=True, open_ext=True, load_more=can_more)

    def set_loading(self, source: str, path: str):
        self._close_pdf()
        self._source, self._path, self._local_path = source, path, None
        self._raw_data, self._raw_total, self._is_folder, self._folder_paths = b"", 0, False, []
        self._orig_pixmap, self._img_zoom = None, None
        self.setWindowTitle(f"Preview — {os.path.basename(path) or path}")
        self.meta_label.setText(f"{source} · {path} · Loading…")
        self.text_view.setPlainText("Loading preview…")
        self.stack.setCurrentWidget(self.text_view)
        self._set_extra_controls(wrap=True)

    def set_error(self, source: str, path: str, message: str):
        self._close_pdf()
        self._source, self._path, self._local_path, self._is_folder = source, path, None, False
        self.setWindowTitle(f"Preview — {os.path.basename(path) or path}")
        self.meta_label.setText(f"{source} · {path} · Error")
        self.text_view.setPlainText(message)
        self.stack.setCurrentWidget(self.text_view)
        self._set_extra_controls(wrap=True, copy=True)

    def set_too_large(self, source: str, path: str, total_size: int):
        self._close_pdf()
        self._source, self._path, self._local_path, self._is_folder = source, path, None, False
        self.setWindowTitle(f"Preview — {os.path.basename(path) or path}")
        self.meta_label.setText(f"{source} · {path} · {format_size(total_size)}")
        self.text_view.setPlainText(
            f"File is {format_size(total_size)} (exceeds {format_size(PREVIEW_DOC_LIMIT)} inline preview limit).\n\n"
            "Click 'Open externally' to open it in your default app."
        )
        self.stack.setCurrentWidget(self.text_view)
        self._set_extra_controls(wrap=True, copy=True, open_ext=True)

    def set_folder_content(self, source: str, path: str, items: list[tuple[str, str, str, str, str]],
                           total_size: int, local_path: str | None = None):
        """Show a folder summary table with double-click-to-preview on files."""
        self._close_pdf()
        self._source, self._path, self._local_path = source, path, local_path
        self._is_folder = True
        self._raw_data, self._raw_total = b"", total_size
        self._folder_paths = [full for _, _, _, _, full in items]
        self.setWindowTitle(f"Preview — {os.path.basename(path) or path}")
        self.meta_label.setText(f"{source} · {path} · {len(items)} item(s) · {format_size(total_size)}")
        self.search_edit.blockSignals(True)
        self.search_edit.clear()
        self.search_edit.blockSignals(False)
        rows = [[name, kind, size_str, mod] for name, kind, size_str, mod, _ in items]
        self._populate_table(rows, headers=["Name", "Type", "Size", "Modified"])
        self.stack.setCurrentWidget(self.table_view)
        self._set_extra_controls(search=True, copy=True, open_ext=bool(local_path))

    def set_content(self, source: str, path: str, data: bytes, total_size: int | None = None,
                    local_path: str | None = None):
        self._close_pdf()
        self._source, self._path, self._local_path = source, path, local_path
        self._is_folder = False
        self._folder_paths = []
        self._raw_data = data
        shown = len(data)
        total = total_size if total_size is not None else shown
        self._raw_total = total
        self._orig_pixmap, self._img_zoom = None, None
        self.setWindowTitle(f"Preview — {os.path.basename(path) or path}")
        trunc = f" (showing first {format_size(shown)})" if total > shown else ""
        base_meta = f"{source} · {path} · {format_size(total)}{trunc}"
        ext = os.path.splitext(path)[1].lower()

        if ext == ".pdf" and self.pdf_view and self._pdf_doc and data:
            buf = QBuffer(self)
            buf.setData(QByteArray(data))
            buf.open(QIODevice.ReadOnly)
            self._pdf_buf = buf
            self._pdf_doc.load(buf)
            if self._pdf_doc.status() == QPdfDocument.Status.Ready:
                pages = self._pdf_doc.pageCount()
                self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
                self.pdf_view.pageNavigator().jump(0, QPointF(), 0)
                self._update_pdf_page_label(0)
                self.meta_label.setText(f"{base_meta} · {pages} page(s)")
                self.stack.setCurrentWidget(self.pdf_view)
                self._set_extra_controls(pdf=True, open_ext=True)
                return
            self._close_pdf()

        if ext in IMAGE_EXTS and data:
            pix = QPixmap()
            if pix.loadFromData(data) and not pix.isNull():
                self._orig_pixmap = pix
                self._scale_image(None)
                self.meta_label.setText(f"{base_meta} · {pix.width()}×{pix.height()}")
                self.stack.setCurrentWidget(self.image_scroll)
                self._set_extra_controls(img=True, open_ext=True)
                return

        if ext in DOCX_EXTS and data:
            try:
                docx_text = parse_docx_preview(data)
                self.meta_label.setText(f"{base_meta} · Word document")
                self.text_view.setPlainText(docx_text)
                self.stack.setCurrentWidget(self.text_view)
                self._set_extra_controls(search=True, wrap=True, copy=True, open_ext=True)
                return
            except Exception:
                pass

        if (ext in ARCHIVE_EXTS or path.lower().endswith(".tar.gz")) and data:
            try:
                headers, rows, n_entries = parse_archive_preview(path, data)
                self._populate_table(rows, headers=headers)
                self.meta_label.setText(f"{base_meta} · {n_entries} archive entry(s)")
                self.stack.setCurrentWidget(self.table_view)
                self._set_extra_controls(search=True, copy=True, open_ext=True)
                return
            except Exception:
                pass

        if ext in GZIP_EXTS and not path.lower().endswith(".tar.gz") and data:
            try:
                inner = decompress_gzip_preview(data, PREVIEW_TEXT_LIMIT)
                self._raw_data = inner
                self._raw_total = len(inner)
                self.encoding_box.blockSignals(True)
                self.encoding_box.setCurrentIndex(0)
                self.encoding_box.blockSignals(False)
                self.stack.setCurrentWidget(self.text_view)
                self._render_text_payload()
                self.meta_label.setText(f"{base_meta} · gzip text")
                return
            except Exception:
                pass

        if ext == ".xlsx" and data:
            try:
                sheets = parse_xlsx_preview(data)
                if sheets:
                    self._sheets = sheets
                    self.sheet_box.blockSignals(True)
                    self.sheet_box.clear()
                    self.sheet_box.addItems([name for name, _ in sheets])
                    self.sheet_box.setCurrentIndex(0)
                    self.sheet_box.blockSignals(False)
                    self._populate_table(sheets[0][1])
                    self.meta_label.setText(f"{base_meta} · {len(sheets)} sheet(s)")
                    self.stack.setCurrentWidget(self.table_view)
                    self._set_extra_controls(sheets=len(sheets) > 1, search=True, copy=True, open_ext=True)
                    return
            except Exception:
                pass

        if ext in (".csv", ".tsv") and data:
            text, enc = decode_text_bytes(data)
            if text is not None:
                rows = parse_csv_preview(text, delimiter="\t" if ext == ".tsv" else ",")
                self._populate_table(rows)
                self.meta_label.setText(f"{base_meta} · {enc} · {len(rows)} row(s)")
                self.stack.setCurrentWidget(self.table_view)
                self._set_extra_controls(search=True, copy=True, open_ext=True)
                return

        if ext == ".parquet" and data:
            try:
                headers, rows, total_rows = parse_parquet_preview(data)
                self._populate_table(rows, headers=headers)
                self.meta_label.setText(f"{base_meta} · {total_rows} row(s)")
                self.stack.setCurrentWidget(self.table_view)
                self._set_extra_controls(search=True, copy=True, open_ext=True)
                return
            except Exception:
                pass

        if ext in MARKDOWN_EXTS and data:
            text, _ = decode_text_bytes(data)
            if text is not None:
                self.md_raw_cb.blockSignals(True)
                self.md_raw_cb.setChecked(False)
                self.md_raw_cb.blockSignals(False)
                self.md_view.setMarkdown(text)
                self.meta_label.setText(f"{base_meta} · Markdown")
                self.stack.setCurrentWidget(self.md_view)
                can_more = total > shown and shown < PREVIEW_MAX_BYTES
                self._set_extra_controls(md=True, search=True, copy=True, open_ext=True, load_more=can_more)
                return

        self.encoding_box.blockSignals(True)
        self.encoding_box.setCurrentIndex(0)
        self.encoding_box.blockSignals(False)
        self.stack.setCurrentWidget(self.text_view)
        self._render_text_payload()
