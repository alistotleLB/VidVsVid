"""A bad copy must not win the quality score. Each case here won under the 2.4.1 score (the technical review of
2026-12-18): sharpened, more contrast, burned-in subtitles, grain over a poor copy, repeated frames, a 4K master
against its own HD copy on a moving shot, a third video turning the order of the other two around. Real encodes of
made-up moving pictures, measured by the app's own score job."""
import os
import subprocess
from concurrent.futures import ThreadPoolExecutor

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402

from test_audit_window import W, clean, ini, qapp, win  # noqa: E402,F401
from vidvsvid import detail, quality, scoring  # noqa: E402

NAMES = {0: "A", 1: "B", 2: "C"}
WIDE, HIGH, FPS, N = 1280, 720, 24, 60


def scenery(w, h, seed=3):
    """A made-up landscape: rough at every size like a photo, with a few hard-edged things in it."""
    rng = np.random.default_rng(seed)
    fy, fx = np.fft.fftfreq(h)[:, None] * h, np.fft.rfftfreq(w)[None] * w
    r = np.hypot(fx, fy)
    spec = np.fft.rfft2(rng.standard_normal((h, w))) / np.maximum(r, 3) ** 1.15
    f = np.fft.irfft2(spec, s=(h, w))
    f = 120 + 34 * f / f.std()
    for _ in range(14):
        x, y, a, b = (int(rng.integers(0, v)) for v in (w - 130, h - 130, 90, 90))
        f[y:y + 30 + b, x:x + 30 + a] = f[y:y + 30 + b, x:x + 30 + a] * .25 + rng.uniform(20, 190)
    return np.clip(f, 16, 235).astype(np.uint8)


class Clips:
    def __init__(self, folder, ffmpeg):
        self.dir, self.ff, self.sizes = folder, ffmpeg, {}

    def encode(self, name, source, vf="null", crf=14, size=(WIDE, HIGH), fps=FPS):
        out = str(self.dir / f"{name}.mkv")
        subprocess.run([self.ff, "-v", "error", "-y", "-i", str(self.dir / f"{source}.mkv"), "-vf", vf, "-an",
                        "-c:v", "libx264", "-preset", "veryfast", "-threads", "4", "-crf", str(crf), "-pix_fmt",
                        "yuv420p", out], check=True)
        self.sizes[name] = (size, fps)

    def pan(self, name, size, speed, seed=3):
        """A slow camera move over the landscape, `speed` pixels per frame."""
        w, h = size
        big = scenery(w + speed * N + 8, h + 8, seed)
        p = subprocess.Popen([self.ff, "-v", "error", "-y", "-f", "rawvideo", "-pix_fmt", "gray", "-s", f"{w}x{h}",
                              "-r", str(FPS), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "4",
                              "-pix_fmt", "yuv420p", str(self.dir / f"{name}.mkv")], stdin=subprocess.PIPE)
        for k in range(N):
            p.stdin.write(big[4:4 + h, k * speed:k * speed + w].tobytes())
        p.stdin.close()
        assert p.wait() == 0
        self.sizes[name] = (size, FPS)

    def score(self, job, ffprobe, *names, points=4, **extra):
        plan = {}
        for i, n in enumerate(names):
            size, fps = self.sizes[n]
            plan[i] = {"path": str(self.dir / f"{n}.mkv"), "off": 0.0, "fps": float(fps), "crop": None, "size": size,
                       "dur": N / FPS, "packets": None, "gpu": False, **{k: v[i] for k, v in extra.items()}}
        return scoring.score_work(job, self.ff, ffprobe, plan, NAMES, points)


@pytest.fixture(scope="module")
def clips(tmp_path_factory, ffmpeg):
    c = Clips(tmp_path_factory.mktemp("fair"), ffmpeg)
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda a: c.pan(*a), [("master", (WIDE, HIGH), 3), ("other", (WIDE, HIGH), 2, 8), ("uhd", (2560, 1440), 5)]))
        subs = "".join(f"drawbox=x={380 + 44 * k}:y=630:w=26:h=40:color=white:t=fill," for k in range(12)) + "null"
        first = [("good", "master"), ("low", "master", "null", 36), ("sharp", "master", "unsharp=5:5:0.8"),
                 ("contrast", "master", "eq=contrast=1.2"), ("subs", "master", subs),
                 ("lowsubs", "master", subs, 36), ("grain", "master", "noise=c0s=14:c0f=t"),
                 ("half", "master", "scale=640:360", 12, (640, 360)),
                 ("bigger", "master", "scale=640:360,scale=1280:720:flags=neighbor"),
                 ("shifted", "master", "crop=1240:720:0:0,pad=1280:720:40:0"),
                 ("uhdgood", "uhd", "null", 14, (2560, 1440)), ("hd", "uhd", "scale=1280:720", 12)]
        list(pool.map(lambda a: c.encode(*a), first))
        then = [("lowgrain", "low", "noise=c0s=14:c0f=t"), ("lowsharp", "low", "unsharp=5:5:1.2"),
                ("twice", "grain", "fps=48", 14, (WIDE, HIGH), 48)]
        list(pool.map(lambda a: c.encode(*a), then))
    return c


