"""Banding and compression damage (Ali, 2026-12-19: "banding and compression artifacts are the most annoying, and they
are always bad"). Up to 2.5 the score only saw the sharp squares of MPEG-2 and MPEG-4, and lost banding under the
lightest grain. Here every codec of today must be caught, and nothing that is not damage may be charged."""
import itertools
import subprocess
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pytest

from test_score_fair import judge, scenery, still
from vidvsvid import damage, quality

W, H, N = 1920, 1080, 16
CHARGED = 1.0                    # percent of the picture: below this, nothing is said and no points are lost


def scene(w=W, h=H, left=0.0):
    """A smooth sky over a landscape, with finer shades than 8 bits have."""
    y, x = np.mgrid[0:h, 0:w].astype(np.float64)
    x += left
    sky = 70 + y * 40 / h + x * 18 / W + 8 * np.sin(x / 310) * np.cos(y / 260)
    land = np.clip((y - 620 - 60 * np.sin(x / 200)) / 6, 0, 1)
    return sky * (1 - land) + scenery(w, h, 5) * land


@pytest.fixture(scope="module")
def film():
    return scene()


def grain(y, sigma, seed=1):
    return y + np.random.default_rng(seed).normal(0, sigma, y.shape)


def coarse_grain(y, sigma=2.5, size=.9):
    """Grain as a codec leaves it: softer than plain noise."""
    n = np.random.default_rng(3).normal(0, sigma, y.shape)
    return np.fft.irfft2(np.fft.rfft2(n) * np.exp(-2 * (np.pi * size) ** 2 * (np.fft.fftfreq(y.shape[0])[:, None] ** 2
                                                                           + np.fft.rfftfreq(y.shape[1]) ** 2)), s=y.shape)


def blurred(y, k=5):
    for _ in range(3):
        y = damage._box(y.astype(np.float32), k)
    return y


def charged(a, b):
    """Percent of the picture charged to a and to b."""
    return damage.moment({0: np.clip(a, 0, 255).astype(np.float32), 1: np.clip(b, 0, 255).astype(np.float32)})[0, 1]


# ------------------------------------------------------------------ too few shades
BANDED = {"every third shade": (lambda y: np.floor(y / 3) * 3 + 1, 10), "every fourth": (lambda y: np.floor(y / 4) * 4 + 1.5, 10),
          "with light grain on top": (lambda y: np.round(grain(np.floor(y / 4) * 4 + 1.5, 1)), 5),
          "with coarse grain on top": (lambda y: np.floor(y / 4) * 4 + 1.5 + coarse_grain(y), 2),
          "with strong grain on top": (lambda y: np.round(grain(np.floor(y / 4) * 4 + 1.5, 3)), 3)}


@pytest.mark.parametrize("how", BANDED)
def test_banding_is_found_even_under_grain(film, how):
    band, least = BANDED[how]
    good, bad = charged(np.round(film), band(film))
    assert bad > least and bad > 2 * good, (good, bad)


def test_what_is_laid_over_banding_is_no_cure(film):
    banded = np.floor(film / 4) * 4 + 1.5
    assert max(charged(banded, np.round(grain(banded, 1)))) < CHARGED < charged(film, banded)[1]


# ------------------------------------------------------------------ nothing wrong with these
FINE = {"plain 8 bits": np.round, "dither": lambda y: np.floor(y + np.random.default_rng(2).random(y.shape)),
        "grain": lambda y: np.round(grain(y, 2.5)), "coarse grain": lambda y: np.round(y + coarse_grain(y)),
        "contrast": lambda y: np.round((y - 110) * 1.15 + 110),
        "darker": lambda y: np.round(y - 9), "soft": lambda y: np.round(blurred(y)),
        "sharper": lambda y: np.round(y + (y - blurred(y, 3))),
        "a fade one frame late": lambda y: np.round(y - 1.5)}


@pytest.mark.parametrize("how", FINE)
def test_no_honest_copy_is_charged(film, how):
    for other in (film, np.round(film)):
        assert max(charged(other, FINE[how](film))) < CHARGED, how


