"""Design fixes from UI-AUDIT.md (findings 1, 6, 12, 13, 19, 20, 21, 23) in the hand-drawn widgets. Checked
offscreen: by the strings, fonts and colours each view draws (a recording painter) and by the pixels of
widget.grab(). Nothing here opens a window."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import numpy as np  # noqa: E402
import pytest  # noqa: E402
from PySide6.QtCore import QRect, QRectF, QSize  # noqa: E402
from PySide6.QtGui import QColor, QFont, QFontMetrics, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication, QPushButton  # noqa: E402

from vidvsvid import theme, util, widgets  # noqa: E402
from vidvsvid.metadata import VideoInfo  # noqa: E402
from vidvsvid.util import fmt_duration, fmt_tc  # noqa: E402

_KEEP = []
SIZES = {12, 13, 15, 17, 30}


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


class _Rec:
    def __init__(self):
        self.texts = []          # (text, pen colour, rect or None, font)
        self.opacity = []

    def find(self, needle):
        return [t for t in self.texts if t[0] and needle in t[0]]

    def strings(self):
        return [t[0] for t in self.texts if t[0]]


@pytest.fixture
def rec(monkeypatch):
    """Every QPainter that widgets.py creates records what it writes, in which colour and font."""
    r = _Rec()

    class Recording(QPainter):
        def drawText(self, *a):
            s = next((x for x in a if isinstance(x, str)), None)
            rect = QRectF(a[0]) if a and isinstance(a[0], (QRectF, QRect)) else None
            r.texts.append((s, self.pen().color().name().upper(), rect, QFont(self.font())))
            return super().drawText(*a)

        def setOpacity(self, o):
            r.opacity.append(o)
            return super().setOpacity(o)

    monkeypatch.setattr(widgets, "QPainter", Recording)
    return r


def px(f):
    return f.pixelSize() if f.pixelSize() > 0 else round(f.pointSizeF() * 96 / 72)


def pixels(widget):
    img = widget.grab().toImage().convertToFormat(QImage.Format_RGB32)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return a[:, :img.width(), [2, 1, 0]].astype(int)        # RGB


def near(arr, colour, tol=28):
    c = QColor(colour)
    return (np.abs(arr - np.array([c.red(), c.green(), c.blue()])) <= tol).all(axis=-1)


def icon_alpha(kind):
    img = widgets.make_icon(kind).pixmap(QSize(22, 22), 2.0).toImage().convertToFormat(QImage.Format_ARGB32)
    a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)
    return a[:, :img.width()].copy()                         # BGRA, 44 x 44 (2x pixels)


def score_result(slots=(0, 1), block=0.2, band=0.05, ring=0.7, note=None):
    rows = {"detail": {0: 0.8, 1: 1.0}, "block": {0: block, 1: 0.05}, "band": {0: band, 1: 0.02},
            "ring": {0: ring, 1: 0.03}, "noise": {0: 0.5, 1: 0.7}, "bpp": {0: 0.05, 1: 0.08},
            "res": {0: "Full HD", 1: "Full HD"}, "size": {0: (1920, 1080), 1: (1916, 1036)}}
    rows = {k: {s: v[s] for s in slots} for k, v in rows.items()}
    return {"slots": list(slots), "scores": {s: {"score": 76.0 if s == 0 else 99.0} for s in slots},
            "best": max(slots), "rows": rows,
            "verdict": "B looks much better than A: it is sharper, with fewer compression artifacts.",
            "note": note if note is not None else "A: data ends at 00:01:20:00 of 00:01:40:00 (unfinished file)"}


def metrics():
    return {"psnr": 38.2, "ssim": 0.975, "mean_abs": 2.1, "detail_pct": 96.0, "noise": 0.8, "noise_ref": 0.9,
            "max_abs": 51.5, "pct_diff": 99.3, "pct_gt2": 73.6, "pct_gt8": 4.88}


NOTE = ("Computed on the decoded frame converted to RGB at 16-bit precision (HDR is tone-mapped to SDR first). "
        "PSNR above ~40 dB and SSIM above ~0.98 are usually visually transparent. Fine detail below 100 % means "
        "softer than the reference, above 100 % sharper or noisier.  (frame at 00:00:12:03)")


# ------------------------------------------------------------------ A: score view
def test_score_hint_is_hidden_while_a_score_runs(qapp, rec):
    v = widgets.ScoreView()
    v.resize(380, 120)
    v.grab()
    assert rec.find("Score videos")
    rec.texts.clear()
    v.set_running(True)
    v.grab()
    assert not rec.find("Score videos")
    v.set_running(False)
    v.grab()
    assert rec.find("Score videos")


def test_score_cards_show_the_letter_and_the_score_only(qapp, rec):
    """Ali, 2026-12-02: no file name and no "of 100" in the score cards (the 2026-12-01 audit had added the
    names; the chips above the picture carry them)."""
    v = widgets.ScoreView()
    v.resize(380, 100)
    v.set_result(score_result())
    v.grab()
    in_cards = [t for t in rec.texts if t[0] and t[2] is not None and t[2].top() < 4 + v.CARD_H]
    assert sorted(t[0] for t in in_cards) == ["76", "99", "A", "B"], in_cards
    assert not rec.find("of 100") and not rec.find("Best") and not hasattr(v, "set_names")


@pytest.fixture
def segoe(qapp):
    """The offscreen platform has no fonts (every letter is a box), so widths only mean something in the app's
    own font. Loaded for one test and taken away again, so no other test's measurements change."""
    from PySide6.QtGui import QFontDatabase
    folder = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
    ids = [QFontDatabase.addApplicationFont(os.path.join(folder, f)) for f in ("segoeui.ttf", "seguisb.ttf")]
    ok = min(ids) >= 0
    yield ok
    for i in ids:
        if i >= 0:
            QFontDatabase.removeApplicationFont(i)


