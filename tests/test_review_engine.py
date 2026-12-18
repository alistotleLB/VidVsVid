"""Fixes from the technical review of 2026-12-18, measuring and updating side: P6-P8, P11, P14, R8, the hidden Pro
tools and I1-I4. Each test was written before its fix and failed first."""
import os
import subprocess
import sys
import threading
import time

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np
import pytest

from vidvsvid import analysis, jobs, metadata, util

T = analysis.BAR_THRESHOLD


def ff(ffmpeg, *args):
    subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-y", *map(str, args)], check=True,
                   creationflags=util.no_window_flags())


# ================================================================== P6: Auto-align's time match
def moving(n, seed=1):
    """n tiny frames of a scene that keeps changing."""
    rng = np.random.default_rng(seed)
    f = rng.uniform(0, 255, (n, 18, 32))
    return (0.5 * f + 0.5 * np.roll(f, 1, axis=0)).astype(np.float32)


def test_time_match_stays_inside_the_allowed_range():
    src = moving(400)
    ref, test = src[200:300], src[100:400]                         # the true match is lag 100
    lag, conf, _ = analysis.best_time_lag(ref, test, 300)
    assert lag == 100 and conf > 0.5
    lag, conf, _ = analysis.best_time_lag(ref, test, 300, allowed=(90, 110))
    assert lag == 100 and conf > 0.5
    lag, conf, _ = analysis.best_time_lag(ref, test, 300, allowed=(20, 60))
    assert 20 <= lag <= 60 and conf < 0.12                         # the match is outside: not sure, and not beyond


def test_still_pictures_give_no_time_match():
    still = np.repeat(moving(1), 100, axis=0)
    lag, conf, _ = analysis.best_time_lag(still, np.repeat(still[:1], 150, axis=0), 150, allowed=(0, 50))
    assert conf == 0 and lag == 25                                 # nothing to go by: the middle, not a guess
    rng = np.random.default_rng(3)                                 # a still shot whose copy has coding noise
    noisy = np.round(still + rng.uniform(-0.6, 0.6, still.shape)).astype(np.float32)
    assert analysis.best_time_lag(still, noisy, 50)[1] == 0
    assert analysis.best_time_lag(noisy, still, 50)[1] == 0


def test_too_few_frames_are_never_sure():
    src = moving(40)
    assert analysis.best_time_lag(src[:10], src[:12], 12)[1] == 0
    assert analysis.best_time_lag(src[:10], src[:12], 12, allowed=(-1, 1))[:2] == (0, 0.0)
    assert analysis.best_time_lag(src[:2], src[:2], 5, allowed=(4, 8))[:2] == (6, 0.0)


def test_a_repeating_movement_is_a_tie():
    loop = np.tile(moving(10), (20, 1, 1))                         # the same second over and over
    lag, conf, _ = analysis.best_time_lag(loop[:100], loop, 200, allowed=(0, 100))
    assert conf < 0.01 and lag == 50


# ================================================================== P7: wide side bars
def pillar(w, h, x0, x1, seed=1, lo=40, hi=200):
    y = np.zeros((h, w), np.float32)
    y[:, x0:x1] = np.random.default_rng(seed).uniform(lo, hi, (h, x1 - x0))
    return y


def test_narrow_picture_between_wide_side_bars():
    assert analysis.bar_sizes(pillar(1920, 1080, 576, 1344), T) == (576, 0, 576, 0)          # 768 px of 1920
    assert analysis.bar_sizes(pillar(1920, 1080, 656, 1264), T) == (656, 0, 656, 0)          # a 9:16 phone video
    assert analysis.bar_sizes(pillar(1080, 1920, 0, 1080)[:, :], T) == (0, 0, 0, 0)
    tall = pillar(1920, 1080, 656, 1264).T                          # and a 16:9 film in an upright frame
    assert analysis.bar_sizes(tall, T) == (0, 656, 0, 656)


def test_narrow_picture_with_a_logo_and_subtitles_in_the_frame():
    y = pillar(1920, 1080, 656, 1264)
    y[40:90, 1700:1860] = 220                                      # a channel logo in the bar
    y[960:1010, 700:1220:3] = 235
    assert analysis.bar_sizes(y, T) == (656, 0, 656, 0)


def test_dark_scenes_are_not_taken_for_a_narrow_picture():
    h, w = 1080, 1920
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    spot = np.clip(230 * (1 - np.hypot((xx - w / 2) / 420, (yy - h / 2) / 560)), 0, 255)     # a lit person on black
    assert analysis.bar_sizes(spot, T) is None
    beam = np.clip(230 * (1 - np.abs(xx - w / 2) / (120 + yy * 0.3)), 0, 255)                # a stage light
    assert analysis.bar_sizes(beam, T) is None
    door = pillar(w, h, 1200, 1700)                                # a lit doorway, off centre
    assert analysis.bar_sizes(door, T) is None
    murky = pillar(w, h, 576, 1344)                                # dark surroundings, not black
    murky[:, :576] = np.random.default_rng(2).uniform(0, 9, (h, 576))
    murky[:, 1344:] = np.random.default_rng(3).uniform(0, 9, (h, 576))
    assert analysis.bar_sizes(murky, T) is None
    title = np.zeros((h, w), np.float32)
    title[500:580, 700:1220:2] = 235                               # a title on black
    assert analysis.bar_sizes(title, T) is None


def test_phone_video_in_a_wide_frame_from_a_real_file(ffmpeg, job, tmp_path):
    f = tmp_path / "phone.mp4"
    ff(ffmpeg, "-f", "lavfi", "-i", "testsrc2=size=404x720:rate=25:duration=2", "-vf", "pad=1280:720:438:0",
       "-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p", f)
    left, top, right, bottom = jobs.clip_bars(job, ffmpeg, str(f), [[0.2, 0.6, 1.0, 1.4]], T, exact=True)["bars"]
    assert (top, bottom) == (0, 0) and abs(left - 438) <= 2 and abs(right - 438) <= 2


