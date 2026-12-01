"""HDFS Client vector logo mark (from Logo.dc.html) rendered via QtSvg."""
import ctypes
import sys

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QLabel

_LOGO_SVG = """<svg viewBox="0 0 96 96" xmlns="http://www.w3.org/2000/svg">
  <g fill="#e8eaed">
    <rect x="14" y="12" width="20" height="20" rx="4"/>
    <rect x="62" y="12" width="20" height="20" rx="4"/>
    <rect x="14" y="64" width="20" height="20" rx="4"/>
    <rect x="62" y="64" width="20" height="20" rx="4"/>
  </g>
  <g fill="#4f8cff">
    <rect x="14" y="38" width="20" height="20" rx="4"/>
    <rect x="62" y="38" width="20" height="20" rx="4"/>
    <rect x="34" y="45" width="28" height="6"/>
  </g>
</svg>"""


def logo_pixmap(size: int = 32, badge: bool = True, opacity: float = 1.0) -> QPixmap:
    """Render the stacked-block H logo into a crisp QPixmap."""
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    p.setOpacity(max(0.0, min(1.0, float(opacity))))

    if badge:
        radius = max(4.0, size * 0.23)
        rect = QRectF(0.5, 0.5, size - 1.0, size - 1.0)
        p.setBrush(QColor("#1d2026"))
        p.setPen(QPen(QColor("#2c313a"), 1.0))
        p.drawRoundedRect(rect, radius, radius)
        pad = size * 0.165
        svg_rect = QRectF(pad, pad, size - 2 * pad, size - 2 * pad)
    else:
        svg_rect = QRectF(0, 0, size, size)

    renderer = QSvgRenderer(QByteArray(_LOGO_SVG.encode("utf-8")))
    renderer.render(p, svg_rect)
    p.end()
    return pm


def set_windows_app_id(app_id: str = "hdfs_client.desktop.workbench"):
    """Assign an explicit Windows AppUserModelID so the taskbar uses our app icon, not python.exe."""
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
        except (AttributeError, OSError):
            pass


def logo_icon() -> QIcon:
    """Multi-resolution application icon for MainWindow and QApplication."""
    icon = QIcon()
    for sz in (16, 24, 32, 48, 64, 128, 256):
        icon.addPixmap(logo_pixmap(sz, badge=True))
    return icon


def logo_label(size: int = 28, badge: bool = True, opacity: float = 1.0) -> QLabel:
    """Fixed-size QLabel displaying the HDFS Client vector mark."""
    lbl = QLabel()
    lbl.setFixedSize(size, size)
    lbl.setPixmap(logo_pixmap(size, badge=badge, opacity=opacity))
    lbl.setStyleSheet("background:transparent;border:none;")
    lbl.setToolTip("HDFS Client · Hadoop ecosystem workbench")
    return lbl
