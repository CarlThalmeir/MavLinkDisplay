"""2D XY Scatter / Trail Plot widget for plotting any MAVLink field X vs field Y."""

from __future__ import annotations

from typing import Any

import numpy as np
import pyqtgraph as pg
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QToolButton, QVBoxLayout, QWidget

from mavlink_display.mavlink.store import ChannelSpec, TelemetryStore
from mavlink_display.widgets.base import BaseTelemetryWidget


class XYPlotWidget(BaseTelemetryWidget):
    """Plots field X against field Y with a rolling trail and current position marker."""

    widget_type = "xy_plot"
    display_type_name = "2D XY Plot"

    def __init__(self, widget_id: str | None = None, title: str = "2D XY Plot", parent: QWidget | None = None) -> None:
        super().__init__(widget_id=widget_id, title=title, parent=parent)

        self.x_channel = ChannelSpec(field="LOCAL_POSITION_NED.y", label="East", unit="m", color="#38BDF8")
        self.y_channel = ChannelSpec(field="LOCAL_POSITION_NED.x", label="North", unit="m", color="#38BDF8")
        self.window_seconds: float = 60.0
        self.equal_aspect: bool = True

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(3)

        bar = QHBoxLayout()
        self.info_lbl = QLabel("")
        self.info_lbl.setMinimumWidth(0)
        self.info_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.info_lbl.setStyleSheet("color: #94A3B8; font-size: 8.5pt;")
        bar.addWidget(self.info_lbl, 1)

        self.aspect_btn = QToolButton()
        self.aspect_btn.setText("1:1")
        self.aspect_btn.setCheckable(True)
        self.aspect_btn.setChecked(True)
        self.aspect_btn.setToolTip("Lock equal 1:1 X/Y aspect ratio")
        self.aspect_btn.toggled.connect(self._on_aspect_toggled)
        bar.addWidget(self.aspect_btn)
        layout.addLayout(bar)

        self.plot_widget = pg.PlotWidget()
        self.plot_widget.setBackground("#0D1526")
        self.plot_widget.showGrid(x=True, y=True, alpha=0.22)
        self.plot_widget.getAxis("left").setTextPen("#94A3B8")
        self.plot_widget.getAxis("bottom").setTextPen("#94A3B8")
        self.plot_widget.setAspectLocked(True)

        self._trail = self.plot_widget.plot([], [], pen=pg.mkPen("#38BDF8", width=2.0))
        self._head = self.plot_widget.plot(
            [],
            [],
            pen=None,
            symbol="o",
            symbolSize=9,
            symbolBrush=pg.mkBrush("#F97316"),
            symbolPen=pg.mkPen("#FFFFFF", width=1.5),
        )
        layout.addWidget(self.plot_widget, 1)
        self._sync_labels()

    def _on_aspect_toggled(self, checked: bool) -> None:
        self.equal_aspect = checked
        self.plot_widget.setAspectLocked(checked)
        self.config_changed.emit()

    def _sync_labels(self) -> None:
        xl = f"{self.x_channel.display_name()} [{self.x_channel.unit}]" if self.x_channel.unit else self.x_channel.display_name()
        yl = f"{self.y_channel.display_name()} [{self.y_channel.unit}]" if self.y_channel.unit else self.y_channel.display_name()
        self.plot_widget.setLabel("bottom", xl, color="#94A3B8")
        self.plot_widget.setLabel("left", yl, color="#94A3B8")
        self._trail.setPen(pg.mkPen(self.x_channel.color or "#38BDF8", width=2.0))
        self.info_lbl.setText(f"{self.x_channel.display_name()} vs {self.y_channel.display_name()} ({int(self.window_seconds)}s)")
        self.plot_widget.setAspectLocked(self.equal_aspect)

    def update_data(self, store: TelemetryStore, active_vehicle: tuple[int, int] | None) -> None:
        tx, vx = store.get_channel_series(self.x_channel, self.window_seconds, active_vehicle)
        ty, vy = store.get_channel_series(self.y_channel, self.window_seconds, active_vehicle)
        if len(tx) == 0 or len(ty) == 0:
            return
        # Interpolate Y onto X timestamps for clean paired points
        vy_interp = np.interp(tx, ty, vy)
        self._trail.setData(vx, vy_interp)
        self._head.setData([vx[-1]], [vy_interp[-1]])

    def get_config(self) -> dict[str, Any]:
        cfg = super().get_config()
        cfg.update(
            {
                "x_channel": self.x_channel.to_dict(),
                "y_channel": self.y_channel.to_dict(),
                "window_seconds": self.window_seconds,
                "equal_aspect": self.equal_aspect,
            }
        )
        return cfg

    def apply_config(self, config: dict[str, Any]) -> None:
        super().apply_config(config)
        if isinstance(config.get("x_channel"), dict):
            self.x_channel = ChannelSpec.from_dict(config["x_channel"])
        if isinstance(config.get("y_channel"), dict):
            self.y_channel = ChannelSpec.from_dict(config["y_channel"])
        self.window_seconds = float(config.get("window_seconds", 60.0))
        self.equal_aspect = bool(config.get("equal_aspect", True))
        self.aspect_btn.blockSignals(True)
        self.aspect_btn.setChecked(self.equal_aspect)
        self.aspect_btn.blockSignals(False)
        self._sync_labels()
