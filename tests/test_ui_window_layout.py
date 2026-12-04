"""Design audit fixes in the main window's layout and words (UI-AUDIT.md findings 1, 3, 7, 12, 14, 16, 20, 21, 22,
23 and 24), 2026-12-01.

The window is built offscreen (QT_QPA_PLATFORM=offscreen), never shown, with its settings in a temporary .ini file
(never the registry) and the Explorer right-click check switched off. Messages are recorded, never opened. Jobs are
replaced by a stand-in that runs only when the test says so, on the test's own thread."""
import inspect
import os
import re
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QPointF, QSettings, Qt, QTimer, Signal  # noqa: E402
from PySide6.QtGui import QKeySequence, QMouseEvent, QShortcut  # noqa: E402
from PySide6.QtWidgets import (QAbstractButton, QApplication, QComboBox, QGridLayout, QGroupBox,  # noqa: E402
                               QLabel, QWidget)

from vidvsvid import theme, util  # noqa: E402

_KEEP = []


# ------------------------------------------------------------------ fixtures (as in test_ui_window_behaviour.py)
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


FONT_FILES = ("segoeui.ttf", "segoeuib.ttf", "segoeuisb.ttf", "consola.ttf")


@pytest.fixture(scope="module")
def fonts(qapp):
    """The offscreen platform knows no fonts at all (every letter is a 12 px box), so widths measured there mean
    nothing. Load Windows' own Segoe UI and Consolas for this module, as the real window uses them."""
    from PySide6.QtGui import QFontDatabase
    folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    ids = [QFontDatabase.addApplicationFont(os.path.join(folder, f)) for f in FONT_FILES
           if os.path.isfile(os.path.join(folder, f))]
    ids = [i for i in ids if i >= 0]
    # offscreen Qt draws in the Fusion style; the app runs in Windows 11's, whose number boxes are much wider
    old = qapp.style().name()
    qapp.setStyle("windows11")
    yield bool(ids)
    qapp.setStyle(old)
    for i in ids:
        QFontDatabase.removeApplicationFont(i)


@pytest.fixture
def real_fonts(fonts):
    if not fonts:
        pytest.skip("Segoe UI is not installed: widths cannot be measured")


@pytest.fixture(scope="module")
def win(W, ini, fonts):
    mp = pytest.MonkeyPatch()
    mp.setattr(W, "make_settings", lambda: QSettings(ini, QSettings.IniFormat))
    mp.setattr(W.MainWindow, "_refresh_shell_entry", lambda self: None)       # reads the registry
    mp.setattr(W.MainWindow, "_on_shell_entry", lambda self, on: None)        # writes the registry
    mp.setattr(W.MainWindow, "_update_detected", lambda self: None)           # background ffmpeg runs
    mp.setattr(W.MainWindow, "_update_engine_label", lambda self: None)
    w = W.MainWindow()
    w.setStyleSheet(theme.build_qss(theme.write_assets()))    # the app's look (fonts decide widths), this window only
    w._orig_tools = (w.ffprobe, w.ffmpeg)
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


@pytest.fixture
def msgs(monkeypatch):
    """Every message the window shows, as dicts; nothing is opened."""
    calls = []
    from vidvsvid import dialogs
    monkeypatch.setattr(dialogs, "message", lambda _p, title, text, details=None, kind="info": calls.append(
        {"title": title, "text": text, "details": details, "kind": kind}))
    return calls


@pytest.fixture(autouse=True)
def clean(request):
    yield
    if "win" not in request.fixturenames:
        return
    w = request.getfixturevalue("win")
    for j in list(w.active_jobs.values()):
        j.cancel()
    w.active_jobs.clear()
    w._after_bars = None
    for s in w.slots:
        s.has_media = s.has_frame = s.held = False
        s.path = s.dims = s.coded = None
        s.fps = 0.0
    w._pending_session = None
    w._align_busy = False
    w._measuring = False
    w.quality, w.quality_ref = {}, None
    w.infos = {0: None, 1: None, 2: None}
    w.ffprobe, w.ffmpeg = w._orig_tools
    w.playing = False
    w.canvas.ref = 0
    w.canvas.roi = None
    w._end_score_ui()
    w._update_actions()
    w._update_side_visible()


def fake_loaded(w, slots, dims=None, frame=False, paths=None):
    for i in slots:
        s = w.slots[i]
        s.has_media, s.dims, s.has_frame = True, dims, frame
        s.path = (paths or {}).get(i, f"video{i}.mp4")
    w._update_actions()


