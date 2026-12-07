"""Physical/logical display tracking, hidden-anchor AppBar reservation, and Smart Window Awareness."""

import ctypes
from ctypes import wintypes
import os
import time

from PyQt6.QtCore import QObject, QRect, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QApplication, QWidget

_user32 = ctypes.windll.user32
_shell32 = ctypes.windll.shell32

GWL_EXSTYLE = -20
WS_EX_TRANSPARENT = 0x00000020

ABM_NEW = 0
ABM_REMOVE = 1
ABM_QUERYPOS = 2
ABM_SETPOS = 3
ABE_TOP = 1

MONITOR_DEFAULTTOPRIMARY = 1
MONITOR_DEFAULTTONEAREST = 2

QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4

_SHELL_CLASSES = frozenset({
    "Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd",
    "NotifyIconOverflowWindow", "Windows.UI.Core.CoreWindow",
})


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class APPBARDATA(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", wintypes.HWND),
        ("uCallbackMessage", wintypes.UINT),
        ("uEdge", wintypes.UINT),
        ("rc", wintypes.RECT),
        ("lParam", ctypes.c_ssize_t),
    ]


MONITORENUMPROC = ctypes.WINFUNCTYPE(
    wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM
)

_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.IsZoomed.argtypes = [wintypes.HWND]
_user32.IsZoomed.restype = wintypes.BOOL
_user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetClassNameW.restype = ctypes.c_int
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
_user32.GetCursorPos.restype = wintypes.BOOL
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
_user32.MonitorFromPoint.restype = wintypes.HMONITOR
_user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
_user32.MonitorFromWindow.restype = wintypes.HMONITOR
_user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(MONITORINFO)]
_user32.GetMonitorInfoW.restype = wintypes.BOOL
_user32.EnumDisplayMonitors.argtypes = [wintypes.HDC, ctypes.c_void_p, MONITORENUMPROC, wintypes.LPARAM]
_user32.EnumDisplayMonitors.restype = wintypes.BOOL

_shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
_shell32.SHQueryUserNotificationState.restype = ctypes.c_long
_shell32.SHAppBarMessage.argtypes = [wintypes.DWORD, ctypes.POINTER(APPBARDATA)]
_shell32.SHAppBarMessage.restype = ctypes.c_size_t


def set_click_through(hwnd: int, enabled: bool):
    """Toggle WS_EX_TRANSPARENT on a top-level window safely for 64-bit Windows."""
    if not hwnd:
        return
    try:
        style = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        new_style = (style | WS_EX_TRANSPARENT) if enabled else (style & ~WS_EX_TRANSPARENT)
        if new_style != style:
            _user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, new_style)
    except Exception:
        pass


