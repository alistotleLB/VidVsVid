"""Design fixes from UI-AUDIT.md in the text drawn over the picture (findings 13, 14, 21, 23 and the drop label in
the free-slot strip). The overlay is rendered offscreen into an image with a recording painter; the canvas is the
real one with stand-in slots and no OpenGL. Nothing here opens a window."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QObject, QRect, QRectF, Qt, Signal  # noqa: E402
from PySide6.QtGui import QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vidvsvid import canvas as canvas_mod  # noqa: E402
from vidvsvid import overlay as overlay_mod  # noqa: E402
from vidvsvid.metadata import VideoInfo  # noqa: E402

_KEEP = []
SUMMARY = "1920×1080 · 24 fps · H.264 · 8-bit"


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


class FakeSlot(QObject):
    frameReady = Signal()

    def __init__(self, idx, on=False):
        super().__init__()
        self.has_media = self.has_frame = on
        self.dims = (1920, 1080) if on else None
        self.path = f"C:/clips/version-{'abc'[idx]}.mp4" if on else None
        self.held, self.hold_tc, self.crop = False, "", None
        self.offset_px = (0.0, 0.0)
        self.active_origin = (0, 0)

    @property
    def active_dims(self):
        return self.dims


class Rec:
    def __init__(self):
        self.texts = []           # (text, font, rect)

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

    monkeypatch.setattr(overlay_mod, "QPainter", Recording)
    return r


def make(loaded=(), size=(1200, 700)):
    slots = [FakeSlot(i, i in loaded) for i in range(3)]
    c = canvas_mod.GLCanvas(slots)
    c.resize(*size)
    c.gl_ok = True
    infos = {i: VideoInfo(path=slots[i].path, summary=SUMMARY) if i in loaded else None for i in range(3)}
    ov = overlay_mod.Overlay(c, lambda i: infos.get(i))
    ov.resize(*size)
    _KEEP.append(c)
    return c, ov


def paint(ov):
    img = QImage(ov.size(), QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    ov.render(img)
    return img


def px(f):
    return f.pixelSize() if f.pixelSize() > 0 else round(f.pointSizeF() * 96 / 72)


# ------------------------------------------------------------------ 14: what the first screen is for
def test_empty_picture_says_what_the_app_is_for(qapp, rec):
    _c, ov = make(size=(540, 200))
    paint(ov)
    s = rec.strings()
    for line in (overlay_mod.EMPTY_TITLE, "+", "Open video A", overlay_mod.EMPTY_HINT, overlay_mod.EMPTY_MORE):
        assert line in s, f"{line!r} missing at 540×200"
    title = next(t for t in rec.texts if t[0] == overlay_mod.EMPTY_TITLE)
    assert px(title[1]) == 17 and title[1].weight() == QFont.DemiBold
    rects = [t[2] for t in rec.texts if t[0] in (overlay_mod.EMPTY_TITLE, overlay_mod.EMPTY_MORE)]
    assert all(r.top() >= 0 and r.bottom() <= 200 for r in rects)
    assert s.index(overlay_mod.EMPTY_TITLE) < s.index("+") < s.index(overlay_mod.EMPTY_HINT) < \
        s.index(overlay_mod.EMPTY_MORE)


def test_empty_lines_drop_when_there_is_no_room(qapp):
    keys = [k for k, *_r in overlay_mod.Overlay.empty_lines(540, 200)]
    assert keys == ["title", "plus", "open", "hint", "more"]
    assert sum(ln[3] for ln in overlay_mod.Overlay.empty_lines(540, 200)) <= 200 - 28
    keys = [k for k, *_r in overlay_mod.Overlay.empty_lines(540, 140)]
    assert "more" not in keys and "open" in keys                 # the second hint goes first
    keys = [k for k, *_r in overlay_mod.Overlay.empty_lines(540, 110)]
    assert keys == ["plus", "open", "hint"]                      # then the title
    narrow = overlay_mod.Overlay.empty_lines(260, 400)
    one_line = next(ln[3] for ln in overlay_mod.Overlay.empty_lines(2000, 400) if ln[0] == "more")
    assert next(ln[3] for ln in narrow if ln[0] == "more") > one_line   # a narrow pane wraps the long line
    keys = [k for k, *_r in overlay_mod.Overlay.empty_lines(900, 600, first=False)]
    assert keys == ["plus", "open", "hint"]                      # a free pane beside open videos: as before


def test_small_empty_picture_paints_without_the_extra_lines(qapp, rec):
    _c, ov = make(size=(540, 140))
    paint(ov)
    s = rec.strings()
    assert overlay_mod.EMPTY_MORE not in s and "Open video A" in s and overlay_mod.EMPTY_HINT in s


# ------------------------------------------------------------------ 21: details line hides with the info panel
def test_hide_details_removes_the_details_line_only(qapp, rec):
    _c, ov = make(loaded=(0, 1))
    paint(ov)
    assert SUMMARY in rec.strings()
    rec.texts.clear()
    ov.hide_details = True
    paint(ov)
    s = rec.strings()
    assert SUMMARY not in s
    assert "A" in s and any("version-a.mp4" in t for t in s)


# ------------------------------------------------------------------ 13: nothing under 12 px
@pytest.mark.parametrize("loaded, size", [((), (540, 200)), ((0, 1, 2), (900, 560)), ((0,), (900, 560))])
def test_no_text_under_12_px(qapp, rec, loaded, size):
    c, ov = make(loaded=loaded, size=size)
    c.slots[0].held = True if loaded else False
    c.slots[0].hold_tc = "00:00:01:00"
    c.roi = (0.2, 0.2, 0.4, 0.4) if loaded else None
    paint(ov)
    assert rec.texts
    small = [(t, px(f)) for t, f, _r in rec.texts if px(f) < 12]
    assert not small, small
    if loaded:
        assert any(t.startswith("❚❚  Held") for t in rec.strings())


def test_three_videos_labels_do_not_overlap(qapp, rec):
    _c, ov = make(loaded=(0, 1, 2), size=(900, 560))
    paint(ov)
    rects = [r for t, _f, r in rec.texts if r is not None and t and t not in ("A", "B", "C")]
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            assert not a.intersects(b), (a, b)


def test_mono_readout_font_is_12_px(qapp):
    assert px(overlay_mod._mono()) == 12


# ------------------------------------------------------------------ drop label over the slim free-slot strip
def test_drop_target_hides_the_panes_own_prompt(qapp, rec):
    c, ov = make(loaded=(0, 1))
    cells = c.compute_cells(*c.size_px())
    strip = next(cl for cl in cells if cl.kind == "empty")
    paint(ov)
    assert any(t.startswith("Open") and "C" in t for t in rec.strings())
    rec.texts.clear()
    c.drop_target = (tuple(strip.rect), "Drop to open as C")
    paint(ov)
    s = rec.strings()
    assert "Drop to open as C" in s
    assert not any(t.startswith("Open") for t in s) and "or drop\na file" not in s


def test_whole_picture_drop_hides_the_empty_prompt(qapp, rec):
    c, ov = make(size=(900, 560))
    c.drop_target = ((0, 0) + c.size_px(), "Drop to open as A")
    paint(ov)
    s = rec.strings()
    assert "Drop to open as A" in s and "Open video A" not in s and overlay_mod.EMPTY_TITLE not in s


# ------------------------------------------------------------------ 23: wording
def test_american_spelling_in_lists(qapp):
    assert "Grayscale" in canvas_mod.DIFF_STYLES
    for words in (canvas_mod.DIFF_STYLES, canvas_mod.CHANNELS, canvas_mod.ENHANCE, canvas_mod.FILTERS):
        for w in words:
            assert "colour" not in w.lower() and "grey" not in w.lower()
