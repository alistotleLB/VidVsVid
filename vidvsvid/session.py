"""Comparison sessions: which files are open plus every alignment / view setting, saved as JSON (*.vcsession).

Version history (newer versions only add fields, so older builds can still open newer files):
1  files (absolute paths) and the view settings
2  files_rel: each file relative to the session's folder, so a moved folder still finds its videos

Saving gives back what this build could not use (`keep`, filled by load): fields it does not know, entries beyond
the third video, and a newer file's version number."""
import json
import math
import os

from .util import atomic_open

SESSION_EXT = ".vcsession"
SESSION_FILTER = "VidVsVid session (*.vcsession);;All files (*)"
VERSION = 2
# What marks a file as ours. The app was called VideoCompare up to 2.3, and those builds only open files that
# carry that name, so it is still the one written; both are accepted when reading.
APP_MARK = "VideoCompare"
APP_MARKS = (APP_MARK, "VidVsVid")
NOT_OURS = "This is not a VidVsVid session file."


def _rel(p, base):
    """p relative to base, or None (different drive, or no path)."""
    if not isinstance(p, str) or not p or not os.path.isabs(p):
        return None
    try:
        return os.path.relpath(p, base)
    except ValueError:                  # on another drive (Windows)
        return None


# Every field this build writes or reads; anything else in a file belongs to a newer version.
_KNOWN = {"app", "version", "files", "files_rel", "offsets", "time", "in", "out", "loop", "layout", "single", "ref",
          "zoom", "cx", "cy", "wipe", "wipe_orient", "filter", "channel", "enhance", "enh_slider", "ignore_bars",
          "roi", "diff", "audio", "grid"}
_KNOWN_DIFF = {"style", "gain_slider", "thresh"}
_LISTS = ("files", "files_rel", "offsets")


def _unknown_parts(raw, version):
    """What a later save must give back (see `keep` in save)."""
    diff = raw.get("diff")
    return {"version": version,
            "fields": {k: v for k, v in raw.items() if k not in _KNOWN},
            "diff": {k: v for k, v in diff.items() if k not in _KNOWN_DIFF} if isinstance(diff, dict) else {},
            "offsets": [{k: v for k, v in o.items() if k not in ("t", "x", "y")} if isinstance(o, dict) else {}
                        for o in (raw["offsets"][:3] if isinstance(raw.get("offsets"), list) else [])],
            "more": {k: raw[k][3:] for k in _LISTS if isinstance(raw.get(k), list) and len(raw[k]) > 3}}


