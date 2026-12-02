"""The info table under the videos (2026-12-01): where its columns go (widgets.info_columns) and what the table
holds. The real window, at three sizes, is checked in test_quiet_mode.py; the main window's side of it (hidden with
nothing open, folding away, the side panel's tabs) in test_audit_window.py."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from vidvsvid import widgets  # noqa: E402
from vidvsvid.metadata import VideoInfo  # noqa: E402

_KEEP = []


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


def centres(cols):
    return [c for _l, _r, c in cols]


def info(path, **video):
    rows = {"Codec": "H.264 / AVC", "Resolution": "1920 × 1080", "Frame rate": "24 fps"}
    rows.update(video)
    return VideoInfo(path=path, source="ffprobe",
                     sections=[("General", [("File name", os.path.basename(path)),
                                            ("Folder", "C:\\a very long folder name\\" * 12)]),
                               ("Video", list(rows.items()))])


def test_each_column_is_centred_under_its_picture():
    # two videos side by side in a 1480 px picture area, the slim "+" strip on the right
    gutter, cols = widgets.info_columns(1480, 2, [(0, 696), (698, 1394)], [140, 150])
    assert gutter == 150 and centres(cols) == [348, 1046]
    # three videos share the width
    _g, cols = widgets.info_columns(1480, 3, [(0, 492), (494, 986), (988, 1480)], [140, 150, 120])
    assert centres(cols) == [246, 740, 1234]


def test_one_very_long_value_does_not_pull_a_column_off_its_picture():
    _g, cols = widgets.info_columns(1480, 2, [(0, 696), (698, 1394)], [900, 100])
    assert centres(cols) == [348, 1046]


def test_first_column_moves_only_as_far_as_the_property_names_force_it():
    # a 980 px picture area with three videos: the property names cover the first 150 px of A's pane
    _g, cols = widgets.info_columns(980, 3, [(0, 325), (327, 652), (654, 980)], [137, 137, 137])
    lb, _rb, c = cols[0]
    assert lb == 160 and c == 160 + 137 / 2          # as near the pane's middle (162.5) as its widest value allows
    assert centres(cols)[1:] == [489.5, 817]         # B and C: exactly under their pictures


@pytest.mark.parametrize("width,frames", [(1480, [(0, 696), (698, 1394)]), (980, [(0, 446), (448, 894)]),
                                          (980, [(0, 325), (327, 652), (654, 980)]),
                                          (1470, [(0, 492), (494, 986), (988, 1480)])])
def test_values_stay_inside_their_own_pane_and_the_window(width, frames):
    gutter, cols = widgets.info_columns(width, len(frames), frames, [200] * len(frames))
    for (left, right), col in zip(frames, cols):
        box = widgets._info_text_box(col, 0, 26)
        assert max(left, gutter) <= box.left() and box.right() <= min(right, width), (col, box)
        assert box.width() >= widgets.INFO_MIN_COL
    assert all(a[1] <= b[0] for a, b in zip(cols, cols[1:]))      # no two columns overlap


def test_narrow_panes_and_other_layouts_share_the_width_evenly():
    # 540 px (the smallest window with the side panel open), three videos: no room under A beside the names
    gutter, cols = widgets.info_columns(540, 3, [(0, 178), (180, 358), (360, 540)], [100] * 3)
    each = (540 - gutter) / 3
    assert gutter == widgets.INFO_GUTTER_NARROW
    assert centres(cols) == [gutter + each * (k + 0.5) for k in range(3)]
    # stacked, wipe, difference, single: the pictures are not side by side
    gutter, cols = widgets.info_columns(1480, 2, None, [100, 100])
    assert centres(cols) == [150 + 1330 * 0.25, 150 + 1330 * 0.75]


def test_table_rows_columns_and_differences(qapp):
    t = widgets.MetadataTable()
    t.resize(1000, 300)
    a, b = info(r"C:\v\Master.mov", Codec="H.265 / HEVC"), info(r"C:\v\Delivery.mkv")
    t.set_infos({0: a, 1: b})
    assert t.slots == [0, 1] and t.names == {0: "Master.mov", 1: "Delivery.mkv"}
    assert t.diff_count == 1                                       # the codec; file names and folders never count
    assert t.columnCount() == 3 and t.horizontalHeader().isHidden()
    # one line per row, fixed heights: the panel's height follows from the number of rows
    heights = {t.rowHeight(r) for r in range(t.rowCount())}
    assert heights == {widgets.INFO_ROW, widgets.INFO_SECTION_ROW}
    assert t.content_height() == 2 * widgets.INFO_SECTION_ROW + 5 * widgets.INFO_ROW
    # section rows span the table (the CSV export relies on it), and the text of a cell is the plain value
    assert t.columnSpan(0, 0) == 3 and t.item(0, 0).text() == "GENERAL"
    codec = next(r for r in range(t.rowCount()) if t.item(r, 0).text() == "Codec")
    assert [t.item(codec, c).text() for c in (1, 2)] == ["H.265 / HEVC", "H.264 / AVC"]
    # a long folder path is shortened, it never decides where a column goes
    assert max(t._widest) < 200
    t.set_frames([(0, 499), (501, 1000)])
    assert len(t.cols) == 2 and t.cols[1][2] == 750.5              # B: under the middle of its picture
    t.set_infos({0: a, 1: b}, only_diff=True)
    assert [t.item(r, 0).text() for r in range(t.rowCount())] == ["VIDEO", "Codec"]
    t.set_infos({})
    assert t.slots == [] and t.cols == [] and "Open a video" in t.item(0, 0).text()
    t.deleteLater()
