"""Custom widgets: timeline, metadata comparison table, scopes, metric cards, slot chips, icons."""
import os
import textwrap

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRectF, Qt, Signal
from PySide6.QtGui import (QBrush, QColor, QFont, QFontDatabase, QFontMetrics, QIcon, QImage, QPainter, QPainterPath,
                           QPainterPathStroker, QPen, QPixmap, QPolygonF)
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
                               QStyledItemDelegate, QTableWidget, QTableWidgetItem, QToolButton, QToolTip,
                               QWidget)

from . import quality, theme, util
from .metadata import NEUTRAL_LABELS
from .util import fit_name, fmt_duration, fmt_tc, name_parts

# The only text sizes (px) in the hand-drawn views, and the one bold weight (UI audit 13): captions and hints,
# body, the verdict, page titles, the score number. Nothing smaller than 12 px.
FS_CAPTION, FS_BODY, FS_HEAD, FS_TITLE, FS_NUMBER = 12, 13, 15, 17, 30
BOLD = QFont.DemiBold


def _font(base, px, bold=False, mono=False):
    """A copy of `base` (or the system's fixed-width font) at `px` pixels, optionally in the one bold weight."""
    f = QFont(QFontDatabase.systemFont(QFontDatabase.FixedFont) if mono else base)
    f.setPixelSize(px)
    f.setWeight(BOLD if bold else QFont.Normal)
    return f


def _fmt_time(t, fps):
    """Timecode at the video's frame rate when it is known, else minutes and thousandths."""
    return fmt_tc(t, fps) if fps and fps > 0 else fmt_duration(t)


def _wrap_lines(text, fm, width):
    """`text` broken into lines no wider than `width` at the font metrics `fm` (words are never split)."""
    words, lines, cur = text.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if fm.horizontalAdvance(t) > width and cur:
            lines.append(cur)
            cur = w
        else:
            cur = t
    if cur:
        lines.append(cur)
    return lines


# ---------------------------------------------------------------- icons
def make_icon(kind, size=22):
    pm = QPixmap(size * 2, size * 2)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(2, 2)
    pen = QPen(QColor("#D5DAE3"), 1.6)
    pen.setJoinStyle(Qt.RoundJoin)
    pen.setCapStyle(Qt.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.NoBrush)
    s = size
    m = 4
    if kind == "side":
        w = (s - 2 * m - 3) / 2
        p.drawRoundedRect(QRectF(m, m + 2, w, s - 2 * m - 4), 2, 2)
        p.drawRoundedRect(QRectF(m + w + 3, m + 2, w, s - 2 * m - 4), 2, 2)
    elif kind == "stack":
        h = (s - 2 * m - 3) / 2
        p.drawRoundedRect(QRectF(m, m, s - 2 * m, h), 2, 2)
        p.drawRoundedRect(QRectF(m, m + h + 3, s - 2 * m, h), 2, 2)
    elif kind == "wipe":
        p.drawRoundedRect(QRectF(m, m + 2, s - 2 * m, s - 2 * m - 4), 2, 2)
        p.setPen(QPen(QColor(theme.ACCENT), 2))
        p.drawLine(QPointF(s / 2 + 1, m), QPointF(s / 2 + 1, s - m))
        p.setBrush(QColor(theme.ACCENT))
        p.drawEllipse(QPointF(s / 2 + 1, s / 2), 2.2, 2.2)
    elif kind == "diff":                               # Δ, the sign for "difference" (no frame, no red)
        p.drawPolygon(QPolygonF([QPointF(s / 2, m + 1), QPointF(s - m - 1, s - m - 1), QPointF(m + 1, s - m - 1)]))
    elif kind == "single":
        p.drawRoundedRect(QRectF(m, m + 2, s - 2 * m, s - 2 * m - 4), 2, 2)
        p.setBrush(QColor("#D5DAE3"))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(QRectF(m + 3, m + 5, s - 2 * m - 6, s - 2 * m - 10), 1, 1)
    elif kind in ("play", "pause", "next", "prev"):
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#E6E9EF"))
        if kind == "play":
            p.drawPolygon(QPolygonF([QPointF(8, 5), QPointF(8, s - 5), QPointF(s - 5, s / 2)]))
        elif kind == "pause":
            p.drawRoundedRect(QRectF(7, 5, 3.4, s - 10), 1, 1)
            p.drawRoundedRect(QRectF(s - 10.4, 5, 3.4, s - 10), 1, 1)
        elif kind == "next":
            p.drawPolygon(QPolygonF([QPointF(6, 6), QPointF(6, s - 6), QPointF(s - 8, s / 2)]))
            p.drawRect(QRectF(s - 7.5, 6, 2.2, s - 12))
        else:
            p.drawPolygon(QPolygonF([QPointF(s - 6, 6), QPointF(s - 6, s - 6), QPointF(8, s / 2)]))
            p.drawRect(QRectF(5.3, 6, 2.2, s - 12))
    elif kind == "grid":
        for k in (1, 2):
            p.drawLine(QPointF(m + k * (s - 2 * m) / 3, m), QPointF(m + k * (s - 2 * m) / 3, s - m))
            p.drawLine(QPointF(m, m + k * (s - 2 * m) / 3), QPointF(s - m, m + k * (s - 2 * m) / 3))
        p.drawRect(QRectF(m, m, s - 2 * m, s - 2 * m))
    elif kind == "fit":
        for (x, y, dx, dy) in ((m, m, 1, 1), (s - m, m, -1, 1), (m, s - m, 1, -1), (s - m, s - m, -1, -1)):
            p.drawLine(QPointF(x, y), QPointF(x + dx * 4, y))
            p.drawLine(QPointF(x, y), QPointF(x, y + dy * 4))
    elif kind == "one":
        p.setFont(_font(QFont("Segoe UI"), FS_CAPTION, bold=True))
        p.drawText(QRectF(0, 0, s, s), Qt.AlignCenter, "1:1")
    elif kind == "camera":
        p.drawRoundedRect(QRectF(m - 1, m + 3, s - 2 * m + 2, s - 2 * m - 3), 2.5, 2.5)
        p.drawEllipse(QPointF(s / 2, s / 2 + 1.5), 3.2, 3.2)
        p.drawLine(QPointF(s / 2 - 3, m + 3), QPointF(s / 2 - 2, m))
        p.drawLine(QPointF(s / 2 + 3, m + 3), QPointF(s / 2 + 2, m))
    elif kind == "panel":
        p.drawRoundedRect(QRectF(m, m + 1, s - 2 * m, s - 2 * m - 2), 2, 2)
        p.drawLine(QPointF(s - m - 6, m + 1), QPointF(s - m - 6, s - m - 1))
    elif kind == "hud":
        p.drawRoundedRect(QRectF(m, m + 2, s - 2 * m, s - 2 * m - 4), 2, 2)
        p.drawLine(QPointF(m + 3, m + 6), QPointF(s - m - 6, m + 6))
        p.drawLine(QPointF(m + 3, m + 10), QPointF(s - m - 10, m + 10))
    elif kind == "pixel":
        p.drawLine(QPointF(s / 2, m), QPointF(s / 2, s - m))
        p.drawLine(QPointF(m, s / 2), QPointF(s - m, s / 2))
        p.drawRect(QRectF(s / 2 - 2.5, s / 2 - 2.5, 5, 5))
    elif kind == "loupe":                              # a magnifying lens with a "+" (not the search icon)
        c = QPointF(s / 2 - 2, s / 2 - 2)
        p.drawEllipse(c, 5.5, 5.5)
        p.drawLine(c + QPointF(-2.6, 0), c + QPointF(2.6, 0))
        p.drawLine(c + QPointF(0, -2.6), c + QPointF(0, 2.6))
        p.setPen(QPen(QColor("#D5DAE3"), 2.4, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(s / 2 + 2.2, s / 2 + 2.2), QPointF(s - m, s - m))
    elif kind == "flicker":
        p.drawRoundedRect(QRectF(m, m + 3, 8, s - 2 * m - 6), 1.5, 1.5)
        p.setBrush(QColor("#D5DAE3"))
        p.drawRoundedRect(QRectF(s - m - 8, m + 3, 8, s - 2 * m - 6), 1.5, 1.5)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(m + 9.5, s / 2), QPointF(s - m - 9.5, s / 2))
    elif kind == "bars":
        p.drawRoundedRect(QRectF(m, m, s - 2 * m, s - 2 * m), 2, 2)
        p.setBrush(QColor("#D5DAE3"))
        p.drawRect(QRectF(m, m, s - 2 * m, 3.2))
        p.drawRect(QRectF(m, s - m - 3.2, s - 2 * m, 3.2))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(QColor(theme.DIFF_COLOR), 1.8))
        p.drawLine(QPointF(m + 2, s - m - 2), QPointF(s - m - 2, m + 2))
    elif kind == "gear":
        c = QPointF(s / 2, s / 2)
        p.setPen(QPen(QColor("#D5DAE3"), 2.6, Qt.SolidLine, Qt.RoundCap))
        import math as _m
        for k in range(8):
            a = _m.pi * k / 4
            p.drawLine(c + QPointF(_m.cos(a) * 5.2, _m.sin(a) * 5.2), c + QPointF(_m.cos(a) * 8.2, _m.sin(a) * 8.2))
        p.setPen(QPen(QColor("#D5DAE3"), 1.8))
        p.drawEllipse(c, 5.0, 5.0)
        p.drawEllipse(c, 1.8, 1.8)
    elif kind == "menu":
        for k in range(3):
            y = m + 3 + k * (s - 2 * m - 6) / 2
            p.drawLine(QPointF(m + 1, y), QPointF(s - m - 1, y))
    elif kind in ("wipe_v", "wipe_h", "wipe_d"):
        # a two-headed arrow the way the split line moves: sideways for a vertical line, up and down for a
        # horizontal one, corner to corner for a diagonal one (so it never looks like the Wipe layout icon)
        a, b = {"wipe_v": (QPointF(m + 2, s / 2), QPointF(s - m - 2, s / 2)),
                "wipe_h": (QPointF(s / 2, m + 2), QPointF(s / 2, s - m - 2)),
                "wipe_d": (QPointF(m + 2, s - m - 2), QPointF(s - m - 2, m + 2))}[kind]
        p.drawLine(a, b)
        d = b - a
        ln = (d.x() ** 2 + d.y() ** 2) ** 0.5
        ux, uy = d.x() / ln, d.y() / ln
        for tip, sx in ((b, 1), (a, -1)):                # arrow heads: two 4 px strokes at 45° from each tip
            for side in (1, -1):
                hx = -sx * (ux - side * uy) * 4 / 2 ** 0.5
                hy = -sx * (uy + side * ux) * 4 / 2 ** 0.5
                p.drawLine(tip, tip + QPointF(hx, hy))
    elif kind in ("chev_down", "chev_right"):          # open / closed marker of a panel that folds away
        a, b = s * 0.32, s * 0.18
        c = QPointF(s / 2, s / 2)
        pts = ([QPointF(c.x() - a, c.y() - b), QPointF(c.x(), c.y() + b), QPointF(c.x() + a, c.y() - b)]
               if kind == "chev_down" else
               [QPointF(c.x() - b, c.y() - a), QPointF(c.x() + b, c.y()), QPointF(c.x() - b, c.y() + a)])
        p.drawPolyline(QPolygonF(pts))
    p.end()
    pm.setDevicePixelRatio(2)          # keep the 2x pixels: sharp at 150 % / 200 % display scaling, same logical size
    return QIcon(pm)


