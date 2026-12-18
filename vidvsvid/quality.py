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


def _dilate(mask, r):
    """Square dilation by r pixels (separable: box-sum > 0)."""
    if r <= 0:
        return mask.copy()
    m = mask.astype(np.float64)
    k = 2 * r + 1
    c = np.cumsum(np.pad(m, ((0, 0), (r + 1, r))), axis=1)
    m = c[:, k:] - c[:, :-k]
    c = np.cumsum(np.pad(m, ((r + 1, r), (0, 0))), axis=0)
    m = c[k:, :] - c[:-k, :]
    return m > 0.5


# ------------------------------------------------------------------ problems in one frame
GRID = 8                         # codecs work in squares whose sides are a multiple of 8 pixels
HIDDEN_BY_GRAIN = 2.5            # grain (sigma) above which blocks, stripes and halos can't be measured


def _grid_steps(y, at):
    """Steps in calm areas on the codec's grid: (how much higher they are than next to it, pixels looked at), for
    the grid starting at column `at`."""
    e = np.abs(np.diff(y, axis=1))
    near = (e[:, 1:-3] + e[:, 3:-1] + e[:, :-4] + e[:, 4:]) / 4
    calm = near < 4
    calm &= (near > .15) | (e[:, 2:-2] > 1.02) | (e[:, 2:-2] < .15)    # one code value is the finest step 8 bits have
    s = np.clip(e[:, 2:-2] - near, -3, 3) * calm            # (a real edge on the grid counts for little)
    n = s.shape[1] // GRID * GRID
    num = s[:, :n].reshape(len(s), -1, GRID).sum((0, 1))
    den = calm[:, :n].reshape(len(s), -1, GRID).sum((0, 1))
    return np.roll(num, -(at - 3) % GRID), np.roll(den, -(at - 3) % GRID)


def _halos(y):
    """How far the picture swings past both sides of clean, lone edges: one row per edge of (where it is, the swing
    as a part of its height, the levels on its two sides)."""
    u = max(.5, max(y.shape) / 1920)                          # the same part of the picture at every size
    r3, r5, r13 = (max(1, int(round(v * u))) for v in (3, 5, 13))
    out = []
    cell = max(y.shape) / PLACES
    for way, a in enumerate((y, y.T)):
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
        swing = .5 * (np.maximum(0, -before.min(1)) + np.maximum(0, after.max(1) - 1))
        where = (way * PLACES + (ys[calm] / cell).astype(int)) * PLACES + (xs[calm] / cell).astype(int)
        out.append(np.stack([where, swing, np.minimum(ml, mr)[calm], np.maximum(ml, mr)[calm]], 1))
    return np.concatenate(out) if out else np.zeros((0, 4))


def _combing(y):
    """Interlacing lines per 1000 pixels: every second line belongs to another moment. Fine texture that is as
    strong sideways does not count."""
    def lines(v):
        n = (len(v) - 3) // 2
        a, b, c, d = v[:2 * n:2], v[1:2 * n + 1:2], v[2:2 * n + 2:2], v[3:2 * n + 3:2]
        return float(np.mean(((b - a) * (b - c) > 60) & ((c - b) * (c - d) > 60) &
                             (np.abs(a - c) < 8) & (np.abs(b - d) < 8))) * 1000
    return max(0.0, lines(y) - 4 * lines(y.T))


