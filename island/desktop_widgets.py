"""Desktop Day Clock, Drag-Out Detachable Glass Widgets, and Slim Top Telemetry Bar."""

from datetime import datetime

from PyQt6.QtCore import QPoint, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QMenu, QProgressBar, QVBoxLayout, QWidget
)

from .display import DisplayManager, set_click_through
from .glass import apply_glass_backdrop
from .icons import svg_pixmap
from .theme import SURFACE_PRESETS


class _DesktopGlassBase(QWidget):
    """Base for draggable glass widgets anchored on the desktop."""

    moved = pyqtSignal(int, int)
    closed_by_user = pyqtSignal()

    def __init__(self, cfg: dict, pos_key: str, surface_fallback: str = "glass", parent=None):
        super().__init__(parent)
        self._cfg = cfg
        self._pos_key = pos_key
        self._surface_fallback = surface_fallback
        self._drag_offset: QPoint | None = None
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnBottomHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

    def paintEvent(self, event):
        app_cfg = self._cfg.get("appearance", {})
        surf = app_cfg.get("surface", self._surface_fallback)
        preset = SURFACE_PRESETS.get(surf, SURFACE_PRESETS["glass"])
        r, g, b, base_a = preset["fill"]
        blur_s = app_cfg.get("blur_strength", 85)
        alpha = max(115, min(232, int(base_a + (100 - blur_s) * 0.75))) if preset.get("blur") != "none" else base_a

        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.6, 0.6, self.width() - 1.2, self.height() - 1.2), 14.0, 14.0)
        p.fillPath(path, QColor(r, g, b, alpha))
        rr, rg, rb, ra = preset["rim"]
        p.setPen(QPen(QColor(rr, rg, rb, ra + 12), 1.0))
        p.drawPath(path)
        p.end()

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh_backdrop()

    def refresh_backdrop(self):
        if self.isVisible():
            app_cfg = self._cfg.get("appearance", {})
            dpr = self.devicePixelRatioF() or 1.0
            apply_glass_backdrop(
                int(self.winId()),
                app_cfg.get("surface", "glass"),
                int(self.width() * dpr),
                int(self.height() * dpr),
                radius_px=14,
                blur_strength=app_cfg.get("blur_strength", 85),
            )

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.RightButton:
            menu = QMenu(self)
            menu.setStyleSheet(
                "QMenu { background: #0E1017; color: #F8FAFC; border: 1px solid rgba(255,255,255,0.14); border-radius: 8px; padding: 4px; }"
                "QMenu::item { padding: 5px 14px; border-radius: 5px; }"
                "QMenu::item:selected { background: rgba(139,92,246,0.35); }"
            )
            act = menu.addAction("Return / Hide Widget")
            act.triggered.connect(self.closed_by_user.emit)
            menu.exec(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            pt = event.globalPosition().toPoint() - self._drag_offset
            self.move(pt)

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None:
            self._drag_offset = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._cfg.setdefault("widgets", {})[self._pos_key] = [self.x(), self.y()]
            self.moved.emit(self.x(), self.y())


class DesktopDayClockWidget(QWidget):
    """NotchPixel-style minimalist geometric Day Clock placed cleanly on the desktop."""

    moved = pyqtSignal(int, int)
    closed_by_user = pyqtSignal()

    def __init__(self, cfg: dict, parent=None):
        super().__init__(parent)
        self._cfg = cfg
        self._drag_offset: QPoint | None = None
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnBottomHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.OpenHandCursor)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 10, 16, 10)
        lay.setSpacing(3)

        self.day_lbl = QLabel()
        self.day_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.day_lbl)

        self.date_lbl = QLabel()
        self.date_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.date_lbl)

        self.time_lbl = QLabel()
        self.time_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.time_lbl)

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self.refresh)
        self.apply_style()
        self.refresh()

    def set_enabled_state(self, enabled: bool):
        if enabled:
            pos = self._cfg.get("widgets", {}).get("day_clock_pos", [72, 180])
            self.move(int(pos[0]), int(pos[1]))
            self.apply_style()
            self.refresh()
            self.show()
            self._timer.start()
        else:
            self._timer.stop()
            self.hide()

    def apply_style(self):
        wcfg = self._cfg.get("widgets", {})
        scale = max(60, min(160, int(wcfg.get("day_clock_scale", 100)))) / 100.0
        col = wcfg.get("day_clock_color", "#FFFFFF")

        f_day = QFont("Segoe UI", max(16, int(28 * scale)), QFont.Weight.Light)
        f_day.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 9.0 * scale)
        self.day_lbl.setFont(f_day)
        self.day_lbl.setStyleSheet(f"color: {col}; background: transparent;")

        f_date = QFont("Segoe UI", max(8, int(10 * scale)), QFont.Weight.DemiBold)
        f_date.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.2 * scale)
        self.date_lbl.setFont(f_date)
        self.date_lbl.setStyleSheet(f"color: {col}; opacity: 0.85; background: transparent;")

        f_time = QFont("Segoe UI", max(8, int(10 * scale)), QFont.Weight.Normal)
        f_time.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.5 * scale)
        self.time_lbl.setFont(f_time)
        self.time_lbl.setStyleSheet(f"color: {col}; background: transparent;")
        self.adjustSize()

    def refresh(self):
        now = datetime.now()
        self.day_lbl.setText(now.strftime("%A").upper())
        self.date_lbl.setText(now.strftime("%d %B, %Y.").upper())
        self.time_lbl.setText(f"— {now.strftime('%I:%M %p')} —")
        self.adjustSize()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        elif event.button() == Qt.MouseButton.RightButton:
            menu = QMenu(self)
            act = menu.addAction("Hide Day Clock")
            act.triggered.connect(self.closed_by_user.emit)
            menu.exec(event.globalPosition().toPoint())

    def mouseMoveEvent(self, event):
        if self._drag_offset is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            self.move(event.globalPosition().toPoint() - self._drag_offset)

    def mouseReleaseEvent(self, event):
        if self._drag_offset is not None:
            self._drag_offset = None
            self.setCursor(Qt.CursorShape.OpenHandCursor)
            self._cfg.setdefault("widgets", {})["day_clock_pos"] = [self.x(), self.y()]
            self.moved.emit(self.x(), self.y())


