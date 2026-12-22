"""Main window: toolbar, canvas, transport, side panel, playback synchronisation, background analysis."""
import logging
import math
import os
import textwrap
import threading
import time
import weakref

import numpy as np
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QImage, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractButton, QAbstractSpinBox, QApplication, QButtonGroup, QCheckBox, QComboBox,
                               QDoubleSpinBox, QFileDialog, QFrame, QGridLayout, QGroupBox, QHBoxLayout, QLabel,
                               QLineEdit, QMainWindow, QMenu, QProgressBar, QPushButton, QScrollArea, QSlider,
                               QSizePolicy, QSpinBox, QStyle, QStyleOptionComboBox, QStylePainter, QTabWidget, QToolButton,
                               QVBoxLayout, QWidget)

from . import about, analysis, dialogs, jobs, metadata, scoring, session, theme, updates, util, wheel
from .canvas import CHANNELS, DIFF_STYLES, ENHANCE, FILTERS, WIPE_ORIENT, GLCanvas
from .overlay import Overlay
from .settings_dialog import BACKGROUNDS, TONEMAPS, SettingsDialog
from .slot import Slot
from .tour import Tour
from .util import (APP_VERSION, IS_WIN, clamp, data_dir, find_ffmpeg, find_ffprobe, fmt_kbytes, fmt_tc, frame_index,
                   make_settings)
from .widgets import (INFO_ROW, ClipQualityView, GraphStrip, InfoHeader, MetadataTable, MetricsView, ScopesWidget,
                      ScoreView, SlotChip, Timeline, make_icon)

log = logging.getLogger(__name__)

VIDEO_FILTER = ("Video files (*.mp4 *.mov *.mkv *.m4v *.avi *.mxf *.webm *.ts *.mts *.m2ts *.mpg *.mpeg *.wmv *.flv "
                "*.ogv *.3gp *.dng *.png *.jpg *.jpeg *.tif *.tiff *.exr);;All files (*)")
SPEEDS = [0.1, 0.25, 0.5, 1.0, 1.5, 2.0]
BACKFILL = 10                  # frames kept when stepping back over long-GOP video (see MainWindow._bf_start)
RENDER_STEPS = (1.0, 0.75, 0.5, 0.375, 0.25)   # render sizes used while playing zoomed out
BAR_FRAMES = 16                # frames read per round when the black bars of a video are measured
BAR_EXACT_BELOW = 160.0        # seconds: shorter videos are read at the exact times, not at key frames (jobs.clip_bars)
# Places along the videos where the score measures. One value, no choice (until 2026-12-02 a list offered
# Quick 12 / Normal 24 / Thorough 48). Measured on nine comparisons of a 3-minute film, every evenly spread
# start: 24 points never named another winner than 192 points did; 12 did in a near-tie and moved a score by up
# to 12; 48 takes twice as long for the same winner (docs/ARCHITECTURE.md, "How many sample points").
SCORE_POINTS = 24
SAVE_WAIT_AT_CLOSE = 20.0      # seconds closing waits for frames / exports still being written
CLIP_SPEEDS = [("Every frame", 1), ("Every 2nd frame", 2), ("Every 5th frame", 5), ("Every 10th frame", 10)]
LAYOUT_LABELS = {"side": "Side by side", "stack": "Stacked", "wipe": "Wipe", "diff": "Difference",
                 "single": "Single"}
WIPE_NAMES = {"v": "Wipe direction: vertical divider", "h": "Wipe direction: horizontal divider",
              "d": "Wipe direction: diagonal divider"}
# below this side-panel width its rows rearrange to fit (_fit_side_content). The audit said 400; measured, the
# full-text Score row (list, "Score videos  (Ctrl+K)", Cancel) needs about 420 px of panel, so 440.
NARROW_SIDE = 440
INFO_OPEN_FROM = 700           # px of window height: below it the info panel starts folded until the user chooses
# the time read-out (13 px Consolas, about 7.2 px a letter): "00:00:12:03  ·  f 12345" in a narrow window, with
# "  /  00:10:00:00" added otherwise
TIME_MIN_NARROW, TIME_MIN_WIDE = 166, 240
ZOOM_AT_START = "100%"         # the zoom read-out with nothing open
SCORE_INTRO = ("Rates every open version on its own – sharpness, compression artifacts, banding, ringing – on the "
               "same frames, then says which one looks better. Only parts that every version really contains are "
               "used, so unfinished downloads are fine.")
NAME_PARTS = Qt.UserRole + 1   # a list item's file name split by util.name_parts (see _ElideCombo)
KEY_NAMES ={"Left": "←", "Right": "→", "Up": "↑", "Down": "↓"}     # how keys are written in the shortcuts list


def window_sizes(avail_w, avail_h):
    """((min w, min h), (start w, start h)) for a screen with this much free room (DIP, title bar and frame
    included). 1100×700 is the designed minimum; a small or zoomed screen (1920×1080 at 150 %) gets less, never
    below 900×560."""
    room_w, room_h = avail_w - 16, avail_h - 40
    mw, mh = int(clamp(room_w, 900, 1100)), int(clamp(room_h, 560, 700))
    return (mw, mh), (max(mw, min(1480, room_w)), max(mh, min(920, room_h)))


def side_width(win_w):
    """The side panel is 500 px wide; in a window narrower than 1100 px it gives way, down to 360 px."""
    return 500 if win_w >= 1100 else max(360, 500 - (1100 - win_w))


def log_path():
    return os.path.join(data_dir(), "vidvsvid.log")


def scope_size(dims, box=480):
    """(w, h) the scopes read a picture of shape dims at: fitted inside box x box, at least 2 px each way."""
    dw, dh = dims
    k = box / max(dw, dh, 1)
    return max(2, int(round(dw * k))), max(2, int(round(dh * k)))


def shown_size(size, coded, dims):
    """The stored picture size (w, h) as it is shown on screen: with stretched pixels (HDV 1440x1080, DVD)
    mpv's display size `dims` differs from the stored `coded` size. Like mpv, the picture is only ever made
    bigger: wide pixels widen it, narrow pixels (720x480 at 8:9) make it taller (to an even number). Square
    pixels, or sizes not known yet, give `size` back."""
    if not (coded and dims and coded[0] and coded[1] and dims[1]):
        return tuple(size)
    par = (dims[0] / dims[1]) / (coded[0] / coded[1])
    if abs(par - 1.0) < 0.005:                  # rounding of mpv's display size, not a pixel shape
        return tuple(size)
    if par > 1.0:
        return max(2, int(round(size[0] * par / 2)) * 2), int(size[1])
    return int(size[0]), max(2, int(round(size[1] / par / 2)) * 2)


def _is_hdr(info):
    """An HDR picture of any kind, going by what is known of the video so far."""
    return bool(info and (info.transfer or getattr(info, "hdr", False)))


def _plain_failure(msg, fallback):
    """(one plain sentence, raw details or None). A job's error is either a plain sentence or raw FFmpeg output."""
    m = (msg or "").strip()
    if m and "\n" not in m and len(m) <= 200:
        return m, None
    return fallback, m or None


def _btn(icon=None, tip="", checkable=False, text="", w=None):
    b = QToolButton()
    if icon:
        b.setIcon(make_icon(icon))
        b.setIconSize(QSize(20, 20))
    if text:
        b.setText(text)
    b.setToolTip(tip)
    b.setCheckable(checkable)
    b.setFocusPolicy(Qt.NoFocus)
    if w:
        b.setFixedWidth(w)
    return b


def _nofocus(w):
    w.setFocusPolicy(Qt.NoFocus)
    return w


def _muted(text, wrap=True, caption=True):
    """A grey line. caption=True: an explanation not needed to do the work (12 px); caption=False: a status or a
    result that is read while working (body text, 13 px)."""
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setProperty("caption", caption)
    lab.setWordWrap(wrap)
    return lab


class _ClickBar(QFrame):
    """A bar that acts as one big button (the heading of the info panel): a click anywhere on it, except on a
    control inside it, toggles."""
    clicked = Signal()

    def mouseReleaseEvent(self, ev):
        if ev.button() == Qt.LeftButton and self.rect().contains(ev.position().toPoint()):
            self.clicked.emit()


class _DragEdge(QWidget):
    """A thin strip with a vertical-resize cursor: dragging it reports how far the pointer moved since the press
    (in pixels, down is positive); a double-click asks for the automatic size again."""
    pressed = Signal()
    moved = Signal(int)
    released = Signal()
    reset = Signal()

    def __init__(self, height=6, parent=None):
        super().__init__(parent)
        self.setFixedHeight(height)
        self.setCursor(Qt.SizeVerCursor)
        self.setToolTip("Drag to change the height of the details. Double-click for the automatic height.")
        self._y0 = None

    def mousePressEvent(self, ev):
        if ev.button() == Qt.LeftButton:
            self._y0 = ev.globalPosition().y()
            self.pressed.emit()
        ev.accept()

    def mouseMoveEvent(self, ev):
        if self._y0 is not None:
            self.moved.emit(int(round(ev.globalPosition().y() - self._y0)))
        ev.accept()

    def mouseReleaseEvent(self, ev):
        if self._y0 is not None and ev.button() == Qt.LeftButton:
            self._y0 = None
            self.released.emit()
        ev.accept()

    def mouseDoubleClickEvent(self, ev):
        self._y0 = None
        self.reset.emit()
        ev.accept()


class _ElideCombo(QComboBox):
    """A list whose shown item is shortened in the middle when the list is narrower than the text (long file
    names in a narrow side panel); the full text is in the item's tooltip. An item whose text ends in a file name
    split by util.name_parts (stored under NAME_PARTS) keeps the part that differs from the other names."""

    def paintEvent(self, _ev):
        p = QStylePainter(self)
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        r = self.style().subControlRect(QStyle.CC_ComboBox, opt, QStyle.SC_ComboBoxEditField, self)
        opt.currentText = self._shown_text(opt.currentText, max(10, r.width() - 4))
        p.drawComplexControl(QStyle.CC_ComboBox, opt)
        p.drawControl(QStyle.CE_ComboBoxLabel, opt)

    def _shown_text(self, text, width):
        fm = self.fontMetrics()
        parts = self.itemData(self.currentIndex(), NAME_PARTS) if self.currentIndex() >= 0 else None
        full = "".join(parts) if parts else ""
        if not full or not text.endswith(full):
            return fm.elidedText(text, Qt.ElideMiddle, width)
        lead = text[:len(text) - len(full)]              # "A · " stays whole
        return lead + util.fit_name(tuple(parts), width - fm.horizontalAdvance(lead), fm.horizontalAdvance)

    def showPopup(self):
        fm = self.view().fontMetrics()
        widest = max((fm.horizontalAdvance(self.itemText(i)) for i in range(self.count())), default=0)
        self.view().setMinimumWidth(widest + 40)       # the open list always shows every item in full
        super().showPopup()


