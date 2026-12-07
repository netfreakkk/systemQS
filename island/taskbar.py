"""NotchPixel-style Centered Floating Glass Pill Taskbar for Windows 10 & 11."""

import ctypes
from ctypes import wintypes
from datetime import datetime
import os
import subprocess

from PyQt6.QtCore import QFileInfo, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QFileIconProvider, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget
)

from .display import DisplayManager
from .glass import apply_glass_backdrop, set_stock_taskbar_visible
from .icons import svg_icon
from .theme import SURFACE_PRESETS

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

_user32 = ctypes.windll.user32
_dwmapi = ctypes.windll.dwmapi
_kernel32 = ctypes.windll.kernel32

GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
DWMWA_CLOAKED = 14
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
SW_RESTORE = 9
SW_MINIMIZE = 6
VK_LWIN = 0x5B

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL
_user32.IsWindowVisible.argtypes = [wintypes.HWND]
_user32.IsWindowVisible.restype = wintypes.BOOL
_user32.IsIconic.argtypes = [wintypes.HWND]
_user32.IsIconic.restype = wintypes.BOOL
_user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
_user32.GetWindow.restype = wintypes.HWND
_user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
_user32.GetWindowTextLengthW.restype = ctypes.c_int
_user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
_user32.GetWindowTextW.restype = ctypes.c_int
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.GetForegroundWindow.argtypes = []
_user32.GetForegroundWindow.restype = wintypes.HWND
_user32.SetForegroundWindow.argtypes = [wintypes.HWND]
_user32.SetForegroundWindow.restype = wintypes.BOOL
_user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.ShowWindow.restype = wintypes.BOOL
_user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
_user32.GetWindowThreadProcessId.restype = wintypes.DWORD
_user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, ctypes.c_size_t]
_user32.keybd_event.restype = None

_dwmapi.DwmGetWindowAttribute.argtypes = [
    wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
]
_dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

_kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_kernel32.OpenProcess.restype = wintypes.HANDLE
_kernel32.QueryFullProcessImageNameW.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)
]
_kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def _get_exe_path(pid: int) -> str:
    h = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(520)
        sz = wintypes.DWORD(520)
        if _kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(sz)):
            return buf.value
    except Exception:
        pass
    finally:
        _kernel32.CloseHandle(h)
    return ""


def enumerate_taskbar_windows(exclude_pids: set[int] | None = None) -> list[dict]:
    """Enumerate visible non-cloaked top-level app windows for the floating dock."""
    exclude_pids = exclude_pids or set()
    fg = _user32.GetForegroundWindow()
    out: list[dict] = []

    def _cb(hwnd, _lp):
        if not _user32.IsWindowVisible(hwnd):
            return True
        ex = _user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        if (ex & WS_EX_TOOLWINDOW) and not (ex & WS_EX_APPWINDOW):
            return True
        if _user32.GetWindow(hwnd, 4) and not (ex & WS_EX_APPWINDOW):  # GW_OWNER == 4
            return True
        cloaked = ctypes.c_int(0)
        if _dwmapi.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), 4) == 0:
            if cloaked.value != 0:
                return True
        tlen = _user32.GetWindowTextLengthW(hwnd)
        if tlen <= 0:
            return True
        buf = ctypes.create_unicode_buffer(tlen + 1)
        _user32.GetWindowTextW(hwnd, buf, tlen + 1)
        title = buf.value.strip()
        if not title or title in ("Program Manager", "Settings", "Windows Input Experience"):
            return True
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in exclude_pids:
            return True
        exe = _get_exe_path(pid.value)
        if os.path.basename(exe).lower() in ("applicationframehost.exe", "textinputhost.exe"):
            return True
        out.append({
            "hwnd": int(hwnd),
            "title": title,
            "exe": exe,
            "active": (int(hwnd) == int(fg)),
            "minimized": bool(_user32.IsIconic(hwnd)),
        })
        return True

    _user32.EnumWindows(WNDENUMPROC(_cb), 0)
    return out[:14]


