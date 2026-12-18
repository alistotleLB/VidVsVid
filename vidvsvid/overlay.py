"""Transparent overlay drawn on top of the GL canvas: labels, crosshair, pixel readout, wipe handles, region box,
loupe frame."""
import math
import os

from PySide6.QtCore import QEvent, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QFontMetrics, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget

from . import theme, util
from .analysis import delta_e2000
from .canvas import CHANNEL_SHORT, ENHANCE_SHORT
from .widgets import BOLD, FS_BODY, FS_CAPTION, FS_HEAD, FS_TITLE

DROP_COLOR = "#5B8CFF"       # the pane a dragged file would land in
EMPTY_TITLE = "Compare versions of a video"
EMPTY_HINT = "click here, or drop a file"
EMPTY_MORE = "Open or drop two or three versions of the same video."
EMPTY_FLAGS = int(Qt.AlignCenter | Qt.TextWordWrap)
PLUS_PX, PLUS_SLIM_PX = 40, 29   # the "+" glyphs are drawn as icons, not text sizes
# the logo on the first screen (nothing open yet): the mark, then the name 1.215 times as wide, as in the artwork
LOGO_MARK_H, LOGO_GAP, LOGO_NAME_W, LOGO_BELOW = 56, 12, 116, 24
LOGO_H = LOGO_MARK_H + LOGO_GAP + 22 + LOGO_BELOW      # 22 = the name's height at that width


def _sized(base, px, bold=False):
    """A copy of `base` at `px` pixels (the text-size scale in widgets.py: nothing under 12 px)."""
    f = QFont(base)
    f.setPixelSize(px)
    f.setWeight(BOLD if bold else QFont.Normal)
    return f


def _mono(px=FS_CAPTION):
    return _sized(QFontDatabase.systemFont(QFontDatabase.FixedFont), px)