# The VidVsVid mark, redrawn from Ali's logo artwork (docs/brand/vidvsvid-logo.png) so it stays sharp at every
# size. All numbers are that artwork's pixels, measured from the mark's top-left corner.
MARK_W, MARK_H = 813.0, 478.0
MARK_GREY = "#B5B4A9"         # the left pane: one version
MARK_YELLOW = theme.BRAND_YELLOW   # the right pane and the tick badge: the better version
MARK_GROUND = "#0C0F18"       # the artwork's ground; the icon's tile
_PANE_W, _PANE_H, _PANE_R, _PANE_GAP = 388.0, 466.0, 82.0, 30.0
_BADGE = (733.5, 397.0)       # centre of the tick badge
_BADGE_DISC, _BADGE_RING = 80.0, 97.0


def _mark_paths(badge=True, tick_width=17.0):
    """(grey shape, yellow shape) in the mark's own space. badge=False leaves the tick badge out (sizes at
    which it would be a smudge); tick_width thickens the tick where the artwork's 17 would be under a pixel."""
    w, h, r = _PANE_W, _PANE_H, _PANE_R
    left = QPainterPath()                              # rounded on its outer (left) side only
    left.moveTo(w, 0)
    left.lineTo(r, 0)
    left.arcTo(0, 0, 2 * r, 2 * r, 90, 90)
    left.lineTo(0, h - r)
    left.arcTo(0, h - 2 * r, 2 * r, 2 * r, 180, 90)
    left.lineTo(w, h)
    left.closeSubpath()
    x0 = w + _PANE_GAP
    x1 = x0 + w
    right = QPainterPath()                             # rounded on its outer (right) side only
    right.moveTo(x0, 0)
    right.lineTo(x1 - r, 0)
    right.arcTo(x1 - 2 * r, 0, 2 * r, 2 * r, 90, -90)
    right.lineTo(x1, h - r)
    right.arcTo(x1 - 2 * r, h - 2 * r, 2 * r, 2 * r, 0, -90)
    right.lineTo(x0, h)
    right.closeSubpath()
    for pane, pts in ((left, ((137, 128), (137, 326), (294, 226))), (right, ((532, 130), (532, 326), (685, 226)))):
        arrow = QPainterPath()                         # the play arrows are holes: the ground shows through
        arrow.addPolygon(QPolygonF([QPointF(x, y) for x, y in pts]))
        arrow.closeSubpath()
        pane -= arrow
    if badge:
        ring = QPainterPath()
        ring.addEllipse(QPointF(*_BADGE), _BADGE_RING, _BADGE_RING)
        right -= ring
        right |= _badge_path(tick_width)
    return left, right


def _badge_path(tick_width=17.0):
    """The tick badge in the mark's own space: a disc with the tick cut out of it (the tick is a hole)."""
    disc = QPainterPath()
    disc.addEllipse(QPointF(*_BADGE), _BADGE_DISC, _BADGE_DISC)
    tick = QPainterPath()
    tick.moveTo(694, 395)
    tick.lineTo(719, 422)
    tick.lineTo(771, 365)
    pen = QPainterPathStroker()
    pen.setWidth(tick_width)
    pen.setCapStyle(Qt.RoundCap)
    pen.setJoinStyle(Qt.RoundJoin)
    return disc - pen.createStroke(tick)


def draw_tick_badge(p, centre, radius, color):
    """The logo's tick badge at any size: a disc of `radius` px around `centre` in `color`, the tick cut out of it
    so the ground shows through. The tick is never thinner than 1.5 px on the device."""
    t = p.worldTransform()
    device = abs(t.m11() * t.m22() - t.m12() * t.m21()) ** 0.5 or 1.0
    s = radius / _BADGE_DISC
    p.save()
    p.translate(centre)
    p.scale(s, s)
    p.translate(-_BADGE[0], -_BADGE[1])
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    p.drawPath(_badge_path(max(17.0, 1.5 / (s * device))))
    p.restore()


def _draw_app_mark(p, width_px):
    """The mark in its own MARK_W x MARK_H space: a grey pane and a yellow pane, each with a play arrow, and
    the tick badge on the yellow one. width_px is how wide it ends up in real pixels: the tick is never thinner
    than about a pixel and a half."""
    left, right = _mark_paths(tick_width=max(17.0, 1.5 * MARK_W / max(1.0, width_px)))
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(MARK_GREY))
    p.drawPath(left)
    p.setBrush(QColor(MARK_YELLOW))
    p.drawPath(right)


ICON_SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)
_SMALL_ICON = 48          # below this the icon is the two panes set on whole pixels, without the badge


def _draw_small_icon(p, size):
    """Icons under 48 px: a scaled-down mark blurs (its gap is under a pixel), so the tile fills the square and
    the two panes with their play arrows sit on whole pixels. The badge is left out: it would be a 3 px dot."""
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(MARK_GROUND))
    p.drawRoundedRect(QRectF(0, 0, size, size), size * 0.2, size * 0.2)
    m = 1 if size <= 24 else 2
    gap = 2
    pw = (size - 2 * m - gap) // 2
    ph = int(round(pw * _PANE_H / _PANE_W))
    if (size - ph) % 2:
        ph += 1
    y = (size - ph) // 2
    whole = QPainterPath()
    r = pw * _PANE_R / _PANE_W
    whole.addRoundedRect(QRectF(m, y, 2 * pw + gap, ph), r, r)
    for x, col in ((m, MARK_GREY), (m + pw + gap, MARK_YELLOW)):
        pane = QPainterPath()
        pane.addRect(QRectF(x, y, pw, ph))
        arrow = QPainterPath()
        arrow.addPolygon(QPolygonF([QPointF(x + pw * 0.33, y + ph * 0.28), QPointF(x + pw * 0.33, y + ph * 0.72),
                                    QPointF(x + pw * 0.76, y + ph * 0.5)]))
        arrow.closeSubpath()
        p.setBrush(QColor(col))
        p.drawPath(whole.intersected(pane) - arrow)


def make_app_icon_image(size=256):
    """The app icon: the mark on a tile in the logo's dark ground, so it reads on light and dark taskbars."""
    img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing, True)
    if size < _SMALL_ICON:
        _draw_small_icon(p, size)
        p.end()
        return img
    s = size / 64.0
    p.scale(s, s)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(MARK_GROUND))
    p.drawRoundedRect(QRectF(1, 1, 62, 62), 13, 13)
    mark_w = 54.0                                      # the mark's width in the icon's 64-unit space
    k = mark_w / MARK_W
    p.translate((64 - mark_w) / 2, (64 - MARK_H * k) / 2)
    p.scale(k, k)
    _draw_app_mark(p, mark_w * s)
    p.end()
    return img


def save_app_ico(path):
    """Write the icon as a Windows .ico with every size in it (Qt's own ICO writer stores one size, which
    Windows then shrinks into a blur). Sizes under 256 are stored as plain bitmaps, 256 as PNG."""
    import struct

    from PySide6.QtCore import QBuffer, QByteArray, QIODevice
    blobs = []
    for size in ICON_SIZES:
        img = make_app_icon_image(size).convertToFormat(QImage.Format_ARGB32)
        if size >= 256:
            ba = QByteArray()
            buf = QBuffer(ba)
            buf.open(QIODevice.WriteOnly)
            img.save(buf, "PNG")
            buf.close()
            blobs.append((size, bytes(ba)))
            continue
        px = np.frombuffer(img.constBits(), np.uint8).reshape(size, img.bytesPerLine())[:, :size * 4]
        rows = px[::-1].tobytes()                       # bottom-up BGRA
        mask = bytes(((size + 31) // 32) * 4 * size)    # the 1-bit mask: all zero, the alpha channel does the work
        head = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(rows) + len(mask), 0, 0, 0, 0)
        blobs.append((size, head + rows + mask))
    out = struct.pack("<HHH", 0, 1, len(blobs))
    offset = 6 + 16 * len(blobs)
    for size, blob in blobs:
        out += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(blob), offset)
        offset += len(blob)
    with open(path, "wb") as f:
        f.write(out + b"".join(blob for _size, blob in blobs))
    return True


def make_app_mark(height=72, dpr=2.0):
    """The app's mark without the icon's dark tile, for dark grounds such as the About window."""
    s = height / MARK_H
    width = int(round(MARK_W * s))
    pm = QPixmap(int(width * dpr), int(height * dpr))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing, True)
    p.scale(s * dpr, s * dpr)
    _draw_app_mark(p, width * dpr)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def make_app_icon():
    icon = QIcon()
    for sz in ICON_SIZES:
        icon.addPixmap(QPixmap.fromImage(make_app_icon_image(sz)))
    return icon