def save(path, data, keep=None, beside=None):
    """keep: what load() found in this session that this build does not know. beside: {slot: path}, for a video
    that could not be found, where the session's own folder says it should be."""
    keep = keep or {}
    data = {**keep.get("fields", {}), **data}
    if keep.get("diff"):
        data["diff"] = {**keep["diff"], **(data.get("diff") or {})}
    files = data.get("files") or []
    for i, (more, p) in enumerate(zip(keep.get("offsets", []), keep.get("files", []))):
        if more and i < len(files) and files[i] == p and i < len(data.get("offsets") or []):
            data["offsets"] = list(data["offsets"])     # settings of this very video that only a newer build knows
            data["offsets"][i] = {**more, **data["offsets"][i]}
    data["version"] = max(VERSION, keep.get("version", VERSION))     # a newer file never looks older
    data["app"] = APP_MARK
    base = os.path.dirname(os.path.abspath(path))
    data["files_rel"] = [_rel((beside or {}).get(i) or p, base) for i, p in enumerate(data.get("files") or [])]
    for k, rest in keep.get("more", {}).items():
        data[k] = list(data.get(k) or []) + rest
    with atomic_open(path, encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def _three(v):
    """A list of exactly three entries, each a non-empty string or None."""
    items = v[:3] if isinstance(v, list) else []
    out = [x if isinstance(x, str) and x else None for x in items]
    return out + [None] * (3 - len(out))


def _offsets(v):
    items = v[:3] if isinstance(v, list) else []
    out = []
    for o in items:
        o = dict(o) if isinstance(o, dict) else {}
        for k in ("t", "x", "y"):
            if not _num(o.get(k)) or abs(o[k]) > MAX_TIME:
                o[k] = 0.0
        out.append(o)
    return out + [{"t": 0.0, "x": 0.0, "y": 0.0} for _ in range(3 - len(out))]


MAX_TIME = 1e7          # seconds (about 115 days): no video is longer


def _num(v, lo=-1e15, hi=1e15):
    """A real, finite number from lo to hi (JSON true / false are not numbers here; JSON may hold a whole number
    of 400 digits, which no float can take)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    return lo <= v <= hi and (isinstance(v, int) or math.isfinite(v))


def _whole(v, lo=-1e15, hi=1e15):
    return _num(v, lo, hi) and float(v).is_integer()


# Every view setting a session holds, with what a usable value is. A value that is not usable is removed, so the
# window uses its own default for it: a damaged or hand-edited file opens with what is good in it.
_WHOLE = {"filter": (0, 99), "channel": (0, 99), "enhance": (0, 99), "enh_slider": (-100000, 100000),
          "ref": (0, 2), "single": (0, 2), "audio": (-1, 2)}
_FLAGS = ("ignore_bars", "grid", "loop")
_TEXTS = ("layout", "wipe_orient")


def _repair_view(data):
    for k, (lo, hi) in _WHOLE.items():
        if k in data and not _whole(data[k], lo, hi):
            del data[k]
    for k in _FLAGS:
        if k in data and not isinstance(data[k], bool):
            del data[k]
    for k in _TEXTS:
        if k in data and not isinstance(data[k], str):
            del data[k]
    for k in ("cx", "cy"):
        if k in data and not _num(data[k], -1.0, 2.0):      # a share of the picture
            del data[k]
    if "zoom" in data and not _num(data["zoom"], 1e-3, 1e5):
        del data["zoom"]
    for k in ("in", "out"):                                 # a time, or None for "not set"
        if not _num(data.get(k), 0, MAX_TIME):
            data[k] = None
    if not (isinstance(data.get("wipe"), list) and all(_num(f, 0, 1) for f in data["wipe"])):
        data.pop("wipe", None)
    roi = data.get("roi")
    if not (isinstance(roi, list) and len(roi) == 4 and all(_num(v) for v in roi)):
        data["roi"] = None
    diff = data.get("diff")
    diff = dict(diff) if isinstance(diff, dict) else {}
    for k, ok, lo, hi in (("style", _whole, 0, 99), ("gain_slider", _whole, -100000, 100000),
                          ("thresh", _num, 0, 1e6)):
        if k in diff and not ok(diff[k], lo, hi):
            del diff[k]
    data["diff"] = diff


def load(path):
    """The one place that checks, repairs and fills in a session file."""
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    if not isinstance(data, dict) or data.get("app") not in APP_MARKS:
        raise ValueError(NOT_OURS)
    version = data.get("version", 1)
    if not isinstance(version, int) or isinstance(version, bool) or version < 1:
        version = 1
    data["keep"] = _unknown_parts(data, version)
    data["version"] = version
    data["newer_version"] = version > VERSION       # made by a newer build: open what this one knows
    base = os.path.dirname(os.path.abspath(path))
    rel = _three(data.get("files_rel"))
    files, beside = [], []
    for p, r in zip(_three(data.get("files")), rel):
        if p and not os.path.isabs(p):
            p = os.path.normpath(os.path.join(base, p))
        moved = os.path.normpath(os.path.join(base, r)) if r else None
        if p and moved and not os.path.exists(p) and os.path.exists(moved):
            p = moved                                # the folder was moved: found next to the session file
        files.append(p)
        beside.append(moved)
    data["files"] = files
    data["keep"]["files"] = list(files)
    data["files_rel"] = rel
    data["beside"] = beside                          # where files_rel points from here, whether it is there or not
    data["offsets"] = _offsets(data.get("offsets"))
    if not _num(data.get("time"), 0, MAX_TIME):
        data["time"] = 0.0
    _repair_view(data)
    return data


def push_recent(lst, item, limit=12):
    lst = [x for x in (lst or []) if x and os.path.normcase(x) != os.path.normcase(item)]
    lst.insert(0, item)
    return lst[:limit]
