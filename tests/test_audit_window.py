"""Audit fixes in the main window (window.py) and the one message helper (dialogs.py), 2026-12-01.

The window is built offscreen (QT_QPA_PLATFORM=offscreen), never shown, with its settings in a temporary .ini file
(never the registry) and the Explorer right-click check switched off. Message boxes are recorded, never opened.
Numbers in the test names are the audit's fix numbers."""
import os
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QSettings, QSize, QTimer  # noqa: E402
from PySide6.QtGui import QPixmap, QShortcut  # noqa: E402
from PySide6.QtWidgets import QApplication, QMessageBox  # noqa: E402

from vidvsvid import jobs  # noqa: E402

STOPPED = "Stopped – a video changed."
_KEEP = []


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
    orig_engine_label = W.MainWindow._update_engine_label
    mp.setattr(W, "make_settings", lambda: QSettings(ini, QSettings.IniFormat))
    mp.setattr(W.MainWindow, "_refresh_shell_entry", lambda self: None)       # reads the registry
    mp.setattr(W.MainWindow, "_on_shell_entry", lambda self, on: None)        # writes the registry
    mp.setattr(W.MainWindow, "_update_detected", lambda self: None)           # background ffmpeg runs
    mp.setattr(W.MainWindow, "_update_engine_label", lambda self: None)
    w = W.MainWindow()
    w._orig_tools = (w.ffprobe, w.ffmpeg)
    w._orig_engine_label = orig_engine_label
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

    def rec(kind):
        return staticmethod(lambda _p, title, text, *a, **k: calls.append(
            {"title": title, "text": text, "details": None, "kind": kind}))
    for name, kind in (("warning", "warning"), ("information", "info"), ("critical", "error"),
                       ("question", "info")):
        monkeypatch.setattr(QMessageBox, name, rec(kind))
    monkeypatch.setattr(QMessageBox, "exec", lambda self: calls.append(
        {"title": self.windowTitle(), "text": self.text(), "details": self.detailedText(), "kind": "box"}))
    try:
        from vidvsvid import dialogs
    except ImportError:
        dialogs = None
    if dialogs is not None:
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
        s.has_media = s.has_frame = False
        s.path = s.dims = s.coded = None
    w._pending_session = None
    w.quality, w.quality_ref = {}, None
    w.infos = {0: None, 1: None, 2: None}
    w.hdr_pending.clear()
    w.ffprobe, w.ffmpeg = w._orig_tools
    w.playing = False


def fake_loaded(w, slots, dims=None, frame=False):
    for i in slots:
        s = w.slots[i]
        s.has_media, s.path, s.dims, s.has_frame = True, f"video{i}.mp4", dims, frame


def running_job(w, name):
    j = jobs.Job(lambda _j: None, name)       # never started: stands for one that is still working
    w.active_jobs[name] = j
    return j


# ------------------------------------------------------------------ 1: fits a small laptop screen
def test_1_window_sizes_fit_the_screen(W):
    assert W.window_sizes(2560, 1400) == ((1100, 700), (1480, 920))      # big screen: as designed
    assert W.window_sizes(1920, 1040) == ((1100, 700), (1480, 920))
    assert W.window_sizes(1280, 672) == ((1100, 632), (1264, 632))       # 1920x1080 at 150 %
    assert W.window_sizes(1093, 614) == ((1077, 574), (1077, 574))       # 1366x768 at 125 %
    assert W.window_sizes(800, 500) == ((900, 560), (900, 560))          # never below the floor


def test_1_side_panel_narrows_with_the_window(W, win):
    assert [W.side_width(x) for x in (1480, 1100, 1000, 960, 900)] == [500, 500, 400, 360, 360]
    win.resize(1000, 600)
    win._fit_side_panel()
    assert (win.side.minimumWidth(), win.side.maximumWidth()) == (400, 400)
    win.resize(1400, 800)
    win._fit_side_panel()
    assert (win.side.minimumWidth(), win.side.maximumWidth()) == (500, 500)


