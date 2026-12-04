"""Quiet screenshots of the installer's pages (Welcome, Folder, Installing, Finish).

Usage: .venv\\Scripts\\python.exe tools\\installer_look.py --out <folder>

Builds a preview installer (installer\\VidVsVid.nsi with /DPREVIEW: its install step only waits, so nothing on this
computer changes), runs it on a separate, invisible Windows desktop, clicks Next there and saves one PNG per page.
No window ever appears on Ali's screen or takes the keyboard."""
import argparse
import ctypes
import os
import subprocess
import sys
import tempfile
import threading
import time
from ctypes import wintypes as W

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

u32 = ctypes.WinDLL("user32", use_last_error=True)
g32 = ctypes.WinDLL("gdi32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)

u32.CreateDesktopW.restype = W.HANDLE
u32.CreateDesktopW.argtypes = [W.LPCWSTR, W.LPCWSTR, ctypes.c_void_p, W.DWORD, W.DWORD, ctypes.c_void_p]
u32.SetThreadDesktop.argtypes = [W.HANDLE]
u32.CloseDesktop.argtypes = [W.HANDLE]
ENUMPROC = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
u32.EnumDesktopWindows.argtypes = [W.HANDLE, ENUMPROC, W.LPARAM]
u32.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]
u32.GetWindowRect.argtypes = [W.HWND, ctypes.POINTER(W.RECT)]
u32.GetDC.argtypes = [W.HWND]
u32.GetDC.restype = W.HDC
u32.ReleaseDC.argtypes = [W.HWND, W.HDC]
u32.PrintWindow.argtypes = [W.HWND, W.HDC, W.UINT]
u32.GetDlgItem.argtypes = [W.HWND, ctypes.c_int]
u32.GetDlgItem.restype = W.HWND
u32.PostMessageW.argtypes = [W.HWND, W.UINT, W.WPARAM, W.LPARAM]
u32.IsWindowVisible.argtypes = [W.HWND]
u32.IsWindowEnabled.argtypes = [W.HWND]
u32.EnumChildWindows.argtypes = [W.HWND, ENUMPROC, W.LPARAM]
u32.GetClassNameW.argtypes = [W.HWND, W.LPWSTR, ctypes.c_int]
u32.GetDlgCtrlID.argtypes = [W.HWND]
g32.CreateCompatibleDC.argtypes = [W.HDC]
g32.CreateCompatibleDC.restype = W.HDC
g32.CreateCompatibleBitmap.argtypes = [W.HDC, ctypes.c_int, ctypes.c_int]
g32.CreateCompatibleBitmap.restype = W.HBITMAP
g32.SelectObject.argtypes = [W.HDC, W.HGDIOBJ]
g32.SelectObject.restype = W.HGDIOBJ
g32.DeleteObject.argtypes = [W.HGDIOBJ]
g32.DeleteDC.argtypes = [W.HDC]
g32.GetDIBits.argtypes = [W.HDC, W.HBITMAP, W.UINT, W.UINT, ctypes.c_void_p, ctypes.c_void_p, W.UINT]


class STARTUPINFO(ctypes.Structure):
    _fields_ = [("cb", W.DWORD), ("lpReserved", W.LPWSTR), ("lpDesktop", W.LPWSTR), ("lpTitle", W.LPWSTR),
                ("dwX", W.DWORD), ("dwY", W.DWORD), ("dwXSize", W.DWORD), ("dwYSize", W.DWORD),
                ("dwXCountChars", W.DWORD), ("dwYCountChars", W.DWORD), ("dwFillAttribute", W.DWORD),
                ("dwFlags", W.DWORD), ("wShowWindow", W.WORD), ("cbReserved2", W.WORD),
                ("lpReserved2", ctypes.c_void_p), ("hStdInput", W.HANDLE), ("hStdOutput", W.HANDLE),
                ("hStdError", W.HANDLE)]


class PROCESS_INFORMATION(ctypes.Structure):
    _fields_ = [("hProcess", W.HANDLE), ("hThread", W.HANDLE), ("dwProcessId", W.DWORD), ("dwThreadId", W.DWORD)]


k32.CreateProcessW.argtypes = [W.LPCWSTR, W.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, W.BOOL, W.DWORD,
                               ctypes.c_void_p, W.LPCWSTR, ctypes.POINTER(STARTUPINFO),
                               ctypes.POINTER(PROCESS_INFORMATION)]
k32.TerminateProcess.argtypes = [W.HANDLE, W.UINT]
k32.CloseHandle.argtypes = [W.HANDLE]