# ------------------------------------------------------------------ a worse copy loses, whatever was done to it
@pytest.mark.parametrize("worse", ["low", "lowsharp", "lowgrain", "lowsubs", "half", "bigger"])
def test_a_worse_copy_loses(clips, job, ffprobe, worse):
    r = clips.score(job, ffprobe, "good", worse)
    assert r["winner"] == 0, (r["verdict"], r["measured"])
    assert r["scores"][0]["score"] > r["scores"][1]["score"]


# ------------------------------------------------------------------ the same picture, only treated: no win
@pytest.mark.parametrize("treated", ["sharp", "contrast", "subs", "grain"])
def test_treating_a_copy_does_not_make_it_win(clips, job, ffprobe, treated):
    for names, i in ((("good", treated), 1), ((treated, "good"), 0)):
        r = clips.score(job, ffprobe, *names)
        assert r["winner"] != i, (r["verdict"], r["measured"])


def test_repeated_frames_are_not_less_grain(clips, job, ffprobe):
    r = clips.score(job, ffprobe, "grain", "twice")
    assert r["winner"] is None, r["verdict"]


def test_a_4k_master_is_not_worse_than_its_hd_copy_on_a_moving_shot(clips, job, ffprobe):
    r = clips.score(job, ffprobe, "uhdgood", "hd")
    assert r["winner"] == 0, (r["verdict"], r["measured"])


# ------------------------------------------------------------------ three versions
def test_a_third_version_does_not_turn_the_order_around(clips, job, ffprobe):
    two = clips.score(job, ffprobe, "good", "low")
    three = clips.score(job, ffprobe, "good", "low", "lowsharp")
    assert two["winner"] == three["winner"] == 0
    s = quality.score({i: {"noise": .1, "block": 0., "band": 0., "ring": 0., "comb": 0., "edges": 0} for i in range(3)},
                      {(0, 1): {"detail": -.05, "edges": 0.}, (0, 2): {"detail": .9, "edges": 0.},
                       (1, 2): {"detail": .3, "edges": 0.}})
    assert quality.winner(s) is None                   # A is ahead only because of C, and B beats A directly


# ------------------------------------------------------------------ no winner where none can be named
def test_different_pictures_have_no_winner(clips, job, ffprobe):
    r = clips.score(job, ffprobe, "good", "other")
    assert r["winner"] is None and r["verdict"].startswith("No winner: ") and "same picture" in r["verdict"]
    assert all(v["score"] != v["score"] for v in r["scores"].values())


def test_hdr_next_to_sdr_has_no_winner(clips, job, ffprobe):
    r = clips.score(job, ffprobe, "good", "low", points=2, hdr=(True, False))
    assert r["winner"] is None and "HDR" in r["verdict"]


def test_a_shifted_copy_is_still_compared(clips, job, ffprobe):
    r = clips.score(job, ffprobe, "good", "shifted")
    assert not r["verdict"].startswith("No winner"), r["measured"]
    assert r["winner"] is None, r["verdict"]


