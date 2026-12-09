"""Wallpaper controller - core logic for managing video wallpaper."""

import os
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from .exceptions import XaliveError
from .mpv import MpvManager
from .preferences import ICON_SIZE_MAX, ICON_SIZE_MIN, WallpaperPreferences
from .x11 import XProps

FADE_SECONDS = 0.7


class WallpaperController:
    """Manages video wallpaper across monitors with crossfade, virtual desktops, and activity detection."""

    def __init__(self, Gtk, Gdk, GdkX11, Gio, GLib, GdkPixbuf, Pango, display, mpv_path: str):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.GdkX11 = GdkX11
        self.Gio = Gio
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.Pango = Pango
        self.display = display
        self.mpv_path = mpv_path

        # State
        self.mpv_manager = MpvManager(mpv_path)
        self.windows = []
        self.icon_layer = None
        self.timer_id = None
        self.activity_timer_id = None
        self.fade = None
        self.fade_timer_id = None
        self.layout_timer_id = None
        self.restart_timer_id = None

        # Configuration
        self.pause_on_activity = True
        self.paused = False
        self.manual_paused = False
        self.watch_desktops = False
        self.current_desktop_index = None
        self.desktop_positions = {}
        self.exceptions = []
        self.ignored_windows = set()
        self.desktop_window = None
        self.last_stack_fix = 0.0
        self.icon_layer_error = None
        self.active_video = None
        self.icon_size = 48
        self.layout = None
        self.last_start = None
        self.restarting = False

        # Callbacks
        self.on_stopped: Callable | None = None
        self.on_error: Callable[[str], None] | None = None
        self.on_layout_changed: Callable | None = None
        self.on_desktop_changed: Callable[[int, int], None] | None = None  # (new, old)

        # Initialize X11
        self.x11: XProps | None = None
        try:
            self.x11 = XProps()
        except Exception as e:
            print(f'Pause on activity unavailable: {e}')

        # Monitor layout changes
        screen = Gdk.Screen.get_default()
        screen.connect('size-changed', self._on_screen_changed)
        screen.connect('monitors-changed', self._on_screen_changed)

    # ==================== Layout management ====================

    def layout_signature(self):
        return tuple(sorted(self._active_monitor_areas()))

    def _active_monitor_areas(self):
        areas = {}
        for index in range(self.display.get_n_monitors()):
            monitor = self.display.get_monitor(index)
            geometry = monitor.get_geometry()
            if geometry.width <= 0 or geometry.height <= 0:
                continue
            area = (geometry.x, geometry.y, geometry.width, geometry.height)
            areas.setdefault(area, []).append(monitor.get_model())
        return areas

    def _on_screen_changed(self, *_args):
        if self.layout_timer_id is not None:
            self.GLib.source_remove(self.layout_timer_id)
        self.layout_timer_id = self.GLib.timeout_add(800, self._apply_layout_change)

    def _apply_layout_change(self):
        self.layout_timer_id = None
        if self.on_layout_changed is not None:
            self.on_layout_changed()
        if self.running and self.last_start is not None:
            if self.layout_signature() != self.layout:
                self.restart()
        return self.GLib.SOURCE_REMOVE

    # ==================== Start/Stop ====================

    @property
    def running(self) -> bool:
        return self.mpv_manager.players

    def start(
        self,
        video: Path,
        fit: str,
        audio: bool,
        icon_size: int = 48,
        preferences: WallpaperPreferences | None = None,
        start_positions: list[float] | None = None,
    ):
        if self.restart_timer_id is not None:
            self.GLib.source_remove(self.restart_timer_id)
            self.restart_timer_id = None
            self.restarting = False

        video = video.expanduser().resolve()
        if not video.is_file():
            raise XaliveError(f'Video not found: {video}')

        if preferences is None:
            preferences = WallpaperPreferences()

        # Crossfade if possible and no position restore needed
        if start_positions is None and self._can_crossfade(icon_size, preferences):
            self._crossfade(video, fit, audio, preferences, start_positions)
            return

        if self.running:
            self.stop()

        self.icon_size = icon_size

        prefs_data = preferences.data if preferences else {}
        self.pause_on_activity = prefs_data.get('pause_on_activity', True)
        self.exceptions = prefs_data.get('pause_exceptions', [])
        self.watch_desktops = prefs_data.get('per_desktop', False)

        try:
            self._build_layers(video, fit, audio, prefs_data, start_positions=start_positions)

            if prefs_data.get('show_icons') and self._xfce_icons_available():
                self._create_icon_layer(preferences)
            else:
                for window in self.windows:
                    window.get_window().raise_()

            self.active_video = video
            self.last_start = (video, fit, audio, preferences)
            self.layout = self.layout_signature()

            self.timer_id = self.GLib.timeout_add_seconds(2, self._check_players)
            self.activity_timer_id = self.GLib.timeout_add(50, self._check_activity)

        except (OSError, RuntimeError) as e:
            self.stop()
            raise XaliveError(str(e)) from e

    def _can_crossfade(self, icon_size: int, preferences: WallpaperPreferences) -> bool:
        screen = self.display.get_default_screen()
        prefs = preferences.data
        return (
            self.running
            and not self.restarting
            and prefs.get('transition', True)
            and screen.is_composited()
            and icon_size == self.icon_size
            and self.layout_signature() == self.layout
            and (prefs.get('show_icons') and self._xfce_icons_available())
            == (self.icon_layer is not None)
        )

    def _crossfade(
        self,
        video: Path,
        fit: str,
        audio: bool,
        preferences: WallpaperPreferences,
        start_positions: list[float] | None = None,
    ):
        """Replace only the video layers: new ones fade in over old ones."""
        self._finish_transition()
        old = {
            'windows': list(self.windows),
            'players': self.mpv_manager.players,
            'socket_dir': self.mpv_manager.socket_dir,
        }
        self.windows.clear()
        self.mpv_manager = MpvManager(self.mpv_path, Path(tempfile.mkdtemp(prefix='xalive-')))
        prefs_data = preferences.data
        self.pause_on_activity = prefs_data.get('pause_on_activity', True)
        self.exceptions = prefs_data.get('pause_exceptions', [])
        self.watch_desktops = prefs_data.get('per_desktop', False)

        try:
            self._build_layers(
                video,
                fit,
                audio,
                prefs_data,
                above=old['windows'][-1].get_window(),
                start_positions=start_positions,
            )
            self._restack_icons_above_video()
        except (OSError, RuntimeError):
            for player in self.mpv_manager.players:
                if player.process.poll() is None:
                    player.terminate()
            for window in self.windows:
                window.destroy()
            import shutil

            shutil.rmtree(self.mpv_manager.socket_dir, ignore_errors=True)
            self.windows[:] = old['windows']
            self.mpv_manager = MpvManager(self.mpv_path, old['socket_dir'])
            self.mpv_manager.players = old['players']
            raise

        self.active_video = video
        self.last_start = (video, fit, audio, preferences)
        self.fade = {'old': old, 'ticks': 0, 'started': None}
        self.fade_timer_id = self.GLib.timeout_add(33, self._fade_tick)

    def _fade_tick(self):
        fade = self.fade
        if fade is None:
            self.fade_timer_id = None
            return self.GLib.SOURCE_REMOVE

        if fade['started'] is None:
            fade['ticks'] += 1
            waiting = fade['ticks'] < 150 and not (
                fade['ticks'] % 3 == 0 and all(p.wait_ready(0.1) for p in self.mpv_manager.players)
            )
            if waiting:
                return self.GLib.SOURCE_CONTINUE
            fade['started'] = time.monotonic()
            old = fade['old']
            for player in old['players']:
                player.pause()
            if self.paused:
                self.pause_all()

        progress = (time.monotonic() - fade['started']) / FADE_SECONDS
        if progress >= 1:
            self.fade_timer_id = None
            self._finish_transition()
            return self.GLib.SOURCE_REMOVE

        for window in self.windows:
            window.set_opacity(progress)
        return self.GLib.SOURCE_CONTINUE

    def _finish_transition(self):
        fade = self.fade
        if fade is None:
            return
        self.fade = None
        if self.fade_timer_id is not None:
            self.GLib.source_remove(self.fade_timer_id)
            self.fade_timer_id = None

        for window in self.windows:
            window.set_opacity(1.0)

        old = fade['old']
        for player in old['players']:
            if player.process.poll() is None:
                player.terminate()
        for player in old['players']:
            try:
                player.wait(timeout=3)
            except subprocess.TimeoutExpired:
                player.kill()
                player.wait()
        for window in old['windows']:
            window.destroy()
        import shutil

        shutil.rmtree(old['socket_dir'], ignore_errors=True)
        self._restack_icons_above_video()

    # ==================== Layer building ====================

    def _build_layers(
        self,
        video: Path,
        fit: str,
        audio: bool,
        prefs: dict,
        above=None,
        start_positions: list[float] | None = None,
    ):
        """Create one MPV layer per monitor area."""
        fps_limit = prefs.get('fps_limit', 0)
        volume = prefs.get('volume', 100)
        monitor_videos = prefs.get('monitor_videos', {})

        areas = self._active_monitor_areas()
        for area, names in areas.items():
            geometry = self.Gdk.Rectangle()
            geometry.x, geometry.y, geometry.width, geometry.height = area

            area_video = video
            for name in names:
                custom = Path(monitor_videos.get(name, '')).expanduser()
                if name in monitor_videos and custom.is_file():
                    area_video = custom.resolve()
                    break

            index = len(self.windows)
            window = self.Gtk.Window(type=self.Gtk.WindowType.TOPLEVEL)
            window.set_title('Xalive Wallpaper Video')
            window.set_wmclass('xalive-layer', 'Xalive-layer')
            window.set_decorated(False)
            window.set_app_paintable(True)
            window.set_type_hint(self.Gdk.WindowTypeHint.DESKTOP)
            window.stick()
            window.set_skip_taskbar_hint(True)
            window.set_skip_pager_hint(True)
            window.set_accept_focus(False)
            window.set_focus_on_map(False)
            window.set_keep_below(True)
            window.set_resizable(False)
            window.connect('window-state-event', self._on_layer_state)
            window.set_default_size(geometry.width, geometry.height)
            window.move(geometry.x, geometry.y)
            window.connect('delete-event', self._on_wallpaper_delete)
            window.realize()

            if above is not None:
                window.set_opacity(0.0)

            window.get_window().set_group(window.get_window())
            self._detach_from_app(window)
            window.show_all()

            if above is None:
                window.get_window().raise_()
            else:
                icons = self.icon_layer.window if self.icon_layer is not None else None
                if icons is not None and icons.get_window() is not None:
                    window.get_window().restack(icons.get_window(), False)
                else:
                    window.get_window().restack(above, True)

            self.windows.append(window)

            xwindow = window.get_window()
            if not isinstance(xwindow, self.GdkX11.X11Window):
                raise RuntimeError('GTK did not create an X11 window.')

            xid = xwindow.get_xid()
            self.mpv_manager.start_players(
                areas=[{'window_xid': xid}],
                video=area_video,
                fit=fit,
                audio=(audio and index == 0),
                volume=volume,
                fps_limit=fps_limit,
                start_positions=start_positions,
            )

        if not self.windows:
            raise RuntimeError('No monitors found.')

    # ==================== Activity & Desktop monitoring ====================

    def _check_activity(self):
        if not self.running:
            return self.GLib.SOURCE_REMOVE

        self._watch_virtual_desktop()

        if not self.pause_on_activity or self.x11 is None:
            return self.GLib.SOURCE_CONTINUE

        if self.manual_paused:
            return self.GLib.SOURCE_CONTINUE

        props = self.x11
        windows = props.get(props.root, '_NET_CLIENT_LIST_STACKING')
        current = props.get(props.root, '_NET_CURRENT_DESKTOP')
        desktop = current[0] if current else None

        self.ignored_windows.intersection_update(windows)

        blocked = any(self._window_blocks_wallpaper(xid, desktop) for xid in reversed(windows[-6:]))
        self.set_paused(blocked)
        return self.GLib.SOURCE_CONTINUE

    def _watch_virtual_desktop(self):
        if not self.watch_desktops or self.on_desktop_changed is None or self.x11 is None:
            return
        desktop = self.current_desktop()
        if desktop is not None and desktop != self.current_desktop_index:
            previous = self.current_desktop_index
            self.current_desktop_index = desktop
            if self.on_desktop_changed:
                self.on_desktop_changed(desktop, previous)

    def current_desktop(self) -> int | None:
        if self.x11 is None:
            try:
                self.x11 = XProps()
            except Exception:
                return None
        current = self.x11.get(self.x11.root, '_NET_CURRENT_DESKTOP')
        return current[0] if current else None

    def _window_blocks_wallpaper(self, xid: int, desktop: int | None) -> bool:
        if xid in self.ignored_windows:
            return False

        props = self.x11
        types = props.get(xid, '_NET_WM_WINDOW_TYPE', 'atom')
        pids = props.get(xid, '_NET_WM_PID')

        if (pids and pids[0] == os.getpid()) or (
            '_NET_WM_WINDOW_TYPE_DOCK' in types or '_NET_WM_WINDOW_TYPE_DESKTOP' in types
        ):
            self.ignored_windows.add(xid)
            return False

        state = props.get(xid, '_NET_WM_STATE', 'atom')
        covers_screen = '_NET_WM_STATE_FULLSCREEN' in state or (
            '_NET_WM_STATE_MAXIMIZED_HORZ' in state and '_NET_WM_STATE_MAXIMIZED_VERT' in state
        )
        if not covers_screen or '_NET_WM_STATE_HIDDEN' in state:
            return False

        window_desktop = props.get(xid, '_NET_WM_DESKTOP')
        if (
            window_desktop
            and desktop is not None
            and window_desktop[0] not in (desktop, 0xFFFFFFFF)
        ):
            return False

        classes = {name.casefold() for name in props.get(xid, 'WM_CLASS')}
        excepted = {name.casefold() for name in self.exceptions}
        return not (classes & excepted)

    # ==================== Playback control ====================

    def set_paused(self, paused: bool):
        if paused == self.paused:
            return
        self.paused = paused
        self.mpv_manager.send_property('pause', paused)

    def set_volume(self, volume: int):
        self.mpv_manager.send_property('volume', volume)

    def set_manual_pause(self, paused: bool):
        self.manual_paused = paused
        if paused or not self.pause_on_activity:
            self.set_paused(paused)
        else:
            self._check_activity()

    def set_pause_on_activity(self, enabled: bool):
        self.pause_on_activity = enabled
        if not enabled:
            self.set_paused(self.manual_paused)

    def set_icon_size(self, size: int):
        self.icon_size = max(ICON_SIZE_MIN, min(int(size), ICON_SIZE_MAX))
        if self.icon_layer is not None:
            self.icon_layer.set_icon_size(self.icon_size)

    def set_show_icons(self, enabled: bool):
        # The icon layer is created/destroyed on start(); re-apply to reflect the change.
        if self.running and self.last_start is not None:
            video, fit, audio, preferences = self.last_start
            self.start(video, fit, audio, self.icon_size, preferences)

    def set_per_desktop(self, enabled: bool):
        self.watch_desktops = enabled
        if enabled:
            self.current_desktop_index = self.current_desktop()

    def desktop_names(self) -> list[str]:
        if self.current_desktop() is None:
            return []
        props = self.x11
        if props is None:
            return []
        count = props.get(props.root, '_NET_NUMBER_OF_DESKTOPS')
        names = props.get(props.root, '_NET_DESKTOP_NAMES', 'text')
        return [
            names[n] if n < len(names) and names[n] else '' for n in range(count[0] if count else 0)
        ]

    @staticmethod
    def _preview_cache_dir() -> Path:
        return Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'xalive' / 'previews'

    @staticmethod
    def preview_cache_size() -> int:
        cache_dir = WallpaperController._preview_cache_dir()
        if not cache_dir.is_dir():
            return 0
        return sum(
            entry.stat().st_size
            for entry in cache_dir.iterdir()
            if entry.is_file() and not entry.is_symlink()
        )

    @staticmethod
    def clear_preview_cache() -> None:
        cache_dir = WallpaperController._preview_cache_dir()
        if cache_dir.exists():
            shutil.rmtree(cache_dir, ignore_errors=True)

    def pause_all(self):
        self.mpv_manager.pause_all()

    def resume_all(self):
        self.mpv_manager.resume_all()

    def capture_player_positions(self) -> list[float | None]:
        """Get current playback positions from all players."""
        return self.mpv_manager.capture_positions()

    def _check_players(self):
        for player in self.mpv_manager.players:
            if player.process.poll() is not None:
                self.timer_id = None
                raise XaliveError(f'mpv ended unexpectedly (status {player.process.returncode}).')
        self._watch_virtual_desktop()
        self._restore_stacking()
        return self.GLib.SOURCE_CONTINUE

    # ==================== Icon layer ====================

    def _xfce_icons_available(self) -> bool:
        import shutil

        return shutil.which('xfconf-query') is not None and self._xfdesktop_is_running()

    def _xfdesktop_is_running(self) -> bool:
        if XfceIconLayer._xfdesktop_pid is not None:
            try:
                if (
                    Path(f'/proc/{XfceIconLayer._xfdesktop_pid}/comm').read_text().strip()
                    == 'xfdesktop'
                ):
                    return True
            except OSError:
                pass
            XfceIconLayer._xfdesktop_pid = None

        try:
            for process in Path('/proc').iterdir():
                if not process.name.isdigit():
                    continue
                if (process / 'comm').read_text().strip() == 'xfdesktop':
                    XfceIconLayer._xfdesktop_pid = process.name
                    return True
        except OSError:
            pass
        return False

    def _create_icon_layer(self, preferences: WallpaperPreferences):
        from .icons import XfceIconLayer

        desktop_window = self._find_xfdesktop_window()
        icon_layer = XfceIconLayer(
            self.Gtk,
            self.Gdk,
            self.Gio,
            self.GLib,
            self.GdkPixbuf,
            self.Pango,
            self.windows,
            on_stop=self.stop,
            icon_size=self.icon_size,
            icon_positions=preferences.data.get('icon_positions', {}),
            on_positions_changed=preferences.save,
        )
        self.icon_layer = icon_layer
        self.desktop_window = desktop_window
        try:
            icon_layer.hide_native_icons()
            for window in self.windows:
                window.get_window().restack(desktop_window, True)
            icon_layer.create_window()
            self.icon_layer_error = None
        except (OSError, RuntimeError):
            if icon_layer.window is not None:
                icon_layer.window.destroy()
            icon_layer.restore_native_icons()
            self.icon_layer = None
            self.desktop_window = None
            raise

    def _find_xfdesktop_window(self):
        from .x11 import find_xfdesktop_window

        return find_xfdesktop_window(self.display, self.GdkX11)

    def _restack_icons_above_video(self):
        if not self.windows or self.icon_layer is None or self.icon_layer.window is None:
            return
        icon_window = self.icon_layer.window.get_window()
        video_window = self.windows[-1].get_window()
        if icon_window is not None and video_window is not None:
            icon_window.restack(video_window, True)

    def _restore_stacking(self):
        if (
            self.restarting
            or self.fade is not None
            or self.icon_layer is None
            or self.icon_layer.window is None
            or self.desktop_window is None
            or self.x11 is None
        ):
            return

        chain = [self.desktop_window] + self.windows + [self.icon_layer.window]
        ids = [w.get_xid() if hasattr(w, 'get_xid') else w.get_window().get_xid() for w in chain]
        stack = self.x11.get(self.x11.root, '_NET_CLIENT_LIST_STACKING')
        if any(i not in stack for i in ids):
            return

        others = [n for n, xid in enumerate(stack) if xid not in ids]
        ours = [stack.index(i) for i in ids[1:]]
        now = time.monotonic()
        in_order = ours[-1] > max(ours[:-1]) and (not others or max(ours) < min(others))

        if in_order or now - self.last_stack_fix < 15:
            return

        self.last_stack_fix = now
        for window in self.windows:
            window.get_window().restack(self.desktop_window, True)
        self._restack_icons_above_video()

    # ==================== XFCE desktop recovery ====================

    def _watch_desktop(self):
        if self.restarting or self.last_start is None:
            return
        if not self.last_start[3].data.get('show_icons'):
            return
        if not self._xfdesktop_is_running():
            self._ensure_xfdesktop()
            return
        if self.icon_layer is None:
            try:
                self._create_icon_layer(self.last_start[3])
            except (OSError, RuntimeError) as error:
                message = f'Could not restore the XFCE desktop icon layer: {error}'
                if message != self.icon_layer_error:
                    print(message, file=sys.stderr)
                    self.icon_layer_error = message

    @staticmethod
    def _ensure_xfdesktop():
        import shutil

        if XfceIconLayer._xfdesktop_is_running():
            return
        executable = shutil.which('xfdesktop')
        if executable is None:
            return
        try:
            subprocess.Popen(
                [executable],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as error:
            print(f'Could not restart xfdesktop: {error}', file=sys.stderr)

    # ==================== Cleanup ====================

    def stop(self):
        if self.restart_timer_id is not None and not self.restarting:
            self.GLib.source_remove(self.restart_timer_id)
            self.restart_timer_id = None

        for timer in ('timer_id', 'activity_timer_id', 'fade_timer_id', 'layout_timer_id'):
            tid = getattr(self, timer)
            if tid is not None:
                self.GLib.source_remove(tid)
                setattr(self, timer, None)

        self.paused = False
        self.manual_paused = False
        self._finish_transition()

        was_running = self.running or self.icon_layer is not None
        self.mpv_manager.stop_all()
        for window in self.windows:
            window.destroy()
        self.windows.clear()

        if self.icon_layer is not None:
            self.icon_layer.stop_refresh()
            if self.icon_layer.window is not None:
                self.icon_layer.window.destroy()
            self.icon_layer.restore_native_icons()
            self.icon_layer = None
            if not self.restarting:
                self._ensure_xfdesktop()

        self.active_video = None

        if was_running and self.on_stopped is not None and not self.restarting:
            self.on_stopped()

    def restart(self, attempts: int = 12):
        positions = self.capture_player_positions()
        self.restarting = True
        self.stop()
        self._try_restart(attempts, positions)

    def _try_restart(self, attempts: int, positions: list[float | None]):
        video, fit, audio, preferences = self.last_start
        try:
            self.start(video, fit, audio, self.icon_size, preferences, start_positions=positions)
        except (OSError, RuntimeError) as error:
            XfceIconLayer.ensure_xfdesktop()
            if attempts > 1:
                self.restart_timer_id = self.GLib.timeout_add_seconds(
                    1, self._retry_restart, attempts - 1, positions
                )
                return
            self.restarting = False
            raise XaliveError(f'Failed to readapt wallpaper to new resolution: {error}') from error

    def _retry_restart(self, attempts: int, positions: list[float | None]):
        self.restart_timer_id = None
        self._try_restart(attempts, positions)
        return self.GLib.SOURCE_REMOVE

    # ==================== Helpers ====================

    @staticmethod
    def _detach_from_app(window):
        try:
            props = XProps()
            xid = window.get_window().get_xid()
            props.set_cardinal(xid, '_NET_WM_PID', 1)
            props.delete(xid, 'WM_CLIENT_LEADER')
        except OSError:
            pass

    @staticmethod
    def _on_layer_state(window, event):
        Gdk = (
            window.get_window()
            .get_display()
            .get_default_screen()
            .get_display()
            .__class__.__module__.split('.')[0]
        )
        if event.changed_mask & event.new_window_state & Gdk.WindowState.ICONIFIED:
            from gi.repository import GLib

            GLib.idle_add(lambda: window.deiconify() and False)
        return False

    def _on_wallpaper_delete(self, *_args):
        self.stop()
        return True

    # ==================== Desktop positions ====================

    def get_desktop_positions(self, desktop: int) -> list[float] | None:
        return self.desktop_positions.get(str(desktop))

    def set_desktop_positions(self, desktop: int, positions: list[float]):
        self.desktop_positions[str(desktop)] = positions
        if self.last_start is not None:
            _, _, _, prefs = self.last_start
            prefs.data['desktop_positions'][str(desktop)] = positions
            prefs.save()

    def clear_desktop_positions(self, desktop: int):
        self.desktop_positions.pop(str(desktop), None)
        if self.last_start is not None:
            _, _, _, prefs = self.last_start
            prefs.data['desktop_positions'].pop(str(desktop), None)
            prefs.save()

    # XfceIconLayer class reference (for static methods)
    XfceIconLayer = None  # Set by importer
    os = None  # Set by importer
    subprocess = None  # Set by importer
    sys = None  # Set by importer
