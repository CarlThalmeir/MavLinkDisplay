"""MAVLink dialect introspection for full message, field, unit, and enum metadata."""

from __future__ import annotations

import importlib
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class FieldMeta:
    name: str
    field_type: str
    array_length: int = 0
    unit: str = ""
    enum_name: str = ""
    display: str = ""  # e.g. "bitmask"

    @property
    def is_numeric(self) -> bool:
        return self.field_type != "char"


@dataclass(frozen=True)
class MessageMeta:
    msg_id: int
    name: str
    fields: tuple[FieldMeta, ...] = field(default_factory=tuple)

    def field_map(self) -> dict[str, FieldMeta]:
        return {f.name: f for f in self.fields}


class DialectCatalog:
    """Loads a pymavlink v20 dialect and exposes metadata for every MAVLink message."""

    SUPPORTED_DIALECTS = ("ardupilotmega", "common", "all")

    def __init__(self, dialect_name: str = "ardupilotmega") -> None:
        self.dialect_name = dialect_name if dialect_name in self.SUPPORTED_DIALECTS else "ardupilotmega"
        self.module = self._load_module(self.dialect_name)
        self.messages: dict[str, MessageMeta] = {}
        self.messages_by_id: dict[int, MessageMeta] = {}
        self.enums: dict[str, dict[int, str]] = {}
        self._build_catalog()

    @staticmethod
    def _load_module(dialect_name: str) -> Any:
        try:
            return importlib.import_module(f"pymavlink.dialects.v20.{dialect_name}")
        except Exception:
            return importlib.import_module("pymavlink.dialects.v20.ardupilotmega")

    def _build_catalog(self) -> None:
        raw_enums = getattr(self.module, "enums", {})
        for enum_name, entries in raw_enums.items():
            mapping: dict[int, str] = {}
            for val, entry in entries.items():
                entry_name = getattr(entry, "name", str(entry))
                # Strip enum prefix if long and redundant? Keep full official MAVLink name for clarity.
                mapping[int(val)] = entry_name
            self.enums[enum_name] = mapping

        mavlink_map = getattr(self.module, "mavlink_map", {})
        for msg_id, cls in mavlink_map.items():
            msg_name = getattr(cls, "msgname", None) or getattr(cls, "name", f"MSG_{msg_id}")
            fieldnames = getattr(cls, "fieldnames", [])
            fieldtypes = getattr(cls, "fieldtypes", [])
            array_lengths = getattr(cls, "array_lengths", [])
            units_map = getattr(cls, "fieldunits_by_name", {}) or {}
            enums_map = getattr(cls, "fieldenums_by_name", {}) or {}
            displays_map = getattr(cls, "fielddisplays_by_name", {}) or {}

            fields: list[FieldMeta] = []
            for idx, fname in enumerate(fieldnames):
                ftype = fieldtypes[idx] if idx < len(fieldtypes) else ""
                arr_len = array_lengths[idx] if idx < len(array_lengths) else 0
                fields.append(
                    FieldMeta(
                        name=fname,
                        field_type=ftype,
                        array_length=int(arr_len or 0),
                        unit=str(units_map.get(fname, "") or ""),
                        enum_name=str(enums_map.get(fname, "") or ""),
                        display=str(displays_map.get(fname, "") or ""),
                    )
                )

            meta = MessageMeta(msg_id=int(msg_id), name=str(msg_name), fields=tuple(fields))
            self.messages[meta.name] = meta
            self.messages_by_id[meta.msg_id] = meta

    def get_message(self, msg_name: str) -> MessageMeta | None:
        return self.messages.get(msg_name)

    def get_field_meta(self, msg_name: str, field_name: str) -> FieldMeta | None:
        # Handle array indexing e.g. voltages[0] -> voltages
        base_field = field_name.split("[", 1)[0]
        msg = self.messages.get(msg_name)
        if not msg:
            return None
        for f in msg.fields:
            if f.name == base_field:
                return f
        return None

    def get_unit(self, field_path: str) -> str:
        """Return MAVLink unit string for 'MSG_NAME.field' if defined in dialect."""
        if "." not in field_path:
            return ""
        msg_name, field_name = field_path.split(".", 1)
        meta = self.get_field_meta(msg_name, field_name)
        return meta.unit if meta else ""

    def format_enum_value(self, msg_name: str, field_name: str, value: Any) -> str | None:
        """Decode enum or bitmask value to a readable string if applicable."""
        if not isinstance(value, int):
            return None
        fmeta = self.get_field_meta(msg_name, field_name)
        if not fmeta or not fmeta.enum_name:
            return None
        enum_map = self.enums.get(fmeta.enum_name)
        if not enum_map:
            return None

        if fmeta.display == "bitmask":
            active = [name for bit, name in enum_map.items() if bit > 0 and (value & bit) == bit]
            if not active:
                return f"{value} (NONE)"
            if len(active) <= 3:
                return f"{value} ({' | '.join(active)})"
            return f"{value} ({len(active)} flags)"

        if value in enum_map:
            return f"{value} ({enum_map[value]})"
        return None

    def list_all_field_paths(self) -> list[str]:
        """Return sorted list of all MSG.field paths across the dialect for autocomplete."""
        paths: list[str] = []
        for msg_name in sorted(self.messages.keys()):
            msg = self.messages[msg_name]
            for f in msg.fields:
                if f.field_type == "char":
                    paths.append(f"{msg_name}.{f.name}")
                elif f.array_length > 0:
                    paths.append(f"{msg_name}.{f.name}[0]")
                else:
                    paths.append(f"{msg_name}.{f.name}")
        return paths