class DisplayManager(QObject):
    """Tracks logical Qt geometries and true physical Win32 monitor rectangles."""

    primary_geometry_changed = pyqtSignal(QRect)

    def __init__(self, app: QApplication, parent=None):
        super().__init__(parent)
        self._app = app
        self._screen = None
        self._last_geo = QRect(0, 0, 1920, 1080)

        self._debounce = QTimer(self)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(150)
        self._debounce.timeout.connect(self.refresh)

        app.primaryScreenChanged.connect(self._on_primary_changed)
        app.screenAdded.connect(lambda _s: self.schedule_refresh())
        app.screenRemoved.connect(lambda _s: self.schedule_refresh())
        self._bind_screen(app.primaryScreen())

    def _bind_screen(self, screen):
        if self._screen is not None:
            try:
                self._screen.geometryChanged.disconnect(self._on_geo_changed)
                self._screen.logicalDotsPerInchChanged.disconnect(self._on_dpi_changed)
            except Exception:
                pass
        self._screen = screen
        if screen is not None:
            screen.geometryChanged.connect(self._on_geo_changed)
            screen.logicalDotsPerInchChanged.connect(self._on_dpi_changed)
            self._last_geo = screen.geometry()

    def _on_primary_changed(self, screen):
        self._bind_screen(screen)
        self.primary_geometry_changed.emit(self.primary_geometry())

    def _on_geo_changed(self, geo: QRect):
        if geo != self._last_geo:
            self._last_geo = geo
            self.primary_geometry_changed.emit(geo)

    def _on_dpi_changed(self, _dpi: float):
        self.schedule_refresh()

    def schedule_refresh(self):
        self._debounce.start()

    def primary_dpr(self) -> float:
        scr = self._app.primaryScreen()
        return float(scr.devicePixelRatio()) if scr is not None else 1.0

    def primary_geometry(self) -> QRect:
        """Logical Qt coordinates for QWidget.setGeometry()."""
        scr = self._app.primaryScreen()
        if scr is not None:
            self._last_geo = scr.geometry()
        return self._last_geo

    def secondary_geometry(self) -> QRect:
        """Logical Qt coordinates for the first non-primary screen, or primary fallback."""
        prim = self._app.primaryScreen()
        for scr in self._app.screens():
            if scr != prim:
                return scr.geometry()
        return self.primary_geometry()

    def all_geometries(self) -> list[QRect]:
        return [s.geometry() for s in self._app.screens()]

    def primary_hmonitor(self) -> int | None:
        try:
            return _user32.MonitorFromPoint(wintypes.POINT(0, 0), MONITOR_DEFAULTTOPRIMARY)
        except Exception:
            return None

    def primary_physical_geometry(self) -> QRect:
        """True physical pixels from Win32 GetMonitorInfoW (matching GetCursorPos/SetWindowPos)."""
        try:
            hm = self.primary_hmonitor()
            if hm:
                mi = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
                if _user32.GetMonitorInfoW(hm, ctypes.byref(mi)):
                    r = mi.rcMonitor
                    return QRect(r.left, r.top, r.right - r.left, r.bottom - r.top)
        except Exception:
            pass
        g = self.primary_geometry()
        dpr = self.primary_dpr()
        return QRect(round(g.x() * dpr), round(g.y() * dpr), round(g.width() * dpr), round(g.height() * dpr))

    def all_physical_geometries(self) -> list[QRect]:
        """All monitor rects in true physical Win32 pixels."""
        rects: list[QRect] = []
        try:
            def _cb(_hm, _hdc, lprect, _lp):
                r = lprect.contents
                rects.append(QRect(r.left, r.top, r.right - r.left, r.bottom - r.top))
                return True
            _user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_cb), 0)
        except Exception:
            pass
        if rects:
            return rects
        return [self.primary_physical_geometry()]

    def secondary_physical_geometry(self) -> QRect:
        prim = self.primary_physical_geometry()
        for r in self.all_physical_geometries():
            if r != prim:
                return r
        return prim

    def refresh(self):
        scr = self._app.primaryScreen()
        if scr is not None and scr != self._screen:
            self._bind_screen(scr)
        self.primary_geometry_changed.emit(self.primary_geometry())


class AppBarManager:
    """Reserves a physical top AppBar band using a dedicated hidden anchor HWND."""

    def __init__(self, display_mgr: DisplayManager):
        self._display = display_mgr
        self._registered = False
        self._anchor: QWidget | None = None

    def _ensure_anchor_hwnd(self) -> int:
        if self._anchor is None:
            self._anchor = QWidget()
            self._anchor.setWindowFlags(
                Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.Tool
                | Qt.WindowType.WindowDoesNotAcceptFocus
            )
            self._anchor.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            self._anchor.setGeometry(-32000, -32000, 1, 1)
        return int(self._anchor.winId())

    def set_reserved(self, enabled: bool, logical_height: int = 32):
        if enabled:
            self.register(logical_height)
        else:
            self.unregister()

    def register(self, logical_height: int = 32):
        hwnd = self._ensure_anchor_hwnd()
        if not hwnd:
            return
        phys = self._display.primary_physical_geometry()
        phys_h = max(1, round(logical_height * self._display.primary_dpr()))

        abd = APPBARDATA()
        abd.cbSize = ctypes.sizeof(APPBARDATA)
        abd.hWnd = hwnd
        abd.uCallbackMessage = 0
        abd.uEdge = ABE_TOP
        if not self._registered:
            _shell32.SHAppBarMessage(ABM_NEW, ctypes.byref(abd))
            self._registered = True
        abd.rc = wintypes.RECT(phys.x(), phys.y(), phys.x() + phys.width(), phys.y() + phys_h)
        _shell32.SHAppBarMessage(ABM_QUERYPOS, ctypes.byref(abd))
        abd.rc.bottom = abd.rc.top + phys_h
        _shell32.SHAppBarMessage(ABM_SETPOS, ctypes.byref(abd))

    def unregister(self):
        if self._registered and self._anchor is not None:
            try:
                abd = APPBARDATA()
                abd.cbSize = ctypes.sizeof(APPBARDATA)
                abd.hWnd = int(self._anchor.winId())
                _shell32.SHAppBarMessage(ABM_REMOVE, ctypes.byref(abd))
            except Exception:
                pass
        self._registered = False
        if self._anchor is not None:
            try:
                self._anchor.close()
                self._anchor.deleteLater()
            except Exception:
                pass
            self._anchor = None