def test_1_window_minimum_follows_the_screen(W, win):
    ag = win.screen().availableGeometry()
    (mw, mh), _init = W.window_sizes(ag.width(), ag.height())
    assert win.minimumSize() == QSize(mw, mh)
    assert mw <= 1100 and mh <= 700


# ------------------------------------------------------------------ 2 + 3: a changed video stops its jobs and their UI
def test_2_score_ui_resets_when_a_video_changes(win):
    fake_loaded(win, [0, 1])                  # (buttons are off until videos are open, since 2026-12-01)
    j = running_job(win, "score")
    win.score_btn.setEnabled(False)
    win.score_cancel.setEnabled(True)
    win.score_progress.show()
    win._forget_results(0)
    assert j.cancelled and "score" not in win.active_jobs
    assert win.score_btn.isEnabled() and not win.score_cancel.isEnabled() and win.score_progress.isHidden()
    assert win.score_status.text() == STOPPED


def test_2_quality_ui_resets_when_the_reference_changes(win):
    fake_loaded(win, [0, 1])                  # (buttons are off until videos are open, since 2026-12-01)
    win.quality_ref = 0
    j = running_job(win, "quality")
    win.clip_btn.setEnabled(False)
    win.clip_cancel.setEnabled(True)
    win.clip_progress.show()
    win._forget_results(0)
    assert j.cancelled
    assert win.clip_btn.isEnabled() and not win.clip_cancel.isEnabled() and win.clip_progress.isHidden()
    assert win.clip_status.text() == STOPPED


def test_3_quality_and_align_stop_when_another_video_changes(win):
    fake_loaded(win, [0, 1])                  # (buttons are off until videos are open, since 2026-12-01)
    win.quality_ref = 0
    q, a = running_job(win, "quality"), running_job(win, "align")
    win.clip_btn.setEnabled(False)
    win.align_btn.setEnabled(False)
    win._forget_results(1)
    assert q.cancelled and a.cancelled
    assert win.clip_btn.isEnabled() and win.clip_status.text() == STOPPED
    assert win.align_btn.isEnabled() and win.align_status.text() == STOPPED


# ------------------------------------------------------------------ 4: a failed file does not block a session
def test_4_failed_video_does_not_block_the_session(win, msgs, tmp_path):
    p0, p1 = tmp_path / "a.mp4", tmp_path / "b.mp4"
    p0.write_bytes(b"x")
    p1.write_bytes(b"x")
    win._pending_session = {"files": [str(p0), str(p1), None]}
    win.slots[1].path = str(p1)
    win._on_failed(1, "loading failed")
    ps = win._pending_session
    assert ps is None or ps["files"][1] is None
    assert msgs and msgs[0]["kind"] == "warning"


# ------------------------------------------------------------------ 5: auto-align waits for loading
def test_5_auto_align_waits_for_loading(win, msgs):
    fake_loaded(win, [0, 1], dims=None)
    win.canvas.ref = 0
    win.align_btn.setEnabled(True)
    win.auto_align()
    assert win.align_btn.isEnabled()
    assert "align" not in win.active_jobs
    assert win.status.currentMessage() == "Wait for the videos to finish loading."


# ------------------------------------------------------------------ 6 + 25: CSV export errors and start folder
def _with_quality(win):
    win.quality_ref = 0
    win.quality = {1: {"t": [0.0], "vmaf": [90.0], "psnr": [40.0], "ssim": [0.99]}}


def _with_info(win):
    win.infos = {0: object(), 1: None, 2: None}


@pytest.mark.parametrize("which", ["export_quality_csv", "export_csv"])
def test_6_csv_export_failure_is_reported(win, msgs, monkeypatch, tmp_path, W, which):
    (_with_quality if which == "export_quality_csv" else _with_info)(win)
    bad = str(tmp_path / "no such folder" / "out.csv")
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (bad, "")))
    getattr(win, which)()
    assert msgs and msgs[-1]["kind"] in ("warning", "error")
    assert "Excel" in msgs[-1]["text"]
    assert not win.status.currentMessage().startswith("Exported")


