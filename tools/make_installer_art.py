"""Draw the installer's pictures from the app's own mark and lettering (no hand-made files to keep in step).

Usage: python tools/make_installer_art.py <out folder>
Writes installer-side.bmp (164 x 314, the Welcome and Finish pages' left strip) and installer-header.bmp
(150 x 57, the top right of the other pages). NSIS wants 24-bit BMP files."""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QRectF  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter  # noqa: E402

app = QGuiApplication(sys.argv[:1])
from vidvsvid import about, theme  # noqa: E402
from vidvsvid.widgets import make_app_mark  # noqa: E402

GROUND = about.GROUND          # the About window's near-black: the installer's Welcome / Finish pages match it


def side(path):
    w, h = 164, 314
    img = QImage(w, h, QImage.Format_RGB888)
    img.fill(QColor(GROUND))
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    mark = make_app_mark(64, dpr=1.0)
    p.drawPixmap(int((w - mark.width()) / 2), 92, mark)
    name = about.wordmark_pixmap(118, dpr=1.0)
    y = 92 + mark.height() + 16
    if not name.isNull():                         # no text drawn here: offscreen Qt may have no fonts
        p.drawPixmap(int((w - name.width()) / 2), y, name)
    p.fillRect(QRectF(0, h - 4, w, 4), QColor(theme.BRAND_YELLOW))     # the one yellow, as a thin base line
    p.end()
    if not img.save(path, "BMP"):
        raise SystemExit(f"could not write {path}")


def header(path):
    w, h = 150, 57
    img = QImage(w, h, QImage.Format_RGB888)
    img.fill(QColor(GROUND))                        # MUI_BGCOLOR makes the inner pages' header strip this dark too
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.setRenderHint(QPainter.SmoothPixmapTransform, True)
    mark = make_app_mark(34, dpr=1.0)
    p.drawPixmap(w - mark.width() - 14, (h - mark.height()) // 2, mark)
    p.end()
    if not img.save(path, "BMP"):
        raise SystemExit(f"could not write {path}")


out = sys.argv[1] if len(sys.argv) > 1 else "build"
os.makedirs(out, exist_ok=True)
side(os.path.join(out, "installer-side.bmp"))
header(os.path.join(out, "installer-header.bmp"))
print("installer pictures written to", out)
