"""What's new, the update check, and what to show on the first start of a version.

No window code here: the About / What's new windows (about.py) show what these functions return.
CHANGELOG.md, shipped inside the app, is the one source for "What's new in this version".
The update check asks GitHub for the newest release and never sends anything about the user."""
import hashlib
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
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


def changes_since(since, upto, entries=None):
    """Every version after `since` up to and including `upto`, newest first: [{'version', 'date', 'items' (at most
    MAX_ITEMS), 'general' (had smaller changes too)}]. Only `upto` itself when `since` is unknown or not older."""
    entries = read_changelog() if entries is None else entries
    last = version_tuple(upto)
    known = bool(since) and is_newer(upto, since)
    out = {}
    for e in entries:
        v = version_tuple(e["version"])
        if v == last or (known and version_tuple(since) < v < last):
            out.setdefault(v, _section(e["version"], e.get("date", ""), e["items"]))
    return [out[v] for v in sorted(out, reverse=True)]


def _section(version, date, items):
    items = trim_items(items)
    return {"version": version, "date": date, "items": [it for it in items if it[1] != GENERAL_LINE],
            "general": ("", GENERAL_LINE) in items}


def as_changes(version, what):
    """`what` as changes_since gives it; a plain item list becomes the one section of `version`."""
    if what and not isinstance(what[0], dict):
        return [_section(version, "", what)]
    return list(what or [])


def has_general(changes):
    return any(c.get("general") for c in changes)


def notes_to_items(body):
    """Release notes from GitHub (Markdown) -> the same item list; [] when the notes hold no bullet lines."""
    return trim_items(_items((body or "").splitlines()))


# ------------------------------------------------------------------ first start of a version
BEFORE_STAMPS = "2.2.0"       # the last version that did not write down which version ran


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


SETUP_ASSET = "VidVsVid-Setup.exe"      # the installer on every release; the installed app updates itself with it


def installer_asset(data):
    """The release's installer: {'url', 'size', 'sha256'} ('' when GitHub gives no digest), or None."""
    for a in (data.get("assets") or []) if isinstance(data, dict) else []:
        if isinstance(a, dict) and a.get("name") == SETUP_ASSET and a.get("browser_download_url"):
            digest = str(a.get("digest") or "")
            try:
                size = max(0, int(a.get("size") or 0))
            except (TypeError, ValueError):
                size = 0
            return {"url": str(a["browser_download_url"]), "size": size,
                    "sha256": digest[7:].lower() if digest.lower().startswith("sha256:") else ""}
    return None


def read_release(data, current=util.APP_VERSION, changelog=None):
    """GitHub's 'latest release' JSON -> {'status': 'available' | 'up_to_date', 'version', 'items', 'changes',
    'url', 'installer'}. changelog: the new version's own CHANGELOG.md; 'changes' is every version since `current`
    from it. The release notes stand in for what it does not have."""
    if not isinstance(data, dict) or not data.get("tag_name"):
        raise ValueError("no release found")
    version = ".".join(str(n) for n in version_tuple(str(data["tag_name"])))
    newer = is_newer(version, current)
    items = notes_to_items(data.get("body")) if newer else []
    changes = changes_since(current, version, parse_changelog(changelog)) if newer else []
    if (items or changes) and version_tuple((changes or [{"version": ""}])[0]["version"]) != version_tuple(version):
        changes = [_section(version, "", items)] + changes      # without items when nothing says what it brings
    return {"status": "available" if newer else "up_to_date", "version": version,
            "items": items, "changes": changes,
            "url": str(data.get("html_url") or ""),
            "installer": installer_asset(data) if newer else None}


# ------------------------------------------------------------------ installing an update (installed copy only)
def update_folder():
    return os.path.join(tempfile.gettempdir(), "VidVsVid-update")


