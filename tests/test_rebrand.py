"""The new name (VidVsVid, 2026-12-02; VideoCompare before): what the app calls itself, and what must carry
over from the old name so an update loses nothing."""
import json
import os
import struct
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("VC_TEST_QUIET", "1")

from PySide6.QtCore import QObject, QSettings, Signal  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

from vidvsvid import session, util, winshell  # noqa: E402

_KEEP = []


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    _KEEP.append(app)
    return app


def test_the_app_is_called_vidvsvid():
    assert util.APP_NAME == "VidVsVid"
    assert util.APP_TAGLINE == "Video Quality Comparison"


def test_no_user_facing_text_still_says_the_old_name():
    """The old name may only appear where it is needed to read what older builds left behind."""
    allowed = {"util.py", "session.py", "winshell.py"}
    pkg = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "vidvsvid")
    found = []
    for name in sorted(os.listdir(pkg)):
        if name.endswith(".py") and name not in allowed:
            with open(os.path.join(pkg, name), encoding="utf-8") as f:
                if "videocompare" in f.read().lower():
                    found.append(name)
    assert found == []


def test_old_settings_carry_over_once(qapp, tmp_path, monkeypatch):
    """An update from VideoCompare keeps its settings (and so gets What's new, not the first-run tour)."""
    monkeypatch.setenv("VC_DATA_DIR", str(tmp_path))
    old = QSettings(str(tmp_path / "VideoCompare.ini"), QSettings.IniFormat)
    old.setValue("last_dir", "D:/films")
    old.setValue("last_run_version", "2.2.0")
    old.sync()
    s = util.make_settings()
    assert os.path.basename(s.fileName()) == "VidVsVid.ini"
    assert s.value("last_dir") == "D:/films" and s.value("last_run_version") == "2.2.0"
    assert (tmp_path / "VideoCompare.ini").is_file()            # the old file is left as it was
    # later starts keep the new file: the old one is not copied over it again
    s.setValue("last_dir", "E:/new")
    s.sync()
    assert util.make_settings().value("last_dir") == "E:/new"


def test_fresh_install_has_no_settings(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("VC_DATA_DIR", str(tmp_path))
    assert util.make_settings().allKeys() == []


def test_sessions_open_across_the_rename(tmp_path):
    """Older builds only open files marked VideoCompare, so that is still what is written; both are read."""
    p = tmp_path / "s.vcsession"
    session.save(str(p), {"files": []})
    assert json.loads(p.read_text(encoding="utf-8"))["app"] == "VideoCompare"
    assert session.load(str(p))["files"] == [None, None, None]
    for mark in ("VideoCompare", "VidVsVid"):
        p.write_text(json.dumps({"app": mark, "files": []}), encoding="utf-8")
        assert session.load(str(p))["version"] == 1
    p.write_text(json.dumps({"app": "SomethingElse", "files": []}), encoding="utf-8")
    with pytest.raises(ValueError, match="not a VidVsVid session file"):
        session.load(str(p))
    assert session.SESSION_FILTER.startswith("VidVsVid session (*.vcsession)")


def test_explorer_entry_knows_both_names():
    """The entry is written under the new name; the one from before the rename is read as ours and removed."""
    assert winshell._key(".mp4").endswith(r"\.mp4\shell\VidVsVid")
    assert winshell._key(".mp4", winshell.OLD_VERB).endswith(r"\.mp4\shell\VideoCompare")
    assert set(winshell.OUR_EXES) == {"vidvsvid.exe", "videocompare.exe"}


def test_icon_file_holds_every_size(qapp, tmp_path):
    """One .ico with each size drawn for that size (a single 256 px picture shrinks into a blur at 16 px)."""
    from vidvsvid import widgets
    out = tmp_path / "VidVsVid.ico"
    widgets.save_app_ico(str(out))
    raw = out.read_bytes()
    reserved, kind, count = struct.unpack_from("<HHH", raw, 0)
    assert (reserved, kind, count) == (0, 1, len(widgets.ICON_SIZES))
    sizes, end = [], 6 + 16 * count
    for k in range(count):
        w, h, _c, _r, _planes, bpp, length, offset = struct.unpack_from("<BBBBHHII", raw, 6 + 16 * k)
        assert w == h and bpp == 32 and offset == end
        sizes.append(w or 256)
        end += length
    assert tuple(sizes) == widgets.ICON_SIZES and end == len(raw)
    assert raw[end - length:end - length + 8] == b"\x89PNG\r\n\x1a\n"       # the 256 px one is a PNG


def test_icon_shows_the_logos_two_colours_at_every_size(qapp):
    """Grey on the left, yellow on the right, on the dark tile: at 16 px as much as at 256."""
    from PySide6.QtGui import QColor

    from vidvsvid import widgets
    grey, yellow = QColor(widgets.MARK_GREY), QColor(widgets.MARK_YELLOW)

    def near(c, ref):
        return abs(c.red() - ref.red()) + abs(c.green() - ref.green()) + abs(c.blue() - ref.blue()) < 40

    for size in widgets.ICON_SIZES:
        img = widgets.make_app_icon_image(size)
        y = int(size * 0.36)                                   # above the play arrows and the badge
        left = img.pixelColor(int(size * 0.17), y)
        right = img.pixelColor(int(size * 0.62), y)
        assert near(left, grey), (size, left.name())
        assert near(right, yellow), (size, right.name())
        assert img.pixelColor(size // 2, 1).alpha() > 200 or size >= 48      # the tile reaches the edge when small


def test_about_opens_with_the_logo(qapp):
    """Mark, name and tagline as the artwork stacks them; the name is the artwork's lettering, not typed text."""
    from vidvsvid import about

    class Checker(QObject):
        changed = Signal(dict)
        state = {"status": "idle"}

        def check(self):
            pass

    d = about.AboutDialog(None, Checker())
    assert d.windowTitle() == "About VidVsVid"
    labels = d.findChildren(QLabel)
    names = [w.accessibleName() for w in labels]
    assert "VidVsVid logo" in names and "VidVsVid" in names
    assert "Video Quality Comparison" in [w.text() for w in labels]
    name = next(w for w in labels if w.accessibleName() == "VidVsVid")
    assert os.path.isfile(about.WORDMARK_FILE) and not name.pixmap().isNull()
    mark = next(w for w in labels if w.accessibleName() == "VidVsVid logo")
    assert name.width() == about.LOGO_NAME_W
    assert abs(name.width() / mark.width() - 1.215) < 0.03          # the artwork's own proportion
    d.deleteLater()


def test_name_falls_back_to_text_without_the_picture(qapp, monkeypatch):
    from vidvsvid import about
    monkeypatch.setattr(about, "WORDMARK_FILE", os.path.join(os.path.dirname(__file__), "no-such-file.png"))
    lab = about.logotype(182)
    assert "Vid" in lab.text() and "Vs" in lab.text() and lab.accessibleName() == "VidVsVid"
