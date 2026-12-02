"""Black bars are measured from frames spread over the whole video, not from one frame (2026-12-01).

The cases here are the ones that went wrong before: a dark part of the picture cut off as if it were a bar, a
film that opens on black never measured, only one of the two bars found, and two versions of one film ending up
with slightly different picture areas."""
import json
import os
import subprocess
import sys

import numpy as np
import pytest

from vidvsvid import analysis, jobs, util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
W, H = 1920, 1080
T = analysis.BAR_THRESHOLD                   # fixed in the code, not a setting


def busy(h=H, w=W, seed=1):
    return np.random.default_rng(seed).uniform(40, 200, (h, w)).astype(np.float32)


def letterboxed(top=140, bottom=140, seed=1):
    y = np.zeros((H, W), np.float32)
    y[top:H - bottom] = busy(H - top - bottom, seed=seed)
    return y


# ------------------------------------------------------------------ how dark is "black"
def test_threshold_is_video_level_24_on_the_full_scale():
    """Video level 24 (black is 16) is 9.3 of 255 on the scale frames are measured on. It was 18 before."""
    assert abs(analysis.BAR_THRESHOLD - 9.3) < 0.05
    y = letterboxed()
    y[:140] = 8.0                                            # bars a little lifted, still under the level
    y[-140:] = 8.0
    assert analysis.bar_sizes(y) == (0, 140, 0, 140)
    y[:140] = 11.0                                           # over it: not black any more
    assert analysis.bar_sizes(y) == (0, 0, 0, 140)


# ------------------------------------------------------------------ one frame
def test_one_frame_plain_letterbox_and_pillarbox():
    assert analysis.bar_sizes(letterboxed(), T) == (0, 140, 0, 140)
    y = np.zeros((H, W), np.float32)
    y[:, 240:1680] = busy(H, 1440)
    assert analysis.bar_sizes(y, T) == (240, 0, 240, 0)
    y = np.zeros((H, W), np.float32)                         # bars on all four sides
    y[140:940, 240:1680] = busy(800, 1440)
    assert analysis.bar_sizes(y, T) == (240, 140, 240, 140)


def test_one_frame_odd_bars_are_not_rounded_up():
    assert analysis.bar_sizes(letterboxed(139, 139), T) == (0, 139, 0, 139)


def test_one_frame_stray_line_on_the_edge_still_finds_the_bar():
    """A grey line on the outermost row made the whole bar go unnoticed – "only the top bar is removed"."""
    y = letterboxed()
    y[-1] = 60.0
    assert analysis.bar_sizes(y, T) == (0, 140, 0, 140)
    y = letterboxed()
    y[:2] = 60.0
    assert analysis.bar_sizes(y, T) == (0, 140, 0, 140)
    y = busy()
    y[3:9] = 0.0                                             # a few dark rows under a bright edge: not a bar
    assert analysis.bar_sizes(y, T) == (0, 0, 0, 0)


def test_one_frame_subtitle_in_a_bar_does_not_count():
    y = letterboxed()
    y[980:1040, 500:1420:3] = 235.0                          # text: bright strokes over a third of the pixels
    assert analysis.bar_sizes(y, T) == (0, 140, 0, 140)


def test_one_frame_too_dark_gives_no_answer():
    assert analysis.bar_sizes(np.zeros((H, W), np.float32), T) is None
    assert analysis.bar_sizes(busy() * 0.03, T) is None
    assert analysis.detect_bars(np.zeros((H, W, 4), np.uint16)) is None


# ------------------------------------------------------------------ several frames
def frames_of(*ys):
    return [analysis.bar_sizes(y, T) for y in ys]


def test_video_without_bars_keeps_its_dark_shots():
    """Night sky, a dark wall, a spotlight: each fools one frame, none of them fools the video."""
    sky, ground, wall = busy(seed=2), busy(seed=3), busy(seed=4)
    sky[:300] = 5.0
    ground[-250:] = 5.0
    wall[:, :400] = 5.0
    yy, xx = np.mgrid[0:H, 0:W].astype(np.float32)
    spot = np.clip(220 * (1 - np.hypot((xx - W / 2) / (W / 2), (yy - H / 2) / (H / 2)) * 1.25), 0, 255)
    assert all(b != (0, 0, 0, 0) for b in frames_of(sky, ground, wall, spot))        # every one is fooled alone
    per_frame = frames_of(sky, ground, wall, spot, *[busy(seed=s) for s in range(10, 22)])
    assert analysis.combine_bars(per_frame) == ((0, 0, 0, 0), 16)


