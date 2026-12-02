"""Devibify audit 2026-12-02, the items about colour, the first screen and the What's new title
(3: the brand on the empty screen · 5: the look of the main button · 7: one yellow · 11: the What's new title;
1: names on the picture keep the part that differs)."""
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("VC_TEST_QUIET", "1")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")     # no window, no OpenGL: the overlay is painted into an image

from vidvsvid import util  # noqa: E402

util.setup_mpv_dll()

from PySide6.QtCore import QObject, QRect, QRectF, Qt, Signal  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from vidvsvid import about, theme  # noqa: E402
from vidvsvid import canvas as canvas_mod  # noqa: E402
from vidvsvid import overlay as overlay_mod  # noqa: E402
from vidvsvid.metadata import VideoInfo  # noqa: E402

_KEEP = []
NAMES = ["Harbour Lights (2019) 1080p BluRay x264.mkv", "Harbour Lights (2019) 1080p WEB-DL x264.mkv",
         "Harbour Lights (2019) 720p HDTV x264.mkv"]


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


def _lum(hex_colour):
    c = QColor(hex_colour)
    ch = [v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4 for v in (c.redF(), c.greenF(), c.blueF())]
    return 0.2126 * ch[0] + 0.7152 * ch[1] + 0.0722 * ch[2]


def contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


# ------------------------------------------------------------------ 7: one yellow
def test_the_app_has_one_yellow_and_it_is_the_logos():
    from vidvsvid import widgets
    assert theme.BRAND_YELLOW == "#FDC53D"
    assert theme.SLOT_COLORS[1] == theme.BRAND_YELLOW                 # video B
    assert about.AMBER == theme.BRAND_YELLOW                          # the update band
    assert about.KIND_COLORS["warning"] == theme.BRAND_YELLOW         # the bar on a warning
    assert QColor(widgets.MARK_YELLOW) == QColor(theme.BRAND_YELLOW)  # the icon and the mark


def test_no_other_yellow_is_typed_into_the_code():
    """The old amber and the paler note yellow are gone; yellow comes from theme.BRAND_YELLOW only."""
    pkg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vidvsvid")
    found = []
    for name in sorted(os.listdir(pkg)):
        if name.endswith(".py"):
            with open(os.path.join(pkg, name), encoding="utf-8") as f:
                for n, line in enumerate(f, 1):
                    if re.search(r"#(FFB020|FFD25A|F0A21A)", line, re.I):
                        found.append(f"{name}:{n}")
    assert found == []


def test_text_on_the_yellow_band_stays_readable():
    assert contrast(about.INK, about.AMBER) >= 4.5


# ------------------------------------------------------------------ 5: the main button
def test_main_button_style_is_filled_and_readable():
    """One rule for every "primary" button (Score videos, the tour's Next): filled in the accent colour with
    dark words, a focus outline that differs from the fill, and a plain look while it cannot be used."""
    qss = theme.build_qss(None)
    rule = re.search(r"QPushButton#primary \{\{?([^}]*)\}", qss)
    assert rule and theme.ACCENT in rule.group(1) and "font-weight: 600" in rule.group(1)
    assert contrast(theme.BG, theme.ACCENT) >= 4.5                    # the words on the fill
    focus = re.search(r"QPushButton#primary:focus \{\{?([^}]*)\}", qss)
    assert focus and "#FFFFFF" in focus.group(1)
    assert contrast("#FFFFFF", theme.ACCENT) >= 3.0                   # the outline against the fill
    assert "QPushButton#primary:disabled" in qss


# ------------------------------------------------------------------ 11: the What's new title
def test_whats_new_title_is_plain_bold_not_spaced_capitals(qapp):
    d = about.WhatsNewDialog(None, "2.3.0", [("New name and logo", "VideoCompare is now VidVsVid.")])
    title = next(w for w in d.findChildren(QLabel) if w.objectName() == "title")
    assert title.text() == "What's new"
    assert "QLabel#title { font-size: 20px; font-weight: 700; }" in about.DIALOG_QSS
    assert not hasattr(about, "Wordmark")                             # the wide-spaced capitals are gone
    d.deleteLater()


# ------------------------------------------------------------------ the picture (overlay)
class FakeSlot(QObject):
    frameReady = Signal()

    def __init__(self, idx, on=False):
        super().__init__()
        self.has_media = self.has_frame = on
        self.dims = (1920, 1080) if on else None
        self.path = f"C:/films/{NAMES[idx]}" if on else None
        self.held, self.hold_tc, self.crop = False, "", None
        self.offset_px = (0.0, 0.0)
        self.active_origin = (0, 0)

    @property
    def active_dims(self):
        return self.dims


class Rec:
    def __init__(self):
        self.texts, self.pixmaps = [], []

    def strings(self):
        return [t for t, _f, _r in self.texts if t]