class StandInJob(QObject):
    """Stands in for jobs.Job: records the work and runs it only when the test calls finish()."""
    progress = Signal(float, str)
    done = Signal(object)
    failed = Signal(str)
    finished = Signal()             # (jobs.Job's last signal; a stand-in never sends it)
    started = []

    def __init__(self, fn, name="job"):
        super().__init__()
        self.fn, self.name, self.cancelled, self.running = fn, name, False, False

    def start(self):
        self.running = True
        StandInJob.started.append(self)
        return self

    def cancel(self):
        self.cancelled = True

    def report(self, frac, text=""):
        self.progress.emit(float(frac), text)

    def check(self):
        pass

    def fail(self, msg):
        self.running = False
        self.failed.emit(msg)


@pytest.fixture
def stand_in(W, monkeypatch):
    StandInJob.started = []
    monkeypatch.setattr(W.jobs, "Job", StandInJob)
    yield StandInJob.started
    for j in StandInJob.started:             # (left to the garbage collector at exit, they crash the interpreter)
        j.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    StandInJob.started = []


def lay_out(w, width, height):
    """Size the window and run its layouts, without showing it."""
    w.resize(width, height)
    w._fit_side_panel()
    w._fit_narrow()
    for lay in [w.layout()] + [x.layout() for x in w.findChildren(QWidget) if x.layout() is not None]:
        lay.activate()
    w._fit_toolbar_words()
    for lay in [w.layout()] + [x.layout() for x in w.findChildren(QWidget) if x.layout() is not None]:
        lay.activate()


def grid_pos(grid, w):
    r, c, _rs, _cs = grid.getItemPosition(grid.indexOf(w))
    return r, c


# ------------------------------------------------------------------ finding 1: the score says it is running at once
def test_1_score_shows_running_while_black_bars_are_measured_first(win, stand_in, monkeypatch):
    fake_loaded(win, [0, 1], dims=(1920, 1080))
    monkeypatch.setattr(win, "ffmpeg", "ffmpeg.exe")
    monkeypatch.setattr(win, "_commit_holds", lambda *_a: None)
    win._bars_measured = {0, 1}
    win.active_jobs["bars0"] = StandInJob(lambda _j: None, "bars0")     # A's black bars are still being measured
    win.score_videos()                                  # waits for that measurement first
    assert win.score_status.text() == "Measuring black bars first…"
    assert win.score_view.running
    assert not win.score_progress.isHidden() and (win.score_progress.minimum(), win.score_progress.maximum()) == (0, 0)
    assert not win.score_btn.isEnabled() and win.score_cancel.isEnabled()
    win._update_actions()                               # nothing else turns Score back on meanwhile
    assert not win.score_btn.isEnabled()
    win.cancel_score()
    assert not win.score_view.running and win.score_progress.isHidden() and win._after_bars is None
    assert win.score_btn.isEnabled()


def test_1_score_busy_bar_until_real_progress_then_ends(win, stand_in, monkeypatch):
    fake_loaded(win, [0, 1], dims=(1920, 1080))
    monkeypatch.setattr(win, "ffmpeg", "ffmpeg.exe")
    monkeypatch.setattr(win, "_commit_holds", lambda *_a: None)
    win._bars_measured = {0, 1}
    win.crop_coded = {0: None, 1: None, 2: None}
    win.score_videos()
    job = next(j for j in stand_in if j.name == "score")
    assert win.score_view.running and (win.score_progress.minimum(), win.score_progress.maximum()) == (0, 0)
    job.report(0.25, "point 6 of 24")
    assert win.score_progress.maximum() == 1000 and win.score_progress.value() == 250
    job.fail("The versions have no part in common – check the time offsets in Tune.")
    assert not win.score_view.running and win.score_progress.isHidden()


def test_1_the_reference_list_knows_the_file_names(win):
    # (the score cards carried the names too until 2026-12-02; Ali had them removed from the cards)
    fake_loaded(win, [0, 1], paths={0: r"C:\v\Master.mov", 1: r"C:\v\Delivery.mkv"})
    win._after_slots_changed()
    assert [win.ref_combo.itemText(i) for i in range(3)] == ["A · Master.mov", "B · Delivery.mkv", "C"]
    win.slots[1].has_media = False
    win._after_slots_changed()
    assert [win.ref_combo.itemText(i) for i in range(3)] == ["A · Master.mov", "B", "C"]
    assert not hasattr(win.score_view, "names")


