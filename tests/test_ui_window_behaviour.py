"""Design audit fixes in the main window's behaviour (UI-AUDIT.md findings 2, 4, 5, 10, 11, 15 and 17), 2026-12-01.

The window is built offscreen (QT_QPA_PLATFORM=offscreen), never shown, with its settings in a temporary .ini file
(never the registry) and the Explorer right-click check switched off. Messages are recorded, never opened. Jobs are
replaced by a stand-in that runs only when the test says so, on the test's own thread."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import (QCoreApplication, QEvent, QMimeData, QObject, QPoint, QPointF, QSettings, Qt,  # noqa: E402
                            QTimer, QUrl, Signal)
from PySide6.QtGui import (QColor, QDragEnterEvent, QDragLeaveEvent, QDragMoveEvent, QDropEvent, QImage,  # noqa: E402
                           QKeyEvent, QMouseEvent, QPainter, QPixmap, QWheelEvent)
from PySide6.QtWidgets import (QApplication, QComboBox, QScrollArea, QSlider, QSpinBox, QVBoxLayout,  # noqa: E402
                               QWidget)

from vidvsvid import jobs  # noqa: E402

_KEEP = []


# ------------------------------------------------------------------ fixtures (as in test_audit_window.py)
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
    for s in w.slots:
        s.has_media = s.has_frame = s.held = False
        s.path = s.dims = s.coded = None
    w._pending_session = None
    w._align_busy = False
    w.quality, w.quality_ref = {}, None
    w.infos = {0: None, 1: None, 2: None}
    w.ffprobe, w.ffmpeg = w._orig_tools
    w.playing = False
    w.canvas.roi = None
    w.canvas.drop_target = None
    while QApplication.overrideCursor() is not None:
        QApplication.restoreOverrideCursor()
    w._update_actions()


def fake_loaded(w, slots, dims=None, frame=False):
    for i in slots:
        s = w.slots[i]
        s.has_media, s.path, s.dims, s.has_frame = True, f"video{i}.mp4", dims, frame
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

    def finish(self):
        try:
            res = self.fn(self)
        except Exception as e:  # noqa: BLE001
            self.running = False
            self.failed.emit(str(e))
            return
        self.running = False
        self.done.emit(res)


@pytest.fixture
def stand_in(W, monkeypatch):
    StandInJob.started = []
    monkeypatch.setattr(W.jobs, "Job", StandInJob)
    yield StandInJob.started
    for j in StandInJob.started:             # (left to the garbage collector at exit, they crash the interpreter)
        j.deleteLater()
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    StandInJob.started = []


def wheel(widget, dy=-120):
    ev = QWheelEvent(QPointF(5, 5), QPointF(5, 5), QPoint(0, 0), QPoint(0, dy), Qt.NoButton, Qt.NoModifier,
                     Qt.NoScrollPhase, False)
    QApplication.sendEvent(widget, ev)


def key(widget, k):
    QApplication.sendEvent(widget, QKeyEvent(QEvent.KeyPress, k, Qt.NoModifier))


def value(w):
    return w.currentIndex() if isinstance(w, QComboBox) else w.value()


# ------------------------------------------------------------------ finding 2: the wheel scrolls, it does not edit
def test_2_wheel_over_unfocused_side_panel_controls_changes_nothing(win):
    win.style_combo.setCurrentIndex(1)
    win.gain_slider.setValue(50)
    for w in (win.off_t[0], win.off_x[1], win.thresh_spin, win.style_combo, win.ref_combo, win.gain_slider):
        before = value(w)
        wheel(w, -120)
        wheel(w, 120)
        wheel(w, 120)
        assert value(w) == before, w
    assert win.off_t[0].focusPolicy() == Qt.StrongFocus and win.thresh_spin.focusPolicy() == Qt.StrongFocus


def test_2_wheel_changes_a_control_that_has_the_keyboard(win, monkeypatch):
    from vidvsvid import wheel as wheel_mod
    monkeypatch.setattr(wheel_mod, "has_keyboard", lambda w: w is win.thresh_spin)
    before = win.thresh_spin.value()
    wheel(win.thresh_spin, 120)
    assert win.thresh_spin.value() != before
    win.thresh_spin.setValue(before)


def test_2_wheel_scrolls_the_panel_around_the_control(qapp):
    from vidvsvid import wheel as wheel_mod
    area = QScrollArea()
    inner = QWidget()
    lay = QVBoxLayout(inner)
    spin, combo, slider = QSpinBox(), QComboBox(), QSlider(Qt.Horizontal)
    combo.addItems(["one", "two", "three"])
    combo.setCurrentIndex(1)
    spin.setRange(0, 100)
    spin.setValue(50)
    slider.setValue(50)
    for w in (spin, combo, slider):
        lay.addWidget(w)
    area.setWidget(inner)
    wheel_mod.guard(area)
    assert spin.focusPolicy() == Qt.StrongFocus                 # a passing wheel never takes the keyboard
    bar = area.verticalScrollBar()
    bar.setRange(0, 1000)
    for w in (spin, combo, slider):
        bar.setValue(0)
        wheel(w, -120)                                          # turning towards you scrolls down
        assert bar.value() > 0, w
    assert (spin.value(), combo.currentIndex(), slider.value()) == (50, 1, 50)
    wheel_mod.guard(area)                                       # again: nothing doubles up
    bar.setValue(0)
    wheel(spin, -120)
    one = bar.value()
    bar.setValue(0)
    wheel(spin, -240)
    assert bar.value() == 2 * one
    area.deleteLater()


# ------------------------------------------------------------------ finding 4: the keyboard goes back to the picture
@pytest.fixture
def focus_calls(win, monkeypatch):
    calls = []
    monkeypatch.setattr(win.canvas, "setFocus", lambda *a: calls.append(1))
    return calls


@pytest.mark.parametrize("k", [Qt.Key_Escape, Qt.Key_Return, Qt.Key_Enter])
def test_4_enter_or_esc_in_a_number_box_returns_to_the_picture(win, focus_calls, k):
    win.canvas.roi = (0.1, 0.1, 0.5, 0.5)
    for box in (win.off_t[0], win.off_y[2].lineEdit(), win.thresh_spin):
        n = len(focus_calls)
        key(box, k)
        assert len(focus_calls) == n + 1, box
    assert win.canvas.roi is not None                           # Esc did nothing else


def test_4_esc_shortcut_is_not_taken_from_a_number_box(win):
    ev = QKeyEvent(QEvent.ShortcutOverride, Qt.Key_Escape, Qt.NoModifier)
    ev.ignore()
    QApplication.sendEvent(win.off_x[0].lineEdit(), ev)
    assert ev.isAccepted()                                      # the box gets the key, not the window's Esc


def test_4_esc_keeps_its_other_jobs_when_no_box_has_the_keyboard(win, focus_calls, monkeypatch):
    win.canvas.roi = (0.1, 0.1, 0.5, 0.5)
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: win.off_t[1].lineEdit()))
    win._escape()
    assert win.canvas.roi is not None and focus_calls == [1]
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: win.canvas))
    win._escape()
    assert win.canvas.roi is None and focus_calls == [1]


def test_4_finished_editing_returns_to_the_picture(win, focus_calls, monkeypatch):
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: None))
    win.off_x[0].editingFinished.emit()
    assert focus_calls == [1]
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: win.off_y[0]))
    win.off_x[0].editingFinished.emit()                          # the user clicked another box: it keeps the keys
    assert focus_calls == [1]
    win.thresh_spin.editingFinished.emit()
    assert focus_calls == [1]
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: win.thresh_spin.lineEdit()))
    win.thresh_spin.editingFinished.emit()
    assert focus_calls == [1, 1]


def test_4_clicking_the_picture_takes_the_keyboard(win, focus_calls):
    assert win.canvas.focusPolicy() == Qt.StrongFocus
    ev = QMouseEvent(QEvent.MouseButtonPress, QPointF(3, 3), QPointF(3, 3), Qt.MiddleButton, Qt.MiddleButton,
                     Qt.NoModifier)
    try:
        win.canvas.mousePressEvent(ev)
    finally:
        win.canvas._click_slot = None
        win.canvas._drag = None
    assert focus_calls == [1]


# ------------------------------------------------------------------ finding 5: enabled only when they can work
def _camera(win):
    return {a.text().split("\t")[0]: a for a in win.shot_btn.menu().actions() if not a.isSeparator()}


@pytest.fixture
def pro_export(win):
    """The whole-clip CSV export belongs to the hidden Pro tools (util.PRO_TOOLS); its code is kept, so these
    tests show the menu item while they check it (a hidden QAction never reports itself enabled)."""
    was = win.act_export_quality.isVisible()
    win.act_export_quality.setVisible(True)
    yield
    win.act_export_quality.setVisible(was)


def test_5_nothing_open(win):
    win.ffmpeg = "ffmpeg.exe"
    fake_loaded(win, [])
    for b, why in ((win.score_btn, "Open a video to score it."),
                   (win.measure_btn, "Open at least two videos to measure."),
                   (win.clip_btn, "Open at least two videos to analyze."),
                   (win.align_btn, "Open at least two videos to align."),
                   (win.bars_redetect, "Open a video to detect its black bars."),
                   (win.play_btn, "Open a video to play."),
                   (win.prev_btn, "Open a video to step through it."),
                   (win.next_btn, "Open a video to step through it.")):
        assert not b.isEnabled() and b.toolTip() == why, b.text()
    assert not any(a.isEnabled() for a in _camera(win).values())
    assert win.shot_btn.menu().toolTipsVisible()
    assert _camera(win)["Save comparison image…"].toolTip() == "Open a video first."


def test_5_one_video(win):
    win.ffmpeg = "ffmpeg.exe"
    fake_loaded(win, [0], dims=(64, 36), frame=True)
    win.infos = {0: object(), 1: None, 2: None}
    win._update_actions()
    for b in (win.score_btn, win.bars_redetect, win.play_btn, win.prev_btn, win.next_btn):
        assert b.isEnabled(), b.text()
    assert win.play_btn.toolTip() == "Play / pause  (Space)"               # its own tooltip is back
    assert win.bars_redetect.toolTip().startswith("Measures the black bars")
    for b in (win.measure_btn, win.clip_btn, win.align_btn):
        assert not b.isEnabled() and b.toolTip().startswith("Open at least two videos"), b.text()
    cam = _camera(win)
    for name in ("Save comparison image…", "Save native frames (16-bit PNG per video)…", "Copy comparison image",
                 "Export metadata table (CSV)…"):
        assert cam[name].isEnabled(), name
    ex = cam["Export whole-clip results (CSV)…"]
    assert not ex.isEnabled() and ex.toolTip() == "Run a whole-clip analysis first."


def test_5_two_videos(win, pro_export):
    win.ffmpeg = "ffmpeg.exe"
    fake_loaded(win, [0, 1], dims=(64, 36), frame=True)
    for b in (win.score_btn, win.measure_btn, win.clip_btn, win.align_btn, win.bars_redetect, win.play_btn):
        assert b.isEnabled(), b.text()
    assert win.measure_btn.toolTip() != "Open at least two videos to measure."
    win.quality_ref, win.quality = 0, {1: {"t": [0.0], "vmaf": [90.0], "psnr": [40.0], "ssim": [0.99]}}
    win._update_actions()
    assert _camera(win)["Export whole-clip results (CSV)…"].isEnabled()
    win.ffmpeg = None
    win._update_actions()
    for b in (win.clip_btn, win.score_btn):
        assert not b.isEnabled() and "Settings → Tools" in b.toolTip(), b.text()
    assert win.measure_btn.isEnabled() and win.align_btn.isEnabled()      # these work without FFmpeg


def test_5_tool_path_change_updates_the_buttons(win, monkeypatch):
    fake_loaded(win, [0, 1], dims=(64, 36))
    monkeypatch.setattr(win, "_resolve_tools", lambda: ("ffprobe.exe", None))
    monkeypatch.setattr(win, "_update_engine_label", lambda: None)
    win._on_tool_paths()
    assert not win.clip_btn.isEnabled()
    monkeypatch.setattr(win, "_resolve_tools", lambda: ("ffprobe.exe", "ffmpeg.exe"))
    win._on_tool_paths()
    assert win.clip_btn.isEnabled()


def test_5_running_jobs_keep_their_buttons_off(win):
    win.ffmpeg = "ffmpeg.exe"
    fake_loaded(win, [0, 1], dims=(64, 36))
    win.active_jobs["score"] = jobs.Job(lambda _j: None, "score")
    win.active_jobs["quality"] = jobs.Job(lambda _j: None, "quality")
    win._update_actions()
    assert not win.score_btn.isEnabled() and not win.clip_btn.isEnabled()
    win._on_score_failed("It stopped.")                    # a job that ends hands its button back
    assert win.score_btn.isEnabled() and not win.clip_btn.isEnabled()


def test_5_time_box_of_a_held_video(win):
    fake_loaded(win, [0, 1], dims=(64, 36))
    normal = win.off_t[0].toolTip()
    win.slots[0].held = True
    win._update_hold_ui()
    assert not win.off_t[0].isEnabled() and "Release" in win.off_t[0].toolTip() and "A" in win.off_t[0].toolTip()
    assert win.off_t[1].isEnabled()
    win.slots[0].held = False
    win._update_hold_ui()
    assert win.off_t[0].isEnabled() and win.off_t[0].toolTip() == normal


def test_5_messages_appear_next_to_the_button(win, monkeypatch):
    monkeypatch.setattr(win, "_commit_holds", lambda *_a: None)
    win.ffmpeg = "ffmpeg.exe"
    fake_loaded(win, [0], dims=(64, 36), frame=True)
    win.measure()
    assert win.measure_status.text() == "Open at least two videos to measure." and not win.measure_status.isHidden()
    assert win.status.currentMessage() == "Open at least two videos to measure."
    win.analyze_clip()
    assert win.clip_status.text() == "Open at least two videos to analyze."
    win.auto_align()
    assert win.align_status.text() == "Open at least two videos to align."
    fake_loaded(win, [0, 1], dims=None)
    for fn, lab in ((win.score_videos, win.score_status), (win.auto_align, win.align_status),
                    (win.analyze_clip, win.clip_status)):
        lab.setText("")
        fn()
        assert lab.text() == "Wait for the videos to finish loading.", fn.__name__
    fake_loaded(win, [0, 1], dims=(64, 36), frame=False)
    win.measure()
    assert win.measure_status.text() == "Wait for the videos to finish loading."


# ------------------------------------------------------------------ finding 10: saving does not freeze the window
def test_10_native_frames_are_written_on_a_worker(win, stand_in, monkeypatch, tmp_path, W):
    fake_loaded(win, [0, 1], dims=(6, 4), frame=True)
    arrays = {i: np.full((4, 6, 4), 1000 * (i + 1), np.uint16) for i in (0, 1)}
    monkeypatch.setattr(win.canvas, "capture", lambda *a, **k: arrays)
    monkeypatch.setattr(W.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    act = _camera(win)["Save native frames (16-bit PNG per video)…"]
    win.save_native()
    assert len(stand_in) == 1 and not os.listdir(tmp_path)          # nothing written on the window's thread
    cur = QApplication.overrideCursor()
    assert cur is not None and cur.shape() == Qt.BusyCursor
    assert win.status.currentMessage() == "Saving 2 frames…"
    assert not act.isEnabled()
    for a in arrays.values():
        a[:] = 0                                                   # the worker got its own copy
    stand_in[0].finish()
    files = sorted(os.listdir(tmp_path))
    assert len(files) == 2 and files[0].startswith("A_video0")
    img = QImage(str(tmp_path / files[0]))
    assert round(img.pixelColor(0, 0).redF() * 65535) == 1000
    assert QApplication.overrideCursor() is None and act.isEnabled()
    assert win.status.currentMessage().startswith("Saved 2 16-bit frame")


def test_10_comparison_image_is_written_on_a_worker(win, stand_in, monkeypatch, tmp_path, W):
    fake_loaded(win, [0], dims=(6, 4), frame=True)
    pm = QPixmap(8, 8)
    pm.fill(QColor("#336699"))
    monkeypatch.setattr(win, "_grab", lambda: pm)
    out = tmp_path / "cmp.png"
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    win.save_view()
    assert len(stand_in) == 1 and not out.exists()
    assert not _camera(win)["Save comparison image…"].isEnabled()
    win.save_view()                                                  # Ctrl+S again while it runs: no second job
    assert len(stand_in) == 1
    stand_in[0].finish()
    assert out.exists() and win.status.currentMessage() == f"Saved {out}"
    assert QApplication.overrideCursor() is None


def test_10_failed_export_uses_the_export_failed_path(win, pro_export, stand_in, msgs, monkeypatch, tmp_path, W):
    fake_loaded(win, [0, 1], dims=(6, 4))
    win.quality_ref, win.quality = 0, {1: {"t": [0.0], "vmaf": [90.0], "psnr": [40.0], "ssim": [0.99]}}
    win._update_actions()
    bad = tmp_path / "taken"
    bad.mkdir()                                                      # a folder where the file should go: cannot write
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(bad), "")))
    win.export_quality_csv()
    assert len(stand_in) == 1 and not msgs
    assert not _camera(win)["Export whole-clip results (CSV)…"].isEnabled()
    stand_in[0].finish()
    assert msgs and "Excel" in msgs[-1]["text"] and msgs[-1]["kind"] == "warning"
    assert QApplication.overrideCursor() is None
    assert _camera(win)["Export whole-clip results (CSV)…"].isEnabled()


def test_10_export_writes_the_csv(win, stand_in, monkeypatch, tmp_path, W):
    fake_loaded(win, [0, 1], dims=(6, 4))
    win.quality_ref, win.quality = 0, {1: {"t": [0.0, 0.04], "vmaf": [90.0, 91.0], "psnr": [40.0, 41.0],
                                           "ssim": [0.99, 0.98]}}
    out = tmp_path / "q.csv"
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(out), "")))
    win.export_quality_csv()
    stand_in[0].finish()
    rows = out.read_text(encoding="utf-8-sig").splitlines()
    assert len(rows) == 3 and rows[1].startswith("B,A,0.0000")
    assert win.status.currentMessage() == f"Exported {out}"


# ------------------------------------------------------------------ finding 11: Auto-align shows progress, can cancel
def test_11_auto_align_progress_and_cancel(win, stand_in, monkeypatch):
    monkeypatch.setattr(win, "_commit_holds", lambda *_a: None)
    win.ffmpeg = "ffmpeg.exe"
    fake_loaded(win, [0, 1], dims=(64, 36), frame=True)
    win.canvas.ref = 0
    assert win.align_progress.isHidden() and not win.align_cancel.isEnabled()
    assert win.align_progress.maximumHeight() == 6
    win.auto_align()
    job = stand_in[0]
    assert job.name == "align" and win.active_jobs["align"] is job
    assert not win.align_btn.isEnabled() and win.align_cancel.isEnabled() and not win.align_progress.isHidden()
    job.report(0.5, "B")
    assert win.align_progress.value() == 500 and "B" in win.align_status.text()
    win._update_actions()                                            # a video finishing loading meanwhile
    assert not win.align_btn.isEnabled()
    win.align_cancel.click()
    assert job.cancelled and "align" not in win.active_jobs
    assert win.align_btn.isEnabled() and not win.align_cancel.isEnabled() and win.align_progress.isHidden()
    assert win.align_status.text() == "Cancelled."


def test_11_cancel_also_stops_the_position_only_align(win, monkeypatch):
    monkeypatch.setattr(win, "_commit_holds", lambda *_a: None)
    win.ffmpeg = None
    fake_loaded(win, [0, 1], dims=(64, 36), frame=True)
    win.auto_align()                                                 # no FFmpeg: position only, no job
    assert not win.align_btn.isEnabled() and win.align_cancel.isEnabled()
    win.cancel_align()
    assert win.align_btn.isEnabled() and not win._align_busy
    called = []
    monkeypatch.setattr(win.canvas, "capture", lambda *a, **k: called.append(1) or {})
    win._align_space()                                               # its timer fires after the cancel: nothing
    assert not called and win.align_status.text() == "Cancelled."


# ------------------------------------------------------------------ finding 15: drop files anywhere
def _mime(paths):
    m = QMimeData()
    m.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return m


def test_15_drop_outside_the_picture_opens_the_files(win, monkeypatch, tmp_path):
    assert win.acceptDrops()
    a, b = tmp_path / "a.mp4", tmp_path / "b.mp4"
    got = []
    monkeypatch.setattr(win, "open_files", lambda paths, target: got.append((paths, target)))
    mime = _mime([a, b])
    enter = QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    enter.ignore()
    win.dragEnterEvent(enter)
    assert enter.isAccepted()
    drop = QDropEvent(QPointF(5, 5), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
    win.dropEvent(drop)
    assert len(got) == 1 and got[0][1] == -1                        # like a drop on the picture's background
    assert [os.path.normcase(os.path.normpath(p)) for p in got[0][0]] == [os.path.normcase(str(a)),
                                                                          os.path.normcase(str(b))]
    text = QMimeData()
    text.setText("just words")
    enter = QDragEnterEvent(QPoint(5, 5), Qt.CopyAction, text, Qt.LeftButton, Qt.NoModifier)
    enter.ignore()
    win.dragEnterEvent(enter)
    assert not enter.isAccepted()


def test_15_dragging_over_the_picture_marks_the_pane(win, monkeypatch):
    c = win.canvas
    win.set_layout("side")
    fake_loaded(win, [0], dims=(64, 36), frame=True)
    cells = c.compute_cells(*c.size_px())
    vid = next(x for x in cells if x.kind == "video")
    free = next(x for x in cells if x.kind == "empty")
    d = c.dpr()

    def at(cell):
        x, y, w, h = cell.rect
        return QPointF((x + w / 2) / d, (y + h / 2) / d)
    one = _mime([r"C:\nowhere\x.mp4"])
    ev = QDragEnterEvent(at(vid).toPoint(), Qt.CopyAction, one, Qt.LeftButton, Qt.NoModifier)
    c.dragEnterEvent(ev)
    assert ev.isAccepted() and c.drop_target == (vid.rect, "Drop to replace A")
    c.dragMoveEvent(QDragMoveEvent(at(free).toPoint(), Qt.CopyAction, one, Qt.LeftButton, Qt.NoModifier))
    assert c.drop_target == (free.rect, "Drop to open as B")
    painted = []                                     # the overlay draws it (also when the graphics failed)
    monkeypatch.setattr(win.overlay, "_paint_drop", lambda p, cc, L: painted.append(cc.drop_target))
    win.overlay.render(QImage(win.overlay.size(), QImage.Format_ARGB32))
    assert painted and painted[-1] == c.drop_target
    monkeypatch.undo()
    x0, _y, w, h = free.rect                         # the outline: 3 px of #5B8CFF around the pane
    img = QImage(x0 + w, h, QImage.Format_ARGB32)
    img.fill(0)
    p = QPainter(img)
    win.overlay._paint_drop(p, c, 1.0)
    p.end()
    blue = [img.pixelColor(x0 + k, h // 3).name().upper() == "#5B8CFF" for k in range(5)]
    assert blue == [True, True, True, False, False]
    assert img.pixelColor(x0 + w // 2, h // 2).name().upper() == "#5B8CFF"   # the words sit on a blue label
    c.dragLeaveEvent(QDragLeaveEvent())
    assert c.drop_target is None
    two = _mime(["C:/n/x.mp4", "C:/n/y.mp4"])        # (an event only points at its data: keep it alive)
    c.dragEnterEvent(QDragEnterEvent(at(vid).toPoint(), Qt.CopyAction, two, Qt.LeftButton, Qt.NoModifier))
    assert c.drop_target[1] == "Drop to open as A and B"
    c.dropEvent(QDropEvent(at(vid), Qt.CopyAction, one, Qt.LeftButton, Qt.NoModifier))   # (no such file: nothing opens)
    assert c.drop_target is None


# ------------------------------------------------------------------ finding 17: Remember never deletes the lists
def test_17_lowering_remember_keeps_the_stored_lists(win, tmp_path):
    files = []
    for k in range(5):
        p = tmp_path / f"clip{k}.mp4"
        p.write_bytes(b"x")
        files.append(str(p))
    sess = [str(tmp_path / f"s{k}.vcsession") for k in range(4)]
    win.settings.setValue("recent_files", files)
    win.settings.setValue("recent_sessions", sess)
    keep = win.recent_limit.value()
    try:
        low = max(win.recent_limit.minimum(), 2)
        win.recent_limit.setValue(low)
        assert win.settings.value("recent_files", type=list) == files
        assert win.settings.value("recent_sessions", type=list) == sess
        win._fill_file_menu()
        rec = next(a.menu() for a in win.file_menu.actions() if a.menu() and a.text() == "Recent videos")
        shown = [a for a in rec.actions() if "clip" in a.text()]
        assert len(shown) == low
        win.recent_limit.setValue(keep)
        assert win.settings.value("recent_files", type=list) == files     # stepping back up: all still there
        win.recent_limit.setValue(low)
        win._remember_file(files[4])                                       # adding an item trims as before
        assert win.settings.value("recent_files", type=list) == [files[4], files[0]][:low]
    finally:
        win.recent_limit.setValue(keep)
