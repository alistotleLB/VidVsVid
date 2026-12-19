"""Small helpers: paths, formatting, logging, locating external binaries."""
import contextlib
import logging
import os
import shutil
import sys
import tempfile

APP_NAME = "VidVsVid"
APP_TAGLINE = "Video Quality Comparison"
OLD_APP_NAME = "VideoCompare"  # the app's name up to 2.3: its settings are carried over once (make_settings)
APP_VERSION = "2.6.0"       # the one place the version lives (MAJOR.MINOR.PATCH); the build script reads it
# Kept for a later Pro version, hidden for now (Ali, 2026-12-02): "Measure this frame" (with Shift-drag regions)
# and "Analyze whole clip". Their code still works; True shows them again.
PRO_TOOLS = False
IS_WIN = os.name == "nt"
LOG_NAME = "vidvsvid.log"     # in data_dir(); the run before it is kept as vidvsvid.previous.log


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def test_quiet() -> bool:
    """Test-only switch: with VC_TEST_QUIET=1 no window takes focus or shows on screen (see quiet.py).
    Honoured only when running from source, so the built app never changes."""
    return not is_frozen() and os.environ.get("VC_TEST_QUIET") == "1"


def _dev_data_override():
    """Tests point VC_DATA_DIR at a scratch folder so settings and the log never touch the user's own.
    Honoured only when running from source."""
    d = os.environ.get("VC_DATA_DIR")
    if d and not is_frozen():
        os.makedirs(d, exist_ok=True)
        return d
    return None


def resource_path(name: str) -> str:
    """A read-only file shipped with the app (e.g. CHANGELOG.md): inside the bundle when built, else the source folder."""
    base = getattr(sys, "_MEIPASS", None) if is_frozen() else None
    return os.path.join(base or app_dir(), name)


def app_dir() -> str:
    """Folder that contains main.py / VidVsVid.exe (and lib/, bin/)."""
    if is_frozen():
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


INSTALLED_MARKER = "VidVsVid.installed"     # the installer puts this file next to the exe; the zip has none


def is_installed() -> bool:
    """True for a copy put in place by VidVsVid-Setup.exe: it updates itself and keeps its settings in
    %LOCALAPPDATA%\\VidVsVid. The portable (zip) copy keeps them in its own 'data' folder and never updates itself."""
    return is_frozen() and os.path.isfile(os.path.join(app_dir(), INSTALLED_MARKER))


def portable_dir():
    """The portable build keeps its settings and log in a 'data' folder next to the exe (if it can write there)."""
    if not is_frozen() or is_installed():
        return None
    d = os.path.join(app_dir(), "data")
    try:
        os.makedirs(d, exist_ok=True)
        test = os.path.join(d, ".write_test")
        with open(test, "w") as f:
            f.write("ok")
        os.remove(test)
        return d
    except OSError:
        return None


def data_dir() -> str:
    pd = _dev_data_override() or portable_dir()
    if pd:
        return pd
    if IS_WIN:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def setup_logging() -> str:
    log_path = os.path.join(data_dir(), LOG_NAME)
    try:                                          # keep the last run's log: after a crash the next start must not erase it
        if os.path.isfile(log_path):
            os.replace(log_path, os.path.join(data_dir(), "vidvsvid.previous.log"))
    except OSError:
        pass
    handlers = [logging.FileHandler(log_path, mode="w", encoding="utf-8")]
    if is_frozen() or sys.stderr is None:
        handlers = handlers[:1]
    elif sys.stderr is not None:
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, handlers=handlers,
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    return log_path


def make_settings():
    """The app's settings. The first time VidVsVid starts where VideoCompare (its name up to 2.3) kept settings,
    they are copied over, so an update keeps recent files and choices and is not taken for a fresh install.
    The old settings are left as they were."""
    from PySide6.QtCore import QSettings
    pd = _dev_data_override() or portable_dir()
    if pd:
        ini = os.path.join(pd, APP_NAME + ".ini")
        old = os.path.join(pd, OLD_APP_NAME + ".ini")
        if not os.path.isfile(ini) and os.path.isfile(old):
            try:
                shutil.copyfile(old, ini)
            except OSError:
                logging.getLogger(__name__).warning("could not carry over %s", old, exc_info=True)
        return QSettings(ini, QSettings.IniFormat)
    s = QSettings(APP_NAME, APP_NAME)
    if not s.allKeys():
        old = QSettings(OLD_APP_NAME, OLD_APP_NAME)
        for k in old.allKeys():
            s.setValue(k, old.value(k))
    return s


def setup_mpv_dll() -> None:
    """Make libmpv-2.dll (shipped in ./lib or next to the app) findable on Windows."""
    if not IS_WIN:
        return
    candidates = [os.path.join(app_dir(), "lib"), app_dir()]
    for d in candidates:
        if os.path.isdir(d):
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            try:
                os.add_dll_directory(d)
            except (AttributeError, OSError):
                pass


def find_ffprobe():
    return _find_tool("ffprobe", "VC_FFPROBE")