# ================================================================== P8: full-range HDR
def test_full_range_hdr_reads_the_right_brightness(ffmpeg, job, tmp_path):
    code = 767                                                     # 10 bit: 767 / 1023 = 0.75 in full range
    raw = tmp_path / "a.yuv"
    raw.write_bytes(np.full(64 * 64, code, "<u2").tobytes() + np.full(2 * 32 * 32, 512, "<u2").tobytes())
    f = tmp_path / "full.mkv"
    ff(ffmpeg, "-f", "rawvideo", "-pix_fmt", "yuv420p10le", "-s", "64x64", "-r", "25", "-color_range", "pc", "-i", raw,
       "-c:v", "ffv1", "-color_range", "pc", "-color_trc", "smpte2084", "-color_primaries", "bt2020",
       "-colorspace", "bt2020nc", f)
    want = float(jobs.pq_to_nits(np.float64(code / 1023)))
    raw_px = jobs.grab_hdr_frame(job, ffmpeg, str(f), 0.0, 25, "pq", full_range=True)
    got = float(jobs.decode_hdr_planes(raw_px, 64, 64, "pq")[32, 32, 0])
    assert got == pytest.approx(want, rel=0.02)
    ffprobe = util.find_ffprobe()
    assert metadata.gather(str(f), ffprobe, {}).full_range is True


def test_full_range_is_known_from_either_reader():
    probe = {"streams": [{"codec_type": "video", "width": 64, "height": 64, "color_range": "tv"}]}
    assert metadata.build_from_ffprobe("x", probe, None, {}).full_range is False
    probe["streams"][0]["color_range"] = "pc"
    assert metadata.build_from_ffprobe("x", probe, None, {}).full_range is True
    assert metadata.build_from_mpv("x", {"video_params": {"colorlevels": "full"}}).full_range is True
    assert metadata.build_from_mpv("x", {"video_params": {"colorlevels": "limited"}}).full_range is False


# ================================================================== P11: the track mpv plays
@pytest.fixture(scope="module")
def tracks(tmp_path_factory, ffmpeg):
    """cover.mkv: cover art first, then the film (640x360, white). two.mkv: a black 320x180 track, then a white
    640x360 one, neither marked as the main one."""
    d = tmp_path_factory.mktemp("tracks")
    enc = ["-c:v", "libx264", "-crf", "20", "-pix_fmt", "yuv420p"]
    small = ["-f", "lavfi", "-i", "color=black:size=320x180:rate=25:duration=2"]
    big = ["-f", "lavfi", "-i", "color=white:size=640x360:rate=25:duration=2"]
    ff(ffmpeg, *small, *big, "-map", "0:v", "-map", "1:v", *enc, "-disposition:v", "0", d / "two.mkv")
    ff(ffmpeg, "-f", "lavfi", "-i", "color=red:size=1000x1000", "-frames:v", "1", d / "c.png")
    ff(ffmpeg, "-i", d / "c.png", *big, "-map", "0:v", "-map", "1:v", "-c:v:0", "copy", "-c:v:1", "libx264",
       "-pix_fmt:v:1", "yuv420p", "-disposition:v:0", "attached_pic", d / "cover.mp4")
    return d


def test_every_measurement_reads_the_chosen_track(tracks, ffmpeg, ffprobe, job):
    f = str(tracks / "two.mkv")
    for stream, size, bright in ((0, (320, 180), False), (1, (640, 360), True)):
        assert metadata.gather(f, ffprobe, {}, stream=stream).width == size[0]
        th = jobs.thumbnails(job, ffmpeg, f, 0, 1, 25, stream=stream)
        assert bool(th.mean() > 200) is bright
        g = jobs.gray_frame(job, ffmpeg, f, 0.5, 25, size=size, stream=stream)
        assert bool(g.mean() > 200) is bright
        raw = jobs.grab_hdr_frame(job, ffmpeg, f, 0.5, 25, "pq", stream=stream)
        assert len(raw) == size[0] * size[1] * 6
        assert len(jobs.packets(job, ffprobe, f, stream=stream)["t"]) == 50
    assert jobs.clip_bars(job, ffmpeg, f, [[0.5]], T, stream=1)["size"] == (640, 360)
    d = dict(path=f, start=0, crop=None, size=(640, 360), fps=25, deep=False, dur=None, stream=1)
    q = jobs.clip_quality(job, ffmpeg, d, dict(d), False)
    assert len(q["n"]) == 50 and q["psnr"].min() == 99
    d0 = dict(d, stream=0, size=(320, 180))
    assert jobs.clip_quality(job, ffmpeg, d, d0, False)["psnr"].max() < 5          # black against white


def test_cover_art_is_never_chosen(tracks, ffmpeg, ffprobe, job):
    f = str(tracks / "cover.mp4")
    assert metadata.gather(f, ffprobe, {}).width == 640
    assert metadata.gather(f, ffprobe, {}, stream=0).width == 640                 # not even when asked for
    assert len(jobs.packets(job, ffprobe, f)["t"]) == 50
    assert jobs.clip_bars(job, ffmpeg, f, [[0.5]], T)["size"] == (640, 360)
    d = dict(path=f, start=0, crop=None, size=(640, 360), fps=25, deep=False, dur=None)
    assert len(jobs.clip_quality(job, ffmpeg, d, dict(d), False)["n"]) == 50


