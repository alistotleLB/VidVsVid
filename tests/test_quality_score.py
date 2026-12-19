"""The no-reference quality score (Analyze → Score videos): it must pick the better version, and grain / noise
must neither win nor lose it. Targets T1–T5 set by Claude on 2026-11-22 before the fix (PROJECT.md, Tests and
targets).

Optional real-footage check: set VC_REAL_CLIP_DIR to a folder whose sub-folders each hold good.mkv / bad.mkv
(1920x1080 encodes of the same real clip, 25 fps) and optionally small.mkv (960x540 of it)."""
import os
from pathlib import Path

import numpy as np
import pytest

from conftest import add_noise
from vidvsvid import damage, detail, jobs, quality

TIMES = (1.0, 2.5, 4.0)
REAL_TIMES = (1.0, 3.0, 5.0, 7.0)
GRAIN = 4.0          # σ in 8-bit code values: heavy grain


def frames_of(job, ffmpeg, path, size, times=TIMES):
    """One entry per sample point: the frames the app decodes there (three in a row and a later one)."""
    out = []
    for t in times:
        fr, problem = jobs.sample_luma(job, ffmpeg, str(path), t, 25, None, size, 3, later=8)
        assert len(fr) == 4, problem
        out.append(fr)
    return out


def noisy(points, sigma, seed=1):
    """Fresh grain in every frame, like real grain / noise."""
    return [add_noise(pair, sigma, seed + 10 * k) for k, pair in enumerate(points)]


def run_score(versions):
    """versions: {name: [frames per sample point]} -> (scores, pooled), the same path the app takes."""
    names = list(versions)
    patches, faults = {n: [] for n in names}, {n: [] for n in names}
    pairs = {(a, b): [] for i, a in enumerate(names) for b in names[i + 1:]}
    uneven = {ab: [] for ab in pairs}
    for k, frames in enumerate(zip(*versions.values())):
        got, match = detail.measure({n: detail.View(f) for n, f in zip(names, frames)}, k)
        for n, f in zip(names, frames):
            patches[n] += got[n]
            faults[n].append(quality.problems(f[0], k))
        flat = damage.moment({n: f[0] for n, f in zip(names, frames)})
        for ab in pairs:
            pairs[ab] += match[ab]
            uneven[ab].append(flat[ab])
    found = {(a, b): {**detail.compare(patches[a], patches[b], m), **damage.compare(patches[a], patches[b], m, uneven[a, b])}
             for (a, b), m in pairs.items()}
    pooled = {n: quality.pool_version(faults[n], quality.grain(patches[n])) for n in names}
    return quality.score(pooled, found), pooled


def blur3(f):
    p = np.pad(f, 1, mode="edge")
    return sum(p[dy:dy + f.shape[0], dx:dx + f.shape[1]] for dy in range(3) for dx in range(3)) / 9.0


def four_versions(good, bad):
    sc, _ = run_score({"good": good, "bad": bad, "bad+grain": noisy(bad, GRAIN),
                       "good+grain": noisy(good, GRAIN, seed=2)})
    d = {k: sc[k]["detail_rel"] for k in sc}
    s = {k: sc[k]["score"] for k in sc}
    print(f"\n  detail {({k: round(v, 3) for k, v in d.items()})}\n  scores {({k: round(v, 1) for k, v in s.items()})}")
    return d, s


# ------------------------------------------------------------------ data sets
@pytest.fixture(scope="module")
def synth(job, ffmpeg, media):
    good = frames_of(job, ffmpeg, media / "good.mp4", (1280, 720))
    bad = frames_of(job, ffmpeg, media / "bad.mp4", (1280, 720))
    return good, bad


@pytest.fixture(scope="module")
def synth_result(synth):
    return four_versions(*synth)


REAL = os.environ.get("VC_REAL_CLIP_DIR")


def _real_dirs():
    if not REAL:
        return []
    base = Path(REAL)
    return sorted(p for p in [base, *base.iterdir()] if p.is_dir() and (p / "good.mkv").is_file())


_REAL_CACHE = {}


