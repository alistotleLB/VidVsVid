"""Fixes from the technical audit of 2026-12-03 (applied 2026-12-04), one block per batch:
1 memory (finished jobs, closed message windows), 2 the score (phone videos, the winner's badge, HDR next to
SDR), 3 sessions (damaged files, a session waiting for its videos, reference before offsets), 4 smaller ones
(two actions waiting for black bars, HDR reads, the update check).

The window is built offscreen and never shown, with the fixtures of test_audit_window.py."""
import gc
import json
import os
import subprocess
import time
import weakref
from types import SimpleNamespace

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from test_audit_window import W, clean, fake_loaded, ini, qapp, running_job, win  # noqa: E402,F401
from test_devibify_widgets import OUTLINE_ONLY, _corner, card_rect, near, pixels, score_result  # noqa: E402

from vidvsvid import jobs, scoring, session, theme, util, widgets  # noqa: E402


def _settle(until, secs=5.0):
    """Let queued signals and deferred deletes run until `until()` holds."""
    end = time.monotonic() + secs
    while time.monotonic() < end:
        QCoreApplication.processEvents()
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        gc.collect()
        if until():
            return True
        time.sleep(0.01)
    return until()


# ================================================================== 1: memory
def test_a_finished_job_and_what_its_work_held_are_freed(win):
    big = np.ones(1000)
    held, got = weakref.ref(big), []
    job = win._start_job("t_free", lambda _j, big=big: len(big), done=got.append)
    ref = weakref.ref(job)
    del job, big
    assert _settle(lambda: got == [1000] and ref() is None and held() is None)
    assert "t_free" not in win.active_jobs


def test_a_cancelled_job_is_freed_once_its_work_stops(win):
    def work(job):
        while True:
            job.check()
            time.sleep(0.01)
    ref = weakref.ref(win._start_job("t_cancel", work))
    win._cancel_job("t_cancel")
    assert _settle(lambda: ref() is None)


def test_job_lets_go_of_its_work_when_it_ends(qapp):
    j = jobs.Job(lambda _j: 1)
    ended = []
    j.finished.connect(lambda: ended.append(1))
    j.start()
    assert _settle(lambda: ended == [1])
    assert j.fn is None and not j.running


def test_a_job_outliving_its_qt_side_ends_quietly(qapp, monkeypatch):
    """While the app closes, a cancelled job can still be finishing when its Qt side is gone: it must end
    without an error in its thread."""
    import threading

    from shiboken6 import Shiboken
    gate, out, thread_errors = [], [], []
    monkeypatch.setattr(threading, "excepthook", lambda a: thread_errors.append(a.exc_value))

    def work(job):
        while not gate:
            time.sleep(0.005)
        return 1
    j = jobs.Job(work)
    j.start()
    Shiboken.delete(j)                                           # its Qt side goes first
    gate.append(1)
    end = time.monotonic() + 5
    while j.running and time.monotonic() < end:
        time.sleep(0.01)
    time.sleep(0.05)                                             # (the thread's last step after `running`)
    out.append(j.running)
    assert out == [False] and j.fn is None and thread_errors == []


def test_a_closed_message_window_is_freed(qapp, monkeypatch):
    from vidvsvid import about
    monkeypatch.setattr(about.util, "test_quiet", lambda: False)
    monkeypatch.setattr(about.MessageDialog, "exec", lambda self: 1)        # "clicked OK" without showing it
    gone = []
    dlg = about.MessageDialog(None, "Saved", "All good.")
    dlg.destroyed.connect(lambda *_a: gone.append(1))
    assert about.run(dlg) == 1
    assert _settle(lambda: gone == [1])


# ================================================================== 2: the score
def _phone_clip(ffmpeg, folder):
    """flat.mp4 (320x180) and phone.mp4: the same stored pictures, marked to be shown turned a quarter."""
    flat, phone = str(folder / "flat.mp4"), str(folder / "phone.mp4")

    def run(*a):
        subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-y", *a], check=True,
                       creationflags=util.no_window_flags())
    run("-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=2", "-c:v", "libx264", "-crf", "10",
        "-pix_fmt", "yuv420p", flat)
    run("-display_rotation", "90", "-i", flat, "-c", "copy", phone)
    return flat, phone


def test_phone_video_coded_size_is_kept_upright(qapp):
    from vidvsvid.slot import Slot
    s = Slot(0)
    vals = {"video_params": {"w": 1920, "h": 1080, "rotate": 270}, "dwidth": 1080, "dheight": 1920,
            "duration": 5.0, "container_fps": 30.0}
    s._get = lambda name, default=None: vals.get(name, default)
    s.refresh_props()
    assert s.rotated and s.coded == (1080, 1920) and s.dims == (1080, 1920)
    vals.update(video_params={"w": 1920, "h": 1080, "rotate": 180}, dwidth=1920, dheight=1080)
    s.refresh_props()
    assert s.rotated and s.coded == (1920, 1080)                    # upside down: same size


