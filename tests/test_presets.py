"""Unit tests for JSON preset save/load/import/export lifecycle."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from mavlink_display.presets import PresetManager


class TestPresetManager(unittest.TestCase):
    def test_builtin_and_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_dir = Path(tmp)
            pm = PresetManager(presets_dir=tmp_dir / "presets")

            names = pm.list_presets()
            self.assertIn("Flight Overview", names)
            self.assertIn("PID & Attitude Tuning", names)
            self.assertIn("Power & GPS Diagnostics", names)

            custom = {
                "name": "My Test Preset",
                "always_on_top": True,
                "opacity": 0.9,
                "widgets": [
                    {
                        "id": "w_test",
                        "type": "value_card",
                        "title": "Test Roll",
                        "channel": {"field": "ATTITUDE.roll", "rad_to_deg": True, "unit": "deg"},
                    }
                ],
            }
            pm.save_preset("My Test Preset", custom)
            loaded = pm.load_preset("My Test Preset")
            self.assertEqual(loaded["name"], "My Test Preset")
            self.assertEqual(len(loaded["widgets"]), 1)
            self.assertEqual(loaded["widgets"][0]["channel"]["field"], "ATTITUDE.roll")

            # Export & Import
            exported = tmp_dir / "exported.json"
            pm.export_preset("My Test Preset", exported)
            self.assertTrue(exported.exists())

            self.assertTrue(pm.delete_preset("My Test Preset"))
            self.assertNotIn("My Test Preset", pm.list_presets())

            imported_name = pm.import_preset(exported)
            self.assertEqual(imported_name, "My Test Preset")
            self.assertIn("My Test Preset", pm.list_presets())


if __name__ == "__main__":
    unittest.main()
