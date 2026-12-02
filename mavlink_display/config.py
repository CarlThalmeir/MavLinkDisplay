"""Application paths and persistent user settings."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
PRESETS_DIR = ROOT_DIR / "presets"
SETTINGS_FILE = ROOT_DIR / "settings.json"


@dataclass
class ConnectionConfig:
    mode: str = "udpin"  # udpin, udpout, tcp, tcpin, serial, simulator
    host: str = "0.0.0.0"
    port: int = 14551
    serial_port: str = "COM3"
    baudrate: int = 57600
    dialect: str = "ardupilotmega"  # ardupilotmega, common, all
    passive: bool = True  # Passive passthrough listener by default
    request_rate_hz: int = 4

    def to_connection_string(self) -> str:
        if self.mode == "udpin":
            return f"udpin:{self.host}:{self.port}"
        if self.mode == "udpout":
            return f"udpout:{self.host}:{self.port}"
        if self.mode == "tcp":
            return f"tcp:{self.host}:{self.port}"
        if self.mode == "tcpin":
            return f"tcpin:{self.host}:{self.port}"
        if self.mode == "serial":
            return self.serial_port
        return "simulator://demo"

    def display_label(self) -> str:
        if self.mode == "simulator":
            return "Simulator (Demo)"
        if self.mode == "serial":
            return f"{self.serial_port} @ {self.baudrate}"
        return f"{self.mode.upper()} {self.host}:{self.port}"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ConnectionConfig:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class AppSettings:
    always_on_top: bool = True
    opacity: float = 1.0
    last_preset: str = "Flight Overview"
    inspector_visible: bool = True
    ui_refresh_hz: int = 25
    inspector_refresh_hz: int = 8
    max_history_points: int = 12000
    window_rect: dict[str, Any] | None = None
    connection: ConnectionConfig = field(default_factory=ConnectionConfig)

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["connection"] = self.connection.to_dict()
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AppSettings:
        conn_data = data.get("connection", {})
        conn = ConnectionConfig.from_dict(conn_data) if isinstance(conn_data, dict) else ConnectionConfig()
        kwargs = {
            k: v
            for k, v in data.items()
            if k in cls.__dataclass_fields__ and k != "connection"
        }
        return cls(connection=conn, **kwargs)


def ensure_directories() -> None:
    PRESETS_DIR.mkdir(parents=True, exist_ok=True)


def load_settings() -> AppSettings:
    ensure_directories()
    if not SETTINGS_FILE.exists():
        return AppSettings()
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        return AppSettings.from_dict(raw)
    except Exception:
        return AppSettings()


def save_settings(settings: AppSettings) -> None:
    ensure_directories()
    SETTINGS_FILE.write_text(
        json.dumps(settings.to_dict(), indent=2),
        encoding="utf-8",
    )