def test_letterboxed_film_with_black_start_dark_shots_and_a_full_frame_logo():
    black = np.zeros((H, W), np.float32)
    logo = busy(seed=5)                                      # the studio logo fills the frame: no bars there
    dark_sky = letterboxed(seed=6)
    dark_sky[140:340] = 5.0
    per_frame = frames_of(black, black, logo, dark_sky, *[letterboxed(seed=s) for s in range(10, 22)])
    assert per_frame[0] is None and per_frame[2] == (0, 0, 0, 0) and per_frame[3] == (0, 340, 0, 140)
    assert analysis.combine_bars(per_frame) == ((0, 140, 0, 140), 14)


def test_all_frames_dark_gives_no_answer():
    assert analysis.combine_bars([None, None, None]) == (None, 0)


# ------------------------------------------------------------------ versions of one video agree
def test_nearly_equal_bars_become_equal():
    sizes = {0: (1920, 1080), 1: (1920, 1080), 2: (3840, 2160)}
    bars = {0: (0, 140, 0, 140), 1: (0, 138, 0, 139), 2: (0, 278, 0, 280)}
    out = analysis.shared_bars(bars, sizes)
    assert out == {0: (0, 140, 0, 140), 1: (0, 140, 0, 140), 2: (0, 280, 0, 280)}


def test_bars_are_not_chained_into_one_group():
    """100, 104 and 108 lines: each step is small, but the ends are 8 lines apart – too far to be one bar."""
    sizes = {k: (1920, 1080) for k in range(3)}
    bars = {0: (0, 100, 0, 0), 1: (0, 104, 0, 0), 2: (0, 108, 0, 0)}
    assert analysis.shared_bars(bars, sizes) == {0: (0, 104, 0, 0), 1: (0, 104, 0, 0), 2: (0, 108, 0, 0)}


def test_really_different_framing_is_left_alone():
    sizes = {0: (1920, 1080), 1: (1920, 1080), 2: (1920, 800)}
    bars = {0: (0, 140, 0, 140), 1: (240, 0, 240, 0), 2: (0, 0, 0, 0)}
    assert analysis.shared_bars(bars, sizes) == bars


# ------------------------------------------------------------------ real files, read by FFmpeg
SRC = ["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=6"]
BARS = ("drawbox=0:0:1280:92:black:t=fill:enable='not(between(t,1.6,1.8))',"
        "drawbox=0:628:1280:92:black:t=fill:enable='not(between(t,1.6,1.8))'")      # full frame for 0.2 s: a "logo"
BLACK_START = "drawbox=0:0:1280:720:black:t=fill:enable='lt(t,1.5)'"


@pytest.fixture(scope="module")
def clips(tmp_path_factory, ffmpeg):
    """film.mp4 / film_low.mp4: a letterboxed film (1280x536 picture) that opens on 1.5 s of black and shows a
    full-frame logo for a moment, in good and in poor quality. sky.mp4: no bars, but the top third is nearly
    black for the first 2.5 s. line.mp4: the film with a stray grey line on the bottom row."""
    d = tmp_path_factory.mktemp("bars")

    def make(name, vf, crf="18"):
        subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-y", *SRC, "-vf", vf, "-c:v", "libx264", "-crf", crf,
                        "-pix_fmt", "yuv420p", str(d / name)], check=True, creationflags=util.no_window_flags())
    make("film.mp4", f"{BARS},{BLACK_START}")
    make("film_low.mp4", f"{BARS},{BLACK_START}", crf="40")
    make("sky.mp4", "drawbox=0:0:1280:240:black@0.97:t=fill:enable='lt(t,2.5)'")
    make("line.mp4", f"{BARS},{BLACK_START},drawbox=0:719:1280:1:gray:t=fill")
    return d


