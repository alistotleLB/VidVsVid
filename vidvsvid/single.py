"""One VidVsVid window: later launches (e.g. "Compare" in Explorer's right-click menu) hand their files
to the window that is already open instead of starting a second copy."""
import getpass
import json
import os
import re
import sys
import time

from PySide6.QtCore import QDir, QLockFile, QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .util import IS_WIN


def _user():
    try:
        u = getpass.getuser()
    except Exception:  # noqa: BLE001
        u = "user"
    return re.sub(r"[^A-Za-z0-9_.-]", "_", u) or "user"


SERVER_NAME = f"VidVsVid-{_user()}"
_LOCK_PATH = os.path.join(QDir.tempPath(), f"VidVsVid-{_user()}.lock")


def acquire_primary():
    """Return a held QLockFile if this process is the first VidVsVid, else None."""
    lock = QLockFile(_LOCK_PATH)
    lock.setStaleLockTime(0)          # never stale by age; a lock left by a crashed process is detected by PID
    if lock.tryLock(0):
        return lock
    return None


def forward(paths, launched, timeout=10.0):
    """Send paths to the running window. Returns True when it accepted them.
    launched = time.time() when this copy started (lets the window tell a multi-file selection, which Explorer
    starts as several copies at the same moment, from files sent one after another)."""
    from PySide6.QtCore import QCoreApplication
    if QCoreApplication.instance() is None:
        forward.app = QCoreApplication(sys.argv[:1])      # the socket needs an application object
    if IS_WIN:
        try:
            import ctypes
            ctypes.windll.user32.AllowSetForegroundWindow(-1)   # let the running window come to the front
        except Exception:  # noqa: BLE001
            pass
    msg = (json.dumps({"paths": [os.path.abspath(p) for p in paths], "t": launched}) + "\n").encode("utf-8")
    end = time.monotonic() + timeout
    while time.monotonic() < end:     # the first copy may still be starting up
        sock = QLocalSocket()
        sock.connectToServer(SERVER_NAME)
        if sock.waitForConnected(400):
            sock.write(msg)
            sock.flush()
            sock.waitForBytesWritten(2000)
            ok = sock.waitForReadyRead(5000) and bytes(sock.readAll()).startswith(b"ok")
            sock.disconnectFromServer()
            if ok:
                return True
        time.sleep(0.12)
    _release_app()
    return False


def _release_app():
    """Destroy the temporary QCoreApplication so this copy can start normally (with a QApplication)."""
    app = getattr(forward, "app", None)
    if app is None:
        return
    try:
        app.shutdown()          # PySide6: deletes the C++ singleton
    except Exception:  # noqa: BLE001
        pass
    forward.app = None
    import gc
    gc.collect()


class Receiver(QObject):
    """Local server in the first copy; emits filesReceived(list) for every forwarded request."""
    filesReceived = Signal(list, float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        QLocalServer.removeServer(SERVER_NAME)
        self.ok = self.server.listen(SERVER_NAME)
        self.server.newConnection.connect(self._on_conn)
        self._bufs = {}

    def _on_conn(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            self._bufs[sock] = b""
            sock.readyRead.connect(lambda s=sock: self._on_read(s))
            sock.disconnected.connect(lambda s=sock: self._drop(s))

    def _drop(self, sock):
        self._bufs.pop(sock, None)
        sock.deleteLater()

    def _on_read(self, sock):
        self._bufs[sock] = self._bufs.get(sock, b"") + bytes(sock.readAll())
        if b"\n" not in self._bufs[sock]:
            return
        line = self._bufs[sock].split(b"\n", 1)[0]
        try:
            d = json.loads(line.decode("utf-8"))
            paths, t = d.get("paths", []), float(d.get("t") or time.time())
        except (ValueError, TypeError, AttributeError):
            paths, t = [], time.time()
        sock.write(b"ok\n")
        sock.flush()
        self.filesReceived.emit([p for p in paths if isinstance(p, str)], t)   # empty list = just bring to front
