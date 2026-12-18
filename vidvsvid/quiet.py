"""Quiet test mode: lets tests run the real window without ever interrupting the person at the computer.

Switched on by VC_TEST_QUIET=1 and only when running from source (util.test_quiet), so the built app never
changes. Every window of the run is a real, visible window at full size, but it opens behind all other windows,
never takes the focus and has no taskbar button. It is shown see-through first, sent to the back, then made
solid, so nothing flashes in front. With VC_TEST_HIDDEN=1 it stays see-through and ignores the mouse as well.
Menus and tooltips would always open in front, so they stay see-through: tests grab() them without showing."""
import logging
import os

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtWidgets import QApplication, QWidget

log = logging.getLogger(__name__)

_filter = None
HWND_BOTTOM = 1
_NOSIZE_NOMOVE_NOACTIVATE = 0x0001 | 0x0002 | 0x0010


def hidden():
    return os.environ.get("VC_TEST_HIDDEN") == "1"


def make_quiet(w):
    """Apply the quiet look to one top-level widget. Must run before the widget is first shown."""
    w.setWindowOpacity(0.0)                     # solid again once it is behind everything (send_to_back)
    if w.windowType() in (Qt.Popup, Qt.ToolTip):
        return
    w.setAttribute(Qt.WA_ShowWithoutActivating, True)
    flags = w.windowFlags() | Qt.Tool | Qt.WindowDoesNotAcceptFocus
    w.setWindowFlags(flags | Qt.WindowTransparentForInput if hidden() else flags)


def send_to_back(w):
    """Put a window that was just shown behind all others without activating it, then make it solid."""
    if hidden() or w.windowType() in (Qt.Popup, Qt.ToolTip):
        return
    if QApplication.platformName() == "windows":
        import ctypes
        from ctypes import wintypes
        fn = ctypes.WinDLL("user32", use_last_error=True).SetWindowPos
        fn.argtypes = [wintypes.HWND, wintypes.HWND, *[ctypes.c_int] * 4, wintypes.UINT]
        if not fn(int(w.winId()), HWND_BOTTOM, 0, 0, 0, 0, _NOSIZE_NOMOVE_NOACTIVATE):
            log.warning("could not put a test window behind the others; it stays see-through")
            return
    w.setWindowOpacity(1.0)


def is_quiet(w) -> bool:
    """True when a shown window cannot take the focus (and cannot be seen either, where it would be in front)."""
    f = w.windowFlags()
    calm = bool(f & Qt.WindowDoesNotAcceptFocus) and w.testAttribute(Qt.WA_ShowWithoutActivating)
    if hidden():
        return calm and w.windowOpacity() == 0.0 and bool(f & Qt.WindowTransparentForInput)
    return w.windowOpacity() == 0.0 if w.windowType() in (Qt.Popup, Qt.ToolTip) else calm


def in_front_of(w):
    """Titles of other programs' visible windows that lie behind this one: [] when it is truly at the back."""
    import ctypes
    from ctypes import wintypes
    u = ctypes.WinDLL("user32")
    u.GetWindow.argtypes, u.GetWindow.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
    out, h = [], u.GetWindow(int(w.winId()), 2)            # GW_HWNDNEXT: the next window further back
    while h:
        pid, cls, name = wintypes.DWORD(), ctypes.create_unicode_buffer(64), ctypes.create_unicode_buffer(120)
        u.GetWindowThreadProcessId(wintypes.HWND(h), ctypes.byref(pid))
        u.GetClassNameW(wintypes.HWND(h), cls, 64)
        u.GetWindowTextW(wintypes.HWND(h), name, 120)
        if (u.IsWindowVisible(wintypes.HWND(h)) and name.value and pid.value != os.getpid()
                and cls.value not in ("Progman", "WorkerW")):              # (the desktop itself)
            out.append(name.value)
        h = u.GetWindow(h, 2)
    return out


class _QuietFilter(QObject):
    def eventFilter(self, obj, ev):
        # Polish is sent once, just before a widget is first shown: the last moment flags can change without a flash
        if ev.type() == QEvent.Polish and isinstance(obj, QWidget) and obj.isWindow():
            make_quiet(obj)
        elif ev.type() == QEvent.Show and not ev.spontaneous() and isinstance(obj, QWidget) and obj.isWindow():
            send_to_back(obj)
            QTimer.singleShot(0, obj, lambda w=obj: w.isVisible() and send_to_back(w))    # now that it is up
        return False


def install(app: QApplication):
    global _filter
    if _filter is None:
        _filter = _QuietFilter(app)
        app.installEventFilter(_filter)
