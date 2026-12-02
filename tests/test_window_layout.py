"""Unit and offscreen GUI tests for screen-bounds clamping and preset window/dock layout persistence."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtWidgets import QApplication

from mavlink_display.config import AppSettings
from mavlink_display.presets import PresetManager
from mavlink_display.ui.main_window import MainWindow
from mavlink_display.ui.theme import apply_theme
from mavlink_display.ui.window_geometry import (
    clamp_live_drag_rect,
    clamp_rect_to_bounds,
    get_screen_available_geometries,
    pick_target_screen_bounds,
)


class TestWindowGeometryMath(unittest.TestCase):
    """Pure geometry tests for single- and multi-monitor clamping."""

    def test_clamp_inside_single_screen_all_edges(self) -> None:
        # Simulate macOS screen with 25px top menu bar and 50px bottom Dock
        avail = QRect(0, 25, 1440, 825)  # right=1439, bottom=849

        # Too far left & above menu bar
        r_tl = clamp_rect_to_bounds(QRect(-200, -40, 400, 300), avail)
        self.assertEqual(r_tl, QRect(0, 25, 400, 300))

        # Too far right & below bottom dock
        r_br = clamp_rect_to_bounds(QRect(1300, 700, 400, 300), avail)
        self.assertEqual(r_br, QRect(1040, 550, 400, 300))
        self.assertEqual(r_br.right(), avail.right())
        self.assertEqual(r_br.bottom(), avail.bottom())

        # Oversized window must shrink to fit inside available geometry
        r_big = clamp_rect_to_bounds(QRect(100, 100, 2560, 1600), avail)
        self.assertEqual(r_big, avail)

        # Already inside: unchanged
        r_ok = clamp_rect_to_bounds(QRect(100, 100, 500, 400), avail)
        self.assertEqual(r_ok, QRect(100, 100, 500, 400))

    def test_clamp_respects_min_size_bounded_by_screen(self) -> None:
        avail = QRect(0, 0, 500, 400)
        r = clamp_rect_to_bounds(QRect(10, 10, 50, 50), avail, min_size=QSize(200, 150))
        self.assertEqual(r.size(), QSize(200, 150))

        # Min size larger than screen is capped to screen size
        r2 = clamp_rect_to_bounds(QRect(10, 10, 50, 50), avail, min_size=QSize(800, 600))
        self.assertEqual(r2, avail)

    def test_pick_target_screen_multimonitor_and_disconnected_recovery(self) -> None:
        left_scr = QRect(0, 25, 1440, 875)
        right_scr = QRect(1440, 0, 1920, 1040)
        screens = [left_scr, right_scr]

        # Majority on right screen
        chosen = pick_target_screen_bounds(QRect(1380, 100, 600, 400), screens)
        self.assertEqual(chosen, right_scr)

        # Majority on left screen
        chosen_l = pick_target_screen_bounds(QRect(900, 100, 600, 400), screens)
        self.assertEqual(chosen_l, left_scr)

        # Completely off-screen to the right (disconnected 3rd monitor): recovers to nearest (right_scr)
        recovered = pick_target_screen_bounds(QRect(5000, 200, 600, 400), screens)
        self.assertEqual(recovered, right_scr)

        # Completely off-screen with preferred_point on left_scr
        recovered_pref = pick_target_screen_bounds(
            QRect(-3000, -1000, 400, 300),
            screens,
            preferred_point=QPoint(500, 400),
        )
        self.assertEqual(recovered_pref, left_scr)

    def test_live_drag_clamp_single_vs_multi_monitor(self) -> None:
        single = [QRect(0, 25, 1440, 875)]
        # Single monitor blocks escaping any edge immediately during drag
        r = clamp_live_drag_rect(QRect(-100, -10, 300, 200), single, cursor_pos=QPoint(10, 10))
        self.assertEqual(r, QRect(0, 25, 300, 200))

        # Multi-monitor allows straddling the seam between monitors while preventing top-edge escape
        multi = [QRect(0, 200, 1440, 800), QRect(1440, 0, 1920, 1080)]
        r_seam = clamp_live_drag_rect(QRect(1300, 300, 300, 200), multi, cursor_pos=QPoint(1450, 320))
        self.assertEqual(r_seam.x(), 1300)  # allowed across seam
        self.assertEqual(r_seam.y(), 300)

        # Dragging above left monitor's top edge when cursor is on left monitor clamps y >= 200
        r_top = clamp_live_drag_rect(QRect(500, 50, 300, 200), multi, cursor_pos=QPoint(550, 210))
        self.assertEqual(r_top.y(), 200)


class TestWindowLayoutAndPresets(unittest.TestCase):
    """Offscreen PySide6 tests verifying screen bounds and preset layout roundtrips."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication([])
        apply_theme(cls.app)

    def _pump(self, rounds: int = 5) -> None:
        for _ in range(rounds):
            self.app.processEvents()

    def _screen_avail(self) -> QRect:
        geoms = get_screen_available_geometries()
        self.assertTrue(len(geoms) >= 1)
        return geoms[0]

    def test_offscreen_windows_and_floating_docks_clamped_on_screen(self) -> None:
        avail = self._screen_avail()
        with tempfile.TemporaryDirectory() as tmp, patch("mavlink_display.ui.main_window.save_settings"):
            pm = PresetManager(presets_dir=Path(tmp) / "presets")
            settings = AppSettings(always_on_top=True, last_preset="Flight Overview")
            win = MainWindow(settings=settings, preset_manager=pm)
            win.show()
            self._pump()
            try:
                # Move MainWindow way off-screen and ensure it clamps back inside availableGeometry
                win.move(-2000, -1500)
                self._pump()
                win.ensure_all_windows_on_screen()
                self._pump()

                fg = win.frameGeometry()
                self.assertGreaterEqual(fg.left(), avail.left())
                self.assertGreaterEqual(fg.top(), avail.top())
                self.assertLessEqual(fg.right(), avail.right())
                self.assertLessEqual(fg.bottom(), avail.bottom())

                # Float a telemetry dock and shove it off the right/bottom edge
                dock = next(iter(win._docks.values()))
                dock.setFloating(True)
                dock.resize(260, 180)
                dock.move(avail.right() + 500, avail.bottom() + 500)
                self._pump()
                win.ensure_all_windows_on_screen()
                self._pump()

                dfg = dock.frameGeometry()
                self.assertTrue(dock.isFloating())
                self.assertGreaterEqual(dfg.left(), avail.left())
                self.assertGreaterEqual(dfg.top(), avail.top())
                self.assertLessEqual(dfg.right(), avail.right())
                self.assertLessEqual(dfg.bottom(), avail.bottom())

                # Float inspector dock off the top/left edge and verify clamping
                win.inspector_dock.setVisible(True)
                win.inspector_dock.setFloating(True)
                win.inspector_dock.resize(280, 300)
                win.inspector_dock.move(avail.left() - 800, avail.top() - 400)
                self._pump()
                win.ensure_all_windows_on_screen()
                self._pump()

                ifg = win.inspector_dock.frameGeometry()
                self.assertGreaterEqual(ifg.left(), avail.left())
                self.assertGreaterEqual(ifg.top(), avail.top())
                self.assertLessEqual(ifg.right(), avail.right())
                self.assertLessEqual(ifg.bottom(), avail.bottom())

                # Dock all floating panels recovers both telemetry dock and inspector
                win.dock_all_floating_panels()
                self._pump()
                self.assertFalse(dock.isFloating())
                self.assertFalse(win.inspector_dock.isFloating())
            finally:
                win.close()
                self._pump()

    def test_preset_saves_and_restores_window_dock_and_floating_positions(self) -> None:
        avail = self._screen_avail()
        with tempfile.TemporaryDirectory() as tmp, patch("mavlink_display.ui.main_window.save_settings"):
            pm = PresetManager(presets_dir=Path(tmp) / "presets")
            settings = AppSettings(always_on_top=True, last_preset="Flight Overview")
            win = MainWindow(settings=settings, preset_manager=pm)
            win.show()
            self._pump()
            try:
                # 1. Arrange custom MainWindow position/size inside screen
                target_w = min(700, max(400, avail.width() - 80))
                target_h = min(500, max(320, avail.height() - 80))
                target_x = avail.left() + 30
                target_y = avail.top() + 25
                win.resize(target_w, target_h)
                win.move(target_x, target_y)

                # Hide inspector, disable always_on_top, set opacity
                win.inspector_dock.setVisible(False)
                win.set_always_on_top(False)
                win.set_opacity(0.85)

                # Float one widget at an exact on-screen position & size
                float_id = "w_hud"
                self.assertIn(float_id, win._docks)
                float_dock = win._docks[float_id]
                float_dock.setFloating(True)
                float_w = min(240, avail.width() - 40)
                float_h = min(200, avail.height() - 40)
                float_x = avail.left() + 45
                float_y = avail.top() + 40
                float_dock.resize(float_w, float_h)
                float_dock.move(float_x, float_y)

                # Tabify two docked widgets
                win.dashboard.tabifyDockWidget(win._docks["w_bat_v"], win._docks["w_alt"])
                self._pump()

                # Save custom preset
                payload = win.serialize_current_preset("Custom Layout")
                self.assertEqual(payload["version"], 2)
                self.assertIn("window", payload)
                self.assertIn("inspector", payload)
                self.assertIn("main_window_state", payload)
                self.assertIn("dashboard_qt_state", payload)
                w_hud_cfg = next(w for w in payload["widgets"] if w["id"] == float_id)
                self.assertTrue(w_hud_cfg["floating"])
                self.assertEqual(len(w_hud_cfg["floating_geometry"]), 4)
                pm.save_preset("Custom Layout", payload)

                # 2. Switch to another preset and move MainWindow somewhere else
                win.load_preset("PID & Attitude Tuning")
                win.resize(min(550, avail.width()), min(420, avail.height()))
                win.move(avail.left() + 5, avail.top() + 5)
                win.inspector_dock.setVisible(True)
                win.set_always_on_top(True)
                self._pump()

                # 3. Reload Custom Layout and verify EVERYTHING is restored
                win.load_preset("Custom Layout")
                self._pump()

                self.assertFalse(win.settings.always_on_top)
                self.assertAlmostEqual(win.settings.opacity, 0.85, places=2)
                self.assertTrue(win.inspector_dock.isHidden())
                self.assertEqual(win.frameGeometry().topLeft(), QPoint(target_x, target_y))
                self.assertEqual(win.width(), target_w)
                self.assertEqual(win.height(), target_h)

                restored_hud = win._docks[float_id]
                self.assertTrue(restored_hud.isFloating())
                self.assertTrue(restored_hud.isVisible())
                self.assertEqual(restored_hud.frameGeometry().topLeft(), QPoint(float_x, float_y))
                self.assertEqual(restored_hud.width(), float_w)
                self.assertEqual(restored_hud.height(), float_h)

                # Tabification preserved
                tab_peers = [d.objectName() for d in win.dashboard.tabifiedDockWidgets(win._docks["w_bat_v"])]
                self.assertIn("w_alt", tab_peers)

                # 4. Reload the SAME preset immediately (tests zero objectName collision bug)
                win.load_preset("Custom Layout")
                self._pump()
                self.assertIn(float_id, win._docks)
                self.assertTrue(win._docks[float_id].isFloating())
                self.assertEqual(win._docks[float_id].frameGeometry().topLeft(), QPoint(float_x, float_y))
                tab_peers_again = [d.objectName() for d in win.dashboard.tabifiedDockWidgets(win._docks["w_bat_v"])]
                self.assertIn("w_alt", tab_peers_again)
            finally:
                win.close()
                self._pump()

            # 5. Simulate fresh app restart loading "Custom Layout" in MainWindow.__init__ BEFORE show()
            settings2 = AppSettings(always_on_top=True, last_preset="Custom Layout")
            win2 = MainWindow(settings=settings2, preset_manager=pm)
            win2.show()
            self._pump(10)
            try:
                self.assertEqual(win2.frameGeometry().topLeft(), QPoint(target_x, target_y))
                self.assertEqual(win2.width(), target_w)
                self.assertEqual(win2.height(), target_h)
                self.assertTrue(win2.inspector_dock.isHidden())
                self.assertTrue(win2._docks[float_id].isFloating())
                self.assertEqual(win2._docks[float_id].frameGeometry().topLeft(), QPoint(float_x, float_y))
            finally:
                win2.close()
                self._pump()

    def test_loading_preset_with_offscreen_coordinates_clamps_safely(self) -> None:
        avail = self._screen_avail()
        with tempfile.TemporaryDirectory() as tmp, patch("mavlink_display.ui.main_window.save_settings"):
            pm = PresetManager(presets_dir=Path(tmp) / "presets")
            bad_preset = {
                "version": 2,
                "name": "Offscreen Preset",
                "always_on_top": True,
                "opacity": 1.0,
                "window": {
                    "x": -9999,
                    "y": -9999,
                    "width": 5000,
                    "height": 4000,
                    "maximized": False,
                },
                "inspector": {
                    "visible": True,
                    "area": "left",
                    "floating": True,
                    "floating_geometry": [99999, 99999, 300, 300],
                },
                "widgets": [
                    {
                        "id": "w_off",
                        "type": "value_card",
                        "title": "Offscreen Card",
                        "dock_area": "right",
                        "floating": True,
                        "visible": True,
                        "floating_geometry": [-4000, 8000, 260, 180],
                        "channel": {"field": "ATTITUDE.roll", "label": "Roll", "unit": "deg"},
                    }
                ],
            }
            pm.save_preset("Offscreen Preset", bad_preset)

            settings = AppSettings(always_on_top=True, last_preset="Offscreen Preset")
            win = MainWindow(settings=settings, preset_manager=pm)
            win.show()
            self._pump(10)
            try:
                # MainWindow must be clamped completely inside availableGeometry
                wfg = win.frameGeometry()
                self.assertGreaterEqual(wfg.left(), avail.left())
                self.assertGreaterEqual(wfg.top(), avail.top())
                self.assertLessEqual(wfg.right(), avail.right())
                self.assertLessEqual(wfg.bottom(), avail.bottom())

                # Floating telemetry dock must be clamped completely inside availableGeometry
                dock = win._docks["w_off"]
                self.assertTrue(dock.isFloating())
                dfg = dock.frameGeometry()
                self.assertGreaterEqual(dfg.left(), avail.left())
                self.assertGreaterEqual(dfg.top(), avail.top())
                self.assertLessEqual(dfg.right(), avail.right())
                self.assertLessEqual(dfg.bottom(), avail.bottom())

                # Floating inspector dock must be clamped completely inside availableGeometry
                self.assertTrue(win.inspector_dock.isFloating())
                ifg = win.inspector_dock.frameGeometry()
                self.assertGreaterEqual(ifg.left(), avail.left())
                self.assertGreaterEqual(ifg.top(), avail.top())
                self.assertLessEqual(ifg.right(), avail.right())
                self.assertLessEqual(ifg.bottom(), avail.bottom())
            finally:
                win.close()
                self._pump()


if __name__ == "__main__":
    unittest.main()