# ---------------------------------------------------------------- slot chip
class SlotChip(QFrame):
    openClicked = Signal(int)
    clearClicked = Signal(int)

    def __init__(self, idx, parent=None):
        super().__init__(parent)
        self.idx = idx
        self._path = None
        self._parts = None         # this chip's (start, core, end) from util.name_parts, or None
        self._compact = False
        self.setObjectName("card")
        self.setFixedHeight(34)
        self.setMinimumWidth(150)
        self.setMaximumWidth(260)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 4, 0)
        lay.setSpacing(6)
        self.badge = QLabel(theme.SLOT_NAMES[idx])
        self.badge.setFixedSize(22, 22)
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setStyleSheet(f"background:{theme.SLOT_COLORS[idx]}; color:#0B0D11; border-radius:11px; "
                                 f"font-weight:600;")
        self.name = QLabel("Open video…")
        self.name.setObjectName("muted")
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.name.installEventFilter(self)             # re-fit the file name when the label's width changes
        self.close_btn = QToolButton()
        self.close_btn.setText("✕")
        self.close_btn.setAutoRaise(True)
        self.close_btn.setFocusPolicy(Qt.NoFocus)
        self.close_btn.setFixedSize(24, 24)            # a comfortable target (UI audit 21)
        self.close_btn.setToolTip(f"Close video {theme.SLOT_NAMES[idx]}")
        self.close_btn.setStyleSheet(f"QToolButton{{border:none;background:transparent;color:{theme.MUTED};"
                                     f"padding:0;}}"
                                     f"QToolButton:hover{{color:{theme.TEXT};background:transparent;}}")
        self.close_btn.clicked.connect(lambda: self.clearClicked.emit(self.idx))
        self.close_btn.hide()
        lay.addWidget(self.badge)
        lay.addWidget(self.name, 1)
        lay.addWidget(self.close_btn)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip(f"Open video {theme.SLOT_NAMES[idx]}")

    def set_path(self, path):
        self._path = path
        letter = theme.SLOT_NAMES[self.idx]
        if path:
            self._fit_name()
            self.name.setObjectName("")
            self.name.setStyleSheet(f"color:{theme.TEXT};")
            self.close_btn.show()
            self.setToolTip(f"{path}\nClick to open a different video as {letter}")
        else:
            self.name.setText("Open" if self._compact else "Open video…")
            self.name.setStyleSheet(f"color:{theme.MUTED};")
            self.close_btn.hide()
            self.setToolTip(f"Open video {letter}")
        self.name.setVisible(not (self._compact and path))

    def set_name_parts(self, parts):
        """`parts`: this chip's tuple from util.name_parts (the names of all open videos), or None. With parts the
        file name is shortened so the part that tells it from the other videos stays visible; with None it is the
        plain file name. The tooltip always has the full path."""
        self._parts = tuple(parts) if parts else None
        self._fit_name()

    def _fit_name(self):
        if not self._path:
            return
        full = os.path.basename(self._path)
        parts = self._parts if self._parts and "".join(self._parts) == full else None   # parts of another name
        if parts is None:
            self.name.setText(full)
            return
        self.name.setText(fit_name(parts, self.name.contentsRect().width(), self.name.fontMetrics().horizontalAdvance))

    def eventFilter(self, obj, ev):
        if obj is self.name and ev.type() == QEvent.Resize:
            self._fit_name()
        return super().eventFilter(obj, ev)

    def set_compact(self, on):
        """In a narrow window the chip is just its letter and the close button (the file name, which would be cut
        to two letters, is on the picture and in the tooltip); an empty chip says "Open"."""
        self._compact = bool(on)
        self.setMinimumWidth(78 if on else 150)
        self.set_path(self._path)

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self.openClicked.emit(self.idx)


# ---------------------------------------------------------------- timeline
class Timeline(QWidget):
    seekRequested = Signal(float)
    scrubStarted = Signal()
    scrubFinished = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(34)
        self.setMouseTracking(True)
        self.dur = 0.0
        self.t = 0.0
        self.marks = []
        self.in_t = None
        self.out_t = None
        self._drag = False
        self._hover = None
        self._fps = 0.0
        self.setCursor(Qt.PointingHandCursor)

    def set_fps(self, fps):
        """The reference video's frame rate: with one, the hover bubble shows timecode (00:00:12:03)."""
        self._fps = float(fps or 0.0)
        self.update()

    def set_inout(self, in_t, out_t):
        self.in_t, self.out_t = in_t, out_t
        self.update()

    def set_range(self, dur):
        self.dur = max(0.0, dur)
        self.update()

    def set_value(self, t):
        if not self._drag:
            self.t = t
            self.update()

    def set_marks(self, marks):
        self.marks = marks
        self.update()

    def _x_to_t(self, x):
        l, r = 10, self.width() - 10
        return max(0.0, min(1.0, (x - l) / max(1, r - l))) * self.dur

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.dur > 0:
            self._drag = True
            self.scrubStarted.emit()
            self.t = self._x_to_t(ev.position().x())
            self.seekRequested.emit(self.t)
            self.update()

    def mouseMoveEvent(self, ev):
        self._hover = ev.position().x()
        if self._drag:
            self.t = self._x_to_t(ev.position().x())
            self.seekRequested.emit(self.t)
        self.update()

    def mouseReleaseEvent(self, ev):
        if self._drag:
            self._drag = False
            self.scrubFinished.emit()
            self.update()

    def leaveEvent(self, ev):
        self._hover = None
        self.update()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        l, r = 10, self.width() - 10
        cy = self.height() / 2 + 2
        groove = QRectF(l, cy - 3, r - l, 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#2A3240"))
        p.drawRoundedRect(groove, 3, 3)
        if self.dur > 0:
            if self.in_t is not None or self.out_t is not None:
                a = 0.0 if self.in_t is None else self.in_t
                b = self.dur if self.out_t is None else self.out_t
                xa = l + (r - l) * min(1.0, a / self.dur)
                xb = l + (r - l) * min(1.0, b / self.dur)
                p.setBrush(QColor(255, 255, 255, 34))
                p.drawRoundedRect(QRectF(xa, cy - 11, max(2.0, xb - xa), 22), 3, 3)
                p.setBrush(QColor(theme.BRAND_YELLOW))
                for xx, t in ((xa, self.in_t), (xb, self.out_t)):
                    if t is not None:
                        p.drawRect(QRectF(xx - 1, cy - 12, 2, 24))
            fx = l + (r - l) * min(1.0, self.t / self.dur)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(l, cy - 3, fx - l, 6), 3, 3)
            for t, col in self.marks:
                if t < self.dur - 0.05:
                    x = l + (r - l) * t / self.dur
                    p.setBrush(QColor(col))
                    p.drawRoundedRect(QRectF(x - 1.5, cy - 8, 3, 16), 1.5, 1.5)
            p.setBrush(QColor("#FFFFFF"))
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.drawEllipse(QPointF(fx, cy), 7, 7)
            if self._hover is not None and not self._drag:
                tt = self._x_to_t(self._hover)
                txt = _fmt_time(tt, self._fps)
                f = _font(self.font(), FS_CAPTION)
                p.setFont(f)
                fm = QFontMetrics(f)
                w = fm.horizontalAdvance(txt) + 12
                bx = max(2, min(self.width() - w - 2, self._hover - w / 2))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor(8, 10, 14, 220))
                p.drawRoundedRect(QRectF(bx, 0, w, 18), 4, 4)
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(bx, 0, w, 18), Qt.AlignCenter, txt)
        p.end()


# ---------------------------------------------------------------- metadata comparison table
ONE_LINE_ROLE = Qt.UserRole + 7          # item data: shortened in the middle (paths, names), not at the end
DIFF_ROLE = Qt.UserRole + 8              # item data: this row's values differ between the videos
NAME_PARTS_ROLE = Qt.UserRole + 9        # item data: a file name's (start, core, end) from util.name_parts
DIFF_BAR = 3                             # width of the red bar at the left edge of a differing row
DIFF_TINT = 46                           # alpha of the red tint behind a differing row (18 %)
ONE_LINE_LABELS = {"Folder", "File name"}
INFO_PAD = 16                 # left edge of the property names
INFO_COL_PAD = 10             # room kept between a column of values and its neighbour
INFO_GUTTER = 150             # width of the property-name column (INFO_GUTTER_NARROW under 640 px)
INFO_GUTTER_NARROW = 116
INFO_MIN_COL = 110            # a pane that leaves its column less than this cannot have the column under it
INFO_WANT_MAX = 280           # a column never moves off its picture's centre for a value wider than this
INFO_ROW, INFO_SECTION_ROW, INFO_HEAD = 26, 24, 30
INFO_LINE = "#1D232D"


def info_columns(width, n, frames=None, widest=None):
    """Where the n value columns of the info table go: (width of the property-name column, [(left, right, centre)]).

    `frames` are the left and right edges of each video's pane in the picture area above (side-by-side layout).
    Every column is then centred under its own picture, so the eye drops straight from a picture to its numbers;
    a column only moves off that centre as far as the property names on the left, or the pane's own edge, force
    it to. `widest` is the widest value of each column in pixels. Without frames, or when a pane would leave its
    column under INFO_MIN_COL px, the columns share the width evenly instead."""
    gutter = INFO_GUTTER if width >= 640 else INFO_GUTTER_NARROW
    widest = list(widest or [0] * n)
    if frames and len(frames) == n:
        cols = []
        for (left, right), want in zip(frames, widest):
            lb, rb = max(left, gutter) + INFO_COL_PAD, min(right, width) - INFO_COL_PAD
            if rb - lb < INFO_MIN_COL:
                cols = None
                break
            want = min(max(want, INFO_MIN_COL), INFO_WANT_MAX, rb - lb)
            centre = min(max((left + right) / 2, lb + want / 2), rb - want / 2)
            cols.append((lb, rb, centre))
        if cols:
            return gutter, cols
    each = (width - gutter) / max(1, n)
    return gutter, [(gutter + k * each + INFO_COL_PAD, gutter + (k + 1) * each - INFO_COL_PAD,
                     gutter + (k + 0.5) * each) for k in range(n)]


def _info_text_box(col, top, height):
    """The widest box centred on a column's centre line that stays inside the column."""
    lb, rb, centre = col
    half = max(0.0, min(centre - lb, rb - centre))
    return QRectF(centre - half, top, 2 * half, height)


def info_text_bounds(cols):
    """(cuts, bounds) for columns placed by info_columns. cuts: where one column's cells end and the next one's
    begin, halfway between the two columns' centres, but never inside either column's centred box. bounds: the
    (left, right) a column's text may use when it does not fit centred: up to the cuts, kept INFO_COL_PAD apart
    (the first column stops at the property names, the last at its own right edge). Bounds never overlap."""
    boxes = [_info_text_box(c, 0, 0) for c in cols]
    cuts = [min(max((cols[k][2] + cols[k + 1][2]) / 2, boxes[k].right()), boxes[k + 1].left())
            for k in range(len(cols) - 1)]
    bounds = []
    for k, (lb, rb, _c) in enumerate(cols):
        lo = cuts[k - 1] + INFO_COL_PAD / 2 if k else lb
        hi = cuts[k] - INFO_COL_PAD / 2 if k < len(cuts) else rb
        bounds.append((min(lo, boxes[k].left()), max(hi, boxes[k].right())))
    return cuts, bounds


def _info_fit_box(col, bound, want, top, height):
    """Where a text `want` px wide goes in a column: centred on the column's centre when it fits there, otherwise
    moved only as far as it must inside `bound`, and all of `bound` when even that is too narrow."""
    lo, hi = bound
    if want >= hi - lo:
        return QRectF(lo, top, hi - lo, height)
    left = min(max(col[2] - want / 2, lo), hi - want)
    return QRectF(left, top, want, height)


