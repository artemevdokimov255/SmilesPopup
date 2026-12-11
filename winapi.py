"""
winapi.py - the small set of Win32 calls SmilesPopup needs (ctypes only, no pywin32).

Global hotkey, sending Ctrl+C, clipboard read/write/snapshot/restore,
cursor + monitor geometry, single-instance mutex, run-at-login.
"""
import ctypes
import ctypes.wintypes as wt
import io
import logging
import os
import sys
import threading
import time

log = logging.getLogger("SmilesPopup")
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ---------------------------------------------------------------- prototypes (64-bit safe)
user32.OpenClipboard.argtypes = [wt.HWND]
user32.OpenClipboard.restype = wt.BOOL
user32.CloseClipboard.restype = wt.BOOL
user32.EmptyClipboard.restype = wt.BOOL
user32.EnumClipboardFormats.argtypes = [wt.UINT]
user32.EnumClipboardFormats.restype = wt.UINT
user32.GetClipboardData.argtypes = [wt.UINT]
user32.GetClipboardData.restype = wt.HANDLE
user32.SetClipboardData.argtypes = [wt.UINT, wt.HANDLE]
user32.SetClipboardData.restype = wt.HANDLE
user32.GetClipboardSequenceNumber.restype = wt.DWORD
user32.RegisterClipboardFormatW.argtypes = [wt.LPCWSTR]
user32.RegisterClipboardFormatW.restype = wt.UINT
user32.GetClipboardFormatNameW.argtypes = [wt.UINT, wt.LPWSTR, ctypes.c_int]
user32.GetClipboardFormatNameW.restype = ctypes.c_int

kernel32.GlobalAlloc.argtypes = [wt.UINT, ctypes.c_size_t]
kernel32.GlobalAlloc.restype = wt.HGLOBAL
kernel32.GlobalLock.argtypes = [wt.HGLOBAL]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalUnlock.argtypes = [wt.HGLOBAL]
kernel32.GlobalUnlock.restype = wt.BOOL
kernel32.GlobalSize.argtypes = [wt.HGLOBAL]
kernel32.GlobalSize.restype = ctypes.c_size_t
kernel32.GlobalFree.argtypes = [wt.HGLOBAL]
kernel32.GlobalFree.restype = wt.HGLOBAL
kernel32.GetCurrentThreadId.restype = wt.DWORD
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wt.BOOL, wt.LPCWSTR]
kernel32.CreateMutexW.restype = wt.HANDLE

user32.RegisterHotKey.argtypes = [wt.HWND, ctypes.c_int, wt.UINT, wt.UINT]
user32.RegisterHotKey.restype = wt.BOOL
user32.UnregisterHotKey.argtypes = [wt.HWND, ctypes.c_int]
user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
user32.GetMessageW.restype = wt.BOOL
user32.PostThreadMessageW.argtypes = [wt.DWORD, wt.UINT, wt.WPARAM, wt.LPARAM]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.keybd_event.argtypes = [wt.BYTE, wt.BYTE, wt.DWORD, ctypes.c_size_t]
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.MonitorFromPoint.argtypes = [wt.POINT, wt.DWORD]
user32.MonitorFromPoint.restype = wt.HMONITOR
user32.GetForegroundWindow.restype = wt.HWND
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND


class MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT),
                ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


user32.GetMonitorInfoW.argtypes = [wt.HMONITOR, ctypes.POINTER(MONITORINFO)]

# ---------------------------------------------------------------- constants
CF_TEXT, CF_BITMAP, CF_METAFILEPICT, CF_DIB = 1, 2, 3, 8
CF_PALETTE, CF_UNICODETEXT, CF_ENHMETAFILE = 9, 13, 14
_HANDLE_FORMATS = {CF_BITMAP, CF_METAFILEPICT, CF_PALETTE, CF_ENHMETAFILE,
                   0x80, 0x82, 0x83, 0x8E}      # GDI handles / owner-display: not HGLOBAL
