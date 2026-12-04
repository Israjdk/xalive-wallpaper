import sys
import unittest
from pathlib import Path
from types import SimpleNamespace


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import xalive  # noqa: E402


class WorkshopNavigationTests(unittest.TestCase):
    def test_left_menu_choice_opens_workshop_and_selected_subpage(self):
        app = object.__new__(xalive.WallpaperApp)
        calls = []
        app.main_stack = SimpleNamespace(
            set_visible_child_name=lambda name: calls.append(("main", name))
        )
        app.workshop_stack = SimpleNamespace(
            set_visible_child_name=lambda name: calls.append(("subpage", name))
        )
        app.steam_authenticated = False
        app.steam_session_checked = False
        app.steam_session_check_pending = False
        app.check_saved_steam_session = lambda: calls.append(("check-session",))
        menu = SimpleNamespace(popdown=lambda: calls.append(("close",)))

        app.on_workshop_navigation_choice(None, "browse", menu)

        self.assertEqual(
            calls,
            [
                ("main", "workshop"),
                ("subpage", "browse"),
                ("check-session",),
                ("close",),
            ],
        )


if __name__ == "__main__":
    unittest.main()
