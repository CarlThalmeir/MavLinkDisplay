"""Thread-safe telemetry store, ring buffers, channel specs, and safe formula evaluation."""

from __future__ import annotations

import ast
import math
import operator
import re
import threading
import time
from collections import deque
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
from pymavlink import mavutil

from mavlink_display.mavlink.dialect import DialectCatalog

# Pre-defined crisp high-contrast color palette for dark GCS plots
SERIES_PALETTE = [
    "#38BDF8",  # Sky cyan
    "#F97316",  # Vivid orange
    "#22C55E",  # Emerald green
    "#A855F7",  # Purple
    "#FACC15",  # Amber yellow
    "#EC4899",  # Pink
    "#14B8A6",  # Teal
    "#EF4444",  # Red
    "#818CF8",  # Indigo
    "#84CC16",  # Lime
]

# Safe AST functions for custom telemetry expressions
_SAFE_FUNCS: dict[str, Any] = {
    "abs": abs,
    "min": min,
    "max": max,
    "round": round,
    "sqrt": math.sqrt,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "asin": math.asin,
    "acos": math.acos,
    "atan": math.atan,
    "atan2": math.atan2,
    "hypot": math.hypot,
    "rad2deg": math.degrees,
    "deg2rad": math.radians,
    "degrees": math.degrees,
    "radians": math.radians,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "clamp": lambda v, lo, hi: max(lo, min(hi, v)),
}

_SAFE_CONSTS: dict[str, float] = {
    "pi": math.pi,
    "e": math.e,
}

_SAFE_BIN_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}

_SAFE_UNARY_OPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}

# Match MAVLink references like ATTITUDE.roll, BATTERY_STATUS.voltages[0], NAMED_VALUE_FLOAT.temp_1
_FIELD_REF_RE = re.compile(r"\b([A-Z][A-Z0-9_]*\.[A-Za-z0-9_]+(?:\[\d+\])?)\b")


def evaluate_formula(
    formula: str,
    resolver: Any,
    x_value: float | None = None,
) -> float | None:
    """Safely evaluate a telemetry expression like 'rad2deg(ATTITUDE.roll)' or 'x / 1000.0'."""
    expr = formula.strip()
    if not expr:
        return x_value

    env: dict[str, float] = dict(_SAFE_CONSTS)
    if x_value is not None:
        env["x"] = float(x_value)

    # Replace MSG.field[idx] tokens with safe variable names
    idx = 0
    token_map: dict[str, str] = {}

    def _replace(match: re.Match[str]) -> str:
        nonlocal idx
        ref = match.group(1)
        if ref not in token_map:
            var = f"__v{idx}"
            idx += 1
            val = resolver(ref)
            if val is None:
                raise ValueError(f"Missing field {ref}")
            env[var] = float(val)
            token_map[ref] = var
        return token_map[ref]

    try:
        rewritten = _FIELD_REF_RE.sub(_replace, expr)
        tree = ast.parse(rewritten, mode="eval")
        result = _eval_ast(tree.body, env)
        if result is None or not math.isfinite(float(result)):
            return None
        return float(result)
    except Exception:
        return None


def _eval_ast(node: ast.AST, env: dict[str, float]) -> float:
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float)):
            return float(node.value)
        raise ValueError("Unsupported constant")
    if isinstance(node, ast.Name):
        if node.id in env:
            return env[node.id]
        raise ValueError(f"Unknown variable: {node.id}")
    if isinstance(node, ast.UnaryOp):
        op_fn = _SAFE_UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError("Unsupported unary operator")
        return float(op_fn(_eval_ast(node.operand, env)))
    if isinstance(node, ast.BinOp):
        op_fn = _SAFE_BIN_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError("Unsupported binary operator")
        return float(op_fn(_eval_ast(node.left, env), _eval_ast(node.right, env)))
    if isinstance(node, ast.Call):
        if not isinstance(node.func, ast.Name) or node.func.id not in _SAFE_FUNCS:
            raise ValueError("Unsupported function call")
        fn = _SAFE_FUNCS[node.func.id]
        args = [_eval_ast(arg, env) for arg in node.args]
        return float(fn(*args))
    raise ValueError(f"Unsupported AST node: {type(node).__name__}")