@pytest.mark.parametrize("which", ["export_quality_csv", "export_csv"])
def test_25_csv_export_starts_in_the_last_folder(win, monkeypatch, tmp_path, W, which):
    (_with_quality if which == "export_quality_csv" else _with_info)(win)
    win.settings.setValue("last_dir", str(tmp_path))
    seen = []
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", staticmethod(lambda _p, _t, start, *a: seen.append(start)
                                                                       or ("", "")))
    getattr(win, which)()
    assert seen and os.path.normcase(os.path.dirname(seen[0])) == os.path.normcase(str(tmp_path)), seen


# ------------------------------------------------------------------ 7: image save failures
def test_7_failed_image_save_is_reported(win, msgs, monkeypatch, tmp_path, W):
    fake_loaded(win, [0])
    monkeypatch.setattr(win, "_grab", lambda: QPixmap())             # a null picture cannot be saved
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName",
                        staticmethod(lambda *a, **k: (str(tmp_path / "x.png"), "")))
    win.status.clearMessage()
    win.save_view()
    assert not win.status.currentMessage().startswith("Saved")
    assert msgs and msgs[-1]["kind"] in ("warning", "error")


# ------------------------------------------------------------------ 8, 9, 21: wording
def test_8_no_setup_bat(win, msgs, W):
    import inspect
    assert "Setup.bat" not in inspect.getsource(W)
    win.ffmpeg = None
    win.analyze_clip()
    win.score_videos()
    assert len(msgs) == 2 and all("Settings → Tools" in m["text"] for m in msgs)


def test_8_engine_label_points_to_settings(win):
    win.ffmpeg = None
    win._orig_engine_label(win)
    t = win.engine_label.text()
    assert "Setup.bat" not in t and "Settings → Tools" in t
    assert not win.clip_btn.isEnabled()
    win.clip_btn.setEnabled(True)


def test_9_no_vmaf_hint_points_to_settings(win):
    win._set_engine(False)
    t = win.engine_label.text()
    assert "winget" not in t and "Settings → Tools" in t


def test_21_american_spelling(win):
    win.ffmpeg = "ffmpeg.exe"
    win.analyze_clip()
    assert win.status.currentMessage() == "Open at least two videos to analyze."


# ------------------------------------------------------------------ 11: failures say where the log is
def test_11_raw_failure_goes_behind_details(win, msgs):
    raw = "[libvmaf] error\n" + "x" * 3000
    win._on_quality_failed(raw)
    m = msgs[-1]
    assert "vidvsvid.log" in m["text"] and len(m["text"]) < 400
    assert m["details"] and "x" * 100 in m["details"]
    assert "see the log" not in win.clip_status.text()


def test_11_plain_failure_is_shown_as_is(win, msgs):
    win._on_quality_failed("The reference video could not be read.")
    assert msgs[-1]["text"].startswith("The reference video could not be read.")
    assert "vidvsvid.log" in msgs[-1]["text"]


def test_11_align_failure_says_where_the_log_is(win):
    win._on_align_failed("boom")
    assert "vidvsvid.log" in win.align_status.text()


# ------------------------------------------------------------------ 12: "&" in recent names
def test_12_ampersand_in_recent_names(win, tmp_path):
    p = tmp_path / "Tom & Jerry.mp4"
    p.write_bytes(b"x")
    win.settings.setValue("recent_files", [str(p)])
    win._fill_file_menu()
    rec = next(a.menu() for a in win.file_menu.actions() if a.menu() and a.text() == "Recent videos")
    texts = [a.text() for a in rec.actions()]
    assert any("Tom && Jerry.mp4" in t for t in texts), texts


# ------------------------------------------------------------------ 13: picture flip is remembered
def test_13_flip_is_remembered(win, W):
    old = (W.Slot.flip_y, W.Slot.calibrated, win.canvas.gl_id)
    try:
        win.canvas.gl_id = "test-gpu"
        win.flip_chk.toggle()
        assert win._orientation_get("test-gpu") == W.Slot.flip_y
    finally:
        win.flip_chk.blockSignals(True)
        win.flip_chk.setChecked(False)
        win.flip_chk.blockSignals(False)
        W.Slot.flip_y, W.Slot.calibrated, win.canvas.gl_id = old


