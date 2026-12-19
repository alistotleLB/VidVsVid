"""The score job: reads the same places of every version, measures them and names the better one (or says why
it cannot). Runs on a worker thread; no window code here."""
import os
from concurrent.futures import ThreadPoolExecutor

from . import damage, detail, jobs, quality
from .util import fmt_tc


def hdr_mix_note(plan, names):
    """[the reason there is no winner] when some versions are HDR and others are not, else []. The score reads the
    stored picture, and an HDR signal stores contrast differently, so the two can't be measured alike."""
    hdr = [names[i] for i in sorted(plan) if plan[i].get("hdr")]
    sdr = [names[i] for i in sorted(plan) if not plan[i].get("hdr")]
    if not hdr or not sdr:
        return []

    def who(n):
        return (", ".join(n[:-1]) + " and " + n[-1] if len(n) > 1 else n[0]) + (" are" if len(n) > 1 else " is")
    return [f"{who(hdr)} HDR and {who(sdr)} not, so the score can't compare them fairly"]


MIN_PATCHES = 12                 # patches with a picture in them needed before detail can decide anything
MIN_MATCH = 0.4                  # part of them that must show the same thing in both versions


def file_stamp(path):
    """What tells a file apart from its later self (it was still downloading, or was replaced)."""
    try:
        st = os.stat(path)
        return st.st_size, st.st_mtime_ns
    except OSError:
        return None


def _common(spans):
    """The parts of the timeline every version has data for."""
    common = [(0.0, float("inf"))]
    for sp in spans:
        common = [(max(a, c), min(b, d)) for a, b in common for c, d in sp if min(b, d) - max(a, c) > 0.2]
    return [(max(0.0, a), b) for a, b in common if b > max(0.0, a) + 0.2]


def _places(common, n):
    """n sample times spread over the usable parts, a little away from each part's ends. Not evenly spaced, so a
    flicker or a repeat in the video can't fall in step with them."""
    inner = [(a + min(0.3, (b - a) * 0.1), b - min(0.6, (b - a) * 0.3)) for a, b in common]
    total = sum(b - a for a, b in inner)
    out = []
    for k in range(n):
        pos = (k + 0.5 + 0.5 * ((k * 0.618034) % 1 - 0.5)) / n * total
        for a, b in inner:
            if pos <= b - a:
                out.append(a + pos)
                break
            pos -= b - a
    return out


def _grid(p):
    """Where the codec's squares start in the measured picture, or None when it was stretched."""
    if tuple(p.get("shape") or p["size"]) != tuple(p["size"]):
        return None
    x, y = p["crop"][:2] if p["crop"] else (0, 0)
    return (-int(x)) % quality.GRID, (-int(y)) % quality.GRID


