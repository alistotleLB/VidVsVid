"""Colours and the global Qt style sheet.

Qt style sheets need image files for the drop-down arrow and the check-box tick. `write_assets()` draws
them at start-up (normal and @2x, so they stay sharp at 125 % / 150 % scaling) into a per-version folder
under the temp directory, which works from source and in the frozen build. `build_qss(folder)` returns
the sheet that uses them; `QSS` is the same sheet without images (the fallback, and what tests import).
"""
import logging
import os
import tempfile

SLOT_NAMES = ["A", "B", "C"]
BRAND_YELLOW = "#FDC53D"      # the logo's yellow. The app's one yellow: video B, notes on the picture, warnings
SLOT_COLORS = ["#5AA9FF", BRAND_YELLOW, "#3DDC97"]
DIFF_COLOR = "#FF5C7C"

BG = "#0E1014"
PANEL = "#151920"
PANEL2 = "#1B2029"
BORDER = "#262D39"
TEXT = "#E6E9EF"
MUTED = "#8A93A3"
ACCENT = "#5B8CFF"
EDGE = "#6B778A"     # outline of controls you type into or tick (3:1 against the panels)
TRACK = "#5E6A7D"    # slider groove and progress-bar track

ARROW_FILE = "arrow-down.png"
TICK_FILE = "tick.png"
_ASSET_REV = 1       # raise when the drawings change, so a stale temp folder is not reused

log = logging.getLogger(__name__)


def _asset_dir():
    try:
        from .util import APP_VERSION
    except Exception:
        APP_VERSION = "0"
    return os.path.join(tempfile.gettempdir(), f"VidVsVid-theme-{APP_VERSION}-r{_ASSET_REV}")