def test_score_cards_are_one_centred_line_with_a_big_number(qapp, rec, segoe):
    """Ali, 2026-12-02: "minimize empty space and alignment, you can use bigger numbers". The letter's disc and
    the score sit side by side in the middle of the card; the digits are centred on their own height."""
    assert widgets.FS_NUMBER == 30 and widgets.ScoreView.CARD_H == 52
    if not segoe:
        pytest.skip("Segoe UI is not installed: widths cannot be measured")
    # 314 px: the view in the side panel of the smallest window (900 px), three videos, the widest score (100)
    for width, slots in ((380, (0, 1)), (460, (0, 1, 2)), (314, (0, 1, 2))):
        rec.texts.clear()
        v = widgets.ScoreView()
        v.setFont(QFont("Segoe UI"))
        v.resize(width, 100)
        res = score_result()
        if len(slots) == 3:
            for row in res["rows"].values():
                row[2] = row[1]
            res["slots"], res["scores"][2] = [0, 1, 2], {"score": 100.0}
            res["best"] = 2
        v.set_result(res)
        v.grab()
        n = len(slots)
        tw = (width - 8 - 8 * (n - 1)) / n
        for k, s in enumerate(slots):
            card = QRectF(4 + k * (tw + 8), 4, tw, v.CARD_H)
            letter = next(t for t in rec.texts if t[0] == theme.SLOT_NAMES[s] and t[2] is not None
                          and card.contains(t[2].center()))
            number = next(t for t in rec.texts if t[0] and t[0].isdigit() and t[2] is not None
                          and card.contains(t[2].center()))
            fm = QFontMetrics(number[3])
            assert px(number[3]) == 30 and number[3].weight() == QFont.DemiBold
            assert abs(letter[2].center().y() - card.center().y()) < 0.6                  # the disc: mid-height
            digits_mid = number[2].top() + fm.ascent() - fm.capHeight() / 2
            assert abs(digits_mid - card.center().y()) < 0.6                              # the digits too
            left, right = letter[2].left(), number[2].left() + fm.horizontalAdvance(number[0])
            assert abs((left + right) / 2 - card.center().x()) < 1.0                      # the pair: centred
            assert left >= card.left() + 5 and right <= card.right() - 5                  # and inside the card
            assert 6 <= number[2].left() - letter[2].right() <= 10                        # side by side