class DetachedWeatherWidget(_DesktopGlassBase):
    """Draggable frosted-glass Weather tile pulled out of the island."""

    def __init__(self, cfg: dict, parent=None):
        super().__init__(cfg, "detached_weather_pos", parent=parent)
        self.setFixedSize(166, 76)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(8)

        left = QVBoxLayout()
        left.setSpacing(1)
        self.temp_lbl = QLabel("--°")
        self.temp_lbl.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
        self.temp_lbl.setStyleSheet("color: #F8FAFC;")
        left.addWidget(self.temp_lbl)

        self.cond_lbl = QLabel("Clear")
        self.cond_lbl.setFont(QFont("Segoe UI", 8))
        self.cond_lbl.setStyleSheet("color: #CBD5E1;")
        left.addWidget(self.cond_lbl)
        lay.addLayout(left, 1)

        right = QVBoxLayout()
        right.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        right.setSpacing(4)
        self.icon_lbl = QLabel()
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.icon_lbl.setPixmap(svg_pixmap("cloud", "#38BDF8", 18))
        right.addWidget(self.icon_lbl)

        self.hl_lbl = QLabel("H --° L --°")
        self.hl_lbl.setFont(QFont("Segoe UI", 7))
        self.hl_lbl.setStyleSheet("color: #94A3B8;")
        right.addWidget(self.hl_lbl)
        lay.addLayout(right)

    def update_weather(self, w: dict):
        if w.get("ok"):
            self.temp_lbl.setText(f"{w.get('temp_c', '--')}°")
            self.cond_lbl.setText(w.get("cond", "Clear"))
            hi = w.get("temp_hi", w.get("temp_c", "--"))
            lo = w.get("temp_lo", w.get("temp_c", "--"))
            self.hl_lbl.setText(f"H {hi}°  L {lo}°")
            icon_name = w.get("icon", "cloud")
            self.icon_lbl.setPixmap(svg_pixmap(icon_name, "#FBBF24" if icon_name == "sun" else "#38BDF8", 18))