def _draw(path, w, h, scale, paint):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage, QPainter
    img = QImage(w * scale, h * scale, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    try:
        p.setRenderHint(QPainter.Antialiasing, True)
        p.scale(scale, scale)
        paint(p)
    finally:
        p.end()
    tmp = path + ".tmp.png"
    if not img.save(tmp, "PNG"):
        raise OSError(f"could not save {tmp}")
    os.replace(tmp, path)


def _paint_arrow(p):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPen
    pen = QPen(QColor(MUTED), 1.5)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.drawPolyline([QPointF(0.75, 1.0), QPointF(4.0, 4.25), QPointF(7.25, 1.0)])


def _paint_tick(p):
    from PySide6.QtCore import QPointF, Qt
    from PySide6.QtGui import QColor, QPen
    pen = QPen(QColor(BG), 2.0)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    p.setPen(pen)
    p.drawPolyline([QPointF(2.5, 6.25), QPointF(5.0, 8.75), QPointF(9.75, 3.5)])


def _write_one(folder, name, w, h, paint):
    base, ext = os.path.splitext(name)
    for scale, fname in ((1, name), (2, f"{base}@2x{ext}")):
        path = os.path.join(folder, fname)
        if not (os.path.isfile(path) and os.path.getsize(path) > 0):
            _draw(path, w, h, scale, paint)


def write_assets(folder=None):
    """Draw the arrow and tick images (1x and @2x). Returns the folder, or None on any failure."""
    try:
        folder = folder or _asset_dir()
        os.makedirs(folder, exist_ok=True)
        _write_one(folder, ARROW_FILE, 8, 5, _paint_arrow)
        _write_one(folder, TICK_FILE, 12, 12, _paint_tick)
        return folder
    except Exception:
        log.warning("theme images could not be written; using the sheet without them", exc_info=True)
        return None


def _url(folder, name):
    return 'url("' + os.path.join(folder, name).replace("\\", "/") + '")'


def _image_rules(folder):
    if not folder:
        return ""
    if not all(os.path.isfile(os.path.join(folder, n)) for n in (ARROW_FILE, TICK_FILE)):
        return ""
    return f"""
QComboBox::down-arrow {{ image: {_url(folder, ARROW_FILE)}; width: 8px; height: 5px; }}
QCheckBox::indicator:checked {{ image: {_url(folder, TICK_FILE)}; }}
"""


def build_qss(folder=None):
    """The global style sheet; with an asset folder from write_assets() it also draws the arrow and tick."""
    return _BASE_QSS + _image_rules(folder)


_BASE_QSS = f"""
* {{ font-family: "Segoe UI", "Inter", "Noto Sans", sans-serif; font-size: 13px; color: {TEXT}; }}
QMainWindow, QWidget#root {{ background: {BG}; }}
QWidget {{ background: transparent; }}
QToolTip {{ background: {PANEL2}; color: {TEXT}; border: 1px solid {BORDER}; padding: 4px 6px; }}

QFrame#bar {{ background: {PANEL}; }}
QFrame#bar2 {{ background: {PANEL}; border-bottom: 1px solid {BORDER}; }}
QFrame#transport {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}
QFrame#side {{ background: {PANEL}; border-left: 1px solid {BORDER}; }}
QFrame#info {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}
QFrame#infoHead:hover {{ background: {PANEL2}; }}

QPushButton, QToolButton {{
  background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 6px; padding: 5px 10px; }}
QPushButton:hover, QToolButton:hover {{ border-color: #3A4658; background: #202734; }}
QPushButton:pressed, QToolButton:pressed {{ background: #2A3342; }}
QPushButton:checked, QToolButton:checked {{ background: #263554; border-color: {ACCENT}; }}
QPushButton:disabled, QToolButton:disabled {{ color: #566070; }}
QToolButton#seg {{ padding: 5px 8px; border-radius: 0; margin: 0; }}
QToolButton#segL {{ border-top-left-radius: 6px; border-bottom-left-radius: 6px; padding: 5px 8px; }}
QToolButton#segR {{ border-top-right-radius: 6px; border-bottom-right-radius: 6px; padding: 5px 8px; }}
QPushButton:focus, QToolButton:focus {{ border: 2px solid {ACCENT}; padding: 4px 9px; }}
QToolButton#seg:focus, QToolButton#segL:focus, QToolButton#segR:focus {{ padding: 4px 7px; }}
QPushButton#primary {{ background: {ACCENT}; border-color: {ACCENT}; color: {BG}; font-weight: 600; padding: 5px 8px; }}
QPushButton#primary:hover {{ background: #7BA3FF; border-color: #7BA3FF; }}
QPushButton#primary:pressed {{ background: #4A78E6; border-color: #4A78E6; }}
QPushButton#primary:focus {{ border: 2px solid #FFFFFF; padding: 4px 7px; }}
QPushButton#primary:disabled {{ background: {PANEL2}; border-color: {BORDER}; color: #566070; }}

QComboBox {{ background: {PANEL2}; border: 1px solid {EDGE}; border-radius: 6px; padding: 4px 8px; min-height: 18px; }}
QComboBox:hover {{ border-color: {MUTED}; }}
QComboBox:focus {{ border: 2px solid {ACCENT}; padding: 3px 7px; }}
QComboBox::drop-down {{ subcontrol-origin: padding; subcontrol-position: center right; border: none; width: 20px; }}
QComboBox QAbstractItemView {{ background: {PANEL2}; border: 1px solid {BORDER}; selection-background-color: #263554; outline: 0; }}

QSpinBox, QDoubleSpinBox {{ background: {PANEL2}; border: 1px solid {EDGE}; border-radius: 6px; padding: 3px 6px; }}
QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {MUTED}; }}
QSpinBox:focus, QDoubleSpinBox:focus {{ border: 2px solid {ACCENT}; padding: 2px 5px; }}
QCheckBox {{ spacing: 6px; }}
QCheckBox::indicator {{ width: 14px; height: 14px; border: 1px solid {EDGE}; border-radius: 4px; background: {PANEL2}; }}
QCheckBox::indicator:hover {{ border-color: {MUTED}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT}; }}
QCheckBox::indicator:focus {{ border-color: {ACCENT}; }}

QTabWidget::pane {{ border: none; border-top: 1px solid {BORDER}; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 8px 14px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
QTabBar::tab:hover {{ color: {TEXT}; }}

QTableWidget {{ background: {PANEL}; border: none; gridline-color: transparent; selection-background-color: #263554; }}
QTableWidget::item {{ padding: 3px 6px; border-bottom: 1px solid #1D232D; }}
QHeaderView::section {{ background: {PANEL}; border: none; border-bottom: 1px solid {BORDER}; padding: 6px; font-weight: 600; }}

QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: #2E3746; border-radius: 5px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: #3E4A5E; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: #2E3746; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: none; }}

QSlider::groove:horizontal {{ height: 4px; background: {TRACK}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: {TEXT}; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; }}
QSlider::handle:horizontal:focus {{ background: {ACCENT}; }}

QLabel#muted {{ color: {MUTED}; }}
QLabel#muted[caption="true"] {{ font-size: 12px; }}
QDialog {{ background: {PANEL}; }}
QListWidget#nav {{ background: {BG}; border: none; border-right: 1px solid {BORDER}; padding: 10px 6px; outline: 0; }}
QListWidget#nav::item {{ padding: 9px 12px; border-radius: 6px; color: {MUTED}; }}
QListWidget#nav::item:selected {{ background: #263554; color: {TEXT}; }}
QListWidget#nav::item:hover {{ color: {TEXT}; }}
QListWidget#nav::item:focus {{ border: 1px solid {ACCENT}; padding: 8px 11px; }}
QLabel#pageTitle {{ font-size: 17px; font-weight: 600; }}
QFrame#rule {{ background: {BORDER}; }}
QLabel#detected {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 8px; padding: 10px; }}
QLineEdit {{ background: {PANEL2}; border: 1px solid {EDGE}; border-radius: 6px; padding: 4px 8px; }}
QLineEdit:hover {{ border-color: {MUTED}; }}
QLineEdit:focus {{ border: 2px solid {ACCENT}; padding: 3px 7px; }}
QGroupBox {{ border: 1px solid {BORDER}; border-radius: 8px; margin-top: 14px; padding: 10px 0 8px 0;
  font-size: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 10px; padding: 0 4px; color: {MUTED}; font-weight: 600; }}
QProgressBar {{ background: {TRACK}; border: none; border-radius: 3px; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 3px; }}
QLabel#h {{ font-weight: 600; font-size: 13px; }}
QLabel#mono {{ font-family: "Consolas", "Cascadia Mono", "DejaVu Sans Mono", monospace; }}
QFrame#card {{ background: {PANEL2}; border: 1px solid {BORDER}; border-radius: 10px; }}
QStatusBar {{ background: {PANEL}; color: {MUTED}; font-size: 12px; }}
QMenu {{ background: {PANEL2}; border: 1px solid {BORDER}; padding: 4px; }}
QMenu::item {{ padding: 6px 22px; border-radius: 4px; }}
QMenu::item:selected {{ background: #263554; }}
"""

QSS = build_qss(None)   # the sheet without images; app.py applies build_qss(write_assets())
