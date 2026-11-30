"""Base telemetry widget interface and dockable panel wrapper."""

from __future__ import annotations

import json
import uuid
from typing import Any

from PySide6.QtCore import QMimeData, Qt, Signal
from PySide6.QtWidgets import (
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QToolButton,
    QWidget,
)

from mavlink_display.mavlink.store import TelemetryStore

MIME_MAVLINK_FIELD = "application/x-mavlink-field"


def encode_field_mime(field_path: str, unit: str = "", sysid: int | None = None, compid: int | None = None) -> QMimeData:
    mime = QMimeData()
    payload = {
        "field": field_path,
        "unit": unit,
        "sysid": sysid,
        "compid": compid,
    }
    raw = json.dumps(payload).encode("utf-8")
    mime.setData(MIME_MAVLINK_FIELD, raw)
    mime.setText(field_path)
    return mime


def decode_field_mime(mime: QMimeData) -> dict[str, Any] | None:
    if mime.hasFormat(MIME_MAVLINK_FIELD):
        try:
            raw = bytes(mime.data(MIME_MAVLINK_FIELD)).decode("utf-8")
            data = json.loads(raw)
            if isinstance(data, dict) and "field" in data:
                return data
        except Exception:
            return None
    return None


class BaseTelemetryWidget(QWidget):
    """Base class for all customizable dashboard telemetry widgets."""

    widget_type: str = "base"
    display_type_name: str = "Telemetry Widget"

    title_changed = Signal(str)
    config_changed = Signal()

    def __init__(self, widget_id: str | None = None, title: str = "Widget", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.widget_id: str = widget_id or f"w_{uuid.uuid4().hex[:8]}"
        self._title: str = title

    @property
    def title(self) -> str:
        return self._title

    @title.setter
    def title(self, value: str) -> None:
        self._title = value
        self.title_changed.emit(value)

    def update_data(self, store: TelemetryStore, active_vehicle: tuple[int, int] | None) -> None:
        """Called periodically on the UI timer to refresh displayed telemetry."""
        raise NotImplementedError

    def get_config(self) -> dict[str, Any]:
        """Serialize widget configuration to JSON-safe dict."""
        return {
            "id": self.widget_id,
            "type": self.widget_type,
            "title": self.title,
        }

    def apply_config(self, config: dict[str, Any]) -> None:
        """Apply configuration dictionary to this widget."""
        if "title" in config:
            self.title = str(config["title"])

    def accepts_channel_drop(self) -> bool:
        return False

    def add_dropped_field(self, field_path: str, unit: str = "") -> bool:
        return False


class _DockTitleBar(QWidget):
    """Compact custom title bar for TelemetryDockWidget with Configure, Float, and Close actions."""

    configure_clicked = Signal()
    float_clicked = Signal()
    close_clicked = Signal()

    def __init__(self, title: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("dockTitleBar")
        self.setFixedHeight(26)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 2, 4, 2)
        layout.setSpacing(2)

        self.title_label = QLabel(title)
        self.title_label.setObjectName("dockTitleLabel")
        layout.addWidget(self.title_label, 1)

        self.cfg_btn = QToolButton()
        self.cfg_btn.setObjectName("dockActionBtn")
        self.cfg_btn.setText("⚙")
        self.cfg_btn.setToolTip("Configure widget")
        self.cfg_btn.clicked.connect(self.configure_clicked.emit)
        layout.addWidget(self.cfg_btn)

        self.float_btn = QToolButton()
        self.float_btn.setObjectName("dockActionBtn")
        self.float_btn.setText("⧉")
        self.float_btn.setToolTip("Float / Dock panel")
        self.float_btn.clicked.connect(self.float_clicked.emit)
        layout.addWidget(self.float_btn)

        self.close_btn = QToolButton()
        self.close_btn.setObjectName("dockCloseBtn")
        self.close_btn.setText("✕")
        self.close_btn.setToolTip("Remove widget")
        self.close_btn.clicked.connect(self.close_clicked.emit)
        layout.addWidget(self.close_btn)

    def set_title(self, title: str) -> None:
        self.title_label.setText(title)


class TelemetryDockWidget(QDockWidget):
    """Dockable panel wrapping a BaseTelemetryWidget."""

    configure_requested = Signal(object)  # emits TelemetryDockWidget
    remove_requested = Signal(object)  # emits TelemetryDockWidget

    def __init__(self, telemetry_widget: BaseTelemetryWidget, parent: QWidget | None = None) -> None:
        super().__init__(telemetry_widget.title, parent)
        self.telemetry_widget = telemetry_widget
        self.setObjectName(telemetry_widget.widget_id)
        self.setWidget(telemetry_widget)
        self.setAllowedAreas(Qt.DockWidgetArea.AllDockWidgetAreas)
        self.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
            | QDockWidget.DockWidgetFeature.DockWidgetClosable
        )

        self._title_bar = _DockTitleBar(telemetry_widget.title, self)
        self.setTitleBarWidget(self._title_bar)

        self._title_bar.configure_clicked.connect(lambda: self.configure_requested.emit(self))
        self._title_bar.float_clicked.connect(self._toggle_floating)
        self._title_bar.close_clicked.connect(lambda: self.remove_requested.emit(self))
        telemetry_widget.title_changed.connect(self._on_title_changed)

    def _on_title_changed(self, new_title: str) -> None:
        self.setWindowTitle(new_title)
        self._title_bar.set_title(new_title)

    def _toggle_floating(self) -> None:
        self.setFloating(not self.isFloating())

    def set_compact_header(self, compact: bool) -> None:
        self._title_bar.setFixedHeight(20 if compact else 26)
