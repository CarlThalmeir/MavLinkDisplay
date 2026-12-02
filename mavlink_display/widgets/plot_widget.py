"""Multi-channel live pyqtgraph time-series plot widget with drag-and-drop support."""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mavlink_display.mavlink.store import SERIES_PALETTE, ChannelSpec, TelemetryStore
from mavlink_display.widgets.base import BaseTelemetryWidget, decode_field_mime


class TimeSeriesPlotWidget(BaseTelemetryWidget):
    """High-FPS multi-channel live time-series plot using pyqtgraph."""

    widget_type = "time_plot"
    display_type_name = "Time-Series Plot"

    def __init__(self, widget_id: str | None = None, title: str = "Time-Series Plot", parent: QWidget | None = None) -> None:
        super().__init__(widget_id=widget_id, title=title, parent=parent)
        self.setAcceptDrops(True)

        self.channels: list[ChannelSpec] = []
        self.window_seconds: float = 30.0
        self.auto_y: bool = True
        self.y_min: float = -10.0
        self.y_max: float = 10.0
        self.y_label: str = ""
        self.show_grid: bool = True
        self._paused: bool = False
        self._curves: list[pg.PlotDataItem] = []

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(3)

        # Compact plot control bar
        bar = QHBoxLayout()
        bar.setContentsMargins(2, 0, 2, 0)
        bar.setSpacing(6)

        self.hint_label = QLabel("Drop MAVLink fields here")
        self.hint_label.setMinimumWidth(0)
        self.hint_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.hint_label.setStyleSheet("color: #64748B; font-size: 8.5pt;")
        bar.addWidget(self.hint_label, 1)

        win_lbl = QLabel("Window:")
        win_lbl.setStyleSheet("color: #94A3B8; font-size: 8.5pt;")
        bar.addWidget(win_lbl)

        self.window_combo = QComboBox()
        self.window_combo.setFixedWidth(72)
        self.window_combo.addItems(["5 s", "10 s", "30 s", "60 s", "120 s", "300 s"])
        self.window_combo.setCurrentText("30 s")
        self.window_combo.currentTextChanged.connect(self._on_window_changed)
        bar.addWidget(self.window_combo)

        self.pause_btn = QToolButton()
        self.pause_btn.setText("Pause")
        self.pause_btn.setCheckable(True)
        self.pause_btn.setToolTip("Pause / Resume plot updates")
        self.pause_btn.toggled.connect(self._on_pause_toggled)
        bar.addWidget(self.pause_btn)

        self.auto_y_btn = QToolButton()
        self.auto_y_btn.setText("Auto Y")
        self.auto_y_btn.setCheckable(True)
        self.auto_y_btn.setChecked(True)
        self.auto_y_btn.setToolTip("Auto-scale Y axis")
        self.auto_y_btn.toggled.connect(self._on_auto_y_toggled)
        bar.addWidget(self.auto_y_btn)

        layout.addLayout(bar)

        # pyqtgraph PlotWidget
        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#0D1526")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.22)
        self.plot_widget.setLabel("bottom", "Time", units="s", color="#94A3B8")
        self.plot_widget.getAxis("left").setTextPen("#94A3B8")
        self.plot_widget.getAxis("bottom").setTextPen("#94A3B8")
        self.plot_widget.setMouseEnabled(x=True, y=True)
        self.plot_widget.setDownsampling(auto=True, mode="peak")
        self.plot_widget.setClipToView(True)
        self.legend = self.plot_widget.addLegend(offset=(8, 8), labelTextSize="8.5pt")
        self.legend.setBrush(pg.mkBrush(15, 23, 42, 185))
        self.legend.setPen(pg.mkPen("#334155"))

        # Forward drag events from plot viewport too
        self.plot_widget.setAcceptDrops(False)
        self.plot_widget.viewport().setAcceptDrops(False)

        layout.addWidget(self.plot_widget, 1)

    def _on_window_changed(self, text: str) -> None:
        try:
            self.window_seconds = float(text.split()[0])
            self.config_changed.emit()
        except Exception:
            pass

    def _on_pause_toggled(self, checked: bool) -> None:
        self._paused = checked
        self.pause_btn.setText("Resume" if checked else "Pause")

    def _on_auto_y_toggled(self, checked: bool) -> None:
        self.auto_y = checked
        if checked:
            self.plot_widget.enableAutoRange(axis="y", enable=True)
        else:
            self.plot_widget.enableAutoRange(axis="y", enable=False)
            self.plot_widget.setYRange(self.y_min, self.y_max, padding=0.05)
        self.config_changed.emit()

    def set_channels(self, channels: list[ChannelSpec]) -> None:
        self.channels = list(channels)
        self._rebuild_curves()

    def _rebuild_curves(self) -> None:
        self.plot_widget.clear()
        self._curves.clear()
        if self.legend is not None:
            self.legend.clear()

        for idx, ch in enumerate(self.channels):
            color = ch.color or SERIES_PALETTE[idx % len(SERIES_PALETTE)]
            pen = pg.mkPen(color=color, width=max(1.0, float(ch.line_width)))
            name = ch.display_name()
            if ch.unit:
                name = f"{name} [{ch.unit}]"
            curve = self.plot_widget.plot([], [], pen=pen, name=name)
            self._curves.append(curve)

        if self.channels:
            self.hint_label.setText(f"{len(self.channels)} channel(s) — drop more fields to overlay")
        else:
            self.hint_label.setText("Drop MAVLink fields here or click ⚙ to configure")

        if self.y_label:
            self.plot_widget.setLabel("left", self.y_label, color="#94A3B8")
        else:
            units = {c.unit for c in self.channels if c.unit}
            lbl = next(iter(units)) if len(units) == 1 else ""
            self.plot_widget.setLabel("left", lbl, color="#94A3B8")

        self.plot_widget.showGrid(x=self.show_grid, y=self.show_grid, alpha=0.22)
        if not self.auto_y:
            self.plot_widget.enableAutoRange(axis="y", enable=False)
            self.plot_widget.setYRange(self.y_min, self.y_max, padding=0.05)
        else:
            self.plot_widget.enableAutoRange(axis="y", enable=True)

    def update_data(self, store: TelemetryStore, active_vehicle: tuple[int, int] | None) -> None:
        if self._paused or not self.channels:
            return

        latest_t = None
        for idx, ch in enumerate(self.channels):
            if idx >= len(self._curves):
                break
            t_arr, v_arr = store.get_channel_series(ch, self.window_seconds, active_vehicle)
            if len(t_arr) == 0:
                continue
            if latest_t is None or t_arr[-1] > latest_t:
                latest_t = float(t_arr[-1])
            self._curves[idx].setData(t_arr, v_arr)

        if latest_t is not None:
            x_min = max(0.0, latest_t - self.window_seconds)
            self.plot_widget.setXRange(x_min, latest_t, padding=0.01)

    def accepts_channel_drop(self) -> bool:
        return True

    def add_dropped_field(self, field_path: str, unit: str = "") -> bool:
        # Avoid exact duplicates
        for ch in self.channels:
            if ch.field == field_path and not ch.formula:
                return False
        color = SERIES_PALETTE[len(self.channels) % len(SERIES_PALETTE)]
        rad_to_deg = unit.strip().lower() == "rad"
        display_unit = "deg" if rad_to_deg else unit
        short_label = field_path.split(".", 1)[-1] if "." in field_path else field_path
        spec = ChannelSpec(
            field=field_path,
            label=short_label,
            unit=display_unit,
            rad_to_deg=rad_to_deg,
            color=color,
        )
        self.channels.append(spec)
        self._rebuild_curves()
        self.config_changed.emit()
        return True

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if decode_field_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
            self.setStyleSheet("TimeSeriesPlotWidget { border: 2px solid #38BDF8; border-radius: 4px; }")
        else:
            event.ignore()

    def dragLeaveEvent(self, event: Any) -> None:
        self.setStyleSheet("")
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self.setStyleSheet("")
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
                "channels": [c.to_dict() for c in self.channels],
                "window_seconds": self.window_seconds,
                "auto_y": self.auto_y,
                "y_min": self.y_min,
                "y_max": self.y_max,
                "y_label": self.y_label,
                "show_grid": self.show_grid,
            }
        )
        return cfg

    def apply_config(self, config: dict[str, Any]) -> None:
        super().apply_config(config)
        self.window_seconds = float(config.get("window_seconds", 30.0))
        self.auto_y = bool(config.get("auto_y", True))
        self.y_min = float(config.get("y_min", -10.0))
        self.y_max = float(config.get("y_max", 10.0))
        self.y_label = str(config.get("y_label", ""))
        self.show_grid = bool(config.get("show_grid", True))

        win_str = f"{int(self.window_seconds)} s"
        if self.window_combo.findText(win_str) < 0:
            self.window_combo.addItem(win_str)
        self.window_combo.blockSignals(True)
        self.window_combo.setCurrentText(win_str)
        self.window_combo.blockSignals(False)

        self.auto_y_btn.blockSignals(True)
        self.auto_y_btn.setChecked(self.auto_y)
        self.auto_y_btn.blockSignals(False)

        raw_channels = config.get("channels", [])
        self.channels = [ChannelSpec.from_dict(c) for c in raw_channels if isinstance(c, dict)]
        self._rebuild_curves()
