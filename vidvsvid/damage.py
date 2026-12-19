"""Banding and compression damage: what today's codecs and too few shades do to a picture.

Old codecs leave sharp squares (quality.py finds those). Newer ones smooth the squares' rims away and leave this:

* flats():  places that should be a smooth slope (sky, walls, skin, soft backgrounds) break up into flat pieces with
            steps between them. Too few shades (banding) and hard compression (blotches) both do it.
* patchy(): fine texture is wiped out in one small piece of the picture and kept in the next.

Both are pairwise: the two versions show the same picture, so what is uneven in one and even in the other was not
filmed. A version is only ever charged for what the other one shows to be wrong. Grain, softness, sharpening, more
contrast and the patterns of the picture itself are in both, or are even all over, and cost nothing."""
import math
from functools import lru_cache

import numpy as np

from . import detail

# ------------------------------------------------------------------ flat pieces where the picture is smooth
WIDE = 960                       # flat pieces are looked for in a picture this wide: no codec's squares fit it
CELL = 30                        # and judged in squares of this many of its pixels
RIM = 4                          # the outermost pixels are not looked at: films often have a dark line there, which codecs smear
CALM = 2.5 ** 2                  # variance a calm place has at most
EVEN_FLAT = .18                  # part of pure noise, or of any smooth slope with grain, that is as flat as a flat piece
APART = .3, .85                  # how far the two must be apart there (code values): steps of one shade are not, in full
STRANGE = 6.0                    # further apart than steps of 16 shades make them: subtitles or a logo that only one of them has
LETTERS = 2.5                    # the same for faint letters, where most of the place is alike
ALIKE = 2.0                      # drawn flat panels are flat in both: how much the other one's flatness excuses
WHITE = .0675                    # power that plain noise has at the sizes of flat pieces, for 1 in single pixels
COARSEST = .3                    # the same for grain after a codec or a blur, at most
MOVED = 12                       # pixels a part of the picture may sit elsewhere, besides a shift of the whole
AROUND = 3                       # cells across that are looked at for taller steps
TALLER = 1.2, 2.0                # times the power the other one may have there: no excuse yet, excused in full
FAR = 129                        # steps up to this far apart are seen there
FINEST = .2                      # speckle (sigma) added to both: it hides steps of one shade, which every plain 8-bit slope has
ENDS = 3.0, 252.0                # black and white that were cut off are flat for another reason