def test_score_reads_a_phone_video_upright(ffmpeg, job, tmp_path):
    flat, phone = _phone_clip(ffmpeg, tmp_path)
    a, _ = jobs.sample_luma(job, ffmpeg, flat, 0.5, 25, None, (320, 180), nframes=1)
    b, _ = jobs.sample_luma(job, ffmpeg, phone, 0.5, 25, None, (180, 320), nframes=1)   # its upright coded size
    assert b[0].shape == (320, 180)
    assert any(np.abs(np.rot90(a[0], k) - b[0]).mean() < 2 for k in (1, 3))          # the same picture, turned
    bars = jobs.clip_bars(job, ffmpeg, phone, [[0.5]], 24, exact=True)
    assert tuple(bars["size"]) == (180, 320)                                      # bars measured upright too


def _outlined(a, view, k, n):
    r = card_rect(view, k, n)
    edge = a[3:6, int(r.center().x()) - 10:int(r.center().x()) + 10]
    return near(edge, theme.SLOT_COLORS[k], 40).any()


def test_a_near_tie_shows_no_winner_on_the_cards(qapp):
    """81.4 and 80.9 both read 81 and the verdict says "too close to call": no outline, no badge."""
    v = widgets.ScoreView()
    v.resize(420, 100)
    v.set_result(score_result({0: 81.4, 1: 80.9}, 0))
    a = pixels(v)
    for k in range(2):
        assert not _outlined(a, v, k, 2), k
        assert near(_corner(a, card_rect(v, k, 2)), theme.SLOT_COLORS[k], 30).sum() <= OUTLINE_ONLY
    v.set_result(score_result({0: 86.0, 1: 80.9}, 0))           # 5 points apart: the verdict names A
    a = pixels(v)
    assert _outlined(a, v, 0, 2) and not _outlined(a, v, 1, 2)
    assert near(_corner(a, card_rect(v, 0, 2)), theme.SLOT_COLORS[0], 30).sum() >= 150


def test_hdr_next_to_sdr_is_noted_under_the_score(W):
    names = {0: "A", 1: "B", 2: "C"}
    assert scoring.hdr_mix_note({0: {"hdr": False}, 1: {"hdr": False}}, names) == []
    assert scoring.hdr_mix_note({0: {"hdr": True}, 1: {"hdr": True}}, names) == []
    note = scoring.hdr_mix_note({0: {"hdr": True}, 1: {"hdr": False}, 2: {"hdr": False}}, names)
    assert note == ["A is HDR and B and C are not, so the score can't compare them fairly"]


def test_dolby_vision_profile_5_counts_as_hdr(qapp):
    """Its transfer stays "" (the plain YUV maths does not apply), yet the stored picture is HDR."""
    from vidvsvid import metadata
    side = [{"side_data_type": "DOVI configuration record", "dv_profile": 5, "dv_bl_signal_compatibility_id": 0}]
    sdr_base = [{"side_data_type": "DOVI configuration record", "dv_profile": 8,
                 "dv_bl_signal_compatibility_id": 2}]
    for sd, want in ((side, True), (sdr_base, False)):
        probe = {"format": {"filename": "x.mkv", "duration": "10"},
                 "streams": [{"codec_type": "video", "codec_name": "hevc", "width": 3840, "height": 2160,
                              "pix_fmt": "yuv420p10le", "r_frame_rate": "24/1", "side_data_list": sd}]}
        info = metadata.build_from_ffprobe("x.mkv", probe, {}, {})
        assert info.transfer == "" and info.hdr is want, sd


# ================================================================== 3: sessions
def _session_file(folder, **fields):
    p = folder / "s.vcsession"
    p.write_text(json.dumps({"app": "VideoCompare", "version": 2, "files": [None, None, None], **fields}),
                 encoding="utf-8")
    return str(p)


def test_session_loader_removes_unusable_values(tmp_path):
    d = session.load(_session_file(
        tmp_path, filter="abc", channel=2, enhance=1.5, ref=7, audio=True, single=1, grid="yes", loop=False,
        layout=5, wipe_orient="h", zoom=0, cx=0.4, cy=float("nan"), wipe=["a"], roi=[1, 2],
        diff={"style": None, "gain_slider": 40, "thresh": "x"}, time=float("inf"),
        offsets=[{"t": float("nan"), "x": 2.0, "y": 1e12}]))
    for gone in ("filter", "enhance", "ref", "audio", "grid", "layout", "zoom", "cy", "wipe"):
        assert gone not in d, gone
    assert (d["channel"], d["single"], d["loop"], d["wipe_orient"], d["cx"]) == (2, 1, False, "h", 0.4)
    assert d["in"] is None and d["out"] is None and d["roi"] is None and d["time"] == 0.0
    assert d["diff"] == {"gain_slider": 40}
    assert d["offsets"][0] == {"t": 0.0, "x": 2.0, "y": 0.0}
    good = session.load(_session_file(tmp_path, filter=2, ref=1, audio=-1, zoom=2.5, wipe=[0.5], roi=[1, 2, 3, 4]))
    assert (good["filter"], good["ref"], good["audio"], good["zoom"], good["wipe"], good["roi"]) == \
        (2, 1, -1, 2.5, [0.5], [1, 2, 3, 4])
    assert good["in"] is None                                    # never set: still "not set"


