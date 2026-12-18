"""The GL canvas: one shared zoom/pan applied to every video, plus the compositing layouts."""
import logging
import math
import os
from dataclasses import dataclass, field

import numpy as np
from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QSurfaceFormat
from PySide6.QtOpenGLWidgets import QOpenGLWidget

if not os.environ.get("VC_GLDEBUG"):
    import OpenGL
    OpenGL.ERROR_CHECKING = False
    OpenGL.ERROR_LOGGING = False
from OpenGL import GL  # noqa: E402

from .slot import GL_RGBA16, Slot  # noqa: E402
from . import util  # noqa: E402
from .util import clamp, data_dir  # noqa: E402

log = logging.getLogger(__name__)

FILTERS = ("Nearest (pixels)", "Bilinear", "Bicubic", "Lanczos-3")
DIFF_STYLES = ("Heat map", "Grayscale", "Signed (red = reference brighter)", "Highlight over reference")
CHANNELS = ("RGB", "Red", "Green", "Blue", "Luma (Y)", "Chroma Cb (blue-diff)", "Chroma Cr (red-diff)")
CHANNEL_SHORT = ("RGB", "R", "G", "B", "Y", "Cb", "Cr")
ENHANCE = ("Off", "Detail boost (sharpen ×)", "High-pass – artifacts only", "Block edges (8×8 grid)",
           "Banding / flat-area stretch")
ENHANCE_SHORT = ("off", "detail boost", "high-pass", "block edges", "banding")
WIPE_ORIENT = ("v", "h", "d")
BG = (0.055, 0.060, 0.075)
CAPTURE_KEEP_PX = 1_000_000  # capture targets up to this many pixels (the scopes' small ones) are kept for reuse
EMPTY_STRIP_SIDE = 84     # logical px: width of the free slot's "+" strip beside open videos (side by side)
EMPTY_STRIP_STACK = 56     # logical px: its height when stacked

VERT = """#version 330 core
void main(){ vec2 p = vec2((gl_VertexID<<1)&2, gl_VertexID&2); gl_Position = vec4(p*2.0-1.0, 0.0, 1.0); }
"""

