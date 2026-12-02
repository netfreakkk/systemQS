"""Main Origin Island window, layout, physics animation, IPC, hotkey, and tray lifecycle."""

import os
import sys
import time
import ctypes
from ctypes import wintypes
import threading
import subprocess
from datetime import datetime
import psutil

from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout,
    QLabel, QPushButton, QFrame, QTextEdit, QMenu, QStackedWidget,
    QSystemTrayIcon
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtCore import (
    Qt, QRect, QPoint, QTimer, QPropertyAnimation, QEasingCurve, QRectF,
    QAbstractNativeEventFilter
)
from PyQt6.QtGui import (
    QPainter, QColor, QLinearGradient, QRadialGradient, QPen, QBrush,
    QFont, QPixmap, QPainterPath, QCursor, QAction, QIcon, QKeyEvent, QFontMetrics
)

from .theme import BASE_STYLESHEET, GLASS_BG
from .backend import (
    NO_WINDOW, WARP_CLI, HAS_SBC, AudioController, apply_gamma_all_displays,
    format_duration, get_desktop_tag, get_initial_brightness, set_brightness_value,
    trigger_clipboard_history, trigger_snip,
)
from .widgets import ActionTile, ThickLiquidSlider, VitalGauge, WaveformVisualizer
from .workers import (
    HAS_WINSDK, MediaWorker, TelemetryWorker, WifiScanWorker,
    query_bluetooth_state, toggle_bluetooth_radio,
)

if HAS_WINSDK:
    import asyncio
    from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as MediaManager


WM_HOTKEY = 0x0312
HOTKEY_ID = 101
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000


class _HotkeyFilter(QAbstractNativeEventFilter):
    """Handles thread-level WM_HOTKEY events without forcing premature winId allocation."""

    def __init__(self, on_trigger):
        super().__init__()
        self._on_trigger = on_trigger

    def nativeEventFilter(self, eventType, message):
        try:
            if eventType == b"windows_generic_MSG" and message is not None:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY and msg.wParam == HOTKEY_ID:
                    self._on_trigger()
                    return True, 0
        except Exception:
            pass
        return False, 0


