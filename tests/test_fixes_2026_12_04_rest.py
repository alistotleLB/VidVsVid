"""The rest of the technical audit of 2026-12-03 (applied 2026-12-04, after 2.3.1): the scopes leave the empty
background out (10), stretched-pixel video is measured at the shape it is shown at (9), frame stepping no longer
waits on mpv every 20 ms and the scopes rest while scrolled out of sight (12), and the small items of 13.

The window is built offscreen and never shown, with the fixtures of test_audit_window.py."""
import os
import subprocess
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from test_audit_window import W, clean, fake_loaded, ini, qapp, win  # noqa: E402,F401

from vidvsvid import analysis, jobs, metadata, util  # noqa: E402


# ================================================================== 10: scopes and the empty background
def test_scope_size_keeps_each_picture_its_own_shape(W):
    assert W.scope_size((1920, 1080)) == (480, 270)
    assert W.scope_size((1080, 1920)) == (270, 480)          # a phone video: upright, not squeezed into 16:9
    assert W.scope_size((4096, 1716)) == (480, 201)


def _capture_recorder(calls):
    def capture(slot_ids, size=None, **_k):
        calls.append(dict(size))
        return {i: np.zeros((size[i][1], size[i][0], 4), np.uint16) + 30000 for i in slot_ids}
    return capture


def test_scopes_read_each_video_at_its_own_shape(win, monkeypatch):
    """A phone video next to a landscape one used to be drawn into the landscape shape: the black sides counted
    as crushed blacks ("crushed 68%")."""
    fake_loaded(win, [0], dims=(1920, 1080), frame=True)
    fake_loaded(win, [1], dims=(1080, 1920), frame=True)
    calls = []
    monkeypatch.setattr(win.canvas, "gl_ok", True)
    monkeypatch.setattr(win.canvas, "capture", _capture_recorder(calls))
    monkeypatch.setattr(win, "_scopes_in_view", lambda: True)
    got = {}
    monkeypatch.setattr(win.scopes, "set_data", lambda d: got.update(d))
    win._refresh_scopes()
    assert calls == [{0: (480, 270), 1: (270, 480)}]
    assert got[1]["crush"] == 0.0                              # a mid-grey picture: nothing crushed


def test_scopes_rest_while_scrolled_out_of_sight(win, monkeypatch):
    fake_loaded(win, [0], dims=(1920, 1080), frame=True)
    calls = []
    monkeypatch.setattr(win.canvas, "gl_ok", True)
    monkeypatch.setattr(win.canvas, "capture", _capture_recorder(calls))
    monkeypatch.setattr(win, "_scopes_in_view", lambda: False)
    win._refresh_scopes()
    assert calls == []
    win.scope_timer.stop()
    monkeypatch.setattr(win.side, "isVisible", lambda: True)
    win.tabs.setCurrentWidget(win.analyze_scroll)
    win._schedule_scopes()
    assert not win.scope_timer.isActive()


# ================================================================== 9: stretched pixels (HDV, DVD)
def test_shown_size_makes_stretched_pixels_square(W):
    assert W.shown_size((1440, 1080), (1440, 1080), (1920, 1080)) == (1920, 1080)     # HDV
    assert W.shown_size((720, 576), (720, 576), (1024, 576)) == (1024, 576)           # DVD 16:9
    assert W.shown_size((1440, 800), (1440, 1080), (1920, 1080)) == (1920, 800)       # HDV, bars left out
    assert W.shown_size((1920, 1080), (1920, 1080), (1920, 1080)) == (1920, 1080)     # square pixels
    assert W.shown_size((1920, 1080), None, None) == (1920, 1080)                     # not known yet
    assert W.shown_size((720, 480), (720, 480), (720, 540)) == (720, 540)             # narrow pixels: taller,
    #                                                                                   like mpv (never smaller)
    assert W.shown_size((1900, 1080), (1900, 1080), (1920, 1080)) == (1920, 1080)     # a real 1 % pixel shape


def _clips(ffmpeg, folder):
    """flat.mp4 (640x360) and hdv.mp4: the same picture stored 480x360 with 4:3 pixels (shown 640x360)."""
    flat, hdv = str(folder / "flat.mp4"), str(folder / "hdv.mp4")

    def run(*a):
        subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-y", *a], check=True,
                       creationflags=util.no_window_flags())
    run("-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=3", "-c:v", "libx264", "-crf", "10",
        "-pix_fmt", "yuv420p", flat)
    run("-i", flat, "-vf", "scale=480:360:flags=bicubic,setsar=4/3", "-c:v", "libx264", "-crf", "10",
        "-pix_fmt", "yuv420p", hdv)
    return flat, hdv


def test_a_stretched_pixel_video_is_read_at_its_shown_shape(ffmpeg, job, tmp_path):
    flat, hdv = _clips(ffmpeg, tmp_path)
    a, _ = jobs.sample_luma(job, ffmpeg, flat, 1.0, 25, None, (640, 360), nframes=1)
    b, _ = jobs.sample_luma(job, ffmpeg, hdv, 1.0, 25, None, (480, 360), nframes=1, shape=(640, 360))
    assert b[0].shape == (360, 640)
    assert np.abs(a[0] - b[0]).mean() < 6                       # the same picture, a little softer


