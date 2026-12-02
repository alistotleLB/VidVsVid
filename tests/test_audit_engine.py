"""Engine fixes from the pre-release audit (2026-12-01): jobs, quality, metadata, filecheck, session.
Each test was written before its fix and failed first."""
import json
import os
import struct
import subprocess
import tempfile

import pytest

from vidvsvid import filecheck, jobs, metadata, quality, session


# ------------------------------------------------------------------ 1: verdict compares winner with runner-up
def _scores(rel, block):
    return {s: {"score": 100.0 - block[s] - (1 - rel[s]) * 10, "detail_rel": rel[s],
                "parts": {"detail": (1 - rel[s]) * 10, "block": block[s], "band": 0.0, "ring": 0.0}}
            for s in rel}


def test_verdict_does_not_call_the_less_sharp_winner_sharper():
    # C is sharpest; A wins on less blocking but is LESS sharp than B
    rel = {0: 0.80, 1: 0.82, 2: 1.0}
    block = {0: 0.0, 1: 8.0, 2: 15.0}
    pooled = {s: {"noise": 0.1} for s in rel}
    v = quality.verdict(pooled, _scores(rel, block), {0: "A", 1: "B", 2: "C"})
    assert v.startswith("A "), v
    assert "sharper" not in v, v


def test_verdict_calls_the_sharper_winner_sharper():
    # (until 2026-12-02 the verdict also gave the difference as "+25 %"; it is words only now)
    rel = {0: 1.0, 1: 0.8}
    pooled = {s: {"noise": 0.1} for s in rel}
    v = quality.verdict(pooled, _scores(rel, {0: 0.0, 1: 5.0}), {0: "A", 1: "B"})
    assert "it is sharper" in v and "%" not in v, v


# ------------------------------------------------------------------ 2: GPU fallback only for GPU errors
def _fake_run(details, calls):
    def run(job, args, outputs, use_vmaf, expected_frames):
        calls.append(list(args))
        if len(calls) == 1 or "cuda" not in details:
            e = RuntimeError("The comparison could not be run on these files.")
            e.details = details
            raise e
        return {"ok": True}
    return run


def _quality_inputs(media):
    d = dict(path=str(media / "good.mp4"), start=0, crop=None, size=(1280, 720), fps=25, deep=False, dur=None)
    return d, dict(d)


def test_non_gpu_failure_is_not_retried_on_cpu(job, media, monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "_HW_BROKEN", set())
    monkeypatch.setattr(jobs, "_with_hw", lambda args, ff, gpu=(True,): (args + ["hw"], True))
    monkeypatch.setattr(jobs, "_clip_quality_run", _fake_run("Invalid data found when processing input", calls))
    ref, test = _quality_inputs(media)
    with pytest.raises(RuntimeError):
        jobs.clip_quality(job, "fake-ffmpeg", ref, test, False)
    assert len(calls) == 1
    assert "fake-ffmpeg" not in jobs._HW_BROKEN


def test_gpu_failure_falls_back_to_cpu(job, media, monkeypatch):
    calls = []
    monkeypatch.setattr(jobs, "_HW_BROKEN", set())
    monkeypatch.setattr(jobs, "_with_hw", lambda args, ff, gpu=(True,): (args + ["hw"], True))
    monkeypatch.setattr(jobs, "_clip_quality_run", _fake_run("[hevc] Failed setup for format cuda", calls))
    ref, test = _quality_inputs(media)
    assert jobs.clip_quality(job, "fake-ffmpeg", ref, test, False) == {"ok": True}
    assert len(calls) == 2 and "fake-ffmpeg" in jobs._HW_BROKEN


# ------------------------------------------------------------------ 3: plain failure message, raw text in details
def test_failure_message_is_plain_with_details(job, ffmpeg, media, tmp_path):
    junk = tmp_path / "junk.mp4"
    junk.write_bytes(b"this is not a video" * 1000)
    ref = dict(path=str(media / "good.mp4"), start=0, crop=None, size=(1280, 720), fps=25, deep=False, dur=None)
    test = dict(ref, path=str(junk))
    with pytest.raises(RuntimeError) as ei:
        jobs.clip_quality(job, ffmpeg, ref, test, False)
    assert str(ei.value) == "The comparison could not be run on these files. Check that both play, then try again."
    assert getattr(ei.value, "details", ""), "raw ffmpeg output should be kept in .details"