def test_verdict_is_big_and_sits_under_the_cards(qapp, rec):
    v = widgets.ScoreView()
    v.resize(380, 100)
    v.set_result(score_result())
    v.grab()
    verdict = score_result()["verdict"]
    lines = [t for t in rec.texts if t[0] and px(t[3]) == 15]
    assert " ".join(t[0] for t in lines) == verdict             # the whole verdict, wrapped to the width
    for _s, colour, _r, f in lines:
        assert px(f) == 15 and f.weight() == QFont.DemiBold and colour == theme.TEXT.upper()
    assert lines[0][2].top() == 4 + v.CARD_H + 10
    first_row = rec.find("Sharpness")[0][2]
    assert first_row.top() == lines[-1][2].bottom() + 10


def test_score_view_height_fits_its_content(qapp):
    v = widgets.ScoreView()
    v.resize(380, 100)
    v.set_result(score_result())
    a = pixels(v)
    bg = a[-1, 0]
    ink = np.where((np.abs(a - bg) > 30).any(axis=-1).any(axis=1))[0]
    assert v.height() - (ink[-1] + 1) <= 10, (v.height(), ink[-1])
    assert ink[-1] < v.height() - 1                             # the last note line is not cut off


def test_every_bar_is_in_its_videos_colour(qapp, rec):
    """Ali, 2026-12-02: "some are color coded, some are just gray". One rule now: a bar's colour says which
    video, its length how much (the 2026-12-01 audit had made the problem rows grey, red when strong)."""
    v = widgets.ScoreView()
    v.resize(380, 100)
    v.set_result(score_result(slots=(0,), block=0.45, band=0.2, ring=0.7))
    a = pixels(v)
    assert {"visible", "slight", "strong"} <= set(rec.strings())
    assert not near(a, theme.DIFF_COLOR, 40).any()                 # no red, however strong
    assert not near(a, theme.SLOT_COLORS[1]).any() and not near(a, theme.SLOT_COLORS[2]).any()
    for key in ("detail", "block", "band", "ring", "noise", "bpp"):
        top, bottom = next((t, b) for t, b, k in v._rows_at if k == key)
        row = a[int(top):int(bottom), 150:]                        # right of the row's name
        assert near(row, theme.SLOT_COLORS[0], 12).any(), key      # the bar, in A's colour
        assert not near(row, theme.MUTED, 12).any(), key           # and no grey bar
    v.set_result(score_result())                                   # two videos: each column in its own colour
    a = pixels(v)
    top, bottom = next((t, b) for t, b, k in v._rows_at if k == "ring")
    assert near(a[int(top):int(bottom)], theme.SLOT_COLORS[0], 12).any()
    assert near(a[int(top):int(bottom)], theme.SLOT_COLORS[1], 12).any()


def test_no_row_carries_a_tick(qapp, rec):
    """Ali, 2026-12-02: the ticks in the rows are gone (one of two equal results was ticked, the other not)."""
    v = widgets.ScoreView()
    v.resize(520, 100)
    res = score_result()
    res["rows"]["band"] = {0: 0.9, 1: 0.9}
    v.set_result(res)
    v.grab()
    assert not [s for s in rec.strings() if "✓" in s]
    assert {"100 %", "80 %", "strong", "none"} <= set(rec.strings())


# ------------------------------------------------------------------ B: measure this frame
def test_metrics_heading_names_the_frame_and_the_area(qapp, rec):
    v = widgets.MetricsView()
    v.resize(560, 100)
    v.set_results(0, {1: metrics()}, NOTE, None, frame="00:00:12:03")
    assert v.heading(1) == "B vs A · frame 00:00:12:03 · whole picture"
    v.grab()
    assert rec.find("frame 00:00:12:03 · whole picture")
    v.set_results(0, {1: metrics()}, NOTE, "region 640×360", frame="00:00:12:03")
    assert v.heading(1) == "B vs A · frame 00:00:12:03 · region"
    v.set_results(0, {1: metrics()}, NOTE, None)              # old call: still works
    assert v.heading(1) == "B vs A · whole picture"


