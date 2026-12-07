"""Windows 10 & Windows 11 24H2/25H2 Live Video Wallpaper Engine (mpv GPU + Qt fallback)."""

import ctypes
from ctypes import wintypes
import glob
import hashlib
import json
import os
import psutil
import re
import shutil
import subprocess
import threading
import time

from PyQt6.QtCore import QObject, QRect, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QImage
from PyQt6.QtWidgets import QVBoxLayout, QWidget

from .config import APP_DIR, APPDATA_DIR, WALLPAPER_THUMBS_DIR, ensure_appdata_dirs
from .display import DisplayManager

HAS_MULTIMEDIA = False
QAudioOutput = QMediaPlayer = QVideoSink = QVideoWidget = None


def _ensure_qt_multimedia() -> bool:
    """Lazy-import PyQt6-Multimedia only when mpv fallback or Qt thumbnails are required."""
    global HAS_MULTIMEDIA, QAudioOutput, QMediaPlayer, QVideoSink, QVideoWidget
    if HAS_MULTIMEDIA:
        return True
    try:
        from PyQt6.QtMultimedia import QAudioOutput as _AO, QMediaPlayer as _MP, QVideoSink as _VS
        from PyQt6.QtMultimediaWidgets import QVideoWidget as _VW
        QAudioOutput, QMediaPlayer, QVideoSink, QVideoWidget = _AO, _MP, _VS, _VW
        HAS_MULTIMEDIA = True
        return True
    except ImportError:
        return False

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)

_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_CHILD = 0x40000000
WS_VISIBLE = 0x10000000
WS_CLIPSIBLINGS = 0x04000000
WS_CLIPCHILDREN = 0x02000000
WS_POPUP = 0x80000000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_NOACTIVATE = 0x08000000

SMTO_NORMAL = 0x0000
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
RDW_INVALIDATE = 0x0001
RDW_ERASE = 0x0004
RDW_ALLCHILDREN = 0x0080

GENERIC_WRITE = 0x40000000
OPEN_EXISTING = 3
INVALID_HANDLE_VALUE = wintypes.HANDLE(-1).value

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

_user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
_user32.FindWindowW.restype = wintypes.HWND
_user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
_user32.FindWindowExW.restype = wintypes.HWND
_user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
]
_user32.SendMessageTimeoutW.restype = ctypes.c_size_t
_user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
_user32.EnumWindows.restype = wintypes.BOOL
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.DestroyWindow.restype = wintypes.BOOL
_user32.SetParent.argtypes = [wintypes.HWND, wintypes.HWND]
_user32.SetParent.restype = wintypes.HWND
_user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT
]
_user32.SetWindowPos.restype = wintypes.BOOL
_user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
_user32.GetWindowRect.restype = wintypes.BOOL
_user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
_user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
_user32.RedrawWindow.argtypes = [wintypes.HWND, ctypes.c_void_p, wintypes.HANDLE, wintypes.UINT]
_user32.RedrawWindow.restype = wintypes.BOOL

_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p,
    wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE,
]
_kernel32.CreateFileW.restype = wintypes.HANDLE
_kernel32.WriteFile.argtypes = [
    wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p,
]
_kernel32.WriteFile.restype = wintypes.BOOL
_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
_kernel32.CloseHandle.restype = wintypes.BOOL


def find_mpv_exe() -> str | None:
    """Locate mpv.exe directly (bundled tools/ first, then WinGet/PATH)."""
    for bundled in (
        os.path.join(APP_DIR, "tools", "mpv.exe"),
        os.path.join(APP_DIR, "_internal", "tools", "mpv.exe"),
    ):
        if os.path.exists(bundled):
            return bundled
    local_app = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local_app, "Microsoft", "WinGet", "Packages", "*mpv*", "mpv.exe"),
        os.path.join(local_app, "Microsoft", "WinGet", "Packages", "*mpv*", "*", "mpv.exe"),
        os.path.join(local_app, "Programs", "mpv", "mpv.exe"),
        r"C:\Program Files\mpv\mpv.exe",
    ]
    for pat in patterns:
        hits = glob.glob(pat)
        if hits:
            return hits[0]
    exe = shutil.which("mpv")
    if exe and os.path.exists(exe):
        if exe.lower().endswith(".com"):
            sib = os.path.splitext(exe)[0] + ".exe"
            if os.path.exists(sib):
                return sib
        return exe
    return None


