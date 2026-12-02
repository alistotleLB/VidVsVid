"""The measuring that already worked on 2026-11-22 – kept as tests so later changes cannot break it unnoticed."""
import numpy as np

from vidvsvid import analysis, jobs, metadata, session


def test_metadata(media, ffprobe):
    info = metadata.gather(str(media / "good.mp4"), ffprobe, {})
    assert (info.width, info.height) == (1280, 720)
    assert abs(info.fps - 25) < 0.01


def _ref(media, name="good.mp4"):
    return dict(path=str(media / name), start=0, crop=None, size=(1280, 720), fps=25, deep=False, dur=None)


def test_vmaf_bad_lower_than_self(job, ffmpeg, media):
    if not jobs.has_vmaf(ffmpeg):
        import pytest
        pytest.skip("ffmpeg without libvmaf")
    ref = _ref(media)
    bad = jobs.summarize(jobs.clip_quality(job, ffmpeg, ref, _ref(media, "bad.mp4"), True)["vmaf"])
    same = jobs.summarize(jobs.clip_quality(job, ffmpeg, ref, dict(ref), True)["vmaf"])
    assert bad["mean"] < same["mean"] - 5


def test_psnr_ssim_fallback(job, ffmpeg, media):
    q = jobs.clip_quality(job, ffmpeg, _ref(media), _ref(media, "bad.mp4"), False)
    assert len(q["n"]) == 150
    assert 0.5 < np.nanmean(q["ssim"]) < 1.0


def test_auto_align_time(job, ffmpeg, media):
    a = jobs.thumbnails(job, ffmpeg, str(media / "good.mp4"), 0, 6, 25)
    b = jobs.thumbnails(job, ffmpeg, str(media / "shifted.mp4"), 0, 5.6, 25)
    lag, conf, _ = analysis.best_time_lag(a, b, 50)
    assert lag == -10 and conf > 0.5


def test_auto_align_pixels(job, ffmpeg, media):
    y = jobs.gray_frame(job, ffmpeg, str(media / "good.mp4"), 2.0, 25, size=(1280, 720))
    shifted = np.roll(np.roll(y, 3, axis=1), -2, axis=0)
    dx, dy, _ = analysis.phase_shift(y, shifted)
    assert abs(dx - 3) < 0.3 and abs(dy + 2) < 0.3


def test_black_bars():
    fr = np.zeros((720, 1280, 4), np.uint16)
    fr[90:630, :, :3] = 40000
    assert analysis.detect_bars(fr) == (0, 90, 1280, 540)


def test_packets_and_spans(job, ffprobe, media):
    pk = jobs.packets(job, ffprobe, str(media / "good.mp4"))
    assert len(pk["t"]) == 150
    assert len(jobs.usable_spans(pk)) == 1


def test_session_relative_path(tmp_path):
    p = tmp_path / "t.vcsession"
    session.save(str(p), {"files": [str(tmp_path / "a.mp4"), "b.mp4", None]})
    d = session.load(str(p))
    assert d["files"][1] == str(tmp_path / "b.mp4")