def test_metrics_wording(qapp, rec):
    v = widgets.MetricsView()
    v.resize(420, 100)
    v.set_results(0, {1: metrics()}, NOTE)
    v.grab()
    s = rec.strings()
    assert "Average difference" in s and "96% of reference" in s
    assert ("Largest difference 51.5 · Pixels that differ 99.3 % · by more than 2: 73.6 % · by more than 8: 4.88 %"
            in s)
    assert not any("|Δ|" in t or "of ref" == t[-6:] for t in s)


def test_metrics_busy_and_stale(qapp, rec):
    v = widgets.MetricsView()
    v.resize(420, 100)
    v.set_results(0, {1: metrics()}, NOTE, frame="00:00:12:03")
    v.set_busy("Measuring…")
    v.grab()
    assert "Measuring…" in rec.strings() and "PSNR" not in rec.strings()
    assert v.height() < 120
    v.set_busy(None)
    rec.texts.clear()
    v.set_stale("Measured at 00:00:12:03. Press M to measure this frame.")
    v.grab()
    assert 0.5 in rec.opacity and "PSNR" in rec.strings()
    stale = rec.find("Press M to measure")[0]
    card_bottom = max(t[2].bottom() for t in rec.texts if t[0] and t[0].startswith("Largest"))
    assert stale[2].top() > card_bottom and stale[1] == theme.TEXT.upper()
    v.set_stale(None)
    rec.texts.clear()
    rec.opacity.clear()
    v.grab()
    assert not rec.find("Press M") and 0.5 not in rec.opacity


def test_metrics_note_is_never_cut_off(qapp, rec):
    from PySide6.QtGui import QFontMetrics
    v = widgets.MetricsView()
    for width in (360, 420, 600):
        rec.texts.clear()
        v.resize(width, 100)
        v.set_results(0, {1: metrics(), 2: metrics()}, NOTE, frame="00:00:12:03")
        v.grab()
        note = rec.find("(frame at 00:00:12:03)")[0]
        need = QFontMetrics(note[3]).boundingRect(note[2].toRect(), int(widgets.Qt.TextWordWrap), NOTE).height()
        assert note[2].height() >= need and note[2].top() + need <= v.height(), width


def test_quality_ramp_is_neutral_to_accent(qapp):
    assert widgets._quality_color(0).name().upper() == theme.MUTED.upper()
    assert widgets._quality_color(1).name().upper() == theme.ACCENT.upper()
    for k in range(11):
        c = widgets._quality_color(k / 10)
        assert c.red() <= 140 and c.blue() >= 160                # never amber, green or red


# ------------------------------------------------------------------ C: info table
def info(path, **video):
    rows = {"Codec": "H.264 / AVC", "Resolution": "1920 × 1080", "Frame rate": "24 fps"}
    rows.update(video)
    return VideoInfo(path=path, source="ffprobe",
                     sections=[("General", [("File name", os.path.basename(path))]), ("Video", list(rows.items()))])


def test_differing_rows_are_marked_by_more_than_colour(qapp):
    t = widgets.MetadataTable()
    t.resize(1000, 300)
    t.set_infos({0: info(r"C:\v\Master.mov", Codec="H.265 / HEVC"), 1: info(r"C:\v\Delivery.mkv")})
    codec = next(r for r in range(t.rowCount()) if t.item(r, 0).text() == "Codec")
    same = next(r for r in range(t.rowCount()) if t.item(r, 0).text() == "Resolution")
    assert [t.item(codec, c).text() for c in (0, 1, 2)] == ["Codec", "H.265 / HEVC", "H.264 / AVC"]
    assert t.item(codec, 0).font().weight() == QFont.DemiBold
    assert t.item(same, 0).font().weight() != QFont.DemiBold
    assert t.item(codec, 1).background().color().alpha() == 46
    a = pixels(t)
    yc = t.rowViewportPosition(codec) + t.rowHeight(codec) // 2
    ys = t.rowViewportPosition(same) + t.rowHeight(same) // 2
    assert near(a[yc, 0:3], theme.DIFF_COLOR, 6).all()
    assert not near(a[ys, 0:3], theme.DIFF_COLOR, 60).any()
    assert not near(a[yc, 4:6], theme.DIFF_COLOR, 6).any()     # 3 px, not more
    t.deleteLater()


