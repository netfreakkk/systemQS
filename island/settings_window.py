"""NotchPixel-style categorized sidebar Settings window for Origin Island v3."""

import os

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (
    QColorDialog, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QPushButton, QScrollArea, QSizePolicy, QSlider, QStackedWidget, QVBoxLayout, QWidget
)

from .config import save_config
from .icons import svg_icon
from .theme import SURFACE_PRESETS
from .widgets import ToggleSwitch, WallpaperCard


class SettingsWindow(QWidget):
    """Categorized sidebar Settings window for Appearance, Taskbar, Widgets, and Live Wallpaper."""

    appearance_changed = pyqtSignal()
    island_behavior_changed = pyqtSignal()
    taskbar_changed = pyqtSignal()
    widgets_changed = pyqtSignal()

    def __init__(self, cfg: dict, wallpaper_engine, parent=None):
        super().__init__(parent)
        self._cfg = cfg
        self._wp = wallpaper_engine
        self._nav_btns: list[QPushButton] = []
        self._surface_btns: dict[str, QPushButton] = {}

        self.setWindowTitle("Origin Island Settings")
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowCloseButtonHint | Qt.WindowType.WindowMinimizeButtonHint)
        self.resize(780, 520)
        self.setMinimumSize(680, 440)
        self.setObjectName("SettingsWindow")
        self.setStyleSheet(
            "QWidget#SettingsWindow { background: #0C0D12; color: #F8FAFC; font-family: 'Segoe UI'; }"
            "QLabel { background: transparent; border: none; color: #F8FAFC; font-family: 'Segoe UI'; }"
            "QFrame#SettingsCard { background: rgba(255,255,255,0.035); border: 1px solid rgba(255,255,255,0.075); border-radius: 12px; }"
            "QPushButton#NavItem { background: transparent; border: none; border-radius: 9px; text-align: left; padding: 8px 12px; color: #94A3B8; font-weight: 600; }"
            "QPushButton#NavItem:hover { background: rgba(255,255,255,0.06); color: #F8FAFC; }"
            "QPushButton#NavItem[active='true'] { background: rgba(139,92,246,0.22); border: 1px solid rgba(167,139,250,0.45); color: #F8FAFC; }"
            "QPushButton#PillChoice { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.09); border-radius: 9px; padding: 6px 12px; color: #CBD5E1; font-weight: 600; }"
            "QPushButton#PillChoice:hover { background: rgba(255,255,255,0.12); }"
            "QPushButton#PillChoice[active='true'] { background: rgba(139,92,246,0.28); border-color: rgba(167,139,250,0.65); color: #FFFFFF; }"
            "QSlider::groove:horizontal { background: rgba(255,255,255,0.12); height: 5px; border-radius: 2px; }"
            "QSlider::handle:horizontal { background: #A78BFA; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }"
        )

        root = QHBoxLayout(self)
        root.setContentsMargins(12, 12, 12, 12)
        root.setSpacing(12)

        # Left Sidebar
        side = QFrame()
        side.setFixedWidth(182)
        side.setStyleSheet("QFrame { background: rgba(255,255,255,0.025); border: 1px solid rgba(255,255,255,0.06); border-radius: 14px; }")
        sl = QVBoxLayout(side)
        sl.setContentsMargins(8, 12, 8, 12)
        sl.setSpacing(4)

        brand = QLabel("ORIGIN ISLAND")
        brand.setFont(QFont("Segoe UI", 10, QFont.Weight.Bold))
        brand.setStyleSheet("color: #A78BFA; padding: 2px 10px 8px; letter-spacing: 0.8px; border: none;")
        sl.addWidget(brand)

        nav_items = [
            ("home", "General"),
            ("sparkle", "Appearance"),
            ("grid", "Taskbar"),
            ("clock", "Widgets"),
            ("image", "Live Wallpaper"),
            ("sliders", "Shortcuts"),
        ]
        for idx, (ico, label) in enumerate(nav_items):
            b = QPushButton(f"  {label}")
            b.setObjectName("NavItem")
            b.setIcon(svg_icon(ico, "#CBD5E1", 14))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _c=False, i=idx: self.select_page(i))
            sl.addWidget(b)
            self._nav_btns.append(b)
        sl.addStretch(1)
        root.addWidget(side)

        # Main Pages
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_page_general())
        self.stack.addWidget(self._build_page_appearance())
        self.stack.addWidget(self._build_page_taskbar())
        self.stack.addWidget(self._build_page_widgets())
        self.stack.addWidget(self._build_page_wallpaper())
        self.stack.addWidget(self._build_page_shortcuts())
        root.addWidget(self.stack, 1)

        self._wp.state_changed.connect(self._sync_wp_ui)
        self._wp.thumbnail_ready.connect(lambda _v, _t: self._render_wp_grid())
        self.select_page(1)

    def select_page(self, idx: int):
        self.stack.setCurrentIndex(idx)
        for i, b in enumerate(self._nav_btns):
            b.setProperty("active", "true" if i == idx else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        if idx == 4:
            self._render_wp_grid()

    def _section_title(self, text: str, sub: str = "") -> QWidget:
        w = QWidget()
        l = QVBoxLayout(w)
        l.setContentsMargins(2, 0, 2, 6)
        l.setSpacing(2)
        t = QLabel(text)
        t.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        t.setStyleSheet("color: #F8FAFC;")
        l.addWidget(t)
        if sub:
            s = QLabel(sub)
            s.setFont(QFont("Segoe UI", 9))
            s.setStyleSheet("color: #94A3B8;")
            l.addWidget(s)
        return w

    def _toggle_row(self, title: str, subtitle: str, initial: bool, on_change) -> tuple[QFrame, ToggleSwitch]:
        card = QFrame()
        card.setObjectName("SettingsCard")
        r = QHBoxLayout(card)
        r.setContentsMargins(14, 10, 14, 10)
        r.setSpacing(10)
        col = QVBoxLayout()
        col.setSpacing(1)
        tl = QLabel(title)
        tl.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold))
        col.addWidget(tl)
        if subtitle:
            sl = QLabel(subtitle)
            sl.setFont(QFont("Segoe UI", 8))
            sl.setStyleSheet("color: #94A3B8;")
            sl.setWordWrap(True)
            col.addWidget(sl)
        r.addLayout(col, 1)
        sw = ToggleSwitch(initial)
        sw.toggled.connect(on_change)
        r.addWidget(sw)
        return card, sw

    def _build_page_general(self) -> QWidget:
        p = QWidget()
        l = QVBoxLayout(p)
        l.setContentsMargins(4, 4, 4, 4)
        l.setSpacing(10)
        l.addWidget(self._section_title("General & Island", "Control how Origin Island appears over desktop & maximized windows."))

        c1, self.sw_stealth = self._toggle_row(
            "Auto-Stealth over maximized windows",
            "Retracts into a glowing top bezel strip so browser tabs stay unobstructed.",
            self._cfg.get("notch_mode", "auto_stealth") == "auto_stealth",
            self._on_stealth_toggle,
        )
        l.addWidget(c1)

        c2, self.sw_appbar = self._toggle_row(
            "Reserve top monitor space (AppBar)",
            "Keeps maximized windows below the notch pill cleanly.",
            bool(self._cfg.get("appbar_reserve", False)),
            self._on_appbar_toggle,
        )
        l.addWidget(c2)

        c3, self.sw_alt = self._toggle_row(
            "Alt + Space Quick Summon",
            "Toggle the island open/closed from anywhere using Alt + Space (in addition to Ctrl + Alt + Q).",
            bool(self._cfg.get("alt_hotkey", True)),
            self._on_alt_toggle,
        )
        l.addWidget(c3)

        c4, self.sw_mic_hk = self._toggle_row(
            "Ctrl + Alt + M Quick Mic Mute HUD",
            "Instantly toggle microphone mute and show confirmation right in the notch.",
            bool(self._cfg.get("mic_hotkey", True)),
            self._on_mic_hk_toggle,
        )
        l.addWidget(c4)

        # Idle Notch Style
        idle_card = QFrame()
        idle_card.setObjectName("SettingsCard")
        il = QHBoxLayout(idle_card)
        il.setContentsMargins(14, 10, 14, 10)
        il.addWidget(QLabel("Resting Idle Mode"))
        il.addStretch(1)
        self.btn_idle_clock = QPushButton("Clock + Weather")
        self.btn_idle_eyes = QPushButton("Animated Eyes")
        for b, mode in ((self.btn_idle_clock, "clock"), (self.btn_idle_eyes, "eyes")):
            b.setObjectName("PillChoice")
            b.setProperty("active", "true" if self._cfg.get("idle_style", "clock") == mode else "false")
            b.clicked.connect(lambda _c=False, m=mode: self._set_idle_style(m))
            il.addWidget(b)
        l.addWidget(idle_card)

        l.addStretch(1)
        return p

    def _build_page_appearance(self) -> QWidget:
        p = QWidget()
        l = QVBoxLayout(p)
        l.setContentsMargins(4, 4, 4, 4)
        l.setSpacing(10)
        l.addWidget(self._section_title("Appearance", "Choose Notch vs Floating Island, Glass refraction, blur strength, and corners."))

        app_cfg = self._cfg.setdefault("appearance", {})

        # Shape selector
        scard = QFrame()
        scard.setObjectName("SettingsCard")
        sl = QVBoxLayout(scard)
        sl.setContentsMargins(14, 10, 14, 10)
        sl.setSpacing(8)
        srow = QHBoxLayout()
        srow.addWidget(QLabel("Shape"))
        srow.addStretch(1)
        self.btn_shape_notch = QPushButton("Notch (Top-Flush)")
        self.btn_shape_island = QPushButton("Island (Floating)")
        for b, shp in ((self.btn_shape_notch, "notch"), (self.btn_shape_island, "island")):
            b.setObjectName("PillChoice")
            b.setProperty("active", "true" if app_cfg.get("shape", "notch") == shp else "false")
            b.clicked.connect(lambda _c=False, s=shp: self._set_shape(s))
            srow.addWidget(b)
        sl.addLayout(srow)

        top_row = QHBoxLayout()
        top_row.addWidget(QLabel("Island Distance from Top"))
        self.sl_top_dist = QSlider(Qt.Orientation.Horizontal)
        self.sl_top_dist.setRange(2, 20)
        self.sl_top_dist.setValue(int(app_cfg.get("distance_from_top", 6)))
        self.lbl_top_dist = QLabel(f"{self.sl_top_dist.value()} px")
        self.lbl_top_dist.setFixedWidth(42)
        self.sl_top_dist.valueChanged.connect(self._on_top_dist)
        top_row.addWidget(self.sl_top_dist, 1)
        top_row.addWidget(self.lbl_top_dist)
        sl.addLayout(top_row)

        rad_row = QHBoxLayout()
        rad_row.addWidget(QLabel("Corner Radius"))
        self.sl_radius = QSlider(Qt.Orientation.Horizontal)
        self.sl_radius.setRange(12, 34)
        self.sl_radius.setValue(int(app_cfg.get("corner_radius", 24)))
        self.lbl_radius = QLabel(f"{self.sl_radius.value()} px")
        self.lbl_radius.setFixedWidth(42)
        self.sl_radius.valueChanged.connect(self._on_radius)
        rad_row.addWidget(self.sl_radius, 1)
        rad_row.addWidget(self.lbl_radius)
        sl.addLayout(rad_row)
        l.addWidget(scard)

        # Surface Material Presets
        mcard = QFrame()
        mcard.setObjectName("SettingsCard")
        ml = QVBoxLayout(mcard)
        ml.setContentsMargins(14, 10, 14, 10)
        ml.setSpacing(8)
        ml.addWidget(QLabel("See-Through Surface & Color"))

        grid = QGridLayout()
        grid.setSpacing(6)
        cur_surf = app_cfg.get("surface", "glass")
        for idx, (key, meta) in enumerate(SURFACE_PRESETS.items()):
            btn = QPushButton(meta["label"])
            btn.setObjectName("PillChoice")
            btn.setProperty("active", "true" if key == cur_surf else "false")
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _c=False, k=key: self._set_surface(k))
            grid.addWidget(btn, idx // 5, idx % 5)
            self._surface_btns[key] = btn
        ml.addLayout(grid)

        blur_row = QHBoxLayout()
        blur_row.addWidget(QLabel("Glass Blur Intensity"))
        self.sl_blur = QSlider(Qt.Orientation.Horizontal)
        self.sl_blur.setRange(0, 100)
        self.sl_blur.setValue(int(app_cfg.get("blur_strength", 88)))
        self.lbl_blur = QLabel(f"{self.sl_blur.value()}%")
        self.lbl_blur.setFixedWidth(42)
        self.sl_blur.valueChanged.connect(self._on_blur)
        blur_row.addWidget(self.sl_blur, 1)
        blur_row.addWidget(self.lbl_blur)
        ml.addLayout(blur_row)
        l.addWidget(mcard)

        c_tint, self.sw_accent_tint = self._toggle_row(
            "Album Art Ambient Glow",
            "Tint the glass rim subtly with active track cover colors.",
            bool(app_cfg.get("accent_tint", True)),
            self._on_accent_tint,
        )
        l.addWidget(c_tint)
        l.addStretch(1)
        return p

    def _build_page_taskbar(self) -> QWidget:
        p = QWidget()
        l = QVBoxLayout(p)
        l.setContentsMargins(4, 4, 4, 4)
        l.setSpacing(10)
        l.addWidget(self._section_title("Floating Pill Taskbar", "Replace the standard Windows taskbar with a centered frosted-glass dock pill."))

        tcfg = self._cfg.setdefault("taskbar", {})

        c1, self.sw_tb_en = self._toggle_row(
            "Floating Pill Taskbar",
            "Displays a centered glass pill at the bottom of your primary monitor with open apps, clock, and launcher.",
            bool(tcfg.get("enabled", False)),
            self._on_tb_enabled,
        )
        l.addWidget(c1)

        c2, self.sw_tb_hide_stock = self._toggle_row(
            "Hide Windows Taskbar",
            "Hides Shell_TrayWnd while Floating Pill is enabled. Automatically restored when disabled or on app exit.",
            bool(tcfg.get("hide_stock_taskbar", True)),
            self._on_tb_hide_stock,
        )
        l.addWidget(c2)

        c3, self.sw_tb_hide_max = self._toggle_row(
            "Hide Over Maximized Windows",
            "Conceals the bottom pill when an app is maximized or fullscreen.",
            bool(tcfg.get("hide_over_maximized", True)),
            self._on_tb_hide_max,
        )
        l.addWidget(c3)

        l.addStretch(1)
        return p

    def _build_page_widgets(self) -> QWidget:
        p = QWidget()
        l = QVBoxLayout(p)
        l.setContentsMargins(4, 4, 4, 4)
        l.setSpacing(10)
        l.addWidget(self._section_title("Desktop Widgets & Day Clock", "Show minimalist typographic Day Clock and pull Weather/Stats tiles onto your desktop."))

        wcfg = self._cfg.setdefault("widgets", {})

        c1, self.sw_day_clk = self._toggle_row(
            "Day Clock on Desktop",
            "Displays spaced geometric weekday, date, and time directly on your wallpaper. Drag anywhere on screen.",
            bool(wcfg.get("day_clock_enabled", False)),
            self._on_day_clk,
        )
        l.addWidget(c1)

        clk_opts = QFrame()
        clk_opts.setObjectName("SettingsCard")
        col = QVBoxLayout(clk_opts)
        col.setContentsMargins(14, 10, 14, 10)
        col.setSpacing(8)

        sz_row = QHBoxLayout()
        sz_row.addWidget(QLabel("Day Clock Size"))
        self.sl_clk_scale = QSlider(Qt.Orientation.Horizontal)
        self.sl_clk_scale.setRange(60, 160)
        self.sl_clk_scale.setValue(int(wcfg.get("day_clock_scale", 100)))
        self.lbl_clk_scale = QLabel(f"{self.sl_clk_scale.value()}%")
        self.lbl_clk_scale.setFixedWidth(44)
        self.sl_clk_scale.valueChanged.connect(self._on_clk_scale)
        sz_row.addWidget(self.sl_clk_scale, 1)
        sz_row.addWidget(self.lbl_clk_scale)
        col.addLayout(sz_row)

        color_row = QHBoxLayout()
        color_row.addWidget(QLabel("Day Clock Color"))
        color_row.addStretch(1)
        for hx in ("#FFFFFF", "#A78BFA", "#38BDF8", "#FBBF24", "#F472B6", "#34D399"):
            swb = QPushButton()
            swb.setFixedSize(22, 22)
            swb.setCursor(Qt.CursorShape.PointingHandCursor)
            swb.setStyleSheet(f"background: {hx}; border: 2px solid rgba(255,255,255,0.4); border-radius: 11px;")
            swb.clicked.connect(lambda _c=False, c=hx: self._set_clk_color(c))
            color_row.addWidget(swb)
        pick_btn = QPushButton("Custom...")
        pick_btn.setObjectName("PillChoice")
        pick_btn.clicked.connect(self._pick_clk_color)
        color_row.addWidget(pick_btn)
        col.addLayout(color_row)
        l.addWidget(clk_opts)

        c2, self.sw_det_w = self._toggle_row(
            "Detached Weather Tile",
            "Pin the glass Weather tile directly on desktop (or drag it out from inside the island).",
            bool(wcfg.get("detached_weather", False)),
            self._on_det_w,
        )
        l.addWidget(c2)

        c3, self.sw_det_s = self._toggle_row(
            "Detached System Monitor Tile (CPU / GPU / RAM / Net)",
            "Pin live CPU, GPU temperature/load, RAM, and network speed on your desktop.",
            bool(wcfg.get("detached_stats", False)),
            self._on_det_s,
        )
        l.addWidget(c3)

        c4, self.sw_gamebar = self._toggle_row(
            "Top Performance HUD Strip",
            "Slim translucent top overlay showing live CPU, GPU, RAM, Net, and clock over fullscreen apps.",
            bool(wcfg.get("game_bar_enabled", False)),
            self._on_gamebar,
        )
        l.addWidget(c4)
        l.addStretch(1)
        return p

    def _build_page_wallpaper(self) -> QWidget:
        p = QWidget()
        l = QVBoxLayout(p)
        l.setContentsMargins(4, 4, 4, 4)
        l.setSpacing(8)
        l.addWidget(self._section_title("Live Video Wallpaper", "GPU-decoded looping wallpapers behind desktop icons (Win10 & Win11 24H2/25H2)."))

        ctrl = QFrame()
        ctrl.setObjectName("SettingsCard")
        cl = QVBoxLayout(ctrl)
        cl.setContentsMargins(12, 10, 12, 10)
        cl.setSpacing(8)

        row1 = QHBoxLayout()
        self.wp_badge = QLabel("Idle")
        self.wp_badge.setStyleSheet("color: #38BDF8; font-weight: 700;")
        row1.addWidget(self.wp_badge)
        row1.addStretch(1)

        btn_add = QPushButton("+ Add Video")
        btn_add.setObjectName("PillChoice")
        btn_add.clicked.connect(self._add_wp_video)
        row1.addWidget(btn_add)

        self.btn_wp_mon = QPushButton("Primary")
        self.btn_wp_mon.setObjectName("PillChoice")
        self.btn_wp_mon.clicked.connect(self._cycle_wp_mon)
        row1.addWidget(self.btn_wp_mon)

        self.btn_wp_play = QPushButton("Play/Pause")
        self.btn_wp_play.setObjectName("PillChoice")
        self.btn_wp_play.clicked.connect(self._wp.toggle_play_pause)
        row1.addWidget(self.btn_wp_play)

        btn_stop = QPushButton("Stop")
        btn_stop.setObjectName("PillChoice")
        btn_stop.clicked.connect(lambda: (self._wp.restore_static(), save_config(self._cfg)))
        row1.addWidget(btn_stop)
        cl.addLayout(row1)

        rules = QHBoxLayout()
        rules.setSpacing(14)
        wc = self._cfg["wallpaper"]
        for key, lbl in (("pause_on_fullscreen", "Pause Fullscreen"), ("pause_on_maximized", "Pause Maximized"), ("pause_on_battery", "Pause Battery")):
            sw = ToggleSwitch(bool(wc.get(key, False)))
            sw.toggled.connect(lambda v, k=key: (self._wp.set_rule(k, v), save_config(self._cfg)))
            rules.addWidget(sw)
            rules.addWidget(QLabel(lbl))
        rules.addStretch(1)
        cl.addLayout(rules)
        l.addWidget(ctrl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        self.wp_grid = QGridLayout(host)
        self.wp_grid.setContentsMargins(0, 2, 0, 2)
        self.wp_grid.setSpacing(8)
        self.wp_grid.setAlignment(Qt.AlignmentFlag.AlignTop)
        scroll.setWidget(host)
        l.addWidget(scroll, 1)

        self._render_wp_grid()
        return p

    def _build_page_shortcuts(self) -> QWidget:
        p = QWidget()
        l = QVBoxLayout(p)
        l.setContentsMargins(4, 4, 4, 4)
        l.setSpacing(10)
        l.addWidget(self._section_title("Shortcuts & Gestures", "Instant keyboard and mouse controls."))
        card = QFrame()
        card.setObjectName("SettingsCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(8)
        for k, d in (
            ("Ctrl + Alt + Q", "Toggle expanded island cockpit"),
            ("Alt + Space", "Secondary global toggle shortcut"),
            ("Ctrl + Alt + M", "Toggle Microphone mute + notch HUD"),
            ("Top-Center Dwell (90ms)", "Rest cursor at top-center over maximized windows to expand"),
            ("Drag Tile Out", "Drag Weather or System Monitor tile onto desktop to pin it"),
            ("Drop File on Notch", "Stage files onto Drop Shelf & swap to phone via QR code"),
        ):
            r = QHBoxLayout()
            kl = QLabel(k)
            kl.setFixedWidth(180)
            kl.setFont(QFont("Consolas", 9, QFont.Weight.Bold))
            kl.setStyleSheet("color: #A78BFA;")
            r.addWidget(kl)
            r.addWidget(QLabel(d), 1)
            cl.addLayout(r)
        l.addWidget(card)
        l.addStretch(1)
        return p

    # ── Handlers ──────────────────────────────────────────────────────
    def _on_stealth_toggle(self, val: bool):
        self._cfg["notch_mode"] = "auto_stealth" if val else "always_visible"
        save_config(self._cfg)
        self.island_behavior_changed.emit()

    def _on_appbar_toggle(self, val: bool):
        self._cfg["appbar_reserve"] = val
        save_config(self._cfg)
        self.island_behavior_changed.emit()

    def _on_alt_toggle(self, val: bool):
        self._cfg["alt_hotkey"] = val
        save_config(self._cfg)
        self.island_behavior_changed.emit()

    def _on_mic_hk_toggle(self, val: bool):
        self._cfg["mic_hotkey"] = val
        save_config(self._cfg)
        self.island_behavior_changed.emit()

    def _set_idle_style(self, mode: str):
        self._cfg["idle_style"] = mode
        save_config(self._cfg)
        for b, m in ((self.btn_idle_clock, "clock"), (self.btn_idle_eyes, "eyes")):
            b.setProperty("active", "true" if m == mode else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self.appearance_changed.emit()

    def _set_shape(self, shape: str):
        self._cfg["appearance"]["shape"] = shape
        save_config(self._cfg)
        for b, s in ((self.btn_shape_notch, "notch"), (self.btn_shape_island, "island")):
            b.setProperty("active", "true" if s == shape else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self.appearance_changed.emit()

    def _on_top_dist(self, val: int):
        self.lbl_top_dist.setText(f"{val} px")
        self._cfg["appearance"]["distance_from_top"] = val
        save_config(self._cfg)
        self.appearance_changed.emit()

    def _on_radius(self, val: int):
        self.lbl_radius.setText(f"{val} px")
        self._cfg["appearance"]["corner_radius"] = val
        save_config(self._cfg)
        self.appearance_changed.emit()

    def _set_surface(self, key: str):
        self._cfg["appearance"]["surface"] = key
        save_config(self._cfg)
        for k, b in self._surface_btns.items():
            b.setProperty("active", "true" if k == key else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        self.appearance_changed.emit()

    def _on_blur(self, val: int):
        self.lbl_blur.setText(f"{val}%")
        self._cfg["appearance"]["blur_strength"] = val
        save_config(self._cfg)
        self.appearance_changed.emit()

    def _on_accent_tint(self, val: bool):
        self._cfg["appearance"]["accent_tint"] = val
        save_config(self._cfg)
        self.appearance_changed.emit()

    def _on_tb_enabled(self, val: bool):
        self._cfg["taskbar"]["enabled"] = val
        save_config(self._cfg)
        self.taskbar_changed.emit()

    def _on_tb_hide_stock(self, val: bool):
        self._cfg["taskbar"]["hide_stock_taskbar"] = val
        save_config(self._cfg)
        self.taskbar_changed.emit()

    def _on_tb_hide_max(self, val: bool):
        self._cfg["taskbar"]["hide_over_maximized"] = val
        save_config(self._cfg)
        self.taskbar_changed.emit()

    def _on_day_clk(self, val: bool):
        self._cfg["widgets"]["day_clock_enabled"] = val
        save_config(self._cfg)
        self.widgets_changed.emit()

    def _on_clk_scale(self, val: int):
        self.lbl_clk_scale.setText(f"{val}%")
        self._cfg["widgets"]["day_clock_scale"] = val
        save_config(self._cfg)
        self.widgets_changed.emit()

    def _set_clk_color(self, hx: str):
        self._cfg["widgets"]["day_clock_color"] = hx
        save_config(self._cfg)
        self.widgets_changed.emit()

    def _pick_clk_color(self):
        c = QColorDialog.getColor(QColor(self._cfg["widgets"].get("day_clock_color", "#FFFFFF")), self)
        if c.isValid():
            self._set_clk_color(c.name().upper())

    def _on_det_w(self, val: bool):
        self._cfg["widgets"]["detached_weather"] = val
        save_config(self._cfg)
        self.widgets_changed.emit()

    def _on_det_s(self, val: bool):
        self._cfg["widgets"]["detached_stats"] = val
        save_config(self._cfg)
        self.widgets_changed.emit()

    def _on_gamebar(self, val: bool):
        self._cfg["widgets"]["game_bar_enabled"] = val
        save_config(self._cfg)
        self.widgets_changed.emit()

    def _add_wp_video(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Video Wallpaper", os.path.expanduser("~"),
            "Video Files (*.mp4 *.webm *.mkv *.mov *.avi)"
        )
        if path and self._wp.add_to_library(path):
            save_config(self._cfg)
            self._render_wp_grid()

    def _cycle_wp_mon(self):
        cur = self._cfg["wallpaper"].get("monitor", "primary")
        order = ["primary", "secondary", "all"]
        nxt = order[(order.index(cur) + 1) % len(order)] if cur in order else "primary"
        self._wp.set_monitor_target(nxt)
        save_config(self._cfg)

    def _render_wp_grid(self):
        while self.wp_grid.count():
            it = self.wp_grid.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
                it.widget().deleteLater()
        lib = self._cfg.get("wallpaper", {}).get("library", [])
        active = self._cfg.get("wallpaper", {}).get("active_path", "")
        if not lib:
            msg = QLabel("No videos yet. Click '+ Add Video' to add .mp4 / .webm / .mkv loops.")
            msg.setAlignment(Qt.AlignmentFlag.AlignCenter)
            msg.setStyleSheet("color: #64748B; padding: 30px;")
            self.wp_grid.addWidget(msg, 0, 0, 1, 3)
            return
        for idx, item in enumerate(lib):
            vp = item.get("path", "")
            tp = item.get("thumb", "")
            nm = item.get("name", os.path.basename(vp))
            is_act = bool(active and os.path.normcase(active) == os.path.normcase(vp))
            card = WallpaperCard(vp, tp, nm, active=is_act)
            card.activated.connect(lambda p: (self._wp.set_active_wallpaper(p), save_config(self._cfg), self._render_wp_grid()))
            card.removed.connect(lambda p: (self._wp.remove_from_library(p), save_config(self._cfg), self._render_wp_grid()))
            self.wp_grid.addWidget(card, idx // 3, idx % 3)

    def _sync_wp_ui(self, state: dict):
        backend = state.get("backend", "qt").upper()
        reason = state.get("pause_reason", "Idle")
        self.wp_badge.setText(f"{reason} • {backend}")
        mon_map = {"primary": "Primary", "secondary": "Secondary", "all": "All Displays"}
        self.btn_wp_mon.setText(mon_map.get(state.get("monitor", "primary"), "Primary"))
        self.btn_wp_play.setText("Pause" if state.get("playing") else "Play")