FRAG = r"""#version 330 core
uniform sampler2D uTex0;
uniform sampler2D uTex1;
uniform vec4  uCell;      // x, yTop (GL window coords), w, h in device pixels
uniform vec2  uDims0;     // active picture size (black bars removed) in texels
uniform vec2  uDims1;
uniform vec2  uOrig0;     // active picture origin inside the texture
uniform vec2  uOrig1;
uniform vec2  uTexSz0;    // full texture size
uniform vec2  uTexSz1;
uniform float uScale0;
uniform float uScale1;
uniform float uK0;        // texture texels per video pixel (< 1 while playing zoomed out at reduced size)
uniform float uK1;
uniform vec2  uOff0;
uniform vec2  uOff1;
uniform vec2  uCenter;
uniform int   uMode;      // 0 = video, 1 = difference
uniform int   uFilter;    // 0 nearest, 1 bilinear, 2 bicubic, 3 lanczos
uniform int   uGrid;
uniform int   uDecimate;  // 1 = always point-sample (used for scopes)
uniform float uGain;
uniform int   uStyle;
uniform float uThresh;
uniform vec3  uBg;
uniform int   uChannel;   // 0 RGB, 1 R, 2 G, 3 B, 4 Y, 5 Cb, 6 Cr
uniform int   uEnhance;   // 0 off, 1 detail boost, 2 high-pass, 3 block edges, 4 banding
uniform float uEnhGain;
uniform int   uClipN;     // half-planes (cell coords, y down): keep where dot(vec3(q,1), clip) >= 0
uniform vec3  uClip0;
uniform vec3  uClip1;
out vec4 oColor;

ivec2 gLo; ivec2 gHi;     // clamp rectangle (active picture) for texel fetches

const vec3 KY = vec3(0.2126, 0.7152, 0.0722);

float cubicW(float x){
  x = abs(x);
  if (x < 1.0) return 1.5*x*x*x - 2.5*x*x + 1.0;
  if (x < 2.0) return -0.5*x*x*x + 2.5*x*x - 4.0*x + 2.0;
  return 0.0;
}
float lanczosW(float x){
  x = abs(x);
  if (x < 1e-4) return 1.0;
  if (x >= 3.0) return 0.0;
  float px = 3.14159265 * x;
  return 3.0 * sin(px) * sin(px/3.0) / (px*px);
}
vec3 px(sampler2D t, ivec2 p){ return texelFetch(t, clamp(p, gLo, gHi), 0).rgb; }
float py(sampler2D t, ivec2 p){ return dot(px(t, p), KY); }

vec3 heat(float v){
  v = clamp(v, 0.0, 1.0) * 6.0;
  vec3 c0 = vec3(0.0), c1 = vec3(0.10,0.12,0.75), c2 = vec3(0.0,0.75,0.90),
       c3 = vec3(0.15,0.85,0.25), c4 = vec3(0.98,0.90,0.10), c5 = vec3(0.95,0.18,0.10), c6 = vec3(1.0);
  if (v < 1.0) return mix(c0, c1, v);
  if (v < 2.0) return mix(c1, c2, v-1.0);
  if (v < 3.0) return mix(c2, c3, v-2.0);
  if (v < 4.0) return mix(c3, c4, v-3.0);
  if (v < 5.0) return mix(c4, c5, v-4.0);
  return mix(c5, c6, v-5.0);
}

// ---- compression-artifact amplifier, evaluated on one source texel
vec3 blur3(sampler2D t, ivec2 p){
  vec3 a = vec3(0.0);
  for (int j = -1; j <= 1; j++) for (int i = -1; i <= 1; i++) {
    float w = (i == 0 ? 2.0 : 1.0) * (j == 0 ? 2.0 : 1.0);
    a += w * px(t, p + ivec2(i, j));
  }
  return a / 16.0;
}
float blockSeg(sampler2D t, ivec2 b, ivec2 dir, ivec2 along){
  // mean step across an 8-px block boundary versus the mean gradient just inside both blocks:
  // smooth gradients and random noise cancel out, a DC offset between blocks (blocking) remains
  float s = 0.0, i1 = 0.0, i2 = 0.0;
  for (int k = 0; k < 8; k++) {
    ivec2 q = b + along * k;
    float y0 = py(t, q - 2*dir), y1 = py(t, q - dir), y2 = py(t, q), y3 = py(t, q + dir);
    s += y2 - y1; i1 += y1 - y0; i2 += y3 - y2;
  }
  s /= 8.0; i1 /= 8.0; i2 /= 8.0;
  float m = abs(s - 0.5 * (i1 + i2));
  return m * (1.0 - smoothstep(0.06, 0.20, abs(s)));   // big steps are real picture edges
}
float blockEdge(sampler2D t, ivec2 p, ivec2 dir, int coord, ivec2 along, int acoord){
  int r = coord % 8;
  ivec2 b;                       // first pixel after the boundary
  if (r == 0) b = p; else if (r == 7) b = p + dir; else return 0.0;
  return blockSeg(t, b - along * (acoord % 8), dir, along);
}
vec3 enhanceTexel(sampler2D t, ivec2 p){
  vec3 c = px(t, p);
  if (uEnhance == 1) {
    return clamp(c + (c - blur3(t, p)) * uEnhGain, 0.0, 1.0);
  } else if (uEnhance == 2) {
    float h = dot(c - blur3(t, p), KY);
    return vec3(clamp(0.5 + h * uEnhGain, 0.0, 1.0));
  } else if (uEnhance == 3) {
    float m = max(blockEdge(t, p, ivec2(1, 0), p.x, ivec2(0, 1), p.y),
                  blockEdge(t, p, ivec2(0, 1), p.y, ivec2(1, 0), p.x));
    float v = m * uEnhGain * 8.0;
    return mix(c * 0.30, heat(0.25 + v), clamp(v * 3.0, 0.0, 1.0));
  } else {
    float s = 0.0;
    for (int j = -4; j <= 4; j += 2) for (int i = -4; i <= 4; i += 2) s += py(t, p + ivec2(i, j));
    float h = dot(c, KY) - s / 25.0;
    float v = clamp(0.5 + h * uEnhGain * 2.0, 0.0, 1.0);
    return vec3(v);
  }
}

vec3 samp(sampler2D t, vec2 sp, vec2 tsz, float s){
  if (uDecimate == 1) return px(t, ivec2(floor(sp)));
  if (uEnhance > 0) {
    if (uFilter == 0 || s < 1.0 || uEnhance == 3) return enhanceTexel(t, ivec2(floor(sp)));
    vec2 p = sp - 0.5; vec2 b = floor(p); vec2 f = p - b; ivec2 ib = ivec2(b);
    return mix(mix(enhanceTexel(t, ib), enhanceTexel(t, ib + ivec2(1, 0)), f.x),
               mix(enhanceTexel(t, ib + ivec2(0, 1)), enhanceTexel(t, ib + ivec2(1, 1)), f.x), f.y);
  }
  if (s < 1.0) return textureLod(t, sp/tsz, log2(1.0/s)).rgb;     // minifying: mip-mapped
  if (uFilter == 0) return px(t, ivec2(floor(sp)));
  if (uFilter == 1) return textureLod(t, sp/tsz, 0.0).rgb;
  vec2 p = sp - 0.5; vec2 b = floor(p); vec2 f = p - b;
  vec3 acc = vec3(0.0); float ws = 0.0;
  if (uFilter == 2) {
    for (int j = -1; j <= 2; j++){ float wy = cubicW(f.y - float(j));
      for (int i = -1; i <= 2; i++){ float w = cubicW(f.x - float(i)) * wy;
        acc += w * px(t, ivec2(b) + ivec2(i, j)); ws += w; } }
  } else {
    for (int j = -2; j <= 3; j++){ float wy = lanczosW(f.y - float(j));
      for (int i = -2; i <= 3; i++){ float w = lanczosW(f.x - float(i)) * wy;
        acc += w * px(t, ivec2(b) + ivec2(i, j)); ws += w; } }
  }
  return clamp(acc / ws, 0.0, 1.0);
}

vec3 channelView(vec3 c){
  if (uChannel == 0) return c;
  float y = dot(c, KY);
  if (uChannel == 1) return vec3(c.r);
  if (uChannel == 2) return vec3(c.g);
  if (uChannel == 3) return vec3(c.b);
  if (uChannel == 4) return vec3(y);
  if (uChannel == 5) return vec3(clamp(0.5 + (c.b - y) / 1.8556, 0.0, 1.0));
  return vec3(clamp(0.5 + (c.r - y) / 1.5748, 0.0, 1.0));
}

bool inside(vec2 sp, vec2 dims){ return sp.x >= 0.0 && sp.y >= 0.0 && sp.x < dims.x && sp.y < dims.y; }

void setClamp(vec2 orig, vec2 dims){
  gLo = ivec2(orig + 0.5);
  gHi = ivec2(orig + dims + 0.5) - ivec2(1);
}

void main(){
  vec2 q = vec2(gl_FragCoord.x - uCell.x, uCell.y - gl_FragCoord.y);
  if (uClipN >= 1 && dot(vec3(q, 1.0), uClip0) < 0.0) discard;
  if (uClipN >= 2 && dot(vec3(q, 1.0), uClip1) < 0.0) discard;
  vec2 d = q - 0.5 * uCell.zw;
  vec2 sp0 = uCenter * uDims0 + d / uScale0 - uOff0;    // position inside the active picture
  bool in0 = inside(sp0, uDims0);
  vec3 col = uBg;
  if (uMode == 0) {
    if (in0) {
      setClamp(uOrig0 * uK0, uDims0 * uK0);
      col = channelView(samp(uTex0, (sp0 + uOrig0) * uK0, uTexSz0, uScale0 / uK0));
      if (uGrid == 1 && uScale0 >= 6.0) {
        vec2 f = fract(sp0 + uOrig0); vec2 dist = min(f, 1.0 - f) * uScale0;
        if (min(dist.x, dist.y) < 0.5) {
          float l = dot(col, vec3(0.299, 0.587, 0.114));
          col = mix(col, vec3(l > 0.5 ? 0.0 : 1.0), 0.30);
        }
      }
    }
  } else {
    vec2 sp1 = uCenter * uDims1 + d / uScale1 - uOff1;
    bool in1 = inside(sp1, uDims1);
    if (in0 && in1) {
      setClamp(uOrig0 * uK0, uDims0 * uK0);
      vec3 a = samp(uTex0, (sp0 + uOrig0) * uK0, uTexSz0, uScale0 / uK0);
      setClamp(uOrig1 * uK1, uDims1 * uK1);
      vec3 b = samp(uTex1, (sp1 + uOrig1) * uK1, uTexSz1, uScale1 / uK1);
      if (uChannel > 0) { a = channelView(a); b = channelView(b); }
      vec3 dd = abs(a - b);
      float m = max(dd.r, max(dd.g, dd.b));
      if (uStyle == 0) col = heat(m * uGain);
      else if (uStyle == 1) col = vec3(clamp(m * uGain, 0.0, 1.0));
      else if (uStyle == 2) {
        float sg = (dot(a, vec3(0.299,0.587,0.114)) - dot(b, vec3(0.299,0.587,0.114))) * uGain;
        col = vec3(clamp(sg, 0.0, 1.0), 0.0, clamp(-sg, 0.0, 1.0));
        col = col * 0.9 + vec3(0.04);
      } else {
        col = (m * 255.0 >= uThresh) ? mix(a * 0.35, vec3(1.0, 0.18, 0.30), 0.85) : a * 0.35;
      }
    }
  }
  oColor = vec4(col, 1.0);
}
"""


@dataclass
class Cell:
    rect: tuple                      # x, y, w, h (device px, origin top-left)
    kind: str                        # video | empty | wipe | diff
    slots: list = field(default_factory=list)
    a: int = -1
    b: int = -1
    regions: list = field(default_factory=list)   # wipe: [(slot, f0, f1)] fractions along the wipe direction


def make_surface_format():
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setSwapInterval(1)
    return fmt