def rounds(dur=6.0, n=16):
    return [[dur * (k + part) / n for k in range(n)] for part in (0.5, 0.25, 0.75)]


def test_job_measures_a_film_that_opens_on_black(job, ffmpeg, clips):
    res = jobs.clip_bars(job, ffmpeg, str(clips / "film.mp4"), rounds(), T, exact=True)
    assert res["bars"] == (0, 92, 0, 92) and res["size"] == (1280, 720)
    assert res["tried"] == 16 and 8 <= res["used"] <= 12        # the black start gave no answer and did no harm


def test_job_notices_when_key_frames_are_too_few(job, ffmpeg, clips):
    """Read at key frames, this 6-second clip hands back the same few frames again and again. The job sees that
    and reads at the exact times instead, so many different frames decide, not one shot many times over."""
    res = jobs.clip_bars(job, ffmpeg, str(clips / "film.mp4"), rounds(), T, exact=False)
    assert res["bars"] == (0, 92, 0, 92) and res["used"] >= 8


def test_job_leaves_a_video_without_bars_alone(job, ffmpeg, clips):
    one = jobs.clip_bars(job, ffmpeg, str(clips / "sky.mp4"), [[0.5]], T, exact=True)
    assert one["bars"] == (0, 240, 0, 0)                        # its first shot alone would cut the sky off
    assert jobs.clip_bars(job, ffmpeg, str(clips / "sky.mp4"), rounds(), T, exact=True)["bars"] == (0, 0, 0, 0)


def test_job_finds_both_bars_despite_a_stray_bottom_line(job, ffmpeg, clips):
    left, top, right, bottom = jobs.clip_bars(job, ffmpeg, str(clips / "line.mp4"), rounds(), T, exact=True)["bars"]
    assert (left, top, right) == (0, 92, 0) and 90 <= bottom <= 92


def test_frames_from_the_pipe_keep_pixels_that_look_like_blanks():
    """Pixel values 9, 10, 13 and 32 are tabs, line ends and spaces to a text parser: none may be swallowed."""
    pix = bytes([10, 32, 9, 13, 200, 0, 32, 10, 1, 2, 3, 4])
    y = jobs._pgm(b"P5\n4 3\n255\n" + pix)
    assert y.shape == (3, 4) and y.tobytes() == pix
    assert jobs._pgm(b"P5\n4 3\n255\n" + pix[:-1]) is None       # cut short
    assert jobs._pgm(b"") is None and jobs._pgm(b"not a picture") is None


def test_job_reports_a_file_it_cannot_read(job, ffmpeg, tmp_path):
    bad = tmp_path / "empty.mp4"
    bad.write_bytes(b"")
    with pytest.raises(RuntimeError):
        jobs.clip_bars(job, ffmpeg, str(bad), [[0.5, 1.0]], T)


# ------------------------------------------------------------------ the real window
@pytest.mark.skipif(os.name != "nt", reason="Windows only")
def test_window_ignores_bars_the_same_way_in_every_version(clips, tmp_path):
    """The real window (quiet): Ignore black bars on, the videos sitting on their black first frame. Both
    versions of the film get the same picture area – the poor one alone measures two lines less – and the video
    without bars is not cut."""
    out = tmp_path / "look"
    env = dict(os.environ, VC_TEST_QUIET="1")
    env.pop("QT_QPA_PLATFORM", None)
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "look.py"), "--out", str(out), "--shots", "bars",
                        str(clips / "film.mp4"), str(clips / "film_low.mp4"), str(clips / "sky.mp4")],
                       env=env, cwd=ROOT, creationflags=util.no_window_flags(), timeout=120,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert p.returncode == 0
    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert result["errors"] == [] and result["quiet"] is True, result
    a, b, c = json.loads((out / "bars.json").read_text(encoding="utf-8"))
    assert a["crop"] == [0, 92, 1280, 536], a
    assert b["crop"] == [0, 92, 1280, 536], b
    assert c["crop"] is None and c["label"].startswith("no bars"), c
    assert a["note"][0] == "auto" and "frames" in a["label"], a
