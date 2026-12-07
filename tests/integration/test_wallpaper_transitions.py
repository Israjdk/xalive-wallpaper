import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import ANY, Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import xalive  # noqa: E402


class XWindow:
    def __init__(self, xid):
        self.xid = xid
        self.restack = Mock()

    def get_xid(self):
        return self.xid


class GtkWindow:
    def __init__(self, xid):
        self.xwindow = XWindow(xid)

    def get_window(self):
        return self.xwindow


class WallpaperTransitionTests(unittest.TestCase):
    def test_late_desktop_icons_are_added_without_restarting_video(self):
        preferences = SimpleNamespace(data={'show_icons': True})
        controller = object.__new__(xalive.WallpaperController)
        controller.restarting = False
        controller.last_start = (Path('/wallpaper.mp4'), 'cover', False, preferences)
        controller.icon_layer = None
        controller.restart = Mock()
        controller.create_icon_layer = Mock()

        with (
            patch.object(xalive.shutil, 'which', return_value='/usr/bin/xfconf-query'),
            patch.object(xalive.XfceIconLayer, 'xfdesktop_is_running', return_value=True),
        ):
            controller.watch_desktop()

        controller.create_icon_layer.assert_called_once_with(preferences)
        controller.restart.assert_not_called()

    def test_restart_captures_positions_before_stopping_and_forwards_them(self):
        events = []
        controller = object.__new__(xalive.WallpaperController)
        controller.last_start = (Path('/wallpaper.mp4'), 'cover', False, object())
        controller.icon_size = 48
        controller.capture_player_positions = Mock(
            side_effect=lambda: events.append('capture') or [42.25]
        )
        controller.stop = Mock(side_effect=lambda: events.append('stop'))
        controller.try_restart = Mock(
            side_effect=lambda _attempts, _positions: events.append('restart')
        )

        controller.restart()

        self.assertEqual(events, ['capture', 'stop', 'restart'])
        controller.try_restart.assert_called_once_with(12, [42.25])

    def test_capture_player_positions_reads_mpv_time_pos(self):
        client = Mock()
        client.recv.return_value = b'{"data":42.25,"error":"success"}\n'
        controller = object.__new__(xalive.WallpaperController)
        controller.players = [Mock()]
        controller.socket_dir = Path('/tmp/xalive-test')

        with patch.object(xalive.socket, 'socket', return_value=client):
            positions = controller.capture_player_positions()

        self.assertEqual(positions, [42.25])
        client.sendall.assert_called_once_with(b'{"command":["get_property","time-pos"]}\n')
        client.close.assert_called_once()

    def test_bad_stacking_is_repaired_without_restarting_players_or_icons(self):
        desktop = XWindow(1)
        video = GtkWindow(2)
        icons = GtkWindow(3)
        player = Mock()
        controller = object.__new__(xalive.WallpaperController)
        controller.windows = [video]
        controller.players = [player]
        controller.icon_layer = SimpleNamespace(window=icons)
        controller.desktop_window = desktop
        controller.fade = None
        controller.restarting = False
        controller.last_stack_fix = 0
        controller.restart = Mock()
        controller.x11 = SimpleNamespace(root=0, get=Mock(return_value=[1, 4, 2, 3]))

        with patch.object(xalive.time, 'monotonic', return_value=30):
            controller.restore_stacking()

        video.xwindow.restack.assert_called_once_with(desktop, True)
        icons.xwindow.restack.assert_called_once_with(video.xwindow, True)
        controller.restart.assert_not_called()
        self.assertEqual(controller.players, [player])
        self.assertIs(controller.icon_layer.window, icons)

    def test_restore_stacking_keeps_web_layer_below_icons(self):
        desktop = XWindow(1)
        web = GtkWindow(2)
        icons = GtkWindow(3)
        controller = object.__new__(xalive.WallpaperController)
        controller.windows = []
        controller.web_windows = [web]
        controller.players = []
        controller.icon_layer = SimpleNamespace(window=icons)
        controller.desktop_window = desktop
        controller.fade = None
        controller.restarting = False
        controller.last_stack_fix = 0
        controller.restart = Mock()
        # Icons are below the web layer: the stack must be repaired.
        controller.x11 = SimpleNamespace(root=0, get=Mock(return_value=[1, 3, 2]))

        with patch.object(xalive.time, 'monotonic', return_value=30):
            controller.restore_stacking()

        web.xwindow.restack.assert_not_called()
        icons.xwindow.restack.assert_called_once_with(web.xwindow, True)

    def test_web_stacking_guard_raises_icons_above_a_raised_page(self):
        app = object.__new__(xalive.WallpaperApp)
        app.web_wallpaper_running = True
        app.web_stack_timer_id = 1
        app.controller = SimpleNamespace(
            web_windows=[GtkWindow(3)],
            icon_layer=SimpleNamespace(window=GtkWindow(2)),
            restack_icons_above_video=Mock(),
            x11=SimpleNamespace(root=0, get=Mock(return_value=[1, 2, 3])),
        )

        self.assertTrue(app.enforce_web_stacking())
        app.controller.restack_icons_above_video.assert_called_once_with()

    def test_web_stacking_guard_leaves_correct_order_alone(self):
        app = object.__new__(xalive.WallpaperApp)
        app.web_wallpaper_running = True
        app.web_stack_timer_id = 1
        app.controller = SimpleNamespace(
            web_windows=[GtkWindow(3)],
            icon_layer=SimpleNamespace(window=GtkWindow(2)),
            restack_icons_above_video=Mock(),
            x11=SimpleNamespace(root=0, get=Mock(return_value=[1, 3, 2])),
        )

        self.assertTrue(app.enforce_web_stacking())
        app.controller.restack_icons_above_video.assert_not_called()

    def test_create_icon_layer_does_not_restack_web_windows(self):
        desktop = Mock()
        video = GtkWindow(2)
        web = GtkWindow(3)
        controller = object.__new__(xalive.WallpaperController)
        controller.windows = [video]
        controller.web_windows = [web]
        controller.icon_size = 48
        controller.display = Mock()
        controller.GdkX11 = Mock()
        controller.Gtk = Mock()
        controller.Gdk = Mock()
        controller.Gio = Mock()
        controller.GLib = Mock()
        controller.GdkPixbuf = Mock()
        controller.Pango = Mock()
        layer = Mock()
        layer.window = Mock()
        layer_class = Mock(return_value=layer)
        layer_class.find_xfdesktop_window.return_value = desktop
        preferences = SimpleNamespace(data={'icon_positions': {}}, save=Mock())

        with patch.object(xalive, 'XfceIconLayer', layer_class):
            controller.create_icon_layer(preferences)

        self.assertEqual(layer_class.call_args.args[6], [video, web])
        video.xwindow.restack.assert_called_once_with(desktop, True)
        web.xwindow.restack.assert_not_called()
        layer.create_window.assert_called_once_with()

    def test_icon_input_region_only_covers_icons(self):
        layer = object.__new__(xalive.XfceIconLayer)
        layer.icon_widgets = {
            'a': SimpleNamespace(
                get_allocation=lambda: SimpleNamespace(x=12, y=89, width=84, height=73)
            ),
            'b': SimpleNamespace(
                get_allocation=lambda: SimpleNamespace(x=12, y=166, width=84, height=73)
            ),
        }

        region = layer.icon_input_region()

        extents = region.get_extents()
        self.assertEqual(
            (extents.x, extents.y, extents.width, extents.height),
            (10, 87, 88, 154),
        )

    def test_click_through_shape_leaves_background_to_the_page(self):
        gdk_window = SimpleNamespace(input_shape_combine_region=Mock())
        layer = object.__new__(xalive.XfceIconLayer)
        layer.window = SimpleNamespace(get_window=lambda: gdk_window)
        layer.screen_width = 1366
        layer.screen_height = 768
        layer.icon_widgets = {
            'a': SimpleNamespace(
                get_allocation=lambda: SimpleNamespace(x=12, y=89, width=84, height=73)
            )
        }
        layer.click_through = False

        layer.apply_input_shape()
        full = gdk_window.input_shape_combine_region.call_args.args[0].get_extents()
        self.assertEqual((full.x, full.y, full.width, full.height), (0, 0, 1366, 768))

        layer.set_click_through(True)
        hole = gdk_window.input_shape_combine_region.call_args.args[0].get_extents()
        self.assertEqual((hole.x, hole.y, hole.width, hole.height), (10, 87, 88, 77))

    def test_on_web_interaction_raises_the_icon_layer(self):
        # Clicking the page raises it above the icon layer within xfwm4's
        # BELOW layer. Raising the icon layer again restores the icons without
        # touching the panel.
        layer = SimpleNamespace(apply_input_shape=Mock())
        app = object.__new__(xalive.WallpaperApp)
        app.web_wallpaper_running = True
        app.controller = SimpleNamespace(
            icon_layer=layer,
            restack_icons_above_video=Mock(),
        )

        app.on_web_interaction()

        app.controller.restack_icons_above_video.assert_called_once_with()
        # apply_input_shape is not called on every interaction either.
        layer.apply_input_shape.assert_not_called()

        app.web_wallpaper_running = False
        app.on_web_interaction()
        app.controller.restack_icons_above_video.assert_called_once_with()

    def test_overlay_fade_raises_once_and_starts_the_fade(self):
        gdk = SimpleNamespace(raise_=Mock())
        overlay = SimpleNamespace(get_window=lambda: gdk)
        app = object.__new__(xalive.WallpaperApp)
        app.GLib = SimpleNamespace(timeout_add=Mock())
        app._fade_out_overlay = Mock()

        fade = app._overlay_fade_when_ready(overlay)
        fade()
        fade()

        gdk.raise_.assert_called_once_with()
        app._fade_out_overlay.assert_called_once_with(overlay, on_done=ANY)
        app.GLib.timeout_add.assert_called_once_with(
            int(xalive.WEB_READY_TIMEOUT * 1000), fade
        )

    def test_overlay_is_kept_on_top_while_layers_map(self):
        gdk = SimpleNamespace(raise_=Mock())
        overlay = SimpleNamespace(get_window=lambda: gdk)
        app = object.__new__(xalive.WallpaperApp)
        scheduled = []
        app.GLib = SimpleNamespace(
            timeout_add=Mock(side_effect=lambda _delay, cb: scheduled.append(cb))
        )

        app._keep_overlay_on_top(overlay)

        self.assertEqual(len(scheduled), 3)
        for callback in scheduled:
            callback()
        self.assertEqual(gdk.raise_.call_count, 3)

    def test_overlay_fade_uses_smooth_easing(self):
        overlay = SimpleNamespace(set_opacity=Mock(), destroy=Mock())
        scheduled = []
        app = object.__new__(xalive.WallpaperApp)
        app.GLib = SimpleNamespace(
            timeout_add=Mock(side_effect=lambda _delay, callback: scheduled.append(callback)),
            SOURCE_REMOVE=False,
            SOURCE_CONTINUE=True,
        )
        fake_time = SimpleNamespace(
            monotonic=Mock(side_effect=[100.0, 100.0 + xalive.FADE_SECONDS / 4])
        )

        with patch.object(xalive.time, 'monotonic', fake_time.monotonic):
            app._fade_out_overlay(overlay, on_done=None)
            scheduled[0]()

        opacity = overlay.set_opacity.call_args.args[0]
        self.assertAlmostEqual(opacity, 1.0 - 0.15625, places=4)
        overlay.destroy.assert_not_called()

    def test_transition_waits_for_the_overlay_to_paint(self):
        app = object.__new__(xalive.WallpaperApp)
        scheduled = []
        app.GLib = SimpleNamespace(
            timeout_add=Mock(side_effect=lambda delay, cb: scheduled.append((delay, cb)))
        )
        calls = []

        app._run_after_overlay_paint(lambda: calls.append('switch'))

        self.assertEqual(calls, [])
        self.assertEqual(scheduled[0][0], int(xalive.OVERLAY_PAINT_DELAY * 1000))
        scheduled[0][1]()
        self.assertEqual(calls, ['switch'])

    def test_video_to_web_crossfade_switches_under_the_overlay(self):
        app = object.__new__(xalive.WallpaperApp)
        overlay = object()
        fade = Mock()
        app.quiet_start = False
        app.video = Path('/page.html')
        app.controller = SimpleNamespace(stop=Mock())
        app._capture_screen_pixbuf = Mock(return_value=object())
        app._create_overlay_window = Mock(return_value=overlay)
        app._overlay_fade_when_ready = Mock(return_value=fade)
        app._run_after_overlay_paint = Mock(side_effect=lambda callback: callback())
        app.start_web_wallpaper = Mock()
        app._keep_overlay_on_top = Mock()

        app._crossfade_video_to_web()

        app.controller.stop.assert_called_once_with()
        app.start_web_wallpaper.assert_called_once_with(
            app.video, 'web', fade_in=False, on_ready=fade
        )
        app._keep_overlay_on_top.assert_called_once_with(overlay)

    def test_web_to_web_crossfade_loads_without_its_own_fade(self):
        app = object.__new__(xalive.WallpaperApp)
        overlay = object()
        fade = Mock()
        app.video = Path('/other.html')
        app.video_type = 'web'
        app._capture_screen_pixbuf = Mock(return_value=object())
        app._create_overlay_window = Mock(return_value=overlay)
        app._overlay_fade_when_ready = Mock(return_value=fade)
        app._run_after_overlay_paint = Mock(side_effect=lambda callback: callback())
        app.start_web_wallpaper = Mock()
        app._keep_overlay_on_top = Mock()

        app._crossfade_web_to_web()

        app.start_web_wallpaper.assert_called_once_with(
            app.video, 'web', fade_in=False, on_ready=fade
        )
        app._keep_overlay_on_top.assert_called_once_with(overlay)

    def test_web_to_video_crossfade_starts_video_then_fades(self):
        calls = []
        app = object.__new__(xalive.WallpaperApp)
        overlay = object()
        fade = Mock(side_effect=lambda: calls.append('fade'))
        app._capture_screen_pixbuf = Mock(return_value=object())
        app._create_overlay_window = Mock(return_value=overlay)
        app._overlay_fade_when_ready = Mock(return_value=fade)
        app._run_after_overlay_paint = Mock(side_effect=lambda callback: callback())
        app.stop_web_wallpaper = Mock(side_effect=lambda: calls.append('stop web'))
        app._start_video_wallpaper = Mock(side_effect=lambda: calls.append('start video'))
        app._keep_overlay_on_top = Mock()

        app._crossfade_web_to_video()

        self.assertEqual(calls, ['stop web', 'start video', 'fade'])
        app._keep_overlay_on_top.assert_called_once_with(overlay)

    def test_place_web_layers_leaves_stacking_to_the_window_manager(self):
        gdk_web = SimpleNamespace(set_group=Mock(), restack=Mock(), raise_=Mock())
        web = SimpleNamespace(get_window=lambda: gdk_web)
        layer = SimpleNamespace(
            window=Mock(),
            wallpaper_windows=[],
            set_click_through=Mock(),
        )
        controller = SimpleNamespace(
            web_windows=[web],
            icon_layer=layer,
            create_icon_layer=Mock(),
            restack_icons_above_video=Mock(),
        )
        app = object.__new__(xalive.WallpaperApp)
        app.controller = controller
        app.preferences = SimpleNamespace(data={'show_icons': True})

        with (
            patch.object(xalive, 'detach_from_app'),
            patch.object(xalive.XfceIconLayer, 'available', return_value=True),
        ):
            app.place_web_layers()

        gdk_web.restack.assert_not_called()
        gdk_web.raise_.assert_not_called()
        controller.restack_icons_above_video.assert_not_called()
        controller.create_icon_layer.assert_not_called()
        layer.set_click_through.assert_called_once_with(True)
        self.assertEqual(layer.wallpaper_windows, [web])

    def test_workspace_switch_suspends_web_page_without_destroying_it(self):
        manager = SimpleNamespace(
            wallpapers={'web-0': Mock()}, suspend_all=Mock(), stop_all=Mock()
        )
        app = object.__new__(xalive.WallpaperApp)
        app.web_wallpaper_running = True
        app.web_wallpaper_suspended = False
        app.web_wallpaper_manager = manager
        app.controller = SimpleNamespace(web_windows=[Mock()], windows=[])
        app.stop_web_stacking_guard = Mock()
        app.stop_web_desktop_guard = Mock()
        app.remove_icon_layer = Mock()
        app.update_running_state = Mock()

        app.suspend_web_wallpaper()

        manager.suspend_all.assert_called_once_with()
        manager.stop_all.assert_not_called()
        app.stop_web_desktop_guard.assert_not_called()
        self.assertFalse(app.web_wallpaper_running)
        self.assertTrue(app.web_wallpaper_suspended)
        self.assertEqual(app.controller.web_windows, [])

    def test_returning_to_workspace_resumes_instead_of_reloading(self):
        path = Path('/page.html')
        manager = SimpleNamespace(
            wallpapers={'web-0': SimpleNamespace(window=Mock())},
            resume_all=Mock(),
            start_wallpaper=Mock(),
        )
        app = object.__new__(xalive.WallpaperApp)
        app.web_wallpaper_manager = manager
        app.web_wallpaper_suspended = True
        app.web_wallpaper_running = False
        app.web_wallpaper_path = path
        app.preferences = SimpleNamespace(
            data={
                'transition': False,
                'resume_on_desktop_switch': True,
                'per_desktop': False,
            },
            save=Mock(),
        )
        app.controller = SimpleNamespace(
            web_windows=[],
            windows=[],
            running=False,
            display=Mock(),
            active_monitor_areas=Mock(return_value={(0, 0, 640, 360): ['monitor']}),
            current_desktop=Mock(return_value=3),
        )
        app.Gdk = SimpleNamespace(Rectangle=SimpleNamespace)
        app.icon_size = 48
        app.quiet_start = False
        app.place_web_layers = Mock()
        app.start_web_stacking_guard = Mock()
        app.start_web_desktop_guard = Mock()
        app.status = Mock()
        app.update_running_state = Mock()

        app.start_web_wallpaper(path, 'web', quiet=True)

        manager.resume_all.assert_called_once_with()
        manager.start_wallpaper.assert_not_called()
        self.assertTrue(app.web_wallpaper_running)
        self.assertFalse(app.web_wallpaper_suspended)

    def test_desktop_guard_keeps_watching_while_web_page_is_suspended(self):
        app = object.__new__(xalive.WallpaperApp)
        app.web_wallpaper_running = False
        app.web_wallpaper_suspended = True
        app.web_desktop_timer_id = 1
        app.preferences = SimpleNamespace(data={'per_desktop': True})
        app.controller = SimpleNamespace(
            x11=object(), watch_virtual_desktop=Mock()
        )

        self.assertTrue(app.watch_web_desktop())
        app.controller.watch_virtual_desktop.assert_called_once_with()

    def test_stop_web_wallpaper_clears_layers_and_restores_icons(self):
        icon_window = Mock()
        icon_layer = SimpleNamespace(
            window=icon_window,
            stop_refresh=Mock(),
            restore_native_icons=Mock(),
        )
        app = object.__new__(xalive.WallpaperApp)
        app.controller = SimpleNamespace(
            web_windows=[Mock()],
            windows=[],
            icon_layer=icon_layer,
            desktop_window=Mock(),
        )
        app.web_wallpaper_manager = SimpleNamespace(stop_all=Mock())

        with patch.object(xalive.XfceIconLayer, 'ensure_xfdesktop') as ensure:
            app.stop_web_wallpaper()

        app.web_wallpaper_manager.stop_all.assert_called_once_with()
        self.assertEqual(app.controller.web_windows, [])
        self.assertIsNone(app.controller.icon_layer)
        self.assertIsNone(app.controller.desktop_window)
        icon_layer.stop_refresh.assert_called_once_with()
        icon_window.destroy.assert_called_once_with()
        icon_layer.restore_native_icons.assert_called_once_with()
        ensure.assert_called_once_with()
        self.assertFalse(app.web_wallpaper_running)


if __name__ == '__main__':
    unittest.main()