class OriginIslandWindow(QWidget):
    """Floating smoked-glass Dynamic/Origin Island cockpit for Windows."""

    def __init__(self):
        super().__init__()
        self.is_expanded = False
        self.is_pinned = False
        self.pomodoro_running = False
        self.pomodoro_secs = 25 * 60
        self.gamma_mode = 0
        self.active_media_session = False
        self.media_is_playing = False
        self._media_duration = 0.0
        self._vpn_checking = False
        self._menu_open = False
        self._bt_available = False
        self._bt_on = False
        self._bri_lock = threading.Lock()
        self._pending_bri = None
        self._hotkey_registered = False

        self.audio = AudioController()

        screen = QApplication.primaryScreen()
        s_geo = screen.geometry()
        self.screen_x = s_geo.x()
        self.screen_y = s_geo.y()
        self.screen_w = s_geo.width()
        self.center_x = self.screen_x + self.screen_w // 2

        # Floating notch geometry (centered on primary monitor, 8px from top bezel)
        self.compact_w = 400
        self.compact_h = 38
        self.compact_x = self.center_x - self.compact_w // 2
        self.compact_y = self.screen_y + 8

        self.expanded_w = 960
        self.expanded_h = 406
        self.expanded_x = self.center_x - self.expanded_w // 2
        self.expanded_y = self.screen_y + 8

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setStyleSheet(BASE_STYLESHEET)
        self.setGeometry(self.compact_x, self.compact_y, self.compact_w, self.compact_h)

        # Timers
        self.collapse_timer = QTimer(self)
        self.collapse_timer.setSingleShot(True)
        self.collapse_timer.timeout.connect(self._check_auto_collapse)

        self._bri_timer = QTimer(self)
        self._bri_timer.setSingleShot(True)
        self._bri_timer.setInterval(55)
        self._bri_timer.timeout.connect(self._flush_brightness)

        self._reveal_timer = QTimer(self)
        self._reveal_timer.setSingleShot(True)
        self._reveal_timer.timeout.connect(self._reveal_expanded_panel)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self.hdr_toast.setVisible(False))

        self.sec_timer = QTimer(self)
        self.sec_timer.timeout.connect(self._second_tick)
        self.sec_timer.start(1000)

        self.anim = QPropertyAnimation(self, b"geometry")
        self.anim.finished.connect(self._on_anim_finished)

        self._build_ui()
        self._init_controllers()
        self._start_workers()
        self._register_global_hotkey()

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

    def _build_compact_bar(self):
        self.compact_bar = QWidget(self)
        self.compact_bar.setFixedHeight(self.compact_h)
        self.compact_bar.setCursor(Qt.CursorShape.PointingHandCursor)

        c_layout = QHBoxLayout(self.compact_bar)
        c_layout.setContentsMargins(14, 0, 14, 0)
        c_layout.setSpacing(8)

        self.compact_thumb = QLabel(self.compact_bar)
        self.compact_thumb.setFixedSize(22, 22)
        self.compact_thumb.setVisible(False)
        c_layout.addWidget(self.compact_thumb)

        self.compact_wave = WaveformVisualizer(self.compact_bar)
        c_layout.addWidget(self.compact_wave)

        self.compact_title = QLabel("✦ ORIGIN ISLAND", self.compact_bar)
        self.compact_title.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.compact_title.setStyleSheet("color: #f1f5f9;")
        c_layout.addWidget(self.compact_title, 1)

        self.compact_vpn = QLabel("🛡️", self.compact_bar)
        self.compact_vpn.setFont(QFont("Segoe UI Emoji", 8))
        self.compact_vpn.setVisible(False)
        c_layout.addWidget(self.compact_vpn)

        self.compact_focus = QLabel("", self.compact_bar)
        self.compact_focus.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.compact_focus.setStyleSheet("color: #f472b6;")
        self.compact_focus.setVisible(False)
        c_layout.addWidget(self.compact_focus)

        self.compact_net = QLabel("↓ 0 KB/s", self.compact_bar)
        self.compact_net.setFont(QFont("Segoe UI", 8))
        self.compact_net.setStyleSheet("color: #38bdf8;")
        c_layout.addWidget(self.compact_net)

        self.compact_clock = QLabel(datetime.now().strftime("%I:%M %p"), self.compact_bar)
        self.compact_clock.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        self.compact_clock.setStyleSheet("color: #94a3b8;")
        c_layout.addWidget(self.compact_clock)

    def _build_expanded_panel(self):
        self.expanded_panel = QWidget(self)
        exp_layout = QVBoxLayout(self.expanded_panel)
        exp_layout.setContentsMargins(18, 12, 18, 16)
        exp_layout.setSpacing(10)

        # Header Bar
        hdr = QHBoxLayout()
        hdr.setContentsMargins(2, 0, 2, 0)
        hdr.setSpacing(8)

        hdr_icon = QLabel("💎")
        hdr_icon.setFont(QFont("Segoe UI Emoji", 12))
        hdr.addWidget(hdr_icon)

        hdr_title = QLabel("ORIGIN COCKPIT")
        hdr_title.setFont(QFont("Segoe UI", 11, QFont.Weight.ExtraBold))
        hdr_title.setStyleSheet("color: #ffffff; letter-spacing: 1px;")
        hdr.addWidget(hdr_title)

        self.hdr_date = QLabel(datetime.now().strftime("%A, %b %d • %I:%M %p"))
        self.hdr_date.setFont(QFont("Segoe UI", 9))
        self.hdr_date.setStyleSheet("color: #94a3b8;")
        hdr.addWidget(self.hdr_date)

        self.hdr_toast = QLabel("")
        self.hdr_toast.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.hdr_toast.setStyleSheet("""
            background: rgba(139, 92, 246, 0.24);
            color: #e9d5ff;
            border: 1px solid rgba(167, 139, 250, 0.45);
            border-radius: 10px;
            padding: 2px 10px;
        """)
        self.hdr_toast.setVisible(False)
        hdr.addWidget(self.hdr_toast)

        hdr.addStretch(1)

        self.hdr_net_pill = QLabel("↓ 0 KB/s  ↑ 0 KB/s")
        self.hdr_net_pill.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.hdr_net_pill.setStyleSheet("""
            background: rgba(14, 165, 233, 0.14);
            color: #38bdf8;
            border: 1px solid rgba(56, 189, 248, 0.32);
            border-radius: 10px;
            padding: 3px 10px;
        """)
        hdr.addWidget(self.hdr_net_pill)

        self.pin_btn = QPushButton("📌")
        self.pin_btn.setObjectName("HeaderBtn")
        self.pin_btn.setProperty("pinned", "false")
        self.pin_btn.setFixedSize(28, 28)
        self.pin_btn.setToolTip("Pin / Unpin (Ctrl+Alt+Q toggles island)")
        self.pin_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pin_btn.clicked.connect(self._toggle_pin)
        hdr.addWidget(self.pin_btn)

        min_btn = QPushButton("▲")
        min_btn.setObjectName("HeaderBtn")
        min_btn.setFixedSize(28, 28)
        min_btn.setToolTip("Collapse (Esc)")
        min_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        min_btn.clicked.connect(self.collapse)
        hdr.addWidget(min_btn)

        close_btn = QPushButton("✕")
        close_btn.setObjectName("CloseBtn")
        close_btn.setFixedSize(28, 28)
        close_btn.setToolTip("Exit Origin Island")
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.clicked.connect(self.shutdown_app)
        hdr.addWidget(close_btn)

        exp_layout.addLayout(hdr)

        # 3-Column Body
        body_layout = QHBoxLayout()
        body_layout.setContentsMargins(0, 2, 0, 0)
        body_layout.setSpacing(14)

        body_layout.addWidget(self._build_media_column(), 32)
        body_layout.addWidget(self._build_controls_column(), 36)
        body_layout.addWidget(self._build_vitals_column(), 32)

        exp_layout.addLayout(body_layout)

    def _build_media_column(self) -> QFrame:
        col1 = QFrame()
        col1.setObjectName("CardPanel")
        layout = QVBoxLayout(col1)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(9)

        c1_hdr = QHBoxLayout()
        c1_hdr.setSpacing(6)
        badge = QFrame()
        badge.setObjectName("BadgePill")
        b_lay = QHBoxLayout(badge)
        b_lay.setContentsMargins(8, 2, 8, 2)
        b_lay.setSpacing(5)
        b_icon = QLabel("🎵")
        b_icon.setFont(QFont("Segoe UI Emoji", 9))
        self.c1_lbl = QLabel("MEDIA STUDIO")
        self.c1_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.c1_lbl.setStyleSheet("color: #c4b5fd; letter-spacing: 0.6px;")
        b_lay.addWidget(b_icon)
        b_lay.addWidget(self.c1_lbl)
        c1_hdr.addWidget(badge)
        c1_hdr.addStretch(1)
        self.col1_wave = WaveformVisualizer(col1)
        c1_hdr.addWidget(self.col1_wave)
        layout.addLayout(c1_hdr)

        art_row = QHBoxLayout()
        art_row.setSpacing(12)

        self.album_art = QLabel()
        self.album_art.setFixedSize(74, 74)
        self.album_art.setStyleSheet("""
            background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8b5cf6, stop:1 #ec4899);
            border-radius: 14px;
            border: 1px solid rgba(255, 255, 255, 0.22);
        """)
        self.album_art.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.album_art.setText("💿")
        self.album_art.setFont(QFont("Segoe UI Emoji", 26))
        art_row.addWidget(self.album_art)

        info_box = QVBoxLayout()
        info_box.setSpacing(3)
        info_box.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        self.track_title = QLabel("No Media Active")
        self.track_title.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        self.track_title.setStyleSheet("color: #ffffff;")
        self.track_title.setWordWrap(True)
        info_box.addWidget(self.track_title)

        self.track_artist = QLabel("Play audio or video in any app")
        self.track_artist.setFont(QFont("Segoe UI", 8))
        self.track_artist.setStyleSheet("color: #94a3b8;")
        info_box.addWidget(self.track_artist)

        art_row.addLayout(info_box, 1)
        layout.addLayout(art_row)

        self.timeline_slider = ThickLiquidSlider(
            icon="⏱", val=0, color_start="#8b5cf6", color_end="#ec4899", height=24, parent=col1
        )
        self.timeline_slider.setInteractive(False)
        self.timeline_slider.setLabelOverride("--:-- / --:--")
        self.timeline_slider.valueChanged.connect(self._on_timeline_preview)
        self.timeline_slider.seekRequested.connect(self._on_media_seek)
        layout.addWidget(self.timeline_slider)

        tr_row = QHBoxLayout()
        tr_row.setSpacing(10)
        tr_row.setAlignment(Qt.AlignmentFlag.AlignCenter)

        def make_media_btn(txt, sz=34, font_sz=12, primary=False):
            b = QPushButton(txt)
            b.setFixedSize(sz, sz)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            bg = "qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 #8b5cf6, stop:1 #6366f1)" if primary else "rgba(255,255,255,0.08)"
            b.setStyleSheet(f"""
                QPushButton {{
                    background: {bg};
                    color: #ffffff;
                    border: 1px solid rgba(255, 255, 255, 0.14);
                    border-radius: {sz // 2}px;
                    font-size: {font_sz}px;
                }}
                QPushButton:hover {{
                    background: rgba(139, 92, 246, 0.45);
                    border-color: rgba(255, 255, 255, 0.34);
                }}
            """)
            return b

        self.btn_prev = make_media_btn("⏮")
        self.btn_prev.clicked.connect(lambda: self._dispatch_media_action("prev"))
        self.btn_play = make_media_btn("⏯", sz=42, font_sz=16, primary=True)
        self.btn_play.clicked.connect(lambda: self._dispatch_media_action("play_pause"))
        self.btn_next = make_media_btn("⏭")
        self.btn_next.clicked.connect(lambda: self._dispatch_media_action("next"))
        self.btn_mute = make_media_btn("🔊")
        self.btn_mute.clicked.connect(self._toggle_mute)

        for btn in (self.btn_prev, self.btn_play, self.btn_next, self.btn_mute):
            tr_row.addWidget(btn)
        layout.addLayout(tr_row)

        layout.addStretch(1)

        self.audio_dev_pill = QPushButton("🔊 Output: Default Speakers")
        self.audio_dev_pill.setObjectName("PillBtn")
        self.audio_dev_pill.setFixedHeight(28)
        self.audio_dev_pill.setMinimumWidth(0)
        self.audio_dev_pill.setCursor(Qt.CursorShape.PointingHandCursor)
        self.audio_dev_pill.clicked.connect(self._show_audio_devices_menu)
        layout.addWidget(self.audio_dev_pill)

        return col1

    def _build_controls_column(self) -> QFrame:
        col2 = QFrame()
        col2.setObjectName("CardPanel")
        layout = QVBoxLayout(col2)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(10)

        vol_lbl = QLabel("MASTER VOLUME")
        vol_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        vol_lbl.setStyleSheet("color: #38bdf8; letter-spacing: 0.6px;")
        layout.addWidget(vol_lbl)

        self.slider_vol = ThickLiquidSlider(icon="🔊", val=50, color_start="#06b6d4", color_end="#3b82f6", height=34, parent=col2)
        self.slider_vol.valueChanged.connect(self._on_volume_changed)
        layout.addWidget(self.slider_vol)

        bri_lbl = QLabel("SCREEN BRIGHTNESS")
        bri_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        bri_lbl.setStyleSheet("color: #fbbf24; letter-spacing: 0.6px;")
        layout.addWidget(bri_lbl)

        self.slider_bri = ThickLiquidSlider(icon="☀️", val=50, color_start="#f59e0b", color_end="#ea580c", height=34, parent=col2)
        self.slider_bri.valueChanged.connect(self._on_brightness_changed)
        layout.addWidget(self.slider_bri)

        self.col2_stack = QStackedWidget()

        # Page 0: 2x3 Quick Control Grid (6 live controls)
        tiles_page = QWidget()
        grid = QGridLayout(tiles_page)
        grid.setContentsMargins(0, 2, 0, 0)
        grid.setSpacing(8)

        self.tile_vpn = ActionTile("🛡️", "VPN Shield", "Offline", active=False)
        self.tile_vpn.clicked.connect(self._toggle_vpn)
        grid.addWidget(self.tile_vpn, 0, 0)

        self.tile_wifi = ActionTile("📶", "Wi-Fi", "Checking...", active=False)
        self.tile_wifi.clicked.connect(self._open_wifi_scanner)
        grid.addWidget(self.tile_wifi, 0, 1)

        self.tile_bt = ActionTile("🔵", "Bluetooth", "Checking...", active=False)
        self.tile_bt.clicked.connect(self._toggle_bluetooth)
        grid.addWidget(self.tile_bt, 1, 0)

        self.tile_mic = ActionTile("🎙️", "Microphone", "Live", active=True)
        self.tile_mic.clicked.connect(self._toggle_mic_mute)
        grid.addWidget(self.tile_mic, 1, 1)

        self.tile_night = ActionTile("🌙", "Night Light", "Off (6500K)", active=False)
        self.tile_night.clicked.connect(self._cycle_night_light)
        self.tile_night.rightClicked.connect(self._reset_night_light)
        grid.addWidget(self.tile_night, 2, 0)

        self.tile_focus = ActionTile("⏱️", "Focus Mode", "25:00 Ready", active=False)
        self.tile_focus.clicked.connect(self._toggle_pomodoro)
        self.tile_focus.rightClicked.connect(self._reset_pomodoro)
        grid.addWidget(self.tile_focus, 2, 1)

        self.col2_stack.addWidget(tiles_page)

        # Page 1: In-App Wi-Fi Scanner
        self.wifi_drawer = QWidget()
        wf_box = QVBoxLayout(self.wifi_drawer)
        wf_box.setContentsMargins(2, 2, 2, 0)
        wf_box.setSpacing(6)

        wf_hdr = QHBoxLayout()
        wf_lbl = QLabel("📶 Nearby Wi-Fi Networks")
        wf_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        wf_lbl.setStyleSheet("color: #38bdf8;")
        wf_hdr.addWidget(wf_lbl)
        wf_hdr.addStretch(1)

        btn_rescan = QPushButton("↻ Scan")
        btn_rescan.setObjectName("ToolBtn")
        btn_rescan.setFixedHeight(22)
        btn_rescan.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_rescan.clicked.connect(self._trigger_wifi_scan)
        wf_hdr.addWidget(btn_rescan)

        btn_back_wf = QPushButton("Back")
        btn_back_wf.setObjectName("ToolBtn")
        btn_back_wf.setFixedHeight(22)
        btn_back_wf.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_back_wf.clicked.connect(lambda: self.col2_stack.setCurrentIndex(0))
        wf_hdr.addWidget(btn_back_wf)
        wf_box.addLayout(wf_hdr)

        self.wifi_list_box = QVBoxLayout()
        self.wifi_list_box.setSpacing(5)
        wf_box.addLayout(self.wifi_list_box)
        wf_box.addStretch(1)

        self.col2_stack.addWidget(self.wifi_drawer)
        layout.addWidget(self.col2_stack, 1)

        return col2

    def _build_vitals_column(self) -> QFrame:
        col3 = QFrame()
        col3.setObjectName("CardPanel")
        layout = QVBoxLayout(col3)
        layout.setContentsMargins(14, 12, 14, 12)
        layout.setSpacing(8)

        self.col3_stack = QStackedWidget()

        # Page 0: Vitals & Power Dock
        vitals_page = QWidget()
        v_box = QVBoxLayout(vitals_page)
        v_box.setContentsMargins(0, 0, 0, 0)
        v_box.setSpacing(9)

        c3_hdr = QHBoxLayout()
        badge = QFrame()
        badge.setObjectName("VitalsBadge")
        badge.setStyleSheet(
            "QFrame#VitalsBadge { background: rgba(16, 185, 129, 0.14); "
            "border: 1px solid rgba(52, 211, 153, 0.28); border-radius: 10px; }"
        )
        b_lay = QHBoxLayout(badge)
        b_lay.setContentsMargins(8, 2, 8, 2)
        b_lay.setSpacing(5)
        b_icon = QLabel("⚡")
        b_icon.setFont(QFont("Segoe UI Emoji", 9))
        b_lbl = QLabel("VITALS & TOOLS")
        b_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        b_lbl.setStyleSheet("color: #34d399; letter-spacing: 0.6px;")
        b_lay.addWidget(b_icon)
        b_lay.addWidget(b_lbl)
        c3_hdr.addWidget(badge)
        c3_hdr.addStretch(1)
        v_box.addLayout(c3_hdr)

        self.gauge_cpu = VitalGauge("CPU Load", "0%", 0, "#38bdf8", "#6366f1")
        self.gauge_ram = VitalGauge("RAM Used", "0 / 0 GB", 0, "#818cf8", "#c084fc")
        self.gauge_bat = VitalGauge("Battery", "100% ⚡ Plugged", 100, "#34d399", "#10b981")
        self.gauge_disk = VitalGauge("Storage C:", "0 GB Free", 50, "#f472b6", "#fb7185")

        for g in (self.gauge_cpu, self.gauge_ram, self.gauge_bat, self.gauge_disk):
            v_box.addWidget(g)

        v_box.addStretch(1)

        prod_row = QHBoxLayout()
        prod_row.setSpacing(6)
        for icon, txt, slot in (
            ("✂️", "Snip", self._handle_snip),
            ("📝", "Note", lambda: self.col3_stack.setCurrentIndex(1)),
            ("📋", "Clip", self._handle_clip),
        ):
            b = QPushButton(f"{icon} {txt}")
            b.setObjectName("ToolBtn")
            b.setFixedHeight(28)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(slot)
            prod_row.addWidget(b)
        v_box.addLayout(prod_row)

        pwr_row = QHBoxLayout()
        pwr_row.setSpacing(6)

        def make_pwr_btn(icon, tip, bg="rgba(255, 255, 255, 0.06)", hov="rgba(255, 255, 255, 0.18)", fg="#cbd5e1"):
            b = QPushButton(icon)
            b.setFixedHeight(30)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            b.setStyleSheet(f"""
                QPushButton {{
                    background: {bg};
                    color: {fg};
                    border: 1px solid rgba(255, 255, 255, 0.10);
                    border-radius: 15px;
                    font-size: 11px;
                }}
                QPushButton:hover {{
                    background: {hov};
                    color: #ffffff;
                    border-color: rgba(255, 255, 255, 0.30);
                }}
            """)
            return b

        self.btn_lock = make_pwr_btn("🔒", "Lock Screen")
        self.btn_lock.clicked.connect(self._action_lock)
        self.btn_sleep = make_pwr_btn("🌙", "Sleep")
        self.btn_sleep.clicked.connect(self._action_sleep)
        self.btn_restart = make_pwr_btn("🔄", "Restart (click twice)", "rgba(245, 158, 11, 0.15)", "rgba(245, 158, 11, 0.35)", "#fcd34d")
        self.btn_restart.clicked.connect(self._action_restart)
        self.btn_shutdown = make_pwr_btn("⏻", "Shut Down (click twice)", "rgba(239, 68, 68, 0.18)", "rgba(239, 68, 68, 0.42)", "#fca5a5")
        self.btn_shutdown.clicked.connect(self._action_shutdown)

        for b in (self.btn_lock, self.btn_sleep, self.btn_restart, self.btn_shutdown):
            pwr_row.addWidget(b)
        v_box.addLayout(pwr_row)

        self.col3_stack.addWidget(vitals_page)

        # Page 1: Autosaved In-App Scratchpad
        sp_page = QWidget()
        sp_box = QVBoxLayout(sp_page)
        sp_box.setContentsMargins(0, 0, 0, 0)
        sp_box.setSpacing(6)

        sp_hdr = QHBoxLayout()
        sp_lbl = QLabel("📝 Quick Scratchpad")
        sp_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        sp_lbl.setStyleSheet("color: #c4b5fd;")
        sp_hdr.addWidget(sp_lbl)
        sp_hdr.addStretch(1)

        btn_done = QPushButton("Done")
        btn_done.setObjectName("ToolBtn")
        btn_done.setFixedHeight(22)
        btn_done.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_done.clicked.connect(lambda: self.col3_stack.setCurrentIndex(0))
        sp_hdr.addWidget(btn_done)
        sp_box.addLayout(sp_hdr)

        self.scratchpad_edit = QTextEdit()
        self.scratchpad_edit.setPlaceholderText("Jot down quick thoughts, tasks, commands...")
        self.scratchpad_edit.setStyleSheet("""
            QTextEdit {
                background: rgba(10, 14, 24, 0.88);
                color: #e2e8f0;
                border: 1px solid rgba(139, 92, 246, 0.35);
                border-radius: 12px;
                font-family: 'Segoe UI', sans-serif;
                font-size: 9pt;
                padding: 8px;
            }
        """)
        self.scratchpad_edit.textChanged.connect(self._save_scratchpad)
        sp_box.addWidget(self.scratchpad_edit)

        self.col3_stack.addWidget(sp_page)
        layout.addWidget(self.col3_stack)
        self._load_scratchpad()

        return col3

    # ── Custom Multi-Layer Liquid Glass Paint ────────────────────────
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = float(self.width())
        h = float(self.height())
        r = 19.0 if not self.is_expanded else 26.0

        bg_path = QPainterPath()
        bg_path.addRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), r, r)

        # Smoked Obsidian Translucent Glass
        p.fillPath(bg_path, QColor(*GLASS_BG))

        # Subtle ambient aurora refraction glow inside the glass
        aurora = QRadialGradient(w * 0.18, 0.0, max(w * 0.65, 200.0))
        aurora.setColorAt(0.0, QColor(139, 92, 246, 28))
        aurora.setColorAt(0.5, QColor(56, 189, 248, 12))
        aurora.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.fillPath(bg_path, aurora)

        # Top Specular Curved Light Streak
        top_spec = QLinearGradient(0, 0, 0, min(58.0, h))
        top_spec.setColorAt(0.0, QColor(255, 255, 255, 42))
        top_spec.setColorAt(0.35, QColor(255, 255, 255, 10))
        top_spec.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.fillPath(bg_path, top_spec)

        # Luminous Specular Glass Edge Rim
        rim_grad = QLinearGradient(0, 0, w, h)
        rim_grad.setColorAt(0.0, QColor(255, 255, 255, 80))
        rim_grad.setColorAt(0.35, QColor(167, 139, 250, 95))
        rim_grad.setColorAt(0.7, QColor(56, 189, 248, 70))
        rim_grad.setColorAt(1.0, QColor(255, 255, 255, 25))
        p.setPen(QPen(rim_grad, 1.3))
        p.drawPath(bg_path)

    # ── Events, Hotkey & Morphing Animation ──────────────────────────
    def _register_global_hotkey(self):
        try:
            u32 = ctypes.windll.user32
            u32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
            u32.RegisterHotKey.restype = wintypes.BOOL
            u32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
            u32.UnregisterHotKey.restype = wintypes.BOOL

            self._hk_filter = _HotkeyFilter(lambda: self.collapse() if self.is_expanded else self.expand())
            app = QApplication.instance()
            if app:
                app.installNativeEventFilter(self._hk_filter)
            self._hotkey_registered = bool(u32.RegisterHotKey(None, HOTKEY_ID, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, ord("Q")))
        except Exception:
            self._hotkey_registered = False

    def enterEvent(self, event):
        if not self.is_expanded:
            self.expand()
        self.collapse_timer.stop()

    def leaveEvent(self, event):
        if self.is_expanded and not self.is_pinned:
            self.collapse_timer.start(450)

    def mousePressEvent(self, event):
        if not self.is_expanded:
            self.expand()
        super().mousePressEvent(event)

    def keyPressEvent(self, event: QKeyEvent):
        if event.key() == Qt.Key.Key_Escape and self.is_expanded:
            self.collapse()
        super().keyPressEvent(event)

    def _any_slider_dragging(self) -> bool:
        return self.slider_vol._dragging or self.slider_bri._dragging or self.timeline_slider._dragging

    def _check_auto_collapse(self):
        if self.is_pinned or self._menu_open or QApplication.activePopupWidget() is not None or self._any_slider_dragging():
            if self.is_expanded and not self.is_pinned:
                self.collapse_timer.start(450)
            return
        if not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
            self.collapse()

    def _toggle_pin(self):
        self.is_pinned = not self.is_pinned
        self.pin_btn.setProperty("pinned", "true" if self.is_pinned else "false")
        self.pin_btn.style().unpolish(self.pin_btn)
        self.pin_btn.style().polish(self.pin_btn)
        self._show_toast("📌 Pinned Open" if self.is_pinned else "📌 Unpinned")

    def _show_toast(self, text: str, duration_ms: int = 2000):
        self.hdr_toast.setText(text)
        self.hdr_toast.setVisible(True)
        self._toast_timer.start(duration_ms)

    def _reveal_expanded_panel(self):
        if self.is_expanded:
            self.expanded_panel.setVisible(True)

    def _on_anim_finished(self):
        if self.is_expanded:
            self.expanded_panel.setVisible(True)
        else:
            self.expanded_panel.setVisible(False)
            self.compact_bar.setVisible(True)

    def expand(self):
        if self.is_expanded:
            return
        self.is_expanded = True
        self.compact_bar.setVisible(False)
        self.expanded_panel.setVisible(False)
        self._reveal_timer.start(115)
        self._sync_audio_state()
        self._refresh_bluetooth_state()

        self.anim.stop()
        self.anim.setDuration(290)
        curve = QEasingCurve(QEasingCurve.Type.OutBack)
        curve.setOvershoot(1.28)
        self.anim.setEasingCurve(curve)
        self.anim.setStartValue(self.geometry())
        self.anim.setEndValue(QRect(self.expanded_x, self.expanded_y, self.expanded_w, self.expanded_h))
        self.anim.start()

    def collapse(self):
        if not self.is_expanded:
            return
        self.is_expanded = False
        self._reveal_timer.stop()
        self.expanded_panel.setVisible(False)
        self.compact_bar.setVisible(True)

        self.anim.stop()
        self.anim.setDuration(220)
        self.anim.setEasingCurve(QEasingCurve.Type.InOutCubic)
        self.anim.setStartValue(self.geometry())
        self.anim.setEndValue(QRect(self.compact_x, self.compact_y, self.compact_w, self.compact_h))
        self.anim.start()

    # ── Initialization & Workers ─────────────────────────────────────
    def _init_controllers(self):
        self._sync_audio_state()
        self._refresh_mic_state()
        self.slider_bri.setValue(get_initial_brightness())
        self._check_vpn_status()
        self._refresh_bluetooth_state()

    def _start_workers(self):
        self.media_worker = MediaWorker()
        self.media_worker.media_updated.connect(self._on_media_updated)
        self.media_worker.start()

        self.telemetry_worker = TelemetryWorker()
        self.telemetry_worker.telemetry_updated.connect(self._on_telemetry_updated)
        self.telemetry_worker.start()

    # ── Media Studio ─────────────────────────────────────────────────
    def _on_media_updated(self, data: dict):
        has_session = data.get("has_session", False)
        self.active_media_session = has_session
        is_playing = data.get("is_playing", False)
        self.media_is_playing = is_playing

        self.col1_wave.set_playing(is_playing)
        self.compact_wave.set_playing(is_playing)

        if has_session:
            title = data.get("title", "Unknown Track")
            artist = data.get("artist", "Unknown Artist")
            app_name = data.get("app", "Media")
            self.c1_lbl.setText(f"MEDIA • {app_name.upper()}")
            self.track_title.setText(title)
            self.track_artist.setText(artist)

            if is_playing:
                fm = QFontMetrics(self.compact_title.font())
                max_w = max(110, self.compact_title.width() - 4)
                self.compact_title.setText(fm.elidedText(f"{title}", Qt.TextElideMode.ElideRight, max_w))
            else:
                self.compact_title.setText("✦ ORIGIN ISLAND")

            self.btn_play.setText("⏸" if is_playing else "▶")

            pos = data.get("position", 0.0)
            dur = data.get("duration", 0.0)
            self._media_duration = dur
            if dur > 0:
                self.timeline_slider.setInteractive(True)
                if not self.timeline_slider._dragging:
                    pct = int(min(100, max(0, (pos / dur) * 100)))
                    self.timeline_slider.setValue(pct)
                    self.timeline_slider.setLabelOverride(f"{format_duration(pos)} / {format_duration(dur)}")
            else:
                self.timeline_slider.setInteractive(False)
                self.timeline_slider.setValue(0)
                self.timeline_slider.setLabelOverride("--:-- / --:--")

            if data.get("track_changed", False):
                thumb_bytes = data.get("thumb_bytes", None)
                if thumb_bytes:
                    pix = QPixmap()
                    if pix.loadFromData(thumb_bytes):
                        self.album_art.setPixmap(self._round_pixmap(pix, 74, 14))
                        self.compact_thumb.setPixmap(self._round_pixmap(pix, 22, 11))
                        self.compact_thumb.setVisible(True)
                        return
                self.album_art.setPixmap(QPixmap())
                self.album_art.setText("💿")
                self.compact_thumb.setVisible(False)
            return

        self._media_duration = 0.0
        self.c1_lbl.setText("MEDIA STUDIO")
        self.timeline_slider.setInteractive(False)
        self.timeline_slider.setValue(0)
        self.timeline_slider.setLabelOverride("--:-- / --:--")
        self.track_title.setText("No Media Active")
        self.track_artist.setText("Play audio or video in any app")
        self.compact_title.setText("✦ ORIGIN ISLAND")
        self.btn_play.setText("⏯")
        if data.get("track_changed", False):
            self.album_art.setPixmap(QPixmap())
            self.album_art.setText("💿")
            self.compact_thumb.setVisible(False)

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

    def _on_timeline_preview(self, pct: int):
        if self._media_duration > 0 and self.timeline_slider._dragging:
            target = (pct / 100.0) * self._media_duration
            self.timeline_slider.setLabelOverride(f"{format_duration(target)} / {format_duration(self._media_duration)}")

    def _on_media_seek(self, pct: int):
        if not HAS_WINSDK or self._media_duration <= 0:
            return
        target_ticks = int(((pct / 100.0) * self._media_duration) * 10_000_000)

        def _worker():
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                async def _seek():
                    mgr = await MediaManager.request_async()
                    cur = mgr.get_current_session()
                    if cur:
                        await cur.try_change_playback_position_async(target_ticks)
                loop.run_until_complete(_seek())
                loop.close()
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    def _dispatch_media_action(self, action_name: str):
        if not HAS_WINSDK:
            return

        def _worker():
            try:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                async def _act():
                    mgr = await MediaManager.request_async()
                    cur = mgr.get_current_session()
                    if cur:
                        if action_name == "play_pause":
                            await cur.try_toggle_play_pause_async()
                        elif action_name == "next":
                            await cur.try_skip_next_async()
                        elif action_name == "prev":
                            await cur.try_skip_previous_async()
                loop.run_until_complete(_act())
                loop.close()
            except Exception:
                pass

        threading.Thread(target=_worker, daemon=True).start()

    # ── Audio & Microphone ───────────────────────────────────────────
    def _set_elided_audio_label(self, friendly_name: str):
        full = f"🔊 Output: {friendly_name}"
        fm = QFontMetrics(self.audio_dev_pill.font())
        max_w = max(140, self.audio_dev_pill.width() - 20)
        self.audio_dev_pill.setText(fm.elidedText(full, Qt.TextElideMode.ElideRight, max_w))
        self.audio_dev_pill.setToolTip(full)

    def _sync_audio_state(self):
        if self.slider_vol._dragging:
            return
        pct, muted, name = self.audio.get_speaker_state()
        self.slider_vol.setValue(pct)
        self.btn_mute.setText("🔇" if muted else "🔊")
        self._set_elided_audio_label(name)

    def _show_audio_devices_menu(self):
        devices, current_id = self.audio.list_output_devices()
        menu = QMenu(self)
        menu.setObjectName("GlassMenu")
        for dev_id, fname in devices:
            prefix = "✓ " if dev_id == current_id else "🔊 "
            act = QAction(f"{prefix}{fname}", menu)
            act.triggered.connect(lambda _c=False, did=dev_id, fn=fname: self._select_audio_device(did, fn))
            menu.addAction(act)

        if menu.isEmpty():
            empty = QAction("No active output devices", menu)
            empty.setEnabled(False)
            menu.addAction(empty)

        self._menu_open = True
        self.collapse_timer.stop()
        try:
            menu.exec(self.audio_dev_pill.mapToGlobal(QPoint(0, self.audio_dev_pill.height() + 4)))
        finally:
            self._menu_open = False
            if self.is_expanded and not self.is_pinned and not self.rect().contains(self.mapFromGlobal(QCursor.pos())):
                self.collapse_timer.start(450)

    def _select_audio_device(self, dev_id: str, friendly_name: str):
        if self.audio.set_default_output(dev_id):
            self._sync_audio_state()
            self._show_toast(f"🔊 {friendly_name[:22]}")

    def _on_volume_changed(self, val: int):
        muted = self.audio.set_volume(val)
        self.btn_mute.setText("🔇" if muted else "🔊")

    def _toggle_mute(self):
        muted = self.audio.toggle_mute()
        if muted is not None:
            self.btn_mute.setText("🔇" if muted else "🔊")
            self._show_toast("🔇 Muted" if muted else "🔊 Unmuted")

    def _refresh_mic_state(self):
        avail, muted, name = self.audio.get_mic_state()
        if not avail:
            self.tile_mic.set_state("No Mic", active=False)
        elif muted:
            self.tile_mic.set_state("Muted", active=False, color="#f87171")
        else:
            self.tile_mic.set_state("Live", active=True, accent_rgba="rgba(52, 211, 153, 0.42)", bg_rgba="rgba(16, 185, 129, 0.14)")

    def _toggle_mic_mute(self):
        ok, muted = self.audio.toggle_mic_mute()
        if ok:
            self._refresh_mic_state()
            self._show_toast("🎙️ Mic Muted" if muted else "🎙️ Mic Live")
        else:
            self._show_toast("🎙️ No active mic")

    # ── Brightness ───────────────────────────────────────────────────
    def _on_brightness_changed(self, val: int):
        if HAS_SBC:
            self._pending_bri = val
            self._bri_timer.start()

    def _flush_brightness(self):
        if not HAS_SBC or self._pending_bri is None:
            return
        val = self._pending_bri
        self._pending_bri = None

        def _worker():
            with self._bri_lock:
                set_brightness_value(val)

        threading.Thread(target=_worker, daemon=True).start()

    # ── Night Light, Bluetooth & Pomodoro ────────────────────────────
    def _apply_night_light_ui(self):
        presets = [
            ("Off (6500K)", False, "#94a3b8"),
            ("Read (4200K)", True, "#fbbf24"),
            ("Cozy (3400K)", True, "#fbbf24"),
            ("Candle (2600K)", True, "#f97316"),
        ]
        label, is_warm, col = presets[self.gamma_mode]
        self.tile_night.set_state(
            label, active=is_warm, color=col,
            accent_rgba="rgba(251, 191, 36, 0.45)", bg_rgba="rgba(245, 158, 11, 0.15)"
        )
        apply_gamma_all_displays(self.gamma_mode)
        self._show_toast(f"🌙 Night Light: {label}")

    def _cycle_night_light(self):
        self.gamma_mode = (self.gamma_mode + 1) % 4
        self._apply_night_light_ui()

    def _reset_night_light(self):
        self.gamma_mode = 0
        self._apply_night_light_ui()

    def _refresh_bluetooth_state(self):
        query_bluetooth_state(lambda avail, is_on: QTimer.singleShot(0, lambda: self._apply_bt_ui(avail, is_on)))

    def _apply_bt_ui(self, avail: bool, is_on: bool):
        self._bt_available = avail
        self._bt_on = is_on
        if not avail:
            self.tile_bt.set_state("Unavailable", active=False)
        elif is_on:
            self.tile_bt.set_state("On", active=True, color="#60a5fa",
                                   accent_rgba="rgba(96, 165, 250, 0.45)", bg_rgba="rgba(59, 130, 246, 0.15)")
        else:
            self.tile_bt.set_state("Off", active=False)

    def _toggle_bluetooth(self):
        self.tile_bt.set_state("Switching...", active=False, color="#38bdf8")
        toggle_bluetooth_radio(lambda ok, new_on: QTimer.singleShot(0, lambda: self._on_bt_toggled(ok, new_on)))

    def _on_bt_toggled(self, ok: bool, new_on: bool):
        if ok:
            self._apply_bt_ui(True, new_on)
            self._show_toast("🔵 Bluetooth On" if new_on else "🔵 Bluetooth Off")
        else:
            self._refresh_bluetooth_state()

    def _toggle_pomodoro(self):
        self.pomodoro_running = not self.pomodoro_running
        if not self.pomodoro_running and self.pomodoro_secs == 0:
            self.pomodoro_secs = 25 * 60
        self._update_pomodoro_ui()
        self._show_toast("⏱️ Focus Started" if self.pomodoro_running else "⏱️ Focus Paused")

    def _reset_pomodoro(self):
        self.pomodoro_running = False
        self.pomodoro_secs = 25 * 60
        self._update_pomodoro_ui()
        self._show_toast("⏱️ Focus Reset (25:00)")

    def _update_pomodoro_ui(self):
        m, s = divmod(self.pomodoro_secs, 60)
        if self.pomodoro_running:
            self.tile_focus.set_state(
                f"{m:02d}:{s:02d} Active", active=True, color="#f472b6",
                accent_rgba="rgba(244, 114, 182, 0.45)", bg_rgba="rgba(236, 72, 153, 0.15)"
            )
            self.compact_focus.setText(f"⏱ {m:02d}:{s:02d}")
            self.compact_focus.setVisible(True)
        else:
            state_lbl = "Ready" if self.pomodoro_secs == 25 * 60 else "Paused"
            self.tile_focus.set_state(f"{m:02d}:{s:02d} {state_lbl}", active=False)
            self.compact_focus.setVisible(False)

    def _second_tick(self):
        now = datetime.now()
        self.compact_clock.setText(now.strftime("%I:%M %p"))
        self.hdr_date.setText(now.strftime("%A, %b %d • %I:%M %p"))

        if self.pomodoro_running and self.pomodoro_secs > 0:
            self.pomodoro_secs -= 1
            self._update_pomodoro_ui()
            if self.pomodoro_secs == 0:
                self.pomodoro_running = False
                self.compact_focus.setVisible(False)
                self.tile_focus.set_state("Done! 🎉", active=True)
                self._show_toast("🎉 Focus Session Complete!", 3500)

        vpn_interval = 3 if self.is_expanded else 8
        if now.second % vpn_interval == 0:
            self._check_vpn_status()
        if self.is_expanded and now.second % 2 == 0:
            self._sync_audio_state()
            self._refresh_mic_state()

    # ── Telemetry ────────────────────────────────────────────────────
    def _on_telemetry_updated(self, d: dict):
        self.hdr_net_pill.setText(f"↓ {d['down_spd']}  ↑ {d['up_spd']}")
        self.compact_net.setText(f"↓ {d['down_spd']}")

        self.gauge_cpu.update_metric(f"{d['cpu_pct']}%", d["cpu_pct"])
        self.gauge_ram.update_metric(d["ram_txt"], d["ram_pct"])

        plug_str = "⚡ Plugged" if d["bat_plugged"] else "🔋 Battery"
        secs = d.get("bat_secs", -1)
        if not d["bat_plugged"] and secs and 0 < secs < 86400:
            hrs, rem = divmod(secs // 60, 60)
            plug_str = f"{hrs}h{rem:02d}m left"
        self.gauge_bat.update_metric(f"{d['bat_pct']}% {plug_str}", d["bat_pct"])
        self.gauge_disk.update_metric(d["disk_free"], d["disk_pct"])

        wifi_txt = d.get("wifi_txt", "Unknown")
        wifi_ok = d.get("wifi_ok", False)
        self.tile_wifi.set_state(wifi_txt, active=wifi_ok)

    # ── VPN Controller ───────────────────────────────────────────────
    def _check_vpn_status(self):
        if self._vpn_checking:
            return
        self._vpn_checking = True

        def _check():
            is_connected = False
            details = "Offline"
            try:
                if os.path.exists(WARP_CLI):
                    try:
                        res = subprocess.run(
                            [WARP_CLI, "--accept-tos", "status"],
                            capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW
                        )
                        for line in res.stdout.splitlines():
                            if "Status update:" in line:
                                status = line.split("Status update:")[1].strip()
                                if status == "Connected":
                                    is_connected = True
                                    details = "WARP Protected"
                                    break
                                if status == "Connecting":
                                    details = "Connecting..."
                                    break
                    except Exception:
                        pass

                if not is_connected and details != "Connecting...":
                    try:
                        res = subprocess.run(["rasdial"], capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW)
                        lines = [l.strip() for l in res.stdout.splitlines() if l.strip()]
                        if len(lines) > 1 and "No connections" not in lines[0]:
                            is_connected = True
                            details = f"Active ({lines[0]})"
                    except Exception:
                        pass

                if not is_connected and details != "Connecting...":
                    keywords = ("vpn", "wireguard", "wintun", "tap", "tun", "warp", "tailscale", "proton", "nord")
                    for name, stats in psutil.net_if_stats().items():
                        if stats.isup and any(k in name.lower() for k in keywords):
                            is_connected = True
                            details = f"Active ({name})"
                            break
            finally:
                QTimer.singleShot(0, lambda: self._finish_vpn_check(is_connected, details))

        threading.Thread(target=_check, daemon=True).start()

    def _finish_vpn_check(self, connected: bool, details: str):
        self._vpn_checking = False
        self.compact_vpn.setVisible(connected)
        if connected:
            self.tile_vpn.set_state(details, active=True)
        elif details == "Connecting...":
            self.tile_vpn.set_state(details, active=False, color="#38bdf8")
        else:
            self.tile_vpn.set_state("Offline", active=False)

    def _toggle_vpn(self):
        def _toggle():
            if os.path.exists(WARP_CLI):
                try:
                    res = subprocess.run(
                        [WARP_CLI, "--accept-tos", "status"],
                        capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW
                    )
                    is_connected = any("Status update: Connected" in l for l in res.stdout.splitlines())
                    if is_connected:
                        subprocess.run([WARP_CLI, "--accept-tos", "disconnect"], capture_output=True, timeout=3, creationflags=NO_WINDOW)
                        QTimer.singleShot(0, lambda: self._show_toast("🛡️ WARP Disconnected"))
                    else:
                        QTimer.singleShot(0, lambda: self._finish_vpn_check(False, "Connecting..."))
                        QTimer.singleShot(0, lambda: self._show_toast("🛡️ Connecting WARP..."))
                        subprocess.run([WARP_CLI, "--accept-tos", "connect"], capture_output=True, timeout=3, creationflags=NO_WINDOW)
                except Exception:
                    pass
            else:
                try:
                    res = subprocess.run(["rasdial"], capture_output=True, text=True, timeout=2, creationflags=NO_WINDOW)
                    if "No connections" not in res.stdout:
                        subprocess.run(["rasdial", "/disconnect"], capture_output=True, timeout=2, creationflags=NO_WINDOW)
                except Exception:
                    pass

            time.sleep(0.5)
            self._check_vpn_status()

        threading.Thread(target=_toggle, daemon=True).start()

    # ── Wi-Fi Scanner Drawer ─────────────────────────────────────────
    def _open_wifi_scanner(self):
        self.col2_stack.setCurrentIndex(1)
        self._trigger_wifi_scan()

    def _clear_wifi_list(self):
        while self.wifi_list_box.count():
            item = self.wifi_list_box.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

    def _trigger_wifi_scan(self):
        self._clear_wifi_list()
        load_lbl = QLabel("Scanning nearby networks...")
        load_lbl.setFont(QFont("Segoe UI", 8))
        load_lbl.setStyleSheet("color: #94a3b8;")
        self.wifi_list_box.addWidget(load_lbl)

        self.wifi_worker = WifiScanWorker()
        self.wifi_worker.scan_completed.connect(self._on_wifi_scan_completed)
        self.wifi_worker.start()

    def _connect_wifi(self, ssid: str):
        def _conn():
            try:
                subprocess.run(
                    ["netsh", "wlan", "connect", f"name={ssid}"],
                    capture_output=True, text=True, timeout=4, creationflags=NO_WINDOW
                )
            except Exception:
                pass
        threading.Thread(target=_conn, daemon=True).start()
        self.tile_wifi.set_state("Connecting...", active=False, color="#38bdf8")
        self._show_toast(f"📶 Connecting to {ssid}")
        self.col2_stack.setCurrentIndex(0)

    def _on_wifi_scan_completed(self, networks: list):
        self._clear_wifi_list()
        if not networks:
            no_lbl = QLabel("No Wi-Fi networks found.")
            no_lbl.setFont(QFont("Segoe UI", 8))
            no_lbl.setStyleSheet("color: #94a3b8;")
            self.wifi_list_box.addWidget(no_lbl)
            return

        for net in networks[:5]:
            btn = QPushButton()
            btn.setFixedHeight(28)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            saved_tag = " • Saved" if net.get("saved") else ""
            btn.setToolTip(f"Connect to {net['ssid']} ({net['auth']}{saved_tag})")
            btn.setStyleSheet("""
                QPushButton {
                    background: rgba(255, 255, 255, 0.05);
                    border: 1px solid rgba(255, 255, 255, 0.09);
                    border-radius: 9px;
                    padding: 0 8px;
                    text-align: left;
                }
                QPushButton:hover {
                    background: rgba(56, 189, 248, 0.20);
                    border-color: rgba(56, 189, 248, 0.45);
                }
            """)
            row = QHBoxLayout(btn)
            row.setContentsMargins(6, 0, 6, 0)
            row.setSpacing(6)

            tag = "★ " if net.get("saved") else "📶 "
            ssid_lbl = QLabel(f"{tag}{net['ssid']}")
            ssid_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
            ssid_lbl.setStyleSheet("color: #ffffff;")
            row.addWidget(ssid_lbl)
            row.addStretch(1)

            sig_lbl = QLabel(f"{net['signal']}")
            sig_lbl.setFont(QFont("Segoe UI", 8))
            sig_lbl.setStyleSheet("color: #38bdf8;")
            row.addWidget(sig_lbl)

            ssid = net["ssid"]
            btn.clicked.connect(lambda _c=False, s=ssid: self._connect_wifi(s))
            self.wifi_list_box.addWidget(btn)

    # ── Tools, Scratchpad & Power Dock ───────────────────────────────
    def _handle_snip(self):
        trigger_snip()
        self._show_toast("✂️ Snipping Tool")

    def _handle_clip(self):
        trigger_clipboard_history()
        self._show_toast("📋 Clipboard History")

    def _scratchpad_path(self) -> str:
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return os.path.join(root, "scratchpad.txt")

    def _load_scratchpad(self):
        try:
            p = self._scratchpad_path()
            if os.path.exists(p):
                with open(p, "r", encoding="utf-8") as f:
                    self.scratchpad_edit.setPlainText(f.read())
        except Exception:
            pass

    def _save_scratchpad(self):
        try:
            with open(self._scratchpad_path(), "w", encoding="utf-8") as f:
                f.write(self.scratchpad_edit.toPlainText())
        except Exception:
            pass

    def _action_lock(self):
        ctypes.windll.user32.LockWorkStation()

    def _action_sleep(self):
        try:
            subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"], creationflags=NO_WINDOW)
        except Exception:
            pass

    def _action_restart(self):
        if self.btn_restart.text() == "🔄":
            self.btn_restart.setText("✓?")
            self._show_toast("🔄 Click again to Restart")
            QTimer.singleShot(2500, lambda: self.btn_restart.setText("🔄"))
        else:
            subprocess.Popen(["shutdown", "/r", "/t", "0"], creationflags=NO_WINDOW)

    def _action_shutdown(self):
        if self.btn_shutdown.text() == "⏻":
            self.btn_shutdown.setText("✓?")
            self._show_toast("⏻ Click again to Shut Down")
            QTimer.singleShot(2500, lambda: self.btn_shutdown.setText("⏻"))
        else:
            subprocess.Popen(["shutdown", "/s", "/t", "0"], creationflags=NO_WINDOW)

    # ── Clean Shutdown ───────────────────────────────────────────────
    def shutdown_app(self):
        try:
            if self._hotkey_registered:
                ctypes.windll.user32.UnregisterHotKey(None, HOTKEY_ID)
                self._hotkey_registered = False
            app = QApplication.instance()
            if app and hasattr(self, "_hk_filter"):
                app.removeNativeEventFilter(self._hk_filter)

            for t in (self.sec_timer, self.collapse_timer, self._bri_timer, self._reveal_timer, self._toast_timer):
                t.stop()
            self.compact_wave.set_playing(False)
            self.col1_wave.set_playing(False)

            if hasattr(self, "media_worker"):
                self.media_worker.stop()
                self.media_worker.wait(1200)
            if hasattr(self, "telemetry_worker"):
                self.telemetry_worker.stop()
                self.telemetry_worker.wait(1200)
            if hasattr(self, "wifi_worker") and self.wifi_worker.isRunning():
                self.wifi_worker.wait(800)
            if hasattr(self, "tray") and self.tray:
                self.tray.hide()
        except Exception:
            pass
        app = QApplication.instance()
        if app:
            app.quit()


def main():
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

    island = OriginIslandWindow()
    island.show()

    QTimer.singleShot(350, island.expand)
    QTimer.singleShot(2600, lambda: island.collapse() if not island.is_pinned else None)

    def handle_ipc():
        client = ipc_server.nextPendingConnection()
        if client:
            client.waitForReadyRead(400)
            msg = client.readAll().data().decode("utf-8", errors="ignore").strip()
            if "TOGGLE" in msg:
                if island.is_expanded:
                    island.collapse()
                else:
                    island.expand()
            elif "EXPAND" in msg:
                island.expand()
            client.disconnectFromServer()

    ipc_server.newConnection.connect(handle_ipc)

    tray = QSystemTrayIcon(app)
    island.tray = tray
    tray_pix = QPixmap(24, 24)
    tray_pix.fill(Qt.GlobalColor.transparent)
    tp = QPainter(tray_pix)
    tp.setRenderHint(QPainter.RenderHint.Antialiasing)
    tp.setBrush(QBrush(QColor("#8b5cf6")))
    tp.setPen(Qt.PenStyle.NoPen)
    tp.drawRoundedRect(QRectF(2, 6, 20, 12), 6, 6)
    tp.end()
    tray.setIcon(QIcon(tray_pix))
    tray.setToolTip("Origin Island — Quick Settings (Ctrl+Alt+Q)")

    tray_menu = QMenu()
    tray_menu.setObjectName("GlassMenu")
    act_toggle = QAction("Toggle Island (Ctrl+Alt+Q)", tray_menu)
    act_toggle.triggered.connect(lambda: island.collapse() if island.is_expanded else island.expand())
    tray_menu.addAction(act_toggle)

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
