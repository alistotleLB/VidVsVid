"""The first-run tour: a few steps that point at the real controls, one plain sentence each.

It is drawn on top of the main window (not a separate window): everything dims except the control being
explained, and a small card next to it holds the sentence with Back, Next and an always-visible Skip.
It shows once on a fresh install, can be replayed from the menu or About, and can be left at any step
(Skip, Esc); leaving early never blocks the app."""
from PySide6.QtCore import QEvent, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

from . import theme

CARD_W = 340
GAP = 14


class Tour(QWidget):
    finished = Signal(bool)                 # True = went through every step, False = skipped

    def __init__(self, window, steps):
        """steps: [(target, title, sentence)] where target is a widget or a function returning a QRect in
        window coordinates. Steps whose target is missing or hidden are left out."""
        super().__init__(window)
        self.win = window
        self.steps = [s for s in steps if self._rect_of(s[0]) is not None]
        self.i = 0
        self.setFocusPolicy(Qt.StrongFocus)
        self.setAttribute(Qt.WA_StyledBackground, False)

        self.card = QFrame(self)
        self.card.setObjectName("tourCard")
        self.card.setFixedWidth(CARD_W)
        self.card.setStyleSheet(
            f"QFrame#tourCard {{ background: {theme.PANEL2}; border: 1px solid #3A4658; border-radius: 10px; }}"
            f"QLabel {{ font-size: 13px; }}"
            f"QLabel#tourTitle {{ font-size: 15px; font-weight: 600; }}"
            f"QLabel#tourCount {{ font-size: 12px; color: {theme.MUTED}; }}"
            f"QPushButton {{ font-size: 13px; padding: 6px 14px; }}"
            f"QPushButton#primary {{ background: {theme.ACCENT}; border-color: {theme.ACCENT}; color: {theme.BG};"
            f" font-weight: 600; }}"
            f"QPushButton#primary:hover {{ background: #7BA3FF; border-color: #7BA3FF; }}"
            f"QPushButton#skip {{ background: transparent; border: none; color: {theme.MUTED}; padding: 6px 4px; }}"
            f"QPushButton#skip:hover {{ color: {theme.TEXT}; }}")
        col = QVBoxLayout(self.card)
        col.setContentsMargins(16, 14, 16, 12)
        col.setSpacing(8)
        self.title = QLabel()
        self.title.setObjectName("tourTitle")
        self.text = QLabel()
        self.text.setWordWrap(True)
        col.addWidget(self.title)
        col.addWidget(self.text)
        row = QHBoxLayout()
        row.setSpacing(8)
        self.count = QLabel()
        self.count.setObjectName("tourCount")
        self.count.setProperty("caption", True)        # "2 of 5": the one 12 px caption on the card
        self.skip = QPushButton("Skip tour")
        self.skip.setObjectName("skip")
        self.back = QPushButton("Back")
        self.next = QPushButton("Next")
        self.next.setObjectName("primary")
        for b in (self.skip, self.back, self.next):
            b.setCursor(Qt.PointingHandCursor)
            b.setFocusPolicy(Qt.NoFocus)
        self.skip.clicked.connect(lambda: self._end(False))
        self.back.clicked.connect(lambda: self._go(self.i - 1))
        self.next.clicked.connect(lambda: self._go(self.i + 1))
        row.addWidget(self.count)
        row.addStretch(1)
        row.addWidget(self.skip)
        row.addWidget(self.back)
        row.addWidget(self.next)
        col.addSpacing(2)
        col.addLayout(row)
        window.installEventFilter(self)

    # ------------------------------------------------------------ run
    def start(self):
        if not self.steps:
            self._end(False)
            return
        self.setGeometry(self.win.rect())
        self.show()
        self.raise_()
        self.setFocus()
        self._go(0)

    def _go(self, i):
        if i >= len(self.steps):
            self._end(True)
            return
        self.i = max(0, i)
        _target, title, sentence = self.steps[self.i]
        self.title.setText(title)
        self.text.setText(sentence)
        self.count.setText(f"{self.i + 1} of {len(self.steps)}")
        self.back.setVisible(self.i > 0)
        self.next.setText("Done" if self.i == len(self.steps) - 1 else "Next")
        self._place()
        self.update()
        self.setFocus()                     # the keys act on the tour, whatever had the keyboard meanwhile

    def _end(self, completed):
        self.win.removeEventFilter(self)
        self.hide()
        self.deleteLater()
        self.finished.emit(completed)

    # ------------------------------------------------------------ geometry
    def _rect_of(self, target):
        if callable(target):
            r = target()
            return r if r is not None and r.isValid() else None
        if target is None or not target.isVisible():
            return None
        return QRect(target.mapTo(self.win, target.rect().topLeft()), target.size())

    def hole(self):
        r = self._rect_of(self.steps[self.i][0]) if self.steps else None
        return (r or QRect(0, 0, 0, 0)).adjusted(-6, -6, 6, 6).intersected(self.rect())

    def _place(self):
        self.card.adjustSize()
        hole, me = self.hole(), self.rect()
        cw, ch = self.card.width(), self.card.height()
        x = min(max(hole.center().x() - cw // 2, 12), me.width() - cw - 12)
        if hole.bottom() + GAP + ch <= me.height() - 12:          # below the control
            y = hole.bottom() + GAP
        elif hole.top() - GAP - ch >= 12:                         # above it
            y = hole.top() - GAP - ch
        else:                                                     # beside it (tall targets such as the side panel)
            y = min(max(hole.center().y() - ch // 2, 12), me.height() - ch - 12)
            x = hole.left() - GAP - cw if hole.left() - GAP - cw >= 12 else min(hole.right() + GAP,
                                                                               me.width() - cw - 12)
        self.card.move(int(x), int(y))

    # ------------------------------------------------------------ events
    def event(self, ev):
        """The window's own shortcuts (Esc, Space, arrows and the rest) wait while the tour shows: every key
        comes here as a plain key press."""
        if ev.type() == QEvent.ShortcutOverride:
            ev.accept()
            return True
        return super().event(ev)

    def eventFilter(self, obj, ev):
        if obj is self.win and ev.type() == QEvent.Resize and self.isVisible():
            self.setGeometry(self.win.rect())
            self._place()
        return False

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        hole = QRectF(self.hole())
        shade = QPainterPath()
        shade.addRect(QRectF(self.rect()))
        cut = QPainterPath()
        cut.addRoundedRect(hole, 8, 8)
        p.fillPath(shade.subtracted(cut), QColor(6, 8, 12, 190))
        p.setPen(QPen(QColor(theme.ACCENT), 2))
        p.drawRoundedRect(hole, 8, 8)

    def mousePressEvent(self, ev):          # clicks never reach the app underneath while the tour is up
        ev.accept()

    def keyPressEvent(self, ev):
        k = ev.key()
        if k == Qt.Key_Escape:
            self._end(False)
        elif k in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Right, Qt.Key_Space):
            self._go(self.i + 1)
        elif k == Qt.Key_Left and self.i > 0:
            self._go(self.i - 1)
        else:
            ev.accept()