def score_work(job, ff, fp, plan, names, n_points, tc_fps=None):
    """plan: {version: path, off, fps, crop, size, shape, dur, packets, gpu, hdr, stream}. tc_fps: the frame rate
    timeline times are written at in the notes (the reference's)."""
    slots = sorted(plan)
    notes = []
    tc_fps = tc_fps or plan[slots[0]]["fps"] or 25.0
    # 1. which part of the timeline really has data in every version (unfinished downloads stop early / have holes)
    spans = []
    for i in slots:
        p = plan[i]
        pk = p["packets"]
        if pk is not None and pk.get("stamp", file_stamp(p["path"])) != file_stamp(p["path"]):
            pk = None                                  # the file has grown or changed since it was looked through
        if pk is None and fp:
            job.report(0.01, f"reading {names[i]}")
            try:
                pk = jobs.packets(job, fp, p["path"], stream=p.get("stream"))
            except RuntimeError as e:
                notes.append(f"{names[i]}: its data could not be looked through ({str(e)[:80]})")
        p["packets"] = pk
        sp = jobs.usable_spans(pk) or [(0.0, p["dur"] or 0.0)]
        dur = p["dur"] or 0
        data_end = sp[-1][1]
        if dur and data_end < dur - 2.0:
            notes.append(f"{names[i]}: data ends at {fmt_tc(data_end, p['fps'])} of "
                         f"{fmt_tc(dur, p['fps'])} (unfinished file)")
        if len(sp) > 1:
            notes.append(f"{names[i]}: {len(sp) - 1} gap(s) without data were skipped")
        spans.append([(a - p["off"], b - p["off"]) for a, b in sp])
    common = _common(spans)
    if not common:
        touch = min(sp[-1][1] for sp in spans) > max(sp[0][0] for sp in spans)
        raise RuntimeError("The part every version has is too short to score (less than a quarter of a second)."
                           if touch else "The versions have no part in common – check the time offsets in Tune.")
    points = _places(common, n_points)
    # 2. read and measure. Frames are read at the shape they are shown at (stretched pixels made square), so an
    # HDV or DVD master is not called "framed differently" and its detail counts at the width the viewer sees
    shape = {i: tuple(plan[i].get("shape") or plan[i]["size"]) for i in slots}
    half = n_points >= 12                              # enough points: each looks at every second patch
    patches, faults = {i: [] for i in slots}, {i: [] for i in slots}
    pairs = {(a, b): [] for k, a in enumerate(slots) for b in slots[k + 1:]}
    skipped, repeat, done = {}, {}, 0
    glance, uneven = {ab: [] for ab in pairs}, {ab: [] for ab in pairs}

    def read(i, t):
        p = plan[i]
        near = 3 if p["fps"] < 40 else 5               # at high frame rates the next few can all be repeats
        frames, problem = jobs.sample_luma(job, ff, p["path"], t + p["off"], p["fps"], p["crop"], p["size"], near,
                                           p["gpu"], shape[i], later=max(near, int(round(p["fps"] / 3))),
                                           stream=p.get("stream"))
        if problem == "the data ends here" and len(frames) > 1:
            problem = None                             # right at the end: the frames that are there will do
        return frames, problem

    def look(i, k, frames):
        if i not in repeat:
            repeat[i] = detail.repeated_pixels(frames[0])
        elif repeat[i][0] > 1 and abs(detail.repeated_pixels(frames[0])[0] - repeat[i][0]) > .02 * repeat[i][0]:
            repeat[i] = (1, 0, 0)                      # a coincidence at the first point
        return (detail.View(frames, plan[i]["fps"], repeat[i], plan[i].get("at", (0.0, 0.0))),
                quality.problems(frames[0], k, half, _grid(plan[i]) if repeat[i][0] == 1 else None))
    pool = ThreadPoolExecutor(max_workers=min(3, len(slots)))
    try:
        for k, t in enumerate(points):
            job.report(0.03 + 0.95 * k / len(points), f"point {k + 1} of {len(points)}  ({fmt_tc(t, tc_fps)})")
            futs = {i: pool.submit(read, i, t) for i in slots}
            got = {i: futs[i].result() for i in slots}      # all waited for: none runs on into the next point
            job.check()
            bad = {i: problem or "no frame" for i, (frames, problem) in got.items() if problem or not frames}
            for i, why in bad.items():
                skipped.setdefault(i, []).append(why)
            if bad:
                continue
            seen = dict(zip(slots, pool.map(lambda i: look(i, k, got[i][0]), slots)))
            p, m = detail.measure({i: seen[i][0] for i in slots}, k, half, pool)
            for i in slots:
                patches[i] += p[i]
                faults[i].append(seen[i][1])
            flat = damage.moment({i: seen[i][0].first for i in slots}, pool)
            for ab in pairs:
                pairs[ab] += m[ab]
                uneven[ab].append(flat[ab])
                glance[ab].append(detail.alike(*(seen[i][0].first for i in ab)))
            done += 1
            job.check()
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    for i, why in skipped.items():
        usual = max(set(why), key=why.count)
        text = "took too long to read" if "too long" in usual else "damaged or missing data"
        notes.append(f"{names[i]}: {len(why)} of {len(points)} points skipped – {text}")
    if not done:
        slow = all("too long" in x for why in skipped.values() for x in why)
        raise RuntimeError("The videos took too long to read, so nothing could be measured. Try again when the "
                           "computer is less busy." if slow else
                           "No usable frames were found – the files may be damaged where they overlap.")
    # 3. compare every pair, then score
    found = {(a, b): {**detail.compare(patches[a], patches[b], m), **damage.compare(patches[a], patches[b], m, uneven[a, b])}
             for (a, b), m in pairs.items()}
    pooled = {i: quality.pool_version(faults[i], quality.grain(patches[i])) for i in slots}
    thin = [ab for ab, d in found.items() if d["patches"] < MIN_PATCHES]
    for ab in thin:
        found[ab] = {**found[ab], "detail": 0.0, "edges": 0.0}
    scores = quality.score(pooled, found)
    why_not = _no_winner(plan, names, slots, shape, found, glance)
    rows = _rows(plan, slots, scores, pooled, common, bool(why_not))
    if why_not:
        verdict = f"No winner: {why_not}"
        for i in slots:
            scores[i]["score"] = float("nan")
    elif len(slots) > 1:
        verdict = quality.verdict(pooled, scores, names)
        if thin:
            notes.append("There is very little detail in the picture, so mostly visible problems were compared")
    else:
        verdict = "Open another version to see which one looks better."
    win = None if why_not else quality.winner(scores)
    # under the result: only what went wrong while measuring (`notes`), nothing when all went well. How it
    # was measured goes to the log.
    lo, hi = min(a for a, _b in common), max(b for _a, b in common)
    measured = [f"{done} frames per version at {done} points between {fmt_tc(lo, tc_fps)} and "
                f"{fmt_tc(min(hi, 1e9), tc_fps)}"]
    measured += [f"{names[i]}: black bars left out ({plan[i]['crop'][2]}×{plan[i]['crop'][3]} picture measured)"
                 for i in slots if plan[i]["crop"]]
    measured += [f"{names[a]}/{names[b]}: detail {d['detail']:+.3f}, edges {d['edges']:+.3f}, "
                 f"flat pieces {d['flats'][0]:.1f}/{d['flats'][1]:.1f} %, uneven {d['patchy'][0]:.2f} ({d['patchy'][1]:+.2f}), "
                 f"{d['matched']} of {d['patches']} patches match" for (a, b), d in found.items()]
    best = win if win is not None else max(slots, key=lambda i: scores[i]["total"])
    return {"slots": slots, "scores": scores, "pooled": pooled, "best": best, "winner": win, "rows": rows,
            "verdict": verdict, "note": "  ·  ".join(notes), "measured": "; ".join(measured)}


