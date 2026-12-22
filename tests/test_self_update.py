"""The installed copy updates itself: it finds VidVsVid-Setup.exe on the newest release, downloads and checks it in
the background, then "Restart to update" starts it and closes the window. The portable copy only offers Download."""
import hashlib
import json
import os
import pathlib
import time

import pytest

from vidvsvid import updates, util


def _release(tmp_path, payload=b"fake installer" * 1000, digest=True, name=updates.SETUP_ASSET):
    setup = tmp_path / "served-setup.exe"
    setup.write_bytes(payload)
    asset = {"name": name, "size": len(payload), "browser_download_url": pathlib.Path(setup).as_uri()}
    if digest:
        asset["digest"] = "sha256:" + hashlib.sha256(payload).hexdigest()
    return {"tag_name": "v99.0.0", "body": "- **A**: b", "html_url": "u",
            "assets": [{"name": "VidVsVid-Windows.zip", "browser_download_url": "z", "size": 1}, asset]}


def test_release_names_its_installer(tmp_path):
    data = _release(tmp_path)
    st = updates.read_release(data, current="2.4.0")
    assert st["installer"]["url"].startswith("file:") and len(st["installer"]["sha256"]) == 64
    assert updates.read_release(_release(tmp_path, name="Other.exe"), current="2.4.0")["installer"] is None
    assert updates.read_release(data, current="99.0.0")["installer"] is None      # nothing newer: nothing to fetch
    assert updates.installer_asset({"assets": [{"name": updates.SETUP_ASSET, "browser_download_url": "x",
                                                "size": "junk"}]})["size"] == 0


def test_download_checks_the_file_and_reuses_a_whole_one(tmp_path):
    asset = updates.read_release(_release(tmp_path), current="2.4.0")["installer"]
    folder = tmp_path / "upd"
    folder.mkdir()
    (folder / "VidVsVid-Setup-98.0.0.exe").write_bytes(b"old")                 # an older download goes
    seen = []
    path = updates.download_installer(asset, "99.0.0", seen.append, folder=str(folder))
    assert os.path.basename(path) == "VidVsVid-Setup-99.0.0.exe" and seen[-1] == 100
    assert sorted(os.listdir(folder)) == ["VidVsVid-Setup-99.0.0.exe"]
    seen.clear()
    assert updates.download_installer(asset, "99.0.0", seen.append, folder=str(folder)) == path
    assert seen == []                                                            # already whole: not fetched again
    bad = dict(asset, sha256="0" * 64)
    os.remove(path)
    with pytest.raises(ValueError):
        updates.download_installer(bad, "99.0.0", folder=str(folder))
    assert os.listdir(folder) == []                                              # a broken file is never kept


@pytest.mark.skipif(os.name != "nt", reason="only Windows locks files this way")
def test_a_file_the_virus_scanner_holds_is_not_a_broken_download(tmp_path, monkeypatch):
    import ctypes
    import threading
    k = ctypes.windll.kernel32
    k.CreateFileW.restype = ctypes.c_void_p
    asset = updates.read_release(_release(tmp_path), current="2.4.0")["installer"]
    real, held = updates._file_matches, []

    def scanned(path, *rest):                                                    # held for 0.3 s once it is written
        h = ctypes.c_void_p(k.CreateFileW(str(path), 0x80000000, 0, None, 3, 0, None))
        with pytest.raises(PermissionError):
            open(path, "rb")
        held.append(threading.Timer(.3, lambda: k.CloseHandle(h)))
        held[-1].start()
        return real(path, *rest)
    monkeypatch.setattr(updates, "_file_matches", scanned)
    path = updates.download_installer(asset, "99.0.0", folder=str(tmp_path / "upd"))
    for t in held:
        t.join()
    assert held and os.path.isfile(path)


def test_installer_runs_silently_and_reopens_the_app():
    assert updates.installer_command(r"C:\t\VidVsVid-Setup-9.exe") == r'"C:\t\VidVsVid-Setup-9.exe" /S /UPDATE'
    nsi = (pathlib.Path(__file__).parent.parent / "installer" / "VidVsVid.nsi").read_text(encoding="utf-8")
    for needed in ('"/UPDATE"', "RequestExecutionLevel user", f'!define MARKER "{util.INSTALLED_MARKER}"',
                   "Exec '\"$INSTDIR\\${EXE}\"'", "--unregister-shell",
                   "MUI_BGCOLOR", "MUI_FINISHPAGE_RUN_TEXT \"Open VidVsVid\""):
        assert needed in nsi, needed
    assert "RMDir /r \"$INSTDIR\"" not in nsi                                    # never wipe a folder the user chose


