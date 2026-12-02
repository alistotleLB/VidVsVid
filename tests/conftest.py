"""Shared test setup: makes the vidvsvid package importable and builds small test videos with the
project's own ffmpeg (bin\\ffmpeg.exe, or whatever util.find_ffmpeg finds)."""
import os
import subprocess
import sys

import numpy as np
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

# Every test run is quiet and keeps to itself: no window may take focus, and settings, the log and the Explorer
# menu of the person at this computer are never touched (see vidvsvid\quiet.py and util.test_quiet).
import tempfile  # noqa: E402

os.environ["VC_TEST_QUIET"] = "1"
os.environ.setdefault("VC_DATA_DIR", tempfile.mkdtemp(prefix="vc_test_data_"))

from vidvsvid import jobs, util  # noqa: E402

util.setup_mpv_dll()          # lib\libmpv-2.dll, needed to import the canvas / slot modules


@pytest.fixture(scope="session", autouse=True)
def _close_qt_windows_before_exit():
    """Test windows and canvases left alive until the interpreter shuts down are torn down in no particular
    order, which crashed some runs after every test had passed. Close and delete them while Qt is still whole."""
    yield
    try:
        from PySide6.QtCore import QCoreApplication, QEvent
        from PySide6.QtWidgets import QApplication
    except ImportError:
        return
    app = QApplication.instance()
    if app is None:
        return
    for w in list(app.topLevelWidgets()):
        try:
            w.hide()
            w.deleteLater()
        except RuntimeError:            # already deleted on the C++ side
            pass
    for _ in range(3):
        QCoreApplication.sendPostedEvents(None, QEvent.DeferredDelete)
        app.processEvents()


class FakeJob:
    """Stand-in for jobs.Job when the job functions are called directly (no thread, no Qt signals)."""
    def __init__(self):
        import threading
        self.cancelled = False
        self.procs = []
        self._lock = threading.Lock()

    def report(self, *_a):
        pass

    def check(self):
        pass

    popen = jobs.Job.popen
    run = jobs.Job.run


@pytest.fixture(scope="session")
def ffmpeg():
    ff = util.find_ffmpeg()
    if not ff:
        pytest.skip("ffmpeg not found")
    return ff


@pytest.fixture(scope="session")
def ffprobe():
    fp = util.find_ffprobe()
    if not fp:
        pytest.skip("ffprobe not found")
    return fp


@pytest.fixture(scope="session")
def job():
    return FakeJob()


@pytest.fixture(scope="session")
def media(tmp_path_factory, ffmpeg):
    """good.mp4 (x264 crf 16) and bad.mp4 (crf 40) of the same 6-second test pattern, small.mp4 (640x360), plus shifted.mp4
    (good, starting 0.4 s = 10 frames later)."""
    d = tmp_path_factory.mktemp("media")

    def run(*args):
        subprocess.run([ffmpeg, "-hide_banner", "-v", "error", "-y", *args], check=True,
                       creationflags=util.no_window_flags())
    src = ["-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=25:duration=6"]
    run(*src, "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p", str(d / "good.mp4"))
    run(*src, "-c:v", "libx264", "-crf", "40", "-pix_fmt", "yuv420p", str(d / "bad.mp4"))
    run(*src, "-vf", "scale=640:360:flags=bicubic", "-c:v", "libx264", "-crf", "16", "-pix_fmt", "yuv420p",
        str(d / "small.mp4"))
    run("-ss", "0.4", "-i", str(d / "good.mp4"), "-c:v", "libx264", "-crf", "16", str(d / "shifted.mp4"))
    return d


def add_noise(frames, sigma, seed=1):
    rng = np.random.default_rng(seed)
    return [np.clip(f + rng.normal(0, sigma, f.shape), 0, 255).astype(np.float32) for f in frames]