def _stripes(y):
    """Banding in one patch: (pixels in wide flat steps, pixels that should be a smooth slope). A step of one
    code value is the finest a plain 8-bit file can do and counts for little; higher steps count in full."""
    gx, gy = np.zeros_like(y), np.zeros_like(y)
    gx[:, 1:] = y[:, 1:] - y[:, :-1]
    gy[1:, :] = y[1:, :] - y[:-1, :]
    coarse = _box(y, 31)
    slope = np.zeros_like(y)
    slope[8:-8, 8:-8] = np.hypot(coarse[8:-8, 16:] - coarse[8:-8, :-16], coarse[16:, 8:-8] - coarse[:-16, 8:-8]) / 16
    ramp = (_local_std(y, 9) < 2.0) & (slope > 0.06) & (slope < 1.5)
    ramp &= ~_dilate(np.hypot(gx, gy) > 6.0, 16)                   # not the flat sides of real edges
    n = int(ramp.sum())
    if n <= 600:
        return 0.0, 0
    move = np.abs(gx) + np.abs(gy)
    flat = (_box((move > 0.12).astype(np.float64), 5) < 0.04) & ramp
    high = float(np.quantile(move[ramp], .99))
    return float(flat.sum()) * min(1.0, max(0.25, (high - .6) / 1.4)), n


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
    return {"steps": steps, "halos": _halos(y), "combing": _combing(y), "stripes": [_stripes(t) for t in tiles],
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
    halos = np.concatenate([s["halos"] + [k * 2 * PLACES ** 2, 0, 0, 0] for k, s in enumerate(samples)])
    flat, ramp = (sum(v[j] for s in samples for v in s["stripes"]) for j in (0, 1))
    out = {"noise": noise, "block": block, "band": flat / ramp * 100 if ramp > 3000 else NAN,
           "ring": float(np.median(halos[:, 1])) if len(halos) >= 60 else NAN, "halos": halos,
           "comb": _median([s["combing"] for s in samples])}
    if noise > HIDDEN_BY_GRAIN:
        out.update(block=NAN, band=NAN, ring=NAN, comb=NAN)
    return out


def _median(v):
    v = [x for x in v if x == x]
    return float(np.median(v)) if v else NAN


# ------------------------------------------------------------------ the score
PLACES = 320                     # edges within 1/320 of the picture's long side are the same edge
MAX_BLOCK, MAX_BAND, MAX_RING, MAX_COMB = 15.0, 12.0, 12.0, 20.0      # points each problem may cost at most
DETAIL_POINTS = 80.0             # points for one halving of the detail that can be seen
EDGE_POINTS = 1.5                # stronger edges alone are never worth a win: less than SAME_WITHIN
UNSURE = 1.5                     # points by which two readings of the same problem can differ by chance
SAME_WITHIN = 2.0                # points: closer than this, two versions "look about the same"
PROBLEMS = (("block", "compression artifacts", "fewer"), ("band", "banding", "less"), ("ring", "ringing", "less"),
            ("comb", "interlacing lines", "fewer"))


def costs(m):
    """Points each problem costs a version (NaN: can't be measured)."""
    def c(v, free, per, most):
        return v if v != v else min(most, max(0.0, v - free) * per)
    return {"block": c(m["block"], .22, 20, MAX_BLOCK), "band": c(m["band"], 8, .3, MAX_BAND),
            "ring": c(m["ring"], .1, 40, MAX_RING), "comb": c(m["comb"], 2, .6, MAX_COMB)}


def _under_grain(step, more):
    """What a block step still measures with that much more grain (sigma) on top of it."""
    if not more > 0 or not step > 0:
        return step
    s = math.sqrt(2) * more
    return s * math.sqrt(2 / math.pi) * (math.exp(-step * step / (2 * s * s)) - 1) + step * math.erf(step / s / math.sqrt(2))


def _per_place(halos):
    """One row per place: its edges' mean."""
    halos = halos[np.argsort(halos[:, 0], kind="stable")]
    where, first, n = np.unique(halos[:, 0], return_index=True, return_counts=True)
    return where, np.add.reduceat(halos[:, 1:], first, 0) / n[:, None]


def _ring_points(ma, mb):
    """Points a is ahead for weaker halos. Only edges that both versions have are compared (bright outlines or
    subtitles can be drawn into one), and only as far as one's halos are stronger than the other's."""
    if "halos" not in ma or "halos" not in mb or ma["ring"] != ma["ring"] or mb["ring"] != mb["ring"]:
        return 0.0
    (wa, a), (wb, b) = _per_place(ma["halos"]), _per_place(mb["halos"])
    _w, i, j = np.intersect1d(wa, wb, assume_unique=True, return_indices=True)
    a, b = a[i], b[j]
    levels = np.concatenate([a[:, 1:], b[:, 1:]], 1)
    end = np.min([np.abs(levels - v) for v in (0, 16, 235, 255)], 0).min(1) < 2
    cut = end & (np.abs(a[:, 1:] - b[:, 1:]).max(1) > 5)       # more contrast cut these off, and their halos with it
    a, b = a[~cut, 0], b[~cut, 0]
    if len(a) < 40:
        return 0.0
    a, b = float(np.median(a)), float(np.median(b))
    more = max(0.0, b - 1.25 * a - .02) - max(0.0, a - 1.25 * b - .02)
    return min(MAX_RING, max(-MAX_RING, 120 * more))


def _pair_points(ma, mb, d):
    """{part: points a is ahead of b}."""
    grain = [0.0 if m["noise"] != m["noise"] else m["noise"] for m in (ma, mb)]
    more = math.sqrt(abs(grain[0] ** 2 - grain[1] ** 2))
    # squares are weaker under grain without being gone: the cleaner version is read as if it had the same grain
    ca = costs({**ma, "block": _under_grain(ma["block"], more if grain[1] > grain[0] else 0)})
    cb = costs({**mb, "block": _under_grain(mb["block"], more if grain[0] > grain[1] else 0)})
    out = {"detail": DETAIL_POINTS * d["detail"]}
    for key in ca:
        both = ca[key] == ca[key] and cb[key] == cb[key]       # what one version hides in grain counts for neither
        d_key = cb[key] - ca[key] if both else 0.0
        out[key] = math.copysign(max(0.0, abs(d_key) - UNSURE), d_key)
    if out["block"] * out["detail"] < 0:                       # softening a picture wipes out faint squares along with
        left = max(0.0, abs(out["block"]) - abs(out["detail"]))                     # its detail: no reward for that
        out["block"] = math.copysign(left, out["block"])
    out["ring"] = _ring_points(ma, mb)
    crisp = d["edges"] * (out["ring"] * d["edges"] >= 0)       # stronger edges with halos: sharpened, no credit
    others = sum(out[k] for k in ("detail", "block", "band", "ring", "comb"))
    room = max(0.0, EDGE_POINTS - max(0.0, math.copysign(1, crisp) * others))          # nor do they tip a small lead
    out["edges"] = min(room, max(-room, 8 * crisp))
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
    for (a, b), d in (pairs or {}).items():
        if a in ahead and b in ahead:
            p = _pair_points(pooled[a], pooled[b], d)
            ahead[a][b] = {**p, "_edges": d["edges"]}
            ahead[b][a] = {k: -v for k, v in ahead[a][b].items()}
    parts = ("detail", "block", "band", "ring", "comb", "edges")

    def mean(s, key):
        return sum(p[key] for p in ahead[s].values()) / len(slots)
    total = {s: sum(mean(s, k) for k in parts) for s in slots}
    order = sorted(slots, key=lambda s: -total[s])
    raw = {s: total[order[0]] - total[s] for s in slots}
    for i, hi in enumerate(order):
        for j in range(i + 1, len(order)):
            direct = ahead[hi].get(order[j])
            if direct and sum(direct[k] for k in parts) < SAME_WITHIN:
                # side by side it is not behind: the rest of the field must not decide between these two
                group = [o for o in order if raw[hi] - 1e-9 <= raw[o] <= raw[order[j]] + 1e-9]
                level = 0.0 if i == 0 else sum(raw[o] for o in group) / len(group)
                raw.update({o: level for o in group})
    own = {s: costs(pooled[s]) for s in slots}                 # (NaN: can't be measured)
    base = sum(v for v in own[order[0]].values() if v == v)
    most = max(mean(s, "detail") + 2 * mean(s, "edges") for s in slots)
    out = {}
    for s in slots:
        behind = most - mean(s, "detail") - 2 * mean(s, "edges")
        out[s] = {"score": 100.0 * math.exp(-(base + raw[s]) / 90), "raw": raw[s], "total": total[s],
                  "detail_rel": 2 ** (-behind / 40), "parts": {"detail": behind, **own[s]},
                  "lead": {o: {k: p[k] for k in parts} for o, p in ahead[s].items()},
                  "stronger": mean(s, "_edges") * len(slots) / max(1, len(slots) - 1)}
    return out


def winner(scores):
    """The version that looks better than every other one, or None when the first two look about the same."""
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
    gap = _behind(scores, b)
    pa, pb = pooled[a], pooled[b]
    rel_a, rel_b = scores[a]["detail_rel"], scores[b]["detail_rel"]   # winner vs runner-up, not vs the sharpest
    fewer, more = [], []
    lead = scores[a].get("lead", {}).get(b)
    for key, word, less in PROBLEMS:
        if lead is not None:                                   # as these two were judged side by side
            diff = lead[key] * 3                               # (what could be chance is taken off already)
        else:
            diff = scores[b]["parts"].get(key, 0.0) - scores[a]["parts"].get(key, 0.0)
        if diff >= 1.5:
            fewer.append(f"{less} {word}")
        elif diff <= -1.5:
            more.append(f"more {word}")
    why = ""
    if rel_a > 0 and rel_b > 0 and rel_b / rel_a < 0.97:
        why = ": it is sharper" + (", with " + _and(fewer) if fewer else "")
    elif fewer:
        why = ": it has " + _and(fewer)
    if _behind(scores, last) < SAME_WITHIN:
        out = f"{_and(names[s] for s in order)} look about the same."
    elif gap < SAME_WITHIN:
        out = f"{names[a]} and {names[b]} look about the same."
    else:
        how = "slightly" if gap < 6.0 else "clearly" if gap < 15.0 else "much"
        out = f"{names[a]} looks {how} better than {names[b]}{why}."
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