def find_ffmpeg():
    """ffmpeg.exe – preferably the one sitting next to the ffprobe we use."""
    env = os.environ.get("VC_FFMPEG")
    if env and os.path.isfile(env):
        return env
    probe = find_ffprobe()
    if probe:
        sib = os.path.join(os.path.dirname(probe), "ffmpeg.exe" if IS_WIN else "ffmpeg")
        if os.path.isfile(sib):
            return sib
    return _find_tool("ffmpeg", None)


def _find_tool(name, env_var):
    env = os.environ.get(env_var) if env_var else None
    if env and os.path.isfile(env):
        return env
    exe = name + ".exe" if IS_WIN else name
    local = os.path.join(app_dir(), "bin", exe)
    if os.path.isfile(local):
        return local
    found = shutil.which(name)
    if found:
        return found
    if IS_WIN:
        extra = [
            os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Links", exe),
            os.path.join("C:\\", "ffmpeg", "bin", exe),
            os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "chocolatey", "bin", exe),
            os.path.join(os.path.expanduser("~"), "scoop", "shims", exe),
        ]
        for c in extra:
            if c and os.path.isfile(c):
                return c
        # winget installs Gyan.FFmpeg under a versioned package folder
        pk = os.path.join(os.environ.get("LOCALAPPDATA", ""), "Microsoft", "WinGet", "Packages")
        if os.path.isdir(pk):
            for root, _dirs, files in os.walk(pk):
                if exe in files and "ffmpeg" in root.lower():
                    return os.path.join(root, exe)
    return None


def no_window_flags(low_priority=False):
    """subprocess creationflags that stop a console window flashing up on Windows; low_priority adds
    BELOW_NORMAL_PRIORITY_CLASS so long background work does not compete with playback."""
    if not IS_WIN:
        return 0
    return 0x08000000 | (0x00004000 if low_priority else 0)


def dark_title_bar(widget) -> bool:
    """Give a top-level window Windows' dark title bar (DWMWA_USE_IMMERSIVE_DARK_MODE: 20 on Windows 11 and recent
    Windows 10, 19 on older builds). Windows only; never raises. True when Windows accepted it."""
    if not IS_WIN:
        return False
    try:
        import ctypes
        hwnd = int(widget.winId())
        val = ctypes.c_int(1)
        ok = False
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(val), ctypes.sizeof(val)) == 0:
                ok = True
        return ok
    except Exception:  # noqa: BLE001
        logging.getLogger(__name__).debug("dark title bar not available", exc_info=True)
        return False


# ---------------------------------------------------------------- formatting
@contextlib.contextmanager
def atomic_open(path, **kw):
    """open(path, "w", **kw) that writes a temporary file next to it and puts it in place only once everything
    was written: a failure (or the app closing) halfway leaves the old file as it was, never a cut-off one."""
    fd, tmp = tempfile.mkstemp(prefix=TMP_PREFIX, suffix=".tmp",
                               dir=os.path.dirname(os.path.abspath(path)))     # a name of its own, never shared
    try:
        with open(fd, "w", **kw) as f:
            yield f
        os.replace(tmp, path)
    except BaseException:
        _remove_quietly(tmp)
        raise


TMP_PREFIX = "vidvsvid-"      # short and fixed: a long file name plus an ending can be more than Windows allows


def _remove_quietly(path):
    try:
        os.remove(path)
    except OSError:
        pass


def write_whole(path, write, replace=True):
    """Let write(temporary file) make a file next to `path`, then put it in place under its name; returns the
    name used. A failed write leaves an older file as it was. replace=False never overwrites: a taken name
    becomes "name (2).png", "name (3).png" and so on."""
    stem, ext = os.path.splitext(path)
    fd, tmp = tempfile.mkstemp(prefix=TMP_PREFIX, suffix=ext, dir=os.path.dirname(os.path.abspath(path)))
    os.close(fd)
    try:
        write(tmp)
        if replace:
            os.replace(tmp, path)
            return path
        n, out = 1, path
        while True:
            try:
                if not IS_WIN and os.path.exists(out):        # (there a rename overwrites)
                    raise FileExistsError(out)
                os.rename(tmp, out)
                return out
            except FileExistsError:
                n += 1
                out = f"{stem} ({n}){ext}"
    except BaseException:
        _remove_quietly(tmp)
        raise


def fmt_bitrate(bps):
    if not bps:
        return "—"
    bps = float(bps)
    if bps >= 1e6:
        return f"{bps / 1e6:.1f} Mb/s"
    return f"{bps / 1e3:.0f} kb/s"


def fmt_size(n):
    if n is None:
        return "—"
    n = float(n)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024


def fmt_duration(sec):
    if sec is None:
        return "—"
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:06.3f}" if h else f"{m}:{s:06.3f}"


