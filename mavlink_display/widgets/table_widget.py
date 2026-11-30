"""Compact Multi-Value Telemetry Table widget supporting drag-and-drop."""

from __future__ import annotations

import math
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
    QHeaderView,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mavlink_display.mavlink.store import ChannelSpec, TelemetryStore
from mavlink_display.widgets.base import BaseTelemetryWidget, decode_field_mime


class TelemetryTableWidget(BaseTelemetryWidget):
    """Dense glanceable table displaying multiple selected MAVLink channels."""

    widget_type = "table"
    display_type_name = "Multi-Value Table"

    def __init__(self, widget_id: str | None = None, title: str = "Telemetry Table", parent: QWidget | None = None) -> None:
        super().__init__(widget_id=widget_id, title=title, parent=parent)
        self.setAcceptDrops(True)

        self.channels: list[ChannelSpec] = []
        self.decimals: int = 2

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Parameter", "Value", "Unit", "Rate"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAcceptDrops(False)
        self.table.viewport().setAcceptDrops(False)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)

        layout.addWidget(self.table)

    def _rebuild_rows(self) -> None:
        self.table.setRowCount(len(self.channels))
        mono = QFont("Consolas", 9)
        mono.setBold(True)

        for row, ch in enumerate(self.channels):
            name_item = QTableWidgetItem(ch.display_name())
            name_item.setToolTip(ch.field or ch.formula)

            val_item = QTableWidgetItem("---")
            val_item.setFont(mono)
            val_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            unit_item = QTableWidgetItem(ch.unit)
            unit_item.setTextAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

            rate_item = QTableWidgetItem("")
            rate_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            self.table.setItem(row, 0, name_item)
            self.table.setItem(row, 1, val_item)
            self.table.setItem(row, 2, unit_item)
            self.table.setItem(row, 3, rate_item)
            self.table.setRowHeight(row, 24)

    def update_data(self, store: TelemetryStore, active_vehicle: tuple[int, int] | None) -> None:
        fmt = f"{{:.{self.decimals}f}}"
        for row, ch in enumerate(self.channels):
            if row >= self.table.rowCount():
                break
            res = store.evaluate_channel_latest(ch, active_vehicle)
            val_item = self.table.item(row, 1)
            rate_item = self.table.item(row, 3)
            if res is not None and val_item is not None:
                _, val = res
                if isinstance(val, (int, float)) and math.isfinite(val):
                    # Try enum decoding if raw scale=1, offset=0, no formula
                    decoded = None
                    if not ch.formula and ch.scale == 1.0 and ch.offset == 0.0 and not ch.rad_to_deg and "." in ch.field:
                        raw_entry = store.get_raw_value(ch.field, active_vehicle, ch.sysid, ch.compid)
                        if raw_entry is not None and isinstance(raw_entry[1], int):
                            mname, fname = ch.field.split(".", 1)
                            decoded = store.catalog.format_enum_value(mname, fname, raw_entry[1])
                    val_item.setText(decoded if decoded else fmt.format(float(val)))
                else:
                    val_item.setText(str(val))
            if rate_item is not None:
                rate = store.get_message_rate(ch.field, active_vehicle)
                rate_item.setText(f"{rate:.1f} Hz" if rate > 0 else "")

    def accepts_channel_drop(self) -> bool:
        return True

    def add_dropped_field(self, field_path: str, unit: str = "") -> bool:
        for ch in self.channels:
            if ch.field == field_path and not ch.formula:
                return False
        rad_to_deg = unit.strip().lower() == "rad"
        display_unit = "deg" if rad_to_deg else unit
        short = field_path.split(".", 1)[-1] if "." in field_path else field_path
        self.channels.append(
            ChannelSpec(
                field=field_path,
                label=short,
                unit=display_unit,
                rad_to_deg=rad_to_deg,
            )
        )
        self._rebuild_rows()
        self.config_changed.emit()
        return True

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if decode_field_mime(event.mimeData()) is not None:
            event.acceptProposedAction()
            self.table.setStyleSheet("QTableWidget { border: 2px solid #38BDF8; }")
        else:
            event.ignore()

    def dragLeaveEvent(self, event: Any) -> None:
        self.table.setStyleSheet("")
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self.table.setStyleSheet("")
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
                "decimals": self.decimals,
            }
        )
        return cfg

    def apply_config(self, config: dict[str, Any]) -> None:
        super().apply_config(config)
        self.decimals = int(config.get("decimals", 2))
        raw = config.get("channels", [])
        self.channels = [ChannelSpec.from_dict(c) for c in raw if isinstance(c, dict)]
        self._rebuild_rows()
