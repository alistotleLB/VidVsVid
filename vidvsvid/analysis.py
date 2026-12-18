"""Image-quality maths: colour difference, PSNR / SSIM, waveform & histogram data."""
import math

import numpy as np


# ------------------------------------------------------------------ colour
def _srgb_to_lab(rgb8):
    c = np.asarray(rgb8, dtype=np.float64) / 255.0
    lin = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375],
                  [0.2126729, 0.7151522, 0.0721750],
                  [0.0193339, 0.1191920, 0.9503041]])
    xyz = m @ lin
    xyz /= np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 216 / 24389, np.cbrt(xyz), (24389 / 27 * xyz + 16) / 116)
    return 116 * f[1] - 16, 500 * (f[0] - f[1]), 200 * (f[1] - f[2])


def delta_e2000(rgb1, rgb2):
    L1, a1, b1 = _srgb_to_lab(rgb1)
    L2, a2, b2 = _srgb_to_lab(rgb2)
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2)
    Cm = (C1 + C2) / 2
    G = 0.5 * (1 - math.sqrt(Cm ** 7 / (Cm ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360
    h2p = math.degrees(math.atan2(b2, a2p)) % 360
    dL, dC = L2 - L1, C2p - C1p
    if C1p * C2p == 0:
        dh = 0.0
    else:
        dh = h2p - h1p
        dh = dh - 360 if dh > 180 else dh + 360 if dh < -180 else dh
    dH = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dh / 2))
    Lm, Cmp = (L1 + L2) / 2, (C1p + C2p) / 2
    if C1p * C2p == 0:
        hm = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hm = (h1p + h2p) / 2
    else:
        hm = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    T = (1 - 0.17 * math.cos(math.radians(hm - 30)) + 0.24 * math.cos(math.radians(2 * hm))
         + 0.32 * math.cos(math.radians(3 * hm + 6)) - 0.20 * math.cos(math.radians(4 * hm - 63)))
    sl = 1 + 0.015 * (Lm - 50) ** 2 / math.sqrt(20 + (Lm - 50) ** 2)
    sc, sh = 1 + 0.045 * Cmp, 1 + 0.015 * Cmp * T
    rt = (-2 * math.sqrt(Cmp ** 7 / (Cmp ** 7 + 25 ** 7))
          * math.sin(math.radians(60 * math.exp(-(((hm - 275) / 25) ** 2)))))
    return math.sqrt((dL / sl) ** 2 + (dC / sc) ** 2 + (dH / sh) ** 2 + rt * (dC / sc) * (dH / sh))


# ------------------------------------------------------------------ metrics
def to_float255(rgba):
    """uint16 (0..65535) or uint8 RGBA -> float32 RGB in 0..255 (keeps 10-bit precision)."""
    a = rgba[..., :3]
    if a.dtype == np.uint16:
        return a.astype(np.float32) * (255.0 / 65535.0)
    return a.astype(np.float32)


def luma709(rgb):
    """rgb: HxWx3 (uint8 / float 0-255, or uint16 0-65535) -> float32 luma 0-255."""
    f = to_float255(rgb) if rgb.dtype == np.uint16 else rgb.astype(np.float32)
    return f[..., 0] * 0.2126 + f[..., 1] * 0.7152 + f[..., 2] * 0.0722


def _box(a, k):
    """Mean over k x k windows ('valid'), via cumulative sums."""
    c = np.cumsum(np.cumsum(a, axis=0, dtype=np.float64), axis=1, dtype=np.float64)
    c = np.pad(c, ((1, 0), (1, 0)))
    s = c[k:, k:] - c[:-k, k:] - c[k:, :-k] + c[:-k, :-k]
    return s / (k * k)


def ssim_luma(a, b, k=7):
    """Mean SSIM on luma planes (uniform k x k window, like scikit-image's default)."""
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    if min(a.shape) < k:
        return float("nan")
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    mu_a, mu_b = _box(a, k), _box(b, k)
    saa = _box(a * a, k) - mu_a ** 2
    sbb = _box(b * b, k) - mu_b ** 2
    sab = _box(a * b, k) - mu_a * mu_b
    n = k * k / (k * k - 1.0)
    saa, sbb, sab = saa * n, sbb * n, sab * n
    s = ((2 * mu_a * mu_b + c1) * (2 * sab + c2)) / ((mu_a ** 2 + mu_b ** 2 + c1) * (saa + sbb + c2))
    return float(np.mean(s))


def immerkaer(y):
    """Immerkær's noise kernel over the interior of a float plane (h-2, w-2). The noise std-dev is
    IMMERKAER_SCALE * mean(|result|) over the pixels that count (used here and by quality.problems)."""
    return (y[:-2, :-2] - 2 * y[:-2, 1:-1] + y[:-2, 2:]
            - 2 * y[1:-1, :-2] + 4 * y[1:-1, 1:-1] - 2 * y[1:-1, 2:]
            + y[2:, :-2] - 2 * y[2:, 1:-1] + y[2:, 2:])


IMMERKAER_SCALE = math.sqrt(math.pi / 2) / 6.0


def laplacian(y):
    """4-neighbour Laplacian over the interior of a float plane (h-2, w-2)."""
    return y[1:-1, :-2] + y[1:-1, 2:] + y[:-2, 1:-1] + y[2:, 1:-1] - 4 * y[1:-1, 1:-1]


def noise_sigma(y):
    """Immerkær's fast noise estimate (std-dev in 0-255 units) on a luma plane."""
    if min(y.shape) < 3:
        return float("nan")
    return float(IMMERKAER_SCALE * np.mean(np.abs(immerkaer(y.astype(np.float64)))))


def detail_energy(y):
    """Variance of the Laplacian – a simple sharpness / fine-detail measure."""
    if min(y.shape) < 3:
        return float("nan")
    return float(np.var(laplacian(y.astype(np.float64))))


def compare_frames(ref_rgba, test_rgba):
    """Objective numbers for one test frame against the reference (HxWx4 uint16 or uint8, same size)."""
    identical = np.array_equal(ref_rgba[..., :3], test_rgba[..., :3])     # every stored value, not "close enough"
    r = to_float255(ref_rgba)
    t = to_float255(test_rgba)
    diff = np.abs(r - t)
    mse = float(np.mean(diff.astype(np.float64) ** 2))
    psnr = 99.0 if identical else 10 * math.log10(255 ** 2 / max(mse, 1e-12))
    yr = r[..., 0] * 0.2126 + r[..., 1] * 0.7152 + r[..., 2] * 0.0722
    yt = t[..., 0] * 0.2126 + t[..., 1] * 0.7152 + t[..., 2] * 0.0722
    mse_y = float(np.mean((yr - yt).astype(np.float64) ** 2))
    psnr_y = 99.0 if mse_y < 1e-10 else 10 * math.log10(255 ** 2 / mse_y)
    dmax = diff.max(axis=2)
    dr, dt = detail_energy(yr), detail_energy(yt)
    return {
        "identical": bool(identical), "psnr": psnr, "psnr_y": psnr_y, "ssim": ssim_luma(yr, yt),
        "mean_abs": float(diff.mean()), "max_abs": float(diff.max()),
        "pct_diff": float((dmax >= 0.25).mean() * 100), "pct_gt2": float((dmax > 2).mean() * 100),
        "pct_gt8": float((dmax > 8).mean() * 100),
        "noise_ref": noise_sigma(yr), "noise": noise_sigma(yt),
        "detail_pct": (dt / dr * 100.0) if dr and dr > 1e-9 else float("nan"),
    }


# ------------------------------------------------------------------ alignment
def _hann2(h, w):
    return np.outer(np.hanning(h), np.hanning(w)).astype(np.float64)


def phase_shift(ref_y, test_y, max_size=1024):
    """Sub-pixel shift (dx, dy) of test relative to ref: test(x, y) ≈ ref(x - dx, y - dy).

    Returns (dx, dy, confidence 0..1)."""
    h, w = ref_y.shape
    ch, cw = min(h, max_size), min(w, max_size)
    y0, x0 = (h - ch) // 2, (w - cw) // 2
    a = ref_y[y0:y0 + ch, x0:x0 + cw].astype(np.float64)
    b = test_y[y0:y0 + ch, x0:x0 + cw].astype(np.float64)
    win = _hann2(ch, cw)
    a = (a - a.mean()) * win
    b = (b - b.mean()) * win
    A, B = np.fft.fft2(a), np.fft.fft2(b)
    X = B * np.conj(A)
    R = X / (np.abs(X) + 1e-9)
    r = np.fft.ifft2(R).real                  # phase correlation: sharp peak -> robust integer shift
    py, px = np.unravel_index(int(np.argmax(r)), r.shape)
    peak = r[py, px]
    c = np.fft.ifft2(X).real                  # plain cross-correlation: smooth peak -> sub-pixel refinement
    best = (c[py, px], py, px)                 # refine the integer peak on the smooth surface (±2 px)
    for oy in range(-2, 3):
        for ox in range(-2, 3):
            yy, xx = (py + oy) % ch, (px + ox) % cw
            if c[yy, xx] > best[0]:
                best = (c[yy, xx], yy, xx)
    _v, py, px = best

    def sub(cm, c0, cp):
        den = cm - 2 * c0 + cp
        return 0.0 if abs(den) < 1e-12 else clamp(0.5 * (cm - cp) / den, -0.5, 0.5)

    fy = sub(c[(py - 1) % ch, px], c[py, px], c[(py + 1) % ch, px])
    fx = sub(c[py, (px - 1) % cw], c[py, px], c[py, (px + 1) % cw])
    dy = py + fy
    dx = px + fx
    if dy > ch / 2:
        dy -= ch
    if dx > cw / 2:
        dx -= cw
    rest = np.sort(r.ravel())[-6:-1].mean() if r.size > 6 else 0.0
    conf = float(clamp01((peak - rest) / max(peak, 1e-9)))
    return float(dx), float(dy), conf


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


def clamp01(v):
    return 0.0 if v < 0 else 1.0 if v > 1 else v


LAG_MIN_FRAMES = 24          # about a second: a match on fewer frames proves nothing
LAG_MIN_MOTION = 1.0         # grey levels (0..255) the liveliest parts must vary by; rounding alone gives 0.5


def _has_motion(frames):
    """Does anything move? Judged on the six thumbnail pixels that change the most, so a talking head in a wide
    shot counts and the coding noise of a still one does not."""
    return bool(np.sort(frames.std(axis=0), axis=None)[-6:].mean() >= LAG_MIN_MOTION)


def best_time_lag(ref_frames, test_frames, max_lag, allowed=None):
    """Find lag (in frames) so that test[n + lag] matches ref[n].

    ref_frames/test_frames: (N, h, w) float arrays of tiny greyscale thumbnails. allowed = (lowest, highest) lag
    that may be chosen; lags outside it are still looked at, and when one fits better the answer is unsure.
    Of equally good lags the one nearest the middle of `allowed` wins (nearest 0 without it). Too few frames or
    nothing moving: confidence 0.
    Returns (lag, confidence 0..1, cost)."""
    lo, hi = (-max_lag, max_lag) if allowed is None else (math.ceil(allowed[0]), math.floor(allowed[1]))
    middle = (lo + hi) // 2

    def norm(f):
        f = f.reshape(f.shape[0], -1).astype(np.float64)
        f = f - f.mean(axis=1, keepdims=True)
        sd = f.std(axis=1, keepdims=True)
        return f / np.maximum(sd, 1.0)

    R, T = norm(ref_frames), norm(test_frames)
    nr, nt = len(R), len(T)
    if nr < 3 or nt < 3:
        return middle, 0.0, float("inf")
    costs = {}
    min_overlap = max(3, min(nr, nt, LAG_MIN_FRAMES), min(nr, nt) // 3)
    for lag in range(-max_lag, max_lag + 1):
        i0 = max(0, -lag)
        i1 = min(nr, nt - lag)
        if i1 - i0 < min_overlap:
            continue
        d = np.abs(R[i0:i1] - T[i0 + lag:i1 + lag]).mean()
        costs[lag] = float(d)
    inside = {k: c for k, c in costs.items() if lo <= k <= hi}
    if not inside:
        return middle, 0.0, float("inf")
    least = min(inside.values())
    best = min((k for k, c in inside.items() if c <= least * 1.001 + 1e-6), key=lambda k: (abs(k - middle), k))
    c0 = costs[best]
    others = [c for k, c in costs.items() if abs(k - best) > 2]
    if not others or min(nr, nt) < LAG_MIN_FRAMES or not (_has_motion(ref_frames) and _has_motion(test_frames)):
        return best, 0.0, c0
    c1 = min(others)
    return best, float(clamp01((c1 - c0) / max(c1, 1e-9) * 2.0)), c0


# ------------------------------------------------------------------ black bars
# How dark a border must be to count as a bar: video level 24 (black is 16, white 235; the value FFmpeg's own
# bar detection uses), on the 0..255 scale frames are measured on here (black is 0). A fixed value on purpose,
# not a setting (Ali, 2026-12-01): judged over a whole video it fits any normally made file.
BAR_THRESHOLD = (24 - 16) * 255.0 / 219.0       # 9.3


def _dark_run(v, thresh, skip):
    """How many lines at the start of v are dark. Up to `skip` lit lines on the very edge (the stray line some
    encodes leave there) count as bar when a real dark run follows them."""
    lit = v >= thresh
    if not lit.any():
        return len(v)
    n = int(np.argmax(lit))
    if n == 0:
        for j in range(1, skip + 1):
            if not lit[j]:
                rest = lit[j:]
                m = int(np.argmax(rest)) if rest.any() else len(rest)
                return j + m if m >= 4 * skip else 0
    return n


NARROW_KEEP = 0.2             # a 9:16 phone video inside a 21:9 frame fills 24 % of it, inside a 16:9 one 32 %


def _narrow_bars(y, thresh, kx):
    """Side bars that together cover more than half the width (a phone video in a wide frame). Every row is then
    mostly black, so the columns are found first, from their bright end. A lit face or a doorway in a dark scene
    looks much the same, so all of this must hold, or the answer is None: the picture has the frame's full height,
    sits in the middle, its sides are straight, and both bars are evenly black. (left, right) or None."""
    h, w = y.shape
    sy = max(1, h // 640)
    bright, typical = np.percentile(y[::sy], (90, 50), axis=0)
    edges = []
    for v in (bright, typical):
        left, right = _dark_run(v, thresh, kx), _dark_run(v[::-1], thresh, kx)
        if left + right >= w:
            return None
        edges.append((left, right))
    (left, right), inner = edges[0], edges[1]
    near = max(4, round(w * 0.01))
    if max(inner[0] - left, inner[1] - right) > near or abs(left - right) > 2 * near:
        return None                           # sides that slant or fade (a spotlight), or not in the middle
    left, right = inner
    if min(left, right) < 4 or w - left - right < w * NARROW_KEEP:
        return None
    for bar in (y[::sy, near // 2:left - near // 2:2], y[::sy, w - right + near // 2:w - near // 2:2]):
        if bar.size == 0 or np.percentile(np.abs(bar - np.median(bar)), 95) > 1.5:
            return None                       # dark, but not black: part of the scene
    rows = np.median(y[:, left:w - right], axis=1)
    if _dark_run(rows, thresh, 2) + _dark_run(rows[::-1], thresh, 2) > h * 0.02:
        return None
    return left, right


def bar_sizes(y, thresh=BAR_THRESHOLD, min_keep=0.35):
    """Black bars of ONE frame of luma (0..255): (left, top, right, bottom) in pixels, or None when the frame is
    too dark to tell. A dark part of the picture at an edge reads as a bar here (too big, never too small) –
    which is why a whole video is judged from several frames, see combine_bars."""
    h, w = y.shape
    if h < 16 or w < 16:
        return None
    found = _usual_bars(y, thresh, min_keep)
    if found is None:
        if w > h:
            side = _narrow_bars(y, thresh, max(2, round(w * 0.002)))
            found = side and (side[0], 0, side[1], 0)
        elif h > w:                           # a wide film in an upright frame: the same, turned
            side = _narrow_bars(y.T, thresh, max(2, round(h * 0.002)))
            found = side and (0, side[0], 0, side[1])
    return found


def _usual_bars(y, thresh, min_keep):
    h, w = y.shape
    sx, sy = max(1, w // 640), max(1, h // 640)     # a row is judged on every sx-th pixel: plenty for a median
    kx, ky = max(2, round(w * 0.002)), max(2, round(h * 0.002))
    left = top = right = bottom = 0
    for _ in range(2):
        # typical brightness, so subtitles / a logo inside a bar do not count. The second pass looks only at
        # the picture found so far: bars on the other two sides no longer drag a row or column down
        rows = np.median(y[:, left:w - right:sx], axis=1)
        cols = np.median(y[top:h - bottom:sy, :], axis=0)
        top, bottom = _dark_run(rows, thresh, ky), _dark_run(rows[::-1], thresh, ky)
        left, right = _dark_run(cols, thresh, kx), _dark_run(cols[::-1], thresh, kx)
        if top + bottom >= h or left + right >= w:
            return None                   # the whole frame is dark – no decision possible
    if w - left - right < w * min_keep or h - top - bottom < h * min_keep:
        return None
    return (left, top, right, bottom)


def detect_bars(rgba, thresh=BAR_THRESHOLD, min_keep=0.35):
    """Find letterbox / pillarbox bars on one frame. Returns (x, y, w, h) of the picture area, or None."""
    y = luma709(rgba)
    found = bar_sizes(y, thresh, min_keep)
    if found is None:
        return None
    left, top, right, bottom = found
    return (left, top, y.shape[1] - left - right, y.shape[0] - top - bottom)


def combine_bars(per_frame):
    """Bars of a whole video from the bars of several of its frames (bar_sizes results; None = a dark frame).
    On each side the bar is the smallest one seen, after setting one frame in eight aside: a dark part of the
    picture can only make a frame's bar look bigger, and a full-frame studio logo in front of a letterboxed
    film is the odd one out. Returns ((left, top, right, bottom), frames used) or (None, 0)."""
    ok = [s for s in per_frame if s is not None]
    if not ok:
        return None, 0
    a = np.sort(np.asarray(ok, dtype=np.int64), axis=0)
    return tuple(int(v) for v in a[len(ok) // 8]), len(ok)


def shared_bars(bars, sizes, tol=0.004):
    """bars: {key: (left, top, right, bottom)} in pixels, sizes: {key: (w, h)}. Versions of one video often
    differ by a line or two about where a bar ends (soft or ringing edges). On each side, bars no more than
    `tol` of the frame bigger than the smallest of their group all become the largest of them, so the same
    picture area is compared. Really different framing (a bigger gap) is left alone."""
    out = {k: list(v) for k, v in bars.items()}
    for side in range(4):
        def frac(k):
            return bars[k][side] / sizes[k][side % 2]
        group = []
        for k in sorted(bars, key=frac) + [None]:
            if group and (k is None or frac(k) - frac(group[0]) > tol):
                f = frac(group[-1])
                for g in group:
                    out[g][side] = max(bars[g][side], math.ceil(f * sizes[g][side % 2] - 1e-6))
                group = []
            group.append(k)
    return {k: tuple(v) for k, v in out.items()}


# ------------------------------------------------------------------ scopes
def waveform_image(rgba, width=256, height=160):
    """Luma waveform as an (height, width) float array in 0..1 (row 0 = brightest level)."""
    y = luma709(rgba[..., :3])
    h, w = y.shape
    xs = (np.arange(w) * width // w)
    levels = np.clip((y / 255.0 * (height - 1)).round().astype(np.int32), 0, height - 1)
    idx = (levels * width + xs[None, :]).ravel()
    acc = np.bincount(idx, minlength=width * height).reshape(height, width).astype(np.float32)
    acc = acc[::-1]
    per_col = h
    acc = acc / (per_col * 0.06 + 1e-6) * (width / w if w > width else 1.0)
    return np.clip(acc ** 0.6, 0, 1)


def luma_histogram(rgba, bins=128):
    y = luma709(rgba[..., :3])
    hist, _ = np.histogram(y, bins=bins, range=(0, 255))
    return hist.astype(np.float64) / max(1, y.size)


def clipping_stats(rgba):
    rgb = to_float255(rgba)
    crushed = float(np.mean(rgb.max(axis=2) <= 2.5) * 100)
    clipped = float(np.mean(rgb.min(axis=2) >= 252.5) * 100)
    return crushed, clipped