class FloatingTaskbarWindow(QWidget):
    """Centered floating frosted-glass bottom pill taskbar inspired by NotchPixel."""

    open_settings_requested = pyqtSignal()
    open_island_requested = pyqtSignal()

    def __init__(self, display_mgr: DisplayManager, cfg: dict, parent=None):
        super().__init__(parent)
        self._display = display_mgr
        self._cfg = cfg
        self._fg_state = "desktop"
        self._icon_provider = QFileIconProvider()
        self._icon_cache: dict[str, QIcon] = {}
        self._own_pid = os.getpid()
        self._last_sig: tuple | None = None
        self._net_tip = "↓ 0 KB/s  ↑ 0 KB/s"

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedHeight(44)

        root = QHBoxLayout(self)
        root.setContentsMargins(10, 5, 12, 5)
        root.setSpacing(6)

        # Start button (Win key)
        self.btn_start = self._make_icon_btn("grid", "Start Menu", self._open_start_menu)
        root.addWidget(self.btn_start)

        # Quick Explorer pin
        self.btn_explorer = self._make_icon_btn("folder", "File Explorer", lambda: subprocess.Popen(["explorer.exe"], creationflags=NO_WINDOW))
        root.addWidget(self.btn_explorer)

        self.apps_layout = QHBoxLayout()
        self.apps_layout.setContentsMargins(0, 0, 0, 0)
        self.apps_layout.setSpacing(4)
        root.addLayout(self.apps_layout)

        sep = QWidget()
        sep.setFixedSize(1, 22)
        sep.setStyleSheet("background: rgba(255,255,255,0.14);")
        root.addWidget(sep)

        self.btn_island = self._make_icon_btn("sparkle", "Expand Origin Island", self.open_island_requested.emit)
        root.addWidget(self.btn_island)

        self.btn_settings = self._make_icon_btn("settings", "Notch Settings", self.open_settings_requested.emit)
        root.addWidget(self.btn_settings)

        # Clock + Net status
        clk_box = QVBoxLayout()
        clk_box.setContentsMargins(4, 0, 2, 0)
        clk_box.setSpacing(0)
        self.time_lbl = QLabel(datetime.now().strftime("%I:%M %p"))
        self.time_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.time_lbl.setStyleSheet("color: #F8FAFC;")
        clk_box.addWidget(self.time_lbl)

        self.date_lbl = QLabel(datetime.now().strftime("%m/%d/%Y"))
        self.date_lbl.setFont(QFont("Segoe UI", 7))
        self.date_lbl.setStyleSheet("color: #94A3B8;")
        clk_box.addWidget(self.date_lbl)
        root.addLayout(clk_box)

        self._poll_timer = QTimer(self)
        self._poll_timer.setInterval(900)
        self._poll_timer.timeout.connect(self._refresh)
        self._display.primary_geometry_changed.connect(lambda _g: self._reposition())

    @staticmethod
    def _make_icon_btn(icon_name: str, tip: str, slot) -> QPushButton:
        b = QPushButton()
        b.setFixedSize(32, 32)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip(tip)
        b.setIcon(svg_icon(icon_name, "#E2E8F0", 16))
        b.setIconSize(QSize(17, 17))
        b.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.04); border: none; border-radius: 9px; }"
            "QPushButton:hover { background: rgba(255,255,255,0.14); }"
        )
        b.clicked.connect(slot)
        return b

    @staticmethod
    def _open_start_menu():
        _user32.keybd_event(VK_LWIN, 0, 0, 0)
        _user32.keybd_event(VK_LWIN, 0, 2, 0)

    def _exe_icon(self, exe_path: str) -> QIcon:
        if not exe_path or not os.path.exists(exe_path):
            return svg_icon("monitor", "#CBD5E1", 16)
        if exe_path not in self._icon_cache:
            ico = self._icon_provider.icon(QFileInfo(exe_path))
            self._icon_cache[exe_path] = ico if not ico.isNull() else svg_icon("monitor", "#CBD5E1", 16)
        return self._icon_cache[exe_path]

    def sync_config(self):
        tcfg = self._cfg.get("taskbar", {})
        enabled = bool(tcfg.get("enabled", False))
        hide_stock = bool(tcfg.get("hide_stock_taskbar", True))
        if enabled:
            set_stock_taskbar_visible(not hide_stock)
            self._poll_timer.start()
            self._refresh(force=True)
            self._apply_fg_visibility()
        else:
            self._poll_timer.stop()
            self.hide()
            set_stock_taskbar_visible(True)

    def on_foreground_state(self, fg_state: str):
        self._fg_state = fg_state
        self._apply_fg_visibility()

    def _apply_fg_visibility(self):
        tcfg = self._cfg.get("taskbar", {})
        if not tcfg.get("enabled", False):
            return
        should_hide = (
            self._fg_state in ("fullscreen", "d3d_fullscreen")
            or (tcfg.get("hide_over_maximized", True) and self._fg_state == "maximized")
        )
        if should_hide:
            if self.isVisible():
                self.hide()
        else:
            if not self.isVisible():
                self._reposition()
                self.show()

    def update_telemetry(self, d: dict):
        self._net_tip = f"↓ {d.get('down_spd', '0 KB/s')}  •  ↑ {d.get('up_spd', '0 KB/s')}"
        self.time_lbl.setToolTip(self._net_tip)

    def _refresh(self, force: bool = False):
        now = datetime.now()
        self.time_lbl.setText(now.strftime("%I:%M %p"))
        self.date_lbl.setText(now.strftime("%m/%d/%Y"))

        wins = enumerate_taskbar_windows({self._own_pid})
        sig = tuple((w["hwnd"], w["active"], w["title"][:24]) for w in wins)
        if force or sig != self._last_sig:
            self._last_sig = sig
            while self.apps_layout.count():
                it = self.apps_layout.takeAt(0)
                if it.widget():
                    it.widget().setParent(None)
                    it.widget().deleteLater()
            for w in wins:
                hwnd = w["hwnd"]
                btn = QPushButton()
                btn.setFixedSize(32, 32)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.setToolTip(w["title"])
                btn.setIcon(self._exe_icon(w["exe"]))
                btn.setIconSize(QSize(18, 18))
                active_bg = "rgba(139,92,246,0.28)" if w["active"] else "rgba(255,255,255,0.03)"
                active_bd = "rgba(167,139,250,0.65)" if w["active"] else "transparent"
                btn.setStyleSheet(
                    f"QPushButton {{ background: {active_bg}; border: 1px solid {active_bd}; border-radius: 9px; }}"
                    f"QPushButton:hover {{ background: rgba(255,255,255,0.14); }}"
                )
                btn.clicked.connect(lambda _c=False, h=hwnd, act=w["active"]: self._focus_window(h, act))
                self.apps_layout.addWidget(btn)
            self.adjustSize()
            self._reposition()

    @staticmethod
    def _focus_window(hwnd: int, was_active: bool):
        try:
            if was_active and not _user32.IsIconic(hwnd):
                _user32.ShowWindow(hwnd, SW_MINIMIZE)
            else:
                if _user32.IsIconic(hwnd):
                    _user32.ShowWindow(hwnd, SW_RESTORE)
                _user32.SetForegroundWindow(hwnd)
        except Exception:
            pass

    def _reposition(self):
        self.adjustSize()
        geo = self._display.primary_geometry()
        x = geo.x() + (geo.width() - self.width()) // 2
        y = geo.y() + geo.height() - self.height() - 10
        self.move(x, y)
        if self.isVisible():
            self._refresh_backdrop()

    def showEvent(self, event):
        super().showEvent(event)
        self._reposition()
        self._refresh_backdrop()

    def _refresh_backdrop(self):
        app_cfg = self._cfg.get("appearance", {})
        dpr = self.devicePixelRatioF() or 1.0
        apply_glass_backdrop(
            int(self.winId()),
            app_cfg.get("surface", "glass"),
            int(self.width() * dpr),
            int(self.height() * dpr),
            radius_px=16,
            blur_strength=app_cfg.get("blur_strength", 85),
        )

    def paintEvent(self, event):
        app_cfg = self._cfg.get("appearance", {})
        surf = app_cfg.get("surface", "glass")
        preset = SURFACE_PRESETS.get(surf, SURFACE_PRESETS["glass"])
        r, g, b, base_a = preset["fill"]
        alpha = max(125, min(235, int(base_a + (100 - app_cfg.get("blur_strength", 85)) * 0.75))) if preset.get("blur") != "none" else base_a

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.6, 0.6, self.width() - 1.2, self.height() - 1.2), 16.0, 16.0)
        p.fillPath(path, QColor(r, g, b, alpha))
        rr, rg, rb, ra = preset["rim"]
        p.setPen(QPen(QColor(rr, rg, rb, ra + 14), 1.0))
        p.drawPath(path)
        p.end()

    def shutdown(self):
        self._poll_timer.stop()
        self.hide()
        set_stock_taskbar_visible(True)