def test_a_copy_that_sits_elsewhere_is_not_charged():
    y, x = np.mgrid[0:H + 40, 0:W + 60]                    # soft clouds: each place looks banded next to another one
    wide = np.round(110 + 30 * np.sin(x / 170 + np.sin(y / 130)) * np.cos(y / 150) + 14 * np.sin(x / 61) * np.sin(y / 73 + 1))
    here, there = wide[:H, :W], wide[24:24 + H, 40:40 + W]
    assert max(charged(here, there)) < .1
    assert charged(here, np.floor(there / 4) * 4 + 1.5)[1] > 10


def test_a_copy_cropped_a_little_and_enlarged_again_is_not_charged():
    """Its picture drifts away from the other one towards the corners."""
    y, x = np.mgrid[0:H, 0:W].astype(float)

    def picture(y, x):
        return 110 + 30 * np.sin(x / 170 + np.sin(y / 130)) * np.cos(y / 150) + 14 * np.sin(x / 61) * np.sin(y / 73 + 1)
    good, cropped = np.round(picture(y, x)), np.round(picture(7 + y * 1066 / 1080, 11 + x * 1898 / 1920))
    assert max(charged(good, cropped)) < .3
    assert charged(good, np.floor(cropped / 4) * 4 + 1.5)[1] > 10 and charged(np.floor(good / 4) * 4 + 1.5, cropped)[0] > 10


def test_subtitles_and_a_logo_in_one_copy_only_are_not_banding(film):
    good, titled = np.round(film), np.round(film)
    for x in range(600, 1300, 34):
        titled[250:290, x:x + 5] = titled[250:255, x:x + 20] = 235          # letters over the sky
    titled[60:120, 1700:1800] = 160
    assert max(charged(good, titled)) < .3
    assert charged(good, np.where(titled > 150, titled, np.floor(film / 4) * 4 + 1.5))[1] > 8