def real_result(job, ffmpeg, d):
    if d not in _REAL_CACHE:
        good = frames_of(job, ffmpeg, d / "good.mkv", (1920, 1080), REAL_TIMES)
        bad = frames_of(job, ffmpeg, d / "bad.mkv", (1920, 1080), REAL_TIMES)
        _REAL_CACHE[d] = (good, four_versions(good, bad))
    return _REAL_CACHE[d]


# ------------------------------------------------------------------ T1–T4, synthetic test pattern
def test_t1_good_beats_bad_synthetic(synth_result):
    _, s = synth_result
    assert s["good"] > s["bad"]


def test_t2_grain_adds_little_detail_synthetic(synth_result):
    d, _ = synth_result
    assert d["bad+grain"] <= d["bad"] * 1.05


def test_t2b_grain_is_not_detail_synthetic(synth_result):
    """The original bug: grain made a bad copy look 4× more detailed. Must stay far below that."""
    d, _ = synth_result
    assert d["bad+grain"] <= d["bad"] * 1.25


def test_t3_bad_with_grain_does_not_win_synthetic(synth_result):
    _, s = synth_result
    assert s["bad+grain"] < s["good"]


def test_t4_grain_costs_good_little_detail_synthetic(synth_result):
    d, _ = synth_result
    assert d["good+grain"] >= d["good"] * 0.85


# ------------------------------------------------------------------ T5
def test_t5_blur_has_less_detail(synth):
    good, _ = synth
    sc, _ = run_score({"good": good, "blur": [[blur3(f) for f in pair] for pair in good]})
    assert sc["blur"]["detail_rel"] < 0.9 * sc["good"]["detail_rel"], sc


def test_t5_lower_resolution_has_less_detail(job, ffmpeg, media, synth):
    good, _ = synth
    small = frames_of(job, ffmpeg, media / "small.mp4", (640, 360))
    sc, _ = run_score({"good": good, "small": small})
    assert sc["small"]["detail_rel"] < 0.9 * sc["good"]["detail_rel"], sc


def test_noise_reading_follows_added_noise(synth):
    """The grain / noise meter (shown, not scored) must still rise with real added noise."""
    good, _ = synth
    _, pooled = run_score({"a": good, "b": noisy(good, GRAIN)})
    assert pooled["b"]["noise"] > pooled["a"]["noise"] + 2.0, pooled


# ------------------------------------------------------------------ T1–T5 on real footage (optional)
real = pytest.mark.skipif(not REAL, reason="set VC_REAL_CLIP_DIR to run on real footage")
each_clip = pytest.mark.parametrize("d", _real_dirs(), ids=lambda p: p.name)


@real
@each_clip
def test_real_t1_good_beats_bad(job, ffmpeg, d):
    _, (_, s) = real_result(job, ffmpeg, d)
    assert s["good"] > s["bad"]


@real
@each_clip
def test_real_t2_grain_adds_little_detail(job, ffmpeg, d):
    _, (dd, _) = real_result(job, ffmpeg, d)
    assert dd["bad+grain"] <= dd["bad"] * 1.05


@real
@each_clip
def test_real_t3_bad_with_grain_does_not_win(job, ffmpeg, d):
    _, (_, s) = real_result(job, ffmpeg, d)
    assert s["bad+grain"] < s["good"]


@real
@each_clip
def test_real_t4_grain_costs_good_little_detail(job, ffmpeg, d):
    _, (dd, _) = real_result(job, ffmpeg, d)
    assert dd["good+grain"] >= dd["good"] * 0.85


@real
@each_clip
def test_real_t5_half_resolution_has_less_detail(job, ffmpeg, d):
    if not (d / "small.mkv").is_file():
        pytest.skip("no small.mkv")
    good, _ = real_result(job, ffmpeg, d)
    small = frames_of(job, ffmpeg, d / "small.mkv", (960, 540), REAL_TIMES)
    sc, _ = run_score({"good": good, "small": small})
    assert sc["small"]["detail_rel"] < 0.9 * sc["good"]["detail_rel"], sc
