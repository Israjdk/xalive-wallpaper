import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import xalive  # noqa: E402


class MonitorSafetyTests(unittest.TestCase):
    def test_saved_modes_do_not_activate_inactive_outputs(self):
        outputs = [
            {
                "name": "eDP-1",
                "geometry": None,
                "mode": None,
                "modes": ["1920x1080"],
            },
            {
                "name": "HDMI-1",
                "geometry": (1368, 768, 0, 0),
                "mode": "1368x768",
                "modes": ["1368x768", "1920x1080"],
            },
        ]
        preferences = SimpleNamespace(
            data={"monitor_modes": {"eDP-1": "1920x1080", "HDMI-1": "1920x1080"}}
        )

        with patch.object(xalive, "query_outputs", return_value=outputs):
            with patch.object(
                xalive, "set_output_mode", return_value=(True, "")
            ) as set_mode:
                xalive.apply_saved_modes(preferences)

        set_mode.assert_called_once_with("HDMI-1", "1920x1080")

    def test_explicit_mode_change_refuses_an_inactive_output(self):
        with patch.object(
            xalive, "query_outputs", return_value=[{"name": "eDP-1", "geometry": None}]
        ):
            with patch.object(xalive.subprocess, "run") as run:
                ok, message = xalive.set_output_mode("eDP-1", "1920x1080")

        self.assertFalse(ok)
        self.assertIn("not an active monitor", message)
        run.assert_not_called()

    def test_active_monitor_areas_ignore_empty_geometry_and_dedupe_mirrors(self):
        class FakeMonitor:
            def __init__(self, model, geometry):
                self.model = model
                self.geometry = geometry

            def get_model(self):
                return self.model

            def get_geometry(self):
                return SimpleNamespace(
                    x=self.geometry[0],
                    y=self.geometry[1],
                    width=self.geometry[2],
                    height=self.geometry[3],
                )

        monitors = [
            FakeMonitor("HDMI-1", (0, 0, 1920, 1080)),
            FakeMonitor("DP-1", (0, 0, 1920, 1080)),
            FakeMonitor("eDP-1", (0, 0, 0, 0)),
        ]
        display = SimpleNamespace(
            get_n_monitors=lambda: len(monitors),
            get_monitor=lambda index: monitors[index],
        )
        controller = object.__new__(xalive.WallpaperController)
        controller.display = display

        areas = controller.active_monitor_areas()

        self.assertEqual(areas, {(0, 0, 1920, 1080): ["HDMI-1", "DP-1"]})
        self.assertEqual(controller.layout_signature(), ((0, 0, 1920, 1080),))


if __name__ == "__main__":
    unittest.main()
