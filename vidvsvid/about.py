"""The app's own small windows: messages, About and What's new.

Every message, error and confirmation in VidVsVid is one of these, in the app's look: never a system
message box (no alert sound, no OS styling). Native open / save file pickers are the only exception.
The text they show comes from updates.py (version, update state, what's new).

Look ("End credits", chosen by Ali 2026-12-01 from docs/mockups/direction-c.png): near-black ground, everything
in About on one centre line like a film's closing credits, role-and-name pairs that meet at that line, and one
flat amber band that appears only when a newer version is ready. Colours and sizes below were measured from
that mockup (440 px wide window)."""
import os
from html import escape

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QFont, QFontMetricsF, QGuiApplication, QPixmap
from PySide6.QtWidgets import (QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
                               QScrollArea, QSpacerItem, QVBoxLayout, QWidget)

from . import theme, updates, util

CREATOR = "Ali Chehade Farhat"
CREATED_BY = f"Created by {CREATOR}"
PORTABLE_NOTE = "This portable version does not update itself."
PORTABLE_HOW = ("Download the new version and unzip it over this folder. Your settings are kept.")
RESTART = "Restart to update"
INSTALL_NOTE = "Your settings are kept. VidVsVid opens again by itself."
INSTALL_HOW = "VidVsVid closes, installs the new version and opens again."
FAILED_NOTE = "It couldn't download by itself. Download it from GitHub and run it."
START_FAILED_NOTE = "The update couldn't start. Download it from GitHub and run it."
MANUAL_NOTE = "Download it from GitHub and run it. Your settings are kept."     # installed, nothing to check it by
MANUAL_HOW = "Opens the download page. Run VidVsVid-Setup.exe from there: it updates this copy."

# ---- the look of these windows, in one place
GROUND = "#090B0F"       # window ground
INK = "#090B0F"          # text and the main button on the amber band
BRIGHT = "#EEF1F6"       # names, values, headings
SOFT = "#8A94A5"         # roles, captions
LINK = "#3C9CFF"         # quiet actions
QUIET = "#29303A"        # ordinary buttons (Close, OK)
QUIET_HOVER = "#343C48"
AMBER = theme.BRAND_YELLOW       # the update band: the logo's yellow, the app's one yellow
LOGO_YELLOW = theme.BRAND_YELLOW  # the "Vs" of the name
LOGO_TAGLINE = "#C5CAD4"         # the tagline under the name, as in the logo artwork

# text sizes: 20 window title ("What's new") · 19 band heading · 16 credits · 15 heading / tagline / actions ·
# 14 text · 13 captions (the name in About is the logo's own lettering, an image)
DIALOG_QSS = f"""
QDialog {{ background: {GROUND}; }}
QLabel {{ font-size: 14px; color: {BRIGHT}; }}
QLabel#heading {{ font-size: 15px; font-weight: 600; }}
QLabel#title {{ font-size: 20px; font-weight: 700; }}
QLabel#versionHead {{ font-size: 16px; font-weight: 700; }}
QLabel#tagline {{ font-size: 15px; color: {LOGO_TAGLINE}; }}
QLabel#role {{ font-size: 16px; color: {SOFT}; }}
QLabel#name {{ font-size: 16px; }}
QLabel#mono {{ font-size: 16px; font-family: "Consolas", "Cascadia Mono", monospace; }}
QLabel#caption {{ font-size: 13px; color: {SOFT}; }}
QLabel#soft {{ font-size: 14px; color: {SOFT}; }}
QLabel#bandHeading {{ font-size: 19px; font-weight: 700; color: {INK}; }}
QLabel#bandNote {{ font-size: 14px; color: {INK}; }}
QFrame#band {{ background: {AMBER}; }}
QPushButton {{ font-size: 14px; padding: 6px 18px; min-height: 18px; border-radius: 4px; border: none;
  background: {QUIET}; color: {BRIGHT}; }}
QPushButton:hover {{ background: {QUIET_HOVER}; }}
QPushButton:pressed {{ background: #222831; }}
QPushButton:focus {{ border: 1px solid {LINK}; }}
QPushButton:disabled {{ color: #6B7482; }}
QPushButton#bandMain {{ background: {INK}; color: #FFFFFF; font-weight: 700; font-size: 15px; padding: 8px 22px; }}
QPushButton#bandMain:hover {{ background: #1B2029; }}
QPushButton#bandMain:focus {{ border: 1px solid #FFFFFF; }}
QPushButton#bandOther {{ background: transparent; color: {INK}; border: 2px solid {INK}; font-size: 15px;
  padding: 6px 20px; }}
QPushButton#bandOther:hover {{ background: #EDB42F; }}
QPushButton#bandOther:focus {{ border: 2px solid #FFFFFF; }}
QPushButton#link {{ background: transparent; border: none; color: {LINK}; padding: 4px 2px; text-align: left;
  font-size: 14px; }}
QPushButton#link:hover {{ color: {BRIGHT}; background: transparent; }}
QPushButton#link:focus {{ color: {BRIGHT}; border: none; }}
QFrame#rule {{ background: {theme.BORDER}; }}
QPlainTextEdit {{ background: #05070A; border: 1px solid {theme.BORDER}; border-radius: 6px; padding: 8px;
  font-family: "Consolas", "Cascadia Mono", monospace; font-size: 12px; color: {BRIGHT}; }}
"""