def _file_matches(path, size, sha256, tries=40):
    def whole():
        if size and os.path.getsize(path) != size:
            return False
        if sha256:
            h = hashlib.sha256()
            with open(path, "rb") as f:
                for block in iter(lambda: f.read(1 << 20), b""):
                    h.update(block)
            return h.hexdigest() == sha256
        return os.path.getsize(path) > 0
    try:
        return _retry(whole, tries=tries)           # a file the virus scanner holds is not a broken one
    except OSError:
        return False


def download_installer(asset, version, progress=None, folder=None, timeout=30.0):
    """Download the installer for `version` into the update folder and check its size and SHA-256 against what
    GitHub says. Returns the file's path; raises OSError / ValueError when it can't be had whole, or when there is
    no SHA-256 to check it by. progress(percent) is called as it goes. A file already there and whole is used
    again."""
    if not asset.get("sha256"):
        raise ValueError("no fingerprint to check the installer by")
    folder = folder or update_folder()
    os.makedirs(folder, exist_ok=True)
    name = f"VidVsVid-Setup-{version}.exe"
    dest = os.path.join(folder, name)
    for old in os.listdir(folder):                  # older downloads are of no more use
        if old != name:
            try:
                os.remove(os.path.join(folder, old))
            except OSError:
                pass
    if os.path.isfile(dest) and _file_matches(dest, asset.get("size"), asset.get("sha256")):
        return dest
    part = dest + ".part"
    req = urllib.request.Request(asset["url"], headers={"User-Agent": "VidVsVid"})
    with urllib.request.urlopen(req, timeout=timeout) as r, open(part, "wb") as f:
        total = asset.get("size") or int(r.headers.get("Content-Length") or 0)
        done, shown = 0, -1
        for block in iter(lambda: r.read(1 << 18), b""):
            f.write(block)
            done += len(block)
            pct = min(100, done * 100 // total) if total else 0
            if progress and pct != shown:
                shown = pct
                progress(pct)
    if not _file_matches(part, asset.get("size"), asset.get("sha256")):
        _retry(os.remove, part)
        raise ValueError("the downloaded installer is not whole")
    _retry(os.replace, part, dest)
    return dest


def _retry(fn, *args, tries=40, wait=0.25):
    """Windows' virus scanner holds a newly written .exe for a moment (WinError 32): try again for up to 10 s."""
    for i in range(tries):
        try:
            return fn(*args)
        except PermissionError:
            if i == tries - 1:
                raise
            time.sleep(wait)


def installer_command(path):
    """The installer runs silently, waits for this copy to close, updates it in place and opens it again."""
    return f'"{path}" /S /UPDATE'


def start_installer(path):
    """Start the downloaded installer on its own, so it carries on when the app closes. A quiet test run only
    says what it would start. Returns True when it started."""
    if not path or not os.path.isfile(path):
        return False
    if util.test_quiet():
        log.info("quiet run: would start %s", installer_command(path))
        return True
    try:
        flags = 0x00000008 | 0x00000200 if util.IS_WIN else 0      # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(installer_command(path), creationflags=flags, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError:
        log.warning("could not start the installer", exc_info=True)
        return False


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


def fetch_changelog(tag, repo=None, timeout=8.0):
    """CHANGELOG.md as it is in the version tagged `tag`. Raises OSError / ValueError when it cannot be read.
    With VC_UPDATE_FEED the CHANGELOG.md next to that file stands in for it."""
    feed = os.environ.get("VC_UPDATE_FEED") if not util.is_frozen() else None
    if feed:
        with open(os.path.join(os.path.dirname(os.path.abspath(feed)), "CHANGELOG.md"), "r", encoding="utf-8") as f:
            return f.read()
    repo = GITHUB_REPO if repo is None else repo
    url = f"https://raw.githubusercontent.com/{repo}/{urllib.parse.quote(str(tag), safe='')}/CHANGELOG.md"
    req = urllib.request.Request(url, headers={"User-Agent": "VidVsVid"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read(1 << 20).decode("utf-8", "replace")


def latest_state():
    """Ask for the newest release and, when it is newer than this copy, for what changed since."""
    data = fetch_latest()
    state = read_release(data, util.APP_VERSION)
    if state["status"] == "available":
        try:
            state = read_release(data, util.APP_VERSION, fetch_changelog(data["tag_name"]))
        except Exception as e:  # noqa: BLE001 - the update is there all the same: its release notes will do
            log.info("the new version's changelog could not be read: %s", e)
    return state


def can_check():
    """False when this build has nowhere to ask (no repository yet) or a quiet test run has no local feed."""
    if not util.is_frozen() and os.environ.get("VC_UPDATE_FEED"):
        return True
    return bool(GITHUB_REPO) and not util.test_quiet()


def can_install():
    """True when this copy updates itself: the installed app. VC_UPDATE_INSTALL=1 turns it on for tests run
    from source; the portable (zip) copy never does."""
    if not util.is_frozen():
        return os.environ.get("VC_UPDATE_INSTALL") == "1"
    return util.is_installed()


class UpdateChecker(QObject):
    """Checks in the background; `changed` fires with the new state dict. States: off, checking, up_to_date,
    available (with version, items, changes, url; download_failed when the installed copy couldn't fetch it,
    start_failed when it was fetched but its installer was gone, changed or refused to start),
    downloading (with percent), ready (with file: the installer, downloaded and checked), failed.
    The installed copy downloads a newer version by itself; install() then starts it and `installStarted` fires
    (the window closes so the installer can replace it).
    updated_from: the version the user had before this one ('' = a fresh install); the window sets it."""
    changed = Signal(dict)
    installStarted = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.state = {"status": "off" if not can_check() else "idle"}
        self._busy = False
        self.updated_from = ""

    def check(self):
        if self._busy or not can_check() or self.state.get("status") == "ready":
            return
        self._busy = True
        self._set({"status": "checking"})
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self):
        try:
            try:
                state = latest_state()
            except Exception as e:  # noqa: BLE001 - any failure (a connection cut mid-answer raises http.client's
                log.info("update check failed: %s", e)      # own errors) must end as "couldn't check", never stuck
                state = {"status": "failed"}
            # an installer that can't be checked (no fingerprint from GitHub) is never run by itself: Download instead
            if state.get("status") == "available" and (state.get("installer") or {}).get("sha256") and can_install():
                state = self._download(state)
        finally:
            self._busy = False
        self._set(state)

    def _download(self, base):
        def progress(pct):
            self._set({**base, "status": "downloading", "percent": pct})
        try:
            progress(0)
            path = download_installer(base["installer"], base["version"], progress)
            return {**base, "status": "ready", "file": path}
        except Exception as e:  # noqa: BLE001 - never stuck on "downloading": fall back to the Download button
            log.info("update download failed: %s", e)
            return {**base, "download_failed": True}

    def install(self):
        """Start the downloaded installer; the window closes on `installStarted`. False when nothing is ready, or
        when it can't be started: the file may have waited for days in the temporary folder, so it is checked
        again first. The state then goes back to "available" (start_failed), so Download is offered and a later
        check fetches it again."""
        st = self.state
        if st.get("status") != "ready":
            return False
        path, asset = st.get("file") or "", st.get("installer") or {}
        if _file_matches(path, asset.get("size"), asset.get("sha256"), tries=4) and start_installer(path):
            self.installStarted.emit()
            return True
        log.warning("the downloaded installer is gone, was changed or did not start: %s", path)
        self._set({**{k: v for k, v in st.items() if k != "file"}, "status": "available", "start_failed": True})
        return False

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
    if s == "downloading":
        return f"Downloading version {state.get('version', '')}… {int(state.get('percent') or 0)}%"
    if s == "ready":
        return f"Version {state.get('version', '')} is ready to install."
    if s == "failed":
        return "Couldn't check for updates. Check your internet connection and try again."
    if s == "off":
        return "Update checks are not set up in this build."
    return ""