_SKIP_NAMED = {"DataObject", "Ole Private Data"}  # OLE bookkeeping, unsafe to replay
GMEM_MOVEABLE = 0x0002
WM_HOTKEY, WM_QUIT = 0x0312, 0x0012
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000
VK_SHIFT, VK_CONTROL, VK_MENU, VK_LWIN, VK_RWIN = 0x10, 0x11, 0x12, 0x5B, 0x5C
VK_LBUTTON, VK_RBUTTON = 0x01, 0x02
KEYEVENTF_KEYUP = 0x0002
MAX_SNAPSHOT_BYTES = 64 * 1024 * 1024


# ---------------------------------------------------------------- DPI
def enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


# ---------------------------------------------------------------- clipboard
user32.CreateWindowExW.argtypes = [wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD, ctypes.c_int,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, wt.HWND, wt.HMENU,
                                   wt.HINSTANCE, wt.LPVOID]
user32.CreateWindowExW.restype = wt.HWND
user32.DestroyWindow.argtypes = [wt.HWND]


class _Clipboard:
    """Open the clipboard with a throw-away hidden window as owner.
    (With a NULL owner, SetClipboardData can fail after EmptyClipboard.)"""

    def __enter__(self):
        self.hwnd = user32.CreateWindowExW(0, "STATIC", None, 0, 0, 0, 0, 0,
                                           None, None, None, None)
        for _ in range(50):
            if user32.OpenClipboard(self.hwnd):
                return self
            time.sleep(0.02)
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)
        raise OSError("Could not open the clipboard (another app is holding it).")

    def __exit__(self, *a):
        user32.CloseClipboard()
        if self.hwnd:
            user32.DestroyWindow(self.hwnd)


def clipboard_seq():
    return user32.GetClipboardSequenceNumber()


def _read_hglobal(h):
    size = kernel32.GlobalSize(h)
    if not size or size > MAX_SNAPSHOT_BYTES:
        return None
    p = kernel32.GlobalLock(h)
    if not p:
        return None
    try:
        return ctypes.string_at(p, size)
    finally:
        kernel32.GlobalUnlock(h)


def _format_name(fmt):
    buf = ctypes.create_unicode_buffer(256)
    n = user32.GetClipboardFormatNameW(fmt, buf, 256)
    return buf.value if n else ""


def get_text():
    with _Clipboard():
        h = user32.GetClipboardData(CF_UNICODETEXT)
        if not h:
            return None
        p = kernel32.GlobalLock(h)
        if not p:
            return None
        try:
            return ctypes.wstring_at(p)
        finally:
            kernel32.GlobalUnlock(h)


def snapshot():
    """Copy everything restorable that is on the clipboard now: list of (format, bytes)."""
    items = []
    with _Clipboard():
        fmt = 0
        while True:
            fmt = user32.EnumClipboardFormats(fmt)
            if not fmt:
                break
            if fmt in _HANDLE_FORMATS or 0x200 <= fmt <= 0x3FF:
                continue
            if fmt >= 0xC000 and _format_name(fmt) in _SKIP_NAMED:
                continue
            h = user32.GetClipboardData(fmt)
            if not h:
                continue
            data = _read_hglobal(h)
            if data is not None:
                items.append((fmt, data))
    return items


def set_data(items):
    """Replace the clipboard with the given list of (format, bytes)."""
    with _Clipboard():
        user32.EmptyClipboard()
        for fmt, data in items:
            h = kernel32.GlobalAlloc(GMEM_MOVEABLE, max(1, len(data)))
            if not h:
                continue
            p = kernel32.GlobalLock(h)
            if not p:
                kernel32.GlobalFree(h)
                continue
            ctypes.memmove(p, data, len(data))
            kernel32.GlobalUnlock(h)
            if not user32.SetClipboardData(fmt, h):
                kernel32.GlobalFree(h)   # ownership only transfers on success


def set_text(text):
    set_data([(CF_UNICODETEXT, (text + "\0").encode("utf-16-le"))])


