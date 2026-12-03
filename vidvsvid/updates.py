"""What's new, the update check, and what to show on the first start of a version.

No window code here: the About / What's new windows (about.py) show what these functions return.
CHANGELOG.md, shipped inside the app, is the one source for "What's new in this version".
The update check asks GitHub for the newest release and never sends anything about the user."""
import json
import logging
import os
import re
import threading
import urllib.error
import urllib.request

from PySide6.QtCore import QObject, Signal

from . import util

log = logging.getLogger(__name__)

# "owner/name" of the app's GitHub repository. Empty turns update checks off.
GITHUB_REPO = "alistotleLB/VidVsVid"
GENERAL_LINE = "General performance and stability improvements."
MAX_ITEMS = 5


# ------------------------------------------------------------------ versions
def version_tuple(text):
    """'v2.3.0' -> (2, 3, 0); '2.3' -> (2, 3, 0). Anything unreadable counts as (0, 0, 0)."""
    nums = [int(n) for n in re.findall(r"\d+", (text or "").split("-")[0].split("+")[0])[:3]]
    return tuple(nums + [0] * (3 - len(nums)))


def is_newer(candidate, current):
    return version_tuple(candidate) > version_tuple(current)


# ------------------------------------------------------------------ what's new
def _items(lines):
    """Bullet lines -> [(name, text)]; name is '' when a line has no '**Name**:' start."""
    out = []
    for raw in lines:
        m = re.match(r"^\s*[-*]\s+(.*\S)\s*$", raw)
        if not m:
            continue
        body = m.group(1)
        named = re.match(r"^\*\*(.+?)\*\*\s*[:–-]\s*(.+)$", body)
        if named:
            out.append((named.group(1).strip(), named.group(2).strip()))
        else:
            out.append(("", re.sub(r"\*\*(.+?)\*\*", r"\1", body)))
    return out


def parse_changelog(text):
    """CHANGELOG.md -> [{'version', 'date', 'items': [(name, text)]}], newest first as written."""
    entries, cur, block = [], None, []
    for line in (text or "").splitlines():
        head = re.match(r"^##\s+v?(\d+(?:\.\d+){1,2})(?:\s*[-–]\s*(.+?))?\s*$", line)
        if head:
            if cur is not None:
                cur["items"] = _items(block)
                entries.append(cur)
            cur, block = {"version": head.group(1), "date": (head.group(2) or "").strip()}, []
        elif cur is not None:
            block.append(line)
    if cur is not None:
        cur["items"] = _items(block)
        entries.append(cur)
    return entries


def read_changelog():
    try:
        with open(util.resource_path("CHANGELOG.md"), "r", encoding="utf-8") as f:
            return parse_changelog(f.read())
    except OSError:
        log.warning("CHANGELOG.md could not be read", exc_info=True)
        return []


def whats_new(version, entries=None):
    """The items for one version (at most MAX_ITEMS named ones, then the general line), or [] when unknown."""
    entries = read_changelog() if entries is None else entries
    want = version_tuple(version)
    for e in entries:
        if version_tuple(e["version"]) == want:
            return trim_items(e["items"])
    return []


def trim_items(items):
    named = [it for it in items if it[1] != GENERAL_LINE][:MAX_ITEMS]
    general = any(it[1] == GENERAL_LINE for it in items) or len(items) > len(named)
    return named + ([("", GENERAL_LINE)] if general else [])


def notes_to_items(body):
    """Release notes from GitHub (Markdown) -> the same item list; [] when the notes hold no bullet lines."""
    return trim_items(_items((body or "").splitlines()))


# ------------------------------------------------------------------ first start of a version
def startup_plan(last_run_version, has_other_settings, current=util.APP_VERSION):
    """What to show when the window opens: 'tour' on a fresh install, 'whats_new' the first time a newer version
    runs, else None. A fresh install never gets What's new; an update never gets the tour."""
    if not last_run_version:
        return "whats_new" if has_other_settings else "tour"     # settings but no stamp = updated from before 2.3
    return "whats_new" if is_newer(current, last_run_version) else None


# ------------------------------------------------------------------ update check
def releases_url(repo=None):
    repo = GITHUB_REPO if repo is None else repo
    return f"https://github.com/{repo}/releases/latest" if repo else ""


def read_release(data, current=util.APP_VERSION):
    """GitHub's 'latest release' JSON -> {'status': 'available' | 'up_to_date', 'version', 'items', 'url'}."""
    if not isinstance(data, dict) or not data.get("tag_name"):
        raise ValueError("no release found")
    version = ".".join(str(n) for n in version_tuple(str(data["tag_name"])))
    newer = is_newer(version, current)
    return {"status": "available" if newer else "up_to_date", "version": version,
            "items": notes_to_items(data.get("body")) if newer else [],
            "url": str(data.get("html_url") or "")}


def fetch_latest(repo=None, timeout=8.0):
    """Ask GitHub for the newest release. Raises OSError / ValueError when it cannot be read.
    VC_UPDATE_FEED (running from source only) names a local JSON file to read instead, for tests."""
    feed = os.environ.get("VC_UPDATE_FEED") if not util.is_frozen() else None
    if feed:
        with open(feed, "r", encoding="utf-8") as f:
            return json.load(f)
    repo = GITHUB_REPO if repo is None else repo
    if not repo:
        raise ValueError("no repository set")
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={"User-Agent": "VidVsVid", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def can_check():
    """False when this build has nowhere to ask (no repository yet) or a quiet test run has no local feed."""
    if not util.is_frozen() and os.environ.get("VC_UPDATE_FEED"):
        return True
    return bool(GITHUB_REPO) and not util.test_quiet()


class UpdateChecker(QObject):
    """Checks in the background; `changed` fires with the new state dict. States: off, checking, up_to_date,
    available (with version, items, url), failed."""
    changed = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = {"status": "off" if not can_check() else "idle"}
        self._busy = False

    def check(self):
        if self._busy or not can_check():
            return
        self._busy = True
        self._set({"status": "checking"})
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            state = read_release(fetch_latest())
        except Exception as e:  # noqa: BLE001 - any failure (a connection cut mid-answer raises http.client's
            log.info("update check failed: %s", e)      # own errors) must end as "couldn't check", never stuck
            state = {"status": "failed"}
        finally:
            self._busy = False
        self._set(state)

    def _set(self, state):
        self.state = state
        self.changed.emit(state)            # queued to the window's thread by Qt


def status_text(state, current=util.APP_VERSION):
    """One plain sentence for the About window."""
    s = state.get("status")
    if s == "checking":
        return "Checking for updates…"
    if s == "up_to_date":
        return "You have the latest version."
    if s == "available":
        return f"Version {state.get('version', '')} is ready to download."
    if s == "failed":
        return "Couldn't check for updates. Check your internet connection and try again."
    if s == "off":
        return "Update checks are not set up in this build."
    return ""
