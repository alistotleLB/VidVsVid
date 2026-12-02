"""Explorer integration: a "Compare" entry in the right-click menu of video files (current user only, no admin).

Each video extension gets HKCU\\Software\\Classes\\SystemFileAssociations\\<ext>\\shell\\VidVsVid.
On Windows 11 classic entries like this one appear under "Show more options" (or Shift+F10).
Up to 2.3 the app was called VideoCompare and its entry sat under ...\\shell\\VideoCompare: that old entry is
read as ours and removed whenever the new one is written, so the menu never shows "Compare" twice."""
import logging
import os
import sys

from .util import IS_WIN, app_dir, is_frozen

log = logging.getLogger(__name__)

VERB = "VidVsVid"
OLD_VERB = "VideoCompare"
OUR_EXES = ("vidvsvid.exe", "videocompare.exe")
LABEL = "Compare"
EXTENSIONS = (".mp4", ".m4v", ".mov", ".qt", ".mkv", ".webm", ".avi", ".mxf", ".ts", ".mts", ".m2ts", ".m2t",
              ".mpg", ".mpeg", ".m2v", ".vob", ".wmv", ".asf", ".flv", ".ogv", ".3gp", ".3g2", ".dv", ".y4m",
              ".hevc", ".h265", ".265", ".h264", ".264", ".ivf", ".mod", ".tod", ".mjpeg", ".mj2", ".nut")
_SHCNE_ASSOCCHANGED = 0x08000000


def _key(ext, verb=VERB):
    return rf"Software\Classes\SystemFileAssociations\{ext}\shell\{verb}"


def command_line():
    """How Explorer should start VidVsVid with one file."""
    if is_frozen():
        return f'"{sys.executable}" "%1"'
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.isfile(pyw):
        exe = pyw                                 # no console window
    return f'"{exe}" "{os.path.join(app_dir(), "main.py")}" "%1"'


def icon_value():
    if is_frozen():
        return f'"{sys.executable}",0'
    ico = os.path.join(app_dir(), "VidVsVid.ico")
    if not os.path.isfile(ico):
        try:
            from PySide6.QtGui import QGuiApplication
            if QGuiApplication.instance() is None:
                os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
                globals()["_icon_app"] = QGuiApplication(sys.argv[:1])
            from .widgets import save_app_ico
            save_app_ico(ico)
        except Exception:  # noqa: BLE001
            log.warning("could not write the menu icon", exc_info=True)
            return None
    return ico


def _notify():
    try:
        import ctypes
        ctypes.windll.shell32.SHChangeNotify(_SHCNE_ASSOCCHANGED, 0, None, None)
    except Exception:  # noqa: BLE001
        log.debug("SHChangeNotify failed", exc_info=True)


def registered_command():
    """The command currently registered (under this name or the app's old one), or None."""
    if not IS_WIN:
        return None
    import winreg
    for verb in (VERB, OLD_VERB):
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _key(EXTENSIONS[0], verb) + r"\command") as k:
                return winreg.QueryValueEx(k, "")[0]
        except OSError:
            continue
    return None


def is_registered():
    return registered_command() is not None


def register():
    if not IS_WIN:
        raise OSError("The right-click menu entry is only available on Windows.")
    import winreg
    cmd = command_line()
    icon = icon_value()
    for ext in EXTENSIONS:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _key(ext), 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, LABEL)
            winreg.SetValueEx(k, "MultiSelectModel", 0, winreg.REG_SZ, "Player")
            if icon:
                winreg.SetValueEx(k, "Icon", 0, winreg.REG_SZ, icon)
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, _key(ext) + r"\command", 0, winreg.KEY_WRITE) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, cmd)
    _delete(OLD_VERB)                              # the entry from before the new name: never two "Compare" lines
    _notify()
    log.info("Explorer menu entry registered: %s", cmd)


def _delete(verb):
    import winreg
    for ext in EXTENSIONS:
        for sub in (r"\command", ""):
            try:
                winreg.DeleteKey(winreg.HKEY_CURRENT_USER, _key(ext, verb) + sub)
            except OSError:
                pass


def unregister():
    if not IS_WIN:
        return
    for verb in (VERB, OLD_VERB):
        _delete(verb)
    _notify()
    log.info("Explorer menu entry removed")


def refresh_if_moved():
    """If the entry exists but points at an old location (folder moved / portable copy), update it."""
    try:
        from .util import test_quiet
        if test_quiet():                           # tests never touch the registry
            return False
        cur = registered_command()
        if cur is not None and cur != command_line():
            # "moved" means the registered copy is gone. While it still exists, a second copy (another folder, a
            # test build, a run from source) must not take the entry away; ticking the box in Settings does that.
            target = cur.split('"')[1] if cur.startswith('"') and cur.count('"') >= 2 else ""
            if target and os.path.isfile(target) and os.path.basename(target).lower() in OUR_EXES:
                return False
            register()
            return True
    except Exception:  # noqa: BLE001
        log.warning("could not refresh the Explorer menu entry", exc_info=True)
    return False


if __name__ == "__main__":             # python -m vidvsvid.winshell install|uninstall
    action = (sys.argv[1] if len(sys.argv) > 1 else "install").lower()
    if action in ("uninstall", "remove"):
        unregister()
        print("Removed the 'Compare' entry from the right-click menu.")
    else:
        register()
        print("Added 'Compare' to the right-click menu of video files.")