class _InfoDelegate(QStyledItemDelegate):
    """Draws every cell of the info table: property names on the left, each video's value centred on its column's
    centre line (MetadataTable.cols), one line each. A value too wide to sit centred may use the free room up to
    the neighbouring column (info_text_bounds) and is only shortened when even that is too narrow: file names so
    the part that tells the videos apart stays visible (util.fit_name), folder paths in the middle (the drive and
    the last folder both stay visible), other values at the end; the full text is in the tooltip."""

    def paint(self, p, option, index):
        table = self.parent()
        r = option.rect
        p.save()
        bg = index.data(Qt.BackgroundRole)
        if bg is not None:
            p.fillRect(r, bg)
        if index.column() == 0 and index.data(DIFF_ROLE):   # differences are marked by more than colour
            p.fillRect(QRectF(r.left(), r.top(), DIFF_BAR, r.height()), QColor(theme.DIFF_COLOR))
        p.setPen(QColor(INFO_LINE))
        p.drawLine(r.left(), r.bottom(), r.right(), r.bottom())
        text = index.data(Qt.DisplayRole)
        if text:
            font = index.data(Qt.FontRole) or option.font
            fg = index.data(Qt.ForegroundRole)
            p.setFont(font)
            p.setPen(fg.color() if fg is not None else QColor(theme.TEXT))
            fm = QFontMetrics(font)
            col = index.column()
            if col == 0 or col - 1 >= len(table.cols):
                box = QRectF(r).adjusted(INFO_PAD, 0, -6, 0)
                p.drawText(box, Qt.AlignVCenter | Qt.AlignLeft, fm.elidedText(text, Qt.ElideRight, int(box.width())))
            else:
                k = col - 1
                bound = table.text_bounds[k]
                room = int(bound[1] - bound[0])
                parts = index.data(NAME_PARTS_ROLE)
                if parts:
                    text = fit_name(tuple(parts), room, fm.horizontalAdvance)
                else:
                    mode = Qt.ElideMiddle if index.data(ONE_LINE_ROLE) else Qt.ElideRight
                    text = fm.elidedText(text, mode, room)
                box = _info_fit_box(table.cols[k], bound, fm.horizontalAdvance(text), r.top(), r.height())
                p.drawText(box, Qt.AlignCenter, text)
        p.restore()


class MetadataTable(QTableWidget):
    """The info table under the videos: one row per property, one column of values per open video. The columns
    are placed by `info_columns` (under each video's picture when `set_frames` knows where the pictures are)."""
    columnsChanged = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setItemDelegate(_InfoDelegate(self))
        self.setColumnCount(1)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionMode(QAbstractItemView.NoSelection)
        self.setFocusPolicy(Qt.NoFocus)
        self.setFrameShape(QFrame.NoFrame)
        self.verticalHeader().hide()
        self.horizontalHeader().hide()                 # InfoHeader draws the column heads
        self.horizontalHeader().setMinimumSectionSize(1)
        self.horizontalHeader().setStretchLastSection(True)
        self.setShowGrid(False)
        self.setWordWrap(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollPerPixel)
        self.diff_count = 0
        self.slots = []                # the open videos, in column order
        self.names = {}                # slot -> file name, for the column heads
        self.name_parts = {}           # slot -> (start, core, end) of its file name among the open videos
        self.gutter = INFO_GUTTER      # width of the property-name column
        self.cols = []                 # (left, right, centre) of each value column, in this widget's x
        self.text_bounds = []          # (left, right) each column's text may use (info_text_bounds)
        self._frames = None
        self._widest = []
        self.set_infos({})

    def set_frames(self, frames):
        """Left and right edge of each open video's pane (this widget's x), or None when the videos are not side
        by side."""
        frames = [tuple(f) for f in frames] if frames else None
        if frames != self._frames:
            self._frames = frames
            self._place_columns()

    def content_height(self):
        return sum(self.rowHeight(r) for r in range(self.rowCount()))

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._place_columns()

    def _place_columns(self):
        n = len(self.slots)
        width = self.viewport().width()
        if not n:
            self.cols = []
            self.text_bounds = []
            self.columnsChanged.emit()
            return
        self.gutter, self.cols = info_columns(width, n, self._frames, self._widest)
        cuts, self.text_bounds = info_text_bounds(self.cols)
        edges = [self.gutter] + cuts + [width]         # a cell holds all of its text (a tinted row paints per cell)
        self.setColumnWidth(0, int(self.gutter))
        for k in range(n - 1):                         # the last column stretches to the right edge
            self.setColumnWidth(1 + k, max(1, int(round(edges[k + 1])) - int(round(edges[k]))))
        self.viewport().update()
        self.columnsChanged.emit()

    def set_infos(self, infos, only_diff=False):
        """infos: dict slot -> VideoInfo (only loaded slots)."""
        slots = sorted(infos)
        self.clear()
        self.setRowCount(0)
        self.diff_count = 0
        self.setColumnCount(1 + len(slots))
        self.slots = slots
        self.names = {s: os.path.basename(infos[s].path or "") for s in slots}
        self.name_parts = dict(zip(slots, name_parts([self.names[s] for s in slots])))
        self._widest = [0] * len(slots)
        if not slots:                               # nothing open yet: say what to do first
            self.setRowCount(1)
            it = QTableWidgetItem("Open a video to see its details here.")
            it.setForeground(QBrush(QColor(theme.MUTED)))
            self.setItem(0, 0, it)
            self.setRowHeight(0, INFO_ROW)
            self._place_columns()
            return
        fm = QFontMetrics(self.font())
        tint = QColor(theme.DIFF_COLOR)
        tint.setAlpha(DIFF_TINT)
        titles = []
        for s in slots:
            for title, _rows in infos[s].sections:
                if title not in titles:
                    titles.append(title)
        for title in titles:
            labels = []
            for s in slots:
                for tt, rows in infos[s].sections:
                    if tt == title:
                        for lab, _v in rows:
                            if lab not in labels:
                                labels.append(lab)
            body = []
            for lab in labels:
                vals = []
                for s in slots:
                    v = "—"
                    for tt, rows in infos[s].sections:
                        if tt == title:
                            v = next((x for l2, x in rows if l2 == lab), "—")
                    vals.append(str(v))
                differs = len(slots) > 1 and lab not in NEUTRAL_LABELS and len(set(vals)) > 1
                body.append((lab, vals, differs))
            if only_diff:
                body = [b for b in body if b[2]]
                if not body:
                    continue
            r = self.rowCount()
            self.insertRow(r)
            self.setSpan(r, 0, 1, 1 + len(slots))
            it = QTableWidgetItem(title.upper())
            it.setFont(_font(self.font(), FS_CAPTION, bold=True))
            it.setForeground(QBrush(QColor(theme.MUTED)))
            it.setBackground(QBrush(QColor("#10141A")))
            self.setItem(r, 0, it)
            self.setRowHeight(r, INFO_SECTION_ROW)
            for lab, vals, differs in body:
                r = self.rowCount()
                self.insertRow(r)
                self.setRowHeight(r, INFO_ROW)
                li = QTableWidgetItem(lab)
                li.setForeground(QBrush(QColor(theme.DIFF_COLOR if differs else theme.MUTED)))
                li.setToolTip(lab)
                self.setItem(r, 0, li)
                parts = name_parts(vals) if lab == "File name" else None
                for k, v in enumerate(vals):
                    vi = QTableWidgetItem(v)
                    vi.setToolTip(v)
                    if parts:                              # shortened so the part that differs stays visible
                        vi.setData(NAME_PARTS_ROLE, list(parts[k]))
                    if lab in ONE_LINE_LABELS:
                        vi.setData(ONE_LINE_ROLE, True)    # may be very long: never decides where the column goes
                    else:
                        self._widest[k] = max(self._widest[k], fm.horizontalAdvance(v))
                    if differs:
                        vi.setBackground(QBrush(tint))
                    self.setItem(r, 1 + k, vi)
                if differs:
                    li.setBackground(QBrush(tint))
                    li.setData(DIFF_ROLE, True)
                    bf = QFont(self.font())
                    bf.setWeight(BOLD)
                    li.setFont(bf)
                    self.diff_count += 1
        self._place_columns()


class InfoHeader(QWidget):
    """The line above the info table: "Property", then each video's letter and file name over its column."""

    def __init__(self, table, parent=None):
        super().__init__(parent)
        self.table = table
        self.setFixedHeight(INFO_HEAD)
        table.columnsChanged.connect(self.update)

    def paintEvent(self, _ev):
        t = self.table
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(theme.PANEL))
        p.setPen(QColor(theme.BORDER))
        p.drawLine(0, h - 1, w, h - 1)
        f = _font(self.font(), FS_CAPTION, bold=True)
        p.setFont(f)
        fm = QFontMetrics(f)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(INFO_PAD, 0, max(0, t.gutter - INFO_PAD), h - 1), Qt.AlignVCenter | Qt.AlignLeft, "Property")
        d, gap = 18, 7                                 # the letter's disc and its distance from the name
        for k, s in enumerate(t.slots):
            if k >= len(t.cols) or k >= len(t.text_bounds):
                break
            bound = t.text_bounds[k]                   # the same room as the column's values (info_text_bounds)
            full = t.names.get(s, "")
            parts = t.name_parts.get(s) or ("", full, "")
            name = fit_name(parts, max(0, int(bound[1] - bound[0]) - d - gap), fm.horizontalAdvance)
            box = _info_fit_box(t.cols[k], bound, d + gap + fm.horizontalAdvance(name), 0, h - 1)
            x = box.left()
            disc = QRectF(x, (h - 1 - d) / 2, d, d)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SLOT_COLORS[s]))
            p.drawEllipse(disc)
            p.setPen(QColor("#0B0D11"))
            p.drawText(disc, Qt.AlignCenter, theme.SLOT_NAMES[s])
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(x + d + gap, 0, box.right() - x - d - gap + 2, h - 1), Qt.AlignVCenter | Qt.AlignLeft, name)
        p.end()


