"""What's new, version comparison, the update check's reading of GitHub's answer, and first-start decisions."""
import json
import os

import pytest

from vidvsvid import updates, util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_version_is_three_numbers():
    parts = util.APP_VERSION.split(".")
    assert len(parts) == 3 and all(p.isdigit() for p in parts), util.APP_VERSION


@pytest.mark.parametrize("a,b,newer", [("2.3.1", "2.3.0", True), ("v2.4.0", "2.3.9", True), ("3.0", "2.9.9", True),
                                        ("2.3.0", "2.3.0", False), ("2.3", "2.3.0", False), ("2.2.9", "2.3.0", False),
                                        ("garbage", "2.3.0", False), ("2.10.0", "2.9.0", True)])
def test_is_newer(a, b, newer):
    assert updates.is_newer(a, b) is newer


def test_shipped_changelog_has_this_version_and_keeps_the_rules():
    with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as f:
        entries = updates.parse_changelog(f.read())
    assert entries, "CHANGELOG.md has no version entries"
    assert entries[0]["version"] == util.APP_VERSION, "the newest changelog entry must be the app's version"
    for e in entries:
        named = [it for it in e["items"] if it[0]]
        fixes_only = e["items"] == [("", updates.GENERAL_LINE)]          # a fix-only version has just that line
        assert fixes_only or 1 <= len(named) <= updates.MAX_ITEMS, (e["version"], len(named))
        assert all(len(text) <= 170 for _n, text in e["items"]), e["version"]
    items = updates.whats_new(util.APP_VERSION, entries)
    assert items and items[-1] == ("", updates.GENERAL_LINE)


def test_changelog_parsing_and_trimming():
    text = ("# Changelog\nintro\n\n## 9.1.0 - 2030-01-02\n" + "".join(f"- **N{i}**: does {i}\n" for i in range(7))
            + "\n## v9.0 – 2029\n* plain line\n- " + updates.GENERAL_LINE + "\n")
    entries = updates.parse_changelog(text)
    assert [e["version"] for e in entries] == ["9.1.0", "9.0"]
    assert entries[0]["date"] == "2030-01-02" and len(entries[0]["items"]) == 7
    trimmed = updates.whats_new("9.1.0", entries)
    assert len(trimmed) == 6 and trimmed[0] == ("N0", "does 0") and trimmed[-1] == ("", updates.GENERAL_LINE)
    assert updates.whats_new("9.0.0", entries) == [("", "plain line"), ("", updates.GENERAL_LINE)]
    assert updates.whats_new("1.0.0", entries) == []


def test_reading_githubs_answer():
    newer = {"tag_name": "v9.9.0", "html_url": "https://example.invalid/r", "body": "## New\n- **Thing**: helps\n- x"}
    st = updates.read_release(newer, current="2.3.0")
    assert st["status"] == "available" and st["version"] == "9.9.0" and st["items"][0] == ("Thing", "helps")
    assert updates.read_release({"tag_name": "v2.3.0"}, current="2.3.0")["status"] == "up_to_date"
    assert updates.read_release({"tag_name": "v2.2.0"}, current="2.3.0")["status"] == "up_to_date"
    with pytest.raises(ValueError):
        updates.read_release({"message": "Not Found"}, current="2.3.0")
    assert updates.notes_to_items("no bullets here") == []


def test_first_start_decisions():
    assert updates.startup_plan("", False, "2.3.0") == "tour"            # fresh install: tour, never What's new
    assert updates.startup_plan("", True, "2.3.0") == "whats_new"        # updated from a version before 2.3
    assert updates.startup_plan("2.3.0", True, "2.3.0") is None
    assert updates.startup_plan("2.3.0", True, "2.4.0") == "whats_new"   # an update never gets the tour
    assert updates.startup_plan("2.4.0", True, "2.3.0") is None          # an older build opened later


def test_about_window_shows_who_made_it_and_where_updates_stand():
    """About ("End credits" look): version and creator are always there; the amber band with "See what's new" and
    "Download" shows only while a newer version is ready, otherwise one status line with "Check for updates"."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import QObject, Signal
    from PySide6.QtWidgets import QApplication, QLabel, QPushButton

    from vidvsvid import about
    app = QApplication.instance() or QApplication([])

    class Checker(QObject):
        changed = Signal(dict)
        state = {"status": "idle"}
        checks = 0

        def check(self):
            self.checks += 1

    ck = Checker()
    d = about.AboutDialog(None, ck)
    texts = [w.text() for w in d.findChildren(QLabel)]
    assert util.APP_VERSION in texts and "Ali Chehade Farhat" in texts and "Created by" in texts
    assert about.CREATED_BY == "Created by Ali Chehade Farhat"
    buttons = {b.text(): b for b in d.findChildren(QPushButton)}
    for needed in ("Check for updates", "See what's new", "Download", f"What's new in {util.APP_VERSION}",
                   "Take the tour", "User guide", "Close"):
        assert needed in buttons, needed
    assert d.band.isHidden() and not d.quiet.isHidden()
    buttons["Check for updates"].click()
    assert ck.checks == 1
    for status, band, can_check in (("checking", False, False), ("up_to_date", False, True), ("failed", False, True),
                                    ("available", True, True), ("off", False, False)):
        ck.state = {"status": status, "version": "9.9.0", "items": [("A", "b")], "url": "u"}
        ck.changed.emit(ck.state)
        assert d.band.isHidden() is (not band), status
        assert d.quiet.isHidden() is band, status
        assert d.check_btn.isEnabled() is can_check, status
        assert d.status.text() == updates.status_text(ck.state), status
    ck.state = {"status": "available", "version": "9.9.0"}
    ck.changed.emit(ck.state)
    assert d.band.heading.text() == "Version 9.9.0 is ready to download"
    d.deleteLater()
    app.processEvents()


def test_local_feed_and_failure_states(tmp_path, monkeypatch):
    feed = tmp_path / "latest.json"
    feed.write_text(json.dumps({"tag_name": "v99.0.0", "body": "- **A**: b", "html_url": "u"}), encoding="utf-8")
    monkeypatch.setenv("VC_UPDATE_FEED", str(feed))
    assert updates.can_check()
    assert updates.read_release(updates.fetch_latest())["status"] == "available"
    monkeypatch.delenv("VC_UPDATE_FEED")
    monkeypatch.setattr(updates, "GITHUB_REPO", "")
    assert not updates.can_check()
    with pytest.raises(ValueError):
        updates.fetch_latest()
    for status in ("checking", "up_to_date", "available", "failed", "off"):
        assert updates.status_text({"status": status, "version": "9.9.0"})
