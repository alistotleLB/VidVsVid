"""Comparison sessions: which files are open plus every alignment / view setting, saved as JSON (*.vcsession).

Version history (newer versions only add fields, so older builds can still open newer files):
1  files (absolute paths) and the view settings
2  files_rel: each file relative to the session's folder, so a moved folder still finds its videos"""
import json
import math
import os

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


def save(path, data):
    data = dict(data)
    data["version"] = VERSION
    data["app"] = APP_MARK
    base = os.path.dirname(os.path.abspath(path))
    data["files_rel"] = [_rel(p, base) for p in (data.get("files") or [])]
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    os.replace(tmp, path)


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
            if not _num(o.get(k)) or abs(o[k]) > 1e7:
                o[k] = 0.0
        out.append(o)
    return out + [{"t": 0.0, "x": 0.0, "y": 0.0} for _ in range(3 - len(out))]


def _num(v):
    """A real, finite number of a sane size (JSON true / false are not numbers here; JSON may hold a whole number
    of 400 digits, which no float can take)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return False
    if isinstance(v, int):
        return abs(v) < 10 ** 15
    return math.isfinite(v)


def _whole(v):
    return _num(v) and float(v).is_integer()


# Every view setting a session holds, with what a usable value is. A value that is not usable is removed, so the
# window uses its own default for it: a damaged or hand-edited file opens with what is good in it.
_WHOLE = {"filter": (0, 99), "channel": (0, 99), "enhance": (0, 99), "enh_slider": (-100000, 100000),
          "ref": (0, 2), "single": (0, 2), "audio": (-1, 2)}
_FLAGS = ("ignore_bars", "grid", "loop")
_TEXTS = ("layout", "wipe_orient")


def _repair_view(data):
    for k, (lo, hi) in _WHOLE.items():
        if k in data and not (_whole(data[k]) and lo <= data[k] <= hi):
            del data[k]
    for k in _FLAGS:
        if k in data and not isinstance(data[k], bool):
            del data[k]
    for k in _TEXTS:
        if k in data and not isinstance(data[k], str):
            del data[k]
    for k in ("cx", "cy"):
        if k in data and not _num(data[k]):
            del data[k]
    if "zoom" in data and not (_num(data["zoom"]) and data["zoom"] > 0):
        del data["zoom"]
    for k in ("in", "out"):                                 # a time, or None for "not set"
        if not (_num(data.get(k)) and data[k] >= 0):
            data[k] = None
    if not (isinstance(data.get("wipe"), list) and all(_num(f) for f in data["wipe"])):
        data.pop("wipe", None)
    roi = data.get("roi")
    if not (isinstance(roi, list) and len(roi) == 4 and all(_num(v) for v in roi)):
        data["roi"] = None
    diff = data.get("diff")
    diff = dict(diff) if isinstance(diff, dict) else {}
    for k, ok in (("style", _whole), ("gain_slider", _whole), ("thresh", _num)):
        if k in diff and not ok(diff[k]):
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
    data["version"] = version
    data["newer_version"] = version > VERSION       # made by a newer build: open what this one knows
    base = os.path.dirname(os.path.abspath(path))
    rel = _three(data.get("files_rel"))
    files = []
    for p, r in zip(_three(data.get("files")), rel):
        if p and not os.path.isabs(p):
            p = os.path.normpath(os.path.join(base, p))
        if p and not os.path.exists(p) and r:        # the folder was moved: look next to the session file
            moved = os.path.normpath(os.path.join(base, r))
            if os.path.exists(moved):
                p = moved
        files.append(p)
    data["files"] = files
    data["files_rel"] = rel
    data["offsets"] = _offsets(data.get("offsets"))
    if not _num(data.get("time")):
        data["time"] = 0.0
    _repair_view(data)
    return data


def push_recent(lst, item, limit=12):
    lst = [x for x in (lst or []) if x and os.path.normcase(x) != os.path.normcase(item)]
    lst.insert(0, item)
    return lst[:limit]