# ---------------------------------------------------------------- scopes
class ScopesWidget(QWidget):
    """Luma waveform per video + overlaid luma histogram."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.data = {}      # slot -> dict(wave=QImage, hist=ndarray, crush, clip)
        self.setMinimumHeight(260)
        self.log_scale = False

    def set_data(self, data):
        self.data = data
        n = max(1, len(data))
        self.setMinimumHeight(40 + n * 118 + 150)
        self.update()

    @staticmethod
    def wave_to_qimage(wave, color):
        h, w = wave.shape
        c = QColor(color)
        a = (wave * 255).astype(np.uint8)
        bgra = np.zeros((h, w, 4), dtype=np.uint8)
        bgra[..., 0] = (c.blue() * a.astype(np.uint16) // 255).astype(np.uint8)
        bgra[..., 1] = (c.green() * a.astype(np.uint16) // 255).astype(np.uint8)
        bgra[..., 2] = (c.red() * a.astype(np.uint16) // 255).astype(np.uint8)
        bgra[..., 3] = a
        img = QImage(bgra.data, w, h, w * 4, QImage.Format_ARGB32_Premultiplied)
        return img.copy()

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        W = self.width()
        y = 6
        p.setFont(_font(self.font(), FS_CAPTION))
        if not self.data:
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(0, 20, W, 40), Qt.AlignCenter, "Open a video to see scopes")
            p.end()
            return
        for slot in sorted(self.data):
            d = self.data[slot]
            box = QRectF(8, y + 16, W - 16, 96)
            p.setPen(QColor(theme.SLOT_COLORS[slot]))
            p.drawText(QRectF(8, y, 200, 16), Qt.AlignVCenter, f"{theme.SLOT_NAMES[slot]}  luma waveform")
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(W - 220, y, 212, 16), Qt.AlignVCenter | Qt.AlignRight,
                       f"crushed {d['crush']:.1f}%   clipped {d['clip']:.1f}%")
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#0B0D11"))
            p.drawRoundedRect(box, 6, 6)
            p.setPen(QPen(QColor(255, 255, 255, 22), 1))
            for k in range(5):
                gy = box.top() + box.height() * k / 4
                p.drawLine(QPointF(box.left(), gy), QPointF(box.right(), gy))
            p.drawImage(box, d["wave"])
            y += 118
        # histogram overlay
        p.setPen(QColor(theme.TEXT))
        p.drawText(QRectF(8, y, 200, 16), Qt.AlignVCenter, "Luma histogram")
        box = QRectF(8, y + 16, W - 16, 110)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0B0D11"))
        p.drawRoundedRect(box, 6, 6)
        hs = {s: d["hist"] for s, d in self.data.items()}
        peak = max((np.sqrt(h).max() if self.log_scale else h.max()) for h in hs.values()) or 1.0
        for slot, h in hs.items():
            n = len(h)
            path = QPainterPath()
            path.moveTo(box.left(), box.bottom())
            for k in range(n):
                v = (np.sqrt(h[k]) if self.log_scale else h[k]) / peak
                path.lineTo(box.left() + box.width() * (k + 0.5) / n, box.bottom() - v * (box.height() - 6))
            path.lineTo(box.right(), box.bottom())
            col = QColor(theme.SLOT_COLORS[slot])
            fill = QColor(col)
            fill.setAlpha(46)
            p.setBrush(fill)
            p.setPen(QPen(col, 1.4))
            p.drawPath(path)
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(box.left() + 4, box.bottom() - 18, 40, 16), Qt.AlignLeft, "0")
        p.drawText(QRectF(box.right() - 44, box.bottom() - 18, 40, 16), Qt.AlignRight, "255")
        p.end()


# ---------------------------------------------------------------- metrics cards
def _quality_color(frac):
    """Bar colour of a measurement: neutral grey for a poor value up to the accent blue for a good one. No amber,
    green or red: amber and green are video B's and C's colours, red means "differs" (UI audit 19)."""
    frac = max(0.0, min(1.0, frac))
    a, b = QColor(theme.MUTED), QColor(theme.ACCENT)
    return QColor(*[round(x + (y - x) * frac) for x, y in zip(a.getRgb()[:3], b.getRgb()[:3])])


def _text_height(fm, width, text):
    """Height of `text` word-wrapped to `width` pixels."""
    return fm.boundingRect(0, 0, max(1, int(width)), 100000, int(Qt.TextWordWrap), text).height()


class MetricsView(QWidget):
    """The "Measure this frame" cards: every other video against the reference on one frame. The heading says
    which frame and which part of the picture; set_busy shows "Measuring…" instead of the cards, set_stale dims
    them once the picture has moved on. The view is exactly as tall as what it shows, so nothing is cut off."""
    CARD_H = 240          # kept for older callers; a card's real height is _card_height()
    ROW_H = 26
    HEAD_H = 46           # from a card's top to its first row

    def __init__(self, parent=None):
        super().__init__(parent)
        self.results = {}   # slot -> metrics dict
        self.ref = 0
        self.note = ""
        self.region = None
        self.frame = ""
        self._busy = None
        self._stale = None
        self._fit_height()

    def set_results(self, ref, results, note="", region=None, frame=""):
        """New results replace the busy and stale states. `frame` is the measured frame's timecode."""
        self.ref, self.results, self.note, self.region, self.frame = ref, results, note, region, frame or ""
        self._busy = self._stale = None
        self._fit_height()
        self.update()

    def set_busy(self, text):
        """While measuring: show `text` (for example "Measuring…") instead of the cards. None ends it."""
        self._busy = text or None
        self._fit_height()
        self.update()

    def set_stale(self, text):
        """When the frame on screen is no longer the measured one: dim the cards to 50 % and show `text` under
        them. None ends it."""
        self._stale = text or None
        self._fit_height()
        self.update()

    def heading(self, slot):
        """The card heading in words, e.g. "B vs A · frame 00:00:12:03 · whole picture"."""
        return f"{theme.SLOT_NAMES[slot]} vs {theme.SLOT_NAMES[self.ref]} · {self._heading_tail()}"

    def _heading_tail(self):
        area = "region" if self.region else "whole picture"
        return f"frame {self.frame} · {area}" if self.frame else area

    # -------------------------------------------------- content
    def _rows(self, m):
        det = m.get("detail_pct", float("nan"))
        det_ok = det == det
        return [
            ("PSNR", "identical" if m.get("identical") else f"{m['psnr']:.2f} dB", (m["psnr"] - 20) / 40),
            ("SSIM (luma)", f"{m['ssim']:.4f}", (m["ssim"] - 0.8) / 0.2),
            ("Average difference", f"{m['mean_abs']:.2f} / 255", 1 - m["mean_abs"] / 8.0),
            ("Fine detail", f"{det:.0f}% of reference" if det_ok else "—", (1 - abs(det - 100) / 50) if det_ok else 0),
            ("Noise level", f"{m.get('noise', 0):.2f} / {m.get('noise_ref', 0):.2f}",
             1 - abs(m.get("noise", 0) - m.get("noise_ref", 0)) / 3.0),
        ]

    @staticmethod
    def _stats(m):
        return (f"Largest difference {m['max_abs']:.1f} · Pixels that differ {m['pct_diff']:.1f} % · "
                f"by more than 2: {m['pct_gt2']:.1f} % · by more than 8: {m['pct_gt8']:.2f} %")

    def _fonts(self):
        return (_font(self.font(), FS_BODY), _font(self.font(), FS_CAPTION),
                _font(self.font(), FS_CAPTION, bold=True), _font(self.font(), FS_BODY, mono=True))

    def _card_height(self, m, W):
        _body, cap, _bold, _mono = self._fonts()
        stats = _text_height(QFontMetrics(cap), W - 8 - 28, self._stats(m))
        return self.HEAD_H + len(self._rows(m)) * self.ROW_H + 4 + stats + 12

    def _message(self):
        if self._busy:
            return self._busy
        if not self.results:
            return ("Press “Measure this frame” to compare the other videos against the reference.  "
                    "Shift-drag on the picture to measure only a region.")
        return None

    def _content_height(self, W):
        _body, cap, _bold, _mono = self._fonts()
        fm = QFontMetrics(cap)
        msg = self._message()
        if msg:
            return _text_height(fm, W - 20, msg) + 24
        y = 4 + sum(self._card_height(m, W) + 10 for m in self.results.values())
        if self._stale:
            y += _text_height(fm, W - 16, self._stale) + 8
        if self.note:
            y += _text_height(fm, W - 16, self.note) + 4
        return int(y + 4)

    def _fit_height(self):
        h = self._content_height(self.width())
        if h != self.height() or self.minimumHeight() != h:
            self.setFixedHeight(h)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if ev.oldSize().width() != ev.size().width():
            self._fit_height()

    # -------------------------------------------------- paint
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        W = self.width()
        body, cap, bold, mono = self._fonts()
        fb, fc, fmono = QFontMetrics(body), QFontMetrics(cap), QFontMetrics(mono)
        msg = self._message()
        if msg:
            p.setFont(cap)
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(10, 0, W - 20, self.height()), Qt.AlignCenter | Qt.TextWordWrap, msg)
            p.end()
            return
        y = 4
        if self._stale:
            p.setOpacity(0.5)
        for slot in sorted(self.results):
            m = self.results[slot]
            rows = self._rows(m)
            card = QRectF(4, y, W - 8, self._card_height(m, W))
            p.setPen(QPen(QColor(theme.BORDER), 1))
            p.setBrush(QColor(theme.PANEL2))
            p.drawRoundedRect(card, 10, 10)
            # heading: B vs A · frame … · whole picture
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(theme.SLOT_COLORS[slot]))
            p.drawRoundedRect(QRectF(card.left() + 12, y + 12, 22, 22), 11, 11)
            p.setBrush(QColor(theme.SLOT_COLORS[self.ref]))
            p.drawRoundedRect(QRectF(card.left() + 74, y + 12, 22, 22), 11, 11)
            p.setPen(QColor("#0B0D11"))
            p.setFont(bold)
            p.drawText(QRectF(card.left() + 12, y + 12, 22, 22), Qt.AlignCenter, theme.SLOT_NAMES[slot])
            p.drawText(QRectF(card.left() + 74, y + 12, 22, 22), Qt.AlignCenter, theme.SLOT_NAMES[self.ref])
            p.setPen(QColor(theme.MUTED))
            p.setFont(cap)
            p.drawText(QRectF(card.left() + 40, y + 12, 32, 22), Qt.AlignCenter, "vs")
            tail = QRectF(card.left() + 102, y + 12, card.width() - 114, 22)
            p.drawText(tail, Qt.AlignVCenter, fc.elidedText("· " + self._heading_tail(), Qt.ElideRight,
                                                            int(tail.width())))
            # rows: name, bar, value
            name_w = max(fb.horizontalAdvance(r[0]) for r in rows) + 14
            val_w = max(fmono.horizontalAdvance(r[1]) for r in rows) + 4
            ry = y + self.HEAD_H
            for name, val, frac in rows:
                p.setFont(body)
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(card.left() + 14, ry, name_w, 20), Qt.AlignVCenter, name)
                bar = QRectF(card.left() + 14 + name_w, ry + 6, max(8.0, card.width() - 28 - name_w - val_w - 12), 8)
                p.setPen(Qt.NoPen)
                p.setBrush(QColor("#10141A"))
                p.drawRoundedRect(bar, 4, 4)
                fr = max(0.02, min(1.0, frac))
                p.setBrush(_quality_color(frac))
                p.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * fr, 8), 4, 4)
                p.setFont(mono)
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(card.right() - 14 - val_w, ry, val_w, 20), Qt.AlignVCenter | Qt.AlignRight, val)
                ry += self.ROW_H
            p.setFont(cap)
            p.setPen(QColor(theme.MUTED))
            stats = self._stats(m)
            sw = card.width() - 28
            p.drawText(QRectF(card.left() + 14, ry + 4, sw, _text_height(fc, sw, stats)),
                       Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, stats)
            y += card.height() + 10
        p.setFont(cap)
        if self._stale:
            p.setOpacity(1.0)
            h = _text_height(fc, W - 16, self._stale)
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(8, y, W - 16, h), Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, self._stale)
            y += h + 8
        if self.note:
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(8, y, W - 16, _text_height(fc, W - 16, self.note)),
                       Qt.AlignLeft | Qt.AlignTop | Qt.TextWordWrap, self.note)
        p.end()


