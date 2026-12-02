"""No-reference quality metering for versions of the same video.

Every version is measured on its own (no original needed): sharpness & detail, blocking, banding, ringing and
grain / noise, on the same tiles of the same frames. Because the versions show the same picture, the numbers can
be compared directly and folded into a relative 0-100 score with a plain-language verdict."""
import math

import numpy as np

# ------------------------------------------------------------------ tiles
TILE_COLS, TILE_ROWS = 6, 4
TILE_FRAC = 0.09                 # tile width as a fraction of the picture width


def tile_boxes(w, h):
    """Tile rectangles (x, y, size, size) in a w x h picture – the same normalised spots for every version."""
    size = max(32, int(round(TILE_FRAC * w)))
    size = min(size, h // 2, w // 2)
    boxes = []
    for r in range(TILE_ROWS):
        for c in range(TILE_COLS):
            cx = (c + 0.5) / TILE_COLS
            cy = (r + 0.5) / TILE_ROWS
            x = int(round(cx * w - size / 2))
            y = int(round(cy * h - size / 2))
            x = min(max(0, x), w - size)
            y = min(max(0, y), h - size)
            boxes.append((x, y, size, size))
    return boxes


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


# ------------------------------------------------------------------ detail shared by two frames in a row
MAX_MOTION = 3                   # px: movement between the two frames that is lined up before comparing them


def _grad_lap(y):
    """Forward differences (gx, gy) and the 4-neighbour Laplacian, all cropped to the same interior."""
    gx = y[1:-1, 2:] - y[1:-1, 1:-1]
    gy = y[2:, 1:-1] - y[1:-1, 1:-1]
    lap = y[1:-1, :-2] + y[1:-1, 2:] + y[:-2, 1:-1] + y[2:, 1:-1] - 4 * y[1:-1, 1:-1]
    return gx, gy, lap


def _best_shift(a, b, r=MAX_MOTION):
    """Integer (dx, dy) within ±r that lines b up with a, judged on lightly smoothed pictures (grain has little
    say there). Returns the shift and the overlapping crops of a and b."""
    sa, sb = _box(a, 5), _box(b, 5)
    h, w = a.shape
    core = sa[r:h - r, r:w - r]
    core = core - core.mean()
    best, sh = -np.inf, (0, 0)
    for dy in range(-r, r + 1):
        for dx in range(-r, r + 1):
            win = sb[r + dy:h - r + dy, r + dx:w - r + dx]
            c = float(np.sum(core * (win - win.mean())))
            if c > best:
                best, sh = c, (dx, dy)
    dx, dy = sh
    return a[r:h - r, r:w - r], b[r + dy:h - r + dy, r + dx:w - r + dx]


def shared_detail(y1, y2):
    """Edge and fine-texture power that two consecutive frames have IN COMMON (after lining up small motion).
    Real picture detail is the same in both frames; grain / noise is new in every frame, so it averages out
    here instead of being counted as detail. Returns (edge power, texture power) – either can come out slightly
    below zero by chance."""
    a, b = _best_shift(y1.astype(np.float64), y2.astype(np.float64))
    ax, ay, al = _grad_lap(a)
    bx, by, bl = _grad_lap(b)
    return float(np.mean(ax * bx + ay * by)), float(np.mean(al * bl))


# ------------------------------------------------------------------ meters on one tile
def tile_meters(y, scale=1.0, y_next=None):
    """y: luma tile as float (0..255 scale, 10-bit steps allowed). scale = this version's width / widest width,
    so detail measured on a lower-resolution version is expressed at the size the viewer sees it.
    y_next: the same tile in the next frame – detail is then measured only on what both frames share, so grain
    and noise do not count as detail (without it, a single frame's detail includes its grain)."""
    y = y.astype(np.float64)
    h, w = y.shape
    gx = np.zeros_like(y)
    gy = np.zeros_like(y)
    gx[:, 1:] = y[:, 1:] - y[:, :-1]
    gy[1:, :] = y[1:, :] - y[:-1, :]
    grad = np.hypot(gx, gy)
    lstd = _local_std(y, 5)

    # --- detail: edge and fine-texture power over the whole tile (pooled as power, see pool_version).
    #     Edge power scales with 1/size², texture (Laplacian) power with 1/size⁴ when a picture is made smaller.
    if y_next is not None and y_next.shape == y.shape and min(h, w) > 4 * MAX_MOTION + 8:
        edge_pw, tex_pw = shared_detail(y, y_next)
    else:
        sx, sy, sl = _grad_lap(y)
        edge_pw, tex_pw = float(np.mean(sx * sx + sy * sy)), float(np.mean(sl * sl))
    edge_pw *= scale ** 2
    tex_pw *= scale ** 4

    # --- noise / grain: Immerkær estimate in calm areas (no edges)
    calm = lstd < 3.0
    k = (y[:-2, :-2] - 2 * y[:-2, 1:-1] + y[:-2, 2:] - 2 * y[1:-1, :-2] + 4 * y[1:-1, 1:-1] - 2 * y[1:-1, 2:]
         + y[2:, :-2] - 2 * y[2:, 1:-1] + y[2:, 2:])
    cm = calm[1:-1, 1:-1]
    noise = float(math.sqrt(math.pi / 2) * np.mean(np.abs(k[cm])) / 6.0) if cm.sum() > 200 else float("nan")

    # --- ringing / mosquito noise: extra high-frequency energy right next to strong edges compared with a
    #     zone a little further out from the same edges (texture is the same in both, ringing decays)
    strong = grad > 40.0                              # only real hard edges (titles, outlines, windows …)
    ring = float("nan")
    if strong.sum() > 20:
        hp = np.abs(y - _box(y, 3))
        d2, d5, d8, d12 = (_dilate(strong, r) for r in (2, 5, 8, 12))
        calmish = lstd < 6.0                          # ignore textured surroundings – ringing shows on calm sides
        z_near = d5 & ~d2 & calmish
        z_far = d12 & ~d8 & calmish
        if z_near.sum() > 120 and z_far.sum() > 120:
            ring = max(0.0, float(np.mean(hp[z_near])) - float(np.mean(hp[z_far])))

    # --- blocking: discontinuities on a regular 8 / 16-px grid compared with everywhere else
    def grid_ratio(d):                      # d: mean abs step per column (or row) boundary
        best = 1.0
        for period in (8, 16):
            if len(d) < period * 3:
                continue
            for phase in range(period):
                on = d[phase::period]
                off = np.delete(d, np.arange(phase, len(d), period))
                if len(on) and len(off):
                    best = max(best, float(np.mean(on) / max(np.mean(off), 1e-6)))
        return best
    # block steps are small; cap each step so a real hard edge on the grid (a bar edge, a title) is not mistaken
    # for blocking
    dcol = np.mean(np.minimum(np.abs(gx[:, 1:]), 8.0), axis=0)
    drow = np.mean(np.minimum(np.abs(gy[1:, :]), 8.0), axis=1)
    block = max(grid_ratio(dcol), grid_ratio(drow)) - 1.0

    # --- banding: flat plateaus inside areas that are a gradient at a larger scale. Fine 8-bit steps, dither,
    #     grain and 10-bit keep the fine gradient alive; visible banding shows up as wide flat bands.
    smooth = _local_std(y, 9) < 2.0
    coarse = _box(y, 31)
    cg = np.zeros_like(y)
    cg[8:-8, 8:-8] = np.hypot(coarse[8:-8, 16:] - coarse[8:-8, :-16], coarse[16:, 8:-8] - coarse[:-16, 8:-8]) / 16.0
    ramp = smooth & (cg > 0.06) & (cg < 1.5)          # a slope of ~1 code value per 16 px or steeper
    ramp &= ~_dilate(grad > 6.0, 16)                  # not the flat sides of real edges (graphics, objects)
    flat5 = _box((np.abs(gx) + np.abs(gy) > 0.12).astype(np.float64), 5) < 0.04
    n_ramp = int(ramp.sum())
    band = float((flat5 & ramp).sum()) / n_ramp * 100.0 if n_ramp > 600 else float("nan")
    n_smooth = n_ramp

    return {"edge_pw": edge_pw, "tex_pw": tex_pw, "noise": noise, "ring": ring, "block": block,
            "band": band, "smooth_frac": n_smooth / float(h * w)}


def frame_meters(y_full, scale=1.0, y_next=None):
    """Meters for every tile of one frame (y_full: whole picture luma 0..255). Returns list of dicts.
    y_next: the next frame (same size) – lets the detail meter ignore grain / noise (see tile_meters)."""
    h, w = y_full.shape
    if y_next is not None and y_next.shape != y_full.shape:
        y_next = None
    return [tile_meters(y_full[ty:ty + th, tx:tx + tw], scale,
                        None if y_next is None else y_next[ty:ty + th, tx:tx + tw])
            for tx, ty, tw, th in tile_boxes(w, h)]


def point_meters(frames, scale=1.0):
    """Meters for one sample point from the consecutive frames decoded there: [tile dicts] for the first frame,
    with detail measured on what the first two frames share."""
    if not frames:
        return []
    return frame_meters(frames[0], scale, frames[1] if len(frames) > 1 else None)


def thumb(y_full, w=64, h=36):
    """Tiny normalised thumbnail – used to check that two versions show the same frame."""
    H, W = y_full.shape
    ys = (np.arange(h + 1) * H / h).astype(int)
    xs = (np.arange(w + 1) * W / w).astype(int)
    c = np.cumsum(np.cumsum(np.pad(y_full.astype(np.float64), ((1, 0), (1, 0))), 0), 1)
    t = (c[ys[1:]][:, xs[1:]] - c[ys[:-1]][:, xs[1:]] - c[ys[1:]][:, xs[:-1]] + c[ys[:-1]][:, xs[:-1]])
    t /= np.outer(np.diff(ys), np.diff(xs))
    t = t - t.mean()
    return t / max(t.std(), 1.0)


# ------------------------------------------------------------------ pooling + score
def _pool(values, how="median"):
    v = np.asarray([x for x in values if x == x], dtype=np.float64)
    if not len(v):
        return float("nan")
    return float(np.median(v)) if how == "median" else float(np.mean(v))


def pool_version(samples):
    """samples: list (per frame) of lists (per tile) of meter dicts -> pooled meters for one version."""
    tiles = [t for fr in samples for t in fr]
    if not tiles:
        return None
    out = {}
    for key in ("noise", "ring", "block"):
        out[key] = _pool([t[key] for t in tiles])
    # detail: average power over all tiles, then back to amplitude (a median would be decided by flat tiles)
    out["sharp"] = math.sqrt(max(0.0, _pool([t["edge_pw"] for t in tiles], "mean")))
    out["texture"] = math.sqrt(max(0.0, _pool([t["tex_pw"] for t in tiles], "mean")))
    # banding only where the picture actually has smooth areas; weight tiles by how smooth they are
    bt = [(t["band"], t["smooth_frac"]) for t in tiles if t["band"] == t["band"] and t["smooth_frac"] > 0.05]
    if bt:
        vals = np.array([b for b, _ in bt])
        wts = np.array([s for _, s in bt])
        out["band"] = float(np.sum(vals * wts) / np.sum(wts))
    else:
        out["band"] = float("nan")
    return out


# weights: how many points each problem may cost at most
MAX_DETAIL, MAX_BLOCK, MAX_BAND, MAX_RING = 45.0, 25.0, 20.0, 10.0


def score(pooled):
    """pooled: {slot: meters}. Returns {slot: dict(score, parts, detail_rel)} – a relative 0-100 score."""
    slots = [s for s, m in pooled.items() if m]
    if not slots:
        return {}
    detail = {}
    for s in slots:
        m = pooled[s]
        detail[s] = math.sqrt(max(m["sharp"], 1e-6) * max(m["texture"], 1e-6))
    best = max(detail.values())
    res = {}
    for s in slots:
        m = pooled[s]
        rel = detail[s] / best if best > 0 else 1.0
        p_detail = min(MAX_DETAIL, MAX_DETAIL * (1 - rel) * 1.6)
        p_block = min(MAX_BLOCK, max(0.0, m["block"] - 0.12) * 30.0) if m["block"] == m["block"] else 0.0
        p_band = min(MAX_BAND, max(0.0, m["band"] - 5.0) * 0.4) if m["band"] == m["band"] else 0.0
        p_ring = min(MAX_RING, max(0.0, m["ring"] - 0.05) * 12.0) if m["ring"] == m["ring"] else 0.0
        total = 100.0 - p_detail - p_block - p_band - p_ring
        res[s] = {"score": max(0.0, total), "detail_rel": rel,
                  "parts": {"detail": p_detail, "block": p_block, "band": p_band, "ring": p_ring}}
    return res


SAME_WITHIN = 2.0                # points: closer than this, two versions "look about the same"
PROBLEMS = (("block", "compression artifacts", "fewer"), ("band", "banding", "less"), ("ring", "ringing", "less"))


def _and(parts):
    """"a", "a and b", "a, b and c"."""
    parts = list(parts)
    return parts[0] if len(parts) < 2 else ", ".join(parts[:-1]) + " and " + parts[-1]


def verdict(pooled, scores, names):
    """Plain-language summary: which version looks better and why. Words only – the numbers are on the score
    cards and in the rows, so none are repeated here."""
    if len(scores) < 2:
        return "Open at least two versions to compare."
    order = sorted(scores, key=lambda s: scores[s]["score"], reverse=True)
    a, b = order[0], order[1]
    gap = scores[a]["score"] - scores[b]["score"]
    pa, pb = pooled[a], pooled[b]
    rel_a, rel_b = scores[a]["detail_rel"], scores[b]["detail_rel"]   # winner vs runner-up, not vs the sharpest
    fewer, more = [], []
    for key, word, less in PROBLEMS:
        diff = scores[b]["parts"][key] - scores[a]["parts"][key]
        if diff >= 1.5:
            fewer.append(f"{less} {word}")
        elif diff <= -1.5:
            more.append(f"more {word}")
    sharper = rel_a > 0 and rel_b > 0 and rel_b / rel_a < 0.97
    why = ""
    if sharper:
        why = ": it is sharper" + (", with " + _and(fewer) if fewer else "")
    elif fewer:
        why = ": it has " + _and(fewer)
    last = order[-1] if len(order) > 2 else None
    if last is not None and scores[a]["score"] - scores[last]["score"] < SAME_WITHIN:
        out = f"{_and(names[s] for s in order)} look about the same."
        last = None
    elif gap < SAME_WITHIN:
        out = f"{names[a]} and {names[b]} look about the same."
    else:
        how = "slightly" if gap < 6.0 else "clearly" if gap < 15.0 else "much"
        out = f"{names[a]} looks {how} better than {names[b]}{why}."
        if more:
            out += f" It does have {_and(more)}."
    na, nb = pa.get("noise"), pb.get("noise")
    if na == na and nb == nb and max(na, nb) > 0.6:
        if na > nb * 1.4:
            out += f" {names[a]} is grainier."
        elif nb > na * 1.4:
            out += f" {names[b]} is grainier."
    if last is not None:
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
