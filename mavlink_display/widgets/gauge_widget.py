"""Linear Gauge / Progress Bar widget with configurable bounds and warning zones."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QDragEnterEvent, QDropEvent, QFont, QPainter, QPaintEvent, QPen
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from mavlink_display.mavlink.store import ChannelSpec, TelemetryStore
from mavlink_display.widgets.base import BaseTelemetryWidget, decode_field_mime


class _BarCanvas(QWidget):
    """Custom crisp painted bar gauge."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(28)
        self.value: float | None = None
        self.min_val: float = 0.0
        self.max_val: float = 100.0
        self.bar_color: str = "#38BDF8"
        self.unit: str = ""
        self.decimals: int = 1
        self.vertical: bool = False

    def paintEvent(self, event: QPaintEvent) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = QRectF(2, 2, max(10, self.width() - 4), max(10, self.height() - 4))

        # Background track
        p.setPen(QPen(QColor("#334155"), 1.2))
        p.setBrush(QColor("#0D1526"))
        p.drawRoundedRect(rect, 5, 5)

        if self.value is not None and math.isfinite(self.value):
            span = max(1e-9, self.max_val - self.min_val)
            frac = max(0.0, min(1.0, (self.value - self.min_val) / span))
            fill = QColor(self.bar_color)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(fill)

            if self.vertical:
                h = (rect.height() - 4) * frac
                fill_rect = QRectF(
                    rect.left() + 2,
                    rect.bottom() - 2 - h,
                    rect.width() - 4,
                    h,
                )
            else:
                w = (rect.width() - 4) * frac
                fill_rect = QRectF(
                    rect.left() + 2,
                    rect.top() + 2,
                    w,
                    rect.height() - 4,
                )
            if fill_rect.width() > 1 and fill_rect.height() > 1:
                p.drawRoundedRect(fill_rect, 3.5, 3.5)

            # Value overlay text
            fmt = f"{{:.{self.decimals}f}}"
            txt = f"{fmt.format(self.value)} {self.unit}".strip()
        else:
            txt = "---"

        p.setPen(QColor("#F8FAFC"))
        font = QFont("Consolas", 10)
        font.setBold(True)
        p.setFont(font)
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, txt)
        p.end()


class LinearGaugeWidget(BaseTelemetryWidget):
    """Linear bar gauge ideal for throttle, battery %, RSSI, or PWM channels."""

    widget_type = "gauge"
    display_type_name = "Linear Gauge"

    def __init__(self, widget_id: str | None = None, title: str = "Linear Gauge", parent: QWidget | None = None) -> None:
        super().__init__(widget_id=widget_id, title=title, parent=parent)
        self.setAcceptDrops(True)

        self.channel = ChannelSpec(field="", label="Gauge", unit="%", color="#38BDF8")
        self.min_val: float = 0.0
        self.max_val: float = 100.0
        self.decimals: int = 1
        self.vertical: bool = False
        self.warn_low: float | None = None
        self.crit_low: float | None = None
        self.warn_high: float | None = None
        self.crit_high: float | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        top = QHBoxLayout()
        self.field_lbl = QLabel("Drop a MAVLink field or click ⚙")
        self.field_lbl.setMinimumWidth(0)
        self.field_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.field_lbl.setStyleSheet("color: #94A3B8; font-size: 8.5pt;")
        top.addWidget(self.field_lbl, 1)

        self.range_lbl = QLabel("0 – 100")
        self.range_lbl.setStyleSheet("color: #64748B; font-size: 8pt; font-family: Consolas, monospace;")
        top.addWidget(self.range_lbl)
        layout.addLayout(top)

        self.canvas = _BarCanvas(self)
        layout.addWidget(self.canvas, 1)

    def _pick_color(self, val: float) -> str:
        if (self.crit_low is not None and val <= self.crit_low) or (
            self.crit_high is not None and val >= self.crit_high
        ):
            return "#EF4444"
        if (self.warn_low is not None and val <= self.warn_low) or (
            self.warn_high is not None and val >= self.warn_high
        ):
            return "#F59E0B"
        return self.channel.color or "#38BDF8"

    def update_data(self, store: TelemetryStore, active_vehicle: tuple[int, int] | None) -> None:
        if not self.channel.field and not self.channel.formula:
            return
        res = store.evaluate_channel_latest(self.channel, active_vehicle)
        if res is None:
            return
        _, val = res
        if isinstance(val, (int, float)) and math.isfinite(val):
            fv = float(val)
            self.canvas.value = fv
            self.canvas.bar_color = self._pick_color(fv)
            self.canvas.update()

    def accepts_channel_drop(self) -> bool:
        return True

    def add_dropped_field(self, field_path: str, unit: str = "") -> bool:
        short = field_path.split(".", 1)[-1] if "." in field_path else field_path
        self.channel = ChannelSpec(field=field_path, label=short, unit=unit, color="#38BDF8")
        self.title = short
        # Sensible automatic range heuristics for common PWM / percentage fields
        low_name = field_path.lower()
        if "servo" in low_name or ("rc_channels" in low_name and "chan" in low_name):
            self.min_val, self.max_val = 1000.0, 2000.0
        elif "rssi" in low_name:
            self.min_val, self.max_val = 0.0, 255.0
        elif "battery_remaining" in low_name or "throttle" in low_name:
            self.min_val, self.max_val = 0.0, 100.0
        self._sync_ui()
        self.config_changed.emit()
        return True

    def _sync_ui(self) -> None:
        self.field_lbl.setText(self.channel.field or self.channel.formula or "Unassigned")
        self.range_lbl.setText(f"{self.min_val:g} – {self.max_val:g} {self.channel.unit}".strip())
        self.canvas.min_val = self.min_val
        self.canvas.max_val = self.max_val
        self.canvas.unit = self.channel.unit
        self.canvas.decimals = self.decimals
        self.canvas.vertical = self.vertical
        self.canvas.bar_color = self.channel.color or "#38BDF8"
        self.canvas.update()

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if decode_field_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        data = decode_field_mime(event.mimeData())
        if data is not None:
            self.add_dropped_field(str(data["field"]), str(data.get("unit", "")))
            event.acceptProposedAction()
        else:
            event.ignore()

    def get_config(self) -> dict[str, Any]:
        cfg = super().get_config()
        cfg.update(
            {
                "channel": self.channel.to_dict(),
                "min_val": self.min_val,
                "max_val": self.max_val,
                "decimals": self.decimals,
                "vertical": self.vertical,
                "warn_low": self.warn_low,
                "crit_low": self.crit_low,
                "warn_high": self.warn_high,
                "crit_high": self.crit_high,
            }
        )
        return cfg

    def apply_config(self, config: dict[str, Any]) -> None:
        super().apply_config(config)
        ch = config.get("channel")
        if isinstance(ch, dict):
            self.channel = ChannelSpec.from_dict(ch)
        self.min_val = float(config.get("min_val", 0.0))
        self.max_val = float(config.get("max_val", 100.0))
        self.decimals = int(config.get("decimals", 1))
        self.vertical = bool(config.get("vertical", False))
        self.warn_low = config.get("warn_low", None)
        self.crit_low = config.get("crit_low", None)
        self.warn_high = config.get("warn_high", None)
        self.crit_high = config.get("crit_high", None)
        self._sync_ui()