def test_mpv_fallback_describes_the_chosen_track():
    d = {"track_list": [{"type": "video", "albumart": True, "ff-index": 0, "codec": "png"},
                        {"type": "video", "ff-index": 1, "codec": "h264"},
                        {"type": "video", "ff-index": 2, "codec": "hevc", "selected": True}]}
    assert metadata.build_from_mpv("x", d).codec_id == "hevc"                     # the one mpv plays
    assert metadata.build_from_mpv("x", d, stream=1).codec_id == "h264"


# ================================================================== P14: scan type
def _scan(order=None, frame=None, codec="mpeg2video"):
    st = {"codec_type": "video", "codec_name": codec, "width": 64, "height": 64}
    if order:
        st["field_order"] = order
    info = metadata.build_from_ffprobe("x", {"streams": [st]}, {"frames": [frame]} if frame else None, {})
    return dict(dict(info.sections)["Video"])["Scan type"]


def test_field_orders_follow_ffmpegs_definition():
    """AV_FIELD_TB: top coded first, BOTTOM shown first; AV_FIELD_BT: bottom coded first, TOP shown first."""
    assert _scan("tt") == "Interlaced (top first)" and _scan("bb") == "Interlaced (bottom first)"
    assert _scan("tb") == "Interlaced (bottom first)" and _scan("bt") == "Interlaced (top first)"
    assert _scan("progressive") == "Progressive"


def test_an_unknown_scan_type_is_not_called_progressive():
    assert _scan("unknown") == "Unspecified" and _scan() == "Unspecified"
    assert _scan("unknown", {"interlaced_frame": 1, "top_field_first": 1}) == "Interlaced (top first)"
    assert _scan("unknown", {"interlaced_frame": 1, "top_field_first": 0}) == "Interlaced (bottom first)"
    assert _scan("unknown", {"interlaced_frame": 0}) == "Progressive"
    assert _scan(codec="av1") == "Progressive"                                    # it has no interlaced kind


# ================================================================== R8: packet lists as a stream
FAKE_PROBE = """
import sys, time
n, pause, code = int(sys.argv[1]), float(sys.argv[2]), int(sys.argv[3])
sys.stderr.write("noise " * 40000); sys.stderr.flush()
for i in range(n):
    sys.stdout.write(f"pts_time={i * 0.04:.6f}|dts_time=N/A|size={i % 1000}|flags={'K__' if i % 50 == 0 else '___'}\\n")
    if pause:
        sys.stdout.flush(); time.sleep(pause)
print("start_time=0.000000")
sys.exit(code)
"""


def _fake(monkeypatch, tmp_path, n, pause=0.0, code=0):
    script = tmp_path / "probe.py"
    script.write_text(FAKE_PROBE)
    real = jobs.Job.popen

    def popen(self, args, **kw):
        return real(self, [sys.executable, str(script), str(n), str(pause), str(code)], **kw)
    monkeypatch.setattr(jobs.Job, "popen", popen)


def test_packets_are_read_as_a_stream(monkeypatch, tmp_path):
    import tracemalloc
    _fake(monkeypatch, tmp_path, 120_000)
    j = jobs.Job(lambda _j: None)
    tracemalloc.start()
    pk = jobs.packets(j, "probe", "x")
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    assert len(pk["t"]) == 120_000 and pk["size"][1234] == 234 and pk["key"][50] and not pk["key"][51]
    assert pk["t"][-1] == pytest.approx(119_999 * 0.04)
    assert peak < 12e6, peak                                       # the text alone is 7 MB, as lists of words 100+
    assert j.procs == []


def test_packet_reading_stops_at_once_when_cancelled(monkeypatch, tmp_path):
    _fake(monkeypatch, tmp_path, 100_000, pause=0.01)
    j = jobs.Job(lambda _j: None)
    threading.Timer(1.0, j.cancel).start()
    t0 = time.monotonic()
    with pytest.raises(jobs.Cancelled):
        jobs.packets(j, "probe", "x")
    assert time.monotonic() - t0 < 4


def test_a_failed_packet_scan_says_why(monkeypatch, tmp_path):
    _fake(monkeypatch, tmp_path, 3, code=1)
    with pytest.raises(RuntimeError, match="noise"):
        jobs.packets(jobs.Job(lambda _j: None), "probe", "x")


# ================================================================== Pro tools (hidden)
def test_negative_ssim_is_kept():
    r = jobs.parse_psnr_ssim("n:1 mse_avg:1 psnr_avg:30.00 psnr_y:31.00\n", "n:1 Y:-0.123456 U:1.0 All:0.1 (1)\n")
    assert r["ssim"][0] == pytest.approx(-0.123456)


def test_identical_means_every_value_is_the_same():
    a = np.full((400, 400, 4), 32768, np.uint16)
    b = a.copy()
    assert analysis.compare_frames(a, b)["identical"] is True
    b[7, 7, 1] += 1                                                # the smallest difference one value can have
    m = analysis.compare_frames(a, b)
    assert m["identical"] is False and m["psnr"] > 99
    from vidvsvid import widgets
    same, other = (widgets.MetricsView._rows(None, analysis.compare_frames(a, x))[0][1] for x in (a, b))
    assert same == "identical" and other.endswith(" dB")
    r = jobs.parse_psnr_ssim("n:1 psnr_y:inf\nn:2 psnr_y:117.35\n", "")
    assert r["psnr"][0] == 99 and r["psnr"][1] < 99                # nearly the same never reads as the same


def test_bit_depth_is_looked_up_when_unknown(ffmpeg, job, tmp_path, monkeypatch):
    f = tmp_path / "deep.mkv"
    ff(ffmpeg, "-f", "lavfi", "-i", "testsrc2=size=64x64:rate=25:duration=0.4", "-pix_fmt", "yuv420p10le",
       "-c:v", "ffv1", f)
    seen = []
    monkeypatch.setattr(jobs, "_clip_quality_run", lambda job, args, *a: seen.append(" ".join(args)) or {})
    d = dict(path=str(f), start=0, crop=None, size=(64, 64), fps=25, dur=None)
    for deep in (None, False):                                     # the window says False while it does not know
        jobs.clip_quality(job, ffmpeg, dict(d, deep=deep), dict(d, deep=deep), False)
        assert "format=yuv420p10le" in seen[-1]


