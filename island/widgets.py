"""Dynamic Island UI widgets: NotchPainter, ToggleSwitch, FocusRing, DropShelf, Eyedropper, DockBar."""

import calendar
from datetime import datetime
import math
import os
import random

from PyQt6.QtCore import (
    QEasingCurve, QMimeData, QPoint, QPropertyAnimation, QRect, QRectF,
    QSize, Qt, QTimer, QUrl, pyqtProperty, pyqtSignal
)
from PyQt6.QtGui import (
    QColor, QCursor, QDrag, QFont, QFontMetrics, QLinearGradient, QPainter,
    QPainterPath, QPen, QPixmap, QRadialGradient
)
from PyQt6.QtWidgets import (
    QFileIconProvider, QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar,
    QPushButton, QVBoxLayout, QWidget
)

from .icons import svg_icon, svg_pixmap
from .theme import DEFAULT_ACCENT, NOTCH_BG, STEALTH_BG, SURFACE_PRESETS, tile_stylesheet


def extract_accent_color(pix: QPixmap) -> QColor:
    """Extract a vivid dominant accent color from album art, falling back to indigo."""
    if pix.isNull():
        return QColor(DEFAULT_ACCENT)
    img = pix.toImage().scaled(16, 16)
    best_color = QColor(DEFAULT_ACCENT)
    best_score = -1.0
    for y in range(img.height()):
        for x in range(img.width()):
            c = img.pixelColor(x, y)
            h, s, v, _ = c.getHsvF()
            if v < 0.20 or s < 0.25:
                continue
            score = s * (1.0 - abs(v - 0.62))
            if score > best_score:
                best_score = score
                best_color = QColor.fromHsvF(max(0.0, h), min(1.0, max(0.55, s)), 0.88)
    return best_color


def build_notch_path(
    w: float, h: float, shoulder: float = 14.0, bottom_r: float = 22.0, shape: str = "notch"
) -> QPainterPath:
    """Construct anti-aliased top-flush concave notch or floating capsule path inset cleanly from edges."""
    path = QPainterPath()
    if shape == "island":
        r = min(bottom_r, max(2.0, (h - 2.0) / 2.0), max(2.0, (w - 2.0) / 2.0))
        path.addRoundedRect(QRectF(1.5, 1.5, max(1.0, w - 3.0), max(1.0, h - 3.0)), r, r)
        return path

    if h <= 8.0 or shoulder <= 0.5:
        r = min(bottom_r, h / 2.0)
        path.addRoundedRect(QRectF(1.0, 0.0, max(1.0, w - 2.0), max(1.0, h - 1.0)), r, r)
        return path

    pad_x = 1.5
    pad_b = 1.5
    s = min(shoulder, (w - 2.0 * pad_x) * 0.10, (h - pad_b) * 0.42)
    br = min(bottom_r, (w - 2.0 * (pad_x + s)) * 0.44, max(4.0, h - pad_b - s - 1.0))

    path.moveTo(pad_x, 0.0)
    path.lineTo(w - pad_x, 0.0)
    path.cubicTo(w - pad_x - s * 0.62, 0.0, w - pad_x - s, s * 0.36, w - pad_x - s, s)
    path.lineTo(w - pad_x - s, h - pad_b - br)
    path.quadTo(w - pad_x - s, h - pad_b, w - pad_x - s - br, h - pad_b)
    path.lineTo(pad_x + s + br, h - pad_b)
    path.quadTo(pad_x + s, h - pad_b, pad_x + s, h - pad_b - br)
    path.lineTo(pad_x + s, s)
    path.cubicTo(pad_x + s, s * 0.36, pad_x + s * 0.62, 0.0, pad_x, 0.0)
    path.closeSubpath()
    return path


