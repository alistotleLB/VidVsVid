"""What the score reads before it judges: the parts every version really has, whole pictures only, the right track,
the same moment in every version, and files as they are now. Found by the test review of 22 December 2026: each of
these could break without any test noticing, and the score would then name a winner from the wrong pictures."""
import os
import subprocess

import numpy as np
import pytest

from test_score_fair import NAMES, Clips, scenery
from vidvsvid import jobs, scoring, util

SIZE = (320, 180)


@pytest.fixture(scope="module")
def land():
    return scenery(*SIZE).astype(np.float32)


@pytest.fixture
def reads(monkeypatch, land):
    """Every read gives the same good picture and is noted as (version, its own time). reads.problem(version, t) can
    be replaced to spoil some."""
    class Reads(list):
        def problem(self, _i, _t):
            return None
    calls = Reads()

    def sample(_job, _ff, path, t, _fps, _crop, _size, near, *_a, later=0, **_kw):
        i = int(os.path.basename(path)[0])
        calls.append((i, t))
        why = calls.problem(i, t)
        picture = np.zeros_like(land) + 235 if why else land
        return [picture] * (near + 1), why
    monkeypatch.setattr(jobs, "sample_luma", sample)
    return calls


def scan(*parts, fps=25.0):
    """Packet times as jobs.packets gives them, for a file that has data only in these parts (seconds)."""
    t = np.concatenate([np.arange(a, b, 1 / fps) for a, b in parts])
    return {"t": t, "size": np.full(len(t), 5000)}


def score(plans, points=24, ffprobe=None, tc_fps=None):
    todo = {i: {"path": str(i), "off": 0.0, "fps": 25.0, "crop": None, "size": SIZE, "dur": 100.0, "packets": None,
                "gpu": False, **p} for i, p in enumerate(plans)}
    return scoring.score_work(jobs.Job(None), "ffmpeg", ffprobe, todo, NAMES, points, tc_fps)


# ------------------------------------------------------------------ unfinished downloads
def test_only_parts_every_version_has_are_read(reads):
    """A has a hole from 20 to 40 s. B runs 5 s late, has a hole from 65 to 75 s of its own and stops at 95 s."""
    a, b = [(0, 20), (40, 100)], [(0, 65), (75, 95)]
    res = score([{"packets": scan(*a)}, {"packets": scan(*b), "off": 5.0}])
    for i, parts in ((0, a), (1, b)):
        mine = [t for k, t in reads if k == i]
        assert len(mine) == 24
        assert all(any(lo <= t <= hi - .3 for lo, hi in parts) for t in mine), (i, mine)
        assert all(any(lo <= t < hi for t in mine) for lo, hi in parts)        # and none of them is left out
    assert sorted(round(t + 5.0, 6) for k, t in reads if k == 0) == sorted(round(t, 6) for k, t in reads if k == 1)
    assert "A: 1 gap(s) without data were skipped" in res["note"]
    assert "B: 1 gap(s) without data were skipped" in res["note"]
    assert "B: data ends at 00:01:35:00 of 00:01:40:00 (unfinished file)" in res["note"]
    assert "A: data ends" not in res["note"]


def test_versions_whose_data_never_meets_are_not_scored(reads):
    with pytest.raises(RuntimeError, match="no part in common"):
        score([{"packets": scan((0, 30))}, {"packets": scan((50, 100))}])
    assert reads == []


# ------------------------------------------------------------------ a download that goes on
def test_a_file_that_grew_is_looked_through_again(reads, monkeypatch, tmp_path):
    """Downloads often take their full size at once, so only the time of the last change tells."""
    path = tmp_path / "0.mkv"
    path.write_bytes(b"x" * 100)
    looked = []
    monkeypatch.setattr(jobs, "packets", lambda _job, _fp, p, stream=None: looked.append(p) or scan((0, 100)))
    early = {**scan((0, 10)), "stamp": scoring.file_stamp(str(path))}
    plan = {"path": str(path), "packets": early}
    score([dict(plan)], ffprobe="ffprobe")
    assert looked == [] and max(t for _i, t in reads) < 10                     # unchanged: the scan is used again
    st = os.stat(path)
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns + 5_000_000_000))
    assert os.path.getsize(path) == 100
    reads.clear()
    score([dict(plan)], ffprobe="ffprobe")
    assert looked == [str(path)] and max(t for _i, t in reads) > 80


# ------------------------------------------------------------------ damaged pictures
HEVC = "[hevc @ 000001f2] Could not find ref with POC 12"


def fake_ffmpeg(monkeypatch, err, frames=4):
    raw = np.full((frames, SIZE[1], SIZE[0]), 128 * 257, np.uint16).tobytes()
    monkeypatch.setattr(jobs, "run_decode", lambda *_a, **_kw: (0, raw, err.encode()))
    return jobs.sample_luma(jobs.Job(None), "ffmpeg", "x.mkv", 1.0, 25, None, SIZE, 3, later=8)


@pytest.mark.parametrize("err", (HEVC, "[h264 @ 0a] error while decoding MB 53 20, bytestream -7",
                                 "[h264 @ 0a] concealing 1200 DC, 1200 AC, 1200 MV errors in P frame"))
def test_whole_looking_pictures_with_decoder_errors_are_damaged(monkeypatch, err):
    frames, problem = fake_ffmpeg(monkeypatch, err)
    assert len(frames) == 4 and problem and problem in err


@pytest.mark.parametrize("err", ("", "[matroska,webm @ 0a] Seek to desired resync point failed.",
                                 "[hevc @ 0a] Failed setup for format cuda: hwaccel initialisation returned error."))