# ------------------------------------------------------------------ D: timecode
def test_timeline_bubble_uses_timecode_with_a_frame_rate(qapp, rec):
    tl = widgets.Timeline()
    tl.resize(400, 34)
    tl.set_range(100.0)
    tl._hover = 200
    tl.grab()
    assert fmt_duration(tl._x_to_t(200)) in rec.strings()
    tl.set_fps(25)
    rec.texts.clear()
    tl.grab()
    assert fmt_tc(tl._x_to_t(200), 25) in rec.strings()


def bitrate(n=50):
    t = np.linspace(0, 2, n)
    return {0: {"t": t, "size": np.full(n, 40000), "key": np.zeros(n, dtype=bool)},
            1: {"t": t, "size": np.full(n, 60000), "key": np.zeros(n, dtype=bool)}}


def test_graph_hover_uses_timecode_with_a_frame_rate(qapp, rec):
    g = widgets.GraphStrip()
    g.resize(600, 110)
    g.set_bitrate(bitrate())
    g.set_time(0.0, 2.0)
    g._hover = 300
    g.grab()
    th = g._x_to_t(300)
    assert any(s.startswith(fmt_duration(th)) for s in rec.strings())
    g.set_fps(25)
    rec.texts.clear()
    g.grab()
    assert any(s.startswith(fmt_tc(th, 25)) for s in rec.strings())


def clip_results():
    t = np.linspace(0, 10, 250)
    vmaf = np.full(250, 95.0)
    vmaf[125] = 50.0
    return {1: {"t": t, "vmaf": vmaf, "psnr": np.full(250, 40.0), "ssim": np.full(250, 0.99),
                "summary": {"vmaf": {"mean": 94.8, "low1": 90.0, "min": 50.0}}}}


def test_worst_frame_button_uses_timecode(qapp):
    v = widgets.ClipQualityView()
    v.set_results(0, clip_results())
    btn = v.findChildren(QPushButton)[0]
    assert fmt_duration(float(clip_results()[1]["t"][125])) in btn.text()
    v.set_fps(25)                                            # after the results: the button follows
    tc = fmt_tc(float(clip_results()[1]["t"][125]), 25)
    assert tc in v.findChildren(QPushButton)[0].text()
    v.set_results(0, clip_results())
    assert tc in [b for b in v.findChildren(QPushButton) if b.parent() is not None][-1].text()


# ------------------------------------------------------------------ E: graph strip
def test_graph_scale_unit_line_letters_and_targets(qapp, rec):
    g = widgets.GraphStrip()
    g.resize(600, 110)
    g.set_bitrate(bitrate())
    g.set_time(0.0, 2.0)
    g.grab()
    assert "Mb/s" in rec.strings()
    letters = {(t[0], t[1]) for t in rec.texts if t[0] in ("A", "B")}
    assert ("A", theme.SLOT_COLORS[0].upper()) in letters and ("B", theme.SLOT_COLORS[1].upper()) in letters
    assert g._chip_rects and all(r.height() >= 24 for r in g._chip_rects.values())
    assert g._close_rect.width() >= 24 and g._close_rect.height() >= 24
    assert g._plot_rect().top() >= max(r.bottom() for r in g._chip_rects.values())
    assert g._plot_rect().bottom() <= g.height()


def test_graph_empty_text(qapp, rec):
    g = widgets.GraphStrip()
    g.resize(600, 110)
    g.grab()
    pro = " Run Analyze whole clip for VMAF, PSNR and SSIM." if util.PRO_TOOLS else ""   # a hidden Pro tool
    assert "Bit rate appears a few seconds after a video opens." + pro in rec.strings()


# ------------------------------------------------------------------ F: icons
def ink(a, x, y):
    """Any visible pixel around (x, y) in the icon's 22 px space."""
    return (a[2 * y - 1:2 * y + 2, 2 * x - 1:2 * x + 2, 3] > 60).any()


def test_difference_icon_is_a_delta_without_red_or_frame(qapp):
    a = icon_alpha("diff")
    b, g, r, al = (a[..., k].astype(int) for k in range(4))
    assert not ((al > 100) & (r > g + 60)).any()                # no red
    assert not ink(a, 4, 11) and ink(a, 11, 6)                  # no frame on the left, apex at the top


