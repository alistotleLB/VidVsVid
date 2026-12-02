"""Quiet test mode: lets tests run the real window without ever interrupting the person at the computer.

Switched on by VC_TEST_QUIET=1 and only when running from source (util.test_quiet), so the built app never
changes. Every top-level window then is see-through, cannot take focus, ignores the mouse, has no taskbar
button and is shown without being activated. It still lays out and draws normally, so QWidget.grab() gives real
screenshots. Menus and tooltips are never popped up by tests: grab() them without showing."""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QApplication, QWidget

_filter = None


def make_quiet(w):
    """Apply the quiet look to one top-level widget. Must run before the widget is first shown."""
    if w.windowType() in (Qt.Popup, Qt.ToolTip):
        w.setWindowOpacity(0.0)
        return
    w.setAttribute(Qt.WA_ShowWithoutActivating, True)
    w.setWindowFlags(w.windowFlags() | Qt.Tool | Qt.WindowDoesNotAcceptFocus | Qt.WindowTransparentForInput)
    w.setWindowOpacity(0.0)


def is_quiet(w) -> bool:
    """True when a shown window can neither be seen nor take focus (used by the test that proves quiet mode)."""
    f = w.windowFlags()
    return (w.windowOpacity() == 0.0 and bool(f & Qt.WindowDoesNotAcceptFocus)
            and bool(f & Qt.WindowTransparentForInput) and w.testAttribute(Qt.WA_ShowWithoutActivating))


class _QuietFilter(QObject):
    def eventFilter(self, obj, ev):
        # Polish is sent once, just before a widget is first shown: the last moment flags can change without a flash
        if ev.type() == QEvent.Polish and isinstance(obj, QWidget) and obj.isWindow():
            make_quiet(obj)
        return False


def install(app: QApplication):
    global _filter
    if _filter is None:
        _filter = _QuietFilter(app)
        app.installEventFilter(_filter)
