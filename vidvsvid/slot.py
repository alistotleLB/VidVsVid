"""One video slot = one libmpv instance rendering into an offscreen GL texture."""
import ctypes
import logging
import os
from collections import OrderedDict

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QOpenGLContext

import mpv  # python-mpv (needs libmpv; see util.setup_mpv_dll)
from OpenGL import GL

log = logging.getLogger(__name__)

GL_RGBA16 = 0x805B


# python-mpv drops a picture-ready callback the moment it is replaced, while mpv's own thread may still be inside it.
# That crashed the app in 8 of 70 starts. Keeping the few old ones alive costs nothing.
_OLD_CALLBACKS = []


class Slot(QObject):
    flip_y = False         # shared: how mpv renders into our FBO (auto-calibrated per machine)
    calibrated = False
    frameReady = Signal()        # new frame available (emitted from mpv's thread)
    fileLoaded = Signal(int)
    fileFailed = Signal(int, str)
    reconfig = Signal(int)
    _ended = Signal(object, str)     # (mpv's number of the file that failed, why), from mpv's thread

    def __init__(self, idx, hwdec="auto-copy", cscale="bilinear", tonemap="auto"):
        super().__init__()
        self.idx = idx
        self.path = None
        self.load_id = 0          # changes with every file opened or closed here: tells one load from the next
        self._entry = None        # mpv's own number of the file it was last given
        self._ended.connect(self._on_ended)
        self.has_media = False
        self.has_frame = False
        self.dims = None          # (display width, display height)
        self.duration = 0.0
        self.fps = 0.0
        self.offset_t = 0.0       # seconds: this clip's timeline offset
        self.offset_px = (0.0, 0.0)
        self.crop = None          # (x, y, w, h) active picture inside the frame (black bars removed) or None
        self.crop_detected = None  # last auto-detected crop (applied only when "ignore black bars" is on)
        self.coded = None          # (w, h) of the coded frame (before pixel-aspect correction)
        self.rotated = False       # the file asks for a rotated picture (coded and shown frames differ)
        self.mips_dirty = True
        self._frame_pending = False
        self._mip_levels = False   # the texture's mipmap levels are allocated
        self.ctx = None
        self.tex = None
        self.fbo = None
        self.tex_size = (0, 0)
        self.fmt_internal = GL_RGBA16
        self.dirty = False
        self._gpa = None
        self.held = False          # frozen on its frame while the other videos move on
        self.hold_tc = ""          # its own timecode while held (shown on the picture)
        # ---- recently shown frames kept on the GPU (instant stepping back and forth)
        self.ring = OrderedDict()  # timeline frame number -> {"tex", "fbo", "info", "mips"}
        self.ring_cap = 0          # how many frames this slot may keep (set by the window from the VRAM budget)
        self.expect = None         # (frame number, t_lo, t_hi): the frame the last paused navigation asked for
        self.view_key = None       # showing ring[view_key] instead of mpv's frame (until mpv has caught up)
        self.view_t = None         # the time that cached frame stands for
        self._cand = None          # (frame number, time, since): a frame that may be the expected one
        self._cache_on_render = None   # (frame number, time): copy into the cache after the next render
        self._trash = []           # ring textures to delete (needs the GL context)
        # ---- reduced-size rendering while playing zoomed out
        self.render_scale = 1.0

        opts = dict(
            vo="libmpv", keep_open="yes", idle="yes", input_default_bindings=False, input_vo_keyboard=False,
            osc=False, osd_level=0, hr_seek="yes", sid="no", audio_display="no", load_scripts=False,
            ytdl=False, config=False, dither_depth="no", deband=False, cscale=cscale, hwdec=hwdec,
            tone_mapping=tonemap,
            # read-ahead cache for every file (not only network streams): smoother playback from slow / network
            # drives, and seeks back into what was just played come from memory instead of the disk
            cache="yes", demuxer_max_bytes="150MiB", demuxer_max_back_bytes="150MiB", demuxer_seekable_cache="yes",
            cache_secs=20,             # read ahead at most ~20 s (low bit-rate files would otherwise pull minutes)
            blend_subtitles="no", loglevel="warn",
            # when a video cannot be decoded in real time during playback, skip frames that nothing else depends on
            # instead of falling behind (paused and stepped frames are always complete)
            framedrop="decoder+vo",
        )
        ao = os.environ.get("VC_AO")
        if ao:
            opts["ao"] = ao
        self.player = mpv.MPV(log_handler=self._log, **opts)
        self.player.pause = True
        self.player.mute = False
        # values read many times a second (playback tick, labels on the picture) are pushed by mpv as they change:
        # asking for them blocks while mpv is busy decoding (50+ ms during a long-GOP seek)
        self._obs = {}
        self._dead = False
        for name in ("time-pos", "eof-reached", "video-frame-info", "seeking"):
            self.player.observe_property(name, self._observe)

        @self.player.event_callback("file-loaded")
        def _loaded(_ev):
            self.fileLoaded.emit(self.idx)

        @self.player.event_callback("video-reconfig")
        def _reconf(_ev):
            self.reconfig.emit(self.idx)

        @self.player.event_callback("end-file")
        def _end(ev):
            try:
                d = ev.as_dict()
                reason = d.get("reason")
                reason = reason.decode() if isinstance(reason, bytes) else str(reason)
                if reason == "error":
                    err = d.get("file_error") or "could not be opened"
                    err = err.decode() if isinstance(err, bytes) else str(err)
                    self._ended.emit(d.get("playlist_entry_id"), err)
            except Exception:  # noqa: BLE001
                log.debug("end-file event could not be parsed", exc_info=True)

    def _on_ended(self, entry, err):
        """A file could not be opened (on the window's thread): an earlier one, already replaced, is not news."""
        if self.has_media and (entry is None or self._entry is None or int(entry) == self._entry):
            self.fileFailed.emit(self.idx, err)

    def _playlist_entry(self):
        """mpv's number of the file it holds (None if it does not say)."""
        try:
            return int(self._get("playlist")[-1]["id"])
        except (TypeError, KeyError, IndexError, ValueError):
            return None

    def _observe(self, name, value):
        self._obs[name] = value

    def _pushed(self, name, default=None):
        if name in self._obs:
            v = self._obs[name]
            return default if v is None else v
        return self._get(name.replace("-", "_"), default)

    def _log(self, level, prefix, text):
        if level in ("error", "fatal", "warn"):
            log.warning("mpv[%d] %s: %s", self.idx, prefix, text.strip())

    # -------------------------------------------------------------- media
    # -------------------------------------------------------------- geometry helpers
    @property
    def active_dims(self):
        """Width/height of the picture area that is compared (frame minus black bars)."""
        if self.crop and self.dims:
            return self.crop[2], self.crop[3]
        return self.dims

    @property
    def active_origin(self):
        if self.crop and self.dims:
            return self.crop[0], self.crop[1]
        return 0, 0

    def open(self, path):
        self._obs.clear()                 # pushed values of the previous file
        self.load_id += 1
        self.path = path
        self.has_media = True
        self.has_frame = False
        self._frame_pending = False
        self.held = False
        self.hold_tc = ""
        self.ring_drop()
        self.render_scale = 1.0
        self.crop = None
        self.crop_detected = None
        self.coded = None
        self.rotated = False
        self.dims = None
        self.duration = 0.0
        self.fps = 0.0
        self.player.pause = True
        self.player.loadfile(path)
        self._entry = self._playlist_entry()

    def clear(self):
        try:
            self.player.command("stop")
        except Exception:  # noqa: BLE001
            log.debug("stop failed", exc_info=True)
        self.path = None
        self.load_id += 1
        self.held = False
        self.hold_tc = ""
        self.ring_drop()
        self.crop = None
        self.crop_detected = None
        self.has_media = False
        self.has_frame = False
        self.dims = None
        self.duration = 0.0
        self.fps = 0.0

    def _get(self, name, default=None):
        if self._dead:
            return default
        try:
            v = getattr(self.player, name)
            return default if v is None else v
        except Exception:  # noqa: BLE001
            return default       # property not available yet (normal while loading)

    def frame_info(self):
        """mpv's info about the frame on screen: picture type (I/P/B) etc. – {} if unknown."""
        e = self._view()
        if e is not None:
            return e["info"]
        d = self._pushed("video-frame-info", {})
        return d if isinstance(d, dict) else {}

    def refresh_props(self):
        """Read properties that become valid after file-loaded / video-reconfig."""
        dw, dh = self._get("dwidth"), self._get("dheight")
        vp0 = self._get("video_params") or {}
        if vp0.get("w") and vp0.get("h"):
            rot = int(vp0.get("rotate") or 0) % 360
            # mpv gives the stored size, before the turn a phone video asks for; FFmpeg (every measurement)
            # hands out frames already turned upright. So the coded size is kept upright too: a 1920x1080 frame
            # shown upright is (1080, 1920), and display px map onto it by scaling alone.
            w, h = int(vp0["w"]), int(vp0["h"])
            self.coded = (h, w) if rot in (90, 270) else (w, h)
            self.rotated = bool(rot)
        if not (dw and dh):
            vp = self._get("video_out_params") or vp0
            dw, dh = vp.get("dw"), vp.get("dh")
        if dw and dh:
            new = (int(dw), int(dh))
            if new != self.dims:
                if self.dims is not None:
                    self.ring_drop()          # cached frames have the old size
                self.dims = new
                self.dirty = True
        self.duration = float(self._get("duration", 0.0) or 0.0)
        fps = self._get("container_fps") or self._get("estimated_vf_fps") or 0.0
        self.fps = float(fps)

    def video_index(self):
        """FFmpeg's stream index of the video track mpv is playing (None while unknown): a file can hold several."""
        tracks = self._get("track_list")
        for tr in tracks if isinstance(tracks, (list, tuple)) else ():
            if isinstance(tr, dict) and tr.get("type") == "video" and tr.get("selected"):
                n = tr.get("ff-index")
                return int(n) if n is not None else None
        return None

    def no_picture(self):
        """True when mpv opened the file and found only sound in it."""
        tracks = self._get("track_list")
        return bool(tracks) and isinstance(tracks, (list, tuple)) and not any(
            isinstance(tr, dict) and tr.get("type") == "video" for tr in tracks)

    def mpv_info(self):
        g = self._get
        return {"video_params": g("video_params"), "track_list": g("track_list"), "duration": g("duration"),
                "container_fps": g("container_fps"), "file_format": g("file_format"), "file_size": g("file_size"),
                "audio_params": g("audio_params"), "video_format": g("video_format"),
                "video_bitrate": g("video_bitrate")}

    def time_pos(self):
        """Position of the frame on screen (a cached frame's time while one is shown)."""
        if self._view() is not None:
            return self.view_t
        return self._pushed("time-pos")

    def exact_time_pos(self):
        """Like time_pos but asks mpv directly – for the few places where a just-finished seek must be seen."""
        if self._view() is not None:
            return self.view_t
        return self._get("time_pos")

    def eof(self):
        return bool(self._pushed("eof-reached", False))

    def seek(self, t, exact=True):
        """exact=False jumps to the nearest key frame – instant even in long-GOP files (used while scrubbing)."""
        if self._dead:
            return False
        try:      # async: queued for mpv without waiting (a blocking call stalls the UI while mpv decodes)
            self.player.command_async("seek", f"{max(0.0, t):.4f}",
                                      "absolute+exact" if exact else "absolute+keyframes")
        except Exception as e:  # noqa: BLE001
            log.debug("seek failed: %s", e)

    def show_time(self, t):
        """Exact seek that shows the frame on screen at time t – the one whose time stamp is at or just before t.
        (A plain exact seek shows the first frame at or AFTER the target, i.e. one frame late for any target
        between two frames.)"""
        fd = 1.0 / (self.fps or 25.0)
        # any time inside the first frame is the very start; 1 ms is the rounding of a file's time stamps
        self.seek(0.0 if t < fd - 0.001 else t - fd + min(0.006, 0.5 * fd))

    def frame_step(self):
        """Show the next frame by decoding just that one frame (a seek would re-decode from the last key frame,
        which takes seconds in long-GOP files). Returns False if mpv refused."""
        if self._dead:
            return False
        try:
            self.player.command_async("frame-step")
            return True
        except Exception as e:  # noqa: BLE001
            log.debug("frame-step failed: %s", e)
            return False

    def hwdec_current(self):
        """The decoder mpv is actually using: 'nvdec', 'd3d11va-copy', … or '' for software."""
        v = self._get("hwdec_current", "")
        v = v.decode() if isinstance(v, bytes) else str(v or "")
        return "" if v in ("no", "none") else v

    def set_pause(self, p):
        if self._dead:
            return False
        try:
            self.player.pause = bool(p)
        except Exception as e:  # noqa: BLE001
            log.debug("pause failed: %s", e)

    def set_speed(self, s):
        if self._dead:
            return False
        try:
            self.player.speed = float(s)
        except Exception as e:  # noqa: BLE001
            log.debug("speed failed: %s", e)

    def set_audio(self, on):
        if self._dead:
            return False
        try:
            self.player.aid = "auto" if on else "no"
        except Exception as e:  # noqa: BLE001
            log.debug("audio switch failed: %s", e)

    def set_mute(self, on):
        if self._dead:
            return False
        try:
            self.player.mute = bool(on)
        except Exception as e:  # noqa: BLE001
            log.debug("mute failed: %s", e)

    def set_volume(self, v):
        if self._dead:
            return False
        try:
            self.player.volume = v
        except Exception as e:  # noqa: BLE001
            log.debug("volume failed: %s", e)

    def set_option(self, name, value):
        if self._dead:
            return False
        try:
            self.player[name] = value
        except Exception as e:  # noqa: BLE001
            log.warning("could not set %s=%s: %s", name, value, e)

    # -------------------------------------------------------------- frame ring (GPU copies of shown frames)
    def _view(self):
        if self.view_key is None:
            return None
        return self.ring.get(self.view_key)

    @property
    def view_tex(self):
        e = self._view()
        return e["tex"] if e else self.tex

    @property
    def view_fbo(self):
        e = self._view()
        return e["fbo"] if e else self.fbo

    @property
    def view_size(self):
        """Size of the texture on screen (full size for a cached frame, maybe reduced for mpv's own)."""
        return self.dims if self._view() is not None else self.tex_size

    def show_cached(self, key, t):
        if key in self.ring:
            self.view_key, self.view_t = key, t
            return True
        return False

    def clear_view(self):
        self.view_key = self.view_t = None

    def ring_drop(self):
        """Forget every cached frame (file / offset / colour settings changed)."""
        self._trash += list(self.ring.values())
        self.ring.clear()
        self.view_key = self.view_t = None
        self.expect = None
        self._cand = None
        self._cache_on_render = None

    def ring_trim(self):
        while len(self.ring) > self.ring_cap:
            k = next(iter(self.ring))
            if k == self.view_key and len(self.ring) > 1:
                self.ring.move_to_end(k)
                continue
            self._trash.append(self.ring.pop(k))
            if k == self.view_key:
                self.view_key = self.view_t = None

    def _free_entries(self, entries):
        for e in entries:
            try:
                GL.glDeleteFramebuffers(1, [e["fbo"]])
                GL.glDeleteTextures([e["tex"]])
            except Exception:  # noqa: BLE001
                log.debug("ring texture cleanup failed", exc_info=True)

    def _ring_store(self, key):
        """Copy the frame just rendered (full size) into the ring under timeline frame number key."""
        w, h = self.tex_size
        if key in self.ring:
            self.ring.move_to_end(key)
            e = self.ring[key]
        else:
            e = None
            if len(self.ring) >= self.ring_cap:
                for k in list(self.ring):
                    if k != self.view_key:
                        e = self.ring.pop(k)
                        break
            if e is None:
                tex = GL.glGenTextures(1)
                fbo = GL.glGenFramebuffers(1)
                typ = GL.GL_UNSIGNED_SHORT if self.fmt_internal == GL_RGBA16 else GL.GL_UNSIGNED_BYTE
                GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
                GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, self.fmt_internal, w, h, 0, GL.GL_RGBA, typ, None)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAX_LEVEL, 0)
                GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
                GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, tex, 0)
                if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) != GL.GL_FRAMEBUFFER_COMPLETE:
                    self._free_entries([{"tex": tex, "fbo": fbo}])
                    self.ring_cap = 0
                    return
                e = {"tex": tex, "fbo": fbo}
            self.ring[key] = e
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, self.fbo)
        GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, e["fbo"])
        GL.glBlitFramebuffer(0, 0, w, h, 0, 0, w, h, GL.GL_COLOR_BUFFER_BIT, GL.GL_NEAREST)
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, 0)
        GL.glBindFramebuffer(GL.GL_DRAW_FRAMEBUFFER, 0)
        d = self._get("video_frame_info", {})
        e["info"] = dict(d) if isinstance(d, dict) else {}
        e["mips"] = False

    def poll_cache(self, now):
        """Called every ~20 ms while a paused navigation is pending. A frame is only kept once mpv has finished
        seeking AND its clock has stayed inside the expected frame's window for a moment – mpv moves its clock
        a little before it hands over the new picture (and redraws the old one in between), so "a picture arrived
        and the clock says frame N" alone is not proof. Then a fresh render is requested and that is copied.
        Returns True when a render is needed."""
        ex = self.expect
        if ex is None:
            return False
        if self.ring_cap <= 0 or self.render_scale < 0.999 or not self.has_frame:
            self.expect = None
            return False
        # pushed values: asking mpv directly every 20 ms would wait while it decodes (the frame steps stutter).
        # The copy itself is checked against mpv's own answer once, in _cache_after_render. Nothing pushed yet
        # (a file just opened) means not ready – never a direct read.
        if self._obs.get("seeking", True):
            self._cand = None
            return False
        tp = self._obs.get("time-pos")
        key, lo, hi = ex
        if tp is None or not (lo < tp <= hi):
            self._cand = None
            return False
        c = self._cand
        if c is None or c[0] != key or abs(c[1] - tp) > 1e-6:
            self._cand = (key, tp, now)
            return False
        if now - c[2] < 0.025:
            return False
        self._cache_on_render = (key, tp)
        self.dirty = True
        return True

    def _cache_after_render(self):
        job = self._cache_on_render
        if job is None:
            return
        self._cache_on_render = None
        key, tp = job
        ex = self.expect
        if ex is None or ex[0] != key or self.tex_size != self.dims:
            return                       # navigated elsewhere meanwhile
        now_tp = self._get("time_pos")
        if now_tp is None or abs(now_tp - tp) > 1e-6 or self._get("seeking", False):
            self._cand = None
            return
        self.expect = None
        self._cand = None
        self._ring_store(key)
        if self.view_key == key:
            self.clear_view()            # mpv has caught up – its own picture is identical

    # -------------------------------------------------------------- GL side
    def init_gl(self):
        def gpa(_ctx, name):
            addr = QOpenGLContext.currentContext().getProcAddress(name)
            return ctypes.cast(int(addr), ctypes.c_void_p).value if addr else 0

        self._gpa = mpv.MpvGlGetProcAddressFn(gpa)
        self.ctx = mpv.MpvRenderContext(self.player, "opengl", opengl_init_params={"get_proc_address": self._gpa})
        self.ctx.update_cb = lambda: self.frameReady.emit()
        self.tex = GL.glGenTextures(1)
        self.fbo = GL.glGenFramebuffers(1)

    def _alloc(self, w, h):
        for internal, typ in ((GL_RGBA16, GL.GL_UNSIGNED_SHORT), (GL.GL_RGBA8, GL.GL_UNSIGNED_BYTE)):
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, internal, w, h, 0, GL.GL_RGBA, typ, None)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_LINEAR_MIPMAP_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_LINEAR)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_S, GL.GL_CLAMP_TO_EDGE)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_WRAP_T, GL.GL_CLAMP_TO_EDGE)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.fbo)
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, self.tex, 0)
            if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE:
                self.fmt_internal = internal
                self.tex_size = (w, h)
                # one level until mipmaps are really built (ensure_mips): with a mip-mapped filter and missing
                # levels the texture would be "incomplete", which strict drivers sample as black
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAX_LEVEL, 0)
                self._mip_levels = False
                self.mips_dirty = True
                return True
            log.warning("FBO format 0x%x not renderable, falling back", internal)
        return False

    def render_if_needed(self):
        """Render the newest mpv frame into our texture. Returns True if the texture changed."""
        if not self.ctx:
            return False
        if self._trash:
            self._free_entries(self._trash)
            self._trash = []
        upd = self.ctx.update()
        if upd:
            self._frame_pending = True      # remember it even if we cannot render yet (size still unknown)
        if not self.has_media or not self.dims:
            return False
        upd = upd or self._frame_pending
        if not (upd or self.dirty):
            return False
        w, h = self.dims
        if self.render_scale < 0.999:      # playing zoomed out: render only as large as it is shown
            w, h = max(16, int(round(w * self.render_scale))), max(16, int(round(h * self.render_scale)))
        if (w, h) != self.tex_size:
            if not self._alloc(w, h):
                return False
        self.ctx.render(opengl_fbo={"w": w, "h": h, "fbo": int(self.fbo), "internal_format": self.fmt_internal},
                        flip_y=Slot.flip_y)
        self.mips_dirty = True          # mipmaps are only rebuilt when a zoomed-out view needs them
        if upd or (not self.has_frame and self.frame_info()):
            # mpv sometimes delivers the very first (paused) frame without raising the "new frame" flag –
            # if a decoded frame exists, what we just rendered is it
            self.has_frame = True
            self._frame_pending = False
        self.dirty = False
        self._cache_after_render()
        return True

    def ensure_mips(self):
        """Build mipmaps for the frame on screen (needed only when the picture is shown smaller than 100 %)."""
        e = self._view()
        if e is not None:
            if not e["mips"]:
                GL.glBindTexture(GL.GL_TEXTURE_2D, e["tex"])
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAX_LEVEL, 1000)
                GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
                e["mips"] = True
            return
        if self.mips_dirty and self.tex:
            GL.glBindTexture(GL.GL_TEXTURE_2D, self.tex)
            if not self._mip_levels:
                GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAX_LEVEL, 1000)
                self._mip_levels = True
            GL.glGenerateMipmap(GL.GL_TEXTURE_2D)
            self.mips_dirty = False

    def free_gl(self):
        if self.ctx is not None:
            try:
                _OLD_CALLBACKS.append(self.ctx._update_fn_wrapper)
                self.ctx.update_cb = None
                self.ctx.free()
            except Exception:  # noqa: BLE001
                log.debug("render context free failed", exc_info=True)
            self.ctx = None
        self._free_entries(list(self.ring.values()) + self._trash)
        self.ring.clear()
        self._trash = []
        self.view_key = self.view_t = None
        try:
            if self.tex:
                GL.glDeleteTextures([self.tex])
            if self.fbo:
                GL.glDeleteFramebuffers(1, [self.fbo])
        except Exception:  # noqa: BLE001
            log.debug("GL cleanup failed", exc_info=True)
        self.tex = self.fbo = None

    def shutdown(self):
        self._dead = True
        try:
            self.player.terminate()
        except Exception:  # noqa: BLE001
            log.debug("mpv terminate failed", exc_info=True)