def test_absurd_numbers_in_a_session_file_are_removed(tmp_path):
    p = tmp_path / "huge.vcsession"
    huge = "1" + "0" * 400                                       # a whole number no float can hold
    p.write_text('{"app": "VideoCompare", "version": 2, "files": [null, null, null], "filter": %s, "zoom": %s, '
                 '"time": %s, "offsets": [{"t": %s}]}' % (huge, huge, huge, huge), encoding="utf-8")
    d = session.load(str(p))
    assert "filter" not in d and "zoom" not in d and d["time"] == 0.0 and d["offsets"][0]["t"] == 0.0


def test_a_damaged_session_opens_in_the_window(win, tmp_path):
    p = _session_file(tmp_path, filter="abc", channel=99, **{"in": "x", "out": None}, diff=[1], zoom=None)
    win.open_session(p)                                          # raised ValueError / TypeError before the fix
    assert win.session_path == p
    assert 0 <= win.channel_combo.currentIndex() < win.channel_combo.count()


def test_a_waiting_session_is_dropped_when_other_videos_open_or_close(win, monkeypatch):
    for s in win.slots:
        monkeypatch.setattr(s, "open", lambda _p: None)       # nothing is really opened
    data = {"files": ["a.mp4", "b.mp4", None]}
    win._pending_session = data
    win.load(0, "a.mp4")                                         # the session's own video: it keeps waiting
    assert win._pending_session is data
    win.load(2, "other.mp4")                                     # another video: its settings fit no more
    assert win._pending_session is None
    win._pending_session = data
    win.clear_slot(1, keep_session=True)                         # its video failed to open: the rest restore
    assert win._pending_session is data
    win.clear_slot(1)                                            # closed by the user
    assert win._pending_session is None


def test_a_session_sets_its_reference_before_the_offsets(win, monkeypatch):
    fake_loaded(win, [0, 1], dims=(1920, 1080))
    order = []
    monkeypatch.setattr(win.ref_combo, "setCurrentIndex", lambda _i: order.append("ref"))
    for k in range(3):
        monkeypatch.setattr(win.off_t[k], "setValue", lambda _v: order.append("offset"))
    monkeypatch.setattr(win, "seek_all", lambda _t: None)
    win._pending_session = {"files": ["a.mp4", "b.mp4", None], "ref": 1, "time": 0.0,
                            "offsets": [{"t": 0, "x": 0, "y": 0}, {"t": 100, "x": 0, "y": 0}, {}]}
    win._apply_pending_session()
    assert order[0] == "ref" and order.count("offset") == 2


# ================================================================== 4: smaller ones
def test_score_and_auto_align_can_both_wait_for_the_bars(win):
    fake_loaded(win, [0])
    calls = []

    def score():
        calls.append("score")

    def align():
        calls.append("align")
    job = running_job(win, "bars0")
    try:
        assert win._wait_for_bars(score, win.score_status)
        assert win._wait_for_bars(align, win.align_status)
        assert win._wait_for_bars(score, win.score_status)        # asked twice: still runs once
        assert win._after_bars == (score, win.score_status)       # the first one waiting
        assert win.active_jobs.pop("bars0") is job
        win._bars_settled()
        assert calls == ["score", "align"] and win._after_bars is None
    finally:
        win._after_bars = None


def test_hdr_values_are_only_read_while_they_can_be_seen(win, monkeypatch):
    started = []
    monkeypatch.setattr(win, "_start_job", lambda name, *a, **k: started.append(name))
    monkeypatch.setattr(win, "ffmpeg", "ffmpeg.exe")
    fake_loaded(win, [0], dims=(1920, 1080), frame=True)
    s = win.slots[0]
    s.coded = (1920, 1080)
    monkeypatch.setattr(s, "time_pos", lambda: 1.0)
    win.infos[0] = SimpleNamespace(transfer="pq", matrix="bt2020")
    try:
        win.canvas.hover = None
        win._request_hdr()
        assert started == []                                    # the mouse is not over a picture
        win.canvas.hover = {"u": (0.5, 0.5)}
        win._request_hdr()
        assert started == ["hdr0"]
        win._on_hdr(0, 1.0, s.path, None)                       # FFmpeg could not read that frame
        win._request_hdr()
        assert started == ["hdr0"] and win.nits_at(0, 10, 10) is None    # not asked again; nothing to show
    finally:
        win.canvas.hover = None
        win.hdr_failed.clear()


def test_a_connection_cut_mid_answer_ends_the_update_check(qapp, monkeypatch):
    import http.client

    from vidvsvid import updates

    def cut():
        raise http.client.IncompleteRead(b"{")                  # not an OSError: it used to leave "Checking…"
    monkeypatch.setattr(updates, "fetch_latest", cut)
    c = updates.UpdateChecker()
    c._busy = True
    c._work()
    assert c.state == {"status": "failed"} and not c._busy