# ------------------------------------------------------------------ 14, 15, 16, 17, 20
def test_14_no_undecodable_raw_formats(W):
    assert "r3d" not in W.VIDEO_FILTER and "braw" not in W.VIDEO_FILTER


def test_15_hdr_pending_cleared(win):
    win.hdr_pending[0] = 1.0
    win._forget_results(0)
    assert 0 not in win.hdr_pending


def test_16_close_all_resets_title(win, W):
    win.setWindowTitle(f"VidVsVid {W.APP_VERSION} – old.vcmp")
    win.close_all()
    assert win.windowTitle() == f"VidVsVid {W.APP_VERSION}"


def test_17_gpu_note_is_about_ffmpeg_only(win):
    win.gpuDecodeReady.emit(False)
    assert "PC" not in win.gpu_decode_note.text() and "FFmpeg" in win.gpu_decode_note.text()


def test_20_dead_code_removed(win, W):
    import inspect
    assert not hasattr(win, "has_vmaf")
    assert "_align_serials" not in inspect.getsource(W)


# ------------------------------------------------------------------ 18: Check again during an analysis
def test_18_check_again_keeps_analyze_off_while_running(win, monkeypatch):
    fake_loaded(win, [0, 1])                  # (buttons are off until videos are open, since 2026-12-01)
    monkeypatch.setattr(win, "_resolve_tools", lambda: ("ffprobe.exe", "ffmpeg.exe"))
    running_job(win, "quality")
    win.clip_btn.setEnabled(False)
    win._on_tool_paths()
    assert not win.clip_btn.isEnabled()
    win.active_jobs.clear()
    win._on_tool_paths()
    assert win.clip_btn.isEnabled()


# ------------------------------------------------------------------ 19: empty capture
def test_19_empty_capture_is_reported(win, monkeypatch):
    fake_loaded(win, [0, 1], dims=(64, 36), frame=True)
    win.canvas.ref = 0
    monkeypatch.setattr(win.canvas, "capture", lambda *a, **k: {})
    win.measure()
    assert win.status.currentMessage() == "Could not read the frame – try again."


# (10: "a threshold change re-detects quietly" went with the threshold setting itself, removed 2026-12-01)

# ------------------------------------------------------------------ 22: Tab inside fields
def test_22_tab_moves_focus_in_fields(win, monkeypatch):
    fake_loaded(win, [0, 1])
    win.set_layout("side")
    tab = next(s for s in win.findChildren(QShortcut) if s.key().toString() == "Tab")
    moved = []
    monkeypatch.setattr(win, "focusNextChild", lambda: moved.append(1) or True)
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: win.off_t[0]))
    tab.activated.emit()
    assert win.canvas.layout_mode == "side" and moved
    monkeypatch.setattr(QApplication, "focusWidget", staticmethod(lambda: None))
    tab.activated.emit()
    assert win.canvas.layout_mode == "single"
    win.set_layout("side")


# ------------------------------------------------------------------ 23: late signals of a cancelled job
def test_23_signals_of_a_cancelled_job_are_ignored(win, qapp):
    got = []

    def work(j):
        j.report(0.5, "half")
        return 1
    job = win._start_job("t23", work, done=lambda r: got.append(("done", r)),
                         progress=lambda f, t: got.append(("progress", f)))
    deadline = time.monotonic() + 5
    while job.running and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not job.running
    win._cancel_job("t23")               # cancelled after the results were sent, before they arrived
    qapp.processEvents()
    assert got == []


# ------------------------------------------------------------------ 24: settings saved soon after a change
def test_24_settings_saved_soon_after_a_change(win, ini):
    v = win.align_range.value() + 1 if win.align_range.value() < 60 else 30
    win.align_range.setValue(v)
    t = win.settings_save_timer
    assert t.isActive() and t.isSingleShot() and t.interval() <= 2000
    t.stop()
    win._save_settings()
    assert QSettings(ini, QSettings.IniFormat).value("align_range", type=int) == v


