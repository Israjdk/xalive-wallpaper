import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

try:
    from core import webwallpaper
except Exception as error:  # pragma: no cover - WebKitGTK not installed
    webwallpaper = None
    IMPORT_ERROR = error
else:
    IMPORT_ERROR = None


def make_wallpaper():
    wallpaper = object.__new__(webwallpaper.WebWallpaper)
    wallpaper._ready_reported = False
    wallpaper._ready_timer_id = None
    wallpaper._ready_callback = Mock()
    wallpaper._can_fade_in = True
    wallpaper._fade_timer_id = None
    wallpaper._fade_started_at = None
    wallpaper._fade_done = False
    wallpaper._interaction_timer_id = None
    wallpaper.render_timer_id = None
    wallpaper.window = None
    wallpaper.running = True
    wallpaper.webview = Mock()
    return wallpaper


@unittest.skipIf(webwallpaper is None, f'WebKitGTK unavailable: {IMPORT_ERROR}')
class WebWallpaperFadeTests(unittest.TestCase):
    def test_page_ready_reports_once_and_starts_the_fade(self):
        wallpaper = make_wallpaper()
        callback = wallpaper._ready_callback
        scheduled = []
        fake_glib = SimpleNamespace(
            timeout_add=Mock(side_effect=lambda delay, fn, *a: scheduled.append((delay, fn, a))),
            SOURCE_REMOVE=False,
            SOURCE_CONTINUE=True,
        )

        with patch.object(webwallpaper, 'GLib', fake_glib):
            wallpaper._page_ready()
            wallpaper._page_ready()

        self.assertTrue(wallpaper._ready_reported)
        self.assertIsNone(wallpaper._ready_callback)
        fake_glib.timeout_add.assert_any_call(80, wallpaper._run_ready_callback, callback)
        fade_delays = [delay for delay, fn, _args in scheduled if fn == wallpaper._begin_fade]
        self.assertEqual(fade_delays, [int(webwallpaper.FADE_START_DELAY * 1000)])

    def test_page_ready_does_nothing_after_stop(self):
        wallpaper = make_wallpaper()
        wallpaper.running = False
        fake_glib = SimpleNamespace(timeout_add=Mock(), SOURCE_REMOVE=False)

        with patch.object(webwallpaper, 'GLib', fake_glib):
            wallpaper._page_ready()

        self.assertFalse(wallpaper._ready_reported)
        fake_glib.timeout_add.assert_not_called()

    def test_ready_timeout_reports_the_page_as_ready(self):
        wallpaper = make_wallpaper()
        wallpaper._ready_timer_id = 5
        wallpaper._page_ready = Mock()

        result = wallpaper._ready_timeout()

        self.assertEqual(result, webwallpaper.GLib.SOURCE_REMOVE)
        self.assertIsNone(wallpaper._ready_timer_id)
        wallpaper._page_ready.assert_called_once_with()

    def test_fade_tick_animates_the_webview_opacity(self):
        wallpaper = make_wallpaper()
        wallpaper._fade_started_at = 99.0
        wallpaper._fade_timer_id = None
        fake_time = SimpleNamespace(
            monotonic=Mock(return_value=99.0 + webwallpaper.FADE_SECONDS / 2)
        )
        fake_glib = SimpleNamespace(SOURCE_REMOVE=False, SOURCE_CONTINUE=True)

        with (
            patch.object(webwallpaper, 'time', fake_time),
            patch.object(webwallpaper, 'GLib', fake_glib),
        ):
            result = wallpaper._fade_tick()

        self.assertTrue(result)
        wallpaper.webview.set_opacity.assert_called_once()
        self.assertAlmostEqual(wallpaper.webview.set_opacity.call_args.args[0], 0.5, places=2)
        self.assertFalse(wallpaper._fade_done)

    def test_fade_tick_uses_smooth_easing(self):
        wallpaper = make_wallpaper()
        wallpaper._fade_started_at = 99.0
        wallpaper._fade_timer_id = None
        fake_time = SimpleNamespace(
            monotonic=Mock(return_value=99.0 + webwallpaper.FADE_SECONDS / 4)
        )
        fake_glib = SimpleNamespace(SOURCE_REMOVE=False, SOURCE_CONTINUE=True)

        with (
            patch.object(webwallpaper, 'time', fake_time),
            patch.object(webwallpaper, 'GLib', fake_glib),
        ):
            wallpaper._fade_tick()

        opacity = wallpaper.webview.set_opacity.call_args.args[0]
        self.assertAlmostEqual(opacity, 0.15625, places=4)

    def test_loop_script_only_targets_muted_background_videos(self):
        script = webwallpaper.VIDEO_LOOP_SCRIPT
        self.assertIn('video[loop]', script)
        self.assertIn('videos[index].muted', script)
        self.assertIn('MutationObserver', script)

    def test_loop_script_waits_for_eos_without_an_artificial_crossfade(self):
        script = webwallpaper.VIDEO_LOOP_SCRIPT
        self.assertIn('video.loop = false', script)
        self.assertIn("video.addEventListener('ended', restart)", script)
        self.assertIn('video.currentTime = 0', script)
        self.assertIn('video.play()', script)
        self.assertNotIn('createElement(\'canvas\')', script)
        self.assertNotIn('requestAnimationFrame', script)

    def test_suspend_and_resume_keep_the_same_page_and_restore_mute(self):
        wallpaper = make_wallpaper()
        wallpaper.window = Mock()
        wallpaper._suspended = False
        wallpaper._muted_before_suspend = False
        wallpaper.webview.get_is_muted.return_value = False

        wallpaper.suspend()
        wallpaper.resume()

        wallpaper.window.hide.assert_called_once_with()
        wallpaper.window.show_all.assert_called_once_with()
        wallpaper.webview.set_is_muted.assert_any_call(True)
        wallpaper.webview.set_is_muted.assert_any_call(False)
        self.assertIsNotNone(wallpaper.webview)
        self.assertIsNotNone(wallpaper.window)

    def test_fade_finishes_at_full_opacity(self):
        wallpaper = make_wallpaper()
        wallpaper._fade_started_at = 99.0
        wallpaper._fade_timer_id = None
        fake_time = SimpleNamespace(
            monotonic=Mock(return_value=99.0 + webwallpaper.FADE_SECONDS + 0.1)
        )
        fake_glib = SimpleNamespace(SOURCE_REMOVE=False, SOURCE_CONTINUE=True)

        with (
            patch.object(webwallpaper, 'time', fake_time),
            patch.object(webwallpaper, 'GLib', fake_glib),
        ):
            result = wallpaper._fade_tick()

        self.assertFalse(result)
        wallpaper.webview.set_opacity.assert_called_once_with(1.0)
        self.assertTrue(wallpaper._fade_done)
        self.assertIsNone(wallpaper._fade_timer_id)


if __name__ == '__main__':
    unittest.main()