class Overlay(QWidget):
    def __init__(self, canvas, info_lookup, frame_lookup=None, nits_lookup=None, status_lookup=None):
        super().__init__(canvas)
        self.canvas = canvas
        self.info_lookup = info_lookup     # slot idx -> VideoInfo | None
        self.frame_lookup = frame_lookup or (lambda i: "")     # slot -> "I · 52 KB"
        self.nits_lookup = nits_lookup or (lambda i, x, y: None)  # slot, texel -> (Y nits, max nits) | None
        self.status_lookup = status_lookup or (lambda: "")      # global status text (flicker, …)
        self.hud = True
        self.hide_details = False          # the window sets it while the info panel shows the same details
        self._logo = None                  # (mark, name) pixmaps for the first screen, made once
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        canvas.viewChanged.connect(self.update)
        canvas.hoverChanged.connect(self.update)
        canvas.dropTargetChanged.connect(self.update)
        canvas.installEventFilter(self)
        self.setGeometry(canvas.rect())
        self.raise_()

    def eventFilter(self, obj, ev):
        if obj is self.canvas and ev.type() in (QEvent.Resize, QEvent.Show):
            self.setGeometry(self.canvas.rect())
            self.raise_()
        return False

    # ----------------------------------------------------------- helpers
    def _pill(self, p, x, y, text, color, h=20):
        old = p.font()
        f = _sized(old, FS_CAPTION, True)
        p.setFont(f)
        w = QFontMetrics(f).horizontalAdvance(text) + 14
        r = QRectF(x, y, max(w, h), h)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(color))
        p.drawRoundedRect(r, h / 2, h / 2)
        p.setPen(QColor("#0B0D11"))
        p.drawText(r, Qt.AlignCenter, text)
        p.setFont(old)
        return r.right()

    def _text_chip(self, p, x, y, text, maxw, color=theme.TEXT, px=FS_CAPTION, bg=170):
        f = _sized(p.font(), px)
        p.setFont(f)
        fm = QFontMetrics(f)
        text = fm.elidedText(text, Qt.ElideMiddle, int(max(10, maxw)))
        w = fm.horizontalAdvance(text) + 12
        r = QRectF(x, y, w, fm.height() + 6)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(8, 10, 14, bg))
        p.drawRoundedRect(r, 5, 5)
        p.setPen(QColor(color))
        p.drawText(r, Qt.AlignCenter, text)
        return r

    def _slot_label(self, p, cell_rect, slot, extra=""):
        x, y, w, _h = cell_rect
        s = self.canvas.slots[slot]
        pad = 10
        right = self._pill(p, x + pad, y + pad, theme.SLOT_NAMES[slot], theme.SLOT_COLORS[slot])
        maxw = max(60, w - (right - x) - 2 * pad - 6)
        # a shortened name keeps the part that tells this version from the others (util.name_parts)
        names = [os.path.basename(o.path) if o.path else None for o in self.canvas.slots]
        fm = QFontMetrics(_sized(p.font(), FS_CAPTION))
        name = util.fit_name(util.name_parts(names)[slot], maxw - fm.horizontalAdvance(extra), fm.horizontalAdvance)
        r = self._text_chip(p, right + 6, y + pad - 1, name + extra, maxw)
        if s.held:
            tc = f"  ·  {s.hold_tc}" if s.hold_tc else ""
            r = self._text_chip(p, x + pad, r.bottom() + 5, f"❚❚  Held{tc}  ·  Ctrl+{slot + 1} releases", w - 2 * pad,
                                theme.SLOT_COLORS[slot], FS_CAPTION, 215)
        info = self.info_lookup(slot)
        if info and info.summary and w > 260:
            if not self.hide_details:          # the info panel already shows these details
                r = self._text_chip(p, x + pad, r.bottom() + 5, info.summary, w - 2 * pad, theme.MUTED)
        elif s.has_media and not s.has_frame:
            r = self._text_chip(p, x + pad, r.bottom() + 5, "Loading…", w - 2 * pad, theme.MUTED)
        if s.crop and s.dims and tuple(s.crop[2:]) != tuple(s.dims) and w > 200:
            self._text_chip(p, x + pad, r.bottom() + 5,
                            f"Black bars ignored · picture {s.crop[2]}×{s.crop[3]} of {s.dims[0]}×{s.dims[1]}",
                            w - 2 * pad, theme.BRAND_YELLOW)

    def _view_tags(self):
        c = self.canvas
        tags = []
        if c.channel:
            tags.append(f"Channel {CHANNEL_SHORT[c.channel]}")
        if c.enhance and c.effective_layout() != "diff":       # the difference view is drawn without it
            tags.append(f"Artifacts: {ENHANCE_SHORT[c.enhance]} ×{c.enh_gain:g}")
        st = self.status_lookup()
        if st:
            tags.append(st[:1].upper() + st[1:])
        return tags

    def _bottom_chip(self, p, x, y, w, h, slot, base):
        parts = [base]
        ft = self.frame_lookup(slot) if slot is not None else ""
        if ft:
            parts.append(ft)
        parts += self._view_tags()
        self._text_chip(p, x + 10, y + h - 30, "   ·   ".join(parts), w - 20, theme.MUTED)

    # ----------------------------------------------------------- paint
    def _paint_gl_error(self):
        """The graphics could not be set up: say why the picture area is empty, in the middle of it."""
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        W, H = self.width(), self.height()
        log_path = os.path.join(util.data_dir(), util.LOG_NAME)
        title = "This computer's graphics can't show the videos."
        body = ("VidVsVid needs OpenGL 3.3. Updating the graphics driver usually fixes this. "
                "It does not work over Remote Desktop.")
        bw = min(560.0, max(200.0, W - 40.0))
        tf = _sized(self.font(), FS_HEAD, True)
        bf = _sized(self.font(), FS_BODY)
        lf = _sized(self.font(), FS_CAPTION)
        words = Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap
        anywhere = Qt.AlignHCenter | Qt.AlignTop | Qt.TextWrapAnywhere      # a long path has no spaces to break at
        parts = [(tf, title, theme.TEXT, words), (bf, body, theme.TEXT, words),
                 (lf, "Details are in the log file:", theme.MUTED, words), (lf, log_path, theme.MUTED, anywhere)]
        rects = [QFontMetrics(f).boundingRect(QRectF(0, 0, bw - 36, 10000).toRect(), int(fl), t)
                 for f, t, _c, fl in parts]
        gap = 10
        bh = sum(r.height() for r in rects) + gap * (len(parts) - 2) + 36
        box = QRectF((W - bw) / 2, max(10.0, (H - bh) / 2), bw, bh)
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(QColor(10, 12, 16, 228))
        p.drawRoundedRect(box, 10, 10)
        y = box.top() + 18
        for k, ((f, t, col, flags), r) in enumerate(zip(parts, rects)):
            p.setFont(f)
            p.setPen(QColor(col))
            p.drawText(QRectF(box.left() + 18, y, bw - 36, r.height()), flags, t)
            y += r.height() + (gap if k < 2 else 0)          # the path sits right under its label
        p.end()

    def _paint_drop(self, p, c, L):
        """Files are dragged over the picture: outline the pane they would land in (3 px) and say what a drop does
        there, in the middle of it."""
        dt = getattr(c, "drop_target", None)
        if not dt:
            return
        (x, y, w, h), words = dt[0], dt[1]
        x, y, w, h = x * L, y * L, w * L, h * L
        p.save()
        pen = QPen(QColor(DROP_COLOR), 3)
        pen.setJoinStyle(Qt.MiterJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawRect(QRectF(x + 1.5, y + 1.5, max(0.0, w - 3), max(0.0, h - 3)))
        f = _sized(p.font(), FS_BODY, True)
        p.setFont(f)
        flags = int(Qt.AlignCenter | Qt.TextWordWrap)          # a slim free-slot strip gets it on two lines
        room = max(20.0, w - 24)
        br = QFontMetrics(f).boundingRect(QRectF(0, 0, room, 1000).toRect(), flags, words)
        bw, bh = min(room, br.width()) + 20, br.height() + 12
        box = QRectF(x + (w - bw) / 2, y + (h - bh) / 2, bw, bh)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(DROP_COLOR))
        p.drawRoundedRect(box, 6, 6)
        p.setPen(QColor("#0B0D11"))
        p.drawText(box, flags, words)
        p.restore()

    def paintEvent(self, _ev):
        c = self.canvas
        if not c.gl_ok:
            if getattr(c, "gl_error", ""):
                self._paint_gl_error()
            if getattr(c, "drop_target", None):        # a drop still opens the file (and says why it can't show)
                p = QPainter(self)
                p.setRenderHint(QPainter.Antialiasing, True)
                self._paint_drop(p, c, 1.0 / c.dpr())
                p.end()
            return
        d = c.dpr()
        W, H = c.size_px()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing, True)
        p.setRenderHint(QPainter.TextAntialiasing, True)
        base = _sized(self.font(), FS_CAPTION)
        p.setFont(base)
        cells = c.compute_cells(W, H)
        mode = c.effective_layout()
        L = 1.0 / d
        for cell in cells:
            self._paint_cell(p, c, cell, mode, L)
        self._paint_roi(p, c, cells, L)
        self._paint_loupes(p, c, cells, L)
        self._paint_hover(p, c, cells, L, W, H)
        self._paint_drop(p, c, L)
        p.end()

    def _paint_empty_strip(self, p, x, y, w, h, slot, col, prompt=True):
        """The free slot as a slim strip: a dashed outline with '+' and 'Open <letter>' (click or drop a file).
        Without `prompt` (a drop label is shown on it) only the outline is drawn."""
        m = 6
        p.drawRoundedRect(QRectF(x + m, y + m, w - 2 * m, h - 2 * m), 10, 10)
        if not prompt:
            return
        base = p.font()
        name = theme.SLOT_NAMES[slot]
        if h >= w:                                    # tall strip (side by side)
            p.setFont(_sized(base, PLUS_SLIM_PX))
            p.setPen(col)
            p.drawText(QRectF(x, y + h / 2 - 44, w, 40), Qt.AlignCenter, "+")
            p.setFont(_sized(base, FS_BODY, True))
            p.drawText(QRectF(x, y + h / 2, w, 20), Qt.AlignCenter, f"Open {name}")
            p.setFont(_sized(base, FS_CAPTION))
            p.setPen(QColor(theme.MUTED))
            p.drawText(QRectF(x + 4, y + h / 2 + 20, w - 8, 36), Qt.AlignHCenter | Qt.AlignTop,
                       "or drop\na file")
        else:                                         # wide strip (stacked)
            p.setFont(_sized(base, FS_BODY, True))
            p.setPen(col)
            p.drawText(QRectF(x, y, w, h), Qt.AlignCenter, f"+   Open video {name}")
        p.setFont(base)

    @staticmethod
    def empty_lines(w, h, first=True, base=None):
        """The lines of the big empty pane, top to bottom, as (key, text, font, height), centred together. The
        logo, the title and the second hint appear only while nothing is open (`first`); when the pane is too
        small the logo goes first, then the second hint, then the title. A line wider than the pane wraps
        (EMPTY_FLAGS). The "logo" line has no text: it is the mark and the name, drawn as pictures."""
        base = QFont(base) if base is not None else QFont()
        room_h, room_w = h - 2 * 14 - 12, max(40, int(w - 2 * 14 - 16))

        def line(key, text, font, extra):
            r = QFontMetrics(font).boundingRect(0, 0, room_w, 1000, EMPTY_FLAGS, text or "Open video A")
            return key, text, font, r.height() + extra

        lines = [line("plus", "+", _sized(base, PLUS_PX), 0), line("open", None, _sized(base, FS_HEAD, True), 4),
                 line("hint", EMPTY_HINT, _sized(base, FS_BODY), 2)]
        if first:
            lines.insert(0, line("title", EMPTY_TITLE, _sized(base, FS_TITLE, True), 8))
            lines.insert(0, ("logo", None, base, LOGO_H))
            lines.append(line("more", EMPTY_MORE, _sized(base, FS_CAPTION), 2))
        for key in ("logo", "more", "title"):
            item = next((ln for ln in lines if ln[0] == key), None)
            if item is not None and sum(ln[3] for ln in lines) > room_h:
                lines.remove(item)
        return lines

    def _paint_logo(self, p, cx, top):
        """The logo on the first screen, centred on cx: the mark, and under it the name in the logo's own
        lettering (set as plain text if that picture is missing)."""
        if self._logo is None:
            from . import about
            from .widgets import make_app_mark
            self._logo = (make_app_mark(LOGO_MARK_H), about.wordmark_pixmap(LOGO_NAME_W))
        mark, name = self._logo
        mw = mark.deviceIndependentSize().width()
        p.drawPixmap(QPointF(round(cx - mw / 2), round(top)), mark)
        y = top + LOGO_MARK_H + LOGO_GAP
        if name.isNull():
            p.setFont(_sized(p.font(), FS_HEAD, True))
            p.setPen(QColor(theme.TEXT))
            p.drawText(QRectF(cx - 100, y, 200, 22), Qt.AlignCenter, util.APP_NAME)
            return
        p.drawPixmap(QPointF(round(cx - name.deviceIndependentSize().width() / 2), round(y)), name)

    def _drop_covers(self, c, cell):
        """True when the drop label is shown over this pane (the pane's own prompt would sit under it)."""
        dt = getattr(c, "drop_target", None)
        if not dt:
            return False
        dx, dy, dw, dh = dt[0]
        x, y, w, h = cell.rect
        return x < dx + dw and dx < x + w and y < dy + dh and dy < y + h

    def _paint_cell(self, p, c, cell, mode, L):
        x, y, w, h = [v * L for v in cell.rect]
        if cell.kind == "empty":
            slot = cell.slots[0]
            col = QColor(theme.SLOT_COLORS[slot])
            p.setPen(QPen(QColor(col.red(), col.green(), col.blue(), 120), 2, Qt.DashLine))
            p.setBrush(QColor(col.red(), col.green(), col.blue(), 14))
            prompt = not self._drop_covers(c, cell)
            if w < 200 or h < 140:                    # slim strip beside open videos
                self._paint_empty_strip(p, x, y, w, h, slot, col, prompt)
                return
            m = 14
            p.drawRoundedRect(QRectF(x + m, y + m, w - 2 * m, h - 2 * m), 14, 14)
            if not prompt:
                return
            base = p.font()
            lines = self.empty_lines(w, h, not c.active(), base)
            top = y + (h - sum(ln[3] for ln in lines)) / 2
            pens = {"title": QColor(theme.TEXT), "plus": col, "open": col}
            for key, text, font, lh in lines:
                if key == "logo":
                    self._paint_logo(p, x + w / 2, top)
                    top += lh
                    continue
                p.setFont(font)
                p.setPen(pens.get(key, QColor(theme.MUTED)))
                if key == "open":
                    text = "Open video " + theme.SLOT_NAMES[slot]
                p.drawText(QRectF(x + m + 8, top, w - 2 * m - 16, lh), EMPTY_FLAGS, text)
                top += lh
            p.setFont(base)
            return
        if cell.kind == "wipe":
            self._paint_wipe_handles(p, c, cell, L)
        if not self.hud:
            return
        pad = 10
        rect_l = (x, y, w, h)
        if cell.kind == "video":
            sl = cell.slots[0]
            self._slot_label(p, rect_l, sl, "")
            g = c.slot_geom(cell.rect, sl)
            if g:
                tag = f"{g[3] * 100:.0f}%"
                if mode == "single":
                    tag += "  ·  1 / 2 / 3 flip"
                self._bottom_chip(p, x, y, w, h, sl, tag)
        elif cell.kind == "wipe":
            for k, (sl, f0, _f1) in enumerate(cell.regions):
                lx, ly = self._wipe_label_pos(c, cell, f0, k, L)
                self._slot_label(p, (lx, ly, max(160, w / max(1, len(cell.regions))), h), sl, "")
            g = c.slot_geom(cell.rect, c.primary_slot(cell))
            if g:
                self._bottom_chip(p, x, y, w, h, None, f"{g[3] * 100:.0f}%  ·  Drag the handle to wipe")
        elif cell.kind == "diff":
            r = self._pill(p, x + pad, y + pad, "Δ", theme.DIFF_COLOR)
            r = self._pill(p, r + 5, y + pad, theme.SLOT_NAMES[cell.a], theme.SLOT_COLORS[cell.a])
            r2 = self._text_chip(p, r + 4, y + pad - 1, "vs", 40, theme.MUTED)
            r = self._pill(p, r2.right() + 4, y + pad, theme.SLOT_NAMES[cell.b], theme.SLOT_COLORS[cell.b])
            style = ("Heat map", "Grayscale", "Signed", "Highlight")[c.diff_style]
            label = (f"{style} · gain ×{c.diff_gain:.1f}" if c.diff_style != 3
                     else f"Highlight above {c.diff_thresh:g}/255")
            self._text_chip(p, r + 8, y + pad - 1, label, max(60, w - 160), theme.TEXT)
            g = c.slot_geom(cell.rect, cell.a)
            if g:
                self._bottom_chip(p, x, y, w, h, None, f"{g[3] * 100:.0f}%  ·  {self._diff_legend(cell)}")

    def _diff_legend(self, cell):
        """What the colours of the chosen difference style mean."""
        a, b = theme.SLOT_NAMES[cell.a], theme.SLOT_NAMES[cell.b]
        if self.canvas.diff_style == 2:
            return f"Red = {a} brighter, blue = {b} brighter, dark = same brightness"
        if self.canvas.diff_style == 3:
            return f"Red = different, over a dimmed {a}"
        return "Black = identical"

    def _wipe_label_pos(self, c, cell, f0, k, L):
        rx, ry, rw, rh = cell.rect
        if c.wipe_orient == "h":
            return rx * L, (ry + f0 * rh) * L
        if c.wipe_orient == "d":
            if k == 0:
                return rx * L, ry * L
            cc = f0 * (rw + rh)
            if cc <= rw:
                return (rx + cc + 6) * L, ry * L
            return (rx + rw - 220 / L) * L, (ry + cc - rw + 6) * L
        return (rx + f0 * rw) * L, ry * L

    def _paint_wipe_handles(self, p, c, cell, L):
        for f in c.wipe:
            (x0, y0), (x1, y1) = c.wipe_line(cell, f)
            a, b = QPointF(x0 * L, y0 * L), QPointF(x1 * L, y1 * L)
            p.setPen(QPen(QColor(255, 255, 255, 230), 2))
            p.drawLine(a, b)
            m = (a + b) / 2
            p.setBrush(QColor(20, 24, 32, 235))
            p.drawEllipse(m, 15, 15)
            p.setBrush(QColor(255, 255, 255, 240))
            p.setPen(Qt.NoPen)
            # arrows perpendicular to the divider
            dx, dy = b.x() - a.x(), b.y() - a.y()
            ln = math.hypot(dx, dy) or 1.0
            nx, ny = -dy / ln, dx / ln
            tx, ty = dx / ln, dy / ln
            for sgn in (-1, 1):
                tip = m + QPointF(nx * 9 * sgn, ny * 9 * sgn)
                base = m + QPointF(nx * 4 * sgn, ny * 4 * sgn)
                p.drawPolygon(QPolygonF([base + QPointF(tx * 5, ty * 5), base - QPointF(tx * 5, ty * 5), tip]))

    def _paint_roi(self, p, c, cells, L):
        if not c.roi:
            return
        u0, v0, u1, v1 = c.roi
        for cell in cells:
            if cell.kind == "empty":
                continue
            sl = c.primary_slot(cell)
            a = c.to_screen(cell, sl, u0, v0)
            b = c.to_screen(cell, sl, u1, v1)
            if not (a and b):
                continue
            rx, ry, rw, rh = [v * L for v in cell.rect]
            p.save()
            p.setClipRect(QRectF(rx, ry, rw, rh))
            r = QRectF(QPointF(a[0] * L, a[1] * L), QPointF(b[0] * L, b[1] * L))
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 170), 3))
            p.drawRect(r)
            p.setPen(QPen(QColor(theme.BRAND_YELLOW), 1.5, Qt.DashLine))
            p.drawRect(r)
            self._text_chip(p, r.left(), r.top() - 22, "Measure region · Esc clears", 260, theme.BRAND_YELLOW)
            p.restore()

    def _paint_loupes(self, p, c, cells, L):
        for _cell, sl, r in c.loupe_rects(cells):
            rr = QRectF(r[0] * L, r[1] * L, r[2] * L, r[3] * L)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, 180), 4))
            p.drawRect(rr)
            p.setPen(QPen(QColor(theme.SLOT_COLORS[sl]), 2))
            p.drawRect(rr)
            mag = c.loupe_mag / c.dpr()
            self._text_chip(p, rr.left() + 4, rr.bottom() - 24, f"Loupe ×{mag:.1f}   Alt+wheel", rr.width() - 8,
                            theme.TEXT)

    def _paint_hover(self, p, c, cells, L, W, H):
        hv = c.hover
        if not hv or not hv.get("u"):
            return
        ux, uy = hv["u"]
        pen = QPen(QColor(255, 255, 255, 230), 1.2)
        shadow = QPen(QColor(0, 0, 0, 160), 3)
        loupe_cells = {id(cl) for cl, _s, _r in c.loupe_rects(cells)}
        for cell in cells:
            if cell.kind not in ("video", "wipe", "diff"):
                continue
            sl = c.primary_slot(cell, hv["pos"]) if cell.kind == "wipe" else (
                cell.slots[0] if cell.kind == "video" else cell.a)
            sc = c.to_screen(cell, sl, ux, uy)
            if not sc:
                continue
            x, y = sc[0] * L, sc[1] * L
            rx, ry, rw, rh = [v * L for v in cell.rect]
            if not (rx <= x <= rx + rw and ry <= y <= ry + rh):
                continue
            if id(cell) in loupe_cells:
                continue
            s = c.slot_geom(cell.rect, sl)[3] * L
            s0 = c.slots[sl]
            p.setBrush(Qt.NoBrush)
            px = hv["px"].get(sl)
            if s >= 5 and px and s0.active_dims:        # outline the pixel under the cursor
                dw, dh = s0.active_dims
                ox, oy = s0.active_origin
                tlx = rx + rw / 2 + (px[0] - ox - c.cx * dw + s0.offset_px[0]) * s
                tly = ry + rh / 2 + (px[1] - oy - c.cy * dh + s0.offset_px[1]) * s
                for pn in (shadow, pen):
                    p.setPen(pn)
                    p.drawRect(QRectF(tlx, tly, s, s))
            else:
                for pn in (shadow, pen):
                    p.setPen(pn)
                    p.drawLine(QPointF(x - 14, y), QPointF(x - 4, y))
                    p.drawLine(QPointF(x + 4, y), QPointF(x + 14, y))
                    p.drawLine(QPointF(x, y - 14), QPointF(x, y - 4))
                    p.drawLine(QPointF(x, y + 4), QPointF(x, y + 14))
        if c.pixel_info and hv.get("px"):
            self._paint_readout(p, c, hv, L, W * L, H * L)

    def _paint_readout(self, p, c, hv, L, W, H):
        act = [i for i in c.active() if i in hv["px"]]
        if not act:
            return
        f = _mono()
        p.setFont(f)
        fm = QFontMetrics(f)
        nits = {}
        for i in act:
            ix, iy, rgb16 = hv["px"][i]
            if isinstance(rgb16, tuple):
                v = self.nits_lookup(i, ix, iy)
                if v is not None:
                    nits[i] = v
        rows = len(act) + (len(act) - 1 if len(act) > 1 else 0)
        rh = fm.height() + 6
        extra = 150 if nits else 0
        cw = max(470, fm.horizontalAdvance("A  (9999,9999)  255 255 255   #FFFFFF   1023 1023 1023") + 110) + extra
        ch = rh * (rows + 1) + 14
        cx = (W - cw) / 2
        cy = H - ch - 14
        if hv["pos"][1] * L > cy - 10:
            cy = 14
        p.setPen(QPen(QColor(255, 255, 255, 30), 1))
        p.setBrush(QColor(10, 12, 16, 228))
        p.drawRoundedRect(QRectF(cx, cy, cw, ch), 10, 10)
        ux, uy = hv["u"]
        y = cy + 8
        p.setPen(QColor(theme.MUTED))
        head = f"x {ux * 100:5.1f}%  y {uy * 100:5.1f}%        R    G    B     hex      10-bit"
        if nits:
            head += "      HDR signal"
        p.drawText(QRectF(cx + 12, y, cw - 24, rh), Qt.AlignVCenter, head)
        y += rh
        ref = c.ref_slot()
        vals = {}
        for i in act:
            ix, iy, rgb16 = hv["px"][i]
            col = QColor(theme.SLOT_COLORS[i])
            p.setPen(Qt.NoPen)
            p.setBrush(col)
            p.drawRoundedRect(QRectF(cx + 12, y + 5, 10, rh - 10), 3, 3)
            p.setPen(QColor(theme.TEXT))
            if not isinstance(rgb16, tuple):
                p.drawText(QRectF(cx + 30, y, cw - 40, rh), Qt.AlignVCenter,
                           f"{theme.SLOT_NAMES[i]}  ({ix},{iy})  " + (rgb16 if rgb16 else "outside picture"))
            else:
                rgb8 = tuple(int(round(v * 255 / 65535)) for v in rgb16)
                rgb10 = tuple(int(round(v * 1023 / 65535)) for v in rgb16)
                vals[i] = rgb8
                txt = (f"{theme.SLOT_NAMES[i]}  ({ix:>4},{iy:>4})  {rgb8[0]:>4} {rgb8[1]:>4} {rgb8[2]:>4}   "
                       f"#{rgb8[0]:02X}{rgb8[1]:02X}{rgb8[2]:02X}   {rgb10[0]:>4} {rgb10[1]:>4} {rgb10[2]:>4}")
                if i in nits:
                    nv = nits[i]
                    txt += "   " + (f"{nv[0]:7.1f} nits" if isinstance(nv, tuple) else str(nv))
                p.drawText(QRectF(cx + 30, y, cw - 40, rh), Qt.AlignVCenter, txt)
                p.setBrush(QColor(*rgb8))
                p.setPen(QPen(QColor(255, 255, 255, 80), 1))
                p.drawRoundedRect(QRectF(cx + cw - 30, y + 4, 18, rh - 8), 3, 3)
            y += rh
        if ref in vals:
            for i in act:
                if i == ref or i not in vals:
                    continue
                dr = [vals[i][k] - vals[ref][k] for k in range(3)]
                de = delta_e2000(vals[ref], vals[i])
                p.setPen(QColor(theme.DIFF_COLOR if de >= 1.0 else theme.MUTED))
                p.drawText(QRectF(cx + 30, y, cw - 40, rh), Qt.AlignVCenter,
                           f"Δ {theme.SLOT_NAMES[i]}−{theme.SLOT_NAMES[ref]}                  "
                           f"{dr[0]:>+4} {dr[1]:>+4} {dr[2]:>+4}   ΔE2000 {de:5.2f}")
                y += rh