# ------------------------------------------------------------------ finding 3: the side panel never scrolls sideways
@pytest.mark.parametrize("width", [900, 960, 1000, 1020, 1040, 1100])
def test_3_side_panel_content_fits_without_sideways_scrolling(win, W, width, real_fonts):
    fake_loaded(win, [0, 1, 2], paths={0: r"C:\v\Master.mov", 1: r"C:\v\Delivery.mkv", 2: r"C:\v\Web proxy.mp4"})
    win._after_slots_changed()
    lay_out(win, width, 700)
    side = W.side_width(width)
    for sc in (win.analyze_scroll, win.tune_scroll):
        assert sc.horizontalScrollBarPolicy() == Qt.ScrollBarAlwaysOff
        need = sc.widget().minimumSizeHint().width()
        assert need <= side - 14, f"{width}: needs {need} px in a {side} px panel"
    narrow = side < W.NARROW_SIDE                       # 440: the full Score row needs about 420 px
    assert (W.NARROW_SIDE, side < W.NARROW_SIDE) == (440, width < 1040)
    assert win.score_btn.text() == ("Score videos" if narrow else "Score videos  (Ctrl+K)")
    assert win.measure_btn.text() == ("Measure frame" if narrow else "Measure this frame  (M)")
    grid = win.score_btn.parentWidget().layout()     # no sample-points list any more: Score videos, then Cancel
    assert grid_pos(grid, win.score_btn) == (1, 0) and grid_pos(grid, win.score_cancel) == (1, 1)
    assert not hasattr(win, "score_samples")
    assert "Ctrl+K" in win.score_btn.toolTip() and "(M)" in win.measure_btn.toolTip()
    win.slots[2].has_media = False
    win._after_slots_changed()


def test_3_long_bar_results_wrap(win):
    assert all(lab.wordWrap() for lab in win.bars_labels)


# ------------------------------------------------------------------ finding 7: the lists of the second bar are named
def test_7_zoom_filter_and_channel_are_labelled(win):
    h2 = win._bar_view.layout()
    for lab, text, combo in ((win.filter_label, "Zoom filter", win.filter_combo),
                             (win.channel_label, "Channel", win.channel_combo)):
        assert isinstance(lab, QLabel) and lab.text() == text and lab.objectName() == "muted"
        assert h2.indexOf(lab) == h2.indexOf(combo) - 1


@pytest.mark.parametrize("width", [900, 1100, 1480])
def test_7_second_bar_is_never_squeezed(win, width, real_fonts):
    lay_out(win, width, 700)
    bar = win._bar_view
    lay = bar.layout()
    assert lay.sizeHint().width() <= bar.width()
    for k in range(lay.count()):
        w = lay.itemAt(k).widget()
        if w is not None and not w.isHidden():
            assert w.width() >= w.minimumSizeHint().width(), w
            if isinstance(w, (QLabel, QAbstractButton)):
                assert w.width() >= w.sizeHint().width(), (width, w.text() if hasattr(w, "text") else w)
    if width >= 1480:
        assert not win.filter_label.isHidden() and not win.channel_label.isHidden()


# ------------------------------------------------------------------ finding 12: measure this frame
def test_12_measure_shows_busy_then_the_frame_then_stale(win, W, monkeypatch):
    fake_loaded(win, [0, 1], dims=(64, 36), frame=True)
    win.slots[0].fps = 25.0
    win.t = (300 + 0.25) / 25.0                         # frame 300 = 00:00:12:00
    rng = np.random.default_rng(1)
    frames = {i: rng.integers(0, 65535, (36, 64, 4), dtype=np.uint16) for i in (0, 1)}
    monkeypatch.setattr(win.canvas, "capture", lambda *a, **k: dict(frames))
    win.measure()
    assert not win.measure_btn.isEnabled() and win.metrics_view._busy == "Measuring…"
    win.measure()                                       # pressed again (M): ignored while measuring
    end = time.monotonic() + 5
    while win.metrics_view._busy and time.monotonic() < end:
        QApplication.processEvents()
    assert win.metrics_view._busy is None and win.measure_btn.isEnabled()
    tc = W.fmt_tc(win.t, 25.0)
    assert win.metrics_view.frame == tc and win.metrics_view._stale is None
    assert 1 in win.metrics_view.results
    win.t = (301 + 0.25) / 25.0
    win._update_time_label()
    assert win.metrics_view._stale == f"Measured at {tc}. Press M to measure this frame."
    win.t = (300 + 0.25) / 25.0
    win._update_time_label()
    assert win.metrics_view._stale is None


