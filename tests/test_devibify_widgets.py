"""Design fixes from the devibify audit (2026-12-02) in the hand-drawn widgets: shortened file names keep the part
that differs (1), the winner's tick badge (2), the winner outlined in its own colour (3), and the info table's
first column no longer squeezed (4). Checked offscreen by the strings and colours each view draws and by the
pixels of widget.grab(). Nothing here opens a window."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import QPointF, QRect, QRectF, Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QStyleOptionViewItem  # noqa: E402

from vidvsvid import theme, util, widgets  # noqa: E402
from vidvsvid.metadata import VideoInfo  # noqa: E402

_KEEP = []
A = "Harbour Lights (2019) 1080p BluRay x264.mkv"
B = "Harbour Lights (2019) 1080p WEB-DL x264.mkv"
C = "Harbour Lights (2019) 720p HDTV x264.mkv"
CORES = tuple(p[1] for p in util.name_parts([A, B, C]))   # the part only that name has
FOLDER = r"C:\Users\Ali\Videos\Scratchpad\clips"
FRAMES_980 = [(0, 325), (327, 652), (654, 980)]          # three videos side by side in a 980 px picture area


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


class _Rec:
    def __init__(self):
        self.texts = []          # (text, pen colour, rect or None, font)

    def strings(self):
        return [t[0] for t in self.texts if t[0]]


def _recording(r):
    class Recording(QPainter):
        def drawText(self, *a):
            s = next((x for x in a if isinstance(x, str)), None)
            rect = QRectF(a[0]) if a and isinstance(a[0], (QRectF, QRect)) else None
            r.texts.append((s, self.pen().color().name().upper(), rect, QFont(self.font())))
            return super().drawText(*a)
    return Recording


@pytest.fixture
def rec(monkeypatch):
    """Every QPainter that widgets.py creates records what it writes, in which colour and font."""
    r = _Rec()
    monkeypatch.setattr(widgets, "QPainter", _recording(r))
    return r


def pixels(widget):
    img = widget.grab().toImage().convertToFormat(QImage.Format_RGB32)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return a[:, :img.width(), [2, 1, 0]].astype(int)        # RGB


def near(arr, colour, tol=28):
    c = QColor(colour)
    return (np.abs(arr - np.array([c.red(), c.green(), c.blue()])) <= tol).all(axis=-1)


def score_result(scores, best):
    slots = sorted(scores)
    rows = {k: {s: 0.5 for s in slots} for k in ("detail", "block", "band", "ring", "noise", "bpp")}
    rows["res"] = {s: "1920×1080" for s in slots}
    return {"slots": slots, "scores": {s: {"score": v} for s, v in scores.items()}, "best": best, "rows": rows,
            "verdict": "B is much better than A.", "note": "Scores are relative."}


def card_rect(view, k, n):
    tw = (view.width() - 8 - 8 * (n - 1)) / n
    return QRectF(4 + k * (tw + 8), 4, tw, view.CARD_H)


def info(path, folder=FOLDER):
    return VideoInfo(path=path, source="ffprobe",
                     sections=[("General", [("File name", os.path.basename(path)), ("Folder", folder)]),
                               ("Video", [("Codec", "H.264 / AVC"), ("Resolution", "1920 × 1080")])])


def table_980(names=(A, B, C)):
    t = widgets.MetadataTable()
    t.resize(980, 400)
    t.set_infos({k: info(os.path.join(FOLDER, n)) for k, n in enumerate(names)})
    t.grab()                                                   # lays the table out (nothing is shown)
    t.set_frames(FRAMES_980)
    assert t.viewport().width() == 980
    return t


def paint_cells(t, label):
    """What the info table's delegate draws in the row `label`: [(text, rect)] for each value column."""
    row = next(r for r in range(t.rowCount()) if t.item(r, 0) and t.item(r, 0).text() == label)
    r = _Rec()
    img = QImage(t.viewport().size(), QImage.Format_ARGB32_Premultiplied)
    p = _recording(r)(img)
    try:
        for c in range(1, t.columnCount()):
            idx = t.model().index(row, c)
            opt = QStyleOptionViewItem()
            opt.rect = t.visualRect(idx)
            opt.font = t.font()
            t.itemDelegate().paint(p, opt, idx)
    finally:
        p.end()
    return [(s, rect) for s, _c, rect, _f in r.texts if s]