class _FitCombo(_ElideCombo):
    """A toolbar list as wide as the item it shows ("RGB" is short, "Chroma Cb (blue-diff)" long), not as wide
    as its longest item, so the bar has room for the names in front of its lists."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.currentIndexChanged.connect(lambda _i: self.updateGeometry())

    def sizeHint(self):
        opt = QStyleOptionComboBox()
        self.initStyleOption(opt)
        fm = self.fontMetrics()
        inner = QSize(fm.horizontalAdvance(self.currentText()) + 6, fm.height())
        w = self.style().sizeFromContents(QStyle.CT_ComboBox, opt, inner, self).width()
        return QSize(w, super().sizeHint().height())

    def minimumSizeHint(self):
        return self.sizeHint()


def _scroll(widget):
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setFrameShape(QFrame.NoFrame)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)       # never sideways: the content fits the width
    sc.setWidget(widget)
    return sc


class MainWindow(QMainWindow):
    STATUS_HINT = ("Scroll to zoom · Drag to move · " + ("Shift-drag to measure a region · " if util.PRO_TOOLS else "")
                   + "Double-click for 100 % · F1–F5 change layout · 1, 2, 3 show one video · I and O mark a range")
    infoReady = Signal(int, object)
    metricsReady = Signal(object, object, str, object, str)
    detectedReady = Signal(str)
    gpuDecodeReady = Signal(bool)
    engineReady = Signal(bool)

    def __init__(self, paths=(), launched=None):
        super().__init__()
        self.setWindowTitle(f"VidVsVid {APP_VERSION}")
        scr = self.screen() or QGuiApplication.primaryScreen()
        ag = scr.availableGeometry() if scr else None
        (mw, mh), (iw, ih) = window_sizes(ag.width(), ag.height()) if ag else ((1100, 700), (1480, 920))
        self.resize(iw, ih)
        self.setMinimumSize(mw, mh)
        self.setAcceptDrops(True)        # files dropped on the bars or panels open like files dropped on the picture
        self.settings = make_settings()
        self._had_settings = bool(self.settings.allKeys())     # nothing saved yet = a fresh install (first-run tour)
        self._tour = None
        self.ffprobe, self.ffmpeg = self._resolve_tools()
        log.info("ffprobe: %s | ffmpeg: %s", self.ffprobe, self.ffmpeg)

        hw = self.settings.value("hwdec_mode", "", type=str)
        if hw not in ("auto-safe", "auto-copy", "no"):        # older versions stored an on/off switch
            hw = "auto-safe" if self.settings.value("hwdec", True, type=bool) else "no"
        self.hwdec = hw
        self.fast_scrub = self.settings.value("fast_scrub", True, type=bool)
        self.lighter_play = self.settings.value("lighter_play", True, type=bool)
        self.cscale = self.settings.value("cscale", "bilinear", type=str)
        self.tonemap = self.settings.value("tonemap", "auto", type=str).strip().lower()
        if self.tonemap not in [v for _l, v in TONEMAPS]:
            self.tonemap = "auto"
        self.slots = [Slot(i, hw, self.cscale, self.tonemap) for i in range(3)]
        self.infos = {0: None, 1: None, 2: None}
        self.packets = {0: None, 1: None, 2: None}
        self.crop_coded = {0: None, 1: None, 2: None}     # detected picture area in coded pixels
        self._np_crop_pending = set()
        self._bars_note = {}                 # slot -> ("auto", frames used) / ("frame", timecode) / "dark"
        self._bars_measured = set()          # slots whose whole-video bar measurement has finished
        self._bars_here = set()              # slots whose "Detect on this frame" measurement is running
        self._after_bars = None              # (action, its status label) waiting for running bar measurements
        self.quality = {}            # slot -> per-frame results of the whole-clip analysis
        self.quality_ref = None
        self.hdr_cache = {}          # slot -> (key, nits array)
        self.hdr_pending = {}
        self.hdr_failed = {}         # slot -> (path, key) of the last frame whose HDR values could not be read
        self.active_jobs = {}        # name -> Job
        self._align_busy = False     # Auto-align is working (its job, then the position match on screen)
        self._measuring = False      # "Measure this frame" is working
        self._measured = None        # (frame number, timecode) of the frame the cards show
        self._tour_side_on = False   # the tour's side-panel step shows the panel even with nothing open
        self._info_user_h = 0        # the info table's dragged height (0 = automatic)
        self._info_chosen = False    # the user has folded or opened the info panel at some point (setting saved)
        self._fps_pushed = None      # frame rate last given to the timeline, graph and clip results
        self._side_narrow = None     # the side panel's rows are arranged for a narrow panel
        self._closing = False        # the window is closing (late signals are ignored)
        self._gl_told = False        # the "graphics could not start" message was shown
        self._info_drag_h0 = None    # the info table's height when a drag of its edge began
        self._align_wait = 0         # Auto-align: ticks spent waiting for the picture to settle
        self._align_notes = []       # Auto-align: notes for its result line
        self._align_from = None      # what Auto-align started from (_align_basis)
        self._align_writing = False  # Auto-align is entering its own result (that must not stop it)
        self._offset_fps = 0.0       # the frame rate the time boxes count in (0 = none known yet)
        self._areas = [None, None, None]     # each video's picture area without its bars, as last used
        self._info_stream = {}       # slot -> the video track its details were read for
        self._score_hdr = {}         # slot -> whether the last score took it for HDR (see _on_info)
        self._tick_master = None     # the video the others followed at the last playback tick
        self._dark_tb = False        # the dark title bar was asked for
        self._forget_session()

        # playback state
        self.t = 0.0
        self.playing = False
        self.speed = 1.0
        self.loop = False
        self.in_t = None
        self.out_t = None
        self.audio_slot = 0
        self._was_playing = False
        self._pending_seek = None
        self._last_tick = time.monotonic()
        self._last_trim = {}
        self._waiting = set()         # playing, but this clip starts later on the timeline: parked on its first frame
        self._bf = None               # back-fill in progress (see _bf_start)
        self._resync_after = {}       # slot -> time before which no further corrective seek is issued
        self._prev_layout = None
        self._flicker_prev = None
        self._pending_session = None

        self.flicker_timer = QTimer(self)
        self.flicker_timer.timeout.connect(self._flicker_step)
        # after a seek while paused, keep re-drawing each video's current frame for a moment: mpv sometimes does not
        # announce the new frame, which would leave the old picture on screen
        self.settle_timer = QTimer(self)
        self.settle_timer.setInterval(60)
        self.settle_timer.timeout.connect(self._settle_tick)
        self._settle_until = 0.0
        self.bf_timer = QTimer(self)
        self.bf_timer.setInterval(10)
        self.bf_timer.timeout.connect(self._bf_tick)
        self.cache_timer = QTimer(self)        # watches paused navigations land, so their frames can be kept
        self.cache_timer.setInterval(10)
        self.cache_timer.timeout.connect(self._cache_tick)
        self.unmute_timer = QTimer(self)
        self.unmute_timer.setSingleShot(True)
        self.unmute_timer.timeout.connect(self._unmute)
        self.hdr_timer = QTimer(self)
        self.hdr_timer.setSingleShot(True)
        self.hdr_timer.setInterval(350)
        self.hdr_timer.timeout.connect(self._request_hdr)

        self.settings_dlg = SettingsDialog(self)
        d = self.settings_dlg
        for name in ("shell_chk", "recent_limit", "clear_recent_btn", "hw_combo", "hw_status",
                     "fast_scrub_chk", "lighter_chk", "cscale_combo", "tm_combo",
                     "default_audio", "default_volume", "default_filter", "bg_combo", "loupe_mag", "loupe_size",
                     "flicker_combo", "align_range", "vmaf_model", "bars_auto", "gpu_decode_chk",
                     "gpu_decode_note"):
            setattr(self, name, getattr(d, name))
        self.settings_save_timer = QTimer(self)        # Settings say "Changes apply immediately": save them soon too
        self.settings_save_timer.setSingleShot(True)
        self.settings_save_timer.setInterval(1000)
        self.settings_save_timer.timeout.connect(self._save_settings)
        self._build_ui()
        self._fit_side_panel()
        self.canvas.cal_store = (self._orientation_get, self._orientation_set)
        self._build_shortcuts()
        self._wire()
        self._restore_settings()
        self._watch_settings()
        wheel.guard(self.side)                # the wheel scrolls the side panel, never a value it passes over
        wheel.guard(self.settings_dlg)        # and the Settings window's pages
        self.settings_dlg.installEventFilter(self)    # its size is remembered when it closes
        self._guard_keys()
        self._update_actions()

        self.tick = QTimer(self)
        self.tick.setInterval(33)
        self.tick.timeout.connect(self._tick)
        self.tick.start()
        self.scrub_timer = QTimer(self)
        self.scrub_timer.setSingleShot(True)
        self.scrub_timer.setInterval(28)
        self.scrub_timer.timeout.connect(self._flush_scrub)
        self.scrub_exact_timer = QTimer(self)          # the exact frame once the scrub rests for a moment
        self.scrub_exact_timer.setSingleShot(True)
        self.scrub_exact_timer.setInterval(220)
        self.scrub_exact_timer.timeout.connect(self._scrub_exact)
        self.scope_timer = QTimer(self)
        self.scope_timer.setSingleShot(True)
        self.scope_timer.setInterval(140)
        self.scope_timer.timeout.connect(self._refresh_scopes)

        # files from the command line / Explorer's "Compare" entry arrive here, gathered for a moment so a
        # multi-file selection (one launch per file) becomes one comparison
        self._ext_pending = []
        self.ext_timer = QTimer(self)
        self.ext_timer.setSingleShot(True)
        self.ext_timer.setInterval(700)
        self.ext_timer.timeout.connect(self._flush_external)
        if paths:
            t0 = launched or time.time()
            QTimer.singleShot(0, lambda: self.receive_external(list(paths), t0))
        if IS_WIN:
            QTimer.singleShot(1500, self._refresh_shell_entry)

        # the update check runs in the background on every start; About and the status bar show where it stands
        self.updater = updates.UpdateChecker(self)
        self.updater.changed.connect(self._on_update_state)
        # the installer waits for this copy to close; closing waits until the open dialog has finished closing
        self.updater.installStarted.connect(lambda: QTimer.singleShot(0, self.close))
        QTimer.singleShot(3000, self.updater.check)
        QTimer.singleShot(900, self._first_start)
        QTimer.singleShot(2500, self._check_graphics)

    def _check_graphics(self):
        """If the picture area never got its graphics (no OpenGL at all: some remote sessions and virtual
        machines), say so on it. A failure during set-up has already left its own message there."""
        c = self.canvas
        if self.isVisible() and not c.gl_ok and not c.gl_error:
            log.error("the picture area has no OpenGL context")
            c.gl_error = "OpenGL could not be started"
            c.viewChanged.emit()

    # ---- how mpv's output is oriented on this GPU (measured once, then remembered)
    @staticmethod
    def _gpu_key(gl_id):
        import hashlib
        return "orientation/" + hashlib.sha1(gl_id.encode("utf-8", "replace")).hexdigest()[:16]

    def _orientation_get(self, gl_id):
        v = self.settings.value(self._gpu_key(gl_id), None)
        if v is None:
            return None
        return str(v).lower() in ("1", "true")

    def _orientation_set(self, gl_id, flip):
        self.settings.setValue(self._gpu_key(gl_id), bool(flip))

    # ================================================================ UI
    def _build_ui(self):
        root = QWidget()
        root.setObjectName("root")
        self.setCentralWidget(root)
        v = QVBoxLayout(root)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)

        # ---- top bar: files, layouts, zoom
        bar = QFrame()
        bar.setObjectName("bar")
        h = QHBoxLayout(bar)
        h.setContentsMargins(10, 8, 10, 6)
        h.setSpacing(8)
        self.menu_btn = _btn("menu", "Menu: files, sessions, settings, the tour and About")
        h.addWidget(self.menu_btn)
        self.chips = [SlotChip(i) for i in range(3)]
        for c in self.chips:
            h.addWidget(c)
        h.addSpacing(8)
        self.layout_group = QButtonGroup(self)
        self.layout_btns = {}
        names = {"side": "Side by side  (F1)", "stack": "Stacked  (F2)", "wipe": "Wipe / split  (F3)",
                 "diff": "Difference  (F4)", "single": "Single view – flip with 1 / 2 / 3  (F5)"}
        kinds = list(names)
        seg = QHBoxLayout()
        seg.setSpacing(0)
        for k, kind in enumerate(kinds):
            b = _btn(kind, names[kind], True)
            b.setObjectName("segL" if k == 0 else "segR" if k == len(kinds) - 1 else "seg")
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            b.setMinimumWidth(34)                      # never squeezed below its icon in a narrow window
            # the layout in use shows its name; the others stay icons (all five named would not fit at 1100 px)
            b.toggled.connect(lambda on, b=b, kind=kind: b.setText(LAYOUT_LABELS[kind] if on else ""))
            b.toggled.connect(lambda _on: self._fit_toolbar_words_soon())
            self.layout_group.addButton(b)
            self.layout_btns[kind] = b
            seg.addWidget(b)
        self.layout_group.setExclusive(True)
        h.addLayout(seg)
        self.wipe_dir_btn = _btn("wipe_v", WIPE_NAMES["v"] + "  (W to change)")
        self.wipe_dir_btn.setVisible(False)            # only meaningful in the Wipe layout
        self.layout_btns["wipe"].toggled.connect(self.wipe_dir_btn.setVisible)
        h.addWidget(self.wipe_dir_btn)
        h.addStretch(1)
        self.zoom_label = QLabel(ZOOM_AT_START)
        self.zoom_label.setObjectName("mono")
        self.zoom_label.setMinimumWidth(54)
        self.zoom_label.setAlignment(Qt.AlignCenter)
        self.fit_btn = _btn("fit", "Fit to window  (F)")
        self.one_btn = _btn("one", "100 % – one video pixel per screen pixel  (Z)")
        self.shot_btn = _btn("camera", "Save or copy a picture of the comparison  (Ctrl+S)")
        self.panel_btn = _btn("panel", "Show / hide the side panel  (F9)", True)
        self.settings_btn = _btn("gear", "Settings  (Ctrl+,)")
        for w in (self.zoom_label, self.fit_btn, self.one_btn, self.shot_btn, self.panel_btn, self.settings_btn):
            h.addWidget(w)
        self._bar_top = bar
        v.addWidget(bar)

        # ---- second bar: how the pixels are shown
        bar2 = QFrame()
        bar2.setObjectName("bar2")
        h2 = QHBoxLayout(bar2)
        h2.setContentsMargins(10, 4, 10, 6)
        h2.setSpacing(8)
        # each list has its name in front; in a narrow window the names step aside (_fit_toolbar_words) and the
        # tooltips still say what the lists are for
        self.filter_label = QLabel("Zoom filter")
        self.filter_label.setObjectName("muted")
        h2.addWidget(self.filter_label)
        self.filter_combo = _nofocus(_FitCombo())
        self.filter_combo.addItems(FILTERS)
        self.filter_combo.setToolTip("Zoom filter: how the pixels are drawn when you zoom in")
        h2.addWidget(self.filter_combo)
        self.channel_label = QLabel("Channel")
        self.channel_label.setObjectName("muted")
        h2.addWidget(self.channel_label)
        self.channel_combo = _nofocus(_FitCombo())
        self.channel_combo.addItems(CHANNELS)
        self.channel_combo.setToolTip("Channel: show one color channel in grayscale  (C / Shift+C).\n"
                                      "The chroma channels make 4:2:0 vs 4:2:2 and chroma smearing easy to see.")
        h2.addWidget(self.channel_combo)
        lab = QLabel("Artifacts")
        lab.setObjectName("muted")
        h2.addWidget(lab)
        self._list_labels = [self.filter_label, self.channel_label, lab]     # step aside last (_fit_toolbar_words)
        self.enh_combo = _nofocus(_FitCombo())
        self.enh_combo.addItems(ENHANCE)
        self.enh_combo.setToolTip(
            "Exaggerate compression artifacts  (E / Shift+E)\n"
            "• Detail boost – strong sharpening: ringing, mosquito noise and blocking jump out\n"
            "• High-pass – only the fine detail on gray: noise, smearing and blocks become texture\n"
            "• Block edges – colors the 8×8 block boundaries that are stronger than the picture around them\n"
            "• Banding – stretches gentle gradients so steps and posterization show up\n"
            "Works best zoomed in to 100 % or more.")
        h2.addWidget(self.enh_combo)
        self.enh_caption = QLabel("Strength")         # the slider and its value only show while Artifacts is on
        self.enh_caption.setObjectName("muted")
        self.enh_slider = _nofocus(QSlider(Qt.Horizontal))
        self.enh_slider.setRange(0, 100)
        self.enh_slider.setFixedWidth(90)
        self.enh_slider.setToolTip("Artifact amplifier strength")
        self.enh_label = QLabel("×4")
        self.enh_label.setObjectName("mono")
        self.enh_label.setMinimumWidth(34)
        self.enh_label.setToolTip("Artifact amplifier strength")
        h2.addWidget(self.enh_caption)
        h2.addWidget(self.enh_slider)
        h2.addWidget(self.enh_label)
        self._list_labels.append(self.enh_caption)     # steps aside too (shown only while Artifacts is on)
        sep = QFrame()
        sep.setFixedWidth(1)
        sep.setStyleSheet(f"background:{theme.BORDER};")
        h2.addWidget(sep)
        self.grid_btn = _btn("grid", "Pixel grid at high zoom  (G)", True)
        self.hud_btn = _btn("hud", "Labels on the picture  (H)", True)
        self.pix_btn = _btn("pixel", "Pixel values under the pointer  (P)", True)
        self.loupe_btn = _btn("loupe", "Magnifier loupe in every pane  (Q)\nAlt + mouse wheel changes the magnification",
                              True)
        self.flicker_btn = _btn("flicker", "Automatic A/B flicker between the videos  (T)", True)
        self.bars_btn = _btn("bars", "Ignore black bars – compare only the picture area  (B)", True)
        self._word_btns = []                           # icon + word when there is room (_fit_toolbar_words)
        for b, word in ((self.grid_btn, "Grid"), (self.hud_btn, "Labels"), (self.pix_btn, "Values"),
                        (self.loupe_btn, "Loupe"), (self.flicker_btn, "Flicker"), (self.bars_btn, "Bars")):
            b.setText(word)
            b.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            self._word_btns.append(b)
            h2.addWidget(b)
        h2.addStretch(1)
        self.roi_btn = QPushButton("Clear region")
        self.roi_btn.setFocusPolicy(Qt.NoFocus)
        self.roi_btn.setToolTip("A measure region is active (Shift-drag to draw one). Click to clear it.")
        self.roi_btn.hide()
        h2.addWidget(self.roi_btn)
        self._bar_view = bar2
        v.addWidget(bar2)

        # ---- middle
        mid = QHBoxLayout()
        mid.setContentsMargins(0, 0, 0, 0)
        mid.setSpacing(0)
        self.canvas = GLCanvas(self.slots)
        self.overlay = Overlay(self.canvas, lambda i: self.infos.get(i), self.frame_text, self.nits_at,
                               self.overlay_status)
        left = QVBoxLayout()                           # the picture, and under it the info table (same width, so
        left.setContentsMargins(0, 0, 0, 0)            # each video's values can sit under its own picture)
        left.setSpacing(0)
        left.addWidget(self.canvas, 1)
        self.info_panel = self._build_info()
        left.addWidget(self.info_panel)
        mid.addLayout(left, 1)
        self.side = self._build_side()
        mid.addWidget(self.side)
        v.addLayout(mid, 1)
        self.canvas.installEventFilter(self)           # its size decides how tall the info table may be

        # ---- per-frame graph
        self.graph = GraphStrip()
        self.graph.hide()
        v.addWidget(self.graph)

        # ---- transport
        tr = QFrame()
        tr.setObjectName("transport")
        tv = QVBoxLayout(tr)
        tv.setContentsMargins(12, 6, 12, 6)
        tv.setSpacing(0)
        self._tl_row = QHBoxLayout()                   # holds the timeline in a narrow window (_fit_narrow)
        self._tl_row.setContentsMargins(0, 0, 0, 0)
        tv.addLayout(self._tl_row)
        t = QHBoxLayout()
        t.setContentsMargins(0, 0, 0, 0)
        t.setSpacing(8)
        tv.addLayout(t)
        self._transport_row = t
        self._narrow = False
        self._two_rows = False
        self.prev_btn = _btn("prev", "Previous frame  (←  or  ,)")
        self.play_btn = _btn("play", "Play / pause  (Space)")
        self.next_btn = _btn("next", "Next frame  (→  or  .)")
        for b in (self.prev_btn, self.play_btn, self.next_btn):
            t.addWidget(b)
        # hold buttons: freeze one video on its frame while the others play / step / scrub. Worded "Hold A", set
        # apart from the play controls, so they do not read as more pause buttons.
        t.addSpacing(6)
        self.hold_btns = []
        for i in range(3):
            col = theme.SLOT_COLORS[i]
            b = _btn(None, f"Hold {theme.SLOT_NAMES[i]} on this frame  (Ctrl+{i + 1})\n"
                           f"{theme.SLOT_NAMES[i]} stays frozen while the other videos play, step and scrub. "
                           "Release it and it plays on from the frame it was held on.", True,
                     text=f"Hold {theme.SLOT_NAMES[i]}")
            b.setStyleSheet(f"QToolButton{{padding:4px 7px;font-weight:600;}}"
                            f"QToolButton:checked{{background:{col};color:#0B0D11;border-color:{col};}}")
            b.hide()
            self.hold_btns.append(b)
            t.addWidget(b)
        self.timeline = Timeline()
        self.timeline.setMinimumWidth(120)
        t.addWidget(self.timeline, 1)
        self._tl_index = t.indexOf(self.timeline)
        self.time_label = QLabel("00:00:00:00")
        self.time_label.setObjectName("mono")
        self.time_label.setMinimumWidth(TIME_MIN_WIDE)
        self.time_label.setAlignment(Qt.AlignCenter)
        t.addWidget(self.time_label)
        self.speed_combo = _nofocus(QComboBox())
        for s in SPEEDS:
            self.speed_combo.addItem(f"{s:g}×", s)
        self.speed_combo.setCurrentIndex(SPEEDS.index(1.0))
        self.speed_combo.setToolTip("Playback speed")
        t.addWidget(self.speed_combo)
        self.loop_btn = _btn(None, "Loop – between the In and Out points when they are set  (L)", True, text="⟲ Loop")
        t.addWidget(self.loop_btn)
        self.graph_btn = _btn(None, ("Per-frame graph: bit rate, and VMAF / PSNR / SSIM after a whole-clip analysis  "
                                     if util.PRO_TOOLS else "Per-frame graph: bit rate of every video  ")
                              + "(Ctrl+G)", True, text="Graph")
        t.addWidget(self.graph_btn)
        self.audio_combo = _nofocus(QComboBox())
        self.audio_combo.addItems(["Audio: A", "Audio: B", "Audio: C", "Audio: off"])
        self.audio_combo.setToolTip("Which video's sound you hear")
        t.addWidget(self.audio_combo)
        self.vol = _nofocus(QSlider(Qt.Horizontal))
        self.vol.setRange(0, 100)
        self.vol.setValue(80)
        self.vol.setFixedWidth(80)
        t.addWidget(self.vol)
        v.addWidget(tr)

        self.status = self.statusBar()
        self.update_chip = about.update_chip()           # shown only while a newer version is ready
        self.update_chip.clicked.connect(self.show_about)
        self.status.addPermanentWidget(self.update_chip)
        self.status.showMessage(self.STATUS_HINT)

    def _build_info(self):
        """The info panel under the videos: what each file is, every video's values under its own picture. Shown
        while a video is open; its heading folds the table away (F8). Sized and lined up by `_fit_info`."""
        panel = QFrame()
        panel.setObjectName("info")
        v = QVBoxLayout(panel)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        # drag edge between the picture and the panel: sets the table's height (double-click: automatic again)
        self.info_edge = _DragEdge(6)
        self.info_edge.pressed.connect(self._info_drag_start)
        self.info_edge.moved.connect(self._info_drag_move)
        self.info_edge.released.connect(self._info_drag_end)
        self.info_edge.reset.connect(self._info_drag_reset)
        v.addWidget(self.info_edge)
        tip = "Show / hide the details of the files  (F8)"
        head = _ClickBar()
        head.setObjectName("infoHead")
        head.setFixedHeight(34)
        head.setCursor(Qt.PointingHandCursor)
        head.setToolTip(tip)
        hh = QHBoxLayout(head)
        hh.setContentsMargins(10, 0, 14, 0)
        hh.setSpacing(8)
        self.info_arrow = QLabel()
        self.info_arrow.setFixedSize(18, 18)
        self._info_arrows = {on: make_icon("chev_down" if on else "chev_right", 18).pixmap(QSize(18, 18))
                             for on in (True, False)}
        title = QLabel("Info")
        title.setObjectName("h")
        self.diff_count_label = QLabel("")
        self.diff_count_label.setObjectName("muted")
        self.only_diff = _nofocus(QCheckBox("Only show differences"))
        self.only_diff.setCursor(Qt.ArrowCursor)
        hh.addWidget(self.info_arrow)
        hh.addWidget(title)
        hh.addSpacing(6)
        hh.addWidget(self.diff_count_label)
        hh.addStretch(1)
        hh.addWidget(self.only_diff)
        self.info_head = head
        v.addWidget(head)

        self.info_body = QWidget()
        bv = QVBoxLayout(self.info_body)
        bv.setContentsMargins(0, 0, 0, 0)
        bv.setSpacing(0)
        self.meta_table = MetadataTable()
        self.info_cols = InfoHeader(self.meta_table)
        bv.addWidget(self.info_cols)
        bv.addWidget(self.meta_table)
        self.meta_hint = _muted("")
        self.meta_hint.setContentsMargins(16, 6, 14, 6)
        self.meta_hint.hide()
        bv.addWidget(self.meta_hint)
        v.addWidget(self.info_body)
        self._info_open = True
        self._info_timer = QTimer(self)                # one fit after a burst of size changes
        self._info_timer.setSingleShot(True)
        self._info_timer.setInterval(0)
        self._info_timer.timeout.connect(self._fit_info)
        panel.hide()                                   # nothing open yet: the picture area says what to do first
        return panel

    def _build_side(self):
        side = QFrame()
        side.setObjectName("side")
        side.setFixedWidth(side_width(self.width()))     # narrower in a small window (_fit_side_panel)
        lay = QVBoxLayout(side)
        lay.setContentsMargins(0, 0, 0, 0)
        self.tabs = QTabWidget()
        self.tabs.setFocusPolicy(Qt.NoFocus)
        self.tabs.tabBar().setFocusPolicy(Qt.NoFocus)
        lay.addWidget(self.tabs)

        # ---- Analyze tab
        an = QWidget()
        av = QVBoxLayout(an)
        av.setContentsMargins(8, 10, 8, 10)            # with 13 px text the full Score row just fits a 440 px panel
        av.setSpacing(10)

        gs = QGroupBox("Quality score – no original needed")
        fs = QGridLayout(gs)
        fs.setHorizontalSpacing(4)
        fs.setColumnStretch(0, 1)       # Score videos takes the width, Cancel sits at its right
        self.score_intro = _muted(SCORE_INTRO)          # steps aside for a score and its result (_update_score_intro)
        fs.addWidget(self.score_intro, 0, 0, 1, 2)
        self.score_btn = QPushButton("Score videos  (Ctrl+K)")
        self.score_btn.setObjectName("primary")         # the panel's main action
        self.score_btn.setFocusPolicy(Qt.NoFocus)
        self.score_btn.setToolTip("\n".join(textwrap.wrap(SCORE_INTRO, 64)) + "  (Ctrl+K)")
        fs.addWidget(self.score_btn, 1, 0)
        self.score_cancel = QPushButton("Cancel")
        self.score_cancel.setFocusPolicy(Qt.NoFocus)
        self.score_cancel.setEnabled(False)
        fs.addWidget(self.score_cancel, 1, 1)
        self.score_progress = QProgressBar()
        self.score_progress.setRange(0, 1000)
        self.score_progress.setTextVisible(False)
        self.score_progress.setFixedHeight(6)
        self.score_progress.hide()
        fs.addWidget(self.score_progress, 3, 0, 1, 2)
        self.score_status = _muted("", caption=False)
        fs.addWidget(self.score_status, 4, 0, 1, 2)
        self.score_view = ScoreView()
        fs.addWidget(self.score_view, 5, 0, 1, 2)
        av.addWidget(gs)

        # "Measure this frame" and "Whole clip" are Pro tools, hidden for now (util.PRO_TOOLS): they are still
        # built so their code keeps working, inside frame_tools and clip_group, which stay hidden. Without them the
        # Reference choice moves into the Difference view, the one other place that uses it (_build_side, tools tab).
        self.frame_tools = QWidget()
        av_pro = QVBoxLayout(self.frame_tools)
        av_pro.setContentsMargins(0, 0, 0, 0)
        av_pro.setSpacing(10)
        av.addWidget(self.frame_tools)
        self.frame_tools.setVisible(util.PRO_TOOLS)
        av_main, av = av, av_pro

        row = QHBoxLayout()
        self.ref_label = QLabel("Reference")
        self.ref_combo = _nofocus(_ElideCombo())
        if util.PRO_TOOLS:
            row.addWidget(self.ref_label)
        self.ref_combo.addItems(["A", "B", "C"])         # "A · Delivery.mkv" once open (_update_slot_names)
        self.ref_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.ref_combo.setMinimumContentsLength(6)
        self.ref_combo.setToolTip("Metrics and the Difference view compare the others against this video"
                                  if util.PRO_TOOLS else "The Difference view compares the others against this video")
        if util.PRO_TOOLS:
            row.addWidget(self.ref_combo, 1)
        else:
            row.addStretch(1)
        self.measure_btn = QPushButton("Measure this frame  (M)")
        self.measure_btn.setFocusPolicy(Qt.NoFocus)
        self.measure_btn.setToolTip("Measures the frame on screen against the reference  (M)")
        row.addWidget(self.measure_btn)
        av.addLayout(row)
        self.measure_status = _muted("", caption=False)   # why Measure did not run, right under its button
        self.measure_status.setProperty("hideEmpty", True)
        self.measure_status.hide()
        av.addWidget(self.measure_status)
        rrow = QHBoxLayout()
        self.region_label = _muted("Region: whole picture  ·  Shift-drag on the video to measure only a region", True)
        rrow.addWidget(self.region_label, 1)
        self.region_clear = QPushButton("Clear")
        self.region_clear.setFocusPolicy(Qt.NoFocus)
        self.region_clear.setEnabled(False)
        rrow.addWidget(self.region_clear)
        av.addLayout(rrow)
        self.metrics_view = MetricsView()
        av.addWidget(self.metrics_view)
        av = av_main

        gq = self.clip_group = QGroupBox("Whole clip – every frame")
        gq.setVisible(util.PRO_TOOLS)
        fq = QGridLayout(gq)
        self.engine_label = _muted("")
        fq.addWidget(self.engine_label, 0, 0, 1, 3)
        fq.addWidget(QLabel("Range"), 1, 0)
        self.clip_range = _nofocus(QComboBox())
        self.clip_range.addItems(["Whole clip", "Between In and Out points"])
        fq.addWidget(self.clip_range, 1, 1, 1, 2)
        fq.addWidget(QLabel("Speed"), 2, 0)
        self.clip_speed = _nofocus(QComboBox())
        for label, _n in CLIP_SPEEDS:
            self.clip_speed.addItem(label)
        self.clip_speed.setToolTip("VMAF can skip frames to finish faster; PSNR / SSIM always use every frame")
        fq.addWidget(self.clip_speed, 2, 1, 1, 2)
        self.clip_btn = QPushButton("Analyze whole clip  (Ctrl+R)")
        self.clip_btn.setFocusPolicy(Qt.NoFocus)
        self.clip_btn.setToolTip("VMAF, PSNR and SSIM for every frame against the reference  (Ctrl+R)")
        self.clip_cancel = QPushButton("Cancel")
        self.clip_cancel.setFocusPolicy(Qt.NoFocus)
        self.clip_cancel.setEnabled(False)
        fq.addWidget(self.clip_btn, 3, 0, 1, 2)
        fq.addWidget(self.clip_cancel, 3, 2)
        self.clip_progress = QProgressBar()
        self.clip_progress.setRange(0, 1000)
        self.clip_progress.setTextVisible(False)
        self.clip_progress.setFixedHeight(6)
        self.clip_progress.hide()
        fq.addWidget(self.clip_progress, 4, 0, 1, 3)
        self.clip_status = _muted("", caption=False)
        fq.addWidget(self.clip_status, 5, 0, 1, 3)
        self.clip_view = ClipQualityView()
        fq.addWidget(self.clip_view, 6, 0, 1, 3)
        av.addWidget(gq)

        srow = QHBoxLayout()
        self.scopes_chk = _nofocus(QCheckBox("Live scopes"))
        self.scopes_chk.setChecked(True)
        self.scope_sqrt = _nofocus(QCheckBox("Boost histogram"))
        srow.addWidget(self.scopes_chk)
        srow.addWidget(self.scope_sqrt)
        srow.addStretch(1)
        av.addLayout(srow)
        self.scopes = ScopesWidget()
        av.addWidget(self.scopes)
        av.addStretch(1)
        self.analyze_scroll = _scroll(an)
        self.tabs.addTab(self.analyze_scroll, "Analyze")

        # ---- Tune tab
        tune = QWidget()
        tv = QVBoxLayout(tune)
        tv.setContentsMargins(8, 10, 8, 10)
        tv.setSpacing(10)

        g3 = QGroupBox("Sync && align each video")
        f3 = QGridLayout(g3)
        f3.addWidget(QLabel(""), 0, 0)
        for c, name in enumerate(["Time (frames)", "Shift X (px)", "Shift Y (px)"]):
            f3.addWidget(_muted(name, False), 0, 1 + c)
        self.off_t, self.off_x, self.off_y = [], [], []
        for i in range(3):
            badge = QLabel(theme.SLOT_NAMES[i])
            badge.setFixedSize(22, 22)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(f"background:{theme.SLOT_COLORS[i]};color:#0B0D11;border-radius:11px;font-weight:700;")
            st = QSpinBox()
            st.setRange(-1000000, 1000000)
            st.setToolTip("Shift this clip in time: + shows later frames of this clip, − earlier ones")
            sx = QDoubleSpinBox()
            sy = QDoubleSpinBox()
            for s in (sx, sy):
                s.setRange(-2000, 2000)
                s.setDecimals(1)
                s.setSingleStep(0.5)
            for s in (st, sx, sy):                   # narrower than their longest value in a narrow panel
                s.setMinimumWidth(72)
                s.setSizePolicy(QSizePolicy.Preferred, s.sizePolicy().verticalPolicy())
            self.off_t.append(st)
            self.off_x.append(sx)
            self.off_y.append(sy)
            f3.addWidget(badge, 1 + i, 0)
            f3.addWidget(st, 1 + i, 1)
            f3.addWidget(sx, 1 + i, 2)
            f3.addWidget(sy, 1 + i, 3)
        self.align_btn = QPushButton("Auto-align time && position  (Ctrl+Shift+A)")
        self.align_btn.setFocusPolicy(Qt.NoFocus)
        self.align_btn.setToolTip("Lines up the timing by matching movement around this point, then lines up the "
                                  "position on this frame.  (Ctrl+Shift+A)")
        f3.addWidget(self.align_btn, 4, 0, 1, 3)
        self.reset_align = QPushButton("Reset")
        self.reset_align.setFocusPolicy(Qt.NoFocus)
        f3.addWidget(self.reset_align, 4, 3)
        # while Auto-align works: its progress, and Cancel right under Reset (same column: no extra width)
        self.align_progress = QProgressBar()
        self.align_progress.setRange(0, 1000)
        self.align_progress.setTextVisible(False)
        self.align_progress.setFixedHeight(6)
        self.align_progress.hide()
        f3.addWidget(self.align_progress, 5, 0, 1, 3, Qt.AlignVCenter)
        self.align_cancel = QPushButton("Cancel")
        self.align_cancel.setFocusPolicy(Qt.NoFocus)
        self.align_cancel.setEnabled(False)
        f3.addWidget(self.align_cancel, 5, 3)
        self.align_status = _muted("", caption=False)
        f3.addWidget(self.align_status, 6, 0, 1, 4)
        tv.addWidget(g3)

        gb = QGroupBox("Black bars")
        fb = QGridLayout(gb)
        self.bars_chk = _nofocus(QCheckBox("Ignore black bars (letterbox / pillarbox)  –  B"))
        fb.addWidget(self.bars_chk, 0, 0, 1, 2)
        self.bars_labels = []
        for i in range(3):
            badge = QLabel(theme.SLOT_NAMES[i])
            badge.setFixedSize(22, 22)
            badge.setAlignment(Qt.AlignCenter)
            badge.setStyleSheet(f"background:{theme.SLOT_COLORS[i]};color:#0B0D11;border-radius:11px;font-weight:700;")
            lab = _muted("—", caption=False)       # long results wrap in a narrow panel
            self.bars_labels.append(lab)
            fb.addWidget(badge, 1 + i, 0)
            fb.addWidget(lab, 1 + i, 1)
        self.bars_redetect = QPushButton("Detect on this frame  (Shift+B)")
        self.bars_redetect.setFocusPolicy(Qt.NoFocus)
        self.bars_redetect.setToolTip("Measures the black bars on the frame you are looking at, in every video  "
                                      "(Shift+B)")
        fb.addWidget(self.bars_redetect, 4, 0, 1, 2)
        fb.addWidget(_muted("Bars are measured from frames spread across each video. If the result is not what "
                            "you want, pause on a bright shot and press Detect on this frame (also on the "
                            "right-click menu of the picture); that result is kept until you detect again or open "
                            "another file. With bars ignored, the picture areas are lined up and scaled to each "
                            "other, and all metrics skip the bars."), 5, 0, 1, 2)
        tv.addWidget(gb)

        g1 = QGroupBox("Difference view")
        f1 = QGridLayout(g1)
        self.style_combo = _nofocus(_ElideCombo())      # its longest item is shortened in a narrow panel
        self.style_combo.addItems(DIFF_STYLES)
        self.style_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.style_combo.setMinimumContentsLength(12)
        self.gain_slider = _nofocus(QSlider(Qt.Horizontal))
        self.gain_slider.setRange(0, 100)           # log scale 1..64
        self.gain_label = QLabel("×8")
        self.thresh_spin = QDoubleSpinBox()
        self.thresh_spin.setRange(1, 255)
        self.thresh_spin.setValue(4)
        self.thresh_spin.setSuffix(" / 255")
        o = 0
        if not util.PRO_TOOLS:                       # the Reference choice lives here while the Pro tools are hidden
            f1.addWidget(self.ref_label, 0, 0)
            f1.addWidget(self.ref_combo, 0, 1, 1, 2)
            o = 1
        f1.addWidget(QLabel("Style"), o, 0)
        f1.addWidget(self.style_combo, o, 1, 1, 2)
        f1.addWidget(QLabel("Gain"), o + 1, 0)
        f1.addWidget(self.gain_slider, o + 1, 1)
        f1.addWidget(self.gain_label, o + 1, 2)
        f1.addWidget(QLabel("Highlight above"), o + 2, 0)
        f1.addWidget(self.thresh_spin, o + 2, 1, 1, 2)
        tv.addWidget(g1)

        gp = QGroupBox("Picture")
        fp = QVBoxLayout(gp)
        self.flip_chk = _nofocus(QCheckBox("Flip picture vertically"))
        fp.addWidget(self.flip_chk)
        fp.addWidget(_muted("Only if the videos look upside down."))
        self._tune_grid = f3
        tv.addWidget(gp)
        tv.addWidget(_muted("Tip: in the Difference view, nudge the shift values until the image goes black – that "
                            "shows how far one export is offset from the other. Or let Auto-align do it.  "
                            "Decoding, loupe, flicker, " + ("VMAF " if util.PRO_TOOLS else "")
                            + "and FFmpeg options are in Settings (Ctrl+,)."))
        tv.addStretch(1)
        self.tune_scroll = _scroll(tune)
        self.tabs.addTab(self.tune_scroll, "Tune")
        return side

    def _build_shortcuts(self):
        """Every key of the main window. Each one must also be listed in shortcut_groups (a test checks)."""
        self.shortcut_keys = []

        def sc(key, fn):
            s = QShortcut(QKeySequence(key), self)
            s.setContext(Qt.WindowShortcut)
            s.activated.connect(fn)
            self.shortcut_keys.append(key)

        sc("Space", self.toggle_play)
        sc("Left", lambda: self.step(-1))
        sc("Right", lambda: self.step(1))
        sc(",", lambda: self.step(-1))
        sc(".", lambda: self.step(1))
        sc("Shift+Left", lambda: self.jump(-1.0))
        sc("Shift+Right", lambda: self.jump(1.0))
        sc("Ctrl+Left", lambda: self.jump(-10.0))
        sc("Ctrl+Right", lambda: self.jump(10.0))
        sc("Home", lambda: self.seek_all(self.in_t or 0.0))
        sc("End", lambda: self.seek_all(self.out_t if self.out_t is not None else max(0.0, self.duration() - 0.05)))
        sc("L", lambda: self.loop_btn.toggle())
        sc("I", self.mark_in)
        sc("O", self.mark_out)
        sc("X", self.clear_inout)
        for k, kind in enumerate(["side", "stack", "wipe", "diff", "single"]):
            sc(f"F{k + 1}", lambda kind=kind: self.set_layout(kind))
        for i in range(3):
            sc(str(i + 1), lambda i=i: self.flip_to(i))
        for i in range(3):
            sc(f"Ctrl+{i + 1}", lambda i=i: self.toggle_hold(i))
        sc("Ctrl+0", self.release_all_holds)
        sc("Tab", self._on_tab)
        sc("W", self.cycle_wipe_dir)
        sc("F", self.canvas.fit)
        sc("Z", self._toggle_one)
        sc("+", lambda: self.canvas.nudge_zoom(1.25))
        sc("=", lambda: self.canvas.nudge_zoom(1.25))
        sc("-", lambda: self.canvas.nudge_zoom(0.8))
        sc("G", self.grid_btn.toggle)
        sc("H", self.hud_btn.toggle)
        sc("P", self.pix_btn.toggle)
        sc("Q", self.loupe_btn.toggle)
        sc("T", self.flicker_btn.toggle)
        sc("B", self.bars_btn.toggle)
        sc("Shift+B", self.detect_bars_here)
        sc("C", lambda: self._cycle_combo(self.channel_combo, 1))
        sc("Shift+C", lambda: self._cycle_combo(self.channel_combo, -1))
        sc("E", lambda: self._cycle_combo(self.enh_combo, 1))
        sc("Shift+E", lambda: self._cycle_combo(self.enh_combo, -1))
        sc("F9", self._toggle_panel)
        sc("F8", self.toggle_info)
        sc("Ctrl+,", self.open_settings)
        if util.PRO_TOOLS:
            sc("M", self.measure)
            sc("Ctrl+R", self.analyze_clip)
        sc("Ctrl+K", self.score_videos)
        sc("Ctrl+G", self.graph_btn.toggle)
        sc("Ctrl+Shift+A", self.auto_align)
        sc("[", lambda: self._bump_gain(1 / 1.5))
        sc("]", lambda: self._bump_gain(1.5))
        sc("F11", self.toggle_fullscreen)
        sc("Esc", self._escape)
        sc("Ctrl+O", self.open_next)
        sc("Ctrl+Shift+O", self.open_session_dialog)
        sc("Ctrl+Alt+S", self.save_session)
        sc("Ctrl+S", self.save_view)
        sc("Ctrl+Shift+S", self.save_native)
        sc("Ctrl+/", self.show_shortcuts)

    @staticmethod
    def _key_label(key):
        """A key as the shortcuts list writes it: "Shift+Left" → "Shift+←"."""
        parts = key.split("+") if key != "+" else ["+"]
        return "+".join(KEY_NAMES.get(p, p) for p in parts)

    def shortcut_groups(self):
        """[(group, [(keys, what it does)])] for the Keyboard shortcuts window: every key of _build_shortcuts.
        Several keys for one action are separated by " / "."""
        k = self._key_label
        return [
            ("Playback", [
                ("Space", "Play or pause"),
                (f"{k('Left')} / ,", "Previous frame"),
                (f"{k('Right')} / .", "Next frame"),
                (k("Shift+Left"), "Back 1 second"),
                (k("Shift+Right"), "Forward 1 second"),
                (k("Ctrl+Left"), "Back 10 seconds"),
                (k("Ctrl+Right"), "Forward 10 seconds"),
                ("Home", "Go to the start (the In point when set)"),
                ("End", "Go to the end (the Out point when set)"),
                ("I / O", "Mark the In or Out point"),
                ("X", "Clear the In and Out points"),
                ("L", "Loop"),
                ("Ctrl+1", "Hold A on its frame"),
                ("Ctrl+2", "Hold B on its frame"),
                ("Ctrl+3", "Hold C on its frame"),
                ("Ctrl+0", "Release all held videos"),
            ]),
            ("View", [
                ("F1", "Side by side"),
                ("F2", "Stacked"),
                ("F3", "Wipe"),
                ("F4", "Difference"),
                ("F5", "Single video"),
                ("1 / 2 / 3", "Show only A, B or C (again: back)"),
                ("Tab", "Show the next video"),
                ("W", "Change the wipe direction"),
                ("F", "Fit to window"),
                ("Z", "100 % – one video pixel per screen pixel"),
                ("+ / = / -", "Zoom in or out"),
                ("G", "Pixel grid at high zoom"),
                ("H", "Labels on the picture"),
                ("P", "Pixel values under the pointer"),
                ("Q", "Magnifier loupe"),
                ("T", "Flicker between the videos"),
                ("C / Shift+C", "Next or previous color channel"),
                ("E / Shift+E", "Next or previous artifact amplifier"),
                ("[ / ]", "Less or more gain in the Difference view"),
                ("F8", "Show or hide the details under the videos"),
                ("F9", "Show or hide the side panel"),
                ("F11", "Full screen"),
                ("Esc", "Leave full screen, stop flicker" + (", clear region" if util.PRO_TOOLS else "")),
            ]),
            ("Measure and compare", [
                *([("M", "Measure this frame")] if util.PRO_TOOLS else []),
                ("Ctrl+K", "Score videos"),
                *([("Ctrl+R", "Analyze whole clip")] if util.PRO_TOOLS else []),
                ("Ctrl+G", "Per-frame graph"),
                ("Ctrl+Shift+A", "Auto-align time and position"),
                ("B", "Ignore black bars"),
                ("Shift+B", "Detect black bars on this frame"),
            ]),
            ("Files and windows", [
                ("Ctrl+O", "Open a video"),
                ("Ctrl+Shift+O", "Open a session"),
                ("Ctrl+Alt+S", "Save the session"),
                ("Ctrl+S", "Save a picture of the comparison"),
                ("Ctrl+Shift+S", "Save the frames at full quality"),
                ("Ctrl+,", "Settings"),
                ("Ctrl+/", "This list of keyboard shortcuts"),
                ("Alt+F4", "Exit"),
            ]),
        ]

    def show_shortcuts(self):
        """The Keyboard shortcuts window (☰ menu, Ctrl+/)."""
        about.shortcuts(self, self.shortcut_groups())

    def show_guide(self):
        """The user guide: the same as About's "User guide" (it needs nothing from the About window itself)."""
        about.AboutDialog._guide(self)

    def _wire(self):
        c = self.canvas
        for i, chip in enumerate(self.chips):
            chip.openClicked.connect(self.open_dialog)
            chip.clearClicked.connect(self.clear_slot)
        for kind, b in self.layout_btns.items():
            b.clicked.connect(lambda _=False, kind=kind: self.set_layout(kind))
        self.wipe_dir_btn.clicked.connect(self.cycle_wipe_dir)
        self.filter_combo.currentIndexChanged.connect(self._on_filter)
        self.channel_combo.currentIndexChanged.connect(self._on_channel)
        self.enh_combo.currentIndexChanged.connect(self._on_enhance)
        self.enh_slider.valueChanged.connect(self._on_enh_gain)
        self.grid_btn.toggled.connect(self._on_grid)
        self.hud_btn.toggled.connect(self._on_hud)
        self.pix_btn.toggled.connect(self._on_pix)
        self.loupe_btn.toggled.connect(self._on_loupe)
        self.flicker_btn.toggled.connect(self._on_flicker)
        self.bars_btn.toggled.connect(self._on_bars)
        self.bars_chk.toggled.connect(self.bars_btn.setChecked)
        self.bars_redetect.clicked.connect(self.detect_bars_here)
        self.roi_btn.clicked.connect(self.clear_roi)
        self.region_clear.clicked.connect(self.clear_roi)
        self.fit_btn.clicked.connect(c.fit)
        self.one_btn.clicked.connect(lambda: c.actual_pixels(None))
        self.panel_btn.toggled.connect(lambda _on: self._update_side_visible())     # the user's preference
        menu = QMenu(self)
        menu.setToolTipsVisible(True)                  # a greyed-out item says why (_update_actions)
        self.act_save_view = menu.addAction("Save comparison image…\tCtrl+S", self.save_view)
        self.act_save_native = menu.addAction("Save native frames (16-bit PNG per video)…\tCtrl+Shift+S",
                                              self.save_native)
        self.act_copy_view = menu.addAction("Copy comparison image", self.copy_view)
        menu.addSeparator()
        self.act_export_meta = menu.addAction("Export metadata table (CSV)…", self.export_csv)
        self.act_export_quality = menu.addAction("Export whole-clip results (CSV)…", self.export_quality_csv)
        self.act_export_quality.setVisible(util.PRO_TOOLS)          # whole-clip analysis is a hidden Pro tool
        for a in (self.act_save_view, self.act_save_native, self.act_copy_view, self.act_export_meta,
                  self.act_export_quality):
            a.setProperty("vcTip", "")                 # enabled: no tooltip of their own
        self.shot_btn.setMenu(menu)
        self.shot_btn.setPopupMode(QToolButton.InstantPopup)
        self.file_menu = QMenu(self)
        self.file_menu.aboutToShow.connect(self._fill_file_menu)
        self.menu_btn.setMenu(self.file_menu)
        self.menu_btn.setPopupMode(QToolButton.InstantPopup)

        c.viewChanged.connect(self._on_view)
        c.filesDropped.connect(self.open_files)
        c.openRequested.connect(self.open_dialog)
        c.framePresented.connect(self._on_frame)
        c.roiChanged.connect(self._on_roi)
        c.contextRequested.connect(self._canvas_menu)
        for s in self.slots:
            s.fileLoaded.connect(self._on_loaded)
            s.reconfig.connect(self._on_reconfig)
            s.fileFailed.connect(self._on_failed)
        self.infoReady.connect(self._on_info)
        self.metricsReady.connect(self._on_metrics)
        self.detectedReady.connect(lambda html: self.settings_dlg.detected.setText(html))
        self.engineReady.connect(self._set_engine)
        self.gpuDecodeReady.connect(lambda ok: self.gpu_decode_note.setText(
            "This FFmpeg can decode on an NVIDIA graphics card." if ok else
            "This FFmpeg cannot decode on an NVIDIA graphics card, so analysis decodes on the processor."))

        self.prev_btn.clicked.connect(lambda: self.step(-1))
        self.next_btn.clicked.connect(lambda: self.step(1))
        self.play_btn.clicked.connect(self.toggle_play)
        for i, b in enumerate(self.hold_btns):
            b.clicked.connect(lambda _c, i=i: self.toggle_hold(i))
        for w in (self.timeline, self.graph):
            w.seekRequested.connect(self._on_scrub)
            w.scrubStarted.connect(self._scrub_start)
            w.scrubFinished.connect(self._scrub_end)
        self.graph.closeRequested.connect(lambda: self.graph_btn.setChecked(False))
        self.graph_btn.toggled.connect(self._on_graph_btn)
        self.speed_combo.currentIndexChanged.connect(self._on_speed)
        self.loop_btn.toggled.connect(lambda b: setattr(self, "loop", b))
        self.audio_combo.currentIndexChanged.connect(self._on_audio)
        self.vol.valueChanged.connect(self._apply_audio)

        self.only_diff.toggled.connect(lambda _b: self._refresh_meta())
        self.info_head.clicked.connect(self.toggle_info)
        self.ref_combo.currentIndexChanged.connect(self._on_ref)
        self.measure_btn.clicked.connect(self.measure)
        self.clip_btn.clicked.connect(self.analyze_clip)
        self.score_btn.clicked.connect(self.score_videos)
        self.score_cancel.clicked.connect(self.cancel_score)
        self.clip_cancel.clicked.connect(self.cancel_clip)
        self.clip_view.jumpRequested.connect(self._jump_to)
        self.scopes_chk.toggled.connect(lambda _b: self._schedule_scopes())
        self.scope_sqrt.toggled.connect(self._on_scope_sqrt)
        self.tabs.currentChanged.connect(lambda _i: self._schedule_scopes())
        self.analyze_scroll.verticalScrollBar().valueChanged.connect(lambda _v: self._schedule_scopes())
        self.style_combo.currentIndexChanged.connect(self._on_style)
        self.gain_slider.valueChanged.connect(self._on_gain)
        self.thresh_spin.valueChanged.connect(self._on_thresh)
        self.hw_combo.currentIndexChanged.connect(self._on_hw)
        self.fast_scrub_chk.toggled.connect(self._on_fast_scrub)
        self.lighter_chk.toggled.connect(self._on_lighter)
        self.gpu_decode_chk.toggled.connect(self._on_gpu_decode)
        self.flip_chk.toggled.connect(self._on_flip)
        self.cscale_combo.currentIndexChanged.connect(self._on_cscale)
        self.tm_combo.currentIndexChanged.connect(self._on_tonemap)
        self.loupe_mag.valueChanged.connect(self._on_loupe_mag)
        self.loupe_size.valueChanged.connect(self._on_loupe_size)
        self.flicker_combo.currentIndexChanged.connect(self._on_flicker_interval)
        for i in range(3):
            self.off_t[i].valueChanged.connect(lambda _v, i=i: self._on_offsets(i))
            self.off_x[i].valueChanged.connect(lambda _v, i=i: self._on_offsets(i))
            self.off_y[i].valueChanged.connect(lambda _v, i=i: self._on_offsets(i))
        for box in self.off_t + self.off_x + self.off_y + [self.thresh_spin]:
            box.editingFinished.connect(lambda box=box: self._box_done(box))
        self.reset_align.clicked.connect(self._reset_offsets)
        self.align_btn.clicked.connect(self.auto_align)
        self.align_cancel.clicked.connect(self.cancel_align)
        self.shell_chk.toggled.connect(self._on_shell_entry)
        self.settings_btn.clicked.connect(self.open_settings)
        d = self.settings_dlg
        # "Remember" only limits what the menu shows (_fill_file_menu); the stored lists are trimmed when an item is
        # added, never when the number goes down, so stepping it back up brings the older entries back
        self.clear_recent_btn.clicked.connect(self._clear_recent)
        self.default_audio.currentIndexChanged.connect(self._on_default_audio)
        self.default_volume.valueChanged.connect(self.vol.setValue)
        self.default_filter.currentIndexChanged.connect(self.filter_combo.setCurrentIndex)
        self.bg_combo.currentIndexChanged.connect(self._on_background)
        self.bars_auto.toggled.connect(lambda b: b and self.loaded() and self.bars_btn.setChecked(True))
        d.ffmpeg_edit.editingFinished.connect(self._on_tool_paths)
        d.ffprobe_edit.editingFinished.connect(self._on_tool_paths)
        d.ffmpeg_browse.clicked.connect(lambda: self._browse_tool(d.ffmpeg_edit, "ffmpeg"))
        d.ffprobe_browse.clicked.connect(lambda: self._browse_tool(d.ffprobe_edit, "ffprobe"))
        d.recheck_btn.clicked.connect(self._on_tool_paths)
        self.shell_chk.setEnabled(IS_WIN)

    # ================================================================ settings
    def _restore_settings(self):
        s = self.settings
        geo = s.value("geometry")
        if geo is not None:
            self.restoreGeometry(geo)
        lay = s.value("layout", "side", type=str)
        lay = lay if lay in self.layout_btns else "side"
        self.layout_btns[lay].setChecked(True)
        self.canvas.layout_mode = lay
        self.canvas.wipe_orient = s.value("wipe_orient", "v", type=str) if s.value("wipe_orient", "v", type=str) \
            in WIPE_ORIENT else "v"
        self._update_wipe_btn()
        dflt_filter = s.value("default_filter", s.value("filter", 0, type=int), type=int)
        self.default_filter.setCurrentIndex(dflt_filter)
        self.filter_combo.setCurrentIndex(dflt_filter)
        self.recent_limit.setValue(s.value("recent_limit", 12, type=int))
        self.default_audio.setCurrentIndex(s.value("default_audio", 0, type=int))
        self.default_volume.setValue(s.value("default_volume", 80, type=int))
        self.vol.setValue(self.default_volume.value())
        self._on_default_audio(self.default_audio.currentIndex())
        self.bg_combo.setCurrentIndex(s.value("background", 0, type=int))
        self._on_background(self.bg_combo.currentIndex())
        vi = self.vmaf_model.findData(s.value("vmaf_model", "standard", type=str))
        self.vmaf_model.setCurrentIndex(max(0, vi))
        self.bars_auto.setChecked(s.value("bars_auto", False, type=bool))
        self.settings_dlg.ffmpeg_edit.setText(s.value("ffmpeg_path", "", type=str))
        self.settings_dlg.ffprobe_edit.setText(s.value("ffprobe_path", "", type=str))
        self._update_detected()
        self.channel_combo.setCurrentIndex(s.value("channel", 0, type=int))
        self.enh_combo.setCurrentIndex(s.value("enhance", 0, type=int))
        self.enh_slider.setValue(s.value("enh_slider", 50, type=int))
        self.grid_btn.setChecked(s.value("grid", True, type=bool))
        self.hud_btn.setChecked(s.value("hud", True, type=bool))
        self.pix_btn.setChecked(s.value("pixel", True, type=bool))
        self.panel_btn.setChecked(s.value("panel", True, type=bool))
        self._update_side_visible()                  # hidden while nothing is open, whatever the preference
        # the info panel: folded in a small window (under 700 px tall) until the user opens or folds it once; the
        # height when the first video opens decides (load)
        self._info_chosen = s.contains("info_open")
        self._info_open = (s.value("info_open", True, type=bool) if self._info_chosen
                           else self.height() >= INFO_OPEN_FROM)
        self.only_diff.setChecked(s.value("info_only_diff", False, type=bool))
        self._info_user_h = max(0, s.value("info_height", 0, type=int))
        self.settings_dlg.set_advanced(s.value("settings_advanced", False, type=bool))
        dgeo = s.value("settings_geometry")
        if dgeo is not None:
            self.settings_dlg.restoreGeometry(dgeo)
        self.hw_combo.blockSignals(True)
        self.hw_combo.setCurrentIndex(max(0, self.hw_combo.findData(self.hwdec)))
        self.hw_combo.blockSignals(False)
        self.fast_scrub_chk.setChecked(self.fast_scrub)
        self.lighter_chk.setChecked(self.lighter_play)
        self.gpu_decode_chk.setChecked(s.value("gpu_decode", True, type=bool))
        jobs.GPU_DECODE = self.gpu_decode_chk.isChecked()
        ci = self.cscale_combo.findData(self.cscale)
        self.cscale_combo.setCurrentIndex(max(0, ci))
        # saved by mpv's word, older builds too ("hable"); an unknown word gives Auto
        tm = s.value("tonemap", "auto", type=str).strip().lower()
        self.tm_combo.setCurrentIndex(max(0, self.tm_combo.findData(tm)))
        self.style_combo.setCurrentIndex(s.value("diff_style", 0, type=int))
        self.gain_slider.setValue(s.value("gain_slider", 33, type=int))
        self.loupe_mag.setValue(s.value("loupe_mag", 6.0, type=float))
        self.loupe_size.setValue(s.value("loupe_size", 260, type=int))
        fi = self.flicker_combo.findData(s.value("flicker_ms", 500, type=int))
        self.flicker_combo.setCurrentIndex(max(0, fi))
        self.align_range.setValue(s.value("align_range", 5, type=int))
        self.clip_speed.setCurrentIndex(s.value("clip_speed", 0, type=int))
        self.bars_btn.setChecked(self._bars_at_start())
        self.bars_chk.setChecked(self.bars_btn.isChecked())
        self._on_filter(self.filter_combo.currentIndex())
        self._on_channel(self.channel_combo.currentIndex())
        self._on_enhance(self.enh_combo.currentIndex())
        self._on_enh_gain(self.enh_slider.value())
        self._on_gain(self.gain_slider.value())
        self._on_style(self.style_combo.currentIndex())
        self._on_grid(self.grid_btn.isChecked())
        self._on_hud(self.hud_btn.isChecked())
        self._on_pix(self.pix_btn.isChecked())
        self._on_loupe_mag(self.loupe_mag.value())
        self._on_loupe_size(self.loupe_size.value())
        self._on_flicker_interval(self.flicker_combo.currentIndex())
        self._update_engine_label()

    def _watch_settings(self):
        """Any change in the Settings window saves all settings a second later (not only when the app closes)."""
        start = lambda *_a: self.settings_save_timer.start()      # noqa: E731
        d = self.settings_dlg
        for w in d.findChildren(QComboBox):
            w.currentIndexChanged.connect(start)
        for w in d.findChildren(QAbstractButton):
            if w.isCheckable():
                w.toggled.connect(start)
        for w in d.findChildren(QSpinBox) + d.findChildren(QDoubleSpinBox) + d.findChildren(QSlider):
            w.valueChanged.connect(start)
        for w in d.findChildren(QLineEdit):
            w.editingFinished.connect(start)

    def _save_settings(self):
        """Everything except the window position and size."""
        s = self.settings
        lay = self._flicker_prev if self.flicker_btn.isChecked() and self._flicker_prev else self.canvas.layout_mode
        s.setValue("layout", lay)
        s.setValue("wipe_orient", self.canvas.wipe_orient)
        s.setValue("default_filter", self.default_filter.currentIndex())
        s.setValue("recent_limit", self.recent_limit.value())
        s.setValue("default_audio", self.default_audio.currentIndex())
        s.setValue("default_volume", self.default_volume.value())
        s.setValue("background", self.bg_combo.currentIndex())
        s.setValue("vmaf_model", self.vmaf_model.currentData())
        s.setValue("bars_auto", self.bars_auto.isChecked())
        s.setValue("ffmpeg_path", self.settings_dlg.ffmpeg_edit.text().strip())
        s.setValue("ffprobe_path", self.settings_dlg.ffprobe_edit.text().strip())
        s.setValue("channel", self.channel_combo.currentIndex())
        s.setValue("enhance", self.enh_combo.currentIndex())
        s.setValue("enh_slider", self.enh_slider.value())
        s.setValue("grid", self.grid_btn.isChecked())
        s.setValue("hud", self.hud_btn.isChecked())
        s.setValue("pixel", self.pix_btn.isChecked())
        s.setValue("panel", self.panel_btn.isChecked())
        if self._info_chosen:                         # never chosen: a small window keeps starting folded
            s.setValue("info_open", self._info_open)
        s.setValue("info_only_diff", self.only_diff.isChecked())
        s.setValue("info_height", int(self._info_user_h))
        s.setValue("settings_advanced", self.settings_dlg.advanced_chk.isChecked())
        s.setValue("hwdec_mode", self.hw_combo.currentData())
        s.setValue("fast_scrub", self.fast_scrub_chk.isChecked())
        s.setValue("lighter_play", self.lighter_chk.isChecked())
        s.setValue("gpu_decode", self.gpu_decode_chk.isChecked())
        s.setValue("cscale", self.cscale_combo.currentData())
        s.setValue("tonemap", self.tm_combo.currentData() or "auto")
        s.setValue("diff_style", self.style_combo.currentIndex())
        s.setValue("gain_slider", self.gain_slider.value())
        s.setValue("loupe_mag", self.loupe_mag.value())
        s.setValue("loupe_size", self.loupe_size.value())
        s.setValue("flicker_ms", self.flicker_combo.currentData())
        s.setValue("align_range", self.align_range.value())
        s.setValue("clip_speed", self.clip_speed.currentIndex())
        s.setValue("ignore_bars", self.bars_btn.isChecked())
        s.sync()

    def closeEvent(self, ev):
        self.settings.setValue("geometry", self.saveGeometry())
        self._save_settings()
        self.settings_dlg.close()
        self._closing = True
        for tm in self.findChildren(QTimer):     # nothing may touch the players once they are shut down
            tm.stop()
        self._finish_saves()
        for j in list(self.active_jobs.values()):
            j.cancel()
        for j in self.findChildren(jobs.Job):    # still finishing (cancelled ones too): no longer the window's,
            j.cancel()                           # so closing it cannot delete them under their worker thread
            j.setParent(None)
        # stop the players before their video outputs are taken away – otherwise mpv reports
        # "video output initialization failed" for every open file while the window closes
        for sl in self.slots:
            try:
                sl.fileFailed.disconnect(self._on_failed)
            except (RuntimeError, TypeError):
                pass
            if sl.has_media:
                sl.clear()
        try:
            self.canvas.cleanup()
        except Exception:  # noqa: BLE001
            log.exception("cleanup")
        for sl in self.slots:
            sl.shutdown()
        super().closeEvent(ev)

    def _finish_saves(self):
        """While closing: pictures and exports still being written are let finish (a few seconds at most, never
        more than SAVE_WAIT_AT_CLOSE) rather than left as half-written files."""
        saving = self.active_jobs.get("save")
        if saving is None or not saving.running:
            return
        QApplication.setOverrideCursor(Qt.BusyCursor)
        try:
            if not saving.wait(SAVE_WAIT_AT_CLOSE):
                log.warning("closing while a save is still being written")
        finally:
            QApplication.restoreOverrideCursor()

    # ================================================================ jobs
    def _start_job(self, name, fn, done=None, failed=None, progress=None):
        old = self.active_jobs.get(name)
        if old is not None:
            old.cancel()
        # The window owns the job and deletes it on its own thread once the work is over (also after a cancel).
        job = jobs.Job(fn, name)
        job.setParent(self)
        job.finished.connect(job.deleteLater)
        self.active_jobs[name] = job
        # The handlers below hold the job only weakly. Its signals keep them alive from the C++ side, where
        # Python's garbage collector cannot see the loop, so a strong hold kept every finished job (and what its
        # work held: a 4K frame save, ~66 MB a video) until the app closed.
        ref = weakref.ref(job)

        def current():
            j = ref()
            return j is not None and self.active_jobs.get(name) is j

        def _cleanup(*_a):
            if current():
                del self.active_jobs[name]

        def live(fn):
            # signals sent just before a cancel still arrive (queued): only the current job of this name counts
            return lambda *a: fn(*a) if current() else None
        if done:
            job.done.connect(live(done))
        if failed:
            job.failed.connect(live(failed))
        else:
            job.failed.connect(lambda msg: log.warning("%s failed: %s", name, msg))
        if progress:
            job.progress.connect(live(progress))
        job.done.connect(_cleanup)
        job.failed.connect(_cleanup)
        return job.start()

    def _cancel_job(self, name):
        j = self.active_jobs.pop(name, None)
        if j:
            j.cancel()

    # ================================================================ files & sessions
    def _fill_file_menu(self):
        m = self.file_menu
        for sub in m.findChildren(QMenu, options=Qt.FindDirectChildrenOnly):
            sub.deleteLater()                # clear() only forgets the lists of the last time
        m.clear()
        m.addAction("Open video…\tCtrl+O", self.open_next)
        rec = m.addMenu("Recent videos")
        limit = self.recent_limit.value()               # the menu shows this many; the stored list may hold more
        files = [p for p in (self.settings.value("recent_files", [], type=list) or []) if p][:limit]
        if not files:
            a = rec.addAction("(none yet)")
            a.setEnabled(False)
        for p in files:
            a = rec.addAction((os.path.basename(p) + "    " + os.path.dirname(p)).replace("&", "&&"))
            a.setEnabled(os.path.isfile(p))
            a.triggered.connect(lambda _=False, p=p: self.open_files([p], -1))
        if files:
            rec.addSeparator()
            rec.addAction("Clear list", lambda: self.settings.setValue("recent_files", []))
        m.addSeparator()
        m.addAction("Open session…\tCtrl+Shift+O", self.open_session_dialog)
        rs = m.addMenu("Recent sessions")
        sess = [p for p in (self.settings.value("recent_sessions", [], type=list) or []) if p][:limit]
        if not sess:
            a = rs.addAction("(none yet)")
            a.setEnabled(False)
        for p in sess:
            a = rs.addAction((os.path.basename(p) + "    " + os.path.dirname(p)).replace("&", "&&"))
            a.setEnabled(os.path.isfile(p))
            a.triggered.connect(lambda _=False, p=p: self.open_session(p))
        m.addAction("Save session\tCtrl+Alt+S", self.save_session)
        m.addAction("Save session as…", lambda: self.save_session(ask=True))
        m.addSeparator()
        m.addAction("Settings…\tCtrl+,", self.open_settings)
        help_menu = m.addMenu("Help")
        help_menu.addAction("Take the tour", self.start_tour)
        help_menu.addAction("User guide", self.show_guide)
        help_menu.addAction("Keyboard shortcuts…\tCtrl+/", self.show_shortcuts)
        help_menu.addSeparator()
        help_menu.addAction("What's new", self.show_whats_new)
        help_menu.addAction("About VidVsVid", self.show_about)
        m.addSeparator()
        m.addAction("Close all videos", self.close_all)
        m.addAction("Exit\tAlt+F4", self.close)

    # ================================================================ about, what's new, updates, tour
    def show_about(self):
        d = about.AboutDialog(self, self.updater, self.windowIcon())
        d.tourRequested.connect(self.start_tour)
        self._about_dlg = d
        about.run(d)

    def show_whats_new(self):
        """Every version since the one the user updated from; only this one after a fresh install."""
        d = about.WhatsNewDialog(self, APP_VERSION, updates.changes_since(self.updater.updated_from, APP_VERSION))
        self._whats_new_dlg = d
        about.run(d)

    def _on_update_state(self, state):
        s = state.get("status")
        self.update_chip.setText(f"Version {state.get('version', '')} is ready")
        self.update_chip.setToolTip("A newer VidVsVid is ready to install. Click to restart and update."
                                    if s == "ready" else
                                    "A newer VidVsVid is ready to download. Click to see what's new.")
        self.update_chip.setVisible(s in ("available", "ready"))

    def _first_start(self):
        """Once per start: the tour on a fresh install, What's new the first time a newer version runs."""
        s = self.settings
        last = s.value("last_run_version", "", type=str)
        plan = updates.startup_plan(last, self._had_settings, APP_VERSION)
        s.setValue("last_run_version", APP_VERSION)
        if plan == "whats_new":                      # kept, so What's new opens the same list from now on
            s.setValue("updated_from_version", last or updates.BEFORE_STAMPS)
        self.updater.updated_from = s.value("updated_from_version", "", type=str)
        s.sync()
        if plan == "tour":
            self.start_tour()
        elif plan == "whats_new" and updates.changes_since(self.updater.updated_from, APP_VERSION):
            self.show_whats_new()

    def _rect_around(self, widgets):
        """The area that holds these controls, in window coordinates (None while none of them is visible)."""
        r = QRect()
        for w in widgets:
            if w.isVisible():
                r = r.united(QRect(w.mapTo(self, w.rect().topLeft()), w.size()))
        return r if r.isValid() else None

    def tour_steps(self):
        """The tour asks each step's function where the step points, whenever it shows that step. The side-panel
        step shows the panel (even with nothing open) and every other step puts it back as it was."""
        def at(widgets, side=False):
            def where():
                self._tour_side(side)
                return self._rect_around(widgets() if callable(widgets) else widgets)
            return where
        return [
            (at(self.chips), "Open your videos",
             "Open two or three versions of the same video here, or drop the files anywhere on the window."),
            (at(lambda: self.layout_btns.values()), "Choose how to compare",
             "Pick how to compare them: side by side, stacked, a wipe, the difference, or one at a time."),
            (at([self.prev_btn, self.play_btn, self.next_btn, self.timeline]),
             "Play them together",
             "Play or step frame by frame; all videos move together, and zooming one zooms them all."),
            (at([self.tabs], side=True), "See which is better",
             "Analyze scores which version looks better, and Tune lines the videos up. What each file is, and how "
             "the files differ, appears under the videos once they are open."),
            (at([self.menu_btn]), "Everything else",
             "Sessions, settings, keyboard shortcuts, this tour and About are in this menu."),
        ]

    def _tour_side(self, on):
        """Show the side panel for the tour's step about it, or put it back to what the user chose."""
        if self._tour_side_on != bool(on):
            self._tour_side_on = bool(on)
            self._update_side_visible()
            cw = self.centralWidget()
            if cw is not None and cw.layout() is not None:
                cw.layout().activate()               # the step's rectangle is measured right after this

    def start_tour(self):
        if self._tour is not None or not self.isVisible():
            return
        self._tour = Tour(self, self.tour_steps())
        self._tour.finished.connect(self._tour_finished)
        self._tour.start()

    def _tour_finished(self, _completed):
        self._tour = None
        self._tour_side(False)
        self.canvas.setFocus()

    # ---- the side panel: the user's preference, but never while nothing is open
    def _update_side_visible(self):
        """Hidden while no video is open, whatever the preference (panel_btn / setting "panel"); with a video open
        it follows the preference. The tour can show it for its own step. Only the user changes the preference."""
        side = getattr(self, "side", None)
        if side is None:
            return
        on = (self.panel_btn.isChecked() and bool(self.loaded())) or self._tour_side_on
        if side.isHidden() == on:
            side.setVisible(on)
            self._schedule_scopes()

    def _toggle_panel(self):
        if self.loaded():                            # (F9) nothing to show while no video is open
            self.panel_btn.toggle()

    def receive_external(self, paths, launched=None):
        """Files handed over by Explorer ("Compare"), a second launch, or the command line."""
        self.bring_to_front()
        good = [p for p in paths if os.path.isfile(p)]
        if not good:
            return
        t = launched or time.time()
        self._ext_pending += [(p, t) for p in good]
        self.ext_timer.start()

    def bring_to_front(self):
        from .util import test_quiet
        if test_quiet():                           # a test run never takes the foreground from the user
            return
        if self.isMinimized():
            self.showNormal()
        self.show()
        self.raise_()
        self.activateWindow()
        if IS_WIN:
            try:
                import ctypes
                ctypes.windll.user32.SetForegroundWindow(int(self.winId()))
            except Exception:  # noqa: BLE001
                log.debug("SetForegroundWindow failed", exc_info=True)

    def _flush_external(self):
        items = sorted(self._ext_pending, key=lambda it: it[1])
        self._ext_pending = []
        if not items:
            return
        log.info("files from outside: %s", [p for p, _t in items])
        sess = [p for p, _t in items if p.lower().endswith(session.SESSION_EXT)]
        if sess:
            self.open_session(sess[0])
            return
        # Explorer starts one copy per selected file within a fraction of a second; files sent one after another
        # are seconds apart. Group by launch time: a group of several files is a new comparison.
        groups, cur = [], []
        for p, t in items:
            if cur and t - cur[-1][1] > 1.2:
                groups.append(cur)
                cur = []
            cur.append((p, t))
        groups.append(cur)
        for g in groups:
            paths, seen = [], set()
            for p, _t in g:
                k = os.path.normcase(os.path.abspath(p))
                if k not in seen:
                    seen.add(k)
                    paths.append(p)
            if len(paths) >= 2:
                self._open_selection(paths)
            else:
                self._add_one(paths[0])

    def _open_selection(self, paths):
        vids = sorted(paths, key=lambda p: os.path.basename(p).lower())   # Explorer's order is random
        self.close_all()
        for i, p in enumerate(vids[:3]):
            self.load(i, p)
        if len(vids) > 3:
            self.status.showMessage(f"{len(vids)} files selected – comparing the first three (sorted by name).",
                                    6000)

    def _add_one(self, p):
        for i, s in enumerate(self.slots):
            if s.has_media and s.path and os.path.normcase(os.path.abspath(s.path)) == \
                    os.path.normcase(os.path.abspath(p)):
                self.status.showMessage(f"{os.path.basename(p)} is already open as {theme.SLOT_NAMES[i]}.", 4000)
                return
        ff = self.canvas.first_free()
        if ff is None:
            ff = 2
            self.status.showMessage(f"All three slots were in use – {os.path.basename(p)} replaced video C.", 6000)
        self.load(ff, p)

    # ================================================================ settings
    def open_settings(self, page=None):
        self._report_decoders()
        d = self.settings_dlg
        if page is not None:
            d.nav.setCurrentRow(page)
        d.show()
        from .util import test_quiet
        if not test_quiet():                       # a test run never takes the foreground from the user
            d.raise_()
            d.activateWindow()

    def _clear_recent(self):
        self.settings.setValue("recent_files", [])
        self.settings.setValue("recent_sessions", [])
        self.status.showMessage("Recent videos and sessions cleared.", 3000)

    def _on_default_audio(self, i):
        self.audio_combo.setCurrentIndex(0 if i == 0 else 3)

    def _on_background(self, i):
        self.canvas.bg = BACKGROUNDS[max(0, min(i, len(BACKGROUNDS) - 1))][1]
        self.canvas.update()

    def _resolve_tools(self):
        s = self.settings
        fp = s.value("ffprobe_path", "", type=str).strip().strip('"')
        ff = s.value("ffmpeg_path", "", type=str).strip().strip('"')
        fp = fp if fp and os.path.isfile(fp) else find_ffprobe()
        if not (ff and os.path.isfile(ff)):
            ff = None
            if fp:
                sib = os.path.join(os.path.dirname(fp), "ffmpeg.exe" if IS_WIN else "ffmpeg")
                ff = sib if os.path.isfile(sib) else None
            ff = ff or find_ffmpeg()
        return fp, ff

    def _browse_tool(self, edit, name):
        start = os.path.dirname(edit.text()) if edit.text() else ""
        flt = f"{name}.exe ({name}.exe);;Programs (*.exe);;All files (*)" if IS_WIN else "All files (*)"
        path, _ = QFileDialog.getOpenFileName(self.settings_dlg, f"Locate {name}", start, flt)
        if path:
            edit.setText(os.path.normpath(path))
            self._on_tool_paths()

    def _on_tool_paths(self):
        d = self.settings_dlg
        self.settings.setValue("ffmpeg_path", d.ffmpeg_edit.text().strip())
        self.settings.setValue("ffprobe_path", d.ffprobe_edit.text().strip())
        self.ffprobe, self.ffmpeg = self._resolve_tools()
        log.info("tools changed – ffprobe: %s | ffmpeg: %s", self.ffprobe, self.ffmpeg)
        jobs._FILTER_CACHE.clear()
        self._update_actions()
        self._update_engine_label()
        self._update_detected()

    def _update_detected(self):
        d = self.settings_dlg
        d.detected.setText("Detected: checking…")
        fp, ff = self.ffprobe, self.ffmpeg
        bad = []
        for edit, name in ((d.ffmpeg_edit, "ffmpeg"), (d.ffprobe_edit, "ffprobe")):
            t = edit.text().strip().strip('"')
            if t and not os.path.isfile(t):
                bad.append(f"{name}: “{t}” does not exist – using the automatic one")

        def version(exe):
            if not exe:
                return None
            try:
                import subprocess
                from .util import no_window_flags
                out = subprocess.run([exe, "-hide_banner", "-version"], capture_output=True, timeout=15,
                                     creationflags=no_window_flags())
                line = out.stdout.decode("utf-8", "replace").splitlines()[0]
                return line.split(" Copyright")[0]
            except Exception:  # noqa: BLE001
                return "(could not run)"

        def work():
            v_ff, v_fp = version(ff), version(fp)
            vm = jobs.has_vmaf(ff) if ff else False
            cuda = "cuda" in jobs.ffmpeg_hwaccels(ff) if ff else False
            self.gpuDecodeReady.emit(cuda)
            lines = [f"<b>ffmpeg</b>: {ff or '<span style=color:#FF5C7C>not found</span>'}"
                     + (f"<br><span style=color:#8A93A3>{v_ff} · VMAF {'yes' if vm else 'no (PSNR / SSIM only)'}"
                        f"</span>" if ff else ""),
                     f"<b>ffprobe</b>: {fp or '<span style=color:#FF5C7C>not found</span>'}"
                     + (f"<br><span style=color:#8A93A3>{v_fp}</span>" if fp else "")]
            lines += [f"<span style=color:{theme.BRAND_YELLOW}>{b}</span>" for b in bad]
            self.detectedReady.emit("Detected:<br>" + "<br>".join(lines))
        threading.Thread(target=work, daemon=True).start()

    def _refresh_shell_entry(self):
        try:
            from . import winshell
            winshell.refresh_if_moved()
            self.shell_chk.blockSignals(True)
            self.shell_chk.setChecked(winshell.is_registered())
            self.shell_chk.blockSignals(False)
        except Exception:  # noqa: BLE001
            log.debug("shell entry check failed", exc_info=True)

    def _on_shell_entry(self, on):
        from . import winshell
        try:
            if on:
                winshell.register()
                self.status.showMessage("Added “Compare” to the right-click menu of video files.", 6000)
            else:
                winshell.unregister()
                self.status.showMessage("Removed “Compare” from the right-click menu.", 4000)
        except OSError as e:
            dialogs.message(self, "Right-click menu", "The right-click menu could not be changed. Windows did not "
                            "allow it for this account.", details=str(e), kind="warning")
            self.shell_chk.blockSignals(True)
            self.shell_chk.setChecked(winshell.is_registered())
            self.shell_chk.blockSignals(False)

    def _remember_file(self, path):
        lst = session.push_recent(self.settings.value("recent_files", [], type=list), path,
                                  self.recent_limit.value())
        self.settings.setValue("recent_files", lst)

    def open_dialog(self, slot):
        start = self.settings.value("last_dir", "", type=str)
        path, _ = QFileDialog.getOpenFileName(self, f"Open video {theme.SLOT_NAMES[slot]}", start, VIDEO_FILTER)
        if path:
            self.load(slot, path)

    def open_next(self):
        ff = self.canvas.first_free()
        self.open_dialog(0 if ff is None else ff)

    def open_files(self, paths, target):
        sess = [p for p in paths if p.lower().endswith(session.SESSION_EXT)]
        if sess:
            self.open_session(sess[0])
            return
        paths = [p for p in paths if os.path.isfile(p)]
        if not paths:
            return
        if len(paths) == 1:
            slot = target if target >= 0 else (self.canvas.first_free() if self.canvas.first_free() is not None else 0)
            self.load(slot, paths[0])
        else:
            for i, p in enumerate(paths[:3]):
                self.load(i, p)

    def _set_offsets_silently(self, slot, t=0, x=0.0, y=0.0):
        for w, v in ((self.off_t[slot], t), (self.off_x[slot], x), (self.off_y[slot], y)):
            w.blockSignals(True)
            w.setValue(v)
            w.blockSignals(False)
        self._put_offset(slot, self.off_t[slot].value() / self._offset_rate(),      # (the box has a limit)
                         (self.off_x[slot].value(), self.off_y[slot].value()))

    def _put_offset(self, slot, t, px):
        """The one place a video's offsets (seconds, pixels) are set."""
        s = self.slots[slot]
        moved = abs(t - s.offset_t) > 1e-9
        if moved:
            s.ring_drop()                 # cached frames belong to timeline positions under the old offset
        changed = moved or tuple(px) != tuple(s.offset_px)
        s.offset_t, s.offset_px = t, px
        if changed:
            self._inputs_changed((slot,))

    def _inputs_changed(self, slots=None):
        """What a comparison is made of has changed: time or position offsets, a video's picture area (black
        bars), or which videos are open. slots: the videos concerned (None = which ones are open)."""
        self._stop_align_for_change()
        stale = getattr(self, "_score_stale", None)
        if stale is not None:
            stale()

    def _align_basis(self):
        """What Auto-align starts from: the reference, and every open video's file, offsets and picture area."""
        return self.canvas.ref_slot(), [(i, s.path, s.offset_t, tuple(s.offset_px), s.crop)
                                        for i, s in enumerate(self.slots) if s.has_media]

    def _stop_align_for_change(self, always=False):
        """When something Auto-align started from has changed, its result would be wrong: it stops and says so.
        True when it was stopped."""
        if not self._align_busy or self._align_writing or not (always or self._align_basis() != self._align_from):
            return False
        self.cancel_align()
        self.align_status.setText("Stopped – something changed while it was working. Press Auto-align again.")
        return True

    def _stop_if_using(self, name, slot):
        """Stop job `name` if it works on `slot` (a job without a list of its videos counts as using all of them).
        True when it was stopped."""
        j = self.active_jobs.get(name)
        if j is None or slot not in getattr(j, "slots", (slot,)):
            return False
        self._cancel_job(name)
        return True

    def _forget_results(self, slot):
        self._bars_note.pop(slot, None)
        self._np_crop_pending.discard(slot)
        self._bars_measured.discard(slot)
        self._bars_here.discard(slot)
        if self._bars_waiting:               # something was waiting for the bars of the videos as they were
            for _fn, label in self._bars_waiting:
                label.setText("Stopped – a video changed.")
            if self._score_waiting():
                self._end_score_ui()
            self._after_bars = None
        if self.score_view.res and slot in self.score_view.res.get("slots", []):
            self.score_view.set_result(None)
            self.score_status.setText("A video changed – score again.")
            self._update_score_intro()
        # a cancelled job sends nothing, so its buttons and progress bar are reset here
        if self._stop_if_using("score", slot):
            self._end_score_ui()
            self.score_status.setText("Stopped – a video changed.")
        if self._stop_if_using("quality", slot):
            self._end_quality_ui()
            self.clip_status.setText("Stopped – a video changed.")
        if self._stop_if_using("align", slot):
            self._end_align_ui()
            self.align_status.setText("Stopped – a video changed.")
        self.infos[slot] = None
        self.packets[slot] = None
        self.crop_coded[slot] = None
        self._areas[slot] = None
        self.hdr_cache.pop(slot, None)
        self.hdr_pending.pop(slot, None)
        for n in (f"packets{slot}", f"hdr{slot}", f"bars{slot}"):
            self._cancel_job(n)
        for k in self.loaded():              # bars that were made equal to this video's go back to their own
            if k != slot:
                self._apply_crop(k)
        if slot == self.quality_ref:
            self._clear_quality()
        elif slot in self.quality:
            self.quality.pop(slot, None)
            self._show_quality()
        self.graph.set_bitrate({i: d for i, d in self.packets.items() if d is not None})
        self._update_bars_labels()

    def load(self, slot, path):
        log.info("load %s: %s", theme.SLOT_NAMES[slot], path)
        data = self._pending_session
        if data and (data["files"][slot] if slot < len(data["files"]) else None) != path:
            # another video than the session's, while it still waits for its own: its alignment, layout and
            # zoom belong to those videos, never to this one
            self._abandon_session()
        first = not self.loaded()
        if first and self._pending_session is None and self.session_path:
            self._forget_session()      # none of its videos could be opened: its file must not be saved over
        self._bf_cancel()
        if self.bars_auto.isChecked() and not self.bars_btn.isChecked() and self._pending_session is None:
            self.bars_btn.setChecked(True)
        self.settings.setValue("last_dir", os.path.dirname(path))
        self._remember_file(path)
        s = self.slots[slot]
        self._forget_results(slot)
        self._set_offsets_silently(slot)
        s.open(path)
        if first and not self._info_chosen:
            # never chosen: in a short window the info panel starts folded, so the pictures keep their room
            self._info_open = self.height() >= INFO_OPEN_FROM
        self.chips[slot].set_path(path)
        self._fit_toolbar_words_soon()
        if len(self.canvas.active()) == 1:
            self.canvas.fit()
            if self._pending_session is None:
                self.t = 0.0
        self.status.showMessage(f"Loading {os.path.basename(path)} …")
        self.canvas.update()
        self._after_slots_changed()

    def clear_slot(self, slot, keep_session=False):
        """keep_session: a session's video that failed to open (the session restores the others)."""
        if not keep_session and self._pending_session is not None:
            self._abandon_session()         # a closed video ends the wait: the session's settings fit no more
        self._bf_cancel()
        self.slots[slot].clear()
        self._forget_results(slot)
        self._set_offsets_silently(slot)
        self.chips[slot].set_path(None)
        self._fit_toolbar_words_soon()
        if self.playing and not self.moving():
            self._pause_aligned()           # nothing is left to play
        if not self.loaded():
            self._clear_transport()
        self._after_slots_changed()
        if not self.loaded():
            self._offset_fps = 0.0
            if not keep_session:
                self._forget_session()      # what is opened next is another comparison
            self._show_fresh_start()
        self.canvas.update()

    def _clear_transport(self):
        """Nothing open: back to the start, stopped, without a range."""
        self.scrub_timer.stop()
        self.scrub_exact_timer.stop()
        self._pending_seek = None
        self._was_playing = False
        self._waiting.clear()
        self.t = 0.0
        if self.in_t is not None or self.out_t is not None:
            self.clear_inout()

    def _forget_session(self):
        """No session file belongs to what is open: Save session asks for a name."""
        self.session_path = None
        self._session_keep = None            # what this build does not know in it (session.load: "keep")
        self._session_missing = {}           # slot -> its video that could not be opened: path, beside, offset
        self._session_ref = None             # the session's reference, while that video is one of those
        self._session_roi = None             # its marked region, which only the Pro tools use
        self.setWindowTitle(f"VidVsVid {APP_VERSION}")

    def _abandon_session(self):
        """Something else was opened or closed before a session was back in place: its file must not be
        overwritten with the half that was."""
        self._pending_session = None
        self._forget_session()

    def close_all(self):
        self.clear_inout()                  # first: closing the last video then leaves the standard hint showing
        for i in range(3):
            if self.slots[i].has_media:
                self.clear_slot(i)
        self._forget_session()

    def _bars_at_start(self):
        return self.settings.value("ignore_bars", False, type=bool) or self.bars_auto.isChecked()

    def _show_fresh_start(self):
        """With the last video closed, the read-outs show what a fresh start shows: Bars as saved (or as "Ignore
        black bars automatically" says), the audio choice of "Audio at start", 100 % and the standard hint.
        Nothing saved changes."""
        self.bars_btn.setChecked(self._bars_at_start())
        self._on_default_audio(self.default_audio.currentIndex())
        self.zoom_label.setText(ZOOM_AT_START)
        self.status.showMessage(self.STATUS_HINT)

    def _update_ring_caps(self):
        """Share the frame-cache VRAM budget between the open videos (none below 4 frames each)."""
        act = [i for i in self.loaded() if self.slots[i].dims]
        n = max(1, len(act))
        for i, s in enumerate(self.slots):
            if i not in act:
                s.ring_cap = 0
                continue
            w, h = s.dims
            per = w * h * 8 * 1.34                    # 16-bit RGBA + mip levels
            cap = int(self.canvas.vram_budget / n / per)
            s.ring_cap = 0 if cap < 4 else min(cap, 60)
            s.ring_trim()

    def _update_render_scales(self):
        """While playing, a picture shown smaller than 100 % is rendered only about as large as it appears – far
        less GPU work for three 4K videos. Paused, zoomed in, with the loupe, the artifact amplifier or the
        difference view everything is rendered at full size."""
        c = self.canvas
        want = [1.0, 1.0, 1.0]
        if (self.playing and self.lighter_play and not c.loupe and not c.enhance
                and c.effective_layout() != "diff"):
            need = {}
            cells = c.compute_cells(*c.size_px())
            for cell in cells:
                if cell.kind == "empty":
                    continue
                for sl in cell.slots:
                    g = c.slot_geom(cell.rect, sl)
                    if g:
                        need[sl] = max(need.get(sl, 0.0), g[3])
            if need:
                top = max(need.values())
                area = next(cell.rect for cell in cells if cell.kind != "empty")
                for i in self.moving():
                    sc = need.get(i)
                    if sc is None:                     # hidden (single view / flicker): as it will be shown there
                        g = c.slot_geom(area, i)
                        sc = g[3] if g else top
                    want[i] = min((st for st in RENDER_STEPS if st >= sc - 1e-6), default=1.0)
        for i, s in enumerate(self.slots):
            if abs(s.render_scale - want[i]) > 1e-6:
                s.render_scale = want[i]
                s.dirty = True
        c.update()

    def _after_slots_changed(self):
        act = self.canvas.active()
        if self.canvas.ref not in act and act:
            self.canvas.ref = act[0]
            self.ref_combo.setCurrentIndex(act[0])
        self._recount_offsets()
        if self.audio_slot not in act and act and self.audio_slot != -1:
            self.audio_slot = act[0]
            self.audio_combo.setCurrentIndex(act[0])
        self.canvas.wipe = []
        if len(act) < 2 and self.flicker_btn.isChecked():
            self.flicker_btn.setChecked(False)
        self._apply_audio()
        self._refresh_meta()
        self._update_timeline()
        self._schedule_scopes()
        self._update_hold_ui()
        self._update_ring_caps()
        self._on_view()
        self._update_slot_names()
        self._update_side_visible()
        self._update_actions()
        self._inputs_changed()

    def _update_slot_names(self):
        """The file names where the videos are named by letter: the Reference list ("A · Delivery.mkv"; the
        letter alone for an empty slot). Where a name has to be shortened, the file chips and the Reference list
        keep the part that differs from the other names (util.name_parts). The score cards show the letter only."""
        names = {i: os.path.basename(self.slots[i].path or "") for i in self.loaded()}
        names = {i: n for i, n in names.items() if n}
        parts = util.name_parts([names.get(i) for i in range(3)])
        for i in range(3):
            letter = theme.SLOT_NAMES[i]
            self.ref_combo.setItemText(i, f"{letter} · {names[i]}" if i in names else letter)
            self.ref_combo.setItemData(i, names.get(i, ""), Qt.ToolTipRole)
            self.ref_combo.setItemData(i, list(parts[i]) if i in names else None, NAME_PARTS)
            self.chips[i].set_name_parts(parts[i])
        self.ref_combo.update()

    def _on_loaded(self, i):
        s = self.slots[i]
        if s.no_picture():
            self._on_failed(i, "no video track", "This file has sound but no picture.")
            return
        self._session_missing.pop(i, None)  # this video takes the place of one that could not be found
        s.refresh_props()
        self._update_ring_caps()
        self._on_view()                     # zoom read-out for the new picture size
        self._update_actions()
        self.status.showMessage(f"Loaded {os.path.basename(s.path or '')}", 4000)
        self._recount_offsets()
        self._read_info(i)
        self._update_timeline()
        # bring the new clip to the common position and play state (the other videos are already there)
        d = self.duration()
        self.t = clamp(self.t, 0.0, d if d > 0 else self.t)
        s.show_time(self._target(s, self.t))
        self._expect(i, self.t, self._target(s, self.t))
        s.set_pause(not self.playing)
        s.set_speed(self.speed)
        if self.playing:
            self._gate_starts()
        else:
            self._settle_until = time.monotonic() + 1.5
            if not self.settle_timer.isActive():
                self.settle_timer.start()
        self._update_time_label()
        self._apply_audio()
        # the bit-rate scan reads the whole file – start it once the first frame and the first seeks are done
        QTimer.singleShot(2500, lambda i=i, path=s.path: self.slots[i].path == path and self._start_packets(i))
        if self.bars_btn.isChecked():
            self._start_crop_detect(i)          # from frames across the whole video, in the background
        QTimer.singleShot(2000, self._report_decoders)
        self._apply_pending_session()

    def _read_info(self, i):
        """Read the details of video i (of the track mpv plays) in the background."""
        s = self.slots[i]
        mpvd, path, ff, stream, load_id = s.mpv_info(), s.path, self.ffprobe, s.video_index(), s.load_id
        self._info_stream[i] = stream

        def work():
            try:
                info = metadata.gather(path, ff, mpvd, stream=stream)
            except Exception:  # noqa: BLE001
                log.exception("metadata")
                info = metadata.build_from_mpv(path, mpvd)
            if info is not None:
                info.asked = (load_id, stream)  # what it describes: the file may be another, or grown, by now
            self.infoReady.emit(i, info)

        threading.Thread(target=work, daemon=True).start()

    def _on_reconfig(self, i):
        s = self.slots[i]
        old = s.dims
        s.refresh_props()
        self._recount_offsets()
        if s.dims != old:
            self._apply_crop(i)
            self._update_ring_caps()
            self._on_view()
        self.canvas.update()
        self._update_timeline()
        self._apply_pending_session()

    def _on_failed(self, i, err, why=None):
        if self._closing:
            return
        path, load_id, data = self.slots[i].path, self.slots[i].load_id, self._pending_session
        from .filecheck import explain_open_failure
        try:
            why = why or explain_open_failure(path)
        except Exception:  # noqa: BLE001
            log.debug("open-failure check failed", exc_info=True)
            why = None
        log.warning("could not open %s: %s%s", path, err, f" ({why})" if why else "")
        name = os.path.basename(path or "")
        if self.isVisible() and not self.canvas.gl_ok and not why:
            # nothing wrong with the file: this computer's graphics cannot show video (the picture area says so too)
            self._check_graphics()
            if not self._gl_told:
                self._gl_told = True                 # once, not once per video
                dialogs.message(self, "This computer's graphics can't show the videos",
                                "VidVsVid needs OpenGL 3.3. Updating the graphics driver usually fixes this. "
                                f"It does not work over Remote Desktop.\n\nMore detail is in the log file:\n{log_path()}",
                                details=err, kind="warning")
        elif why:
            dialogs.message(self, "Could not open video", f"{name}\n\n{why}", details=err, kind="warning")
        else:
            dialogs.message(self, "Could not open video",
                            f"{name}\n\nThis file could not be opened as a video. It may be damaged, or in a format "
                            "VidVsVid cannot play.", details=f"{path}\n{err}", kind="warning")
        if self._closing or self.slots[i].load_id != load_id:
            return                              # another video was opened (or closed) here while the message was up
        self.clear_slot(i, keep_session=True)
        if data and data is self._pending_session and i < len(data.get("files") or []) and data["files"][i]:
            self._keep_missing(i, data)
            data["files"][i] = None             # the session stops waiting for this video and restores the rest
            if self.loaded():
                self._apply_pending_session()
            else:
                self._pending_session = None

    def _keep_missing(self, i, data):
        """Remember a session's video that cannot be opened now, so saving the session does not drop it."""
        self._session_missing[i] = {"path": data["files"][i], "beside": (data.get("beside") or [None] * 3)[i],
                                    "offset": dict((data.get("offsets") or [{}] * 3)[i])}

    def _own_ref_fps(self):
        """The frame rate of the reference video itself (0 while it is still loading)."""
        r = self.canvas.ref_slot()
        return self.slots[r].fps or (self.infos[r].fps if self.infos[r] else 0) or 0.0

    def _offset_rate(self):
        """Frames a second the time boxes count in: the reference's rate. While a new reference is still loading
        they go on counting in the old one's frames."""
        return self._own_ref_fps() or self._offset_fps or self.ref_fps()

    def _recount_offsets(self):
        """Offsets are counted in frames of the reference. When its frame rate turns out to be another one (another
        reference, or the old one closed or replaced) their timing is kept and the boxes are counted again, once.
        Before any rate was known the boxes were counted at a guess: then they stay and the seconds follow."""
        fps, old = self._own_ref_fps(), self._offset_fps
        if not fps or not self.loaded() or abs(fps - old) <= 1e-6:
            return
        self._offset_fps = fps
        for k in range(3):
            s = self.slots[k]
            s.ring_drop()                         # cached frames are numbered in the old reference's frames
            t = int(round(s.offset_t * fps)) if old else self.off_t[k].value()
            self._set_offsets_silently(k, t, self.off_x[k].value(), self.off_y[k].value())
        if old and self._pending_session is None:
            for m in self._session_missing.values():
                m["offset"]["t"] = int(round(m["offset"].get("t", 0) * fps / old))

    def _on_info(self, i, info):
        s = self.slots[i]
        load_id, stream = getattr(info, "asked", (s.load_id, self._info_stream.get(i)))
        if s.path != info.path or load_id != s.load_id:
            return
        now = s.video_index()
        if now != stream:
            if now != self._info_stream.get(i):
                self._read_info(i)          # mpv settled on another video track than the one just described
            return
        self.infos[i] = info
        hdr = _is_hdr(info)
        if len(self._score_hdr) > 1 and self._score_hdr.get(i, hdr) != hdr:
            # the score took it for the other kind: HDR next to SDR has no winner, two of a kind can have one
            self._score_stale(f"Video {theme.SLOT_NAMES[i]} turned out {'to be' if hdr else 'not to be'} HDR. "
                              "Press Score videos for a new score.")
        if info.fps and not s.fps:
            s.fps = info.fps
        self._recount_offsets()
        if info.duration and not s.duration:
            s.duration = info.duration
        self._refresh_meta()
        self._update_timeline()
        self._update_actions()              # the metadata table can be exported now
        self.overlay.update()
        if info.transfer and not self.playing:
            self.hdr_timer.start()

    def _refresh_meta(self):
        infos = {i: v for i, v in self.infos.items() if v is not None}
        self.meta_table.set_infos(infos, self.only_diff.isChecked())
        n = self.meta_table.diff_count
        self.diff_count_label.setText(f"{n} difference{'s' if n != 1 else ''}" if len(infos) > 1 else "")
        if infos and any(v.source != "ffprobe" for v in infos.values()):
            self.meta_hint.setText("Showing basic metadata. Install FFmpeg (ffprobe) for mastering-display data, "
                                   "Dolby Vision, exact bit depth and per-stream bit rates – see README.")
        else:
            self.meta_hint.setText("")
        self.meta_hint.setVisible(bool(self.meta_hint.text()))
        self._fit_info()

    # ---- the info panel under the videos
    def toggle_info(self):
        self._info_open = not self._info_open
        self._info_chosen = True                     # from now on the panel starts the way the user left it
        self._fit_info()

    def eventFilter(self, obj, ev):
        if obj is getattr(self, "canvas", None) and ev.type() == QEvent.Resize:
            self._info_timer.start()
        elif obj is getattr(self, "settings_dlg", None) and ev.type() == QEvent.Hide:
            self.settings.setValue("settings_geometry", obj.saveGeometry())     # its size, for next time
            self.settings.sync()
        elif ev.type() in (QEvent.KeyPress, QEvent.ShortcutOverride) and obj.property("vcKeysBack") \
                and ev.key() in (Qt.Key_Return, Qt.Key_Enter, Qt.Key_Escape) \
                and not ev.modifiers() & ~Qt.KeypadModifier:
            if ev.type() == QEvent.ShortcutOverride:
                ev.accept()                  # Esc belongs to the box here, not to the window's Esc shortcut
            else:
                self.canvas.setFocus()       # the box keeps what was typed (it commits on losing focus)
            return True
        return super().eventFilter(obj, ev)

    # ---- the keyboard belongs to the picture
    def _guard_keys(self):
        """Enter or Esc in a number box or text box of this window hands the keyboard back to the picture, so
        Space, the arrows, 1 / 2 / 3, I and O control playback again (the Settings window keeps its own keys)."""
        for w in self.findChildren(QAbstractSpinBox) + self.findChildren(QLineEdit):
            if w.window() is self and not w.property("vcKeysBack"):
                w.setProperty("vcKeysBack", True)
                w.installEventFilter(self)

    def _box_done(self, box):
        """A side-panel number box finished editing: the picture takes the keyboard back, unless the user moved on
        to another box."""
        fw = QApplication.focusWidget()
        if fw is None or fw is box or box.isAncestorOf(fw):
            self.canvas.setFocus()

    # ---- buttons that can only work with videos open
    def _able(self, w, ok, why, busy=False):
        """Enable or disable a button, menu item or box. Disabled because it cannot work yet, its tooltip says why;
        enabled (or only busy) it shows its own tooltip."""
        normal = w.property("vcTip")
        if normal is None:
            normal = w.toolTip()
            w.setProperty("vcTip", normal)
        w.setEnabled(bool(ok) and not busy)
        w.setToolTip(normal if ok else why)

    def _update_actions(self):
        """Grey out what cannot work with the videos open now, each with a tooltip that says why. Called whenever
        videos open, close or finish loading, a job starts or ends, results arrive and the FFmpeg path changes.
        The keyboard shortcuts keep their own checks."""
        if getattr(self, "act_export_quality", None) is None:
            return                           # still being built
        n = len(self.loaded())
        run = self.active_jobs
        ff = bool(self.ffmpeg)
        no_ff = "Needs FFmpeg. Choose ffmpeg.exe in Settings → Tools."
        self._able(self.score_btn, n >= 1 and ff, "Open a video to score it." if n < 1 else no_ff,
                   busy="score" in run or self._score_waiting())
        self._able(self.measure_btn, n >= 2, "Open at least two videos to measure.", busy=self._measuring)
        self._able(self.panel_btn, n >= 1, "The side panel opens with the first video.")
        self._able(self.clip_btn, n >= 2 and ff, "Open at least two videos to analyze." if n < 2 else no_ff,
                   busy="quality" in run)
        self._able(self.align_btn, n >= 2, "Open at least two videos to align.", busy=self._align_busy)
        self._able(self.bars_redetect, n >= 1, "Open a video to detect its black bars.")
        self._able(self.play_btn, n >= 1, "Open a video to play.")
        for b in (self.prev_btn, self.next_btn):
            self._able(b, n >= 1, "Open a video to step through it.")
        saving = "save" in run
        first = "Open a video first."
        self._able(self.act_save_view, n >= 1, first, busy=saving)
        self._able(self.act_save_native, n >= 1, first, busy=saving)
        self._able(self.act_copy_view, n >= 1, first)
        self._able(self.act_export_meta, any(v is not None for v in self.infos.values()), first, busy=saving)
        self._able(self.act_export_quality, bool(self.quality), "Run a whole-clip analysis first.", busy=saving)
        for i, box in enumerate(self.off_t):
            name = theme.SLOT_NAMES[i]
            self._able(box, not self.slots[i].held,
                       f"{name} is held on its frame. Release it (Ctrl+{i + 1}) to change its time.")

    def _score_waiting(self):
        """The score was pressed and waits for black-bar measurements to finish (_wait_for_bars)."""
        return any(fn == self.score_videos for fn, _label in self._bars_waiting)

    # Actions waiting for running black-bar measurements, in the order they asked: [(action, its status label)].
    # Score and Auto-align can both wait at once; each carries on when the bars are in.
    @property
    def _after_bars(self):
        """The first waiting (action, label), or None."""
        return self._bars_waiting[0] if self._bars_waiting else None

    @_after_bars.setter
    def _after_bars(self, v):
        self._bars_waiting = [v] if v else []

    def _tell(self, label, text, ms=4000):
        """Say why an action did not run next to its button, and in the status bar as before."""
        label.setText(text)
        if label.property("hideEmpty"):
            label.setVisible(bool(text))
        self.status.showMessage(text, ms)

    def _fit_info(self):
        """The info panel shows while a video is open. Its table is as tall as its rows need, but never more than
        about two fifths of the height the picture and the panel share, and the picture always keeps 200 px."""
        p = getattr(self, "info_panel", None)
        if p is None:
            return
        have = any(v is not None for v in self.infos.values())
        room = self.canvas.height() + (p.height() if not p.isHidden() else 0)
        p.setVisible(have)
        # the details line on the picture repeats the open panel: the overlay leaves it out meanwhile
        hide = bool(have and self._info_open)
        if getattr(self.overlay, "hide_details", None) != hide:
            self.overlay.hide_details = hide
            self.overlay.update()
        if not have:
            return
        self.info_body.setVisible(self._info_open)
        self.info_edge.setVisible(self._info_open)
        self.info_arrow.setPixmap(self._info_arrows[self._info_open])
        if self._info_open:
            self.meta_table.setFixedHeight(self._info_table_height(room))
        self._align_info()

    def _info_rest(self):
        """Height of the info panel apart from its table (drag edge, heading, column heads, hint)."""
        rest = self.info_edge.height() + self.info_head.height() + self.info_cols.height()
        if self.meta_hint.isVisibleTo(self.info_body):
            rest += self.meta_hint.sizeHint().height()
        return rest

    def _info_table_height(self, room):
        """Automatic: as tall as the rows, at most about two fifths of `room` (the height the picture and the
        panel share). Dragged: the chosen height. Either way at least two rows (one if there is only one) and the
        picture keeps 200 px."""
        rest = self._info_rest()
        content = self.meta_table.content_height()
        top = max(2 * INFO_ROW, room - 200 - rest)
        if self._info_user_h > 0:
            want = min(max(2 * INFO_ROW, self._info_user_h), top)
        else:
            want = max(2 * INFO_ROW, min(int(room * 0.42), room - 200) - rest)
        return max(INFO_ROW, min(content, want))

    # ---- dragging the edge between the picture and the info panel
    def _info_drag_start(self):
        self._info_drag_h0 = self.meta_table.height()
        self._info_drag_room = self.canvas.height() + self.info_panel.height()

    def _info_drag_move(self, dy):
        if self._info_drag_h0 is None:
            return
        rest = self._info_rest()
        top = max(2 * INFO_ROW, self._info_drag_room - 200 - rest)
        self._info_user_h = int(min(max(2 * INFO_ROW, self._info_drag_h0 - dy), top))
        self.meta_table.setFixedHeight(max(INFO_ROW, min(self.meta_table.content_height(), self._info_user_h)))
        self._align_info()

    def _info_drag_end(self):
        self._info_drag_h0 = None
        self.settings.setValue("info_height", int(self._info_user_h))

    def _info_drag_reset(self):
        """Double-click on the edge: automatic height again."""
        self._info_drag_h0 = None
        self._info_user_h = 0
        self.settings.setValue("info_height", 0)
        self._fit_info()

    def _align_info(self):
        """Tell the info table where each video's pane is, so a video's values sit centred under its picture
        (side by side only: in the other layouts the pictures share one area and the columns share the width)."""
        c = self.canvas
        slots = self.meta_table.slots
        frames = None
        if slots and c.effective_layout() == "side":
            dpr = c.dpr() or 1.0
            panes = {cell.slots[0]: cell.rect for cell in c.compute_cells(*c.size_px()) if cell.kind == "video"}
            if all(s in panes for s in slots):
                frames = [(panes[s][0] / dpr, (panes[s][0] + panes[s][2]) / dpr) for s in slots]
        self.meta_table.set_frames(frames)

    # ---- sessions
    def _session_data(self):
        c = self.canvas
        files = [s.path if s.has_media else None for s in self.slots]
        offsets = [{"t": self.off_t[i].value(), "x": self.off_x[i].value(), "y": self.off_y[i].value()}
                   for i in range(3)]
        ref = c.ref
        for i, m in self._session_missing.items():      # videos the session has that could not be opened (one that
            files[i], offsets[i] = m["path"], dict(m["offset"])      # takes such a place counts once it has loaded)
            if i == self._session_ref:
                ref = i
        return {
            "files": files,
            "offsets": offsets,
            "time": self.t, "in": self.in_t, "out": self.out_t, "loop": self.loop,
            "layout": self._flicker_prev if self.flicker_btn.isChecked() and self._flicker_prev else c.layout_mode,
            "single": c.single, "ref": ref, "zoom": c.zoom, "cx": c.cx, "cy": c.cy,
            "wipe": list(c.wipe), "wipe_orient": c.wipe_orient, "filter": c.filter, "channel": c.channel,
            "enhance": c.enhance, "enh_slider": self.enh_slider.value(), "ignore_bars": self.bars_btn.isChecked(),
            "roi": list(c.roi) if c.roi else self._session_roi,
            "diff": {"style": c.diff_style, "gain_slider": self.gain_slider.value(), "thresh": c.diff_thresh},
            "audio": self.audio_slot, "grid": c.grid,
        }

    def save_session(self, ask=False):
        if not self.loaded():
            self.status.showMessage("Open some videos first.", 4000)
            return
        if self._pending_session is not None:          # half of it would be written over the whole
            self.status.showMessage("The session is still opening. Wait a moment, then save it.", 4000)
            return
        if any(self.slots[i].has_media for i in self._session_missing):     # it may fail to open: until it has, the
            self.status.showMessage("A video is still opening. Wait a moment, then save the session.", 4000)
            return                                                          # session's own video keeps its place
        path = self.session_path
        if ask or not path:
            first = next((s.path for s in self.slots if s.has_media), "comparison")
            start = os.path.join(os.path.dirname(first),
                                 os.path.splitext(os.path.basename(first))[0] + "_compare" + session.SESSION_EXT)
            path, _ = QFileDialog.getSaveFileName(self, "Save comparison session", start, session.SESSION_FILTER)
            if not path:
                return
            if not path.lower().endswith(session.SESSION_EXT):
                path += session.SESSION_EXT
        try:
            session.save(path, self._session_data(), keep=self._session_keep,
                         beside={i: m["beside"] for i, m in self._session_missing.items()})
        except OSError as e:
            dialogs.message(self, "Could not save the session",
                            "The session could not be saved. Check that you can save files in that folder, or "
                            "choose another folder.", details=str(e), kind="warning")
            return
        self.session_path = path
        self.settings.setValue("recent_sessions",
                               session.push_recent(self.settings.value("recent_sessions", [], type=list), path,
                                                   self.recent_limit.value()))
        self.setWindowTitle(f"VidVsVid {APP_VERSION} – {os.path.basename(path)}")
        self.status.showMessage(f"Session saved: {path}", 5000)

    def open_session_dialog(self):
        start = self.settings.value("last_dir", "", type=str)
        path, _ = QFileDialog.getOpenFileName(self, "Open comparison session", start, session.SESSION_FILTER)
        if path:
            self.open_session(path)

    def open_session(self, path):
        try:
            data = session.load(path)
        except (OSError, ValueError, OverflowError, RecursionError) as e:   # (absurd numbers, endless nesting)
            plain = str(e) if str(e) == "This is not a VidVsVid session file." else \
                "The file could not be read. It may be damaged or no longer there."
            dialogs.message(self, "Could not open the session", f"{os.path.basename(path)}\n\n{plain}",
                            details=f"{path}\n{e}", kind="warning")
            return
        if data.get("newer_version"):
            dialogs.message(self, "Saved by a newer VidVsVid",
                            "This session was saved by a newer version of VidVsVid. It will open, but some "
                            "settings may not be restored. Updating VidVsVid fixes this.")
        missing = [p for p in data["files"] if p and not os.path.isfile(p)]
        if missing:
            dialogs.message(self, "Some videos are missing",
                            "These videos could not be found. If they were moved, open them again from their new "
                            "place:\n\n" + "\n".join(missing), kind="warning")
        self.close_all()
        self.session_path = path
        self._session_keep = data.get("keep")
        self._session_roi = None if util.PRO_TOOLS else data.get("roi")
        self.settings.setValue("recent_sessions",
                               session.push_recent(self.settings.value("recent_sessions", [], type=list), path,
                                                   self.recent_limit.value()))
        self.setWindowTitle(f"VidVsVid {APP_VERSION} – {os.path.basename(path)}")
        self._pending_session = data
        for i, p in enumerate(data["files"]):
            if p and not os.path.isfile(p):
                self._keep_missing(i, data)
        self.t = float(data.get("time", 0.0) or 0.0)
        # view options that do not depend on the videos
        c = self.canvas

        def pick(combo, v):                 # an item this build does not have (a newer one's): left as it is
            if 0 <= int(v) < combo.count():
                combo.setCurrentIndex(int(v))
        pick(self.filter_combo, data.get("filter", c.filter))
        pick(self.channel_combo, data.get("channel", 0))
        pick(self.enh_combo, data.get("enhance", 0))
        self.enh_slider.setValue(int(data.get("enh_slider", self.enh_slider.value())))
        self.bars_btn.setChecked(bool(data.get("ignore_bars", False)))
        self.grid_btn.setChecked(bool(data.get("grid", True)))
        d = data.get("diff") or {}
        pick(self.style_combo, d.get("style", c.diff_style))
        self.gain_slider.setValue(int(d.get("gain_slider", self.gain_slider.value())))
        self.thresh_spin.setValue(float(d.get("thresh", c.diff_thresh)))
        if data.get("wipe_orient") in WIPE_ORIENT:
            c.wipe_orient = data["wipe_orient"]
            self._update_wipe_btn()
        self.in_t, self.out_t = data.get("in"), data.get("out")
        self._update_inout()
        self.loop_btn.setChecked(bool(data.get("loop", False)))
        for i, p in enumerate(data["files"]):
            if p and os.path.isfile(p):
                self.load(i, p)
        if not self.loaded():
            self._pending_session = None

    def _apply_pending_session(self):
        """Called whenever a file finishes loading: once all session files are in, restore the rest."""
        data = self._pending_session
        if not data:
            return
        want = [i for i, p in enumerate(data["files"]) if p and os.path.isfile(p)]
        if any(not self.slots[i].has_media or not self.slots[i].dims for i in want):
            return
        c = self.canvas
        # the reference first: offsets are counted in its frames, and changing it re-counts them
        ref = int(data.get("ref", 0))
        if ref in self.loaded():
            self.ref_combo.setCurrentIndex(ref)
        self._session_ref = ref if ref in self._session_missing else None
        self._pending_session = None
        for i, o in enumerate(data.get("offsets", [])[:3]):
            if self.slots[i].has_media:
                self.off_t[i].setValue(int(o.get("t", 0)))
                self.off_x[i].setValue(float(o.get("x", 0)))
                self.off_y[i].setValue(float(o.get("y", 0)))
        a = data.get("audio", 0)
        self.audio_combo.setCurrentIndex(3 if a == -1 else int(a))
        c.single = int(data.get("single", 0))
        lay = data.get("layout", "side")
        if lay in self.layout_btns:
            self.set_layout(lay)
        if data.get("wipe") and len(data["wipe"]) == len(self.loaded()) - 1:
            c.wipe = [float(f) for f in data["wipe"]]
        c.roi = tuple(data["roi"]) if data.get("roi") and util.PRO_TOOLS else None
        self._on_roi()
        c.set_view(data.get("zoom", 1.0), data.get("cx", 0.5), data.get("cy", 0.5))
        self.seek_all(float(data.get("time", 0.0) or 0.0))
        self.status.showMessage(f"Session restored: {os.path.basename(self.session_path or '')}", 5000)

    # ================================================================ timeline / transport
    def loaded(self):
        return [i for i, s in enumerate(self.slots) if s.has_media]

    def duration(self):
        d = [max(0.0, s.duration - s.offset_t) for s in self.slots if s.has_media and s.duration]
        return max(d) if d else 0.0

    def ref_fps(self):
        return self._known_fps() or 25.0

    def _known_fps(self):
        """The reference video's frame rate (else the first open video's), 0 while none is known yet."""
        r = self.canvas.ref_slot()
        for i in [r] + self.loaded():
            f = self.slots[i].fps or (self.infos[i].fps if self.infos[i] else 0)
            if f:
                return f
        return 0.0

    def _push_fps(self):
        """Timeline, graph and whole-clip results write times as timecode at the reference's frame rate."""
        fps = self._known_fps()
        if fps != self._fps_pushed:
            self._fps_pushed = fps
            for w in (self.timeline, self.graph, self.clip_view):
                w.set_fps(fps)

    def _update_timeline(self):
        self._push_fps()
        d = self.duration()
        self.timeline.set_range(d)
        marks = []
        for i in self.loaded():
            s = self.slots[i]
            if s.duration and abs((s.duration - s.offset_t) - d) > 0.05:
                marks.append((s.duration - s.offset_t, theme.SLOT_COLORS[i]))
        self.timeline.set_marks(marks)
        self.graph.set_offsets({i: self.slots[i].offset_t for i in self.loaded()})
        self._update_time_label()

    def _update_time_label(self):
        fps = self.ref_fps()
        d = self.duration()
        length = "" if self._narrow else f"  /  {fmt_tc(d, fps)}"      # a narrow window drops the clip length
        self.time_label.setText(f"{fmt_tc(self.t, fps)}  ·  f {frame_index(self.t, fps)}{length}")
        self.timeline.set_value(self.t)
        if self.graph.isVisible():
            self.graph.set_time(self.t, d)
        self._check_measure_stale()

    def _check_measure_stale(self):
        """"Measure this frame" results dim, with a note, once the frame on screen is no longer the measured one;
        back on that frame they are current again."""
        m = self._measured
        if m is None or self._measuring:
            return
        n, tc = m
        stale = frame_index(self.t, self.ref_fps()) != n
        text = f"Measured at {tc}. Press M to measure this frame." if stale else None
        if self.metrics_view._stale != text:
            self.metrics_view.set_stale(text)

    def moving(self):
        """Loaded videos that follow the timeline – every loaded video except the held ones."""
        return [i for i in self.loaded() if not self.slots[i].held]

    def _master(self):
        act = [i for i in self.moving() if i not in self._waiting]
        if self.audio_slot in act:
            return self.slots[self.audio_slot]
        r = self.canvas.ref_slot()
        return self.slots[r] if r in act else (self.slots[act[0]] if act else None)

    def _target(self, s, t):
        tgt = t + s.offset_t
        if s.duration:
            tgt = min(tgt, max(0.0, s.duration - 0.5 / (s.fps or 25.0)))
        return max(0.0, tgt)

    def seek_all(self, t, exact=True):
        """Move every video that is not held to timeline time t. exact=False lands on key frames (scrub preview)."""
        self._bf_cancel()
        d = self.duration()
        t = clamp(t, 0.0, d if d > 0 else t)
        self.t = t
        for i in self.moving():
            s = self.slots[i]
            s.clear_view()
            if exact:
                T = self._target(s, t)
                s.show_time(T)
                self._expect(i, t, T)
            else:
                s.expect = None
                s.seek(self._target(s, t), exact=False)
        if self.playing:
            self._gate_starts(force=True)
        self._update_time_label()
        if not self.playing:
            if exact:
                self.hdr_timer.start()
            self._settle_until = time.monotonic() + 1.5
            if not self.settle_timer.isActive():
                self.settle_timer.start()

    def _settle_tick(self):
        if self.playing or time.monotonic() > self._settle_until:
            self.settle_timer.stop()
            return
        for i in self.loaded():
            self.slots[i].dirty = True
        self.canvas.update()

    def _range(self):
        d = self.duration()
        a = self.in_t if self.in_t is not None else 0.0
        b = self.out_t if self.out_t is not None else d
        return a, b

    def toggle_play(self):
        if not self.loaded():
            return
        if not self.playing:
            if not self.moving():
                self.status.showMessage("Every video is held – release one to play (Ctrl+1 / 2 / 3).", 4000)
                return
            a, b = self._range()
            if self.t >= b - 0.08 or self.t < a - 0.01:
                self.seek_all(a)
            self._bf_cancel()
            self.playing = True
            self._last_tick = time.monotonic()
            self._last_trim.clear()
            self._resync_after.clear()
            self._waiting.clear()
            for i in self.moving():
                s = self.slots[i]
                s.clear_view()
                s.expect = None
                s.set_speed(self.speed)
            self._gate_starts(force=True)
            self.canvas.playing = True
            self._update_render_scales()
        else:
            self._pause_aligned()
        self.play_btn.setIcon(make_icon("pause" if self.playing else "play"))

    def _starts_later(self, s):
        return self.t + s.offset_t < -0.5 / (s.fps or 25.0)

    def _gate_starts(self, force=False):
        """While playing: a clip whose start is still ahead on the timeline waits, paused on its first frame,
        and starts the moment the timeline reaches it (instead of being re-seeked to 0 every tick)."""
        for i in self.moving():
            s = self.slots[i]
            if self._starts_later(s):
                if i not in self._waiting or force:
                    s.set_pause(True)
                    if i not in self._waiting:
                        s.show_time(0.0)
                    self._waiting.add(i)
            elif i in self._waiting or force:
                self._waiting.discard(i)
                s.set_speed(self.speed)
                s.set_pause(False)
                self._last_trim.pop(i, None)
                self._resync_after[i] = time.monotonic() + 0.6

    def _pause_aligned(self):
        self.playing = False
        self.canvas.playing = False
        self._waiting.clear()
        for i in self.moving():
            self.slots[i].set_pause(True)
            self.slots[i].set_speed(self.speed)
        self._update_render_scales()          # paused: always full resolution
        fps = self.ref_fps()
        n = frame_index(self.t, fps)
        self.seek_all((n + 0.25) / fps)       # land every video on the same frame
        self.play_btn.setIcon(make_icon("play"))

    def step(self, direction):
        if not self.loaded():
            return
        fps = self.ref_fps()
        if self._bf is not None and not self.playing and self._bf_step(direction, fps):
            return
        self._bf_cancel()
        was_playing = self.playing
        if self.playing:
            self._pause_aligned()
        n = frame_index(self.t, fps)
        t_new = max(0.0, (n + direction + 0.25) / fps)
        if not was_playing:
            if self._step_cached(t_new, fps):
                return
            if direction == 1 and self._frame_step_all(t_new, fps):
                return
            if direction == -1 and self._bf_start(t_new, fps):
                return
        self.seek_all(t_new)

    # ---- frame cache: every frame shown while paused is kept on the GPU (as many as the VRAM budget allows),
    # keyed by its timeline frame number, so stepping back and forth over recent frames is instant
    def _cacheable(self, i, fps=None):
        s = self.slots[i]
        fps = fps or self.ref_fps()
        return (s.ring_cap > 0 and not s.held and s.has_media and s.fps
                and abs(s.fps - fps) <= 0.001 * fps)

    def _expect(self, i, t, T):
        """Tell slot i which frame its pending paused navigation will show (it then keeps a copy of it). Only on
        the canonical frame positions ((n + 0.25) / fps), and only for videos at the reference frame rate, where
        "timeline frame n" means exactly one picture."""
        s = self.slots[i]
        fps = self.ref_fps()
        n = frame_index(t, fps)
        if self.playing or abs(t - (n + 0.25) / fps) > 1e-6 or not self._cacheable(i, fps) or T <= 0:
            s.expect = None
            return
        fd = 1.0 / s.fps
        s.expect = (n, T - fd - 1e-3, T + 1e-3)
        s._cand = None
        if not self.cache_timer.isActive():
            self.cache_timer.start()

    def _cache_tick(self):
        now = time.monotonic()
        pending = False
        render = False
        for s in self.slots:
            if s.expect is not None:
                pending = True
                render = s.poll_cache(now) or render
        if render:
            self.canvas.update()
        if not pending:
            self.cache_timer.stop()

    def _step_cached(self, t_new, fps):
        """Show the frames for t_new straight from the cache if every moving video has it; mpv is moved there in
        the background (its own frame replaces the cached one when it arrives – they are identical)."""
        mv = self.moving()
        if not mv:
            return False
        n = frame_index(t_new, fps)
        if abs(t_new - (n + 0.25) / fps) > 1e-6:
            return False
        for i in mv:
            if not self._cacheable(i, fps) or n not in self.slots[i].ring:
                return False
        self.t = t_new
        for i in mv:
            s = self.slots[i]
            T = self._target(s, t_new)
            s.show_cached(n, T)
            s.show_time(T)
            self._expect(i, t_new, T)
        self._after_nav(1.0)
        return True

    def _after_nav(self, settle=1.0):
        self._update_time_label()
        self.canvas.update()
        self.overlay.update()
        self.canvas.refresh_hover_pixels()
        self.hdr_timer.start()
        self._settle_until = time.monotonic() + settle
        if not self.settle_timer.isActive():
            self.settle_timer.start()

    def _quiet(self, ms=350):
        """Frame-stepping briefly plays: keep the audio video muted for a moment so steps do not click."""
        if 0 <= self.audio_slot < 3 and self.slots[self.audio_slot].has_media:
            self.slots[self.audio_slot].set_mute(True)
            self.unmute_timer.start(ms)

    def _unmute(self):
        if self._bf is not None:
            self.unmute_timer.start(200)
            return
        for s in self.slots:
            s.set_mute(False)

    def _frame_step_all(self, t_new, fps):
        """One frame forward without seeking: every moving video decodes just its next frame. Only used when each
        video is sitting on the frame it should show and runs at the reference frame rate; otherwise returns False
        and the caller seeks (which is exact but has to decode from the previous key frame)."""
        d = self.duration()
        if d and t_new > d:
            return False
        plan = []
        for i in self.moving():
            s = self.slots[i]
            sfps = s.fps or fps
            if abs(sfps - fps) > 0.01 * fps:
                return False
            if s.view_key is not None or s._get("seeking", False):
                return False           # mpv is still on its way to the frame on screen
            tp = s.exact_time_pos()
            want = self.t + s.offset_t
            if tp is None or want < 0 or (s.duration and self._target(s, t_new) >= s.duration - 1.0 / sfps):
                return False
            if not (-0.1 / sfps <= want - tp < 0.95 / sfps):
                return False           # not on its frame (still seeking / clamped at the start): seek instead
            plan.append((i, s))
        if not plan:
            return False
        self._quiet()
        for i, s in plan:
            if not s.frame_step():
                return False
            self._expect(i, t_new, self._target(s, t_new))
        self.t = t_new
        self._after_nav(1.0)
        return True

    # ---- back-fill: stepping back over long-GOP video has to decode from the previous key frame. The first step
    # back lands on its frame as fast as a plain seek; then, while you look at it, the frames before it are decoded
    # (seek a few frames earlier, step forward, keep each one), so the next steps back are instant. Steps during
    # the filling only change which kept frame is shown (or wait for one that is about to be kept).
    def _bf_start(self, t_new, fps):
        mv = self.moving()
        n_t = frame_index(t_new, fps)
        if not mv or n_t < 3:
            return False
        for i in mv:
            if not self._cacheable(i, fps):
                return False
        for i in mv:                                   # 1. land on the wanted frame like a plain step
            s = self.slots[i]
            s.clear_view()
            T = self._target(s, t_new)
            s.show_time(T)
            self._expect(i, t_new, T)
        self.t = t_new
        self._bf = {"phase": "land", "show": n_t, "target": n_t, "fps": fps, "slots": mv,
                    "deadline": time.monotonic() + 12.0, "t0": time.monotonic()}
        self._after_nav(1.0)
        self.bf_timer.start()
        return True

    def _bf_step(self, direction, fps):
        """A step while back-filling: show a kept frame without disturbing the filling, or wait for the frame
        the filling is about to keep. Returns False when the step is outside – the caller cancels and seeks."""
        bf = self._bf
        if abs(fps - bf["fps"]) > 1e-6:
            return False
        n2 = bf["show"] + direction
        if n2 < 0:
            return False
        t2 = (n2 + 0.25) / fps
        if all(n2 in self.slots[i].ring for i in bf["slots"]):
            for i in bf["slots"]:
                s = self.slots[i]
                s.show_cached(n2, self._target(s, t2))
            bf["show"] = n2
            self.t = t2
            self._after_nav(0.5)
            return True
        if bf["phase"] == "fill" and bf["lo"] <= n2 <= bf["hi"]:
            bf["show"] = n2                            # about to be kept – shown the moment it is
            self.t = t2
            self._update_time_label()
            return True
        return False

    def _bf_tick(self):
        bf = self._bf
        if bf is None:
            self.bf_timer.stop()
            return
        now = time.monotonic()
        mv = bf["slots"]
        fps = bf["fps"]
        if any(not self.slots[i].has_media or self.slots[i].held for i in mv) or set(mv) != set(self.moving()):
            self._bf_cancel()
            self.seek_all(self.t)
            return
        if now > bf["deadline"]:
            log.info("back-fill timed out (%s)", bf["phase"])
            show_t = (bf["show"] + 0.25) / fps
            self._bf_cancel()
            self.seek_all(show_t)
            return
        # show the wanted frame as soon as it is kept
        if all(bf["show"] in self.slots[i].ring for i in mv) and \
                any(self.slots[i].view_key != bf["show"] for i in mv) and bf["phase"] == "fill":
            st = (bf["show"] + 0.25) / fps
            for i in mv:
                self.slots[i].show_cached(bf["show"], self._target(self.slots[i], st))
            self._after_nav(0.5)
        if bf["phase"] == "land":
            n_t = bf["target"]
            if not all(n_t in self.slots[i].ring for i in mv):
                return                                  # still landing on the wanted frame
            caps = min(self.slots[i].ring_cap for i in mv)
            k = min(BACKFILL, caps - 2)
            lo = n_t - k
            while lo < n_t and any((lo + 0.25) / fps + self.slots[i].offset_t <= 0 for i in mv):
                lo += 1
            hi = n_t - 1
            while hi >= lo and all(hi in self.slots[i].ring for i in mv):
                hi -= 1                                 # already kept from earlier stepping
            if hi - lo < 1:
                self._bf_done()
                return
            # 2. keep showing the frames being looked at; take mpv back a few frames and step forward
            st = (bf["show"] + 0.25) / fps
            for i in mv:
                s = self.slots[i]
                if bf["show"] in s.ring:
                    s.show_cached(bf["show"], self._target(s, st))
            t_lo = (lo + 0.25) / fps
            for i in mv:
                s = self.slots[i]
                T = self._target(s, t_lo)
                s.show_time(T)
                self._expect(i, t_lo, T)
            bf.update(phase="fill", lo=lo, hi=hi, n=lo, deadline=now + 10.0)
            return
        n = bf["n"]
        if not all(n in self.slots[i].ring for i in mv):
            return                                      # decoding / seeking to frame n
        if n >= bf["hi"]:
            self._bf_done()
            return
        t_next = (n + 1.25) / fps
        self._quiet(400)
        for i in mv:
            s = self.slots[i]
            s.frame_step()
            self._expect(i, t_next, self._target(s, t_next))
        bf["n"] = n + 1
        bf["deadline"] = now + 4.0

    def _bf_done(self):
        """Filling finished: bring mpv to the frame on screen (one step if it is the next one)."""
        bf = self._bf
        self._bf = None
        self.bf_timer.stop()
        fps = bf["fps"]
        show = bf["show"]
        t_show = (show + 0.25) / fps
        self.t = t_show
        if bf["phase"] == "fill":
            log.info("back-fill: frames %d–%d kept in %.2f s", bf["lo"], bf["hi"], time.monotonic() - bf["t0"])
            adjacent = show == bf["n"] + 1 and all(self.slots[i].exact_time_pos() is not None for i in bf["slots"])
            for i in bf["slots"]:
                s = self.slots[i]
                T = self._target(s, t_show)
                if show in s.ring:
                    s.show_cached(show, T)              # mpv's own frame replaces it when it arrives
                if adjacent:
                    s.frame_step()
                else:
                    s.show_time(T)
                self._expect(i, t_show, T)
            if adjacent:
                self._quiet(400)
        self._after_nav(1.0)

    def _bf_cancel(self):
        if self._bf is None:
            return
        for i in self._bf["slots"]:
            self.slots[i].clear_view()
        self._bf = None
        self.bf_timer.stop()

    def jump(self, dt):
        if self.playing:
            self._pause_aligned()
        fps = self.ref_fps()
        self.seek_all((frame_index(max(0.0, self.t + dt), fps) + 0.25) / fps)

    def _jump_to(self, t):
        if self.playing:
            self._pause_aligned()
        fps = self.ref_fps()
        self.seek_all((frame_index(t, fps) + 0.25) / fps)

    # ---- scrubbing: key-frame previews while the mouse moves (instant even in long-GOP files), the exact frame as
    # soon as it rests for a moment or is released
    def _scrub_start(self):
        self._was_playing = self.playing
        if self.playing:
            self._pause_aligned()

    def _on_scrub(self, t):
        self._pending_seek = t
        self.t = t
        self._update_time_label()
        if not self.scrub_timer.isActive():
            self.scrub_timer.start()
        self.scrub_exact_timer.start()

    def _flush_scrub(self):
        if self._pending_seek is not None:
            self.seek_all(self._pending_seek, exact=not self.fast_scrub)

    def _scrub_exact(self):
        fps = self.ref_fps()
        self.seek_all((frame_index(self.t, fps) + 0.25) / fps)

    def _scrub_end(self):
        self.scrub_exact_timer.stop()
        if self._pending_seek is not None:
            fps = self.ref_fps()
            self.seek_all((frame_index(self._pending_seek, fps) + 0.25) / fps)
            self._pending_seek = None
        if self._was_playing:
            self.toggle_play()

    # ---- hold: freeze one video on its frame while the others move on
    def toggle_hold(self, i):
        s = self.slots[i]
        if not s.has_media:
            return
        if s.held:
            self.release_hold(i)
        else:
            self.hold(i)

    def hold(self, i):
        s = self.slots[i]
        if not s.has_media or s.held:
            return
        # stepping back keeps mpv on other frames than the one shown: hold the one shown, and take mpv there
        filling, key, at = self._bf is not None, s.view_key, s.view_t
        self._bf_cancel()
        s.held = True
        s.expect = None
        if filling:
            if key is None or not s.show_cached(key, at):
                at = self._target(s, self.t)
            s.show_time(at)
            self.seek_all(self.t)                  # the others go back to the frame they show
        if s.render_scale < 1.0:
            s.render_scale = 1.0              # a held picture is looked at: full resolution
            s.dirty = True
        s.set_pause(True)
        tp = at if filling else s.exact_time_pos()
        s.hold_tc = fmt_tc(tp, s.fps or self.ref_fps()) if tp is not None else ""
        if self.playing and not self.moving():
            self._pause_aligned()
        self._last_trim.pop(i, None)
        self._update_hold_ui()
        self.status.showMessage(f"{theme.SLOT_NAMES[i]} is held on its frame – the other videos keep moving. "
                                f"Release it (Ctrl+{i + 1}) to play on from this frame.", 6000)

    def release_hold(self, i, quiet=False):
        """Un-freeze: the video continues from the frame it was held on, so its time offset becomes
        (its frame) − (the timeline position)."""
        s = self.slots[i]
        if not s.held:
            return
        self._bf_cancel()
        s.held = False
        s.hold_tc = ""
        fps = self._offset_rate()
        tp = s.exact_time_pos()
        s.clear_view()
        if tp is not None and s.has_media:
            frames = int(round((tp - self.t) * fps))
            self._set_offsets_silently(i, frames, self.off_x[i].value(), self.off_y[i].value())
            self._update_timeline()
            if self.playing:
                self._last_trim.pop(i, None)
                self._gate_starts()
                if i not in self._waiting:
                    s.set_speed(self.speed)
                    s.set_pause(False)
            else:
                s.show_time(self._target(s, self.t))
                self._settle_until = time.monotonic() + 1.5
                if not self.settle_timer.isActive():
                    self.settle_timer.start()
            if not quiet:
                sign = "+" if frames >= 0 else "−"
                self.status.showMessage(f"{theme.SLOT_NAMES[i]} released – it plays on from the held frame "
                                        f"(time offset now {sign}{abs(frames)} frames, see Tune).", 6000)
        self._update_hold_ui()
        if self.playing:
            self._update_render_scales()

    def release_all_holds(self, quiet=False):
        held = [i for i in self.loaded() if self.slots[i].held]
        for i in held:
            self.release_hold(i, quiet=True)
        if held and not quiet:
            self.status.showMessage("All videos released – each plays on from the frame it was held on.", 5000)
        return bool(held)

    def _commit_holds(self, what):
        """Analysis works with the time offsets, so held videos are released first (that fixes their offsets)."""
        if self.release_all_holds(quiet=True):
            self.status.showMessage(f"Held videos were released before {what} – their offsets now match the "
                                    "frames they were held on.", 6000)

    def _update_hold_ui(self):
        for i, b in enumerate(self.hold_btns):
            s = self.slots[i]
            b.setVisible(s.has_media)
            b.blockSignals(True)
            b.setChecked(s.held)
            b.blockSignals(False)
        self._update_actions()                  # the time box of a held video is off until it is released
        self.overlay.update()

    # ---- in / out points
    def mark_in(self):
        if not self.loaded():
            return
        self.in_t = self.t
        if self.out_t is not None and self.out_t <= self.in_t:
            self.out_t = None
        self._update_inout()

    def mark_out(self):
        if not self.loaded():
            return
        self.out_t = self.t
        if self.in_t is not None and self.in_t >= self.out_t:
            self.in_t = None
        self._update_inout()

    def clear_inout(self):
        self.in_t = self.out_t = None
        self._update_inout()

    def _update_inout(self):
        self.timeline.set_inout(self.in_t, self.out_t)
        self.graph.set_inout(self.in_t, self.out_t)
        fps = self.ref_fps()
        if self.in_t is None and self.out_t is None:
            self.status.showMessage("In / Out cleared", 2500)
        else:
            a = fmt_tc(self.in_t, fps) if self.in_t is not None else "start"
            b = fmt_tc(self.out_t, fps) if self.out_t is not None else "end"
            self.status.showMessage(f"Range  {a}  →  {b}   ·   Loop (L) plays just this part, X clears", 5000)
        self.clip_range.setCurrentIndex(1 if (self.in_t is not None or self.out_t is not None) else 0)

    def _on_speed(self, idx):
        self.speed = SPEEDS[idx]
        for i in self.loaded():
            self.slots[i].set_speed(self.speed)
        self._last_trim.clear()

    def _on_audio(self, idx):
        self.audio_slot = idx if idx < 3 else -1
        self._apply_audio()

    def _apply_audio(self):
        for i, s in enumerate(self.slots):
            if not s.has_media:
                continue
            s.set_audio(i == self.audio_slot)
            s.set_volume(self.vol.value())

    def _tick(self):
        now = time.monotonic()
        dt = now - self._last_tick
        self._last_tick = now
        if not self.playing:
            return
        master = self._master()
        if master is not self._tick_master:
            if self._tick_master is not None:           # the others follow another video now: the one that was
                for i in self.moving():                 # being nudged back into step may be the new leader
                    self.slots[i].set_speed(self.speed)
                self._last_trim.clear()
            self._tick_master = master
        mt = master.time_pos() if master is not None else None
        if mt is not None and not master.eof():
            self.t = max(0.0, mt - master.offset_t)
        else:
            self.t += dt * self.speed               # no running clip to follow (all ended / not started yet)
        self._gate_starts()
        a, b = self._range()
        d = self.duration()
        ended = (b > 0 and self.t >= b - 0.03) or all(self.slots[i].eof() for i in self.moving())
        if ended:
            if self.loop:
                self.seek_all(a)
                self._last_trim.clear()
            else:
                self.t = min(b, d) if d else b
                self._pause_aligned()
                return
        for i in self.moving():
            s = self.slots[i]
            if s is master or i in self._waiting:
                continue
            tp = s.time_pos()
            if tp is None or s.eof():
                continue
            drift = tp - (self.t + s.offset_t)
            if abs(drift) > 0.4:
                # far off (decoder could not keep up): one exact seek, then give it time to land – re-seeking every
                # tick restarts the decode from the key frame each time and it never catches up
                if now >= self._resync_after.get(i, 0.0):
                    s.seek(self.t + s.offset_t + min(0.25, 0.1 * self.speed))
                    self._resync_after[i] = now + 1.0
                    self._last_trim[i] = None
                continue
            target = self.speed
            if abs(drift) > 0.012:
                target = self.speed * (1 - clamp(drift * 1.5, -0.08, 0.08))
            if self._last_trim.get(i) is None or abs(self._last_trim[i] - target) > 0.002:
                s.set_speed(target)
                self._last_trim[i] = target
        self._update_time_label()

    # ================================================================ layout / view
    def set_layout(self, kind):
        if self.flicker_btn.isChecked() and kind != "single":
            self.flicker_btn.setChecked(False)
        self._prev_layout = None
        self.canvas.set_layout(kind)
        self.layout_btns[kind].setChecked(True)
        self.overlay.update()

    def flip_to(self, i):
        c = self.canvas
        if i not in c.active():
            return
        if c.layout_mode == "single" and c.single == i and self._prev_layout:
            self.set_layout(self._prev_layout)
            return
        prev = c.layout_mode if c.layout_mode != "single" else self._prev_layout
        c.single = i
        self.set_layout("single")
        self._prev_layout = prev

    def _on_tab(self):
        """Tab shows the next video – except in a number, list or text field, where it moves on to the next field."""
        fw = QApplication.focusWidget()
        fields = (QAbstractSpinBox, QComboBox, QLineEdit)
        if isinstance(fw, fields) or isinstance(fw.parentWidget() if fw else None, fields):
            self.focusNextChild()
            return
        self.cycle_single()

    def cycle_single(self):
        act = self.canvas.active()
        if not act:
            return
        c = self.canvas
        cur = c.single_slot()
        nxt = act[(act.index(cur) + 1) % len(act)] if cur in act else act[0]
        prev = c.layout_mode if c.layout_mode != "single" else self._prev_layout
        c.single = nxt
        self.set_layout("single")
        self._prev_layout = prev

    def cycle_wipe_dir(self):
        c = self.canvas
        c.wipe_orient = WIPE_ORIENT[(WIPE_ORIENT.index(c.wipe_orient) + 1) % len(WIPE_ORIENT)]
        self._update_wipe_btn()
        if c.layout_mode != "wipe" and len(c.active()) >= 2:
            self.set_layout("wipe")
        c.update()
        self.overlay.update()

    def _update_wipe_btn(self):
        o = self.canvas.wipe_orient
        self.wipe_dir_btn.setIcon(make_icon("wipe_" + o))
        self.wipe_dir_btn.setToolTip(WIPE_NAMES[o] + "  –  click or press W to change")

    def _cycle_combo(self, combo, d):
        combo.setCurrentIndex((combo.currentIndex() + d) % combo.count())
        self.status.showMessage(combo.currentText(), 2000)

    def _toggle_one(self):
        if self.canvas.is_actual():
            self.canvas.fit()
        else:
            h = self.canvas.hover
            pos = None
            if h:
                pos = h["pos"]
            self.canvas.actual_pixels(pos)

    def _on_view(self):
        if self.playing:
            self._update_render_scales()
        self._align_info()
        cells = self.canvas.compute_cells(*self.canvas.size_px())
        cell = next((c for c in cells if c.kind != "empty"), None)
        if cell:
            g = self.canvas.slot_geom(cell.rect, self.canvas.primary_slot(cell))
            if g:
                self.zoom_label.setText(f"{g[3] * 100:.0f}%")
        mag = self.canvas.loupe_mag / self.canvas.dpr()
        if abs(self.loupe_mag.value() - mag) > 0.05:
            self.loupe_mag.blockSignals(True)
            self.loupe_mag.setValue(mag)
            self.loupe_mag.blockSignals(False)
        self.overlay.update()
        self._schedule_scopes()

    def _on_filter(self, i):
        self.canvas.filter = i
        self._fit_toolbar_words_soon()          # the list is as wide as its item: the bar may need to make room
        self.canvas.update()

    def _on_channel(self, i):
        self.canvas.channel = i
        self._fit_toolbar_words_soon()
        self.canvas.update()
        self.overlay.update()

    def _on_enhance(self, i):
        self.canvas.enhance = i
        if self.playing:
            QTimer.singleShot(0, self._update_render_scales)
        for w in (self.enh_caption, self.enh_slider, self.enh_label):
            w.setVisible(i > 0)
        self._fit_toolbar_words_soon()
        self.canvas.update()
        self.overlay.update()

    def _on_enh_gain(self, v):
        g = 32 ** (v / 100.0)                 # 1 .. 32, log scale
        self.canvas.enh_gain = round(g, 1)
        self.enh_label.setText(f"×{g:.1f}" if g < 10 else f"×{g:.0f}")
        self.canvas.update()
        self.overlay.update()

    def _on_grid(self, b):
        self.canvas.grid = b
        self.canvas.update()

    def _on_hud(self, b):
        self.overlay.hud = b
        self.overlay.update()

    def _on_pix(self, b):
        self.canvas.pixel_info = b
        self.canvas.refresh_hover_pixels()
        self.overlay.update()

    def _on_loupe(self, b):
        self.canvas.loupe = b
        if self.playing:
            QTimer.singleShot(0, self._update_render_scales)
        self.canvas.update()
        self.overlay.update()
        if b:
            self.status.showMessage("Loupe on – hover over the picture · Alt + wheel changes the magnification", 4000)

    def _on_loupe_mag(self, v):
        self.canvas.loupe_mag = float(v) * self.canvas.dpr()
        self.canvas.update()
        self.overlay.update()

    def _on_loupe_size(self, v):
        self.canvas.loupe_size = int(v)
        self.canvas.update()
        self.overlay.update()

    def toggle_fullscreen(self):
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def _escape(self):
        fw = QApplication.focusWidget()
        if isinstance(fw, (QAbstractSpinBox, QLineEdit)) and fw.window() is self:
            self.canvas.setFocus()           # first Esc only leaves the box: the keys control the picture again
            return
        if self.isFullScreen():
            self.showNormal()
        elif self.flicker_btn.isChecked():
            self.flicker_btn.setChecked(False)
        elif self.canvas.roi:
            self.clear_roi()

    def _on_frame(self):
        self._schedule_scopes()
        self.canvas.refresh_hover_pixels()
        self.overlay.update()
        if self._np_crop_pending:
            QTimer.singleShot(0, self._numpy_crop)

    def overlay_status(self):
        if self.flicker_btn.isChecked():
            return f"flicker {self.flicker_combo.currentData()} ms"
        return ""

    # ---- flicker
    def _on_flicker(self, on):
        c = self.canvas
        if on:
            if len(c.active()) < 2:
                self.flicker_btn.setChecked(False)
                self.status.showMessage("Open at least two videos to flicker between them.", 4000)
                return
            self._flicker_prev = c.layout_mode if c.layout_mode != "single" else (self._prev_layout or "side")
            if c.single not in c.active():
                c.single = c.ref_slot()
            c.set_layout("single")
            self.layout_btns["single"].setChecked(True)
            self.flicker_timer.start()
        else:
            self.flicker_timer.stop()
            if self._flicker_prev:
                prev, self._flicker_prev = self._flicker_prev, None
                c.set_layout(prev)
                self.layout_btns[prev].setChecked(True)
        self.overlay.update()

    def _flicker_step(self):
        c = self.canvas
        act = c.active()
        if len(act) < 2:
            self.flicker_btn.setChecked(False)
            return
        cur = c.single_slot()
        c.single = act[(act.index(cur) + 1) % len(act)] if cur in act else act[0]
        c.update()
        self.overlay.update()
        self.canvas.refresh_hover_pixels()

    def _on_flicker_interval(self, _i):
        self.flicker_timer.setInterval(int(self.flicker_combo.currentData() or 500))

    # ---- graph
    def _on_graph_btn(self, on):
        self.graph.setVisible(on)
        if on:
            self.graph.set_time(self.t, self.duration())
            if not self.graph.has_data():
                self.status.showMessage("Bit-rate data appears as videos load" +
                                        ("; run “Analyze whole clip” for VMAF / PSNR / SSIM." if util.PRO_TOOLS
                                         else "."), 5000)

    # ================================================================ tune tab
    def _on_style(self, i):
        self.canvas.diff_style = i
        self.canvas.update()
        self.overlay.update()

    def _gain_from_slider(self, v):
        return 64 ** (v / 100.0)

    def _on_gain(self, v):
        g = self._gain_from_slider(v)
        self.canvas.diff_gain = g
        self.gain_label.setText(f"×{g:.1f}" if g < 10 else f"×{g:.0f}")
        self.canvas.update()
        self.overlay.update()

    def _bump_gain(self, f):
        g = clamp(self.canvas.diff_gain * f, 1.0, 64.0)
        self.gain_slider.setValue(int(round(math.log(g, 64) * 100)))

    def _on_thresh(self, v):
        self.canvas.diff_thresh = v
        self.canvas.update()
        self.overlay.update()

    def _on_hw(self, _i):
        self.hwdec = self.hw_combo.currentData() or "auto-safe"
        for sl in self.slots:
            sl.ring_drop()
        for s in self.slots:
            s.set_option("hwdec", self.hwdec)
        if self.loaded():
            self.seek_all(self.t)
        self.hw_status.setText("")
        QTimer.singleShot(1500, self._report_decoders)

    def _on_fast_scrub(self, on):
        self.fast_scrub = bool(on)

    def _gpu(self, i):
        """Let FFmpeg decode slot i on the GPU? Only for codecs where that is faster (HEVC, AV1)."""
        info = self.infos.get(i)
        return bool(info and jobs.gpu_worth_it(getattr(info, "codec_id", "")))

    def _on_gpu_decode(self, on):
        jobs.GPU_DECODE = bool(on)

    def _on_lighter(self, on):
        self.lighter_play = bool(on)
        self._update_render_scales()

    def _report_decoders(self):
        """Which decoder each video really uses (mpv falls back to the CPU for codecs the GPU cannot do)."""
        parts = []
        for i in self.loaded():
            s = self.slots[i]
            hw = s.hwdec_current()
            parts.append(f"{theme.SLOT_NAMES[i]}: {('graphics card – ' + hw) if hw else 'processor'}")
        if parts:
            log.info("decoders: %s (mode %s)", ", ".join(parts), self.hwdec)
        self.hw_status.setText(("In use now – " + "   ·   ".join(parts)) if parts else "")

    def _on_flip(self, _on):
        for sl in self.slots:
            sl.ring_drop()           # cached frames were drawn with the old settings
        Slot.flip_y = not Slot.flip_y
        Slot.calibrated = True
        if self.canvas.gl_id:                  # remembered with this graphics card's measured orientation
            self._orientation_set(self.canvas.gl_id, Slot.flip_y)
        for s in self.slots:
            s.dirty = True
        self.canvas.update()

    def _on_cscale(self, _i):
        for sl in self.slots:
            sl.ring_drop()           # cached frames were drawn with the old settings
        val = self.cscale_combo.currentData()
        for s in self.slots:
            s.set_option("cscale", val)
        for s in self.slots:
            s.dirty = True
        self.canvas.update()

    def _on_tonemap(self, _i):
        val = self.tm_combo.currentData() or "auto"      # mpv's word (the list shows plain names)
        self.tonemap = val
        for sl in self.slots:
            sl.ring_drop()           # cached frames were drawn with the old settings
        for s in self.slots:
            s.set_option("tone-mapping", val)
            s.dirty = True
        self.canvas.update()

    def _on_offsets(self, i):
        self._put_offset(i, self.off_t[i].value() / self._offset_rate(),
                         (self.off_x[i].value(), self.off_y[i].value()))
        self._update_timeline()
        if self.loaded():
            self.seek_all(self.t)
        self.canvas.update()
        self.canvas.refresh_hover_pixels()

    def _reset_offsets(self):
        stopped = self._stop_align_for_change(always=True)     # also when there is nothing to reset yet
        self._bars_waiting = [w for w in self._bars_waiting if w[0] != self.auto_align]
        for i in range(3):
            self._set_offsets_silently(i)        # one seek afterwards instead of nine
        self._update_timeline()
        if self.loaded():
            self.seek_all(self.t)
        self.canvas.update()
        self.canvas.refresh_hover_pixels()
        if not stopped:
            self.align_status.setText("")

    def _on_ref(self, i):
        self._offset_fps = self._offset_fps or self._own_ref_fps()
        self.canvas.ref = i
        self._session_ref = None                  # the user's own choice (or the only one left) from now on
        self._stop_align_for_change()
        self._recount_offsets()
        self._update_timeline()
        self._push_fps()
        self._check_measure_stale()
        self.canvas.update()
        self.overlay.update()

    # ================================================================ black bars
    def _on_bars(self, on):
        if self.bars_chk.isChecked() != on:
            self.bars_chk.blockSignals(True)
            self.bars_chk.setChecked(on)
            self.bars_chk.blockSignals(False)
        for i in range(3):
            self._apply_crop(i)
        if on:
            for i in self.loaded():
                if self.crop_coded.get(i) is None and not self._bars_busy(i):
                    self._start_crop_detect(i)
            self._numpy_crop()
            self.status.showMessage("Ignoring black bars – only the picture areas are compared", 4000)
        self.canvas.update()
        self.canvas.viewChanged.emit()

    def detect_bars_here(self):
        """Measure the bars of every video on the frame that is on screen now."""
        act = self.loaded()
        if not act:
            return
        if self.playing:
            self._pause_aligned()
        for i in act:
            self._start_crop_detect(i, here=True)
            if f"bars{i}" in self.active_jobs:
                self._bars_here.add(i)              # the status line reports when these are in
        if not self.bars_btn.isChecked():
            self.bars_btn.setChecked(True)          # _on_bars runs the detection
        else:
            self._numpy_crop()
        if self._bars_here:
            self.status.showMessage("Measuring the black bars on this frame…", 3000)
        else:
            self._say_bars_here()
        self._bars_settled()

    def _say_bars_here(self):
        dark = [theme.SLOT_NAMES[i] for i in self.loaded() if self._bars_note.get(i) == "dark"]
        if dark:
            self.status.showMessage(f"{', '.join(dark)}: this frame is too dark to tell – move to a brighter shot "
                                    "and detect again.", 6000)
        else:
            self.status.showMessage("Black bars measured on this frame.", 3000)

    def _bars_busy(self, i):
        return i in self._np_crop_pending or f"bars{i}" in self.active_jobs

    def _bar_rounds(self, i):
        """Times (seconds into file i) of the frames its bars are measured on: spread evenly over the timeline,
        the same moments for every video, so versions of one film are judged on the same pictures. Three
        rounds; the later ones are only read when a video is too dark in the first."""
        s = self.slots[i]
        total = self.duration()
        rounds = []
        for part in (0.5, 0.25, 0.75):
            ts = [total * (k + part) / BAR_FRAMES + s.offset_t for k in range(BAR_FRAMES)]
            ts = [t for t in ts if 0.0 <= t <= s.duration - 0.2]
            if len(ts) < BAR_FRAMES // 2:           # much shorter than the others: spread over its own length
                ts = [s.duration * (k + part) / BAR_FRAMES for k in range(BAR_FRAMES)]
            rounds.append(ts)
        return rounds

    def _start_crop_detect(self, i, here=False):
        """Measure the black bars of slot i in the background, on frames FFmpeg reads from the file: spread over
        the whole video, or with here set (Detect on this frame) the one frame on screen. Without FFmpeg, and for
        a rotated video (its coded frames lie differently from what is shown), the picture on screen is measured
        instead, as soon as it is shown."""
        s = self.slots[i]
        if not s.has_media:
            return
        name = f"bars{i}"
        self._bars_here.discard(i)
        if not self.ffmpeg or s.rotated or not s.duration:
            self._cancel_job(name)
            self._np_crop_pending.add(i)
        else:
            self._np_crop_pending.discard(i)
            at = None
            if here:
                pos = s.time_pos()
                pos = self._target(s, self.t) if pos is None else pos
                fps = s.fps or 25.0                 # the frame on screen: the last one starting at or before pos
                rounds, exact = [[max(0.0, (math.floor(pos * fps + 1e-6) - 0.25) / fps)]], True
                at = fmt_tc(self.t, self.ref_fps())
            else:
                rounds, exact = self._bar_rounds(i), s.duration < BAR_EXACT_BELOW
            ff, path, thresh, stream = self.ffmpeg, s.path, analysis.BAR_THRESHOLD, s.video_index()
            self._start_job(name, lambda job: jobs.clip_bars(job, ff, path, rounds, thresh, exact, stream=stream),
                            done=lambda res, i=i, path=path, at=at: self._on_clip_bars(i, path, res, at),
                            failed=lambda _msg, i=i, path=path, at=at: self._on_clip_bars(i, path, None, at))
        self._update_bars_labels()

    def _on_clip_bars(self, i, path, res, at=None):
        """A measurement of slot i by FFmpeg is in (res None: it failed). at: the timecode of the one frame that
        was measured, None for the whole video."""
        self.active_jobs.pop(f"bars{i}", None)
        say = i in self._bars_here
        self._bars_here.discard(i)
        s = self.slots[i]
        if s.path != path:
            return
        if at is None:
            self._bars_measured.add(i)
        size = s.coded or s.dims
        if res is None or not size or tuple(res["size"]) != tuple(size):
            self._np_crop_pending.add(i)            # FFmpeg could not read it that way: the picture on screen
            self._numpy_crop()
        elif res["bars"] is None:
            self._bars_note[i] = "dark"
            self._update_bars_labels()
        else:
            left, top, right, bottom = res["bars"]
            self._bars_note[i] = ("frame", at) if at else ("auto", res["used"])
            self._on_crop_found(i, path, (left, top, size[0] - left - right, size[1] - top - bottom))
        if say and not self._bars_here:
            self._say_bars_here()
        self._bars_settled()

    def _wait_for_bars(self, then, label):
        """True while a black-bar measurement is running: `then` (the action that asked) is called again once it
        is in, so it measures the picture area the screen is about to show. label says so meanwhile."""
        if not any(f"bars{i}" in self.active_jobs for i in self.loaded()):
            return False
        if all(fn != then for fn, _label in self._bars_waiting):     # (asked twice: it runs once)
            self._bars_waiting.append((then, label))
        label.setText("Measuring black bars first…")
        return True

    def _bars_settled(self):
        """Something waited for the bars (_wait_for_bars): carry on once no measurement is running."""
        if self._bars_waiting and not any(f"bars{i}" in self.active_jobs for i in range(3)):
            waiting, self._bars_waiting = self._bars_waiting, []
            for fn, label in waiting:
                label.setText("")
                fn()

    def _numpy_crop(self):
        for i in list(self._np_crop_pending):
            s = self.slots[i]
            if not s.has_media:
                self._np_crop_pending.discard(i)
                continue
            if not s.has_frame:
                continue                            # tried again when the first frame arrives
            self._np_crop_pending.discard(i)
            s.dirty = True                          # make sure the texture holds the frame mpv is showing now
            frames = self.canvas.capture([i], use_crop=False, decimate=True)
            if i not in frames:
                self._update_bars_labels()          # not "measuring…" for ever
                continue
            found = analysis.detect_bars(frames[i])
            if found is None:                       # (nearly) black frame – no decision
                self._bars_note[i] = "dark"
                self._update_bars_labels()
                continue
            self._bars_note[i] = ("frame", fmt_tc(self.t, self.ref_fps()))
            self._on_crop_found(i, s.path, found, coded=False)

    def _on_crop_found(self, i, path, crop, coded=True):
        s = self.slots[i]
        if s.path != path:
            return
        if crop and not coded and s.dims and s.coded:      # display px -> coded px
            sx, sy = s.coded[0] / s.dims[0], s.coded[1] / s.dims[1]
            crop = (round(crop[0] * sx), round(crop[1] * sy), round(crop[2] * sx), round(crop[3] * sy))
        self.crop_coded[i] = crop or (0, 0, 0, 0)
        for k in self.loaded():                     # the others too: nearly equal bars are made equal
            self._apply_crop(k)

    def _picture_area(self, k):
        """(crop in coded px or None, picture size in coded px) of slot k: the same picture area the screen
        shows (black bars left out only while they are left out on screen)."""
        s = self.slots[k]
        cc = self._bars_coded(k) if s.crop else None
        if cc and cc[2] > 0:
            return cc, (cc[2], cc[3])
        return None, tuple(s.coded or s.dims)

    def _bars_coded(self, i):
        """Picture area of slot i in coded pixels with its bars removed, or None when the video has no bars /
        was not checked yet. Bars the open videos nearly agree on are made equal first (analysis.shared_bars),
        and only real bars (>= ~1 % of the frame) count."""
        found, sizes = {}, {}
        for k in self.loaded():
            sk, ck = self.slots[k], self.crop_coded.get(k)
            if ck and ck[2] > 0 and (sk.coded or sk.dims):
                kw, kh = sk.coded or sk.dims
                found[k] = (ck[0], ck[1], max(0, kw - ck[0] - ck[2]), max(0, kh - ck[1] - ck[3]))
                sizes[k] = (kw, kh)
        if i not in found:
            return None
        cw, ch = sizes[i]
        x, y, r, b = analysis.shared_bars(found, sizes)[i]
        mx, my = max(4, cw * 0.01), max(4, ch * 0.01)
        x, r = (x if x >= mx else 0), (r if r >= mx else 0)
        y, b = (y if y >= my else 0), (b if b >= my else 0)
        out = (x, y, cw - x - r, ch - y - b)
        return None if (out[2], out[3]) == (cw, ch) else out

    def _apply_crop(self, i):
        """Map the detected crop (coded px) to display px and apply it if bars are ignored."""
        s = self.slots[i]
        cc = self.crop_coded.get(i)
        disp = None
        if cc and cc[2] > 0 and s.dims:
            cw, ch = s.coded or s.dims
            cc = self._bars_coded(i) or (0, 0, cw, ch)
            sx, sy = s.dims[0] / cw, s.dims[1] / ch
            disp = (int(round(cc[0] * sx)), int(round(cc[1] * sy)), int(round(cc[2] * sx)), int(round(cc[3] * sy)))
            disp = (max(0, disp[0]), max(0, disp[1]), min(s.dims[0] - max(0, disp[0]), disp[2]),
                    min(s.dims[1] - max(0, disp[1]), disp[3]))
            if abs(disp[2] - s.dims[0]) <= 2 and abs(disp[3] - s.dims[1]) <= 2:
                disp = None                        # no bars
        s.crop_detected = disp if cc else None
        if cc and not disp:
            s.crop_detected = (0, 0) + tuple(s.dims) if s.dims else None
        crop = disp if (self.bars_btn.isChecked() and disp) else None
        shown, s.crop = s.crop != crop, crop
        area = self._bars_coded(i)
        if area != self._areas[i]:                 # what is compared (the score always leaves the bars out)
            self._areas[i] = area
            self._inputs_changed((i,))
        elif shown:
            self._stop_align_for_change()
        self._update_bars_labels()
        self.canvas.update()
        self.canvas.viewChanged.emit()

    def _update_bars_labels(self):
        for i in range(3):
            s = self.slots[i]
            lab = self.bars_labels[i]
            if not s.has_media:
                lab.setText("—")
            elif self._bars_busy(i):
                lab.setText("measuring…")
            elif self._bars_note.get(i) == "dark" and s.crop_detected is None:
                lab.setText("too dark to tell – pause on a brighter shot and detect on that frame")
            elif s.crop_detected is None:
                lab.setText("not measured yet – switch on Ignore black bars")
            else:
                note = self._bars_note.get(i)
                how = ""
                if isinstance(note, tuple):
                    how = f"  ·  measured at {note[1]}" if note[0] == "frame" else f"  ·  from {note[1]} frames"
                if s.dims and tuple(s.crop_detected[2:]) == tuple(s.dims):
                    lab.setText(f"no bars  ({s.dims[0]}×{s.dims[1]})" + how)
                else:
                    x, y, w, h = s.crop_detected
                    lab.setText(f"picture {w}×{h} at ({x}, {y})  of  {s.dims[0]}×{s.dims[1]}" + how)

    # ================================================================ frame type / bit rate
    def _start_packets(self, i):
        s = self.slots[i]
        if not (self.ffprobe and s.has_media):
            return
        path, fp, stream = s.path, self.ffprobe, s.video_index()
        stamp = scoring.file_stamp(path)            # a file still growing is read again when it is scored

        def work(job):
            res = jobs.packets(job, fp, path, stream=stream)         # (nothing when there are no video packets)
            return {**res, "stamp": stamp} if isinstance(res, dict) else None
        self._start_job(f"packets{i}", work,
                        done=lambda res, i=i, path=path: self._on_packets(i, path, res))

    def _on_packets(self, i, path, res):
        if self.slots[i].path != path or res is None:
            return
        self.packets[i] = res
        self.graph.set_bitrate({k: d for k, d in self.packets.items() if d is not None})
        self.overlay.update()

    def frame_text(self, slot):
        s = self.slots[slot]
        if not s.has_frame:
            return ""
        info = s.frame_info()
        pt = info.get("picture-type") if isinstance(info, dict) else None
        size = None
        pk = self.packets.get(slot)
        tp = s.time_pos()
        key = False
        if pk is not None and tp is not None and len(pk["t"]):
            j = int(np.clip(np.searchsorted(pk["t"], tp - 1e-4), 0, len(pk["t"]) - 1))
            if j > 0 and abs(pk["t"][j - 1] - tp) < abs(pk["t"][j] - tp):
                j -= 1
            size = int(pk["size"][j])
            key = bool(pk["key"][j])
        parts = []
        if pt:
            parts.append(f"{pt}-frame" + (" (key)" if key and pt != "I" else ""))
        elif key:
            parts.append("key frame")
        if size:
            parts.append(fmt_kbytes(size))
        return " · ".join(parts)

    # ================================================================ HDR nits
    def _request_hdr(self):
        # only while the values can be seen: the pixel read-out on and the mouse over a picture (a full-size
        # FFmpeg decode per HDR video otherwise ran after every pause, seek and frame step). Hovering later asks
        # again (nits_at).
        if self.playing or not self.ffmpeg or not (self.canvas.pixel_info and self.canvas.hover):
            return
        for i in self.loaded():
            info = self.infos.get(i)
            s = self.slots[i]
            if not (info and info.transfer and s.has_frame and s.coded):
                continue
            tp = s.time_pos()
            if tp is None:
                continue
            key = round(tp, 3)
            if (self.hdr_cache.get(i, (None,))[0] == key or self.hdr_pending.get(i) == key
                    or self.hdr_failed.get(i) == (s.path, key)):
                continue                    # (a frame FFmpeg could not read is not asked for again on every repaint)
            self.hdr_pending[i] = key
            path, ff, fps, tr, mat = s.path, self.ffmpeg, s.fps, info.transfer, info.matrix
            w, h = s.coded
            gpu, full, stream = self._gpu(i), bool(getattr(info, "full_range", False)), s.video_index()

            def work(job, path=path, tp=tp, fps=fps, tr=tr, mat=mat, w=w, h=h, gpu=gpu, full=full, stream=stream):
                raw = jobs.grab_hdr_frame(job, ff, path, tp, fps, tr, mat, gpu=gpu, full_range=full, stream=stream)
                return jobs.decode_hdr_planes(raw, w, h, tr)

            self._start_job(f"hdr{i}", work, done=lambda arr, i=i, key=key, path=path: self._on_hdr(i, key, path, arr),
                            failed=lambda msg, i=i, key=key, path=path: self._on_hdr(i, key, path, None))

    def _on_hdr(self, i, key, path, arr):
        self.hdr_pending.pop(i, None)
        if arr is None:
            self.hdr_failed[i] = (path, key)
            self.overlay.update()           # "measuring…" makes way for nothing rather than waiting for ever
        else:
            self.hdr_failed.pop(i, None)    # one per video: back on that frame after another, it is tried again
        if self.slots[i].path != path or arr is None:
            return
        self.hdr_cache[i] = (key, arr)
        self.overlay.update()

    def nits_at(self, slot, x, y):
        info = self.infos.get(slot)
        if not (info and info.transfer):
            return None
        s = self.slots[slot]
        if self.playing:
            return "(pause to measure)"
        tp = s.time_pos()
        c = self.hdr_cache.get(slot)
        if tp is not None and self.hdr_failed.get(slot) == (s.path, round(tp, 3)):
            return None                     # FFmpeg could not read this frame: no HDR values to show
        if tp is None or not c or c[0] != round(tp, 3):
            if not self.hdr_timer.isActive() and slot not in self.hdr_pending:
                self.hdr_timer.start()
            return "measuring…"
        arr = c[1]
        h, w = arr.shape[:2]
        dw, dh = s.dims or (w, h)
        cx, cy = int(x * w / dw), int(y * h / dh)
        if not (0 <= cx < w and 0 <= cy < h):
            return None
        lum, peak = (float(v) for v in arr[cy, cx])
        return (lum, peak)

    # ================================================================ region of interest
    def _on_roi(self):
        r = self.canvas.roi
        self.roi_btn.setVisible(r is not None)
        self.region_clear.setEnabled(r is not None)
        if r is None:
            self.region_label.setText("Region: whole picture  ·  Shift-drag on the video to measure only a region")
        else:
            ref = self.slots[self.canvas.ref_slot()]
            if ref.active_dims:
                w, h = ref.active_dims
                self.region_label.setText(f"Region: {int((r[2] - r[0]) * w)}×{int((r[3] - r[1]) * h)} px of the "
                                          f"reference  ·  right-click the picture or Esc to clear")
            self.status.showMessage("Region set – press M to measure it", 4000)

    def _canvas_menu(self, gpos):
        m = QMenu(self)
        held_any = False
        for i in self.loaded():
            s = self.slots[i]
            h = m.addAction(f"Hold {theme.SLOT_NAMES[i]} on this frame\tCtrl+{i + 1}")
            h.setCheckable(True)
            h.setChecked(s.held)
            h.toggled.connect(lambda _on, i=i: self.toggle_hold(i))
            held_any = held_any or s.held
        if self.loaded():
            r0 = m.addAction("Release all held videos\tCtrl+0", self.release_all_holds)
            r0.setEnabled(held_any)
            m.addSeparator()
        a = m.addAction("Detect black bars on this frame\tShift+B", self.detect_bars_here)
        a.setEnabled(bool(self.loaded()))
        t = m.addAction("Ignore black bars\tB")
        t.setCheckable(True)
        t.setChecked(self.bars_btn.isChecked())
        t.toggled.connect(self.bars_btn.setChecked)
        if util.PRO_TOOLS:
            m.addSeparator()
            r = m.addAction("Clear measure region\tEsc", self.clear_roi)
            r.setEnabled(self.canvas.roi is not None)
        m.exec(gpos)
        m.deleteLater()                      # a new one each time

    def clear_roi(self):
        self.canvas.roi = None
        self._on_roi()
        self.canvas.update()
        self.overlay.update()

    # ================================================================ analysis: one frame
    def measure(self):
        if self._measuring:               # (M pressed again) one measurement at a time
            return
        if self.playing:                  # measure the exact (full-resolution, paused) frame
            self._pause_aligned()
            self.status.showMessage("Paused – measuring this frame …")
            QTimer.singleShot(500, self.measure)
            return
        act = self.canvas.active()
        ref = self.canvas.ref_slot()
        if len(act) < 2 or ref not in act:
            self._tell(self.measure_status, "Open at least two videos to measure.")
            return
        if any(not self.slots[i].has_frame for i in act):
            self._tell(self.measure_status, "Wait for the videos to finish loading.")
            return
        self.tabs.setCurrentWidget(self.analyze_scroll)
        self._tell(self.measure_status, "", 0)
        self.status.showMessage("Measuring this frame …")
        self._measure_busy(True)
        QGuiApplication.processEvents()
        rs = self.slots[ref]
        size = rs.active_dims
        for i in act:
            self.slots[i].dirty = True
        frames = self.canvas.capture(act, size=size, filt=2, align_to=ref)
        if ref not in frames:
            self._measure_busy(False)
            self._tell(self.measure_status, "Could not read the frame – try again.", 5000)
            return
        W, H = size
        # keep away from edges uncovered by a pixel shift
        m = 0
        for i in act:
            s = self.slots[i]
            if i != ref and s.active_dims:
                m = max(m, abs(s.offset_px[0] * W / s.active_dims[0] - rs.offset_px[0]),
                        abs(s.offset_px[1] * H / s.active_dims[1] - rs.offset_px[1]))
        m = int(math.ceil(m)) + (1 if m else 0)
        x0, y0, x1, y1 = m, m, W - m, H - m
        region = None
        if self.canvas.roi:
            u0, v0, u1, v1 = self.canvas.roi
            x0, y0 = max(x0, int(u0 * W)), max(y0, int(v0 * H))
            x1, y1 = min(x1, int(math.ceil(u1 * W))), min(y1, int(math.ceil(v1 * H)))
            region = f"region {x1 - x0}×{y1 - y0}"
        if x1 - x0 < 8 or y1 - y0 < 8:
            self._measure_busy(False)
            self._tell(self.measure_status, "The region is too small to measure.")
            return
        frames = {i: f[y0:y1, x0:x1] for i, f in frames.items()}
        differing = [i for i in act if self.slots[i].active_dims != size]
        note = ("Computed on the decoded frame converted to RGB at 16-bit precision (HDR is tone-mapped to SDR "
                "first). PSNR above ~40 dB and SSIM above ~0.98 are usually visually transparent. Fine detail "
                "below 100 % means softer than the reference, above 100 % sharper or noisier.")
        if differing:
            note += "  Videos of a different size were scaled to the reference size (bicubic) before comparing."
        if any(self.slots[i].crop for i in act):
            note += "  Black bars were left out."
        fps = self.ref_fps()
        timecode = fmt_tc(self.t, fps)
        self._measured = (frame_index(self.t, fps), timecode)

        def work():
            res = {}
            try:
                for i in act:
                    if i != ref and i in frames and ref in frames:
                        res[i] = analysis.compare_frames(frames[ref], frames[i])
            finally:                                   # the cards always leave "Measuring…"
                self.metricsReady.emit(ref, res, note, region, timecode)

        threading.Thread(target=work, daemon=True).start()

    def _measure_busy(self, on):
        """While measuring: the button is off and the cards say "Measuring…"."""
        self._measuring = bool(on)
        self.metrics_view.set_busy("Measuring…" if on else None)
        self._update_actions()

    def _on_metrics(self, ref, res, note, region, frame=""):
        self._measuring = False
        self.metrics_view.set_results(ref, res, note, region, frame=frame)    # the heading names the frame
        self._update_actions()
        self._check_measure_stale()                    # the picture may have moved on meanwhile
        self.status.showMessage("Measurement done.", 3000)

    def _on_scope_sqrt(self, b):
        self.scopes.log_scale = b
        self.scopes.update()

    def _scopes_in_view(self):
        """True when part of the scopes is inside the Analyze tab's visible area (not scrolled out of sight)."""
        vp = self.analyze_scroll.viewport()
        top = self.scopes.mapTo(vp, QPoint(0, 0)).y()
        return top < vp.height() and top + self.scopes.height() > 0

    def _schedule_scopes(self):
        if (self.scopes_chk.isChecked() and self.tabs.currentWidget() is self.analyze_scroll
                and self.side.isVisible() and self._scopes_in_view()):
            if not self.scope_timer.isActive():
                self.scope_timer.setInterval(400 if self.playing else 140)    # lighter while playing
                self.scope_timer.start()

    def _refresh_scopes(self):
        act = [i for i in self.canvas.active() if self.slots[i].has_frame]
        if not act or not self.canvas.gl_ok:
            self.scopes.set_data({})
            return
        if not self._scopes_in_view():                 # scrolled out of sight: no capture until it comes back
            return
        # each video is read at its own shape (fitted in 480 x 480): a version framed differently would otherwise
        # get black borders that count as crushed blacks in the histogram, waveform and percentages
        frames = self.canvas.capture(act, size={i: scope_size(self.slots[i].active_dims) for i in act},
                                     decimate=True, filt=0)
        data = {}
        for i, arr in frames.items():
            wave = analysis.waveform_image(arr, width=300, height=96)
            crush, clip = analysis.clipping_stats(arr)
            data[i] = {"wave": ScopesWidget.wave_to_qimage(wave, theme.SLOT_COLORS[i]),
                       "hist": analysis.luma_histogram(arr), "crush": crush, "clip": clip}
        self.scopes.set_data(data)

    # ================================================================ analysis: whole clip
    def _update_engine_label(self):
        if not self.ffmpeg:
            self.engine_label.setText("Needs FFmpeg, and none was found. Choose ffmpeg.exe in Settings → Tools, "
                                      "then press Check again.")
            self.clip_btn.setEnabled(False)
            return
        ff = self.ffmpeg

        def work():
            self.engineReady.emit(jobs.has_vmaf(ff))
        threading.Thread(target=work, daemon=True).start()

    def _set_engine(self, vmaf):
        if vmaf:
            self.engine_label.setText("Measures VMAF, PSNR and SSIM on every frame.")
        else:
            self.engine_label.setText("Measures PSNR and SSIM on every frame. This FFmpeg has no VMAF: for VMAF "
                                      "scores, choose an FFmpeg that includes VMAF in Settings → Tools.")

    def _clip_sources(self, ref, i, t0, t1, use_range):
        """ffmpeg input descriptions for comparing slot i against ref over the timeline range."""
        rs, ts = self.slots[ref], self.slots[i]
        ri, ti = self.infos.get(ref), self.infos.get(i)
        F = rs.fps or (ri.fps if ri else 0) or 25.0
        start_t = max(t0, -rs.offset_t, -ts.offset_t, 0.0)
        dur = (t1 - start_t) if use_range else None

        rcrop, rsize = self._picture_area(ref)
        tcrop, tsize = self._picture_area(i)
        # pixel shift of the test relative to the reference, in reference coded pixels
        sx = (rs.coded[0] / rs.dims[0]) if (rs.coded and rs.dims) else 1.0
        sy = (rs.coded[1] / rs.dims[1]) if (rs.coded and rs.dims) else 1.0
        tw = ts.active_dims[0] if ts.active_dims else 1
        th = ts.active_dims[1] if ts.active_dims else 1
        rw, rh = rs.active_dims or (1, 1)
        dx = (rs.offset_px[0] - ts.offset_px[0] * rw / tw) * sx
        dy = (rs.offset_px[1] - ts.offset_px[1] * rh / th) * sy
        rdesc = {"path": rs.path, "start": start_t + rs.offset_t, "dur": dur, "crop": rcrop, "size": rsize, "fps": F,
                 "deep": bool(ri and ri.deep), "gpu": self._gpu(ref), "stream": rs.video_index()}
        tdesc = {"path": ts.path, "start": start_t + ts.offset_t, "dur": dur, "crop": tcrop, "size": tsize,
                 "fps": ts.fps or (ti.fps if ti else F), "deep": bool(ti and ti.deep), "shift": (dx, dy),
                 "gpu": self._gpu(i), "stream": ts.video_index()}
        if dur is None:
            dur_eff = min(max(0.0, rs.duration - rdesc["start"]), max(0.0, ts.duration - tdesc["start"]))
        else:
            dur_eff = dur
        return rdesc, tdesc, start_t, F, dur_eff

    def analyze_clip(self):
        if not self.ffmpeg:
            dialogs.message(self, "FFmpeg needed", "The whole-clip analysis needs FFmpeg, and none was found. "
                            "Choose ffmpeg.exe in Settings → Tools, then press Check again.")
            return
        self._commit_holds("the analysis")
        act = self.loaded()
        ref = self.canvas.ref_slot()
        others = [i for i in act if i != ref]
        if not others or ref not in act:
            self._tell(self.clip_status, "Open at least two videos to analyze.")
            return
        if any(not self.slots[i].dims for i in act):
            self._tell(self.clip_status, "Wait for the videos to finish loading.")
            return
        if self.bars_btn.isChecked() and self._wait_for_bars(self.analyze_clip, self.clip_status):
            return
        use_range = self.clip_range.currentIndex() == 1 and (self.in_t is not None or self.out_t is not None)
        t0, t1 = self._range() if use_range else (0.0, self.duration())
        sub = CLIP_SPEEDS[self.clip_speed.currentIndex()][1]
        plans = []
        for i in others:
            rdesc, tdesc, start_t, F, dur_eff = self._clip_sources(ref, i, t0, t1, use_range)
            if dur_eff <= 0:
                continue
            plans.append((i, rdesc, tdesc, start_t, F, dur_eff))
        if not plans:
            self._tell(self.clip_status, "The videos do not overlap in time – check the time offsets.", 5000)
            return
        ff = self.ffmpeg
        model = self.vmaf_model.currentData() or "standard"
        total = sum(p[5] for p in plans)

        def work(job):
            use_vmaf = jobs.has_vmaf(ff)
            out = {}
            done_s = 0.0
            for k, (i, rdesc, tdesc, start_t, F, dur_eff) in enumerate(plans):
                n_exp = max(1, int(dur_eff * F))
                base = done_s / total
                share = dur_eff / total

                class Sub:
                    def report(self_, frac, text):
                        job.report(base + share * frac, f"{theme.SLOT_NAMES[i]} vs {theme.SLOT_NAMES[ref]}: {text}")

                    def __getattr__(self_, name):
                        return getattr(job, name)

                r = jobs.clip_quality(Sub(), ff, rdesc, tdesc, use_vmaf, sub if use_vmaf else 1, n_exp, model)
                r["t"] = start_t + r["n"] / F
                r["summary"] = {k2: jobs.summarize(r[k2]) for k2 in ("vmaf", "psnr", "ssim")}
                out[i] = r
                done_s += dur_eff
            return {"ref": ref, "results": out, "vmaf": use_vmaf, "model": model}

        self.clip_btn.setEnabled(False)
        self.clip_cancel.setEnabled(True)
        self.clip_progress.show()
        self.clip_progress.setValue(0)
        self.clip_status.setText("Starting…")
        self.tabs.setCurrentWidget(self.analyze_scroll)
        self._start_job("quality", work, done=self._on_quality, failed=self._on_quality_failed,
                        progress=self._on_quality_progress).slots = {ref, *others}

    def _on_quality_progress(self, frac, text):
        self.clip_progress.setValue(int(frac * 1000))
        self.clip_status.setText(text)

    def _end_quality_ui(self):
        self.active_jobs.pop("quality", None)       # (its last signal is being handled: it no longer counts)
        self.clip_cancel.setEnabled(False)
        self.clip_progress.hide()
        self._update_actions()

    def _on_quality_failed(self, msg):
        self._end_quality_ui()
        text, raw = _plain_failure(msg, "The whole-clip analysis could not finish.")
        self.clip_status.setText(text)
        dialogs.message(self, "Analysis failed", f"{text}\n\nMore detail is in the log file:\n{log_path()}",
                        details=raw, kind="warning")

    def cancel_clip(self):
        self._cancel_job("quality")
        self._end_quality_ui()
        self.clip_status.setText("Cancelled.")

    def _on_quality(self, res):
        self._end_quality_ui()
        self.quality_ref = res["ref"]
        self.quality = res["results"]
        n = sum(len(r["t"]) for r in self.quality.values())
        self.clip_status.setText(f"Done – {n} frames measured.")
        self._show_quality()
        self.graph_btn.setChecked(True)

    def _show_quality(self):
        note = ("VMAF: 0–100, ≥ 93 is usually indistinguishable at normal viewing distance; the 1 % low shows the "
                "worst moments. Computed on the decoded YUV frames with your time offsets, pixel shifts and "
                "black-bar settings applied.")
        if self.quality_ref is None:
            self.clip_view.set_results(0, {})
        else:
            self.clip_view.set_results(self.quality_ref, self.quality, note)
        self.graph.set_quality({i: {k: r[k] for k in ("t", "vmaf", "psnr", "ssim")} for i, r in self.quality.items()})
        self.graph.set_time(self.t, self.duration())
        self._update_actions()                      # "Export whole-clip results" needs results

    def _clear_quality(self):
        self._cancel_job("quality")
        self.quality = {}
        self.quality_ref = None
        self._show_quality()

    def export_quality_csv(self):
        if not self.quality:
            self.status.showMessage("Run a whole-clip analysis first.", 4000)
            return
        if self._still_saving():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export whole-clip results",
                                              os.path.join(self._export_dir(), "quality.csv"), "CSV (*.csv)")
        if not path:
            return
        folder = os.path.dirname(path)
        if folder and not os.path.isdir(folder):
            self._export_failed(path, FileNotFoundError(f"The folder {folder} does not exist."))
            return
        import csv
        fps = self.ref_fps()
        results, ref = dict(self.quality), self.quality_ref      # this analysis, even if a new one starts meanwhile

        def work(_job):
            with util.atomic_open(path, newline="", encoding="utf-8-sig") as f:    # never a cut-off file
                w = csv.writer(f)
                w.writerow(["Video", "Reference", "Timeline time (s)", "Timecode", "VMAF", "PSNR-Y (dB)", "SSIM"])
                for i, r in sorted(results.items()):
                    for k in range(len(r["t"])):
                        w.writerow([theme.SLOT_NAMES[i], theme.SLOT_NAMES[ref], f"{r['t'][k]:.4f}",
                                    fmt_tc(r["t"][k], fps)] +
                                   ["" if not np.isfinite(r[m][k]) else f"{r[m][k]:.4f}"
                                    for m in ("vmaf", "psnr", "ssim")])
            return path
        self._save_in_background("Exporting the whole-clip results…", work,
                                 done=lambda p: self.status.showMessage(f"Exported {p}", 5000),
                                 failed=lambda msg: self._export_failed(path, msg))

    def _export_dir(self):
        """Where save dialogs start: the last folder a video came from, else the first open video's folder."""
        d = self.settings.value("last_dir", "", type=str)
        if d and os.path.isdir(d):
            return d
        first = next((s.path for s in self.slots if s.has_media and s.path), None)
        return os.path.dirname(first) if first else ""

    def _export_failed(self, path, err):
        log.warning("could not write %s: %s", path, err)
        dialogs.message(self, "Could not save the file",
                        f"Could not save {os.path.basename(path)}. If it is open in another program such as Excel, "
                        "close it there and try again, or choose another folder.", details=str(err), kind="warning")

    # ================================================================ quality score (no reference)
    def score_videos(self):
        if not self.ffmpeg:
            dialogs.message(self, "FFmpeg needed", "The quality score needs FFmpeg to read frames, and none was "
                            "found. Choose ffmpeg.exe in Settings → Tools, then press Check again.")
            return
        self._commit_holds("scoring")
        act = self.loaded()
        if not act:
            self._tell(self.score_status, "Open the versions you want to score first.")
            return
        if any(not self.slots[i].dims for i in act):
            self._tell(self.score_status, "Wait for the videos to finish loading.")
            return
        if self.playing:
            self._pause_aligned()
        ff, fp = self.ffmpeg, self.ffprobe
        n_points = SCORE_POINTS
        plan = {}
        # running from now on, also while the black bars are measured first: the hint under the cards goes, a
        # moving stripe shows until the score reports real progress, and Score is off (Cancel on)
        self.score_view.set_running(True)
        self._update_score_intro()
        self.score_progress.setRange(0, 0)
        self.score_progress.show()
        self.score_btn.setEnabled(False)
        self.score_cancel.setEnabled(True)
        self.tabs.setCurrentWidget(self.analyze_scroll)
        # the score always leaves black bars out – measure them first where that has not been done yet
        for i in act:
            if self.crop_coded.get(i) is None and i not in self._bars_measured and not self._bars_busy(i):
                self._start_crop_detect(i)
        self._numpy_crop()                      # those measured on the frame on screen are done at once
        if self._wait_for_bars(self.score_videos, self.score_status):
            self._update_actions()
            return
        for i in act:
            s = self.slots[i]
            crop = self._bars_coded(i)          # bars are never picture quality – always measured without them
            size = (crop[2], crop[3]) if crop else tuple(s.coded or s.dims)
            info = self.infos.get(i) or metadata.build_from_mpv(s.path, s.mpv_info())    # (still being read)
            # "size" is what the file stores; "shape" is that picture as it is shown (stretched pixels made square)
            plan[i] = {"path": s.path, "off": s.offset_t, "fps": s.fps or 25.0, "crop": crop, "size": size,
                       "shape": shown_size(size, s.coded, s.dims),
                       "dur": s.duration, "packets": self.packets.get(i), "gpu": self._gpu(i),
                       "stream": s.video_index(),
                       "at": tuple(o / max(1, d) for o, d in zip(s.offset_px, s.active_dims or (1, 1))),
                       "hdr": _is_hdr(info)}
        self._score_hdr = {i: p["hdr"] for i, p in plan.items()}
        names = {i: theme.SLOT_NAMES[i] for i in act}

        tc_fps = self.ref_fps()

        def work(job):
            return self._score_work(job, ff, fp, plan, names, n_points, tc_fps)

        self.score_status.setText("Finding the parts every version contains…")
        self._start_job("score", work, done=self._on_score, failed=self._on_score_failed,
                        progress=self._on_score_progress).slots = set(act)
        self._update_actions()

    _score_work = staticmethod(scoring.score_work)

    def _on_score_progress(self, frac, text):
        if self.score_progress.maximum() == 0:      # real progress: the moving stripe becomes a bar
            self.score_progress.setRange(0, 1000)
        self.score_progress.setValue(int(frac * 1000))
        self.score_status.setText(text)

    def _end_score_ui(self):
        self.active_jobs.pop("score", None)         # (its last signal is being handled: it no longer counts)
        if self._score_waiting():                   # it was still waiting for the black bars (others keep waiting)
            self._bars_waiting = [w for w in self._bars_waiting if w[0] != self.score_videos]
        self.score_view.set_running(False)
        self._update_score_intro()
        self.score_cancel.setEnabled(False)
        self.score_progress.hide()
        self.score_progress.setRange(0, 1000)
        self._update_actions()

    def _update_score_intro(self):
        """The explanation above Score videos shows only while there is no score to see; a running score and its
        result take its place, so the cards and the verdict stay in view. Score videos' tooltip keeps the text."""
        self.score_intro.setVisible(not (self.score_view.running or self.score_view.res))

    def _on_score(self, res):
        self._end_score_ui()
        self.score_status.setText("")
        self.score_view.set_result(res)
        self._update_score_intro()
        log.info("quality score: %s (%s)", {theme.SLOT_NAMES[i]: round(v["score"], 1) if v["score"] == v["score"] else None
                                            for i, v in res["scores"].items()}, res.get("measured", ""))

    def _score_stale(self, why="The videos or their offsets changed. Press Score videos for a new score."):
        """An offset, the black bars, the set of videos or what is known of one (HDR or not) changed: a score
        measured before that says nothing about what is on screen now. A finished one is cleared and a running one
        stopped (one still waiting for the black bars has not read anything yet and goes on)."""
        running = "score" in self.active_jobs
        if not running and not self.score_view.res:
            return
        if running:
            self._cancel_job("score")
            self._end_score_ui()
        self.score_view.set_result(None)
        self._update_score_intro()
        self.score_status.setText(why)

    def _on_score_failed(self, msg):
        self._end_score_ui()
        text, raw = _plain_failure(msg, "The quality score could not finish.")
        self.score_status.setText(text + (f" More detail is in the log file: {log_path()}" if raw else ""))

    def cancel_score(self):
        self._cancel_job("score")
        self._end_score_ui()
        self.score_status.setText("Cancelled.")

    # ================================================================ auto-align
    def auto_align(self):
        self._commit_holds("aligning")
        act = self.loaded()
        ref = self.canvas.ref_slot()
        others = [i for i in act if i != ref]
        if not others or ref not in act:
            self._tell(self.align_status, "Open at least two videos to align.")
            return
        if any(not self.slots[i].dims for i in act):
            self._tell(self.align_status, "Wait for the videos to finish loading.")
            return
        if self.bars_btn.isChecked() and self._wait_for_bars(self.auto_align, self.align_status):
            return
        if self.playing:
            self._pause_aligned()
        self._align_busy = True
        self._align_from = self._align_basis()
        self.align_btn.setEnabled(False)
        self.align_cancel.setEnabled(True)
        self.align_progress.setValue(0)
        self.align_progress.show()
        self.tabs.setCurrentWidget(self.tune_scroll)
        self._align_wait = 0
        self._align_notes = []
        if not self.ffmpeg:
            self.align_status.setText("No FFmpeg – aligning position only (set the time offset by hand).")
            QTimer.singleShot(50, self._align_space)
            return
        rs = self.slots[ref]
        F = rs.fps or 25.0
        K = float(self.align_range.value())
        D = min(12.0, max(2.0, rs.duration or 12.0))
        ff = self.ffmpeg
        tc = self.t

        r_crop, r_size = self._picture_area(ref)
        r_shape = shown_size(r_size, rs.coded, rs.dims)
        plan = []
        for i in others:
            s = self.slots[i]
            t_crop, t_size = self._picture_area(i)
            t_shape = shown_size(t_size, s.coded, s.dims)      # framing is compared as shown (stretched pixels)
            same_frame = abs(t_shape[0] / t_shape[1] - r_shape[0] / r_shape[1]) <= 0.01 * r_shape[0] / r_shape[1]
            plan.append((i, s.path, s.offset_t, s.fps or F, t_crop, same_frame, self._gpu(i), s.video_index()))
        rplan = (rs.path, rs.offset_t, rs.duration, r_crop, r_size, self._gpu(ref), rs.video_index())
        self.align_status.setText("Matching the motion of the clips…")

        def work(job):
            res = {}
            p_r, off_r, dur_r, crop_r, size_r, gpu_r, st_r = rplan
            Sr = max(0.0, min(tc + off_r - D / 2, max(0.0, (dur_r or D) - D)))
            job.report(0.05, "reference")
            th_r = jobs.thumbnails(job, ff, p_r, Sr, D, F, crop_r, gpu=gpu_r, stream=st_r)
            # the reference frame for the position match (exactly the frame on screen)
            fr = jobs.gray_frame(job, ff, p_r, tc + off_r, F, crop_r, size_r, gpu=gpu_r, stream=st_r)
            for k, (i, p, off, fps_t, crop_t, same_frame, gpu_t, st_t) in enumerate(plan):
                job.report(0.2 + 0.8 * k / max(1, len(plan)), theme.SLOT_NAMES[i])
                St = max(0.0, Sr - off_r + off - K)
                th_t = jobs.thumbnails(job, ff, p, St, D + 2 * K, F, crop_t, gpu=gpu_t, stream=st_t)
                # the lags that move the clip at most K seconds from where it is now (lag 0 moves it by `zero`)
                zero = off_r + St - Sr - off
                allowed = (math.ceil((-K - zero) * F - 1e-6), math.floor((K - zero) * F + 1e-6))
                lag, conf, _cost = analysis.best_time_lag(th_r, th_t, int(len(th_t)), allowed=allowed)
                delta = (St - Sr) + lag / F            # test content time − reference content time
                new_off = off_r + delta if conf >= 0.12 else off
                shift = None
                if same_frame:
                    ft = jobs.gray_frame(job, ff, p, tc + new_off, fps_t, crop_t, size_r, gpu=gpu_t, stream=st_t)
                    shift = analysis.phase_shift(fr, ft)
                res[i] = (off_r + delta, conf, shift, same_frame, size_r)
            return res

        self._start_job("align", work, done=self._on_align_done, failed=self._on_align_failed,
                        progress=self._on_align_progress).slots = {ref, *others}

    def _on_align_progress(self, frac, text):
        self.align_progress.setValue(int(frac * 1000))
        self.align_status.setText(f"Matching the motion… {text}")

    def _end_align_ui(self):
        self._align_busy = False
        self.active_jobs.pop("align", None)         # (its last signal is being handled: it no longer counts)
        self.align_cancel.setEnabled(False)
        self.align_progress.hide()
        self._update_actions()

    def cancel_align(self):
        """Stop Auto-align: its job, or the position match that waits for the frames on screen."""
        self._cancel_job("align")
        self._align_notes = []
        self._end_align_ui()
        self.align_status.setText("Cancelled.")

    def _on_align_done(self, res):
        self._align_writing = True              # its own offsets are no reason to stop
        try:
            self._enter_alignment(res)
        finally:
            self._align_writing = False

    def _enter_alignment(self, res):
        fps = self._offset_rate()
        ref = self.canvas.ref_slot()
        rs = self.slots[ref]
        notes = []
        for i, (off_s, conf, shift, same_frame, size_r) in res.items():
            name = theme.SLOT_NAMES[i]
            if conf < 0.12:
                notes.append(f"{name}: time unclear (little motion?) – kept")
            else:
                frames = int(round(off_s * fps))
                self.off_t[i].setValue(frames)
                notes.append(f"{name}: {frames:+d} frames")
            if not same_frame:
                notes.append(f"{name}: different framing – turn on “Ignore black bars” first")
                continue
            if not shift:
                continue
            dx, dy, sconf = shift
            W, H = size_r
            if sconf < 0.05 or abs(dx) > W / 4 or abs(dy) > H / 4:
                notes.append(f"{name}: position unclear – kept")
                continue
            # shift is in reference coded pixels; offsets are in each video's displayed pixels
            s = self.slots[i]
            rw, rh = rs.active_dims
            tw, th = s.active_dims
            dxd, dyd = dx * rw / W, dy * rh / H
            ox = round((rs.offset_px[0] - dxd) * tw / rw * 10) / 10
            oy = round((rs.offset_px[1] - dyd) * th / rh * 10) / 10
            self.off_x[i].setValue(ox)
            self.off_y[i].setValue(oy)
            notes.append(f"shift {ox:+.1f}, {oy:+.1f} px")
        self.align_status.setText("Aligned  ·  " + " · ".join(notes) if notes else "Nothing to align.")
        self._end_align_ui()
        self.status.showMessage("Auto-align finished – check it in the Difference view (F4).", 5000)

    def _on_align_failed(self, msg):
        # still busy: the position is matched on screen next (_align_space ends it, or Cancel)
        self.align_status.setText("Could not match the timing, so only the position is aligned. More detail is in "
                                  f"the log file: {log_path()}")
        QTimer.singleShot(50, self._align_space)

    def _align_space(self):
        if not self._align_busy:            # cancelled (or nothing started) while this waited for its turn
            return
        self._align_writing = True
        try:
            self._match_position()
        finally:
            self._align_writing = False

    def _match_position(self):
        act = self.loaded()
        ref = self.canvas.ref_slot()
        notes = list(self._align_notes)
        self._align_notes = []
        # wait until every clip shows the frame for the current time (the seeks after the new offsets are done)
        settled = True
        for i in act:
            s = self.slots[i]
            tp = s.time_pos()
            want = self.t + s.offset_t
            if s.duration:
                want = min(want, max(0.0, s.duration - 0.5 / (s.fps or 25.0)))
            if not s.has_frame or tp is None or abs(tp - want) > 0.75 / (s.fps or 25.0):
                settled = False
        if not settled:
            self.canvas.update()
        self._align_wait += 1
        if not settled and self._align_wait < 60:
            QTimer.singleShot(150, self._align_space)
            self._align_notes = notes
            return
        self._align_wait = 0
        rs = self.slots[ref]
        if not rs.active_dims:
            self._end_align_ui()
            return
        W, H = rs.active_dims
        frames = self.canvas.capture(act, size=(W, H), filt=1)   # raw: no pixel shifts applied
        if ref not in frames:
            self._end_align_ui()
            self.align_status.setText("Could not read the picture, so nothing was aligned. Try again.")
            return
        ry = analysis.luma709(frames[ref])
        for i in act:
            if i == ref or i not in frames:
                continue
            s = self.slots[i]
            tw0, th0 = s.active_dims
            if abs(tw0 / th0 - W / H) > 0.01 * (W / H):
                notes.append(f"{theme.SLOT_NAMES[i]}: different framing – turn on “Ignore black bars” first")
                continue
            dx, dy, conf = analysis.phase_shift(ry, analysis.luma709(frames[i]))
            if conf < 0.05 or abs(dx) > W / 4 or abs(dy) > H / 4:
                notes.append(f"{theme.SLOT_NAMES[i]}: position unclear – kept")
                continue
            tw, th = s.active_dims
            ox = (rs.offset_px[0] - dx) * tw / W
            oy = (rs.offset_px[1] - dy) * th / H
            ox, oy = round(ox * 10) / 10, round(oy * 10) / 10
            self.off_x[i].setValue(ox)
            self.off_y[i].setValue(oy)
            notes.append(f"shift {ox:+.1f}, {oy:+.1f} px")
        self.align_status.setText("Aligned  ·  " + " · ".join(notes) if notes else "Nothing to align.")
        self._end_align_ui()
        self.status.showMessage("Auto-align finished – check it in the Difference view (F4).", 5000)

    # ================================================================ export
    def _grab(self):
        return self.canvas.grab()

    def _still_saving(self):
        """True (and says so) while an earlier save or export is still being written."""
        if "save" in self.active_jobs:
            self.status.showMessage("Still saving – wait a moment.", 3000)
            return True
        return False

    def _save_in_background(self, text, work, done, failed):
        """Write files on a worker: the picture was already read here, on the window's thread (OpenGL stays on
        it). Busy cursor and `text` in the status bar until done; the save and export items are off meanwhile."""
        def end(fn):
            def f(arg):
                self.active_jobs.pop("save", None)
                QApplication.restoreOverrideCursor()
                self._update_actions()
                fn(arg)
            return f
        QApplication.setOverrideCursor(Qt.BusyCursor)
        self.status.showMessage(text)
        self._start_job("save", work, done=end(done), failed=end(failed))
        self._update_actions()

    def save_view(self):
        if not self.loaded() or self._still_saving():
            return
        start = os.path.join(self.settings.value("last_dir", "", type=str), "comparison.png")
        path, _ = QFileDialog.getSaveFileName(self, "Save comparison image", start, "PNG image (*.png);;JPEG (*.jpg)")
        if not path:
            return
        img = self._grab().toImage()          # a copy of the picture, taken here; written to disk on a worker
        if img.isNull():
            self._save_failed([path])
            return

        def work(_job):
            return util.write_whole(path, lambda tmp: self._write_image(img, tmp))
        self._save_in_background("Saving the comparison image…", work,
                                 done=lambda p: self.status.showMessage(f"Saved {p}", 5000),
                                 failed=lambda _msg: self._save_failed([path]))

    @staticmethod
    def _write_image(img, path):
        if not img.save(path):
            raise OSError(f"could not write {path}")

    def copy_view(self):
        QGuiApplication.clipboard().setPixmap(self._grab())
        self.status.showMessage("Comparison image copied to the clipboard.", 3000)

    def save_native(self):
        act = [i for i in self.loaded() if self.slots[i].has_frame]
        if not act or self._still_saving():
            return
        folder = QFileDialog.getExistingDirectory(self, "Save native-resolution frames to…",
                                                  self.settings.value("last_dir", "", type=str))
        if not folder:
            return
        frames = self.canvas.capture(act, size=None, filt=0, use_crop=False)
        if not frames:
            self.status.showMessage("Could not read the frame – try again.", 5000)
            return
        tc = fmt_tc(self.t, self.ref_fps()).replace(":", "-")
        todo = []                             # (array of its own, file): the worker never sees the capture's memory
        for i, arr in frames.items():
            stem = os.path.splitext(os.path.basename(self.slots[i].path or "video"))[0][:200]   # room for the rest
            todo.append((np.array(arr, copy=True, order="C"),
                         os.path.join(folder, f"{theme.SLOT_NAMES[i]}_{stem}_{tc}.png")))

        def work(_job):
            failed = []
            for arr, out in todo:
                h, w = arr.shape[:2]
                img = QImage(arr.data, w, h, w * 8, QImage.Format_RGBA64)    # lives only while arr does
                try:                          # never over an earlier picture: that one's name gets a number
                    util.write_whole(out, lambda tmp, img=img: self._write_image(img, tmp), replace=False)
                except OSError as e:
                    log.warning("could not write %s: %s", out, e)
                    failed.append(out)
                del img
            return failed

        def done(failed):
            if failed:
                self._save_failed(failed)
            else:
                self.status.showMessage(f"Saved {len(todo)} 16-bit frame(s) to {folder}", 6000)
        n = len(todo)
        self._save_in_background(f"Saving {n} frame{'s' if n != 1 else ''}…", work, done=done,
                                 failed=lambda _msg: self._save_failed([out for _a, out in todo]))

    def _save_failed(self, paths):
        log.warning("could not save %s", paths)
        self.status.showMessage("Could not save the image.", 5000)
        dialogs.message(self, "Could not save the image",
                        "The image could not be saved. Check that the folder still exists and that you can save "
                        "files there, or choose another folder.", details="\n".join(paths), kind="warning")

    def export_csv(self):
        infos = {i: v for i, v in self.infos.items() if v is not None}
        if not infos:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export metadata", os.path.join(self._export_dir(), "metadata.csv"),
                                              "CSV (*.csv)")
        if not path:
            return
        import csv
        slots = sorted(infos)
        try:
            with util.atomic_open(path, newline="", encoding="utf-8-sig") as f:    # never a cut-off file
                w = csv.writer(f)
                w.writerow(["Section", "Property"] + [f"{theme.SLOT_NAMES[s]}" for s in slots])
                t = self.meta_table
                sec = ""
                for r in range(t.rowCount()):
                    if t.columnSpan(r, 0) > 1:
                        sec = t.item(r, 0).text().title()
                        continue
                    w.writerow([sec, t.item(r, 0).text()] + [t.item(r, 1 + k).text() for k in range(len(slots))])
        except OSError as e:
            self._export_failed(path, e)
            return
        self.status.showMessage(f"Exported {path}", 5000)

    # ================================================================ files dropped outside the picture
    @staticmethod
    def _dropped_paths(ev):
        return [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]

    def dragEnterEvent(self, ev):
        """The bars, the side panel and the info panel take files too (the picture marks its own drop target)."""
        if self._dropped_paths(ev):
            ev.acceptProposedAction()

    def dragMoveEvent(self, ev):
        if self._dropped_paths(ev):
            ev.acceptProposedAction()

    def dropEvent(self, ev):
        paths = self._dropped_paths(ev)
        if paths:
            ev.acceptProposedAction()
            self.open_files(paths[:3], -1)    # into the next free slot, like a drop on the picture's background

    # ================================================================ misc
    def showEvent(self, ev):
        super().showEvent(ev)
        if not self._dark_tb:
            self._dark_tb = True
            util.dark_title_bar(self)                  # like Settings and About (never raises)

    def _fit_side_panel(self):
        if getattr(self, "side", None) is not None:
            w = side_width(self.width())
            self.side.setFixedWidth(w)
            self._fit_side_content(w < NARROW_SIDE)

    def _fit_side_content(self, narrow):
        """A panel under 440 px wide (a window under 1040 px) still shows everything without scrolling sideways:
        the longest buttons drop their keys (the tooltips keep them). Cancel stays beside Score videos: with
        the sample-points list gone (2026-12-02) the two always fit on one row."""
        if narrow == self._side_narrow or getattr(self, "bars_redetect", None) is None:
            return
        self._side_narrow = narrow
        texts = {self.score_btn: ("Score videos", "Score videos  (Ctrl+K)"),
                 self.measure_btn: ("Measure frame", "Measure this frame  (M)"),
                 self.clip_btn: ("Analyze whole clip", "Analyze whole clip  (Ctrl+R)"),
                 self.align_btn: ("Auto-align", "Auto-align time && position  (Ctrl+Shift+A)"),
                 self.bars_redetect: ("Detect on this frame", "Detect on this frame  (Shift+B)")}
        for b, (short, full) in texts.items():
            b.setText(short if narrow else full)

    def _fit_narrow(self):
        """The bars make room instead of squeezing. Below 1380 px wide the timeline gets a row of its own (beside
        the buttons it would shrink to nothing with three videos open). Below 1100 px (a small or zoomed laptop
        screen) the file chips also get shorter, and the volume slider and the clip length in the time read-out
        step aside."""
        if getattr(self, "_tl_row", None) is None or getattr(self, "vol", None) is None:
            return
        two_rows, narrow = self.width() < 1380, self.width() < 1100
        row = self._transport_row
        if two_rows != self._two_rows:
            self._two_rows = two_rows
            if two_rows:
                row.removeWidget(self.timeline)
                row.insertStretch(self._tl_index, 1)
                self._tl_row.addWidget(self.timeline)
                self._tl_row.setContentsMargins(0, 0, 0, 4)
            else:
                self._tl_row.removeWidget(self.timeline)
                self._tl_row.setContentsMargins(0, 0, 0, 0)
                row.takeAt(self._tl_index)             # the stretch that stood in for the timeline
                row.insertWidget(self._tl_index, self.timeline, 1)
        if narrow == self._narrow:
            return
        self._narrow = narrow
        for c in self.chips:
            c.set_compact(narrow)
        self.vol.setVisible(not narrow)
        # 13 px text needs more room: the Loop button becomes its icon (the tooltip keeps the word) and the
        # transport row closes up a little
        self.loop_btn.setText("⟲" if narrow else "⟲ Loop")
        row.setSpacing(6 if narrow else 8)
        self.time_label.setMinimumWidth(TIME_MIN_NARROW if narrow else TIME_MIN_WIDE)
        if getattr(self, "tick", None) is not None:
            self._update_time_label()

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        self._fit_side_panel()
        self._fit_narrow()
        if getattr(self, "playing", False):
            QTimer.singleShot(0, self._update_render_scales)
        self._fit_toolbar_words_soon()

    def _fit_toolbar_words_soon(self):
        QTimer.singleShot(0, self._fit_toolbar_words)

    def _fit_toolbar_words(self):
        """Toolbar buttons show a word next to their icon when the bar has room for it; in a narrow window they
        fall back to icons only (each keeps its tooltip), so nothing else on the bar gets squeezed. On the second
        bar the names in front of the lists ("Zoom filter", "Channel", "Artifacts") step aside after that."""
        for bar, btns, labels in ((getattr(self, "_bar_top", None), list(self.layout_btns.values()), []),
                                  (getattr(self, "_bar_view", None), getattr(self, "_word_btns", []),
                                   getattr(self, "_list_labels", []))):
            if bar is None or not btns:
                continue
            lay = bar.layout()
            stages = [(Qt.ToolButtonTextBesideIcon, True), (Qt.ToolButtonIconOnly, True)]
            if labels:
                stages.append((Qt.ToolButtonIconOnly, False))
            for style, names in stages:
                for b in btns:
                    b.setToolButtonStyle(style)
                for lab in labels:                     # ("Strength" only ever shows while Artifacts is on)
                    lab.setVisible(names and (lab is not self.enh_caption or self.enh_combo.currentIndex() > 0))
                lay.invalidate()
                lay.activate()
                # no room: the bar would have to be wider than it is, or a word got less room than it needs
                squeezed = lay.sizeHint().width() > bar.width() or any(
                    not w.isHidden() and w.width() < w.sizeHint().width() for w in btns + labels)
                if not squeezed:
                    break
