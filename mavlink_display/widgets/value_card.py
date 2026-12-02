"""Numeric KPI Value Card widget with thresholds, min/max stats, and optional sparkline."""

from __future__ import annotations

import math
from typing import Any

import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from mavlink_display.mavlink.store import ChannelSpec, TelemetryStore
from mavlink_display.widgets.base import BaseTelemetryWidget, decode_field_mime


class ValueCardWidget(BaseTelemetryWidget):
    """High-contrast numeric KPI telemetry card with warning/critical thresholds."""

    widget_type = "value_card"
    display_type_name = "Numeric Value Card"

    def __init__(self, widget_id: str | None = None, title: str = "Value Card", parent: QWidget | None = None) -> None:
        super().__init__(widget_id=widget_id, title=title, parent=parent)
        self.setAcceptDrops(True)

        self.channel: ChannelSpec = ChannelSpec(field="", label="Telemetry", unit="")
        self.decimals: int = 2
        self.show_sparkline: bool = True
        self.sparkline_window: float = 30.0
        self.warn_low: float | None = None
        self.crit_low: float | None = None
        self.warn_high: float | None = None
        self.crit_high: float | None = None
        self._session_min: float = math.inf
        self._session_max: float = -math.inf

        outer = QVBoxLayout(self)
        outer.setContentsMargins(4, 4, 4, 4)

        self.card_frame = QFrame()
        self.card_frame.setObjectName("kpiCard")
        self._apply_border_color("#1E293B")
        outer.addWidget(self.card_frame)

        layout = QVBoxLayout(self.card_frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        # Header row: Field subtitle + rate badge
        top_row = QHBoxLayout()
        self.field_label = QLabel("Drop a MAVLink field or click ⚙")
        self.field_label.setMinimumWidth(0)
        self.field_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.field_label.setStyleSheet("color: #94A3B8; font-size: 8.5pt; font-weight: 500;")
        top_row.addWidget(self.field_label, 1)

        self.rate_label = QLabel("")
        self.rate_label.setStyleSheet("color: #64748B; font-size: 8pt;")
        top_row.addWidget(self.rate_label)
        layout.addLayout(top_row)

        # Big value + unit row
        val_row = QHBoxLayout()
        val_row.setSpacing(6)
        self.value_label = QLabel("---")
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        self.value_label.setStyleSheet(
            "font-family: 'Cascadia Mono', 'Consolas', monospace;"
            "font-size: 24pt; font-weight: 700; color: #F8FAFC;"
        )
        val_row.addWidget(self.value_label)

        self.unit_label = QLabel("")
        self.unit_label.setAlignment(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignLeft)
        self.unit_label.setStyleSheet("color: #38BDF8; font-size: 11pt; font-weight: 600; padding-bottom: 4px;")
        val_row.addWidget(self.unit_label)
        val_row.addStretch(1)
        layout.addLayout(val_row)

        # Mini sparkline
        self.spark_plot = pg.PlotWidget()
        self.spark_plot.setFixedHeight(38)
        self.spark_plot.setBackground("#0D1526")
        self.spark_plot.hideAxis("left")
        self.spark_plot.hideAxis("bottom")
        self.spark_plot.setMouseEnabled(x=False, y=False)
        self.spark_plot.setMenuEnabled(False)
        self.spark_plot.setAcceptDrops(False)
        self.spark_plot.viewport().setAcceptDrops(False)
        self._spark_curve = self.spark_plot.plot([], [], pen=pg.mkPen("#38BDF8", width=1.6))
        layout.addWidget(self.spark_plot)

        # Min / Max footer
        self.stats_label = QLabel("Min: ---   Max: ---")
        self.stats_label.setMinimumWidth(0)
        self.stats_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.stats_label.setStyleSheet("color: #64748B; font-size: 8pt; font-family: 'Consolas', monospace;")
        layout.addWidget(self.stats_label)

    def _apply_border_color(self, border_hex: str, bg_hex: str = "#0F172A") -> None:
        self.card_frame.setStyleSheet(
            f"QFrame#kpiCard {{ background-color: {bg_hex}; border: 1.5px solid {border_hex}; border-radius: 6px; }}"
        )

    def _evaluate_severity_color(self, val: float) -> tuple[str, str, str]:
        """Return (text_color, border_color, bg_color)."""
        if (self.crit_low is not None and val <= self.crit_low) or (
            self.crit_high is not None and val >= self.crit_high
        ):
            return ("#FCA5A5", "#EF4444", "#2B1117")
        if (self.warn_low is not None and val <= self.warn_low) or (
            self.warn_high is not None and val >= self.warn_high
        ):
            return ("#FDE047", "#F59E0B", "#261E0F")
        return ("#F8FAFC", "#1E293B", "#0F172A")

    def update_data(self, store: TelemetryStore, active_vehicle: tuple[int, int] | None) -> None:
        if not self.channel.field and not self.channel.formula:
            return

        res = store.evaluate_channel_latest(self.channel, active_vehicle)
        if res is None:
            return

        _, val = res
        if isinstance(val, (int, float)) and math.isfinite(val):
            fv = float(val)
            self._session_min = min(self._session_min, fv)
            self._session_max = max(self._session_max, fv)

            fmt = f"{{:.{self.decimals}f}}"
            self.value_label.setText(fmt.format(fv))

            txt_c, brd_c, bg_c = self._evaluate_severity_color(fv)
            self.value_label.setStyleSheet(
                f"font-family: 'Cascadia Mono', 'Consolas', monospace;"
                f"font-size: 24pt; font-weight: 700; color: {txt_c};"
            )
            self._apply_border_color(brd_c, bg_c)
            self.stats_label.setText(f"Min: {fmt.format(self._session_min)}   Max: {fmt.format(self._session_max)}")

            if self.show_sparkline:
                t_arr, v_arr = store.get_channel_series(self.channel, self.sparkline_window, active_vehicle)
                if len(t_arr) > 1:
                    self._spark_curve.setData(t_arr, v_arr)
        else:
            self.value_label.setText(str(val))
            self._apply_border_color("#1E293B", "#0F172A")

        rate = store.get_message_rate(self.channel.field, active_vehicle)
        self.rate_label.setText(f"{rate:.1f} Hz" if rate > 0 else "")

    def accepts_channel_drop(self) -> bool:
        return True

    def add_dropped_field(self, field_path: str, unit: str = "") -> bool:
        rad_to_deg = unit.strip().lower() == "rad"
        display_unit = "deg" if rad_to_deg else unit
        short = field_path.split(".", 1)[-1] if "." in field_path else field_path
        self.channel = ChannelSpec(
            field=field_path,
            label=short,
            unit=display_unit,
            rad_to_deg=rad_to_deg,
            color="#38BDF8",
        )
        self.title = short
        self._refresh_labels()
        self.config_changed.emit()
        return True

    def _refresh_labels(self) -> None:
        self._session_min = math.inf
        self._session_max = -math.inf
        self.field_label.setText(self.channel.field or self.channel.formula or "Unassigned")
        self.unit_label.setText(self.channel.unit)
        self.spark_plot.setVisible(self.show_sparkline)
        self._spark_curve.setPen(pg.mkPen(self.channel.color or "#38BDF8", width=1.6))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if decode_field_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
            self._apply_border_color("#38BDF8", "#0F172A")
        else:
            event.ignore()

    def dragLeaveEvent(self, event: Any) -> None:
        self._apply_border_color("#1E293B", "#0F172A")
        super().dragLeaveEvent(event)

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
                "decimals": self.decimals,
                "show_sparkline": self.show_sparkline,
                "sparkline_window": self.sparkline_window,
                "warn_low": self.warn_low,
                "crit_low": self.crit_low,
                "warn_high": self.warn_high,
                "crit_high": self.crit_high,
            }
        )
        return cfg

    def apply_config(self, config: dict[str, Any]) -> None:
        super().apply_config(config)
        ch_data = config.get("channel")
        if isinstance(ch_data, dict):
            self.channel = ChannelSpec.from_dict(ch_data)
        self.decimals = int(config.get("decimals", 2))
        self.show_sparkline = bool(config.get("show_sparkline", True))
        self.sparkline_window = float(config.get("sparkline_window", 30.0))
        self.warn_low = config.get("warn_low", None)
        self.crit_low = config.get("crit_low", None)
        self.warn_high = config.get("warn_high", None)
        self.crit_high = config.get("crit_high", None)
        self._refresh_labels()