@dataclass
class ChannelSpec:
    """Configurable subscription to a MAVLink field or derived formula."""

    field: str  # e.g. "ATTITUDE.roll", "BATTERY_STATUS.voltages[0]", "NAMED_VALUE_FLOAT.myvar"
    label: str = ""
    unit: str = ""
    scale: float = 1.0
    offset: float = 0.0
    rad_to_deg: bool = False
    formula: str = ""  # Optional formula using 'x' or MSG.field references
    color: str = "#38BDF8"
    line_width: float = 2.0
    sysid: int | None = None
    compid: int | None = None

    def display_name(self) -> str:
        return self.label.strip() if self.label.strip() else self.field

    def transform(self, raw_val: float) -> float:
        val = float(raw_val)
        if self.rad_to_deg:
            val = math.degrees(val)
        return val * self.scale + self.offset

    def transform_array(self, arr: np.ndarray) -> np.ndarray:
        out = arr.astype(np.float64, copy=True)
        if self.rad_to_deg:
            out = np.degrees(out)
        if self.scale != 1.0:
            out *= self.scale
        if self.offset != 0.0:
            out += self.offset
        return out

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ChannelSpec:
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        return cls(**valid)


@dataclass
class MessageRecord:
    sysid: int
    compid: int
    msg_name: str
    msg_id: int
    fields: dict[str, Any]
    count: int = 0
    last_time: float = 0.0
    rate_hz: float = 0.0


@dataclass
class VehicleState:
    sysid: int
    compid: int
    mav_type: int = 0
    autopilot: int = 0
    base_mode: int = 0
    custom_mode: int = 0
    system_status: int = 0
    flight_mode: str = "UNKNOWN"
    armed: bool = False
    last_heartbeat: float = 0.0
    last_seen: float = 0.0


@dataclass
class StatusTextEntry:
    timestamp: float
    sysid: int
    compid: int
    severity: int
    text: str


class TimeSeriesBuffer:
    """Bounded circular buffer for (timestamp, float_value) telemetry samples."""

    def __init__(self, maxlen: int = 12000) -> None:
        self.times: deque[float] = deque(maxlen=maxlen)
        self.values: deque[float] = deque(maxlen=maxlen)
        self.min_val: float = math.inf
        self.max_val: float = -math.inf

    def append(self, ts: float, val: float) -> None:
        self.times.append(ts)
        self.values.append(val)
        if val < self.min_val:
            self.min_val = val
        if val > self.max_val:
            self.max_val = val

    def clear(self) -> None:
        self.times.clear()
        self.values.clear()
        self.min_val = math.inf
        self.max_val = -math.inf

    def get_window(self, window_seconds: float, now: float | None = None) -> tuple[np.ndarray, np.ndarray]:
        if not self.times:
            return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
        t_arr = np.fromiter(self.times, dtype=np.float64, count=len(self.times))
        v_arr = np.fromiter(self.values, dtype=np.float64, count=len(self.values))
        if window_seconds > 0:
            ref = now if now is not None else t_arr[-1]
            cutoff = ref - window_seconds
            idx = int(np.searchsorted(t_arr, cutoff, side="left"))
            if idx > 0:
                t_arr = t_arr[idx:]
                v_arr = v_arr[idx:]
        return t_arr, v_arr


