"""Built-in realistic MAVLink telemetry simulator for offline layout design and testing."""

from __future__ import annotations

import math
import random
import threading
import time

from PySide6.QtCore import QObject, Signal
from pymavlink.dialects.v20 import ardupilotmega as mavlink2

from mavlink_display.mavlink.store import TelemetryStore


class MavlinkSimulator(QObject):
    """Generates authentic pymavlink v2 messages simulating a quadcopter mission."""

    connection_changed = Signal(bool, str)

    def __init__(self, store: TelemetryStore, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._is_running = False

    @property
    def is_running(self) -> bool:
        return self._is_running

    def start(self) -> None:
        self.stop()
        self._stop_event.clear()
        self._is_running = True
        self._thread = threading.Thread(
            target=self._run_loop,
            name="MavlinkSimulatorThread",
            daemon=True,
        )
        self._thread.start()
        self.connection_changed.emit(True, "Simulator (Demo Vehicle 1:1)")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        self._thread = None
        if self._is_running:
            self._is_running = False
            self.connection_changed.emit(False, "Disconnected")

    def _stamp(self, msg: mavlink2.MAVLink_message, sysid: int = 1, compid: int = 1) -> mavlink2.MAVLink_message:
        msg._header.srcSystem = sysid
        msg._header.srcComponent = compid
        return msg

    def _run_loop(self) -> None:
        t0 = time.monotonic()
        tick = 0
        # Base GPS coordinates (Munich area)
        lat0 = 48.1351
        lon0 = 11.5820
        status_messages = [
            (6, "EKF3 IMU0 is using GPS"),
            (6, "Flight mode changed to AUTO"),
            (5, "Reached waypoint #2"),
            (6, "Battery monitor: 6S LiPo healthy"),
            (4, "Vibration slightly elevated on Z axis"),
            (6, "Mission cruise nominal"),
        ]
        status_idx = 0

        # Emit an immediate initial burst so all widgets populate instantly
        self._emit_status(status_messages[0][0], "Simulator connected - ArduCopter V4.5 (Demo)")

        # Internal state for simulated DEBUG_FLOAT_ARRAY step-response signal
        dbg_response = 0.0
        dbg_vel = 0.0

        while not self._stop_event.is_set():
            now = time.monotonic()
            t = now - t0
            boot_ms = int(t * 1000) & 0xFFFFFFFF

            # Figure-8 horizontal trajectory
            omega = 0.14
            north = 45.0 * math.sin(omega * t)
            east = 28.0 * math.sin(2.0 * omega * t)
            vn = 45.0 * omega * math.cos(omega * t)
            ve = 56.0 * omega * math.cos(2.0 * omega * t)
            groundspeed = math.hypot(vn, ve)
            heading_rad = math.atan2(ve, vn)
            heading_deg = (math.degrees(heading_rad) + 360.0) % 360.0

            alt_rel = 25.0 + 12.0 * math.sin(0.09 * t) + 1.5 * math.sin(0.5 * t)
            climb = 12.0 * 0.09 * math.cos(0.09 * t) + 0.75 * math.cos(0.5 * t)

            roll = 0.22 * math.sin(0.65 * t) + 0.03 * random.gauss(0, 1)
            pitch = -0.14 * math.cos(0.42 * t) + 0.02 * random.gauss(0, 1)
            yaw = math.atan2(math.sin(heading_rad), math.cos(heading_rad))
            rollspeed = 0.22 * 0.65 * math.cos(0.65 * t) + 0.05 * random.gauss(0, 1)
            pitchspeed = 0.14 * 0.42 * math.sin(0.42 * t) + 0.04 * random.gauss(0, 1)
            yawspeed = 0.18 * math.cos(0.28 * t)

            # 20 Hz: ATTITUDE + LOCAL_POSITION_NED + VIBRATION
            self.store.ingest_message(
                self._stamp(
                    mavlink2.MAVLink_attitude_message(
                        boot_ms, roll, pitch, yaw, rollspeed, pitchspeed, yawspeed
                    )
                ),
                now,
            )

            self.store.ingest_message(
                self._stamp(
                    mavlink2.MAVLink_local_position_ned_message(
                        boot_ms, north, east, -alt_rel, vn, ve, -climb
                    )
                ),
                now,
            )

            # 10 Hz: VFR_HUD, SERVO_OUTPUT_RAW, RC_CHANNELS, NAMED_VALUE_FLOAT
            if tick % 2 == 0:
                throttle = int(max(0, min(100, 52 + 16 * math.sin(0.35 * t) + 3 * climb)))
                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_vfr_hud_message(
                            groundspeed + 0.8 * math.sin(0.2 * t),
                            groundspeed,
                            int(heading_deg),
                            throttle,
                            520.0 + alt_rel,
                            climb,
                        )
                    ),
                    now,
                )

                base_pwm = 1480 + int(throttle * 2.5)
                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_servo_output_raw_message(
                            boot_ms * 1000,
                            0,
                            base_pwm + int(60 * roll),
                            base_pwm - int(60 * roll),
                            base_pwm + int(50 * pitch),
                            base_pwm - int(50 * pitch),
                            1500,
                            1500,
                            1500,
                            1500,
                        )
                    ),
                    now,
                )

                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_rc_channels_message(
                            boot_ms,
                            8,
                            1500 + int(220 * roll),
                            1500 + int(220 * pitch),
                            1000 + throttle * 10,
                            1500 + int(180 * math.sin(0.2 * t)),
                            1800,
                            1100,
                            1500,
                            1500,
                            0, 0, 0, 0, 0, 0, 0, 0, 0, 0,
                            int(215 + 15 * math.sin(0.15 * t)),
                        )
                    ),
                    now,
                )

                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_vibration_message(
                            boot_ms * 1000,
                            abs(6.5 + 2.5 * math.sin(1.3 * t) + random.gauss(0, 0.8)),
                            abs(5.8 + 2.0 * math.cos(1.1 * t) + random.gauss(0, 0.7)),
                            abs(10.2 + 4.0 * math.sin(0.7 * t) + random.gauss(0, 1.2)),
                            0, 0, 0,
                        )
                    ),
                    now,
                )

                # Custom debug variable (like QGC NAMED_VALUE_FLOAT)
                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_named_value_float_message(
                            boot_ms, b"pid_p_err\x00", 0.08 * math.sin(1.5 * t)
                        )
                    ),
                    now,
                )
                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_named_value_float_message(
                            boot_ms, b"esc_temp\x00\x00", 42.5 + 4.0 * math.sin(0.05 * t)
                        )
                    ),
                    now,
                )

                # DEBUG_FLOAT_ARRAY (ID 350) with diverse waveforms for practicing custom plots/widgets:
                # data[0]: Step setpoint (-1 / +1 every 6s)
                # data[1]: Second-order damped response tracking data[0]
                # data[2]: Tracking error (setpoint - response)
                # data[3]: Sine wave (amplitude 10)
                # data[4]: Cosine wave (amplitude 10; great for 2D XY plot with data[3])
                # data[5]: Sawtooth ramp (0..100; great for linear gauges & threshold alerts)
                # data[6]: Noisy high-frequency signal
                # data[7]: Combined control effort (0..100)
                dt_dbg = 0.1  # 10 Hz
                setpoint = 1.0 if (int(t // 6.0) % 2 == 0) else -1.0
                wn = 3.2
                zeta = 0.45
                accel = (wn * wn) * (setpoint - dbg_response) - 2.0 * zeta * wn * dbg_vel
                dbg_vel += accel * dt_dbg
                dbg_response += dbg_vel * dt_dbg
                dbg_meas = dbg_response + random.gauss(0, 0.02)

                debug_vals = [0.0] * 58
                debug_vals[0] = setpoint
                debug_vals[1] = dbg_meas
                debug_vals[2] = setpoint - dbg_meas
                debug_vals[3] = 10.0 * math.sin(0.8 * t)
                debug_vals[4] = 10.0 * math.cos(0.8 * t)
                debug_vals[5] = (t % 10.0) * 10.0
                debug_vals[6] = math.sin(2.5 * t) + random.gauss(0, 0.35)
                debug_vals[7] = max(0.0, min(100.0, 50.0 + 25.0 * math.sin(0.4 * t) + 12.0 * dbg_response))

                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_debug_float_array_message(
                            boot_ms * 1000,
                            b"debug_arr\x00",
                            1,
                            debug_vals,
                        )
                    ),
                    now,
                )

            # 4 Hz: GLOBAL_POSITION_INT, GPS_RAW_INT, EKF_STATUS_REPORT
            if tick % 5 == 0:
                lat_deg = lat0 + (north / 111111.0)
                lon_deg = lon0 + (east / (111111.0 * math.cos(math.radians(lat0))))
                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_global_position_int_message(
                            boot_ms,
                            int(lat_deg * 1e7),
                            int(lon_deg * 1e7),
                            int((520.0 + alt_rel) * 1000),
                            int(alt_rel * 1000),
                            int(vn * 100),
                            int(ve * 100),
                            int(-climb * 100),
                            int(heading_deg * 100),
                        )
                    ),
                    now,
                )

                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_gps_raw_int_message(
                            boot_ms * 1000,
                            3,  # 3D Fix
                            int(lat_deg * 1e7),
                            int(lon_deg * 1e7),
                            int((520.0 + alt_rel) * 1000),
                            int(75 + 12 * math.sin(0.1 * t)),  # eph (cm) -> 0.75 HDOP
                            int(110 + 15 * math.cos(0.1 * t)),
                            int(groundspeed * 100),
                            int(heading_deg * 100),
                            14 + int(2 * math.sin(0.07 * t)),
                        )
                    ),
                    now,
                )

                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_ekf_status_report_message(
                            0x1FF,
                            abs(0.12 + 0.05 * math.sin(0.4 * t)),
                            abs(0.08 + 0.04 * math.cos(0.3 * t)),
                            abs(0.10 + 0.03 * math.sin(0.25 * t)),
                            abs(0.05 + 0.02 * math.sin(0.2 * t)),
                            abs(0.04 + 0.02 * math.cos(0.18 * t)),
                        )
                    ),
                    now,
                )

            # 2 Hz: SYS_STATUS, BATTERY_STATUS
            if tick % 10 == 0:
                soc = max(12.0, 92.0 - (t * 0.08) % 75.0)
                cell_v = 3.55 + 0.62 * (soc / 100.0)
                total_mv = int(cell_v * 6 * 1000)
                current_ca = int((18.5 + 7.5 * math.sin(0.35 * t) + abs(climb) * 3.0) * 100)
                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_sys_status_message(
                            0x3F, 0x3F, 0x3F,
                            int(320 + 60 * math.sin(0.3 * t)),
                            total_mv,
                            current_ca,
                            int(soc),
                            0, 0, 0, 0, 0, 0,
                        )
                    ),
                    now,
                )

                cells = [int((cell_v + random.uniform(-0.015, 0.015)) * 1000) for _ in range(6)] + [65535] * 4
                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_battery_status_message(
                            0, 1, 1, 3150, cells, current_ca,
                            int(450 + t * 5.2), int(250 + t * 1.1), int(soc),
                        )
                    ),
                    now,
                )

            # 1 Hz: HEARTBEAT
            if tick % 20 == 0:
                # Cycle between LOITER (5) and AUTO (3) every 20 seconds so flight mode updates visibly
                custom_mode = 3 if int(t // 20) % 2 == 0 else 5
                self.store.ingest_message(
                    self._stamp(
                        mavlink2.MAVLink_heartbeat_message(
                            mavlink2.MAV_TYPE_QUADROTOR,
                            mavlink2.MAV_AUTOPILOT_ARDUPILOTMEGA,
                            mavlink2.MAV_MODE_FLAG_SAFETY_ARMED
                            | mavlink2.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED
                            | mavlink2.MAV_MODE_FLAG_GUIDED_ENABLED,
                            custom_mode,
                            mavlink2.MAV_STATE_ACTIVE,
                            3,
                        )
                    ),
                    now,
                )

            # Periodic STATUSTEXT every 12 seconds
            if tick > 0 and tick % 240 == 0:
                sev, txt = status_messages[status_idx % len(status_messages)]
                status_idx += 1
                self._emit_status(sev, txt)

            tick += 1
            time.sleep(0.05)  # 20 Hz base loop

    def _emit_status(self, severity: int, text: str) -> None:
        raw = text.encode("utf-8")[:50]
        msg = self._stamp(mavlink2.MAVLink_statustext_message(severity, raw))
        self.store.ingest_message(msg)
