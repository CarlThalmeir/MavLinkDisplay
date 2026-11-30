"""End-to-end loopback UDP MAVLink passthrough test using real pymavlink packets."""

from __future__ import annotations

import socket
import time
import unittest

from pymavlink import mavutil
from pymavlink.dialects.v20 import ardupilotmega as mavlink2

from mavlink_display.config import ConnectionConfig
from mavlink_display.mavlink.dialect import DialectCatalog
from mavlink_display.mavlink.receiver import MavlinkReceiver
from mavlink_display.mavlink.store import ChannelSpec, TelemetryStore


def _free_udp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TestUdpPassthrough(unittest.TestCase):
    def test_udp_passthrough_receives_mavlink_v2(self) -> None:
        port = _free_udp_port()
        catalog = DialectCatalog("ardupilotmega")
        store = TelemetryStore(catalog)
        receiver = MavlinkReceiver(store)

        cfg = ConnectionConfig(
            mode="udpin",
            host="127.0.0.1",
            port=port,
            dialect="ardupilotmega",
            passive=True,
        )
        receiver.start(cfg)
        try:
            # Give receiver socket a brief moment to bind
            time.sleep(0.25)

            # Simulate QGC/Mission Planner forwarding MAVLink v2 frames to 127.0.0.1:<port>
            sender = mavutil.mavlink_connection(
                f"udpout:127.0.0.1:{port}",
                source_system=7,
                source_component=1,
                dialect="ardupilotmega",
            )
            try:
                for _ in range(4):
                    sender.mav.heartbeat_send(
                        mavlink2.MAV_TYPE_QUADROTOR,
                        mavlink2.MAV_AUTOPILOT_ARDUPILOTMEGA,
                        mavlink2.MAV_MODE_FLAG_SAFETY_ARMED | mavlink2.MAV_MODE_FLAG_CUSTOM_MODE_ENABLED,
                        3,  # AUTO
                        mavlink2.MAV_STATE_ACTIVE,
                    )
                    sender.mav.attitude_send(1234, 0.5, -0.25, 1.0, 0.1, 0.2, 0.3)
                    sender.mav.named_value_float_send(1234, b"custom_x\x00\x00", 99.25)
                    time.sleep(0.05)
            finally:
                sender.close()

            deadline = time.monotonic() + 2.0
            while time.monotonic() < deadline and store.total_packets < 6:
                time.sleep(0.05)

            self.assertGreaterEqual(store.total_packets, 3)
            vstate = store.get_active_vehicle_state()
            self.assertIsNotNone(vstate)
            self.assertEqual(vstate.sysid, 7)
            self.assertEqual(vstate.flight_mode, "AUTO")
            self.assertTrue(vstate.armed)

            roll = store.evaluate_channel_latest(ChannelSpec(field="ATTITUDE.roll"))
            self.assertIsNotNone(roll)
            self.assertAlmostEqual(float(roll[1]), 0.5, places=3)

            nv = store.evaluate_channel_latest(ChannelSpec(field="NAMED_VALUE_FLOAT.custom_x"))
            self.assertIsNotNone(nv)
            self.assertAlmostEqual(float(nv[1]), 99.25, places=3)
        finally:
            receiver.stop()


if __name__ == "__main__":
    unittest.main()