def build_preview(work):
    """Draw the pictures and compile the preview installer into <work>. Returns the exe path."""
    py = sys.executable
    subprocess.run([py, os.path.join(ROOT, "tools", "make_installer_art.py"), work], check=True,
                   stdout=subprocess.DEVNULL)
    icon = os.path.join(ROOT, "build", "VidVsVid.ico")
    if not os.path.exists(icon):
        subprocess.run([py, os.path.join(ROOT, "tools", "make_icon.py")], check=True, cwd=ROOT)
    from vidvsvid.util import APP_VERSION
    nsis = next((p for p in (os.path.expandvars(r"%ProgramFiles(x86)%\NSIS\makensis.exe"),
                             os.path.expandvars(r"%ProgramFiles%\NSIS\makensis.exe")) if os.path.exists(p)), None)
    if not nsis:
        raise SystemExit("NSIS not found (winget install NSIS.NSIS)")
    exe = os.path.join(work, "preview-setup.exe")
    r = subprocess.run([nsis, "/V2", "/DPREVIEW", f"/DVERSION={APP_VERSION}", f"/DSRCDIR={work}",
                        f"/DOUTFILE={exe}", f"/DART={work}", f"/DICON={icon}",
                        os.path.join(ROOT, "installer", "VidVsVid.nsi")], capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("makensis failed:\n" + r.stdout + r.stderr)
    return exe


def grab(hwnd, path):
    from PySide6.QtGui import QImage
    rc = W.RECT()
    u32.GetWindowRect(hwnd, ctypes.byref(rc))
    w, h = rc.right - rc.left, rc.bottom - rc.top
    sdc = u32.GetDC(None)
    mdc = g32.CreateCompatibleDC(sdc)
    bmp = g32.CreateCompatibleBitmap(sdc, w, h)
    old = g32.SelectObject(mdc, bmp)
    u32.PrintWindow(hwnd, mdc, 2)                      # PW_RENDERFULLCONTENT
    g32.SelectObject(mdc, old)
    hdr = (ctypes.c_uint32 * 10)(40, w, (-h) & 0xFFFFFFFF, 1 | (32 << 16), 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    g32.GetDIBits(mdc, bmp, 0, h, buf, hdr, 0)
    g32.DeleteObject(bmp)
    g32.DeleteDC(mdc)
    u32.ReleaseDC(None, sdc)
    QImage(buf.raw, w, h, w * 4, QImage.Format_RGB32).copy().save(path)


def run(exe, out):
    name = f"vvv_look_{os.getpid()}"
    desk = u32.CreateDesktopW(name, None, None, 0, 0x10000000, None)      # GENERIC_ALL
    if not desk:
        raise SystemExit(f"CreateDesktop failed ({ctypes.get_last_error()})")
    result = {}

    def work():
        if not u32.SetThreadDesktop(desk):
            result["error"] = f"SetThreadDesktop failed ({ctypes.get_last_error()})"
            return
        si = STARTUPINFO()
        si.cb = ctypes.sizeof(si)
        si.lpDesktop = name
        pi = PROCESS_INFORMATION()
        if not k32.CreateProcessW(exe, ctypes.create_unicode_buffer(f'"{exe}"'), None, None, False, 0, None,
                                  None, ctypes.byref(si), ctypes.byref(pi)):
            result["error"] = f"CreateProcess failed ({ctypes.get_last_error()})"
            return
        try:
            result["shots"] = walk(desk, pi.dwProcessId, out)
        finally:
            k32.TerminateProcess(pi.hProcess, 0)
            k32.WaitForSingleObject(pi.hProcess, 5000)
            k32.CloseHandle(pi.hProcess)
            k32.CloseHandle(pi.hThread)

    t = threading.Thread(target=work)
    t.start()
    t.join()
    u32.CloseDesktop(desk)
    if "error" in result:
        raise SystemExit(result["error"])
    return result["shots"]


def main_window(desk, pid):
    found = []

    @ENUMPROC
    def cb(hwnd, _):
        p = W.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(p))
        if p.value == pid and u32.IsWindowVisible(hwnd) and u32.GetDlgItem(hwnd, 1):
            found.append(hwnd)
        return True
    u32.EnumDesktopWindows(desk, cb, 0)
    return found[0] if found else None


def walk(desk, pid, out):
    shots = []
    end = time.time() + 20
    hwnd = None
    while not hwnd and time.time() < end:
        time.sleep(0.2)
        hwnd = main_window(desk, pid)
    if not hwnd:
        raise RuntimeError("the installer window did not appear")

    def shot(label):
        time.sleep(0.6)
        path = os.path.join(out, f"installer-{len(shots) + 1}-{label}.png")
        grab(hwnd, path)
        shots.append(path)

    def next_page():
        u32.PostMessageW(hwnd, 0x0111, 1, u32.GetDlgItem(hwnd, 1))       # WM_COMMAND, the Next button

    shot("welcome")
    next_page()
    shot("folder")
    if os.environ.get("VC_INSTALLER_CONTROLS"):                          # debugging: what's on the page
        @ENUMPROC
        def child(h, _):
            rc = W.RECT()
            u32.GetWindowRect(h, ctypes.byref(rc))
            cls = ctypes.create_unicode_buffer(64)
            u32.GetClassNameW(h, cls, 64)
            print(u32.GetDlgCtrlID(h), cls.value, u32.IsWindowVisible(h), rc.left, rc.top, rc.right, rc.bottom)
            return True
        u32.EnumChildWindows(hwnd, child, 0)
    next_page()
    shot("installing")
    nxt = u32.GetDlgItem(hwnd, 1)
    end = time.time() + 15                                               # the preview's install step waits 2.5 s
    while time.time() < end and not u32.IsWindowEnabled(nxt):
        time.sleep(0.2)
    time.sleep(1.0)
    shot("finish")
    return shots


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        for s in run(build_preview(tmp), os.path.abspath(a.out)):
            print(s)