# ------------------------------------------------------------------ finding 14: no side panel before a video opens
def test_14_side_panel_hidden_until_a_video_opens(win):
    win.panel_btn.setChecked(True)
    win._after_slots_changed()
    assert win.side.isHidden() and win.panel_btn.isChecked()
    fake_loaded(win, [0])
    win._after_slots_changed()
    assert not win.side.isHidden()
    win.panel_btn.setChecked(False)                      # the user closes it: that is the preference
    assert win.side.isHidden()
    win._save_settings()
    assert win.settings.value("panel", type=bool) is False
    win.panel_btn.setChecked(True)
    win.slots[0].has_media = False
    win._after_slots_changed()
    assert win.side.isHidden() and win.panel_btn.isChecked()
    win._save_settings()
    assert win.settings.value("panel", type=bool) is True


def test_14_saved_closed_panel_stays_closed_when_a_video_opens(win):
    win.settings.setValue("panel", False)
    win._restore_settings()
    fake_loaded(win, [0])
    win._after_slots_changed()
    assert win.side.isHidden() and not win.panel_btn.isChecked()
    win.settings.setValue("panel", True)
    win._restore_settings()
    assert not win.side.isHidden()


def test_14_tour_shows_the_side_panel_for_its_step(win):
    win.panel_btn.setChecked(True)
    win._after_slots_changed()
    assert win.side.isHidden()
    steps = win.tour_steps()
    side_step = next(k for k, s in enumerate(steps) if s[1] == "See which is better")
    steps[side_step][0]()                                # the tour asks where its fourth step points
    assert not win.side.isHidden()
    steps[side_step + 1][0]()                            # next step: back as it was
    assert win.side.isHidden()
    steps[side_step][0]()
    win._tour_finished(False)                            # skipped while the panel was up
    assert win.side.isHidden() and win.panel_btn.isChecked()


# ------------------------------------------------------------------ finding 16: tone map, words, Settings window
def test_16_tone_map_names_and_values(win):
    from vidvsvid.settings_dialog import TONEMAPS
    tm = win.tm_combo
    assert [tm.itemText(i) for i in range(tm.count())] == [
        "Auto (recommended)", "BT.2390 (broadcast standard)", "Spline", "Hable (film look)", "Reinhard", "Möbius",
        "Clip (highlights cut off)"]
    assert [tm.itemData(i) for i in range(tm.count())] == ["auto", "bt.2390", "spline", "hable", "reinhard",
                                                          "mobius", "clip"]
    assert [v for _l, v in TONEMAPS] == [tm.itemData(i) for i in range(tm.count())]


def test_16_tone_map_saved_and_applied_by_engine_word(win, monkeypatch):
    applied = []
    for s in win.slots:
        monkeypatch.setattr(s, "set_option", lambda k, v, s=s: applied.append((k, v)))
    win.settings.setValue("tonemap", "hable")            # as an older build saved it
    win._restore_settings()
    assert win.tm_combo.currentText() == "Hable (film look)" and win.tm_combo.currentData() == "hable"
    applied.clear()
    win.tm_combo.setCurrentIndex(win.tm_combo.findData("bt.2390"))
    assert ("tone-mapping", "bt.2390") in applied
    win._save_settings()
    assert win.settings.value("tonemap", type=str) == "bt.2390"
    win.settings.setValue("tonemap", "nonsense")
    win._restore_settings()
    assert win.tm_combo.currentData() == "auto"
    win.tm_combo.setCurrentIndex(0)


def test_16_decoder_words_are_plain(win, monkeypatch):
    fake_loaded(win, [0, 1])
    monkeypatch.setattr(win.slots[0], "hwdec_current", lambda: "nvdec")
    monkeypatch.setattr(win.slots[1], "hwdec_current", lambda: None)
    win._report_decoders()
    t = win.hw_status.text()
    assert "A: graphics card – nvdec" in t and "B: processor" in t and "GPU" not in t and "CPU" not in t
    for ok in (True, False):
        win.gpuDecodeReady.emit(ok)
        t = win.gpu_decode_note.text()
        assert "GPU" not in t and "CPU" not in t and "graphics card" in t
    assert "processor" in t