@pytest.fixture
def rec(monkeypatch):
    r = Rec()

    class Recording(QPainter):
        def drawText(self, *a):
            s = next((x for x in a if isinstance(x, str)), None)
            rect = QRectF(a[0]) if a and isinstance(a[0], (QRectF, QRect)) else None
            r.texts.append((s, QFont(self.font()), rect))
            return super().drawText(*a)

        def drawPixmap(self, *a):
            pm = a[-1]
            r.pixmaps.append((a[0], pm.deviceIndependentSize()))
            return super().drawPixmap(*a)

    monkeypatch.setattr(overlay_mod, "QPainter", Recording)
    return r


def make(loaded=(), size=(1200, 700)):
    slots = [FakeSlot(i, i in loaded) for i in range(3)]
    c = canvas_mod.GLCanvas(slots)
    c.resize(*size)
    c.gl_ok = True
    infos = {i: VideoInfo(path=slots[i].path, summary="") if i in loaded else None for i in range(3)}
    ov = overlay_mod.Overlay(c, lambda i: infos.get(i))
    ov.resize(*size)
    _KEEP.append(c)
    return c, ov


def paint(ov):
    img = QImage(ov.size(), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    ov.render(img)
    return img


# ------------------------------------------------------------------ 3: the brand on the first screen
def test_first_screen_shows_the_logo_above_the_title(qapp, rec):
    _c, ov = make(size=(1200, 700))
    img = paint(ov)
    assert len(rec.pixmaps) == 2                                      # the mark, then the name
    (mark_at, mark_size), (name_at, name_size) = rec.pixmaps
    assert mark_size.height() == overlay_mod.LOGO_MARK_H
    assert abs(name_size.width() / mark_size.width() - 1.215) < 0.03  # the artwork's own proportion
    for at, size in rec.pixmaps:                                      # both centred in the pane
        assert abs(at.x() + size.width() / 2 - 600) <= 1
    title = next(t for t in rec.texts if t[0] == overlay_mod.EMPTY_TITLE)
    assert mark_at.y() < name_at.y() < title[2].top()
    assert name_at.y() + name_size.height() <= title[2].top()         # nothing overlaps the title
    # the logo's two colours really are on the picture
    y = int(mark_at.y() + overlay_mod.LOGO_MARK_H * 0.3)
    left = img.pixelColor(int(mark_at.x() + mark_size.width() * 0.08), y)
    right = img.pixelColor(int(mark_at.x() + mark_size.width() * 0.92), y)
    assert abs(right.red() - 253) < 12 and abs(right.blue() - 61) < 25      # yellow pane
    assert abs(left.red() - left.blue()) < 30 and left.red() > 150          # grey pane


def test_logo_steps_aside_first_when_the_pane_is_small(qapp, rec):
    keys = [k for k, *_r in overlay_mod.Overlay.empty_lines(1200, 700)]
    assert keys == ["logo", "title", "plus", "open", "hint", "more"]
    keys = [k for k, *_r in overlay_mod.Overlay.empty_lines(540, 200)]
    assert keys == ["title", "plus", "open", "hint", "more"]         # every word stays; the logo goes first
    _c, ov = make(size=(540, 200))
    paint(ov)
    assert rec.pixmaps == [] and overlay_mod.EMPTY_TITLE in rec.strings()


def test_no_logo_once_a_video_is_open(qapp, rec):
    _c, ov = make(loaded=(0,), size=(1200, 700))
    paint(ov)
    assert rec.pixmaps == []


def test_first_screen_still_names_the_app_without_the_lettering_file(qapp, rec, monkeypatch):
    monkeypatch.setattr(about, "WORDMARK_FILE", os.path.join(os.path.dirname(__file__), "no-such-file.png"))
    _c, ov = make(size=(1200, 700))
    paint(ov)
    assert len(rec.pixmaps) == 1 and "VidVsVid" in rec.strings()


# ------------------------------------------------------------------ 1: names on the picture
def test_names_on_narrow_pictures_keep_the_part_that_differs(qapp, rec):
    """Three versions side by side in a small window: before, all three labels read "Harbour L... x264.mkv"."""
    _c, ov = make(loaded=(0, 1, 2), size=(540, 300))
    paint(ov)
    labels = [s for s in rec.strings() if "…" in s]
    assert len(labels) == 3 and len(set(labels)) == 3, rec.strings()
    for label, word in zip(labels, ("BluRay", "WEB-DL", "720p")):      # a word only that file has
        assert word in label, label


def test_names_on_wide_pictures_are_whole(qapp, rec):
    _c, ov = make(loaded=(0, 1), size=(1400, 500))
    paint(ov)
    assert NAMES[0] in rec.strings() and NAMES[1] in rec.strings()
