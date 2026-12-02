"""The mouse wheel scrolls panels, not the controls the pointer happens to pass over.

`guard(root)` gives every list (QComboBox), number box (QAbstractSpinBox) and slider (QSlider) under `root` one
shared event filter: a wheel turn over such a control changes it only while it has the keyboard (it was clicked
first). Otherwise the turn goes to the scroll area around it, which scrolls. Number boxes and lists that would
take the keyboard from the wheel alone (Qt.WheelFocus) get Qt.StrongFocus, so a passing wheel never selects them.
Used by the main window's side panel and the Settings window."""
from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractScrollArea, QAbstractSpinBox, QApplication, QComboBox, QSlider, QWidget

GUARDED = (QComboBox, QAbstractSpinBox, QSlider)


def has_keyboard(w):
    """True while w, or a part of it (a number box's text field), has the keyboard."""
    fw = QApplication.focusWidget()
    return fw is not None and (fw is w or w.isAncestorOf(fw))


def scroll_area_of(w):
    """The nearest scroll area around w (None if there is none)."""
    p = w.parentWidget()
    while p is not None:
        if isinstance(p, QAbstractScrollArea) and p.viewport() is not w and p.viewport().isAncestorOf(w):
            return p
        p = p.parentWidget()
    return None


class WheelGuard(QObject):
    def eventFilter(self, obj, ev):
        if ev.type() != QEvent.Wheel or not isinstance(obj, GUARDED) or has_keyboard(obj):
            return False
        area = scroll_area_of(obj)
        if area is not None:
            # the scroll area turns a wheel event on its viewport into a turn of its scroll bar
            QApplication.sendEvent(area.viewport(), ev)
        return True                    # never reaches the control, so its value stays as it is


def guard(root):
    """Install the guard on every list, number box and slider under root (root included). Returns the filter,
    which lives as long as root does; calling guard again later also covers controls added since."""
    f = getattr(root, "_wheel_guard", None)
    if f is None:
        f = WheelGuard(root)
        root._wheel_guard = f
    widgets = [root] if isinstance(root, GUARDED) else []
    for cls in GUARDED:
        widgets += root.findChildren(cls)
    for w in widgets:
        if not isinstance(w, QWidget) or w.property("vcWheelGuard"):
            continue
        w.setProperty("vcWheelGuard", True)
        if w.focusPolicy() == Qt.WheelFocus:
            w.setFocusPolicy(Qt.StrongFocus)
        w.installEventFilter(f)
    return f