def find_ffmpeg_exe() -> str | None:
    """Locate ffmpeg.exe (bundled tools/ first, then PATH/WinGet)."""
    for bundled in (
        os.path.join(APP_DIR, "tools", "ffmpeg.exe"),
        os.path.join(APP_DIR, "_internal", "tools", "ffmpeg.exe"),
    ):
        if os.path.exists(bundled):
            return bundled
    exe = shutil.which("ffmpeg")
    if exe and os.path.exists(exe):
        return exe
    local_app = os.environ.get("LOCALAPPDATA", "")
    patterns = [
        os.path.join(local_app, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "*", "bin", "ffmpeg.exe"),
        os.path.join(local_app, "Microsoft", "WinGet", "Packages", "*FFmpeg*", "bin", "ffmpeg.exe"),
    ]
    for pat in patterns:
        hits = glob.glob(pat)
        if hits:
            return hits[0]
    return None


def _log_wp(msg: str):
    try:
        ensure_appdata_dirs()
        with open(os.path.join(APPDATA_DIR, "wallpaper.log"), "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {msg}\n")
    except Exception:
        pass


class DesktopLayerInjector:
    """Creates/attaches a pure Win32 child HWND behind desktop icons across Win10 & Win11 24H2/25H2."""

    @staticmethod
    def _find_top_workerw() -> int | None:
        result_holder: list[int] = []

        def _enum_cb(hwnd, _lp):
            defview = _user32.FindWindowExW(hwnd, None, "SHELLDLL_DefView", None)
            if defview:
                worker = _user32.FindWindowExW(None, hwnd, "WorkerW", None)
                if worker:
                    result_holder.append(worker)
                    return False
            return True

        _user32.EnumWindows(WNDENUMPROC(_enum_cb), 0)
        return result_holder[0] if result_holder else None

    @classmethod
    def resolve_desktop_target(cls) -> tuple[str, int | None, int | None]:
        """Return (mode, parent_hwnd, z_after_hwnd) for desktop wallpaper embedding."""
        progman = _user32.FindWindowW("Progman", None)
        if not progman:
            return "no_progman", None, None

        res = ctypes.c_size_t(0)
        _user32.SendMessageTimeoutW(progman, 0x052C, 0xD, 1, SMTO_NORMAL, 1000, ctypes.byref(res))

        worker_child = _user32.FindWindowExW(progman, None, "WorkerW", None)
        defview_direct = _user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)

        if not worker_child and not defview_direct:
            _user32.SendMessageTimeoutW(progman, 0x052C, 0, 0, SMTO_NORMAL, 800, ctypes.byref(res))
            worker_child = _user32.FindWindowExW(progman, None, "WorkerW", None)
            defview_direct = _user32.FindWindowExW(progman, None, "SHELLDLL_DefView", None)

        # Tier 1: Win11 24H2 / 25H2 Raised Desktop has WorkerW INSIDE Progman below SHELLDLL_DefView
        if worker_child:
            if defview_direct:
                _user32.SetWindowPos(
                    worker_child, defview_direct, 0, 0, 0, 0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE,
                )
            return "win11_progman_workerw", worker_child, None

        # Tier 2: Classic Win10 / <=23H2 top-level WorkerW sibling behind DefView
        top_workerw = cls._find_top_workerw()
        if top_workerw:
            return "win10_workerw", top_workerw, None

        # Tier 3: Direct child of Progman immediately after SHELLDLL_DefView
        if defview_direct:
            return "win11_progman_child", progman, defview_direct

        return "no_target", None, None

    @classmethod
    def create_native_host(cls, phys_rect: QRect) -> tuple[int | None, str, int | None, int | None]:
        """Create a dedicated Win32 child window embedded cleanly in desktop layer."""
        mode, parent_hwnd, z_after = cls.resolve_desktop_target()
        if not parent_hwnd:
            _log_wp(f"resolve_desktop_target failed: {mode}")
            return None, mode, None, None

        p_rect = wintypes.RECT()
        _user32.GetWindowRect(parent_hwnd, ctypes.byref(p_rect))
        rel_x = phys_rect.x() - p_rect.left
        rel_y = phys_rect.y() - p_rect.top

        hwnd = _user32.CreateWindowExW(
            WS_EX_TRANSPARENT | WS_EX_NOACTIVATE,
            "STATIC",
            "OriginWallpaperHost",
            WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS | WS_CLIPCHILDREN,
            rel_x, rel_y, max(1, phys_rect.width()), max(1, phys_rect.height()),
            parent_hwnd,
            None,
            None,
            None,
        )
        if not hwnd:
            _log_wp(f"CreateWindowExW failed in mode={mode}")
            return None, "create_failed", None, None

        cls.reposition(hwnd, phys_rect, parent_hwnd, z_after)
        _log_wp(f"Native host created mode={mode} hwnd={hwnd} parent={parent_hwnd} rect={rel_x},{rel_y},{phys_rect.width()}x{phys_rect.height()}")
        return int(hwnd), mode, parent_hwnd, z_after

    @staticmethod
    def reposition(host_hwnd: int, phys_rect: QRect, parent_hwnd: int | None, z_after_hwnd: int | None):
        if not host_hwnd or not parent_hwnd:
            return
        p_rect = wintypes.RECT()
        _user32.GetWindowRect(parent_hwnd, ctypes.byref(p_rect))
        rel_x = phys_rect.x() - p_rect.left
        rel_y = phys_rect.y() - p_rect.top
        if z_after_hwnd:
            _user32.SetWindowPos(
                host_hwnd, z_after_hwnd, rel_x, rel_y, max(1, phys_rect.width()), max(1, phys_rect.height()),
                SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )
        else:
            _user32.SetWindowPos(
                host_hwnd, None, rel_x, rel_y, max(1, phys_rect.width()), max(1, phys_rect.height()),
                SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )

    @staticmethod
    def refresh_desktop():
        progman = _user32.FindWindowW("Progman", None)
        if progman:
            _user32.RedrawWindow(progman, None, None, RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN)


