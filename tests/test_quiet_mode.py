"""Quiet test mode must really be quiet: while the real window runs (from source, VC_TEST_QUIET=1) no window of
that run may ever become the foreground window, and the screenshot it takes must show a real picture."""
import ctypes
import json
import os
import subprocess
import sys
import time

import pytest

from vidvsvid import util

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

pytestmark = pytest.mark.skipif(os.name != "nt", reason="Windows only")


def _children_of(root_pid):
    """root_pid and every process started (directly or not) by it."""
    from ctypes import wintypes

    class PE(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD),
                    ("cntThreads", wintypes.DWORD), ("th32ParentProcessID", wintypes.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_char * 260)]
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)
    parents = {}
    pe = PE()
    pe.dwSize = ctypes.sizeof(PE)
    ok = k32.Process32First(wintypes.HANDLE(snap), ctypes.byref(pe))
    while ok:
        parents[pe.th32ProcessID] = pe.th32ParentProcessID
        ok = k32.Process32Next(wintypes.HANDLE(snap), ctypes.byref(pe))
    k32.CloseHandle(wintypes.HANDLE(snap))
    family = {root_pid}
    grew = True
    while grew:
        grew = False
        for pid, parent in parents.items():
            if parent in family and pid not in family:
                family.add(pid)
                grew = True
    return family


def _foreground_pid():
    u32 = ctypes.windll.user32
    pid = ctypes.c_ulong(0)
    u32.GetWindowThreadProcessId(u32.GetForegroundWindow(), ctypes.byref(pid))
    return pid.value


def _overlaps(rects):
    """Pairs of rectangles [x, y, w, h] that overlap by more than a pixel."""
    bad = []
    for i, a in enumerate(rects):
        for b in rects[i + 1:]:
            if min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]) > 1 and min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]) > 1:
                bad.append((a, b))
    return bad


@pytest.mark.parametrize("size", ["900x560", "1100x700", "1480x920"])
def test_bars_fit_at_every_window_size(media, tmp_path, size):
    """The real window with three videos open, at the smallest size a small laptop gets, the designed minimum and
    the normal size: no control of the top bar or the transport bar overlaps another, runs off the window or is
    squeezed, and the timeline stays long enough to use."""
    out = tmp_path / "look"
    env = dict(os.environ, VC_TEST_QUIET="1")
    env.pop("QT_QPA_PLATFORM", None)
    p = subprocess.run([sys.executable, os.path.join(ROOT, "tools", "look.py"), "--out", str(out), "--size", size,
                        "--shots", "geometry,info", str(media / "good.mp4"), str(media / "bad.mp4"),
                        str(media / "small.mp4")],
                       env=env, cwd=ROOT, creationflags=util.no_window_flags(), timeout=90,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    assert p.returncode == 0
    geo = json.loads((out / "geometry.json").read_text(encoding="utf-8"))
    w, h = (int(v) for v in size.split("x"))
    assert geo["window"] == [w, h], geo["window"]
    for bar in ("top", "bottom"):
        rects = geo[bar]
        assert not _overlaps(rects), (bar, _overlaps(rects))
        assert all(r[0] >= 0 and r[0] + r[2] <= w for r in rects), (bar, rects)
    assert all(r[2] >= 30 for r in geo["layout_buttons"]), geo["layout_buttons"]
    assert geo["timeline"][2] >= 300, geo["timeline"]
    assert geo["canvas"][2] >= 3 * 150, geo["canvas"]              # three videos keep at least 150 px each
    # the info panel under the videos, in each of its states (every row, differences only, side panel hidden,
    # stacked, folded away): directly under the picture and as wide, the picture keeps its room, and every
    # video's values stay under that video's own picture
    states = {s["name"]: s for s in json.loads((out / "info.json").read_text(encoding="utf-8"))}
    assert set(states) == {"all", "differences", "wide-differences", "wide-all", "stacked", "closed"}
    for name, s in states.items():
        cx, cy, cw, ch = s["canvas"]
        px, py, pw, ph = s["panel"]
        assert s["visible"] and (px, pw) == (cx, cw) and py == cy + ch and py + ph <= h, (name, s)
        assert ch >= 200, (name, s["canvas"])                      # the picture is never squeezed out
        cols = s["columns"]
        assert len(cols) == 3 and all(a[1] <= b[0] for a, b in zip(cols, cols[1:])), (name, cols)
        assert s["gutter"] <= cols[0][0] and cols[-1][1] <= pw, (name, cols)
        if name == "closed":
            assert not s["table_shown"] and ph <= 40, (name, s)
        else:
            assert s["table_shown"] and s["table"][3] >= 2 * 26, (name, s["table"])
    assert states["closed"]["canvas"][3] > states["wide-all"]["canvas"][3]
    assert states["differences"]["rows"] < states["all"]["rows"]
    if w >= 1480:                                                  # room for it: exactly under each picture
        for name in ("wide-all", "wide-differences"):
            s = states[name]
            for (lb, rb, c), (left, right) in zip(s["columns"], s["panes"]):
                assert abs(c - (left + right) / 2) <= 1 and left <= lb < rb <= right, (name, s["columns"], s["panes"])


def test_quiet_run_never_takes_the_foreground(media, tmp_path):
    out = tmp_path / "look"
    env = dict(os.environ, VC_TEST_QUIET="1")
    env.pop("QT_QPA_PLATFORM", None)               # the real window, on the real desktop
    p = subprocess.Popen([sys.executable, os.path.join(ROOT, "tools", "look.py"), "--out", str(out),
                          "--shots", "main,settings", "--hold", "1",
                          str(media / "good.mp4"), str(media / "bad.mp4")],
                         env=env, cwd=ROOT, creationflags=util.no_window_flags(),
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    stolen = []
    end = time.monotonic() + 90
    while p.poll() is None and time.monotonic() < end:
        fg = _foreground_pid()
        if fg and fg in _children_of(p.pid):
            stolen.append(fg)
        time.sleep(0.05)
    if p.poll() is None:
        p.kill()
        pytest.fail("the quiet run did not finish in 90 s")
    assert not stolen, f"a window of the test run was in front {len(stolen)} times"

    result = json.loads((out / "result.json").read_text(encoding="utf-8"))
    assert result["errors"] == [], result
    assert result["quiet"] is True
    assert result["opacity"] == 1.0                   # a real, visible window …
    assert result["in_front_of"] == []                # … behind every other program's window
    assert result["loaded"][:2] == [True, True], result
    assert "main.png" in result["shots"]

    # the screenshot is a real picture of the window: both videos are drawn, not a blank or black frame
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtGui import QImage
    img = QImage(str(out / "main.png"))
    assert img.width() >= 1000 and img.height() >= 600
    colours = {img.pixel(x, y) for x in range(40, img.width() - 40, 37) for y in range(120, img.height() - 160, 29)}
    assert len(colours) > 50, f"only {len(colours)} colours: the videos were not drawn"
