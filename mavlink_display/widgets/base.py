"""Base telemetry widget interface and dockable panel wrapper."""

from __future__ import annotations

import json
import uuid
from typing import Any, Callable

from PySide6.QtCore import QMimeData, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import (
    QApplication,
    QDockWidget,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QWidget,
)

from mavlink_display.mavlink.store import TelemetryStore
from mavlink_display.ui.window_geometry import ScreenBoundsGuard, clamp_widget_to_screen, is_left_mouse_down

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
        self.title_label.setMinimumWidth(0)
        self.title_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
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

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.float_clicked.emit()
            event.accept()
            return
        super().mouseDoubleClickEvent(event)


class TelemetryDockWidget(QDockWidget):
    """Dockable panel wrapping a BaseTelemetryWidget with screen-bounds protection."""

    configure_requested = Signal(object)  # emits TelemetryDockWidget
    remove_requested = Signal(object)  # emits TelemetryDockWidget

    def __init__(
        self,
        telemetry_widget: BaseTelemetryWidget,
        parent: QWidget | None = None,
        suppress_bounds_check: Callable[[], bool] | None = None,
    ) -> None:
        super().__init__(telemetry_widget.title, parent)
        self.telemetry_widget = telemetry_widget
        self._suppress_bounds_check = suppress_bounds_check
        self.setObjectName(telemetry_widget.widget_id)
        self.setWidget(telemetry_widget)
        self.setMinimumSize(140, 90)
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

        self._bounds_guard = ScreenBoundsGuard(
            self,
            live_drag_clamp=True,
            preferred_point_provider=self._preferred_screen_point,
            suppress_check=suppress_bounds_check,
        )
        self.topLevelChanged.connect(self._on_top_level_changed)

    def _preferred_screen_point(self) -> QPoint | None:
        parent = self.parentWidget()
        if parent is not None:
            top = parent.window()
            if top is not None and top.isVisible():
                return top.frameGeometry().center()
        return None

    def _on_title_changed(self, new_title: str) -> None:
        self.setWindowTitle(new_title)
        self._title_bar.set_title(new_title)

    def _toggle_floating(self) -> None:
        self.setFloating(not self.isFloating())

    def _on_top_level_changed(self, floating: bool) -> None:
        if floating and not (self._suppress_bounds_check and self._suppress_bounds_check()):
            QTimer.singleShot(0, self._ensure_on_screen_after_float)

    def _ensure_on_screen_after_float(self) -> None:
        if not self.isFloating() or not self.isVisible():
            return
        if self._suppress_bounds_check and self._suppress_bounds_check():
            return
        if is_left_mouse_down() or QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            return
        if self.width() < 180 or self.height() < 120:
            self.resize(max(self.width(), 280), max(self.height(), 200))
        self.ensure_on_screen()

    def ensure_on_screen(self) -> bool:
        """Clamp this dock inside visible screen bounds if it is currently floating."""
        if not self.isFloating():
            return False
        return clamp_widget_to_screen(self, preferred_point=self._preferred_screen_point())

    def set_compact_header(self, compact: bool) -> None:
        self._title_bar.setFixedHeight(20 if compact else 26)
