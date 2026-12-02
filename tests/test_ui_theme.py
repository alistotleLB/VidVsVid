"""The global style sheet: arrow and tick images, outline tokens, focus outlines, plain scrollbar tracks."""
import os
import re

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QCheckBox, QComboBox, QSpinBox  # noqa: E402

from vidvsvid import theme  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def folder(app, tmp_path):
    out = theme.write_assets(str(tmp_path / "theme assets"))   # a space, like a real user folder
    assert out
    return out


def _lum(hex_colour):
    def ch(v):
        v /= 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def _contrast(a, b):
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def test_assets_written_at_both_scales(folder):
    for name, (w, h) in ((theme.ARROW_FILE, (8, 5)), (theme.TICK_FILE, (12, 12))):
        base, ext = os.path.splitext(name)
        one = QImage(os.path.join(folder, name))
        two = QImage(os.path.join(folder, f"{base}@2x{ext}"))
        assert (one.width(), one.height()) == (w, h)
        assert (two.width(), two.height()) == (2 * w, 2 * h)


def test_default_asset_folder_is_per_version(app):
    out = theme.write_assets()
    assert out and os.path.isdir(out)
    assert "VidVsVid-theme-" in os.path.basename(out)


def test_write_failure_falls_back(app, tmp_path):
    blocker = tmp_path / "not a folder"
    blocker.write_text("x")
    assert theme.write_assets(str(blocker)) is None
    assert theme.build_qss(None) == theme.QSS
    assert "down-arrow" not in theme.QSS


def test_sheet_references_existing_images(folder):
    qss = theme.build_qss(folder)
    urls = re.findall(r'url\("([^"]+)"\)', qss)
    assert len(urls) == 2
    for u in urls:
        assert "\\" not in u and os.path.isfile(u)
    assert re.search(r"QComboBox::down-arrow \{[^}]*image: url\(\"[^\"]*arrow-down\.png\"\)", qss)
    assert re.search(r"QCheckBox::indicator:checked \{[^}]*image: url\(\"[^\"]*tick\.png\"\)", qss)


def test_tokens():
    assert theme.EDGE == "#6B778A" and theme.TRACK == "#5E6A7D" and theme.BORDER == "#262D39"
    assert _contrast(theme.EDGE, "#151920") >= 3.0
    assert _contrast(theme.EDGE, "#1B2029") >= 3.0
    assert _contrast(theme.TRACK, "#151920") >= 3.0


def test_rules_present():
    q = theme.QSS
    for sel in ("QLineEdit {", "QSpinBox, QDoubleSpinBox {", "QComboBox {", "QCheckBox::indicator {"):
        rule = q.split(sel, 1)[1].split("}", 1)[0]
        assert f"border: 1px solid {theme.EDGE}" in rule, sel
    assert re.search(r"QSlider::groove:horizontal \{[^}]*background: " + theme.TRACK, q)
    assert re.search(r"QProgressBar \{[^}]*background: " + theme.TRACK, q)
    assert re.search(r"QPushButton, QToolButton \{[^}]*border: 1px solid " + theme.BORDER, q)
    for sel in ("QPushButton:focus, QToolButton:focus", "QComboBox:focus", "QLineEdit:focus",
                "QSpinBox:focus, QDoubleSpinBox:focus"):
        assert re.search(re.escape(sel) + r" \{[^}]*border: 2px solid " + theme.ACCENT, q), sel
    assert f"QCheckBox::indicator:focus {{ border-color: {theme.ACCENT}; }}" in q
    assert f"QSlider::handle:horizontal:focus {{ background: {theme.ACCENT}; }}" in q
    assert f"QListWidget#nav::item:focus {{ border: 1px solid {theme.ACCENT};" in q
    assert f"QPushButton:checked, QToolButton:checked {{ background: #263554; border-color: {theme.ACCENT}; }}" in q
    for part in ("add-page:vertical", "sub-page:vertical", "add-page:horizontal", "sub-page:horizontal"):
        assert f"QScrollBar::{part}" in q
    assert "{ background: none; }" in q
    assert "font-size: 12px" in q and "font-size: 13px" in q and "font-size: 17px" in q


def test_focus_keeps_size():
    q = theme.QSS
    # 1 px border + padding == 2 px border + padding - 1 on each side
    pairs = [("QComboBox {", "QComboBox:focus {", "4px 8px", "3px 7px"),
             ("QLineEdit {", "QLineEdit:focus {", "4px 8px", "3px 7px"),
             ("QSpinBox, QDoubleSpinBox {", "QSpinBox:focus, QDoubleSpinBox:focus {", "3px 6px", "2px 5px"),
             ("QPushButton, QToolButton {", "QPushButton:focus, QToolButton:focus {", "5px 10px", "4px 9px")]
    for base, focus, p1, p2 in pairs:
        assert f"padding: {p1}" in q.split(base, 1)[1].split("}", 1)[0]
        assert f"padding: {p2}" in q.split(focus, 1)[1].split("}", 1)[0]


def test_qt_accepts_sheet(app, folder):
    app.setStyleSheet(theme.build_qss(folder))
    try:
        widgets = [QComboBox(), QCheckBox("Tick"), QSpinBox()]
        widgets[0].addItems(["One", "Two"])
        widgets[1].setChecked(True)
        for w in widgets:
            w.ensurePolished()
            w.style().polish(w)
            assert not w.grab().isNull()
            w.deleteLater()
    finally:
        app.setStyleSheet("")
