"""What is wrong with a picture (blocks, banding, halos, interlacing lines, grain), and the score and verdict made
from that and from detail.py's "which one holds more detail".

The score is relative: it ranks the versions that are open together. Each pair is compared directly, so a third
version can never turn the order of the other two around; where the evidence is too thin or pulls both ways, the
versions tie. 100 stands for "nothing better here and no visible problems"."""
import math

import numpy as np

from . import detail
from .analysis import IMMERKAER_SCALE, immerkaer

NAN = float("nan")


# ------------------------------------------------------------------ small image helpers
def _box(a, k):
    """Mean over k x k windows, same size output (edges use the valid part)."""
    pad = k // 2
    p = np.pad(a, pad, mode="edge")
    c = np.cumsum(np.cumsum(p, axis=0, dtype=np.float64), axis=1, dtype=np.float64)
    c = np.pad(c, ((1, 0), (1, 0)))
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return (s / (k * k))[:a.shape[0], :a.shape[1]]


def _local_std(a, k):
    m = _box(a, k)
    v = _box(a * a, k) - m * m
    return np.sqrt(np.maximum(v, 0))


# ------------------------------------------------------------------ problems in one frame
GRID = 8                         # codecs work in squares whose sides are a multiple of 8 pixels
HIDDEN_BY_GRAIN = 2.5            # grain (sigma) above which blocks and halos can't be measured
FINEST = 1.2                     # the finest step 8 bits have: 1, or 255/219 in a picture that uses 16 to 235
DRAWN = 12.0                     # a step this high in a calm place was drawn there: the tiles of a game, a chart
SQUARE = 48                      # false lines are looked for in squares of this many pixels
ROUGHER = 2.25, 200              # how rough and how strong they are at least: pure noise has 2.1, a filmed picture about 1
WILD = 1.9, 800                  # the same for lines far stronger than any grain (sigma 25 and up)
PATTERN = 2.7, .35               # rougher than this, or repeating itself better: a fine pattern, not false lines
CALM = .5, 600                   # contrast a calm place has at most: that part of the lines' strength, and this much
CELLS = 40                       # contrast is noted in this many cells along the picture's long side


def _grid_steps(y, at):
    """Steps in calm areas on the codec's grid: (how much higher they are than next to it, pixels looked at), for
    the grid starting at column `at`."""
    e = np.abs(np.diff(y, axis=1))
    near = (e[:, 1:-3] + e[:, 3:-1] + e[:, :-4] + e[:, 4:]) / 4
    calm = near < 4
    calm &= (near > .15) | (e[:, 2:-2] > FINEST) | (e[:, 2:-2] < .15)  # (a plain slope in 8 bits is made of such steps)
    drawn = np.pad(e[:, 2:-2] - near >= DRAWN, ((0, 0), (2, 2)))
    calm &= ~(drawn[:, 2:-2] | drawn[:, 1:-3] | drawn[:, 3:-1] | drawn[:, :-4] | drawn[:, 4:])
    s = np.clip(e[:, 2:-2] - near, -3, 3) * calm            # (a high step on the grid counts for little)
    n = s.shape[1] // GRID * GRID
    num = s[:, :n].reshape(len(s), -1, GRID).sum((0, 1))
    den = calm[:, :n].reshape(len(s), -1, GRID).sum((0, 1))
    return np.roll(num, -(at - 3) % GRID), np.roll(den, -(at - 3) % GRID)