# ---------------------------------------------------------------- per-frame graph (quality / bit rate)
class GraphStrip(QWidget):
    """Per-frame curves along the clip: VMAF / PSNR / SSIM against the reference, or bit rate of every video.
    Click or drag to seek."""
    seekRequested = Signal(float)
    scrubStarted = Signal()
    scrubFinished = Signal()
    closeRequested = Signal()

    MODES = ("VMAF", "PSNR", "SSIM", "Bit rate")
    UNITS = {"VMAF": "", "PSNR": "dB", "SSIM": "", "Bit rate": "Mb/s"}
    HEIGHT = 110                 # 24 px mode chips and ✕ above a 66 px plot
    EMPTY = ("Bit rate appears a few seconds after a video opens."
             + (" Run Analyze whole clip for VMAF, PSNR and SSIM." if util.PRO_TOOLS else ""))

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumHeight(self.HEIGHT)
        self.setMaximumHeight(self.HEIGHT)
        self.setMouseTracking(True)
        self._fps = 0.0
        self.quality = {}        # slot -> dict(t, vmaf, psnr, ssim)
        self.bitrate = {}        # slot -> dict(t, size, key), in the file's own time
        self.offsets = {}        # slot -> seconds: file time = timeline time + offset
        self.mode = "VMAF"
        self.dur = 0.0
        self.t = 0.0
        self.in_t = self.out_t = None
        self._hover = None
        self._drag = False
        self._chip_rects = {}
        self._close_rect = QRectF()
        self._br_cache = {}
        self._rev = 0              # bumps whenever the data or the mode changes
        self._plot_key = None      # what the cached curves were built for
        self._plot = None

    # -------------------------------------------------- data
    def available_modes(self):
        out = []
        if any(np.isfinite(d["vmaf"]).any() for d in self.quality.values()):
            out.append("VMAF")
        if self.quality:
            out += ["PSNR", "SSIM"]
        if self.bitrate:
            out.append("Bit rate")
        return out

    def set_quality(self, data):
        self.quality = data
        self._rev += 1
        modes = self.available_modes()
        # new quality curves are shown first; with none left, fall back to whatever is still there (bit rate)
        if modes and (self.mode not in modes or (data and self.mode == "Bit rate")):
            self.mode = modes[0]
        self.update()

    def set_bitrate(self, data):
        self.bitrate = data
        self._br_cache = {}
        self._rev += 1
        if self.mode not in self.available_modes() and self.available_modes():
            self.mode = self.available_modes()[0]
        self.update()

    def set_offsets(self, offsets):
        """Time offsets of the videos: their bit rate and key frames are drawn where they play on the timeline."""
        if offsets != self.offsets:
            self.offsets = dict(offsets)
            self._rev += 1
            self.update()

    def set_time(self, t, dur):
        self.t, self.dur = t, dur
        self.update()

    def set_fps(self, fps):
        """The reference video's frame rate: with one, the hover read-out shows timecode (00:00:12:03)."""
        self._fps = float(fps or 0.0)
        self.update()

    def set_inout(self, a, b):
        self.in_t, self.out_t = a, b
        self.update()

    def has_data(self):
        return bool(self.quality or self.bitrate)

    def _series(self):
        """[(slot, t array, value array)] for the current mode."""
        out = []
        if self.mode == "Bit rate":
            for slot, d in sorted(self.bitrate.items()):
                key = (slot, len(d["t"]))
                if key not in self._br_cache:
                    t, size = d["t"], d["size"].astype(np.float64)
                    if len(t) < 2:
                        continue
                    # bit rate over a sliding one-second window, sampled at every frame
                    dt = float(np.median(np.diff(t))) if len(t) > 2 else 0.04
                    cs = np.concatenate([[0.0], np.cumsum(size)])
                    lo = np.searchsorted(t, t - 0.5, side="left")
                    hi = np.searchsorted(t, t + 0.5, side="left")
                    covered = np.minimum(t + 0.5, t[-1] + dt) - np.maximum(t - 0.5, t[0])
                    br = (cs[hi] - cs[lo]) * 8 / np.maximum(covered, dt) / 1e6
                    self._br_cache[key] = (t, br)
                tt, vv = self._br_cache[key]
                off = self.offsets.get(slot, 0.0)
                a, b = np.searchsorted(tt, [off - 1e-6, off + self.dur + 1e-6])     # the part on the timeline
                if b > a:
                    out.append((slot, tt[a:b] - off, vv[a:b]))
        else:
            k = {"VMAF": "vmaf", "PSNR": "psnr", "SSIM": "ssim"}[self.mode]
            for slot, d in sorted(self.quality.items()):
                v = d[k]
                if np.isfinite(v).any():
                    out.append((slot, d["t"], v))
        return out

    def _curves(self, pr):
        """(series, lo, hi, [(slot, QPainterPath)], [(slot, key-frame xs)]) for the current mode and plot size –
        cached: rebuilding means decimating every curve (up to ~170 000 points per film-length clip)."""
        key = (self.mode, self._rev, round(pr.left()), round(pr.top()), round(pr.width()), round(pr.height()),
               round(self.dur, 3))
        if key == self._plot_key:
            return self._plot
        self._plot_key = key
        self._plot = None
        series = self._series()
        if not series or self.dur <= 0:
            return None
        vals = np.concatenate([v[np.isfinite(v)] for _s, _t, v in series if np.isfinite(v).any()]) \
            if any(np.isfinite(v).any() for _s, _t, v in series) else np.zeros(0)
        if not len(vals):
            return None
        if self.mode == "VMAF":
            lo, hi = max(0.0, min(80.0, float(np.percentile(vals, 0.5)) - 3)), 100.0
        elif self.mode == "SSIM":
            lo, hi = max(0.0, float(vals.min()) - 0.005), 1.0
        elif self.mode == "Bit rate":
            lo, hi = 0.0, float(np.percentile(vals, 99.5)) * 1.1 + 1e-6
        else:
            lo, hi = float(vals.min()) - 1, float(min(vals.max(), 99.0)) + 1
        if hi - lo < 1e-6:
            hi = lo + 1
        use_max = self.mode == "Bit rate"
        paths, ticks = [], []
        for slot, t, v in series:
            n = len(t)
            if n == 0:
                continue
            # ~2 points per pixel; keep the minimum (quality dips) or maximum (bit-rate peaks) of each bucket
            step = max(1, int(n / max(1.0, pr.width() * 2)))
            idx = np.arange(0, n, step)
            vv = np.where(np.isfinite(v), v, -np.inf if use_max else np.inf).astype(np.float64)
            red = np.maximum.reduceat(vv, idx) if use_max else np.minimum.reduceat(vv, idx)
            ok = np.isfinite(red)
            xs = pr.left() + pr.width() * (np.asarray(t, dtype=np.float64)[idx] / self.dur)
            ys = pr.bottom() - (np.clip(red, lo, hi) - lo) / (hi - lo) * pr.height()
            path = QPainterPath()
            first = True
            for x, y, good in zip(xs.tolist(), ys.tolist(), ok.tolist()):
                if not good:
                    continue
                if first:
                    path.moveTo(x, y)
                    first = False
                else:
                    path.lineTo(x, y)
            paths.append((slot, path))
            if use_max and slot in self.bitrate:
                d = self.bitrate[slot]
                kt = d["t"][d["key"]] - self.offsets.get(slot, 0.0)
                kt = kt[(kt >= -1e-6) & (kt <= self.dur + 1e-6)]
                if len(kt) < pr.width() / 2:
                    ticks.append((slot, (pr.left() + pr.width() * (kt / self.dur)).tolist()))
        self._plot = (series, lo, hi, paths, ticks)
        return self._plot

    def _curve_image(self, paths, ticks, pr):
        dpr = self.devicePixelRatioF()
        key = (self._plot_key, dpr, self.width(), self.height())
        if getattr(self, "_img_key", None) == key:
            return self._img
        img = QImage(max(1, int(self.width() * dpr)), max(1, int(self.height() * dpr)),
                     QImage.Format_ARGB32_Premultiplied)
        img.setDevicePixelRatio(dpr)
        img.fill(Qt.transparent)
        q = QPainter(img)
        q.setRenderHint(QPainter.Antialiasing, True)
        q.setBrush(Qt.NoBrush)
        for slot, path in paths:
            q.setPen(QPen(QColor(theme.SLOT_COLORS[slot]), 1.4))
            q.drawPath(path)
        for slot, xs in ticks:
            q.setPen(QPen(QColor(theme.SLOT_COLORS[slot]), 1))
            for xk in xs:
                q.drawLine(QPointF(xk, pr.bottom() - 5), QPointF(xk, pr.bottom()))
        q.end()
        self._img_key, self._img = key, img
        return img

    # -------------------------------------------------- geometry
    def _plot_rect(self):
        # left: the scale's numbers and unit; right: room for the A / B / C letter at the end of each line
        return QRectF(56, 36, max(10, self.width() - 56 - 24), self.height() - 44)

    def _x_to_t(self, x):
        r = self._plot_rect()
        return max(0.0, min(1.0, (x - r.left()) / max(1.0, r.width()))) * self.dur

    def _t_to_x(self, t):
        r = self._plot_rect()
        return r.left() + r.width() * (t / self.dur if self.dur > 0 else 0)

    # -------------------------------------------------- events
    def mousePressEvent(self, ev):
        pos = ev.position()
        if self._close_rect.contains(pos):
            self.closeRequested.emit()
            return
        for mode, r in self._chip_rects.items():
            if r.contains(pos):
                self.mode = mode
                self._rev += 1
                self.update()
                return
        if ev.button() == Qt.LeftButton and self.dur > 0 and self._plot_rect().adjusted(-6, -6, 6, 6).contains(pos):
            self._drag = True
            self.scrubStarted.emit()
            self.seekRequested.emit(self._x_to_t(pos.x()))

    def mouseMoveEvent(self, ev):
        self._hover = ev.position().x()
        if self._drag:
            self.seekRequested.emit(self._x_to_t(ev.position().x()))
        self.update()

    def mouseReleaseEvent(self, ev):
        if self._drag:
            self._drag = False
            self.scrubFinished.emit()

    def leaveEvent(self, ev):
        self._hover = None
        self.update()

    # -------------------------------------------------- paint
    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        f = _font(self.font(), FS_CAPTION)             # the scale and the hover read-out
        p.fillRect(self.rect(), QColor(theme.PANEL))
        # mode chips: 24 px tall targets, in body text (they are controls)
        chip_f = _font(self.font(), FS_BODY)
        p.setFont(chip_f)
        cfm = QFontMetrics(chip_f)
        x = 10
        self._chip_rects = {}
        for mode in self.available_modes():
            w = cfm.horizontalAdvance(mode) + 20
            r = QRectF(x, 4, w, 24)
            sel = mode == self.mode
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#263554") if sel else QColor(theme.PANEL2))
            p.drawRoundedRect(r, 12, 12)
            p.setPen(QColor(theme.TEXT if sel else theme.MUTED))
            p.drawText(r, Qt.AlignCenter, mode)
            self._chip_rects[mode] = r
            x += w + 4
        p.setFont(f)
        fm = QFontMetrics(f)
        self._close_rect = QRectF(self.width() - 30, 4, 24, 24)
        p.setPen(QColor(theme.MUTED))
        p.drawText(self._close_rect, Qt.AlignCenter, "✕")
        pr = self._plot_rect()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#0B0D11"))
        p.drawRoundedRect(pr.adjusted(-4, -2, 4, 2), 5, 5)
        plot = self._curves(pr)
        if plot is None:
            p.setPen(QColor(theme.MUTED))
            p.drawText(pr.adjusted(8, 0, -8, 0), Qt.AlignCenter | Qt.TextWordWrap, self.EMPTY)
            p.end()
            return
        series, lo, hi, paths, ticks = plot
        unit = (" " + self.UNITS[self.mode]) if self.UNITS[self.mode] else ""

        def lab(v):
            return f"{v:.3f}" if self.mode == "SSIM" else f"{v:.1f}" if hi - lo < 20 else f"{v:.0f}"

        # grid + labels
        p.setPen(QPen(QColor(255, 255, 255, 18), 1))
        for k in range(1, 4):
            gy = pr.top() + pr.height() * k / 4
            p.drawLine(QPointF(pr.left(), gy), QPointF(pr.right(), gy))
        p.setPen(QColor(theme.MUTED))
        p.drawText(QRectF(0, pr.top() - 8, 50, 16), Qt.AlignRight | Qt.AlignVCenter, lab(hi))
        p.drawText(QRectF(0, pr.bottom() - 8, 50, 16), Qt.AlignRight | Qt.AlignVCenter, lab(lo))
        if self.UNITS[self.mode]:                      # the scale says its unit (VMAF and SSIM have none)
            p.drawText(QRectF(0, pr.center().y() - 8, 50, 16), Qt.AlignRight | Qt.AlignVCenter,
                       self.UNITS[self.mode])
        # in/out shading
        if self.in_t is not None or self.out_t is not None:
            a = self._t_to_x(self.in_t or 0.0)
            b = self._t_to_x(self.dur if self.out_t is None else self.out_t)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(255, 255, 255, 16))
            p.drawRect(QRectF(a, pr.top(), max(1.0, b - a), pr.height()))
        # curves: drawn once into an image per data / size change (antialiased curves with thousands of points
        # take ~75 ms each to draw), so a repaint – 30 times a second during playback – only blits it
        p.drawImage(QPointF(0, 0), self._curve_image(paths, ticks, pr))
        # each line ends in its video's letter, in its colour; letters that would overlap are pushed apart
        ends = sorted((path.currentPosition().y(), slot) for slot, path in paths if not path.isEmpty())
        placed = []
        for y0, slot in ends:
            placed.append([y0 if not placed else max(y0, placed[-1][0] + 12), slot])
        if placed and placed[-1][0] > pr.bottom():
            shift = placed[-1][0] - pr.bottom()
            for q in placed:
                q[0] -= shift
        p.setFont(_font(self.font(), FS_CAPTION, bold=True))
        for y, slot in placed:
            p.setPen(QColor(theme.SLOT_COLORS[slot]))
            p.drawText(QRectF(pr.right() + 4, y - 8, 16, 16), Qt.AlignLeft | Qt.AlignVCenter, theme.SLOT_NAMES[slot])
        p.setFont(f)
        # playhead
        x = self._t_to_x(self.t)
        p.setPen(QPen(QColor(theme.ACCENT), 1.5))
        p.drawLine(QPointF(x, pr.top() - 2), QPointF(x, pr.bottom() + 2))
        # hover read-out
        if self._hover is not None and pr.left() <= self._hover <= pr.right():
            th = self._x_to_t(self._hover)
            p.setPen(QPen(QColor(255, 255, 255, 90), 1))
            p.drawLine(QPointF(self._hover, pr.top()), QPointF(self._hover, pr.bottom()))
            parts = [_fmt_time(th, self._fps)]
            for slot, t, v in series:
                if len(t):
                    i = int(np.clip(np.searchsorted(t, th), 0, len(t) - 1))
                    if np.isfinite(v[i]):
                        parts.append(f"{theme.SLOT_NAMES[slot]} {lab(v[i])}{unit}")
            txt = "   ".join(parts)
            w = fm.horizontalAdvance(txt) + 14
            bx = max(pr.left(), min(self.width() - w - 4, self._hover + 8))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(8, 10, 14, 230))
            p.drawRoundedRect(QRectF(bx, pr.top() + 2, w, 20), 4, 4)
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(bx, pr.top() + 2, w, 20), Qt.AlignCenter, txt)
        p.end()


