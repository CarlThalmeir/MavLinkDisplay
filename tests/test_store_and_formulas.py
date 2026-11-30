"""Unit tests for DialectCatalog, TelemetryStore, ring buffers, and safe formulas."""

from __future__ import annotations

import math
import unittest

from pymavlink.dialects.v20 import ardupilotmega as mavlink2

from mavlink_display.mavlink.dialect import DialectCatalog
from mavlink_display.mavlink.store import ChannelSpec, TelemetryStore, evaluate_formula


def _stamp(msg: mavlink2.MAVLink_message, sysid: int = 1, compid: int = 1) -> mavlink2.MAVLink_message:
    msg._header.srcSystem = sysid
    msg._header.srcComponent = compid
    return msg


class TestDialectAndStore(unittest.TestCase):
    def setUp(self) -> None:
        self.catalog = DialectCatalog("ardupilotmega")
        self.store = TelemetryStore(self.catalog, max_history_points=500)

    def test_dialect_catalog_covers_ardupilotmega(self) -> None:
        self.assertGreater(len(self.catalog.messages), 250)
        self.assertIn("ATTITUDE", self.catalog.messages)
        self.assertIn("HEARTBEAT", self.catalog.messages)
        self.assertIn("EKF_STATUS_REPORT", self.catalog.messages)
        self.assertEqual(self.catalog.get_unit("ATTITUDE.roll"), "rad")
        # Enum decoding
        decoded = self.catalog.format_enum_value("GPS_RAW_INT", "fix_type", 3)
        self.assertIsNotNone(decoded)
        self.assertIn("3D_FIX", decoded)

    def test_ingest_heartbeat_attitude_battery_named_value(self) -> None:
        t0 = 100.0
        self.store.ingest_message(
            _stamp(
                mavlink2.MAVLink_heartbeat_message(
                    mavlink2.MAV_TYPE_QUADROTOR,
                    mavlink2.MAV_AUTOPILOT_ARDUPILOTMEGA,
                    mavlink2.MAV_MODE_FLAG_SAFETY_ARMED | mavlink2.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                    5,  # LOITER
                    mavlink2.MAV_STATE_ACTIVE,
                    3,
                )
            ),
            t0,
        )
        vstate = self.store.get_active_vehicle_state()
        self.assertIsNotNone(vstate)
        self.assertTrue(vstate.armed)
        self.assertEqual(vstate.flight_mode, "LOITER")

        # Attitude series + rad->deg transform
        for i in range(5):
            self.store.ingest_message(
                _stamp(mavlink2.MAVLink_attitude_message(i * 100, math.pi / 6.0, 0.0, 0.0, 0.0, 0.0, 0.0)),
                t0 + i * 0.1,
            )

        spec = ChannelSpec(field="ATTITUDE.roll", rad_to_deg=True)
        latest = self.store.evaluate_channel_latest(spec)
        self.assertIsNotNone(latest)
        self.assertAlmostEqual(float(latest[1]), 30.0, places=3)

        ts, vals = self.store.get_channel_series(spec, window_seconds=60.0)
        self.assertEqual(len(ts), 5)
        self.assertAlmostEqual(float(vals[-1]), 30.0, places=3)

        # Array expansion: BATTERY_STATUS.voltages[0]
        cells = [3950, 3940, 3960, 3955, 65535, 65535, 65535, 65535, 65535, 65535]
        self.store.ingest_message(
            _stamp(mavlink2.MAVLink_battery_status_message(0, 1, 1, 3000, cells, 1500, 100, 50, 85)),
            t0 + 0.5,
        )
        cell0 = self.store.evaluate_channel_latest(ChannelSpec(field="BATTERY_STATUS.voltages[0]", scale=0.001))
        self.assertIsNotNone(cell0)
        self.assertAlmostEqual(float(cell0[1]), 3.95, places=3)

        # NAMED_VALUE_FLOAT grouping by custom variable name
        self.store.ingest_message(
            _stamp(mavlink2.MAVLink_named_value_float_message(100, b"my_temp\x00\x00\x00", 47.5)),
            t0 + 0.6,
        )
        nv = self.store.evaluate_channel_latest(ChannelSpec(field="NAMED_VALUE_FLOAT.my_temp"))
        self.assertIsNotNone(nv)
        self.assertAlmostEqual(float(nv[1]), 47.5, places=3)

    def test_multi_field_formula_and_safety(self) -> None:
        self.store.ingest_message(
            _stamp(
                mavlink2.MAVLink_sys_status_message(
                    0, 0, 0, 100, 22200, 2000, 80, 0, 0, 0, 0, 0, 0
                )
            ),
            200.0,
        )
        power_spec = ChannelSpec(
            field="SYS_STATUS.voltage_battery",
            formula="(SYS_STATUS.voltage_battery / 1000.0) * (SYS_STATUS.current_battery / 100.0)",
        )
        res = self.store.evaluate_channel_latest(power_spec)
        self.assertIsNotNone(res)
        self.assertAlmostEqual(float(res[1]), 444.0, places=2)

        # Ensure unsafe expressions are blocked cleanly
        bad = evaluate_formula("__import__('os').system('echo hi')", lambda _: 1.0, x_value=1.0)
        self.assertIsNone(bad)


if __name__ == "__main__":
    unittest.main()