# ------------------------------------------------------------------ 4: cancel does not leave temp folders
def test_cancel_removes_temp_folder(ffmpeg, media, tmp_path, monkeypatch):
    real = tempfile.mkdtemp
    made = []

    def mk(prefix=None, **_kw):
        d = real(prefix=prefix, dir=str(tmp_path))
        made.append(d)
        return d

    monkeypatch.setattr(jobs.tempfile, "mkdtemp", mk)

    class CancelSoon(jobs.Job):
        def check(self):
            if self.procs:                       # the comparison is running: the user cancels now
                raise jobs.Cancelled()

    j = CancelSoon(lambda _j: None)
    ref = dict(path=str(media / "good.mp4"), start=0, crop=None, size=(1280, 720), fps=25, deep=False, dur=None)
    with pytest.raises(jobs.Cancelled):
        jobs._clip_quality_run(j, jobs.build_quality_command(ffmpeg, ref, dict(ref, path=str(media / "bad.mp4")),
                                                              False)[0], ["psnr.log", "ssim.log"], False, 150)
    try:
        assert made and not os.path.exists(made[0]), "temp folder left behind after cancel"
        assert all(p.poll() is not None for p in j.procs), "ffmpeg still running after cancel"
    finally:
        for p in j.procs:
            if p.poll() is None:
                p.kill()


# ------------------------------------------------------------------ 6: a timeout says so
def test_timeout_gives_clear_message(job, ffmpeg):
    args = [ffmpeg, "-hide_banner", "-v", "error", "-re", "-f", "lavfi", "-i", "nullsrc=s=64x64:r=25", "-t", "60",
            "-f", "null", "-"]
    rc, _out, err = job.run(args, timeout=1)
    assert rc != 0
    assert b"FFmpeg took too long and was stopped." in err, err


# ------------------------------------------------------------------ 7: a failed filter probe is not cached
def test_failed_filter_probe_is_not_cached(monkeypatch):
    monkeypatch.setattr(jobs, "_FILTER_CACHE", {})

    def boom(*_a, **_kw):
        raise subprocess.TimeoutExpired("ffmpeg", 20)

    monkeypatch.setattr(jobs.subprocess, "run", boom)
    assert jobs.ffmpeg_filters("fake-ffmpeg") == set()
    assert "fake-ffmpeg" not in jobs._FILTER_CACHE


# ------------------------------------------------------------------ 14: ffmpeg never reads the keyboard
def test_quality_command_has_nostdin(media):
    ref = dict(path=str(media / "good.mp4"), start=0, crop=None, size=(1280, 720), fps=25, deep=False, dur=None)
    args, _ = jobs.build_quality_command("ffmpeg", ref, dict(ref), False)
    assert "-nostdin" in args


# ------------------------------------------------------------------ 15: VMAF output that is not JSON
def test_vmaf_nan_gives_plain_message():
    with pytest.raises(RuntimeError, match="No frames could be compared"):
        jobs.parse_vmaf_json('{"frames": [], "pooled_metrics": {"vmaf": {"mean": nan}}}')


# ------------------------------------------------------------------ 8, 9: metadata levels and sample rate
def _codec_line(codec, level):
    probe = {"format": {"duration": "1"},
             "streams": [{"codec_type": "video", "codec_name": codec, "level": level, "width": 64, "height": 64,
                          "avg_frame_rate": "25/1"}]}
    info = metadata.build_from_ffprobe("x:/nope/v.mp4", probe, None, {})
    return dict(dict(info.sections)["Video"])["Codec"]


def test_codec_levels():
    assert "L4.0" in _codec_line("av1", 8)
    assert "L4.1" in _codec_line("av1", 9)
    assert "L4.0" in _codec_line("h264", 40)
    assert "L4.0" in _codec_line("hevc", 120)
    assert " · L" not in _codec_line("mpeg2video", 4)


def test_mpv_unknown_sample_rate_is_a_dash():
    info = metadata.build_from_mpv("x:/nope/v.mp4", {"track_list": [{"type": "video"},
                                                                     {"type": "audio", "codec": "aac"}]})
    assert dict(dict(info.sections)["Audio"])["Sample rate"] == "—"