def test_a_stalled_comparison_is_stopped(monkeypatch, job):
    monkeypatch.setattr(jobs, "STALL_SECONDS", 1.0)
    args = [sys.executable, "-c", "import time\nfor i in range(600): print('frame=7', flush=True); time.sleep(0.1)"]
    t0 = time.monotonic()
    with pytest.raises(jobs.AnalysisError, match="stopped"):
        jobs._clip_quality_run(job, args, ["psnr.log", "ssim.log"], False, 100)
    assert time.monotonic() - t0 < 10


def test_variable_frame_rate_pairs_frames_at_their_real_times(ffmpeg, job, tmp_path):
    """The second half of vfr.mkv has every other frame missing. n / fps must still be the real time, and each
    moment must be compared with the same moment of the full version."""
    src = ["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=20:duration=4"]
    full, vfr, flash = tmp_path / "full.mkv", tmp_path / "vfr.mkv", tmp_path / "flash.mkv"
    ff(ffmpeg, *src, "-c:v", "ffv1", full)
    keep = "select='lt(t,2)+not(mod(n,2))'"
    ff(ffmpeg, *src, "-vf", keep, "-fps_mode", "passthrough", "-c:v", "ffv1", vfr)
    ff(ffmpeg, *src, "-vf", keep + ",drawbox=0:0:320:180:white:t=fill:enable='between(t,2.95,3.05)'",
       "-fps_mode", "passthrough", "-c:v", "ffv1", flash)
    d = dict(path=str(full), start=0, crop=None, size=(320, 180), fps=20, deep=False, dur=None)
    q = jobs.clip_quality(job, ffmpeg, d, dict(d, path=str(vfr), fps=15), False)
    assert len(q["n"]) == 79 and (q["psnr"][:40] == 99).all()
    assert (q["psnr"][40::2] == 99).all()                        # every frame that exists meets its own twin
    q = jobs.clip_quality(job, ffmpeg, dict(d, path=str(vfr), fps=20), dict(d, path=str(flash), fps=20), False)
    assert q["n"][int(np.argmin(q["psnr"]))] / 20 == pytest.approx(3.0, abs=0.06)
    part = dict(start=1.5, dur=2.0)
    q = jobs.clip_quality(job, ffmpeg, dict(d, path=str(vfr), **part), dict(d, path=str(flash), **part), False)
    assert len(q["n"]) == 40 and q["n"][int(np.argmin(q["psnr"]))] / 20 == pytest.approx(1.5, abs=0.06)


# ================================================================== I3: no fingerprint, no automatic update
def test_an_installer_without_a_fingerprint_is_not_installed(tmp_path, monkeypatch, qt):
    import json

    from test_self_update import _release, _wait

    from vidvsvid import about, updates
    feed = tmp_path / "latest.json"
    feed.write_text(json.dumps(_release(tmp_path, digest=False)), encoding="utf-8")
    monkeypatch.setenv("VC_UPDATE_FEED", str(feed))
    monkeypatch.setenv("VC_UPDATE_INSTALL", "1")
    monkeypatch.setattr(updates, "update_folder", lambda: str(tmp_path / "upd"))
    ck = updates.UpdateChecker()
    ck.check()
    st = _wait(ck, ("ready", "available"))
    assert st["status"] == "available" and not st.get("download_failed") and not ck.install()
    assert not (tmp_path / "upd").exists()                         # not even fetched
    with pytest.raises(ValueError):
        updates.download_installer(st["installer"], "99.0.0", folder=str(tmp_path / "upd"))
    d = about.AboutDialog(None, ck)
    assert d.band.main.text() == "Download" and d.band.note.text() == about.MANUAL_NOTE     # it's not the portable copy
    d.deleteLater()


# ================================================================== I4: What's new covers every version since
LOG = """# Changelog
## 3.1.0 - 2027-03-01
- **Alpha**: newest thing.
- General performance and stability improvements.

## 3.0.1 - 2027-02-01
- General performance and stability improvements.

## 3.0.0 - 2027-01-01
""" + "".join(f"- **Big {i}**: part {i}.\n" for i in range(7)) + """
## 2.9.0 - 2026-12-30
- **Older**: thing.

## 2.8.0 - 2026-12-29
- **Oldest**: thing.
"""


@pytest.fixture
def qt():
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_changes_since_lists_every_version_newest_first():
    from vidvsvid import updates
    log = updates.parse_changelog(LOG)
    ch = updates.changes_since("2.8.0", "3.1.0", log)
    assert [c["version"] for c in ch] == ["3.1.0", "3.0.1", "3.0.0", "2.9.0"]
    assert [len(c["items"]) for c in ch] == [1, 0, 5, 1]           # five per version, not for the whole list
    assert all(text != updates.GENERAL_LINE for c in ch for _n, text in c["items"])
    assert updates.has_general(ch)
    assert [c["version"] for c in updates.changes_since("3.0.0", "3.0.1", log)] == ["3.0.1"]    # nothing newer
    for unknown in ("", "3.1.0", "9.0.0"):                         # fresh install, or an older version came back
        assert [c["version"] for c in updates.changes_since(unknown, "3.1.0", log)] == ["3.1.0"]


