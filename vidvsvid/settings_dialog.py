"""The Settings window: things you set once. Its widgets are owned by the dialog but wired up by MainWindow,
so every change applies immediately (there is no OK / Cancel – just Close).

Easy by default: expert rows (chroma upsampling, HDR tone map, VMAF model, graphics-card decoding for analysis)
show only while "Show advanced options" is ticked. Hidden rows keep their values. Every control is reachable with
Tab, top to bottom; Esc closes."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout,
                               QLabel, QLineEdit, QListWidget, QPushButton, QScrollArea, QSlider, QSpinBox,
                               QStackedWidget,
                               QVBoxLayout, QWidget)

from . import util
from .canvas import FILTERS

HWDEC_MODES = [("Graphics card – fastest", "auto-safe"),
               ("Graphics card – compatible", "auto-copy"),
               ("Off – use the processor (slowest)", "no")]
# (shown name, mpv's word: the item's data, which is what is saved and applied; builds before 2.3 saved the word too)
TONEMAPS = [("Auto (recommended)", "auto"), ("BT.2390 (broadcast standard)", "bt.2390"), ("Spline", "spline"),
            ("Hable (film look)", "hable"), ("Reinhard", "reinhard"), ("Möbius", "mobius"),
            ("Clip (highlights cut off)", "clip")]
CSCALES = [("Bilinear (default)", "bilinear"), ("Spline36", "spline36"), ("Lanczos", "lanczos"),
           ("EWA Lanczos (sharpest)", "ewa_lanczos")]
FLICKER_MS = [250, 400, 500, 750, 1000, 1500]
BACKGROUNDS = [("Dark (default)", (0.055, 0.060, 0.075)), ("Mid-gray (18 % gray)", (0.463, 0.463, 0.463)),
               ("Black", (0.0, 0.0, 0.0))]
# (shown name, saved value, the model file it uses: shown as the item's tooltip)
VMAF_MODELS = [("Standard – HD screen", "standard", "vmaf_v0.6.1"),
               ("4K TV", "4k", "vmaf_4k_v0.6.1 (UHD TV at 1.5× screen height)"),
               ("Phone", "phone", "vmaf_v0.6.1 with the phone transform")]


def _muted(text):
    """A grey explanation under a control: a caption (12 px; the controls and their labels are 13 px)."""
    lab = QLabel(text)
    lab.setObjectName("muted")
    lab.setProperty("caption", True)
    lab.setWordWrap(True)
    return lab


class SettingsDialog(QDialog):
    PAGES = ("General", "Playback & decoding", "View", "Analysis", "Tools")

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("settings")
        self.setWindowTitle("Settings")
        self.resize(780, 640)
        self.setMinimumSize(640, 440)
        self._advanced = []                            # rows shown only with "Show advanced options"
        self._grids = []                               # every page's grid: their label columns share one width
        self._dark_tb = False
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.nav = QListWidget()                       # created first: Tab goes list → page → footer
        self.nav.setObjectName("nav")
        self.nav.setFixedWidth(178)                    # fits "Playback & decoding" at 13 px; the page gets the rest
        self.nav.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.nav.addItems(self.PAGES)
        root.addWidget(self.nav)
        right = QVBoxLayout()
        right.setContentsMargins(16, 18, 16, 14)
        self.stack = QStackedWidget()
        right.addWidget(self.stack, 1)
        for build in (self._general, self._playback, self._view, self._analysis, self._tools):
            # a page taller than the window (advanced options in a small window) scrolls instead of squeezing
            sc = QScrollArea()
            sc.setWidgetResizable(True)
            sc.setFrameShape(QFrame.NoFrame)
            sc.setFocusPolicy(Qt.NoFocus)
            sc.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            sc.setWidget(build())
            self.stack.addWidget(sc)
        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        self.advanced_chk = QCheckBox("Show advanced options")
        self.advanced_chk.setToolTip("Chroma upsampling, HDR tone map, VMAF model and graphics-card decoding "
                                     "for analysis.")
        self.advanced_chk.toggled.connect(self.set_advanced)
        bottom.addWidget(self.advanced_chk)
        bottom.addWidget(_muted("Changes apply immediately."), 1)
        self.close_btn = QPushButton("Close")
        self.close_btn.clicked.connect(self.close)
        bottom.addWidget(self.close_btn)
        right.addLayout(bottom)
        root.addLayout(right, 1)
        self.nav.currentRowChanged.connect(self.stack.setCurrentIndex)
        self.nav.setCurrentRow(0)
        self.set_advanced(False)
        self.fit_labels()

    def fit_labels(self):
        """One fixed width for the label column of every page, as wide as the widest label anywhere (hidden
        advanced ones too), so ticking "Show advanced options" or changing page never moves the controls sideways."""
        width = 0
        for g in self._grids:
            for k in range(g.count()):
                w = g.itemAt(k).widget()
                _r, c, _rs, cs = g.getItemPosition(k)
                if isinstance(w, QLabel) and c == 0 and cs == 1:
                    w.ensurePolished()                 # the style sheet's font decides the width
                    width = max(width, w.sizeHint().width())
        for g in self._grids:
            g.setColumnMinimumWidth(0, width)

    def set_advanced(self, on):
        """Show or hide the expert rows (their labels and hints too). Hidden rows keep their values."""
        on = bool(on)
        if self.advanced_chk.isChecked() != on:
            self.advanced_chk.setChecked(on)           # calls back here once
            return
        for w in self._advanced:
            w.setVisible(on)

    def showEvent(self, ev):
        super().showEvent(ev)
        self.fit_labels()                              # (the style sheet is certain to be applied by now)
        if not self._dark_tb:                          # dark title bar, like the main window and About
            self._dark_tb = True
            util.dark_title_bar(self)

    # ------------------------------------------------------------------ helpers
    def _page(self, title, subtitle):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(10)
        h = QLabel(title)
        h.setObjectName("pageTitle")
        v.addWidget(h)
        v.addWidget(_muted(subtitle))
        line = QFrame()
        line.setFixedHeight(1)
        line.setObjectName("rule")
        v.addWidget(line)
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(10)
        g.setColumnStretch(1, 1)
        self._grids.append(g)
        v.addLayout(g)
        v.addStretch(1)
        return w, g

    def _row(self, g, r, label, widget, hint=None, advanced=False, pro=False):
        """`pro`: the row belongs to the hidden Pro tools (util.PRO_TOOLS) and stays hidden without them."""
        lab = QLabel(label)
        lab.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        lab.setBuddy(widget)
        g.addWidget(lab, r, 0)
        g.addWidget(widget, r, 1)
        parts = [lab, widget]
        if hint:
            parts.append(_muted(hint))
            g.addWidget(parts[-1], r + 1, 1)
        if pro and not util.PRO_TOOLS:
            for p in parts:
                p.hide()
        elif advanced:
            self._advanced += parts
        return r + 2 if hint else r + 1

    # ------------------------------------------------------------------ pages
    def _general(self):
        w, g = self._page("General", "Windows integration and recent files.")
        self.shell_chk = QCheckBox("Add “Compare” to the right-click menu of video files")
        g.addWidget(self.shell_chk, 0, 0, 1, 2)
        g.addWidget(_muted("Right-click a video → Compare opens it here, in the next free slot. Select two or three "
                           "files first to start a new comparison with all of them. On Windows 11 the entry is "
                           "under “Show more options” (or Shift + right-click)."), 1, 0, 1, 2)
        row = QHBoxLayout()
        self.recent_limit = QSpinBox()
        self.recent_limit.setRange(0, 50)
        self.recent_limit.setSuffix(" items")
        row.addWidget(self.recent_limit)
        self.clear_recent_btn = QPushButton("Clear recent")
        row.addWidget(self.clear_recent_btn)
        row.addStretch(1)
        holder = QWidget()
        holder.setLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        self._row(g, 2, "Recent list length", holder, "How many recent videos and sessions the ☰ menu lists (0 = none).")
        return w

    def _playback(self):
        w, g = self._page("Playback & decoding", "How the videos are decoded and played.")
        self.hw_combo = QComboBox()
        for label, val in HWDEC_MODES:
            self.hw_combo.addItem(label, val)
        r = self._row(g, 0, "Decoding", self.hw_combo,
                      "Fastest suits 4K and several videos at once. If a video shows black, green or frozen "
                      "frames, pick “Graphics card – compatible”. ProRes / DNxHR always decode on the processor.")
        self.hw_status = _muted("")
        g.addWidget(self.hw_status, r, 1)
        r += 1
        self.fast_scrub_chk = QCheckBox("Quick preview while dragging the timeline")
        g.addWidget(self.fast_scrub_chk, r, 1)
        g.addWidget(_muted("While dragging on the timeline: the nearest key frame at once, the exact frame as soon "
                           "as the mouse rests (exact dragging is slow in web and camera files, which store few "
                           "complete frames)."), r + 1, 1)
        r += 2
        self.lighter_chk = QCheckBox("Lighter playback when zoomed out")
        g.addWidget(self.lighter_chk, r, 1)
        g.addWidget(_muted("While playing, a picture shown below 100 % is rendered only as large as it appears – much "
                           "less work for the graphics card with three 4K videos. Paused, zoomed in, with the loupe, "
                           "the artifact amplifier or the difference view it is always full resolution."), r + 1, 1)
        r += 2
        self.cscale_combo = QComboBox()
        for label, val in CSCALES:
            self.cscale_combo.addItem(label, val)
        r = self._row(g, r, "Chroma upsampling", self.cscale_combo,
                      "Most videos store color at a lower resolution than brightness (4:2:0 / 4:2:2). This sets "
                      "how the color is scaled up to full size.", advanced=True)
        self.tm_combo = QComboBox()
        for label, val in TONEMAPS:
            self.tm_combo.addItem(label, val)
        r = self._row(g, r, "HDR → SDR tone map", self.tm_combo,
                      "How HDR videos are shown on a normal (SDR) screen. Auto suits most videos.", advanced=True)
        self.default_audio = QComboBox()
        self.default_audio.addItems(["Video A", "Off"])
        r = self._row(g, r, "Audio at start", self.default_audio)
        vol = QHBoxLayout()
        vol.setContentsMargins(0, 0, 0, 0)
        self.default_volume = QSlider(Qt.Horizontal)
        self.default_volume.setFocusPolicy(Qt.StrongFocus)
        self.default_volume.setRange(0, 100)
        self.default_volume_label = QLabel(f"{self.default_volume.value()} %")    # a restored 0 emits no change
        self.default_volume_label.setMinimumWidth(44)
        self.default_volume.valueChanged.connect(lambda v: self.default_volume_label.setText(f"{v} %"))
        vol.addWidget(self.default_volume, 1)
        vol.addWidget(self.default_volume_label)
        holder = QWidget()
        holder.setLayout(vol)
        self._row(g, r, "Volume at start", holder)
        return w

    def _view(self):
        w, g = self._page("View", "How pictures are shown.")
        self.default_filter = QComboBox()
        self.default_filter.addItems(FILTERS)
        r = self._row(g, 0, "Scaling filter", self.default_filter,
                      "Used when zoomed in; the app starts with it. You can still switch in the toolbar.")
        self.bg_combo = QComboBox()
        for label, _c in BACKGROUNDS:
            self.bg_combo.addItem(label)
        r = self._row(g, r, "Background", self.bg_combo,
                      "Behind and around the videos. Mid-gray keeps your eye neutral when judging exposure and "
                      "contrast.")
        self.loupe_mag = QDoubleSpinBox()
        self.loupe_mag.setRange(1, 40)
        self.loupe_mag.setDecimals(1)
        self.loupe_mag.setSuffix(" ×")
        r = self._row(g, r, "Loupe magnification", self.loupe_mag,
                      "Screen pixels per video pixel inside the loupe (Alt + wheel changes it on the fly).")
        self.loupe_size = QSpinBox()
        self.loupe_size.setRange(120, 600)
        self.loupe_size.setSingleStep(20)
        self.loupe_size.setSuffix(" px")
        r = self._row(g, r, "Loupe size", self.loupe_size)
        self.flicker_combo = QComboBox()
        for ms in FLICKER_MS:
            self.flicker_combo.addItem(f"{ms} ms", ms)
        self._row(g, r, "Flicker interval", self.flicker_combo, "How long each video stays up during auto flicker (T).")
        return w

    def _analysis(self):
        w, g = self._page("Analysis", "Alignment, VMAF and black bars." if util.PRO_TOOLS else
                          "Alignment, graphics-card decoding and black bars.")
        self.align_range = QSpinBox()
        self.align_range.setRange(1, 120)
        self.align_range.setPrefix("± ")
        self.align_range.setSuffix(" s")
        r = self._row(g, 0, "Auto-align search range", self.align_range,
                      "How far apart in time two exports may be. Larger is slower.")
        self.vmaf_model = QComboBox()
        for i, (label, key, model_file) in enumerate(VMAF_MODELS):
            self.vmaf_model.addItem(label, key)
            self.vmaf_model.setItemData(i, f"Model: {model_file}", Qt.ToolTipRole)
        r = self._row(g, r, "VMAF model", self.vmaf_model,
                      "Pick the one that matches how the video will be watched. Scores from different models are "
                      "not comparable.", advanced=True, pro=True)
        self.gpu_decode_chk = QCheckBox("Decode HEVC / AV1 on the graphics card (NVIDIA)")
        g.addWidget(self.gpu_decode_chk, r, 1)
        gpu_hint = _muted(("Whole-clip analysis, Score" if util.PRO_TOOLS else "Score")
                          + ", Auto-align and the HDR read-out let FFmpeg decode HEVC and "
                          "AV1 on the NVIDIA graphics card, where it is faster. H.264 and other codecs stay on the "
                          "processor – starting the graphics card's decoder costs more than it saves for them."
                          + (" The VMAF math itself runs on the processor." if util.PRO_TOOLS else ""))
        g.addWidget(gpu_hint, r + 1, 1)
        self.gpu_decode_note = _muted("")
        g.addWidget(self.gpu_decode_note, r + 2, 1)
        self._advanced += [self.gpu_decode_chk, gpu_hint, self.gpu_decode_note]
        r += 3
        self.bars_auto = QCheckBox("Turn on “Ignore black bars” automatically when videos are opened")
        g.addWidget(self.bars_auto, r, 1)
        return w

    def _tools(self):
        w, g = self._page("Tools", "FFmpeg powers metadata, " + ("whole-clip VMAF, " if util.PRO_TOOLS else "the score, ")
                          + "bit-rate graphs, black-bar detection and HDR nits.")
        self.ffmpeg_edit, b1 = QLineEdit(), QPushButton("Browse…")
        self.ffprobe_edit, b2 = QLineEdit(), QPushButton("Browse…")
        self.ffmpeg_browse, self.ffprobe_browse = b1, b2
        for r, (lab, edit, btn) in enumerate((("ffmpeg.exe", self.ffmpeg_edit, b1),
                                              ("ffprobe.exe", self.ffprobe_edit, b2))):
            edit.setPlaceholderText("Automatic (leave empty)")
            edit.setClearButtonEnabled(True)
            l_ = QLabel(lab)
            l_.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
            g.addWidget(l_, r, 0)
            g.addWidget(edit, r, 1)
            g.addWidget(btn, r, 2)
        g.addWidget(_muted("Leave empty to find them automatically: the copy that comes with the app, or one "
                           "installed on this PC."), 2, 1, 1, 2)
        self.detected = QLabel("Detected: …")
        self.detected.setObjectName("detected")
        self.detected.setWordWrap(True)
        self.detected.setTextInteractionFlags(Qt.TextSelectableByMouse)
        g.addWidget(self.detected, 3, 0, 1, 3)
        self.recheck_btn = QPushButton("Check again")
        g.addWidget(self.recheck_btn, 4, 1, 1, 1, Qt.AlignLeft)
        return w
