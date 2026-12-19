"""Which version of the same picture really holds more detail.

Every version is cut into the same patches and split into sizes of detail, counted in waves per picture width, so
a 4K and an HD copy are compared on the same scale. Five rules keep a bad copy from looking better than it is:

* only detail that moves with the picture counts (grain, noise and repeated frames do not);
* a stronger copy of the *same* detail (sharpening, contrast) is not more detail: only what the other version
  lacks counts;
* a version that has lost fine texture gets no credit for extra energy at even finer sizes;
* extra that does not hold what the other version shows there (compression dirt on a soft background) is no detail;
* patches that show something else (subtitles, logos, another shot) are left out.

Everything is pairwise: compare() says by how much one version beats one other."""
import math
from functools import lru_cache

import numpy as np

TILE = 0.09                                   # patch side, as a part of the picture's long side
COLS, ROWS = 6, 4
BANDS = (120., 170., 240., 340., 480., 680., 960., 1360., 1920.)      # waves per picture long side
WEIGHT = np.array([.8, 1., 1., 1., 1., .9, .8, .6])                   # how much each size matters to a viewer
N_BANDS = len(BANDS) - 1
CELLS = 6                                     # a patch is judged in 6 x 6 cells
FLOOR = 0.08                                  # power (8-bit code values squared) that is too faint to see