def open_url(url):
    if url and not util.test_quiet():             # a test run never opens the browser
        QDesktopServices.openUrl(QUrl(url))


def open_file(path):
    if os.path.isfile(path) and not util.test_quiet():
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))


def run(dlg):
    """Show a dialog and wait for it. In a quiet test run it is only shown (nothing waits for a click)."""
    if util.test_quiet():
        dlg.setModal(False)
        dlg.show()
        return None
    result = dlg.exec()
    dlg.deleteLater()           # closed for good: freed (with its connection to the update checker), never piled up
    return result


def _label(text, name=None, wrap=True, align=None):
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    lab.setTextInteractionFlags(Qt.TextSelectableByMouse)
    if name:
        lab.setObjectName(name)
    if align is not None:
        lab.setAlignment(align)
    return lab


def _button(text, name=None, on=None):
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    b.setAutoDefault(False)
    if name:
        b.setObjectName(name)
    if on:
        b.clicked.connect(on)
    return b


LOGO_MARK_H = 88          # About: the mark's height; the name is 1.215 times as wide as the mark, as in the artwork
LOGO_NAME_W = 182
WORDMARK_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets", "wordmark.png")


def wordmark_pixmap(width, dpr=2.0):
    """The logo's own lettering of the name at `width` logical px (assets/wordmark.png, cut out of
    docs/brand/vidvsvid-logo.png). A null pixmap when the file is missing."""
    pm = QPixmap(WORDMARK_FILE)
    if pm.isNull():
        return pm
    pm = pm.scaledToWidth(int(round(width * dpr)), Qt.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


def logotype(width, dpr=2.0):
    """The name as the logo writes it: "Vid" and "Vid" in white, "Vs" in the logo's yellow. If the lettering's
    file is missing the name is set in the window's own type instead, so the app never opens without its name."""
    lab = QLabel()
    lab.setAccessibleName(util.APP_NAME)
    pm = wordmark_pixmap(width, dpr)
    if pm.isNull():
        lab.setTextFormat(Qt.RichText)
        lab.setText(f"<span style='font-size:30px; font-weight:700; color:#FFFFFF'>Vid"
                    f"<span style='color:{LOGO_YELLOW}'>Vs</span>Vid</span>")
        return lab
    lab.setPixmap(pm)
    lab.setFixedSize(pm.deviceIndependentSize().toSize())
    return lab


class AppDialog(QDialog):
    """Base of the app's own dialogs: fixed width, one column, as tall as its content."""

    def __init__(self, parent=None, title=util.APP_NAME, width=440, margins=(24, 22, 24, 18), spacing=12):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.setModal(True)
        self.setStyleSheet(DIALOG_QSS)
        self.setFixedWidth(width)
        self.col = QVBoxLayout(self)
        self.col.setContentsMargins(*margins)
        self.col.setSpacing(spacing)
        self._dark_tb = False

    def fit(self):
        """Exactly as tall as the content needs at this width (wrapped text makes Qt's own guess uneven)."""
        self.col.activate()
        self.setFixedHeight(max(80, self.col.heightForWidth(self.width())))

    def showEvent(self, ev):
        self.fit()
        super().showEvent(ev)
        if not self._dark_tb:                          # dark title bar, like the main window
            self._dark_tb = True
            util.dark_title_bar(self)

    def add_buttons(self, *buttons, left=(), centre=False):
        row = QHBoxLayout()
        row.setSpacing(8)
        for b in left:
            row.addWidget(b)
        row.addStretch(1)
        for b in buttons:
            row.addWidget(b)
        if centre:
            row.addStretch(1)
        self.col.addSpacing(4)
        self.col.addLayout(row)
        if buttons:
            buttons[-1].setDefault(True)
            buttons[-1].setFocus()


def update_band(heading, on_new, on_get):
    """The flat amber band that says a newer version is ready: heading, "See what's new", the main button and a
    note. set_band_mode gives the last two their words."""
    band = QFrame()
    band.setObjectName("band")
    col = QVBoxLayout(band)
    col.setContentsMargins(20, 15, 20, 14)
    col.setSpacing(0)
    band.heading = _label(heading, "bandHeading", align=Qt.AlignHCenter)
    col.addWidget(band.heading)
    col.addSpacing(13)
    row = QHBoxLayout()
    row.setSpacing(16)
    row.addStretch(1)
    if on_new is not None:
        other = _button("See what's new", "bandOther", on_new)
        other.setFixedSize(144, 35)
        row.addWidget(other)
    band.main = _button("", "bandMain", on_get)
    band.main.setFixedHeight(35)
    band.main.setMinimumWidth(130)
    row.addWidget(band.main)
    row.addStretch(1)
    col.addLayout(row)
    col.addSpacing(10)
    band.note = _label("", "bandNote", align=Qt.AlignHCenter)
    col.addWidget(band.note)
    set_band_mode(band, False)
    return band


def failure_note(state):
    """What the band says when the installed copy could not update itself ('' when nothing went wrong)."""
    return START_FAILED_NOTE if state.get("start_failed") else FAILED_NOTE if state.get("download_failed") else ""


def set_band_mode(band, ready, failed=""):
    """"Restart to update" once the installed copy has downloaded the new version, otherwise "Download" (the
    portable copy, or an installer that couldn't be fetched, checked or started: `failed` says so)."""
    installed = updates.can_install()
    band.main.setText(RESTART if ready else "Download")
    band.main.setToolTip(INSTALL_HOW if ready else MANUAL_HOW if installed else PORTABLE_HOW)
    band.note.setText(INSTALL_NOTE if ready else failed or (MANUAL_NOTE if installed else PORTABLE_NOTE))


# ------------------------------------------------------------------ messages
KIND_COLORS = {"error": theme.DIFF_COLOR, "warning": theme.BRAND_YELLOW}     # the 3 px bar on a message's left edge
KIND_BAR = 3


class MessageDialog(AppDialog):
    """One plain message with OK. `details` (technical text, e.g. FFmpeg's own words) stays folded away.
    kind "error" or "warning" puts a thin coloured bar on the left edge; "info" (or anything else) has none."""

    def __init__(self, parent, title, text, details=None, kind="info"):
        super().__init__(parent, util.APP_NAME, 460)
        self.kind = kind
        self.bar_color = KIND_COLORS.get(kind)
        self.bar = None
        if self.bar_color:
            self.bar = QFrame(self)                    # outside the layout: pinned to the left edge in resizeEvent
            self.bar.setObjectName("kindBar")
            self.bar.setStyleSheet(f"QFrame#kindBar {{ background: {self.bar_color}; border: none; }}")
            self.bar.setAccessibleName(kind.capitalize())
            self.bar.setGeometry(0, 0, KIND_BAR, self.height())
        self.col.addWidget(_label(title, "heading"))
        self.col.addWidget(_label(text))
        left = ()
        if details:
            self.details = QPlainTextEdit(str(details).strip())
            self.details.setReadOnly(True)
            self.details.setFixedHeight(150)
            self.details.hide()
            self.col.addWidget(self.details)
            self.toggle = _button("Show details", "link", self._toggle)
            self.copy = _button("Copy details", "link",
                                lambda: QGuiApplication.clipboard().setText(self.details.toPlainText()))
            self.copy.hide()
            left = (self.toggle, self.copy)
        self.add_buttons(_button("OK", None, self.accept), left=left)

    def resizeEvent(self, ev):
        super().resizeEvent(ev)
        if self.bar is not None:
            self.bar.setGeometry(0, 0, KIND_BAR, self.height())
            self.bar.raise_()

    def _toggle(self):
        show = self.details.isHidden()
        self.details.setVisible(show)
        self.copy.setVisible(show)
        self.toggle.setText("Hide details" if show else "Show details")
        self.fit()


def message(parent, title, text, details=None, kind="info"):
    return run(MessageDialog(parent, title, text, details, kind))


# ------------------------------------------------------------------ keyboard shortcuts
SHORTCUTS_QSS = f"""
QScrollArea, QScrollArea > QWidget > QWidget#shortcutsBody {{ background: transparent; border: none; }}
QLabel#keys {{ font-size: 14px; font-family: "Consolas", "Cascadia Mono", monospace; color: {BRIGHT}; }}
QLabel#groupTitle {{ font-size: 13px; font-weight: 600; color: {SOFT}; }}
"""


class ShortcutsDialog(AppDialog):
    """Every keyboard shortcut, in groups, in two columns of key / action pairs. The caller supplies
    groups = [(group title, [(keys, what it does), ...]), ...]. Scrolls when it would be taller than MAX_HEIGHT."""
    MAX_HEIGHT = 640

    def __init__(self, parent, groups):
        super().__init__(parent, "Keyboard shortcuts", 920)    # wide enough that no description wraps
        self.setStyleSheet(DIALOG_QSS + SHORTCUTS_QSS)
        self.rows = []                                 # (keys label, action label) for every pair shown
        self.col.addWidget(_label("Keyboard shortcuts", "heading"))
        self.body = QWidget()
        self.body.setObjectName("shortcutsBody")
        cols = QHBoxLayout(self.body)
        cols.setContentsMargins(0, 0, 8, 0)
        cols.setSpacing(32)
        groups = [(title, list(pairs)) for title, pairs in groups]
        # two columns of about the same length: each group goes to the column that is shorter so far
        parts, lengths = ([], []), [0, 0]
        for title, pairs in groups:
            k = 0 if lengths[0] <= lengths[1] else 1
            parts[k].append((title, pairs))
            lengths[k] += len(pairs) + 2                          # a title counts about two rows
        for part in parts:
            grid = QGridLayout()                       # one grid per column, so keys and actions line up
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setHorizontalSpacing(14)
            grid.setVerticalSpacing(6)
            grid.setColumnStretch(1, 1)
            r = 0
            for g, (title, pairs) in enumerate(part):
                head = _label(title, "groupTitle")
                if g:
                    head.setContentsMargins(0, 12, 0, 0)
                grid.addWidget(head, r, 0, 1, 2)
                r += 1
                for keys, text in pairs:
                    k = _label(keys, "keys", wrap=False, align=Qt.AlignLeft | Qt.AlignTop)
                    t = _label(text, align=Qt.AlignLeft | Qt.AlignTop)
                    grid.addWidget(k, r, 0)
                    grid.addWidget(t, r, 1)
                    self.rows.append((k, t))
                    r += 1
            grid.setRowStretch(r, 1)
            cols.addLayout(grid, 1)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.body)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.col.addWidget(self.scroll)
        self.add_buttons(_button("Close", None, self.accept))

    def fit(self):
        """As tall as the list needs, but never taller than MAX_HEIGHT: then the list scrolls."""
        m = self.col.contentsMargins()
        lay = self.body.layout()
        inner = self.width() - m.left() - m.right()
        body_h = lay.heightForWidth(inner) if lay.hasHeightForWidth() else self.body.sizeHint().height()
        self.scroll.setFixedHeight(max(40, body_h))
        self.col.activate()
        total = self.col.heightForWidth(self.width())
        if total > self.MAX_HEIGHT:
            self.scroll.setFixedHeight(max(40, body_h - (total - self.MAX_HEIGHT)))
            self.col.activate()
            total = self.MAX_HEIGHT
        self.setFixedHeight(max(80, total))