def _wait(ck, statuses, timeout=10):
    end = time.time() + timeout
    from PySide6.QtWidgets import QApplication
    while time.time() < end:
        QApplication.processEvents()
        if ck.state.get("status") in statuses and not ck._busy:
            return ck.state
        time.sleep(0.02)
    raise AssertionError(ck.state)


@pytest.fixture
def qt():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def test_installed_copy_downloads_then_restarts_to_update(tmp_path, monkeypatch, qt):
    feed = tmp_path / "latest.json"
    feed.write_text(json.dumps(_release(tmp_path)), encoding="utf-8")
    monkeypatch.setenv("VC_UPDATE_FEED", str(feed))
    monkeypatch.setenv("VC_UPDATE_INSTALL", "1")
    monkeypatch.setattr(updates, "update_folder", lambda: str(tmp_path / "upd"))
    ck = updates.UpdateChecker()
    states = []
    ck.changed.connect(lambda s: states.append(s["status"]))
    ck.check()
    st = _wait(ck, ("ready", "available"))
    assert st["status"] == "ready" and os.path.isfile(st["file"]), st
    assert "downloading" in states
    assert updates.status_text(st) == "Version 99.0.0 is ready to install."
    assert updates.status_text({"status": "downloading", "version": "9", "percent": 42}) == "Downloading version 9… 42%"
    ck.check()                                     # a ready update is not thrown away by another check
    assert ck.state["status"] == "ready"
    started = []
    ck.installStarted.connect(lambda: started.append(1))
    assert ck.install() and started == [1]         # quiet run: only says what it would start


def test_failed_download_falls_back_to_download_button(tmp_path, monkeypatch, qt):
    data = _release(tmp_path)
    data["assets"][1]["digest"] = "sha256:" + "0" * 64
    feed = tmp_path / "latest.json"
    feed.write_text(json.dumps(data), encoding="utf-8")
    monkeypatch.setenv("VC_UPDATE_FEED", str(feed))
    monkeypatch.setenv("VC_UPDATE_INSTALL", "1")
    monkeypatch.setattr(updates, "update_folder", lambda: str(tmp_path / "upd"))
    ck = updates.UpdateChecker()
    ck.check()
    st = _wait(ck, ("ready", "available"))
    assert st["status"] == "available" and st["download_failed"]
    assert not ck.install()


def test_portable_copy_never_downloads(tmp_path, monkeypatch, qt):
    feed = tmp_path / "latest.json"
    feed.write_text(json.dumps(_release(tmp_path)), encoding="utf-8")
    monkeypatch.setenv("VC_UPDATE_FEED", str(feed))
    monkeypatch.delenv("VC_UPDATE_INSTALL", raising=False)
    assert not updates.can_install()
    ck = updates.UpdateChecker()
    ck.check()
    assert _wait(ck, ("available",))["status"] == "available"


@pytest.fixture
def ready(tmp_path, monkeypatch, qt):
    """An update that is downloaded and checked, with the real start of a program replaced by a list of what would
    have been started: (checker, installer file, started, closes)."""
    monkeypatch.setattr(util, "test_quiet", lambda: False)
    monkeypatch.setattr(updates, "can_check", lambda: True)
    started, closes = [], []
    monkeypatch.setattr(updates.subprocess, "Popen", lambda cmd, **kw: started.append((cmd, kw)))
    asset = updates.read_release(_release(tmp_path), current="2.4.0")["installer"]
    path = updates.download_installer(asset, "99.0.0", folder=str(tmp_path / "upd"))
    ck = updates.UpdateChecker()
    ck.state = {"status": "ready", "version": "99.0.0", "url": "u", "installer": asset, "file": path}
    ck.installStarted.connect(lambda: closes.append(1))
    return ck, path, started, closes


def test_restart_starts_the_installer_on_its_own(ready):
    ck, path, started, closes = ready
    assert ck.install() and closes == [1] and len(started) == 1
    cmd, how = started[0]
    assert cmd == f'"{path}" /S /UPDATE'
    if os.name == "nt":                                # detached, in a group of its own: it outlives the app
        assert how["creationflags"] & 0x00000008 and how["creationflags"] & 0x00000200