def test_before_updating_the_new_versions_own_changelog_is_read(tmp_path, monkeypatch, qt):
    import json

    from test_self_update import _wait

    from vidvsvid import updates
    monkeypatch.setattr(util, "APP_VERSION", "2.8.0")
    feed = tmp_path / "latest.json"
    feed.write_text(json.dumps({"tag_name": "v3.1.0", "body": "- **Notes**: only", "html_url": "u"}), encoding="utf-8")
    monkeypatch.setenv("VC_UPDATE_FEED", str(feed))
    monkeypatch.delenv("VC_UPDATE_INSTALL", raising=False)

    def check():
        ck = updates.UpdateChecker()
        ck.check()
        return [c["version"] for c in _wait(ck, ("available",))["changes"]]
    assert check() == ["3.1.0"]                                    # no changelog to be had: the release notes
    (tmp_path / "CHANGELOG.md").write_text(LOG, encoding="utf-8")  # (stands in for the one under the tag)
    assert check() == ["3.1.0", "3.0.1", "3.0.0", "2.9.0"]
    (tmp_path / "CHANGELOG.md").write_text(LOG.split("## 3.0.1")[0].replace("3.1.0", "3.0.9"), encoding="utf-8")
    assert check() == ["3.1.0", "3.0.9"]                           # it misses the new version: its notes fill in


def test_changelog_address_is_the_new_versions_tag(monkeypatch):
    import io

    from vidvsvid import updates
    monkeypatch.delenv("VC_UPDATE_FEED", raising=False)
    asked = []
    monkeypatch.setattr(updates.urllib.request, "urlopen", lambda req, timeout: asked.append(req) or io.BytesIO(b"## 3.0.0"))
    assert updates.fetch_changelog("v3.0.0", repo="me/app") == "## 3.0.0"
    assert asked[0].full_url == "https://raw.githubusercontent.com/me/app/v3.0.0/CHANGELOG.md"


def _labels(d):
    from PySide6.QtWidgets import QLabel
    return [w.text() for w in d.findChildren(QLabel)]


def test_whats_new_window_shows_all_versions_and_scrolls(qt):
    from PySide6.QtWidgets import QWidget

    from vidvsvid import about, updates
    win = QWidget()
    win.resize(900, 560)
    ch = updates.changes_since("2.8.0", "3.1.0", updates.parse_changelog(LOG))
    for kw in ({}, {"download_url": "u"}, {"on_install": lambda: None}):
        d = about.WhatsNewDialog(win, "3.1.0", ch, **kw)
        texts = _labels(d)
        heads = [t for t in texts if t.startswith("Version ") and "ready" not in t]
        assert heads == ["Version 3.1.0", "Version 3.0.1", "Version 3.0.0", "Version 2.9.0"], kw
        assert "Versions 2.9.0 to 3.1.0" in texts
        assert texts.count(updates.GENERAL_LINE) == 1
        assert d.body.layout().itemAt(d.body.layout().count() - 1).widget().text() == updates.GENERAL_LINE
        d.show()
        qt.processEvents()
        assert d.height() <= 560 - 40 and d.scroll.verticalScrollBar().maximum() > 0, kw
        assert d.scroll.height() > 150
        d.close()
        d.deleteLater()
    one = about.WhatsNewDialog(win, "3.1.0", ch[:1])
    assert _labels(one).count("Version 3.1.0") == 1                # one version: named once, at the top
    one.show()
    qt.processEvents()
    assert one.scroll.verticalScrollBar().maximum() == 0
    one.close()
    win.deleteLater()


def test_the_version_the_user_came_from_is_remembered(tmp_path, monkeypatch, qt):
    from types import SimpleNamespace

    from PySide6.QtCore import QSettings

    from vidvsvid import updates, window
    monkeypatch.setattr(updates, "read_changelog", lambda: updates.parse_changelog(LOG))
    s = QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat)

    def start(version, had=True):
        """One start of `version`: what it shows by itself, and what "What's new" lists when asked."""
        monkeypatch.setattr(window, "APP_VERSION", version)
        monkeypatch.setattr(util, "APP_VERSION", version)
        seen = []
        me = SimpleNamespace(settings=s, _had_settings=had, updater=SimpleNamespace(updated_from=""),
                             start_tour=lambda: seen.append("tour"), show_whats_new=lambda: seen.append("new"))
        window.MainWindow._first_start(me)
        return seen, [c["version"] for c in updates.changes_since(me.updater.updated_from, version)]
    assert start("2.8.0", had=False) == (["tour"], ["2.8.0"])      # fresh install: the tour only
    assert start("2.8.0") == ([], ["2.8.0"])
    assert start("3.0.0") == (["new"], ["3.0.0", "2.9.0"])
    assert start("3.0.0") == ([], ["3.0.0", "2.9.0"])              # About still opens the same list
    assert start("3.1.0") == (["new"], ["3.1.0", "3.0.1"])
    s.clear()
    s.setValue("recent_files", ["x"])                              # updated from before versions were remembered
    assert start("3.0.0") == (["new"], ["3.0.0", "2.9.0", "2.8.0"])


# ================================================================== I1, I2: the installer
MAKENSIS = next((p for p in (os.path.expandvars(r"%ProgramFiles(x86)%\NSIS\makensis.exe"),
                             os.path.expandvars(r"%ProgramFiles%\NSIS\makensis.exe")) if os.path.isfile(p)), None)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture(scope="module")
def setup_exe(tmp_path_factory):
    """Compiles the real installer script around a tiny made-up app. /DFILESONLY leaves out the registry, the
    shortcuts and starting anything, so running it only ever touches the scratch folder named with /D=."""
    if not MAKENSIS:
        pytest.skip("NSIS is not on this computer")
    work = tmp_path_factory.mktemp("nsis")
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "make_installer_art.py"), str(work)], check=True,
                   stdout=subprocess.DEVNULL, creationflags=util.no_window_flags())

    def build(version, files, *defines):
        src = work / f"src-{version}"
        for name, text in files.items():
            p = src / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        (src / "data").mkdir(exist_ok=True)
        out = work / f"setup-{version}.exe"
        r = subprocess.run([MAKENSIS, "/V2", "/DFILESONLY", f"/DVERSION={version}", f"/DSRCDIR={src}",
                            f"/DOUTFILE={out}", f"/DART={work}", f"/DICON={os.path.join(ROOT, 'VidVsVid.ico')}", *defines,
                            os.environ.get("VC_TEST_NSI") or os.path.join(ROOT, "installer", "VidVsVid.nsi")], capture_output=True, text=True,
                           creationflags=util.no_window_flags())
        assert r.returncode == 0, r.stdout + r.stderr
        return str(out)
    return build


