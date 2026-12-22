"""Fixes in the window, playback and saved files from the technical review of 18 December 2026.

The numbers in the test names are the review's (TECH-REVIEW-2026-12-18.md). The window is built offscreen, never
shown to anyone, with its settings in a temporary .ini file; mpv is not asked to open anything: a slot is filled by
hand with what mpv would have reported."""
import json
import os
import subprocess
import sys
import textwrap
import types

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from OpenGL import GL as REAL_GL  # noqa: E402
from PySide6.QtCore import QCoreApplication, QEvent, QPoint, QSettings, Qt, QTimer  # noqa: E402
from PySide6.QtGui import QImage, QKeySequence, QShortcut  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import QApplication, QMenu, QWidget  # noqa: E402

from vidvsvid import jobs, util  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_KEEP = []


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


@pytest.fixture(scope="module")
def W(qapp):
    from vidvsvid import window
    return window


@pytest.fixture(scope="module")
def the_window(W, tmp_path_factory):
    mp = pytest.MonkeyPatch()
    ini = str(tmp_path_factory.mktemp("settings") / "VidVsVid.ini")
    mp.setattr(W, "make_settings", lambda: QSettings(ini, QSettings.IniFormat))
    for name in ("_refresh_shell_entry", "_update_detected", "_update_engine_label"):
        mp.setattr(W.MainWindow, name, lambda self: None)
    mp.setattr(W.MainWindow, "_on_shell_entry", lambda self, on: None)
    w = W.MainWindow()
    for t in w.findChildren(QTimer):
        t.stop()
    yield w
    for t in w.findChildren(QTimer):
        t.stop()
    for sl in w.slots:
        sl.shutdown()
    w.deleteLater()
    QApplication.processEvents()
    del w
    mp.undo()


@pytest.fixture
def win(the_window, monkeypatch):
    """The window with nothing open. Opening a file only notes it; `ready` fills in what mpv would report."""
    w = the_window
    w.seeks = []

    def fake_open(s):
        def op(path):
            s.path, s.has_media, s.has_frame, s.held = path, True, False, False
            s.dims = s.coded = s.crop = None
            s.fps = s.duration = 0.0
            s.load_id = getattr(s, "load_id", 0) + 1
            s.ring_drop()
        return op
    for s in w.slots:
        monkeypatch.setattr(s, "open", fake_open(s))
        monkeypatch.setattr(s, "seek", lambda t, exact=True, i=s.idx: w.seeks.append((i, round(t, 4))))
        monkeypatch.setattr(s, "refresh_props", lambda: None)
    monkeypatch.setattr(w, "_read_info", lambda i: None, raising=False)      # (there are no real files to read)
    tools = w.ffprobe, w.ffmpeg
    yield w
    w.ffprobe, w.ffmpeg = tools
    w._align_busy = False
    for j in list(w.active_jobs.values()):
        if hasattr(j, "cancel"):
            j.cancel()
    w.active_jobs.clear()
    w.playing = w.canvas.playing = False
    w._bf = None
    w.close_all()
    for s in w.slots:
        s.path, s.has_media, s.has_frame, s.held, s.fps, s.duration = None, False, False, False, 0.0, 0.0
        s.dims = s.coded = s.crop = None
        s.render_scale = 1.0
        s._obs.clear()
    w.loop_btn.setChecked(False)
    w.flicker_btn.setChecked(False)
    w.bars_auto.setChecked(False)
    w.bars_btn.setChecked(False)
    w.speed_combo.setCurrentIndex(3)
    for t in w.findChildren(QTimer):
        t.stop()


@pytest.fixture
def msgs(monkeypatch):
    calls = []
    from vidvsvid import dialogs
    monkeypatch.setattr(dialogs, "message", lambda _p, title, text, details=None, kind="info": calls.append(title))
    return calls


def ready(w, i, fps=25.0, dims=(1920, 1080), duration=60.0):
    s = w.slots[i]
    s.dims = s.coded = dims
    s.fps, s.duration, s.has_frame = fps, duration, True
    w._on_loaded(i)
    w._cancel_job(f"bars{i}")


def put(w, i, path, **kw):
    w.load(i, str(path))
    ready(w, i, **kw)


def files(tmp_path, *names):
    out = []
    for n in names:
        (tmp_path / n).write_bytes(b"x")
        out.append(str(tmp_path / n))
    return out


def write(path, **data):
    path.write_text(json.dumps({"app": "VideoCompare", "version": 2, **data}), encoding="utf-8")
    return str(path)


