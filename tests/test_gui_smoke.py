"""Offscreen PySide6 GUI smoke test verifying MainWindow, Always-on-Top, Inspector, Widgets, and Presets."""

from __future__ import annotations

import os
import tempfile
import time
import unittest
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from mavlink_display.config import AppSettings
from mavlink_display.presets import PresetManager
from mavlink_display.ui.main_window import MainWindow
from mavlink_display.ui.theme import apply_theme


class TestGuiSmoke(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def test_main_window_lifecycle_presets_and_simulator(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pm = PresetManager(presets_dir=Path(tmp) / "presets")
            settings = AppSettings(always_on_top=True, last_preset="Flight Overview")
            win = MainWindow(settings=settings, preset_manager=pm)
            win.show()
            self.app.processEvents()
            try:
                # Always-on-top must be enabled by default
                self.assertTrue(bool(win.windowFlags() & Qt.WindowType.WindowStaysOnTopHint))
                self.assertTrue(win.pin_btn.isChecked())
                self.assertGreaterEqual(len(win._docks), 5)

                # Start built-in simulator and pump events
                win.start_simulator_quick()
                time.sleep(0.35)
                win._tick_inspector()
                win._tick_widgets()
                self.app.processEvents()

                self.assertGreater(win.store.total_packets, 5)
                self.assertGreater(len(win.inspector._msg_nodes), 5)
                self.assertIsNotNone(win.store.get_raw_value("DEBUG_FLOAT_ARRAY.data[0]"))
                self.assertIsNotNone(win.store.get_raw_value("DEBUG_FLOAT_ARRAY.data[7]"))

                # Toggle All Dialect Messages overview in Inspector
                win.inspector.show_all_cb.setChecked(True)
                win._tick_inspector()
                self.assertGreater(len(win.inspector._dialect_msg_nodes), 250)

                # Switch through all built-in presets cleanly
                for pname in ("PID & Attitude Tuning", "Power & GPS Diagnostics", "Flight Overview"):
                    win.load_preset(pname)
                    win._tick_widgets()
                    self.app.processEvents()
                    self.assertGreater(len(win._docks), 0)

                # Quick-add widgets from Inspector signals & save custom preset
                win._quick_add_plot("ATTITUDE.yaw", "rad")
                win._quick_add_card("NAMED_VALUE_FLOAT.esc_temp", "degC")
                win._tick_widgets()

                payload = win.serialize_current_preset("Smoke Custom")
                pm.save_preset("Smoke Custom", payload)
                win.load_preset("Smoke Custom")
                win._tick_widgets()
                self.assertIn("Smoke Custom", pm.list_presets())
            finally:
                win.close()
                self.app.processEvents()


if __name__ == "__main__":
    unittest.main()
