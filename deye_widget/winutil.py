"""Windows-specific helpers: desktop layer, monitors, autostart, single instance, title bar."""
import ctypes
import ctypes.wintypes
import os
import re
import sys
import winreg

FROZEN = getattr(sys, "frozen", False)   # running as the PyInstaller-built DeyeWidget.exe
DATA_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "DeyeWidget")
FONTS = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "DeyeWidget"

_user32 = ctypes.windll.user32
_user32.SetWindowLongPtrW.restype = ctypes.c_void_p
_user32.SetWindowLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
_user32.SetWindowPos.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                 ctypes.c_int, ctypes.c_int, ctypes.c_uint]
_user32.FindWindowW.restype = ctypes.c_void_p
_user32.GetAncestor.restype = ctypes.c_void_p
_user32.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
_user32.GetParent.restype = ctypes.c_void_p
_user32.GetParent.argtypes = [ctypes.c_void_p]


def set_dpi_aware():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:  # noqa: BLE001
        pass


def toplevel_hwnd(tk_widget):
    return _user32.GetAncestor(tk_widget.winfo_id(), 2)  # GA_ROOT


# ---------------------------------------------------------------- desktop layer

def pin_to_desktop(hwnd, on: bool):
    """on=True: owner = desktop (Progman) + bottom of z-order, so the window stays under every
    other window and survives Win+D. on=False: undo."""
    owner = _user32.FindWindowW("Progman", None) if on else None
    _user32.SetWindowLongPtrW(hwnd, -8, owner)   # GWLP_HWNDPARENT
    if on:
        send_to_bottom(hwnd)


def send_to_bottom(hwnd):
    _user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x1 | 0x2 | 0x10)  # HWND_BOTTOM, NOSIZE|NOMOVE|NOACTIVATE


# ---------------------------------------------------------------- monitors

class _RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long), ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class _MONITORINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_ulong), ("rcMonitor", _RECT), ("rcWork", _RECT), ("dwFlags", ctypes.c_ulong)]


class _POINT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


_user32.MonitorFromPoint.restype = ctypes.c_void_p
_user32.MonitorFromPoint.argtypes = [_POINT, ctypes.c_ulong]
_user32.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(_MONITORINFO)]


def fit_on_screen(x, y, w, h):
    """Move (x, y) so a w*h window lies fully inside the work area of the monitor it is on,
    or of the nearest monitor when it is off-screen (e.g. a monitor was disconnected)."""
    try:
        hmon = _user32.MonitorFromPoint(_POINT(int(x + w / 2), int(y + 20)), 2)  # DEFAULTTONEAREST
        mi = _MONITORINFO(cbSize=ctypes.sizeof(_MONITORINFO))
        if not hmon or not _user32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
            return x, y
        r = mi.rcWork
    except Exception:  # noqa: BLE001
        return x, y
    return max(r.left, min(x, r.right - w)), max(r.top, min(y, r.bottom - h))


# ---------------------------------------------------------------- autostart

def autostart_command(script_path: str) -> str:
    if FROZEN:
        return f'"{sys.executable}"'
    exe = sys.executable
    if exe.lower().endswith("python.exe"):
        exe = exe[:-10] + "pythonw.exe"
    return f'"{exe}" "{os.path.abspath(script_path)}"'


def set_autostart(on: bool, script_path: str):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_command(script_path))
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except OSError:
                pass


def autostart_enabled(script_path: str) -> bool:
    """Also repoints a stale entry (one whose files no longer exist, e.g. left by an older
    install location) to this copy. A valid entry for another copy (the installed exe while
    running from source, or the other way round) is left alone."""
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, RUN_NAME)
    except OSError:
        return False
    paths = re.findall(r'"([^"]+)"', val) or val.split()[:1]
    stale = not paths or not all(os.path.isfile(p) for p in paths)
    if stale and val != autostart_command(script_path):
        try:
            set_autostart(True, script_path)
        except OSError:
            pass
    return True


# ---------------------------------------------------------------- misc

def single_instance() -> bool:
    """False if another copy of the widget is already running."""
    ctypes.windll.kernel32.CreateMutexW(None, False, "Local\\DeyeWidgetSingleInstance")
    return ctypes.windll.kernel32.GetLastError() != 183  # ERROR_ALREADY_EXISTS


def set_titlebar_dark(tk_toplevel, dark: bool):
    """Dark/light title bar for a Tk Toplevel (Windows 10 2004+ / 11)."""
    try:
        hwnd = _user32.GetParent(tk_toplevel.winfo_id())
        val = ctypes.c_int(1 if dark else 0)
        for attr in (20, 19):
            if ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), attr, ctypes.byref(val), 4) == 0:
                break
    except Exception:  # noqa: BLE001
        pass


def redraw_frame(tk_toplevel):
    """Ask Windows to repaint the title bar (after set_titlebar_dark on a visible window)."""
    try:
        hwnd = _user32.GetParent(tk_toplevel.winfo_id())
        # SWP_NOSIZE | SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
        _user32.SetWindowPos(hwnd, None, 0, 0, 0, 0, 0x1 | 0x2 | 0x4 | 0x10 | 0x20)
        r = ctypes.wintypes.RECT()
        _user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r))
        w, h = r.right - r.left, r.bottom - r.top
        # Windows 10 only repaints the caption colour on a size change: nudge by one pixel and back
        _user32.SetWindowPos(hwnd, None, 0, 0, w + 1, h, 0x2 | 0x4 | 0x10)
        _user32.SetWindowPos(hwnd, None, 0, 0, w, h, 0x2 | 0x4 | 0x10)
    except Exception:  # noqa: BLE001
        pass


QUIT_EVENT = r"Local\DeyeWidgetQuit"


def listen_for_quit(callback):
    """Call `callback` (from a worker thread) when someone sets the named event QUIT_EVENT.
    The installer sets it to close the widget cleanly before replacing its files."""
    import threading
    k32 = ctypes.windll.kernel32
    k32.CreateEventW.restype = ctypes.c_void_p
    k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    handle = k32.CreateEventW(None, True, False, QUIT_EVENT)   # manual reset, initially clear
    if not handle:
        return

    def wait():
        if k32.WaitForSingleObject(handle, 0xFFFFFFFF) == 0:
            callback()

    threading.Thread(target=wait, daemon=True).start()