def shortcuts(parent, groups):
    return run(ShortcutsDialog(parent, groups))


# ------------------------------------------------------------------ what's new
SCROLL_QSS = """
QScrollArea, QWidget#scrollBody { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 14px; margin: 0; }
QScrollBar::handle:vertical { background: #4A5568; border-radius: 4px; min-height: 36px; margin: 4px 6px 4px 0; }
QScrollBar::handle:vertical:hover { background: #56627A; }
QScrollBar::add-line, QScrollBar::sub-line { height: 0; width: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }
"""


NO_NOTES = "The notes for this version are on its GitHub page."


class WhatsNewDialog(AppDialog):
    """What changed in every version since the user's, newest first, under a heading per version. `changes` is what
    updates.changes_since returns (a plain item list counts as `version` alone). Used after an update, from About,
    and for a version that is ready: `download_url` puts the amber band with Download under the list, `on_install`
    the band with "Restart to update". The list scrolls when the window would outgrow the app's own."""
    MAX_HEIGHT = 640
    MIN_HEIGHT = 400

    def __init__(self, parent, version, changes, download_url="", on_install=None, failed=""):
        super().__init__(parent, "What's new", 460, margins=(0, 24, 0, 20), spacing=0)
        self.setStyleSheet(DIALOG_QSS + SCROLL_QSS)
        side = 30
        changes = updates.as_changes(version, changes)
        many = len(changes) > 1
        if not many and changes and not changes[0]["items"] and not changes[0].get("general"):
            changes = []                              # nothing to say about the only one
        head = QVBoxLayout()
        head.setContentsMargins(side, 0, side, 0)
        head.setSpacing(4)
        head.addWidget(_label("What's new", "title", wrap=False, align=Qt.AlignHCenter))
        head.addWidget(_label(f"Versions {changes[-1]['version']} to {version}" if many else f"Version {version}",
                              "soft", align=Qt.AlignHCenter))
        self.col.addLayout(head)
        self.col.addSpacing(18)
        self.top_rule, self.bottom_rule = self._rule(), self._rule()       # where the list is cut while it scrolls
        self.body = QWidget()
        self.body.setObjectName("scrollBody")
        body = QVBoxLayout(self.body)
        body.setContentsMargins(side, 0, side, 0)
        body.setSpacing(12)
        for k, c in enumerate(changes):
            if many:
                h = _label(f"Version {c['version']}", "versionHead")
                h.setContentsMargins(0, 18 if k else 0, 0, 0)
                body.addWidget(h)
                if not c["items"]:
                    body.addWidget(_label("Smaller fixes only." if c.get("general") else NO_NOTES, "soft"))
            for name, text in c["items"]:
                text = text[:1].upper() + text[1:]
                if name:                              # name and sentence as one block, so the gaps stay even
                    lab = _label(f"<b>{escape(name)}</b><br><span style='color:{SOFT}'>{escape(text)}</span>")
                    lab.setTextFormat(Qt.RichText)
                else:
                    lab = _label(text, "soft")
                body.addWidget(lab)
        if updates.has_general(changes):              # once, after everything else
            last = _label(updates.GENERAL_LINE, "soft")
            last.setContentsMargins(0, 14 if many else 0, 0, 0)
            body.addWidget(last)
        if not changes:
            body.addWidget(_label(NO_NOTES, "soft", align=Qt.AlignHCenter))
            notes_url = download_url or updates.releases_url()
            if notes_url:                             # no items to show: a link to GitHub instead
                body.addWidget(_button("Open the notes on GitHub", "link", lambda: open_url(notes_url)), 0,
                               Qt.AlignHCenter)
        self.scroll = QScrollArea()
        self.scroll.setWidget(self.body)
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        for w in (self.top_rule, self.scroll, self.bottom_rule):
            self.col.addWidget(w)
        self.under_list = QSpacerItem(0, 20)
        self.col.addItem(self.under_list)
        self.band = None
        if on_install is not None or download_url:
            ready = on_install is not None
            self.band = update_band(f"Version {version} is ready to {'install' if ready else 'download'}", None,
                                    lambda: (self.accept(), on_install() if ready else open_url(download_url)))
            set_band_mode(self.band, ready, failed)
            self.col.addWidget(self.band)
            self.col.addSpacing(16)
        foot = QHBoxLayout()
        foot.setContentsMargins(side, 0, side, 0)
        foot.addStretch(1)
        if updates.GITHUB_REPO:
            foot.addWidget(_button("All versions on GitHub", "link",
                                   lambda: open_url(f"https://github.com/{updates.GITHUB_REPO}/releases")))
            foot.addSpacing(18)
        close = _button("Close", None, self.accept)
        close.setFixedSize(82, 30)
        foot.addWidget(close)
        foot.addStretch(1)
        self.col.addLayout(foot)
        close.setDefault(True)
        close.setFocus()

    @staticmethod
    def _rule():
        r = QFrame()
        r.setObjectName("rule")
        r.setFixedHeight(1)
        return r

    def _room(self):
        """The tallest this window may be: inside the app's main window, with its title bar."""
        top = self.parentWidget()
        while top is not None and top.parentWidget() is not None:
            top = top.parentWidget()
        return self.MAX_HEIGHT if top is None else max(self.MIN_HEIGHT, min(self.MAX_HEIGHT, top.height() - 44))

    def fit(self):
        """As tall as the list needs; when that is more than the room there is, the list scrolls."""
        self._set_scrolling(False)
        need = self.body.layout().heightForWidth(self.width())
        self.scroll.setFixedHeight(need)
        self.col.activate()
        total, room = self.col.heightForWidth(self.width()), self._room()
        if total > room:
            self._set_scrolling(True)
            self.scroll.setFixedHeight(120)
            self.col.activate()
            self.scroll.setFixedHeight(max(120, 120 + room - self.col.heightForWidth(self.width())))
            self.col.activate()
            total = self.col.heightForWidth(self.width())
        self.setFixedHeight(total)

    def _set_scrolling(self, on):
        """Lines where the list is cut (the amber band is a line of its own), and air between them and the words."""
        self.top_rule.setVisible(on)
        self.bottom_rule.setVisible(on and self.band is None)
        self.under_list.changeSize(0, 20 if not on else 0 if self.band else 16)
        m = self.body.layout().contentsMargins()
        self.body.layout().setContentsMargins(m.left(), 14 if on else 0, m.right(), 16 if on else 0)
        self.col.invalidate()