# ---------------------------------------------------------------- whole-clip result cards
class ClipQualityView(QWidget):
    jumpRequested = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        from PySide6.QtWidgets import QVBoxLayout
        self.lay = QVBoxLayout(self)
        self.lay.setContentsMargins(0, 0, 0, 0)
        self.lay.setSpacing(8)
        self.empty = QLabel("Run a whole-clip analysis to see VMAF / PSNR / SSIM for every frame, "
                            "plotted under the picture.")
        self.empty.setObjectName("muted")
        self.empty.setProperty("caption", True)        # an explanation: 12 px (theme.py)
        self.empty.setWordWrap(True)
        self.lay.addWidget(self.empty)
        self.cards = []
        self._fps = 0.0
        self._worst = []          # (button, time, metric name, value) of each "Go to worst frame" button

    def set_fps(self, fps):
        """The reference video's frame rate: with one, "Go to worst frame" shows timecode (00:00:12:03)."""
        self._fps = float(fps or 0.0)
        for btn, t, name, val in self._worst:
            btn.setText(self._worst_text(t, name, val))

    def _worst_text(self, t, name, val):
        return f"Go to worst frame  ({_fmt_time(t, self._fps)},  {name} {val:.2f})"

    def set_results(self, ref, results, engine_note=""):
        """results: slot -> dict(t, vmaf, psnr, ssim, summary={metric: summarize()})"""
        from PySide6.QtWidgets import QGridLayout
        for c in self.cards:
            c.setParent(None)
            c.deleteLater()
        self.cards = []
        self._worst = []
        self.empty.setVisible(not results)
        for slot in sorted(results):
            r = results[slot]
            card = QFrame()
            card.setObjectName("card")
            g = QGridLayout(card)
            g.setContentsMargins(12, 10, 12, 10)
            g.setHorizontalSpacing(14)
            g.setVerticalSpacing(4)
            title = QLabel(f"<span style='color:{theme.SLOT_COLORS[slot]}; font-weight:600'>{theme.SLOT_NAMES[slot]}"
                           f"</span>  vs  <span style='color:{theme.SLOT_COLORS[ref]}; font-weight:600'>"
                           f"{theme.SLOT_NAMES[ref]}</span>"
                           f"   <span style='color:{theme.MUTED}'>{len(r['t'])} frames analyzed</span>")
            g.addWidget(title, 0, 0, 1, 4)
            for c, h in enumerate(["", "mean", "1 % low", "worst"]):
                lab = QLabel(h)
                lab.setObjectName("muted")
                lab.setProperty("caption", True)       # column heads: captions
                g.addWidget(lab, 1, c)
            row = 2
            for key, name, fmt in (("vmaf", "VMAF", "{:.2f}"), ("psnr", "PSNR-Y", "{:.2f} dB"),
                                   ("ssim", "SSIM", "{:.4f}")):
                sm = r["summary"].get(key)
                if not sm:
                    continue
                g.addWidget(QLabel(name), row, 0)
                for c, k in enumerate(("mean", "low1", "min")):
                    v = QLabel(fmt.format(sm[k]))
                    v.setObjectName("mono")
                    g.addWidget(v, row, 1 + c)
                row += 1
            worst_key = "vmaf" if r["summary"].get("vmaf") else "psnr" if r["summary"].get("psnr") else None
            if worst_key:
                vals = r[worst_key]
                i = int(np.nanargmin(np.where(np.isfinite(vals), vals, np.inf)))
                t_w = float(r["t"][i])
                btn = QPushButton(self._worst_text(t_w, worst_key.upper(), float(vals[i])))
                self._worst.append((btn, t_w, worst_key.upper(), float(vals[i])))
                btn.setFocusPolicy(Qt.NoFocus)
                btn.clicked.connect(lambda _=False, t=t_w: self.jumpRequested.emit(t))
                g.addWidget(btn, row, 0, 1, 4)
            self.lay.addWidget(card)
            self.cards.append(card)
        if results and engine_note:
            note = QLabel(engine_note)
            note.setObjectName("muted")
            note.setProperty("caption", True)
            note.setWordWrap(True)
            self.lay.addWidget(note)
            self.cards.append(note)


