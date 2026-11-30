"""Configuration dialogs: Connection, Passthrough Guide, Widget Config, and Preset Manager."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import serial.tools.list_ports
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from mavlink_display.config import ConnectionConfig
from mavlink_display.mavlink.dialect import DialectCatalog
from mavlink_display.mavlink.store import SERIES_PALETTE, ChannelSpec, TelemetryStore
from mavlink_display.widgets.attitude_widget import AttitudeIndicatorWidget
from mavlink_display.widgets.base import BaseTelemetryWidget
from mavlink_display.widgets.gauge_widget import LinearGaugeWidget
from mavlink_display.widgets.plot_widget import TimeSeriesPlotWidget
from mavlink_display.widgets.table_widget import TelemetryTableWidget
from mavlink_display.widgets.value_card import ValueCardWidget
from mavlink_display.widgets.xy_plot_widget import XYPlotWidget


class ConnectionDialog(QDialog):
    """Configure MAVLink passthrough / direct connection or built-in Simulator."""

    MODES = [
        ("udpin", "UDP Listen — Passthrough / Forwarding (Recommended)"),
        ("udpout", "UDP Connect (Outbound)"),
        ("tcp", "TCP Client (Mission Planner Mirror / SITL)"),
        ("tcpin", "TCP Server (Listen)"),
        ("serial", "Serial COM Port (Direct Telemetry Radio / USB)"),
        ("simulator", "Built-in MAVLink Simulator (Offline Demo)"),
    ]

    def __init__(self, current: ConnectionConfig, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("MAVLink Connection Settings")
        self.setMinimumWidth(460)
        self._config = ConnectionConfig.from_dict(current.to_dict())

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.mode_combo = QComboBox()
        for key, label in self.MODES:
            self.mode_combo.addItem(label, key)
        idx = self.mode_combo.findData(current.mode)
        if idx >= 0:
            self.mode_combo.setCurrentIndex(idx)
        self.mode_combo.currentIndexChanged.connect(self._update_field_visibility)
        form.addRow("Transport:", self.mode_combo)

        self.host_edit = QLineEdit(current.host)
        self.host_edit.setPlaceholderText("0.0.0.0 for UDP Listen, 127.0.0.1 for local TCP")
        form.addRow("Host / IP:", self.host_edit)

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(int(current.port))
        form.addRow("Port:", self.port_spin)

        serial_row = QHBoxLayout()
        self.serial_combo = QComboBox()
        self.serial_combo.setEditable(True)
        self._populate_com_ports(current.serial_port)
        serial_row.addWidget(self.serial_combo, 1)
        refresh_btn = QPushButton("Refresh")
        refresh_btn.clicked.connect(lambda: self._populate_com_ports(self.serial_combo.currentText()))
        serial_row.addWidget(refresh_btn)
        self._serial_widget = QWidget()
        self._serial_widget.setLayout(serial_row)
        form.addRow("Serial Port:", self._serial_widget)

        self.baud_combo = QComboBox()
        self.baud_combo.setEditable(True)
        self.baud_combo.addItems(["57600", "115200", "230400", "460800", "921600", "9600"])
        self.baud_combo.setCurrentText(str(current.baudrate))
        form.addRow("Baud Rate:", self.baud_combo)

        self.dialect_combo = QComboBox()
        self.dialect_combo.addItems(list(DialectCatalog.SUPPORTED_DIALECTS))
        self.dialect_combo.setCurrentText(current.dialect)
        form.addRow("MAVLink Dialect:", self.dialect_combo)

        self.passive_cb = QCheckBox("Passive listener (recommended for QGC / Mission Planner passthrough)")
        self.passive_cb.setChecked(current.passive)
        self.passive_cb.setToolTip(
            "When checked, MavLinkDisplay does not transmit heartbeats or stream requests,\n"
            "preventing conflicts with QGroundControl or Mission Planner."
        )
        form.addRow("", self.passive_cb)

        self.rate_spin = QSpinBox()
        self.rate_spin.setRange(1, 50)
        self.rate_spin.setValue(int(current.request_rate_hz))
        self.rate_spin.setSuffix(" Hz")
        form.addRow("Stream Request Rate:", self.rate_spin)
        self.passive_cb.toggled.connect(lambda p: self.rate_spin.setEnabled(not p))
        self.rate_spin.setEnabled(not current.passive)

        layout.addLayout(form)

        tip = QLabel(
            "Tip: In QGC enable MAVLink Forwarding → 127.0.0.1:14551, then use UDP Listen on 0.0.0.0:14551."
        )
        tip.setWordWrap(True)
        tip.setStyleSheet("color: #94A3B8; font-size: 8.5pt; padding-top: 6px;")
        layout.addWidget(tip)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._form = form
        self._update_field_visibility()

    def _populate_com_ports(self, preferred: str) -> None:
        self.serial_combo.clear()
        ports = [p.device for p in serial.tools.list_ports.comports()]
        for p in ports:
            self.serial_combo.addItem(p)
        if preferred:
            if preferred not in ports:
                self.serial_combo.addItem(preferred)
            self.serial_combo.setCurrentText(preferred)

    def _update_field_visibility(self) -> None:
        mode = self.mode_combo.currentData()
        is_net = mode in ("udpin", "udpout", "tcp", "tcpin")
        is_serial = mode == "serial"
        is_sim = mode == "simulator"

        self.host_edit.setEnabled(is_net)
        self.port_spin.setEnabled(is_net)
        self._serial_widget.setEnabled(is_serial)
        self.baud_combo.setEnabled(is_serial)
        self.passive_cb.setEnabled(not is_sim)
        self.rate_spin.setEnabled((not is_sim) and (not self.passive_cb.isChecked()))

        if mode == "udpin" and self.host_edit.text().strip() == "":
            self.host_edit.setText("0.0.0.0")
        elif mode in ("udpout", "tcp") and self.host_edit.text().strip() == "0.0.0.0":
            self.host_edit.setText("127.0.0.1")

    def get_config(self) -> ConnectionConfig:
        try:
            baud = int(self.baud_combo.currentText().strip())
        except ValueError:
            baud = 57600
        return ConnectionConfig(
            mode=str(self.mode_combo.currentData()),
            host=self.host_edit.text().strip() or "0.0.0.0",
            port=int(self.port_spin.value()),
            serial_port=self.serial_combo.currentText().strip() or "COM3",
            baudrate=baud,
            dialect=self.dialect_combo.currentText(),
            passive=self.passive_cb.isChecked(),
            request_rate_hz=int(self.rate_spin.value()),
        )


class PassthroughGuideDialog(QDialog):
    """In-app instructions for QGroundControl and Mission Planner MAVLink Passthrough."""

    def __init__(self, port: int = 14551, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("QGC & Mission Planner Passthrough Setup Guide")
        self.resize(620, 460)

        layout = QVBoxLayout(self)
        browser = QTextBrowser()
        browser.setOpenExternalLinks(True)
        browser.setHtml(
            f"""
            <style>
                body {{ color: #E2E8F0; font-family: 'Segoe UI', sans-serif; font-size: 10pt; }}
                h2 {{ color: #38BDF8; margin-top: 12px; }}
                code {{ background: #1E293B; color: #FACC15; padding: 2px 5px; border-radius: 3px; font-family: Consolas; }}
                li {{ margin-bottom: 6px; }}
                .box {{ background: #111C31; border: 1px solid #334155; padding: 10px; border-radius: 6px; margin: 8px 0; }}
            </style>
            <h2>1. QGroundControl (QGC) — MAVLink Forwarding</h2>
            <div class="box">
            <ol>
                <li>Open <b>QGroundControl</b> → click the <b>Q</b> icon → <b>Application Settings</b> → <b>MAVLink</b>.</li>
                <li>Scroll to <b>MAVLink Forwarding</b> and check <b>Enable MAVLink Forwarding</b>.</li>
                <li>Set <b>Host name</b> to <code>127.0.0.1:{port}</code> (or your machine's IP if running on another PC).</li>
                <li>In <b>MavLinkDisplay</b>, choose <b>UDP Listen</b> on Host <code>0.0.0.0</code>, Port <code>{port}</code>, keep <b>Passive listener</b> checked, and click <b>Connect</b>.</li>
            </ol>
            </div>

            <h2>2. Mission Planner — MAVLink Passthrough / Mirror</h2>
            <div class="box">
            <ol>
                <li>Open <b>Mission Planner</b> and connect to your drone normally.</li>
                <li>Press <code>Ctrl + F</code> to open the hidden diagnostics panel, then click the <b>Mavlink</b> button.</li>
                <li>Select <b>UDP Client</b> (recommended) → click <b>Connect</b> → enter IP <code>127.0.0.1</code> and Port <code>{port}</code>.</li>
                <li>Ensure <b>Write Access</b> is unchecked if you want read-only passthrough.</li>
                <li>In <b>MavLinkDisplay</b>, connect with <b>UDP Listen</b> on <code>0.0.0.0:{port}</code>.</li>
            </ol>
            <p style="color:#94A3B8; font-size:9pt;">
                <i>Alternative (TCP):</i> In Mission Planner's <code>Ctrl+F → Mavlink</code> window, choose <b>TCP Host - 14550</b> (or port <code>5762</code>),
                then connect MavLinkDisplay using <b>TCP Client</b> to <code>127.0.0.1:14550</code>.
            </p>
            </div>

            <h2>3. Staying Visible Over QGC / Mission Planner</h2>
            <div class="box">
                Keep the <b>Pin On Top</b> button enabled in the toolbar. You can freely click QGC or Mission Planner to change flight modes,
                arm, or inspect the map while MavLinkDisplay stays floating above them until you minimize it.
            </div>
            """
        )
        layout.addWidget(browser, 1)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn, alignment=Qt.AlignmentFlag.AlignRight)


def _build_field_completer(store: TelemetryStore, parent: QWidget) -> QCompleter:
    live = set(store.list_live_field_paths())
    all_fields = sorted(live | set(store.catalog.list_all_field_paths()))
    completer = QCompleter(all_fields, parent)
    completer.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
    completer.setFilterMode(Qt.MatchFlag.MatchContains)
    return completer


class ChannelEditorDialog(QDialog):
    """Edit a single ChannelSpec (field, label, unit, scale/offset, rad→deg, formula, color)."""

    def __init__(self, spec: ChannelSpec, store: TelemetryStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Configure Telemetry Channel")
        self.setMinimumWidth(460)
        self._store = store
        self._color = spec.color or SERIES_PALETTE[0]

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.field_edit = QLineEdit(spec.field)
        self.field_edit.setPlaceholderText("e.g. ATTITUDE.roll or BATTERY_STATUS.voltages[0]")
        self.field_edit.setCompleter(_build_field_completer(store, self))
        self.field_edit.editingFinished.connect(self._auto_fill_unit)
        form.addRow("MAVLink Field:", self.field_edit)

        self.label_edit = QLineEdit(spec.label)
        self.label_edit.setPlaceholderText("Optional display label")
        form.addRow("Display Label:", self.label_edit)

        self.unit_edit = QLineEdit(spec.unit)
        self.unit_edit.setPlaceholderText("e.g. deg, V, m/s, %")
        form.addRow("Unit:", self.unit_edit)

        self.rad2deg_cb = QCheckBox("Convert radians → degrees")
        self.rad2deg_cb.setChecked(spec.rad_to_deg)
        form.addRow("", self.rad2deg_cb)

        self.scale_spin = QDoubleSpinBox()
        self.scale_spin.setRange(-1e9, 1e9)
        self.scale_spin.setDecimals(6)
        self.scale_spin.setValue(float(spec.scale))
        form.addRow("Scale Factor:", self.scale_spin)

        self.offset_spin = QDoubleSpinBox()
        self.offset_spin.setRange(-1e9, 1e9)
        self.offset_spin.setDecimals(6)
        self.offset_spin.setValue(float(spec.offset))
        form.addRow("Offset:", self.offset_spin)

        self.formula_edit = QLineEdit(spec.formula)
        self.formula_edit.setPlaceholderText("Optional: e.g. x / 1000.0 or SYS_STATUS.voltage_battery/1000 * SYS_STATUS.current_battery/100")
        form.addRow("Custom Formula:", self.formula_edit)

        # Color & line width
        style_row = QHBoxLayout()
        self.color_btn = QPushButton(self._color)
        self._update_color_btn()
        self.color_btn.clicked.connect(self._pick_color)
        style_row.addWidget(self.color_btn)

        self.width_spin = QDoubleSpinBox()
        self.width_spin.setRange(0.5, 8.0)
        self.width_spin.setSingleStep(0.5)
        self.width_spin.setValue(float(spec.line_width))
        self.width_spin.setSuffix(" px")
        style_row.addWidget(QLabel("Line Width:"))
        style_row.addWidget(self.width_spin)
        form.addRow("Appearance:", style_row)

        layout.addLayout(form)

        help_lbl = QLabel(
            "Formula functions: rad2deg, deg2rad, abs, sqrt, sin, cos, atan2, hypot, min, max, clamp. "
            "Use 'x' for the primary field or reference any MSG.field directly."
        )
        help_lbl.setWordWrap(True)
        help_lbl.setStyleSheet("color: #64748B; font-size: 8pt;")
        layout.addWidget(help_lbl)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _auto_fill_unit(self) -> None:
        fp = self.field_edit.text().strip()
        if not self.unit_edit.text().strip() and "." in fp:
            u = self._store.catalog.get_unit(fp)
            if u:
                self.unit_edit.setText(u)
        if not self.label_edit.text().strip() and "." in fp:
            self.label_edit.setText(fp.split(".", 1)[-1])

    def _pick_color(self) -> None:
        c = QColorDialog.getColor(QColor(self._color), self, "Pick Series Color")
        if c.isValid():
            self._color = c.name().upper()
            self._update_color_btn()

    def _update_color_btn(self) -> None:
        self.color_btn.setText(self._color)
        self.color_btn.setStyleSheet(
            f"background-color: {self._color}; color: #0B1120; font-weight: 700; border: 1px solid #94A3B8;"
        )

    def get_spec(self) -> ChannelSpec:
        return ChannelSpec(
            field=self.field_edit.text().strip(),
            label=self.label_edit.text().strip(),
            unit=self.unit_edit.text().strip(),
            scale=float(self.scale_spin.value()),
            offset=float(self.offset_spin.value()),
            rad_to_deg=self.rad2deg_cb.isChecked(),
            formula=self.formula_edit.text().strip(),
            color=self._color,
            line_width=float(self.width_spin.value()),
        )


def _optional_float_edit(val: float | None) -> QLineEdit:
    edit = QLineEdit("" if val is None else f"{val:g}")
    edit.setPlaceholderText("None")
    return edit


def _parse_optional_float(edit: QLineEdit) -> float | None:
    txt = edit.text().strip()
    if not txt:
        return None
    try:
        return float(txt)
    except ValueError:
        return None


class WidgetConfigDialog(QDialog):
    """Dynamic configuration dialog adapting to any BaseTelemetryWidget type."""

    def __init__(self, widget: BaseTelemetryWidget, store: TelemetryStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.widget = widget
        self.store = store
        self.setWindowTitle(f"Configure {widget.display_type_name}")
        self.setMinimumWidth(520)

        self._layout = QVBoxLayout(self)
        top_form = QFormLayout()
        self.title_edit = QLineEdit(widget.title)
        top_form.addRow("Panel Title:", self.title_edit)
        self._layout.addLayout(top_form)

        # Widget-specific sections
        self._channels: list[ChannelSpec] = []
        self._chan_list: QListWidget | None = None

        if isinstance(widget, TimeSeriesPlotWidget):
            self._build_plot_section(widget)
        elif isinstance(widget, TelemetryTableWidget):
            self._build_table_section(widget)
        elif isinstance(widget, ValueCardWidget):
            self._build_card_section(widget)
        elif isinstance(widget, LinearGaugeWidget):
            self._build_gauge_section(widget)
        elif isinstance(widget, AttitudeIndicatorWidget):
            self._build_attitude_section(widget)
        elif isinstance(widget, XYPlotWidget):
            self._build_xy_section(widget)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self._layout.addWidget(buttons)

    def _add_channel_list_editor(self, channels: list[ChannelSpec]) -> None:
        self._channels = [ChannelSpec.from_dict(c.to_dict()) for c in channels]
        grp = QGroupBox("Subscribed MAVLink Channels")
        gl = QVBoxLayout(grp)

        self._chan_list = QListWidget()
        self._chan_list.setMinimumHeight(140)
        self._chan_list.itemDoubleClicked.connect(lambda _: self._edit_selected_channel())
        gl.addWidget(self._chan_list)

        btns = QHBoxLayout()
        b_add = QPushButton("+ Add Channel")
        b_edit = QPushButton("Edit")
        b_del = QPushButton("Remove")
        b_add.clicked.connect(self._add_channel)
        b_edit.clicked.connect(self._edit_selected_channel)
        b_del.clicked.connect(self._remove_selected_channel)
        btns.addWidget(b_add)
        btns.addWidget(b_edit)
        btns.addWidget(b_del)
        btns.addStretch(1)
        gl.addLayout(btns)

        self._layout.addWidget(grp)
        self._refresh_channel_list()

    def _refresh_channel_list(self) -> None:
        if self._chan_list is None:
            return
        self._chan_list.clear()
        for ch in self._channels:
            extra = f" [{ch.unit}]" if ch.unit else ""
            if ch.formula:
                extra += f"  = {ch.formula}"
            item = QListWidgetItem(f"{ch.display_name()}  ({ch.field}){extra}")
            item.setForeground(QColor(ch.color or "#E2E8F0"))
            self._chan_list.addItem(item)

    def _add_channel(self) -> None:
        color = SERIES_PALETTE[len(self._channels) % len(SERIES_PALETTE)]
        dlg = ChannelEditorDialog(ChannelSpec(field="", color=color), self.store, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            spec = dlg.get_spec()
            if spec.field or spec.formula:
                self._channels.append(spec)
                self._refresh_channel_list()

    def _edit_selected_channel(self) -> None:
        if self._chan_list is None:
            return
        row = self._chan_list.currentRow()
        if row < 0 or row >= len(self._channels):
            return
        dlg = ChannelEditorDialog(self._channels[row], self.store, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._channels[row] = dlg.get_spec()
            self._refresh_channel_list()

    def _remove_selected_channel(self) -> None:
        if self._chan_list is None:
            return
        row = self._chan_list.currentRow()
        if 0 <= row < len(self._channels):
            self._channels.pop(row)
            self._refresh_channel_list()

    def _build_plot_section(self, w: TimeSeriesPlotWidget) -> None:
        self._add_channel_list_editor(w.channels)

        grp = QGroupBox("Plot Axes & Window")
        form = QFormLayout(grp)

        self.win_spin = QDoubleSpinBox()
        self.win_spin.setRange(2.0, 3600.0)
        self.win_spin.setValue(w.window_seconds)
        self.win_spin.setSuffix(" s")
        form.addRow("Time Window:", self.win_spin)

        self.ylabel_edit = QLineEdit(w.y_label)
        form.addRow("Y-Axis Label:", self.ylabel_edit)

        self.autoy_cb = QCheckBox("Auto-scale Y axis")
        self.autoy_cb.setChecked(w.auto_y)
        form.addRow("", self.autoy_cb)

        self.ymin_spin = QDoubleSpinBox()
        self.ymin_spin.setRange(-1e9, 1e9)
        self.ymin_spin.setValue(w.y_min)
        self.ymax_spin = QDoubleSpinBox()
        self.ymax_spin.setRange(-1e9, 1e9)
        self.ymax_spin.setValue(w.y_max)

        yr = QHBoxLayout()
        yr.addWidget(QLabel("Min:"))
        yr.addWidget(self.ymin_spin)
        yr.addWidget(QLabel("Max:"))
        yr.addWidget(self.ymax_spin)
        form.addRow("Manual Y Range:", yr)

        self.grid_cb = QCheckBox("Show Grid")
        self.grid_cb.setChecked(w.show_grid)
        form.addRow("", self.grid_cb)

        self._layout.addWidget(grp)

    def _build_table_section(self, w: TelemetryTableWidget) -> None:
        self._add_channel_list_editor(w.channels)
        form = QFormLayout()
        self.dec_spin = QSpinBox()
        self.dec_spin.setRange(0, 6)
        self.dec_spin.setValue(w.decimals)
        form.addRow("Decimal Places:", self.dec_spin)
        self._layout.addLayout(form)

    def _build_single_channel_group(self, ch: ChannelSpec) -> None:
        self._single_ch = ChannelSpec.from_dict(ch.to_dict())
        grp = QGroupBox("Telemetry Source")
        hl = QHBoxLayout(grp)
        self._single_ch_lbl = QLabel(self._format_single_ch())
        hl.addWidget(self._single_ch_lbl, 1)
        edit_btn = QPushButton("Edit Channel...")
        edit_btn.clicked.connect(self._edit_single_channel)
        hl.addWidget(edit_btn)
        self._layout.addWidget(grp)

    def _format_single_ch(self) -> str:
        c = self._single_ch
        src = c.field or c.formula or "(unassigned)"
        return f"{c.display_name()}  ←  {src}  [{c.unit}]"

    def _edit_single_channel(self) -> None:
        dlg = ChannelEditorDialog(self._single_ch, self.store, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._single_ch = dlg.get_spec()
            self._single_ch_lbl.setText(self._format_single_ch())

    def _build_thresholds_group(
        self,
        warn_low: float | None,
        crit_low: float | None,
        warn_high: float | None,
        crit_high: float | None,
    ) -> None:
        grp = QGroupBox("Color Alert Thresholds (Optional)")
        form = QFormLayout(grp)
        self.crit_low_ed = _optional_float_edit(crit_low)
        self.warn_low_ed = _optional_float_edit(warn_low)
        self.warn_high_ed = _optional_float_edit(warn_high)
        self.crit_high_ed = _optional_float_edit(crit_high)

        row_low = QHBoxLayout()
        row_low.addWidget(QLabel("Warn ≤"))
        row_low.addWidget(self.warn_low_ed)
        row_low.addWidget(QLabel("Crit ≤"))
        row_low.addWidget(self.crit_low_ed)
        form.addRow("Low Alerts:", row_low)

        row_hi = QHBoxLayout()
        row_hi.addWidget(QLabel("Warn ≥"))
        row_hi.addWidget(self.warn_high_ed)
        row_hi.addWidget(QLabel("Crit ≥"))
        row_hi.addWidget(self.crit_high_ed)
        form.addRow("High Alerts:", row_hi)
        self._layout.addWidget(grp)

    def _build_card_section(self, w: ValueCardWidget) -> None:
        self._build_single_channel_group(w.channel)
        grp = QGroupBox("Display")
        form = QFormLayout(grp)
        self.dec_spin = QSpinBox()
        self.dec_spin.setRange(0, 6)
        self.dec_spin.setValue(w.decimals)
        form.addRow("Decimal Places:", self.dec_spin)

        self.spark_cb = QCheckBox("Show inline sparkline trend")
        self.spark_cb.setChecked(w.show_sparkline)
        form.addRow("", self.spark_cb)
        self._layout.addWidget(grp)

        self._build_thresholds_group(w.warn_low, w.crit_low, w.warn_high, w.crit_high)

    def _build_gauge_section(self, w: LinearGaugeWidget) -> None:
        self._build_single_channel_group(w.channel)
        grp = QGroupBox("Gauge Range")
        form = QFormLayout(grp)

        self.gmin_spin = QDoubleSpinBox()
        self.gmin_spin.setRange(-1e9, 1e9)
        self.gmin_spin.setValue(w.min_val)
        self.gmax_spin = QDoubleSpinBox()
        self.gmax_spin.setRange(-1e9, 1e9)
        self.gmax_spin.setValue(w.max_val)

        r = QHBoxLayout()
        r.addWidget(QLabel("Min:"))
        r.addWidget(self.gmin_spin)
        r.addWidget(QLabel("Max:"))
        r.addWidget(self.gmax_spin)
        form.addRow("Scale:", r)

        self.dec_spin = QSpinBox()
        self.dec_spin.setRange(0, 6)
        self.dec_spin.setValue(w.decimals)
        form.addRow("Decimals:", self.dec_spin)

        self.vert_cb = QCheckBox("Vertical bar orientation")
        self.vert_cb.setChecked(w.vertical)
        form.addRow("", self.vert_cb)
        self._layout.addWidget(grp)

        self._build_thresholds_group(w.warn_low, w.crit_low, w.warn_high, w.crit_high)

    def _build_attitude_section(self, w: AttitudeIndicatorWidget) -> None:
        grp = QGroupBox("Attitude Field Bindings")
        form = QFormLayout(grp)
        comp = _build_field_completer(self.store, self)
        self.roll_ed = QLineEdit(w.roll_channel.field)
        self.pitch_ed = QLineEdit(w.pitch_channel.field)
        self.yaw_ed = QLineEdit(w.yaw_channel.field)
        for ed in (self.roll_ed, self.pitch_ed, self.yaw_ed):
            ed.setCompleter(comp)
        self.att_rad_cb = QCheckBox("Inputs are in radians (convert to degrees)")
        self.att_rad_cb.setChecked(w.roll_channel.rad_to_deg)
        form.addRow("Roll Field:", self.roll_ed)
        form.addRow("Pitch Field:", self.pitch_ed)
        form.addRow("Yaw / Heading Field:", self.yaw_ed)
        form.addRow("", self.att_rad_cb)
        self._layout.addWidget(grp)

    def _build_xy_section(self, w: XYPlotWidget) -> None:
        self._x_ch = ChannelSpec.from_dict(w.x_channel.to_dict())
        self._y_ch = ChannelSpec.from_dict(w.y_channel.to_dict())

        grp = QGroupBox("X & Y Channels")
        form = QFormLayout(grp)

        x_row = QHBoxLayout()
        self._x_lbl = QLabel(f"{self._x_ch.display_name()} ({self._x_ch.field})")
        xb = QPushButton("Edit X...")
        xb.clicked.connect(self._edit_x)
        x_row.addWidget(self._x_lbl, 1)
        x_row.addWidget(xb)
        form.addRow("X Axis:", x_row)

        y_row = QHBoxLayout()
        self._y_lbl = QLabel(f"{self._y_ch.display_name()} ({self._y_ch.field})")
        yb = QPushButton("Edit Y...")
        yb.clicked.connect(self._edit_y)
        y_row.addWidget(self._y_lbl, 1)
        y_row.addWidget(yb)
        form.addRow("Y Axis:", y_row)

        self.xy_win_spin = QDoubleSpinBox()
        self.xy_win_spin.setRange(5.0, 3600.0)
        self.xy_win_spin.setValue(w.window_seconds)
        self.xy_win_spin.setSuffix(" s")
        form.addRow("Trail Window:", self.xy_win_spin)

        self.xy_aspect_cb = QCheckBox("Lock 1:1 equal aspect ratio")
        self.xy_aspect_cb.setChecked(w.equal_aspect)
        form.addRow("", self.xy_aspect_cb)
        self._layout.addWidget(grp)

    def _edit_x(self) -> None:
        dlg = ChannelEditorDialog(self._x_ch, self.store, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._x_ch = dlg.get_spec()
            self._x_lbl.setText(f"{self._x_ch.display_name()} ({self._x_ch.field})")

    def _edit_y(self) -> None:
        dlg = ChannelEditorDialog(self._y_ch, self.store, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._y_ch = dlg.get_spec()
            self._y_lbl.setText(f"{self._y_ch.display_name()} ({self._y_ch.field})")

    def get_updated_config(self) -> dict[str, Any]:
        cfg = self.widget.get_config()
        cfg["title"] = self.title_edit.text().strip() or self.widget.display_type_name

        if isinstance(self.widget, TimeSeriesPlotWidget):
            cfg["channels"] = [c.to_dict() for c in self._channels]
            cfg["window_seconds"] = float(self.win_spin.value())
            cfg["y_label"] = self.ylabel_edit.text().strip()
            cfg["auto_y"] = self.autoy_cb.isChecked()
            cfg["y_min"] = float(self.ymin_spin.value())
            cfg["y_max"] = float(self.ymax_spin.value())
            cfg["show_grid"] = self.grid_cb.isChecked()
        elif isinstance(self.widget, TelemetryTableWidget):
            cfg["channels"] = [c.to_dict() for c in self._channels]
            cfg["decimals"] = int(self.dec_spin.value())
        elif isinstance(self.widget, ValueCardWidget):
            cfg["channel"] = self._single_ch.to_dict()
            cfg["decimals"] = int(self.dec_spin.value())
            cfg["show_sparkline"] = self.spark_cb.isChecked()
            cfg["warn_low"] = _parse_optional_float(self.warn_low_ed)
            cfg["crit_low"] = _parse_optional_float(self.crit_low_ed)
            cfg["warn_high"] = _parse_optional_float(self.warn_high_ed)
            cfg["crit_high"] = _parse_optional_float(self.crit_high_ed)
        elif isinstance(self.widget, LinearGaugeWidget):
            cfg["channel"] = self._single_ch.to_dict()
            cfg["min_val"] = float(self.gmin_spin.value())
            cfg["max_val"] = float(self.gmax_spin.value())
            cfg["decimals"] = int(self.dec_spin.value())
            cfg["vertical"] = self.vert_cb.isChecked()
            cfg["warn_low"] = _parse_optional_float(self.warn_low_ed)
            cfg["crit_low"] = _parse_optional_float(self.crit_low_ed)
            cfg["warn_high"] = _parse_optional_float(self.warn_high_ed)
            cfg["crit_high"] = _parse_optional_float(self.crit_high_ed)
        elif isinstance(self.widget, AttitudeIndicatorWidget):
            rad = self.att_rad_cb.isChecked()
            cfg["roll_channel"] = ChannelSpec(field=self.roll_ed.text().strip(), label="Roll", unit="deg", rad_to_deg=rad).to_dict()
            cfg["pitch_channel"] = ChannelSpec(field=self.pitch_ed.text().strip(), label="Pitch", unit="deg", rad_to_deg=rad).to_dict()
            cfg["yaw_channel"] = ChannelSpec(field=self.yaw_ed.text().strip(), label="Yaw", unit="deg", rad_to_deg=rad).to_dict()
        elif isinstance(self.widget, XYPlotWidget):
            cfg["x_channel"] = self._x_ch.to_dict()
            cfg["y_channel"] = self._y_ch.to_dict()
            cfg["window_seconds"] = float(self.xy_win_spin.value())
            cfg["equal_aspect"] = self.xy_aspect_cb.isChecked()
        return cfg


class PresetManagerDialog(QDialog):
    """Manage saved dashboard presets: Load, Rename, Duplicate, Delete, Import, Export."""

    def __init__(self, preset_manager: Any, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.pm = preset_manager
        self.selected_to_load: str | None = None
        self.setWindowTitle("Manage Telemetry Presets")
        self.resize(440, 340)

        layout = QVBoxLayout(self)
        self.list_widget = QListWidget()
        self.list_widget.itemDoubleClicked.connect(self._load_selected)
        layout.addWidget(self.list_widget, 1)

        row1 = QHBoxLayout()
        b_load = QPushButton("Load")
        b_load.setObjectName("primaryBtn")
        b_dup = QPushButton("Duplicate")
        b_ren = QPushButton("Rename")
        b_del = QPushButton("Delete")
        b_del.setObjectName("dangerBtn")

        b_load.clicked.connect(self._load_selected)
        b_dup.clicked.connect(self._duplicate_selected)
        b_ren.clicked.connect(self._rename_selected)
        b_del.clicked.connect(self._delete_selected)

        for b in (b_load, b_dup, b_ren, b_del):
            row1.addWidget(b)
        layout.addLayout(row1)

        row2 = QHBoxLayout()
        b_imp = QPushButton("Import JSON...")
        b_exp = QPushButton("Export JSON...")
        b_close = QPushButton("Close")
        b_imp.clicked.connect(self._import_json)
        b_exp.clicked.connect(self._export_json)
        b_close.clicked.connect(self.accept)
        row2.addWidget(b_imp)
        row2.addWidget(b_exp)
        row2.addStretch(1)
        row2.addWidget(b_close)
        layout.addLayout(row2)

        self._refresh()

    def _refresh(self) -> None:
        self.list_widget.clear()
        for name in self.pm.list_presets():
            self.list_widget.addItem(name)

    def _current_name(self) -> str | None:
        item = self.list_widget.currentItem()
        return item.text() if item is not None else None

    def _load_selected(self) -> None:
        name = self._current_name()
        if name:
            self.selected_to_load = name
            self.accept()

    def _duplicate_selected(self) -> None:
        name = self._current_name()
        if not name:
            return
        new_name, ok = QInputDialog.getText(self, "Duplicate Preset", "New preset name:", text=f"{name} Copy")
        if ok and new_name.strip():
            data = self.pm.load_preset(name)
            data["name"] = new_name.strip()
            self.pm.save_preset(new_name.strip(), data)
            self._refresh()

    def _rename_selected(self) -> None:
        name = self._current_name()
        if not name:
            return
        new_name, ok = QInputDialog.getText(self, "Rename Preset", "New name:", text=name)
        if ok and new_name.strip() and new_name.strip() != name:
            data = self.pm.load_preset(name)
            data["name"] = new_name.strip()
            self.pm.save_preset(new_name.strip(), data)
            self.pm.delete_preset(name)
            self._refresh()

    def _delete_selected(self) -> None:
        name = self._current_name()
        if not name:
            return
        reply = QMessageBox.question(
            self,
            "Delete Preset",
            f"Delete preset '{name}'?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.pm.delete_preset(name)
            self._refresh()

    def _import_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Preset JSON", "", "JSON Files (*.json)")
        if not path:
            return
        try:
            self.pm.import_preset(Path(path))
            self._refresh()
        except Exception as exc:
            QMessageBox.warning(self, "Import Failed", str(exc))

    def _export_json(self) -> None:
        name = self._current_name()
        if not name:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Export Preset JSON", f"{name}.json", "JSON Files (*.json)")
        if not path:
            return
        try:
            self.pm.export_preset(name, Path(path))
        except Exception as exc:
            QMessageBox.warning(self, "Export Failed", str(exc))