class WindowAwarenessMonitor(QObject):
    """Detects foreground state in physical pixels and 90ms top-center hover dwell."""

    state_changed = pyqtSignal(str)  # "desktop" | "maximized" | "fullscreen" | "d3d_fullscreen"
    stealth_dwell_triggered = pyqtSignal()

    def __init__(self, display_mgr: DisplayManager, parent=None):
        super().__init__(parent)
        self._display = display_mgr
        self._own_pid = os.getpid()
        self._current_state = "desktop"
        self._dwell_start: float | None = None
        self._dwell_fired = False

        self._timer = QTimer(self)
        self._timer.setInterval(80)
        self._timer.timeout.connect(self._poll)

    def start(self):
        self._timer.start()

    def stop(self):
        self._timer.stop()

    def reset_dwell(self):
        self._dwell_start = None
        self._dwell_fired = False

    @property
    def current_state(self) -> str:
        return self._current_state

    def _classify_foreground(self) -> str:
        phys = self._display.primary_physical_geometry()
        prim_hm = self._display.primary_hmonitor()

        hwnd = _user32.GetForegroundWindow()
        if not hwnd:
            return "desktop"

        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == self._own_pid:
            return self._current_state

        cls_buf = ctypes.create_unicode_buffer(128)
        _user32.GetClassNameW(hwnd, cls_buf, 128)
        if cls_buf.value in _SHELL_CLASSES:
            return "desktop"

        # Ignore fullscreen/maximized windows on secondary monitors
        fg_hm = _user32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
        if prim_hm and fg_hm and fg_hm != prim_hm:
            return "desktop"

        # Check D3D exclusive fullscreen / presentation mode when foreground is on primary
        try:
            quns = ctypes.c_int(0)
            if _shell32.SHQueryUserNotificationState(ctypes.byref(quns)) == 0:
                if quns.value in (QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE):
                    return "d3d_fullscreen"
        except Exception:
            pass

        rect = wintypes.RECT()
        if not _user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            return "desktop"

        fg_rect = QRect(rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
        top_zone = QRect(phys.x() + phys.width() // 2 - 260, phys.y(), 520, 64)
        if not fg_rect.intersects(top_zone):
            return "desktop"

        if (
            rect.left <= phys.x() + 2
            and rect.top <= phys.y() + 2
            and rect.right >= phys.x() + phys.width() - 2
            and rect.bottom >= phys.y() + phys.height() - 2
        ):
            if not _user32.IsZoomed(hwnd):
                return "fullscreen"
            return "maximized"

        if _user32.IsZoomed(hwnd):
            return "maximized"
        return "desktop"

    def _poll(self):
        new_state = self._classify_foreground()
        if new_state != self._current_state:
            self._current_state = new_state
            self.reset_dwell()
            self.state_changed.emit(new_state)

        # Intentional 90ms dwell within +-180px physical top-center (suppressed only in true D3D games)
        if new_state in ("maximized", "fullscreen"):
            pt = wintypes.POINT()
            if _user32.GetCursorPos(ctypes.byref(pt)):
                phys = self._display.primary_physical_geometry()
                center_x = phys.x() + phys.width() // 2
                in_zone = (phys.y() - 2 <= pt.y <= phys.y() + 4) and (abs(pt.x - center_x) <= 180)
                if in_zone:
                    now = time.monotonic()
                    if self._dwell_start is None:
                        self._dwell_start = now
                    elif not self._dwell_fired and (now - self._dwell_start) >= 0.09:
                        self._dwell_fired = True
                        self.stealth_dwell_triggered.emit()
                else:
                    self.reset_dwell()
