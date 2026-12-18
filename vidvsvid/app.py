"""Application entry point."""
import locale
import logging
import os
import sys
import time
import traceback

from . import util


def _message(title, text, details=None):
    try:
        from PySide6.QtWidgets import QApplication

        from . import dialogs
        app = QApplication.instance() or QApplication(sys.argv)      # held: an unreferenced one is deleted
        dialogs.message(None, title, text, details=details, kind="error")
    except Exception:  # noqa: BLE001
        print(title, text, file=sys.stderr)


def main(argv=None, on_ready=None):
    """on_ready(app, window) is called once the window is up: tests and tools use it to drive the real window."""
    launched = time.time()
    argv = list(sys.argv if argv is None else argv)
    if "--unregister-shell" in argv[1:]:          # the uninstaller: take away the Explorer entry if it is ours
        from . import winshell
        if not util.test_quiet() and winshell.registered_command() == winshell.command_line():
            winshell.unregister()
        return 0
    paths = [a for a in argv[1:] if os.path.isfile(a)]
    quiet = util.test_quiet()
    # one window only: a second launch (e.g. "Compare" in Explorer) hands its files to the open window
    from . import single
    lock = None
    if not quiet:                                # a test run stays apart from the user's own open window
        lock = single.acquire_primary()
        if lock is None and single.forward(paths, launched):
            return 0
    log_path = util.setup_logging()
    util.setup_mpv_dll()
    log = logging.getLogger("vidvsvid")

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QSurfaceFormat
    from PySide6.QtWidgets import QApplication

    QApplication.setAttribute(Qt.AA_ShareOpenGLContexts, True)
    no_engine = None                              # why libmpv could not be loaded (the canvas needs it too)
    try:
        from .canvas import make_surface_format
        QSurfaceFormat.setDefaultFormat(make_surface_format())
    except OSError as e:
        no_engine = e                             # said below, once there is an app to show the message in
    app = QApplication(argv)
    locale.setlocale(locale.LC_NUMERIC, "C")      # libmpv requires this
    app.setApplicationName("VidVsVid")
    if quiet:
        from . import quiet as quiet_mode
        quiet_mode.install(app)
    from . import theme
    app.setStyleSheet(theme.build_qss(theme.write_assets()))   # falls back to the plain sheet on failure
    early = []                                   # files that arrive while the window is still being built
    receiver = None
    if lock is not None:
        receiver = single.Receiver(app)
        if receiver.ok:
            receiver.filesReceived.connect(lambda p, t: early.append((p, t)))
        else:
            log.warning("single-instance server could not start: %s", receiver.server.errorString())
    try:
        from .widgets import make_app_icon
        app.setWindowIcon(make_app_icon())
    except Exception:  # noqa: BLE001
        log.debug("app icon failed", exc_info=True)
    if util.IS_WIN:
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("VidVsVid.App")
        except Exception:  # noqa: BLE001
            log.debug("AppUserModelID failed", exc_info=True)

    def hook(et, ev, tb):
        log.error("Unhandled exception:\n%s", "".join(traceback.format_exception(et, ev, tb)))
        sys.__excepthook__(et, ev, tb)
    sys.excepthook = hook

    try:
        if no_engine is not None:
            raise no_engine
        from .window import MainWindow
    except OSError as e:
        log.error("libmpv missing: %s", e)
        fix = ("Download VidVsVid again and unzip the whole folder, then start it from there."
               if util.is_frozen() else
               "Run Setup.bat once: it downloads the file into the 'lib' folder.")
        _message("The video engine is missing",
                 "VidVsVid can't find its video engine (the file libmpv-2.dll in the 'lib' folder).\n\n" + fix,
                 details=str(e))
        return 1

    log.info("VidVsVid %s starting (frozen=%s)", util.APP_VERSION, util.is_frozen())
    win = MainWindow(paths, launched)
    win.show()
    if receiver is not None and receiver.ok:
        receiver.filesReceived.disconnect()
        receiver.filesReceived.connect(win.receive_external)
        for p, t in early:
            win.receive_external(p, t)
    log.info("log file: %s", log_path)
    if on_ready is not None:
        on_ready(app, win)
    rc = app.exec()
    if lock is not None:
        lock.unlock()
    return rc


if __name__ == "__main__":
    sys.exit(main())
