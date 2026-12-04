import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import xalive  # noqa: E402


class SteamCookieStorageTests(unittest.TestCase):
    def test_cookie_manager_uses_sqlite_in_the_private_profile(self):
        class FakeCookieManager:
            def set_persistent_storage(self, filename, storage):
                self.filename = filename
                self.storage = storage

        with tempfile.TemporaryDirectory() as temporary:
            manager = FakeCookieManager()
            webkit = SimpleNamespace(
                CookiePersistentStorage=SimpleNamespace(SQLITE="sqlite")
            )

            xalive.configure_steam_cookie_storage(manager, webkit, temporary)

            self.assertEqual(
                manager.filename, str(Path(temporary) / "cookies.sqlite")
            )
            self.assertEqual(manager.storage, "sqlite")

    def test_session_id_is_persisted_privately_and_removed_on_logout(self):
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "steam-web" / "sessionid"
            xalive.workshop.save_steam_session_id(path, "session-token")

            self.assertEqual(
                xalive.workshop.load_steam_session_id(path), "session-token"
            )
            self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

            xalive.workshop.clear_steam_session_id(path)
            self.assertIsNone(xalive.workshop.load_steam_session_id(path))

    def test_saved_secure_cookie_refreshes_missing_session_id_without_qr(self):
        class FakeGLibError(Exception):
            pass

        app = object.__new__(xalive.WallpaperApp)
        app.steam_session_check_pending = True
        app.steam_login_after_check = False
        app.GLib = SimpleNamespace(Error=FakeGLibError)
        app.restore_steam_cookies = Mock(
            return_value={"steamLoginSecure": "saved-auth"}
        )
        app.refresh_saved_steam_session = Mock()
        app.activate_steam_session = Mock()
        app.set_steam_browser_status = Mock()
        cookie_manager = SimpleNamespace(get_cookies_finish=lambda _result: [])

        xalive.WallpaperApp.on_saved_steam_session_checked(
            app, cookie_manager, object()
        )

        app.refresh_saved_steam_session.assert_called_once_with(
            {"steamLoginSecure": "saved-auth"}
        )
        app.activate_steam_session.assert_not_called()


if __name__ == "__main__":
    unittest.main()