def _box(a, k):
    """Mean over k x k pixels, k odd (edges repeat)."""
    a = a.astype(np.float32)
    for ax in (0, 1):
        cut = (lambda p, i, j: p[i:j]) if ax == 0 else (lambda p, i, j: p[:, i:j])       # noqa: E731
        run = np.pad(a, [(k // 2, k // 2) if i == ax else (0, 0) for i in (0, 1)], mode="edge")
        size, total, done, n = a.shape[ax], None, 0, 1
        while True:                                                    # run: sums of n pixels, n = 1, 2, 4 ...
            if k & n:
                part = cut(run, done, done + size)
                total, done = part if total is None else total + part, done + n
            if 2 * n > k:
                break
            run = cut(run, 0, run.shape[ax] - n) + cut(run, n, None)
            n *= 2
        a = total / np.float32(k)
    return a


def _cells(a):
    h, w = (n // CELL for n in a.shape)
    return a[:h * CELL, :w * CELL].reshape(h, CELL, w, CELL).transpose(0, 2, 1, 3).reshape(h, w, CELL * CELL)


def _small(f, h, w):
    """The picture in h x w pixels, each the mean of what it covers."""
    if f.shape == (h, w):
        return f.astype(np.float32)
    ys, xs = (np.arange(n + 1) * m // n for n, m in ((h, f.shape[0]), (w, f.shape[1])))
    t = np.add.reduceat(np.add.reduceat(f, ys[:-1], 0), xs[:-1], 1)
    return (t / np.outer(np.diff(ys), np.diff(xs))).astype(np.float32)


@lru_cache(maxsize=4)
def _speckle(h, w):
    """The same faint noise for every version of one size."""
    return FINEST * np.random.default_rng(1).standard_normal((h, w), dtype=np.float32)


class Smooth:
    """One version's picture, made ready for flats()."""

    def __init__(self, f, h, w):
        self.a = np.pad(_small(f, h, w)[RIM:-RIM, RIM:-RIM], RIM, mode="edge")
        soft = _box(self.a, 9)
        level = _box(soft - 128, 9)
        self.calm = _box((soft - 128) ** 2, 9) - level ** 2 < CALM
        self.inside = (soft > ENDS[0]) & (soft < ENDS[1])
        self.fine = self.a - _box(self.a, 3)
        self.mid = _box(self.a, 5) - _box(self.a, 33)                  # sizes from 10 to 130 pixels of a Full HD picture
        self.wide = _box(self.a, 5) - _box(self.a, FAR)
        self.noise = float(np.sqrt(np.quantile(np.mean(_cells(self.fine) ** 2, 2), .25) / .889))
        edge = np.outer(np.hanning(h + 2)[1:-1], np.hanning(w + 2)[1:-1]).astype(np.float32)
        self.waves = np.fft.rfft2(self.mid * edge)
        self._slopes = {}

    def slope(self, k):
        """How steep the picture is at every pixel after smoothing it over k x k."""
        if k not in self._slopes:
            s = _box(self.a + _speckle(*self.a.shape), k)
            g = np.zeros_like(s)
            g[1:-1, 1:-1] = np.hypot(s[1:-1, 2:] - s[1:-1, :-2], s[2:, 1:-1] - s[:-2, 1:-1]) / 2
            self._slopes[k] = g
        return self._slopes[k]


def _shift(one, two):
    """Whole pixels by which the second picture sits to the right of and below the first."""
    a, b = one.mid, two.mid
    h, w = a.shape
    y, x = _peak(two.waves * np.conj(one.waves), (h, w))
    if max(abs(x) / w, abs(y) / h) > .25 or not (x or y):
        return 0, 0
    one, two = _overlap(a, b, x, y)
    return (x, y) if np.mean(np.abs(one - two)) < .95 * np.mean(np.abs(a - b)) else (0, 0)


def _peak(X, shape):
    """Phase correlation: (down, right) in whole pixels."""
    c = np.fft.irfft2(X / (np.abs(X) ** .6 + 1e-6), s=shape)
    return tuple(int(v) - n * (v > n / 2) for v, n in zip(np.unravel_index(np.argmax(c), shape), shape))


def _overlap(a, b, x, y):
    h, w = a.shape
    return (a[max(0, -y):h - max(0, y), max(0, -x):w - max(0, x)],
            b[max(0, y):h - max(0, -y), max(0, x):w - max(0, -x)])


def _placed(one, two):
    """A function that cuts the same part of the scene out of a map of the first and a map of the second picture. Copies
    cropped a little differently and enlarged again drift apart towards the corners, so the place is taken from nine
    parts of the picture: a shift and, if there is one, a zoom."""
    x, y = _shift(one, two)
    plain = lambda p, q: _overlap(p, q, x, y)                          # noqa: E731
    a, b = plain(one.mid, two.mid)
    h, w = (n // 3 for n in a.shape)
    if min(h, w) < 2 * CELL:
        return plain
    edge = np.outer(np.hanning(h + 2)[1:-1], np.hanning(w + 2)[1:-1]).astype(np.float32)
    found = []
    for r in range(3):
        for c in range(3):
            p, q = (v[r * h:(r + 1) * h, c * w:(c + 1) * w] for v in (a, b))
            d = _peak(np.fft.rfft2(q * edge) * np.conj(np.fft.rfft2(p * edge)), (h, w))
            if max(map(abs, d)) <= MOVED:
                found.append((((r + .5) * h, d[0]), ((c + .5) * w, d[1])))
    if len(found) < 6 or not any(d for part in found for _at, d in part):
        return plain
    lines = []
    for ax in (0, 1):                                                  # where = at + zoom * at + start, along each side
        at, d = np.array([part[ax] for part in found], float).T
        slope = [(d[j] - d[i]) / (at[j] - at[i]) for i in range(len(d)) for j in range(i) if abs(at[i] - at[j]) > 1]
        zoom = float(np.median(slope)) if slope else 0.0               # (the median: a part without content guesses)
        n = np.arange(a.shape[ax])
        lines.append(np.rint(n + zoom * n + np.median(d - zoom * at)).astype(int))
    rows, cols = ((v >= 0) & (v < n) for v, n in zip(lines, a.shape))
    if min(rows.mean(), cols.mean()) < .8:
        return plain
    (r0, r1), (c0, c1) = ((int(np.argmax(v)), len(v) - int(np.argmax(v[::-1]))) for v in (rows, cols))
    there = np.ix_(lines[0][r0:r1], lines[1][c0:c1])

    def both(p, q):
        p, q = plain(p, q)
        return p[r0:r1, c0:c1], q[there]
    p, q = both(one.mid, two.mid)
    return both if np.mean(np.abs(p - q)) < .95 * np.mean(np.abs(a - b)) else plain


def _coarse(calm, own, mid, fine, noise):
    """How strong grain is at the sizes of flat pieces, next to its strength in single pixels. Plain noise: .0675; grain
    that went through a codec or a blur is coarser and must not pass for steps. Read in the grainier version
    and in the difference of the two, where the picture itself puts the least on top of it."""
    if noise < .35:
        return WHITE
    use = calm.sum(2) > .6 * CELL * CELL
    if not use.any():
        return WHITE
    mids, fines = np.split(np.stack([(v * v * calm).sum(2)[use] for v in own]), 2)
    k = int(fines.sum(1).argmax())
    pairs = ((mids[k], fines[k]), ((mid * mid * calm).sum(2)[use], (fine * fine * calm).sum(2)[use]))
    return max(WHITE, min(COARSEST, *(1.25 * float(np.quantile(m / np.maximum(f, 1e-6), .25)) for m, f in pairs)))


def flats(a, b):
    """a, b: Smooth at one moment -> percent of the picture where a, and where b, is broken into flat pieces while the
    other one is smooth. Both are smoothed as far as the grainier one needs: what grain hides is not charged."""
    noise = max(a.noise, b.noise)
    k = 3 if noise < .35 else 5 if noise < .9 else 7 if noise < 1.6 else 9
    both = _placed(a, b)
    mid, fine = (_cells(np.subtract(*both(p, q))) for p, q in ((a.mid, b.mid), (a.fine, b.fine)))
    slopes = [_cells(g) for g in both(a.slope(k), b.slope(k))]
    inside = np.logical_and(*both(a.inside, b.inside))
    # how tall the steps are around here: where both are broken up, the one with the taller steps is the worse one
    either = _cells((np.logical_or(*both(a.calm, b.calm)) & inside).astype(np.float32))
    if not either.size:
        return 0.0, 0.0
    coarse = _coarse(either, (_cells(v) for v in (*both(a.mid, b.mid), *both(a.fine, b.fine))), mid, fine, noise)
    tall = [np.maximum(_box(((_cells(p) ** 2 - coarse * _cells(q) ** 2) * either).sum(2), AROUND), 0) / CELL ** 2 + APART[0] ** 2
            for p, q in zip(both(a.wide, b.wide), both(a.fine, b.fine))]
    out = []
    for j, calm in enumerate(both(a.calm, b.calm)[::-1]):
        # whether a place is calm is the other one's to say: the steps of strong banding look like edges
        calm = _cells(_box((calm & inside).astype(np.float32), 9) > .99)               # (not beside a real edge)
        n = calm.sum(2)
        use, n = n > .6 * CELL * CELL, np.maximum(n, 1)
        # how far they are apart at these sizes, less what grain alone puts there
        apart = np.sqrt(np.maximum(((mid * mid - coarse * fine * fine) * calm).sum(2) / n, 0))
        flat = []
        for g in (slopes[j], slopes[1 - j]):
            mean = (g * calm).sum(2) / n
            part = ((g < .5 * mean[..., None]) & calm).sum(2) / n
            flat.append(np.clip((part - EVEN_FLAT) / .62, 0, 1) * (mean > .06 / k))  # (flat all over: nothing to break up)
        blame = np.clip((apart - APART[0]) / (APART[1] - APART[0]), 0, 1) * use
        # (letters: most of the place is the same, a small part is far off; steps are off all over)
        far = apart * use
        letters = (far > LETTERS) & (np.median(np.abs(mid), 2) < .5 * apart)
        blame = blame * (_box((far > STRANGE) | letters, 3) < .01)
        other = tall[1 - j] / tall[j]
        blame = blame * np.clip((TALLER[1] - other) / (TALLER[1] - TALLER[0]), 0, 1)
        blame = blame * np.clip(flat[0] - ALIKE * np.minimum(other, 1) * flat[1], 0, 1)
        out.append(100 * float(blame.sum()) / max(1, use.size))
    return tuple(out)


def moment(pictures, pool=None):
    """pictures: {version: frame} at one moment -> {(a, b): flats()} for every pair."""
    names, run = list(pictures), pool.map if pool else map
    pairs = [(a, b) for i, a in enumerate(names) for b in names[i + 1:]]
    size = {}                                              # each pair at its own size: a third version changes nothing
    for a, b in pairs:
        h, w = (min(n) for n in zip(pictures[a].shape, pictures[b].shape))
        k = min(1.0, WIDE / max(h, w))
        size[a, b] = round(h * k), round(w * k)
    size = {ab: hw for ab, hw in size.items() if min(hw) >= 2 * CELL}                  # (too small to judge)
    need = sorted({(n, hw) for ab, hw in size.items() for n in ab}, key=str)
    made = dict(zip(need, run(lambda q: Smooth(pictures[q[0]], *q[1]), need)))
    found = run(lambda ab: flats(made[ab[0], size[ab]], made[ab[1], size[ab]]), list(size))
    return {**dict.fromkeys(pairs, (0.0, 0.0)), **dict(zip(size, found))}


def compare(pa, pb, pairs, moments):
    """What detail.compare() does not say about two versions: {"flats": (a, b), "patchy": (how much, who)}, for
    quality.score(). moments: their flats() at every sample point."""
    return {"flats": tuple(worst([m[j] for m in moments]) for j in (0, 1)), "patchy": patchy(pa, pb, pairs)}


def worst(values):
    """The mean of the worst third: damage comes and goes, and a viewer remembers where it was."""
    v = sorted(values, reverse=True)
    return float(np.mean(v[:max(1, round(len(v) / 3))])) if v else 0.0


# ------------------------------------------------------------------ texture wiped out in pieces
SIZES = range(0, 5)              # detail.BANDS that are looked at
WHOLE = .85                      # a size counts when both pictures are fine enough to hold all of it
SEEN = .08                       # power too faint to see
ENOUGH = 120                     # cells needed to judge one size of detail


def patchy(pa, pb, pairs):
    """pa, pb: detail's patches of two versions over all moments, pairs: their matches. Returns (how unevenly the two
    differ from place to place, in octaves of texture power, who is uneven: -1 = a, 1 = b).

    A filter, grain or a smaller picture changes equally strong texture equally everywhere. Compression keeps it here
    and wipes it out next door."""
    use = []
    for ta, tb, (mid, low, _share) in zip(pa, pb, pairs):
        if min(ta["shared"], tb["shared"]) < .3:
            continue
        if max(mid / math.sqrt(max(ta["own"] * tb["own"], 1e-9)), low / math.sqrt(max(ta["low"] * tb["low"], 1e-9))) >= .7:
            use.append((ta, tb))
    spread, owner, weight = [], [], []
    for i in SIZES:
        A, B, hazy = [], [], []
        waves = (detail.BANDS[i + 1] ** 2 - detail.BANDS[i] ** 2) * math.pi * detail.TILE ** 2 / 2 / detail.CELLS ** 2
        waves = max(6.0, waves)
        for ta, tb in use:
            if detail.BANDS[i + 1] * detail.TILE > WHOLE * min(ta["n"], tb["n"]) / 2:
                continue
            doubt = [(2 * np.maximum(t["cells"][i], 0) * t["noise"][i] + (t["noise"][i] * detail.CELL_W) ** 2) / waves
                     for t in (ta, tb)]
            A.append(ta["cells"][i] / detail.CELL_W)
            B.append(tb["cells"][i] / detail.CELL_W)
            hazy.append(SEEN + np.sqrt(doubt[0] + doubt[1]) / detail.CELL_W)
        if not A:
            continue
        A, B, hazy = (np.stack(v) for v in (A, B, hazy))
        seen = (np.maximum(A, B) > 3 * hazy) & (detail.CELL_W > .2)
        if seen.sum() < ENOUGH:
            continue
        a, b = (np.log2(np.maximum(v, 0) + hazy) for v in (A, B))
        more = a - b
        if abs(np.median(more[seen])) > 2:                             # next to nothing left of it in one of them
            continue
        size = (a + b) / 2                                             # equally strong texture is compared with its like
        like = np.digitize(size, np.quantile(size[seen], np.arange(1, 8) / 8))
        usual = np.array([np.median(more[seen & (like == j)]) if (seen & (like == j)).any() else 0.0 for j in range(8)])
        spread.append(1.4826 * float(np.median(np.abs((more - usual[like])[seen]))))
        # the uneven one jumps more from cell to cell than the picture does
        n = d = 0.0
        for ax in (1, 2):
            pair = np.delete(seen & np.roll(seen, -1, ax), -1, ax)
            ja, jb = np.diff(a, axis=ax)[pair], np.diff(b, axis=ax)[pair]
            w = 1 / (1 + (ja * ja + jb * jb) / 8)                      # (a real border between two textures says little)
            n += float(np.sum(w * (jb * jb - ja * ja)))
            d += float(np.sum(w * (ja - jb) ** 2))
        owner.append(min(1.5, max(-1.5, n / max(d, 1e-9))))
        weight.append(float(seen.sum()))
    if not spread:
        return 0.0, 0.0
    return float(np.average(spread, weights=weight)), min(1.0, max(-1.0, float(np.average(owner, weights=weight))))