# ------------------------------------------------------------------ 10, 11: file checks
def _box(kind, payload=b""):
    return struct.pack(">I4s", 8 + len(payload), kind) + payload


def test_unknown_box_before_moov_is_not_unfinished(tmp_path):
    data = (_box(b"ftyp", b"qt  \0\0\0\0") + _box(b"abcd", b"x" * 16) + _box(b"mdat", b"\0" * 32)
            + _box(b"moov", b"\0" * 8))
    p = tmp_path / "odd.mov"
    p.write_bytes(data)
    with open(p, "rb") as f:
        assert filecheck._mp4_index_state(f, len(data)) == "ok"
    assert filecheck.explain_open_failure(str(p)) is None


def test_box_past_end_is_still_missing(tmp_path):
    data = _box(b"ftyp", b"isom\0\0\0\0") + struct.pack(">I4s", 100000, b"abcd") + b"x" * 64
    p = tmp_path / "cut.mp4"
    p.write_bytes(data)
    with open(p, "rb") as f:
        assert filecheck._mp4_index_state(f, len(data)) == "missing"


def test_empty_file_message_does_not_assume_download(tmp_path):
    p = tmp_path / "empty.mov"
    p.write_bytes(b"")
    assert filecheck.explain_open_failure(str(p)) == (
        "The file is empty (0 bytes). If it is still downloading, try again later; otherwise the file is damaged.")


# ------------------------------------------------------------------ 5: session files
def test_session_survives_moving_the_folder(tmp_path):
    a = tmp_path / "proj"
    a.mkdir()
    (a / "a.mp4").write_bytes(b"x")
    (a / "sub").mkdir()
    (a / "sub" / "b.mp4").write_bytes(b"x")
    s = a / "t.vcsession"
    session.save(str(s), {"files": [str(a / "a.mp4"), str(a / "sub" / "b.mp4"), None]})
    moved = tmp_path / "moved"
    os.rename(a, moved)
    d = session.load(str(moved / "t.vcsession"))
    assert d["files"][0] == str(moved / "a.mp4")
    assert d["files"][1] == str(moved / "sub" / "b.mp4")
    assert d["files"][2] is None


def _write(p, data):
    p.write_text(json.dumps(data), encoding="utf-8")
    return str(p)


@pytest.mark.parametrize("files", [None, "abc", 5, {"a": 1}])
def test_session_bad_files_field(tmp_path, files):
    d = session.load(_write(tmp_path / "s.vcsession", {"app": "VideoCompare", "files": files}))
    assert d["files"] == [None, None, None]


def test_session_files_keep_only_strings(tmp_path):
    d = session.load(_write(tmp_path / "s.vcsession", {"app": "VideoCompare", "files": [1, "x.mp4", {"a": 1}, "y"]}))
    assert d["files"] == [None, str(tmp_path / "x.mp4"), None]


def test_session_version_and_defaults(tmp_path):
    assert session.VERSION == 2
    d = session.load(_write(tmp_path / "new.vcsession", {"app": "VideoCompare", "version": 99, "files": []}))
    assert d["newer_version"] is True
    assert len(d["offsets"]) == 3 and all(set(o) >= {"t", "x", "y"} for o in d["offsets"])
    old = session.load(_write(tmp_path / "old.vcsession", {"app": "VideoCompare", "files": []}))
    assert old["version"] == 1 and not old["newer_version"]


def test_session_save_failure_leaves_no_tmp(tmp_path):
    p = tmp_path / "t.vcsession"
    with pytest.raises(TypeError):
        session.save(str(p), {"files": [None, None, None], "bad": object()})
    assert not os.path.exists(str(p) + ".tmp")
    assert not p.exists()


# ------------------------------------------------------------------ finished runs do not pile up in a job
def test_a_finished_run_is_dropped_from_the_jobs_list():
    """On Windows a Popen keeps everything it read. Finished runs stayed in job.procs, so a score held every
    frame it had decoded until the job ended (found 2026-12-02: 13 GB while scoring 4K test clips)."""
    import sys

    from conftest import FakeJob
    job = FakeJob()
    for _ in range(3):
        rc, out, _err = job.run([sys.executable, "-c", "print('x' * 1000)"])
        assert rc == 0 and len(out) >= 1000
    assert job.procs == []