def paint_notch_surface(
    painter: QPainter, w: float, h: float,
    is_stealth: bool = False, is_expanded: bool = False, accent: QColor | None = None,
    surface: str = "glass", shape: str = "notch", corner_radius: int = 24,
    blur_strength: int = 88, accent_tint: bool = True,
):
    """Paint silky anti-aliased frosted Liquid Glass, Acrylic, or Jet-Black notch/island."""
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
    acc = accent or QColor(DEFAULT_ACCENT)
    preset = SURFACE_PRESETS.get(surface, SURFACE_PRESETS["glass"])

    if is_stealth:
        path = build_notch_path(w, h, shoulder=0.0, bottom_r=3.0, shape="island" if shape == "island" else "notch")
        painter.fillPath(path, QColor(0, 0, 0, 255))
        glint = QLinearGradient(12, 0, w - 12, 0)
        glint.setColorAt(0.0, QColor(167, 139, 250, 18))
        glint.setColorAt(0.35, QColor(167, 139, 250, 110))
        glint.setColorAt(0.65, QColor(56, 189, 248, 110))
        glint.setColorAt(1.0, QColor(56, 189, 248, 18))
        painter.setPen(QPen(glint, 1.2))
        painter.drawLine(14, int(h) - 2, int(w) - 14, int(h) - 2)
        return

    shoulder = (12.0 if is_expanded else 9.0) if shape == "notch" else 0.0
    bottom_r = float(corner_radius if is_expanded else min(corner_radius, max(12, int(h // 2))))
    path = build_notch_path(w, h, shoulder=shoulder, bottom_r=bottom_r, shape=shape)

    # Collapsed / compact resting notch always renders as a true pitch-black #000000 hardware cutout
    if not is_expanded:
        painter.fillPath(path, QColor(0, 0, 0, 255))
        edge = QLinearGradient(0, 0, 0, h)
        edge.setColorAt(0.0, QColor(0, 0, 0, 0))
        edge.setColorAt(0.45, QColor(255, 255, 255, 10))
        edge.setColorAt(1.0, QColor(255, 255, 255, 16))
        painter.setPen(QPen(edge, 0.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawPath(path)
        return

    r, g, b, base_a = preset["fill"]
    if preset.get("blur") != "none":
        alpha = max(172, min(236, int(base_a + 62 - blur_strength * 0.28)))
    else:
        alpha = base_a

    # Rich vertical glass depth gradient
    bg_grad = QLinearGradient(0, 0, 0, h)
    bg_grad.setColorAt(0.0, QColor(max(0, r - 6), max(0, g - 6), max(0, b - 4), min(252, alpha + 18)))
    bg_grad.setColorAt(1.0, QColor(r, g, b, alpha))
    painter.fillPath(path, bg_grad)

    if accent_tint and is_expanded:
        bloom = QRadialGradient(w * 0.25, h * 0.15, w * 0.72)
        bloom.setColorAt(0.0, QColor(acc.red(), acc.green(), acc.blue(), 42))
        bloom.setColorAt(0.55, QColor(56, 189, 248, 14))
        bloom.setColorAt(1.0, QColor(0, 0, 0, 0))
        painter.fillPath(path, bloom)

    # Top inner glass sheen
    sheen = QLinearGradient(0, 0, 0, max(16.0, h * 0.30))
    sheen.setColorAt(0.0, QColor(255, 255, 255, 22 if preset.get("blur") != "none" else 10))
    sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
    painter.fillPath(path, sheen)

    rr, rg, rb, ra = preset["rim"]
    rim = QLinearGradient(0, 0, w, h)
    rim.setColorAt(0.0, QColor(255, 255, 255, ra + 14))
    rim.setColorAt(0.45, QColor(acc.red(), acc.green(), acc.blue(), 80 if (is_expanded and accent_tint) else ra))
    rim.setColorAt(0.85, QColor(rr, rg, rb, ra))
    rim.setColorAt(1.0, QColor(255, 255, 255, ra))
    painter.setPen(QPen(rim, 1.15, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    painter.drawPath(path)


class ToggleSwitch(QWidget):
    """Animated 34x18px pill toggle switch replacing raw QCheckBox."""

    toggled = pyqtSignal(bool)

    def __init__(self, checked: bool = False, parent=None):
        super().__init__(parent)
        self._checked = checked
        self._knob_pos = 1.0 if checked else 0.0
        self._hovered = False
        self.setFixedSize(34, 18)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._anim = QPropertyAnimation(self, b"knob_pos", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    @pyqtProperty(float)
    def knob_pos(self) -> float:
        return self._knob_pos

    @knob_pos.setter
    def knob_pos(self, val: float):
        self._knob_pos = val
        self.update()

    def isChecked(self) -> bool:
        return self._checked

    def setChecked(self, checked: bool):
        if self._checked == checked:
            return
        self._checked = checked
        self._anim.stop()
        self._anim.setStartValue(self._knob_pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def enterEvent(self, event):
        self._hovered = True
        self.update()

    def leaveEvent(self, event):
        self._hovered = False
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self._checked)
            self.toggled.emit(self._checked)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        r = h / 2.0

        off_c = QColor(255, 255, 255, 34 if self._hovered else 24)
        on_c = QColor("#8B5CF6")
        t = max(0.0, min(1.0, self._knob_pos))
        bg = QColor(
            int(off_c.red() + (on_c.red() - off_c.red()) * t),
            int(off_c.green() + (on_c.green() - off_c.green()) * t),
            int(off_c.blue() + (on_c.blue() - off_c.blue()) * t),
            int(off_c.alpha() + (255 - off_c.alpha()) * t),
        )
        p.setPen(QPen(QColor(255, 255, 255, 40), 1.0))
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1.0, h - 1.0), r, r)

        knob_d = h - 4.0
        kx = 2.0 + t * (w - knob_d - 4.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#F8FAFC"))
        p.drawEllipse(QRectF(kx, 2.0, knob_d, knob_d))


class ThickLiquidSlider(QWidget):
    """Pill capsule slider with drag, click, wheel support, and optional custom icon/label."""

    valueChanged = pyqtSignal(int)
    seekRequested = pyqtSignal(int)

    def __init__(self, icon_name="volume", val=50, color_start="#06b6d4", color_end="#3b82f6", height=30, parent=None):
        super().__init__(parent)
        self.icon_name = icon_name
        self.value = max(0, min(100, val))
        self.color_start = QColor(color_start)
        self.color_end = QColor(color_end)
        self.label_override: str | None = None
        self.interactive = True
        self._hovered = False
        self._dragging = False
        self._tick_phase = 0.0
        self.wavy = False
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def setWavy(self, enabled: bool):
        self.wavy = enabled
        self.update()

    def setInteractive(self, enabled: bool):
        self.interactive = enabled
        self.setCursor(Qt.CursorShape.PointingHandCursor if enabled else Qt.CursorShape.ArrowCursor)

    def setLabelOverride(self, text: str | None):
        if self.label_override != text:
            self.label_override = text
            self.update()

    def setValue(self, val: int):
        v = max(0, min(100, val))
        if v != self.value:
            self.value = v
            self.update()

    def enterEvent(self, event):
        self._hovered = True
        self.update()

    def leaveEvent(self, event):
        self._hovered = False
        self.update()

    def wheelEvent(self, event):
        if not self.interactive:
            return
        delta = 4 if event.angleDelta().y() > 0 else -4
        new_val = max(0, min(100, self.value + delta))
        if new_val != self.value:
            self.value = new_val
            self.update()
            self.valueChanged.emit(self.value)
            self.seekRequested.emit(self.value)
        event.accept()

    def mousePressEvent(self, event):
        if self.interactive and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_val_from_mouse(event.pos().x())

    def mouseMoveEvent(self, event):
        if self.interactive and self._dragging:
            self._update_val_from_mouse(event.pos().x())

    def mouseReleaseEvent(self, event):
        if self.interactive and event.button() == Qt.MouseButton.LeftButton:
            was_dragging = self._dragging
            self._dragging = False
            self._update_val_from_mouse(event.pos().x())
            if was_dragging:
                self.seekRequested.emit(self.value)

    def _update_val_from_mouse(self, x: float):
        w = self.width()
        if w <= 0:
            return
        ratio = max(0.0, min(1.0, x / float(w)))
        new_val = int(round(ratio * 100))
        if new_val != self.value:
            self.value = new_val
            self.update()
            self.valueChanged.emit(self.value)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        r = h / 2.0

        if self.wavy:
            cy = h * 0.5
            bar_max_x = max(24.0, w - 84.0)
            progress_x = 8.0 + (bar_max_x - 8.0) * (self.value / 100.0) if self.value > 0 else 8.0
            p.setPen(QPen(QColor(255, 255, 255, 36), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(int(max(8.0, progress_x)), int(cy), int(bar_max_x), int(cy))
            if self.value > 0 and progress_x > 8.0:
                wave = QPainterPath()
                wave.moveTo(8.0, cy)
                x = 8.0
                while x <= progress_x:
                    y = cy + math.sin((x + self._tick_phase) * 0.28) * 2.4
                    wave.lineTo(x, y)
                    x += 3.0
                wgrad = QLinearGradient(0, 0, max(20.0, progress_x), 0)
                wgrad.setColorAt(0.0, self.color_start)
                wgrad.setColorAt(1.0, self.color_end)
                p.setPen(QPen(wgrad, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPath(wave)
                p.setBrush(QColor("#FFFFFF"))
                p.setPen(Qt.PenStyle.NoPen)
                p.drawEllipse(QPoint(int(progress_x), int(cy)), 4, 4)
            right_txt = self.label_override if self.label_override is not None else f"{self.value}%"
            p.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
            p.setPen(QColor(248, 250, 252, 220))
            p.drawText(QRectF(0, 0, w - 6, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, right_txt)
            return

        track = QPainterPath()
        track.addRoundedRect(QRectF(0, 0, w, h), r, r)
        p.fillPath(track, QColor(255, 255, 255, 16))
        p.setPen(QPen(QColor(255, 255, 255, 38 if self._hovered else 20), 1.0))
        p.drawPath(track)

        if self.value > 0:
            fill_w = max(h, w * (self.value / 100.0))
            fill = QPainterPath()
            fill.addRoundedRect(QRectF(0, 0, fill_w, h), r, r)
            grad = QLinearGradient(0, 0, fill_w, 0)
            grad.setColorAt(0.0, self.color_start)
            grad.setColorAt(1.0, self.color_end)
            p.fillPath(fill, grad)

            sheen = QPainterPath()
            sheen.addRoundedRect(QRectF(1, 1, fill_w - 2, h * 0.44), r, r)
            sg = QLinearGradient(0, 1, 0, h * 0.44)
            sg.setColorAt(0.0, QColor(255, 255, 255, 58))
            sg.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillPath(sheen, sg)

            if h >= 26:
                tw, th = 8.0, h - 10.0
                tx = max(5.0, fill_w - tw - 6.0)
                tp = QPainterPath()
                tp.addRoundedRect(QRectF(tx, 5.0, tw, th), 4.0, 4.0)
                p.fillPath(tp, QColor(255, 255, 255, 235))

        icon_sz = 12 if h < 26 else 14
        pix = svg_pixmap(self.icon_name, "#F8FAFC", icon_sz)
        p.drawPixmap(10, int((h - icon_sz) / 2), pix)

        right_txt = self.label_override if self.label_override is not None else f"{self.value}%"
        p.setFont(QFont("Segoe UI", 8 if (self.label_override or h < 26) else 9, QFont.Weight.Bold))
        p.setPen(QColor(248, 250, 252, 235))
        p.drawText(QRectF(32, 0, w - 42, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, right_txt)


class WaveformVisualizer(QWidget):
    """5-bar animated equalizer that sleeps at 0% CPU when paused."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(28, 18)
        self.is_playing = False
        self.bar_heights = [3.0] * 5
        self.target_heights = [3.0] * 5
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._animate_step)

    def set_playing(self, playing: bool):
        if self.is_playing == playing:
            return
        self.is_playing = playing
        if playing:
            if not self.timer.isActive():
                self.timer.start(50)
        else:
            self.bar_heights = [3.0] * 5
            self.update()
            if self.timer.isActive():
                self.timer.stop()

    def _animate_step(self):
        if self.is_playing:
            for i in range(5):
                if abs(self.bar_heights[i] - self.target_heights[i]) < 1.0:
                    self.target_heights[i] = random.uniform(3.5, 16.0)
                self.bar_heights[i] += (self.target_heights[i] - self.bar_heights[i]) * 0.35
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = [
            QColor("#38bdf8"), QColor("#818cf8"), QColor("#c084fc"),
            QColor("#f472b6"), QColor("#34d399"),
        ]
        for i in range(5):
            bh = max(3.0, min(16.0, self.bar_heights[i]))
            bx = 1.5 + i * 5.2
            by = (self.height() - bh) / 2.0
            path = QPainterPath()
            path.addRoundedRect(QRectF(bx, by, 2.8, bh), 1.4, 1.4)
            p.fillPath(path, colors[i])


class IdleEyesWidget(QWidget):
    """Minimalist animated TwoCode-style eyes for compact idle notch mode."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(26, 14)
        self._blink = 1.0
        self._look_x = 0.0
        self._step = 0
        self._timer = QTimer(self)
        self._timer.setInterval(90)
        self._timer.timeout.connect(self._tick)

    def set_active(self, enabled: bool):
        if enabled:
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _tick(self):
        self._step = (self._step + 1) % 44
        if self._step == 38:
            self._blink = 0.18
        elif self._step == 39:
            self._blink = 1.0
        elif self._step == 14:
            self._look_x = 1.5
        elif self._step == 26:
            self._look_x = -1.5
        elif self._step in (0, 32):
            self._look_x = 0.0
        else:
            return
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        eh = max(2.0, 9.0 * self._blink)
        ew = 6.0
        cy = self.height() / 2.0
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("#E2E8F0"))
        for cx in (7.0, 19.0):
            p.drawRoundedRect(QRectF(cx - ew / 2.0 + self._look_x, cy - eh / 2.0, ew, eh), 3.0, 3.0)


class FocusRingWidget(QWidget):
    """Circular QPainter progress ring displaying countdown mm:ss."""

    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(64, 64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._ratio = 1.0
        self._time_txt = "25:00"
        self._running = False

    def update_ring(self, secs: int, total_secs: int, running: bool):
        self._running = running
        self._ratio = max(0.0, min(1.0, secs / float(max(1, total_secs))))
        m, s = divmod(max(0, secs), 60)
        self._time_txt = f"{m:02d}:{s:02d}"
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(5, 5, self.width() - 10, self.height() - 10)

        p.setPen(QPen(QColor(255, 255, 255, 22), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawArc(rect, 0, 360 * 16)

        color = QColor("#F472B6") if self._running else QColor("#8B5CF6")
        p.setPen(QPen(color, 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        span = int(-round(360 * 16 * self._ratio))
        p.drawArc(rect, 90 * 16, span)

        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.setPen(QColor("#F8FAFC"))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, self._time_txt)


class ActionTile(QPushButton):
    """Monochrome SVG quick-setting tile with status indicator dot and elided subtitle."""

    rightClicked = pyqtSignal()

    def __init__(self, icon_name: str, title: str, subtitle: str, active: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("ActionTile")
        self.setFixedHeight(46)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._icon_name = icon_name
        self._full_subtitle = subtitle

        layout = QHBoxLayout(self)
        layout.setContentsMargins(9, 4, 9, 4)
        layout.setSpacing(7)

        self.icon_lbl = QLabel()
        self.icon_lbl.setFixedSize(20, 20)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.icon_lbl)

        txt_box = QVBoxLayout()
        txt_box.setContentsMargins(0, 0, 0, 0)
        txt_box.setSpacing(1)
        txt_box.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)
        self.title_lbl = QLabel(title)
        self.title_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet("color: #F8FAFC;")
        top_row.addWidget(self.title_lbl)

        self.dot_lbl = QLabel("●")
        self.dot_lbl.setFont(QFont("Segoe UI", 6))
        top_row.addWidget(self.dot_lbl)
        top_row.addStretch(1)
        txt_box.addLayout(top_row)

        self.sub_lbl = QLabel(subtitle)
        self.sub_lbl.setFont(QFont("Segoe UI", 8))
        txt_box.addWidget(self.sub_lbl)

        layout.addLayout(txt_box, 1)
        self.set_state(subtitle, active=active)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.RightButton:
            self.rightClicked.emit()
            return
        super().mousePressEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._apply_elided_subtitle()

    def _apply_elided_subtitle(self):
        fm = QFontMetrics(self.sub_lbl.font())
        avail = max(60, self.sub_lbl.width() - 2)
        self.sub_lbl.setText(fm.elidedText(self._full_subtitle, Qt.TextElideMode.ElideRight, avail))

    def set_icon_name(self, name: str):
        self._icon_name = name

    def set_state(self, subtitle: str, active: bool = False, color: str | None = None,
                  accent_rgba: str = "rgba(52, 211, 153, 0.42)", bg_rgba: str = "rgba(16, 185, 129, 0.14)"):
        self._full_subtitle = subtitle
        self.setToolTip(f"{self.title_lbl.text()}: {subtitle}")
        self._apply_elided_subtitle()
        sub_color = color or ("#34D399" if active else "#94A3B8")
        icon_color = sub_color if active else "#CBD5E1"
        self.icon_lbl.setPixmap(svg_pixmap(self._icon_name, icon_color, 15))
        self.sub_lbl.setStyleSheet(f"color: {sub_color};")
        self.dot_lbl.setStyleSheet(f"color: {sub_color};" if (active or color) else "color: #475569;")
        self.setStyleSheet(tile_stylesheet(accent_rgba=accent_rgba, bg_rgba=bg_rgba, active=active))


class VitalGauge(QWidget):
    """Clean telemetry row with label, value, and rounded gradient bar."""

    def __init__(self, name: str, init_text: str, pct: int, color_start: str, color_end: str, parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(2)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        self.name_lbl = QLabel(name)
        self.name_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.name_lbl.setStyleSheet("color: #94A3B8;")
        top.addWidget(self.name_lbl)
        top.addStretch(1)

        self.val_lbl = QLabel(init_text)
        self.val_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.val_lbl.setStyleSheet("color: #F8FAFC;")
        top.addWidget(self.val_lbl)
        box.addLayout(top)

        self.bar = QProgressBar()
        self.bar.setFixedHeight(5)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.bar.setValue(pct)
        self.bar.setStyleSheet(f"""
            QProgressBar {{
                background: rgba(255, 255, 255, 0.08);
                border: none;
                border-radius: 2px;
            }}
            QProgressBar::chunk {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {color_start}, stop:1 {color_end});
                border-radius: 2px;
            }}
        """)
        box.addWidget(self.bar)

    def update_metric(self, text: str, pct: int, name: str | None = None):
        if name is not None:
            self.name_lbl.setText(name)
        self.val_lbl.setText(text)
        self.bar.setValue(max(0, min(100, pct)))


class DockBar(QFrame):
    """Bottom dock pill where the active tab expands into Icon + Short Label."""

    tab_selected = pyqtSignal(int)

    def __init__(self, tabs: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setObjectName("SubCard")
        self.setFixedHeight(34)
        self._tabs = tabs
        self._buttons: list[QPushButton] = []

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 3, 6, 3)
        lay.setSpacing(4)

        for idx, (icon_name, label) in enumerate(tabs):
            btn = QPushButton()
            btn.setObjectName("DockBtn")
            btn.setFixedHeight(26)
            btn.setToolTip(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIconSize(QSize(14, 14))
            btn.clicked.connect(lambda _c=False, i=idx: self.set_active(i, emit=True))
            lay.addWidget(btn)
            self._buttons.append(btn)

        self._lay = lay
        self.set_active(0, emit=False)

    def set_active(self, index: int, emit: bool = False):
        fm = QFontMetrics(self._buttons[0].font()) if self._buttons else None
        for i, btn in enumerate(self._buttons):
            active = (i == index)
            icon_name, label = self._tabs[i]
            btn.setIcon(svg_icon(icon_name, "#F8FAFC" if active else "#94A3B8", 14))
            btn.setText(f" {label}" if active else "")
            if active and fm is not None:
                btn.setFixedWidth(max(78, fm.horizontalAdvance(label) + 46))
            else:
                btn.setFixedWidth(34)
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        self._lay.invalidate()
        self.adjustSize()
        if emit:
            self.tab_selected.emit(index)


class WallpaperCard(QWidget):
    """Fixed 178x92px cover-cropped thumbnail card with active glow and hover delete button."""

    activated = pyqtSignal(str)
    removed = pyqtSignal(str)

    def __init__(self, vpath: str, tpath: str, name: str, active: bool, parent=None):
        super().__init__(parent)
        self.vpath = vpath
        self.name = name
        self.active = active
        self._hovered = False
        self._pix = QPixmap(tpath) if (tpath and os.path.exists(tpath)) else QPixmap()
        self.setFixedSize(178, 92)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self.del_btn = QPushButton(self)
        self.del_btn.setFixedSize(20, 20)
        self.del_btn.move(self.width() - 25, 5)
        self.del_btn.setIcon(svg_icon("trash", "#F8FAFC", 11))
        self.del_btn.setStyleSheet(
            "QPushButton { background: rgba(10,10,14,0.82); border: 1px solid rgba(255,255,255,0.2); border-radius: 6px; }"
            "QPushButton:hover { background: rgba(239,68,68,0.75); }"
        )
        self.del_btn.setVisible(False)
        self.del_btn.clicked.connect(lambda: self.removed.emit(self.vpath))

    def enterEvent(self, event):
        self._hovered = True
        self.del_btn.setVisible(True)
        self.update()

    def leaveEvent(self, event):
        self._hovered = False
        self.del_btn.setVisible(False)
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.activated.emit(self.vpath)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = 10.0
        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        clip = QPainterPath()
        clip.addRoundedRect(rect, r, r)
        p.setClipPath(clip)

        if not self._pix.isNull():
            scaled = self._pix.scaled(self.size(), Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
            ox = (scaled.width() - self.width()) // 2
            oy = (scaled.height() - self.height()) // 2
            p.drawPixmap(-ox, -oy, scaled)
        else:
            p.fillPath(clip, QColor(20, 22, 30))
            p.drawPixmap((self.width() - 22) // 2, (self.height() - 30) // 2, svg_pixmap("image", "#64748B", 22))

        scrim = QLinearGradient(0, self.height() * 0.45, 0, self.height())
        scrim.setColorAt(0.0, QColor(0, 0, 0, 0))
        scrim.setColorAt(1.0, QColor(5, 5, 7, 225))
        p.fillRect(QRectF(0, self.height() * 0.45, self.width(), self.height() * 0.55), scrim)

        p.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold if self.active else QFont.Weight.DemiBold))
        p.setPen(QColor("#F8FAFC"))
        fm = QFontMetrics(p.font())
        label = fm.elidedText(self.name, Qt.TextElideMode.ElideRight, self.width() - 14)
        p.drawText(QRectF(7, self.height() - 22, self.width() - 14, 18), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, label)

        p.setClipping(False)
        if self.active:
            p.setPen(QPen(QColor("#A78BFA"), 2.0))
        elif self._hovered:
            p.setPen(QPen(QColor(255, 255, 255, 95), 1.2))
        else:
            p.setPen(QPen(QColor(255, 255, 255, 28), 1.0))
        p.drawRoundedRect(rect, r, r)


class DropChipWidget(QFrame):
    """Draggable file chip on the Notch Drop Shelf supporting QDrag out to other apps."""

    removed = pyqtSignal(str)
    _icon_provider = None

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self.path = path
        self._drag_start: QPoint | None = None
        self.setObjectName("DropChip")
        self.setFixedHeight(40)
        self.setMinimumWidth(140)
        self.setCursor(Qt.CursorShape.OpenHandCursor)
        self.setStyleSheet(
            "QFrame#DropChip { background: rgba(255,255,255,0.05); border: 1px solid rgba(255,255,255,0.09); border-radius: 10px; }"
            "QFrame#DropChip:hover { background: rgba(139,92,246,0.16); border-color: rgba(167,139,250,0.45); }"
            "QFrame#DropChip QLabel { background: transparent; border: none; }"
        )

        lay = QHBoxLayout(self)
        lay.setContentsMargins(7, 4, 6, 4)
        lay.setSpacing(6)

        thumb = QLabel()
        thumb.setFixedSize(26, 26)
        thumb.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ext = os.path.splitext(path)[1].lower()
        if ext in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
            pix = QPixmap(path)
            if not pix.isNull():
                thumb.setPixmap(pix.scaled(26, 26, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
        if thumb.pixmap().isNull():
            if DropChipWidget._icon_provider is None:
                DropChipWidget._icon_provider = QFileIconProvider()
            from PyQt6.QtCore import QFileInfo
            icon = DropChipWidget._icon_provider.icon(QFileInfo(path))
            thumb.setPixmap(icon.pixmap(22, 22) if not icon.isNull() else svg_pixmap("file", "#CBD5E1", 18))
        lay.addWidget(thumb)

        name = os.path.basename(path)
        nl = QLabel()
        nl.setFont(QFont("Segoe UI", 8, QFont.Weight.DemiBold))
        nl.setStyleSheet("color: #F8FAFC;")
        fm = QFontMetrics(nl.font())
        nl.setText(fm.elidedText(name, Qt.TextElideMode.ElideMiddle, 108))
        nl.setToolTip(path)
        lay.addWidget(nl, 1)

        rem = QPushButton()
        rem.setFixedSize(16, 16)
        rem.setIcon(svg_icon("close", "#94A3B8", 10))
        rem.setCursor(Qt.CursorShape.PointingHandCursor)
        rem.setStyleSheet("QPushButton { background: transparent; border: none; } QPushButton:hover { background: rgba(239,68,68,0.3); border-radius: 4px; }")
        rem.clicked.connect(lambda: self.removed.emit(self.path))
        lay.addWidget(rem)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start = event.pos()

    def mouseMoveEvent(self, event):
        if self._drag_start is not None and (event.pos() - self._drag_start).manhattanLength() >= 6:
            drag = QDrag(self)
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(self.path)])
            drag.setMimeData(mime)
            drag.exec(Qt.DropAction.CopyAction | Qt.DropAction.MoveAction)
            self._drag_start = None


class EyedropperOverlay(QWidget):
    """Fullscreen magnified crosshair loupe for picking #RRGGBB colors from the primary display."""

    color_picked = pyqtSignal(str)
    cancelled = pyqtSignal()

    def __init__(self, screen_pix: QPixmap, screen_geo: QRect, parent=None):
        super().__init__(parent)
        self._pix = screen_pix
        self._img = screen_pix.toImage()
        self._dpr = screen_pix.devicePixelRatio() or 1.0
        self._cursor = QPoint(screen_geo.width() // 2, screen_geo.height() // 2)
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setGeometry(screen_geo)

    def _color_at(self, pt: QPoint) -> QColor:
        ix = max(0, min(self._img.width() - 1, int(pt.x() * self._dpr)))
        iy = max(0, min(self._img.height() - 1, int(pt.y() * self._dpr)))
        return self._img.pixelColor(ix, iy)

    def mouseMoveEvent(self, event):
        self._cursor = event.pos()
        self.update()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            col = self._color_at(event.pos())
            self.color_picked.emit(col.name().upper())
            self.close()
            self.deleteLater()
        else:
            self.cancelled.emit()
            self.close()
            self.deleteLater()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.cancelled.emit()
            self.close()
            self.deleteLater()

    def paintEvent(self, event):
        p = QPainter(self)
        p.drawPixmap(0, 0, self._pix)

        pt = self._cursor
        col = self._color_at(pt)
        loupe_r = 46
        cx = pt.x() + 70 if pt.x() + 130 < self.width() else pt.x() - 70
        cy = pt.y() + 70 if pt.y() + 130 < self.height() else pt.y() - 70

        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        clip = QPainterPath()
        clip.addEllipse(QPoint(cx, cy), loupe_r, loupe_r)
        p.save()
        p.setClipPath(clip)
        src_half = 8
        ix = int(pt.x() * self._dpr)
        iy = int(pt.y() * self._dpr)
        src = QRect(ix - src_half, iy - src_half, src_half * 2, src_half * 2)
        dst = QRect(cx - loupe_r, cy - loupe_r, loupe_r * 2, loupe_r * 2)
        p.drawImage(dst, self._img, src)
        p.restore()

        p.setPen(QPen(QColor("#FFFFFF"), 2.0))
        p.drawEllipse(QPoint(cx, cy), loupe_r, loupe_r)
        p.setPen(QPen(QColor("#050507"), 1.0))
        p.drawRect(cx - 3, cy - 3, 6, 6)

        pill = QRectF(cx - 42, cy + loupe_r + 6, 84, 22)
        p.setPen(QPen(QColor(255, 255, 255, 70), 1.0))
        p.setBrush(QColor(5, 5, 7, 235))
        p.drawRoundedRect(pill, 11, 11)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(cx - 36, cy + loupe_r + 11, 12, 12), 3, 3)
        p.setFont(QFont("Consolas", 8, QFont.Weight.Bold))
        p.setPen(QColor("#F8FAFC"))
        p.drawText(QRectF(cx - 20, cy + loupe_r + 6, 58, 22), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, col.name().upper())


class TopNavStrip(QWidget):
    """Slim NotchPixel-style icon strip centered along the top edge of the expanded notch."""

    tab_selected = pyqtSignal(int)
    settings_clicked = pyqtSignal()
    pin_clicked = pyqtSignal()

    def __init__(self, tabs: list[tuple[str, str]], parent=None):
        super().__init__(parent)
        self.setFixedHeight(26)
        self._tabs = tabs
        self._buttons: list[QPushButton] = []

        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 0, 6, 0)
        lay.setSpacing(4)

        self.status_badge = QLabel("●")
        self.status_badge.setFont(QFont("Segoe UI", 8))
        self.status_badge.setStyleSheet("color: #34D399;")
        self.status_badge.setToolTip("Origin Island Live")
        lay.addWidget(self.status_badge)

        lay.addStretch(1)

        for idx, (icon_name, tip) in enumerate(tabs):
            btn = QPushButton()
            btn.setObjectName("TopNavBtn")
            btn.setFixedSize(26, 22)
            btn.setToolTip(tip)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setIconSize(QSize(13, 13))
            btn.clicked.connect(lambda _c=False, i=idx: self.set_active(i, emit=True))
            lay.addWidget(btn)
            self._buttons.append(btn)

        lay.addStretch(1)

        self.btn_settings = QPushButton()
        self.btn_settings.setObjectName("TopNavBtn")
        self.btn_settings.setFixedSize(28, 22)
        self.btn_settings.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_settings.setToolTip("Open Settings")
        self.btn_settings.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_settings.setIcon(svg_icon("settings", "#94A3B8", 13))
        self.btn_settings.clicked.connect(self.settings_clicked)
        lay.addWidget(self.btn_settings)

        self.btn_pin = QPushButton()
        self.btn_pin.setObjectName("TopNavBtn")
        self.btn_pin.setFixedSize(26, 22)
        self.btn_pin.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_pin.setToolTip("Pin / Unpin")
        self.btn_pin.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_pin.setIcon(svg_icon("pin", "#94A3B8", 12))
        self.btn_pin.clicked.connect(self.pin_clicked)
        lay.addWidget(self.btn_pin)

        self.set_active(0, emit=False)

    def set_active(self, index: int, emit: bool = False):
        for i, btn in enumerate(self._buttons):
            active = (i == index)
            icon_name, _tip = self._tabs[i]
            btn.setIcon(svg_icon(icon_name, "#F8FAFC" if active else "#94A3B8", 13))
            btn.setProperty("active", "true" if active else "false")
            btn.style().unpolish(btn)
            btn.style().polish(btn)
        if emit:
            self.tab_selected.emit(index)

    def set_pinned(self, pinned: bool):
        self.btn_pin.setIcon(svg_icon("pin", "#38BDF8" if pinned else "#94A3B8", 12))
        self.btn_pin.setProperty("active", "true" if pinned else "false")
        self.btn_pin.style().unpolish(self.btn_pin)
        self.btn_pin.style().polish(self.btn_pin)


class CalendarBentoCard(QFrame):
    """NotchPixel-style compact month calendar tile showing day, month, week number & highlighted date."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BentoTile")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(6)
        self.day_lbl = QLabel("06")
        self.day_lbl.setFont(QFont("Segoe UI", 16, QFont.Weight.Bold))
        self.day_lbl.setStyleSheet("color: #F8FAFC;")
        top.addWidget(self.day_lbl)

        meta = QVBoxLayout()
        meta.setSpacing(0)
        self.month_lbl = QLabel("DEC")
        self.month_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.month_lbl.setStyleSheet("color: #CBD5E1;")
        meta.addWidget(self.month_lbl)
        self.week_lbl = QLabel("Week 49")
        self.week_lbl.setFont(QFont("Segoe UI", 7))
        self.week_lbl.setStyleSheet("color: #64748B;")
        meta.addWidget(self.week_lbl)
        top.addLayout(meta)
        top.addStretch(1)
        lay.addLayout(top)

        self.grid = QGridLayout()
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(4)
        self.grid.setVerticalSpacing(1)
        lay.addLayout(self.grid)
        self._last_day = -1
        self.refresh()

    def refresh(self):
        now = datetime.now()
        if now.day == self._last_day:
            return
        self._last_day = now.day
        self.day_lbl.setText(f"{now.day:02d}")
        self.month_lbl.setText(now.strftime("%b").upper())
        self.week_lbl.setText(f"Week {now.isocalendar().week}")

        while self.grid.count():
            it = self.grid.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
                it.widget().deleteLater()

        for col, wd in enumerate(("M", "T", "W", "T", "F", "S", "S")):
            hl = QLabel(wd)
            hl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            hl.setFont(QFont("Segoe UI", 6, QFont.Weight.Bold))
            hl.setStyleSheet("color: #64748B;")
            self.grid.addWidget(hl, 0, col)

        cal = calendar.monthcalendar(now.year, now.month)
        # Show up to 5 compact rows around current week
        for r_idx, week in enumerate(cal[:5], start=1):
            for c_idx, day in enumerate(week):
                txt = str(day) if day > 0 else ""
                dl = QLabel(txt)
                dl.setFixedSize(16, 13)
                dl.setAlignment(Qt.AlignmentFlag.AlignCenter)
                dl.setFont(QFont("Segoe UI", 7, QFont.Weight.Bold if day == now.day else QFont.Weight.Normal))
                if day == now.day:
                    dl.setStyleSheet("color: #050507; background: #F8FAFC; border-radius: 6px;")
                else:
                    dl.setStyleSheet("color: #CBD5E1;" if day > 0 else "color: transparent;")
                self.grid.addWidget(dl, r_idx, c_idx)


class DraggableBentoCard(QFrame):
    """Clickable/draggable Bento tile that emits detach_requested(global_pos) when pulled onto the desktop."""

    clicked = pyqtSignal()
    detach_requested = pyqtSignal(QPoint)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("BentoTile")
        self._press_pos: QPoint | None = None
        self._detached_emitted = False

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press_pos = event.globalPosition().toPoint()
            self._detached_emitted = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        if self._press_pos is not None and not self._detached_emitted:
            gp = event.globalPosition().toPoint()
            if (gp - self._press_pos).manhattanLength() >= 48 and not self.rect().contains(self.mapFromGlobal(gp)):
                self._detached_emitted = True
                self.detach_requested.emit(gp)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and not self._detached_emitted and self._press_pos is not None:
            gp = event.globalPosition().toPoint()
            if (gp - self._press_pos).manhattanLength() < 10:
                self.clicked.emit()
        self._press_pos = None
        self._detached_emitted = False
        super().mouseReleaseEvent(event)