def test_16_settings_window_remembers_advanced_and_its_size(win):
    d = win.settings_dlg
    win.settings.remove("settings_advanced")
    win._restore_settings()
    assert not d.advanced_chk.isChecked()                # never chosen: off
    d.advanced_chk.setChecked(True)
    win._save_settings()
    assert win.settings.value("settings_advanced", type=bool) is True
    d.advanced_chk.setChecked(False)
    win._restore_settings()
    assert d.advanced_chk.isChecked()
    d.resize(700, 520)                                   # (the offscreen screen is only 800×600)
    d.show()
    d.close()                                            # closing remembers the size
    assert win.settings.value("settings_geometry") is not None
    d.resize(780, 640)
    win._restore_settings()
    assert (d.width(), d.height()) == (700, 520)
    d.resize(780, 640)
    d.advanced_chk.setChecked(False)
    win.settings.remove("settings_geometry")


def test_16_settings_wheel_is_guarded(win):
    from PySide6.QtCore import QPoint
    from PySide6.QtGui import QWheelEvent
    d = win.settings_dlg
    d.set_advanced(True)
    before = d.tm_combo.currentIndex()
    ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, -120), Qt.NoButton, Qt.NoModifier,
                     Qt.NoScrollPhase, False)
    QApplication.sendEvent(d.tm_combo, ev)
    assert d.tm_combo.currentIndex() == before
    d.set_advanced(False)


def test_16_settings_label_column_does_not_move(win):
    d = win.settings_dlg
    grids = [p.findChild(QGridLayout) or p.layout().itemAt(3).layout() for p in
             (d.stack.widget(i) for i in range(d.stack.count()))]
    widths = {g.columnMinimumWidth(0) for g in grids}
    assert len(widths) == 1 and widths.pop() > 0
    col = grids[0].columnMinimumWidth(0)
    for g in grids:
        for k in range(g.count()):
            w = g.itemAt(k).widget()
            r, c, _rs, cs = g.getItemPosition(k)
            if isinstance(w, QLabel) and c == 0 and cs == 1:
                w.ensurePolished()
                assert w.sizeHint().width() <= col, w.text()


# ------------------------------------------------------------------ finding 20: timecode at the real frame rate
def test_20_views_get_the_reference_frame_rate(win):
    fake_loaded(win, [0, 1])
    win.slots[0].fps, win.slots[1].fps = 24.0, 50.0
    win._update_timeline()
    assert win.timeline._fps == win.graph._fps == win.clip_view._fps == 24.0
    win.ref_combo.setCurrentIndex(1)
    assert win.timeline._fps == win.graph._fps == win.clip_view._fps == 50.0
    win.ref_combo.setCurrentIndex(0)


def test_20_score_notes_use_the_real_frame_rate(W):
    src = inspect.getsource(W.MainWindow._score_work)
    assert not re.search(r"fmt_tc\([^)]*,\s*25\)", src)


# ------------------------------------------------------------------ finding 21: details line under an open info panel
def test_21_overlay_hides_details_while_the_info_panel_is_open(win):
    from vidvsvid.metadata import VideoInfo
    info = VideoInfo(path=r"C:\v\Master.mov", source="ffprobe", sections=[("General", [("File name", "Master.mov")])])
    keep = win._info_open
    try:
        win.infos = {0: info, 1: None, 2: None}
        win._info_open = True
        win._fit_info()
        assert win.overlay.hide_details is True
        win.toggle_info()
        assert win.overlay.hide_details is False
        win.toggle_info()
        win.infos = {0: None, 1: None, 2: None}
        win._fit_info()
        assert win.overlay.hide_details is False
    finally:
        win._info_open = keep


# ------------------------------------------------------------------ finding 22: info panel leftovers
def test_22_only_differences_is_remembered(win):
    win.only_diff.setChecked(True)
    win._save_settings()
    assert win.settings.value("info_only_diff", type=bool) is True
    win.only_diff.setChecked(False)
    win._restore_settings()
    assert win.only_diff.isChecked()
    win.only_diff.setChecked(False)
    win._save_settings()