# ---------------------------------------------------------------- quality score card
class ScoreView(QWidget):
    """Scores, verdict and meters for every version (no-reference quality metering)."""

    # (key, name, explanation). The explanation is not drawn: it is the row's tooltip (tip_at). Each one is at
    # most 20 plain words and says whether higher or lower is better (a test counts).
    ROWS = [("detail", "Sharpness & detail",
             "How much fine detail the picture holds, compared with the most detailed version. Sharpening alone adds "
             "nothing. Higher is better."),
            ("block", "Compression artifacts",
             "Small squares and smeared patches that appear when a video is squeezed too hard. Lower is better."),
            ("band", "Banding",
             "Stripes and flat patches where colors should blend smoothly, such as skies, skin or dark walls. "
             "Lower is better."),
            ("ring", "Ringing / mosquito noise",
             "Faint halos around sharp edges, such as text. Lower is better. Not scored, since clean sharpening "
             "makes them too."),
            ("noise", "Grain / noise",
             "Fine speckle that changes every frame. Higher is neither better nor worse, since grain can be a "
             "choice. Not scored."),
            ("bpp", "Bits per pixel",
             "How much data the file spends on each pixel. Higher usually means better quality and a bigger file. "
             "Not scored."),
            ("res", "Picture size",
             "The picture's size class, from SD up to 8K. Higher can show more detail, if the file really has it.")]

    CARD_H = 52           # a score card: the video's letter and the score on one line, centred
    DISC = 11             # radius of the letter's disc
    BADGE, BADGE_IN = 9, 6   # the winner's tick badge: radius, and how far its centre is inside the card's corner
    GAP = 10              # space above and below the verdict
    TIP_WRAP = 46         # letters per line of a row's tooltip

    def __init__(self, parent=None):
        super().__init__(parent)
        self.res = None
        self.running = False
        self._rows_at = []    # [(top, bottom, key)] of the meter rows as last laid out (tip_at)
        self._fit_height()

    def set_result(self, res):
        self.res = res
        self._fit_height()
        self.update()

    def set_running(self, on):
        """While a score runs, the "Press Score videos…" hint is not shown (the progress above says what's on)."""
        self.running = bool(on)
        self._fit_height()
        self.update()

    def tip_at(self, y):
        """The tooltip for the meter row at height `y`: what the row measures and which way is better. The
        Picture size row adds each video's exact size, which the row itself only names (HD, 4K …). None
        outside the rows."""
        key = next((k for top, bottom, k in self._rows_at if top <= y < bottom), None)
        tip = next((t for k, _name, t in self.ROWS if k == key), None)
        if not tip or not self.res:
            return None
        lines = textwrap.wrap(tip, self.TIP_WRAP)
        sizes = self.res["rows"].get("size") or {}
        if key == "res" and sizes:
            lines.append("")
            lines += [f"{theme.SLOT_NAMES[s]}:  {sizes[s][0]} × {sizes[s][1]} pixels"
                      for s in self.res["slots"] if sizes.get(s)]
        return "\n".join(lines)

    def event(self, ev):
        if ev.type() == QEvent.ToolTip:
            tip = self.tip_at(ev.pos().y())
            if tip:
                QToolTip.showText(ev.globalPos(), tip, self)
            else:
                QToolTip.hideText()
                ev.ignore()
            return True
        return super().event(ev)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if ev.oldSize().width() != ev.size().width():
            self._fit_height()

    def _fit_height(self):
        h = self._render(None, self.width())
        if h != self.height() or self.minimumHeight() != h:
            self.setFixedHeight(h)

    @staticmethod
    def _severity(frac):
        if frac != frac:
            return "—"
        return "none" if frac < 0.08 else "slight" if frac < 0.3 else "visible" if frac < 0.6 else "strong"

    def paintEvent(self, _ev):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        self._render(p, self.width())
        p.end()

    def _render(self, p, W):
        """Draws the view with painter `p`, or only measures it when `p` is None. Returns the content's height,
        so the view's height is always exactly what it draws."""
        res = self.res
        base = self.font()
        cap, body = _font(base, FS_CAPTION), _font(base, FS_BODY)
        fc, fb = QFontMetrics(cap), QFontMetrics(body)
        if not res:
            if self.running:
                return 0
            hint = "Press “Score videos” to rate every open version on its own – no original needed."
            h = _text_height(fc, W - 20, hint) + 24
            if p:
                p.setFont(cap)
                p.setPen(QColor(theme.MUTED))
                p.drawText(QRectF(10, 0, W - 20, h), Qt.AlignCenter | Qt.TextWordWrap, hint)
            return h
        slots = res["slots"]
        n = len(slots)
        # ---- score cards
        gap = 8
        tw = (W - 8 - gap * (n - 1)) / max(1, n)
        if p:
            # outline and badge only when the verdict names a winner: closer than quality.SAME_WITHIN it says
            # they are "too close to call" (81.4 and 80.9 both show 81)
            best = res["winner"] if "winner" in res else quality.winner(res["scores"])
            badge = best is not None
            for k, s in enumerate(slots):
                r = QRectF(4 + k * (tw + gap), 4, tw, self.CARD_H)
                col = QColor(theme.SLOT_COLORS[s])     # the winner is outlined in its own colour
                won = s == best and badge
                p.setPen(QPen(col if won else QColor(theme.BORDER), 2 if won else 1))
                p.setBrush(QColor(theme.PANEL2))
                p.drawRoundedRect(r, 10, 10)
                # one line, in the middle of the card: the letter's disc, then the score. Nothing else, so a
                # card has no empty second row and every card reads the same way.
                num = _font(base, FS_NUMBER, bold=True)
                fn = QFontMetrics(num)
                score = res["scores"][s]["score"]
                text = "—" if score != score else f"{score:.0f}"          # no fair score: see the verdict
                d, between = 2 * self.DISC, 10
                if d + between + fn.horizontalAdvance(text) > r.width() - 12:
                    between = 6                        # three videos in the smallest window
                x = r.center().x() - (d + between + fn.horizontalAdvance(text)) / 2
                cy = r.center().y()
                p.setPen(Qt.NoPen)
                p.setBrush(col)
                p.drawEllipse(QPointF(x + self.DISC, cy), self.DISC, self.DISC)
                p.setPen(QColor("#0B0D11"))
                p.setFont(_font(base, FS_BODY, bold=True))
                p.drawText(QRectF(x, cy - self.DISC, d, d), Qt.AlignCenter, theme.SLOT_NAMES[s])
                p.setFont(num)
                p.setPen(QColor(theme.TEXT))
                # digits have nothing below the line: centred on their own height, not on the font's line box
                p.drawText(QRectF(x + d + between, cy + fn.capHeight() / 2 - fn.ascent(),
                                  fn.horizontalAdvance(text) + 2, fn.height()), Qt.AlignLeft | Qt.AlignTop, text)
                if s == best and badge:
                    # the winner: the logo's tick badge on the card's lower right corner, as it sits on the
                    # logo's pane, in the winner's colour. It lies on the outline, so it takes no room inside.
                    at = QPointF(r.right() - self.BADGE_IN, r.bottom() - self.BADGE_IN)
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor(theme.PANEL2))   # under it: the card's own colour shows through the tick
                    p.drawEllipse(at, self.BADGE, self.BADGE)
                    draw_tick_badge(p, at, self.BADGE, col)
        # ---- verdict: the answer, directly under the cards
        y = 4 + self.CARD_H + self.GAP
        vf = _font(base, FS_HEAD, bold=True)
        vfm = QFontMetrics(vf)
        if p:
            p.setFont(vf)
            p.setPen(QColor(theme.TEXT))
        for line in _wrap_lines(res["verdict"], vfm, W - 16):
            if p:
                p.drawText(QRectF(8, y, W - 16, vfm.height()), Qt.AlignLeft | Qt.AlignVCenter, line)
            y += vfm.height()
        y += self.GAP
        # ---- meter rows
        lab_w = min(170, W * 0.36)
        col_w = (W - lab_w - 12) / max(1, n)
        rows_at = []
        for key, label, _tip in self.ROWS:             # the explanation is the row's tooltip, never drawn
            lab_lines = _wrap_lines(label, fb, lab_w)
            row_h = max(len(lab_lines) * fb.height(), fb.height() + 8) + 10
            rows_at.append((y, y + row_h, key))
            if not p:
                y += row_h
                continue
            ly = y
            p.setFont(body)
            p.setPen(QColor(theme.TEXT))
            for line in lab_lines:
                p.drawText(QRectF(6, ly, lab_w, fb.height()), Qt.AlignLeft | Qt.AlignVCenter, line)
                ly += fb.height()
            vals = {s: res["rows"][key].get(s) for s in slots}
            for k, s in enumerate(slots):
                v = vals[s]
                x0 = lab_w + 8 + k * col_w
                bar = QRectF(x0, y + fb.height() + 3, col_w - 14, 5)
                text, frac = "—", None
                if key == "detail" and v is not None:
                    text, frac = f"{v * 100:.0f} %", v
                elif key in ("block", "band", "ring") and v is not None:
                    text, frac = self._severity(v), v
                elif key == "noise" and v is not None and v == v:
                    mx = max((x for x in vals.values() if x is not None and x == x), default=1.0) or 1.0
                    text, frac = f"σ {v:.2f}", v / mx
                elif key == "bpp" and v is not None:
                    text = f"{v:.3f}"
                    mx = max((x for x in vals.values() if x is not None), default=1.0) or 1.0
                    frac = v / mx
                elif key == "res" and v:
                    text = v
                p.setPen(QColor(theme.TEXT))
                p.drawText(QRectF(x0, y, col_w - 14, fb.height()), Qt.AlignLeft | Qt.AlignVCenter,
                           fb.elidedText(text, Qt.ElideRight, int(col_w - 14)))
                if frac is not None and frac == frac:
                    # one rule for every bar: its colour says which video, its length says how much. Whether
                    # that is good or bad is in the word above it and in the row's tooltip.
                    p.setPen(Qt.NoPen)
                    p.setBrush(QColor("#2A3240"))
                    p.drawRoundedRect(bar, 2.5, 2.5)
                    p.setBrush(QColor(theme.SLOT_COLORS[s]))
                    p.drawRoundedRect(QRectF(bar.left(), bar.top(), max(2.0, bar.width() * min(1.0, frac)), 5),
                                      2.5, 2.5)
            y += row_h
        self._rows_at = rows_at
        # ---- only what went wrong while measuring (an unfinished file, skipped points …); nothing when all is well
        note = (res.get("note") or "").strip()
        if note:
            y += 4
            if p:
                p.setFont(cap)
                p.setPen(QColor(theme.MUTED))
            for line in _wrap_lines(note, fc, W - 16):
                if p:
                    p.drawText(QRectF(8, y, W - 16, fc.height()), Qt.AlignLeft | Qt.AlignVCenter, line)
                y += fc.height()
        return int(y + 4)
