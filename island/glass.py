"""Glass surface backdrop utilities & safe stock Windows taskbar visibility control."""

import atexit
import ctypes
from ctypes import wintypes

_user32 = ctypes.windll.user32

SW_HIDE = 0
SW_SHOW = 5
SW_RESTORE = 9
HWND_TOPMOST = wintypes.HWND(-1)
HWND_NOTOPMOST = wintypes.HWND(-2)
SWP_NOMOVE = 0x0002
SWP_NOSIZE = 0x0001
SWP_SHOWWINDOW = 0x0040

_user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
_user32.FindWindowW.restype = wintypes.HWND
_user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
_user32.FindWindowExW.restype = wintypes.HWND
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.ShowWindow.restype = wintypes.BOOL
_user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
]
_user32.SetWindowPos.restype = wintypes.BOOL
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.restype = wintypes.BOOL

_kernel32 = ctypes.windll.kernel32
_kernel32.GetCurrentProcess.argtypes = []
_kernel32.GetCurrentProcess.restype = wintypes.HANDLE
_kernel32.SetProcessWorkingSetSize.argtypes = [wintypes.HANDLE, ctypes.c_size_t, ctypes.c_size_t]
_kernel32.SetProcessWorkingSetSize.restype = wintypes.BOOL


def trim_process_working_set():
    """Hint Windows to trim cold initialization pages cleanly during idle periods."""
    try:
        h = _kernel32.GetCurrentProcess()
        _kernel32.SetProcessWorkingSetSize(h, ctypes.c_size_t(-1).value, ctypes.c_size_t(-1).value)
    except Exception:
        pass


def apply_glass_backdrop(hwnd: int, surface_key: str, phys_w: int, phys_h: int, radius_px: int = 24, blur_strength: int = 85):
    """No-op for custom concave ARGB windows to prevent Win11 rectangular DWM blur artifacts."""
    return


def bring_window_to_front(hwnd: int):
    """Reliably bring a newly opened Settings window in front of browsers/IDEs."""
    if not hwnd:
        return
    try:
        _user32.ShowWindow(hwnd, SW_RESTORE)
        _user32.SetWindowPos(hwnd, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        _user32.SetWindowPos(hwnd, HWND_NOTOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW)
        _user32.SetForegroundWindow(hwnd)
    except Exception:
        pass


_TASKBAR_HIDDEN_BY_US = False


def set_stock_taskbar_visible(visible: bool):
    """Safely show or hide Windows primary & secondary taskbars, restoring on exit."""
    global _TASKBAR_HIDDEN_BY_US
    cmd = SW_SHOW if visible else SW_HIDE
    try:
        tray = _user32.FindWindowW("Shell_TrayWnd", None)
        if tray:
            _user32.ShowWindow(tray, cmd)
        sec = _user32.FindWindowExW(None, None, "Shell_SecondaryTrayWnd", None)
        while sec:
            _user32.ShowWindow(sec, cmd)
            sec = _user32.FindWindowExW(None, sec, "Shell_SecondaryTrayWnd", None)
        _TASKBAR_HIDDEN_BY_US = (not visible)
    except Exception:
        pass


@atexit.register
def _restore_taskbar_on_exit():
    if _TASKBAR_HIDDEN_BY_US:
        set_stock_taskbar_visible(True)