def _halos(y):
    """How far the picture swings past both sides of clean, lone edges, as a part of their height."""
    u = max(.5, max(y.shape) / 1920)                          # the same part of the picture at every size
    r3, r5, r13 = (max(1, int(round(v * u))) for v in (3, 5, 13))
    out = []
    for a in (y, y.T):
        step = np.zeros_like(a)
        step[:, r3:-r3] = np.abs(a[:, 2 * r3:] - a[:, :-2 * r3])
        peak = (step > 24) & (step >= np.roll(step, 1, 1)) & (step >= np.roll(step, -1, 1))
        peak[:, :r13 + 2] = peak[:, -r13 - 2:] = False
        ys, xs = np.nonzero(peak)
        if len(ys) > 6000:
            keep = np.linspace(0, len(ys) - 1, 6000).astype(int)
            ys, xs = ys[keep], xs[keep]
        if not len(ys):
            continue
        p = a[ys[:, None], xs[:, None] + np.arange(-r13, r13 + 1)]
        left, right = p[:, :r13 - r5 - 1], p[:, r13 + r5 + 2:]
        ml, mr = left.mean(1), right.mean(1)
        high = np.abs(mr - ml)
        calm = (left.std(1) < .06 * high + .5) & (right.std(1) < .06 * high + .5) & (high > 20)
        if not calm.any():
            continue
        q = (p[calm] - ml[calm, None]) / (mr - ml)[calm, None]          # 0 -> 1 across the edge
        before, after = q[:, r13 - r5 - 1:r13], q[:, r13 + 1:r13 + r5 + 2]
        out.append(.5 * (np.maximum(0, -before.min(1)) + np.maximum(0, after.max(1) - 1)))
    return np.concatenate(out) if out else np.zeros(0)


def _combing(y):
    """Interlacing lines per 1000 pixels: every second line belongs to another moment. Fine texture that is as
    strong sideways does not count."""
    def lines(v):
        n = (len(v) - 3) // 2
        a, b, c, d = v[:2 * n:2], v[1:2 * n + 1:2], v[2:2 * n + 2:2], v[3:2 * n + 3:2]
        return float(np.mean(((b - a) * (b - c) > 60) & ((c - b) * (c - d) > 60) &
                             (np.abs(a - c) < 8) & (np.abs(b - d) < 8))) * 1000
    return max(0.0, lines(y) - 4 * lines(y.T))


