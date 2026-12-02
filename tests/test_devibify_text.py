"""Text people read while working is at least 13 px (design audit, 2026-12-02). 12 px is kept only for true
captions: the grey explanation lines (QLabel property caption=true), group captions, the status bar's hint line and
the read-outs drawn over the picture. Nothing anywhere is under 12 px.

The window is built offscreen (QT_QPA_PLATFORM=offscreen), never shown, with its settings in a temporary .ini file
(never the registry) and the Explorer right-click check switched off."""
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import QSettings, QTimer  # noqa: E402
from PySide6.QtGui import QFont, QPainter  # noqa: E402
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QApplication, QComboBox, QLabel,  # noqa: E402
                               QLineEdit, QListWidget, QTabBar, QTableWidget, QWidget)

from vidvsvid import theme, widgets  # noqa: E402

_KEEP = []
PKG = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vidvsvid")
CAPTION_RULES = {"QStatusBar", "QGroupBox", 'QLabel#muted[caption="true"]'}


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)                    # one application for the whole run (PySide deletes an unreferenced one)
    return app


@pytest.fixture(scope="module")
def W(qapp):
    from vidvsvid import window
    return window


@pytest.fixture(scope="module")
def ini(tmp_path_factory):
    return str(tmp_path_factory.mktemp("settings") / "VidVsVid.ini")


@pytest.fixture(scope="module")
def win(W, ini):
    mp = pytest.MonkeyPatch()
    mp.setattr(W, "make_settings", lambda: QSettings(ini, QSettings.IniFormat))
    mp.setattr(W.MainWindow, "_refresh_shell_entry", lambda self: None)       # reads the registry
    mp.setattr(W.MainWindow, "_on_shell_entry", lambda self, on: None)        # writes the registry
    mp.setattr(W.MainWindow, "_update_detected", lambda self: None)           # background ffmpeg runs
    mp.setattr(W.MainWindow, "_update_engine_label", lambda self: None)
    w = W.MainWindow()
    w.setStyleSheet(theme.build_qss(theme.write_assets()))    # the app's look, this window only
    yield w
    for t in w.findChildren(QTimer):
        t.stop()
    for j in list(w.active_jobs.values()):
        j.cancel()
    for sl in w.slots:
        sl.shutdown()
    w.deleteLater()                      # left to the interpreter's exit, the window crashes it
    QApplication.processEvents()
    del w
    mp.undo()


def px(f):
    return f.pixelSize() if f.pixelSize() > 0 else round(f.pointSizeF() * 96 / 72)


def _rules(qss):
    """[(selector, body)] of a style sheet."""
    return [(s.strip(), b) for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", qss)]


# ------------------------------------------------------------------ the style sheets
def test_global_sheet_base_is_13px():
    base = dict(_rules(theme.QSS))["*"]
    assert re.search(r"font-size:\s*13px", base), base


def test_only_captions_are_12px_in_the_global_sheet():
    small = {sel for sel, body in _rules(theme.QSS) if re.search(r"font-size:\s*12px", body)}
    assert small and small <= CAPTION_RULES, small


def test_no_style_sheet_text_under_12px():
    found = []
    for name in sorted(os.listdir(PKG)):
        if name.endswith(".py"):
            with open(os.path.join(PKG, name), encoding="utf-8") as fh:
                for n in re.findall(r"font-size:\s*(\d+)px", fh.read()):
                    found.append((name, int(n)))
    assert found and all(n >= 12 for _f, n in found), [x for x in found if x[1] < 12]
    assert min((widgets.FS_CAPTION, widgets.FS_BODY, widgets.FS_HEAD, widgets.FS_TITLE, widgets.FS_NUMBER)) >= 12
    assert widgets.FS_BODY == 13


# ------------------------------------------------------------------ the real window and Settings
WORKING = (QAbstractButton, QComboBox, QLabel, QTabBar, QAbstractSpinBox, QLineEdit, QListWidget, QTableWidget)


def _is_caption(w):
    return isinstance(w, QLabel) and bool(w.property("caption"))


def _working_widgets(root):
    out = []
    for w in [root] + root.findChildren(QWidget):
        if not isinstance(w, WORKING):
            continue
        if isinstance(w, QLabel) and not w.text() and w.pixmap() is not None and not w.pixmap().isNull():
            continue                                   # a picture, not text
        out.append(w)
    return out


def test_working_text_in_the_main_window_is_13px(win):
    small = []
    for w in _working_widgets(win):
        w.ensurePolished()
        size = px(w.font())
        if size < (12 if _is_caption(w) else 13):
            small.append((type(w).__name__, w.objectName(), getattr(w, "text", lambda: "")(), size))
    assert not small, small


def test_working_text_in_settings_is_13px(win):
    d = win.settings_dlg
    small = []
    for w in _working_widgets(d):
        w.ensurePolished()
        size = px(w.font())
        if size < (12 if _is_caption(w) else 13):
            small.append((type(w).__name__, w.objectName(), getattr(w, "text", lambda: "")(), size))
    assert not small, small


def test_the_named_working_widgets(win):
    """The examples the audit named: buttons, lists, check boxes, tabs, the info table's values, the side panel."""
    for w in (win.score_btn, win.measure_btn, win.clip_btn, win.ref_combo, win.filter_combo, win.speed_combo,
              win.only_diff, win.scopes_chk, win.tabs.tabBar(), win.meta_table, win.filter_label, win.time_label,
              win.diff_count_label, win.chips[0].name, win.settings_dlg.advanced_chk, win.settings_dlg.nav):
        w.ensurePolished()
        assert px(w.font()) >= 13, (w, px(w.font()))
    for lab in (win.score_intro, win.region_label):    # grey explanations: captions, never under 12
        lab.ensurePolished()
        assert _is_caption(lab) and px(lab.font()) == 12


def test_status_messages_are_body_text(win):
    """What a job is doing, and why Measure did not run, is read while working: not a caption."""
    for lab in (win.score_status, win.clip_status, win.measure_status, win.align_status, *win.bars_labels):
        lab.ensurePolished()
        assert not _is_caption(lab) and px(lab.font()) >= 13, lab.text()


# ------------------------------------------------------------------ hand-drawn controls
def test_graph_mode_chips_are_body_text(qapp, monkeypatch):
    texts = []

    class Recording(QPainter):
        def drawText(self, *a):
            s = next((x for x in a if isinstance(x, str)), None)
            texts.append((s, QFont(self.font())))
            return super().drawText(*a)

    monkeypatch.setattr(widgets, "QPainter", Recording)
    g = widgets.GraphStrip()
    g.resize(800, g.HEIGHT)
    t = np.linspace(0, 10, 50)
    g.set_quality({1: {"t": t, "vmaf": np.full(50, 90.0), "psnr": np.full(50, 40.0), "ssim": np.full(50, 0.98)}})
    g.grab()
    chips = [(s, f) for s, f in texts if s in widgets.GraphStrip.MODES]
    assert chips
    for s, f in chips:
        assert px(f) >= 13, (s, px(f))
