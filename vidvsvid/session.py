"""Comparison sessions: which files are open plus every alignment / view setting, saved as JSON (*.vcsession).

Version history (newer versions only add fields, so older builds can still open newer files):
1  files (absolute paths) and the view settings
2  files_rel: each file relative to the session's folder, so a moved folder still finds its videos"""
import json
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
            if not isinstance(o.get(k), (int, float)) or isinstance(o.get(k), bool):
                o[k] = 0.0
        out.append(o)
    return out + [{"t": 0.0, "x": 0.0, "y": 0.0} for _ in range(3 - len(out))]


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
    if not isinstance(data.get("time"), (int, float)) or isinstance(data.get("time"), bool):
        data["time"] = 0.0
    return data


def push_recent(lst, item, limit=12):
    lst = [x for x in (lst or []) if x and os.path.normcase(x) != os.path.normcase(item)]
    lst.insert(0, item)
    return lst[:limit]
