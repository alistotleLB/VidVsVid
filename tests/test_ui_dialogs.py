"""The UI audit's fixes to the small windows (2026-12-01, findings 16, 18, 19 and 24 of UI-AUDIT.md): Settings in
plain words with expert rows behind "Show advanced options", Settings usable from the keyboard, a dark title bar,
messages that show their kind, the keyboard shortcuts window and the update chip's colour. Offscreen only."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (QAbstractButton, QAbstractSlider, QAbstractSpinBox, QApplication,  # noqa: E402
                               QComboBox, QLabel, QLineEdit, QListWidget, QWidget)

from vidvsvid import about, util  # noqa: E402
from vidvsvid.settings_dialog import TONEMAPS, SettingsDialog  # noqa: E402

_KEEP = []


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


@pytest.fixture
def dlg(qapp):
    d = SettingsDialog()
    yield d
    d.close()
    d.deleteLater()


def items(combo):
    return [combo.itemText(i) for i in range(combo.count())]


def datas(combo):
    return [combo.itemData(i) for i in range(combo.count())]


def label_texts(w):
    return [lab.text() for lab in w.findChildren(QLabel)]


def pixel(widget, x, y):
    img = widget.grab().toImage()
    return QColor(img.pixel(x, y)).name().upper()


# ------------------------------------------------------------------ finding 16: wording
def test_settings_wording(dlg):
    assert dlg.windowTitle() == "Settings"
    assert items(dlg.hw_combo) == ["Graphics card – fastest", "Graphics card – compatible",
                                   "Off – use the processor (slowest)"]
    assert datas(dlg.hw_combo) == ["auto-safe", "auto-copy", "no"]
    assert items(dlg.vmaf_model) == ["Standard – HD screen", "4K TV", "Phone"]
    assert datas(dlg.vmaf_model) == ["standard", "4k", "phone"]
    tips = [dlg.vmaf_model.itemData(i, Qt.ToolTipRole) for i in range(3)]
    assert "vmaf_v0.6.1" in tips[0] and "vmaf_4k_v0.6.1" in tips[1] and "vmaf_v0.6.1" in tips[2]
    assert items(dlg.tm_combo) == [label for label, _v in TONEMAPS]     # plain names; saved by the engine word
    assert datas(dlg.tm_combo) == ["auto", "bt.2390", "spline", "hable", "reinhard", "mobius", "clip"]
    assert dlg.fast_scrub_chk.text() == "Quick preview while dragging the timeline"
    assert dlg.recent_limit.suffix() == " items"
    texts = label_texts(dlg)
    assert "Recent list length" in texts and "Remember" not in texts
    assert "Auto-align search range" in texts
    assert dlg.ffmpeg_edit.placeholderText() == dlg.ffprobe_edit.placeholderText() == "Automatic (leave empty)"
    words = " ".join(texts + [w.text() for w in dlg.findChildren(QAbstractButton)])
    assert "GPU" not in words and "CPU" not in words
    assert "“Graphics card – compatible”" in words          # the hint names the item it means


def test_settings_size(dlg):
    assert (dlg.width(), dlg.height()) == (780, 640)


# ------------------------------------------------------------------ finding 16: advanced
def test_advanced_rows_hidden_by_default_and_keep_their_values(dlg):
    adv = [dlg.cscale_combo, dlg.tm_combo, dlg.vmaf_model, dlg.gpu_decode_chk, dlg.gpu_decode_note]
    adv_labels = [lab for lab in dlg.findChildren(QLabel)
                  if lab.text() in ("Chroma upsampling", "HDR → SDR tone map", "VMAF model")]
    assert len(adv_labels) == 3
    assert not dlg.advanced_chk.isChecked() and dlg.advanced_chk.text() == "Show advanced options"
    assert all(w.isHidden() for w in adv + adv_labels)
    everyday = [dlg.hw_combo, dlg.fast_scrub_chk, dlg.default_audio, dlg.align_range, dlg.bars_auto]
    assert not any(w.isHidden() for w in everyday)
    dlg.cscale_combo.setCurrentIndex(2)
    dlg.tm_combo.setCurrentIndex(dlg.tm_combo.findData("hable"))
    dlg.vmaf_model.setCurrentIndex(1)
    dlg.gpu_decode_chk.setChecked(False)
    dlg.set_advanced(True)
    assert dlg.advanced_chk.isChecked()
    vmaf_row = [dlg.vmaf_model] + [lab for lab in adv_labels if lab.text() == "VMAF model"]
    shown = [w for w in adv + adv_labels if w not in vmaf_row]
    assert not any(w.isHidden() for w in shown)
    # VMAF model only serves the whole-clip analysis, a hidden Pro tool: it shows with Advanced only in Pro
    assert all(w.isHidden() != util.PRO_TOOLS for w in vmaf_row)
    assert (dlg.cscale_combo.currentIndex(), dlg.tm_combo.currentData(), dlg.vmaf_model.currentData(),
            dlg.gpu_decode_chk.isChecked()) == (2, "hable", "4k", False)
    dlg.advanced_chk.setChecked(False)                         # the footer box does the same
    assert all(w.isHidden() for w in adv + adv_labels)
    assert dlg.vmaf_model.currentData() == "4k"


# ------------------------------------------------------------------ finding 18: keyboard
def test_every_settings_control_takes_focus_in_order(dlg):
    kinds = (QComboBox, QAbstractButton, QAbstractSlider, QAbstractSpinBox, QLineEdit, QListWidget)
    controls = [w for w in dlg.findChildren(QWidget) if isinstance(w, kinds) and w.parent() is not None
                and not isinstance(w.parent(), QAbstractSpinBox) and type(w).__name__ not in ("QToolButton", "QScrollBar")]     # parts of a list or a text box
    assert controls
    for w in controls:
        assert w.focusPolicy() & Qt.TabFocus, f"{type(w).__name__} {getattr(w, 'text', lambda: '')()} skips Tab"
    order = [dlg.nav, dlg.shell_chk, dlg.recent_limit, dlg.clear_recent_btn, dlg.hw_combo, dlg.fast_scrub_chk,
             dlg.lighter_chk, dlg.cscale_combo, dlg.tm_combo, dlg.default_audio, dlg.default_volume,
             dlg.default_filter, dlg.bg_combo, dlg.loupe_mag, dlg.loupe_size, dlg.flicker_combo, dlg.align_range,
             dlg.vmaf_model, dlg.gpu_decode_chk, dlg.bars_auto, dlg.ffmpeg_edit, dlg.ffmpeg_browse,
             dlg.ffprobe_edit, dlg.ffprobe_browse, dlg.recheck_btn, dlg.advanced_chk, dlg.close_btn]
    seen, w = [], dlg.nav
    for _ in range(500):
        if w in order and w not in seen:
            seen.append(w)
        w = w.nextInFocusChain()
        if w is dlg.nav:
            break
    assert seen == order


def test_escape_closes_settings(dlg):
    dlg.show()
    assert dlg.isVisible()
    QTest.keyClick(dlg, Qt.Key_Escape)
    assert not dlg.isVisible()


# ------------------------------------------------------------------ finding 24: dark title bar
def test_dark_title_bar_never_raises(qapp):
    class Broken:
        def winId(self):
            raise RuntimeError("no window")

    w = QWidget()
    assert util.dark_title_bar(w) in (True, False)
    assert util.dark_title_bar(Broken()) is False
    assert util.dark_title_bar(None) is False
    w.deleteLater()


# ------------------------------------------------------------------ finding 24: messages show their kind
@pytest.mark.parametrize("kind, colour", [("error", "#FF5C7C"), ("warning", "#FDC53D"), ("info", None)])
def test_message_bar_shows_its_kind(qapp, kind, colour):
    d = about.MessageDialog(None, "Title", "Some text that is long enough to wrap onto a second line here.",
                            kind=kind)
    d.show()
    QApplication.processEvents()
    assert d.bar_color == colour
    left = pixel(d, 1, d.height() // 2)
    inside = pixel(d, 6, d.height() // 2)
    if colour:
        assert d.bar.width() == 3 and d.bar.height() == d.height()
        assert left == colour and inside == about.GROUND.upper()
    else:
        assert d.bar is None and left == about.GROUND.upper()
    d.close()
    d.deleteLater()


def test_messages_still_go_through_run(qapp, monkeypatch):
    seen = []
    monkeypatch.setattr(about, "run", lambda dlg: seen.append(dlg))
    about.message(None, "Could not save", "Disk full.", kind="error")
    assert isinstance(seen[0], about.MessageDialog) and seen[0].kind == "error"
    seen[0].deleteLater()


# ------------------------------------------------------------------ keyboard shortcuts window
GROUPS = [("Playback", [("Space", "Play or pause"), ("← / →", "One frame back / forward"), ("I / O", "Mark a range")]),
          ("Layout", [("F1–F5", "Change layout"), ("1, 2, 3", "Show one video")]),
          ("View", [("H", "Labels on the picture"), ("P", "Pixel values under the pointer"), ("T", "Auto flicker")])]


def test_shortcuts_dialog_shows_every_row(qapp, monkeypatch):
    seen = []
    monkeypatch.setattr(about, "run", lambda dlg: seen.append(dlg))
    about.shortcuts(None, GROUPS)
    d = seen[0]
    assert isinstance(d, about.ShortcutsDialog) and d.windowTitle() == "Keyboard shortcuts"
    shown = [(k.text(), t.text()) for k, t in d.rows]
    assert shown == [pair for _g, pairs in GROUPS for pair in pairs]
    texts = label_texts(d)
    assert all(title in texts for title, _p in GROUPS)
    close = [b for b in d.findChildren(QAbstractButton) if b.text() == "Close"]
    assert len(close) == 1 and close[0].isDefault()
    d.show()
    QApplication.processEvents()
    assert d.height() <= about.ShortcutsDialog.MAX_HEIGHT
    xs = sorted({k.mapTo(d, k.rect().topLeft()).x() for k, _t in d.rows})
    assert len(xs) == 2                                         # two columns of key / action pairs
    QTest.keyClick(d, Qt.Key_Escape)
    assert not d.isVisible()
    d.deleteLater()


def test_shortcuts_dialog_scrolls_when_long(qapp):
    many = [(f"Group {g}", [(f"Ctrl+{i}", f"Action number {i}") for i in range(12)]) for g in range(6)]
    d = about.ShortcutsDialog(None, many)
    d.show()
    QApplication.processEvents()
    assert len(d.rows) == 72
    assert d.height() <= about.ShortcutsDialog.MAX_HEIGHT
    assert d.scroll.verticalScrollBar().maximum() > 0
    d.close()
    d.deleteLater()


# ------------------------------------------------------------------ finding 19: the update chip
def test_update_chip_is_blue_with_dark_text(qapp):
    chip = about.update_chip()
    assert "#5B8CFF" in chip.styleSheet() and "#0E1014" in chip.styleSheet()
    chip.resize(140, 26)
    assert pixel(chip, 5, 13) == "#5B8CFF"
    assert about.AMBER in about.DIALOG_QSS                     # the band inside About keeps its amber
    chip.deleteLater()