@pytest.mark.parametrize("what", ("gone", "changed", "refused"))
def test_an_installer_that_cannot_start_says_so_and_can_be_had_again(ready, monkeypatch, what):
    ck, path, started, closes = ready
    if what == "gone":
        os.remove(path)
    elif what == "changed":                            # as long as before: only its fingerprint tells
        size = os.path.getsize(path)
        with open(path, "wb") as f:
            f.write(b"x" * size)
    else:
        def refuse(*_a, **_kw):
            raise OSError("blocked by Windows")
        monkeypatch.setattr(updates.subprocess, "Popen", refuse)
    assert not ck.install() and started == [] and closes == []        # nothing runs and the app stays open
    assert ck.state["status"] == "available" and ck.state["start_failed"] and "file" not in ck.state
    asked = []
    monkeypatch.setattr(updates, "latest_state", lambda: asked.append(1) or {"status": "up_to_date"})
    ck.check()                                         # it used to stay "ready" and refuse every later check
    _wait(ck, ("up_to_date",))
    assert asked == [1]


def test_about_stays_open_and_explains_a_failed_start(ready, monkeypatch, qt):
    from vidvsvid import about
    ck, path, _started, _closes = ready
    d = about.AboutDialog(None, ck)
    shut = []
    monkeypatch.setattr(d, "accept", lambda: shut.append(1))
    os.remove(path)
    d.band.main.click()
    assert shut == [] and not d.band.isHidden()
    assert d.band.main.text() == "Download" and d.band.note.text() == about.START_FAILED_NOTE
    d.deleteLater()
    qt.processEvents()


def test_about_closes_when_the_update_starts(ready, monkeypatch, qt):
    from vidvsvid import about
    ck, _path, started, _closes = ready
    d = about.AboutDialog(None, ck)
    shut = []
    monkeypatch.setattr(d, "accept", lambda: shut.append(1))
    monkeypatch.setattr(about, "run", lambda w: w.band.main.click())      # What's new, its Restart pressed at once
    d._show_available()
    assert shut == [1] and len(started) == 1
    d.deleteLater()
    qt.processEvents()


def test_only_the_installed_copy_installs_updates(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "is_frozen", lambda: True)
    monkeypatch.setattr(util, "app_dir", lambda: str(tmp_path))
    monkeypatch.setenv("VC_UPDATE_INSTALL", "1")       # a switch for tests from source: the built app ignores it
    assert not updates.can_install()                   # the portable copy
    (tmp_path / util.INSTALLED_MARKER).write_text("x")
    monkeypatch.delenv("VC_UPDATE_INSTALL")
    assert updates.can_install()


def test_about_band_offers_restart_once_ready(monkeypatch, qt):
    from PySide6.QtCore import QObject, Signal

    from vidvsvid import about

    class Checker(QObject):
        changed = Signal(dict)
        state = {"status": "idle"}
        installs = 0

        def check(self):
            pass

        def install(self):
            self.installs += 1

    monkeypatch.setenv("VC_UPDATE_INSTALL", "1")
    ck = Checker()
    d = about.AboutDialog(None, ck)
    assert d.portable.isHidden()                       # the installed copy does update itself
    ck.state = {"status": "downloading", "version": "9.9.0", "percent": 30}
    ck.changed.emit(ck.state)
    assert d.band.isHidden() and not d.check_btn.isEnabled() and "30%" in d.status.text()
    ck.state = {"status": "ready", "version": "9.9.0", "file": "x"}
    ck.changed.emit(ck.state)
    assert not d.band.isHidden() and d.band.main.text() == "Restart to update"
    assert d.band.note.text() == about.INSTALL_NOTE
    d.band.main.click()
    assert ck.installs == 1
    ck.state = {"status": "available", "version": "9.9.0", "download_failed": True}
    ck.changed.emit(ck.state)
    assert d.band.main.text() == "Download" and d.band.note.text() == about.FAILED_NOTE
    w = about.WhatsNewDialog(None, "9.9.0", [("A", "b")], "u", on_install=lambda: None)
    from PySide6.QtWidgets import QPushButton
    assert "Restart to update" in [b.text() for b in w.findChildren(QPushButton)]
    for x in (d, w):
        x.deleteLater()
    qt.processEvents()


def test_installed_copy_keeps_settings_outside_its_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(util, "is_frozen", lambda: True)
    monkeypatch.setattr(util, "app_dir", lambda: str(tmp_path))
    assert not util.is_installed() and util.portable_dir() == str(tmp_path / "data")
    (tmp_path / util.INSTALLED_MARKER).write_text("x")
    assert util.is_installed() and util.portable_dir() is None