def test_black_bar_threshold_is_not_a_setting(win):
    """Ali, 2026-12-01: the value lives in the code only (analysis.BAR_THRESHOLD)."""
    assert not hasattr(win, "bars_thresh") and not hasattr(win.settings_dlg, "bars_thresh")
    assert hasattr(win, "bars_auto")                          # switching Ignore on automatically stays a setting


# ------------------------------------------------------------------ dialogs.py
def test_dialogs_message_is_the_apps_own_dialog_with_folded_details(qapp, monkeypatch):
    from PySide6.QtWidgets import QLabel

    from vidvsvid import about, dialogs
    seen = []
    monkeypatch.setattr(about, "run", lambda dlg: seen.append(dlg))
    dialogs.message(None, "Analysis failed", "It stopped.", details="raw ffmpeg text", kind="warning")
    box = seen[0]
    assert isinstance(box, about.MessageDialog) and not isinstance(box, QMessageBox)
    texts = [lab.text() for lab in box.findChildren(QLabel)]
    assert "Analysis failed" in texts and "It stopped." in texts
    assert box.details.toPlainText() == "raw ffmpeg text" and box.details.isHidden()     # folded away at first
    box._toggle()
    assert not box.details.isHidden() and box.toggle.text() == "Hide details"
    plain = about.MessageDialog(None, "Saved", "All good.")
    assert not hasattr(plain, "details")
    box.deleteLater()
    plain.deleteLater()


# ------------------------------------------------------------------ black bars (2026-12-01)
@pytest.fixture
def bars_state(win):
    keep = (dict(win.crop_coded), dict(win._bars_note), set(win._bars_measured), win.bars_btn.isChecked())
    yield win
    for i in range(3):
        s = win.slots[i]
        s.has_media, s.path, s.dims, s.coded, s.has_frame, s.crop, s.crop_detected = (False, None, None, None,
                                                                                      False, None, None)
    win.crop_coded, win._bars_note, win._bars_measured = keep[0], keep[1], keep[2]
    win._np_crop_pending.clear()
    win._after_bars = None
    win.bars_btn.setChecked(keep[3])


def test_bars_nearly_equal_between_versions_give_the_same_picture_area(bars_state):
    win = bars_state
    fake_loaded(win, [0, 1, 2], dims=(1920, 1080))
    win.crop_coded = {0: (0, 140, 1920, 800), 1: (0, 138, 1920, 803), 2: (0, 0, 1920, 1080)}
    assert win._bars_coded(0) == (0, 140, 1920, 800)
    assert win._bars_coded(1) == (0, 140, 1920, 800)          # two lines and one line off: made equal
    assert win._bars_coded(2) is None                         # no bars: left alone
    win.crop_coded[1] = (0, 6, 1920, 1068)                    # under 1 % of the frame: not a bar
    assert win._bars_coded(1) is None and win._bars_coded(0) == (0, 140, 1920, 800)


def test_bars_labels_say_how_each_video_was_measured(bars_state):
    win = bars_state
    fake_loaded(win, [0, 1, 2], dims=(1920, 1080))
    win.bars_btn.setChecked(False)
    win.crop_coded = {0: (0, 140, 1920, 800), 1: (0, 0, 1920, 1080), 2: None}
    win._bars_note = {0: ("auto", 14), 1: ("frame", "00:01:02:03"), 2: "dark"}
    for i in range(3):
        win._apply_crop(i)
    texts = [lab.text() for lab in win.bars_labels]
    assert texts[0] == "picture 1920×800 at (0, 140)  of  1920×1080  ·  from 14 frames"
    assert texts[1] == "no bars  (1920×1080)  ·  measured at 00:01:02:03"
    assert texts[2].startswith("too dark to tell")
    assert all(win.slots[i].crop is None for i in range(3))   # measured, but only applied when Ignore is on
    win.bars_btn.setChecked(True)
    assert win.slots[0].crop == (0, 140, 1920, 800) and win.slots[1].crop is None