def test_flat_on_purpose_is_not_banding():
    """Drawn pictures: flat colours, and panels two shades apart. Their grainy or soft copies are not better."""
    rng, (y, x) = np.random.default_rng(4), np.mgrid[0:H, 0:W]
    drawn = np.full((H, W), 90.0)
    for _ in range(40):
        a, b, r = rng.integers(0, W), rng.integers(0, H), rng.integers(60, 260)
        drawn[(x - a) ** 2 + (y - b) ** 2 < r * r] = rng.integers(40, 200)
    panels = 80.0 + ((x // 120 + y // 120) % 2) * 2
    for flat in (drawn, panels):
        for copy in (np.round(grain(flat, 1)), np.round(blurred(flat))):
            assert max(charged(flat, copy)) < CHARGED


def test_more_contrast_on_8_bits_is_at_most_a_small_fault(film):
    """It leaves gaps between the shades. Next to its own source nothing is wrong, next to a 10-bit master a little is."""
    source = np.round(film)
    copy = np.round((source - 110) * 1.2 + 110)
    assert max(charged(source, copy)) < CHARGED
    good, bad = charged(np.round(film * 4) / 4, copy)
    assert good < .1 and bad * quality.FLATS - quality.UNSURE < quality.SURE


def test_black_that_was_cut_off_is_not_banding(film):
    assert max(charged(np.round(film - 90), np.round((film - 90) * 1.2 - 8))) < CHARGED


# ------------------------------------------------------------------ found in the review of 2026-12-19
Y, X = np.mgrid[0:360, 0:640].astype(np.float64)


def sky(slope, step=0.0, start=40):
    """A plain slope in steps of so many shades (0: none) over a landscape."""
    y, s = scenery(640, 360, 5), start + slope * X
    y[:200] = (np.floor(s / step) * step + step / 2 if step else s)[:200]
    return y


@pytest.mark.parametrize("slope", [.1, .2, .4])
def test_of_two_banded_copies_the_worse_one_is_charged_more(slope):
    for mild, strong in ((4, 16), (4, 8)) if slope < .4 else ((4, 16),):
        a, b = charged(sky(slope, mild), sky(slope, strong))
        assert b > a + (2 if slope > .1 else 0), (mild, strong, a, b)
    assert charged(sky(slope), sky(slope, 16))[1] > 5          # (steps so tall that they look like real edges)


def test_a_picture_a_few_lines_shorter_can_be_judged_either_way_round():
    good, bad = sky(.3).astype(np.float32), sky(.3, 4).astype(np.float32)[:358]
    there, back = damage.moment({0: good, 1: bad})[0, 1], damage.moment({0: bad, 1: good})[0, 1]
    assert there[1] > 10 and there[0] < CHARGED and there == pytest.approx(back[::-1])


def test_a_third_version_changes_nothing_between_the_first_two():
    good, bad = sky(.3).astype(np.float32), sky(.3, 4).astype(np.float32)
    small = damage._small(good, 180, 320)
    assert damage.moment({0: good, 1: bad, 2: small})[0, 1] == damage.moment({0: good, 1: bad})[0, 1]


def test_a_blurred_drawing_does_not_make_the_drawing_look_banded():
    drawn = np.where((X // 29 + Y // 29) % 2, 95.0, 90.0)
    for k, most in ((3, .1), (5, 1.5), (7, 3)):                # (a 7-pixel blur of so small a picture is a strong one)
        assert charged(drawn, damage._box(drawn.astype(np.float32), k))[0] < most, k


@pytest.mark.parametrize("slope", [.02, .055, .15])
def test_8_bits_as_videos_store_them_are_no_banding_next_to_10(slope):
    def stored(bits):
        n = 2 ** (bits - 8)
        return (np.round(((40 + slope * X) * 219 / 255 + 16) * n) / n - 16) * 255 / 219
    assert max(charged(stored(10), stored(8))) * quality.FLATS < quality.SAME_WITHIN + quality.UNSURE


def test_tiny_pictures_and_a_single_version_are_left_alone():
    tiny = sky(.3, 4)[:24, :32].astype(np.float32)
    assert damage.moment({0: tiny}) == {} and damage.moment({0: tiny, 1: tiny}) == {(0, 1): (0.0, 0.0)}
    tall = [sky(.3, s)[:200, :100].astype(np.float32) for s in (0, 4)]
    assert damage.moment(dict(enumerate(tall)))[0, 1][1] > 5


# ------------------------------------------------------------------ real encodes
CODECS = {"good": ["libx264", "-crf", "17"], "h264": ["libx264", "-crf", "38"],
          "hevc": ["libx265", "-preset", "fast", "-x265-params", "log-level=none:crf=40"],
          "av1": ["libsvtav1", "-preset", "8", "-crf", "60"],
          "vp9": ["libvpx-vp9", "-crf", "52", "-b:v", "0", "-cpu-used", "5", "-deadline", "realtime"],
          "mpeg2": ["mpeg2video", "-q:v", "24"], "soft": ["libx264", "-crf", "17", "-vf", "gblur=sigma=1.2"]}


@pytest.fixture(scope="module")
def encoded(tmp_path_factory, ffmpeg):
    """{codec: a frame} of a slow camera move."""
    folder = tmp_path_factory.mktemp("codecs")
    wide = scene(W + 3 * N)
    raw = b"".join(((wide[:, 3 * k:3 * k + W] * 219 / 255 + 16) * 256).astype("<u2").tobytes() for k in range(N))
    subprocess.run([ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray16le", "-s", f"{W}x{H}", "-r", "24", "-i", "-",
                    "-vf", "format=yuv420p10le", "-c:v", "libx265", "-x265-params", "log-level=none:lossless=1", "-preset",
                    "ultrafast", str(folder / "master.mkv")], input=raw, check=True)

    def frame(path):
        got = subprocess.run([ffmpeg, "-v", "error", "-i", str(path), "-vf", "select='eq(n,10)',format=gray16le", "-frames:v",
                              "1", "-f", "rawvideo", "-"], check=True, capture_output=True).stdout
        return np.frombuffer(got, np.uint16).reshape(H, W).astype(np.float32) / 257

    def one(name):
        out = folder / f"{name}.mkv"
        subprocess.run([ffmpeg, "-v", "error", "-i", str(folder / "master.mkv"), "-c:v", *CODECS[name], "-pix_fmt", "yuv420p",
                        str(out)], check=True)
        return frame(out)
    raw = b"".join(((np.clip(grain(wide[:, 3 * k:3 * k + W], 4, k), 0, 255) * 219 / 255 + 16) * 256).astype("<u2").tobytes()
                   for k in range(N))
    subprocess.run([ffmpeg, "-v", "error", "-f", "rawvideo", "-pix_fmt", "gray16le", "-s", f"{W}x{H}", "-r", "24", "-i", "-",
                    "-c:v", "libx264", "-crf", "22", "-pix_fmt", "yuv420p", str(folder / "grain.mkv")], input=raw, check=True)
    with ThreadPoolExecutor(3) as pool:
        return dict(zip([*CODECS, "grain"], [*pool.map(one, CODECS), frame(folder / "grain.mkv")]))


@pytest.mark.parametrize("codec", ["h264", "hevc", "av1", "vp9"])
def test_every_codec_of_today_is_caught_squeezing_too_hard(encoded, monkeypatch, codec):
    for other in ("good", "soft"):                           # a soft picture is better than a broken one
        good, bad = charged(encoded[other], encoded[codec])
        assert bad > {"h264": 2, "hevc": 2, "av1": 1, "vp9": .5}[codec] and good < .05, (other, good, bad)
    # (on so clean a picture VP9's blotches are too faint for the banding row alone; what counts is who wins)
    res = judge(monkeypatch, [still(encoded["good"]), still(encoded[codec])], n=3)
    assert res["scores"][0]["raw"] == 0 and res["scores"][1]["raw"] >= quality.SAME_WITHIN, res["verdict"]


def test_grain_that_went_through_a_codec_is_not_banding_on_the_clean_copy(encoded):
    assert max(charged(encoded["good"], encoded["grain"])) < .5



def test_the_squares_of_old_codecs_are_caught(encoded):
    block = {n: quality.costs(quality.pool_version([quality.problems(encoded[n])], .1))["block"] for n in encoded}
    assert block["mpeg2"] > 8 and max(v for n, v in block.items() if n != "mpeg2") < 1, block
    assert max(charged(encoded["good"], encoded["soft"])) < CHARGED


# ------------------------------------------------------------------ what it costs
# ------------------------------------------------------------------ the whole way to the score
def test_texture_wiped_out_in_pieces_loses_to_an_evenly_soft_copy(monkeypatch):
    sharp = scenery(1280, 720, 5).astype(np.float32)
    soft, gone = damage._box(sharp, 3), damage._box(sharp, 9)
    pieces = np.kron(np.random.default_rng(3).random((45, 80)) < .5, np.ones((16, 16), bool))
    wiped = np.where(pieces, gone, soft)
    res = judge(monkeypatch, [still(soft), still(wiped)], n=12)
    a, b = (res["scores"][i] for i in (0, 1))
    assert res["scores"][0]["raw"] == 0 and b["raw"] >= quality.SURE, res["verdict"]
    assert b["parts"]["block"] > quality.SAME_WITHIN and a["parts"]["block"] < 1, (a["parts"], b["parts"])


@pytest.mark.parametrize("smooth, step", [(20, 16), (20, 8), (60, 8)])
def test_the_edges_of_strong_banding_are_no_detail(monkeypatch, smooth, step):
    good = scenery(640, 360, 5)
    for _ in range(smooth):
        good = (good + sum(np.roll(good, d, ax) for d in (-1, 1) for ax in (0, 1))) / 5
    good = np.round(good)
    res = judge(monkeypatch, [still(good), still(np.floor(good / step) * step + step / 2)], n=6)
    assert res["scores"][0]["raw"] == 0 and res["scores"][1]["raw"] >= quality.SURE, res["verdict"]


def test_drawn_tiles_on_the_grid_of_a_codec_are_not_its_squares(monkeypatch):
    game = scenery(640, 360, 5)
    game[:200] = np.where((X // 16 + Y // 16) % 2, 125, 100)[:200]
    for copy in (damage._box(game.astype(np.float32), 3), np.roll(game, (2, 2), (0, 1))):
        res = judge(monkeypatch, [still(game), still(copy)], n=6)
        assert res["winner"] != 1 and res["scores"][0]["parts"]["block"] < 2, res["verdict"]


def test_a_dark_line_at_the_rim_of_the_film_is_not_banding():
    good = sky(.04)
    smeared = good.copy()
    good[:2] -= 12                                  # kept by the good copy, smeared away in the other
    good[-2:] -= 12
    assert max(charged(good, smeared)) < .3


def test_a_faint_logo_in_one_copy_is_not_banding(monkeypatch):
    plain, marked = sky(.04), sky(.04)
    for x in range(20, 600, 26):
        marked[80:111, x:x + 4] += 20
        marked[80:84, x + 4:x + 12] += 20
    assert max(charged(plain, marked)) < .5


def test_a_smaller_copy_is_less_sharp_but_not_damaged(monkeypatch):
    big = scenery(1280, 720, 5).astype(np.float32)
    res = judge(monkeypatch, [still(big), still(damage._small(big, 360, 640))], n=12)
    assert res["scores"][1]["parts"]["block"] < 1 and res["scores"][1]["parts"]["band"] < 1.5, res["scores"][1]["parts"]


def test_the_sentence_says_what_the_two_look_like_side_by_side():
    """With a third video open: A leads B by 4 points for less banding, while B is a little sharper."""
    m = {"noise": .2, "block": 0.0, "ring": 0.0, "comb": 0.0}
    pair = lambda points, bad=0.0: {"detail": points / quality.DETAIL_POINTS, "edges": 0.0,          # noqa: E731
                                    "flats": (0.0, bad), "patchy": (0.0, 0.0)}
    pairs = {(0, 1): pair(-2.5, 8 / quality.FLATS), (0, 2): pair(25), (1, 2): pair(5)}
    scores = quality.score({0: m, 1: m, 2: m}, pairs)
    said = quality.verdict({0: m, 1: m, 2: m}, scores, "ABC")
    assert said.startswith("A is probably better than B: it has less banding."), said


@pytest.mark.parametrize("order", list(itertools.permutations(range(3))))
def test_three_versions_never_crown_the_one_the_best_beats(order):
    """Master beats Banded clearly, Grainy (it hides most) is level with both: whatever the slots, Banded never wins,
    and no version is first only because it sits in the first slot."""
    m = {"noise": .2, "block": 0.0, "ring": 0.0, "comb": 0.0}
    for leads in ({(0, 1): 24, (0, 2): 0, (2, 1): 3.9}, {(0, 1): 16.3, (0, 2): 0, (2, 1): 2.4}, {(0, 1): 24, (0, 2): 3, (2, 1): -1}):
        pairs = {}
        for (a, b), v in leads.items():
            a, b, v = (a, b, v) if order.index(a) < order.index(b) else (b, a, -v)
            pairs[order.index(a), order.index(b)] = {"detail": v / quality.DETAIL_POINTS, "edges": 0.0}
        scores = quality.score({i: m for i in range(3)}, pairs)
        behind = {who: scores[order.index(who)]["raw"] for who in range(3)}
        assert quality.winner(scores) is None and behind[0] == behind[2] == 0 and behind[1] >= quality.SAME_WITHIN, behind


def test_what_grain_hides_is_a_dash_beside_another_version_too():
    clean = {"noise": .2, "block": 0.0, "ring": 0.0, "comb": 0.0}
    pair = {"detail": 0.0, "edges": 0.0}
    hidden = {**clean, "noise": 4.0, "block": float("nan")}
    parts = quality.score({0: clean, 1: hidden}, {(0, 1): pair})
    assert np.isnan(parts[1]["parts"]["block"]) and parts[0]["parts"]["block"] == 0
    wiped = quality.score({0: clean, 1: hidden}, {(0, 1): {**pair, "patchy": (.6, 1.0)}})
    assert wiped[1]["parts"]["block"] > quality.SURE


def test_points_for_damage():
    none = {"detail": 0.0, "edges": 0.0}
    clean = {"noise": .2, "block": 0.0, "ring": 0.0, "comb": 0.0}

    def lead(**d):
        return quality._pair_points(clean, clean, {**none, **d})
    assert lead(flats=(0.0, 8.0))["band"] > quality.SURE > quality.SAME_WITHIN > lead(flats=(0.2, 1.0))["band"]
    assert lead(flats=(8.0, 0.0))["band"] == -lead(flats=(0.0, 8.0))["band"]
    assert lead(patchy=(.6, 1.0))["block"] > quality.SURE and lead(patchy=(.6, -1.0))["block"] < -quality.SURE
    assert lead(patchy=(.25, 1.0))["block"] == 0 == lead(patchy=(.6, .05))["block"]        # even, or nobody's


def test_the_worst_moments_count():
    assert damage.worst([0.0] * 16 + [6.0] * 8) == 6.0 and damage.worst([]) == 0.0