def _no_winner(plan, names, slots, shape, found, glance):
    """Why these versions can't be ranked, or "" when they can."""
    if len(slots) < 2:
        return ""
    hdr = hdr_mix_note(plan, names)
    if hdr:
        return hdr[0] + "."
    aspects = {i: shape[i][0] / shape[i][1] for i in slots}
    if max(aspects.values()) / min(aspects.values()) >= 1.03:
        return ("the versions are framed differently (" +
                ", ".join(f"{names[i]} {aspects[i]:.2f}:1" for i in slots) + "), so they show different things.")
    for (a, b), d in found.items():
        seen = [v for v in glance[a, b] if v is not None]      # with too little detail, the pictures as a whole
        if (d["matched"] < MIN_MATCH * d["patches"] if d["patches"] >= MIN_PATCHES else
                seen and sum(seen) < MIN_MATCH * len(seen)):
            return (f"{names[a]} and {names[b]} don't show the same picture at the same time. "
                    "Try Auto-align in Tune, then score again.")
    return ""


def _rows(plan, slots, scores, pooled, common, unranked):
    rows = {k: {} for k in ("detail", "block", "band", "ring", "noise", "bpp", "res", "size")}
    for i in slots:
        rows["detail"][i] = None if unranked else scores[i]["detail_rel"]
        cost = scores[i]["parts"]
        for key, most in (("block", quality.MAX_BLOCK), ("band", quality.MAX_BAND), ("ring", quality.MAX_RING)):
            rows[key][i] = cost[key] / most
        rows["noise"][i] = pooled[i]["noise"]
        w, h = plan[i]["size"]
        rows["res"][i] = quality.size_name(w, h)    # "Full HD", "4K" …: a few pixels' difference is no news
        rows["size"][i] = (w, h)                    # the exact size, for the row's tooltip
        pk = plan[i]["packets"]
        if pk is not None and len(pk["t"]):
            off = plan[i]["off"]
            secs, bits = 0.0, 0.0
            for a, b in common:
                m = (pk["t"] >= a + off) & (pk["t"] < b + off)
                bits += float(pk["size"][m].sum()) * 8
                secs += b - a
            if secs > 0:
                rows["bpp"][i] = bits / secs / (w * h * plan[i]["fps"])
    return rows
