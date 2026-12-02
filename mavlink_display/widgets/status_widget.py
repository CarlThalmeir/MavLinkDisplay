"""Flight Mode / Armed Banner + Live STATUSTEXT Console Widget."""

from __future__ import annotations

import datetime
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mavlink_display.mavlink.store import TelemetryStore
from mavlink_display.widgets.base import BaseTelemetryWidget

_SEVERITY_META = {
    0: ("EMERG", "#EF4444"),
    1: ("ALERT", "#EF4444"),
    2: ("CRIT", "#F87171"),
    3: ("ERR", "#FB7185"),
    4: ("WARN", "#FACC15"),
    5: ("NOTICE", "#38BDF8"),
    6: ("INFO", "#CBD5E1"),
    7: ("DEBUG", "#94A3B8"),
}


class StatusLogWidget(BaseTelemetryWidget):
    """Displays live flight mode, armed status, link Hz, and STATUSTEXT console."""

    widget_type = "status_log"
    display_type_name = "Flight Status & Log"

    def __init__(self, widget_id: str | None = None, title: str = "Flight Status & Log", parent: QWidget | None = None) -> None:
        super().__init__(widget_id=widget_id, title=title, parent=parent)
        self._last_rendered_count: int = 0
        self._store_ref: TelemetryStore | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        # Vehicle state banner
        banner = QHBoxLayout()
        banner.setSpacing(8)

        self.mode_badge = QLabel("MODE: ---")
        self.mode_badge.setStyleSheet(
            "background-color: #1E293B; color: #38BDF8; border: 1px solid #334155;"
            "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 10pt;"
        )
        banner.addWidget(self.mode_badge)

        self.armed_badge = QLabel("DISARMED")
        self.armed_badge.setStyleSheet(
            "background-color: #1E293B; color: #94A3B8; border: 1px solid #334155;"
            "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 9.5pt;"
        )
        banner.addWidget(self.armed_badge)

        self.sys_lbl = QLabel("Sys: ---")
        self.sys_lbl.setMinimumWidth(0)
        self.sys_lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.sys_lbl.setStyleSheet("color: #94A3B8; font-size: 8.5pt;")
        banner.addWidget(self.sys_lbl, 1)

        self.clear_btn = QToolButton()
        self.clear_btn.setText("Clear")
        self.clear_btn.clicked.connect(self._clear_log)
        banner.addWidget(self.clear_btn)

        layout.addLayout(banner)

        # STATUSTEXT log console
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(400)
        self.log_view.setStyleSheet(
            "QPlainTextEdit { font-family: 'Cascadia Mono', 'Consolas', monospace; font-size: 8.5pt; }"
        )
        layout.addWidget(self.log_view, 1)

    def _clear_log(self) -> None:
        self.log_view.clear()
        if self._store_ref is not None:
            self._store_ref.clear_statustexts()
        self._last_rendered_count = 0

    def update_data(self, store: TelemetryStore, active_vehicle: tuple[int, int] | None) -> None:
        self._store_ref = store
        vstate = store.get_active_vehicle_state(active_vehicle)
        if vstate is not None:
            self.mode_badge.setText(f"{vstate.flight_mode}")
            self.sys_lbl.setText(f"Sys {vstate.sysid}:{vstate.compid}")
            if vstate.armed:
                self.armed_badge.setText("ARMED")
                self.armed_badge.setStyleSheet(
                    "background-color: #7F1D1D; color: #FEF2F2; border: 1px solid #EF4444;"
                    "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 9.5pt;"
                )
            else:
                self.armed_badge.setText("DISARMED")
                self.armed_badge.setStyleSheet(
                    "background-color: #14532D; color: #DCFCE7; border: 1px solid #22C55E;"
                    "border-radius: 4px; padding: 3px 10px; font-weight: 700; font-size: 9.5pt;"
                )
        else:
            self.mode_badge.setText("NO HEARTBEAT")
            self.armed_badge.setText("---")
            self.sys_lbl.setText("")

        entries = store.get_statustexts()
        if len(entries) < self._last_rendered_count:
            self.log_view.clear()
            self._last_rendered_count = 0

        if len(entries) > self._last_rendered_count:
            for item in entries[self._last_rendered_count :]:
                ts_str = datetime.datetime.fromtimestamp(item.timestamp).strftime("%H:%M:%S")
                sev_lbl, color = _SEVERITY_META.get(item.severity, ("INFO", "#CBD5E1"))
                safe_txt = (
                    item.text.replace("&", "&amp;")
                    .replace("<", "&lt;")
                    .replace(">", "&gt;")
                )
                html = (
                    f"<span style='color:#64748B;'>[{ts_str}]</span> "
                    f"<span style='color:{color}; font-weight:600;'>[{sev_lbl}]</span> "
                    f"<span style='color:#E2E8F0;'>{safe_txt}</span>"
                )
                self.log_view.appendHtml(html)
            self._last_rendered_count = len(entries)

    def get_config(self) -> dict[str, Any]:
        return super().get_config()

    def apply_config(self, config: dict[str, Any]) -> None:
        super().apply_config(config)
