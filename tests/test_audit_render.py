"""Audit fixes in the drawing code (canvas, overlay, widgets, settings). Targets set before the fixes.

No real OpenGL is used: the canvas module's GL is replaced by a stub, and nothing is shown on screen
(QT_QPA_PLATFORM=offscreen)."""
import os

import pytest
from OpenGL import GL as REAL_GL


@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


class StubGL:
    """Every gl* call is a no-op unless overridden; constants come from the real module. No GL context needed."""

    def __init__(self, **over):
        self._over = over

    def __getattr__(self, name):
        if name in self._over:
            return self._over[name]
        real = getattr(REAL_GL, name)
        if name.startswith("gl") and callable(real):
            return lambda *a, **k: None
        return real


@pytest.fixture
def stub_gl(monkeypatch):
    from vidvsvid import canvas as canvas_mod

    def install(**over):
        stub = StubGL(**over)
        monkeypatch.setattr(canvas_mod, "GL", stub)
        return stub
    return install


def _fake_slot_class():
    from PySide6.QtCore import QObject, Signal

    class FakeSlot(QObject):
        frameReady = Signal()

        def __init__(self, on=False):
            super().__init__()
            self.has_media = on
            self.has_frame = on
            self.dims = (1920, 1080) if on else None
            self.offset_px = (0.0, 0.0)
            self.active_origin = (0, 0)
            self.render_scale = 1.0
            self.tex_size = (0, 0)
            self.dirty = True
            self.fmt_internal = REAL_GL.GL_RGBA8
            self.fbo = 1
            self.freed = 0
            self.shut = 0

        @property
        def active_dims(self):
            return self.dims

        @property
        def view_size(self):
            return self.tex_size

        def render_if_needed(self):
            if not (self.has_media and self.dims and self.dirty):
                return False
            w, h = self.dims
            if self.render_scale < 0.999:
                w, h = int(round(w * self.render_scale)), int(round(h * self.render_scale))
            self.tex_size = (w, h)
            self.dirty = False
            return True

        def free_gl(self):
            self.freed += 1

        def shutdown(self):
            self.shut += 1

    return FakeSlot


def _canvas(loaded=()):
    from vidvsvid.canvas import GLCanvas
    FakeSlot = _fake_slot_class()
    slots = [FakeSlot(i in loaded) for i in range(3)]
    c = GLCanvas(slots)
    c.resize(1200, 700)
    c.makeCurrent = lambda: None
    c.doneCurrent = lambda: None
    return c, slots


# ------------------------------------------------------------------ 1: graphics that can't run the app
def test_gl_setup_failure_is_caught_and_explained(qapp, stub_gl):
    def boom(*_a):
        raise RuntimeError("shader compile failed: #version 330 not supported")
    stub_gl(glCreateProgram=boom)
    c, _slots = _canvas()
    c.initializeGL()                                  # must not raise
    assert not c.gl_ok
    assert c.gl_error, "the reason should be kept on the canvas"
    c.paintGL()                                       # GL entry points do nothing
    assert c.capture([0]) == {}