def _infos():
    from vidvsvid.metadata import VideoInfo
    rows = [(f"Row {k}", f"value {k}") for k in range(30)]
    return {0: VideoInfo(path=r"C:\v\Master.mov", source="ffprobe", sections=[("General", rows)]),
            1: VideoInfo(path=r"C:\v\Delivery.mkv", source="ffprobe", sections=[("General", rows[:-1] + [("x", "y")])]),
            2: None}


def drag(widget, y0, y1, double=False):
    for kind, y in ((QEvent.MouseButtonPress, y0), (QEvent.MouseMove, y1), (QEvent.MouseButtonRelease, y1)):
        btn = Qt.NoButton if kind == QEvent.MouseMove else Qt.LeftButton
        ev = QMouseEvent(kind, QPointF(10, 3), QPointF(10, y), btn, Qt.LeftButton if kind == QEvent.MouseMove
                         else Qt.NoButton if kind == QEvent.MouseButtonRelease else Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(widget, ev)


def test_22_info_panel_height_can_be_dragged(win):
    from vidvsvid.widgets import INFO_ROW
    keep = win._info_open
    try:
        lay_out(win, 1480, 920)
        win.infos = _infos()
        win._info_open = True
        win._refresh_meta()
        lay_out(win, 1480, 920)
        edge = win.info_edge
        assert edge.height() == 6 and edge.cursor().shape() == Qt.SizeVerCursor
        assert win.info_panel.layout().indexOf(edge) == 0                 # above the heading
        h0 = win.meta_table.height()
        drag(edge, 500, 440)                                             # up: the table grows
        assert win.meta_table.height() == h0 + 60
        assert win.settings.value("info_height", type=int) == h0 + 60
        drag(edge, 500, 9000)                                            # far down: two rows at least
        assert win.meta_table.height() == 2 * INFO_ROW
        drag(edge, 500, -9000)                                           # far up: the picture keeps 200 px
        lay_out(win, 1480, 920)
        assert win.canvas.height() >= 200 - 1
        QApplication.sendEvent(edge, QMouseEvent(QEvent.MouseButtonDblClick, QPointF(10, 3), QPointF(10, 3),
                                                 Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
        assert win._info_user_h == 0 and win.settings.value("info_height", type=int) == 0
        win._fit_info()
        assert win.meta_table.height() == h0                             # automatic again
    finally:
        win.infos = {0: None, 1: None, 2: None}
        win._info_open = keep
        win._refresh_meta()


def test_22_small_window_starts_folded_unless_chosen(win):
    keep, keep_min = win._info_open, win.minimumSize()
    win.setMinimumSize(900, 560)                         # as on a small screen
    try:
        win.settings.remove("info_open")
        win.resize(1100, 600)
        win._restore_settings()
        assert win._info_open is False
        win.resize(1100, 700)
        win._restore_settings()
        assert win._info_open is True
        win.settings.setValue("info_open", True)
        win.resize(1100, 600)
        win._restore_settings()
        assert win._info_open is True
    finally:
        win._info_open = keep
        win.settings.remove("info_open")
        win.setMinimumSize(keep_min)


# ------------------------------------------------------------------ Pro tools hidden (Ali, 2026-12-02)
@pytest.mark.skipif(util.PRO_TOOLS, reason="checks the build without the Pro tools")
def test_pro_tools_hidden(win):
    """"Measure this frame" and "Whole clip" are kept for a Pro version but hidden: no section, no keys, no
    Shift-drag region; the Reference choice sits in the Difference view instead."""
    assert win.frame_tools.isHidden() and win.clip_group.isHidden()
    keys = [k for _g, rows in win.shortcut_groups() for k, _what in rows]
    assert "M" not in keys and "Ctrl+R" not in keys
    box = win.ref_combo.parentWidget()
    assert isinstance(box, QGroupBox) and box.title() == "Difference view"
    assert win.ref_label.parentWidget() is box and not win.ref_combo.isHidden()


# ------------------------------------------------------------------ finding 23: wording
def test_23_wording(win):
    region = "Shift-drag to measure a region · " if util.PRO_TOOLS else ""      # regions are a hidden Pro tool
    assert win.STATUS_HINT == ("Scroll to zoom · Drag to move · " + region + "Double-click for "
                               "100 % · F1–F5 change layout · 1, 2, 3 show one video · I and O mark a range")
    assert win.hud_btn.toolTip() == "Labels on the picture  (H)"
    assert win.pix_btn.toolTip() == "Pixel values under the pointer  (P)"
    assert win.roi_btn.text() == "Clear region"
    texts = [lab.text() for lab in win.findChildren(QLabel)]
    assert "Highlight above" in texts and "Highlight ≥" not in texts
    win._set_engine(True)
    assert win.engine_label.text() == "Measures VMAF, PSNR and SSIM on every frame."
    tip =win.align_btn.property("vcTip") or win.align_btn.toolTip()
    assert tip.startswith("Lines up the timing by matching movement around this point, then lines up the position "
                          "on this frame.")


def test_23_reference_list_names_the_files(win):
    fake_loaded(win, [0, 1], paths={0: r"C:\v\Master.mov", 1: r"C:\v\Delivery.mkv"})
    win._after_slots_changed()
    rc = win.ref_combo
    assert [rc.itemText(i) for i in range(3)] == ["A · Master.mov", "B · Delivery.mkv", "C"]
    win.slots[1].has_media = False
    win._after_slots_changed()
    assert rc.itemText(1) == "B"


BRITISH = re.compile(r"\b(colour\w*|grey\w*|analys(e|ed|ing)\b|artefact\w*|posteris\w*|centre\w*|behaviour\w*)",
                     re.I)


def _visible_words(root):
    out = []
    for w in root.findChildren(QWidget) + [root]:
        if isinstance(w, QLabel):
            out.append(w.text())
        if isinstance(w, QAbstractButton):
            out.append(w.text())
        if isinstance(w, QGroupBox):
            out.append(w.title())
        if isinstance(w, QComboBox):
            out += [w.itemText(i) for i in range(w.count())]
        out.append(w.toolTip())
    return out


def test_23_american_spelling_everywhere(win):
    words = _visible_words(win) + _visible_words(win.settings_dlg) + [win.STATUS_HINT]
    from vidvsvid import settings_dialog
    words += [label for label, _c in settings_dialog.BACKGROUNDS]
    bad = sorted({m.group(0) for t in words for m in BRITISH.finditer(t or "")})
    assert not bad, bad


# ------------------------------------------------------------------ finding 24: menu
def test_24_menu_has_guide_shortcuts_and_exit(win, monkeypatch, W):
    calls = []
    monkeypatch.setattr(W.about.AboutDialog, "_guide", lambda self: calls.append("guide"))
    monkeypatch.setattr(W.about, "shortcuts", lambda parent, groups: calls.append(("keys", parent, groups)))
    win._fill_file_menu()
    top = win.file_menu.actions()
    top_names = [a.text() for a in top]
    assert top_names[-1] == "Exit\tAlt+F4" and top_names[-2] == "Close all videos" and top[-3].isSeparator()
    for gone in ("Take the tour", "User guide", "What's new", "About VidVsVid"):
        assert gone not in top_names                    # the help items live under Help only
    acts = next(a.menu() for a in top if a.menu() and a.text() == "Help").actions()
    names = [a.text() for a in acts]
    assert [n for n in names if n] == ["Take the tour", "User guide", "Keyboard shortcuts…\tCtrl+/", "What's new",
                                       "About VidVsVid"]
    k = names.index("Take the tour")
    acts[k + 1].trigger()
    acts[k + 2].trigger()
    assert calls[0] == "guide" and calls[1][0] == "keys" and calls[1][1] is win
    groups = calls[1][2]
    assert [g for g, _rows in groups] == ["Playback", "View", "Measure and compare", "Files and windows"]
    listed = {k_ for _g, rows in groups for keys, _what in rows for k_ in keys.split(" / ")}
    for key in win.shortcut_keys:
        assert win._key_label(key) in listed, key
    assert any(s.key() == QKeySequence("Ctrl+/") for s in win.findChildren(QShortcut))


def test_24_exit_closes_the_window(win, monkeypatch):
    closed = []
    monkeypatch.setattr(win, "close", lambda: closed.append(1))
    win._fill_file_menu()
    win.file_menu.actions()[-1].trigger()
    assert closed == [1]


def test_24_dark_title_bar_from_util(W):
    src = inspect.getsource(W.MainWindow.showEvent)
    assert "dark_title_bar" in src and "DwmSetWindowAttribute" not in src


# ------------------------------------------------------------------ camera button
def test_camera_tooltip_names_its_key(win):
    assert win.shot_btn.toolTip() == "Save or copy a picture of the comparison  (Ctrl+S)"