class TelemetryStore:
    """Thread-safe central repository for live MAVLink telemetry and rolling history."""

    def __init__(self, catalog: DialectCatalog, max_history_points: int = 12000) -> None:
        self.catalog = catalog
        self.max_history_points = max_history_points
        self._lock = threading.RLock()
        self.start_time = time.monotonic()

        # Keyed by (sysid, compid) -> msg_name -> MessageRecord
        self._messages: dict[tuple[int, int], dict[str, MessageRecord]] = {}
        # Rate calculation timestamps: (sysid, compid, msg_name) -> deque[float]
        self._msg_timestamps: dict[tuple[int, int, str], deque[float]] = {}
        # Time series buffers: (sysid, compid, field_path) -> TimeSeriesBuffer
        self._series: dict[tuple[int, int, str], TimeSeriesBuffer] = {}
        # Latest scalar/raw field values: (sysid, compid, field_path) -> (ts, Any)
        self._latest: dict[tuple[int, int, str], tuple[float, Any]] = {}
        # Vehicles map: (sysid, compid) -> VehicleState
        self._vehicles: dict[tuple[int, int], VehicleState] = {}
        # STATUSTEXT ring buffer
        self._statustexts: deque[StatusTextEntry] = deque(maxlen=500)
        # Global packet timestamps for overall link rate
        self._all_pkt_times: deque[float] = deque(maxlen=2000)
        self.total_packets: int = 0

    def reset(self) -> None:
        with self._lock:
            self.start_time = time.monotonic()
            self._messages.clear()
            self._msg_timestamps.clear()
            self._series.clear()
            self._latest.clear()
            self._vehicles.clear()
            self._statustexts.clear()
            self._all_pkt_times.clear()
            self.total_packets = 0

    def set_catalog(self, catalog: DialectCatalog) -> None:
        with self._lock:
            self.catalog = catalog

    def ingest_message(self, msg: Any, timestamp: float | None = None) -> tuple[int, int, str] | None:
        """Ingest a pymavlink message object into the store."""
        msg_type = msg.get_type()
        if not msg_type or msg_type == "BAD_DATA":
            return None

        now = timestamp if timestamp is not None else time.monotonic()
        rel_t = now - self.start_time
        sysid = int(msg.get_srcSystem())
        compid = int(msg.get_srcComponent())
        msg_id = int(msg.get_msgId())
        raw_dict = msg.to_dict()
        raw_dict.pop("mavpackettype", None)

        vehicle_key = (sysid, compid)

        with self._lock:
            self.total_packets += 1
            self._all_pkt_times.append(now)

            # Track vehicle
            vstate = self._vehicles.get(vehicle_key)
            if vstate is None:
                vstate = VehicleState(sysid=sysid, compid=compid)
                self._vehicles[vehicle_key] = vstate
            vstate.last_seen = now

            if msg_type == "HEARTBEAT":
                vstate.mav_type = int(raw_dict.get("type", 0))
                vstate.autopilot = int(raw_dict.get("autopilot", 0))
                vstate.base_mode = int(raw_dict.get("base_mode", 0))
                vstate.custom_mode = int(raw_dict.get("custom_mode", 0))
                vstate.system_status = int(raw_dict.get("system_status", 0))
                vstate.armed = bool(vstate.base_mode & mavutil.mavlink.MAV_MODE_FLAG_SAFETY_ARMED)
                try:
                    vstate.flight_mode = str(mavutil.mode_string_v10(msg))
                except Exception:
                    vstate.flight_mode = f"MODE_{vstate.custom_mode}"
                vstate.last_heartbeat = now

            elif msg_type == "STATUSTEXT":
                raw_text = raw_dict.get("text", "")
                if isinstance(raw_text, (bytes, bytearray)):
                    text = raw_text.decode("utf-8", errors="replace").rstrip("\x00")
                else:
                    text = str(raw_text).rstrip("\x00")
                self._statustexts.append(
                    StatusTextEntry(
                        timestamp=time.time(),
                        sysid=sysid,
                        compid=compid,
                        severity=int(raw_dict.get("severity", 6)),
                        text=text,
                    )
                )

            # Handle NAMED_VALUE_FLOAT / NAMED_VALUE_INT cleanly just like QGC Inspector
            store_msg_name = msg_type
            expanded_fields: dict[str, Any] = {}

            if msg_type in ("NAMED_VALUE_FLOAT", "NAMED_VALUE_INT"):
                raw_name = raw_dict.get("name", "")
                if isinstance(raw_name, (bytes, bytearray)):
                    var_name = raw_name.decode("utf-8", errors="replace").rstrip("\x00").strip()
                else:
                    var_name = str(raw_name).rstrip("\x00").strip()
                val = raw_dict.get("value")
                if var_name:
                    # Merge into NAMED_VALUE_FLOAT record so all custom variables appear together!
                    expanded_fields[var_name] = val
                expanded_fields["time_boot_ms"] = raw_dict.get("time_boot_ms", 0)
            else:
                for fname, fval in raw_dict.items():
                    if isinstance(fval, (bytes, bytearray)):
                        expanded_fields[fname] = fval.decode("utf-8", errors="replace").rstrip("\x00")
                    elif isinstance(fval, (list, tuple)):
                        for idx, elem in enumerate(fval):
                            expanded_fields[f"{fname}[{idx}]"] = elem
                    else:
                        expanded_fields[fname] = fval

            # Update MessageRecord and Hz rate
            v_msgs = self._messages.setdefault(vehicle_key, {})
            rec = v_msgs.get(store_msg_name)
            ts_key = (sysid, compid, store_msg_name)
            ts_q = self._msg_timestamps.get(ts_key)
            if ts_q is None:
                ts_q = deque(maxlen=60)
                self._msg_timestamps[ts_key] = ts_q
            ts_q.append(now)

            rate_hz = 0.0
            if len(ts_q) >= 2:
                dt = ts_q[-1] - ts_q[0]
                if dt > 1e-6:
                    rate_hz = (len(ts_q) - 1) / dt

            if rec is None:
                rec = MessageRecord(
                    sysid=sysid,
                    compid=compid,
                    msg_name=store_msg_name,
                    msg_id=msg_id,
                    fields=dict(expanded_fields),
                    count=1,
                    last_time=now,
                    rate_hz=rate_hz,
                )
                v_msgs[store_msg_name] = rec
            else:
                if msg_type in ("NAMED_VALUE_FLOAT", "NAMED_VALUE_INT"):
                    rec.fields.update(expanded_fields)
                else:
                    rec.fields = expanded_fields
                rec.count += 1
                rec.last_time = now
                rec.rate_hz = rate_hz

            # Record scalar values & time series
            for fname, fval in expanded_fields.items():
                field_path = f"{store_msg_name}.{fname}"
                skey = (sysid, compid, field_path)
                self._latest[skey] = (rel_t, fval)

                if isinstance(fval, (int, float)) and not isinstance(fval, bool):
                    fv = float(fval)
                    if math.isfinite(fv):
                        buf = self._series.get(skey)
                        if buf is None:
                            buf = TimeSeriesBuffer(maxlen=self.max_history_points)
                            self._series[skey] = buf
                        buf.append(rel_t, fv)

        return (sysid, compid, store_msg_name)

    def _resolve_vehicle(
        self,
        sysid: int | None,
        compid: int | None,
        active_vehicle: tuple[int, int] | None,
    ) -> tuple[int, int] | None:
        if sysid is not None and compid is not None:
            return (sysid, compid)
        if active_vehicle is not None and active_vehicle in self._messages:
            return active_vehicle
        if not self._vehicles:
            return None
        # Prefer a vehicle with a heartbeat, otherwise most recently seen
        with_hb = [v for v in self._vehicles.values() if v.last_heartbeat > 0]
        if with_hb:
            best = max(with_hb, key=lambda v: v.last_heartbeat)
            return (best.sysid, best.compid)
        best = max(self._vehicles.values(), key=lambda v: v.last_seen)
        return (best.sysid, best.compid)

    def get_raw_value(
        self,
        field_path: str,
        active_vehicle: tuple[int, int] | None = None,
        sysid: int | None = None,
        compid: int | None = None,
    ) -> tuple[float, Any] | None:
        """Return (rel_time, raw_value) for MSG.field across active or matching vehicle."""
        with self._lock:
            vkey = self._resolve_vehicle(sysid, compid, active_vehicle)
            if vkey is not None:
                entry = self._latest.get((vkey[0], vkey[1], field_path))
                if entry is not None:
                    return entry
            # Fallback: search any vehicle that has this field
            for (sid, cid, fp), entry in self._latest.items():
                if fp == field_path:
                    if sysid is not None and sid != sysid:
                        continue
                    if compid is not None and cid != compid:
                        continue
                    return entry
            return None

    def evaluate_channel_latest(
        self,
        spec: ChannelSpec,
        active_vehicle: tuple[int, int] | None = None,
    ) -> tuple[float, float | str] | None:
        """Return (rel_time, transformed_value) for a ChannelSpec (supports formulas)."""
        with self._lock:
            if spec.formula.strip():
                base_entry = self.get_raw_value(spec.field, active_vehicle, spec.sysid, spec.compid)
                base_x = (
                    float(base_entry[1])
                    if base_entry is not None and isinstance(base_entry[1], (int, float))
                    else None
                )
                ts = base_entry[0] if base_entry is not None else (time.monotonic() - self.start_time)

                def _resolver(ref: str) -> float | None:
                    item = self.get_raw_value(ref, active_vehicle, spec.sysid, spec.compid)
                    if item is not None and isinstance(item[1], (int, float)):
                        return float(item[1])
                    return None

                val = evaluate_formula(spec.formula, _resolver, x_value=base_x)
                if val is None:
                    return None
                return (ts, spec.transform(val))

            entry = self.get_raw_value(spec.field, active_vehicle, spec.sysid, spec.compid)
            if entry is None:
                return None
            ts, raw_val = entry
            if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
                return (ts, spec.transform(float(raw_val)))
            return (ts, str(raw_val))

    def get_channel_series(
        self,
        spec: ChannelSpec,
        window_seconds: float,
        active_vehicle: tuple[int, int] | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Return (t_array, v_array) for a ChannelSpec within the rolling time window."""
        with self._lock:
            buf = self._find_series_buffer(spec.field, active_vehicle, spec.sysid, spec.compid)

            if not spec.formula.strip():
                if buf is None:
                    return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
                t_arr, v_arr = buf.get_window(window_seconds)
                if len(v_arr) == 0:
                    return t_arr, v_arr
                return t_arr, spec.transform_array(v_arr)

            # Formula series: align on primary field timestamps (or first referenced field)
            refs = list(dict.fromkeys(_FIELD_REF_RE.findall(spec.formula)))
            primary_buf = buf
            if primary_buf is None and refs:
                primary_buf = self._find_series_buffer(refs[0], active_vehicle, spec.sysid, spec.compid)
            if primary_buf is None:
                return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)

            t_arr, base_v = primary_buf.get_window(window_seconds)
            if len(t_arr) == 0:
                return t_arr, np.empty(0, dtype=np.float64)

            # Pre-interpolate all referenced fields onto t_arr
            ref_arrays: dict[str, np.ndarray] = {}
            anchor_t = float(t_arr[-1])
            for ref in refs:
                rbuf = self._find_series_buffer(ref, active_vehicle, spec.sysid, spec.compid)
                if rbuf is None:
                    return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
                rt, rv = rbuf.get_window(window_seconds + 5.0, now=anchor_t)
                if len(rt) == 0:
                    return np.empty(0, dtype=np.float64), np.empty(0, dtype=np.float64)
                ref_arrays[ref] = np.interp(t_arr, rt, rv)

            out_vals = np.empty(len(t_arr), dtype=np.float64)
            valid_mask = np.ones(len(t_arr), dtype=bool)
            for i in range(len(t_arr)):
                x_v = float(base_v[i]) if buf is not None else None

                def _res(ref_name: str, idx_i: int = i) -> float | None:
                    arr = ref_arrays.get(ref_name)
                    return float(arr[idx_i]) if arr is not None else None

                ev = evaluate_formula(spec.formula, _res, x_value=x_v)
                if ev is None:
                    valid_mask[i] = False
                    out_vals[i] = np.nan
                else:
                    out_vals[i] = spec.transform(ev)

            return t_arr[valid_mask], out_vals[valid_mask]

    def _find_series_buffer(
        self,
        field_path: str,
        active_vehicle: tuple[int, int] | None,
        sysid: int | None,
        compid: int | None,
    ) -> TimeSeriesBuffer | None:
        vkey = self._resolve_vehicle(sysid, compid, active_vehicle)
        if vkey is not None:
            buf = self._series.get((vkey[0], vkey[1], field_path))
            if buf is not None:
                return buf
        for (sid, cid, fp), buf in self._series.items():
            if fp == field_path:
                if sysid is not None and sid != sysid:
                    continue
                if compid is not None and cid != compid:
                    continue
                return buf
        return None

    def get_message_rate(
        self,
        field_path: str,
        active_vehicle: tuple[int, int] | None = None,
    ) -> float:
        if "." not in field_path:
            return 0.0
        msg_name = field_path.split(".", 1)[0]
        with self._lock:
            vkey = self._resolve_vehicle(None, None, active_vehicle)
            if vkey is not None:
                rec = self._messages.get(vkey, {}).get(msg_name)
                if rec is not None:
                    return rec.rate_hz
            for msgs in self._messages.values():
                if msg_name in msgs:
                    return msgs[msg_name].rate_hz
            return 0.0

    def get_snapshot(
        self,
        vehicle_filter: tuple[int, int] | None = None,
    ) -> dict[tuple[int, int], dict[str, MessageRecord]]:
        """Shallow thread-safe snapshot of live messages for the Inspector tree."""
        now = time.monotonic()
        with self._lock:
            out: dict[tuple[int, int], dict[str, MessageRecord]] = {}
            for vkey, msgs in self._messages.items():
                if vehicle_filter is not None and vkey != vehicle_filter:
                    continue
                vcopy: dict[str, MessageRecord] = {}
                for mname, rec in msgs.items():
                    # Decay displayed Hz to 0 if message hasn't arrived in > 3 seconds
                    rate = rec.rate_hz if (now - rec.last_time) < 3.0 else 0.0
                    vcopy[mname] = MessageRecord(
                        sysid=rec.sysid,
                        compid=rec.compid,
                        msg_name=rec.msg_name,
                        msg_id=rec.msg_id,
                        fields=dict(rec.fields),
                        count=rec.count,
                        last_time=rec.last_time,
                        rate_hz=rate,
                    )
                out[vkey] = vcopy
            return out

    def get_vehicles(self) -> list[VehicleState]:
        with self._lock:
            return sorted(self._vehicles.values(), key=lambda v: (v.sysid, v.compid))

    def get_active_vehicle_state(
        self,
        active_vehicle: tuple[int, int] | None = None,
    ) -> VehicleState | None:
        with self._lock:
            vkey = self._resolve_vehicle(None, None, active_vehicle)
            if vkey is None:
                return None
            return self._vehicles.get(vkey)

    def get_statustexts(self) -> list[StatusTextEntry]:
        with self._lock:
            return list(self._statustexts)

    def clear_statustexts(self) -> None:
        with self._lock:
            self._statustexts.clear()

    def get_link_rate_hz(self) -> float:
        now = time.monotonic()
        with self._lock:
            if len(self._all_pkt_times) < 2:
                return 0.0
            if now - self._all_pkt_times[-1] > 3.0:
                return 0.0
            # Count packets in last 2 seconds
            cutoff = now - 2.0
            count = 0
            oldest = now
            for t in reversed(self._all_pkt_times):
                if t < cutoff:
                    break
                count += 1
                oldest = t
            dt = max(now - oldest, 0.25)
            return count / dt

    def list_live_field_paths(self) -> list[str]:
        with self._lock:
            return sorted({fp for (_, _, fp) in self._latest.keys()})