class VideoBackend(QObject):
    """Abstract video playback interface for wallpaper backends."""

    def load_and_play(self, path: str, logical_rect: QRect, phys_rect: QRect) -> bool: ...
    def play(self): ...
    def pause(self): ...
    def set_muted(self, muted: bool): ...
    def set_volume(self, vol_0_to_100: int): ...
    def set_rects(self, logical_rect: QRect, phys_rect: QRect): ...
    def stop_and_destroy(self): ...


class MpvVideoBackend(VideoBackend):
    """Hardware-accelerated open-source mpv wallpaper player with Win32 --wid & JSON IPC."""

    def __init__(self, mpv_exe: str, parent=None):
        super().__init__(parent)
        self._mpv_exe = mpv_exe
        self._proc: subprocess.Popen | None = None
        self._host_hwnd: int | None = None
        self._parent_hwnd: int | None = None
        self._z_after: int | None = None
        self._pipe_path = rf"\\.\pipe\origin_mpv_{os.getpid()}_{id(self)}"
        self._muted = True
        self._volume = 0
        self._current_path = ""
        self._mode = ""

    def _send_ipc(self, command: list):
        if self._proc is None or self._proc.poll() is not None:
            return
        payload = (json.dumps({"command": command}) + "\n").encode("utf-8")

        def _write():
            try:
                handle = _kernel32.CreateFileW(
                    self._pipe_path, GENERIC_WRITE, 0, None, OPEN_EXISTING, 0, None
                )
                if handle == INVALID_HANDLE_VALUE or not handle:
                    return
                try:
                    written = wintypes.DWORD(0)
                    _kernel32.WriteFile(handle, payload, len(payload), ctypes.byref(written), None)
                finally:
                    _kernel32.CloseHandle(handle)
            except Exception:
                pass

        threading.Thread(target=_write, daemon=True).start()

    def load_and_play(self, path: str, logical_rect: QRect, phys_rect: QRect) -> bool:
        if not path or not os.path.exists(path) or not os.path.exists(self._mpv_exe):
            return False

        if self._host_hwnd is None:
            hwnd, mode, p_hwnd, z_after = DesktopLayerInjector.create_native_host(phys_rect)
            if not hwnd:
                return False
            self._host_hwnd = hwnd
            self._mode = mode
            self._parent_hwnd = p_hwnd
            self._z_after = z_after
        else:
            DesktopLayerInjector.reposition(self._host_hwnd, phys_rect, self._parent_hwnd, self._z_after)

        if self._proc is not None and self._proc.poll() is None:
            if path != self._current_path:
                self._current_path = path
                self._send_ipc(["loadfile", path, "replace"])
            self._send_ipc(["set_property", "pause", False])
            self._send_ipc(["set_property", "mute", self._muted])
            self._send_ipc(["set_property", "volume", self._volume])
            return True

        self._current_path = path
        args = [
            self._mpv_exe,
            f"--wid={self._host_hwnd}",
            "--no-config",
            "--loop-file=inf",
            "--panscan=1.0",
            "--keepaspect=yes",
            "--vo=gpu",
            "--gpu-api=d3d11",
            "--hwdec=no",
            "--cache=no",
            "--demuxer-max-bytes=2MiB",
            "--demuxer-max-back-bytes=512KiB",
            "--scale=bilinear",
            "--dscale=bilinear",
            "--tscale=linear",
            "--sub=no",
            "--vd-lavc-threads=2",
            "--no-osc",
            "--no-osd-bar",
            "--no-input-default-bindings",
            "--input-media-keys=no",
            "--media-controls=no",
            "--cursor-autohide=no",
            "--stop-screensaver=no",
            f"--mute={'yes' if self._muted else 'no'}",
            f"--volume={self._volume}",
            f"--input-ipc-server={self._pipe_path}",
            path,
        ]
        try:
            self._proc = subprocess.Popen(
                args,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            )
            _log_wp(f"mpv started pid={self._proc.pid} file={path}")
            return True
        except Exception as e:
            _log_wp(f"mpv spawn error: {e}")
            return False

    def set_rects(self, logical_rect: QRect, phys_rect: QRect):
        if self._host_hwnd:
            DesktopLayerInjector.reposition(self._host_hwnd, phys_rect, self._parent_hwnd, self._z_after)

    def is_alive(self) -> bool:
        return bool(self._host_hwnd and self._proc is not None and self._proc.poll() is None)

    def play(self):
        self._send_ipc(["set_property", "pause", False])

    def pause(self):
        self._send_ipc(["set_property", "pause", True])

    def set_muted(self, muted: bool):
        self._muted = muted
        self._send_ipc(["set_property", "mute", muted])

    def set_volume(self, vol_0_to_100: int):
        self._volume = max(0, min(100, vol_0_to_100))
        self._send_ipc(["set_property", "volume", self._volume])

    def stop_and_destroy(self):
        if self._proc is not None:
            try:
                if self._proc.poll() is None:
                    self._proc.terminate()
                    self._proc.wait(timeout=1.5)
            except Exception:
                try:
                    self._proc.kill()
                except Exception:
                    pass
            self._proc = None
        if self._host_hwnd:
            try:
                _user32.DestroyWindow(self._host_hwnd)
            except Exception:
                pass
        self._host_hwnd = None
        self._parent_hwnd = None
        self._z_after = None
        self._current_path = ""
        DesktopLayerInjector.refresh_desktop()