def test_other_messages_are_not_damage(monkeypatch, err):
    frames, problem = fake_ffmpeg(monkeypatch, err)
    assert len(frames) == 4 and problem is None


def test_data_that_stops_early_is_said(monkeypatch):
    frames, problem = fake_ffmpeg(monkeypatch, "", frames=2)
    assert len(frames) == 2 and problem == "the data ends here"


def test_damage_counts_for_nobody(reads):
    """B's pictures are damaged in its first 30 s: those places are left out for A too, so the two stay equal."""
    reads.problem = lambda i, t: HEVC if i == 1 and t < 30 else None
    res = score([{}, {}])
    bad = sum(1 for i, t in reads if i == 1 and t < 30)
    assert 0 < bad < 24
    assert f"B: {bad} of 24 points skipped – damaged or missing data" in res["note"] and "A:" not in res["note"]
    assert f"at {24 - bad} points" in res["measured"]
    assert res["winner"] is None and not res["verdict"].startswith("No winner"), res["verdict"]


def test_nothing_but_damage_gives_no_verdict(reads):
    reads.problem = lambda i, _t: HEVC if i == 1 else None
    with pytest.raises(RuntimeError, match="may be damaged"):
        score([{}, {}])


# ------------------------------------------------------------------ times in the notes
def test_times_are_written_at_the_real_frame_rate(reads, monkeypatch):
    said = []
    monkeypatch.setattr(jobs.Job, "report", lambda _self, _frac, text="": said.append(text))
    for tc_fps, want in ((50.0, 50.0), (None, 60.0)):                         # none given: the first version's own
        said.clear()
        reads.clear()
        score([{"fps": 60.0}], tc_fps=tc_fps)
        shown = [s.split("(")[1].rstrip(")") for s in said if s.startswith("point ")]
        assert shown == [util.fmt_tc(t, want) for _i, t in reads] and len(shown) == 24
        assert any(int(s[-2:]) >= 25 for s in shown)


# ------------------------------------------------------------------ real files
@pytest.fixture(scope="module")
def film(tmp_path_factory, ffmpeg):
    """film / other: two moving shots of 2.5 s, 24 fps. low: a poor copy of film. two: other and film as two tracks of
    the same size in one file. cut: film, then other. late: a poor copy of cut at 30 fps behind 2.5 s of black."""
    c = Clips(tmp_path_factory.mktemp("reads"), ffmpeg)
    c.pan("film", (1280, 720), 3)
    c.pan("other", (1280, 720), 2, 8)
    c.encode("low", "film", crf=36)

    def join(first, second, *how):
        subprocess.run([ffmpeg, "-v", "error", "-y", "-i", str(c.dir / f"{first}.mkv"), "-i",
                        str(c.dir / f"{second}.mkv"), *how], check=True)
    join("other", "film", "-map", "0:v", "-map", "1:v", "-c", "copy", str(c.dir / "two.mkv"))
    join("film", "other", "-filter_complex", "[0:v][1:v]concat=n=2:v=1", "-c:v", "libx264", "-preset", "ultrafast",
         "-crf", "6", "-pix_fmt", "yuv420p", str(c.dir / "cut.mkv"))
    c.sizes["two"] = c.sizes["cut"] = ((1280, 720), 24)
    c.encode("lowcut", "cut", crf=36)
    c.encode("late", "lowcut", "tpad=start_duration=2.5:start_mode=add:color=black,fps=30", crf=10, fps=30)
    return c


def test_the_score_reads_the_chosen_track(film, job, ffprobe):
    right = film.score(job, ffprobe, "two", "low", stream=(1, None))
    assert right["winner"] == 0, (right["verdict"], right["measured"])
    wrong = film.score(job, ffprobe, "two", "low", stream=(0, None))
    assert wrong["winner"] is None and "same picture" in wrong["verdict"]


def test_another_start_and_frame_rate_compare_the_same_moments(film, job, ffprobe):
    """The poor copy starts 2.5 s later and runs at 30 fps: with its offset set it still loses, in either slot."""
    r = film.score(job, ffprobe, "cut", "late", off=(0.0, 2.5), dur=(5.0, 7.5))
    assert r["winner"] == 0, (r["verdict"], r["measured"])
    r = film.score(job, ffprobe, "late", "cut", off=(2.5, 0.0), dur=(7.5, 5.0))
    assert r["winner"] == 1, (r["verdict"], r["measured"])
    r = film.score(job, ffprobe, "cut", "late", dur=(5.0, 7.5))               # without it: other shots, no winner
    assert r["winner"] is None and "same picture" in r["verdict"], r["verdict"]


def test_a_damaged_file_is_noticed_where_it_is_damaged(film, job, ffmpeg, tmp_path):
    data = bytearray((film.dir / "cut.mkv").read_bytes())
    lo, hi = int(len(data) * .65), int(len(data) * .95)       # (FFmpeg works some frames ahead: well after 0.2 s)
    data[lo:hi:997] = bytes(b ^ 0xFF for b in data[lo:hi:997])                # a flipped byte every 1 kB
    bad = tmp_path / "bad.mkv"
    bad.write_bytes(data)

    def problem(path, t):
        return jobs.sample_luma(job, ffmpeg, str(path), t, 24, None, (1280, 720), 3, later=8)[1]
    assert problem(bad, 0.2) is None and problem(film.dir / "cut.mkv", 4.0) is None
    assert (problem(bad, 4.0) or "").startswith("[h264")                       # the decoder's own complaint
