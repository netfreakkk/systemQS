"""Custom hardware-accelerated PyQt6 widgets for Origin Island."""

import random
from PyQt6.QtWidgets import (
    QWidget, QPushButton, QHBoxLayout, QVBoxLayout, QLabel, QProgressBar
)
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QRectF
from PyQt6.QtGui import (
    QPainter, QColor, QLinearGradient, QPen, QFont, QPainterPath, QFontMetrics
)

from .theme import tile_stylesheet


class ThickLiquidSlider(QWidget):
    """Apple / OriginOS thick pill capsule slider with drag, click, and wheel support."""

    valueChanged = pyqtSignal(int)
    seekRequested = pyqtSignal(int)

    def __init__(self, icon="🔊", val=50, color_start="#06b6d4", color_end="#3b82f6", height=34, parent=None):
        super().__init__(parent)
        self.icon_str = icon
        self.value = max(0, min(100, val))
        self.color_start = QColor(color_start)
        self.color_end = QColor(color_end)
        self.label_override: str | None = None
        self.interactive = True
        self._hovered = False
        self._dragging = False
        self.setFixedHeight(height)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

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
        if not self.interactive:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self._dragging = True
            self._update_val_from_mouse(event.pos().x())

    def mouseMoveEvent(self, event):
        if self.interactive and self._dragging:
            self._update_val_from_mouse(event.pos().x())

    def mouseReleaseEvent(self, event):
        if not self.interactive:
            return
        if event.button() == Qt.MouseButton.LeftButton:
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

        w = float(self.width())
        h = float(self.height())
        r = h / 2.0

        track_path = QPainterPath()
        track_path.addRoundedRect(QRectF(0, 0, w, h), r, r)
        p.fillPath(track_path, QColor(18, 24, 42, 220))

        rim_alpha = 45 if self._hovered else 24
        p.setPen(QPen(QColor(255, 255, 255, rim_alpha), 1.0))
        p.drawPath(track_path)

        if self.value > 0:
            fill_w = max(h, w * (self.value / 100.0))
            fill_path = QPainterPath()
            fill_path.addRoundedRect(QRectF(0, 0, fill_w, h), r, r)

            grad = QLinearGradient(0, 0, fill_w, 0)
            grad.setColorAt(0.0, self.color_start)
            grad.setColorAt(1.0, self.color_end)
            p.fillPath(fill_path, grad)

            sheen_path = QPainterPath()
            sheen_path.addRoundedRect(QRectF(1, 1, fill_w - 2, h * 0.45), r, r)
            sheen_grad = QLinearGradient(0, 1, 0, h * 0.45)
            sheen_grad.setColorAt(0.0, QColor(255, 255, 255, 72))
            sheen_grad.setColorAt(1.0, QColor(255, 255, 255, 0))
            p.fillPath(sheen_path, sheen_grad)

            if h >= 28:
                thumb_w = 10.0
                thumb_h = h - 10.0
                thumb_x = max(5.0, fill_w - thumb_w - 6.0)
                thumb_path = QPainterPath()
                thumb_path.addRoundedRect(QRectF(thumb_x, 5.0, thumb_w, thumb_h), 5.0, 5.0)
                p.fillPath(thumb_path, QColor(255, 255, 255, 240))

        icon_sz = 10 if h < 28 else 11
        p.setFont(QFont("Segoe UI Emoji", icon_sz))
        p.setPen(QColor(255, 255, 255, 235))
        p.drawText(QRectF(11, 0, 24, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.icon_str)

        right_txt = self.label_override if self.label_override is not None else f"{self.value}%"
        font_sz = 8 if (self.label_override or h < 28) else 10
        p.setFont(QFont("Segoe UI", font_sz, QFont.Weight.Bold))
        p.setPen(QColor(255, 255, 255, 242))
        p.drawText(QRectF(36, 0, w - 46, h), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, right_txt)


class WaveformVisualizer(QWidget):
    """5-bar animated audio equalizer that sleeps at 0% CPU when paused."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(36, 22)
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
                    self.target_heights[i] = random.uniform(4.0, 20.0)
                self.bar_heights[i] += (self.target_heights[i] - self.bar_heights[i]) * 0.35
            self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        colors = [
            QColor("#38bdf8"),
            QColor("#818cf8"),
            QColor("#c084fc"),
            QColor("#f472b6"),
            QColor("#34d399"),
        ]
        for i in range(5):
            bh = max(3.0, min(20.0, self.bar_heights[i]))
            bx = 2.0 + i * 6.5
            by = (self.height() - bh) / 2.0
            path = QPainterPath()
            path.addRoundedRect(QRectF(bx, by, 3.5, bh), 1.75, 1.75)
            p.fillPath(path, colors[i])


class ActionTile(QPushButton):
    """Clean, border-bleed-free quick setting tile with icon badge, status dot, and elided subtitle."""

    rightClicked = pyqtSignal()

    def __init__(self, icon: str, title: str, subtitle: str, active: bool = False, parent=None):
        super().__init__(parent)
        self.setObjectName("ActionTile")
        self.setFixedHeight(52)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._full_subtitle = subtitle

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(8)

        self.icon_lbl = QLabel(icon)
        self.icon_lbl.setFixedSize(26, 26)
        self.icon_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.icon_lbl.setFont(QFont("Segoe UI Emoji", 13))
        layout.addWidget(self.icon_lbl)

        txt_box = QVBoxLayout()
        txt_box.setContentsMargins(0, 0, 0, 0)
        txt_box.setSpacing(1)
        txt_box.setAlignment(Qt.AlignmentFlag.AlignVCenter)

        top_row = QHBoxLayout()
        top_row.setContentsMargins(0, 0, 0, 0)
        top_row.setSpacing(4)

        self.title_lbl = QLabel(title)
        self.title_lbl.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        self.title_lbl.setStyleSheet("color: #f8fafc;")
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
        avail = max(72, self.sub_lbl.width() - 2)
        self.sub_lbl.setText(fm.elidedText(self._full_subtitle, Qt.TextElideMode.ElideRight, avail))

    def set_state(self, subtitle: str, active: bool = False, color: str | None = None,
                  accent_rgba: str = "rgba(52, 211, 153, 0.42)", bg_rgba: str = "rgba(16, 185, 129, 0.14)"):
        self._full_subtitle = subtitle
        self.setToolTip(f"{self.title_lbl.text()}: {subtitle}")
        self._apply_elided_subtitle()
        sub_color = color or ("#34d399" if active else "#94a3b8")
        self.sub_lbl.setStyleSheet(f"color: {sub_color};")
        self.dot_lbl.setStyleSheet(f"color: {sub_color};" if (active or color) else "color: #475569;")
        self.setStyleSheet(tile_stylesheet(accent_rgba=accent_rgba, bg_rgba=bg_rgba, active=active))


class VitalGauge(QWidget):
    """Telemetry metric row with clean text header and rounded gradient bar."""

    def __init__(self, name: str, init_text: str, pct: int, color_start: str, color_end: str, parent=None):
        super().__init__(parent)
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(3)

        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        lbl = QLabel(name)
        lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #94a3b8;")
        top.addWidget(lbl)
        top.addStretch(1)

        self.val_lbl = QLabel(init_text)
        self.val_lbl.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        self.val_lbl.setStyleSheet("color: #f1f5f9;")
        top.addWidget(self.val_lbl)
        box.addLayout(top)

        self.bar = QProgressBar()
        self.bar.setFixedHeight(6)
        self.bar.setTextVisible(False)
        self.bar.setRange(0, 100)
        self.bar.setValue(pct)
        self.bar.setStyleSheet(f"""
            QProgressBar {{
                background: rgba(255, 255, 255, 0.08);
                border: none;
                border-radius: 3px;
            }}
            QProgressBar::chunk {{
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 {color_start}, stop:1 {color_end});
                border-radius: 3px;
            }}
        """)
        box.addWidget(self.bar)

    def update_metric(self, text: str, pct: int):
        self.val_lbl.setText(text)
        self.bar.setValue(max(0, min(100, pct)))
