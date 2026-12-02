"""JSON preset serialization, built-in starter presets, and preset management."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from mavlink_display.config import PRESETS_DIR, ensure_directories
from mavlink_display.mavlink.store import SERIES_PALETTE


def _slugify(name: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9_\- ]+", "", name).strip().lower()
    slug = re.sub(r"[\s\-]+", "_", slug)
    return slug or "preset"


def builtin_presets() -> list[dict[str, Any]]:
    """Return built-in starter presets designed for ArduPilot & PX4 GCS workflows."""
    return [
        {
            "version": 1,
            "name": "Flight Overview",
            "description": "Attitude HUD, battery & flight KPIs, live altitude/speed plot, and STATUSTEXT console.",
            "always_on_top": True,
            "opacity": 1.0,
            "widgets": [
                {
                    "id": "w_hud",
                    "type": "attitude",
                    "title": "Attitude HUD",
                    "dock_area": "left",
                    "roll_channel": {"field": "ATTITUDE.roll", "label": "Roll", "unit": "deg", "rad_to_deg": True},
                    "pitch_channel": {"field": "ATTITUDE.pitch", "label": "Pitch", "unit": "deg", "rad_to_deg": True},
                    "yaw_channel": {"field": "ATTITUDE.yaw", "label": "Yaw", "unit": "deg", "rad_to_deg": True},
                },
                {
                    "id": "w_bat_v",
                    "type": "value_card",
                    "title": "Battery Voltage",
                    "dock_area": "top",
                    "channel": {
                        "field": "SYS_STATUS.voltage_battery",
                        "label": "Battery Voltage",
                        "unit": "V",
                        "scale": 0.001,
                        "color": "#22C55E",
                    },
                    "decimals": 2,
                    "show_sparkline": True,
                    "warn_low": 21.6,
                    "crit_low": 20.4,
                },
                {
                    "id": "w_alt",
                    "type": "value_card",
                    "title": "Relative Altitude",
                    "dock_area": "top",
                    "split_with": "w_bat_v",
                    "split_orientation": "horizontal",
                    "channel": {
                        "field": "GLOBAL_POSITION_INT.relative_alt",
                        "label": "Rel Alt",
                        "unit": "m",
                        "scale": 0.001,
                        "color": "#38BDF8",
                    },
                    "decimals": 1,
                    "show_sparkline": True,
                },
                {
                    "id": "w_gspd",
                    "type": "value_card",
                    "title": "Ground Speed",
                    "dock_area": "top",
                    "split_with": "w_alt",
                    "split_orientation": "horizontal",
                    "channel": {
                        "field": "VFR_HUD.groundspeed",
                        "label": "Groundspeed",
                        "unit": "m/s",
                        "color": "#F97316",
                    },
                    "decimals": 1,
                    "show_sparkline": True,
                },
                {
                    "id": "w_plot_flight",
                    "type": "time_plot",
                    "title": "Altitude & Climb Rate",
                    "dock_area": "right",
                    "window_seconds": 45.0,
                    "auto_y": True,
                    "channels": [
                        {
                            "field": "GLOBAL_POSITION_INT.relative_alt",
                            "label": "Rel Alt",
                            "unit": "m",
                            "scale": 0.001,
                            "color": SERIES_PALETTE[0],
                            "line_width": 2.0,
                        },
                        {
                            "field": "VFR_HUD.climb",
                            "label": "Climb Rate",
                            "unit": "m/s",
                            "color": SERIES_PALETTE[1],
                            "line_width": 1.8,
                        },
                        {
                            "field": "VFR_HUD.groundspeed",
                            "label": "Groundspeed",
                            "unit": "m/s",
                            "color": SERIES_PALETTE[2],
                            "line_width": 1.8,
                        },
                    ],
                },
                {
                    "id": "w_status",
                    "type": "status_log",
                    "title": "Flight Status & STATUSTEXT",
                    "dock_area": "bottom",
                    "split_with": "w_hud",
                    "split_orientation": "vertical",
                },
                {
                    "id": "w_thr",
                    "type": "gauge",
                    "title": "Throttle",
                    "dock_area": "bottom",
                    "split_with": "w_plot_flight",
                    "split_orientation": "vertical",
                    "channel": {
                        "field": "VFR_HUD.throttle",
                        "label": "Throttle",
                        "unit": "%",
                        "color": "#38BDF8",
                    },
                    "min_val": 0.0,
                    "max_val": 100.0,
                    "decimals": 0,
                    "warn_high": 80.0,
                    "crit_high": 92.0,
                },
            ],
        },
        {
            "version": 1,
            "name": "PID & Attitude Tuning",
            "description": "Roll/Pitch/Yaw angles, angular rates, vibration levels, and local XY flight track.",
            "always_on_top": True,
            "opacity": 1.0,
            "widgets": [
                {
                    "id": "w_att_angles",
                    "type": "time_plot",
                    "title": "Attitude Angles (Roll / Pitch)",
                    "dock_area": "top",
                    "window_seconds": 30.0,
                    "auto_y": True,
                    "y_label": "deg",
                    "channels": [
                        {
                            "field": "ATTITUDE.roll",
                            "label": "Roll",
                            "unit": "deg",
                            "rad_to_deg": True,
                            "color": SERIES_PALETTE[0],
                            "line_width": 2.0,
                        },
                        {
                            "field": "ATTITUDE.pitch",
                            "label": "Pitch",
                            "unit": "deg",
                            "rad_to_deg": True,
                            "color": SERIES_PALETTE[1],
                            "line_width": 2.0,
                        },
                    ],
                },
                {
                    "id": "w_att_rates",
                    "type": "time_plot",
                    "title": "Angular Rates (Roll / Pitch / Yaw)",
                    "dock_area": "bottom",
                    "split_with": "w_att_angles",
                    "split_orientation": "vertical",
                    "window_seconds": 30.0,
                    "auto_y": True,
                    "y_label": "deg/s",
                    "channels": [
                        {
                            "field": "ATTITUDE.rollspeed",
                            "label": "Roll Rate",
                            "unit": "deg/s",
                            "rad_to_deg": True,
                            "color": SERIES_PALETTE[0],
                        },
                        {
                            "field": "ATTITUDE.pitchspeed",
                            "label": "Pitch Rate",
                            "unit": "deg/s",
                            "rad_to_deg": True,
                            "color": SERIES_PALETTE[1],
                        },
                        {
                            "field": "ATTITUDE.yawspeed",
                            "label": "Yaw Rate",
                            "unit": "deg/s",
                            "rad_to_deg": True,
                            "color": SERIES_PALETTE[2],
                        },
                    ],
                },
                {
                    "id": "w_vibe",
                    "type": "time_plot",
                    "title": "Vibration (X / Y / Z)",
                    "dock_area": "right",
                    "window_seconds": 30.0,
                    "auto_y": True,
                    "y_label": "m/s²",
                    "channels": [
                        {"field": "VIBRATION.vibration_x", "label": "Vibe X", "unit": "m/s²", "color": SERIES_PALETTE[0]},
                        {"field": "VIBRATION.vibration_y", "label": "Vibe Y", "unit": "m/s²", "color": SERIES_PALETTE[1]},
                        {"field": "VIBRATION.vibration_z", "label": "Vibe Z", "unit": "m/s²", "color": SERIES_PALETTE[7]},
                    ],
                },
                {
                    "id": "w_xy_track",
                    "type": "xy_plot",
                    "title": "Local NED Flight Track",
                    "dock_area": "right",
                    "split_with": "w_vibe",
                    "split_orientation": "vertical",
                    "window_seconds": 60.0,
                    "equal_aspect": True,
                    "x_channel": {"field": "LOCAL_POSITION_NED.y", "label": "East", "unit": "m", "color": "#38BDF8"},
                    "y_channel": {"field": "LOCAL_POSITION_NED.x", "label": "North", "unit": "m", "color": "#38BDF8"},
                },
            ],
        },
        {
            "version": 1,
            "name": "Power & GPS Diagnostics",
            "description": "Battery voltage, current, computed power (W), cell voltages, GPS fix & EKF variances.",
            "always_on_top": True,
            "opacity": 1.0,
            "widgets": [
                {
                    "id": "w_pwr_v",
                    "type": "value_card",
                    "title": "Pack Voltage",
                    "dock_area": "top",
                    "channel": {
                        "field": "SYS_STATUS.voltage_battery",
                        "label": "Pack Voltage",
                        "unit": "V",
                        "scale": 0.001,
                        "color": "#22C55E",
                    },
                    "decimals": 2,
                    "warn_low": 21.6,
                    "crit_low": 20.4,
                },
                {
                    "id": "w_pwr_a",
                    "type": "value_card",
                    "title": "Current Draw",
                    "dock_area": "top",
                    "split_with": "w_pwr_v",
                    "split_orientation": "horizontal",
                    "channel": {
                        "field": "SYS_STATUS.current_battery",
                        "label": "Current",
                        "unit": "A",
                        "scale": 0.01,
                        "color": "#F97316",
                    },
                    "decimals": 1,
                    "warn_high": 45.0,
                    "crit_high": 65.0,
                },
                {
                    "id": "w_pwr_w",
                    "type": "value_card",
                    "title": "Computed Power",
                    "dock_area": "top",
                    "split_with": "w_pwr_a",
                    "split_orientation": "horizontal",
                    "channel": {
                        "field": "SYS_STATUS.voltage_battery",
                        "label": "Power",
                        "unit": "W",
                        "formula": "(SYS_STATUS.voltage_battery / 1000.0) * (SYS_STATUS.current_battery / 100.0)",
                        "color": "#A855F7",
                    },
                    "decimals": 0,
                },
                {
                    "id": "w_bat_rem",
                    "type": "gauge",
                    "title": "Battery Remaining",
                    "dock_area": "left",
                    "channel": {
                        "field": "SYS_STATUS.battery_remaining",
                        "label": "SoC",
                        "unit": "%",
                        "color": "#22C55E",
                    },
                    "min_val": 0.0,
                    "max_val": 100.0,
                    "decimals": 0,
                    "warn_low": 30.0,
                    "crit_low": 15.0,
                },
                {
                    "id": "w_gps_table",
                    "type": "table",
                    "title": "GPS & EKF Health",
                    "dock_area": "left",
                    "split_with": "w_bat_rem",
                    "split_orientation": "vertical",
                    "decimals": 2,
                    "channels": [
                        {"field": "GPS_RAW_INT.fix_type", "label": "GPS Fix", "unit": ""},
                        {"field": "GPS_RAW_INT.satellites_visible", "label": "Satellites", "unit": ""},
                        {"field": "GPS_RAW_INT.eph", "label": "HDOP", "unit": "", "scale": 0.01},
                        {"field": "EKF_STATUS_REPORT.velocity_variance", "label": "EKF Vel Var", "unit": ""},
                        {"field": "EKF_STATUS_REPORT.pos_horiz_variance", "label": "EKF PosH Var", "unit": ""},
                        {"field": "EKF_STATUS_REPORT.compass_variance", "label": "EKF Compass Var", "unit": ""},
                        {"field": "RC_CHANNELS.rssi", "label": "RC RSSI", "unit": ""},
                    ],
                },
                {
                    "id": "w_pwr_plot",
                    "type": "time_plot",
                    "title": "Voltage & Current History",
                    "dock_area": "right",
                    "window_seconds": 60.0,
                    "auto_y": True,
                    "channels": [
                        {
                            "field": "SYS_STATUS.voltage_battery",
                            "label": "Voltage",
                            "unit": "V",
                            "scale": 0.001,
                            "color": SERIES_PALETTE[2],
                        },
                        {
                            "field": "SYS_STATUS.current_battery",
                            "label": "Current",
                            "unit": "A",
                            "scale": 0.01,
                            "color": SERIES_PALETTE[1],
                        },
                    ],
                },
            ],
        },
    ]


class PresetManager:
    """Manages saving, loading, listing, importing, and exporting JSON dashboard presets."""

    def __init__(self, presets_dir: Path | None = None) -> None:
        self.presets_dir = presets_dir or PRESETS_DIR
        self.presets_dir.mkdir(parents=True, exist_ok=True)
        self.ensure_builtin_presets()

    def ensure_builtin_presets(self) -> None:
        existing = list(self.presets_dir.glob("*.json"))
        if existing:
            return
        for preset in builtin_presets():
            self.save_preset(preset["name"], preset)

    def _path_for_name(self, name: str) -> Path:
        # Check if an existing JSON already has this exact display name
        for p in self.presets_dir.glob("*.json"):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("name") == name:
                    return p
            except Exception:
                continue
        return self.presets_dir / f"{_slugify(name)}.json"

    def list_presets(self) -> list[str]:
        names: list[str] = []
        for p in sorted(self.presets_dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                names.append(str(data.get("name") or p.stem))
            except Exception:
                continue
        return sorted(names, key=str.lower)

    def load_preset(self, name: str) -> dict[str, Any]:
        path = self._path_for_name(name)
        if not path.exists():
            raise FileNotFoundError(f"Preset '{name}' not found.")
        return json.loads(path.read_text(encoding="utf-8"))

    def save_preset(self, name: str, data: dict[str, Any]) -> Path:
        ensure_directories()
        self.presets_dir.mkdir(parents=True, exist_ok=True)
        payload = dict(data)
        payload["version"] = int(data.get("version", 2))
        payload["name"] = name
        path = self._path_for_name(name)
        path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        return path

    def delete_preset(self, name: str) -> bool:
        path = self._path_for_name(name)
        if path.exists():
            path.unlink()
            return True
        return False

    def import_preset(self, src_path: Path) -> str:
        data = json.loads(src_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or "widgets" not in data:
            raise ValueError("Invalid preset JSON: missing 'widgets' field.")
        name = str(data.get("name") or src_path.stem)
        self.save_preset(name, data)
        return name

    def export_preset(self, name: str, dst_path: Path) -> None:
        data = self.load_preset(name)
        dst_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
