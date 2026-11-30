"""Registry of all available customizable telemetry widgets."""

from __future__ import annotations

from typing import Type

from mavlink_display.widgets.attitude_widget import AttitudeIndicatorWidget
from mavlink_display.widgets.base import BaseTelemetryWidget, TelemetryDockWidget
from mavlink_display.widgets.gauge_widget import LinearGaugeWidget
from mavlink_display.widgets.plot_widget import TimeSeriesPlotWidget
from mavlink_display.widgets.status_widget import StatusLogWidget
from mavlink_display.widgets.table_widget import TelemetryTableWidget
from mavlink_display.widgets.value_card import ValueCardWidget
from mavlink_display.widgets.xy_plot_widget import XYPlotWidget

WIDGET_REGISTRY: dict[str, Type[BaseTelemetryWidget]] = {
    TimeSeriesPlotWidget.widget_type: TimeSeriesPlotWidget,
    ValueCardWidget.widget_type: ValueCardWidget,
    TelemetryTableWidget.widget_type: TelemetryTableWidget,
    LinearGaugeWidget.widget_type: LinearGaugeWidget,
    AttitudeIndicatorWidget.widget_type: AttitudeIndicatorWidget,
    XYPlotWidget.widget_type: XYPlotWidget,
    StatusLogWidget.widget_type: StatusLogWidget,
}


def create_widget(widget_type: str, widget_id: str | None = None, title: str | None = None) -> BaseTelemetryWidget:
    cls = WIDGET_REGISTRY.get(widget_type)
    if cls is None:
        raise ValueError(f"Unknown widget type: {widget_type}")
    return cls(widget_id=widget_id, title=title or cls.display_type_name)


__all__ = [
    "BaseTelemetryWidget",
    "TelemetryDockWidget",
    "TimeSeriesPlotWidget",
    "ValueCardWidget",
    "TelemetryTableWidget",
    "LinearGaugeWidget",
    "AttitudeIndicatorWidget",
    "XYPlotWidget",
    "StatusLogWidget",
    "WIDGET_REGISTRY",
    "create_widget",
]