def test_wipe_direction_icons_are_two_headed_arrows(qapp):
    v, h, d = icon_alpha("wipe_v"), icon_alpha("wipe_h"), icon_alpha("wipe_d")
    assert ink(v, 7, 11) and ink(v, 15, 11) and not ink(v, 11, 5) and not ink(v, 4, 11)
    assert ink(h, 11, 7) and ink(h, 11, 15) and not ink(h, 5, 11) and not ink(h, 4, 11)
    assert ink(d, 11, 11) and ink(d, 8, 14) and not ink(d, 4, 11) and not ink(d, 15, 15)
    for a in (v, h, d):                                         # same pen as the other icons: no accent blue
        b, g, r, al = (a[..., k].astype(int) for k in range(4))
        assert not ((al > 100) & (b > r + 60)).any()


def test_loupe_icon_has_a_plus_in_the_lens(qapp):
    a = icon_alpha("loupe")
    assert ink(a, 9, 9)


# ------------------------------------------------------------------ G: slot chip
def test_slot_chip_close_button_and_tooltips(qapp):
    c = widgets.SlotChip(0)
    assert c.close_btn.minimumSize() == QSize(24, 24) and c.close_btn.maximumSize() == QSize(24, 24)
    assert c.close_btn.toolTip() == "Close video A"
    css = c.close_btn.styleSheet()
    hover = css[css.index(":hover"):]
    assert theme.TEXT.upper() in hover.upper() and theme.DIFF_COLOR.upper() not in css.upper()
    assert c.toolTip() == "Open video A"
    c.set_path(r"C:\v\Master.mov")
    assert c.toolTip() == "C:\\v\\Master.mov\nClick to open a different video as A"
    c.set_path(None)
    assert c.toolTip() == "Open video A"
    assert "font-weight:600" in c.badge.styleSheet().replace(" ", "")
    assert widgets.SlotChip(2).close_btn.toolTip() == "Close video C"


# ------------------------------------------------------------------ H: text sizes and weights
def test_every_drawn_text_uses_the_five_sizes_and_one_bold(qapp, rec):
    views = []
    s = widgets.ScoreView()
    s.resize(380, 100)
    s.set_result(score_result())
    e = widgets.ScoreView()
    e.resize(380, 100)
    m = widgets.MetricsView()
    m.resize(420, 100)
    m.set_results(0, {1: metrics()}, NOTE, frame="00:00:12:03")
    m.set_stale("Measured at 00:00:12:03. Press M to measure this frame.")
    me = widgets.MetricsView()
    me.resize(420, 100)
    g = widgets.GraphStrip()
    g.resize(600, 110)
    g.set_bitrate(bitrate())
    g.set_time(0.0, 2.0)
    g._hover = 300
    ge = widgets.GraphStrip()
    ge.resize(600, 110)
    tl = widgets.Timeline()
    tl.resize(400, 34)
    tl.set_range(100.0)
    tl._hover = 200
    sc = widgets.ScopesWidget()
    sc.resize(300, 300)
    t = widgets.MetadataTable()
    t.resize(1000, 300)
    t.set_infos({0: info(r"C:\v\Master.mov", Codec="H.265 / HEVC"), 1: info(r"C:\v\Delivery.mkv")})
    hd = widgets.InfoHeader(t)
    hd.resize(1000, widgets.INFO_HEAD)
    views += [s, e, m, me, g, ge, tl, sc, hd]
    for w in views:
        w.grab()
    widgets.make_icon("one")
    assert rec.texts
    for text, _c, _r, f in rec.texts:
        assert px(f) in SIZES, (text, px(f))
        assert f.weight() in (QFont.Normal, QFont.DemiBold), (text, f.weight())
    # the info table's section headings (painted from the items' own fonts)
    for r in range(t.rowCount()):
        f = t.item(r, 0).font()
        if t.columnSpan(r, 0) > 1:
            assert px(f) in SIZES and f.weight() == QFont.DemiBold
    # whole-clip cards: no 700-weight <b> in the title
    cq = widgets.ClipQualityView()
    cq.set_results(0, clip_results())
    from PySide6.QtWidgets import QLabel
    assert not any("<b>" in lab.text() for lab in cq.findChildren(QLabel))