def read(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


OFFS = [{"t": 0, "x": 0.0, "y": 0.0}, {"t": 12, "x": 1.5, "y": -2.0}, {"t": -7, "x": 0.0, "y": 3.0}]


# ------------------------------------------------------------------ W1-W3: sessions
def test_W1_a_missing_video_stays_in_the_session(win, msgs, tmp_path):
    a, c = files(tmp_path, "a.mp4", "c.mp4")
    gone = str(tmp_path / "gone" / "b.mp4")
    near = os.path.join("near", "b.mp4")
    p = write(tmp_path / "s.vcsession", files=[a, gone, c], files_rel=["a.mp4", near, "c.mp4"], offsets=OFFS)
    win.open_session(p)
    ready(win, 0)
    ready(win, 2)
    win.save_session()
    d = read(p)
    assert d["files"] == [a, gone, c]
    assert d["files_rel"] == ["a.mp4", near, "c.mp4"]
    assert d["offsets"] == OFFS


def test_W1_a_video_that_fails_to_open_stays_and_so_does_a_missing_reference(win, msgs, tmp_path):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    p = write(tmp_path / "s.vcsession", files=[a, b, None], offsets=OFFS, ref=0)
    win.open_session(p)
    ready(win, 1)
    win._on_failed(0, "bad file")
    assert win.loaded() == [1]
    win.save_session()
    d = read(p)
    assert d["files"] == [a, b, None] and d["offsets"][:2] == OFFS[:2] and d["ref"] == 0


def test_W1_a_filled_or_closed_slot_replaces_the_missing_video(win, msgs, tmp_path):
    a, new = files(tmp_path, "a.mp4", "new.mp4")
    p = write(tmp_path / "s.vcsession", files=[a, str(tmp_path / "gone.mp4"), None], offsets=OFFS)
    win.open_session(p)
    ready(win, 0)
    put(win, 1, new)
    win.save_session()
    d = read(p)
    assert d["files"] == [a, new, None] and d["offsets"][1]["t"] == 0
    win.clear_slot(1)
    win.save_session()
    assert read(p)["files"] == [a, None, None]


def test_W1_a_newer_version_s_fields_survive(win, msgs, tmp_path):
    a, = files(tmp_path, "a.mp4")
    p = write(tmp_path / "s.vcsession", version=7, files=[a, None, None, "D:\\fourth.mp4"], offsets=OFFS + [{"t": 4}],
              future={"x": [1, 2]}, diff={"style": 1, "palette": "viridis"})
    win.open_session(p)
    ready(win, 0)
    win.save_session()
    d = read(p)
    assert d["version"] == 7 and d["future"] == {"x": [1, 2]}
    assert d["diff"]["palette"] == "viridis" and d["diff"]["style"] == 1
    assert d["files"][3] == "D:\\fourth.mp4" and d["offsets"][3] == {"t": 4}
    assert not {"keep", "beside", "newer_version"} & set(d)


def test_W2_no_saving_while_a_session_is_opening(win, msgs, tmp_path):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    p = write(tmp_path / "s.vcsession", files=[a, b, None], offsets=OFFS)
    before = read(p)
    win.open_session(p)
    ready(win, 0)
    win.save_session()
    assert read(p) == before
    assert "still opening" in win.status.currentMessage()
    ready(win, 1)
    win.save_session()
    assert read(p)["offsets"][1] == OFFS[1]


def test_W2_giving_up_a_half_opened_session_lets_go_of_its_file(win, msgs, tmp_path):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    win.open_session(write(tmp_path / "s.vcsession", files=[a, b, None], offsets=OFFS))
    ready(win, 0)
    win.clear_slot(1)
    assert win.session_path is None


def test_W3_closing_the_last_video_forgets_the_session(win, msgs, tmp_path):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    win.open_session(write(tmp_path / "s.vcsession", files=[a, b, None]))
    ready(win, 0)
    ready(win, 1)
    assert "s.vcsession" in win.windowTitle()
    win.clear_slot(0)
    assert win.session_path is not None
    win.clear_slot(1)
    assert win.session_path is None and "s.vcsession" not in win.windowTitle()


# ------------------------------------------------------------------ W4-W6: files
def _put_text(path, text):
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def test_W4_a_taken_name_gets_a_number(tmp_path):
    p = tmp_path / "A_film_00-00-01-00.png"
    used = [util.write_whole(str(p), lambda tmp, n=n: _put_text(tmp, n), replace=False) for n in "123"]
    assert [os.path.basename(u) for u in used] == ["A_film_00-00-01-00.png", "A_film_00-00-01-00 (2).png",
                                                   "A_film_00-00-01-00 (3).png"]
    assert p.read_text() == "1" and len(list(tmp_path.iterdir())) == 3


def test_W4_native_frames_are_never_overwritten(win, W, monkeypatch, tmp_path):
    put(win, 0, "film.mp4")
    win.t = 1.0
    monkeypatch.setattr(W.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    monkeypatch.setattr(win, "_save_in_background", lambda _t, work, done, failed: done(work(None)))
    for value in (1000, 60000):
        monkeypatch.setattr(win.canvas, "capture", lambda *a, value=value, **k: {
            0: np.full((4, 6, 4), value, np.uint16)})
        win.save_native()
    names = sorted(x.name for x in tmp_path.iterdir())
    assert names == ["A_film_00-00-01-00 (2).png", "A_film_00-00-01-00.png"]
    assert QImage(str(tmp_path / names[1])).pixelColor(0, 0).alpha() < 10       # still the first one


def test_W4_the_comparison_image_survives_a_failed_save(win, W, monkeypatch, tmp_path):
    put(win, 0, "film.mp4")
    target = tmp_path / "c.png"
    target.write_bytes(b"old")

    class BrokenPicture:                             # writing it fails halfway
        def isNull(self):
            return False

        def save(self, path, *_a):
            _put_text(path, "ha")
            return False
    works = []
    monkeypatch.setattr(W.QFileDialog, "getSaveFileName", staticmethod(lambda *a, **k: (str(target), "")))
    monkeypatch.setattr(win, "_save_in_background", lambda _t, work, done, failed: works.append(work))
    for img in (BrokenPicture(), QImage(8, 8, QImage.Format_RGB32)):
        monkeypatch.setattr(win, "_grab", lambda img=img: types.SimpleNamespace(toImage=lambda: img))
        win.save_view()
    with pytest.raises(OSError):
        works[0](None)
    assert target.read_bytes() == b"old" and list(tmp_path.iterdir()) == [target]
    works[1](None)
    assert not QImage(str(target)).isNull() and list(tmp_path.iterdir()) == [target]


def test_W5_a_session_with_a_very_long_name_can_be_saved(tmp_path):
    name = "n" * 244 + ".vcsession"                  # 254 letters; Windows allows 255
    base = "\\\\?\\" + str(tmp_path) if util.IS_WIN else str(tmp_path)
    with util.atomic_open(os.path.join(base, name), encoding="utf-8") as f:
        f.write("{}")
    assert os.listdir(base) == [name]


@pytest.mark.parametrize("bad", [
    {"time": 1e300}, {"in": 1e18, "out": 1e300}, {"zoom": 1e300, "cx": 1e300, "cy": -1e300}, {"wipe": [1e300]},
    {"diff": {"gain_slider": 10 ** 12, "style": 10 ** 12, "thresh": 1e300}}, {"offsets": [{"t": 1e300, "x": 1e300}]}])
def test_W6_absurd_numbers_never_stop_a_session_halfway(win, msgs, tmp_path, bad):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    win.open_session(write(tmp_path / "s.vcsession", files=[a, b, None], **bad))
    ready(win, 0)
    ready(win, 1)
    assert win._pending_session is None and win.loaded() == [0, 1]
    assert 0 <= win.t <= 60 and abs(win.canvas.zoom) < 1e6 and abs(win.canvas.cx) <= 2


# ------------------------------------------------------------------ P1-P4, P6: picture and position
def test_P1_flicker_draws_each_video_at_its_own_scale(win, monkeypatch):
    monkeypatch.setattr(win.canvas, "size_px", lambda: (1920, 1080))
    put(win, 0, "uhd.mp4", dims=(3840, 2160))
    put(win, 1, "hd.mp4", dims=(1920, 1080))
    win.flicker_btn.setChecked(True)
    win.lighter_play = win.playing = True
    for shown in (0, 1):
        win.canvas.single = shown
        win._update_render_scales()
        assert [win.slots[i].render_scale for i in (0, 1)] == [0.5, 1.0]


def test_P2_hold_while_stepping_back_keeps_the_frame_on_screen(win, monkeypatch):
    T = 100.25 / 25
    for i in (0, 1):
        put(win, i, f"{i}.mp4")
        s = win.slots[i]
        s.ring_cap = 20
        s.ring[100] = {"tex": 0, "fbo": 0, "info": {}, "mips": True}
        s.show_cached(100, T)
        # mpv itself is eight frames earlier, decoding the frames for the next steps
        monkeypatch.setattr(s, "_get", lambda name, default=None: 92 / 25 if name == "time_pos" else default)
    win.t = T
    win._bf = {"phase": "fill", "lo": 90, "hi": 99, "n": 92, "show": 100, "target": 100, "fps": 25.0,
               "slots": [0, 1], "deadline": 1e12, "t0": 0.0}
    win.seeks.clear()
    win.hold(1)
    s = win.slots[1]
    assert s.held and s.view_key == 100 and s.hold_tc == "00:00:04:00"
    assert [i for i, t in win.seeks if 99 / 25 < t <= 100 / 25] == [1, 0]      # both go to the frame shown
    win.release_hold(1)
    assert win.off_t[1].value() == 0 and s.view_key is None


def test_P3_closing_the_reference_keeps_the_other_offsets_in_time(win):
    put(win, 0, "a.mp4", fps=24.0)
    put(win, 1, "b.mp4", fps=48.0)
    put(win, 2, "c.mp4", fps=48.0)
    win.off_t[1].setValue(24)
    win.off_t[2].setValue(-12)
    win.clear_slot(0)
    assert [win.off_t[i].value() for i in (1, 2)] == [48, -24]
    assert [round(win.slots[i].offset_t, 6) for i in (1, 2)] == [1.0, -0.5]


def test_P3_replacing_the_reference_converts_once_it_is_known(win):
    put(win, 0, "a.mp4", fps=24.0)
    put(win, 1, "b.mp4", fps=50.0)
    win.off_t[1].setValue(25)                        # 1.0417 s; by way of 50 fps it would drift
    win.load(0, "a2.mp4")
    assert win.off_t[1].value() == 25
    ready(win, 0, fps=48.0)
    assert win.off_t[1].value() == 50 and win.slots[1].offset_t == pytest.approx(25 / 24)


def _aligning(win):
    for i in (0, 1):
        put(win, i, f"{i}.mp4")
    win._align_busy = True
    win._align_from = win._align_basis() if hasattr(win, "_align_basis") else None
    j = jobs.Job(lambda _j: None, "align")
    j.slots = {0, 1}
    win.active_jobs["align"] = j
    return j


def _new_bars(win):
    win.bars_btn.setChecked(True)
    win._on_crop_found(1, "1.mp4", (0, 140, 1920, 800))


@pytest.mark.parametrize("job", [True, False])            # False: the position-only part, which has no job
@pytest.mark.parametrize("what", [lambda w: w.off_t[1].setValue(5), lambda w: w._reset_offsets(),
                                  lambda w: w.ref_combo.setCurrentIndex(1), _new_bars, lambda w: w.load(2, "2.mp4")],
                         ids=["offset", "reset", "reference", "bars", "third video"])
def test_P4_auto_align_stops_when_something_changes(win, what, job):
    j = _aligning(win)
    if not job:
        del win.active_jobs["align"]
    what(win)
    assert not win._align_busy and win.align_status.text().startswith("Stopped")
    assert j.cancelled or not job


def test_P4_its_own_result_does_not_stop_it(win):
    _aligning(win)
    win._on_align_done({1: (0.4, 1.0, (4.0, 0.0, 1.0), True, (1920, 1080))})
    assert win.off_t[1].value() == 10 and win.off_x[1].value() == -4.0
    assert win.align_status.text().startswith("Aligned")


def test_P6_auto_align_stays_inside_the_chosen_range(win, W, monkeypatch):
    for i in (0, 1):
        put(win, i, f"{i}.mp4")
    win.align_range.setValue(1)
    win.off_t[1].setValue(50)                        # it stands at 2 s
    win.seek_all(30.0)
    win.ffmpeg = win.ffmpeg or "ffmpeg"
    seen = {}

    def lag(_r, _t, _m, allowed=None):
        seen["allowed"] = allowed
        return allowed[1], 1.0, 0.0
    monkeypatch.setattr(W.analysis, "best_time_lag", lag)
    monkeypatch.setattr(W.analysis, "phase_shift", lambda *a: None)
    monkeypatch.setattr(jobs, "thumbnails", lambda *a, **k: np.zeros((300, 2, 2)))
    monkeypatch.setattr(jobs, "gray_frame", lambda *a, **k: None)
    works = []
    monkeypatch.setattr(win, "_start_job", lambda name, fn, **k: works.append(fn) or types.SimpleNamespace())
    win.auto_align()
    res = works[0](types.SimpleNamespace(report=lambda *a: None))
    assert seen["allowed"] == (0, 50)                # the search begins 1 s early: lag 25 is where it stands
    assert res[1][0] == pytest.approx(3.0, abs=0.01)


# ------------------------------------------------------------------ P5: the bit-rate graph
def test_P5_the_bit_rate_follows_the_offset(qapp):
    from vidvsvid.widgets import GraphStrip
    g = GraphStrip()
    g.resize(600, 110)
    t = np.arange(0, 10, 0.04)
    size, key = np.full(len(t), 1000), np.zeros(len(t), bool)
    size[100], key[100] = 900000, True               # the spike at 4 s of the file
    g.set_bitrate({0: {"t": t, "size": size, "key": key}})
    g.mode = "Bit rate"
    g.set_time(0.0, 8.0)

    def tick():
        return g._x_to_t(g._curves(g._plot_rect())[4][0][1][0])
    assert tick() == pytest.approx(4.0, abs=0.02)
    g.set_offsets({0: 2.0})                          # file time = timeline time + 2 s
    assert tick() == pytest.approx(2.0, abs=0.02)
    _slot, tt, vv = g._series()[0]
    assert tt[0] >= -1e-5 and tt[-1] <= 8.001
    assert tt[int(np.argmax(vv))] == pytest.approx(2.0, abs=0.52)


def test_P5_the_window_passes_offsets_on(win):
    put(win, 0, "a.mp4")
    put(win, 1, "b.mp4")
    win.off_t[1].setValue(50)
    assert win.graph.offsets == {0: 0.0, 1: 2.0}
    win._reset_offsets()
    assert win.graph.offsets[1] == 0.0


# ------------------------------------------------------------------ P9, P11: slot
@pytest.mark.parametrize("t, lands", [(0.0, 0), (0.01, 0), (0.6 / 25, 0), (0.95 / 25, 0), (1.0 / 25, 1), (1.25 / 25, 1),
                                      (7.25 / 25, 7)])
def test_P9_show_time_shows_the_frame_at_that_time(win, t, lands):
    s = win.slots[0]
    s.fps = 25.0
    s.show_time(t)
    at = win.seeks[-1][1]
    assert int(np.ceil(at * 25 - 1e-6)) == lands     # an exact seek shows the first frame at or after its target


def test_P11_the_track_mpv_plays(win, monkeypatch):
    s = win.slots[0]
    tracks = [{"type": "audio", "selected": True, "ff-index": 0}, {"type": "video", "selected": False, "ff-index": 1},
              {"type": "video", "selected": True, "ff-index": 3}]
    monkeypatch.setattr(s, "_get", lambda name, default=None: tracks if name == "track_list" else default)
    assert s.video_index() == 3
    monkeypatch.setattr(s, "_get", lambda name, default=None: default)
    assert s.video_index() is None


def test_P11_every_measurement_uses_that_track(win, W, monkeypatch):
    streams, started = {}, {}

    def gather(path, _ff, _mpvd, stream=None):
        streams["info"] = stream
    monkeypatch.setattr(W.metadata, "gather", gather)
    monkeypatch.setattr(W.threading, "Thread", lambda target, daemon: types.SimpleNamespace(start=target))
    monkeypatch.setattr(win, "infoReady", types.SimpleNamespace(emit=lambda *a: None))
    for s in win.slots:
        monkeypatch.setattr(s, "video_index", lambda: 3, raising=False)
    put(win, 0, "a.mp4")
    put(win, 1, "b.mp4")
    W.MainWindow._read_info(win, 0)
    monkeypatch.setattr(win, "_start_job", lambda name, fn, **k: started.update({name: fn}) or types.SimpleNamespace())
    win.ffmpeg, win.ffprobe = win.ffmpeg or "ffmpeg", win.ffprobe or "ffprobe"
    for name in ("packets", "clip_bars", "thumbnails", "gray_frame"):
        monkeypatch.setattr(jobs, name, lambda *a, name=name, stream=None, **k: streams.update({name: stream}) or [0])
    monkeypatch.setattr(jobs, "grab_hdr_frame", lambda *a, stream=None, full_range=False, **k: streams.update(
        grab_hdr_frame=stream, full_range=full_range))
    monkeypatch.setattr(jobs, "decode_hdr_planes", lambda *a: None)
    monkeypatch.setattr(W.analysis, "best_time_lag", lambda *a, **k: (0, 0.0, 0.0))
    monkeypatch.setattr(W.analysis, "phase_shift", lambda *a: None)
    win._start_packets(0)
    win._start_crop_detect(0)
    win.infos[0] = types.SimpleNamespace(transfer="pq", matrix="bt2020", full_range=True, fps=25.0, codec_id="hevc",
                                         deep=True, source="ffprobe")
    monkeypatch.setattr(win.slots[0], "time_pos", lambda: 1.0)
    monkeypatch.setattr(win.canvas, "pixel_info", True)
    monkeypatch.setattr(win.canvas, "hover", {"u": (0, 0)})
    win._request_hdr()
    r, t, *_ = win._clip_sources(0, 1, 0.0, 10.0, False)
    win.infos[0] = None
    win.auto_align()
    for name in ("packets0", "bars0", "hdr0", "align"):
        started[name](types.SimpleNamespace(report=lambda *a: None))
    assert streams == {"info": 3, "packets": 3, "clip_bars": 3, "thumbnails": 3, "gray_frame": 3,
                       "grab_hdr_frame": 3, "full_range": True}
    assert r["stream"] == t["stream"] == 3


def test_P11_details_are_read_again_for_the_right_track(win, monkeypatch):
    put(win, 0, "a.mp4")
    win._info_stream = {0: 0}
    again = []
    monkeypatch.setattr(win, "_read_info", lambda i: again.append(i), raising=False)
    monkeypatch.setattr(win.slots[0], "video_index", lambda: 2, raising=False)
    win._on_info(0, types.SimpleNamespace(path="a.mp4", fps=25.0, duration=1.0, transfer=None))
    assert again == [0] and win.infos[0] is None


# ------------------------------------------------------------------ P10, P12, P13
def test_P10_a_new_leader_plays_at_the_chosen_speed(win, monkeypatch):
    speeds = {}
    for i in (0, 1):
        put(win, i, f"{i}.mp4")
        monkeypatch.setattr(win.slots[i], "set_speed", lambda v, i=i: speeds.update({i: v}))
        win.slots[i]._obs["time-pos"] = 5.0 + 0.1 * i
    win.audio_combo.setCurrentIndex(0)
    win.playing = True
    win._tick()
    assert speeds[1] < 0.95                          # ahead: slowed down
    win.audio_combo.setCurrentIndex(1)
    win._tick()
    assert speeds[1] == 1.0


def test_P12_the_difference_view_says_what_its_colours_mean(win, monkeypatch):
    from vidvsvid.overlay import Overlay
    for i in (0, 1):
        put(win, i, f"{i}.mp4")
    c, seen = win.canvas, []
    monkeypatch.setattr(c, "gl_ok", True)
    ov = Overlay(c, lambda i: None)
    ov.resize(900, 600)
    ov._bottom_chip = lambda p, x, y, w, h, slot, base: seen.append("  ·  ".join([base] + ov._view_tags()))
    old = c.diff_style, c.enhance, c.layout_mode
    try:
        c.layout_mode, c.enhance = "diff", 1
        for c.diff_style in range(4):
            img = QImage(900, 600, QImage.Format_ARGB32_Premultiplied)
            img.fill(Qt.transparent)
            ov.render(img)
        assert ["Black = identical" in t for t in seen] == [True, True, False, False]
        assert "Red = A brighter, blue = B brighter" in seen[2] and "Red = different" in seen[3]
        assert not any("Artifacts" in t for t in seen)
        c.layout_mode = "side"
        assert any("Artifacts" in t for t in ov._view_tags())
    finally:
        c.diff_style, c.enhance, c.layout_mode = old


def test_P13_a_session_s_bars_setting_wins(win, msgs, tmp_path):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    win.bars_auto.setChecked(True)
    win.open_session(write(tmp_path / "s.vcsession", files=[a, b, None], ignore_bars=False))
    ready(win, 0)
    ready(win, 1)
    assert not win.bars_btn.isChecked()
    win.close_all()
    win.bars_btn.setChecked(False)
    win.load(0, a)
    assert win.bars_btn.isChecked()                  # an ordinary opening still follows "automatically"


# ------------------------------------------------------------------ R1-R7
@pytest.mark.parametrize("fps, t, tc", [(0.5, 3723.0, "01:02:03:00"), (0.1, 25.0, "00:00:25:00"),
                                        (0.001, 5.0, "00:00:05:00"), (1.0, 7.2, "00:00:07:00"), (25.0, 1.5, "00:00:01:12"),
                                        (23.976, 2.0, "00:00:01:23")])
def test_R1_timecode_at_very_low_frame_rates(fps, t, tc):
    assert util.fmt_tc(t, fps) == tc
    assert util.frame_index(t, fps) == int(t * fps + 1e-6)


def test_R1_a_time_lapse_can_be_stepped(win):
    put(win, 0, "lapse.mp4", fps=0.25, duration=400.0)
    win.step(1)
    win.step(1)
    assert util.frame_index(win.t, 0.25) == 2 and "f 2" in win.time_label.text()
    assert util.fmt_fps(0.25) == "0.25" and util.fmt_fps(0.004) == "0.004"


def test_R2_a_missing_video_engine_is_explained(tmp_path):
    code = textwrap.dedent("""
        import sys
        class NoMpv:
            def find_spec(self, name, path=None, target=None):
                if name == "mpv":
                    raise OSError("Cannot find libmpv-2.dll")
        sys.meta_path.insert(0, NoMpv())
        from vidvsvid import app, dialogs
        from PySide6.QtWidgets import QApplication
        dialogs.message = lambda p, title, *a, **k: print("SAID", title, QApplication.instance() is not None)
        print("RC", app.main(["x"]))
    """)
    env = dict(os.environ, VC_TEST_QUIET="1", VC_DATA_DIR=str(tmp_path), QT_QPA_PLATFORM="offscreen")
    r = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True, timeout=60,
                       creationflags=util.no_window_flags())
    assert "SAID The video engine is missing True" in r.stdout and "RC 1" in r.stdout, r.stdout + r.stderr


def test_R3_an_old_message_does_not_close_a_newer_video(win, monkeypatch):
    from vidvsvid import dialogs
    win.load(0, "broken.mp4")
    monkeypatch.setattr(dialogs, "message", lambda *a, **k: put(win, 0, "good.mp4"))     # it arrives meanwhile
    win._on_failed(0, "bad")
    assert win.loaded() == [0] and win.slots[0].path == "good.mp4"


def test_R3_a_late_failure_of_a_replaced_file_is_ignored(win):
    s, seen = win.slots[2], []
    s.fileFailed.disconnect(win._on_failed)
    note = lambda i, err: seen.append(err)           # noqa: E731
    s.fileFailed.connect(note)
    try:
        s.has_media, s._entry = True, 8
        s._on_ended(7, "old")
        s._on_ended(8, "new")
        s._on_ended(None, "unknown")
        assert seen == ["new", "unknown"]
    finally:
        s.fileFailed.disconnect(note)
        s.fileFailed.connect(win._on_failed)
        s.has_media, s._entry = False, None


def test_R4_closing_the_last_video_stops_everything(win):
    put(win, 0, "a.mp4")
    win.loop_btn.setChecked(True)
    win.seek_all(10.0)
    win.mark_in()
    win.toggle_play()
    assert win.playing
    win.clear_slot(0)
    assert not win.playing and not win.canvas.playing
    assert (win.t, win.in_t, win.out_t, win.duration()) == (0.0, None, None, 0.0)
    assert win.time_label.text().startswith("00:00:00:00")
    win._tick()
    assert not win.playing


def test_R4_playback_stops_when_only_held_videos_are_left(win):
    put(win, 0, "a.mp4")
    put(win, 1, "b.mp4")
    win.toggle_play()
    win.hold(1)
    win.clear_slot(0)
    assert not win.playing and win.loaded() == [1]


def test_R5_keys_act_on_the_tour_while_it_shows(qapp):
    from vidvsvid.tour import Tour
    top = QWidget()
    top.resize(800, 500)
    hits = []
    for k in ("Space", "Left", "Right", "Esc", "Return", "L"):
        QShortcut(QKeySequence(k), top).activated.connect(lambda k=k: hits.append(k))
    top.show()
    top.activateWindow()
    QApplication.processEvents()
    t = Tour(top, [(top, f"Step {i}", "Text") for i in range(5)])
    done = []
    t.finished.connect(done.append)
    t.start()
    for key, step in ((Qt.Key_Space, 1), (Qt.Key_Right, 2), (Qt.Key_Left, 1), (Qt.Key_Return, 2), (Qt.Key_L, 2)):
        QTest.keyClick(t, key)
        assert t.i == step and not hits
    QTest.keyClick(t, Qt.Key_Escape)
    assert done == [False] and not hits
    QTest.keyClick(top, Qt.Key_Space)
    assert hits == ["Space"]                         # the app has its keys back
    top.close()
    top.deleteLater()


def _flush():
    QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
    QApplication.processEvents()


def test_R6_menus_do_not_pile_up(win, W, monkeypatch):
    class UnshownMenu(QMenu):
        def exec(self, *_a):
            return None

    def open_both():
        with monkeypatch.context() as m:
            m.setattr(W, "QMenu", UnshownMenu)
            win._canvas_menu(QPoint(0, 0))
        win._fill_file_menu()
        _flush()
        return len(win.findChildren(QMenu))
    n = open_both()
    assert [open_both() for _ in range(3)] == [n] * 3
    assert any(a.menu() and a.text() == "Recent videos" for a in win.file_menu.actions())


def test_R7_a_refused_capture_buffer_is_not_used(win, monkeypatch):
    from vidvsvid import canvas as canvas_mod
    gone = []

    class NoBuffers:
        def __getattr__(self, name):
            if name in ("glGenTextures", "glGenFramebuffers"):
                return lambda n: 5
            if name in ("glDeleteTextures", "glDeleteFramebuffers"):
                return lambda *a: gone.append(name)
            if name.startswith("gl"):
                return lambda *a, **k: 0             # (a check that never says "complete")
            return getattr(REAL_GL, name)
    put(win, 0, "a.mp4")
    c = win.canvas
    monkeypatch.setattr(canvas_mod, "GL", NoBuffers())
    for name in ("_begin_pass", "_render_slots", "makeCurrent", "doneCurrent"):
        monkeypatch.setattr(c, name, lambda: None)
    monkeypatch.setattr(c, "_draw", lambda *a, **k: pytest.fail("drew into a broken buffer"))
    monkeypatch.setattr(c, "gl_ok", True)
    monkeypatch.setattr(c, "_ready", lambda s: True)
    c._tmp.clear()
    assert c.capture([0]) == {}
    assert not c._tmp and gone == ["glDeleteFramebuffers", "glDeleteTextures"]


def test_R7_the_caller_says_so(win, W, monkeypatch, tmp_path):
    for i in (0, 1):
        put(win, i, f"{i}.mp4")
        monkeypatch.setattr(win.slots[i], "time_pos", lambda: win.t)
    monkeypatch.setattr(win.canvas, "capture", lambda *a, **k: {})
    monkeypatch.setattr(W.QFileDialog, "getExistingDirectory", staticmethod(lambda *a, **k: str(tmp_path)))
    win.save_native()
    assert "Could not read the frame" in win.status.currentMessage()
    win._align_busy = True
    win._align_space()
    assert not win._align_busy and "Could not read the picture" in win.align_status.text()


# ------------------------------------------------------------------ S8: old scores
def test_S8_every_change_is_announced(win, monkeypatch):
    put(win, 0, "a.mp4")
    put(win, 1, "b.mp4")
    calls = []
    monkeypatch.setattr(win, "_score_stale", lambda: calls.append(1), raising=False)

    def says(fn):
        calls.clear()
        fn()
        return bool(calls)
    assert says(lambda: win.off_t[1].setValue(3))
    assert says(lambda: win.off_x[1].setValue(2.0))
    assert says(win._reset_offsets)
    assert not says(win._reset_offsets)              # nothing to reset: nothing changed
    assert says(lambda: win._on_crop_found(1, "b.mp4", (0, 140, 1920, 800)))
    assert not says(lambda: win.bars_btn.setChecked(True))      # (the score leaves the bars out either way)
    assert says(lambda: win._on_align_done({1: (0.4, 1.0, None, True, (1920, 1080))}))
    assert says(lambda: win.load(2, "c.mp4"))
    assert says(lambda: win.clear_slot(2))
    win.hold(1)
    win.t += 1.0
    monkeypatch.setattr(win.slots[1], "exact_time_pos", lambda: 0.2)
    assert says(lambda: win.release_hold(1))
    assert not says(lambda: win.seek_all(3.0))


# ------------------------------------------------------------------ found by the second review of these fixes
def test_a_session_without_any_usable_video_is_let_go_of(win, msgs, tmp_path):
    other, bad = files(tmp_path, "other.mp4", "bad.mp4")
    for name, f in (("gone.vcsession", str(tmp_path / "gone.mp4")), ("bad.vcsession", bad)):
        p = write(tmp_path / name, files=[f, None, None], offsets=OFFS)
        before = read(p)
        win.open_session(p)
        if f == bad:
            win._on_failed(0, "bad file")
        assert win._pending_session is None
        put(win, 0, other)
        assert win.session_path is None
        assert read(p) == before
        win.close_all()


def test_a_replacement_that_fails_to_open_does_not_lose_the_missing_video(win, msgs, tmp_path):
    a, bad = files(tmp_path, "a.mp4", "bad.mp4")
    gone = str(tmp_path / "gone.mp4")
    p = write(tmp_path / "s.vcsession", files=[a, gone, None], offsets=OFFS)
    win.open_session(p)
    ready(win, 0)
    win.load(1, bad)
    win._on_failed(1, "bad file")
    win.save_session()
    d = read(p)
    assert d["files"] == [a, gone, None] and d["offsets"][1] == OFFS[1]


def test_saving_while_a_replacement_opens_does_not_lose_the_missing_video(win, msgs, tmp_path):
    a, new = files(tmp_path, "a.mp4", "new.mp4")
    gone = str(tmp_path / "gone.mp4")
    p = write(tmp_path / "s.vcsession", files=[a, gone, None], offsets=OFFS)
    win.open_session(p)
    ready(win, 0)
    before = read(p)
    win.load(1, new)                                  # not open yet: it may still turn out to be unusable
    win.save_session()
    assert read(p) == before and "still opening" in win.status.currentMessage()
    d = win._session_data()                           # nor would any other way of saving drop it
    assert d["files"] == [a, gone, None] and d["offsets"][1] == OFFS[1]
    win._on_failed(1, "bad file")
    win.save_session()
    assert read(p)["files"] == [a, gone, None] and read(p)["offsets"][1] == OFFS[1]
    put(win, 1, new)                                  # one that opens takes the place
    win.save_session()
    assert read(p)["files"] == [a, new, None]


def test_settings_this_build_cannot_use_survive(win, msgs, tmp_path, monkeypatch):
    monkeypatch.setattr(util, "PRO_TOOLS", False)
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    offs = [{"t": 0, "x": 0.0, "y": 0.0, "turn": 90}, {"t": 3, "x": 0.0, "y": 0.0, "turn": 180}]
    p = write(tmp_path / "s.vcsession", files=[a, None, None], offsets=offs, roi=[1, 2, 30, 40])
    win.open_session(p)
    ready(win, 0)
    win.save_session()
    d = read(p)
    assert d["offsets"][0] == offs[0] and d["roi"] == [1, 2, 30, 40]
    put(win, 0, b)                                    # another video: those settings were not made for it
    win.save_session()
    assert "turn" not in read(p)["offsets"][0]


def test_a_file_with_only_sound_is_explained(win, msgs, tmp_path, monkeypatch):
    a, sound = files(tmp_path, "a.mp4", "sound.mp4")
    p = write(tmp_path / "s.vcsession", files=[a, sound, None], offsets=OFFS)
    win.open_session(p)
    ready(win, 0)
    real = win.slots[1]._get
    monkeypatch.setattr(win.slots[1], "_get", lambda name, *x: [{"type": "audio", "id": 1}] if name == "track_list"
                        else real(name, *x))
    win._on_loaded(1)
    assert msgs == ["Could not open video"] and win.loaded() == [0] and win._pending_session is None
    win.save_session()
    assert read(p)["files"] == [a, sound, None]


def test_a_very_long_offset_plays_as_it_is_saved(win, tmp_path):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    put(win, 0, a, fps=24.0, duration=9000.0)
    put(win, 1, b, fps=60.0, duration=9000.0)
    win.off_t[1].setValue(50000)
    was = win.slots[1].offset_t
    win.ref_combo.setCurrentIndex(1)
    assert win.off_t[1].value() == 125000 and abs(win.slots[1].offset_t - was) < .01
    win._set_offsets_silently(1, 10 ** 8)
    assert abs(win.slots[1].offset_t - win.off_t[1].value() / 60) < 1e-6


def test_reset_also_drops_an_auto_align_that_waits_for_the_bars(win, tmp_path):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    put(win, 0, a)
    put(win, 1, b)
    win.bars_btn.setChecked(True)
    win.active_jobs["bars0"] = jobs.Job(lambda _j: None, "bars0")
    win.auto_align()
    assert any(fn == win.auto_align for fn, _label in win._bars_waiting)
    win._reset_offsets()
    assert not win._bars_waiting and win.align_status.text() == ""


def test_details_of_an_earlier_load_are_not_used(win, tmp_path):
    from vidvsvid import metadata
    a, = files(tmp_path, "a.mp4")
    put(win, 0, a)
    old = metadata.build_from_mpv(a, {})
    old.asked = (win.slots[0].load_id, None)
    put(win, 0, a)                                    # the same file again: it has grown meanwhile
    win._on_info(0, old)
    assert win.infos[0] is None



def test_a_file_without_video_packets_gives_no_graph(win, tmp_path, monkeypatch):
    a, = files(tmp_path, "a.mp4")
    work = {}
    put(win, 0, a)
    monkeypatch.setattr(win, "_start_job", lambda name, fn, done=None, **kw: work.update({name: (fn, done)}))
    monkeypatch.setattr(jobs, "packets", lambda *x, **kw: None)
    win.ffprobe = "ffprobe"
    win._start_packets(0)
    fn, done = work["packets0"]
    done(fn(None))
    assert win.packets[0] is None


@pytest.fixture
def score_plan(win, monkeypatch):
    """score_plan() presses Score videos and returns what the score job was asked to measure; the job itself is
    left unfinished ("score" in active_jobs)."""
    def press():
        plans = []
        monkeypatch.setattr(win, "_score_work", lambda job, ff, fp, plan, *x: plans.append(plan))
        monkeypatch.setattr(win, "_wait_for_bars", lambda *x: False)

        def start(name, fn, **_kw):
            if name == "score":
                fn(None)
            win.active_jobs[name] = types.SimpleNamespace(cancel=lambda: None)
            return win.active_jobs[name]
        monkeypatch.setattr(win, "_start_job", start)
        win.ffmpeg = win.ffmpeg or "ffmpeg"
        win.score_videos()
        return plans[0]
    return press


@pytest.mark.parametrize("finished", (False, True))
def test_a_late_word_that_a_video_is_hdr_ends_the_score(win, tmp_path, score_plan, finished):
    """ffprobe answers after the score has started: HDR next to SDR has no winner, so none may stay on screen."""
    from test_devibify_widgets import score_result

    from vidvsvid import metadata
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    put(win, 0, a)
    put(win, 1, b)

    def tell(i, path, hdr):
        info = metadata.build_from_mpv(path, {})
        info.hdr, info.asked = hdr, (win.slots[i].load_id, win.slots[i].video_index())
        win._on_info(i, info)
        assert win.infos[i] is info
    assert [p["hdr"] for p in score_plan().values()] == [False, False]
    if finished:
        win.active_jobs.pop("score")
        win._on_score({**score_result({0: 90.0, 1: 60.0}, 0), "winner": 0})
    tell(1, b, False)                                 # nothing new: the score stays
    assert ("score" in win.active_jobs) is not finished and bool(win.score_view.res) is finished
    tell(0, a, True)
    assert "score" not in win.active_jobs and win.score_view.res is None and not win.score_view.running
    assert win.score_status.text() == "Video A turned out to be HDR. Press Score videos for a new score."
    assert [p["hdr"] for p in score_plan().values()] == [True, False]     # the next one knows


@pytest.mark.parametrize("ignore", (False, True))
def test_a_score_never_measures_the_black_bars(win, tmp_path, score_plan, ignore):
    """Also with Ignore black bars off: a letterboxed film and its cropped copy show the same picture."""
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    put(win, 0, a)
    put(win, 1, b, dims=(1920, 804))
    win.bars_btn.setChecked(ignore)
    win.crop_coded = {0: (0, 138, 1920, 804), 1: (0, 0, 1920, 804), 2: None}
    for i in (0, 1):
        win._apply_crop(i)
    assert bool(win.slots[0].crop) is ignore          # what the screen shows
    plan = score_plan()
    assert plan[0]["crop"] == (0, 138, 1920, 804) and plan[1]["crop"] is None
    assert plan[0]["size"] == plan[1]["size"] == plan[0]["shape"] == plan[1]["shape"] == (1920, 804)


def test_a_score_reads_the_track_on_screen_at_its_offset(win, tmp_path, score_plan, monkeypatch):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    put(win, 0, a)
    put(win, 1, b, fps=50.0)
    monkeypatch.setattr(win.slots[1], "video_index", lambda: 2)
    win.off_t[1].setValue(50)
    plan = score_plan()
    assert plan[1]["stream"] == 2 and plan[1]["fps"] == 50.0
    assert abs(plan[1]["off"] - 2.0) < 1e-6 and plan[0]["off"] == 0.0      # 50 frames of the reference (25 fps)


def test_a_score_started_at_once_already_knows_what_is_hdr(win, tmp_path, monkeypatch):
    a, b = files(tmp_path, "a.mp4", "b.mp4")
    put(win, 0, a)
    put(win, 1, b)
    assert win.infos[0] is None                       # ffprobe's answer is not in yet
    for i, gamma in ((0, "pq"), (1, "bt.1886")):
        monkeypatch.setattr(win.slots[i], "mpv_info", lambda g=gamma: {"video_params": {"gamma": g, "w": 1920, "h": 1080}})
    plans = []
    monkeypatch.setattr(win, "_score_work", lambda job, ff, fp, plan, *x: plans.append(plan))
    monkeypatch.setattr(win, "_wait_for_bars", lambda *x: False)
    monkeypatch.setattr(win, "_start_job", lambda name, fn, **kw: (fn(None) if name == "score" else None,
                                                                   types.SimpleNamespace())[1])
    win.off_x[1].setValue(192.0)
    win.score_videos()
    assert [plans[0][i]["hdr"] for i in (0, 1)] == [True, False]
    assert plans[0][1]["at"] == (0.1, 0.0)