def _rough_squares(y):
    """Squares that are rougher from pixel to pixel than even pure noise. No filmed picture is, and neither is its grain:
    it is what a sharpening filter at full strength does, which turns every faint step between two shades into a pair of
    strong lines. Fine patterns that belong to the picture (dither, a mesh, an LED wall) are as rough but regular: they
    don't count. One row per square: (how strong, then nine places in it as rows * CELLS + columns of _contrast)."""
    def stick_out(a):                                        # how far each pixel is from the mean of its four neighbours
        return a[1:-1, 1:-1] - (a[:-2, 1:-1] + a[2:, 1:-1] + a[1:-1, :-2] + a[1:-1, 2:]) / 4
    once = stick_out(y)
    twice = stick_out(once)
    once = once[1:-1, 1:-1]
    r, c = (v // SQUARE for v in once.shape)
    if not r or not c:
        return 0, np.zeros((0, 10))
    once, twice = (v[:r * SQUARE, :c * SQUARE].reshape(r, SQUARE, c, SQUARE) for v in (once, twice))
    power, again = ((v ** 2).mean((1, 3)) for v in (once, twice))
    ys, xs = np.nonzero(np.any([(again > rough * power) & (power > strong) for rough, strong in (ROUGHER, WILD)], 0))
    odd = (again[ys, xs] < PATTERN[0] * power[ys, xs]) & (_repeat(once.transpose(0, 2, 1, 3)[ys, xs]) < PATTERN[1])
    if 2 * odd.sum() < len(odd):                             # mostly a pattern: what is left over is its rim
        odd[:] = False
    ys, xs = ys[odd], xs[odd]
    at = [((ys + a) * SQUARE + 2) * CELLS // max(y.shape) * CELLS + ((xs + b) * SQUARE + 2) * CELLS // max(y.shape)
          for a in (1 / 6, 1 / 2, 5 / 6) for b in (1 / 6, 1 / 2, 5 / 6)]
    return r * c, np.stack([power[ys, xs], *at], 1)


def _repeat(squares):
    """How well each square matches itself moved by 2 to 8 pixels: near 1 for a regular pattern, near 0 for noise."""
    k = np.minimum(np.arange(SQUARE), SQUARE - np.arange(SQUARE))
    k = np.maximum.outer(k, k)
    same = np.fft.irfft2(np.abs(np.fft.rfft2(squares)) ** 2, s=(SQUARE, SQUARE))
    return same[:, (k >= 2) & (k <= 8)].max(1) / np.maximum(same[:, 0, 0], 1e-9)


def _contrast(y):
    """How much the picture varies (mean square, code values) in each of its CELLS x CELLS places."""
    ys, xs = (np.arange(n) * CELLS // max(y.shape) for n in y.shape)
    first = [np.flatnonzero(np.diff(v, prepend=-1)) for v in (ys, xs)]
    n = np.outer(*(np.diff(f, append=len(v)) for f, v in zip(first, (ys, xs))))
    m, q = (np.add.reduceat(np.add.reduceat(v, first[0], 0, dtype=np.float64), first[1], 1) / n for v in (y, y * y))
    out = np.zeros((CELLS, CELLS))
    out[np.ix_(ys[first[0]], xs[first[1]])] = q - m * m
    return out.ravel()


def problems(y, k=0, half=False, grid=(0, 0)):
    """Everything measured on one frame (luma 0..255). grid: where the codec's squares start (x, y), None when the
    picture was stretched after decoding."""
    steps = [_grid_steps(v, at) for v, at in ((y, grid[0]), (y.T, grid[1]))] if grid else []
    tiles = [y[b:b + s, a:a + s] for a, b, s in detail.boxes(y.shape[1], y.shape[0], k, half)]
    calm = []
    for t in tiles:
        m = (_local_std(t, 5) < 3.0)[1:-1, 1:-1]
        if m.sum() > 200:
            calm.append(IMMERKAER_SCALE * float(np.mean(np.abs(immerkaer(t)[m]))))
    return {"steps": steps, "halos": _halos(y), "combing": _combing(y),
            "rough": _rough_squares(y), "contrast": _contrast(y),
            "speckle": float(np.median(calm)) if calm else NAN}


def grain(patches):
    """Grain / noise (sigma, 8-bit code values): what changes from frame to frame, in the calmest patches."""
    v = sorted(t["grain"] for t in patches)
    return math.sqrt(max(0.0, float(np.median(v[:max(1, len(v) // 2)])))) if v else NAN


def pool_version(samples, noise=None):
    """samples: problems() of every sample point. noise: grain() of the version (None: estimated from single
    frames) -> one reading per problem; NaN = can't be measured on this picture."""
    if not samples:
        return None
    if noise is None or noise != noise:
        noise = _median([s["speckle"] for s in samples])
    block = NAN
    if samples[0]["steps"]:
        block = 0.0
        for axis in (0, 1):
            num, den = (sum(s["steps"][axis][j] for s in samples) for j in (0, 1))
            if den.min() > 500:
                p = num / den                                  # [0] is on the grid, the others are beside it
                block = max(block, float(p[0] - np.mean(p[1:])) if p[0] >= p.max() else 0.0)
    halos = np.concatenate([s["halos"] for s in samples])
    out = {"noise": noise, "block": block,
           "ring": float(np.median(halos)) if len(halos) >= 60 else NAN,
           "comb": _median([s["combing"] for s in samples]),
           "rough": [s["rough"] for s in samples], "contrast": [s["contrast"] for s in samples]}
    if noise > HIDDEN_BY_GRAIN:
        out.update(block=NAN, ring=NAN, comb=NAN)
    return out


def _median(v):
    v = [x for x in v if x == x]
    return float(np.median(v)) if v else NAN


# ------------------------------------------------------------------ the score
MAX_BLOCK = MAX_BAND = 24.0      # points compression artifacts and banding may cost at most: nothing is worse to look at
FALSE = 15.0                     # points for squares and steps from which on they pass for detail
PATCHY = .3, .6, 20.0            # texture wiped out in pieces: how uneven it must be, where the full points are reached
OWNER = .1, .5                   # and how sure it must be which of the two versions is the uneven one
FLATS = 5.0                      # points per percent of the picture that is broken into flat pieces
MAX_RING, MAX_COMB = 12.0, 20.0  # (halos are shown, not scored: a clean sharpener makes them too)
DETAIL_POINTS = 80.0             # points for one halving of the detail that can be seen
MAX_LINES = 25.0                 # points for false lines: they ruin the whole picture
UNSURE = 1.5                     # points by which two readings of the same problem can differ by chance
SAME_WITHIN = 4.0                # points: closer than this, it is too close to call
SURE = 8.0                       # points: from here on the better one is clearly better, below it probably is
PARTS = ("detail", "block", "band", "comb", "lines")
PROBLEMS = (("block", "compression artifacts", "fewer"), ("band", "banding", "less"),
            ("comb", "interlacing lines", "fewer"), ("lines", "false lines", "fewer"))


def costs(m):
    """Points each problem that can be read off one version alone costs it (NaN: can't be measured)."""
    def c(v, free, per, most):
        return v if v != v else min(most, max(0.0, v - free) * per)
    return {"block": c(m["block"], .22, 20, 4 * MAX_BLOCK), "ring": c(m["ring"], .1, 40, MAX_RING),
            "comb": c(m["comb"], 2, .6, MAX_COMB)}


def _under_grain(step, more):
    """What a block step still measures with that much more grain (sigma) on top of it."""
    if not more > 0 or not step > 0:
        return step
    s = math.sqrt(2) * more
    return s * math.sqrt(2 / math.pi) * (math.exp(-step * step / (2 * s * s)) - 1) + step * math.erf(step / s / math.sqrt(2))


def _charged(ma, mb, d):
    """Points two versions lose next to each other: ((sharp squares, wiped-out texture, banding) of a, the same of b)."""
    def part(v, lo, full):
        return min(1.0, max(0.0, (v - lo) / (full - lo)))
    grain = [0.0 if m["noise"] != m["noise"] else m["noise"] for m in (ma, mb)]
    more = math.sqrt(abs(grain[0] ** 2 - grain[1] ** 2))
    # squares are weaker under grain without being gone: the cleaner version is read as if it had the same grain
    grid = []
    for m, o, g in zip((ma, mb), (mb, ma), grain):
        hidden = _under_grain(m["block"], more) if g < max(grain) else m["block"]
        if o["block"] == o["block"] and hidden == hidden:      # (never as fewer than both of them show)
            hidden = max(hidden, min(m["block"], o["block"]))
        grid.append(costs({**m, "block": hidden})["block"])
    band = [FLATS * v for v in d.get("flats", (0.0, 0.0))]
    spread, owner = d.get("patchy", (0.0, 0.0))
    wiped = PATCHY[2] * part(spread, *PATCHY[:2]) * part(abs(owner), *OWNER)
    bad = 0 if owner < 0 else 1
    # where the other one has sharp squares, or is the one with the banding, it isn't the good copy of the two
    squares = [costs(m)["block"] for m in (ma, mb)]
    seen = [(0.0 if g != g else g) + v for g, v in zip(squares, band)]
    if seen[1 - bad] > seen[bad] + UNSURE:
        wiped = 0.0
    return tuple((grid[j], wiped if j == bad else 0.0, band[j]) for j in (0, 1))


def _false_lines(m, other):
    """Points false lines cost a version next to another one. Rough squares count only where the other version shows a
    calm picture: a pattern or noise that belongs to the picture still has contrast there in the poorest copy. Next to
    a version that is ruined the same way they count for little or nothing."""
    total = found = 0
    for (n, squares), contrast in zip(m.get("rough", ()), other.get("contrast", ())):
        total += n
        there = contrast[squares[:, 1:].astype(int)].max(1)
        found += int(np.sum((there < CALM[0] * squares[:, 0]) & (there < CALM[1])))
    same = sum(len(q) for _n, q in other.get("rough", ())) / max(1, sum(n for n, _q in other.get("rough", ())))
    return min(MAX_LINES, max(0.0, 100 * found / max(1, total) - .5) * 20) * max(0.0, 1 - 50 * same)


def _pair_points(ma, mb, d):
    """{part: points a is ahead of b}."""
    lines = _false_lines(mb, ma) - _false_lines(ma, mb)        # > 0: b has more
    (grid_a, wiped_a, band_a), (grid_b, wiped_b, band_b) = _charged(ma, mb, d)

    def apart(a, b):
        both = a == a and b == b                               # what one version hides in grain counts for neither
        return math.copysign(max(0.0, abs(b - a) - UNSURE), b - a) if both else 0.0
    out = {"lines": lines, "comb": apart(costs(ma)["comb"], costs(mb)["comb"]),
           "band": min(MAX_BAND, max(-MAX_BAND, apart(band_a, band_b))),
           "block": min(MAX_BLOCK, max(-MAX_BLOCK, apart(grid_a, grid_b) + wiped_b - wiped_a))}
    # false lines look like detail at every size, and so do sharp squares and steps: more of them is no more detail
    detail_ = DETAIL_POINTS * d["detail"]
    detail_ *= 1 - max(0.0, -math.copysign(1, detail_) * lines) / MAX_LINES
    false = [(0.0 if v != v else v) + band for v, band in ((costs(ma)["block"], band_a), (costs(mb)["block"], band_b))]
    detail_ *= 1 - min(1.0, max(0.0, math.copysign(1, detail_) * (false[0] - false[1])) / FALSE)
    out["detail"] = detail_
    return out


def score(pooled, pairs=None):
    """pooled: {version: pool_version()}, pairs: {(a, b): detail.compare()}. Returns {version: {"score": 0-100,
    "raw": points behind the best (what ties and the winner are judged by), "detail_rel": detail against the most
    detailed version (1 = the most), "parts": points each problem costs, "stronger": how much stronger its edges
    are than the others' (halvings) without more detail behind them}}."""
    slots = [s for s, m in pooled.items() if m]
    if not slots:
        return {}
    ahead = {s: {} for s in slots}
    worst = {s: (0.0, 0.0) for s in slots}                     # what the other versions show to be wrong with it
    for (a, b), d in (pairs or {}).items():
        if a in ahead and b in ahead:
            p = _pair_points(pooled[a], pooled[b], d)
            for s, (_grid, wiped, band) in zip((a, b), _charged(pooled[a], pooled[b], d)):
                worst[s] = max(worst[s][0], wiped), max(worst[s][1], min(MAX_BAND, band))
            ahead[a][b] = {**p, "_edges": d["edges"]}
            ahead[b][a] = {k: -v for k, v in ahead[a][b].items()}

    def mean(s, key):
        return sum(p[key] for p in ahead[s].values()) / len(slots)

    def lead(a, b):
        return sum(ahead[a][b][k] for k in PARTS) if b in ahead[a] else SAME_WITHIN
    total = {s: sum(mean(s, k) for k in PARTS) for s in slots}
    order = sorted(slots, key=lambda s: -total[s])
    raw = {s: total[order[0]] - total[s] for s in slots}
    for i, hi in enumerate(order):
        for j in range(i + 1, len(order)):
            lo = order[j]
            # side by side it is not behind: the rest of the field must not decide between these two, unless one that
            # is level with the better one does beat the other
            if lead(hi, lo) < SAME_WITHIN and not any(
                    lead(o, lo) >= SAME_WITHIN and abs(raw[o] - raw[hi]) < SAME_WITHIN for o in order if o not in (hi, lo)):
                raw.update({o: raw[hi] for o in order[i:] if raw[o] <= raw[lo]})
    own = {s: costs(pooled[s]) for s in slots}                 # (NaN: can't be measured)
    for s, c in own.items():
        grid = 0.0 if c["block"] != c["block"] else c["block"]
        if c["block"] == c["block"] or worst[s][0] > 0:
            c["block"] = min(MAX_BLOCK, grid + worst[s][0])
        c["band"] = worst[s][1] if len(slots) > 1 else NAN     # (what is uneven shows only next to another version)
    base = sum(v for k, v in own[order[0]].items() if v == v and k != "ring")
    most = max(mean(s, "detail") for s in slots)
    out = {}
    for s in slots:
        behind = most - mean(s, "detail")
        out[s] = {"score": 100.0 * math.exp(-(base + raw[s]) / 90), "raw": raw[s], "total": total[s],
                  "detail_rel": 2 ** (-behind / 40), "parts": {"detail": behind, **own[s]},
                  "lead": {o: {k: p[k] for k in PARTS} for o, p in ahead[s].items()},
                  "stronger": mean(s, "_edges") * len(slots) / max(1, len(slots) - 1)}
    return out


def winner(scores):
    """The version that looks better than every other one, or None when the first two are too close to call."""
    if len(scores) < 2:
        return None
    order = sorted(scores, key=lambda s: _behind(scores, s))
    return order[0] if _behind(scores, order[1]) >= SAME_WITHIN else None


def _behind(scores, s):
    """Points a version is behind the best one."""
    v = scores[s]
    return v["raw"] if "raw" in v else max(x["score"] for x in scores.values()) - v["score"]


def _and(parts):
    """"a", "a and b", "a, b and c"."""
    parts = list(parts)
    return parts[0] if len(parts) < 2 else ", ".join(parts[:-1]) + " and " + parts[-1]


def verdict(pooled, scores, names):
    """Plain-language summary: which version looks better and why. Words only – the numbers are on the score
    cards and in the rows, so none are repeated here."""
    if len(scores) < 2:
        return "Open at least two versions to compare."
    order = sorted(scores, key=lambda s: (_behind(scores, s), -scores[s]["score"]))
    a, b, last = order[0], order[1], order[-1]
    lead = scores[a].get("lead", {}).get(b)                     # as these two were judged side by side
    gap = min([_behind(scores, b)] + ([max(SAME_WITHIN, sum(lead.values()))] if lead is not None else []))
    pa, pb = pooled[a], pooled[b]
    rel_a, rel_b = scores[a]["detail_rel"], scores[b]["detail_rel"]   # winner vs runner-up, not vs the sharpest
    fewer, more = [], []
    for key, word, less in PROBLEMS:
        if lead is not None:
            diff = lead[key] * 3                               # (what could be chance is taken off already)
        else:
            diff = scores[b]["parts"].get(key, 0.0) - scores[a]["parts"].get(key, 0.0)
        if diff >= 1.5:
            fewer.append(f"{less} {word}")
        elif diff <= -1.5:
            more.append(f"more {word}")
    why = ""
    if lead["detail"] > 1.8 if lead is not None else rel_a > 0 and rel_b > 0 and rel_b / rel_a < 0.97:
        why = ": it is sharper" + (", with " + _and(fewer) if fewer else "")
    elif fewer:
        why = ": it has " + _and(fewer)
    if _behind(scores, last) < SAME_WITHIN:
        out = f"{_and(names[s] for s in order)} are too close to call."
    elif gap < SAME_WITHIN:
        out = f"{names[a]} and {names[b]} are too close to call."
    else:
        out = f"{names[a]} {'looks clearly' if gap >= SURE else 'is probably'} better than {names[b]}{why}."
        if more:
            out += f" It does have {_and(more)}."
    crisp = max(order, key=lambda s: scores[s].get("stronger", 0.0))
    if scores[crisp].get("stronger", 0.0) > .12 and not (crisp == a and gap >= SAME_WITHIN):
        out += f" {names[crisp]} has stronger edges, but not more detail: that can be a sharpening filter."
    na, nb = pa.get("noise"), pb.get("noise")
    if na == na and nb == nb and max(na, nb) > 0.6:
        if na > nb * 1.4:
            out += f" {names[a]} is grainier."
        elif nb > na * 1.4:
            out += f" {names[b]} is grainier."
    if len(order) > 2 and _behind(scores, last) - _behind(scores, order[-2]) >= SAME_WITHIN:
        out += f" {names[last]} comes last."
    return out


def size_name(w, h):
    """The everyday name of a picture size: SD, HD, Full HD, 2K, 4K, 8K. Judged on the longer side, or on the
    shorter one for a picture narrower than 16:9, so cut-off black bars, a 4:3 picture, a video filmed upright
    or a few pixels more or less do not change the name: 1920×1080, 1920×804, 1440×1080 and 1916×1076 are
    all Full HD."""
    w, h = int(w or 0), int(h or 0)
    if w < 1 or h < 1:
        return "—"
    wide = max(max(w, h), min(w, h) * 16 / 9)
    if wide >= 3600:
        return f"{round(wide / 1000)}K"          # 3840 and 4096 -> 4K, 5120 -> 5K, 7680 -> 8K
    return "2K" if wide >= 2000 else "Full HD" if wide >= 1800 else "HD" if wide >= 1200 else "SD"