def set_image(png_bytes):
    """Put a picture on the clipboard as both DIB (everything) and PNG (Office, browsers)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png_bytes)).convert("RGBA")
    bg = Image.new("RGB", im.size, "white")
    bg.paste(im, mask=im.split()[3])
    bmp = io.BytesIO()
    bg.save(bmp, "BMP")
    dib = bmp.getvalue()[14:]            # strip BITMAPFILEHEADER
    png_fmt = user32.RegisterClipboardFormatW("PNG")
    set_data([(CF_DIB, dib), (png_fmt, png_bytes)])


# ---------------------------------------------------------------- keyboard
class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("ki", KEYBDINPUT), ("mi", MOUSEINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT

INPUT_KEYBOARD = 1
KEYEVENTF_EXTENDEDKEY = 0x0001
VK_INSERT = 0x2D
VK_MASK = 0xE8            # unassigned virtual key, used only to "mask" a lone Alt/Win release
_EXTENDED = {VK_INSERT, 0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, VK_RWIN, VK_LWIN}


def send_keys(events):
    """events: list of (vk, is_up). Sent as one atomic SendInput batch with real scan codes."""
    arr = (INPUT * len(events))()
    for i, (vk, up) in enumerate(events):
        flags = KEYEVENTF_KEYUP if up else 0
        if vk in _EXTENDED:
            flags |= KEYEVENTF_EXTENDEDKEY
        arr[i].type = INPUT_KEYBOARD
        arr[i].u.ki = KEYBDINPUT(vk, user32.MapVirtualKeyW(vk, 0), flags, 0, 0)
    sent = user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))
    if sent != len(events):
        log.warning("SendInput sent %d of %d events (error %d)", sent, len(events),
                    ctypes.get_last_error())
    return sent == len(events)


def keys_down(vks):
    return [vk for vk in vks if user32.GetAsyncKeyState(vk) & 0x8000]


def wait_keys_released(vks, timeout=1.5):
    end = time.time() + timeout
    while time.time() < end:
        if not keys_down(vks):
            return True
        time.sleep(0.01)
    return False


def mask_menu_key():
    """
    Call right when the hotkey fires. If Alt or Win is held, tap an unassigned key so that
    releasing Alt/Win is not a 'lone' Alt/Win press - otherwise the target app opens its
    menu bar / Office ribbon key-tips (or the Start menu) and swallows our Ctrl+C.
    """
    if keys_down([VK_MENU, VK_LWIN, VK_RWIN]):
        send_keys([(VK_MASK, False), (VK_MASK, True)])


def send_ctrl_c():
    return send_keys([(VK_CONTROL, False), (ord("C"), False), (ord("C"), True), (VK_CONTROL, True)])


def send_ctrl_insert():
    return send_keys([(VK_CONTROL, False), (VK_INSERT, False), (VK_INSERT, True), (VK_CONTROL, True)])


def _wait_seq_change(before, timeout):
    end = time.time() + timeout
    while time.time() < end:
        if clipboard_seq() != before:
            return True
        time.sleep(0.015)
    return False


def _read_text_patiently(timeout=0.6):
    """Apps sometimes announce the copy before the text format is ready (delayed rendering)."""
    end = time.time() + timeout
    while True:
        try:
            t = get_text()
        except OSError:
            t = None
        if t or time.time() >= end:
            return t
        time.sleep(0.03)


def grab_selection(hotkey_vk):
    """
    Copy whatever is selected in the foreground app and return (text, source),
    leaving the user's clipboard as it was.
    source: 'selection' (copied it), or 'clipboard' (copy didn't happen; used existing clipboard).
    """
    mods = [VK_CONTROL, VK_MENU, VK_SHIFT, VK_LWIN, VK_RWIN]
    released = wait_keys_released(mods + [hotkey_vk])
    if not released:
        held = keys_down(mods)
        log.info("keys still held after 1.5 s: %s - releasing them logically", held)
        send_keys([(vk, True) for vk in held])
    time.sleep(0.05)                       # let the app finish processing the key-ups

    try:
        saved = snapshot()
    except OSError:
        saved = None
    before = clipboard_seq()
    fg = foreground_hwnd()

    method = None
    send_ctrl_c()
    if _wait_seq_change(before, 0.8):
        method = "ctrl+c"
    else:
        send_ctrl_insert()                 # some apps/controls only honour Ctrl+Insert
        if _wait_seq_change(before, 0.5):
            method = "ctrl+insert"

    if method is None:
        log.info("copy did not happen (fg window %s); falling back to clipboard", fg)
        return _read_text_patiently(0.0), "clipboard"

    time.sleep(0.03)
    text = _read_text_patiently()
    log.info("copied via %s; %d chars", method, len(text or ""))
    if saved is not None:
        try:
            set_data(saved)
        except OSError:
            pass
    return text, "selection"


# ---------------------------------------------------------------- hotkey
_KEYNAMES = {"space": 0x20, "insert": 0x2D, "ins": 0x2D, "home": 0x24, "end": 0x23,
             "pause": 0x13, "scrolllock": 0x91}


def parse_hotkey(spec):
    """'ctrl+alt+s' -> (modifiers, vk)."""
    mods, vk = 0, None
    for part in spec.lower().replace(" ", "").split("+"):
        if part in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif part == "alt":
            mods |= MOD_ALT
        elif part == "shift":
            mods |= MOD_SHIFT
        elif part in ("win", "windows"):
            mods |= MOD_WIN
        elif len(part) == 1 and part.isalnum():
            vk = ord(part.upper())
        elif part.startswith("f") and part[1:].isdigit() and 1 <= int(part[1:]) <= 24:
            vk = 0x70 + int(part[1:]) - 1
        elif part in _KEYNAMES:
            vk = _KEYNAMES[part]
        else:
            raise ValueError(f"Unknown key '{part}' in hotkey '{spec}'")
    if vk is None:
        raise ValueError(f"Hotkey '{spec}' has no main key")
    return mods, vk


class HotkeyThread(threading.Thread):
    def __init__(self, mods, vk, callback):
        super().__init__(daemon=True)
        self.mods, self.vk, self.callback = mods, vk, callback
        self.ready = threading.Event()
        self.ok = False
        self.tid = None

    def run(self):
        self.tid = kernel32.GetCurrentThreadId()
        self.ok = bool(user32.RegisterHotKey(None, 1, self.mods | MOD_NOREPEAT, self.vk))
        self.ready.set()
        if not self.ok:
            return
        msg = wt.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    self.callback()
                except Exception:
                    import traceback
                    traceback.print_exc()
        user32.UnregisterHotKey(None, 1)

    def stop(self):
        if self.tid:
            user32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)


# ---------------------------------------------------------------- geometry / windows
def cursor_pos():
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def monitor_at(x, y):
    """Return (work_left, work_top, work_right, work_bottom, scale) for the monitor at x,y."""
    hmon = user32.MonitorFromPoint(wt.POINT(x, y), 2)  # MONITOR_DEFAULTTONEAREST
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    user32.GetMonitorInfoW(hmon, ctypes.byref(mi))
    scale = 1.0
    try:
        shcore = ctypes.windll.shcore
        shcore.GetDpiForMonitor.argtypes = [wt.HMONITOR, ctypes.c_int,
                                            ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint)]
        dx, dy = ctypes.c_uint(), ctypes.c_uint()
        shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dx), ctypes.byref(dy))
        scale = dx.value / 96.0
    except Exception:
        pass
    r = mi.rcWork
    return r.left, r.top, r.right, r.bottom, scale


def mouse_button_down():
    return bool(keys_down([VK_LBUTTON, VK_RBUTTON]))


def toplevel_hwnd(tk_widget):
    return user32.GetAncestor(tk_widget.winfo_id(), 2)   # GA_ROOT


def bring_to_front(tk_widget):
    try:
        user32.SetForegroundWindow(toplevel_hwnd(tk_widget))
    except Exception:
        pass


def foreground_hwnd():
    return user32.GetForegroundWindow()


# ---------------------------------------------------------------- process helpers
_mutex = None


def single_instance(name="SmilesPopup.SingleInstance"):
    global _mutex
    _mutex = kernel32.CreateMutexW(None, False, name)
    return ctypes.get_last_error() != 183   # ERROR_ALREADY_EXISTS


_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _launch_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}"'
    pyw = sys.executable
    if pyw.lower().endswith("python.exe"):
        pyw = pyw[:-10] + "pythonw.exe"
    return f'"{pyw}" "{os.path.abspath(sys.argv[0])}"'


def get_autostart():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY) as k:
            winreg.QueryValueEx(k, "SmilesPopup")
            return True
    except OSError:
        return False


def set_autostart(on):
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, "SmilesPopup", 0, winreg.REG_SZ, _launch_command())
        else:
            try:
                winreg.DeleteValue(k, "SmilesPopup")
            except OSError:
                pass