def _app(v, **more):
    return {"VidVsVid.exe": f"app {v}", "User guide.md": v, "bin/ffmpeg.exe": f"ff {v}", "lib/libmpv-2.dll": v,
            "licenses/GPL-2.0.txt": v, "_internal/vidvsvid/assets/wordmark.png": v, "_internal/zz.dll": v, **more}


def _install(exe, folder):
    return subprocess.run(f'"{exe}" /S /D={folder}', creationflags=util.no_window_flags(), timeout=60).returncode


def _uninstall(folder):
    # _?= keeps the uninstaller in this process, so it can be waited for (it then can't delete itself)
    exe = os.path.join(folder, "Uninstall VidVsVid.exe")
    subprocess.run(f'"{exe}" /S _?={folder}', creationflags=util.no_window_flags(), timeout=60)
    if os.path.isfile(exe):
        os.remove(exe)
        if not os.listdir(folder):
            os.rmdir(folder)


def _tree(folder):
    return {os.path.relpath(os.path.join(d, f), folder).replace("\\", "/"): open(os.path.join(d, f), "rb").read()
            for d, _s, fs in os.walk(folder) for f in fs}


@pytest.fixture(scope="module")
def versions(setup_exe):
    gone = {"_internal/only_in_1/old.pyd": "old"}
    one = setup_exe("1.0.0", _app("1", **gone))
    src, listed = os.path.join(os.path.dirname(one), "src-1.0.0"), os.path.join(os.path.dirname(one), "list-1.txt")
    subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    os.path.join(ROOT, "installer", "file-list.ps1"), "-Source", src, "-Out", listed], check=True,
                   creationflags=util.no_window_flags())
    return one, setup_exe("2.0.0", _app("2", **{"_internal/new/n.pyd": "n", "zzz.txt": "z"}), f"/DLEGACY={listed}")


def test_installer_leaves_a_used_folder_alone(versions, tmp_path):
    mine = {"bin/my tool.exe": b"mine", "lib/notes.txt": b"notes", "photo.jpg": b"x"}
    home = tmp_path / "My things"
    for name, data in mine.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_bytes(data)
    assert _install(versions[0], home) == 0
    app = home / "VidVsVid"
    assert {k: v for k, v in _tree(home).items() if not k.startswith("VidVsVid/")} == mine
    assert (app / "VidVsVid.exe").read_text() == "app 1" and (app / "VidVsVid.installed").is_file()
    assert _install(versions[1], home) == 0                        # the same choice again: the same place
    assert not (app / "VidVsVid").exists() and (app / "VidVsVid.exe").read_text() == "app 2"
    _uninstall(app)
    assert _tree(home) == mine and not app.exists()


def test_update_and_removal_touch_only_what_was_installed(versions, tmp_path):
    home = tmp_path / "app"
    home.mkdir()                                                   # an empty folder is used as it is
    assert _install(versions[0], home) == 0 and (home / "VidVsVid.exe").is_file()
    (home / "bin" / "mine.txt").write_text("mine")
    (home / "_internal" / "mine.txt").write_text("mine")
    assert _install(versions[1], home) == 0
    t = _tree(home)
    assert t["VidVsVid.exe"] == b"app 2" and t["_internal/new/n.pyd"] == b"n" and t["bin/mine.txt"] == b"mine"
    assert not (home / "_internal" / "only_in_1").exists()         # what the new version no longer has is gone
    assert not (home / "VidVsVid-new").exists() and not (home / "VidVsVid-old").exists()
    _uninstall(home)
    assert _tree(home) == {"bin/mine.txt": b"mine", "_internal/mine.txt": b"mine"}


def test_a_copy_from_before_the_file_list_is_updated_the_same_way(versions, tmp_path):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    os.remove(home / "VidVsVid.files")                             # as 2.4.0 and 2.4.1 left it
    (home / "bin" / "mine.txt").write_text("mine")
    (home / "_internal" / "mine.txt").write_text("mine too")
    assert _install(versions[1], home) == 0
    t = _tree(home)
    assert t["_internal/mine.txt"] == b"mine too"
    assert t["VidVsVid.exe"] == b"app 2" and t["bin/mine.txt"] == b"mine" and "_internal/only_in_1/old.pyd" not in t
    old = tmp_path / "old"
    assert _install(versions[0], old) == 0
    os.remove(old / "VidVsVid.files")
    (old / "lib" / "mine.txt").write_text("mine")
    _uninstall(old)
    assert _tree(old) == {"lib/mine.txt": b"mine"}


@pytest.mark.parametrize("busy", ["_internal/zz.dll", "bin/ffmpeg.exe", "lib/libmpv-2.dll"])
@pytest.mark.parametrize("with_list", [True, False])
def test_an_update_that_fails_halfway_puts_the_old_version_back(versions, tmp_path, busy, with_list):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    if not with_list:
        os.remove(home / "VidVsVid.files")
    before = _tree(home)
    with open(home / busy, "rb"):                                  # held open: it can't be moved away
        assert _install(versions[1], home) != 0
    after = _tree(home)
    after.pop("VidVsVid.files", None)
    before.pop("VidVsVid.files", None)
    assert after == before
    assert not (home / "VidVsVid-new").exists() and not (home / "VidVsVid-old").exists()
    assert _install(versions[1], home) == 0 and (home / "VidVsVid.exe").read_text() == "app 2"