class DetachedStatsWidget(_DesktopGlassBase):
    """Draggable frosted-glass CPU / GPU / RAM / Net telemetry widget pulled out of the island."""

    def __init__(self, cfg: dict, parent=None):
        super().__init__(cfg, "detached_stats_pos", parent=parent)
        self.setFixedSize(192, 76)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(3)

        self._bars: dict[str, tuple[QProgressBar, QLabel]] = {}
        for key, col in (("CPU", "#38BDF8"), ("GPU", "#F97316"), ("RAM", "#A78BFA")):
            r = QHBoxLayout()
            r.setSpacing(6)
            nl = QLabel(key)
            nl.setFixedWidth(26)
            nl.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold))
            nl.setStyleSheet("color: #94A3B8;")
            r.addWidget(nl)

            bar = QProgressBar()
            bar.setFixedHeight(5)
            bar.setRange(0, 100)
            bar.setTextVisible(False)
            bar.setStyleSheet(
                f"QProgressBar {{ background: rgba(255,255,255,0.12); border: none; border-radius: 2px; }}"
                f"QProgressBar::chunk {{ background: {col}; border-radius: 2px; }}"
            )
            r.addWidget(bar, 1)

            vl = QLabel("0%")
            vl.setFixedWidth(48)
            vl.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            vl.setFont(QFont("Segoe UI", 7, QFont.Weight.DemiBold))
            vl.setStyleSheet("color: #E2E8F0;")
            r.addWidget(vl)
            lay.addLayout(r)
            self._bars[key] = (bar, vl)

        self.net_lbl = QLabel("↓ 0 KB/s   ↑ 0 KB/s")
        self.net_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.net_lbl.setFont(QFont("Segoe UI", 7, QFont.Weight.DemiBold))
        self.net_lbl.setStyleSheet("color: #94A3B8;")
        lay.addWidget(self.net_lbl)

    def update_telemetry(self, d: dict):
        cpu = int(d.get("cpu_pct", 0))
        gpu = int(d.get("gpu_pct", 0))
        gpu_t = int(d.get("gpu_temp", 0))
        ram = int(d.get("ram_pct", 0))

        self._bars["CPU"][0].setValue(cpu)
        self._bars["CPU"][1].setText(f"{cpu}%")
        self._bars["GPU"][0].setValue(gpu)
        self._bars["GPU"][1].setText(f"{gpu}% {gpu_t}°" if gpu_t > 0 else f"{gpu}%")
        self._bars["RAM"][0].setValue(ram)
        self._bars["RAM"][1].setText(f"{ram}%")
        self.net_lbl.setText(f"↓ {d.get('down_spd', '0 KB/s')}   ↑ {d.get('up_spd', '0 KB/s')}")


class GameBarOverlay(QWidget):
    """NotchPixel-style slim translucent performance HUD across the top bezel."""

    def __init__(self, display_mgr: DisplayManager, parent=None):
        super().__init__(parent)
        self._display = display_mgr
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setFixedSize(460, 26)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 2, 14, 2)
        self.lbl = QLabel("CPU 0%  •  GPU 0%  •  RAM 0%  •  ↓ 0 KB/s  ↑ 0 KB/s")
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        self.lbl.setStyleSheet("color: #E2E8F0; background: transparent;")
        lay.addWidget(self.lbl)

    def showEvent(self, event):
        super().showEvent(event)
        set_click_through(int(self.winId()), True)
        self._reposition()

    def _reposition(self):
        geo = self._display.primary_geometry()
        self.move(geo.x() + (geo.width() - self.width()) // 2, geo.y() + 2)

    def update_telemetry(self, d: dict):
        if not self.isVisible():
            return
        gpu_s = f"{d.get('gpu_pct', 0)}% {d.get('gpu_temp', 0)}°" if d.get("gpu_temp", 0) > 0 else f"{d.get('gpu_pct', 0)}%"
        t_str = datetime.now().strftime("%I:%M %p")
        self.lbl.setText(
            f"CPU {d.get('cpu_pct', 0)}%   |   GPU {gpu_s}   |   RAM {d.get('ram_pct', 0)}%   |   "
            f"↓ {d.get('down_spd', '0 KB/s')}  ↑ {d.get('up_spd', '0 KB/s')}   |   {t_str}"
        )

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        path = QPainterPath()
        path.addRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 12.0, 12.0)
        p.fillPath(path, QColor(8, 10, 15, 190))
        p.setPen(QPen(QColor(255, 255, 255, 36), 1.0))
        p.drawPath(path)
        p.end()
