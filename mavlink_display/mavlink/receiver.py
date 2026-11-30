"""Background MAVLink receiver supporting UDP, TCP, and Serial passthrough streams."""

from __future__ import annotations

import os
import threading
import time
from typing import Any

from PySide6.QtCore import QObject, Signal
from pymavlink import mavutil

from mavlink_display.config import ConnectionConfig
from mavlink_display.mavlink.store import TelemetryStore


class MavlinkReceiver(QObject):
    """Receives live MAVLink messages on a background thread and writes to TelemetryStore."""

    connection_changed = Signal(bool, str)  # (connected, status_message)
    error_occurred = Signal(str)

    def __init__(self, store: TelemetryStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self._thread: threading.Thread | None = None
        self._stop_event = threading.Event()
        self._conn: Any = None
        self._config: ConnectionConfig | None = None
        self._is_running = False

    @property
    def is_running(self) -> bool:
        return self._is_running

    def start(self, config: ConnectionConfig) -> None:
        self.stop()
        self._config = config
        self._stop_event.clear()
        self._is_running = True
        self._thread = threading.Thread(
            target=self._run_loop,
            args=(config,),
            name="MavlinkReceiverThread",
            daemon=True,
        )
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        conn = self._conn
        self._conn = None
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        if self._is_running:
            self._is_running = False
            self.connection_changed.emit(False, "Disconnected")

    def _run_loop(self, config: ConnectionConfig) -> None:
        os.environ["MAVLINK20"] = "1"
        conn_str = config.to_connection_string()
        kwargs: dict[str, Any] = {
            "dialect": config.dialect,
            "source_system": 254,
            "source_component": 190,
            "autoreconnect": True,
        }
        if config.mode == "serial":
            kwargs["baud"] = int(config.baudrate)

        try:
            self.connection_changed.emit(True, f"Listening on {config.display_label()}...")
            conn = mavutil.mavlink_connection(conn_str, **kwargs)
            self._conn = conn
        except Exception as exc:
            self._is_running = False
            self.error_occurred.emit(f"Failed to open {conn_str}: {exc}")
            self.connection_changed.emit(False, "Connection failed")
            return

        # For udpout, send a single GCS heartbeat if active mode is enabled so target knows our address
        if config.mode == "udpout" and not config.passive:
            self._send_gcs_heartbeat(conn)

        last_stream_req = 0.0
        requested_targets: set[tuple[int, int]] = set()
        got_first_packet = False

        try:
            while not self._stop_event.is_set():
                try:
                    msg = conn.recv_match(blocking=True, timeout=0.2)
                except Exception as exc:
                    if self._stop_event.is_set():
                        break
                    # Transient socket timeout or reset
                    time.sleep(0.1)
                    continue

                if msg is None:
                    continue

                res = self.store.ingest_message(msg)
                if res is None:
                    continue

                if not got_first_packet:
                    got_first_packet = True
                    self.connection_changed.emit(True, f"Connected ({config.display_label()})")

                # Optional active stream request (disabled by default for passthrough safety)
                if not config.passive:
                    sysid, compid, msg_type = res
                    now = time.monotonic()
                    if msg_type == "HEARTBEAT" and (sysid, compid) not in requested_targets:
                        requested_targets.add((sysid, compid))
                        self._request_data_streams(conn, sysid, compid, config.request_rate_hz)
                    if now - last_stream_req > 2.0:
                        last_stream_req = now
                        self._send_gcs_heartbeat(conn)
        except Exception as exc:
            if not self._stop_event.is_set():
                self.error_occurred.emit(f"MAVLink receiver error: {exc}")
        finally:
            try:
                conn.close()
            except Exception:
                pass
            self._conn = None
            self._is_running = False
            if not self._stop_event.is_set():
                self.connection_changed.emit(False, "Disconnected")

    @staticmethod
    def _send_gcs_heartbeat(conn: Any) -> None:
        try:
            conn.mav.heartbeat_send(
                mavutil.mavlink.MAV_TYPE_GCS,
                mavutil.mavlink.MAV_AUTOPILOT_INVALID,
                0,
                0,
                0,
            )
        except Exception:
            pass

    @staticmethod
    def _request_data_streams(conn: Any, target_sys: int, target_comp: int, rate_hz: int) -> None:
        try:
            conn.mav.request_data_stream_send(
                target_sys,
                target_comp,
                mavutil.mavlink.MAV_DATA_STREAM_ALL,
                max(1, int(rate_hz)),
                1,
            )
        except Exception:
            pass
