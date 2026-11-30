"""Compact vector Artificial Horizon / Attitude Indicator HUD widget."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter, QPaintEvent, QPen, QPolygonF
from PySide6.QtWidgets import QVBoxLayout, QWidget

from mavlink_display.mavlink.store import ChannelSpec, TelemetryStore
from mavlink_display.widgets.base import BaseTelemetryWidget


class _HorizonCanvas(QWidget):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(160, 140)
        self.roll_deg: float = 0.0
        self.pitch_deg: float = 0.0
        self.heading_deg: float = 0.0
        self.has_data: bool = False

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = float(self.width()), float(self.height())
        cx, cy = w / 2.0, h / 2.0
        radius = min(w, h) * 0.48

        # Clip to rounded viewport
        p.setClipRect(QRectF(2, 2, w - 4, h - 4))

        # Rotating & pitching sky/ground background
        p.save()
        p.translate(cx, cy)
        p.rotate(-self.roll_deg)

        px_per_deg = max(2.0, radius / 35.0)
        pitch_offset = max(-radius * 1.5, min(radius * 1.5, self.pitch_deg * px_per_deg))
        p.translate(0.0, pitch_offset)

        big = max(w, h) * 2.5
        # Sky
        p.fillRect(QRectF(-big, -big, big * 2, big), QColor("#0C4A6E"))
        # Ground
        p.fillRect(QRectF(-big, 0.0, big * 2, big), QColor("#422006"))
        # Horizon line
        p.setPen(QPen(QColor("#F8FAFC"), 2.0))
        p.drawLine(QPointF(-big, 0.0), QPointF(big, 0.0))

        # Pitch ladder (-30 to +30 deg)
        p.setPen(QPen(QColor("#E2E8F0"), 1.3))
        font = QFont("Consolas", 8)
        p.setFont(font)
        for deg in (-30, -20, -10, 10, 20, 30):
            y = -deg * px_per_deg
            half_len = 26.0 if deg % 20 == 0 else 16.0
            p.drawLine(QPointF(-half_len, y), QPointF(half_len, y))
            p.drawText(QPointF(half_len + 4, y + 3), f"{deg:+d}")

        p.restore()

        # Fixed aircraft reticle in center
        p.setPen(QPen(QColor("#FACC15"), 2.4))
        p.drawLine(QPointF(cx - 32, cy), QPointF(cx - 10, cy))
        p.drawLine(QPointF(cx + 10, cy), QPointF(cx + 32, cy))
        p.drawLine(QPointF(cx - 10, cy), QPointF(cx - 10, cy + 6))
        p.drawLine(QPointF(cx + 10, cy), QPointF(cx + 10, cy + 6))
        p.drawEllipse(QPointF(cx, cy), 2.5, 2.5)

        # Roll bank pointer at top
        p.save()
        p.translate(cx, cy)
        p.setPen(QPen(QColor("#CBD5E1"), 1.2))
        arc_r = radius * 0.86
        for ang in (-45, -30, -20, -10, 0, 10, 20, 30, 45):
            rad = math.radians(ang - 90)
            inner = arc_r - (8 if ang % 30 == 0 else 5)
            p.drawLine(
                QPointF(math.cos(rad) * inner, math.sin(rad) * inner),
                QPointF(math.cos(rad) * arc_r, math.sin(rad) * arc_r),
            )
        p.rotate(-self.roll_deg)
        tri = QPolygonF(
            [
                QPointF(0, -arc_r + 1),
                QPointF(-5, -arc_r + 10),
                QPointF(5, -arc_r + 10),
            ]
        )
        p.setBrush(QColor("#38BDF8"))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawPolygon(tri)
        p.restore()

        # Top-left Heading pill (clear of top roll bank arc)
        hdg_rect = QRectF(8, 6, 74, 20)
        p.setBrush(QColor(15, 23, 42, 210))
        p.setPen(QPen(QColor("#334155"), 1.0))
        p.drawRoundedRect(hdg_rect, 4, 4)
        p.setPen(QColor("#38BDF8"))
        f_bold = QFont("Consolas", 8.5)
        f_bold.setBold(True)
        p.setFont(f_bold)
        hdg_str = f"HDG {int(round(self.heading_deg)) % 360:03d}°" if self.has_data else "HDG ---"
        p.drawText(hdg_rect, Qt.AlignmentFlag.AlignCenter, hdg_str)

        # Bottom Roll & Pitch readout pills
        f_small = QFont("Consolas", 8.5)
        f_small.setBold(True)
        p.setFont(f_small)
        roll_rect = QRectF(8, h - 24, 78, 18)
        pitch_rect = QRectF(w - 86, h - 24, 78, 18)
        p.setBrush(QColor(15, 23, 42, 205))
        p.setPen(QPen(QColor("#334155"), 1.0))
        p.drawRoundedRect(roll_rect, 4, 4)
        p.drawRoundedRect(pitch_rect, 4, 4)
        p.setPen(QColor("#F8FAFC"))
        p.drawText(roll_rect, Qt.AlignmentFlag.AlignCenter, f"R {self.roll_deg:+.1f}°" if self.has_data else "R ---")
        p.drawText(pitch_rect, Qt.AlignmentFlag.AlignCenter, f"P {self.pitch_deg:+.1f}°" if self.has_data else "P ---")

        # Outer border
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor("#1E293B"), 1.5))
        p.drawRoundedRect(QRectF(2, 2, w - 4, h - 4), 6, 6)
        p.end()


class AttitudeIndicatorWidget(BaseTelemetryWidget):
    """Artificial horizon driven by ATTITUDE roll/pitch/yaw (or custom configured fields)."""

    widget_type = "attitude"
    display_type_name = "Attitude Indicator (HUD)"

    def __init__(self, widget_id: str | None = None, title: str = "Attitude HUD", parent: QWidget | None = None) -> None:
        super().__init__(widget_id=widget_id, title=title, parent=parent)
        self.roll_channel = ChannelSpec(field="ATTITUDE.roll", label="Roll", unit="deg", rad_to_deg=True)
        self.pitch_channel = ChannelSpec(field="ATTITUDE.pitch", label="Pitch", unit="deg", rad_to_deg=True)
        self.yaw_channel = ChannelSpec(field="ATTITUDE.yaw", label="Yaw", unit="deg", rad_to_deg=True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        self.canvas = _HorizonCanvas(self)
        layout.addWidget(self.canvas, 1)

    def update_data(self, store: TelemetryStore, active_vehicle: tuple[int, int] | None) -> None:
        r = store.evaluate_channel_latest(self.roll_channel, active_vehicle)
        p = store.evaluate_channel_latest(self.pitch_channel, active_vehicle)
        y = store.evaluate_channel_latest(self.yaw_channel, active_vehicle)

        updated = False
        if r is not None and isinstance(r[1], (int, float)):
            self.canvas.roll_deg = float(r[1])
            updated = True
        if p is not None and isinstance(p[1], (int, float)):
            self.canvas.pitch_deg = float(p[1])
            updated = True
        if y is not None and isinstance(y[1], (int, float)):
            self.canvas.heading_deg = float(y[1]) % 360.0
            updated = True

        if updated:
            self.canvas.has_data = True
            self.canvas.update()

    def get_config(self) -> dict[str, Any]:
        cfg = super().get_config()
        cfg.update(
            {
                "roll_channel": self.roll_channel.to_dict(),
                "pitch_channel": self.pitch_channel.to_dict(),
                "yaw_channel": self.yaw_channel.to_dict(),
            }
        )
        return cfg

    def apply_config(self, config: dict[str, Any]) -> None:
        super().apply_config(config)
        if isinstance(config.get("roll_channel"), dict):
            self.roll_channel = ChannelSpec.from_dict(config["roll_channel"])
        if isinstance(config.get("pitch_channel"), dict):
            self.pitch_channel = ChannelSpec.from_dict(config["pitch_channel"])
        if isinstance(config.get("yaw_channel"), dict):
            self.yaw_channel = ChannelSpec.from_dict(config["yaw_channel"])