def boxes(w, h, k=0, half=False):
    """Patch rectangles (x, y, side) for sample point k: the same places in every version, moved a little from
    point to point so that the whole picture gets looked at. half: every second patch (the others next time)."""
    long = max(w, h)
    s = max(32, int(round(TILE * long)))
    s = min(s, h // 2, w // 2)
    s -= s % 2
    c, r = (COLS, ROWS) if w >= h else (ROWS, COLS)
    ox = (.5 + k * .618034) % 1 - .5
    oy = (.5 + k * .754878) % 1 - .5
    out = []
    for j in range(r):
        for i in range(c):
            if half and (i + j + k) % 2:
                continue
            x = (i + .5 + ox) / c * w - s / 2
            y = (j + .5 + oy) / r * h - s / 2
            out.append((int(round(min(max(0, x), w - s))), int(round(min(max(0, y), h - s))), s))
    return out


# ------------------------------------------------------------------ spectra
@lru_cache(maxsize=16)
def _window(n):
    a = np.hanning(n + 2)[1:-1].astype(np.float32)
    w = np.outer(a, a)
    return w, float(1 / math.sqrt(n * n * np.sum(w * w))), float(w.sum())


@lru_cache(maxsize=16)
def _freqs(n):
    """(ky, kx) in waves per patch, the radius in waves per picture, and how often each half-plane bin counts."""
    ky = np.fft.fftfreq(n, 1 / n)[:, None].astype(np.float32)
    kx = np.arange(n // 2 + 1, dtype=np.float32)[None]
    m = np.full((1, n // 2 + 1), 2., np.float32)
    m[0, 0] = 1
    if n % 2 == 0:
        m[0, -1] = 1
    r = np.hypot(ky, kx) / TILE
    return np.broadcast_to(ky, r.shape), np.broadcast_to(kx, r.shape), r, np.broadcast_to(m, r.shape)


def _spectrum(t):
    """Windowed spectrum of a patch, scaled so that its power is the patch's mean square in code values."""
    w, k, total = _window(t.shape[0])
    return np.fft.rfft2((t - float(np.sum(t * w)) / total) * w).astype(np.complex64) * k


def _lowest(F, n, m):
    """The m x m lowest frequencies of an n x n spectrum (n, m even)."""
    if n == m:
        return F
    h = m // 2
    G = np.zeros((m, h + 1), F.dtype)
    G[:h] = F[:h, :h + 1]
    G[-h + 1:] = F[-h + 1:, :h + 1]
    return G


def _power(A, B, n, lo, hi):
    """Power A and B have in common between lo and hi waves per picture."""
    _ky, _kx, r, m = _freqs(n)
    s = (r >= lo) & (r < hi)
    return float(np.sum((A[s] * np.conj(B[s])).real * m[s]))


def _offset(X, n):
    """Small shift (parts of a patch) between two pictures from the phase of X = A * conj(B)."""
    ky, kx, r, _m = _freqs(n)
    tx = ty = 0.0
    for lim in (60., 120., 240.):
        s = (r > 8) & (r < lim)
        kxs, kys, xs = kx[s], ky[s], X[s]
        a = np.angle(xs * np.exp(-2j * np.pi * (kxs * tx + kys * ty))) / (2 * np.pi)
        w = np.abs(xs) * (np.abs(a) < .3)
        m = np.array([[np.sum(w * kxs * kxs), np.sum(w * kxs * kys)],
                      [np.sum(w * kxs * kys), np.sum(w * kys * kys)]], dtype=np.float64) + 1e-9 * np.eye(2)
        d = np.linalg.solve(m, np.array([np.sum(w * kxs * a), np.sum(w * kys * a)], dtype=np.float64))
        tx, ty = tx + float(d[0]), ty + float(d[1])
    return tx, ty


def _shifted(F, n, tx, ty):
    ky, kx, _r, _m = _freqs(n)
    return F * np.exp(2j * np.pi * (kx * tx + ky * ty)).astype(np.complex64)


# ------------------------------------------------------------------ one version at one place in time
def repeated_pixels(f):
    """(n, y, x): the picture was enlarged by repeating every pixel n times (2.5: two or three times), the groups
    starting at y, x. (1, 0, 0) for a normal picture."""
    for n in (4, 3, 2):
        at = []
        for a in (f, f.T):
            d = np.abs(np.diff(a[::3], axis=1))
            m = d[:, :d.shape[1] // n * n].reshape(len(d), -1, n).mean((0, 1))
            k = int(np.argmax(m))
            if np.delete(m, k).mean() > .5 * m[k] or m[k] < .2:
                break
            at.append((k + 1) % n)
        if len(at) == 2:
            return n, at[1], at[0]
    (sx, x), (sy, y) = _uneven_repeat(f), _uneven_repeat(f.T)
    if sx and sy and abs(sx / sy - 1) < .02:
        return sx, y, x
    return 1, 0, 0


def _uneven_repeat(a):
    """(s, start) when the columns of a were repeated s times on average (1.4 to 4.2), s not whole; else (0, 0). Such
    a picture changes only at every s-th column, which a natural one never does."""
    d = np.abs(np.diff(a[::3], axis=1)).mean(0).astype(np.float64)
    n = len(d)
    if n < 100:
        return 0, 0
    d = d / (np.convolve(d, np.ones(25) / 25, "same") + .05)
    w = d * np.hanning(n)
    D = np.abs(np.fft.rfft(w, 8 * n)) / max(1e-9, w.sum())
    lo, hi = int(.23 * 8 * n), int(.498 * 8 * n)
    k = lo + int(np.argmax(D[lo:hi]))
    if D[k] < .3:
        return 0, 0
    still = float(np.mean(d < .35 * np.max([np.roll(d, j) for j in range(-3, 4)], 0)))
    s = min((8 * n / k, 8 * n / (8 * n - k)), key=lambda v: abs(1 - 1 / v - still))
    if not 1.4 <= s <= 4.2 or abs(1 - 1 / s - still) > .15:
        return 0, 0
    at = np.angle(np.sum(w * np.exp(2j * np.pi * np.arange(n) / s))) / (2 * np.pi) * s      # where it changes
    return s, (at + 1) % s


def _one_each(f, s, y, x):
    """One pixel from the middle of every repeated group."""
    rows, cols = (np.arange(at + s / 2, n - .01, s).astype(int) for n, at in ((f.shape[0], y), (f.shape[1], x)))
    return f[np.ix_(rows, cols)]


def _shrink(f, n, y=0, x=0):
    h, w = (f.shape[0] - y) // n * n, (f.shape[1] - x) // n * n
    return f[y:y + h, x:x + w].reshape(h // n, n, w // n, n).mean((1, 3))


class View:
    """One version at one sample point: the frame there, the next one that is really different, and one about a
    third of a second later. frames: consecutive frames, the last one being the later one."""

    def __init__(self, frames, fps=25.0, repeat=(1, 0, 0), at=(0.0, 0.0)):
        """at: how far Tune moves the picture right and down, as parts of its width and height."""
        if repeat[0] > 1:
            frames = [(_shrink if repeat[0] == int(repeat[0]) else _one_each)(f, *repeat) for f in frames]
        self.fps, self.at = fps, at
        self.first = frames[0]
        near = frames[1:-1] if len(frames) > 2 else frames[1:]
        d = [float(np.mean(np.abs(f[::4, ::4] - self.first[::4, ::4]))) for f in near]
        top = max(d, default=0.0)
        self.next = next((f for f, e in zip(near, d) if e > max(.35 * top, .02)), near[-1] if near else self.first)
        self.later = frames[-1]
        far = float(np.mean(np.abs(self.later[::4, ::4] - self.first[::4, ::4])))
        if top < .12 * far:                              # every near one only repeats the first (with its grain)
            self.next = self.later
        self.still = top <= .02 and far <= .02
        self.q = max(1, int(round(max(self.first.shape) / 640)))
        self.small = {id(f): _shrink(f, self.q) for f in (self.first, self.next, self.later)}

    def movement(self, box, f):
        """Whole-pixel movement of the picture around a patch from the first frame to frame f."""
        a, b, q = self.small[id(self.first)], self.small[id(f)], self.q
        x, y, s = box
        n = 96 if s >= 60 else 48
        x0 = int(min(max(0, (x + s / 2) / q - n / 2), max(0, a.shape[1] - n)))
        y0 = int(min(max(0, (y + s / 2) / q - n / 2), max(0, a.shape[0] - n)))
        a, b = a[y0:y0 + n, x0:x0 + n], b[y0:y0 + n, x0:x0 + n]
        w = np.outer(np.hanning(a.shape[0]), np.hanning(a.shape[1]))
        X = np.fft.rfft2((b - b.mean()) * w) * np.conj(np.fft.rfft2((a - a.mean()) * w))
        c = np.fft.irfft2(X / (np.abs(X) ** .6 + 1e-6), s=a.shape)
        dy, dx = divmod(int(np.argmax(c)), c.shape[1])
        dy -= c.shape[0] * (dy > c.shape[0] / 2)
        dx -= c.shape[1] * (dx > c.shape[1] / 2)
        return dx * q, dy * q

    def follow(self, box, F0, f, start):
        """The same piece of picture in frame f: (its spectrum lined up with F0, the movement in pixels)."""
        x, y, s = box
        h, w = f.shape

        def cut(dx, dy):
            x1, y1 = min(max(0, x + dx), w - s), min(max(0, y + dy), h - s)
            return _spectrum(f[y1:y1 + s, x1:x1 + s]), x1 - x, y1 - y
        F, dx, dy = cut(*start)
        for _ in range(2):
            tx, ty = _offset(F0 * np.conj(F), s)
            px, py = int(round(tx * s)), int(round(ty * s))
            if (px == 0 and py == 0) or max(abs(px), abs(py)) > .4 * s:
                break
            F, dx, dy = cut(dx + px, dy + py)
        return _shifted(F, s, *_offset(F0 * np.conj(F), s)), (dx, dy)


@lru_cache(maxsize=64)
def _band_grid(n, i):
    """For band i of an n x n patch: (size of the small picture that holds it, its mask on the low frequencies)."""
    lo, hi = BANDS[i], BANDS[i + 1]
    m = int(math.ceil((2 * hi * TILE + 2) / CELLS / 2)) * CELLS * 2
    m = min(m, n - n % 2) // (2 * CELLS) * 2 * CELLS
    r = _freqs(m)[2]
    return m, ((r >= lo) & (r < hi)).astype(np.float32)


def _cells(A, B, n, i):
    """Power A and B share in band i, per cell, scaled as if the whole patch looked like that cell."""
    m, mask = _band_grid(n, i)
    a = np.fft.irfft2(_lowest(A, n, m) * mask, s=(m, m))
    b = a if B is A else np.fft.irfft2(_lowest(B, n, m) * mask, s=(m, m))
    c = m // CELLS
    return (a * b).reshape(CELLS, c, CELLS, c).sum((1, 3)) * float(m * m * CELLS * CELLS)


_edge = np.array([np.mean(np.hanning(CELLS * 8 + 2)[1:-1][i * 8:i * 8 + 8] ** 2) for i in range(CELLS)])
CELL_W = np.outer(_edge, _edge) / np.mean(np.outer(_edge, _edge))     # how much of each cell the window lets through
_USE = CELL_W.ravel() > .2


def _has(n, i):
    """Does a patch of n pixels reach band i? Along its diagonals a picture holds finer detail than along its sides."""
    return BANDS[i] * TILE <= n / 2 + 1


def patch(view, box):
    """What one version shows in one patch."""
    x, y, s = box
    F0 = _spectrum(view.first[y:y + s, x:x + s])
    F1, m1 = view.follow(box, F0, view.next, view.movement(box, view.next))
    F9, m9 = view.follow(box, F0, view.later, view.movement(box, view.later))
    own, c1, c9 = (_power(F0, F, s, 25, 120) for F in (F0, F1, F9))
    far = c9 > .8 * c1
    return {"n": s, "F0": F0, "G": F9 if far else F1, "own": own, "shared": c1, "kept": max(c1, c9),
            "low": _power(F0, F0, s, 8, 60), "moves": (m1, m9),
            "wide": max(view.first.shape), "fps": view.fps}


def _finish(t):
    """Adds the per-band numbers to a patch."""
    n, F0, G = t["n"], t["F0"], t["G"]
    t["cells"], t["noise"], t["power"] = [], [], []
    for i in range(N_BANDS):
        if not _has(n, i):
            t["cells"].append(None)
            t["noise"].append(0.0)
            t["power"].append((0.0, 0.0))
            continue
        ab = _cells(F0, G, n, i)
        aa = (_cells(F0, F0, n, i) + _cells(G, G, n, i)) / 2
        t["cells"].append(ab)
        t["noise"].append(float(max(0.0, np.mean(aa - ab))))
        t["power"].append((float(ab.mean()), float(aa.mean())))
    d = (np.abs(F0) ** 2 + np.abs(G) ** 2) / 2 - (F0 * np.conj(G)).real
    _ky, _kx, r, m = _freqs(n)
    t["grain"] = float(np.sum((d * m)[r >= 120]))
    return t


def _thumb(f, h, w):
    """The picture in h x w squares, each the mean of its pixels."""
    ys, xs = (np.arange(n + 1) * m // n for n, m in ((h, f.shape[0]), (w, f.shape[1])))
    t = np.add.reduceat(np.add.reduceat(f, ys[:-1], 0), xs[:-1], 1) / np.outer(np.diff(ys), np.diff(xs))
    return t - t.mean()


def _thumbs(f, g, w):
    w = min(w, f.shape[1], g.shape[1])
    h = max(1, min(int(round(w * f.shape[0] / f.shape[1])), f.shape[0], g.shape[0]))
    return _thumb(f, h, w), _thumb(g, h, w)


def alike(f, g):
    """Do two frames show the same scene, at a glance? None when there is nothing to see in either."""
    a, b = _thumbs(f, g, 64)
    (la, ma, ha), (lb, mb, hb) = (np.quantile(t, [.1, .5, .9]) for t in (a, b))
    span = max(ha - la, hb - lb)
    if span < 3:
        return None
    gain = min(1.6, max(1 / 1.6, (ha - la) / max(hb - lb, 1e-6)))        # (another contrast is still the same scene)
    return float(np.mean(np.abs((a - ma) - gain * (b - mb)) > max(3, .2 * span))) < .3


def placement(f, g, tuned=(0.0, 0.0)):
    """How far picture g sits to the right of and below picture f, as parts of its width and height (a copy that
    was shifted or cut differently). (0, 0) when that does not make them fit clearly better. tuned: what Tune says."""
    a, b = _thumbs(f, g, 256)
    h, w = a.shape
    if min(h, w) < 16:
        return tuned
    edge = np.outer(np.hanning(h + 2)[1:-1], np.hanning(w + 2)[1:-1])
    X = np.fft.rfft2(b * edge) * np.conj(np.fft.rfft2(a * edge))
    dy, dx = divmod(int(np.argmax(np.fft.irfft2(X / (np.abs(X) ** .6 + 1e-6), s=a.shape))), w)
    dy, dx = dy - h * (dy > h / 2), dx - w * (dx > w / 2)
    if max(abs(dx) / w, abs(dy) / h) > .25:
        dx = dy = 0

    def fit(x, y):
        p = a[max(0, -y):h - max(0, y), max(0, -x):w - max(0, x)]
        q = b[max(0, y):h - max(0, -y), max(0, x):w - max(0, -x)]
        p, q = p - p.mean(), q - q.mean()
        return float((p * q).sum() / math.sqrt(float((p * p).sum() * (q * q).sum()) + 1e-6))
    ux, uy = int(round(tuned[0] * w)), int(round(tuned[1] * h))
    if max(abs(ux) / w, abs(uy) / h) > .6:
        ux = uy = 0
    start = fit(0, 0)
    best = max(start + .02, fit(dx, dy))
    if (ux or uy) and fit(ux, uy) >= best - .02:
        return tuned
    return (dx / w, dy / h) if best > start + .02 else (0.0, 0.0)


def measure(views, k=0, half=False, pool=None):
    """views: {version: View} at one sample point. Returns (patches {version: [patch]}, pairs {(a, b): [match]})."""
    names = list(views)
    run = pool.map if pool else map
    at, inside = {}, None
    one = views[names[0]]
    for n, v in views.items():
        h, w = v.first.shape
        dx, dy = (0.0, 0.0) if n == names[0] else placement(one.first, v.first, (one.at[0] - v.at[0], one.at[1] - v.at[1]))
        here = [(x + round(dx * w), y + round(dy * h), s) for x, y, s in boxes(w, h, k, half)]
        ok = [-.3 * s <= x <= w - .7 * s and -.3 * s <= y <= h - .7 * s for x, y, s in here]
        inside = ok if inside is None else [p and q for p, q in zip(inside, ok)]
        at[n] = [(int(min(max(0, x), w - s)), int(min(max(0, y), h - s)), s) for x, y, s in here]
    at = {n: [b for b, ok in zip(v, inside) if ok] for n, v in at.items()}      # only what every version shows
    got = dict(zip(names, run(lambda n: [patch(views[n], b) for b in at[n]], names)))
    list(run(lambda n: [_finish(t) for t in got[n]], names))
    pairs = {(a, b): [_match(x, y) for x, y in zip(got[a], got[b])]
             for i, a in enumerate(names) for b in names[i + 1:]}
    for ts in got.values():
        for t in ts:
            del t["F0"], t["G"]
    return got, pairs


def _match(ta, tb):
    """What the same patch of two versions has in common: (coarse power, lowest power, per-band cells). The cells hold
    what each version's first frame shares with the other one's later frame: like the detail they are compared with,
    only what lasts. (Sharing the first frames alone counts more than lasts in a moving shot: all looked the same.)"""
    n = min(ta["n"], tb["n"])
    A, B, GA, GB = (_lowest(t[k], t["n"], n) for k in ("F0", "G") for t in (ta, tb))
    tx, ty = _offset(A * np.conj(B), n)
    if max(abs(tx), abs(ty)) < .12:
        B, GB = _shifted(B, n, tx, ty), _shifted(GB, n, tx, ty)
    return (_power(A, B, n, 25, 120), _power(A, B, n, 8, 60),
            [(_cells(A, GB, n, i) + _cells(GA, B, n, i)) / 2 if _has(n, i) else None for i in range(N_BANDS)])


# ------------------------------------------------------------------ one pair of versions
def _pinned(ta, tb):
    """A patch with hardly any picture in it that moves in one version and not in the other: noise that stands
    still holds it in place, so it says nothing about detail."""
    if max(ta["shared"], tb["shared"]) > 2 or abs(ta["fps"] - tb["fps"]) > .01 * ta["fps"]:
        return False
    d = max(abs(p / ta["wide"] - q / tb["wide"]) for a, b in zip(ta["moves"], tb["moves"]) for p, q in zip(a, b))
    return d * ta["wide"] > 2.5


def compare(pa, pb, pair):
    """pa, pb: the patches of two versions over all sample points; pair: their _match results. Returns
    {"matched", "patches": how many patches could be compared and how many had a picture in them,
     "detail": halvings of detail b lacks (negative: a lacks them),
     "edges": halvings by which a's edges are stronger although both hold the same detail (sharpening, focus)}."""
    use, rich, lone = [], 0, 0
    for ta, tb, (mid, low, share) in zip(pa, pb, pair):
        if max(ta["shared"], tb["shared"]) < .3 or _pinned(ta, tb):
            continue
        if min(ta["shared"], tb["shared"]) < .1:             # a subtitle or logo on an empty part of one of them
            lone += 1
            continue
        rich += 1
        ca, cb = ta["own"], tb["own"]
        cc = mid / math.sqrt(max(ca * cb, 1e-9))
        if max(cc, low / math.sqrt(max(ta["low"] * tb["low"], 1e-9))) < .7:
            continue
        g = min(1.6, max(1 / 1.6, math.sqrt(ca / max(cb, 1e-9))))
        if ca / g + cb * g - 2 * mid > .6 * min(ca, cb) + 15:
            continue                                     # something is drawn over one of them
        use.append((ta, tb, share, cc, math.sqrt(max(ta["shared"], 1e-6) / max(tb["shared"], 1e-6))))
    rich += lone if lone > 2 * rich else 0               # more than a few subtitles: one shows something else
    res = {"matched": len(use), "patches": rich, "detail": 0.0, "edges": 0.0}
    if not use:
        return res
    sure = [q for *_x, cc, q in use if cc > .9]
    usual = float(np.median(sure)) if sure else 1.0      # contrast of a against b, taken out below
    rng = np.random.default_rng(1)
    rows = []
    for i in range(N_BANDS):
        rows.append(_band(i, use, usual, rng, rows))
    return {**res, **_sum_up(rows, [_lasting(p, n_bands=N_BANDS) for p in (pa, pb)])}


def _lasting(patches, n_bands):
    """Per band: the part of a version's detail that stays from frame to frame."""
    p = np.array([t["power"] for t in patches]).reshape(-1, n_bands, 2).sum(0)
    return np.clip(p[:, 0] / np.maximum(p[:, 1], 1e-6), 0, 1)


def _band(i, use, usual, rng, rows):
    """One size of detail over all patches -> dict: f = how much stronger a's clearest detail is (halvings),
    t = fine texture a has on top of that, c = how far the two agree, w = how much there is to see, fall = how
    much weaker than the next coarser size it is, p = power (last two for a and b)."""
    dof = max(6.0, (BANDS[i + 1] ** 2 - BANDS[i] ** 2) * math.pi * TILE ** 2 / 2 / CELLS ** 2)   # waves per cell
    ZA, ZB, SG, BUSY, BOTH, moving = [], [], [], [], [], 0
    for ta, tb, common, cc, q in use:
        ea, eb = ta["cells"][i], tb["cells"][i]
        if ea is None and eb is None:
            continue
        q = min(usual * 1.6, max(usual / 1.6, q)) if cc > .9 else usual
        za = np.zeros((CELLS, CELLS)) if ea is None else ea / q
        zb = np.zeros((CELLS, CELLS)) if eb is None else eb * q
        na, nb = ta["noise"][i] / q, tb["noise"][i] * q
        sa, sb = (np.sqrt((2 * np.maximum(z, 0) * n + (n * CELL_W) ** 2) / dof) for z, n in ((za, na), (zb, nb)))
        # each version also gets the other's uncertainty, so a grainy one has neither an advantage nor a handicap
        ZA.append(za + sb * rng.standard_normal(za.shape))
        ZB.append(zb + sa * rng.standard_normal(zb.shape))
        SG.append(np.hypot(sa, sb))
        BUSY.append(sum((x["cells"][0] for x in (ta, tb) if x["cells"][0] is not None), np.zeros((CELLS, CELLS))))
        moving += all(max(map(abs, x["moves"][1])) > .0015 * x["wide"] for x in (ta, tb))
        BOTH.append(np.zeros((CELLS, CELLS)) if common[i] is None else common[i])
    if not ZA:
        return {"f": 0., "t": 0., "c": 1., "w": 0., "fall": (0., 0.), "p": (0., 0.), "real": 1.}
    za, zb, sg, busy, both = (np.stack(v).reshape(len(v), -1)[:, _USE].ravel() for v in (ZA, ZB, SG, BUSY, BOTH))
    wc = np.tile(CELL_W.ravel()[_USE], len(ZA))
    least = FLOOR * wc + sg
    a, b = np.maximum(za, 0) + least, np.maximum(zb, 0) + least
    step = .5 * np.log2(a / b)
    seen = np.maximum(np.maximum(za, zb) / wc, 0)
    w = seen / (seen + .5)
    top = np.sqrt(a * b) / wc
    f = float(np.median(step[top >= np.quantile(top, .85)]))
    big = np.maximum(za, zb) > 3 * least
    if big.sum() <= 40:
        big[:] = True
    lo, hi = np.quantile(step, [.05, .95])
    sure = _holds(za, zb, both, wc, f)
    finer = (np.clip(step, lo, hi) - f) * sure
    g = float(np.average((np.clip(step, lo, hi) * sure)[big], weights=w[big] + 1e-6))     # the whole lead, doubt = none
    t = float(np.average(finer[big], weights=w[big] + 1e-6))
    c = float(np.clip(both.sum() / math.sqrt(max(1e-6, max(za.sum(), 0) * max(zb.sum(), 0))), 0, 1))
    p = tuple(max(float(z.sum() / wc.sum()), 0) + .02 for z in (za, zb))
    # In a shot without movement, noise that stands still looks like detail. But detail is strongest where the
    # picture is busy anyway, and such noise is not.
    more = (za - zb) * (1 if f + t > 0 else -1) / wc
    real = float(np.corrcoef(_ranks(more), _ranks(busy / wc))[0, 1]) / .15
    real = max(moving / len(ZA), min(1.0, max(0.0, real)))
    before = rows[-1]["p"] if rows and rows[-1]["p"][0] else p
    return {"f": f, "t": t, "g": g, "c": c, "w": float(w.mean()), "p": p, "real": real,
            "fall": tuple(.5 * math.log2(x / y) for x, y in zip(before, p))}


def _holds(za, zb, both, wc, f):
    """Per cell, 0 to 1: can "more" in cells of this strength be believed? Where the edges speak for the other version
    (f), the one with more must still hold what that one shows there. Real detail comes on top of it; the dirt of hard
    compression, on a soft background, stands in its place."""
    size = (za + zb) / wc
    at = np.digitize(size, np.quantile(size, np.arange(1, 8) / 8))
    a, b, x = (np.bincount(at, v, 8) for v in (za, zb, both))
    least = .02 * np.bincount(at, wc, 8) + 1e-9          # too little to see: nothing the other one would have to hold
    holds = np.clip(((x + least) / (np.maximum(np.minimum(a, b), 0) + least) - .4) / .4, 0, 1)
    more = np.clip(.5 * np.log2((np.maximum(a, 0) + least) / (np.maximum(b, 0) + least)) / .1, -1, 1)
    against = np.clip(1 - more * f / .1, 0, 1)           # (equal cells speak for neither, so the order can't matter)
    return (1 - against * (1 - holds))[at]


def _ranks(v):
    r = np.empty(len(v))
    r[np.argsort(v)] = np.arange(len(v))
    return r


def _sum_up(rows, lasting):
    w = np.array([r["w"] for r in rows]) * WEIGHT
    won = np.zeros(len(rows))
    edges = np.zeros(len(rows))
    lost, weight, boost = 0.0, 1e-6, 0.0                 # lost > 0: b has lost fine texture that a still has
    lacks = [0.0, 0.0]                                   # how much of the other's coarser detail a and b do not have
    alive = [1.0, 1.0]
    for i, r in enumerate(rows):
        f, t, c = r["f"], r["t"], r["c"]
        new = 1 - c * c                                  # the part one version has and the other has not
        texture = math.copysign(max(0.0, abs(t) - .02 - .2 * abs(f)), t)
        g = r.get("g", f + t)
        gain = min(2.0, max(-2.0, g)) * r["real"]
        texture *= r["real"] if texture * gain > 0 else 1.0
        for j in (0, 1):                                 # an enlarged picture: next to nothing from some size on
            alive[j] *= min(1.0, max(0.0, (1.5 - r["fall"][j]) / .4))
        if c > .75:                                      # stronger edges without more texture between them: a filter
            boost = math.copysign(max(0.0, abs(f) - 2 * max(0.0, math.copysign(t, t * f))), f)
        if c <= .95 and boost * gain > 0:                # already stronger everywhere: that part is sharpening
            gain = math.copysign(max(0.0, abs(gain) - .6 * abs(boost)), gain)
        j = 0 if gain > 0 else 1
        weak = r["p"][1 - j]
        near = weak / (weak + .1 + .03 * r["p"][j])       # (faint leftovers are no detail of their own)
        kept = min(1.0, c * 2 ** abs(gain)) ** 2         # how much of the weaker one's detail the stronger has too
        gain *= min(1.0, lasting[j][i] / .15) * alive[j] * _not_noise(rows, i, j) * (1 - near + near * kept)
        if i and gain * lost < 0:
            # doubtful, unless the other version has next to nothing of this size
            doubt = min(1.0, abs(lost) / weight / .03) * min(1.0, 4 * weak / r["p"][j])
            gain *= 1 - doubt
        # More at the fine sizes, but not all of the other's coarser detail: a poor copy made stronger. (No doubt where
        # the other one has nothing of this size.)
        doubt = min(1.0, max(0.0, (lacks[j] / weight - .04) / .15))
        gain *= 1 - doubt * min(1.0, 8 * max(0.0, weak - .02) / max(r["p"][j], .02))
        for k, lead in enumerate((g, -g)):               # (what the other one hardly has can't be lacking)
            lacks[k] += w[i] * (1 - min(1.0, c * 2 ** lead)) * min(1.0, 4 ** -lead)
        won[i] = new * gain + (1 - new) * texture
        edges[i] = (1 - new) * f
        lost += min(1.0, max(0.0, (c - .75) / .2)) * texture * w[i]
        weight += w[i]
    won *= min(1.0, max(0.0, (float(w.sum()) - .5) / .3))     # hardly anything to see (a very dark shot): no verdict
    total = float(w.sum()) + .5
    ahead, crisp = float((won * w).sum()) / total, float((edges * w).sum()) / total
    if ahead * crisp > 0:
        # Strong sharpening leaves a trace of false detail behind. It makes edges stronger, not the fine texture
        # between them; where the other version was compressed too hard, that texture is weaker as well.
        both = w * [r["c"] > .9 for r in rows]
        fine = float((both * [r["t"] for r in rows]).sum()) / (float(both.sum()) + 1e-6) * math.copysign(1, crisp)
        filtered = min(1.0, max(0.0, 1 - fine / .08))
        trace = max(min(.03, .2 * (abs(crisp) - .06)), filtered * min(.1, .8 * (abs(crisp) - .1)), 0.0)
        ahead = math.copysign(max(0.0, abs(ahead) - trace), ahead)
    return {"detail": ahead, "edges": crisp}


def _not_noise(rows, i, j):
    """Real detail gets weaker towards the finest sizes; noise gets stronger. 1 = detail, 0 = noise."""
    d = [rows[k]["fall"][j] for k in (i, i + 1) if 0 < k < len(rows) and rows[k]["w"] > 0]
    return min(1.0, max(0.0, (min(d) + .45) / .35)) if d else 1.0