def test_overlay_shows_the_graphics_message(qapp, stub_gl):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QImage

    from vidvsvid.overlay import Overlay

    def boom(*_a):
        raise RuntimeError("no OpenGL 3.3")
    stub_gl(glCreateProgram=boom)
    c, _slots = _canvas()
    c.initializeGL()
    ov = Overlay(c, lambda i: None)
    ov.resize(900, 600)
    img = QImage(900, 600, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    ov.render(img)
    drawn = sum(1 for y in range(0, 600, 4) for x in range(0, 900, 4) if img.pixelColor(x, y).alpha() > 0)
    assert drawn > 50, "nothing was drawn – the picture area stays blank"


# ------------------------------------------------------------------ 2: native-resolution capture while playing small
def test_capture_renders_at_full_size_during_lighter_playback(qapp, stub_gl):
    stub_gl()
    c, slots = _canvas({0})
    s = slots[0]
    s.render_scale = 0.5
    s.render_if_needed()
    assert s.tex_size == (960, 540)
    seen = []
    c.gl_ok = True
    c._begin_pass = lambda: None
    c._tmp_target = lambda w, h: (1, 1)
    c._draw = lambda rect, mode, sa, *a, **k: seen.append(tuple(sa.view_size))
    c._read_rgba16 = lambda w, h: "frame"
    c.defaultFramebufferObject = lambda: 0
    out = c.capture([0], use_crop=False)
    assert out == {0: "frame"}
    assert seen == [(1920, 1080)], f"captured from a {seen} texture instead of the full 1920x1080"
    assert s.render_scale == 0.5, "lighter playback must carry on after the capture"
    assert s.dirty, "the slot must re-render at its playback size afterwards"


# ------------------------------------------------------------------ 3: 8-bit texel read + probe that keeps failing
def test_read_texel_of_8bit_bytes(qapp, stub_gl):
    stub_gl(glReadPixels=lambda *a: bytes([10, 20, 30, 255]))
    c, slots = _canvas({0})
    assert c.read_texel_of(slots[0], 0, 0) == (10 * 257, 20 * 257, 30 * 257)


def test_orientation_probe_error_stops_the_timer(qapp, stub_gl):
    from PySide6.QtCore import QTimer

    from vidvsvid.slot import Slot
    stub_gl()
    c, _slots = _canvas()
    FakeSlot = _fake_slot_class()
    probe = FakeSlot(True)

    def bad():
        raise ValueError("bad read")
    probe.refresh_props = bad
    c._cal = probe
    c._cal_n = 0
    c._cal_timer = QTimer(c)
    c._cal_timer.setInterval(80)
    c._cal_timer.start()
    flip_before = Slot.flip_y
    c._cal_step()                                     # must not raise
    assert not c._cal_timer.isActive()
    assert probe.freed and probe.shut
    assert Slot.flip_y == flip_before


# ------------------------------------------------------------------ 4: diff style names
def test_diff_style_names_do_not_assume_a_is_the_reference():
    from vidvsvid.canvas import DIFF_STYLES
    assert len(DIFF_STYLES) == 4
    assert not any(" A " in f" {s} ".replace(")", " ") for s in DIFF_STYLES), DIFF_STYLES


# ------------------------------------------------------------------ 5: cleanup frees a running orientation probe
def test_cleanup_frees_running_probe(qapp, stub_gl):
    from PySide6.QtCore import QTimer
    stub_gl()
    c, slots = _canvas({0})
    FakeSlot = _fake_slot_class()
    probe = FakeSlot(True)
    c._cal = probe
    c._cal_timer = QTimer(c)
    c._cal_timer.start(80)
    c.gl_ok = True
    c.cleanup()
    assert probe.freed == 1 and probe.shut == 1
    assert not c._cal_timer.isActive()
    assert all(s.freed == 1 for s in slots)


# ------------------------------------------------------------------ 6: sharp icons on high-DPI screens
def test_icons_keep_their_2x_pixels(qapp):
    from PySide6.QtCore import QSize

    from vidvsvid.widgets import make_icon
    ic = make_icon("play")
    assert ic.actualSize(QSize(22, 22)) == QSize(22, 22)
    assert ic.actualSize(QSize(20, 20)) == QSize(20, 20)
    pm = ic.pixmap(QSize(22, 22), 2.0)
    assert pm.width() == 44, "at 200 % the icon is upscaled from 22 px"


# ------------------------------------------------------------------ 7: volume label matches the slider
def test_volume_label_follows_a_restored_zero(qapp):
    from vidvsvid.settings_dialog import SettingsDialog
    d = SettingsDialog()
    d.default_volume.setValue(0)                       # restoring a saved volume of 0
    assert d.default_volume_label.text() == "0 %"
    d.default_volume.setValue(55)
    assert d.default_volume_label.text() == "55 %"


# ------------------------------------------------------------------ 8: graph switches to bit rate when quality is cleared
def test_graph_switches_to_bitrate_when_quality_is_cleared(qapp):
    import numpy as np

    from vidvsvid.widgets import GraphStrip
    g = GraphStrip()
    t = np.linspace(0, 1, 25)
    g.set_quality({1: {"t": t, "vmaf": np.full(25, 90.0), "psnr": np.full(25, 40.0), "ssim": np.full(25, 0.99)}})
    g.set_bitrate({0: {"t": t, "size": np.full(25, 1000), "key": np.zeros(25, dtype=bool)}})
    assert g.mode == "VMAF"
    g.set_quality({})
    assert g.mode == "Bit rate"