class QtVideoBackend(VideoBackend):
    """Fallback PyQt6-Multimedia player embedded inside native Win32 desktop host HWND."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._host_hwnd: int | None = None
        self._parent_hwnd: int | None = None
        self._z_after: int | None = None
        self._widget: QWidget | None = None
        self._player = None
        self._audio = None
        self._video = None
        self._muted = True
        self._volume = 0
        self._current_path = ""

    def load_and_play(self, path: str, logical_rect: QRect, phys_rect: QRect) -> bool:
        if not _ensure_qt_multimedia() or not path or not os.path.exists(path):
            return False
        if self._host_hwnd is None:
            hwnd, _mode, p_hwnd, z_after = DesktopLayerInjector.create_native_host(phys_rect)
            if not hwnd:
                return False
            self._host_hwnd = hwnd
            self._parent_hwnd = p_hwnd
            self._z_after = z_after

        if self._widget is None:
            self._widget = QWidget()
            self._widget.setWindowFlags(Qt.WindowType.FramelessWindowHint)
            self._widget.setStyleSheet("background: #000000;")
            lay = QVBoxLayout(self._widget)
            lay.setContentsMargins(0, 0, 0, 0)
            self._video = QVideoWidget(self._widget)
            self._video.setAspectRatioMode(Qt.AspectRatioMode.KeepAspectRatioByExpanding)
            lay.addWidget(self._video)

            self._audio = QAudioOutput(self._widget)
            self._audio.setMuted(self._muted)
            self._audio.setVolume(self._volume / 100.0)

            self._player = QMediaPlayer(self._widget)
            self._player.setAudioOutput(self._audio)
            self._player.setVideoOutput(self._video)
            self._player.setLoops(QMediaPlayer.Loops.Infinite)

            self._widget.setGeometry(0, 0, max(1, logical_rect.width()), max(1, logical_rect.height()))
            self._widget.show()
            q_hwnd = int(self._widget.winId())
            style = _user32.GetWindowLongPtrW(q_hwnd, GWL_STYLE)
            _user32.SetWindowLongPtrW(q_hwnd, GWL_STYLE, (style & ~WS_POPUP) | WS_CHILD | WS_VISIBLE)
            _user32.SetParent(q_hwnd, self._host_hwnd)
            _user32.SetWindowPos(
                q_hwnd, None, 0, 0, max(1, phys_rect.width()), max(1, phys_rect.height()),
                SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED | SWP_SHOWWINDOW,
            )
        else:
            DesktopLayerInjector.reposition(self._host_hwnd, phys_rect, self._parent_hwnd, self._z_after)
            q_hwnd = int(self._widget.winId())
            _user32.SetWindowPos(
                q_hwnd, None, 0, 0, max(1, phys_rect.width()), max(1, phys_rect.height()),
                SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW,
            )

        if path != self._current_path:
            self._current_path = path
            self._player.setSource(QUrl.fromLocalFile(path))
        self._player.play()
        return True

    def set_rects(self, logical_rect: QRect, phys_rect: QRect):
        if self._host_hwnd:
            DesktopLayerInjector.reposition(self._host_hwnd, phys_rect, self._parent_hwnd, self._z_after)
            if self._widget is not None:
                _user32.SetWindowPos(
                    int(self._widget.winId()), None, 0, 0,
                    max(1, phys_rect.width()), max(1, phys_rect.height()),
                    SWP_NOZORDER | SWP_NOACTIVATE | SWP_SHOWWINDOW,
                )

    def is_alive(self) -> bool:
        return bool(self._host_hwnd and self._player is not None)

    def play(self):
        if self._player is not None and self._current_path:
            if self._player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                self._player.play()

    def pause(self):
        if self._player is not None:
            if self._player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                self._player.pause()

    def set_muted(self, muted: bool):
        self._muted = muted
        if self._audio is not None:
            self._audio.setMuted(muted)

    def set_volume(self, vol_0_to_100: int):
        self._volume = max(0, min(100, vol_0_to_100))
        if self._audio is not None:
            self._audio.setVolume(self._volume / 100.0)

    def stop_and_destroy(self):
        if self._player is not None:
            try:
                self._player.stop()
                self._player.setSource(QUrl())
            except Exception:
                pass
        if self._widget is not None:
            try:
                _user32.SetParent(int(self._widget.winId()), None)
                self._widget.close()
                self._widget.deleteLater()
            except Exception:
                pass
        if self._host_hwnd:
            try:
                _user32.DestroyWindow(self._host_hwnd)
            except Exception:
                pass
        self._widget = None
        self._player = None
        self._audio = None
        self._video = None
        self._host_hwnd = None
        self._parent_hwnd = None
        self._z_after = None
        self._current_path = ""
        DesktopLayerInjector.refresh_desktop()


class ThumbnailGenerator(QObject):
    """Generates 320x180 JPG thumbnails quickly via ffmpeg (or Qt VideoSink fallback)."""

    thumbnail_ready = pyqtSignal(str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._jobs: list[tuple[str, str]] = []
        self._busy = False
        self._player = None
        self._sink = None
        self._active_job: tuple[str, str] | None = None
        self._frames_seen = 0
        self._ffmpeg = find_ffmpeg_exe()
        self._timeout = QTimer(self)
        self._timeout.setSingleShot(True)
        self._timeout.setInterval(4000)
        self._timeout.timeout.connect(self._finish_job)

    def request(self, video_path: str):
        ensure_appdata_dirs()
        digest = hashlib.sha1(video_path.encode("utf-8", errors="ignore")).hexdigest()[:12]
        thumb_path = os.path.join(WALLPAPER_THUMBS_DIR, f"{digest}.jpg")
        if os.path.exists(thumb_path):
            self.thumbnail_ready.emit(video_path, thumb_path)
            return

        if self._ffmpeg:
            def _ff_run():
                try:
                    for ss in ("00:00:01", "00:00:00"):
                        subprocess.run(
                            [
                                self._ffmpeg, "-y", "-ss", ss, "-i", video_path,
                                "-frames:v", "1",
                                "-vf", "scale=320:180:force_original_aspect_ratio=increase,crop=320:180",
                                "-q:v", "3", thumb_path,
                            ],
                            capture_output=True, timeout=6, creationflags=NO_WINDOW,
                        )
                        if os.path.exists(thumb_path) and os.path.getsize(thumb_path) > 0:
                            self.thumbnail_ready.emit(video_path, thumb_path)
                            break
                except Exception:
                    pass
            threading.Thread(target=_ff_run, daemon=True).start()
            return

        if not _ensure_qt_multimedia():
            return
        self._jobs.append((video_path, thumb_path))
        self._pump()

    def _pump(self):
        if not _ensure_qt_multimedia() or self._busy or not self._jobs:
            return
        self._busy = True
        self._frames_seen = 0
        self._active_job = self._jobs.pop(0)
        vpath, _ = self._active_job

        if self._player is None:
            self._sink = QVideoSink(self)
            self._sink.videoFrameChanged.connect(self._on_frame)
            self._player = QMediaPlayer(self)
            self._player.setVideoSink(self._sink)

        self._player.setSource(QUrl.fromLocalFile(vpath))
        self._player.play()
        self._timeout.start()

    @staticmethod
    def _is_non_black(img: QImage) -> bool:
        tiny = img.scaled(16, 9)
        total = 0
        for y in range(tiny.height()):
            for x in range(tiny.width()):
                c = tiny.pixelColor(x, y)
                total += c.red() + c.green() + c.blue()
        return (total / float(max(1, tiny.width() * tiny.height() * 3))) > 6.0

    def _on_frame(self, frame):
        if not self._busy or not self._active_job or not frame.isValid():
            return
        img: QImage = frame.toImage()
        if img.isNull():
            return
        self._frames_seen += 1
        if self._frames_seen < 4 and not self._is_non_black(img):
            return
        vpath, tpath = self._active_job
        scaled = img.scaled(320, 180, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        scaled.save(tpath, "JPG", 88)
        self._finish_job(emit_pair=(vpath, tpath))

    def _finish_job(self, emit_pair: tuple[str, str] | None = None):
        self._timeout.stop()
        if self._player is not None:
            self._player.stop()
            self._player.setSource(QUrl())
        self._busy = False
        self._active_job = None
        if emit_pair:
            self.thumbnail_ready.emit(*emit_pair)
        self._pump()


class WallpaperEngine(QObject):
    """Coordinates live wallpaper playback (mpv preferred, Qt fallback), monitor targeting, and auto-pause."""

    state_changed = pyqtSignal(dict)
    thumbnail_ready = pyqtSignal(str, str)
    _proxy_ready = pyqtSignal(str, str)

    def __init__(self, display_mgr: DisplayManager, cfg: dict, parent=None):
        super().__init__(parent)
        self._display = display_mgr
        self._cfg = cfg
        self._mpv_exe = find_mpv_exe()
        self._ffmpeg_exe = find_ffmpeg_exe()
        self._backend_name = "mpv" if self._mpv_exe else ("qt" if _ensure_qt_multimedia() else "none")
        self._backend: VideoBackend = (
            MpvVideoBackend(self._mpv_exe, self) if self._mpv_exe else QtVideoBackend(self)
        )
        self._thumbs = ThumbnailGenerator(self)
        self._thumbs.thumbnail_ready.connect(self._on_thumb_ready)
        self._proxy_ready.connect(self._on_proxy_ready)
        self._proxy_inflight: set[str] = set()
        self._fg_state = "desktop"
        self._manual_paused = False
        self.force_play_override = False
        self._is_playing = False
        self._pause_reason = "Idle"
        self._last_emitted_sig: tuple | None = None

        self._display.primary_geometry_changed.connect(lambda _g: self._reposition())

        self._battery_timer = QTimer(self)
        self._battery_timer.setInterval(5000)
        self._battery_timer.timeout.connect(self._evaluate_auto_pause)
        self._battery_timer.start()

        self._reclaim_timer = QTimer(self)
        self._reclaim_timer.setSingleShot(True)
        self._reclaim_timer.setInterval(15000)
        self._reclaim_timer.timeout.connect(self._reclaim_paused_backend)

    def _wcfg(self) -> dict:
        return self._cfg["wallpaper"]

    @staticmethod
    def _proxy_path_for(path: str) -> str:
        cache_dir = os.path.join(APPDATA_DIR, "wallpapers", "cache")
        os.makedirs(cache_dir, exist_ok=True)
        digest = hashlib.sha1(path.encode("utf-8", errors="ignore")).hexdigest()[:12]
        return os.path.join(cache_dir, f"{digest}_1080p.mp4")

    def _resolve_play_path(self, path: str, phys_rect: QRect) -> str:
        """Use cached 1080p loop for >1080p videos on <=1920p displays; transcode in background if needed."""
        if not path or not os.path.exists(path) or not self._ffmpeg_exe:
            return path
        if phys_rect.width() > 2560:
            return path
        proxy = self._proxy_path_for(path)
        if os.path.exists(proxy) and os.path.getsize(proxy) > 0:
            return proxy
        if path not in self._proxy_inflight:
            self._proxy_inflight.add(path)
            threading.Thread(target=self._build_1080p_proxy, args=(path, proxy), daemon=True).start()
        return path

    def _build_1080p_proxy(self, src: str, dst: str):
        try:
            ffprobe = os.path.join(os.path.dirname(self._ffmpeg_exe), "ffprobe.exe")
            if not os.path.exists(ffprobe):
                ffprobe = shutil.which("ffprobe") or ""
            w = 0
            if ffprobe:
                r = subprocess.run(
                    [ffprobe, "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width", "-of", "csv=p=0", src],
                    capture_output=True, text=True, timeout=4, creationflags=NO_WINDOW,
                )
                w = int((r.stdout or "0").strip().splitlines()[0] or "0")
            else:
                r = subprocess.run(
                    [self._ffmpeg_exe, "-i", src],
                    capture_output=True, text=True, timeout=4, creationflags=NO_WINDOW,
                )
                m = re.search(r",\s*(\d{3,5})x\d{3,5}", r.stderr or "")
                if m:
                    w = int(m.group(1))
            if w and w <= 1920:
                return
            tmp = dst[:-4] + ".tmp.mp4"
            res = subprocess.run(
                [
                    self._ffmpeg_exe, "-y", "-i", src,
                    "-vf", "scale=1920:1080:force_original_aspect_ratio=decrease",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", "-c:a", "copy", tmp,
                ],
                capture_output=True, timeout=180, creationflags=NO_WINDOW,
            )
            if res.returncode == 0 and os.path.exists(tmp) and os.path.getsize(tmp) > 0:
                os.replace(tmp, dst)
                self._proxy_ready.emit(src, dst)
            elif os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        finally:
            self._proxy_inflight.discard(src)

    def _on_proxy_ready(self, src: str, dst: str):
        wc = self._wcfg()
        if wc.get("enabled") and wc.get("active_path") == src and self._is_playing:
            l_rect, p_rect = self._target_rects()
            self._backend.load_and_play(dst, l_rect, p_rect)

    def _reclaim_paused_backend(self):
        alive = self._backend.is_alive() if hasattr(self._backend, "is_alive") else bool(getattr(self._backend, "_host", None))
        if not self._is_playing and alive:
            self._backend.stop_and_destroy()
            _log_wp("Wallpaper backend reclaimed to 0 MB during extended pause")

    def _target_rects(self) -> tuple[QRect, QRect]:
        mon = self._wcfg().get("monitor", "primary")
        if mon == "all":
            l_rect = QRect()
            for g in self._display.all_geometries():
                l_rect = l_rect.united(g)
            p_rect = QRect()
            for pg in self._display.all_physical_geometries():
                p_rect = p_rect.united(pg)
            return (
                l_rect if not l_rect.isNull() else self._display.primary_geometry(),
                p_rect if not p_rect.isNull() else self._display.primary_physical_geometry(),
            )
        if mon == "secondary":
            return self._display.secondary_geometry(), self._display.secondary_physical_geometry()
        return self._display.primary_geometry(), self._display.primary_physical_geometry()

    def start_if_enabled(self):
        wc = self._wcfg()
        if wc.get("enabled") and wc.get("active_path") and os.path.exists(wc["active_path"]):
            self._manual_paused = False
            self._backend.set_muted(wc.get("muted", True))
            self._backend.set_volume(wc.get("volume", 0))
            l_rect, p_rect = self._target_rects()
            play_path = self._resolve_play_path(wc["active_path"], p_rect)
            ok = self._backend.load_and_play(play_path, l_rect, p_rect)
            self._is_playing = ok
            self._pause_reason = "Playing" if ok else "Desktop N/A"
            self._evaluate_auto_pause()

    def add_to_library(self, path: str) -> bool:
        if not path or not os.path.exists(path):
            return False
        wc = self._wcfg()
        lib = wc.setdefault("library", [])
        if not any(item.get("path") == path for item in lib):
            lib.append({"path": path, "name": os.path.basename(path), "thumb": ""})
        self._thumbs.request(path)
        self.set_active_wallpaper(path)
        return True

    def _on_thumb_ready(self, video_path: str, thumb_path: str):
        for item in self._wcfg().get("library", []):
            if item.get("path") == video_path:
                item["thumb"] = thumb_path
        self.thumbnail_ready.emit(video_path, thumb_path)

    def set_active_wallpaper(self, path: str):
        if not path or not os.path.exists(path):
            return
        wc = self._wcfg()
        wc["enabled"] = True
        wc["active_path"] = path
        self._manual_paused = False
        self.force_play_override = True
        self.start_if_enabled()

    def remove_from_library(self, path: str):
        wc = self._wcfg()
        wc["library"] = [it for it in wc.get("library", []) if it.get("path") != path]
        if wc.get("active_path") == path:
            self.restore_static()
        else:
            self._emit_state(force=True)

    def toggle_play_pause(self):
        wc = self._wcfg()
        if not wc.get("enabled"):
            if wc.get("active_path") and os.path.exists(wc["active_path"]):
                self.set_active_wallpaper(wc["active_path"])
            return
        if self._is_playing:
            self._manual_paused = True
            self.force_play_override = False
            self._backend.pause()
            self._is_playing = False
            self._pause_reason = "Paused: Manual"
            if not self._reclaim_timer.isActive():
                self._reclaim_timer.start()
            self._emit_state()
        else:
            self._manual_paused = False
            self.force_play_override = True
            self._reclaim_timer.stop()
            self._evaluate_auto_pause()

    def set_muted(self, muted: bool):
        self._wcfg()["muted"] = muted
        self._backend.set_muted(muted)
        self._emit_state()

    def set_volume(self, vol: int):
        self._wcfg()["volume"] = vol
        if vol > 0 and self._wcfg().get("muted"):
            self._wcfg()["muted"] = False
            self._backend.set_muted(False)
        self._backend.set_volume(vol)
        self._emit_state()

    def set_monitor_target(self, target: str):
        if target not in ("primary", "secondary", "all"):
            target = "primary"
        self._wcfg()["monitor"] = target
        self._reposition()
        self._emit_state()

    def set_rule(self, key: str, value: bool):
        self._wcfg()[key] = value
        self.force_play_override = False
        self._evaluate_auto_pause()

    def on_foreground_state(self, fg_state: str):
        if fg_state != self._fg_state:
            self.force_play_override = False
        self._fg_state = fg_state
        self._evaluate_auto_pause()

    def _evaluate_auto_pause(self):
        wc = self._wcfg()
        if not wc.get("enabled") or not wc.get("active_path"):
            self._is_playing = False
            self._pause_reason = "Disabled"
            self._emit_state()
            return
        if self._manual_paused:
            self._is_playing = False
            self._pause_reason = "Paused: Manual"
            self._emit_state()
            return

        pause_reason = ""
        if not self.force_play_override:
            if wc.get("pause_on_fullscreen", True) and self._fg_state in ("fullscreen", "d3d_fullscreen"):
                pause_reason = "Paused: Fullscreen"
            elif wc.get("pause_on_maximized", True) and self._fg_state == "maximized":
                pause_reason = "Paused: Maximized"
            elif wc.get("pause_on_battery", False):
                bat = psutil.sensors_battery()
                if bat and not bat.power_plugged:
                    pause_reason = "Paused: Battery"

        if pause_reason:
            self._backend.pause()
            self._is_playing = False
            self._pause_reason = pause_reason
            alive = self._backend.is_alive() if hasattr(self._backend, "is_alive") else bool(getattr(self._backend, "_host", None))
            if alive and not self._reclaim_timer.isActive():
                self._reclaim_timer.start()
        else:
            self._reclaim_timer.stop()
            alive = self._backend.is_alive() if hasattr(self._backend, "is_alive") else bool(getattr(self._backend, "_host", None))
            if not alive:
                l_rect, p_rect = self._target_rects()
                play_path = self._resolve_play_path(wc["active_path"], p_rect)
                ok = self._backend.load_and_play(play_path, l_rect, p_rect)
                self._is_playing = ok
                self._pause_reason = "Playing" if ok else "Desktop N/A"
            else:
                self._backend.play()
                self._is_playing = True
                self._pause_reason = "Playing"
        self._emit_state()

    def _reposition(self):
        if self._wcfg().get("enabled") and self._wcfg().get("active_path"):
            l_rect, p_rect = self._target_rects()
            self._backend.set_rects(l_rect, p_rect)

    def _emit_state(self, force: bool = False):
        wc = self._wcfg()
        payload = {
            "enabled": wc.get("enabled", False),
            "active_path": wc.get("active_path", ""),
            "playing": self._is_playing,
            "pause_reason": self._pause_reason,
            "monitor": wc.get("monitor", "primary"),
            "muted": wc.get("muted", True),
            "volume": wc.get("volume", 0),
            "has_multimedia": bool(self._mpv_exe or self._backend_name != "none"),
            "backend": self._backend_name,
        }
        sig = tuple(payload.items())
        if force or sig != self._last_emitted_sig:
            self._last_emitted_sig = sig
            self.state_changed.emit(payload)

    def restore_static(self):
        self._wcfg()["enabled"] = False
        self._wcfg()["active_path"] = ""
        self._is_playing = False
        self._pause_reason = "Disabled"
        self._backend.stop_and_destroy()
        self._emit_state(force=True)

    def shutdown(self):
        self._reclaim_timer.stop()
        self._battery_timer.stop()
        self._backend.stop_and_destroy()