# ------------------------------------------------------------------ about
class AboutDialog(AppDialog):
    """Closing credits: icon, name, what it is, who and what made it; the update line with "Check for updates",
    or the amber band when a newer version is ready; What's new, the tour and the links."""
    tourRequested = Signal()

    def __init__(self, parent, checker, icon=None):
        super().__init__(parent, f"About {util.APP_NAME}", 440, margins=(0, 31, 0, 21), spacing=0)
        self.checker = checker
        col = self.col

        # the logo as Ali's artwork stacks it: mark, name, tagline, in the artwork's own proportions
        from .widgets import make_app_mark
        mark = make_app_mark(LOGO_MARK_H)
        pic = QLabel()
        pic.setPixmap(mark)
        pic.setFixedSize(mark.deviceIndependentSize().toSize())
        pic.setAccessibleName(f"{util.APP_NAME} logo")
        col.addWidget(pic, 0, Qt.AlignHCenter)
        col.addSpacing(19)
        col.addWidget(logotype(LOGO_NAME_W), 0, Qt.AlignHCenter)
        col.addSpacing(9)
        col.addWidget(_label(util.APP_TAGLINE, "tagline", wrap=False, align=Qt.AlignHCenter))
        col.addSpacing(17)

        # role and name pairs that meet at the centre line
        pairs = QGridLayout()
        pairs.setContentsMargins(0, 0, 0, 0)
        pairs.setHorizontalSpacing(24)
        pairs.setVerticalSpacing(0)
        credits = [("Version", util.APP_VERSION, "mono"), ("Created by", CREATOR, "name"),
                   ("Video engine", "mpv", "name"), ("Measurements", "FFmpeg", "name"), ("Interface", "Qt", "name")]
        for r, (role, name, style) in enumerate(credits):
            left = _label(role, "role", wrap=False, align=Qt.AlignRight | Qt.AlignVCenter)
            right = _label(name, style, wrap=False, align=Qt.AlignLeft | Qt.AlignVCenter)
            for lab in (left, right):
                lab.setFixedHeight(25)
            pairs.addWidget(left, r, 0)
            pairs.addWidget(right, r, 1)
        pairs.setColumnStretch(0, 1)
        pairs.setColumnStretch(1, 1)
        col.addLayout(pairs)
        col.addSpacing(12)

        legal = QLabel(f"<span style='color:{SOFT}'>Includes FFmpeg, mpv and Qt.</span> "
                       f"<a href='licences' style='color:{LINK}; text-decoration:none'>Licences</a>")
        legal.setTextFormat(Qt.RichText)
        legal.setAlignment(Qt.AlignHCenter)
        legal.setTextInteractionFlags(Qt.TextBrowserInteraction)
        legal.linkActivated.connect(lambda _href: self._licences())
        col.addWidget(legal)
        col.addSpacing(22)

        # where updates stand: one quiet line and a button, or the amber band when a newer version is ready
        self.quiet = QWidget()
        q = QVBoxLayout(self.quiet)
        q.setContentsMargins(24, 0, 24, 0)
        q.setSpacing(10)
        self.status = _label("", "soft", align=Qt.AlignHCenter)
        q.addWidget(self.status)
        self.check_btn = _button("Check for updates", None, checker.check)
        self.check_btn.setFixedHeight(30)
        q.addWidget(self.check_btn, 0, Qt.AlignHCenter)
        self.portable = _label(PORTABLE_NOTE, "caption", align=Qt.AlignHCenter)
        self.portable.setVisible(not updates.can_install())       # the installed copy updates itself
        q.addWidget(self.portable)
        col.addWidget(self.quiet)
        self.band = update_band("", self._show_available, self._get)
        col.addWidget(self.band)
        col.addSpacing(11)

        links = QHBoxLayout()
        links.setContentsMargins(10, 0, 10, 0)
        links.setSpacing(14)                           # four links must fit in 440 px once the GitHub page exists
        links.addStretch(1)
        row = [(f"What's new in {util.APP_VERSION}", self._show_current), ("Take the tour", self._tour),
               ("User guide", self._guide)]
        if updates.GITHUB_REPO:
            row.append(("GitHub page", lambda: open_url(f"https://github.com/{updates.GITHUB_REPO}")))
        f = QFont("Segoe UI")
        f.setPixelSize(14)
        fm = QFontMetricsF(f)
        for text, on in row:
            b = _button(text, "link", on)
            b.setFixedWidth(int(fm.horizontalAdvance(text)) + 8)     # as wide as its words: four must fit in a row
            links.addWidget(b)
        links.addStretch(1)
        col.addLayout(links)
        col.addSpacing(16)
        close = _button("Close", None, self.accept)
        close.setFixedSize(82, 30)
        col.addWidget(close, 0, Qt.AlignHCenter)
        close.setDefault(True)
        close.setFocus()

        checker.changed.connect(self._on_state)
        self._on_state(checker.state)

    # the update line always says where things stand: checking, up to date, ready to download, couldn't check
    def _on_state(self, state):
        s = state.get("status")
        ready = s in ("available", "ready")
        self.band.heading.setText(updates.status_text(state).rstrip("."))
        set_band_mode(self.band, s == "ready", failure_note(state))
        self.status.setText(updates.status_text(state) or "Check whether a newer version is out.")
        self.check_btn.setEnabled(s not in ("checking", "downloading", "off"))
        self.band.setVisible(ready)
        self.quiet.setVisible(not ready)
        if self.isVisible():
            self.fit()

    def _get(self):
        st = self.checker.state
        if st.get("status") == "ready":
            if self.checker.install():               # otherwise this window stays, and its band says what to do
                self.accept()
        else:
            open_url(st.get("url") or updates.releases_url())

    def _show_available(self):
        st = self.checker.state
        on_install = self._get if st.get("status") == "ready" else None
        run(WhatsNewDialog(self, st.get("version", ""), st.get("changes") or st.get("items") or [],
                           st.get("url") or updates.releases_url(), on_install, failure_note(st)))

    def _show_current(self):
        since = getattr(self.checker, "updated_from", "")
        run(WhatsNewDialog(self, util.APP_VERSION, updates.changes_since(since, util.APP_VERSION)))

    def _tour(self):
        self.accept()
        self.tourRequested.emit()

    def _guide(self):
        if updates.GITHUB_REPO:
            open_url(f"https://github.com/{updates.GITHUB_REPO}/blob/main/docs/GUIDE.md")
        else:
            for p in (os.path.join(util.app_dir(), "User guide.md"), os.path.join(util.app_dir(), "docs", "GUIDE.md")):
                if os.path.isfile(p):
                    open_file(p)
                    break

    def _licences(self):
        open_file(os.path.join(util.app_dir(), "THIRD-PARTY-NOTICES.md"))


CHIP_BG = "#5B8CFF"       # the "Update ready" chip in the main window's status bar (not a video's colour)
CHIP_TEXT = "#0E1014"
CHIP_HOVER = "#7AA2FF"


def update_chip(parent=None) -> QWidget:
    """Small always-visible button for the status bar; the window shows it only while an update is ready."""
    b = QPushButton("Update ready", parent)
    b.setCursor(Qt.PointingHandCursor)
    b.setStyleSheet(f"QPushButton {{ background: {CHIP_BG}; border: none; border-radius: 4px; color: {CHIP_TEXT};"
                    f" font-weight: 600; padding: 3px 10px; }} QPushButton:hover {{ background: {CHIP_HOVER}; }}")
    b.hide()
    return b