class GLCanvas(QOpenGLWidget):
    viewChanged = Signal()
    hoverChanged = Signal()
    filesDropped = Signal(list, int)      # paths, target slot (-1 = any)
    openRequested = Signal(int)
    framePresented = Signal()
    roiChanged = Signal()
    contextRequested = Signal(object)        # global QPoint – right-click menu
    dropTargetChanged = Signal()             # files are dragged over a pane (drop_target), or no longer

    def __init__(self, slots, parent=None):
        super().__init__(parent)
        self.slots = slots
        self.layout_mode = "side"
        self.filter = 0
        self.grid = True
        self.zoom = 1.0
        self.cx = 0.5
        self.cy = 0.5
        self.single = 0
        self.ref = 0
        self.wipe = []
        self.wipe_orient = "v"
        self.diff_style = 0
        self.diff_gain = 8.0
        self.diff_thresh = 4.0
        self.pixel_info = True
        self.bg = BG
        self.channel = 0
        self.enhance = 0
        self.enh_gain = 4.0
        self.loupe = False
        self.loupe_mag = 6.0          # device pixels per video pixel inside the loupe
        self.loupe_size = 260         # logical pixels
        self.roi = None               # (u0, v0, u1, v1) normalised over the active picture
        self.hover = None
        self.playing = False          # set by the window: pixel read-back is throttled harder during playback
        self.cal_store = None         # (get(gpu_id) -> bool | None, set(gpu_id, flip_y)) – remembered orientation
        self.gl_id = ""
        self.vram_budget = 512 * 2 ** 20
        self._drag = None
        self.drop_target = None       # (rect in device px, words) while files are dragged over the picture
        self._click_slot = None
        self._moved = False
        self.gl_ok = False
        self.gl_error = ""            # short reason when the graphics could not be set up (shown on the canvas)
        self._cal = None              # orientation probe slot while it runs
        self._cal_timer = None
        self._prog = None
        self._loc = {}
        self._tmp = {}
        self._tmp_fmt = GL_RGBA16
        self._hover_pos = None
        self._hover_timer = QTimer(self)
        self._hover_timer.setSingleShot(True)
        self._hover_timer.setInterval(33)        # pixel read-back at most ~30× per second
        self._hover_timer.timeout.connect(self._read_hover_pixels)
        self.setMouseTracking(True)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setCursor(Qt.CrossCursor)
        for s in self.slots:
            s.frameReady.connect(self.update)

    # ------------------------------------------------------------ GL setup
    def initializeGL(self):
        try:
            self._setup_gl()
        except Exception as e:  # noqa: BLE001
            # basic or old graphics driver, Remote Desktop, virtual machine: no OpenGL 3.3, the shader does not
            # compile or mpv cannot render. Say so on the canvas (overlay) instead of leaving it blank.
            self.gl_ok = False
            ctx = self.context()
            fmt = ctx.format() if ctx is not None and ctx.isValid() else None
            log.exception("graphics setup failed (OpenGL context %s)",
                          f"{fmt.majorVersion()}.{fmt.minorVersion()}" if fmt is not None else "unknown")
            msg = e.args[0] if e.args else ""
            if isinstance(msg, bytes):
                msg = msg.decode("utf-8", "replace")
            msg = str(msg).strip()
            self.gl_error = (msg.splitlines()[0] if msg else type(e).__name__)[:200]
            for s in self.slots:
                try:
                    s.free_gl()          # mpv render contexts must be freed before their players are closed
                except Exception:  # noqa: BLE001
                    log.debug("slot GL cleanup after failed setup failed", exc_info=True)
            self.viewChanged.emit()      # the overlay repaints with the explanation
            return
        try:
            self._start_calibration()
        except Exception:  # noqa: BLE001
            log.exception("orientation probe could not start")

    def _setup_gl(self):
        def sh(kind, src):
            s = GL.glCreateShader(kind)
            GL.glShaderSource(s, src)
            GL.glCompileShader(s)
            if not GL.glGetShaderiv(s, GL.GL_COMPILE_STATUS):
                raise RuntimeError(GL.glGetShaderInfoLog(s))
            return s

        self._prog = GL.glCreateProgram()
        GL.glAttachShader(self._prog, sh(GL.GL_VERTEX_SHADER, VERT))
        GL.glAttachShader(self._prog, sh(GL.GL_FRAGMENT_SHADER, FRAG))
        GL.glLinkProgram(self._prog)
        if not GL.glGetProgramiv(self._prog, GL.GL_LINK_STATUS):
            raise RuntimeError(GL.glGetProgramInfoLog(self._prog))
        self._vao = GL.glGenVertexArrays(1)
        names = ("uTex0 uTex1 uCell uDims0 uDims1 uOrig0 uOrig1 uTexSz0 uTexSz1 uScale0 uScale1 uK0 uK1 uOff0 uOff1 "
                 "uCenter uMode uFilter uGrid uDecimate uGain uStyle uThresh uBg uChannel uEnhance uEnhGain "
                 "uClipN uClip0 uClip1").split()
        self._loc = {n: GL.glGetUniformLocation(self._prog, n) for n in names}
        for s in self.slots:
            s.init_gl()
        self.gl_id = f"{GL.glGetString(GL.GL_RENDERER)!r}|{GL.glGetString(GL.GL_VERSION)!r}"
        self.vram_budget = self._vram_budget()
        self.gl_ok = True
        self.gl_error = ""
        log.info("GL: %s | %s", GL.glGetString(GL.GL_RENDERER), GL.glGetString(GL.GL_VERSION))

    @staticmethod
    def _vram_budget():
        """Bytes of video memory the frame cache may use: a quarter of the card's own memory (at most 3 GB);
        512 MB when the driver does not say (integrated graphics share the system memory)."""
        def first_int(v):
            # PyOpenGL hands back a plain int, a NumPy scalar or a small array depending on the call and version;
            # int() of an array is an error in newer NumPy, which silently cost the cache its real budget
            return int(np.asarray(v).reshape(-1)[0])
        total_kb = 0
        try:
            exts = {GL.glGetStringi(GL.GL_EXTENSIONS, i).decode()
                    for i in range(first_int(GL.glGetIntegerv(GL.GL_NUM_EXTENSIONS)))}
            if "GL_NVX_gpu_memory_info" in exts:
                total_kb = first_int(GL.glGetIntegerv(0x9047))     # dedicated video memory, KB
            elif "GL_ATI_meminfo" in exts:
                total_kb = first_int(GL.glGetIntegerv(0x87FC))     # free texture memory, KB
        except Exception:  # noqa: BLE001
            log.warning("video memory could not be read – the frame cache keeps to 512 MB", exc_info=True)
        if total_kb <= 0:
            return 512 * 2 ** 20
        return int(min(3 * 2 ** 30, total_kb * 1024 * 0.25))

    # ------------------------------------------------------------ orientation probe
    def _start_calibration(self):
        """Render a white-over-black probe image through mpv to learn which way up its FBO output is."""
        if Slot.calibrated:
            return
        known = self.cal_store[0](self.gl_id) if self.cal_store else None
        if known is not None:              # measured before on this graphics card / driver
            Slot.flip_y = bool(known)
            Slot.calibrated = True
            log.info("orientation known for this GPU (flip_y=%s)", Slot.flip_y)
            return
        try:
            # tiny YUV4MPEG video: top half white, bottom half black (goes through the same path as real videos)
            y = bytes([235] * 128 + [16] * 128)
            frame = b"FRAME\n" + y + bytes([128] * 128)
            path = os.path.join(data_dir(), "orientation_probe.y4m")
            with open(path, "wb") as f:
                f.write(b"YUV4MPEG2 W16 H16 F25:1 Ip A1:1 C420jpeg\n" + frame * 3)
            self._cal = Slot(98, hwdec="no")
            self._cal.init_gl()
            self._cal.open(path)
            self._cal_n = 0
            self._cal_timer = QTimer(self)
            self._cal_timer.setInterval(80)
            self._cal_timer.timeout.connect(self._cal_step)
            self._cal_timer.start()
        except Exception:  # noqa: BLE001
            log.exception("orientation probe could not start")

    def _stop_calibration(self):
        """Stop the orientation probe and free its GL side (GL context must be current). Returns the probe slot
        so the caller can shut its player down after doneCurrent(), or None if no probe was running."""
        c, self._cal = self._cal, None
        if self._cal_timer is not None:
            self._cal_timer.stop()
        if c is None:
            return None
        try:
            c.free_gl()
        except Exception:  # noqa: BLE001
            log.debug("orientation probe GL cleanup failed", exc_info=True)
        return c

    def _cal_step(self):
        c = self._cal
        if c is None:
            return
        self._cal_n += 1
        done = False
        self.makeCurrent()
        try:
            c.refresh_props()
            if c.dims:
                c.render_if_needed()
            if c.has_frame:
                r0 = self.read_texel_of(c, 8, 0)
                r1 = self.read_texel_of(c, 8, 15)
                if r0 is not None and r1 is not None and abs(r0[0] - r1[0]) > 40000:
                    top_is_white = r0[0] > r1[0]
                    Slot.calibrated = True
                    if self.cal_store:
                        self.cal_store[1](self.gl_id, Slot.flip_y if top_is_white else not Slot.flip_y)
                    if not top_is_white:
                        Slot.flip_y = not Slot.flip_y
                        log.warning("Orientation auto-corrected (flip_y -> %s)", Slot.flip_y)
                        for s in self.slots:
                            s.dirty = True
                    done = True
            if self._cal_n > 75:
                log.warning("orientation probe timed out")
                done = True
        except Exception:  # noqa: BLE001
            # stop instead of failing again every 80 ms; the default orientation stays
            log.exception("orientation probe failed; keeping the default orientation")
            done = True
        finally:
            if done:
                c = self._stop_calibration()
            self.doneCurrent()
        if done and c is not None:
            c.shutdown()
            self.update()

    def read_texel_of(self, s, x, y):
        eight = s.fmt_internal == GL.GL_RGBA8
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, s.fbo)
        GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 1)
        data = GL.glReadPixels(x, y, 1, 1, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE if eight else GL.GL_UNSIGNED_SHORT)
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, 0)
        dt = np.uint8 if eight else np.uint16
        d = np.frombuffer(data, dtype=dt) if isinstance(data, (bytes, bytearray)) else np.asarray(data).reshape(-1)
        v = [int(i) for i in d[:3]]
        return tuple(i * 257 for i in v) if eight else tuple(v)

    def cleanup(self):
        if not self.gl_ok:
            return
        self.makeCurrent()
        cal = self._stop_calibration()            # orientation probe still running at exit
        for s in self.slots:
            s.free_gl()
        self._free_tmp()
        self.doneCurrent()
        if cal is not None:
            cal.shutdown()
        self.gl_ok = False

    def _free_tmp(self, larger_than=0):
        """Free the capture targets (only those with more than `larger_than` pixels). Needs the GL context."""
        for key in [k for k in self._tmp if k[0] * k[1] > larger_than]:
            fbo, tex = self._tmp.pop(key)
            try:
                GL.glDeleteFramebuffers(1, [fbo])
                GL.glDeleteTextures([tex])
            except Exception:  # noqa: BLE001
                log.debug("tmp target cleanup failed", exc_info=True)

    # ------------------------------------------------------------ geometry
    def dpr(self):
        return self.devicePixelRatioF()

    def size_px(self):
        d = self.dpr()
        return max(1, int(round(self.width() * d))), max(1, int(round(self.height() * d)))

    def active(self):
        return [i for i, s in enumerate(self.slots) if s.has_media]

    def first_free(self):
        for i, s in enumerate(self.slots):
            if not s.has_media:
                return i
        return None

    def ref_slot(self):
        act = self.active()
        return self.ref if self.ref in act else (act[0] if act else 0)

    def single_slot(self):
        act = self.active()
        return self.single if self.single in act else (act[0] if act else 0)

    def effective_layout(self):
        act = self.active()
        m = self.layout_mode
        if m in ("wipe", "diff") and len(act) < 2:
            return "side"
        if m == "single" and not act:
            return "side"
        return m

    def compute_cells(self, W, H):
        act = self.active()
        mode = self.effective_layout()
        gap = 2
        cells = []
        if mode in ("side", "stack"):
            ff = self.first_free()
            vis = [i for i in range(len(self.slots)) if self.slots[i].has_media or i == ff]
            if not act:
                vis = [0]
            total = W if mode == "side" else H
            # with videos open, the free slot is only a slim "+" strip – the videos get the room
            strip = int(round((EMPTY_STRIP_SIDE if mode == "side" else EMPTY_STRIP_STACK) * self.dpr()))
            sizes = {}
            has_free = any(not self.slots[i].has_media for i in vis)
            if act and has_free and len(vis) > 1:          # (all three open: no strip, equal shares)
                n_vid = len(vis) - 1
                each = (total - strip - gap * (len(vis) - 1)) // n_vid
                sizes = {i: (strip if not self.slots[i].has_media else each) for i in vis}
            else:
                each = (total - gap * (len(vis) - 1)) // len(vis)
                sizes = {i: each for i in vis}
            pos = 0
            for k, i in enumerate(vis):
                kind = "video" if self.slots[i].has_media else "empty"
                size = sizes[i] if k < len(vis) - 1 else total - pos
                rect = (pos, 0, size, H) if mode == "side" else (0, pos, W, size)
                cells.append(Cell(rect, kind, [i]))
                pos += size + gap
        elif mode == "single":
            cells.append(Cell((0, 0, W, H), "video", [self.single_slot()]))
        elif mode == "wipe":
            if len(self.wipe) != len(act) - 1:
                self.wipe = [(k + 1) / len(act) for k in range(len(act) - 1)]
            edges = [0.0] + list(self.wipe) + [1.0]
            regions = [(act[k], edges[k], edges[k + 1]) for k in range(len(act))]
            cells.append(Cell((0, 0, W, H), "wipe", list(act), regions=regions))
        elif mode == "diff":
            ref = self.ref_slot()
            others = [i for i in act if i != ref]
            n = len(others)
            for k, i in enumerate(others):
                w = (W - gap * (n - 1)) // n
                rect = (k * (w + gap), 0, w if k < n - 1 else W - k * (w + gap), H)
                cells.append(Cell(rect, "diff", [ref, i], a=ref, b=i))
        return cells

    # ---- wipe helpers (positions are fractions along the wipe direction)
    def wipe_coord(self, cell, x, y):
        rx, ry, rw, rh = cell.rect
        x, y = x - rx, y - ry
        if self.wipe_orient == "h":
            return y / max(1, rh)
        if self.wipe_orient == "d":
            return (x + y) / max(1, rw + rh)
        return x / max(1, rw)

    def wipe_planes(self, cell, f0, f1):
        """Half-planes (cell coordinates) that keep the band f0 <= coord < f1."""
        _rx, _ry, rw, rh = cell.rect
        planes = []
        if self.wipe_orient == "h":
            if f0 > 0:
                planes.append((0.0, 1.0, -f0 * rh))
            if f1 < 1:
                planes.append((0.0, -1.0, f1 * rh))
        elif self.wipe_orient == "d":
            L = rw + rh
            if f0 > 0:
                planes.append((1.0, 1.0, -f0 * L))
            if f1 < 1:
                planes.append((-1.0, -1.0, f1 * L))
        else:
            if f0 > 0:
                planes.append((1.0, 0.0, -f0 * rw))
            if f1 < 1:
                planes.append((-1.0, 0.0, f1 * rw))
        return planes

    def wipe_line(self, cell, f):
        """End points (device px) of a divider line, clipped to the cell."""
        rx, ry, rw, rh = cell.rect
        if self.wipe_orient == "h":
            return (rx, ry + f * rh), (rx + rw, ry + f * rh)
        if self.wipe_orient == "d":
            c = f * (rw + rh)            # x + y = c inside the cell
            pts = []
            for x in (0.0, rw):
                yy = c - x
                if 0 <= yy <= rh:
                    pts.append((rx + x, ry + yy))
            for yy in (0.0, rh):
                x = c - yy
                if 0 <= x <= rw:
                    pts.append((rx + x, ry + yy))
            pts = sorted(set(pts))
            if len(pts) >= 2:
                return pts[0], pts[-1]
            return (rx, ry), (rx, ry)
        return (rx + f * rw, ry), (rx + f * rw, ry + rh)

    def slot_geom(self, rect, slot_idx):
        """(dw, dh, fit, scale) for a slot inside a cell rect – dw/dh are the active (bar-free) picture size."""
        dims = self.slots[slot_idx].active_dims
        if not dims:
            return None
        dw, dh = dims
        # a cell squeezed to nothing (three videos side by side in a very narrow picture area) still gets a
        # picture of at least one pixel: the mouse maths divides by this scale
        fit = min(max(1, rect[2]) / dw, max(1, rect[3]) / dh)
        return dw, dh, fit, fit * self.zoom

    def primary_slot(self, cell, pos=None):
        if cell.kind == "wipe":
            if pos is not None:
                g = self.wipe_coord(cell, pos[0], pos[1])
                for s, f0, f1 in cell.regions:
                    if f0 <= g < f1:
                        return s
                return cell.regions[-1][0]
            return cell.regions[0][0]
        if cell.kind == "diff":
            return cell.a
        return cell.slots[0]

    def cell_at(self, x, y, cells=None):
        W, H = self.size_px()
        cells = cells or self.compute_cells(W, H)
        for c in cells:
            rx, ry, rw, rh = c.rect
            if rx <= x < rx + rw and ry <= y < ry + rh:
                return c
        return cells[0] if cells else None

    def to_screen(self, cell, slot_idx, ux, uy):
        """Offset-free normalised position -> screen position (device px) for a slot in a cell."""
        g = self.slot_geom(cell.rect, slot_idx)
        if not g:
            return None
        dw, dh, _fit, s = g
        rx, ry, rw, rh = cell.rect
        return (rx + rw / 2 + (ux - self.cx) * dw * s, ry + rh / 2 + (uy - self.cy) * dh * s)

    def from_screen(self, cell, slot_idx, x, y):
        g = self.slot_geom(cell.rect, slot_idx)
        if not g:
            return None
        dw, dh, _fit, s = g
        rx, ry, rw, rh = cell.rect
        return (self.cx + (x - rx - rw / 2) / (s * dw), self.cy + (y - ry - rh / 2) / (s * dh))

    def texel_at(self, slot_idx, u):
        """Texture texel (x, y) of a slot at normalised position u (honours crop and pixel shift)."""
        s = self.slots[slot_idx]
        if not s.active_dims:
            return None
        aw, ah = s.active_dims
        ox, oy = s.active_origin
        ix = int(math.floor(u[0] * aw - s.offset_px[0]))
        iy = int(math.floor(u[1] * ah - s.offset_px[1]))
        inside = 0 <= ix < aw and 0 <= iy < ah
        return ix + ox, iy + oy, inside

    # ------------------------------------------------------------ view ops
    def _changed(self):
        self.update()
        self.viewChanged.emit()

    def set_layout(self, mode):
        self.layout_mode = mode
        self.hover = None
        self._changed()

    def fit(self):
        self.zoom, self.cx, self.cy = 1.0, 0.5, 0.5
        self._changed()

    def _zoom_limits(self, cell):
        sl = self.primary_slot(cell)
        g = self.slot_geom(cell.rect, sl)
        if not g:
            return 0.1, 100.0
        return 0.1, max(2.0, 64.0 / g[2])

    def _view_cell(self, pos, cells):
        cell = None
        if pos is not None:
            cell = self.cell_at(pos[0], pos[1], cells)
        if cell is None or cell.kind == "empty":
            cell = next((c for c in cells if c.kind != "empty"), None)
            pos = None
        return cell, pos

    def zoom_at(self, factor, pos=None):
        cells = self.compute_cells(*self.size_px())
        if not cells:
            return
        cell, pos = self._view_cell(pos, cells)
        if cell is None:
            return
        rx, ry, rw, rh = cell.rect
        if pos is None:
            pos = (rx + rw / 2, ry + rh / 2)
        sl = self.primary_slot(cell, pos)
        u = self.from_screen(cell, sl, pos[0], pos[1])
        lo, hi = self._zoom_limits(cell)
        self.zoom = clamp(self.zoom * factor, lo, hi)
        g = self.slot_geom(cell.rect, sl)
        if u and g:
            dw, dh, _f, s = g
            self.cx = clamp(u[0] - (pos[0] - rx - rw / 2) / (s * dw), 0.0, 1.0)
            self.cy = clamp(u[1] - (pos[1] - ry - rh / 2) / (s * dh), 0.0, 1.0)
        self._changed()

    def actual_pixels(self, pos=None):
        """Zoom so the primary slot is shown 1:1 (one video pixel = one screen pixel)."""
        cells = self.compute_cells(*self.size_px())
        cell, pos = self._view_cell(pos, cells)
        if cell is None:
            return
        rx, ry, rw, rh = cell.rect
        if pos is None:
            pos = (rx + rw / 2, ry + rh / 2)
        sl = self.primary_slot(cell, pos)
        g = self.slot_geom(cell.rect, sl)
        if not g:
            return
        u = self.from_screen(cell, sl, pos[0], pos[1])
        dw, dh, fit, _s = g
        self.zoom = clamp(1.0 / fit, *self._zoom_limits(cell))
        # keep the point under the cursor fixed, then snap to the pixel grid for a crisp 1:1
        self.cx = clamp(u[0] - (pos[0] - rx - rw / 2) / dw, 0.0, 1.0)
        self.cy = clamp(u[1] - (pos[1] - ry - rh / 2) / dh, 0.0, 1.0)
        self.cx = (round(self.cx * dw - rw / 2) + rw / 2) / dw
        self.cy = (round(self.cy * dh - rh / 2) + rh / 2) / dh
        self._changed()

    def is_actual(self):
        cells = self.compute_cells(*self.size_px())
        cell = next((c for c in cells if c.kind != "empty"), None)
        if not cell:
            return False
        g = self.slot_geom(cell.rect, self.primary_slot(cell))
        return bool(g) and abs(g[3] - 1.0) < 1e-3

    def nudge_zoom(self, factor):
        self.zoom_at(factor, None)

    def set_view(self, zoom, cx, cy):
        self.zoom, self.cx, self.cy = float(zoom), float(cx), float(cy)
        self._changed()

    # ------------------------------------------------------------ loupe
    def loupe_rects(self, cells=None):
        """[(cell, slot_or_None, rect)] – rect in device px, the loupe square in every pane."""
        hv = self.hover
        if not (self.loupe and hv and hv.get("u")):
            return []
        W, H = self.size_px()
        cells = cells or self.compute_cells(W, H)
        L = int(self.loupe_size * self.dpr())
        out = []
        for cell in cells:
            if cell.kind == "empty":
                continue
            sl = self.primary_slot(cell, hv["pos"]) if cell.kind == "wipe" else self.primary_slot(cell)
            sc = self.to_screen(cell, sl, *hv["u"])
            if not sc:
                continue
            rx, ry, rw, rh = cell.rect
            if not (rx <= sc[0] < rx + rw and ry <= sc[1] < ry + rh):
                continue
            size = min(L, rw - 8, rh - 8)
            if size < 40:
                continue
            x = int(clamp(sc[0] - size / 2, rx + 4, rx + rw - size - 4))
            y = int(clamp(sc[1] - size / 2, ry + 4, ry + rh - size - 4))
            out.append((cell, sl, (x, y, size, size)))
        return out

    # ------------------------------------------------------------ drawing
    def _render_slots(self):
        changed = False
        for s in self.slots:
            if s.render_if_needed():
                changed = True
        return changed

    def _uniforms(self, mode, sa, sb, rect, zoom, center, filt, grid, decimate, offsets=None, planes=(),
                  enhance=None, channel=None, use_crop=True):
        L = self._loc
        rx, ry, rw, rh = rect
        GL.glUniform4f(L["uCell"], rx, self._target_h - ry, rw, rh)
        for k, s in enumerate((sa, sb or sa)):
            dw, dh = s.active_dims if use_crop else s.dims
            ox, oy = s.active_origin if use_crop else (0, 0)
            fit = min(rw / dw, rh / dh)
            GL.glUniform2f(L[f"uDims{k}"], dw, dh)
            GL.glUniform2f(L[f"uOrig{k}"], ox, oy)
            vs = s.view_size
            GL.glUniform2f(L[f"uTexSz{k}"], *vs)
            GL.glUniform1f(L[f"uScale{k}"], fit * zoom)
            GL.glUniform1f(L[f"uK{k}"], vs[0] / s.dims[0] if s.dims and s.dims[0] else 1.0)
            off = s.offset_px if offsets is None else offsets[k]
            GL.glUniform2f(L[f"uOff{k}"], *off)
        GL.glUniform2f(L["uCenter"], *center)
        GL.glUniform1i(L["uMode"], mode)
        GL.glUniform1i(L["uFilter"], filt)
        GL.glUniform1i(L["uGrid"], 1 if grid else 0)
        GL.glUniform1i(L["uDecimate"], 1 if decimate else 0)
        GL.glUniform1f(L["uGain"], self.diff_gain)
        GL.glUniform1i(L["uStyle"], self.diff_style)
        GL.glUniform1f(L["uThresh"], self.diff_thresh)
        GL.glUniform3f(L["uBg"], *self.bg)
        GL.glUniform1i(L["uChannel"], self.channel if channel is None else channel)
        GL.glUniform1i(L["uEnhance"], (self.enhance if enhance is None else enhance) if mode == 0 else 0)
        GL.glUniform1f(L["uEnhGain"], self.enh_gain)
        GL.glUniform1i(L["uClipN"], len(planes))
        GL.glUniform3f(L["uClip0"], *(planes[0] if len(planes) > 0 else (0, 0, 0)))
        GL.glUniform3f(L["uClip1"], *(planes[1] if len(planes) > 1 else (0, 0, 0)))

    def _draw(self, rect, mode, sa, sb=None, scissor=None, zoom=None, center=None, filt=None, grid=None,
              decimate=False, offsets=None, planes=(), plane_rect=None, enhance=None, channel=None, use_crop=True):
        rx, ry, rw, rh = rect
        H = self._target_h
        GL.glViewport(rx, H - (ry + rh), rw, rh)
        if scissor:
            sx, sy, sw, sh = scissor
            GL.glEnable(GL.GL_SCISSOR_TEST)
            GL.glScissor(sx, H - (sy + sh), max(0, sw), max(0, sh))
        else:
            GL.glDisable(GL.GL_SCISSOR_TEST)
        z = self.zoom if zoom is None else zoom
        if not decimate:                   # mipmaps are only needed when a picture is shown below 100 %
            for k, s in enumerate((sa, sb) if sb else (sa,)):
                dw, dh = s.active_dims if use_crop else s.dims
                kk = s.view_size[0] / s.dims[0] if s.dims and s.dims[0] else 1.0
                if min(rw / dw, rh / dh) * z < kk * 0.999:
                    s.ensure_mips()
        # clip planes are given in the coordinates of plane_rect (the wipe cell); convert to this rect
        if planes and plane_rect is not None and plane_rect != rect:
            dx, dy = rx - plane_rect[0], ry - plane_rect[1]
            planes = [(a, b, c + a * dx + b * dy) for a, b, c in planes]
        self._uniforms(mode, sa, sb, rect, z, (self.cx, self.cy) if center is None else center,
                       self.filter if filt is None else filt, self.grid if grid is None else grid, decimate,
                       offsets, planes, enhance, channel, use_crop)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, sa.view_tex)
        GL.glActiveTexture(GL.GL_TEXTURE1)
        GL.glBindTexture(GL.GL_TEXTURE_2D, (sb or sa).view_tex)
        GL.glActiveTexture(GL.GL_TEXTURE0)
        GL.glDrawArrays(GL.GL_TRIANGLES, 0, 3)

    def _begin_pass(self):
        GL.glDisable(GL.GL_BLEND)
        GL.glDisable(GL.GL_DEPTH_TEST)
        GL.glDisable(GL.GL_CULL_FACE)
        GL.glUseProgram(self._prog)
        GL.glUniform1i(self._loc["uTex0"], 0)
        GL.glUniform1i(self._loc["uTex1"], 1)
        GL.glBindVertexArray(self._vao)

    def _ready(self, s):
        return s.has_frame and s.dims and s.tex_size[0] > 0

    def paintGL(self):
        if not self.gl_ok:
            return
        W, H = self.size_px()
        new_frame = self._render_slots()
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
        self._target_h = H
        GL.glViewport(0, 0, W, H)
        GL.glDisable(GL.GL_SCISSOR_TEST)
        GL.glClearColor(self.bg[0], self.bg[1], self.bg[2], 1.0)
        GL.glClear(GL.GL_COLOR_BUFFER_BIT)
        self._begin_pass()
        cells = self.compute_cells(W, H)
        for c in cells:
            if c.kind == "video":
                s = self.slots[c.slots[0]]
                if self._ready(s):
                    self._draw(c.rect, 0, s)
            elif c.kind == "wipe":
                for sl, f0, f1 in c.regions:
                    s = self.slots[sl]
                    if self._ready(s):
                        self._draw(c.rect, 0, s, planes=self.wipe_planes(c, f0, f1), plane_rect=c.rect)
            elif c.kind == "diff":
                a, b = self.slots[c.a], self.slots[c.b]
                if self._ready(a) and self._ready(b):
                    self._draw(c.rect, 1, a, b)
        # magnifier loupe: the area under the cursor, enlarged, in every pane
        for c, sl, r in self.loupe_rects(cells):
            u = self.hover["u"]
            s = self.slots[sl]
            if c.kind == "diff":
                a, b = self.slots[c.a], self.slots[c.b]
                if not (self._ready(a) and self._ready(b)):
                    continue
                fit = min(r[2] / a.active_dims[0], r[3] / a.active_dims[1])
                self._draw(r, 1, a, b, scissor=r, zoom=self.loupe_mag / fit, center=u)
            elif self._ready(s):
                fit = min(r[2] / s.active_dims[0], r[3] / s.active_dims[1])
                self._draw(r, 0, s, scissor=r, zoom=self.loupe_mag / fit, center=u, grid=self.grid)
        GL.glDisable(GL.GL_SCISSOR_TEST)
        GL.glBindVertexArray(0)
        GL.glUseProgram(0)
        GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
        GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
        if new_frame:
            self.framePresented.emit()

    # ------------------------------------------------------------ capture / probing pixels
    def _tmp_target(self, w, h):
        """(fbo, texture) of a capture target, or None when the graphics card gives no usable one."""
        key = (w, h)
        if key in self._tmp:
            return self._tmp[key]
        if len(self._tmp) > 6:
            self._free_tmp()
        tex = GL.glGenTextures(1)
        fbo = GL.glGenFramebuffers(1)
        fmt = self._tmp_fmt
        for internal, typ in ((GL_RGBA16, GL.GL_UNSIGNED_SHORT), (GL.GL_RGBA8, GL.GL_UNSIGNED_BYTE)):
            if fmt == GL.GL_RGBA8 and internal == GL_RGBA16:
                continue
            GL.glBindTexture(GL.GL_TEXTURE_2D, tex)
            GL.glTexImage2D(GL.GL_TEXTURE_2D, 0, internal, w, h, 0, GL.GL_RGBA, typ, None)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MIN_FILTER, GL.GL_NEAREST)
            GL.glTexParameteri(GL.GL_TEXTURE_2D, GL.GL_TEXTURE_MAG_FILTER, GL.GL_NEAREST)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
            GL.glFramebufferTexture2D(GL.GL_FRAMEBUFFER, GL.GL_COLOR_ATTACHMENT0, GL.GL_TEXTURE_2D, tex, 0)
            if GL.glCheckFramebufferStatus(GL.GL_FRAMEBUFFER) == GL.GL_FRAMEBUFFER_COMPLETE:
                self._tmp_fmt = internal
                break
            log.warning("capture target 0x%x not renderable%s", internal,
                        ", falling back to 8-bit" if internal == GL_RGBA16 else "")
        else:
            log.warning("no capture target of %d x %d", w, h)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, 0)
            GL.glBindTexture(GL.GL_TEXTURE_2D, 0)
            GL.glDeleteFramebuffers(1, [fbo])
            GL.glDeleteTextures([tex])
            return None
        self._tmp[key] = (fbo, tex)
        return fbo, tex

    def _read_rgba16(self, w, h):
        """Read the bound framebuffer as an (h, w, 4) uint16 array, top row first."""
        GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 1)
        if self._tmp_fmt == GL.GL_RGBA8:
            data = GL.glReadPixels(0, 0, w, h, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)
            arr = np.frombuffer(data, dtype=np.uint8) if isinstance(data, (bytes, bytearray)) else \
                np.asarray(data, dtype=np.uint8)
            arr = arr.reshape(h, w, 4).astype(np.uint16) * 257
        else:
            data = GL.glReadPixels(0, 0, w, h, GL.GL_RGBA, GL.GL_UNSIGNED_SHORT)
            arr = np.frombuffer(data, dtype=np.uint16) if isinstance(data, (bytes, bytearray)) else \
                np.ascontiguousarray(np.asarray(data, dtype=np.uint16)).reshape(-1)
            arr = arr.reshape(h, w, 4)
        return arr[::-1].copy()

    def capture(self, slot_ids, size=None, decimate=False, filt=2, align_to=None, use_crop=True, enhance=0,
                channel=0):
        """Render full frames to (h, w, 4) uint16 arrays (0..65535).

        size=(w,h) forces a common size, a {slot: (w, h)} dict one size per slot, else each slot's native
        (active) size.
        Nothing at all ({}) when the graphics card refuses a buffer for it: the caller says so.
        align_to=slot: apply each slot's pixel shift relative to that slot, so the frames line up like on screen.
        """
        sizes = size if isinstance(size, dict) else {i: size for i in slot_ids}
        out = {}
        if not self.gl_ok:
            return out
        # "Lighter playback" renders a zoomed-out playing video smaller than its real size. A capture that needs
        # more pixels than that (native-size frames, measurements) renders it at full size first and goes back to
        # the smaller size afterwards; small captures (the scopes while playing) keep the light render.
        reduced = []
        for i in slot_ids:
            s = self.slots[i]
            ad = s.active_dims if use_crop else s.dims
            sz = sizes.get(i)
            if s.render_scale < 0.999 and ad and (
                    sz is None or max(sz[0] / ad[0], sz[1] / ad[1]) > s.render_scale + 1e-6):
                reduced.append((s, s.render_scale))
        for s, _scale in reduced:
            s.render_scale = 1.0
            s.dirty = True
        self.makeCurrent()
        try:
            self._render_slots()
            self._begin_pass()
            ref = self.slots[align_to] if align_to is not None else None
            for i in slot_ids:
                s = self.slots[i]
                if not self._ready(s):
                    continue
                dims = s.active_dims if use_crop else s.dims
                w, h = sizes.get(i) or dims
                target = self._tmp_target(w, h)
                if target is None:
                    out = {}
                    break
                fbo, _tex = target
                GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, fbo)
                self._target_h = h
                GL.glClearColor(0, 0, 0, 1)
                GL.glDisable(GL.GL_SCISSOR_TEST)
                GL.glViewport(0, 0, w, h)
                GL.glClear(GL.GL_COLOR_BUFFER_BIT)
                off = (0.0, 0.0)
                if ref is not None and ref.active_dims and i != align_to:
                    rw_, rh_ = ref.active_dims
                    off = (s.offset_px[0] - ref.offset_px[0] * dims[0] / rw_,
                           s.offset_px[1] - ref.offset_px[1] * dims[1] / rh_)
                self._draw((0, 0, w, h), 0, s, zoom=1.0, center=(0.5, 0.5), filt=filt, grid=False,
                           decimate=decimate, offsets=[off, off], enhance=enhance, channel=channel,
                           use_crop=use_crop)
                out[i] = self._read_rgba16(w, h)
            GL.glBindVertexArray(0)
            GL.glUseProgram(0)
            GL.glBindFramebuffer(GL.GL_FRAMEBUFFER, self.defaultFramebufferObject())
            # full-size targets (saved frames, measurements: ~66 MB each at 4K) are rare: freed straight away;
            # the small ones the scopes use every 400 ms are kept
            self._free_tmp(larger_than=CAPTURE_KEEP_PX)
        finally:
            self.doneCurrent()
            for s, scale in reduced:
                s.render_scale = scale
                s.dirty = True
            if reduced:
                self.update()
        return out

    def read_texel(self, slot_idx, x, y):
        """Return (r,g,b) in 0..65535 for a texel of the slot's decoded frame, None outside it, or a short text
        when the exact value is not available right now (reduced-size playback)."""
        s = self.slots[slot_idx]
        if not (s.has_frame and s.dims and s.tex):
            return None
        w, h = s.dims
        if not (0 <= x < w and 0 <= y < h):
            return None
        if tuple(s.view_size) != tuple(s.dims):
            return "pause for exact values"
        GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, s.view_fbo)
        GL.glPixelStorei(GL.GL_PACK_ALIGNMENT, 1)
        if s.fmt_internal == GL.GL_RGBA8:
            d = GL.glReadPixels(x, y, 1, 1, GL.GL_RGBA, GL.GL_UNSIGNED_BYTE)
            v = list(d)[:3] if isinstance(d, (bytes, bytearray)) else list(np.asarray(d).reshape(-1)[:3])
            return tuple(int(c) * 257 for c in v)
        d = np.asarray(GL.glReadPixels(x, y, 1, 1, GL.GL_RGBA, GL.GL_UNSIGNED_SHORT)).reshape(-1)
        return int(d[0]), int(d[1]), int(d[2])

    def update_hover(self, pos):
        """Cursor moved: update the synced position now, read pixel values a moment later (throttled)."""
        W, H = self.size_px()
        cells = self.compute_cells(W, H)
        cell = self.cell_at(pos[0], pos[1], cells)
        if cell is None or cell.kind == "empty":
            self.hover = None
            self.hoverChanged.emit()
            if self.loupe:
                self.update()
            return
        sl = self.primary_slot(cell, pos)
        u = self.from_screen(cell, sl, pos[0], pos[1])
        old = self.hover or {}
        self.hover = {"cell": cells.index(cell), "pos": pos, "u": u, "px": old.get("px", {}), "slot": sl}
        self._hover_pos = pos
        if self.pixel_info and not self._hover_timer.isActive():
            self._hover_timer.setInterval(33)
            self._hover_timer.start()
        self.hoverChanged.emit()
        if self.loupe:
            self.update()

    def refresh_hover_pixels(self):
        """New frame on screen – re-read the values under a resting cursor."""
        if self.hover and self.pixel_info and not self._hover_timer.isActive():
            # every read-back stalls the GPU; while playing the values change too fast to read anyway
            self._hover_timer.setInterval(200 if self.playing else 33)
            self._hover_timer.start()

    def _read_hover_pixels(self):
        hv = self.hover
        if not (hv and hv.get("u") and self.pixel_info and self.gl_ok):
            return
        u = hv["u"]
        px = {}
        self.makeCurrent()
        try:
            for i in self.active():
                t = self.texel_at(i, u)
                if not t:
                    continue
                ix, iy, inside = t
                px[i] = (ix, iy, self.read_texel(i, ix, iy) if inside else None)
        finally:
            GL.glBindFramebuffer(GL.GL_READ_FRAMEBUFFER, 0)
            self.doneCurrent()
        hv["px"] = px
        self.hoverChanged.emit()

    # ------------------------------------------------------------ mouse / drop
    def _pos(self, ev):
        p = ev.position() * self.dpr()
        return (p.x(), p.y())

    def _divider_hit(self, pos):
        if self.effective_layout() != "wipe":
            return None
        cells = self.compute_cells(*self.size_px())
        if not cells:
            return None
        cell = cells[0]
        rx, ry, rw, rh = cell.rect
        tol = 12 * self.dpr()
        x, y = pos[0] - rx, pos[1] - ry
        for k, f in enumerate(self.wipe):
            if self.wipe_orient == "h":
                dist = abs(y - f * rh)
            elif self.wipe_orient == "d":
                dist = abs(x + y - f * (rw + rh)) / math.sqrt(2)
            else:
                dist = abs(x - f * rw)
            if dist <= tol:
                return k
        return None

    def wheelEvent(self, ev):
        steps = ev.angleDelta().y() / 120.0
        if steps == 0:
            return
        if self.loupe and ev.modifiers() & Qt.AltModifier:
            self.loupe_mag = clamp(self.loupe_mag * (1.25 ** steps), 1.0, 40.0)
            self.update()
            self.viewChanged.emit()
            ev.accept()
            return
        base = 1.04 if ev.modifiers() & Qt.ControlModifier else 1.2
        self.zoom_at(base ** steps, self._pos(ev))
        ev.accept()

    def mousePressEvent(self, ev):
        self.setFocus()
        pos = self._pos(ev)
        self._moved = False
        if ev.button() == Qt.RightButton:
            self.contextRequested.emit(ev.globalPosition().toPoint())
            return
        if ev.button() in (Qt.LeftButton, Qt.MiddleButton):
            k = self._divider_hit(pos)
            if k is not None and ev.button() == Qt.LeftButton:
                self._drag = ("wipe", k)
                return
            cell = self.cell_at(pos[0], pos[1])
            if cell is not None and cell.kind == "empty":
                self._click_slot = cell.slots[0]
                self._drag = None
                return
            if (cell is not None and ev.button() == Qt.LeftButton and ev.modifiers() & Qt.ShiftModifier
                    and util.PRO_TOOLS):         # measure regions belong to the hidden Pro tools
                sl = self.primary_slot(cell, pos)
                u = self.from_screen(cell, sl, *pos)
                if u:
                    self._drag = ("roi", cell, sl, u)
                    return
            if cell is not None:
                self._drag = ("pan", pos, cell)
                self.setCursor(Qt.ClosedHandCursor)

    def mouseMoveEvent(self, ev):
        pos = self._pos(ev)
        if self._drag and self._drag[0] == "wipe":
            cells = self.compute_cells(*self.size_px())
            k = self._drag[1]
            lo = (self.wipe[k - 1] if k > 0 else 0.0) + 0.02
            hi = (self.wipe[k + 1] if k + 1 < len(self.wipe) else 1.0) - 0.02
            self.wipe[k] = clamp(self.wipe_coord(cells[0], *pos), lo, hi)
            self._moved = True
            self._changed()
            return
        if self._drag and self._drag[0] == "roi":
            _t, cell, sl, u0 = self._drag
            u1 = self.from_screen(cell, sl, *pos)
            if u1:
                a = (clamp(min(u0[0], u1[0]), 0, 1), clamp(min(u0[1], u1[1]), 0, 1))
                b = (clamp(max(u0[0], u1[0]), 0, 1), clamp(max(u0[1], u1[1]), 0, 1))
                self.roi = (a[0], a[1], b[0], b[1])
                self._moved = True
                self._changed()
            self.update_hover(pos)
            return
        if self._drag and self._drag[0] == "pan":
            _t, last, cell = self._drag
            dx, dy = pos[0] - last[0], pos[1] - last[1]
            if abs(dx) + abs(dy) > 0:
                self._moved = True
                sl = self.primary_slot(cell, last)
                g = self.slot_geom(cell.rect, sl)
                if g:
                    dw, dh, _f, s = g
                    self.cx = clamp(self.cx - dx / (s * dw), 0.0, 1.0)
                    self.cy = clamp(self.cy - dy / (s * dh), 0.0, 1.0)
                self._drag = ("pan", pos, cell)
                self._changed()
            self.update_hover(pos)
            return
        k = self._divider_hit(pos)
        if k is not None:
            self.setCursor({"h": Qt.SizeVerCursor, "d": Qt.SizeBDiagCursor}.get(self.wipe_orient, Qt.SizeHorCursor))
        else:
            self.setCursor(Qt.CrossCursor)
        self.update_hover(pos)

    def mouseReleaseEvent(self, ev):
        if self._click_slot is not None and not self._moved:
            self.openRequested.emit(self._click_slot)
        if self._drag and self._drag[0] == "roi":
            r = self.roi
            if r is None or (r[2] - r[0]) < 0.004 or (r[3] - r[1]) < 0.004:
                self.roi = None
            self.roiChanged.emit()
            self._changed()
        self._click_slot = None
        self._drag = None
        self.setCursor(Qt.CrossCursor)

    def mouseDoubleClickEvent(self, ev):
        pos = self._pos(ev)
        if self._divider_hit(pos) is not None:
            return
        if self.is_actual():
            self.fit()
        else:
            self.actual_pixels(pos)

    def leaveEvent(self, ev):
        self.hover = None
        self.hoverChanged.emit()
        if self.loupe:
            self.update()

    def _drop_plan(self, ev):
        """(paths, target slot or -1, cell under the pointer) for files dragged or dropped at the event's position."""
        paths = [u.toLocalFile() for u in ev.mimeData().urls() if u.isLocalFile()]
        target, cell = -1, None
        if paths:
            p = ev.position() * self.dpr()
            cell = self.cell_at(p.x(), p.y())
            if len(paths) == 1 and cell is not None:
                target = cell.slots[0] if cell.kind in ("video", "empty") else (
                    self.primary_slot(cell, (p.x(), p.y())) if cell.kind == "wipe" else cell.b)
        return paths, target, cell

    def _set_drop_target(self, ev):
        """Outline the pane a drop would land in, with what it would do ("Drop to open as B" / "Drop to replace B").
        Several files open as A, B (and C): the whole picture is outlined."""
        paths, target, cell = self._drop_plan(ev)
        dt = None
        if paths:
            names = "ABC"
            if any(p.lower().endswith(".vcsession") for p in paths):      # (the window opens the session)
                dt = ((0, 0) + self.size_px(), "Drop to open the session")
            elif target >= 0 and cell is not None:
                verb = "replace" if self.slots[target].has_media else "open as"
                dt = (tuple(cell.rect), f"Drop to {verb} {names[target]}")
            else:
                n = min(3, len(paths))
                which = names[0] if n == 1 else ", ".join(names[:n - 1]) + " and " + names[n - 1]
                dt = ((0, 0) + self.size_px(), f"Drop to open as {which}")
        if dt != self.drop_target:
            self.drop_target = dt
            self.dropTargetChanged.emit()
        return bool(paths)

    def _clear_drop_target(self):
        if self.drop_target is not None:
            self.drop_target = None
            self.dropTargetChanged.emit()

    def dragEnterEvent(self, ev):
        if self._set_drop_target(ev):
            ev.acceptProposedAction()

    def dragMoveEvent(self, ev):
        if self._set_drop_target(ev):
            ev.acceptProposedAction()

    def dragLeaveEvent(self, ev):
        self._clear_drop_target()

    def dropEvent(self, ev):
        self._clear_drop_target()
        paths, target, _cell = self._drop_plan(ev)
        if not paths:
            return
        self.filesDropped.emit(paths[:3], target)
        ev.acceptProposedAction()
