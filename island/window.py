"""Origin Island v3 — Liquid Glass Notch & Desktop Ecosystem (NotchPixel-style)."""

import ctypes
from ctypes import wintypes
from datetime import datetime
import os
import subprocess
import sys
import threading
import time
import traceback

from PyQt6.QtCore import (
    QAbstractNativeEventFilter, QEasingCurve, QPoint, QPropertyAnimation,
    QRect, QRectF, QSize, Qt, QTimer, pyqtSignal
)
from PyQt6.QtGui import (
    QAction, QColor, QCursor, QFont, QFontMetrics, QIcon, QKeyEvent,
    QPainter, QPainterPath, QPixmap
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QGridLayout,
    QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QScrollArea,
    QSizePolicy, QStackedWidget, QSystemTrayIcon, QTextEdit, QVBoxLayout, QWidget
)

from .backend import (
    HAS_SBC, NO_WINDOW, AudioController, apply_gamma_all_displays,
    format_duration, get_desktop_tag, get_initial_brightness, lock_workstation,
    restart_workstation, set_brightness_value, set_coffee_awake,
    shutdown_workstation, sleep_workstation, trigger_clipboard_history, trigger_snip,
)
from .config import DATA_DIR, ensure_appdata_dirs, load_config, save_config
from .display import AppBarManager, DisplayManager, WindowAwarenessMonitor, set_click_through
from .glass import apply_glass_backdrop, bring_window_to_front, trim_process_working_set
from .icons import svg_icon, svg_pixmap
from .theme import BASE_STYLESHEET, DEFAULT_ACCENT
from .wallpaper import WallpaperEngine
from .widgets import (
    ActionTile, CalendarBentoCard, DraggableBentoCard, DropChipWidget,
    EyedropperOverlay, FocusRingWidget, IdleEyesWidget, ThickLiquidSlider,
    ToggleSwitch, TopNavStrip, VitalGauge, WallpaperCard, WaveformVisualizer,
    build_notch_path, extract_accent_color, paint_notch_surface,
)
from .workers import (
    BluetoothController, ClipboardMonitor, LyricsWorker, MediaWorker,
    TelemetryWorker, VpnController, WeatherWorker, WifiScanWorker,
)

WM_HOTKEY = 0x0312
WM_DISPLAYCHANGE = 0x007E
WM_DPICHANGED = 0x02E0
HOTKEY_ID = 101
HOTKEY_ID_ALT = 102
HOTKEY_ID_MIC = 103
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20

_user32 = ctypes.windll.user32
_user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
_user32.RegisterHotKey.restype = wintypes.BOOL
_user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
_user32.UnregisterHotKey.restype = wintypes.BOOL


class _NativeEventFilter(QAbstractNativeEventFilter):
    """Handles global hotkeys (Ctrl+Alt+Q, Alt+Space, Ctrl+Alt+M) and DPI/display changes."""

    def __init__(self, on_toggle, on_mic, on_display_change):
        super().__init__()
        self._on_toggle = on_toggle
        self._on_mic = on_mic
        self._on_display_change = on_display_change

    def nativeEventFilter(self, eventType, message):
        try:
            if eventType == b"windows_generic_MSG" and message is not None:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    if msg.wParam in (HOTKEY_ID, HOTKEY_ID_ALT):
                        self._on_toggle()
                        return True, 0
                    if msg.wParam == HOTKEY_ID_MIC:
                        self._on_mic()
                        return True, 0
                if msg.message in (WM_DISPLAYCHANGE, WM_DPICHANGED):
                    self._on_display_change()
        except Exception:
            pass
        return False, 0