# ------------------------------------------------------------------ 1: names keep the part that differs
# (the score cards showed the file names until 2026-12-02; Ali had them removed, so their test went with them)
def test_info_header_and_file_name_row_keep_the_part_that_differs(qapp, rec):
    t = table_980()
    hd = widgets.InfoHeader(t)
    hd.resize(980, widgets.INFO_HEAD)
    hd.grab()
    _KEEP.extend([t, hd])
    heads = [s for s in rec.strings() if s not in ("A", "B", "C", "Property")]
    assert len(heads) == 3 and len(set(heads)) == 3, heads
    for s, core in zip(heads, CORES):
        assert core in s, (s, core)
    cells = [s for s, _r in paint_cells(t, "File name")]
    assert len(cells) == 3 and len(set(cells)) == 3, cells
    for s, core in zip(cells, CORES):
        assert core in s, (s, core)
    # folder paths keep middle elision: the drive and the last folder both stay visible
    for s, _r in paint_cells(t, "Folder"):
        assert s == FOLDER or (s.startswith("C:\\") and s.endswith("\\clips") and "…" in s), s


def test_slot_chip_fits_its_name_and_keeps_the_part_that_differs(qapp):
    parts = util.name_parts([A, B, C])
    chips = []
    for k, name in enumerate((A, B, C)):
        c = widgets.SlotChip(k)
        c.resize(200, 34)
        c.set_path(os.path.join(FOLDER, name))
        c.set_name_parts(parts[k])
        c.grab()
        chips.append(c)
    texts = [c.name.text() for c in chips]
    assert len(set(texts)) == 3, texts
    for c, s, core in zip(chips, texts, CORES):
        assert core in s, (s, core)
        assert c.name.fontMetrics().horizontalAdvance(s) <= c.name.contentsRect().width()
        assert c.toolTip().startswith(FOLDER)                    # the tooltip keeps the full path
    # re-fits when the chip gets wider: the whole name once there is room
    chips[0].resize(600, 34)
    chips[0].setMaximumWidth(600)
    chips[0].resize(600, 34)
    chips[0].grab()
    assert chips[0].name.text() == A
    # None: the plain file name, as before
    chips[1].set_name_parts(None)
    assert chips[1].name.text() == B
    # parts that belong to another name are not used
    chips[2].set_name_parts(parts[0])
    assert chips[2].name.text() == C