def fmt_tc(t, fps):
    """HH:MM:SS:FF timecode (non-drop) for time t at the given fps. A video with about one frame a second or
    fewer (a time-lapse) has no frames to count inside a second: its clock shows the real time, ending in 00."""
    fps = fps if fps and fps > 0 else 25.0
    if fps < 1.5:
        secs = int(max(0.0, t) + 1e-6)
        return f"{secs // 3600:02d}:{(secs // 60) % 60:02d}:{secs % 60:02d}:00"
    nom = int(round(fps))
    total_frames = int(max(0.0, t) * fps + 1e-6)
    ff = total_frames % nom
    secs = total_frames // nom
    return f"{secs // 3600:02d}:{(secs // 60) % 60:02d}:{secs % 60:02d}:{ff:02d}"


def frame_index(t, fps):
    fps = fps if fps and fps > 0 else 25.0
    return int(max(0.0, t) * fps + 1e-6)


def fmt_fps(fps):
    if not fps:
        return "—"
    if fps >= 0.5 and abs(fps - round(fps)) < 0.005:
        return f"{int(round(fps))}"
    return f"{fps:.3f}".rstrip("0").rstrip(".")


def fmt_kbytes(n):
    if n is None:
        return "—"
    return f"{n / 1024:.1f} KB" if n < 1024 * 1024 else f"{n / 1048576:.2f} MB"


def clamp(v, lo, hi):
    return lo if v < lo else hi if v > hi else v


# ---------------------------------------------------------------- names of versions
# Versions of one film are named alike ("Film (2019) 1080p BluRay x264.mkv", "Film (2019) 1080p WEB-DL x264.mkv"):
# the part in the middle is what tells them apart, so it is the part a shortened name must keep.
ELLIPSIS = "…"
_NAME_BREAKS = " ._-()[]{}"


def _words(name):
    """(from, to) of every word in a name: the runs between word breaks."""
    out, at = [], None
    for k, ch in enumerate(name):
        if ch in _NAME_BREAKS:
            if at is not None:
                out.append((at, k))
                at = None
        elif at is None:
            at = k
    if at is not None:
        out.append((at, len(name)))
    return out


def name_parts(names):
    """One (start, core, end) per name, which put together give the name again. The core is the part that tells
    this name from the others: from its first to its last word that no other name has ("BluRay"; "720p HDTV").
    A name without such a word is split where all the names stop and start being the same, at word breaks. A
    free slot (None or "") gives ("", "", ""). With fewer than two different names, or when a split would
    leave nothing as the core, the whole name is the core."""
    real = [n for n in names if n]
    if len(set(real)) < 2:
        return [("", n, "") if n else ("", "", "") for n in names]
    start = os.path.commonprefix(real)
    while start and start[-1] not in _NAME_BREAKS:
        start = start[:-1]
    rest = [n[len(start):] for n in real]
    end = os.path.commonprefix([r[::-1] for r in rest])[::-1]
    while end and end[0] not in _NAME_BREAKS:
        end = end[1:]
    out = []
    for n in names:
        if not n:
            out.append(("", "", ""))
            continue
        theirs = {o[a:b] for o in real if o != n for a, b in _words(o)}
        own = [(a, b) for a, b in _words(n) if n[a:b] not in theirs]
        if own:
            out.append((n[:own[0][0]], n[own[0][0]:own[-1][1]], n[own[-1][1]:]))
        elif len(n) - len(start) > len(end):
            out.append((start, n[len(start):len(n) - len(end)], end))
        else:
            out.append(("", n, ""))
    return out


def _longest(n, fits):
    """The largest k in 0..n for which fits(k) holds (fits must hold for 0 and stop holding as k grows)."""
    lo, hi = 0, n
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if fits(mid):
            lo = mid
        else:
            hi = mid - 1
    return lo


def fit_name(parts, width, measure):
    """The longest form of a name that fits `width` and still shows its core. `parts` is one tuple from
    name_parts; `measure(text)` gives a text's width in the same unit (QFontMetrics.horizontalAdvance).
    In order: the whole name; without the shared end; with the shared start cut short as well; the core alone
    between two "…"; the core itself cut short. A name with nothing shared is cut in the middle."""
    start, core, end = parts
    full = start + core + end
    if not full or measure(full) <= width:
        return full
    if not start and not end:
        k = _longest(len(full), lambda k: measure(full[:(k + 1) // 2] + ELLIPSIS + full[len(full) - k // 2:]) <= width)
        return full[:(k + 1) // 2] + ELLIPSIS + (full[len(full) - k // 2:] if k // 2 else "")
    tail = ELLIPSIS if end else ""
    if measure(start + core + tail) <= width:
        return start + core + tail

    def with_start(k):
        return (start[:k].rstrip() + ELLIPSIS + " " if k else ELLIPSIS if start else "") + core + tail

    if measure(with_start(0)) <= width:
        return with_start(_longest(len(start), lambda k: measure(with_start(k)) <= width))
    lead = ELLIPSIS if start else ""
    m = _longest(len(core), lambda m: measure(lead + core[:m].rstrip() + ELLIPSIS) <= width)
    return lead + core[:m].rstrip() + ELLIPSIS if m else ELLIPSIS