def test_a_full_disk_is_noticed_before_anything_changes(versions, setup_exe, tmp_path):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    before = _tree(home)
    huge = setup_exe("3.0.0", _app("3"), "/DNEEDKB=2147483647")
    assert _install(huge, home) == 2 and _tree(home) == before
    fresh = tmp_path / "fresh"
    assert _install(huge, fresh) == 2 and not fresh.exists()


def test_a_failure_on_the_very_last_file_is_undone_too(versions, tmp_path):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    (home / "zzz.txt").write_text("mine")                          # the new version brings a file of this name, last
    before = _tree(home)
    with open(home / "zzz.txt", "rb"):
        assert _install(versions[1], home) != 0
    assert _tree(home) == before and not (home / "VidVsVid-old").exists()


def _cut_short(setup, home, moved_in, done=False):
    """`home` as a power cut leaves it: every old file aside, `moved_in` of the new ones in their place."""
    fresh = home.parent / "fresh-2"
    assert _install(setup, fresh) == 0
    new, old = home / "VidVsVid-new", home / "VidVsVid-old"
    listed = (fresh / "VidVsVid.files").read_text().split("\n")
    for name in filter(None, (x.strip() for x in listed)):
        if name.endswith("\\"):
            (new / name).mkdir(parents=True, exist_ok=True)
        else:
            os.rename(fresh / name, new / name)
    os.rename(fresh / "VidVsVid.files", new / "VidVsVid.files")
    old.mkdir()
    (old / "VidVsVid.files").write_bytes((home / "VidVsVid.files").read_bytes())
    for d in (new, old):
        (d / "VidVsVid.temp").touch()
    def move(a, b, name):
        (b / name).parent.mkdir(parents=True, exist_ok=True)
        os.rename(a / name, b / name)
    for name in (old / "VidVsVid.files").read_text().split("\n"):
        if name.strip() and not name.strip().endswith("\\"):
            move(home, old, name.strip())
    for name in moved_in:
        if (home / name).exists():
            move(home, old, name)
        move(new, home, name)
    if done:
        (old / "VidVsVid.swapped").touch()


def test_an_update_cut_short_by_a_power_cut_is_repaired(versions, setup_exe, tmp_path):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    (home / "zzz.txt").write_text("mine")
    before = _tree(home)
    _cut_short(versions[1], home, ["_internal/new/n.pyd", "_internal/zz.dll", "VidVsVid.exe", "zzz.txt"])
    with open(home / "VidVsVid-old" / "bin" / "ffmpeg.exe", "rb"):     # one can't go back yet: nothing is thrown away
        assert _install(versions[1], home) == 2
        assert (home / "VidVsVid-old" / "bin" / "ffmpeg.exe").is_file() and (home / "VidVsVid-new").is_dir()
    stop = setup_exe("3.0.0", _app("3"), "/DNEEDKB=2147483647")        # repairs, then stops before installing
    assert _install(stop, home) == 2
    assert _tree(home) == before and not (home / "VidVsVid-old").exists() and not (home / "VidVsVid-new").exists()


def test_an_update_cut_short_while_tidying_up_is_finished(versions, setup_exe, tmp_path):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    (home / "zzz.txt").write_text("mine")
    everything = [*_app("2"), "_internal/new/n.pyd", "zzz.txt"]
    _cut_short(versions[1], home, everything, done=True)
    os.remove(home / "VidVsVid-old" / "VidVsVid.exe")                  # some of the old files were gone already
    stop = setup_exe("3.0.0", _app("3"), "/DNEEDKB=2147483647")
    assert _install(stop, home) == 2
    t = _tree(home)
    assert t["VidVsVid.exe"] == b"app 2" and t["zzz.txt"] == b"z" and t["Kept files/zzz.txt"] == b"mine"
    assert b"zzz.txt" in t["VidVsVid.files"] and not (home / "VidVsVid-old").exists()


def test_removing_after_a_cut_short_update_leaves_only_the_users_files(versions, tmp_path):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    (home / "zzz.txt").write_text("mine")
    _cut_short(versions[1], home, ["_internal/new/n.pyd", "VidVsVid.exe", "zzz.txt"])
    _uninstall(home)
    assert _tree(home) == {"VidVsVid-old/zzz.txt": b"mine"}


def test_a_file_of_the_user_with_a_new_files_name_is_kept(versions, tmp_path):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    (home / "zzz.txt").write_text("mine")
    (home / "_internal" / "new").mkdir()
    (home / "_internal" / "new" / "n.pyd").write_text("mine too")
    assert _install(versions[1], home) == 0
    t = _tree(home)
    assert t["zzz.txt"] == b"z" and t["Kept files/zzz.txt"] == b"mine"
    assert t["Kept files/_internal/new/n.pyd"] == b"mine too"
    _uninstall(home)
    assert _tree(home) == {"Kept files/zzz.txt": b"mine", "Kept files/_internal/new/n.pyd": b"mine too"}


def test_folders_the_user_called_old_and_new_are_left_alone(versions, tmp_path):
    home = tmp_path / "app"
    assert _install(versions[0], home) == 0
    mine = {f"VidVsVid-{n}/{f}": b"mine" for n in ("old", "new") for f in ("a.txt", "VidVsVid.exe")}
    for name, data in mine.items():
        (home / name).parent.mkdir(exist_ok=True)
        (home / name).write_bytes(data)
    assert _install(versions[1], home) == 0
    assert mine.items() <= _tree(home).items() and not list(home.glob("VidVsVid-*-2"))
    with open(home / "bin" / "ffmpeg.exe", "rb"):
        assert _install(versions[1], home) != 0
    assert mine.items() <= _tree(home).items() and not list(home.glob("VidVsVid-*-2"))
    _uninstall(home)
    assert _tree(home) == mine


