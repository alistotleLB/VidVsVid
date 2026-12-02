"""Fixes asked for on 2026-11-22 (Ali: "fix the following: 8, 10, 11"). Targets set before the fixes.

8  unfinished downloads: a plain explanation instead of a bare decoder error
10 cancelling a job at the wrong moment must not leave ffmpeg running
11 layout: with videos open, the empty slot is a slim strip, not an equal share of the screen"""
import os
import subprocess
import time

import pytest

from vidvsvid import jobs


# ------------------------------------------------------------------ 10: cancel race
def test_cancel_while_ffmpeg_is_starting_stops_it(ffmpeg, monkeypatch):
    """Cancel lands after the job checked 'cancelled?' but before the new ffmpeg was registered: that ffmpeg
    must still be stopped (target: within 2 s) and the job must end as cancelled."""
    job = jobs.Job(lambda j: None, "race")
    real_popen = subprocess.Popen
    started = []

    def popen_then_cancel(*a, **kw):
        p = real_popen(*a, **kw)
        started.append(p)
        job.cancel()                     # the user cancels exactly now
        return p

    monkeypatch.setattr(jobs.subprocess, "Popen", popen_then_cancel)
    args = [ffmpeg, "-hide_banner", "-v", "error", "-re", "-f", "lavfi", "-i", "nullsrc=s=64x64:r=25", "-t", "60",
            "-f", "null", "-"]
    t0 = time.monotonic()
    with pytest.raises(jobs.Cancelled):
        job.run(args)
    assert started, "ffmpeg was not started"
    deadline = time.monotonic() + 2.0
    while started[0].poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    still_running = started[0].poll() is None
    if still_running:
        started[0].kill()
    assert not still_running, "ffmpeg kept running after the job was cancelled"
    assert time.monotonic() - t0 < 5.0


# ------------------------------------------------------------------ 8: unfinished downloads
from vidvsvid import filecheck  # noqa: E402


@pytest.fixture(scope="module")
def broken_files(media, tmp_path_factory):
    d = tmp_path_factory.mktemp("broken")
    data = (media / "good.mp4").read_bytes()
    (d / "half.mp4").write_bytes(data[: len(data) // 2])                       # moov is at the end -> missing
    (d / "half.mp4.fdmdownload").write_bytes(data[: len(data) // 2])
    (d / "nostart.mkv.fdmdownload").write_bytes(b"\0" * 200_000 + data[200_000:])   # start not downloaded yet
    (d / "empty.mp4").write_bytes(b"")
    return d


def test_unfinished_mp4_is_explained(broken_files):
    msg = filecheck.explain_open_failure(str(broken_files / "half.mp4"))
    assert msg and "unfinished" in msg.lower() and "mp4" in msg.lower(), msg


def test_unfinished_mp4_download_manager_name(broken_files):
    msg = filecheck.explain_open_failure(str(broken_files / "half.mp4.fdmdownload"))
    assert msg and "unfinished" in msg.lower(), msg


def test_start_not_downloaded_is_explained(broken_files):
    msg = filecheck.explain_open_failure(str(broken_files / "nostart.mkv.fdmdownload"))
    assert msg and "beginning" in msg.lower(), msg


def test_empty_file_is_explained(broken_files):
    msg = filecheck.explain_open_failure(str(broken_files / "empty.mp4"))
    assert msg and "empty" in msg.lower(), msg


def test_complete_files_get_no_false_alarm(media):
    for name in ("good.mp4", "bad.mp4", "small.mp4"):
        assert filecheck.explain_open_failure(str(media / name)) is None, name


def test_missing_file_is_explained(tmp_path):
    msg = filecheck.explain_open_failure(str(tmp_path / "gone.mp4"))
    assert msg and "no longer" in msg.lower(), msg


# ------------------------------------------------------------------ 11: empty slot takes a slim strip
@pytest.fixture(scope="module")
def qapp():
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    return QApplication.instance() or QApplication([])


def _canvas(qapp, loaded):
    from PySide6.QtCore import QObject, Signal

    from vidvsvid.canvas import GLCanvas

    class FakeSlot(QObject):
        frameReady = Signal()

        def __init__(self, on):
            super().__init__()
            self.has_media = on

    slots = [FakeSlot(i in loaded) for i in range(3)]
    c = GLCanvas(slots)
    c.resize(1200, 700)
    return c, slots


@pytest.mark.parametrize("mode", ["side", "stack"])
def test_empty_slot_is_a_slim_strip(qapp, mode):
    c, _slots = _canvas(qapp, {0, 1})
    c.layout_mode = mode
    W, H = 2400, 1400
    cells = c.compute_cells(W, H)
    vids = [x for x in cells if x.kind == "video"]
    empty = [x for x in cells if x.kind == "empty"]
    assert len(vids) == 2 and len(empty) == 1
    axis = 2 if mode == "side" else 3
    total = W if mode == "side" else H
    d = c.dpr()
    assert empty[0].rect[axis] <= 100 * d, empty[0].rect          # slim strip
    assert all(v.rect[axis] >= 0.45 * total for v in vids), [v.rect for v in vids]   # videos share the rest
    assert abs(vids[0].rect[axis] - vids[1].rect[axis]) <= 2


def test_nothing_open_keeps_the_big_drop_area(qapp):
    c, _slots = _canvas(qapp, set())
    cells = c.compute_cells(2400, 1400)
    assert len(cells) == 1 and cells[0].kind == "empty" and cells[0].rect[2] == 2400


@pytest.mark.parametrize("mode", ["side", "stack"])
def test_three_videos_share_equally(qapp, mode):
    """Found in the shipped build 2026-11-22: with A, B and C open, C was squeezed into the slim strip."""
    c, _slots = _canvas(qapp, {0, 1, 2})
    c.layout_mode = mode
    cells = c.compute_cells(2400, 1400)
    assert [x.kind for x in cells] == ["video"] * 3
    axis = 2 if mode == "side" else 3
    sizes = [x.rect[axis] for x in cells]
    assert max(sizes) - min(sizes) <= 3, sizes


@pytest.mark.parametrize("loaded", [{0}, {0, 2}, {1, 2}])
def test_empty_slot_strip_with_other_combinations(qapp, loaded):
    """One video (A), or A and C with B free, or B and C with A free: videos equal, the free slot slim."""
    c, _slots = _canvas(qapp, loaded)
    cells = c.compute_cells(2400, 1400)
    vids = [x.rect[2] for x in cells if x.kind == "video"]
    empty = [x.rect[2] for x in cells if x.kind == "empty"]
    assert len(empty) == 1 and empty[0] <= 100 * c.dpr(), (vids, empty)
    assert max(vids) - min(vids) <= 3 and sum(vids) + empty[0] + 2 * len(vids) >= 2400 - 2, (vids, empty)