# ------------------------------------------------------------------ 2: the winner's tick badge
def test_tick_badge_is_a_disc_with_a_tick_cut_out(qapp):
    for radius in (40, 9):
        size = 2 * radius + 8
        img = QImage(size, size, QImage.Format_ARGB32_Premultiplied)
        img.fill(Qt.transparent)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing, True)
        c = QPointF(size / 2, size / 2)
        try:
            widgets.draw_tick_badge(p, c, radius, QColor(theme.SLOT_COLORS[2]))
        finally:
            p.end()
        img = img.convertToFormat(QImage.Format_ARGB32)
        a = np.frombuffer(img.constBits(), np.uint8).reshape(size, img.bytesPerLine() // 4, 4)[:, :size].copy()
        s = radius / 80.0

        def alpha(dx, dy):
            return a[int(round(c.y() + dy * s - 0.5)), int(round(c.x() + dx * s - 0.5)), 3]

        assert alpha(0, -60) > 200 and alpha(-50, 30) > 200       # the disc
        assert alpha(719 - 733.5, 422 - 397) < 120                 # the tick's corner is a hole
        assert a[0, 0, 3] == 0 and a[-1, -1, 3] == 0               # nothing outside the disc
        bgr = a[int(c.y()) - int(radius * 0.6), int(c.x())]
        colour = QColor(theme.SLOT_COLORS[2])
        assert abs(int(bgr[2]) - colour.red()) < 20 and abs(int(bgr[1]) - colour.green()) < 20


def _corner(a, r):
    """The 18 px square around the place of the winner's badge: on a score card's lower right corner, its
    centre 6 px inside (since 2026-12-02; it sat inside the card, under the score, before)."""
    cx, cy = int(r.right()) - widgets.ScoreView.BADGE_IN, int(r.bottom()) - widgets.ScoreView.BADGE_IN
    return a[cy - 9:cy + 9, cx - 9:cx + 9]


OUTLINE_ONLY = 70      # px of a card's own colour in that square when only its 2 px outline runs through it


@pytest.mark.parametrize("best", [1, 2])
def test_winning_card_has_the_tick_badge_in_its_own_colour(qapp, rec, best):
    v = widgets.ScoreView()
    v.resize(420, 100)
    scores = {0: 70.0, 1: 80.0, 2: 75.0}
    scores[best] = 95.0
    v.set_result(score_result(scores, best))
    a = pixels(v)
    for k in range(3):
        corner = _corner(a, card_rect(v, k, 3))
        badge = near(corner, theme.SLOT_COLORS[k], 30).sum()
        if k == best:
            assert 150 <= badge <= 18 * 18, badge                   # a disc about 18 px across, on the corner
            assert near(corner[5:13, 5:13], theme.PANEL2, 12).sum() > 0   # the tick is a hole in it
        else:
            assert badge == 0, (k, badge)
    assert "Best" not in rec.strings()            # (the word left the card on 2026-12-02: one line, no second row)


def test_a_tie_for_first_place_shows_no_badge(qapp):
    v = widgets.ScoreView()
    v.resize(420, 100)
    v.set_result(score_result({0: 90.0, 1: 90.0, 2: 70.0}, 0))
    a = pixels(v)
    for k in range(3):
        assert near(_corner(a, card_rect(v, k, 3)), theme.SLOT_COLORS[k], 30).sum() <= OUTLINE_ONLY


# ------------------------------------------------------------------ 3: winner outlined in its own colour
@pytest.mark.parametrize("best", [0, 1, 2])
def test_winning_card_is_outlined_in_its_own_colour(qapp, rec, best):
    v = widgets.ScoreView()
    v.resize(420, 100)
    scores = {0: 70.0, 1: 80.0, 2: 75.0}
    scores[best] = 95.0
    v.set_result(score_result(scores, best))
    a = pixels(v)
    for k in range(3):
        r = card_rect(v, k, 3)
        edge = a[3:6, int(r.center().x()) - 10:int(r.center().x()) + 10]   # the card's top edge
        assert near(edge, theme.SLOT_COLORS[k], 40).any() == (k == best), k
        assert not near(edge, theme.ACCENT, 10).any() or theme.SLOT_COLORS[k] == theme.ACCENT
    number = [t for t in rec.texts if t[0] == "95"]                 # the score itself is plain text colour
    assert len(number) == 1 and number[0][1] == QColor(theme.TEXT).name().upper()


# ------------------------------------------------------------------ 4: the first info column is not squeezed
def test_first_column_text_uses_the_free_room_up_to_its_neighbour(qapp):
    t = table_980()
    gutter, cols = t.gutter, t.cols
    sym = [widgets._info_text_box(c, 0, 26) for c in cols]
    fm = QFontMetrics(t.font())
    folders = paint_cells(t, "Folder")
    names = paint_cells(t, "File name")
    # A's folder and name get more room than the box centred on A's column
    for cells in (folders, names):
        (_s0, r0), (_s1, r1), (_s2, r2) = cells
        assert r0.width() > sym[0].width() + 20, (r0, sym[0])
        assert r0.left() >= cols[0][0] - 0.5 and r0.left() >= gutter      # never under the property names
        assert r0.right() <= r1.left() and r1.right() <= r2.left()        # never on top of each other
        mid = (cols[0][2] + cols[1][2]) / 2
        assert r0.right() <= max(mid, sym[0].right()) + 0.5
    full = fm.horizontalAdvance(FOLDER)
    assert fm.horizontalAdvance(folders[0][0]) > sym[0].width()           # more of the path is readable
    assert fm.horizontalAdvance(folders[0][0]) <= full
    # a value that fits stays centred under its column
    for (s, r), col in zip(paint_cells(t, "Codec"), cols):
        assert s == "H.264 / AVC" and abs(r.center().x() - col[2]) <= 1


def test_text_that_fits_wide_stays_centred_and_columns_never_overlap(qapp):
    t = widgets.MetadataTable()
    t.resize(1480, 400)
    t.set_infos({0: info(r"C:\v\Master.mov", folder=r"C:\v"), 1: info(r"C:\v\Delivery.mkv", folder=r"C:\v")})
    t.grab()
    t.set_frames([(0, 696), (698, 1394)])
    for label in ("File name", "Folder", "Codec"):
        cells = paint_cells(t, label)
        for (_s, r), col in zip(cells, t.cols):
            assert abs(r.center().x() - col[2]) <= 1, (label, r, col)
        assert cells[0][1].right() <= cells[1][1].left()


def test_info_header_heading_uses_the_free_room_too(qapp, rec):
    t = table_980()
    hd = widgets.InfoHeader(t)
    hd.resize(980, widgets.INFO_HEAD)
    hd.grab()
    _KEEP.extend([t, hd])
    sym = widgets._info_text_box(t.cols[0], 0, 26)
    heads = [x for x in rec.texts if x[0] and x[0] not in ("A", "B", "C", "Property")]
    assert len(heads) == 3, [x[0] for x in heads]
    head, other = heads[0], heads[1]
    fm = QFontMetrics(head[3])
    disc = 18 + 7
    assert disc + fm.horizontalAdvance(head[0]) > sym.width() + 20    # wider than the centred box allowed
    assert head[2].left() - disc >= t.cols[0][0] - 0.5
    assert head[2].left() + fm.horizontalAdvance(head[0]) <= other[2].left() - disc