def test_the_list_for_2_4_is_complete():
    with open(os.path.join(ROOT, "installer", "files-2.4.txt"), encoding="ascii") as f:
        names = f.read().split("\n")
    assert names.pop() == "" and len(names) == len(set(names)) == 296 and all(names)
    assert {"VidVsVid.exe", "bin\\ffmpeg.exe", "lib\\libmpv-2.dll", "_internal\\", "data\\",
            "_internal\\vidvsvid\\assets\\wordmark.png"} <= set(names)
    folders = {n for n in names if n.endswith("\\")}
    assert all(n.rpartition("\\")[0] + "\\" in folders for n in names if "\\" in n.rstrip("\\"))


# ================================================================== second review: points 4 and 5
def test_a_start_inside_a_gap_shows_the_frame_before_it(ffmpeg, job, tmp_path):
    """Frames at 0.0, 0.1, 0.2, then nothing until 4.2: from 0.25 or 4.0 on, the one of 0.2 is on screen."""
    src = ["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=10:duration=6"]
    gap, held = tmp_path / "gap.mkv", tmp_path / "held.mkv"
    ff(ffmpeg, *src, "-vf", "select='lt(n,3)+gt(n,41)'", "-fps_mode", "passthrough", "-c:v", "ffv1", gap)
    ff(ffmpeg, *src, "-vf", "select='lt(n,3)+gt(n,41)',fps=20:round=up", "-c:v", "ffv1", held)
    d = dict(crop=None, size=(320, 180), fps=20, deep=False, dur=1.0)
    for start in (0.25, 4.0):
        for a, b in ((held, gap), (gap, held)):
            q = jobs.clip_quality(job, ffmpeg, dict(d, path=str(a), start=start), dict(d, path=str(b), start=start), False)
            assert len(q["n"]) == 20 and (q["psnr"] == 99).all(), (start, a.name, q["psnr"])


def test_the_advertised_version_never_wears_an_older_ones_changes(qt):
    from vidvsvid import about, updates
    old = "## 9.1.0 - 2027-01-01\n- **Older thing**: from before.\n- General performance and stability improvements.\n"
    rel = {"tag_name": "v9.2.0", "html_url": "https://example.invalid/r", "body": ""}
    st = updates.read_release(rel, "9.0.0", old)
    assert [c["version"] for c in st["changes"]] == ["9.2.0", "9.1.0"]
    d = about.WhatsNewDialog(None, "9.2.0", st["changes"], st["url"])
    texts = _labels(d)
    i = [texts.index(x) for x in ("Version 9.2.0", about.NO_NOTES, "Version 9.1.0")]
    assert i == sorted(i) and "Smaller fixes only." not in texts
    d.deleteLater()
    for changelog in (None, "", "not a changelog"):                    # nothing readable at all
        st = updates.read_release(rel, "9.0.0", changelog)
        d = about.WhatsNewDialog(None, "9.2.0", st["changes"], st["url"])
        assert about.NO_NOTES in _labels(d) and "Smaller fixes only." not in _labels(d)
        d.deleteLater()


@pytest.mark.parametrize("ext", ["ts", "mpg"])
def test_broadcast_files_start_at_the_right_frame(ffmpeg, job, tmp_path, ext):
    """A seek in these lands on the key frame AFTER the moment asked for; the frames before it must not go missing."""
    src = ["-f", "lavfi", "-i", "testsrc2=size=320x180:rate=25:duration=24", "-pix_fmt", "yuv420p"]
    exact, cast = tmp_path / "exact.mkv", tmp_path / f"cast.{ext}"
    ff(ffmpeg, *src, "-c:v", "ffv1", exact)
    ff(ffmpeg, *src, "-c:v", "libx264", "-qp", "0", "-g", "50", "-bf", "3", cast)
    d = dict(crop=None, size=(320, 180), fps=25, deep=False, dur=1.5)
    for frame in (0, 31, 220, 420):
        q = jobs.clip_quality(job, ffmpeg, dict(d, path=str(exact), start=frame / 25),
                              dict(d, path=str(cast), start=frame / 25), False)
        assert len(q["n"]) >= 37 and (q["psnr"] == 99).all(), (frame, q["psnr"])


# ------------------------------------------------------------------ TV recordings have no index to seek by
@pytest.mark.parametrize("ext", ("mkv", "ts", "m2ts"))
def test_every_read_starts_at_the_moment_asked_for(tmp_path, ext):
    """Frame n of the clip has brightness 16 + n, so a picture tells which frame it is."""
    ff = util.find_ffmpeg()
    f = str(tmp_path / f"a.{ext}")
    subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i", "color=black:s=96x64:r=25:d=8,format=gray,geq=lum='16+N'",
                    "-c:v", "libx264", "-g", "75", "-bf", "2", "-crf", "5", "-pix_fmt", "yuv420p", f], check=True,
                   creationflags=0x08000000)
    job, got = jobs.Job(None), []
    for n in (30, 130):
        fr, why = jobs.sample_luma(job, ff, f, n / 25, 25, None, (96, 64), 3, later=8)
        gray = jobs.gray_frame(job, ff, f, n / 25, 25, size=(96, 64))
        thumbs = jobs.thumbnails(job, ff, f, n / 25, 1.0, 25)
        assert why is None and abs(len(thumbs) - 25) <= 1
        got.append([round(float(x.mean())) - 16 for x in (*fr, gray, thumbs[0])])
    for n, g in zip((30, 130), got):
        assert all(abs(a - b) <= 1 for a, b in zip(g, (n, n + 1, n + 2, n + 8, n, n))), (n, g)