def test_score_waits_for_a_running_bar_measurement(bars_state, monkeypatch):
    win = bars_state
    fake_loaded(win, [0, 1], dims=(1920, 1080))
    win.crop_coded = {0: None, 1: (0, 140, 1920, 800), 2: None}
    monkeypatch.setattr(win, "ffmpeg", "ffmpeg.exe")
    monkeypatch.setattr(win, "_commit_holds", lambda *_a: None)
    job = running_job(win, "bars0")                           # A is still being measured
    calls = []
    win.score_videos()
    assert win._after_bars == (win.score_videos, win.score_status) and "score" not in win.active_jobs
    assert win.score_status.text() == "Measuring black bars first…"
    win._after_bars = (lambda: calls.append(1), win.score_status)
    win._bars_settled()
    assert not calls                                          # still running: nothing happens
    assert win.active_jobs.pop("bars0") is job
    win._bars_settled()
    assert calls == [1] and win._after_bars is None           # measurement in: the score carries on, once


def test_info_panel_sits_under_the_videos_not_in_the_side_panel(win):
    """2026-12-01: the info table moved from the side panel's first tab to a panel under the picture. It shows
    only while a video is open, and its heading (or F8) folds the table away."""
    from vidvsvid.metadata import VideoInfo
    from vidvsvid.widgets import INFO_ROW

    def info(path, codec):
        return VideoInfo(path=path, source="ffprobe",
                         sections=[("General", [("File name", os.path.basename(path))]),
                                   ("Video", [("Codec", codec), ("Frame rate", "24 fps")])])
    assert [win.tabs.tabText(i) for i in range(win.tabs.count())] == ["Analyze", "Tune"]
    assert win.tabs.indexOf(win.analyze_scroll) == 0 and win.tabs.indexOf(win.tune_scroll) == 1
    assert any(s.key().toString() == "F8" for s in win.findChildren(QShortcut))
    keep, was_open = dict(win.infos), win._info_open
    try:
        win.infos = {0: None, 1: None, 2: None}
        win._refresh_meta()
        assert win.info_panel.isHidden()                  # nothing open: the picture area says what to do first
        win.infos = {0: info(r"C:\v\Master.mov", "H.265"), 1: info(r"C:\v\Delivery.mkv", "H.264"), 2: None}
        win._info_open = True
        win._refresh_meta()
        assert not win.info_panel.isHidden() and not win.info_body.isHidden()
        assert win.meta_table.slots == [0, 1] and win.diff_count_label.text() == "1 difference"
        rows = win.meta_table.rowCount()
        win.only_diff.setChecked(True)
        assert win.meta_table.rowCount() == 2 < rows      # the section heading and the one row that differs
        win.only_diff.setChecked(False)
        tall = win.meta_table.maximumHeight()             # as tall as its rows, never taller
        assert win.meta_table.minimumHeight() == tall and INFO_ROW <= tall <= win.meta_table.content_height()
        win.toggle_info()
        assert win.info_body.isHidden() and not win.info_panel.isHidden()      # the heading stays, to open it again
        win.toggle_info()
        assert not win.info_body.isHidden()
    finally:
        win.infos, win._info_open = keep, was_open
        win.only_diff.setChecked(False)
        win._refresh_meta()


def test_no_system_message_boxes_anywhere_in_the_app():
    """Every message is the app's own dialog: no QMessageBox, QInputDialog or QErrorMessage in the package."""
    import re
    pkg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vidvsvid")
    for name in sorted(os.listdir(pkg)):
        if name.endswith(".py"):
            with open(os.path.join(pkg, name), encoding="utf-8") as f:
                code = "\n".join(line.split("#")[0] for line in f.read().splitlines()
                                 if not line.lstrip().startswith(('"""', "'''")))
            assert not re.search(r"\b(QMessageBox|QInputDialog|QErrorMessage)\s*[(.]", code), name