def test_a_stretched_pixel_video_is_not_called_framed_differently(W, ffmpeg, ffprobe, job, tmp_path):
    flat, hdv = _clips(ffmpeg, tmp_path)

    def plan(with_shape):
        p = {0: {"path": flat, "size": (640, 360)}, 1: {"path": hdv, "size": (480, 360)}}
        for i, e in p.items():
            e.update(off=0.0, fps=25.0, crop=None, dur=3.0, packets=None, gpu=False, hdr=False)
            if with_shape:
                e["shape"] = W.shown_size(e["size"], e["size"], (640, 360))
        return p
    names = {0: "A", 1: "B"}
    before = W.MainWindow._score_work(job, ffmpeg, ffprobe, plan(False), names, 4)
    assert "framed differently" in before["verdict"]              # without the shown shape: no fair score
    res = W.MainWindow._score_work(job, ffmpeg, ffprobe, plan(True), names, 4)
    assert "framed differently" not in res["verdict"]
    assert res["rows"]["size"][1] == (480, 360)                   # the size row still names what the file stores
    assert res["winner"] != 1                                     # the full-width copy is not the worse one


# ================================================================== 12: frame stepping, no waiting on mpv
def test_frame_cache_polling_uses_pushed_values(qapp):
    from vidvsvid.slot import Slot
    s = Slot(0)
    try:
        asked = []
        s._get = lambda name, default=None: asked.append(name) or default
        s._obs.update({"seeking": False, "time-pos": 0.2})
        s.expect, s.ring_cap, s.has_frame, s.render_scale = (5, 0.1, 0.3), 4, True, 1.0
        assert s.poll_cache(0.0) is False                         # a candidate…
        assert s.poll_cache(0.05) is True                         # …that stayed put: copy it after the next render
        assert asked == []                                        # mpv was never asked (it may be decoding)
        s._obs["seeking"] = True
        s._cand = None
        assert s.poll_cache(0.1) is False
        s._obs.clear()                                            # a file just opened: nothing pushed yet
        assert s.poll_cache(0.2) is False and asked == []
    finally:
        s.shutdown()


# ================================================================== 13: smaller items
def test_closing_lets_a_save_finish(win):
    written = []

    def work(_job):
        time.sleep(0.3)
        written.append(1)
    win._start_job("save", work)
    win._finish_saves()
    assert written == [1]


def test_job_wait(qapp):
    gate = threading.Event()
    j = jobs.Job(lambda _j: gate.wait(5))
    assert j.wait(0.01)                                           # never started: nothing to wait for
    j.start()
    assert not j.wait(0.05)
    gate.set()
    assert j.wait(5)


def test_atomic_open_never_leaves_a_cut_off_file(tmp_path):
    p = str(tmp_path / "out.csv")
    with util.atomic_open(p, encoding="utf-8") as f:
        f.write("old")
    with pytest.raises(RuntimeError):
        with util.atomic_open(p, encoding="utf-8") as f:
            f.write("half")
            raise RuntimeError("disk full")
    assert open(p, encoding="utf-8").read() == "old"
    assert os.listdir(tmp_path) == ["out.csv"]                    # no temporary file left behind


def test_rgb_bit_depths():
    depth = {pf: metadata.parse_pix_fmt(pf)[0] for pf in
             ("rgba64le", "rgb48be", "rgb24", "bgra", "rgb32", "bgr0", "rgb565le", "argb", "gbrp10le", "rgb8",
              "bgr4")}
    assert depth == {"rgba64le": 16, "rgb48be": 16, "rgb24": 8, "bgra": 8, "rgb32": 8, "bgr0": 8,
                     "rgb565le": 6, "argb": 8, "gbrp10le": 10, "rgb8": 3, "bgr4": 2}


def test_matrix_names_from_ffprobe_and_mpv_agree():
    assert [metadata.ffmpeg_matrix(m) for m in ("bt470bg", "smpte170m", "bt.601")] == ["bt601"] * 3
    assert [metadata.ffmpeg_matrix(m) for m in ("bt2020nc", "bt.2020-ncl", "bt2020c")] == ["bt2020"] * 3
    assert [metadata.ffmpeg_matrix(m) for m in ("bt709", "bt.709", None, "")] == ["bt709"] * 4


def test_video_memory_is_read_from_newer_pyopengl_answers(qapp, monkeypatch):
    """PyOpenGL hands back one-element arrays; int()/range() of those failed and the cache kept to 512 MB."""
    from types import SimpleNamespace

    from vidvsvid import canvas as canvas_mod
    gl = SimpleNamespace(GL_EXTENSIONS=0x1F03, GL_NUM_EXTENSIONS=0x821D,
                         glGetStringi=lambda _n, _i: b"GL_NVX_gpu_memory_info",
                         glGetIntegerv=lambda n: np.array([1 if n == 0x821D else 8 * 1024 * 1024]))
    monkeypatch.setattr(canvas_mod, "GL", gl)
    assert canvas_mod.GLCanvas._vram_budget() == 2 * 2 ** 30      # a quarter of 8 GB


def test_a_squeezed_picture_area_keeps_a_usable_scale(win):
    from vidvsvid.canvas import Cell
    fake_loaded(win, [0], dims=(1920, 1080), frame=True)
    g = win.canvas.slot_geom((0, 0, 0, 400), 0)
    assert g[3] > 0
    cell = Cell((10, 0, 0, 400), "video", [0])
    assert win.canvas.from_screen(cell, 0, 10, 200) is not None   # no division by zero


def test_noise_and_detail_kernels_are_shared():
    rng = np.random.default_rng(1)
    y = rng.normal(128, 4, (64, 64))
    k = (y[:-2, :-2] - 2 * y[:-2, 1:-1] + y[:-2, 2:] - 2 * y[1:-1, :-2] + 4 * y[1:-1, 1:-1] - 2 * y[1:-1, 2:]
         + y[2:, :-2] - 2 * y[2:, 1:-1] + y[2:, 2:])
    assert analysis.noise_sigma(y) == pytest.approx(float(np.sqrt(np.pi / 2) * np.mean(np.abs(k)) / 6.0))
    assert 3 < analysis.noise_sigma(y) < 5                        # the noise that was put in
