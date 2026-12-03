"""Design check fixes in the main window, 2026-12-02: shortened file names keep the part that differs (1), the score
results are not pushed down by the instructions (2), Score videos is the panel's main button (3), nothing stale is
left when the last video closes (4), and the info panel starts folded in a short window (5).

The window is built offscreen (QT_QPA_PLATFORM=offscreen), never shown, with its settings in a temporary .ini file
(never the registry) and the Explorer right-click check switched off. Messages are recorded, never opened. Jobs are
replaced by a stand-in that runs only when the test says so, and videos "open" without mpv."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QObject, QSettings, QTimer, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel, QPushButton, QStyle  # noqa: E402

from vidvsvid import util  # noqa: E402

_KEEP = []

FILES = [r"D:\Films\Harbour Lights (2019) 1080p BluRay x264.mkv",
         r"D:\Films\Harbour Lights (2019) 1080p WEB-DL x264.mkv",
         r"D:\Films\Harbour Lights (2019) 720p HDTV x264.mkv"]
CORES = [p[1] for p in util.name_parts([os.path.basename(f) for f in FILES])]    # "BluRay", "WEB-DL", "720p HDTV"
INTRO = "Rates every open version on its own"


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
    w._after_bars = None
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
    w._end_score_ui()
    w.score_view.set_result(None)
    w._after_slots_changed()


def fake_loaded(w, slots, dims=None, frame=False):
    for i in slots:
        s = w.slots[i]
        s.has_media, s.path, s.dims, s.has_frame = True, FILES[i], dims, frame
    w._update_actions()


@pytest.fixture
def no_mpv(win, monkeypatch):
    """Opening a video only records it in its slot (no mpv); everything else in MainWindow.load runs."""
    def opener(slot):
        def open_(path):
            slot.path, slot.has_media, slot.dims = path, True, None
        return open_
    for s in win.slots:
        monkeypatch.setattr(s, "open", opener(s))


class StandInJob(QObject):
    """Stands in for jobs.Job: records the work and runs it only when the test says so."""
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


def score_result(slots=(0, 1)):
    rows = {"detail": {0: 0.8, 1: 1.0}, "block": {0: 0.2, 1: 0.05}, "band": {0: 0.05, 1: 0.02},
            "ring": {0: 0.7, 1: 0.03}, "noise": {0: 0.5, 1: 0.7}, "bpp": {0: 0.05, 1: 0.08},
            "res": {0: "1920×1080", 1: "1920×1080"}}
    rows = {k: {s: v[s] for s in slots} for k, v in rows.items()}
    return {"slots": list(slots), "scores": {s: {"score": 76.0 if s == 0 else 99.0} for s in slots},
            "best": max(slots), "rows": rows,
            "verdict": "B is much better than A – sharper / more detail (+20 %), less blocking.",
            "note": "Measured 96 frames per version at 24 points."}


def names_of(paths):
    return [os.path.basename(p) if p else None for p in paths]


# ------------------------------------------------------------------ 1: shortened names keep the part that differs
def test_1_file_chips_get_the_parts_of_every_name(win, W, monkeypatch, no_mpv):
    calls = []
    monkeypatch.setattr(W.SlotChip, "set_name_parts", lambda self, parts: calls.append((self.idx, parts)),
                        raising=False)
    for i, p in enumerate(FILES):
        win.load(i, p)
    want = util.name_parts(names_of(FILES))
    assert all(c and c != os.path.basename(f) for c, f in zip(CORES, FILES))    # each name has its own part
    last = {i: parts for i, parts in calls}
    assert last == {0: want[0], 1: want[1], 2: want[2]}
    calls.clear()
    win.clear_slot(2)                                   # a file closes: the others are compared again
    last = {i: parts for i, parts in calls}
    assert last == dict(enumerate(util.name_parts(names_of(FILES[:2] + [None]))))
    assert last[2] == ("", "", "")
    calls.clear()
    win.load(2, FILES[2])                               # a file is opened again (replaced the same way)
    assert {i: parts for i, parts in calls} == dict(enumerate(want))


def test_1_reference_list_keeps_the_part_that_differs(win, W, monkeypatch):
    painted = []

    class Recorder(W.QStylePainter):
        def drawControl(self, element, opt):
            if element == QStyle.CE_ComboBoxLabel:
                painted.append(opt.currentText)
            super().drawControl(element, opt)

    monkeypatch.setattr(W, "QStylePainter", Recorder)
    fake_loaded(win, [0, 1, 2])
    win._after_slots_changed()
    rc = win.ref_combo
    keep = rc.minimumWidth(), rc.maximumWidth()
    rc.setFixedWidth(260)                               # (in the window's layout: a plain resize would not hold)
    try:
        fm = rc.fontMetrics()
        for i in range(3):
            assert rc.itemText(i) == f"{'ABC'[i]} · {os.path.basename(FILES[i])}"
            rc.setCurrentIndex(i)
            painted.clear()
            rc.grab()
            shown = painted[-1]
            assert fm.horizontalAdvance(shown) < fm.horizontalAdvance(rc.itemText(i))     # it was shortened
            assert shown.startswith(f"{'ABC'[i]} · ") and CORES[i] in shown, shown
    finally:
        rc.setCurrentIndex(0)
        rc.setMinimumWidth(keep[0])
        rc.setMaximumWidth(keep[1])


# ------------------------------------------------------------------ 2: results do not sit under the instructions
def _intro(win):
    group = win.score_btn.parentWidget()
    return next(lab for lab in group.findChildren(QLabel) if lab.text().startswith(INTRO))


def test_2_score_explanation_hides_while_a_result_shows(win, stand_in, monkeypatch):
    lab = _intro(win)
    tip = " ".join((win.score_btn.property("vcTip") or win.score_btn.toolTip()).split())   # (its own, not "why off")
    assert " ".join(lab.text().split()) in tip and "Ctrl+K" in tip           # still reachable from the button
    assert not lab.isHidden()                                                 # nothing scored yet
    fake_loaded(win, [0, 1], dims=(1920, 1080))
    monkeypatch.setattr(win, "ffmpeg", "ffmpeg.exe")
    monkeypatch.setattr(win, "_commit_holds", lambda *_a: None)
    win._bars_measured = {0, 1}
    win.crop_coded = {0: None, 1: None, 2: None}
    win.score_videos()
    assert win.score_view.running and lab.isHidden()                          # running: hidden
    next(j for j in stand_in if j.name == "score").fail("The versions have no part in common.")
    assert win.score_view.res is None and not lab.isHidden()                  # failed: no result, back
    win.score_videos()
    assert lab.isHidden()
    win._on_score(score_result())
    assert win.score_view.res and lab.isHidden()                              # a result: hidden
    win._update_actions()
    assert lab.isHidden()
    win._forget_results(1)                                                    # a scored video changed: cleared
    assert win.score_view.res is None and not lab.isHidden()
    win._on_score(score_result())
    win.slots[0].has_media = win.slots[1].has_media = False
    win._forget_results(0)
    win._after_slots_changed()                                                # videos closed
    assert not lab.isHidden()


def test_2_cancel_shows_the_explanation_again(win, stand_in, monkeypatch):
    lab = _intro(win)
    fake_loaded(win, [0, 1], dims=(1920, 1080))
    monkeypatch.setattr(win, "ffmpeg", "ffmpeg.exe")
    monkeypatch.setattr(win, "_commit_holds", lambda *_a: None)
    win._bars_measured = {0, 1}
    win.crop_coded = {0: None, 1: None, 2: None}
    win.score_videos()
    assert lab.isHidden()
    win.cancel_score()
    assert not lab.isHidden()


# ------------------------------------------------------------------ 3: Score videos is the main action
def test_3_score_videos_is_the_only_primary_button(win):
    assert win.score_btn.objectName() == "primary"
    others = [b for b in win.findChildren(QPushButton) if b is not win.score_btn]
    assert others and not [b.text() for b in others if b.objectName() == "primary"]


# ------------------------------------------------------------------ 4: nothing stale once the last video closes
def _saved(win):
    win.settings.sync()
    return {k: win.settings.value(k) for k in win.settings.allKeys()}


@pytest.mark.parametrize("how", ["chip", "close_all"])
def test_4_closing_the_last_video_returns_to_a_fresh_start(win, no_mpv, how):
    win.settings.setValue("ignore_bars", False)
    win.bars_auto.setChecked(False)
    win.default_audio.setCurrentIndex(0)                 # "Audio at start": A
    win.settings_save_timer.stop()
    win.bars_btn.setChecked(True)
    win.load(0, FILES[0])
    win.load(1, FILES[1])
    win.zoom_label.setText("47%")
    win.audio_combo.setCurrentIndex(1)
    win.in_t, win.out_t = 1.0, 2.0
    win._update_inout()
    before = _saved(win)
    if how == "chip":
        win.clear_slot(1)
        assert win.audio_combo.currentText() == "Audio: A"      # one video still open: A is heard
        win.audio_combo.setCurrentIndex(1)
        win.clear_slot(0)
    else:
        win.close_all()
    assert not win.loaded()
    assert win.zoom_label.text() == "100%"
    assert win.audio_combo.currentText() == "Audio: A" and win.audio_slot == 0
    assert not win.bars_btn.isChecked() and not win.bars_chk.isChecked()
    assert win.status.currentMessage() == win.STATUS_HINT
    assert not win.settings_save_timer.isActive() and _saved(win) == before


def test_4_audio_at_start_off_and_bars_on_by_setting(win, no_mpv):
    win.settings.setValue("ignore_bars", True)           # saved from last time: a fresh start shows Bars on
    win.default_audio.setCurrentIndex(1)                 # "Audio at start": off
    win.settings_save_timer.stop()
    try:
        win.load(0, FILES[0])
        win.bars_btn.setChecked(False)
        win.audio_combo.setCurrentIndex(0)
        before = _saved(win)
        win.clear_slot(0)
        assert win.audio_combo.currentText() == "Audio: off" and win.audio_slot == -1
        assert win.bars_btn.isChecked()
        assert _saved(win) == before
    finally:
        win.settings.setValue("ignore_bars", False)
        win.default_audio.setCurrentIndex(0)
        win.settings_save_timer.stop()
        win.bars_btn.setChecked(False)


# ------------------------------------------------------------------ 5: short window, info panel starts folded
@pytest.fixture
def small(win):
    keep_open, keep_chosen, keep_min, keep_size = win._info_open, win._info_chosen, win.minimumSize(), win.size()
    win.setMinimumSize(900, 560)
    yield
    win._info_open, win._info_chosen = keep_open, keep_chosen
    win.settings.remove("info_open")
    win.setMinimumSize(keep_min)
    win.resize(keep_size)


def test_5_info_panel_starts_folded_under_700_px_when_never_chosen(win, no_mpv, small):
    win.settings.remove("info_open")
    win.resize(1100, 900)
    win._restore_settings()
    assert win._info_open is True and not win._info_chosen
    win.resize(900, 560)
    win.load(0, FILES[0])                               # the first video opens in a short window
    assert win._info_open is False
    win.load(1, FILES[1])
    assert win._info_open is False
    win.toggle_info()                                   # the heading / F8 still opens it, and that is a choice
    assert win._info_open is True and win._info_chosen
    win._save_settings()
    assert win.settings.value("info_open", type=bool) is True
    win.close_all()
    win.load(0, FILES[0])                               # chosen: the short window no longer folds it
    assert win._info_open is True


def test_5_info_panel_open_at_700_px_and_saved_choice_wins(win, no_mpv, small):
    win.settings.remove("info_open")
    win._restore_settings()
    win._info_open = False
    win.resize(1100, 700)
    win.load(0, FILES[0])
    assert win._info_open is True                       # tall enough: open
    win.close_all()
    win.settings.setValue("info_open", True)            # a saved choice always wins
    win._restore_settings()
    win.resize(900, 560)
    win.load(0, FILES[0])
    assert win._info_open is True
