import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import xalive  # noqa: E402


class FullscreenTests(unittest.TestCase):
    def make_app(self, state=0):
        app = object.__new__(xalive.WallpaperApp)
        app.Gdk = SimpleNamespace(
            WindowState=SimpleNamespace(FULLSCREEN=1, MAXIMIZED=2),
            KEY_F11=10,
            KEY_Escape=11,
        )
        app.window_state = state
        app.xwindow = SimpleNamespace(get_state=lambda: app.window_state)
        app.window = SimpleNamespace(
            get_window=lambda: app.xwindow,
            fullscreen=lambda: setattr(app, "fullscreen_called", True),
            unfullscreen=lambda: setattr(app, "unfullscreen_called", True),
            maximize=lambda: setattr(app, "maximize_called", True),
            unmaximize=lambda: setattr(app, "unmaximize_called", True),
        )
        app.GLib = SimpleNamespace(
            timeout_add=lambda delay, callback, *args: setattr(
                app, "scheduled_restore", (delay, callback, args)
            )
        )
        return app

    def test_fullscreen_toggle_enters_and_leaves_fullscreen(self):
        app = self.make_app()
        app.toggle_fullscreen()
        self.assertTrue(app.fullscreen_called)

        app = self.make_app(state=1)
        app.toggle_fullscreen()
        self.assertTrue(app.unfullscreen_called)

    def test_f11_toggles_and_escape_exits_fullscreen(self):
        app = self.make_app()
        event = SimpleNamespace(keyval=app.Gdk.KEY_F11)
        self.assertTrue(app.on_window_key_press(None, event))
        self.assertTrue(app.fullscreen_called)

        app = self.make_app(state=1)
        event = SimpleNamespace(keyval=app.Gdk.KEY_Escape)
        self.assertTrue(app.on_window_key_press(None, event))
        self.assertTrue(app.unfullscreen_called)

    def test_escape_outside_fullscreen_is_not_consumed(self):
        app = self.make_app()
        event = SimpleNamespace(keyval=app.Gdk.KEY_Escape)
        self.assertFalse(app.on_window_key_press(None, event))

    def test_workshop_navigation_restores_previously_maximized_window(self):
        app = self.make_app(state=2)
        app.preserve_workshop_window_state()
        delay, callback, args = app.scheduled_restore
        self.assertEqual(delay, 500)
        self.assertEqual(args, (False, True))
        app.window_state = 0
        self.assertFalse(callback(*args))
        self.assertTrue(app.maximize_called)

        app = self.make_app()
        self.assertFalse(app.restore_workshop_window_state(True, False))
        self.assertTrue(app.fullscreen_called)


if __name__ == "__main__":
    unittest.main()