class OriginIslandWindow(QWidget):
    """Liquid Glass Dynamic Notch / Floating Island & Desktop Ecosystem for Windows 10 & 11."""

    def __init__(self, app: QApplication):
        super().__init__()
        self._app = app
        self.cfg = load_config()
        self.audio = AudioController()
        self.display_mgr = DisplayManager(app, self)
        self.appbar_mgr = AppBarManager(self.display_mgr)
        self.awareness = WindowAwarenessMonitor(self.display_mgr, self)

        # Runtime state
        self.is_expanded = False
        self.is_stealth = False
        self.is_pinned = False
        self.is_hud = False
        self.coffee_enabled = False
        self.pomodoro_running = False
        self.pomodoro_mins = 25
        self.pomodoro_total_secs = 25 * 60
        self.pomodoro_secs = 25 * 60
        self.gamma_mode = 0
        self.active_media_session = False
        self.media_is_playing = False
        self._media_pos = 0.0
        self._media_duration = 0.0
        self._seek_guard_until = 0.0
        self._current_track_key = ""
        self._synced_lyrics: list[tuple[float, str]] = []
        self._plain_lyrics: list[str] = []
        self._active_lyric_idx = -1
        self._menu_open = False
        self._dialog_open = False
        self._pending_bri: int | None = None
        self._bri_lock = threading.Lock()
        self._hotkey_registered = False
        self._alt_hotkey_registered = False
        self._mic_hotkey_registered = False
        self.wifi_worker: WifiScanWorker | None = None
        self._drive_gauges: list[VitalGauge] = []
        self._accent_color = QColor(DEFAULT_ACCENT)
        self._backdrop_pix: QPixmap | None = None
        self._weather_data: dict = {}
        self._weather_temp_str = ""
        self._shelf_files: list[str] = []
        self._eyedropper: EyedropperOverlay | None = None
        self._last_spk_pct: int | None = None
        self._last_spk_muted: bool | None = None
        self._last_mic_muted: bool | None = None
        self._settings_win = None
        self._tab_built: set[int] = set()
        self._last_media_data: dict | None = None
        self._last_telemetry_data: dict | None = None
        self._last_audio_state: tuple | None = None
        self._last_mic_state: tuple | None = None
        self._last_vpn_state: tuple | None = None
        self._last_bt_state: tuple | None = None
        self._last_clip_items: list = []
        self._last_wp_state: dict | None = None
        self._last_bri_pct: int = 50
        self._last_wifi_state: tuple | None = None
        self._last_drives: list[dict] = []
        self._last_art_pix: QPixmap | None = None
        self._last_trim_ts: float = 0.0

        # Geometry targets (NotchPixel sleek capsule proportions)
        self.compact_idle_w = 196
        self.compact_media_w = 320
        self.compact_hud_w = 264
        self.compact_h = 28
        self.stealth_w = 132
        self.stealth_h = 5
        self.expanded_w = 564
        self.expanded_h = 258

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMinimumSize(0, 0)
        self.setAcceptDrops(True)
        self.setStyleSheet(BASE_STYLESHEET)

        # Timers
        self.collapse_timer = QTimer(self)
        self.collapse_timer.setSingleShot(True)
        self.collapse_timer.timeout.connect(self._check_auto_collapse)

        self._bri_timer = QTimer(self)
        self._bri_timer.setSingleShot(True)
        self._bri_timer.setInterval(55)
        self._bri_timer.timeout.connect(self._flush_brightness)

        self._scratch_timer = QTimer(self)
        self._scratch_timer.setSingleShot(True)
        self._scratch_timer.setInterval(500)
        self._scratch_timer.timeout.connect(self._save_scratchpad)

        self._reveal_timer = QTimer(self)
        self._reveal_timer.setSingleShot(True)
        self._reveal_timer.timeout.connect(self._reveal_expanded_panel)

        self._hud_timer = QTimer(self)
        self._hud_timer.setSingleShot(True)
        self._hud_timer.timeout.connect(self._clear_mini_hud)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self.top_nav.status_badge.setText("●"))

        self.sec_timer = QTimer(self)
        self.sec_timer.timeout.connect(self._second_tick)
        self.sec_timer.start(1000)

        self.anim = QPropertyAnimation(self, b"geometry")
        self.anim.finished.connect(self._on_anim_finished)

        # Controllers & Companions
        self.vpn = VpnController(self)
        self.bluetooth = BluetoothController(self)
        self.lyrics = LyricsWorker(self)
        self.clipboard = ClipboardMonitor(self)
        self.weather = WeatherWorker(self.cfg, self)
        self.wallpaper = WallpaperEngine(self.display_mgr, self.cfg, self)
        self.phone_bridge = None

        # Lazy Desktop Companions (constructed only when enabled)
        self.floating_taskbar = None
        self.day_clock = None
        self.detached_weather = None
        self.detached_stats = None
        self.game_bar = None

        self._build_ui()
        self._wire_signals()
        self._apply_primary_geometry(self.display_mgr.primary_geometry(), animate=False)
        self._init_controllers()
        self._start_workers()
        self._register_global_hotkeys()
        self.awareness.start()
        self.wallpaper.start_if_enabled()
        self._sync_companions()
        QTimer.singleShot(2600, self._trim_memory)

    # ── Geometry & Liquid Glass Backdrop ─────────────────────────────
    def _target_rect_for_state(self, geo: QRect | None = None) -> QRect:
        if geo is None:
            geo = self.display_mgr.primary_geometry()
        app_cfg = self.cfg.get("appearance", {})
        is_island = app_cfg.get("shape", "notch") == "island"
        top_off = int(app_cfg.get("distance_from_top", 6)) if is_island else 0

        cx = geo.x() + geo.width() // 2
        y = geo.y() + top_off
        if self.is_expanded:
            return QRect(cx - self.expanded_w // 2, y, self.expanded_w, self.expanded_h)
        if self.is_stealth:
            return QRect(cx - self.stealth_w // 2, geo.y(), self.stealth_w, self.stealth_h)
        if self.is_hud:
            return QRect(cx - self.compact_hud_w // 2, y, self.compact_hud_w, self.compact_h)
        w = self.compact_media_w if self.active_media_session else self.compact_idle_w
        return QRect(cx - w // 2, y, w, self.compact_h)

    def _apply_primary_geometry(self, geo: QRect, animate: bool = False):
        target = self._target_rect_for_state(geo)
        if animate:
            self._animate_to(target, 200, QEasingCurve.Type.OutCubic)
        else:
            self.anim.stop()
            self.setGeometry(target)
        self._refresh_glass_backdrop()
        if self.cfg.get("appbar_reserve", False) and self.isVisible():
            self.appbar_mgr.register(self.compact_h)
        if self.game_bar is not None:
            self.game_bar._reposition()

    def _refresh_glass_backdrop(self):
        if not self.isVisible() or self.is_stealth:
            return
        app_cfg = self.cfg.get("appearance", {})
        dpr = self.display_mgr.primary_dpr()
        r = int(app_cfg.get("corner_radius", 24) if self.is_expanded else 14)
        apply_glass_backdrop(
            int(self.winId()),
            app_cfg.get("surface", "glass"),
            int(self.width() * dpr),
            int(self.height() * dpr),
            radius_px=r,
            blur_strength=int(app_cfg.get("blur_strength", 88)),
        )

    def _animate_to(self, target: QRect, duration_ms: int, curve: QEasingCurve | QEasingCurve.Type):
        self.anim.stop()
        self.anim.setDuration(duration_ms)
        self.anim.setEasingCurve(curve)
        self.anim.setStartValue(self.geometry())
        self.anim.setEndValue(target)
        self.anim.start()

    # ── UI Construction ──────────────────────────────────────────────
    def _build_ui(self):
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)

        self._build_compact_bar()
        self._build_expanded_panel()

        self.main_layout.addWidget(self.compact_bar)
        self.main_layout.addWidget(self.expanded_panel)
        self.expanded_panel.setVisible(False)
        self._sync_idle_style_ui()

    def _build_compact_bar(self):
        self.compact_bar = QWidget(self)
        self.compact_bar.setMinimumSize(0, 0)
        self.compact_bar.setFixedHeight(self.compact_h)
        lay = QHBoxLayout(self.compact_bar)
        lay.setContentsMargins(20, 0, 20, 0)
        lay.setSpacing(6)

        self.compact_stack = QStackedWidget()
        self.compact_stack.setMinimumSize(0, 0)

        # Page 0: Normal resting / media pill
        idle_w = QWidget()
        il = QHBoxLayout(idle_w)
        il.setContentsMargins(0, 0, 0, 0)
        il.setSpacing(6)

        self.compact_thumb = QLabel()
        self.compact_thumb.setFixedSize(18, 18)
        self.compact_thumb.setVisible(False)
        il.addWidget(self.compact_thumb)

        self.compact_eyes = IdleEyesWidget()
        self.compact_eyes.setVisible(False)
        il.addWidget(self.compact_eyes)

        self.compact_title = QLabel(datetime.now().strftime("%I:%M %p"))
        self.compact_title.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        self.compact_title.setStyleSheet("color: #F8FAFC;")
        self.compact_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        il.addWidget(self.compact_title, 1)

        self.compact_focus = QLabel("")
        self.compact_focus.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        self.compact_focus.setStyleSheet("color: #F472B6; background: rgba(244,114,182,0.18); border-radius: 6px; padding: 1px 5px;")
        self.compact_focus.setVisible(False)
        il.addWidget(self.compact_focus)

        self.compact_wave = WaveformVisualizer()
        il.addWidget(self.compact_wave)
        self.compact_stack.addWidget(idle_w)

        # Page 1: Transient Mini HUD (Volume / Brightness / Mic Mute — 00:33 / 00:38)
        hud_w = QWidget()
        hl = QHBoxLayout(hud_w)
        hl.setContentsMargins(0, 0, 0, 0)
        hl.setSpacing(8)
        self.hud_icon = QLabel()
        self.hud_icon.setFixedSize(14, 14)
        hl.addWidget(self.hud_icon)

        self.hud_bar = QProgressBar()
        self.hud_bar.setFixedHeight(5)
        self.hud_bar.setRange(0, 100)
        self.hud_bar.setTextVisible(False)
        self.hud_bar.setStyleSheet(
            "QProgressBar { background: rgba(255,255,255,0.16); border: none; border-radius: 2px; }"
            "QProgressBar::chunk { background: #F8FAFC; border-radius: 2px; }"
        )
        hl.addWidget(self.hud_bar, 1)

        self.hud_lbl = QLabel("")
        self.hud_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.hud_lbl.setStyleSheet("color: #F8FAFC;")
        hl.addWidget(self.hud_lbl)
        self.compact_stack.addWidget(hud_w)

        lay.addWidget(self.compact_stack)

    def _build_expanded_panel(self):
        self.expanded_panel = QWidget(self)
        self.expanded_panel.setMinimumSize(0, 0)

        lay = QVBoxLayout(self.expanded_panel)
        lay.setContentsMargins(18, 6, 18, 10)
        lay.setSpacing(6)

        # Slim Single Top Icon Strip (NotchPixel 01:02 / 01:24)
        self.top_nav = TopNavStrip([
            ("grid", "Bento Widgets"),
            ("music", "Media Studio"),
            ("sliders", "Controls & App Mixer"),
            ("inbox", "Drop Shelf & Phone QR"),
            ("clipboard", "Clips, Eyedropper & Notes"),
            ("image", "Live Video Wallpaper"),
            ("activity", "System & Power"),
        ])
        self.top_nav.tab_selected.connect(self._on_tab_selected)
        self.top_nav.settings_clicked.connect(self._open_settings_window)
        self.top_nav.pin_clicked.connect(self._toggle_pin)
        lay.addWidget(self.top_nav)

        # Build Bento tab now; Tabs 1..6 stay lightweight placeholders until first opened
        self.pages = QStackedWidget()
        self.pages.setMinimumSize(0, 0)
        self.pages.addWidget(self._build_tab_bento())
        self._tab_built = {0}
        for _ in range(6):
            self.pages.addWidget(QWidget())
        lay.addWidget(self.pages, 1)

    def _ensure_tab_built(self, index: int):
        if index in self._tab_built:
            return
        builders = {
            1: self._build_tab_media,
            2: self._build_tab_controls,
            3: self._build_tab_shelf,
            4: self._build_tab_clips,
            5: self._build_tab_wallpaper,
            6: self._build_tab_system,
        }
        builder = builders.get(index)
        if builder is None:
            return
        widget = builder()
        old = self.pages.widget(index)
        self.pages.removeWidget(old)
        if old is not None:
            old.setParent(None)
            old.deleteLater()
        self.pages.insertWidget(index, widget)
        self._tab_built.add(index)

        # Hydrate newly constructed tab with cached state
        if index == 1:
            if self._last_media_data is not None:
                cached = dict(self._last_media_data)
                cached["track_changed"] = False
                self._on_media_updated(cached)
            if self._last_art_pix is not None:
                self.media_art.setPixmap(self._round_pixmap(self._last_art_pix, 56, 12))
            if self._synced_lyrics or self._plain_lyrics:
                self._on_lyrics_ready(self._current_track_key, self._synced_lyrics, self._plain_lyrics)
            if self._last_audio_state is not None:
                self._apply_audio_ui(*self._last_audio_state)
        elif index == 2:
            self.slider_bri.setValue(self._last_bri_pct)
            self._sync_mode_buttons()
            if self._last_audio_state is not None:
                self._apply_audio_ui(*self._last_audio_state)
            if self._last_mic_state is not None:
                self._apply_mic_ui(*self._last_mic_state)
            if self._last_vpn_state is not None:
                self._on_vpn_status(*self._last_vpn_state)
            if self._last_bt_state is not None:
                self._on_bt_state(*self._last_bt_state)
            if self._last_wifi_state is not None:
                self.tile_wifi.set_state(self._last_wifi_state[0], active=self._last_wifi_state[1])
            self._apply_night_light_ui(apply_gamma=False)
            self.btn_coffee_mini.setProperty("active", "true" if self.coffee_enabled else "false")
            self.btn_coffee_mini.style().unpolish(self.btn_coffee_mini)
            self.btn_coffee_mini.style().polish(self.btn_coffee_mini)
        elif index == 4 and self._last_clip_items:
            self._render_clipboard_items(self._last_clip_items)
        elif index == 5 and self._last_wp_state is not None:
            self._sync_wallpaper_ui(self._last_wp_state)
        elif index == 6 and self._last_telemetry_data is not None:
            self._on_telemetry_updated(self._last_telemetry_data)
            if self._last_drives:
                self._update_drive_gauges(self._last_drives)

    # ── Tab 0: Bento Dashboard (Calendar + Weather + Focus + Stats) ──
    def _build_tab_bento(self) -> QWidget:
        page = QWidget()
        root = QHBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        # Left Col: Month Calendar + Draggable Weather Tile
        left = QVBoxLayout()
        left.setSpacing(8)

        self.bento_calendar = CalendarBentoCard()
        left.addWidget(self.bento_calendar, 3)

        self.bento_weather = DraggableBentoCard()
        self.bento_weather.setToolTip("Click to refresh • Drag out onto desktop to pin widget")
        self.bento_weather.clicked.connect(self.weather.refresh)
        self.bento_weather.detach_requested.connect(self._detach_weather_at)
        wl = QHBoxLayout(self.bento_weather)
        wl.setContentsMargins(10, 6, 10, 6)
        wl.setSpacing(8)
        wcol = QVBoxLayout()
        wcol.setSpacing(0)
        self.bento_temp = QLabel("--°")
        self.bento_temp.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self.bento_temp.setStyleSheet("color: #F8FAFC;")
        wcol.addWidget(self.bento_temp)
        self.bento_cond = QLabel("Locating...")
        self.bento_cond.setFont(QFont("Segoe UI", 8))
        self.bento_cond.setStyleSheet("color: #CBD5E1;")
        wcol.addWidget(self.bento_cond)
        wl.addLayout(wcol, 1)

        wr = QVBoxLayout()
        wr.setSpacing(2)
        wr.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.bento_w_icon = QLabel()
        self.bento_w_icon.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.bento_w_icon.setPixmap(svg_pixmap("cloud", "#38BDF8", 16))
        wr.addWidget(self.bento_w_icon)
        self.bento_hl = QLabel("H --° L --°")
        self.bento_hl.setFont(QFont("Segoe UI", 7))
        self.bento_hl.setStyleSheet("color: #94A3B8;")
        wr.addWidget(self.bento_hl)
        wl.addLayout(wr)
        left.addWidget(self.bento_weather, 2)

        root.addLayout(left, 10)

        # Right Col: Focus Timer + Media Quick Strip + Draggable System Monitor Tile
        right = QVBoxLayout()
        right.setSpacing(8)

        focus_card = QFrame()
        focus_card.setObjectName("BentoTile")
        fl = QHBoxLayout(focus_card)
        fl.setContentsMargins(10, 7, 10, 7)
        fl.setSpacing(8)

        self.focus_ring = FocusRingWidget()
        self.focus_ring.setFixedSize(56, 56)
        self.focus_ring.clicked.connect(self._toggle_pomodoro)
        fl.addWidget(self.focus_ring)

        fcol = QVBoxLayout()
        fcol.setSpacing(3)
        ft = QLabel("Focus timer")
        ft.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        ft.setStyleSheet("color: #F8FAFC;")
        fcol.addWidget(ft)

        frow = QHBoxLayout()
        frow.setSpacing(4)
        self.btn_f_minus = QPushButton("-")
        self.btn_f_minus.setObjectName("ToolBtn")
        self.btn_f_minus.setFixedSize(22, 20)
        self.btn_f_minus.clicked.connect(lambda: self._adjust_pomodoro(-5))
        frow.addWidget(self.btn_f_minus)

        self.lbl_f_mins = QLabel("25m")
        self.lbl_f_mins.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.lbl_f_mins.setStyleSheet("color: #F472B6;")
        frow.addWidget(self.lbl_f_mins)

        self.btn_f_plus = QPushButton("+")
        self.btn_f_plus.setObjectName("ToolBtn")
        self.btn_f_plus.setFixedSize(22, 20)
        self.btn_f_plus.clicked.connect(lambda: self._adjust_pomodoro(5))
        frow.addWidget(self.btn_f_plus)

        self.btn_focus_start = self._make_circle_btn("play", 22, self._toggle_pomodoro, primary=True)
        frow.addWidget(self.btn_focus_start)
        btn_f_rst = self._make_circle_btn("refresh", 22, self._reset_pomodoro)
        frow.addWidget(btn_f_rst)
        fcol.addLayout(frow)
        fl.addLayout(fcol, 1)
        right.addWidget(focus_card)

        # Quick Media Mini Row inside Bento
        mini_m = QFrame()
        mini_m.setObjectName("BentoTile")
        ml = QHBoxLayout(mini_m)
        ml.setContentsMargins(10, 5, 10, 5)
        ml.setSpacing(8)
        self.home_art = QLabel()
        self.home_art.setFixedSize(30, 30)
        self.home_art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.home_art.setStyleSheet("background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #6366F1, stop:1 #EC4899); border-radius: 7px;")
        self.home_art.setPixmap(svg_pixmap("music", "#FFFFFF", 14))
        ml.addWidget(self.home_art)

        mi = QVBoxLayout()
        mi.setSpacing(0)
        self.home_title = QLabel("No Media Active")
        self.home_title.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.home_title.setStyleSheet("color: #F8FAFC;")
        mi.addWidget(self.home_title)
        self.home_artist = QLabel("Play audio in any app")
        self.home_artist.setFont(QFont("Segoe UI", 7))
        self.home_artist.setStyleSheet("color: #94A3B8;")
        mi.addWidget(self.home_artist)
        ml.addLayout(mi, 1)

        self.home_btn_play = self._make_circle_btn("play", 26, lambda: self.media_worker.enqueue_command("play_pause"), primary=True)
        ml.addWidget(self.home_btn_play)
        ml.addWidget(self._make_circle_btn("next", 24, lambda: self.media_worker.enqueue_command("next")))
        right.addWidget(mini_m)

        # Draggable System Telemetry Tile (CPU / GPU °C / RAM / Net)
        self.bento_stats = DraggableBentoCard()
        self.bento_stats.setToolTip("Drag out onto desktop to pin live telemetry widget")
        self.bento_stats.detach_requested.connect(self._detach_stats_at)
        sl = QVBoxLayout(self.bento_stats)
        sl.setContentsMargins(10, 6, 10, 6)
        sl.setSpacing(2)

        self._bento_bars: dict[str, tuple[QProgressBar, QLabel]] = {}
        for key, col in (("CPU", "#38BDF8"), ("GPU", "#F97316"), ("RAM", "#A78BFA")):
            br = QHBoxLayout()
            br.setSpacing(6)
            kl = QLabel(key)
            kl.setFixedWidth(24)
            kl.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            kl.setStyleSheet("color: #94A3B8;")
            br.addWidget(kl)

            pb = QProgressBar()
            pb.setFixedHeight(4)
            pb.setRange(0, 100)
            pb.setTextVisible(False)
            pb.setStyleSheet(
                f"QProgressBar {{ background: rgba(255,255,255,0.12); border: none; border-radius: 2px; }}"
                f"QProgressBar::chunk {{ background: {col}; border-radius: 2px; }}"
            )
            br.addWidget(pb, 1)

            vl = QLabel("0%")
            vl.setFixedWidth(48)
            vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            vl.setFont(QFont("Segoe UI", 7, QFont.Weight.DemiBold))
            vl.setStyleSheet("color: #E2E8F0;")
            br.addWidget(vl)
            sl.addLayout(br)
            self._bento_bars[key] = (pb, vl)

        self.bento_net_lbl = QLabel("↓ 0 KB/s   ↑ 0 KB/s")
        self.bento_net_lbl.setFont(QFont("Segoe UI", 7, QFont.Weight.DemiBold))
        self.bento_net_lbl.setStyleSheet("color: #94A3B8;")
        self.bento_net_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sl.addWidget(self.bento_net_lbl)
        right.addWidget(self.bento_stats, 1)

        root.addLayout(right, 11)
        return page

    # ── Tab 1: Media Studio (Wavy Seekbar + Blurred Art + Lyrics) ────
    def _build_tab_media(self) -> QWidget:
        page = QFrame()
        page.setObjectName("NotchCard")
        root = QHBoxLayout(page)
        root.setContentsMargins(12, 10, 12, 10)
        root.setSpacing(12)

        left = QVBoxLayout()
        left.setSpacing(6)

        hdr = QHBoxLayout()
        self.media_app_lbl = QLabel("MEDIA STUDIO")
        self.media_app_lbl.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        self.media_app_lbl.setStyleSheet("color: #A78BFA; letter-spacing: 0.7px;")
        hdr.addWidget(self.media_app_lbl)
        hdr.addStretch(1)
        self.media_wave = WaveformVisualizer()
        hdr.addWidget(self.media_wave)
        left.addLayout(hdr)

        art_row = QHBoxLayout()
        art_row.setSpacing(10)
        self.media_art = QLabel()
        self.media_art.setFixedSize(56, 56)
        self.media_art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.media_art.setStyleSheet("background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #6366F1, stop:1 #EC4899); border-radius: 12px;")
        self.media_art.setPixmap(svg_pixmap("music", "#FFFFFF", 22))
        art_row.addWidget(self.media_art)

        meta = QVBoxLayout()
        meta.setSpacing(2)
        self.media_title = QLabel("No Media Active")
        self.media_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self.media_title.setStyleSheet("color: #F8FAFC;")
        meta.addWidget(self.media_title)

        self.media_artist = QLabel("Play audio or video in any app")
        self.media_artist.setFont(QFont("Segoe UI", 8))
        self.media_artist.setStyleSheet("color: #94A3B8;")
        meta.addWidget(self.media_artist)
        art_row.addLayout(meta, 1)
        left.addLayout(art_row)

        self.timeline_slider = ThickLiquidSlider("clock", 0, "#F97316", "#EC4899", height=20)
        self.timeline_slider.setWavy(True)
        self.timeline_slider.setLabelOverride("--:-- / --:--")
        self.timeline_slider.setInteractive(False)
        self.timeline_slider.valueChanged.connect(self._on_timeline_preview)
        self.timeline_slider.seekRequested.connect(self._on_media_seek)
        left.addWidget(self.timeline_slider)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(7)
        self.btn_prev = self._make_circle_btn("prev", 28, lambda: self.media_worker.enqueue_command("prev"))
        self.btn_play = self._make_circle_btn("play", 34, lambda: self.media_worker.enqueue_command("play_pause"), primary=True)
        self.btn_next = self._make_circle_btn("next", 28, lambda: self.media_worker.enqueue_command("next"))
        self.btn_mute = self._make_circle_btn("volume", 28, self._toggle_mute)
        self.audio_dev_pill = QPushButton("Output")
        self.audio_dev_pill.setFixedHeight(26)
        self.audio_dev_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.audio_dev_pill.setIcon(svg_icon("speaker", "#38BDF8", 11))
        self.audio_dev_pill.setStyleSheet(
            "QPushButton { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.09); "
            "border-radius: 9px; color: #CBD5E1; font-size: 10px; padding: 0 8px; text-align: left; }"
        )
        self.audio_dev_pill.clicked.connect(self._show_audio_devices_menu)
        ctrl.addWidget(self.btn_prev)
        ctrl.addWidget(self.btn_play)
        ctrl.addWidget(self.btn_next)
        ctrl.addWidget(self.btn_mute)
        ctrl.addWidget(self.audio_dev_pill, 1)
        left.addLayout(ctrl)

        root.addLayout(left, 11)

        right = QFrame()
        right.setObjectName("LyricsBox")
        right.setStyleSheet(
            "QFrame#LyricsBox { background: rgba(0, 0, 0, 0.25); border: 1px solid rgba(255,255,255,0.07); border-radius: 11px; }"
            "QFrame#LyricsBox QLabel { border: none; background: transparent; }"
        )
        rl = QVBoxLayout(right)
        rl.setContentsMargins(8, 6, 8, 6)
        rl.setSpacing(3)

        lh = QLabel("LIVE LYRICS")
        lh.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        lh.setStyleSheet("color: #F472B6; letter-spacing: 0.7px;")
        rl.addWidget(lh)

        self.lyrics_scroll = QScrollArea()
        self.lyrics_scroll.setWidgetResizable(True)
        self.lyrics_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.lyrics_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.lyrics_container = QWidget()
        self.lyrics_container.setStyleSheet("background: transparent;")
        self.lyrics_layout = QVBoxLayout(self.lyrics_container)
        self.lyrics_layout.setContentsMargins(2, 2, 2, 2)
        self.lyrics_layout.setSpacing(4)
        self.lyrics_scroll.setWidget(self.lyrics_container)
        rl.addWidget(self.lyrics_scroll, 1)

        self._lyric_labels: list[QLabel] = []
        self._render_lyrics_empty("Play a track for synced lyrics")
        root.addWidget(right, 9)
        return page

    # ── Tab 2: Controls, Wi-Fi Scanner & Per-App Volume Mixer ────────
    def _build_tab_controls(self) -> QWidget:
        page = QFrame()
        page.setObjectName("NotchCard")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(6)

        sliders = QHBoxLayout()
        sliders.setSpacing(8)
        self.slider_vol = ThickLiquidSlider("volume", 50, "#06B6D4", "#3B82F6", height=24)
        self.slider_vol.valueChanged.connect(self._on_volume_changed)
        sliders.addWidget(self.slider_vol, 1)

        self.slider_bri = ThickLiquidSlider("sun", 50, "#F59E0B", "#EA580C", height=24)
        self.slider_bri.valueChanged.connect(self._on_brightness_changed)
        sliders.addWidget(self.slider_bri, 1)
        lay.addLayout(sliders)

        mode_row = QHBoxLayout()
        mode_row.setSpacing(5)
        self.btn_ctrl_tiles = QPushButton("Quick Tiles")
        self.btn_ctrl_tiles.setObjectName("ToolBtn")
        self.btn_ctrl_tiles.setFixedHeight(20)
        self.btn_ctrl_tiles.setProperty("active", "true")
        self.btn_ctrl_tiles.clicked.connect(lambda: self._switch_ctrl_view(0))
        mode_row.addWidget(self.btn_ctrl_tiles)

        self.btn_ctrl_mixer = QPushButton("App Mixer")
        self.btn_ctrl_mixer.setObjectName("ToolBtn")
        self.btn_ctrl_mixer.setFixedHeight(20)
        self.btn_ctrl_mixer.setProperty("active", "false")
        self.btn_ctrl_mixer.clicked.connect(lambda: self._switch_ctrl_view(2))
        mode_row.addWidget(self.btn_ctrl_mixer)

        mode_row.addStretch(1)

        self.btn_coffee_mini = QPushButton(" Coffee")
        self.btn_coffee_mini.setObjectName("ToolBtn")
        self.btn_coffee_mini.setIcon(svg_icon("coffee", "#FBBF24", 11))
        self.btn_coffee_mini.setFixedHeight(20)
        self.btn_coffee_mini.clicked.connect(self._toggle_coffee)
        mode_row.addWidget(self.btn_coffee_mini)

        self.btn_mixer_refresh = QPushButton("Refresh")
        self.btn_mixer_refresh.setObjectName("ToolBtn")
        self.btn_mixer_refresh.setFixedHeight(20)
        self.btn_mixer_refresh.clicked.connect(self._refresh_app_mixer)
        self.btn_mixer_refresh.setVisible(False)
        mode_row.addWidget(self.btn_mixer_refresh)
        lay.addLayout(mode_row)

        self.ctrl_stack = QStackedWidget()

        tiles_page = QWidget()
        grid = QGridLayout(tiles_page)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(6)

        self.tile_vpn = ActionTile("shield", "WARP VPN", "Offline", active=False)
        self.tile_vpn.clicked.connect(self.vpn.toggle)
        grid.addWidget(self.tile_vpn, 0, 0)

        self.tile_wifi = ActionTile("wifi", "Wi-Fi", "Checking...", active=False)
        self.tile_wifi.clicked.connect(self._open_wifi_scanner)
        grid.addWidget(self.tile_wifi, 0, 1)

        self.tile_bt = ActionTile("bluetooth", "Bluetooth", "Checking...", active=False)
        self.tile_bt.clicked.connect(self.bluetooth.toggle)
        grid.addWidget(self.tile_bt, 0, 2)

        self.tile_mic = ActionTile("mic", "Microphone", "Live", active=True)
        self.tile_mic.clicked.connect(self._toggle_mic_mute)
        grid.addWidget(self.tile_mic, 1, 0)

        self.tile_night = ActionTile("moon", "Night Light", "Off", active=False)
        self.tile_night.clicked.connect(self._cycle_night_light)
        self.tile_night.rightClicked.connect(self._reset_night_light)
        grid.addWidget(self.tile_night, 1, 1)

        self.tile_stealth = ActionTile("stealth", "Stealth Mode", "Auto", active=True)
        self.tile_stealth.clicked.connect(self._toggle_stealth_mode)
        grid.addWidget(self.tile_stealth, 1, 2)
        self.ctrl_stack.addWidget(tiles_page)

        wf_page = QWidget()
        wfl = QVBoxLayout(wf_page)
        wfl.setContentsMargins(0, 0, 0, 0)
        wfl.setSpacing(4)
        wfh = QHBoxLayout()
        wft = QLabel("Nearby Wi-Fi Networks")
        wft.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        wft.setStyleSheet("color: #38BDF8;")
        wfh.addWidget(wft)
        wfh.addStretch(1)
        bs = QPushButton("Scan")
        bs.setObjectName("ToolBtn")
        bs.setFixedHeight(20)
        bs.clicked.connect(self._trigger_wifi_scan)
        wfh.addWidget(bs)
        bb = QPushButton("Back")
        bb.setObjectName("ToolBtn")
        bb.setFixedHeight(20)
        bb.clicked.connect(lambda: self._switch_ctrl_view(0))
        wfh.addWidget(bb)
        wfl.addLayout(wfh)
        self.wifi_list_box = QVBoxLayout()
        self.wifi_list_box.setSpacing(3)
        wfl.addLayout(self.wifi_list_box)
        wfl.addStretch(1)
        self.ctrl_stack.addWidget(wf_page)

        mixer_page = QWidget()
        mxl = QVBoxLayout(mixer_page)
        mxl.setContentsMargins(0, 0, 0, 0)
        self.mixer_scroll = QScrollArea()
        self.mixer_scroll.setWidgetResizable(True)
        self.mixer_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        mixer_host = QWidget()
        mixer_host.setStyleSheet("background: transparent;")
        self.mixer_layout = QVBoxLayout(mixer_host)
        self.mixer_layout.setContentsMargins(0, 0, 2, 0)
        self.mixer_layout.setSpacing(4)
        self.mixer_scroll.setWidget(mixer_host)
        mxl.addWidget(self.mixer_scroll, 1)
        self.ctrl_stack.addWidget(mixer_page)

        lay.addWidget(self.ctrl_stack, 1)
        return page

    # ── Tab 3: Drop Shelf + LAN Phone QR Bridge (00:36 / 00:46) ──────
    def _build_tab_shelf(self) -> QWidget:
        page = QFrame()
        page.setObjectName("NotchCard")
        root = QHBoxLayout(page)
        root.setContentsMargins(12, 8, 12, 8)
        root.setSpacing(10)

        left = QVBoxLayout()
        left.setSpacing(5)
        lh = QHBoxLayout()
        lt = QLabel("DROP SHELF")
        lt.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        lt.setStyleSheet("color: #A78BFA; letter-spacing: 0.7px;")
        lh.addWidget(lt)
        lh.addStretch(1)
        ba = QPushButton("Add")
        ba.setObjectName("ToolBtn")
        ba.setFixedHeight(20)
        ba.clicked.connect(self._pick_shelf_files)
        lh.addWidget(ba)
        bf = QPushButton("Recv")
        bf.setObjectName("ToolBtn")
        bf.setToolTip("Open folder of files sent from phone")
        bf.setFixedHeight(20)
        bf.clicked.connect(self._open_received_folder)
        lh.addWidget(bf)
        bc = QPushButton("Clear")
        bc.setObjectName("ToolBtn")
        bc.setFixedHeight(20)
        bc.clicked.connect(self._clear_shelf)
        lh.addWidget(bc)
        left.addLayout(lh)

        self.shelf_scroll = QScrollArea()
        self.shelf_scroll.setWidgetResizable(True)
        self.shelf_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.shelf_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.shelf_host = QWidget()
        self.shelf_host.setStyleSheet("background: transparent;")
        self.shelf_grid = QVBoxLayout(self.shelf_host)
        self.shelf_grid.setContentsMargins(0, 0, 2, 0)
        self.shelf_grid.setSpacing(5)
        self.shelf_scroll.setWidget(self.shelf_host)
        left.addWidget(self.shelf_scroll, 1)
        root.addLayout(left, 12)

        # Right: Phone QR Swap & Trackpad Bridge
        qr_box = QFrame()
        qr_box.setObjectName("BentoTile")
        qr_box.setFixedWidth(164)
        ql = QVBoxLayout(qr_box)
        ql.setContentsMargins(8, 8, 8, 8)
        ql.setSpacing(4)
        qt = QLabel("PHONE BRIDGE")
        qt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qt.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        qt.setStyleSheet("color: #38BDF8;")
        ql.addWidget(qt)

        self.qr_img_lbl = QLabel()
        self.qr_img_lbl.setFixedSize(112, 112)
        self.qr_img_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_img_lbl.setStyleSheet("background: rgba(255,255,255,0.06); border-radius: 10px;")
        self.qr_img_lbl.setPixmap(svg_pixmap("qr", "#94A3B8", 36))
        ql.addWidget(self.qr_img_lbl, 0, Qt.AlignmentFlag.AlignHCenter)

        self.btn_qr_start = QPushButton("Show QR Code")
        self.btn_qr_start.setObjectName("ToolBtn")
        self.btn_qr_start.setFixedHeight(22)
        self.btn_qr_start.clicked.connect(self._toggle_phone_qr)
        ql.addWidget(self.btn_qr_start)

        self.qr_url_lbl = QLabel("Files & Trackpad")
        self.qr_url_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.qr_url_lbl.setFont(QFont("Segoe UI", 7))
        self.qr_url_lbl.setStyleSheet("color: #94A3B8;")
        ql.addWidget(self.qr_url_lbl)
        root.addWidget(qr_box)

        self._render_shelf_items()
        return page

    # ── Tab 4: Clipboard History, Eyedropper & Scratchpad ────────────
    def _build_tab_clips(self) -> QWidget:
        page = QWidget()
        root = QHBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        left_card = QFrame()
        left_card.setObjectName("NotchCard")
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(10, 8, 10, 8)
        ll.setSpacing(5)

        lhdr = QHBoxLayout()
        lt = QLabel("CLIPBOARD")
        lt.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        lt.setStyleSheet("color: #38BDF8;")
        lhdr.addWidget(lt)
        lhdr.addStretch(1)

        for ico, txt, slot, col in (
            ("pipette", "Pick", self._start_eyedropper, "#F472B6"),
            ("scissors", "Snip", self._handle_snip, "#CBD5E1"),
            ("clipboard", "Win+V", self._handle_clip, "#CBD5E1"),
        ):
            b = QPushButton(f" {txt}")
            b.setObjectName("ToolBtn")
            b.setIcon(svg_icon(ico, col, 10))
            b.setFixedHeight(20)
            b.clicked.connect(slot)
            lhdr.addWidget(b)
        ll.addLayout(lhdr)

        self.clip_scroll = QScrollArea()
        self.clip_scroll.setWidgetResizable(True)
        self.clip_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.clip_container = QWidget()
        self.clip_container.setStyleSheet("background: transparent;")
        self.clip_list_layout = QVBoxLayout(self.clip_container)
        self.clip_list_layout.setContentsMargins(0, 0, 2, 0)
        self.clip_list_layout.setSpacing(3)
        self.clip_scroll.setWidget(self.clip_container)
        ll.addWidget(self.clip_scroll, 1)
        root.addWidget(left_card, 12)

        right_card = QFrame()
        right_card.setObjectName("NotchCard")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(4)
        rh = QHBoxLayout()
        rt = QLabel("SCRATCHPAD")
        rt.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        rt.setStyleSheet("color: #A78BFA;")
        rh.addWidget(rt)
        rh.addStretch(1)
        self.scratch_saved_lbl = QLabel("Saved")
        self.scratch_saved_lbl.setFont(QFont("Segoe UI", 7))
        self.scratch_saved_lbl.setStyleSheet("color: #64748B;")
        rh.addWidget(self.scratch_saved_lbl)
        rl.addLayout(rh)

        self.scratchpad_edit = QTextEdit()
        self.scratchpad_edit.setPlaceholderText("Notes... auto-saved.")
        self.scratchpad_edit.setStyleSheet(
            "QTextEdit { background: rgba(0, 0, 0, 0.25); color: #F1F5F9; "
            "border: 1px solid rgba(255,255,255,0.08); border-radius: 9px; padding: 6px; font-size: 11px; }"
        )
        self._load_scratchpad()
        self.scratchpad_edit.textChanged.connect(self._on_scratch_text_changed)
        rl.addWidget(self.scratchpad_edit, 1)
        root.addWidget(right_card, 11)

        self._render_clipboard_items([])
        return page

    # ── Tab 5: System Telemetry & Power ──────────────────────────────
    def _build_tab_system(self) -> QWidget:
        page = QWidget()
        root = QHBoxLayout(page)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        left_card = QFrame()
        left_card.setObjectName("NotchCard")
        ll = QVBoxLayout(left_card)
        ll.setContentsMargins(10, 8, 10, 8)
        ll.setSpacing(4)

        self.gauge_cpu = VitalGauge("CPU", "0%", 0, "#38BDF8", "#818CF8")
        self.gauge_gpu = VitalGauge("GPU", "0%", 0, "#F97316", "#FB7185")
        self.gauge_ram = VitalGauge("RAM", "0 / 0 GB", 0, "#A78BFA", "#EC4899")
        self.gauge_bat = VitalGauge("Battery", "...", 0, "#34D399", "#10B981")
        ll.addWidget(self.gauge_cpu)
        ll.addWidget(self.gauge_gpu)
        ll.addWidget(self.gauge_ram)
        ll.addWidget(self.gauge_bat)

        self.drives_container = QWidget()
        self.drives_layout = QVBoxLayout(self.drives_container)
        self.drives_layout.setContentsMargins(0, 0, 0, 0)
        self.drives_layout.setSpacing(4)
        ll.addWidget(self.drives_container, 1)
        root.addWidget(left_card, 11)

        right_card = QFrame()
        right_card.setObjectName("NotchCard")
        rl = QVBoxLayout(right_card)
        rl.setContentsMargins(10, 8, 10, 8)
        rl.setSpacing(4)

        rh = QLabel("TOP PROCESSES")
        rh.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        rh.setStyleSheet("color: #38BDF8;")
        rl.addWidget(rh)

        self._proc_rows: list[tuple[QLabel, QLabel]] = []
        for _ in range(4):
            r = QHBoxLayout()
            nl = QLabel("—")
            nl.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            nl.setStyleSheet("color: #E2E8F0;")
            vl = QLabel("")
            vl.setFont(QFont("Segoe UI", 7))
            vl.setStyleSheet("color: #94A3B8;")
            r.addWidget(nl, 1)
            r.addWidget(vl)
            rl.addLayout(r)
            self._proc_rows.append((nl, vl))

        rl.addStretch(1)

        pbar = QHBoxLayout()
        pbar.setSpacing(4)
        self.btn_lock = self._make_sys_btn("lock", "Lock", lock_workstation)
        self.btn_sleep = self._make_sys_btn("sleep", "Sleep", sleep_workstation)
        self.btn_restart = self._make_sys_btn("refresh", "Restart", self._action_restart)
        self.btn_shutdown = self._make_sys_btn("power", "Power", self._action_shutdown, "#FDA4AF", "rgba(239,68,68,0.16)")
        self.btn_quit = self._make_sys_btn("close", "Quit", self.shutdown_app)
        for b in (self.btn_lock, self.btn_sleep, self.btn_restart, self.btn_shutdown, self.btn_quit):
            pbar.addWidget(b, 1)
        rl.addLayout(pbar)

        root.addWidget(right_card, 11)
        return page

    # ── Tab 5: Live Video Wallpaper Studio ───────────────────────────
    def _build_tab_wallpaper(self) -> QWidget:
        page = QFrame()
        page.setObjectName("NotchCard")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(5)

        bar = QHBoxLayout()
        bar.setSpacing(5)

        self.wp_status_pill = QLabel("Idle")
        self.wp_status_pill.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
        self.wp_status_pill.setStyleSheet(
            "color: #94A3B8; background: rgba(255,255,255,0.06); "
            "border: 1px solid rgba(255,255,255,0.09); border-radius: 7px; padding: 2px 7px;"
        )
        bar.addWidget(self.wp_status_pill)

        btn_add = QPushButton(" Add Video")
        btn_add.setObjectName("ToolBtn")
        btn_add.setIcon(svg_icon("plus", "#A78BFA", 11))
        btn_add.setFixedHeight(22)
        btn_add.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_add.clicked.connect(self._pick_wallpaper_video)
        bar.addWidget(btn_add)

        self.btn_wp_mon = QPushButton("Primary")
        self.btn_wp_mon.setObjectName("ToolBtn")
        self.btn_wp_mon.setFixedHeight(22)
        self.btn_wp_mon.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wp_mon.clicked.connect(self._cycle_wallpaper_monitor)
        bar.addWidget(self.btn_wp_mon)

        self.btn_wp_play = QPushButton(" Pause")
        self.btn_wp_play.setObjectName("ToolBtn")
        self.btn_wp_play.setIcon(svg_icon("pause", "#CBD5E1", 10))
        self.btn_wp_play.setFixedHeight(22)
        self.btn_wp_play.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_wp_play.clicked.connect(self.wallpaper.toggle_play_pause)
        bar.addWidget(self.btn_wp_play)

        self.btn_wp_mute = self._make_circle_btn("mute", 22, self._toggle_wallpaper_mute)
        bar.addWidget(self.btn_wp_mute)

        btn_wp_off = QPushButton("Stop")
        btn_wp_off.setObjectName("ToolBtn")
        btn_wp_off.setFixedHeight(22)
        btn_wp_off.clicked.connect(lambda: (self.wallpaper.restore_static(), save_config(self.cfg)))
        bar.addWidget(btn_wp_off)
        bar.addStretch(1)
        lay.addLayout(bar)

        rules = QHBoxLayout()
        rules.setSpacing(10)
        wc = self.cfg.get("wallpaper", {})
        for key, lbl in (("pause_on_fullscreen", "Pause Fullscreen"), ("pause_on_maximized", "Pause Maximized"), ("pause_on_battery", "Pause Battery")):
            sw = ToggleSwitch(bool(wc.get(key, False)))
            sw.toggled.connect(lambda v, k=key: (self.wallpaper.set_rule(k, v), save_config(self.cfg)))
            rules.addWidget(sw)
            tl = QLabel(lbl)
            tl.setFont(QFont("Segoe UI", 7))
            tl.setStyleSheet("color: #CBD5E1;")
            rules.addWidget(tl)
        rules.addStretch(1)
        lay.addLayout(rules)

        self.wp_scroll = QScrollArea()
        self.wp_scroll.setWidgetResizable(True)
        self.wp_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.wp_scroll.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Ignored)
        self.wp_grid_host = QWidget()
        self.wp_grid_host.setStyleSheet("background: transparent;")
        self.wp_grid = QGridLayout(self.wp_grid_host)
        self.wp_grid.setContentsMargins(0, 2, 0, 2)
        self.wp_grid.setSpacing(6)
        self.wp_grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.wp_scroll.setWidget(self.wp_grid_host)
        lay.addWidget(self.wp_scroll, 1)

        self._render_wallpaper_library()
        return page

    def _pick_wallpaper_video(self):
        self._dialog_open = True
        self.collapse_timer.stop()
        try:
            path, _ = QFileDialog.getOpenFileName(
                self, "Select Video Wallpaper", os.path.expanduser("~"),
                "Video Files (*.mp4 *.webm *.mkv *.mov *.avi)"
            )
        finally:
            self._dialog_open = False
        if path and self.wallpaper.add_to_library(path):
            save_config(self.cfg)
            self._render_wallpaper_library()
            self._show_toast(f"Wallpaper: {os.path.basename(path)[:16]}")

    def _render_wallpaper_library(self):
        if 5 not in getattr(self, "_tab_built", set()):
            return
        self._clear_layout(self.wp_grid)
        lib = self.cfg.get("wallpaper", {}).get("library", [])
        active_path = self.cfg.get("wallpaper", {}).get("active_path", "")
        if not lib:
            empty = QLabel("Click 'Add Video' to set .mp4 / .webm / .mkv behind desktop icons.")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setFont(QFont("Segoe UI", 8))
            empty.setStyleSheet("color: #64748B; padding: 20px;")
            self.wp_grid.addWidget(empty, 0, 0, 1, 3)
            return

        for idx, item in enumerate(lib):
            vpath = item.get("path", "")
            tpath = item.get("thumb", "")
            name = item.get("name", os.path.basename(vpath))
            is_active = bool(active_path and os.path.normcase(active_path) == os.path.normcase(vpath))
            card = WallpaperCard(vpath, tpath, name, active=is_active)
            card.setFixedSize(162, 84)
            card.activated.connect(lambda p: (self.wallpaper.set_active_wallpaper(p), save_config(self.cfg), self._render_wallpaper_library()))
            card.removed.connect(lambda p: (self.wallpaper.remove_from_library(p), save_config(self.cfg), self._render_wallpaper_library()))
            self.wp_grid.addWidget(card, idx // 3, idx % 3)

    def _cycle_wallpaper_monitor(self):
        cur = self.cfg["wallpaper"].get("monitor", "primary")
        order = ["primary", "secondary", "all"]
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "primary"
        self.wallpaper.set_monitor_target(nxt)
        save_config(self.cfg)

    def _toggle_wallpaper_mute(self):
        muted = not self.cfg["wallpaper"].get("muted", True)
        self.wallpaper.set_muted(muted)
        save_config(self.cfg)

    def _sync_wallpaper_ui(self, state: dict):
        self._last_wp_state = dict(state)
        if 5 not in getattr(self, "_tab_built", set()):
            return
        playing = state.get("playing", False)
        enabled = state.get("enabled", False)
        reason = state.get("pause_reason", "")
        backend = state.get("backend", "qt").upper()
        if not enabled:
            pill_txt, fg = f"Off • {backend}", "#94A3B8"
        elif playing:
            pill_txt, fg = f"Playing • {backend}", "#34D399"
        else:
            pill_txt, fg = f"{reason} • {backend}", "#FBBF24"
        self.wp_status_pill.setText(pill_txt)
        self.wp_status_pill.setStyleSheet(
            f"color: {fg}; background: rgba(255,255,255,0.06); "
            "border: 1px solid rgba(255,255,255,0.09); border-radius: 7px; padding: 2px 7px;"
        )
        self.btn_wp_play.setText(" Pause" if playing else " Play")
        self.btn_wp_play.setIcon(svg_icon("pause" if playing else "play", "#CBD5E1", 10))
        mon_labels = {"primary": "Primary", "secondary": "Secondary", "all": "All"}
        self.btn_wp_mon.setText(mon_labels.get(state.get("monitor", "primary"), "Primary"))
        self.btn_wp_mute.setIcon(svg_icon("mute" if state.get("muted", True) else "volume", "#F8FAFC", 11))

    def _make_sys_btn(self, icon_name: str, text: str, slot, fg: str = "#CBD5E1", bg: str = "rgba(255,255,255,0.06)") -> QPushButton:
        b = QPushButton()
        b.setFixedHeight(25)
        b.setToolTip(text)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setIcon(svg_icon(icon_name, fg, 12))
        b.setStyleSheet(
            f"QPushButton {{ background: {bg}; border: 1px solid rgba(255,255,255,0.09); border-radius: 8px; }}"
            "QPushButton:hover { background: rgba(255,255,255,0.16); }"
        )
        b.clicked.connect(slot)
        return b

    def _make_circle_btn(self, icon_name: str, size: int, slot, primary: bool = False) -> QPushButton:
        b = QPushButton()
        b.setFixedSize(size, size)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setIcon(svg_icon(icon_name, "#FFFFFF" if primary else "#CBD5E1", max(10, size // 2 - 2)))
        bg = "qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #6366F1, stop:1 #EC4899)" if primary else "rgba(255,255,255,0.08)"
        hov = "qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #818CF8, stop:1 #F472B6)" if primary else "rgba(255,255,255,0.17)"
        b.setStyleSheet(
            f"QPushButton {{ background: {bg}; border: 1px solid rgba(255,255,255,0.12); border-radius: {size // 2}px; }}"
            f"QPushButton:hover {{ background: {hov}; }}"
        )
        b.clicked.connect(slot)
        return b

    # ── Signal Wiring & Painting ─────────────────────────────────────
    def _wire_signals(self):
        self.display_mgr.primary_geometry_changed.connect(
            lambda geo: self._apply_primary_geometry(geo, animate=False)
        )
        self.awareness.state_changed.connect(self._on_foreground_state_changed)
        self.awareness.stealth_dwell_triggered.connect(self._on_stealth_dwell)

        self.vpn.status_changed.connect(self._on_vpn_status)
        self.vpn.toast_requested.connect(self._show_toast)
        self.bluetooth.state_changed.connect(self._on_bt_state)
        self.bluetooth.toast_requested.connect(self._show_toast)
        self.lyrics.lyrics_ready.connect(self._on_lyrics_ready)
        self.clipboard.history_changed.connect(self._render_clipboard_items)
        self.weather.weather_updated.connect(self._on_weather_updated)
        self.weather.location_resolved.connect(self._on_weather_location_resolved)

        self.wallpaper.state_changed.connect(self._sync_wallpaper_ui)
        self.wallpaper.thumbnail_ready.connect(lambda _v, _t: self._render_wallpaper_library())

    def _ensure_phone_bridge(self):
        if self.phone_bridge is None:
            from .phone_bridge import PhoneBridgeServer
            self.phone_bridge = PhoneBridgeServer(lambda: self._shelf_files)
            self.phone_bridge.clipboard_text_received.connect(
                lambda t: (self.clipboard.copy_back(t), self._show_toast("Phone Clip Received"))
            )
            self.phone_bridge.media_action_requested.connect(
                lambda act: self.media_worker.enqueue_command(act)
            )
            self.phone_bridge.file_received.connect(self._on_phone_file_received)
        return self.phone_bridge

    def _ensure_day_clock(self):
        if self.day_clock is None:
            from .desktop_widgets import DesktopDayClockWidget
            self.day_clock = DesktopDayClockWidget(self.cfg)
            self.day_clock.moved.connect(lambda _x, _y: save_config(self.cfg))
            self.day_clock.closed_by_user.connect(lambda: self._set_widget_flag("day_clock_enabled", False))
        return self.day_clock

    def _ensure_detached_weather(self):
        if self.detached_weather is None:
            from .desktop_widgets import DetachedWeatherWidget
            self.detached_weather = DetachedWeatherWidget(self.cfg)
            self.detached_weather.moved.connect(lambda _x, _y: save_config(self.cfg))
            self.detached_weather.closed_by_user.connect(lambda: self._set_widget_flag("detached_weather", False))
        return self.detached_weather

    def _ensure_detached_stats(self):
        if self.detached_stats is None:
            from .desktop_widgets import DetachedStatsWidget
            self.detached_stats = DetachedStatsWidget(self.cfg)
            self.detached_stats.moved.connect(lambda _x, _y: save_config(self.cfg))
            self.detached_stats.closed_by_user.connect(lambda: self._set_widget_flag("detached_stats", False))
        return self.detached_stats

    def _ensure_game_bar(self):
        if self.game_bar is None:
            from .desktop_widgets import GameBarOverlay
            self.game_bar = GameBarOverlay(self.display_mgr)
        return self.game_bar

    def _ensure_floating_taskbar(self):
        if self.floating_taskbar is None:
            from .taskbar import FloatingTaskbarWindow
            self.floating_taskbar = FloatingTaskbarWindow(self.display_mgr, self.cfg)
            self.floating_taskbar.open_settings_requested.connect(self._open_settings_window)
            self.floating_taskbar.open_island_requested.connect(self.expand)
        return self.floating_taskbar

    def _trim_memory(self, force: bool = False):
        now = time.monotonic()
        if not force and (now - self._last_trim_ts) < 12.0:
            return
        self._last_trim_ts = now
        trim_process_working_set()

    def paintEvent(self, event):
        app_cfg = self.cfg.get("appearance", {})
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        paint_notch_surface(
            p,
            self.width(),
            self.height(),
            is_stealth=self.is_stealth,
            is_expanded=self.is_expanded,
            accent=self._accent_color,
            surface=app_cfg.get("surface", "glass"),
            shape=app_cfg.get("shape", "notch"),
            corner_radius=int(app_cfg.get("corner_radius", 24)),
            blur_strength=int(app_cfg.get("blur_strength", 88)),
            accent_tint=bool(app_cfg.get("accent_tint", True)),
        )
        if self.is_expanded and self.pages.currentIndex() == 1 and self._backdrop_pix is not None:
            shape = app_cfg.get("shape", "notch")
            r = float(app_cfg.get("corner_radius", 24))
            clip = build_notch_path(
                self.width(),
                self.height(),
                shoulder=12.0 if shape == "notch" else 0.0,
                bottom_r=r,
                shape=shape,
            )
            p.save()
            p.setClipPath(clip)
            p.setOpacity(0.12)
            scaled = self._backdrop_pix.scaled(
                self.width(), self.height(),
                Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                Qt.TransformationMode.SmoothTransformation,
            )
            sx = max(0, (scaled.width() - self.width()) // 2)
            sy = max(0, (scaled.height() - self.height()) // 2)
            p.drawPixmap(0, 0, scaled, sx, sy, self.width(), self.height())
            p.restore()
        p.end()

    # ── Settings & Companions Sync ───────────────────────────────────
    def _sync_taskbar_config(self):
        if self.cfg.get("taskbar", {}).get("enabled", False):
            self._ensure_floating_taskbar().sync_config()
        elif self.floating_taskbar is not None:
            self.floating_taskbar.sync_config()

    def _open_settings_window(self):
        try:
            if self._settings_win is None:
                from .settings_window import SettingsWindow
                self._settings_win = SettingsWindow(self.cfg, self.wallpaper)
                self._settings_win.appearance_changed.connect(self._on_appearance_changed)
                self._settings_win.island_behavior_changed.connect(self._on_behavior_changed)
                self._settings_win.taskbar_changed.connect(self._sync_taskbar_config)
                self._settings_win.widgets_changed.connect(self._sync_companions)

            geo = self.display_mgr.primary_geometry()
            self._settings_win.move(
                geo.x() + max(20, (geo.width() - self._settings_win.width()) // 2),
                geo.y() + max(40, (geo.height() - self._settings_win.height()) // 2),
            )
            self._settings_win._render_wp_grid()
            self.collapse()
            self._settings_win.show()
            self._settings_win.raise_()
            self._settings_win.activateWindow()
            hwnd = int(self._settings_win.winId())
            QTimer.singleShot(35, lambda h=hwnd: bring_window_to_front(h))
        except Exception:
            try:
                ensure_appdata_dirs()
                with open(os.path.join(DATA_DIR, "error.log"), "a", encoding="utf-8") as f:
                    traceback.print_exc(file=f)
            except Exception:
                pass

    def _on_appearance_changed(self):
        self._sync_idle_style_ui()
        self._apply_primary_geometry(self.display_mgr.primary_geometry(), animate=False)
        if self.detached_weather is not None:
            self.detached_weather.refresh_backdrop()
        if self.detached_stats is not None:
            self.detached_stats.refresh_backdrop()
        if self.floating_taskbar is not None:
            self.floating_taskbar._refresh_backdrop()
        self.update()

    def _on_behavior_changed(self):
        self._unregister_hotkeys()
        self._register_global_hotkeys()
        self._on_foreground_state_changed(self.awareness.current_state)
        if self.isVisible():
            self.appbar_mgr.set_reserved(bool(self.cfg.get("appbar_reserve", False)), logical_height=self.compact_h)
        self._sync_mode_buttons()

    def _set_widget_flag(self, key: str, value: bool):
        self.cfg.setdefault("widgets", {})[key] = value
        save_config(self.cfg)
        self._sync_companions()

    def _detach_weather_at(self, global_pt: QPoint):
        wcfg = self.cfg.setdefault("widgets", {})
        wcfg["detached_weather"] = True
        wcfg["detached_weather_pos"] = [max(0, global_pt.x() - 80), max(30, global_pt.y() - 36)]
        save_config(self.cfg)
        self._sync_companions()
        self._show_toast("Weather Pinned to Desktop")

    def _detach_stats_at(self, global_pt: QPoint):
        wcfg = self.cfg.setdefault("widgets", {})
        wcfg["detached_stats"] = True
        wcfg["detached_stats_pos"] = [max(0, global_pt.x() - 95), max(30, global_pt.y() - 36)]
        save_config(self.cfg)
        self._sync_companions()
        self._show_toast("Stats Pinned to Desktop")

    def _sync_companions(self):
        wcfg = self.cfg.get("widgets", {})
        if wcfg.get("day_clock_enabled", False):
            self._ensure_day_clock().set_enabled_state(True)
        elif self.day_clock is not None:
            self.day_clock.set_enabled_state(False)

        if wcfg.get("detached_weather", False):
            dw = self._ensure_detached_weather()
            pos = wcfg.get("detached_weather_pos", [72, 340])
            dw.move(int(pos[0]), int(pos[1]))
            if self._weather_data:
                dw.update_weather(self._weather_data)
            dw.show()
        elif self.detached_weather is not None:
            self.detached_weather.hide()

        if wcfg.get("detached_stats", False):
            ds = self._ensure_detached_stats()
            pos = wcfg.get("detached_stats_pos", [260, 340])
            ds.move(int(pos[0]), int(pos[1]))
            ds.show()
        elif self.detached_stats is not None:
            self.detached_stats.hide()

        if wcfg.get("game_bar_enabled", False):
            gb = self._ensure_game_bar()
            gb._reposition()
            gb.show()
        elif self.game_bar is not None:
            self.game_bar.hide()

        self._sync_taskbar_config()
        self._sync_telemetry_flags()

    # ── Global Hotkeys & Input Events ────────────────────────────────
    def _register_global_hotkeys(self):
        if not hasattr(self, "_native_filter"):
            self._native_filter = _NativeEventFilter(
                on_toggle=lambda: self.collapse() if self.is_expanded else self.expand(),
                on_mic=self._toggle_mic_mute,
                on_display_change=self.display_mgr.schedule_refresh,
            )
            self._app.installNativeEventFilter(self._native_filter)
        try:
            self._hotkey_registered = bool(
                _user32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("Q"))
            )
        except Exception:
            self._hotkey_registered = False
        if self.cfg.get("alt_hotkey", True):
            try:
                self._alt_hotkey_registered = bool(
                    _user32.RegisterHotKey(None, HOTKEY_ID_ALT, MOD_ALT | MOD_NOREPEAT, VK_SPACE)
                )
            except Exception:
                self._alt_hotkey_registered = False
        if self.cfg.get("mic_hotkey", True):
            try:
                self._mic_hotkey_registered = bool(
                    _user32.RegisterHotKey(None, HOTKEY_ID_MIC, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("M"))
                )
            except Exception:
                self._mic_hotkey_registered = False

    def _unregister_hotkeys(self):
        for flag_attr, hk_id in (("_hotkey_registered", HOTKEY_ID), ("_alt_hotkey_registered", HOTKEY_ID_ALT), ("_mic_hotkey_registered", HOTKEY_ID_MIC)):
            if getattr(self, flag_attr, False):
                try:
                    _user32.UnregisterHotKey(None, hk_id)
                except Exception:
                    pass
                setattr(self, flag_attr, False)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.top_nav.set_active(3, emit=True)
            if not self.is_expanded:
                self.expand()
        else:
            event.ignore()

    def dropEvent(self, event):
        added = 0
        for u in event.mimeData().urls():
            local = u.toLocalFile()
            if local and os.path.exists(local) and local not in self._shelf_files:
                self._shelf_files.append(local)
                added += 1
        if added:
            self._shelf_files = self._shelf_files[-20:]
            self._render_shelf_items()
            self._show_toast(f"Added {added} to Shelf")
        event.acceptProposedAction()

    def enterEvent(self, event):
        self.collapse_timer.stop()
        if not self.is_expanded:
            self.expand()

    def leaveEvent(self, event):
        if self.is_expanded and not self.is_pinned and not self._menu_open and not self._dialog_open:
            self.collapse_timer.start(340)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self.is_expanded:
            self.expand()
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape and self.is_expanded:
            self.collapse()
        super().keyPressEvent(event)

    def _any_slider_dragging(self) -> bool:
        t1 = 1 in self._tab_built and self.timeline_slider._dragging
        t2 = 2 in self._tab_built and (self.slider_vol._dragging or self.slider_bri._dragging)
        return t1 or t2

    def _check_auto_collapse(self):
        if not self.is_expanded or self.is_pinned or self._menu_open or self._dialog_open:
            return
        if self._any_slider_dragging():
            self.collapse_timer.start(320)
            return
        if not self.geometry().contains(QCursor.pos()):
            self.collapse()

    def _toggle_pin(self):
        self.is_pinned = not self.is_pinned
        self.top_nav.set_pinned(self.is_pinned)
        self._show_toast("Pinned" if self.is_pinned else "Unpinned")

    def _show_toast(self, text: str, duration_ms: int = 1800):
        self.top_nav.status_badge.setText(f"● {text}")
        self._toast_timer.start(duration_ms)

    def _show_mini_hud(self, icon_name: str, text: str, pct: int | None = None, duration_ms: int = 1700):
        """Show transient NotchPixel-style Volume/Brightness/Mic confirmation in the compact pill."""
        if self.is_expanded or self.is_stealth:
            return
        self.hud_icon.setPixmap(svg_pixmap(icon_name, "#F8FAFC" if "off" not in icon_name and "mute" not in icon_name else "#F87171", 13))
        if pct is None:
            self.hud_bar.setVisible(False)
        else:
            self.hud_bar.setVisible(True)
            self.hud_bar.setValue(max(0, min(100, pct)))
        self.hud_lbl.setText(text)
        self.compact_stack.setCurrentIndex(1)
        if not self.is_hud:
            self.is_hud = True
            if not self.isVisible():
                self.show()
            self._animate_to(self._target_rect_for_state(), 160, QEasingCurve.Type.OutCubic)
        self._hud_timer.start(duration_ms)

    def _clear_mini_hud(self):
        if not self.is_hud:
            return
        self.is_hud = False
        self.compact_stack.setCurrentIndex(0)
        if not self.is_expanded and not self.is_stealth:
            self._animate_to(self._target_rect_for_state(), 180, QEasingCurve.Type.OutCubic)

    def _reveal_expanded_panel(self):
        if self.is_expanded:
            self.expanded_panel.setVisible(True)

    def _on_anim_finished(self):
        if self.is_expanded:
            self.expanded_panel.setVisible(True)
        else:
            self.expanded_panel.setVisible(False)
            self.setMinimumSize(0, 0)
            self.compact_bar.setVisible(not self.is_stealth)
            QTimer.singleShot(350, self._trim_memory)

    def expand(self):
        if self.is_expanded:
            return
        if not self.isVisible():
            self.show()
        set_click_through(int(self.winId()), False)
        self.is_expanded = True
        self.is_stealth = False
        self.is_hud = False
        self.compact_bar.setVisible(False)
        self.expanded_panel.setVisible(False)
        self.bento_calendar.refresh()
        self._sync_telemetry_flags()
        QTimer.singleShot(220, lambda: (self.vpn.check_status(force_cli=True), self.bluetooth.refresh()))
        if self.pages.currentIndex() == 2 and 2 in self._tab_built and self.ctrl_stack.currentIndex() == 2:
            self._refresh_app_mixer()

        self._animate_to(self._target_rect_for_state(), 185, QEasingCurve.Type.OutExpo)

    def collapse(self):
        if not self.is_expanded:
            return
        self.is_expanded = False
        self.is_hud = False
        self.compact_stack.setCurrentIndex(0)
        self._reveal_timer.stop()
        self.expanded_panel.setVisible(False)
        self._sync_telemetry_flags()

        fg = self.awareness.current_state
        should_stealth = (
            fg == "maximized"
            and self.cfg.get("notch_mode") == "auto_stealth"
            and not self.cfg.get("appbar_reserve", False)
        )
        self.is_stealth = should_stealth
        self.compact_bar.setVisible(False)
        self._animate_to(self._target_rect_for_state(), 160, QEasingCurve.Type.OutCubic)

        if self.isVisible():
            set_click_through(int(self.winId()), should_stealth)
        if fg in ("fullscreen", "d3d_fullscreen") and not self.cfg.get("appbar_reserve", False):
            QTimer.singleShot(215, self._hide_if_fullscreen)

    def _hide_if_fullscreen(self):
        if (
            not self.is_expanded
            and self.awareness.current_state in ("fullscreen", "d3d_fullscreen")
            and not self.cfg.get("appbar_reserve", False)
        ):
            self.hide()

    # ── Foreground & Stealth State ───────────────────────────────────
    def _on_foreground_state_changed(self, fg_state: str):
        self.wallpaper.on_foreground_state(fg_state)
        if self.floating_taskbar is not None:
            self.floating_taskbar.on_foreground_state(fg_state)
        if self.is_expanded or self.cfg.get("appbar_reserve", False):
            return

        if fg_state in ("fullscreen", "d3d_fullscreen"):
            self.hide()
            return

        if not self.isVisible():
            self.show()

        want_stealth = (fg_state == "maximized" and self.cfg.get("notch_mode") == "auto_stealth")
        if want_stealth != self.is_stealth:
            self.is_stealth = want_stealth
            self.compact_bar.setVisible(False)
            set_click_through(int(self.winId()), want_stealth)
            self._animate_to(self._target_rect_for_state(), 180, QEasingCurve.Type.OutCubic)
            self.update()

    def _on_stealth_dwell(self):
        if not self.is_expanded and (self.is_stealth or self.awareness.current_state == "fullscreen"):
            self.expand()

    def _toggle_stealth_mode(self):
        cur = self.cfg.get("notch_mode", "auto_stealth")
        new_mode = "always_visible" if cur == "auto_stealth" else "auto_stealth"
        self.cfg["notch_mode"] = new_mode
        save_config(self.cfg)
        self._sync_mode_buttons()
        self._on_foreground_state_changed(self.awareness.current_state)
        self._show_toast("Auto-Stealth On" if new_mode == "auto_stealth" else "Always Visible")

    def _sync_idle_style_ui(self):
        style = self.cfg.get("idle_style", "clock")
        use_eyes = (style == "eyes") and not self.active_media_session
        self.compact_eyes.setVisible(use_eyes)
        self.compact_eyes.set_active(use_eyes)
        self.compact_title.setVisible(not use_eyes or self.active_media_session)

    def _sync_mode_buttons(self):
        if 2 not in self._tab_built:
            return
        stealth_on = self.cfg.get("notch_mode", "auto_stealth") == "auto_stealth"
        self.tile_stealth.set_state("Auto" if stealth_on else "Always", active=stealth_on)

    def _on_tab_selected(self, index: int):
        self._ensure_tab_built(index)
        self.pages.setCurrentIndex(index)
        self._sync_telemetry_flags()
        if index == 2 and self.ctrl_stack.currentIndex() == 2:
            self._refresh_app_mixer()
        self.update()

    def _sync_telemetry_flags(self):
        if hasattr(self, "telemetry_worker"):
            wcfg = self.cfg.get("widgets", {})
            sample_audio = self.is_expanded and self.pages.currentIndex() in (1, 2)
            sample_procs = self.is_expanded and self.pages.currentIndex() == 6
            sample_gpu = (
                (self.is_expanded and self.pages.currentIndex() in (0, 6))
                or bool(wcfg.get("detached_stats", False))
                or bool(wcfg.get("game_bar_enabled", False))
            )
            self.telemetry_worker.set_detail_flags(sample_audio, sample_procs, sample_gpu)

    # ── Workers & Startup ────────────────────────────────────────────
    def _init_controllers(self):
        pct, muted, name = self.audio.get_speaker_state()
        self._last_spk_pct = pct
        self._last_spk_muted = muted
        self._apply_audio_ui(pct, muted, name)

        avail, mic_muted, _ = self.audio.get_mic_state()
        self._last_mic_muted = mic_muted
        self._apply_mic_ui(avail, mic_muted)

        self._last_bri_pct = get_initial_brightness()
        if 2 in self._tab_built:
            self.slider_bri.setValue(self._last_bri_pct)
        self._sync_mode_buttons()
        self._update_pomodoro_ui()

    def _start_workers(self):
        self.media_worker = MediaWorker(
            ignored_title_fn=lambda: os.path.basename(self.cfg.get("wallpaper", {}).get("active_path", "") or "")
        )
        self.media_worker.media_updated.connect(self._on_media_updated)
        self.media_worker.start()

        self.telemetry_worker = TelemetryWorker()
        self.telemetry_worker.telemetry_updated.connect(self._on_telemetry_updated)
        self.telemetry_worker.start()

        self.vpn.check_status(force_cli=False)
        self.bluetooth.refresh()
        self.weather.start()

    # ── Weather Callbacks ────────────────────────────────────────────
    def _on_weather_location_resolved(self, lat: float, lon: float, city: str):
        self.cfg["weather_lat"] = lat
        self.cfg["weather_lon"] = lon
        self.cfg["weather_city"] = city
        save_config(self.cfg)

    def _on_weather_updated(self, w: dict):
        if w.get("ok"):
            self._weather_data = w
            temp = w.get("temp_c", "--")
            hi = w.get("temp_hi", temp)
            lo = w.get("temp_lo", temp)
            cond = w.get("cond", "Clear")
            icon_name = w.get("icon", "cloud")
            self._weather_temp_str = f"{temp}°C"

            self.bento_temp.setText(f"{temp}°")
            self.bento_cond.setText(cond)
            self.bento_hl.setText(f"H {hi}°  L {lo}°")
            self.bento_w_icon.setPixmap(svg_pixmap(icon_name, "#FBBF24" if icon_name == "sun" else "#38BDF8", 16))
            if not self.active_media_session:
                self._update_compact_title("")
            if self.detached_weather is not None:
                self.detached_weather.update_weather(w)

    # ── Media, Ambient Glow & Synced Lyrics ──────────────────────────
    def _on_media_updated(self, data: dict):
        self._last_media_data = {k: v for k, v in data.items() if k != "thumb_bytes"}
        tab1 = 1 in self._tab_built
        has_session = data.get("has_session", False)
        was_active = self.active_media_session
        self.active_media_session = has_session
        is_playing = data.get("is_playing", False)
        self.media_is_playing = is_playing

        self.compact_wave.set_playing(is_playing)
        if tab1:
            self.media_wave.set_playing(is_playing)

        if has_session:
            title = data.get("title", "Unknown Track")
            artist = data.get("artist", "Unknown Artist")
            app_name = data.get("app", "Media")
            track_changed = data.get("track_changed", False)
            if track_changed:
                self._seek_guard_until = 0.0
            in_seek_guard = (time.monotonic() < self._seek_guard_until)
            if not in_seek_guard:
                self._media_pos = data.get("position", 0.0)
            self._media_duration = data.get("duration", 0.0)

            self.home_title.setText(title)
            self.home_artist.setText(f"{artist}")
            icon_name = "pause" if is_playing else "play"
            self.home_btn_play.setIcon(svg_icon(icon_name, "#FFFFFF", 13))

            if tab1:
                self.media_app_lbl.setText(f"MEDIA • {app_name.upper()}")
                self.media_title.setText(title)
                self.media_artist.setText(artist)
                self.btn_play.setIcon(svg_icon(icon_name, "#FFFFFF", 15))
                if self._media_duration > 0:
                    self.timeline_slider.setInteractive(True)
                    if not self.timeline_slider._dragging and not in_seek_guard:
                        pct = int(min(100, max(0, (self._media_pos / self._media_duration) * 100)))
                        self.timeline_slider.setValue(pct)
                        rem = max(0.0, self._media_duration - self._media_pos)
                        self.timeline_slider.setLabelOverride(f"{format_duration(self._media_pos)} / -{format_duration(rem)}")
                else:
                    self.timeline_slider.setInteractive(False)
                    self.timeline_slider.setValue(0)
                    self.timeline_slider.setLabelOverride("--:-- / --:--")

            thumb_bytes = data.get("thumb_bytes")
            if thumb_bytes:
                pix = QPixmap()
                if pix.loadFromData(thumb_bytes) and not pix.isNull():
                    self._accent_color = extract_accent_color(pix)
                    self._backdrop_pix = pix.scaled(
                        160, 80,
                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    self._last_art_pix = pix.scaled(
                        64, 64,
                        Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                    self.home_art.setPixmap(self._round_pixmap(self._last_art_pix, 30, 7))
                    self.compact_thumb.setPixmap(self._round_pixmap(self._last_art_pix, 18, 5))
                    self.compact_thumb.setVisible(True)
                    if tab1:
                        self.media_art.setPixmap(self._round_pixmap(self._last_art_pix, 56, 12))
                    self.update()
            elif track_changed:
                self._reset_artwork()
                self.update()

            if track_changed:
                self._current_track_key = f"{artist}||{title}"
                self._synced_lyrics = []
                self._plain_lyrics = []
                self._active_lyric_idx = -1
                self._render_lyrics_empty("Searching lyrics...")
                self.lyrics.fetch(artist, title)
            self._update_compact_title(title)
            self._sync_lyric_highlight()
        else:
            self._media_pos = 0.0
            self._media_duration = 0.0
            self._current_track_key = ""
            self.home_title.setText("No Media Active")
            self.home_artist.setText("Play audio in any app")
            self.home_btn_play.setIcon(svg_icon("play", "#FFFFFF", 13))
            if tab1:
                self.media_app_lbl.setText("MEDIA STUDIO")
                self.media_title.setText("No Media Active")
                self.media_artist.setText("Play audio or video in any app")
                self.timeline_slider.setInteractive(False)
                self.timeline_slider.setValue(0)
                self.timeline_slider.setLabelOverride("--:-- / --:--")
                self.btn_play.setIcon(svg_icon("play", "#FFFFFF", 15))
            if data.get("track_changed", False):
                self._reset_artwork()
                self._render_lyrics_empty("Play a track for synced lyrics")
                self.update()
            self._update_compact_title("")

        self._sync_idle_style_ui()
        if was_active != has_session and not self.is_expanded and not self.is_stealth and not self.is_hud:
            self._animate_to(self._target_rect_for_state(), 200, QEasingCurve.Type.OutCubic)

    def _reset_artwork(self):
        self._accent_color = QColor(DEFAULT_ACCENT)
        self._backdrop_pix = None
        self._last_art_pix = None
        self.home_art.setPixmap(svg_pixmap("music", "#FFFFFF", 14))
        if 1 in self._tab_built:
            self.media_art.setPixmap(svg_pixmap("music", "#FFFFFF", 22))
        self.compact_thumb.setVisible(False)

    def _update_compact_title(self, title: str):
        if self.active_media_session and title:
            fm = QFontMetrics(self.compact_title.font())
            self.compact_title.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self.compact_title.setText(fm.elidedText(title, Qt.TextElideMode.ElideRight, 180))
        else:
            self.compact_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            clk = datetime.now().strftime("%I:%M %p")
            self.compact_title.setText(f"{clk} • {self._weather_temp_str}" if self._weather_temp_str else clk)

    @staticmethod
    def _round_pixmap(pix: QPixmap, size: int, radius: float) -> QPixmap:
        scaled = pix.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        rounded = QPixmap(size, size)
        rounded.fill(Qt.GlobalColor.transparent)
        p = QPainter(rounded)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, size, size), radius, radius)
        p.setClipPath(path)
        p.drawPixmap(0, 0, scaled)
        p.end()
        return rounded

    def _on_lyrics_ready(self, track_key: str, synced: list, plain: list):
        if track_key != self._current_track_key:
            return
        self._synced_lyrics = synced
        self._plain_lyrics = plain
        self._active_lyric_idx = -1
        if 1 not in self._tab_built:
            return
        self._clear_layout(self.lyrics_layout)
        self._lyric_labels = []
        lines = [ln for _, ln in synced] if synced else plain
        if not lines:
            self._render_lyrics_empty("No lyrics found")
            return
        for ln in lines:
            lbl = QLabel(ln)
            lbl.setWordWrap(True)
            lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.DemiBold if synced else QFont.Weight.Normal))
            lbl.setStyleSheet("color: #64748B; padding: 1px 0;")
            self.lyrics_layout.addWidget(lbl)
            self._lyric_labels.append(lbl)
        self.lyrics_layout.addStretch(1)
        self._sync_lyric_highlight()

    def _render_lyrics_empty(self, msg: str):
        if 1 not in self._tab_built:
            return
        self._clear_layout(self.lyrics_layout)
        self._lyric_labels = []
        lbl = QLabel(msg)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setWordWrap(True)
        lbl.setFont(QFont("Segoe UI", 8))
        lbl.setStyleSheet("color: #64748B;")
        self.lyrics_layout.addStretch(1)
        self.lyrics_layout.addWidget(lbl)
        self.lyrics_layout.addStretch(1)

    def _sync_lyric_highlight(self):
        if 1 not in self._tab_built or not self._synced_lyrics or not self._lyric_labels:
            return
        idx = -1
        for i, (t_sec, _) in enumerate(self._synced_lyrics):
            if self._media_pos + 0.2 >= t_sec:
                idx = i
            else:
                break
        if idx == self._active_lyric_idx:
            return
        if 0 <= self._active_lyric_idx < len(self._lyric_labels):
            self._lyric_labels[self._active_lyric_idx].setStyleSheet("color: #64748B; padding: 1px 0;")
        self._active_lyric_idx = idx
        if 0 <= idx < len(self._lyric_labels):
            active_lbl = self._lyric_labels[idx]
            active_lbl.setStyleSheet("color: #F8FAFC; font-weight: bold; padding: 1px 0;")
            self.lyrics_scroll.ensureWidgetVisible(active_lbl, 0, 40)

    def _on_timeline_preview(self, pct: int):
        if self._media_duration > 0 and self.timeline_slider._dragging:
            target = (pct / 100.0) * self._media_duration
            rem = max(0.0, self._media_duration - target)
            self.timeline_slider.setLabelOverride(f"{format_duration(target)} / -{format_duration(rem)}")

    def _on_media_seek(self, pct: int):
        if self._media_duration > 0:
            target = (pct / 100.0) * self._media_duration
            self._media_pos = target
            self._seek_guard_until = time.monotonic() + 1.0
            rem = max(0.0, self._media_duration - target)
            self.timeline_slider.setValue(pct)
            self.timeline_slider.setLabelOverride(f"{format_duration(target)} / -{format_duration(rem)}")
            self._sync_lyric_highlight()
            ticks = int(target * 10_000_000)
            self.media_worker.enqueue_command("seek", ticks)

    # ── Audio, Per-App Mixer, Brightness & Mini HUD ──────────────────
    def _switch_ctrl_view(self, stack_idx: int):
        self.ctrl_stack.setCurrentIndex(stack_idx)
        self.btn_ctrl_tiles.setProperty("active", "true" if stack_idx in (0, 1) else "false")
        self.btn_ctrl_mixer.setProperty("active", "true" if stack_idx == 2 else "false")
        for b in (self.btn_ctrl_tiles, self.btn_ctrl_mixer):
            b.style().unpolish(b)
            b.style().polish(b)
        self.btn_mixer_refresh.setVisible(stack_idx == 2)
        if stack_idx == 2:
            self._refresh_app_mixer()

    def _refresh_app_mixer(self):
        self._clear_layout(self.mixer_layout)
        sessions = self.audio.list_app_sessions()
        if not sessions:
            lbl = QLabel("No active audio applications playing right now.")
            lbl.setFont(QFont("Segoe UI", 8))
            lbl.setStyleSheet("color: #64748B;")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.mixer_layout.addStretch(1)
            self.mixer_layout.addWidget(lbl)
            self.mixer_layout.addStretch(1)
            return

        for s in sessions[:10]:
            pid = s["pid"]
            row_w = QWidget()
            row = QHBoxLayout(row_w)
            row.setContentsMargins(2, 1, 2, 1)
            row.setSpacing(6)

            nm = QLabel(s["name"][:16])
            nm.setFixedWidth(98)
            nm.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            nm.setStyleSheet("color: #E2E8F0;")
            row.addWidget(nm)

            mbtn = QPushButton()
            mbtn.setFixedSize(20, 20)
            mbtn.setCursor(Qt.CursorShape.PointingHandCursor)
            mbtn.setIcon(svg_icon("mute" if s["muted"] else "volume", "#F472B6" if s["muted"] else "#CBD5E1", 10))
            mbtn.setStyleSheet("QPushButton { background: rgba(255,255,255,0.06); border: none; border-radius: 10px; }")
            mbtn.clicked.connect(lambda _c=False, p=pid: self._toggle_app_mute(p))
            row.addWidget(mbtn)

            sl = ThickLiquidSlider("volume", s["volume_pct"], "#6366F1", "#38BDF8", height=18)
            sl.valueChanged.connect(lambda v, p=pid: self.audio.set_app_volume(p, v))
            row.addWidget(sl, 1)
            self.mixer_layout.addWidget(row_w)
        self.mixer_layout.addStretch(1)

    def _toggle_app_mute(self, pid: int):
        self.audio.toggle_app_mute(pid)
        self._refresh_app_mixer()

    def _apply_audio_ui(self, pct: int, muted: bool, name: str):
        self._last_audio_state = (pct, muted, name)
        if 2 not in self._tab_built:
            return
        if not self.slider_vol._dragging:
            self.slider_vol.setValue(pct)
        self.btn_mute.setIcon(svg_icon("mute" if muted else "volume", "#F8FAFC", 12))
        fm = QFontMetrics(self.audio_dev_pill.font())
        self.audio_dev_pill.setText(fm.elidedText(name, Qt.TextElideMode.ElideRight, 95))
        self.audio_dev_pill.setToolTip(f"Output: {name}")

    def _apply_mic_ui(self, avail: bool, muted: bool):
        self._last_mic_state = (avail, muted)
        if 2 not in self._tab_built:
            return
        if not avail:
            self.tile_mic.set_icon_name("mic_off")
            self.tile_mic.set_state("N/A", active=False)
        elif muted:
            self.tile_mic.set_icon_name("mic_off")
            self.tile_mic.set_state("Muted", active=False, color="#F87171")
        else:
            self.tile_mic.set_icon_name("mic")
            self.tile_mic.set_state("Live", active=True)

    def _show_audio_devices_menu(self):
        devices, current_id = self.audio.list_output_devices()
        menu = QMenu(self)
        menu.setObjectName("GlassMenu")
        if not devices:
            act = menu.addAction("No output endpoints")
            act.setEnabled(False)
        else:
            for dev_id, dev_name in devices:
                act = menu.addAction(("✓ " if dev_id == current_id else "   ") + dev_name)
                act.triggered.connect(lambda _c=False, i=dev_id, n=dev_name: self._select_audio_device(i, n))
        self._menu_open = True
        self.collapse_timer.stop()
        try:
            menu.exec(self.audio_dev_pill.mapToGlobal(self.audio_dev_pill.rect().bottomLeft()))
        finally:
            self._menu_open = False

    def _select_audio_device(self, dev_id: str, friendly_name: str):
        if self.audio.set_default_output(dev_id):
            self._show_toast(f"Out: {friendly_name[:16]}")
            pct, muted, name = self.audio.get_speaker_state()
            self._apply_audio_ui(pct, muted, name)

    def _on_volume_changed(self, val: int):
        self._last_spk_pct = val
        if self._last_audio_state is not None:
            self._last_audio_state = (val, self._last_audio_state[1], self._last_audio_state[2])
        self.audio.set_volume(val)
        if 2 in self._tab_built:
            self.btn_mute.setIcon(svg_icon("mute" if val == 0 else "volume", "#F8FAFC", 12))

    def _toggle_mute(self):
        muted = self.audio.toggle_mute()
        if muted is not None:
            self._last_spk_muted = muted
            if self._last_audio_state is not None:
                self._last_audio_state = (self._last_audio_state[0], muted, self._last_audio_state[2])
            if 2 in self._tab_built:
                self.btn_mute.setIcon(svg_icon("mute" if muted else "volume", "#F8FAFC", 12))
            self._show_toast("Muted" if muted else "Unmuted")

    def _toggle_mic_mute(self):
        ok, muted = self.audio.toggle_mic_mute()
        if ok:
            self._last_mic_muted = muted
            self._apply_mic_ui(True, muted)
            self._show_toast("Mic Muted" if muted else "Mic On")
            self._show_mini_hud("mic_off" if muted else "mic", "Microphone muted" if muted else "Microphone on", pct=None)
        else:
            self._show_toast("No Mic")

    def _on_brightness_changed(self, val: int):
        with self._bri_lock:
            self._pending_bri = val
        self._bri_timer.start()

    def _flush_brightness(self):
        with self._bri_lock:
            val = self._pending_bri
            self._pending_bri = None
        if val is None or not HAS_SBC:
            return
        threading.Thread(target=lambda: set_brightness_value(val), daemon=True).start()

    # ── Focus Timer, VPN, BT, Night Light & Coffee ───────────────────
    def _adjust_pomodoro(self, delta_mins: int):
        self.pomodoro_running = False
        self.pomodoro_mins = max(5, min(90, self.pomodoro_mins + delta_mins))
        self.pomodoro_total_secs = self.pomodoro_mins * 60
        self.pomodoro_secs = self.pomodoro_total_secs
        self.lbl_f_mins.setText(f"{self.pomodoro_mins}m")
        self._update_pomodoro_ui()

    def _toggle_pomodoro(self):
        self.pomodoro_running = not self.pomodoro_running
        if not self.pomodoro_running and self.pomodoro_secs == 0:
            self.pomodoro_secs = self.pomodoro_total_secs
        self._update_pomodoro_ui()

    def _reset_pomodoro(self):
        self.pomodoro_running = False
        self.pomodoro_secs = self.pomodoro_total_secs
        self._update_pomodoro_ui()

    def _update_pomodoro_ui(self):
        m, s = divmod(self.pomodoro_secs, 60)
        self.focus_ring.update_ring(self.pomodoro_secs, self.pomodoro_total_secs, self.pomodoro_running)
        self.btn_focus_start.setIcon(svg_icon("pause" if self.pomodoro_running else "play", "#FFFFFF", 10))
        if self.pomodoro_running:
            self.compact_focus.setText(f"{m:02d}:{s:02d}")
            self.compact_focus.setVisible(True)
        else:
            self.compact_focus.setVisible(False)

    def _toggle_coffee(self):
        self.coffee_enabled = not self.coffee_enabled
        set_coffee_awake(self.coffee_enabled)
        if 2 in self._tab_built:
            self.btn_coffee_mini.setProperty("active", "true" if self.coffee_enabled else "false")
            self.btn_coffee_mini.style().unpolish(self.btn_coffee_mini)
            self.btn_coffee_mini.style().polish(self.btn_coffee_mini)
        self._show_toast("Coffee On" if self.coffee_enabled else "Coffee Off")

    def _on_vpn_status(self, connected: bool, details: str):
        self._last_vpn_state = (connected, details)
        if 2 not in self._tab_built:
            return
        if connected:
            self.tile_vpn.set_state(details, active=True, color="#FB923C", accent_rgba="rgba(251,146,60,0.45)", bg_rgba="rgba(249,115,22,0.16)")
        else:
            self.tile_vpn.set_state("Offline", active=False)

    def _on_bt_state(self, avail: bool, is_on: bool):
        self._last_bt_state = (avail, is_on)
        if 2 not in self._tab_built:
            return
        if not avail:
            self.tile_bt.set_state("N/A", active=False)
        elif is_on:
            self.tile_bt.set_state("Enabled", active=True, color="#38BDF8", accent_rgba="rgba(56,189,248,0.45)", bg_rgba="rgba(56,189,248,0.15)")
        else:
            self.tile_bt.set_state("Off", active=False)

    def _apply_night_light_ui(self, apply_gamma: bool = True):
        modes = [
            ("Off", False, None, None, None),
            ("Warm", True, "#FBBF24", "rgba(251,191,36,0.45)", "rgba(245,158,11,0.16)"),
            ("Deep", True, "#F97316", "rgba(249,115,22,0.50)", "rgba(234,88,12,0.18)"),
        ]
        lbl, active, col, acc, bg = modes[self.gamma_mode]
        if 2 in self._tab_built:
            self.tile_night.set_state(lbl, active=active, color=col, accent_rgba=acc, bg_rgba=bg)
        if apply_gamma:
            apply_gamma_all_displays(self.gamma_mode)

    def _cycle_night_light(self):
        self.gamma_mode = (self.gamma_mode + 1) % 3
        self._apply_night_light_ui()

    def _reset_night_light(self):
        self.gamma_mode = 0
        self._apply_night_light_ui()

    def _second_tick(self):
        now = datetime.now()
        if not self.active_media_session:
            self._update_compact_title("")
        elif self.media_is_playing and self._media_duration > 0:
            self._media_pos = min(self._media_duration, self._media_pos + 1.0)
            if 1 in self._tab_built:
                if not self.timeline_slider._dragging:
                    pct = int(min(100, max(0, (self._media_pos / self._media_duration) * 100)))
                    self.timeline_slider.setValue(pct)
                    rem = max(0.0, self._media_duration - self._media_pos)
                    self.timeline_slider.setLabelOverride(f"{format_duration(self._media_pos)} / -{format_duration(rem)}")
                    self.timeline_slider._tick_phase += 2.5
                    self.timeline_slider.update()
                self._sync_lyric_highlight()

        if self.pomodoro_running and self.pomodoro_secs > 0:
            self.pomodoro_secs -= 1
            self._update_pomodoro_ui()
            if self.pomodoro_secs == 0:
                self.pomodoro_running = False
                self._update_pomodoro_ui()
                self._show_toast("Focus Done!", 3200)

        vpn_interval = 6 if self.is_expanded else 15
        if now.second % vpn_interval == 0:
            self.vpn.check_status(force_cli=False)

    # ── Telemetry Updates (Bento + System + Desktop Companions) ──────
    def _on_telemetry_updated(self, d: dict):
        self._last_telemetry_data = d
        cpu = int(d.get("cpu_pct", 0))
        gpu = int(d.get("gpu_pct", 0))
        gpu_t = int(d.get("gpu_temp", 0))
        ram = int(d.get("ram_pct", 0))
        down_s = d.get("down_spd", "0 KB/s")
        up_s = d.get("up_spd", "0 KB/s")

        # Bento telemetry card
        self._bento_bars["CPU"][0].setValue(cpu)
        self._bento_bars["CPU"][1].setText(f"{cpu}%")
        self._bento_bars["GPU"][0].setValue(gpu)
        self._bento_bars["GPU"][1].setText(f"{gpu}% {gpu_t}°" if gpu_t > 0 else f"{gpu}%")
        self._bento_bars["RAM"][0].setValue(ram)
        self._bento_bars["RAM"][1].setText(f"{ram}%")
        self.bento_net_lbl.setText(f"↓ {down_s}   ↑ {up_s}")

        wifi_txt = d.get("wifi_txt", "Unknown")
        wifi_ok = d.get("wifi_ok", False)
        self._last_wifi_state = (wifi_txt, wifi_ok)
        if 2 in self._tab_built:
            self.tile_wifi.set_state(wifi_txt, active=wifi_ok)

        if "drives" in d:
            self._last_drives = d["drives"]

        # System tab (built lazily on first visit)
        if 6 in self._tab_built:
            self.gauge_cpu.update_metric(f"{cpu}%", cpu)
            self.gauge_gpu.update_metric(f"{gpu}% • {gpu_t}°C" if gpu_t > 0 else f"{gpu}%", gpu)
            self.gauge_ram.update_metric(d["ram_txt"], ram)
            plug_str = "Plugged" if d["bat_plugged"] else "Battery"
            secs = d.get("bat_secs", -1)
            if not d["bat_plugged"] and secs and 0 < secs < 86400:
                hrs, rem = divmod(secs // 60, 60)
                plug_str = f"{hrs}h{rem:02d}m"
            self.gauge_bat.update_metric(f"{d['bat_pct']}% {plug_str}", d["bat_pct"])

            if "drives" in d:
                self._update_drive_gauges(d["drives"])

            if "top_procs" in d:
                procs = d["top_procs"]
                for idx, (nl, vl) in enumerate(self._proc_rows):
                    if idx < len(procs):
                        pr = procs[idx]
                        nl.setText(pr["name"])
                        vl.setText(f"{pr['cpu']:.0f}% • {pr['mem_mb']}MB")
                    else:
                        nl.setText("—")
                        vl.setText("")

        # Propagate to active detached widgets / taskbar / game bar
        if self.detached_stats is not None:
            self.detached_stats.update_telemetry(d)
        if self.game_bar is not None:
            self.game_bar.update_telemetry(d)
        if self.floating_taskbar is not None:
            self.floating_taskbar.update_telemetry(d)

        # Volume / Mute change -> Mini HUD in compact notch!
        if "audio" in d:
            a = d["audio"]
            spk_pct, spk_muted = a["spk_pct"], a["spk_muted"]
            if self._last_spk_pct is not None and (spk_pct != self._last_spk_pct or spk_muted != self._last_spk_muted):
                self._show_mini_hud(
                    "mute" if spk_muted or spk_pct == 0 else "volume",
                    "Muted" if spk_muted else f"{spk_pct}%",
                    pct=0 if spk_muted else spk_pct,
                )
            self._last_spk_pct = spk_pct
            self._last_spk_muted = spk_muted
            self._apply_audio_ui(spk_pct, spk_muted, a["spk_name"])
            self._apply_mic_ui(a["mic_avail"], a["mic_muted"])

    def _update_drive_gauges(self, drives: list[dict]):
        if len(drives) != len(self._drive_gauges):
            self._clear_layout(self.drives_layout)
            self._drive_gauges = []
            for drv in drives[:3]:
                g = VitalGauge(f"Drive {drv['label']}", f"{drv['free_gb']} GB Free", drv["pct"], "#F472B6", "#FB7185")
                self.drives_layout.addWidget(g)
                self._drive_gauges.append(g)
        else:
            for g, drv in zip(self._drive_gauges, drives):
                g.update_metric(f"{drv['free_gb']} GB Free", drv["pct"], name=f"Drive {drv['label']}")

    # ── Wi-Fi Scanner ────────────────────────────────────────────────
    def _open_wifi_scanner(self):
        self._switch_ctrl_view(1)
        self._trigger_wifi_scan()

    def _trigger_wifi_scan(self):
        if self.wifi_worker is not None and self.wifi_worker.isRunning():
            return
        self._clear_layout(self.wifi_list_box)
        lbl = QLabel("Scanning nearby networks...")
        lbl.setStyleSheet("color: #94A3B8;")
        self.wifi_list_box.addWidget(lbl)
        worker = WifiScanWorker(self)
        worker.scan_completed.connect(self._on_wifi_scan_completed)
        worker.finished.connect(worker.deleteLater)
        worker.finished.connect(self._on_wifi_scan_finished)
        self.wifi_worker = worker
        worker.start()

    def _on_wifi_scan_finished(self):
        self.wifi_worker = None

    def _connect_wifi(self, ssid: str):
        threading.Thread(
            target=lambda: subprocess.run(["netsh", "wlan", "connect", f"name={ssid}"], capture_output=True, timeout=4, creationflags=NO_WINDOW),
            daemon=True,
        ).start()
        self.tile_wifi.set_state("Connecting...", active=False, color="#38BDF8")
        self._switch_ctrl_view(0)

    def _on_wifi_scan_completed(self, networks: list):
        self._clear_layout(self.wifi_list_box)
        if not networks:
            self.wifi_list_box.addWidget(QLabel("No Wi-Fi networks found."))
            return
        for net in networks[:3]:
            btn = QPushButton()
            btn.setFixedHeight(24)
            btn.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.09); border-radius: 7px; padding: 0 8px; }"
                "QPushButton:hover { background: rgba(56,189,248,0.18); }"
            )
            row = QHBoxLayout(btn)
            row.setContentsMargins(6, 0, 6, 0)
            sl = QLabel(("★ " if net.get("saved") else "") + net["ssid"])
            sl.setStyleSheet("color: #F8FAFC; font-weight: 600;")
            row.addWidget(sl, 1)
            sg = QLabel(net["signal"])
            sg.setStyleSheet("color: #38BDF8;")
            row.addWidget(sg)
            ssid = net["ssid"]
            btn.clicked.connect(lambda _c=False, s=ssid: self._connect_wifi(s))
            self.wifi_list_box.addWidget(btn)

    # ── Eyedropper, Clipboard, Scratchpad, Shelf & Phone QR ──────────
    def _start_eyedropper(self):
        self._dialog_open = True
        self.collapse()
        QTimer.singleShot(250, self._launch_eyedropper)

    def _launch_eyedropper(self):
        try:
            screen = self._app.primaryScreen()
            if screen is None:
                self._dialog_open = False
                return
            ov = EyedropperOverlay(screen.grabWindow(0), screen.geometry())
            ov.color_picked.connect(self._on_color_picked)
            ov.cancelled.connect(self._on_eyedropper_cancelled)
            self._eyedropper = ov
            ov.show()
            ov.activateWindow()
        except Exception:
            self._dialog_open = False

    def _on_color_picked(self, hex_code: str):
        self._eyedropper = None
        self._dialog_open = False
        self.clipboard.copy_back(hex_code)
        self.expand()
        self.top_nav.set_active(4, emit=True)
        self._show_toast(f"Picked {hex_code}", 2500)

    def _on_eyedropper_cancelled(self):
        self._eyedropper = None
        self._dialog_open = False
        self.expand()

    def _render_clipboard_items(self, items: list[dict]):
        self._last_clip_items = list(items)
        if 4 not in self._tab_built:
            return
        self._clear_layout(self.clip_list_layout)
        if not items:
            lbl = QLabel("Copy text, links, colors, or code...")
            lbl.setStyleSheet("color: #64748B;")
            lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.clip_list_layout.addWidget(lbl)
            self.clip_list_layout.addStretch(1)
            return

        badge_colors = {
            "COLOR": ("#F472B6", "rgba(244, 114, 182, 0.16)"),
            "LINK": ("#38BDF8", "rgba(56, 189, 248, 0.16)"),
            "CODE": ("#A78BFA", "rgba(167, 139, 250, 0.16)"),
            "TEXT": ("#94A3B8", "rgba(148, 163, 184, 0.14)"),
        }
        for item in items[:15]:
            text, kind = item["text"], item["kind"]
            btn = QPushButton()
            btn.setFixedHeight(24)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                "QPushButton { background: rgba(255,255,255,0.04); border: 1px solid rgba(255,255,255,0.07); border-radius: 7px; padding: 0 5px; }"
                "QPushButton:hover { background: rgba(139,92,246,0.18); }"
            )
            row = QHBoxLayout(btn)
            row.setContentsMargins(4, 0, 4, 0)
            row.setSpacing(5)
            fg, bg = badge_colors.get(kind, badge_colors["TEXT"])
            tag = QLabel(kind)
            tag.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            tag.setStyleSheet(f"color: {fg}; background: {bg}; border-radius: 3px; padding: 1px 4px;")
            row.addWidget(tag)
            one_line = " ".join(text.splitlines())
            preview = QLabel(one_line[:28] + ("…" if len(one_line) > 28 else ""))
            preview.setFont(QFont("Consolas" if kind == "CODE" else "Segoe UI", 8))
            preview.setStyleSheet("color: #E2E8F0;")
            row.addWidget(preview, 1)
            btn.clicked.connect(lambda _c=False, t=text: (self.clipboard.copy_back(t), self._show_toast("Copied")))
            self.clip_list_layout.addWidget(btn)
        self.clip_list_layout.addStretch(1)

    def _scratchpad_path(self) -> str:
        ensure_appdata_dirs()
        return os.path.join(DATA_DIR, "scratchpad.txt")

    def _load_scratchpad(self):
        try:
            p = self._scratchpad_path()
            if os.path.exists(p):
                self.scratchpad_edit.blockSignals(True)
                with open(p, "r", encoding="utf-8") as f:
                    self.scratchpad_edit.setPlainText(f.read())
                self.scratchpad_edit.blockSignals(False)
        except Exception:
            pass

    def _on_scratch_text_changed(self):
        self.scratch_saved_lbl.setText("Saving...")
        self._scratch_timer.start()

    def _save_scratchpad(self):
        try:
            with open(self._scratchpad_path(), "w", encoding="utf-8") as f:
                f.write(self.scratchpad_edit.toPlainText())
            self.scratch_saved_lbl.setText("Saved")
        except Exception:
            pass

    def _pick_shelf_files(self):
        self._dialog_open = True
        self.collapse_timer.stop()
        try:
            paths, _ = QFileDialog.getOpenFileNames(self, "Add Files to Drop Shelf", os.path.expanduser("~"))
        finally:
            self._dialog_open = False
        added = 0
        for p in paths:
            if p and os.path.exists(p) and p not in self._shelf_files:
                self._shelf_files.append(p)
                added += 1
        if added:
            self._shelf_files = self._shelf_files[-20:]
            self._render_shelf_items()

    def _remove_shelf_item(self, path: str):
        if path in self._shelf_files:
            self._shelf_files.remove(path)
            self._render_shelf_items()

    def _clear_shelf(self):
        self._shelf_files.clear()
        self._render_shelf_items()
        self._show_toast("Shelf Cleared")

    def _render_shelf_items(self):
        if 3 not in self._tab_built:
            return
        self._clear_layout(self.shelf_grid)
        if not self._shelf_files:
            empty = QLabel("Drag files onto the notch to stage them or swap via QR.")
            empty.setWordWrap(True)
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setFont(QFont("Segoe UI", 8))
            empty.setStyleSheet("color: #64748B; padding: 24px;")
            self.shelf_grid.addWidget(empty)
            self.shelf_grid.addStretch(1)
            return
        for fpath in self._shelf_files:
            chip = DropChipWidget(fpath)
            chip.removed.connect(self._remove_shelf_item)
            self.shelf_grid.addWidget(chip)
        self.shelf_grid.addStretch(1)

    def _on_phone_file_received(self, path: str):
        if path and os.path.exists(path):
            if path not in self._shelf_files:
                self._shelf_files.append(path)
                self._shelf_files = self._shelf_files[-20:]
                self._render_shelf_items()
            self._show_toast(f"Received: {os.path.basename(path)[:18]}", 3000)

    def _open_received_folder(self):
        recv_dir = os.path.join(os.path.expanduser("~"), "Downloads", "OriginIsland")
        os.makedirs(recv_dir, exist_ok=True)
        try:
            os.startfile(recv_dir)
        except Exception:
            pass

    def _toggle_phone_qr(self):
        pb = self._ensure_phone_bridge()
        url = pb.ensure_started()
        pix = pb.qr_pixmap(108)
        if not pix.isNull():
            self.qr_img_lbl.setPixmap(pix)
        self.qr_url_lbl.setText(url.replace("http://", ""))
        self.btn_qr_start.setText("Refresh QR")

    # ── System Tools & Clean Shutdown ────────────────────────────────
    def _handle_snip(self):
        self.collapse()
        QTimer.singleShot(250, trigger_snip)

    def _handle_clip(self):
        self.collapse()
        QTimer.singleShot(150, trigger_clipboard_history)

    def _action_restart(self):
        if not self.btn_restart.toolTip().startswith("Confirm"):
            self.btn_restart.setToolTip("Confirm Restart?")
            self._show_toast("Click Restart again")
            QTimer.singleShot(2500, lambda: self.btn_restart.setToolTip("Restart"))
        else:
            restart_workstation()

    def _action_shutdown(self):
        if not self.btn_shutdown.toolTip().startswith("Confirm"):
            self.btn_shutdown.setToolTip("Confirm Shutdown?")
            self._show_toast("Click Power again")
            QTimer.singleShot(2500, lambda: self.btn_shutdown.setToolTip("Power"))
        else:
            shutdown_workstation()

    @staticmethod
    def _clear_layout(lay):
        while lay.count():
            item = lay.takeAt(0)
            w = item.widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
            elif item.layout():
                OriginIslandWindow._clear_layout(item.layout())

    def shutdown_app(self):
        try:
            if self._scratch_timer.isActive():
                self._scratch_timer.stop()
                self._save_scratchpad()
            save_config(self.cfg)

            if self.coffee_enabled:
                set_coffee_awake(False)
            self.appbar_mgr.unregister()
            self.awareness.stop()
            self.wallpaper.shutdown()
            if self.floating_taskbar is not None:
                self.floating_taskbar.shutdown()
            if self.phone_bridge is not None:
                self.phone_bridge.stop()
            for w in (self.day_clock, self.detached_weather, self.detached_stats, self.game_bar, self._settings_win):
                if w is not None:
                    w.close()

            self._unregister_hotkeys()
            if hasattr(self, "_native_filter"):
                self._app.removeNativeEventFilter(self._native_filter)

            for t in (self.sec_timer, self.collapse_timer, self._bri_timer, self._reveal_timer, self._hud_timer, self._toast_timer):
                t.stop()
            self.compact_wave.set_playing(False)
            if 1 in self._tab_built:
                self.media_wave.set_playing(False)
            self.compact_eyes.set_active(False)

            if hasattr(self, "media_worker"):
                self.media_worker.stop()
                self.media_worker.wait(1200)
            if hasattr(self, "telemetry_worker"):
                self.telemetry_worker.stop()
                self.telemetry_worker.wait(1200)
            if hasattr(self, "weather"):
                self.weather.stop()
            if self.wifi_worker is not None and self.wifi_worker.isRunning():
                self.wifi_worker.wait(800)
            if hasattr(self, "tray") and self.tray:
                self.tray.hide()
        except Exception:
            pass
        self._app.quit()


def main():
    def _log_ex(exc_type, exc_val, exc_tb):
        try:
            ensure_appdata_dirs()
            with open(os.path.join(DATA_DIR, "error.log"), "a", encoding="utf-8") as f:
                traceback.print_exception(exc_type, exc_val, exc_tb, file=f)
        except Exception:
            pass
    sys.excepthook = _log_ex

    app = QApplication(sys.argv)
    app.setApplicationName("OriginIslandCockpit")
    app.setQuitOnLastWindowClosed(False)

    server_name = f"OriginIsland_IPC_{get_desktop_tag()}"
    socket = QLocalSocket()
    socket.connectToServer(server_name)
    if socket.waitForConnected(400):
        socket.write(b"TOGGLE\n")
        socket.waitForBytesWritten(400)
        socket.disconnectFromServer()
        sys.exit(0)

    QLocalServer.removeServer(server_name)
    ipc_server = QLocalServer()
    ipc_server.listen(server_name)

    island = OriginIslandWindow(app)
    island.show()
    island._refresh_glass_backdrop()
    if island.cfg.get("appbar_reserve", False):
        island.appbar_mgr.set_reserved(True, logical_height=island.compact_h)

    QTimer.singleShot(350, island.expand)
    QTimer.singleShot(2500, lambda: island.collapse() if not island.is_pinned else None)

    def handle_ipc():
        client = ipc_server.nextPendingConnection()
        if client:
            client.waitForReadyRead(400)
            msg = client.readAll().data().decode("utf-8", errors="ignore").strip()
            if "TOGGLE" in msg:
                island.collapse() if island.is_expanded else island.expand()
            elif "EXPAND" in msg:
                island.expand()
            elif "SETTINGS" in msg:
                island._open_settings_window()
            client.disconnectFromServer()

    ipc_server.newConnection.connect(handle_ipc)

    tray = QSystemTrayIcon(app)
    island.tray = tray
    tray.setIcon(svg_icon("sparkle", "#A78BFA", 20))
    tray.setToolTip("Origin Island v3 — Ctrl+Alt+Q / Alt+Space")

    def on_tray_activated(reason):
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            island.collapse() if island.is_expanded else island.expand()

    tray.activated.connect(on_tray_activated)

    tray_menu = QMenu()
    tray_menu.setObjectName("GlassMenu")
    act_toggle = QAction("Toggle Island (Ctrl+Alt+Q)", tray_menu)
    act_toggle.triggered.connect(lambda: island.collapse() if island.is_expanded else island.expand())
    tray_menu.addAction(act_toggle)

    act_settings = QAction("Open Settings...", tray_menu)
    act_settings.triggered.connect(island._open_settings_window)
    tray_menu.addAction(act_settings)

    act_pin = QAction("Pin / Unpin Island", tray_menu)
    act_pin.triggered.connect(island._toggle_pin)
    tray_menu.addAction(act_pin)

    tray_menu.addSeparator()

    act_quit = QAction("Exit", tray_menu)
    act_quit.triggered.connect(island.shutdown_app)
    tray_menu.addAction(act_quit)

    tray.setContextMenu(tray_menu)
    tray.show()

    sys.exit(app.exec())
