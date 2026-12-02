"""The quality score panel after Ali's 2026-12-02 clean-up: explanations only as tooltips (20 plain words at
most, each saying which way is better), a verdict in words without numbers, "Compression artifacts" instead of
"Blocking", picture sizes by name (HD, 4K …), no long note under a clean result. Checked offscreen by the
strings the view draws; nothing here opens a window."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import re  # noqa: E402

import pytest  # noqa: E402
from PySide6.QtCore import QEvent, QPoint, QRect, QRectF  # noqa: E402
from PySide6.QtGui import QFont, QHelpEvent, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vidvsvid import quality, widgets  # noqa: E402

_KEEP = []


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


@pytest.fixture
def drawn(monkeypatch):
    """Every string widgets.py draws, with its rectangle."""
    texts = []

    class Recording(QPainter):
        def drawText(self, *a):
            s = next((x for x in a if isinstance(x, str)), None)
            rect = QRectF(a[0]) if a and isinstance(a[0], (QRectF, QRect)) else None
            texts.append((s, rect, QFont(self.font())))
            return super().drawText(*a)

    monkeypatch.setattr(widgets, "QPainter", Recording)
    return texts


def result(note="", slots=(0, 1)):
    rows = {"detail": {0: 0.8, 1: 1.0}, "block": {0: 0.2, 1: 0.05}, "band": {0: 0.05, 1: 0.02},
            "ring": {0: 0.7, 1: 0.03}, "noise": {0: 0.5, 1: 0.7}, "bpp": {0: 0.05, 1: 0.08},
            "res": {0: "Full HD", 1: "4K"}, "size": {0: (1916, 1036), 1: (3840, 1600)}}
    rows = {k: {s: v[s] for s in slots} for k, v in rows.items()}
    return {"slots": list(slots), "scores": {s: {"score": 76.0 if s == 0 else 99.0} for s in slots},
            "best": max(slots), "rows": rows, "verdict": "B looks much better than A: it is sharper.",
            "note": note}


def view(res, width=380):
    v = widgets.ScoreView()
    v.resize(width, 100)
    v.set_result(res)
    v.grab()
    _KEEP.append(v)
    return v


def row_y(v, key):
    top, bottom = next((t, b) for t, b, k in v._rows_at if k == key)
    return (top + bottom) / 2


# ------------------------------------------------------------------ 1-3: explanations are tooltips
def test_every_explanation_is_short_and_says_which_way_is_better():
    assert [k for k, _n, _t in widgets.ScoreView.ROWS] == ["detail", "block", "band", "ring", "noise", "bpp", "res"]
    for _key, name, tip in widgets.ScoreView.ROWS:
        words = tip.split()
        assert 8 <= len(words) <= 20, (name, len(words))
        assert re.search(r"\b(Higher|Lower)\b", tip), name
        assert not re.search(r"\d+\s*[×x]\s*\d+|σ|gradient|luma|macroblock", tip), name     # plain words


def test_the_explanations_are_not_drawn(qapp, drawn):
    v = view(result())
    shown = " ".join(s for s, _r, _f in drawn if s)
    for _key, name, tip in v.ROWS:
        assert tip.split()[0] + " " + tip.split()[1] not in shown, name
    for old in ("higher is better", "block edges", "smooth gradients", "hard edges", "shown, not scored",
                "per pixel per frame"):
        assert old not in shown


def test_each_row_has_its_explanation_as_tooltip(qapp, drawn):
    v = view(result())
    assert len(v._rows_at) == len(v.ROWS)
    for key, _name, tip in v.ROWS:
        got = v.tip_at(row_y(v, key))
        assert " ".join(got.split("\n\n")[0].split()) == tip, key
        assert max(len(line) for line in got.splitlines()) <= v.TIP_WRAP
    assert v.tip_at(10) is None and v.tip_at(v.height() - 1) is None       # the cards, the bottom edge
    assert widgets.ScoreView().tip_at(10) is None                          # no result yet


def test_picture_size_tooltip_gives_the_exact_sizes(qapp, drawn):
    v = view(result())
    tip = v.tip_at(row_y(v, "res"))
    assert "A:  1916 × 1036 pixels" in tip and "B:  3840 × 1600 pixels" in tip
    assert "pixels" not in v.tip_at(row_y(v, "detail"))


def test_hovering_a_row_shows_the_tooltip(qapp, drawn, monkeypatch):
    v = view(result())
    seen = []

    class Tips:
        @staticmethod
        def showText(pos, text, *_a):
            seen.append(text)

        @staticmethod
        def hideText():
            seen.append(None)

    monkeypatch.setattr(widgets, "QToolTip", Tips)
    at = QPoint(30, int(row_y(v, "block")))
    QApplication.sendEvent(v, QHelpEvent(QEvent.ToolTip, at, v.mapToGlobal(at)))
    assert seen and seen[-1] and seen[-1].startswith("Small squares")
    at = QPoint(30, 10)                                                    # over a score card: nothing
    QApplication.sendEvent(v, QHelpEvent(QEvent.ToolTip, at, v.mapToGlobal(at)))
    assert seen[-1] is None


# ------------------------------------------------------------------ 4: no long note under a clean result
def test_nothing_is_written_under_the_rows_of_a_clean_result(qapp, drawn):
    v = view(result(note=""))
    last_row = max(b for _t, b, _k in v._rows_at)
    assert v.height() - last_row <= 6
    assert not [s for s, r, _f in drawn if s and r is not None and r.top() >= last_row]
    assert not [s for s, _r, _f in drawn if s and ("Measured" in s or "relative" in s)]


def test_what_went_wrong_is_still_said_under_the_rows(qapp, drawn):
    v = view(result(note="A: data ends at 00:01:20:00 of 00:01:40:00 (unfinished file)"))
    last_row = max(b for _t, b, _k in v._rows_at)
    under = " ".join(s for s, r, _f in drawn if s and r is not None and r.top() >= last_row)
    assert under == "A: data ends at 00:01:20:00 of 00:01:40:00 (unfinished file)"


# ------------------------------------------------------------------ 7: the verdict in words
def scores(points, rel=None, parts=None):
    rel = rel or {s: 1.0 for s in points}
    parts = parts or {}
    return {s: {"score": p, "detail_rel": rel[s],
                "parts": {"detail": 0.0, "block": 0.0, "band": 0.0, "ring": 0.0, **parts.get(s, {})}}
            for s, p in points.items()}


NAMES = {0: "A", 1: "B", 2: "C"}
QUIET = {0: {"noise": 0.1}, 1: {"noise": 0.1}, 2: {"noise": 0.1}}


@pytest.mark.parametrize("points, rel, parts, noise, want", [
    ({0: 80.0, 1: 81.0}, None, None, None, "B and A look about the same."),
    ({0: 80.0, 1: 84.0}, None, None, None, "B looks slightly better than A."),
    ({0: 80.0, 1: 90.0}, {0: 0.8, 1: 1.0}, None, None, "B looks clearly better than A: it is sharper."),
    ({0: 60.0, 1: 90.0}, {0: 0.8, 1: 1.0}, {0: {"block": 9.0, "band": 4.0}}, None,
     "B looks much better than A: it is sharper, with fewer compression artifacts and less banding."),
    ({0: 60.0, 1: 90.0}, None, {0: {"block": 9.0, "band": 4.0, "ring": 3.0}}, None,
     "B looks much better than A: it has fewer compression artifacts, less banding and less ringing."),
    ({0: 80.0, 1: 90.0}, {0: 0.8, 1: 1.0}, {1: {"band": 4.0}}, None,
     "B looks clearly better than A: it is sharper. It does have more banding."),
    ({0: 80.0, 1: 90.0}, {0: 0.8, 1: 1.0}, None, {0: 2.0, 1: 0.5},
     "B looks clearly better than A: it is sharper. A is grainier."),
    ({0: 80.0, 1: 90.0, 2: 50.0}, {0: 0.8, 1: 1.0, 2: 0.5}, None, None,
     "B looks clearly better than A: it is sharper. C comes last."),
    ({0: 89.0, 1: 90.0, 2: 50.0}, None, None, None, "B and A look about the same. C comes last."),
    ({0: 89.0, 1: 90.0, 2: 88.5}, None, None, None, "B, A and C look about the same."),
])
def test_verdict_wording(points, rel, parts, noise, want):
    pooled = {s: {"noise": (noise or {}).get(s, 0.1)} for s in points}
    got = quality.verdict(pooled, scores(points, rel, parts), NAMES)
    assert got == want
    assert not re.search(r"\d", got)                                       # words only


def test_verdict_never_says_blocking_or_ranking():
    got = quality.verdict(QUIET, scores({0: 60.0, 1: 90.0, 2: 70.0}, None, {0: {"block": 9.0}, 2: {"block": 9.0}}),
                          NAMES)
    assert "blocking" not in got.lower() and "Ranking" not in got and "›" not in got


# ------------------------------------------------------------------ 8: the row is called Compression artifacts
def test_blocking_is_called_compression_artifacts(qapp, drawn):
    view(result(), width=520)
    shown = " ".join(s for s, _r, _f in drawn if s)                        # (a long name may wrap)
    assert "Compression artifacts" in shown and "locking" not in shown


# ------------------------------------------------------------------ 11: picture sizes by name
@pytest.mark.parametrize("w, h, name", [
    (720, 480, "SD"), (720, 576, "SD"), (1024, 576, "SD"), (640, 480, "SD"),
    (1280, 720, "HD"), (1280, 536, "HD"), (960, 720, "HD"), (1600, 900, "HD"),
    (1920, 1080, "Full HD"), (1920, 804, "Full HD"), (1916, 1036, "Full HD"), (1440, 1080, "Full HD"),
    (1080, 1920, "Full HD"), (1920, 1088, "Full HD"),
    (2048, 1080, "2K"), (2048, 858, "2K"), (2560, 1440, "2K"),
    (3840, 2160, "4K"), (4096, 2160, "4K"), (3840, 1600, "4K"), (3832, 1592, "4K"), (2880, 2160, "4K"),
    (5120, 2880, "5K"), (6144, 3456, "6K"), (7680, 4320, "8K"), (8192, 4320, "8K"),
    (0, 0, "—"),
])
def test_size_name(w, h, name):
    assert quality.size_name(w, h) == name


def test_the_size_row_shows_names_not_pixels(qapp, drawn):
    view(result())
    shown = [s for s, _r, _f in drawn if s]
    assert "Full HD" in shown and "4K" in shown
    assert not [s for s in shown if "×" in s]


# ------------------------------------------------------------------ the score job itself, on real files
def test_a_clean_score_has_no_note_words_only_and_named_sizes(qapp, job, ffmpeg, ffprobe, media):
    from vidvsvid import window
    sizes = {0: (1280, 720), 1: (1280, 720), 2: (640, 360)}
    plan = {i: {"path": str(media / name), "off": 0.0, "fps": 25.0, "crop": None, "size": sizes[i], "dur": 6.0,
                "packets": None, "gpu": False} for i, name in enumerate(("good.mp4", "bad.mp4", "small.mp4"))}
    assert window.SCORE_POINTS == 24 and not hasattr(window, "SCORE_SAMPLES")      # one value, no list
    res = window.MainWindow._score_work(job, ffmpeg, ffprobe, plan, NAMES, 6, 25.0)
    assert res["note"] == ""                                               # nothing went wrong: nothing to say
    assert "frames per version at 6 points" in res["measured"]             # how it was measured: for the log
    assert res["rows"]["res"] == {0: "HD", 1: "HD", 2: "SD"} and res["rows"]["size"] == sizes
    assert res["best"] == 0 and res["verdict"].startswith("A looks ") and not re.search(r"\d", res["verdict"])
    one = window.MainWindow._score_work(job, ffmpeg, ffprobe, {0: plan[0]}, NAMES, 3, 25.0)
    assert one["verdict"] == "Open another version to see which one looks better."