# ------------------------------------------------------------------ the pieces
def test_patches_cover_the_whole_picture_and_upright_ones():
    for w, h in ((1920, 1080), (1080, 1920)):
        seen = np.zeros((h // 8, w // 8), bool)
        for k in range(24):
            for x, y, s in detail.boxes(w, h, k, half=True):
                assert 0 <= x <= w - s and 0 <= y <= h - s
                seen[y // 8:(y + s) // 8, x // 8:(x + s) // 8] = True
        assert seen.mean() > .9


def test_a_smooth_slope_is_not_called_banding_but_wide_steps_are():
    x = np.linspace(60, 90, 640)[None].repeat(360, 0).astype(np.float32)
    fine = quality.problems(np.round(x * 4) / 4)
    wide = quality.problems(np.round(x / 3) * 3)
    a, b = (sum(v[0] for v in p["stripes"]) / max(1, sum(v[1] for v in p["stripes"])) for p in (fine, wide))
    assert a < .25 and b > .6


def test_heavy_grain_gives_no_reading_instead_of_a_clean_one():
    f = np.full((360, 640), 120, np.float32)
    m = quality.pool_version([quality.problems(f)], noise=6.0)
    assert m["block"] != m["block"] and m["ring"] != m["ring"]


def test_the_last_one_is_named_only_when_it_is_clearly_last():
    part = {"detail": 0., "block": 0., "band": 0., "ring": 0.}
    s = {i: {"score": v, "detail_rel": 1., "parts": part} for i, v in {0: 90., 1: 70., 2: 69.5}.items()}
    assert "comes last" not in quality.verdict({i: {"noise": .1} for i in s}, s, NAMES)


# ------------------------------------------------------------------ a score never outlives what it was made from
def test_a_score_goes_when_an_offset_changes(win):
    from test_devibify_widgets import score_result
    win.score_view.set_result({**score_result({0: 90.0, 1: 80.0}, 0), "winner": 0})
    win._score_stale()
    assert win.score_view.res is None and "Press Score videos" in win.score_status.text()


def test_a_running_score_stops_when_an_offset_changes(W, win):
    from test_audit_window import running_job
    running_job(win, "score")
    win._score_stale()
    assert "score" not in win.active_jobs and not win.score_view.running


def test_no_fair_score_shows_a_dash_and_no_winner(qapp, monkeypatch):
    from PySide6.QtGui import QPainter
    from test_devibify_widgets import score_result
    from vidvsvid import widgets
    said = []

    class Recording(QPainter):
        def drawText(self, *a):
            said.extend(x for x in a if isinstance(x, str))
            return super().drawText(*a)
    monkeypatch.setattr(widgets, "QPainter", Recording)
    v = widgets.ScoreView()
    v.resize(420, 100)
    res = score_result({0: float("nan"), 1: float("nan")}, 0)
    v.set_result({**res, "winner": None, "verdict": "No winner: A and B don't show the same picture."})
    v.grab()
    assert said.count("—") >= 2 and "nan" not in said


# ------------------------------------------------------------------ pictures made in memory, through the whole score job
def judge(monkeypatch, versions, fps=24.0, n=24, **plan):
    """versions: one function per version, frame number -> picture (luma 0..255). The score job's result."""
    from vidvsvid import jobs
    fs = list(versions)
    rate = fps if isinstance(fps, (list, tuple)) else [fps] * len(fs)

    def sample(_job, _ff, path, t, f, _crop, _size, near, _gpu=False, _shape=None, later=0, stream=None):
        k = int(round(t * f))
        return [np.clip(fs[int(path)](k + d), 0, 255).astype(np.float32) for d in [*range(near), later]], None
    monkeypatch.setattr(jobs, "sample_luma", sample)
    monkeypatch.setattr(scoring, "file_stamp", lambda p: None)
    todo = {}
    for i, f in enumerate(fs):
        h, w = f(0).shape
        todo[i] = {"path": str(i), "off": 0.0, "fps": rate[i], "crop": None, "size": (w, h), "dur": 20.0, "packets": None,
                   "gpu": False, **{k: v[i] for k, v in plan.items()}}
    return scoring.score_work(jobs.Job(None), "ffmpeg", None, todo, NAMES, n)


def still(y):
    return lambda k: y


def grainy(f, sigma, every=1):
    """Fresh grain in every `every`-th frame; the frames between repeat it."""
    return lambda k: f(k) + np.random.default_rng(k // every).normal(0, sigma, f(k).shape)


@pytest.fixture(scope="module")
def land():
    return scenery(640, 360)


@pytest.fixture(scope="module")
def graphic():
    """Flat shapes whose edges swing a little, as many real graphics' do."""
    y = np.full((360, 640), 70.0)
    for i in range(6):
        for j in range(9):
            y[20 + 56 * i:54 + 56 * i, 18 + 69 * j:56 + 69 * j] = 130 + 12 * ((i + j) % 5)
    blur = lambda a: sum(np.roll(a, d, ax) for d in (-1, 0, 1) for ax in (0, 1)) / 6     # noqa: E731
    soft = blur(y)
    return soft + .55 * (soft - blur(blur(soft)))


@pytest.mark.parametrize("wide", (1600, 960, 1280, 1920))
def test_an_enlarged_copy_never_beats_its_original(monkeypatch, land, wide):
    tall = wide * 9 // 16
    big = land[np.arange(tall) * 360 // tall][:, np.arange(wide) * 640 // wide]
    r = judge(monkeypatch, [still(land), still(big)])
    assert r["winner"] != 1, r["verdict"]


def test_a_natural_picture_is_not_taken_for_an_enlarged_one(land, graphic):
    assert detail.repeated_pixels(land)[0] == 1 and detail.repeated_pixels(graphic)[0] == 1
    assert detail.repeated_pixels(scenery(1280, 720, 8))[0] == 1


@pytest.mark.parametrize("times", (3, 6))
def test_repeated_grainy_frames_do_not_win(monkeypatch, land, times):
    slow = 24 / times
    r = judge(monkeypatch, [grainy(still(land), 12), grainy(still(land), 12, times)], fps=[slow, 24.0])
    assert r["winner"] is None, r["verdict"]


def test_subtitles_do_not_win_on_ringing(monkeypatch, graphic):
    subs = graphic.copy()
    for x in range(120, 520, 12):
        subs[318:336, x:x + 5] = 235
    r = judge(monkeypatch, [still(graphic), still(subs)])
    assert r["winner"] is None, r["verdict"]


def test_contrast_that_cuts_halos_off_does_not_win(monkeypatch, graphic):
    r = judge(monkeypatch, [still(graphic), still(np.clip((graphic - 110) * 1.9 + 110, 16, 235))])
    assert r["winner"] != 1, r["verdict"]


def blocky_sky(land, steps=2.2):
    y = land.copy()
    sky = np.add.outer(np.linspace(150, 170, 22), np.random.default_rng(5).normal(0, steps, 80)).repeat(8, 0).repeat(8, 1)
    y[:176] = sky[:176, :640]
    return y


def test_light_grain_does_not_hide_blocks(monkeypatch, land):
    bad = blocky_sky(land)
    r = judge(monkeypatch, [still(bad), grainy(still(bad), 1.5)])
    assert r["winner"] != 1, r["verdict"]


def test_a_blank_video_never_wins(monkeypatch):
    slope = np.tile(np.arange(640) // 8 + 60.0, (360, 1))
    r = judge(monkeypatch, [still(slope), still(np.full((360, 640), 100.0))])
    assert r["winner"] is None and r["verdict"].startswith("No winner"), r["verdict"]
    assert quality.costs(quality.pool_version([quality.problems(slope)]))["block"] == 0      # a plain 8-bit slope


def test_a_third_video_does_not_turn_the_other_two_around():
    m = {"noise": 0.2, "block": 0.0, "band": 0.0, "ring": float("nan"), "comb": 0.0}
    pair = lambda points: {"detail": points / quality.DETAIL_POINTS, "edges": 0.0}      # noqa: E731
    pairs = {(0, 1): pair(4), (0, 2): pair(-30), (1, 2): pair(-10)}
    sc = quality.score({0: m, 1: m, 2: m}, pairs)
    assert quality.winner(sc) == 2 and sc[0]["raw"] <= sc[1]["raw"]
    assert "A comes last" not in quality.verdict({0: m, 1: m, 2: m}, sc, NAMES)


@pytest.mark.parametrize("sizes", (((96, 54), (102, 58)), ((160, 90), (320, 180)), ((320, 180), (1280, 720))))
def test_very_small_pictures_can_be_scored(monkeypatch, sizes):
    (w, h), (w2, h2) = sizes
    full = scenery(1280, 720)
    one, two = (full[np.arange(b) * 720 // b][:, np.arange(a) * 1280 // a] for a, b in ((w, h), (w2, h2)))
    assert judge(monkeypatch, [still(one), still(two)], n=6)["verdict"]


def test_a_position_set_in_tune_is_used(monkeypatch):
    wide = scenery(1280, 720, 4)
    a, b = wide[:360, :640], wide[:360, 180:820]             # b shows what is 180 pixels further right
    r = judge(monkeypatch, [still(a), still(b)], at=[(0.0, 0.0), (180 / 640, 0.0)])
    assert r["winner"] is None and not r["verdict"].startswith("No winner"), (r["verdict"], r["measured"])


def test_what_cannot_be_measured_is_no_praise():
    m = {"noise": 0.2, "block": 0.6, "band": 0.0, "ring": float("nan"), "comb": 0.0}
    grain = {**m, "noise": 6.0, "block": float("nan")}
    pooled = {0: grain, 1: m}
    sc = quality.score(pooled, {(0, 1): {"detail": .2, "edges": 0.0}})
    assert quality.winner(sc) == 0 and "fewer" not in quality.verdict(pooled, sc, NAMES)


def test_failures_say_what_happened(monkeypatch, land):
    from vidvsvid import jobs
    with pytest.raises(RuntimeError, match="too short"):
        judge(monkeypatch, [still(land), still(land)], dur=[0.15, 0.15])
    with pytest.raises(RuntimeError, match="no part in common"):
        judge(monkeypatch, [still(land), still(land)], dur=[5.0, 5.0], off=[0.0, 100.0])
    real = scoring.score_work

    def slow(*a):
        monkeypatch.setattr(jobs, "sample_luma", lambda *x, **kw: ([], "FFmpeg took too long"))
        return real(*a)
    monkeypatch.setattr(scoring, "score_work", slow)
    with pytest.raises(RuntimeError, match="too long to read"):
        judge(monkeypatch, [still(land), still(land)])


@pytest.mark.parametrize("seed", (3, 11))
def test_a_smoothly_enlarged_copy_does_not_beat_its_original(monkeypatch, seed):
    """It may lose: this way of enlarging adds a little ringing at hard edges."""
    small = scenery(960, 540, seed)
    F = np.fft.fftshift(np.fft.fft2(small))
    big = np.fft.ifft2(np.fft.ifftshift(np.pad(F, ((270, 270), (480, 480))))).real * 4
    r = judge(monkeypatch, [still(small), still(big)])
    assert r["winner"] != 1, (r["verdict"], r["measured"])


def enlarged(y, n):
    """y smoothly enlarged n times (no detail added)."""
    h, w = y.shape
    F = np.pad(np.fft.fftshift(np.fft.fft2(y)), ((h * (n - 1) // 2,) * 2, (w * (n - 1) // 2,) * 2))
    return np.fft.ifft2(np.fft.ifftshift(F)).real * n * n


def sharpened(y, r=3, amount=1.5):
    soft = sum(np.roll(y, (dy, dx), (0, 1)) for dy in range(-r, r + 1) for dx in range(-r, r + 1)) / (2 * r + 1) ** 2
    return y + amount * (y - soft)


@pytest.mark.parametrize("seed", (3, 11))
def test_a_sharpened_enlargement_does_not_beat_its_original(monkeypatch, seed):
    small = scenery(960, 540, seed)
    r = judge(monkeypatch, [grainy(still(small), 1), grainy(still(sharpened(enlarged(small, 2))), 1)])
    assert r["winner"] != 1, (r["verdict"], r["measured"])


def test_next_to_nothing_to_see_names_no_winner():
    faint = {"f": -.4, "t": -.2, "c": .4, "p": (.1, .15), "real": 1., "fall": (.3, .3)}
    rows = [{**faint, "w": w} for w in (.25, .15, .08, .04, .03, .02, 0., 0.)]
    sure = [np.ones(detail.N_BANDS)] * 2
    assert abs(detail._sum_up(rows, sure)["detail"]) * quality.DETAIL_POINTS < 1.5
    clear = [{**r, "w": min(1, 4 * r["w"])} for r in rows]
    assert detail._sum_up(clear, sure)["detail"] * quality.DETAIL_POINTS < -1.5


def bands(f, t, c, w, p):
    return [{"f": f[i], "t": t[i], "c": c[i], "w": w[i], "real": 1., "p": p[i],
             "fall": tuple(.5 * np.log2(x / y) for x, y in zip(p[max(0, i - 1)], p[i]))} for i in range(len(f))]


def test_the_trace_strong_sharpening_leaves_is_no_detail():
    """As measured on a 1600-pixel clip (a) next to its sharpened 3200-pixel enlargement (b)."""
    rows = bands((-.11, -.21, -.38, -.57, -.61, -.44, -1.01, -1.05), (.01, .02, .05, .08, .08, -.04, -.04, -.04),
                 (1., 1., .99, .95, .83, .52, 0., 0.), (.61, .51, .41, .34, .32, .28, .23, .20),
                 ((6.9, 8.), (3.4, 4.6), (1.6, 2.7), (.7, 1.5), (.4, .9), (.2, .4), (.04, .2), (.03, .15)))
    r = detail._sum_up(rows, [np.ones(8)] * 2)
    assert r["edges"] < -.15 and -r["detail"] * quality.DETAIL_POINTS < 1.5, r


def test_a_copy_compressed_too_hard_still_loses():
    """As measured on a film clip (a) next to a copy with far too few bits (b): there the fine texture went too."""
    rows = bands((.16, .28, .49, .54, .46, -.21, -.10), (.07, .17, .17, .22, .09, -.03, .04),
                 (1., 1., 1., .73, .29, .10, 0.), (.76, .69, .61, .47, .29, .15, .02),
                 ((15.8, 7.4), (9., 3.8), (4.5, 1.7), (1.6, .5), (.3, .2), (.1, .1), (.02, .03)))
    r = detail._sum_up(rows + [{**rows[-1], "w": 0.}], [np.ones(8)] * 2)
    assert r["edges"] > .15 and r["detail"] * quality.DETAIL_POINTS >= 2, r
