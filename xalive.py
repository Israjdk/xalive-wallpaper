#!/usr/bin/env python3
"""Set a video wallpaper on X11, with a GTK control window."""

import argparse
import concurrent.futures
import ctypes
import hashlib
import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
import threading
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import xalive_sources as sources  # noqa: E402
from xalive_i18n import tr  # noqa: E402
from xalive_x11 import XProps  # noqa: E402
import xalive_workshop as workshop  # noqa: E402


FPS_LIMITS = (0, 60, 30, 24, 15)
FADE_SECONDS = 0.7
ICON_SIZE_MIN = 24
ICON_SIZE_MAX = 128
THUMB_WIDTH = 112
THUMBNAIL_FRAME_COUNT = 4
GALLERY_THUMB_WIDTH = 164
GALLERY_THUMB_HEIGHT = 92
WORKSHOP_THUMB_WIDTH = 120
WORKSHOP_THUMB_HEIGHT = 90
THUMB_HEIGHT = 84
THUMB_CACHE = (
    Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    / "xalive"
    / "thumbs"
)
PREVIEW_CACHE = THUMB_CACHE.parent / "previews"
PREVIEW_CACHE_LIMIT = 128 * 1024 * 1024
PREVIEW_DATA_LIMIT = 8 * 1024 * 1024
PREVIEW_CACHE_LOCK = threading.Lock()
BROWSER_SITES = [
    ("MoeWalls", "https://moewalls.com/"),
    ("MyLiveWallpapers", "https://mylivewallpapers.com/"),
    ("MotionBGs", "https://motionbgs.com/"),
    ("Pixabay (videos)", "https://pixabay.com/videos/"),
    ("Internet Archive", "https://archive.org/"),
]
VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".webm", ".mov", ".avi", ".m4v", ".ogv", ".wmv", ".flv", ".mpg", ".mpeg",
}


def preview_cache_size(cache_dir=PREVIEW_CACHE, extra_dirs=()):
    with PREVIEW_CACHE_LOCK:
        size = 0
        for directory in (cache_dir, *extra_dirs):
            if directory.is_dir():
                size += sum(
                    entry.stat().st_size
                    for entry in directory.iterdir()
                    if entry.is_file() and not entry.is_symlink()
                )
        return size


def clear_preview_cache(cache_dir=PREVIEW_CACHE, extra_dirs=()):
    with PREVIEW_CACHE_LOCK:
        for directory in (cache_dir, *extra_dirs):
            if directory.exists():
                shutil.rmtree(directory)


def _trim_preview_cache(cache_dir):
    files = [
        entry
        for entry in cache_dir.iterdir()
        if entry.is_file() and not entry.is_symlink()
    ]
    size = sum(entry.stat().st_size for entry in files)
    for entry in sorted(files, key=lambda path: path.stat().st_atime_ns):
        if size <= PREVIEW_CACHE_LIMIT:
            break
        size -= entry.stat().st_size
        entry.unlink()


def cached_preview_data(url, loader, enabled=True, cache_dir=PREVIEW_CACHE):
    cache_path = cache_dir / (hashlib.sha256(url.encode("utf-8")).hexdigest() + ".bin")
    if enabled:
        with PREVIEW_CACHE_LOCK:
            try:
                data = cache_path.read_bytes()
            except FileNotFoundError:
                pass
            else:
                if len(data) > PREVIEW_DATA_LIMIT:
                    raise ValueError("Cached preview is too large")
                os.utime(cache_path, None)
                return data

    data = loader()
    if not isinstance(data, bytes):
        raise ValueError("Preview loader returned invalid data")
    if len(data) > PREVIEW_DATA_LIMIT:
        raise ValueError("Preview image is too large to cache")
    if enabled:
        with PREVIEW_CACHE_LOCK:
            cache_dir.mkdir(parents=True, exist_ok=True)
            temporary = cache_path.with_name(
                f".{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp"
            )
            try:
                temporary.write_bytes(data)
                os.replace(temporary, cache_path)
                _trim_preview_cache(cache_dir)
            finally:
                temporary.unlink(missing_ok=True)
    return data


MODE_PATTERN = re.compile(r"\d{3,5}x\d{3,5}(?:_\d+(?:\.\d+)?)?")
OUTPUT_PATTERN = re.compile(
    r"^(\S+) (connected|disconnected)(?: primary)?(?: (\d+)x(\d+)\+(-?\d+)\+(-?\d+))?"
)


def query_outputs():
    """Connected monitors from xrandr: name, current mode, position and available modes."""
    try:
        result = subprocess.run(
            ["xrandr", "--query"], capture_output=True, text=True, timeout=5
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    outputs = []
    current = None
    for line in result.stdout.splitlines():
        if line[:1].isspace():
            if current is None:
                continue
            parts = line.split()
            if parts and MODE_PATTERN.fullmatch(parts[0]):
                if parts[0] not in current["modes"]:
                    current["modes"].append(parts[0])
                if any("*" in rate for rate in parts[1:]):
                    current["mode"] = parts[0]
                if any("+" in rate for rate in parts[1:]):
                    current["preferred"] = parts[0]
            continue
        match = OUTPUT_PATTERN.match(line)
        if match is None or match.group(2) != "connected":
            current = None
            continue
        current = {
            "name": match.group(1),
            "mode": None,
            "preferred": None,
            "modes": [],
            "geometry": tuple(int(v) for v in match.group(3, 4, 5, 6))
            if match.group(3)
            else None,
        }
        outputs.append(current)
    for output in outputs:
        if output["mode"] is None and output["geometry"] is not None:
            output["mode"] = f"{output['geometry'][0]}x{output['geometry'][1]}"
    return outputs


def set_output_mode(name, mode):
    output = next(
        (item for item in query_outputs() if item["name"] == name), None
    )
    if output is None or output["geometry"] is None:
        return False, f"{name} is not an active monitor"
    try:
        result = subprocess.run(
            ["xrandr", "--output", name, "--mode", mode],
            capture_output=True,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    return result.returncode == 0, result.stderr.strip()


def apply_saved_modes(preferences):
    for output in query_outputs():
        if output["geometry"] is None:
            continue
        mode = preferences.data["monitor_modes"].get(output["name"])
        if mode and mode in output["modes"] and mode != output["mode"]:
            ok, message = set_output_mode(output["name"], mode)
            if not ok:
                print(f"Could not set {output['name']} to {mode}: {message}", file=sys.stderr)


def configure_steam_cookie_storage(cookie_manager, webkit, data_home):
    cookie_manager.set_persistent_storage(
        str(Path(data_home) / "cookies.sqlite"),
        webkit.CookiePersistentStorage.SQLITE,
    )


class WallpaperPreferences:
    def __init__(self):
        config_home = Path(
            os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")
        )
        self.path = config_home / "xalive" / "settings.json"
        legacy_path = config_home / "livewallpaper" / "settings.json"
        if not self.path.exists() and legacy_path.is_file():
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(legacy_path, self.path)
            except OSError as error:
                print(f"Could not migrate old settings: {error}", file=sys.stderr)
        self.data = {
            "icon_size": 48,
            "show_icons": True,
            "language": "auto",
            "icon_positions": {},
            "pause_on_activity": True,
            "pause_exceptions": [],
            "library_folder": "",
            "restore_last": True,
            "last_video": "",
            "last_fit": "cover",
            "last_audio": False,
            "fps_limit": 0,
            "volume": 100,
            "favorites": [],
            "favorites_only": False,
            "workshop_favorites_only": False,
            "transition": True,
            "per_desktop": False,
            "desktop_videos": {},
            "steam_folders": [],
            "monitor_modes": {},
            "monitor_videos": {},
            "preview_cache": True,
        }
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as error:
            print(f"Could not load wallpaper preferences: {error}", file=sys.stderr)
            return

        if isinstance(saved, dict):
            size = saved.get("icon_size", 48)
            positions = saved.get("icon_positions", {})
            if isinstance(saved.get("library_folder"), str):
                self.data["library_folder"] = saved["library_folder"]
            exceptions = saved.get("pause_exceptions")
            if isinstance(exceptions, list):
                self.data["pause_exceptions"] = [
                    name for name in exceptions if isinstance(name, str) and name
                ]
            if isinstance(saved.get("last_video"), str):
                self.data["last_video"] = saved["last_video"]
            desktop_videos = saved.get("desktop_videos")
            if isinstance(desktop_videos, dict):
                self.data["desktop_videos"] = {
                    index: path
                    for index, path in desktop_videos.items()
                    if isinstance(index, str) and index.isdigit() and isinstance(path, str) and path
                }
            volume = saved.get("volume")
            if isinstance(volume, int) and not isinstance(volume, bool) and 0 <= volume <= 100:
                self.data["volume"] = volume
            favorites = saved.get("favorites")
            if isinstance(favorites, list):
                self.data["favorites"] = [path for path in favorites if isinstance(path, str)]
            for key in ("favorites_only", "workshop_favorites_only", "transition", "per_desktop"):
                if isinstance(saved.get(key), bool):
                    self.data[key] = saved[key]
            if saved.get("fps_limit") in FPS_LIMITS:
                self.data["fps_limit"] = saved["fps_limit"]
            if saved.get("last_fit") in ("cover", "contain"):
                self.data["last_fit"] = saved["last_fit"]
            if saved.get("language") in ("auto", "es", "en"):
                self.data["language"] = saved["language"]
            folders = saved.get("steam_folders")
            if isinstance(folders, list):
                self.data["steam_folders"] = [
                    folder for folder in folders if isinstance(folder, str) and folder
                ]
            for key in ("restore_last", "last_audio", "show_icons", "preview_cache"):
                if isinstance(saved.get(key), bool):
                    self.data[key] = saved[key]
            modes = saved.get("monitor_modes")
            if isinstance(modes, dict):
                self.data["monitor_modes"] = {
                    name: mode
                    for name, mode in modes.items()
                    if isinstance(name, str)
                    and isinstance(mode, str)
                    and MODE_PATTERN.fullmatch(mode)
                }
            videos = saved.get("monitor_videos")
            if isinstance(videos, dict):
                self.data["monitor_videos"] = {
                    name: path
                    for name, path in videos.items()
                    if isinstance(name, str) and isinstance(path, str) and path
                }
            if isinstance(saved.get("pause_on_activity"), bool):
                self.data["pause_on_activity"] = saved["pause_on_activity"]
            if isinstance(size, int) and ICON_SIZE_MIN <= size <= ICON_SIZE_MAX:
                self.data["icon_size"] = size
            if isinstance(positions, dict):
                self.data["icon_positions"] = {
                    path: position
                    for path, position in positions.items()
                    if isinstance(path, str)
                    and isinstance(position, list)
                    and len(position) == 2
                    and all(isinstance(value, int) for value in position)
                }

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            self.path.chmod(0o600)
        except OSError as error:
            print(f"Could not save wallpaper preferences: {error}", file=sys.stderr)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Set a video as the live wallpaper on an X11 desktop."
    )
    parser.add_argument(
        "video",
        type=Path,
        nargs="?",
        help="video file to play directly instead of opening the graphical interface",
    )
    parser.add_argument(
        "--fit",
        choices=("contain", "cover"),
        default="cover",
        help="fit the video inside each monitor or fill it by cropping (default: cover)",
    )
    parser.add_argument(
        "--audio",
        action="store_true",
        help="enable the video's audio (muted by default)",
    )
    parser.add_argument(
        "--mpv",
        default="mpv",
        help="mpv executable to use (default: mpv)",
    )
    parser.add_argument(
        "--background",
        action="store_true",
        help="start without showing the window (used by session autostart)",
    )
    return parser.parse_args()


AUTOSTART_FILE = (
    Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    / "autostart"
    / "xalive.desktop"
)
LEGACY_AUTOSTART_FILE = AUTOSTART_FILE.with_name("livewallpaper.desktop")


def desktop_quote(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"').replace("`", "\\`").replace("$", "\\$") + '"'


def autostart_enabled():
    return AUTOSTART_FILE.is_file()


def set_autostart(enabled):
    LEGACY_AUTOSTART_FILE.unlink(missing_ok=True)
    if not enabled:
        AUTOSTART_FILE.unlink(missing_ok=True)
        return
    script = Path(__file__).resolve()
    command = f"{desktop_quote(sys.executable)} {desktop_quote(str(script))} --background"
    AUTOSTART_FILE.parent.mkdir(parents=True, exist_ok=True)
    AUTOSTART_FILE.write_text(
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Xalive Wallpaper\n"
        "Comment=Animated video wallpaper\n"
        f"Exec={command}\n"
        "Icon=video-display\n"
        "Terminal=false\n"
        "X-GNOME-Autostart-enabled=true\n"
        "X-GNOME-Autostart-Delay=3\n",
        encoding="utf-8",
    )


def keep_layer_visible(Gdk, GLib, window, event):
    # Docks such as Plank minimize every window of the app on click; the layers must stay up.
    if event.changed_mask & Gdk.WindowState.ICONIFIED and event.new_window_state & Gdk.WindowState.ICONIFIED:
        GLib.idle_add(lambda: window.deiconify() and False)
    return False


def detach_from_app(window):
    # Without a PID or client leader, Bamf (used by Plank) cannot file the layer under Xalive.
    try:
        props = XProps()
        xid = window.get_window().get_xid()
        props.set_cardinal(xid, "_NET_WM_PID", 1)
        props.delete(xid, "WM_CLIENT_LEADER")
    except OSError:
        pass


def die_with_parent():
    # PR_SET_PDEATHSIG: the kernel stops mpv if Xalive dies without cleaning up (kill, crash).
    try:
        ctypes.CDLL("libc.so.6", use_errno=True).prctl(1, signal.SIGTERM)
    except OSError:
        pass


class XfceIconLayer:
    style_property = "/desktop-icons/style"

    def __init__(
        self,
        Gtk,
        Gdk,
        Gio,
        GLib,
        GdkPixbuf,
        Pango,
        wallpaper_windows,
        on_stop=None,
        icon_size=48,
        icon_positions=None,
        on_positions_changed=None,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.Gio = Gio
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.Pango = Pango
        self.icon_provider = self.Gtk.CssProvider()
        self.icon_provider.load_from_data(
            b"window.live-wallpaper-icons {"
            b" background-color: transparent; background-image: none;"
            b"}"
            b"eventbox.live-wallpaper-icon {"
            b" background-color: transparent; background-image: none;"
            b" border: none;"
            b"}"
            b"label.live-wallpaper-icon-label { font-size: 8pt; }"
        )
        self.wallpaper_windows = wallpaper_windows
        self.desktop_path = Path(
            GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
            or Path.home() / "Desktop"
        )
        self.original_style = None
        self.style_was_missing = False
        self.window = None
        self.fixed = None
        self.paths = []
        self.active_menu = None
        self.on_stop = on_stop
        self.icon_size = icon_size
        self.icon_positions = icon_positions if icon_positions is not None else {}
        self.on_positions_changed = on_positions_changed
        self.icon_widgets = {}
        self.screen_width = 0
        self.screen_height = 0
        self.grid_cell_width = self.cell_width_for_size(self.icon_size)
        self.grid_cell_height = self.icon_size + 16
        self.drag = None
        self.refresh_timer_id = None
        self.debounce_id = None
        self.monitor = None

    _xfdesktop_pid = None

    @staticmethod
    def xfdesktop_is_running():
        # Re-check the last known PID first; scanning all of /proc is only needed after a restart.
        cls = XfceIconLayer
        if cls._xfdesktop_pid is not None:
            try:
                if Path(f"/proc/{cls._xfdesktop_pid}/comm").read_text().strip() == "xfdesktop":
                    return True
            except OSError:
                pass
            cls._xfdesktop_pid = None
        try:
            processes = list(Path("/proc").iterdir())
        except OSError:
            return False

        for process in processes:
            if not process.name.isdigit():
                continue
            try:
                if (process / "comm").read_text().strip() == "xfdesktop":
                    cls._xfdesktop_pid = process.name
                    return True
            except OSError:
                continue
        return False

    @staticmethod
    def ensure_xfdesktop():
        """Relaunch xfdesktop if it crashed (it can segfault when the screen layout changes)."""
        if XfceIconLayer.xfdesktop_is_running():
            return
        executable = shutil.which("xfdesktop")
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
            print(f"Could not restart xfdesktop: {error}", file=sys.stderr)

    @classmethod
    def available(cls):
        return shutil.which("xfconf-query") is not None and cls.xfdesktop_is_running()

    @staticmethod
    def find_xfdesktop_window(display, GdkX11):
        wmctrl = shutil.which("wmctrl")
        if wmctrl is None:
            raise RuntimeError(
                "wmctrl is required for XFCE desktop stacking "
                "(on Linux Mint: sudo apt install wmctrl)."
            )

        result = subprocess.run(
            [wmctrl, "-l", "-x"],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise RuntimeError(f"Could not inspect XFCE windows with wmctrl: {message}")

        for line in result.stdout.splitlines():
            fields = line.split(maxsplit=3)
            if len(fields) < 3 or fields[2].casefold() != "xfdesktop.xfdesktop":
                continue
            try:
                xid = int(fields[0], 16)
            except ValueError as error:
                raise RuntimeError("wmctrl returned an invalid XFCE window ID.") from error
            window = GdkX11.X11Window.foreign_new_for_display(display, xid)
            if window is None:
                raise RuntimeError("Could not access XFCE's desktop window.")
            return window

        raise RuntimeError("Could not find XFCE's desktop window for video stacking.")

    def query_style(self):
        result = subprocess.run(
            [
                "xfconf-query",
                "-c",
                "xfce4-desktop",
                "-p",
                self.style_property,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            try:
                return int(result.stdout.strip())
            except ValueError as error:
                raise RuntimeError("XFCE returned an invalid desktop icon style.") from error

        message = (result.stderr + result.stdout).lower()
        if "does not exist" in message or "no existe" in message:
            return None
        raise RuntimeError(f"Could not read XFCE desktop settings: {message.strip()}")

    def set_style(self, value, create=False):
        command = [
            "xfconf-query",
            "-c",
            "xfce4-desktop",
            "-p",
            self.style_property,
        ]
        if create:
            command.extend(["-n", "-t", "int"])
        command.extend(["-s", str(value)])
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise RuntimeError(f"Could not change XFCE desktop icon style: {message}")

    def hide_native_icons(self):
        self.original_style = self.query_style()
        self.style_was_missing = self.original_style is None
        if self.original_style != 0:
            self.set_style(0, create=self.style_was_missing)

    def restore_native_icons(self):
        try:
            current_style = self.query_style()
        except RuntimeError as error:
            print(f"Could not restore XFCE desktop icons: {error}", file=sys.stderr)
            return
        if current_style != 0:
            return

        if self.original_style is None:
            if not self.style_was_missing:
                return
            result = subprocess.run(
                [
                    "xfconf-query",
                    "-c",
                    "xfce4-desktop",
                    "-p",
                    self.style_property,
                    "-r",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
        elif self.original_style != 0:
            result = subprocess.run(
                [
                    "xfconf-query",
                    "-c",
                    "xfce4-desktop",
                    "-p",
                    self.style_property,
                    "-s",
                    str(self.original_style),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
        else:
            return

        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            print(f"Could not restore XFCE desktop icons: {message}", file=sys.stderr)

    def desktop_app_for_path(self, path):
        if path.suffix.lower() != ".desktop":
            return None
        try:
            return self.Gio.DesktopAppInfo.new_from_filename(str(path))
        except self.GLib.Error:
            return None

    def icon_for_path(self, path, size, desktop_app=None):
        try:
            icon = desktop_app.get_icon() if desktop_app is not None else None
            if icon is None:
                info = self.Gio.File.new_for_path(str(path)).query_info(
                    "standard::icon",
                    self.Gio.FileQueryInfoFlags.NONE,
                    None,
                )
                icon = info.get_icon()
            if icon is not None:
                icon_info = self.Gtk.IconTheme.get_default().lookup_by_gicon(
                    icon,
                    size,
                    self.Gtk.IconLookupFlags.FORCE_SIZE,
                )
                if icon_info is not None:
                    return icon_info.load_icon()
        except self.GLib.Error:
            pass

        fallback = "folder" if path.is_dir() else "text-x-generic"
        try:
            return self.Gtk.IconTheme.get_default().load_icon(
                fallback,
                size,
                self.Gtk.IconLookupFlags.FORCE_SIZE,
            )
        except self.GLib.Error:
            return None

    def refresh(self):
        try:
            current_paths = sorted(
                (path for path in self.desktop_path.iterdir() if not path.name.startswith(".")),
                key=lambda path: path.name.casefold(),
            )
        except FileNotFoundError:
            current_paths = []
        except OSError as error:
            print(f"Could not read {self.desktop_path}: {error}", file=sys.stderr)
            return self.GLib.SOURCE_CONTINUE

        if current_paths == self.paths and self.icon_widgets:
            return self.GLib.SOURCE_CONTINUE

        self.paths = current_paths
        current_path_strings = {str(path) for path in current_paths}
        saved_positions = {
            path: position
            for path, position in self.icon_positions.items()
            if path in current_path_strings
        }
        self.icon_positions.clear()
        self.icon_positions.update(saved_positions)
        for widget in self.icon_widgets.values():
            self.fixed.remove(widget)
        self.icon_widgets.clear()
        widgets = []
        for path in current_paths:
            desktop_app = self.desktop_app_for_path(path)
            pixbuf = self.icon_for_path(path, self.icon_size, desktop_app)
            label = desktop_app.get_name() if desktop_app is not None else path.name
            widget = self.create_icon_widget(path, label, pixbuf)
            self.icon_widgets[str(path)] = widget
            widgets.append((path, widget))
            self.fixed.put(widget, 0, 0)
            widget.show_all()

        if widgets:
            self.grid_cell_width = max(
                self.cell_width_for_size(self.icon_size),
                *(widget.get_preferred_size()[1].width for _, widget in widgets),
            )
            self.grid_cell_height = max(
                self.icon_size + 16,
                *(widget.get_preferred_size()[1].height for _, widget in widgets),
            )

        for index, (path, widget) in enumerate(widgets):
            x, y = self.position_for_path(path, index)
            self.fixed.move(widget, x, y)
        if self.on_positions_changed is not None:
            self.on_positions_changed()
        self.window.show_all()
        return self.GLib.SOURCE_CONTINUE

    def launch_path(self, path):
        try:
            if path.suffix.lower() == ".desktop":
                desktop_app = self.desktop_app_for_path(path)
                if desktop_app is not None:
                    desktop_app.launch([], None)
                    return
            self.Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except (self.GLib.Error, OSError) as error:
            print(f"Could not open {path}: {error}", file=sys.stderr)

    def show_error_dialog(self, text):
        dialog = self.Gtk.MessageDialog(
            message_type=self.Gtk.MessageType.ERROR,
            buttons=self.Gtk.ButtonsType.CLOSE,
            text=text,
        )
        dialog.set_keep_above(True)
        dialog.run()
        dialog.destroy()

    def rename_path(self, path):
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title="Rename")
        dialog.add_button("Cancel", Gtk.ResponseType.CANCEL)
        dialog.add_button("Rename", Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        dialog.set_position(Gtk.WindowPosition.CENTER)
        entry = Gtk.Entry(text=path.name)
        entry.set_activates_default(True)
        entry.set_width_chars(36)
        box = dialog.get_content_area()
        box.set_border_width(12)
        box.add(entry)
        stem_end = len(path.stem) if path.is_file() else len(path.name)
        dialog.show_all()
        entry.select_region(0, stem_end)
        response = dialog.run()
        new_name = entry.get_text().strip()
        dialog.destroy()
        if response != Gtk.ResponseType.OK or not new_name or new_name == path.name:
            return
        if "/" in new_name:
            self.show_error_dialog("The name cannot contain '/'.")
            return
        try:
            self.Gio.File.new_for_path(str(path)).set_display_name(new_name, None)
        except self.GLib.Error as error:
            self.show_error_dialog(f"Could not rename: {error.message}")
            return
        self.refresh()

    def trash_path(self, path):
        dialog = self.Gtk.MessageDialog(
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.NONE,
            text=f"Move \u201c{path.name}\u201d to the Trash?",
        )
        dialog.add_button("Cancel", self.Gtk.ResponseType.CANCEL)
        dialog.add_button("Move to Trash", self.Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        response = dialog.run()
        dialog.destroy()
        if response != self.Gtk.ResponseType.OK:
            return
        try:
            self.Gio.File.new_for_path(str(path)).trash(None)
        except self.GLib.Error as error:
            self.show_error_dialog(f"Could not move to the Trash: {error.message}")
            return
        self.refresh()

    def show_context_menu(self, path, event):
        selected = path
        menu = self.Gtk.Menu()
        open_item = self.Gtk.MenuItem(label="Open")
        open_item.connect("activate", lambda *_: self.launch_path(selected))
        menu.append(open_item)
        folder_item = self.Gtk.MenuItem(label="Open containing folder")
        folder_item.connect(
            "activate",
            lambda *_: self.launch_path(selected.parent),
        )
        menu.append(folder_item)
        menu.append(self.Gtk.SeparatorMenuItem())
        rename_item = self.Gtk.MenuItem(label="Rename…")
        rename_item.connect("activate", lambda *_: self.rename_path(selected))
        menu.append(rename_item)
        trash_item = self.Gtk.MenuItem(label="Move to Trash")
        trash_item.connect("activate", lambda *_: self.trash_path(selected))
        menu.append(trash_item)
        menu.append(self.Gtk.SeparatorMenuItem())

        refresh_item = self.Gtk.MenuItem(label="Refresh icons")
        refresh_item.connect("activate", lambda *_: self.refresh())
        menu.append(refresh_item)
        folder_item = self.Gtk.MenuItem(label="Open Desktop folder")
        folder_item.connect(
            "activate",
            lambda *_: self.launch_path(self.desktop_path),
        )
        menu.append(folder_item)
        self.popup_menu(menu, event)
        return True

    def take_focus(self, event):
        # Panel menus close when focus moves elsewhere, so claim it on click.
        self.window.set_accept_focus(True)
        self.window.get_window().focus(event.time)

    def dismiss_menu(self):
        # The desktop window never takes focus, so GTK cannot grab the pointer and
        # clicks outside an open menu would otherwise leave it stuck on screen.
        menu, self.active_menu = self.active_menu, None
        if menu is not None and menu.get_visible():
            menu.popdown()
            return True
        return False

    def popup_menu(self, menu, event):
        self.active_menu = menu
        menu.connect("deactivate", lambda *_: setattr(self, "active_menu", None))
        menu.show_all()
        menu.popup_at_pointer(event)

    def on_background_button_press(self, _widget, event):
        self.take_focus(event)
        if self.dismiss_menu() and event.button != 3:
            return True
        if event.button != 3 or event.type != self.Gdk.EventType.BUTTON_PRESS:
            return False
        menu = self.Gtk.Menu()

        def add(label, callback):
            item = self.Gtk.MenuItem(label=tr(label))
            item.connect("activate", lambda *_: callback())
            menu.append(item)

        add("Crear carpeta", lambda: self.create_entry(True))
        add("Crear documento vacío", lambda: self.create_entry(False))
        menu.append(self.Gtk.SeparatorMenuItem())
        add("Abrir terminal", self.open_terminal)
        add("Configuración de pantalla", lambda: self.spawn_tool(["xfce4-display-settings"]))
        add("Ajustes del escritorio", lambda: self.spawn_tool(["xfdesktop-settings"]))
        menu.append(self.Gtk.SeparatorMenuItem())
        add("Actualizar iconos", self.refresh)
        add("Abrir carpeta Escritorio", lambda: self.launch_path(self.desktop_path))
        self.popup_menu(menu, event)
        return True

    def spawn_tool(self, command, cwd=None):
        try:
            subprocess.Popen(
                command,
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except OSError as error:
            self.show_error_dialog(f"{command[0]}: {error}")

    def open_terminal(self):
        for terminal in ("xfce4-terminal", "x-terminal-emulator", "gnome-terminal"):
            if shutil.which(terminal):
                self.spawn_tool([terminal], cwd=str(Path.home()))
                return
        self.show_error_dialog(tr("No se encontró un emulador de terminal."))

    def create_entry(self, folder):
        Gtk = self.Gtk
        base = tr("Carpeta nueva") if folder else tr("Documento nuevo")
        dialog = Gtk.Dialog(title=tr("Crear carpeta") if folder else tr("Crear documento vacío"))
        dialog.add_button(tr("Cancelar"), Gtk.ResponseType.CANCEL)
        dialog.add_button(tr("Crear"), Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        dialog.set_position(Gtk.WindowPosition.CENTER)
        entry = Gtk.Entry(text=base if folder else base + ".txt")
        entry.set_activates_default(True)
        entry.set_width_chars(36)
        box = dialog.get_content_area()
        box.set_border_width(12)
        box.add(entry)
        dialog.show_all()
        entry.select_region(0, len(base))
        response = dialog.run()
        name = entry.get_text().strip()
        dialog.destroy()
        if response != Gtk.ResponseType.OK or not name:
            return
        if "/" in name:
            self.show_error_dialog(tr("El nombre no puede contener '/'."))
            return
        target = self.desktop_path / name
        try:
            if folder:
                target.mkdir()
            else:
                target.touch(exist_ok=False)
        except OSError as error:
            self.show_error_dialog(str(error))
            return
        self.refresh()

    def position_for_path(self, path, index):
        saved = self.icon_positions.get(str(path))
        if saved is not None:
            position = self.snap_to_grid(*saved, exclude_path=str(path))
        else:
            columns, _rows = self.grid_dimensions()
            x = self.grid_origin + (index % columns) * self.grid_step_x
            y = self.grid_origin + (index // columns) * self.grid_step_y
            position = self.snap_to_grid(x, y, exclude_path=str(path))
        self.icon_positions[str(path)] = list(position)
        return position

    @property
    def grid_origin(self):
        return 12

    @property
    def grid_step_x(self):
        return self.grid_cell_width + 4

    @property
    def grid_step_y(self):
        return self.grid_cell_height + 4

    def grid_dimensions(self, width=None, height=None):
        width = width or self.grid_cell_width
        height = height or self.grid_cell_height
        columns = max(
            1,
            (self.screen_width - self.grid_origin - width) // self.grid_step_x + 1,
        )
        rows = max(
            1,
            (self.screen_height - self.grid_origin - height) // self.grid_step_y + 1,
        )
        return columns, rows

    def snap_to_grid(self, x, y, width=None, height=None, exclude_path=None):
        width = width or self.icon_size + 48
        height = height or self.icon_size + 64
        columns, rows = self.grid_dimensions(width, height)
        target_column = max(
            0,
            min(
                round((x - self.grid_origin) / self.grid_step_x),
                columns - 1,
            ),
        )
        target_row = max(
            0,
            min(
                round((y - self.grid_origin) / self.grid_step_y),
                rows - 1,
            ),
        )

        occupied = set()
        for path, position in self.icon_positions.items():
            if path == exclude_path:
                continue
            column = round((position[0] - self.grid_origin) / self.grid_step_x)
            row = round((position[1] - self.grid_origin) / self.grid_step_y)
            occupied.add((column, row))

        available = (
            (column, row)
            for row in range(rows)
            for column in range(columns)
            if (column, row) not in occupied
        )
        cell = min(
            available,
            key=lambda candidate: (
                (candidate[0] - target_column) ** 2
                + (candidate[1] - target_row) ** 2
            ),
            default=(target_column, target_row),
        )
        return (
            self.grid_origin + cell[0] * self.grid_step_x,
            self.grid_origin + cell[1] * self.grid_step_y,
        )

    @staticmethod
    def cell_width_for_size(icon_size):
        return max(icon_size + 16, 84)

    def create_icon_widget(self, path, label, pixbuf):
        item = self.Gtk.EventBox()
        item.set_visible_window(True)
        item.get_style_context().add_class("live-wallpaper-icon")
        item.get_style_context().add_provider(
            self.icon_provider,
            self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )
        item.add_events(
            self.Gdk.EventMask.BUTTON_PRESS_MASK
            | self.Gdk.EventMask.BUTTON_RELEASE_MASK
            | self.Gdk.EventMask.POINTER_MOTION_MASK
        )
        item.connect("button-press-event", self.on_icon_button_press, path)
        item.connect("button-release-event", self.on_icon_button_release, path)
        item.connect("motion-notify-event", self.on_icon_motion, path)

        content = self.Gtk.Box(
            orientation=self.Gtk.Orientation.VERTICAL,
            spacing=2,
        )
        content.set_border_width(2)
        image = self.Gtk.Image.new_from_pixbuf(pixbuf) if pixbuf else self.Gtk.Image()
        image.set_halign(self.Gtk.Align.CENTER)
        content.pack_start(image, False, False, 0)
        text = self.Gtk.Label(label=label)
        cell_width = self.cell_width_for_size(self.icon_size)
        text.get_style_context().add_class("live-wallpaper-icon-label")
        text.set_size_request(cell_width - 8, -1)
        text.set_max_width_chars(max(4, cell_width // 7))
        text.set_line_wrap(True)
        text.set_line_wrap_mode(self.Pango.WrapMode.WORD_CHAR)
        text.set_lines(-1)
        text.set_justify(self.Gtk.Justification.CENTER)
        text.set_tooltip_text(label)
        content.pack_start(text, False, False, 0)
        item.add(content)
        item.set_size_request(cell_width, -1)
        return item

    def on_icon_button_press(self, widget, event, path):
        self.take_focus(event)
        if self.dismiss_menu() and event.button != 3:
            return True
        if event.button == 3:
            return self.show_context_menu(path, event)
        if event.button == 1:
            if event.type == self.Gdk.EventType.DOUBLE_BUTTON_PRESS:
                self.launch_path(path)
                return True
            allocation = widget.get_allocation()
            x = self.fixed.child_get_property(widget, "x")
            y = self.fixed.child_get_property(widget, "y")
            self.drag = {
                "widget": widget,
                "path": str(path),
                "offset_x": int(event.x),
                "offset_y": int(event.y),
                "x": x,
                "y": y,
                "moved": False,
                "width": allocation.width,
                "height": allocation.height,
            }
        return False

    def on_icon_motion(self, _widget, event, _path):
        if self.drag is None or not event.state & self.Gdk.ModifierType.BUTTON1_MASK:
            return False
        x, y = self.snap_to_grid(
            event.x_root - self.drag["offset_x"],
            event.y_root - self.drag["offset_y"],
            self.drag["width"],
            self.drag["height"],
            exclude_path=self.drag["path"],
        )
        self.fixed.move(self.drag["widget"], x, y)
        self.drag["moved"] = True
        return True

    def on_icon_button_release(self, _widget, _event, _path):
        if self.drag is None:
            return False
        if self.drag["moved"]:
            x = self.fixed.child_get_property(self.drag["widget"], "x")
            y = self.fixed.child_get_property(self.drag["widget"], "y")
            self.icon_positions[self.drag["path"]] = [int(x), int(y)]
            if self.on_positions_changed is not None:
                self.on_positions_changed()
        self.drag = None
        return False

    def set_icon_size(self, size):
        self.icon_size = max(ICON_SIZE_MIN, min(int(size), ICON_SIZE_MAX))
        self.grid_cell_width = self.cell_width_for_size(self.icon_size)
        self.grid_cell_height = self.icon_size + 16
        for widget in self.icon_widgets.values():
            self.fixed.remove(widget)
        self.icon_widgets.clear()
        self.paths = []
        self.refresh()

    def create_window(self):
        screen = self.Gdk.Screen.get_default()
        visual = screen.get_rgba_visual()
        if visual is None or not screen.is_composited():
            raise RuntimeError(
                "XFCE transparency is unavailable; enable the desktop compositor "
                "to show icons above the live wallpaper."
            )

        self.window = self.Gtk.Window(type=self.Gtk.WindowType.TOPLEVEL)
        self.window.set_title("Xalive Desktop Icons")
        # A separate class keeps docks like Plank from grouping the layers under the launcher.
        self.window.set_wmclass("xalive-layer", "Xalive-layer")
        self.window.set_visual(visual)
        self.window.set_app_paintable(True)
        self.window.set_decorated(False)
        self.window.set_type_hint(self.Gdk.WindowTypeHint.DOCK)
        self.window.stick()
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)
        self.window.set_accept_focus(False)
        self.window.set_focus_on_map(False)
        self.window.set_keep_below(True)
        self.window.set_resizable(False)
        self.window.connect("window-state-event", self.on_layer_state)
        self.screen_width = screen.get_width()
        self.screen_height = screen.get_height()
        self.window.set_default_size(self.screen_width, self.screen_height)
        # Dock windows ignore the panel, so the icon grid is offset by the panel by hand.
        monitor = screen.get_display().get_primary_monitor() or screen.get_display().get_monitor(0)
        work = monitor.get_workarea()
        self.window.move(work.x, work.y)
        self.window.connect("delete-event", self.on_delete)
        self.window.add_events(self.Gdk.EventMask.BUTTON_PRESS_MASK)
        self.window.connect("button-press-event", self.on_background_button_press)

        self.window.get_style_context().add_class("live-wallpaper-icons")
        self.window.get_style_context().add_provider(
            self.icon_provider,
            self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        self.fixed = self.Gtk.Fixed()
        self.window.add(self.fixed)
        self.refresh()
        self.window.realize()
        # Own group leader so docks (Plank) do not treat the layer as part of the app's windows.
        self.window.get_window().set_group(self.window.get_window())
        detach_from_app(self.window)
        self.window.show_all()
        self.window.get_window().restack(
            self.wallpaper_windows[-1].get_window(),
            True,
        )
        self.start_watching()

    def on_layer_state(self, window, event):
        return keep_layer_visible(self.Gdk, self.GLib, window, event)

    def start_watching(self):
        # inotify wakes us only when the Desktop folder changes; the slow timer is a safety net.
        try:
            self.monitor = self.Gio.File.new_for_path(str(self.desktop_path)).monitor_directory(
                self.Gio.FileMonitorFlags.NONE, None
            )
            self.monitor.connect("changed", self.on_desktop_changed)
        except self.GLib.Error as error:
            print(f"Could not watch {self.desktop_path}: {error.message}", file=sys.stderr)
            self.monitor = None
        interval = 30 if self.monitor is not None else 2
        self.refresh_timer_id = self.GLib.timeout_add_seconds(interval, self.refresh)

    def on_desktop_changed(self, *_args):
        if self.debounce_id is None:
            self.debounce_id = self.GLib.timeout_add(250, self.refresh_debounced)

    def refresh_debounced(self):
        self.debounce_id = None
        self.refresh()
        return False

    def stop_refresh(self):
        for name in ("refresh_timer_id", "debounce_id"):
            source = getattr(self, name)
            if source is not None:
                self.GLib.source_remove(source)
                setattr(self, name, None)
        if self.monitor is not None:
            self.monitor.cancel()
            self.monitor = None

    def on_delete(self, *_args):
        if self.on_stop is not None:
            self.on_stop()
        else:
            self.stop_refresh()
            self.Gtk.main_quit()
        return True

class WallpaperController:
    def __init__(self, Gtk, Gdk, GdkX11, Gio, GLib, GdkPixbuf, Pango, display, mpv):
        self.Pango = Pango
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.GdkX11 = GdkX11
        self.Gio = Gio
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.display = display
        self.mpv = mpv
        self.windows = []
        self.players = []
        self.icon_layer = None
        self.timer_id = None
        self.activity_timer_id = None
        self.pause_on_activity = True
        self.paused = False
        self.manual_paused = False
        self.fade = None
        self.fade_timer_id = None
        self.watch_desktops = False
        self.current_desktop_index = None
        self.on_desktop_changed = None
        self.x11 = None
        self.sockets = []
        self.socket_dir = None
        self.exceptions = []
        self.ignored_windows = set()
        self.desktop_window = None
        self.last_stack_fix = 0.0
        self.active_video = None
        self.icon_size = 48
        self.on_stopped = None
        self.on_error = None
        self.on_layout_changed = None
        self.last_start = None
        self.layout = None
        self.layout_timer_id = None
        self.restarting = False
        self.restart_timer_id = None
        screen = Gdk.Screen.get_default()
        screen.connect("size-changed", self.on_screen_changed)
        screen.connect("monitors-changed", self.on_screen_changed)

    def layout_signature(self):
        return tuple(sorted(self.active_monitor_areas()))

    def active_monitor_areas(self):
        areas = {}
        for index in range(self.display.get_n_monitors()):
            monitor = self.display.get_monitor(index)
            geometry = monitor.get_geometry()
            if geometry.width <= 0 or geometry.height <= 0:
                continue
            area = (geometry.x, geometry.y, geometry.width, geometry.height)
            areas.setdefault(area, []).append(monitor.get_model())
        return areas

    def on_screen_changed(self, *_args):
        if self.layout_timer_id is not None:
            self.GLib.source_remove(self.layout_timer_id)
        # xrandr emits several signals per change; wait for them to settle.
        self.layout_timer_id = self.GLib.timeout_add(800, self.apply_layout_change)

    def apply_layout_change(self):
        self.layout_timer_id = None
        if self.on_layout_changed is not None:
            self.on_layout_changed()
        if self.running and self.last_start is not None:
            if self.layout_signature() != self.layout:
                self.restart()
        return self.GLib.SOURCE_REMOVE

    def restart(self, attempts=12):
        self.restarting = True
        self.stop()
        self.try_restart(attempts)

    def try_restart(self, attempts):
        video, fit, audio, preferences = self.last_start
        try:
            self.start(video, fit, audio, self.icon_size, preferences)
        except (OSError, RuntimeError) as error:
            # xfdesktop rebuilds its window a moment after a resolution change.
            XfceIconLayer.ensure_xfdesktop()
            if attempts > 1:
                self.restart_timer_id = self.GLib.timeout_add_seconds(
                    1, self.retry_restart, attempts - 1
                )
                return
            self.restarting = False
            message = tr("No se pudo readaptar el fondo a la nueva resolución: {error}", error=error)
            print(message, file=sys.stderr)
            if self.on_error is not None:
                self.on_error(message)
            return
        self.restarting = False

    def retry_restart(self, attempts):
        self.restart_timer_id = None
        self.try_restart(attempts)
        return self.GLib.SOURCE_REMOVE

    @property
    def running(self):
        return bool(self.players)

    def start(self, video, fit, audio, icon_size=48, preferences=None):
        if self.restart_timer_id is not None:
            # A manual start supersedes a pending automatic restart.
            self.GLib.source_remove(self.restart_timer_id)
            self.restart_timer_id = None
            self.restarting = False
        video = video.expanduser().resolve()
        if not video.is_file():
            raise RuntimeError(tr("No se encontró el video: {video}", video=video))
        if preferences is None:
            preferences = WallpaperPreferences()
        if self.can_crossfade(icon_size, preferences):
            self.crossfade(video, fit, audio, preferences)
            return
        if self.running:
            self.stop()
        self.icon_size = icon_size

        self.socket_dir = Path(tempfile.mkdtemp(prefix="xalive-"))
        self.pause_on_activity = preferences.data["pause_on_activity"]
        self.exceptions = preferences.data["pause_exceptions"]
        self.watch_desktops = preferences.data["per_desktop"]
        try:
            self.build_layers(video, fit, audio, preferences)

            if preferences.data["show_icons"] and XfceIconLayer.available():
                desktop_window = XfceIconLayer.find_xfdesktop_window(
                    self.display,
                    self.GdkX11,
                )
                self.icon_layer = XfceIconLayer(
                    self.Gtk,
                    self.Gdk,
                    self.Gio,
                    self.GLib,
                    self.GdkPixbuf,
                    self.Pango,
                    self.windows,
                    on_stop=self.stop,
                    icon_size=self.icon_size,
                    icon_positions=preferences.data["icon_positions"],
                    on_positions_changed=preferences.save,
                )
                self.icon_layer.hide_native_icons()
                self.desktop_window = desktop_window
                for window in self.windows:
                    window.get_window().restack(desktop_window, True)
                self.icon_layer.create_window()
            else:
                for window in self.windows:
                    window.get_window().raise_()

            self.active_video = video
            self.last_start = (video, fit, audio, preferences)
            self.layout = self.layout_signature()
            if self.x11 is None:
                try:
                    self.x11 = XProps()
                except OSError as error:
                    print(f"Pause on activity unavailable: {error}", file=sys.stderr)
            self.timer_id = self.GLib.timeout_add_seconds(2, self.check_players)
            self.activity_timer_id = self.GLib.timeout_add(50, self.check_activity)
        except (OSError, RuntimeError):
            self.stop()
            raise

    def build_layers(self, video, fit, audio, preferences, above=None):
        """Create one mpv layer per monitor area; with `above`, they start transparent over it."""
        fps_limit = preferences.data["fps_limit"]
        volume = preferences.data["volume"]
        # Mirrored monitors share one area, so they share one player.
        areas = self.active_monitor_areas()
        monitor_videos = preferences.data["monitor_videos"]
        for area, names in areas.items():
            geometry = self.Gdk.Rectangle()
            geometry.x, geometry.y, geometry.width, geometry.height = area
            area_video = video
            for name in names:
                custom = Path(monitor_videos.get(name, "")).expanduser()
                if name in monitor_videos and custom.is_file():
                    area_video = custom.resolve()
                    break
            index = len(self.windows)
            window = self.Gtk.Window(type=self.Gtk.WindowType.TOPLEVEL)
            window.set_title("Xalive Wallpaper Video")
            window.set_wmclass("xalive-layer", "Xalive-layer")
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
            window.connect("window-state-event", self.on_layer_state)
            window.set_default_size(geometry.width, geometry.height)
            window.move(geometry.x, geometry.y)
            window.connect("delete-event", self.on_wallpaper_delete)
            window.realize()
            if above is not None:
                window.set_opacity(0.0)
            window.get_window().set_group(window.get_window())
            detach_from_app(window)
            window.show_all()
            if above is None:
                window.get_window().raise_()
            else:
                icons = self.icon_layer.window if self.icon_layer is not None else None
                if icons is not None and icons.get_window() is not None:
                    # Just under the icon layer, over the old video: stacking stays valid.
                    window.get_window().restack(icons.get_window(), False)
                else:
                    window.get_window().restack(above, True)
            self.windows.append(window)

            xwindow = window.get_window()
            if not isinstance(xwindow, self.GdkX11.X11Window):
                raise RuntimeError("GTK did not create an X11 window.")

            command = [
                self.mpv,
                "--no-terminal",
                "--force-window=yes",
                "--no-osc",
                # Hardware decoding is the difference between ~15% and >300% CPU on 4K;
                # "fast" trades scaler quality for lower GPU load.
                "--hwdec=auto-safe",
                "--profile=fast",
                "--demuxer-max-bytes=16MiB",
                "--demuxer-max-back-bytes=0",
                "--load-scripts=no",
                "--ytdl=no",
                "--sub-auto=no",
                "--loop-file=inf",
                "--no-input-default-bindings",
                "--no-input-cursor",
                "--input-ipc-server=" + str(self.socket_path(index)),
                "--wid=" + str(xwindow.get_xid()),
            ]
            # Only the first player makes sound so videos don't talk over each other.
            if not audio or index > 0:
                command.append("--no-audio")
            else:
                command.append(f"--volume={volume}")
            if fps_limit:
                # Dropping frames lowers CPU/GPU load; it never raises the video's own rate.
                command.append(f"--vf=fps={fps_limit}")
            if fit == "cover":
                command.append("--panscan=1.0")
            command.append(str(area_video))
            self.players.append(subprocess.Popen(command, preexec_fn=die_with_parent))

        if not self.windows:
            raise RuntimeError(tr("No se encontraron monitores."))

    def can_crossfade(self, icon_size, preferences):
        screen = self.display.get_default_screen()
        return (
            self.running
            and not self.restarting
            and preferences.data["transition"]
            and screen.is_composited()
            and icon_size == self.icon_size
            and self.layout_signature() == self.layout
            and (preferences.data["show_icons"] and XfceIconLayer.available())
            == (self.icon_layer is not None)
        )

    def crossfade(self, video, fit, audio, preferences):
        """Replace only the video layers: the new ones fade in over the old ones."""
        self.finish_transition()
        old = {
            "windows": list(self.windows),
            "players": list(self.players),
            "socket_dir": self.socket_dir,
        }
        self.windows.clear()
        self.players.clear()
        self.socket_dir = Path(tempfile.mkdtemp(prefix="xalive-"))
        self.pause_on_activity = preferences.data["pause_on_activity"]
        self.exceptions = preferences.data["pause_exceptions"]
        self.watch_desktops = preferences.data["per_desktop"]
        try:
            self.build_layers(
                video, fit, audio, preferences, above=old["windows"][-1].get_window()
            )
        except (OSError, RuntimeError):
            for player in self.players:
                if player.poll() is None:
                    player.terminate()
            for window in self.windows:
                window.destroy()
            shutil.rmtree(self.socket_dir, ignore_errors=True)
            self.windows[:] = old["windows"]
            self.players[:] = old["players"]
            self.socket_dir = old["socket_dir"]
            raise
        self.active_video = video
        self.last_start = (video, fit, audio, preferences)
        self.fade = {"old": old, "ticks": 0, "started": None}
        self.fade_timer_id = self.GLib.timeout_add(33, self.fade_tick)

    def player_ready(self, index):
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(0.2)
        try:
            client.connect(str(self.socket_path(index)))
            client.sendall(b'{"command":["get_property","time-pos"]}\n')
            reply = json.loads(client.recv(4096).decode().split("\n")[0])
            return reply.get("data") is not None
        except (OSError, ValueError):
            return False
        finally:
            client.close()

    def fade_tick(self):
        fade = self.fade
        if fade is None:
            self.fade_timer_id = None
            return self.GLib.SOURCE_REMOVE
        if fade["started"] is None:
            fade["ticks"] += 1
            # Wait (up to ~5 s) until every new player is drawing before showing it.
            waiting = fade["ticks"] < 150 and not (
                fade["ticks"] % 3 == 0
                and all(self.player_ready(index) for index in range(len(self.players)))
            )
            if waiting:
                return self.GLib.SOURCE_CONTINUE
            fade["started"] = time.monotonic()
            # The old frame stays on screen but stops costing CPU/GPU.
            old = fade["old"]
            self.send_property("pause", True, old["socket_dir"], len(old["players"]))
            if self.paused:
                self.send_property("pause", True)
        progress = (time.monotonic() - fade["started"]) / FADE_SECONDS
        if progress >= 1:
            self.fade_timer_id = None
            self.finish_transition()
            return self.GLib.SOURCE_REMOVE
        for window in self.windows:
            window.set_opacity(progress)
        return self.GLib.SOURCE_CONTINUE

    def finish_transition(self):
        fade = self.fade
        if fade is None:
            return
        self.fade = None
        if self.fade_timer_id is not None:
            self.GLib.source_remove(self.fade_timer_id)
            self.fade_timer_id = None
        for window in self.windows:
            window.set_opacity(1.0)
        old = fade["old"]
        for player in old["players"]:
            if player.poll() is None:
                player.terminate()
        for player in old["players"]:
            try:
                player.wait(timeout=3)
            except subprocess.TimeoutExpired:
                player.kill()
                player.wait()
        for window in old["windows"]:
            window.destroy()
        shutil.rmtree(old["socket_dir"], ignore_errors=True)

    def socket_path(self, index):
        return self.socket_dir / f"mpv-{index}.sock"

    def set_paused(self, paused):
        if paused == self.paused:
            return
        self.paused = paused
        self.send_property("pause", paused)

    def set_volume(self, volume):
        self.send_property("volume", volume)

    def send_property(self, name, value, socket_dir=None, count=None):
        payload = (json.dumps({"command": ["set_property", name, value]}) + "\n").encode()
        socket_dir = socket_dir or self.socket_dir
        for index in range(len(self.players) if count is None else count):
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.settimeout(0.5)
            try:
                client.connect(str(socket_dir / f"mpv-{index}.sock"))
                client.sendall(payload)
            except OSError as error:
                print(f"Could not control mpv: {error}", file=sys.stderr)
            finally:
                client.close()

    def set_pause_on_activity(self, enabled):
        self.pause_on_activity = enabled
        if not enabled:
            self.set_paused(self.manual_paused)

    def set_manual_pause(self, paused):
        self.manual_paused = paused
        if paused or not self.pause_on_activity:
            self.set_paused(paused)
        else:
            self.check_activity()

    def window_blocks_wallpaper(self, xid, desktop):
        # A visible fullscreen or maximized window of a non-excepted application blocks the video.
        if xid in self.ignored_windows:
            return False
        props = self.x11
        types = props.get(xid, "_NET_WM_WINDOW_TYPE", "atom")
        pids = props.get(xid, "_NET_WM_PID")
        # Panels, the desktop and our own windows can never cover the video: skip them for good.
        if (pids and pids[0] == os.getpid()) or (
            "_NET_WM_WINDOW_TYPE_DOCK" in types or "_NET_WM_WINDOW_TYPE_DESKTOP" in types
        ):
            self.ignored_windows.add(xid)
            return False
        state = props.get(xid, "_NET_WM_STATE", "atom")
        covers_screen = "_NET_WM_STATE_FULLSCREEN" in state or (
            "_NET_WM_STATE_MAXIMIZED_HORZ" in state
            and "_NET_WM_STATE_MAXIMIZED_VERT" in state
        )
        if not covers_screen or "_NET_WM_STATE_HIDDEN" in state:
            return False
        window_desktop = props.get(xid, "_NET_WM_DESKTOP")
        if (
            window_desktop
            and desktop is not None
            and window_desktop[0] not in (desktop, 0xFFFFFFFF)
        ):
            return False
        classes = {name.casefold() for name in props.get(xid, "WM_CLASS")}
        excepted = {name.casefold() for name in self.exceptions}
        return not (classes & excepted)

    def current_desktop(self):
        if self.x11 is None:
            try:
                self.x11 = XProps()
            except OSError:
                return None
        current = self.x11.get(self.x11.root, "_NET_CURRENT_DESKTOP")
        return current[0] if current else None

    def desktop_names(self):
        if self.current_desktop() is None:
            return []
        props = self.x11
        count = props.get(props.root, "_NET_NUMBER_OF_DESKTOPS")
        names = props.get(props.root, "_NET_DESKTOP_NAMES", "text")
        return [
            names[n] if n < len(names) and names[n] else ""
            for n in range(count[0] if count else 0)
        ]

    def watch_virtual_desktop(self):
        if not self.watch_desktops or self.on_desktop_changed is None or self.x11 is None:
            return
        desktop = self.current_desktop()
        if desktop is not None and desktop != self.current_desktop_index:
            self.current_desktop_index = desktop
            self.on_desktop_changed(desktop)

    def check_activity(self):
        if not self.running:
            return self.GLib.SOURCE_REMOVE
        self.watch_virtual_desktop()
        if not self.pause_on_activity or self.x11 is None:
            return self.GLib.SOURCE_CONTINUE
        if self.manual_paused:
            return self.GLib.SOURCE_CONTINUE
        props = self.x11
        windows = props.get(props.root, "_NET_CLIENT_LIST_STACKING")
        current = props.get(props.root, "_NET_CURRENT_DESKTOP")
        desktop = current[0] if current else None
        self.ignored_windows.intersection_update(windows)
        # Inspect only the few topmost windows; each lookup is an in-process X request.
        blocked = any(
            self.window_blocks_wallpaper(xid, desktop) for xid in reversed(windows[-6:])
        )
        self.set_paused(blocked)
        return self.GLib.SOURCE_CONTINUE

    def on_wallpaper_delete(self, *_args):
        self.stop()
        return True

    def set_icon_size(self, size):
        self.icon_size = max(ICON_SIZE_MIN, min(int(size), ICON_SIZE_MAX))
        if self.icon_layer is not None:
            self.icon_layer.set_icon_size(self.icon_size)

    def check_players(self):
        for player in self.players:
            returncode = player.poll()
            if returncode is not None:
                self.timer_id = None
                message = tr("mpv terminó inesperadamente (estado {code}).", code=returncode)
                print(message, file=sys.stderr)
                self.stop()
                if self.on_error is not None:
                    self.on_error(message)
                return self.GLib.SOURCE_REMOVE
        self.watch_desktop()
        self.restore_stacking()
        return self.GLib.SOURCE_CONTINUE

    def on_layer_state(self, window, event):
        return keep_layer_visible(self.Gdk, self.GLib, window, event)

    def restore_stacking(self):
        # Alt+click can raise the layers above the panel; detect desktop < video < icons breaking.
        layer = self.icon_layer
        if (
            self.restarting
            or self.fade is not None
            or layer is None
            or layer.window is None
            or self.desktop_window is None
            or self.x11 is None
        ):
            return
        chain = [self.desktop_window, *self.windows, layer.window]
        ids = [w.get_xid() if hasattr(w, "get_xid") else w.get_window().get_xid() for w in chain]
        stack = self.x11.get(self.x11.root, "_NET_CLIENT_LIST_STACKING")
        if any(i not in stack for i in ids):
            return
        others = [n for n, xid in enumerate(stack) if xid not in ids]
        ours = [stack.index(i) for i in ids[1:]]
        now = time.monotonic()
        in_order = ours[-1] > max(ours[:-1]) and (not others or max(ours) < min(others))
        if in_order or now - self.last_stack_fix < 15:
            return
        self.last_stack_fix = now
        # xfwm4 cannot restack a raised dock window below the panel; rebuilding the layers can.
        self.restart()

    def watch_desktop(self):
        if self.restarting or self.last_start is None or shutil.which("xfconf-query") is None:
            return
        if not self.last_start[3].data["show_icons"]:
            return
        alive = XfceIconLayer.xfdesktop_is_running()
        if not alive:
            XfceIconLayer.ensure_xfdesktop()
            return
        if self.icon_layer is None:
            # xfdesktop came back (or started late): rebuild so the icon layer appears.
            self.restart()

    def stop(self):
        if self.restart_timer_id is not None and not self.restarting:
            self.GLib.source_remove(self.restart_timer_id)
            self.restart_timer_id = None
        if self.timer_id is not None:
            self.GLib.source_remove(self.timer_id)
            self.timer_id = None
        if self.activity_timer_id is not None:
            self.GLib.source_remove(self.activity_timer_id)
            self.activity_timer_id = None
        self.paused = False
        self.manual_paused = False
        self.finish_transition()

        was_running = self.running or self.icon_layer is not None
        for player in self.players:
            if player.poll() is None:
                player.terminate()
        for player in self.players:
            try:
                player.wait(timeout=3)
            except subprocess.TimeoutExpired:
                player.kill()
                player.wait()
        self.players.clear()
        if self.socket_dir is not None:
            shutil.rmtree(self.socket_dir, ignore_errors=True)
            self.socket_dir = None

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
                XfceIconLayer.ensure_xfdesktop()
        self.active_video = None

        if was_running and self.on_stopped is not None and not self.restarting:
            self.on_stopped()


class WallpaperApp:
    def __init__(self, Gtk, Pango, controller, preferences, initial_video=None, background=False):
        self.GLib = controller.GLib
        self.Gio = controller.Gio
        self.GdkPixbuf = controller.GdkPixbuf
        self.Gtk = Gtk
        self.Pango = Pango
        self.Gdk = controller.Gdk
        self.controller = controller
        self.preferences = preferences
        self.preview_cache_status_source = None
        self.quiet_start = False
        self.pick_desktop = None
        self.video = initial_video
        if self.video is None and preferences.data["last_video"]:
            last = Path(preferences.data["last_video"])
            self.video = last if last.is_file() else None
        self.icon_size = preferences.data["icon_size"]
        self.active_flow = None
        self.window = Gtk.Window(title="Xalive Wallpaper")
        self.window.set_icon_name("video-display")
        self.window.set_default_size(980, 600)
        self.window.set_resizable(True)
        self.window.set_border_width(0)
        self.window.set_position(Gtk.WindowPosition.CENTER)
        self.window.get_style_context().add_class("xalive-window")
        self.window.add_events(self.Gdk.EventMask.KEY_PRESS_MASK)
        self.window.connect("delete-event", self.on_close)
        self.window.connect("key-press-event", self.on_window_key_press)
        self.controller.on_stopped = self.on_stopped
        self.controller.on_error = self.show_error
        self.controller.on_desktop_changed = self.on_desktop_changed

        header = Gtk.HeaderBar()
        header.set_title("Xalive Wallpaper")
        header.set_subtitle(tr("Fondos animados para tu escritorio"))
        header.set_show_close_button(True)
        self.fullscreen_button = Gtk.Button.new_from_icon_name(
            "view-fullscreen-symbolic", Gtk.IconSize.BUTTON
        )
        self.fullscreen_button.set_tooltip_text(
            tr("Pantalla completa (F11; Escape para salir)")
        )
        self.fullscreen_button.connect("clicked", self.toggle_fullscreen)
        header.pack_end(self.fullscreen_button)
        self.window.set_titlebar(header)

        theme = Gtk.CssProvider()
        theme.load_from_data(
            b"""
            window.xalive-window {
                background-color: #0b0b0d;
                color: #e8e8ed;
            }
            window.xalive-window headerbar {
                background-image: none;
                background-color: #121214;
                color: #f4f4f7;
                border: none;
                border-bottom: 1px solid #28282e;
                box-shadow: none;
                padding: 8px 14px;
            }
            window.xalive-window headerbar .title {
                font-weight: bold;
            }
            window.xalive-window .xalive-root {
                background-color: #0b0b0d;
            }
            window.xalive-window stack {
                background-color: transparent;
                border: none;
            }
            window.xalive-window .main-navigation {
                background-color: #101012;
                border-right: 1px solid #28282e;
            }
            window.xalive-window button.navigation-item {
                background-image: none;
                background-color: transparent;
                color: #a6a6af;
                border: 1px solid transparent;
                border-radius: 8px;
                margin: 3px 4px;
                padding: 5px 8px;
                min-height: 32px;
            }
            window.xalive-window button.navigation-item:hover {
                background-color: #1b1a20;
            }
            window.xalive-window button.navigation-item.nav-active {
                background-color: #25232d;
                color: #e5ddff;
            }
            window.xalive-window button.navigation-item.nav-active label,
            window.xalive-window button.navigation-item.nav-active image {
                color: #e5ddff;
            }
            window.xalive-window menu.workshop-menu {
                background-color: #17171b;
                color: #e8e8ed;
            }
            window.xalive-window menu.workshop-menu menuitem {
                padding: 6px 14px;
            }
            window.xalive-window menu.workshop-menu menuitem:hover {
                background-color: #25232d;
                color: #e5ddff;
            }
            window.xalive-window button {
                background-image: none;
                background-color: #222226;
                color: #e8e8ed;
                border: 1px solid #36363d;
                border-radius: 8px;
                padding: 4px 8px;
                min-height: 24px;
            }
            window.xalive-window button:hover {
                background-color: #2d2d33;
                border-color: #55555f;
            }
            window.xalive-window button:disabled {
                color: #707078;
                background-color: #18181b;
            }
            window.xalive-window button.suggested-action {
                background-color: #705cf0;
                color: #ffffff;
                border-color: #806eff;
                font-weight: bold;
            }
            window.xalive-window button.suggested-action:hover {
                background-color: #806eff;
            }
            window.xalive-window entry,
            window.xalive-window spinbutton,
            window.xalive-window combobox button {
                background-image: none;
                background-color: #151518;
                color: #e8e8ed;
                border: 1px solid #36363d;
                border-radius: 7px;
                padding: 6px 9px;
            }
            window.xalive-window entry:focus,
            window.xalive-window combobox button:focus {
                border-color: #806eff;
            }
            window.xalive-window .selected-wallpaper {
                background-color: #17171b;
                border: 1px solid #34343b;
                border-radius: 10px;
                padding: 6px;
            }
            window.xalive-window .selected-wallpaper button {
                padding: 2px;
                min-width: 20px;
                min-height: 22px;
            }
            window.xalive-window .hero-title {
                color: #f4f4f7;
                font-size: 1.08em;
                font-weight: bold;
            }
            window.xalive-window .section-card {
                background-color: #151518;
                border: 1px solid #28282e;
                border-radius: 12px;
                padding: 10px 12px;
            }
            window.xalive-window .workshop-toolbar {
                background-color: #101012;
                border: 1px solid #28282e;
                border-radius: 12px;
                padding: 6px;
            }
            window.xalive-window .workshop-webview-frame {
                background-color: #101012;
                border: 1px solid #28282e;
                border-radius: 12px;
            }
            window.xalive-window .steam-account-dialog,
            dialog.steam-account-dialog {
                background-color: #151518;
                border: 1px solid #28282e;
                border-radius: 12px;
                padding: 12px 14px;
            }
            window.xalive-window .section-title {
                color: #e5e5eb;
                font-size: 1.02em;
            }
            window.xalive-window .wallpaper-card {
                background-color: #17171b;
                border: 1px solid #28282e;
                border-radius: 10px;
                padding: 8px;
            }
            window.xalive-window scrolledwindow,
            window.xalive-window viewport,
            window.xalive-window flowbox {
                background-color: transparent;
            }
            window.xalive-window flowbox flowboxchild {
                background-color: transparent;
                border: 1px solid transparent;
                border-radius: 12px;
                padding: 4px;
            }
            window.xalive-window flowbox flowboxchild:selected {
                background-color: #252131;
                border-color: #806eff;
            }
            window.xalive-window .status-bar {
                background-color: #151518;
                color: #aaaab2;
                border: 1px solid #28282e;
                border-radius: 8px;
                padding: 7px 10px;
            }
            window.xalive-window .dim-label {
                color: #9999a2;
            }
            window.xalive-window separator {
                background-color: #28282e;
            }
            window.xalive-window scrollbar slider {
                background-color: #45454e;
                border-radius: 8px;
            }
            window.xalive-window .thumb-title {
                font-size: 0.94em;
            }
            """
        )
        Gtk.StyleContext.add_provider_for_screen(
            self.window.get_screen(), theme, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_border_width(0)
        root.set_hexpand(True)
        root.set_halign(Gtk.Align.FILL)
        root.get_style_context().add_class("xalive-root")
        self.window.add(root)

        file_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        file_box.get_style_context().add_class("selected-wallpaper")
        file_box.set_size_request(140, -1)
        self.selected_preview = self.create_preview_area(
            96, 96
        )
        self.selected_preview.set_hexpand(False)
        self.selected_preview.set_halign(Gtk.Align.CENTER)
        file_box.pack_start(self.selected_preview, False, False, 0)
        self.file_label = Gtk.Label()
        self.file_label.set_xalign(0.5)
        self.file_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.file_label.set_max_width_chars(14)
        self.file_label.set_tooltip_text(tr("Selecciona un archivo de video"))
        self.file_label.get_style_context().add_class("hero-title")
        file_box.pack_start(self.file_label, False, False, 0)
        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=3)
        choose_button = Gtk.Button.new_from_icon_name(
            "document-open-symbolic", Gtk.IconSize.BUTTON
        )
        choose_button.set_tooltip_text(tr("Elegir video…"))
        choose_button.connect("clicked", self.choose_video)
        controls.pack_start(choose_button, True, True, 0)
        self.previous_button = Gtk.Button.new_from_icon_name(
            "go-previous-symbolic", Gtk.IconSize.BUTTON
        )
        self.previous_button.set_tooltip_text(tr("Fondo anterior"))
        self.previous_button.connect("clicked", self.navigate_wallpapers, -1)
        controls.pack_start(self.previous_button, True, True, 0)
        self.next_button = Gtk.Button.new_from_icon_name(
            "go-next-symbolic", Gtk.IconSize.BUTTON
        )
        self.next_button.set_tooltip_text(tr("Siguiente fondo"))
        self.next_button.connect("clicked", self.navigate_wallpapers, 1)
        controls.pack_start(self.next_button, True, True, 0)
        self.stop_button = Gtk.Button.new_from_icon_name(
            "media-playback-stop-symbolic", Gtk.IconSize.BUTTON
        )
        self.stop_button.set_tooltip_text(tr("Detener fondo"))
        self.stop_button.connect("clicked", self.stop_wallpaper)
        controls.pack_start(self.stop_button, True, True, 0)
        self.apply_button = Gtk.Button.new_from_icon_name(
            "media-playback-start-symbolic", Gtk.IconSize.BUTTON
        )
        self.apply_button.set_tooltip_text(tr("Aplicar fondo"))
        self.apply_button.get_style_context().add_class("suggested-action")
        self.apply_button.connect("clicked", self.apply_wallpaper)
        controls.pack_start(self.apply_button, True, True, 0)
        file_box.pack_start(controls, False, False, 0)

        self.main_stack = Gtk.Stack()
        self.main_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.main_stack.set_transition_duration(140)
        self.main_stack.set_hexpand(True)
        self.main_stack.set_vexpand(True)
        left_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        left_panel.set_size_request(140, -1)
        left_panel.set_halign(Gtk.Align.FILL)
        left_panel.set_hexpand(False)
        left_panel.pack_start(file_box, False, False, 0)
        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        sidebar.set_size_request(132, -1)
        sidebar.set_halign(Gtk.Align.FILL)
        sidebar.get_style_context().add_class("main-navigation")
        self.main_nav_buttons = {}
        self.add_main_navigation_button(
            sidebar, "library", tr("Biblioteca"), "folder-symbolic"
        )
        self.add_workshop_navigation_menu(sidebar)
        self.add_main_navigation_button(
            sidebar, "settings", tr("Ajustes"), "preferences-system-symbolic"
        )
        self.add_main_navigation_button(
            sidebar, "download", tr("Descargar"), "folder-download-symbolic"
        )
        left_panel.pack_start(sidebar, True, True, 0)
        workspace = Gtk.Grid(column_spacing=4)
        workspace.set_hexpand(True)
        workspace.set_halign(Gtk.Align.FILL)
        workspace.attach(left_panel, 0, 0, 1, 1)
        workspace.attach(self.main_stack, 1, 0, 1, 1)
        root.pack_start(workspace, True, True, 0)
        settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        settings_box.set_border_width(10)
        settings_scroll = Gtk.ScrolledWindow()
        settings_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        settings_scroll.add(settings_box)
        self.build_library_tab()
        self.settings_page = settings_scroll
        self.main_stack.add_titled(settings_scroll, "settings", tr("Ajustes"))
        self.main_stack.child_set_property(
            settings_scroll, "icon-name", "preferences-system-symbolic"
        )
        self.build_browser_tab()

        def section(title, hint=None):
            header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            title_label = Gtk.Label(xalign=0)
            title_label.set_markup(f"<b>{self.GLib.markup_escape_text(title)}</b>")
            title_label.get_style_context().add_class("section-title")
            header.pack_start(title_label, False, False, 0)
            if hint:
                hint_label = Gtk.Label(label=hint, xalign=0)
                hint_label.get_style_context().add_class("dim-label")
                header.pack_start(hint_label, False, False, 0)
            header.pack_start(Gtk.Separator(), False, False, 4)
            grid = Gtk.Grid(column_spacing=14, row_spacing=7)
            grid.set_margin_start(6)
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            box.get_style_context().add_class("section-card")
            box.pack_start(header, False, False, 0)
            box.pack_start(grid, False, False, 0)
            settings_box.pack_start(box, False, False, 0)
            return grid

        def row(grid, index, text, widget, hint=None):
            label_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            label = Gtk.Label(label=text, xalign=0)
            label.set_line_wrap(True)
            label_box.pack_start(label, False, False, 0)
            if hint:
                hint_label = Gtk.Label(label=hint, xalign=0)
                hint_label.set_line_wrap(True)
                hint_label.get_style_context().add_class("dim-label")
                label_box.pack_start(hint_label, False, False, 0)
            label_box.set_hexpand(True)
            label_box.set_valign(Gtk.Align.CENTER)
            widget.set_halign(Gtk.Align.END)
            widget.set_valign(Gtk.Align.CENTER)
            grid.attach(label_box, 0, index, 1, 1)
            grid.attach(widget, 1, index, 1, 1)

        def switch(active, handler=None):
            toggle = Gtk.Switch()
            toggle.set_active(active)
            if handler is not None:
                toggle.connect("notify::active", handler)
            return toggle

        playback = section(tr("Reproducción"))
        self.fit_combo = Gtk.ComboBoxText()
        self.fit_combo.append("cover", tr("Cubrir (recorta los bordes)"))
        self.fit_combo.append("contain", tr("Contener (puede dejar márgenes)"))
        self.fit_combo.set_active_id(preferences.data["last_fit"])
        row(playback, 0, tr("Ajuste a pantalla"), self.fit_combo)
        self.audio_switch = switch(preferences.data["last_audio"])
        row(playback, 1, tr("Reproducir audio"), self.audio_switch)
        self.volume_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.volume_scale.set_digits(0)
        self.volume_scale.set_value(preferences.data["volume"])
        self.volume_scale.set_size_request(200, -1)
        self.volume_scale.connect("value-changed", self.on_volume_changed)
        row(playback, 2, tr("Volumen"), self.volume_scale)
        self.fps_combo = Gtk.ComboBoxText()
        self.fps_combo.append("0", tr("Sin límite"))
        for fps in FPS_LIMITS[1:]:
            self.fps_combo.append(str(fps), f"{fps} FPS")
        self.fps_combo.set_active_id(str(preferences.data["fps_limit"]))
        self.fps_combo.connect("changed", self.on_fps_changed)
        row(
            playback,
            3,
            tr("Límite de FPS"),
            self.fps_combo,
            tr("Menos FPS ahorran CPU y batería."),
        )
        self.pause_switch = switch(
            preferences.data["pause_on_activity"], self.on_pause_switch_changed
        )
        self.transition_switch = switch(
            preferences.data["transition"], self.on_transition_changed
        )
        row(
            playback,
            5,
            tr("Transición suave al cambiar de fondo"),
            self.transition_switch,
            tr("Necesita un compositor activo (el de XFCE lo es por defecto)."),
        )
        row(
            playback,
            4,
            tr("Pausar con ventanas maximizadas"),
            self.pause_switch,
            tr("También con ventanas a pantalla completa; ahorra CPU y batería."),
        )

        desktop = section(tr("Escritorio"))
        self.icons_switch = switch(preferences.data["show_icons"], self.on_icons_switch_changed)
        row(desktop, 0, tr("Mostrar iconos del escritorio"), self.icons_switch)
        size_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.icon_size_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL,
            ICON_SIZE_MIN,
            ICON_SIZE_MAX,
            8,
        )
        self.icon_size_scale.set_digits(0)
        self.icon_size_scale.set_size_request(220, -1)
        self.icon_size_scale.set_value(self.icon_size)
        self.icon_size_scale.connect("value-changed", self.on_icon_size_changed)
        size_box.pack_start(self.icon_size_scale, True, True, 0)
        range_labels = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        for text, pack in (
            (tr("Pequeño ({size} px)", size=ICON_SIZE_MIN), range_labels.pack_start),
            (tr("Grande ({size} px)", size=ICON_SIZE_MAX), range_labels.pack_end),
        ):
            small = Gtk.Label(label=text)
            small.get_style_context().add_class("dim-label")
            pack(small, False, False, 0)
        size_box.pack_start(range_labels, False, False, 0)
        row(desktop, 1, tr("Tamaño de los iconos"), size_box)
        size_box.set_sensitive(preferences.data["show_icons"])
        self.icon_size_box = size_box

        virtual = section(tr("Escritorios virtuales"))
        self.per_desktop_switch = switch(
            preferences.data["per_desktop"], self.on_per_desktop_changed
        )
        row(
            virtual,
            0,
            tr("Un fondo distinto por escritorio"),
            self.per_desktop_switch,
            tr(
                "El fondo que apliques se asigna al escritorio actual; "
                "al cambiar de escritorio se muestra el suyo."
            ),
        )
        self.desktop_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.desktop_rows.set_hexpand(True)
        virtual.attach(self.desktop_rows, 0, 1, 2, 1)
        self.desktop_clear_button = Gtk.Button(label=tr("Olvidar asignaciones"))
        self.desktop_clear_button.set_halign(Gtk.Align.END)
        self.desktop_clear_button.connect("clicked", self.clear_desktop_videos)
        virtual.attach(self.desktop_clear_button, 0, 2, 2, 1)
        self.refresh_desktop_summary()

        general = section(tr("General"))
        self.restore_switch = switch(
            preferences.data["restore_last"], self.on_restore_switch_changed
        )
        row(general, 0, tr("Recordar el último fondo al abrir"), self.restore_switch)
        self.autostart_switch = switch(autostart_enabled(), self.on_autostart_switch_changed)
        row(general, 1, tr("Iniciar con la sesión"), self.autostart_switch)
        self.language_combo = Gtk.ComboBoxText()
        self.language_combo.append("auto", tr("Automático"))
        self.language_combo.append("es", tr("Español"))
        self.language_combo.append("en", tr("Inglés"))
        self.language_combo.set_active_id(preferences.data["language"])
        self.language_combo.connect("changed", self.on_language_changed)
        row(
            general,
            2,
            tr("Idioma"),
            self.language_combo,
            tr("El idioma cambia al reiniciar Xalive Wallpaper."),
        )

        cache = section(
            tr("Caché"),
            tr("Guarda miniaturas y portadas; no almacena los videos completos."),
        )
        self.preview_cache_switch = switch(
            preferences.data["preview_cache"], self.on_preview_cache_changed
        )
        row(cache, 0, tr("Guardar miniaturas en caché"), self.preview_cache_switch)
        cache_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.preview_cache_status = Gtk.Label(xalign=0)
        cache_controls.pack_start(self.preview_cache_status, True, True, 0)
        clear_cache_button = Gtk.Button(label=tr("Borrar caché"))
        clear_cache_button.connect("clicked", self.on_clear_preview_cache_clicked)
        cache_controls.pack_start(clear_cache_button, False, False, 0)
        row(cache, 1, tr("Espacio utilizado"), cache_controls)
        self.refresh_preview_cache_status()

        steam = section(
            "Steam",
            tr(
                "Inicia sesión con QR en Workshop. Xalive muestra una galería nativa "
                "y Steam gestiona las suscripciones y descargas."
            ),
        )
        workshop.extra_roots[:] = [Path(folder) for folder in preferences.data["steam_folders"]]
        folders_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.steam_folders_list = Gtk.ListBox()
        self.steam_folders_list.set_selection_mode(Gtk.SelectionMode.NONE)
        folders_box.pack_start(self.steam_folders_list, False, False, 0)
        add_folder = Gtk.Button(label=tr("Añadir carpeta…"))
        add_folder.set_halign(Gtk.Align.START)
        add_folder.connect("clicked", self.on_add_steam_folder)
        folders_box.pack_start(add_folder, False, False, 0)
        row(
            steam,
            0,
            tr("Carpetas de Steam"),
            folders_box,
            tr("Se detectan solas; añade aquí la de un disco que no aparezca."),
        )
        self.reload_steam_folders()

        self.monitors_grid = section(tr(" Monitores ").strip())
        self.controller.on_layout_changed = self.reload_monitors
        self.reload_monitors()

        exceptions_grid = section(
            tr("Excepciones"), tr("Estas aplicaciones nunca pausan el fondo.")
        )
        exceptions_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        exceptions_box.set_hexpand(True)
        exceptions_grid.attach(exceptions_box, 0, 0, 1, 1)
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_min_content_height(80)
        scrolled.set_shadow_type(Gtk.ShadowType.IN)
        self.exceptions_list = Gtk.ListBox()
        scrolled.add(self.exceptions_list)
        exceptions_box.pack_start(scrolled, True, True, 0)
        add_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.exception_combo = Gtk.ComboBoxText.new_with_entry()
        self.exception_combo.set_hexpand(True)
        self.exception_combo.set_tooltip_text(
            tr("Clase de la ventana (WM_CLASS), p. ej. mpv o vlc")
        )
        add_row.pack_start(self.exception_combo, True, True, 0)
        add_button = Gtk.Button(label=tr("Añadir"))
        add_button.connect("clicked", self.add_exception)
        add_row.pack_start(add_button, False, False, 0)
        remove_button = Gtk.Button(label=tr("Quitar"))
        remove_button.connect("clicked", self.remove_exception)
        add_row.pack_start(remove_button, False, False, 0)
        exceptions_box.pack_start(add_row, False, False, 0)
        self.reload_exceptions()

        self.status = Gtk.Label()
        self.status.set_xalign(0)
        self.status.set_line_wrap(True)
        self.status.set_text(
            tr("Arrastra los iconos para moverlos por la cuadrícula; "
            "tamaño y posiciones se guardan.")
        )
        self.status.set_line_wrap(False)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status.set_hexpand(True)
        self.status.get_style_context().add_class("status-bar")
        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bottom.pack_start(self.status, True, True, 0)
        root.pack_end(bottom, False, False, 0)

        self.update_selected_video()
        self.update_running_state()
        if not background:
            self.window.show_all()

    def build_browser_tab(self):
        Gtk = self.Gtk
        self.webview = None
        self.web_context = None
        self.web_filter_manager = None
        self.web_modules = None
        self.web_error = None
        self.guard = None
        self.helpers = {}
        self.gallery_loaded = False
        self.gallery_generation = 0
        self.gallery_page = 1
        self.gallery_seen = set()
        self.thumb_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)

        self.browser_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.browser_box.set_border_width(4)
        self.browser_box.get_style_context().add_class("browser-page")
        self.browser_stack = Gtk.Stack()
        switcher = Gtk.StackSwitcher()
        switcher.set_stack(self.browser_stack)
        switcher.set_halign(Gtk.Align.CENTER)
        self.browser_box.pack_start(switcher, False, False, 0)
        self.browser_box.pack_start(self.browser_stack, True, True, 0)

        self.build_gallery_page()
        self.build_web_page()

        self.browser_hint = Gtk.Label(
            label=tr("Las descargas se guardan sin modificar en la carpeta de la biblioteca.")
        )
        self.browser_hint.set_xalign(0)
        self.browser_hint.set_line_wrap(True)
        self.browser_box.pack_start(self.browser_hint, False, False, 0)
        self.downloads_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.browser_box.pack_start(self.downloads_box, False, False, 0)

        self.browser_stack.connect("notify::visible-child", self.on_stack_page)
        self.main_stack.add_titled(self.browser_box, "download", tr("Descargar"))
        self.main_stack.child_set_property(
            self.browser_box, "icon-name", "folder-download-symbolic"
        )
        self.main_stack.connect("notify::visible-child", self.on_main_page)
        self.on_main_page(self.main_stack, None)

    def build_gallery_page(self):
        Gtk = self.Gtk
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.get_style_context().add_class("gallery-page")
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.source_combo = Gtk.ComboBoxText()
        for source in sources.SOURCES:
            self.source_combo.append_text(source.name)
        self.source_combo.set_active(0)
        self.source_combo.connect("changed", lambda *_: self.reload_gallery())
        bar.pack_start(self.source_combo, False, False, 0)
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text(tr("Buscar wallpapers…"))
        self.search_entry.connect("activate", lambda *_: self.reload_gallery())
        bar.pack_start(self.search_entry, True, True, 0)
        search_button = Gtk.Button(label=tr("Buscar"))
        search_button.get_style_context().add_class("suggested-action")
        search_button.connect("clicked", lambda *_: self.reload_gallery())
        bar.pack_start(search_button, False, False, 0)
        page.pack_start(bar, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(190)
        self.gallery_flow = Gtk.FlowBox()
        self.gallery_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.gallery_flow.set_homogeneous(True)
        self.gallery_flow.set_min_children_per_line(2)
        self.gallery_flow.set_valign(Gtk.Align.START)
        self.gallery_flow.set_max_children_per_line(6)
        self.gallery_flow.set_row_spacing(4)
        self.gallery_flow.set_column_spacing(4)
        gallery_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        gallery_inner.pack_start(self.gallery_flow, False, False, 0)
        self.more_button = Gtk.Button(label=tr("Cargar más"))
        self.more_button.connect("clicked", lambda *_: self.load_gallery_page())
        gallery_inner.pack_start(self.more_button, False, False, 0)
        scroll.add(gallery_inner)
        page.pack_start(scroll, True, True, 0)
        self.gallery_status = Gtk.Label()
        self.gallery_status.set_xalign(0)
        self.gallery_status.set_line_wrap(True)
        page.pack_start(self.gallery_status, False, False, 0)
        self.browser_stack.add_titled(page, "gallery", tr("Explorar"))

    def build_web_page(self):
        Gtk = self.Gtk
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.back_button = Gtk.Button.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.BUTTON)
        self.forward_button = Gtk.Button.new_from_icon_name("go-next-symbolic", Gtk.IconSize.BUTTON)
        self.reload_button = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.BUTTON)
        self.back_button.connect("clicked", lambda *_: self.webview and self.webview.go_back())
        self.forward_button.connect("clicked", lambda *_: self.webview and self.webview.go_forward())
        self.reload_button.connect("clicked", lambda *_: self.webview and self.webview.reload())
        for button in (self.back_button, self.forward_button, self.reload_button):
            bar.pack_start(button, False, False, 0)
        self.sites_combo = Gtk.ComboBoxText()
        self.sites_combo.append_text(tr("Sitios…"))
        for name, _url in BROWSER_SITES:
            self.sites_combo.append_text(name)
        self.sites_combo.set_active(0)
        self.sites_combo.connect("changed", self.on_site_selected)
        bar.pack_start(self.sites_combo, False, False, 0)
        self.url_entry = Gtk.Entry()
        self.url_entry.set_placeholder_text(tr("Dirección o texto a buscar"))
        self.url_entry.connect("activate", self.on_url_activate)
        bar.pack_start(self.url_entry, True, True, 0)
        page.pack_start(bar, False, False, 0)
        self.web_holder = Gtk.Box()
        self.web_holder.set_size_request(-1, 190)
        page.pack_start(self.web_holder, True, True, 0)
        self.browser_stack.add_titled(page, "browser", tr("Navegador"))

    def on_main_page(self, stack, _param):
        page = stack.get_visible_child()
        active_page = stack.get_visible_child_name()
        for page_name, button in self.main_nav_buttons.items():
            style = button.get_style_context()
            if page_name == active_page:
                style.add_class("nav-active")
            else:
                style.remove_class("nav-active")
        if self.pick_desktop is not None and page is not getattr(self, "library_page", None) \
                and page is not getattr(self, "workshop_page", None):
            self.pick_desktop = None
        if page is getattr(self, "library_page", None):
            self.active_flow = self.library_flow
        elif page is getattr(self, "workshop_page", None):
            self.active_flow = self.workshop_flow
            self.preserve_workshop_window_state()
        if page is self.settings_page:
            self.refresh_desktop_summary()
        if page is self.browser_box and not self.gallery_loaded:
            self.gallery_loaded = True
            self.reload_gallery()
        self.update_navigation_buttons()

    def on_stack_page(self, stack, _param):
        if stack.get_visible_child_name() == "browser" and self.webview is None:
            self.create_webview()

    # --- shared WebKit state -------------------------------------------------

    def ensure_web(self):
        if self.web_context is not None:
            return True
        if not self.load_webkit_modules():
            return False

        WebKit2 = self.web_modules
        data_dir = Path(
            os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
        ) / "xalive" / "web"
        manager = WebKit2.WebsiteDataManager(
            base_data_directory=str(data_dir),
            base_cache_directory=str(THUMB_CACHE.parent / "web"),
        )
        self.web_context = WebKit2.WebContext.new_with_website_data_manager(manager)
        self.web_context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        self.web_context.connect("download-started", self.on_download_started)
        self.web_content = WebKit2.UserContentManager()
        store = WebKit2.UserContentFilterStore.new(str(THUMB_CACHE.parent / "filters"))
        store.save(
            "ads",
            self.GLib.Bytes.new(sources.adblock_rules_json().encode()),
            None,
            self.on_filter_saved,
            store,
        )
        return True

    def load_webkit_modules(self):
        if self.web_modules is not None:
            return True
        if self.web_error:
            return False
        try:
            import gi

            for version in ("4.1", "4.0"):
                try:
                    gi.require_version("WebKit2", version)
                    from gi.repository import WebKit2
                except (ImportError, ValueError):
                    continue
                self.web_modules = WebKit2
                return True
        except ImportError:
            pass
        self.web_error = tr(
            "Falta WebKitGTK: instala gir1.2-webkit2-4.1 o gir1.2-webkit2-4.0"
        )
        self.browser_hint.set_text(self.web_error)
        return False

    def on_filter_saved(self, store, result, _data=None):
        try:
            self.web_content.add_filter(store.save_finish(result))
        except self.GLib.Error as error:
            print(f"Could not load ad-blocking rules: {error}", file=sys.stderr)

    def new_web_view(self):
        view = self.web_modules.WebView(
            web_context=self.web_context, user_content_manager=self.web_content
        )
        guard = sources.WebGuard(self.web_modules, self.GLib)
        guard.attach(view)
        return view, guard

    def create_webview(self):
        if not self.ensure_web():
            return
        self.webview, self.guard = self.new_web_view()
        self.webview.connect("notify::uri", self.on_web_uri_changed)
        self.webview.connect("load-changed", self.on_web_load_changed)
        self.web_holder.pack_start(self.webview, True, True, 0)
        self.webview.show()
        self.guard.navigate(self.webview, BROWSER_SITES[0][1])

    def on_site_selected(self, combo):
        index = combo.get_active() - 1
        if index >= 0 and self.webview is not None:
            self.guard.navigate(self.webview, BROWSER_SITES[index][1])
        combo.handler_block_by_func(self.on_site_selected)
        combo.set_active(0)
        combo.handler_unblock_by_func(self.on_site_selected)

    def on_url_activate(self, entry):
        text = entry.get_text().strip()
        if not text or self.webview is None:
            return
        if " " in text or "." not in text:
            uri = "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(text)
        elif "://" not in text:
            uri = "https://" + text
        else:
            uri = text
        self.guard.navigate(self.webview, uri)

    def on_web_uri_changed(self, webview, _param):
        uri = webview.get_uri()
        if uri and not self.url_entry.has_focus():
            self.url_entry.set_text(uri)

    def on_web_load_changed(self, webview, _event):
        self.back_button.set_sensitive(webview.can_go_back())
        self.forward_button.set_sensitive(webview.can_go_forward())

    # --- gallery -------------------------------------------------------------

    def current_source(self):
        return sources.SOURCES[self.source_combo.get_active()]

    def reload_gallery(self):
        for child in self.gallery_flow.get_children():
            self.gallery_flow.remove(child)
        self.gallery_generation += 1
        self.gallery_page = 1
        self.gallery_seen = set()
        self.load_gallery_page()

    def load_gallery_page(self):
        source = self.current_source()
        query = self.search_entry.get_text().strip()
        page = self.gallery_page
        generation = self.gallery_generation
        self.more_button.set_sensitive(False)
        self.gallery_status.set_text(tr("Cargando…"))

        def work():
            try:
                items = source.search(query, page)
                error = None
            except Exception as exc:  # network and parsing errors are shown to the user
                items, error = [], str(exc)
            self.GLib.idle_add(self.show_gallery_items, items, error, generation)

        threading.Thread(target=work, daemon=True).start()

    def show_gallery_items(self, items, error, generation):
        if generation != self.gallery_generation:
            return False
        self.more_button.set_sensitive(True)
        if error:
            self.gallery_status.set_text(tr("No se pudo cargar: {error}", error=error))
            return False
        fresh = [item for item in items if item.page not in self.gallery_seen]
        for item in fresh:
            self.gallery_seen.add(item.page)
            self.gallery_flow.add(self.create_card(item, generation))
        self.gallery_flow.show_all()
        self.gallery_page += 1
        self.more_button.set_visible(bool(fresh))
        self.gallery_status.set_text("" if fresh else tr("No hay más resultados."))
        return False

    def create_card(self, item, generation):
        Gtk = self.Gtk
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class("wallpaper-card")
        card.set_border_width(3)
        image = self.create_preview_area(GALLERY_THUMB_WIDTH, GALLERY_THUMB_HEIGHT)
        card.pack_start(image, False, False, 0)
        title = Gtk.Label(label=item.title)
        title.set_max_width_chars(22)
        title.set_ellipsize(self.Pango.EllipsizeMode.END)
        title.set_tooltip_text(item.title)
        card.pack_start(title, False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.set_halign(Gtk.Align.CENTER)
        if item.detail:
            detail = Gtk.Label(label=item.detail)
            detail.get_style_context().add_class("dim-label")
            row.pack_start(detail, False, False, 0)
        button = Gtk.Button(label=tr("Descargar"))
        button.connect("clicked", self.on_card_download, item)
        row.pack_start(button, False, False, 0)
        card.pack_start(row, False, False, 0)

        def fetch_thumb():
            if generation != self.gallery_generation:
                return
            try:
                data = cached_preview_data(
                    item.thumb,
                    lambda: sources.fetch_preview(item.thumb),
                    self.preferences.data["preview_cache"],
                )
            except (OSError, ValueError, RuntimeError) as error:
                self.GLib.idle_add(
                    self.set_gallery_preview_error, str(error), generation
                )
                return
            self.GLib.idle_add(self.set_card_image, image, data, generation)

        self.thumb_pool.submit(fetch_thumb)
        return card

    def set_gallery_preview_error(self, message, generation):
        if generation == self.gallery_generation:
            self.gallery_status.set_text(
                tr("No se pudo cargar una vista previa: {error}", error=message)
            )
        return False

    def set_card_image(self, image, data, generation):
        if generation != self.gallery_generation:
            return False
        try:
            self.set_bounded_preview_image(
                image, data, GALLERY_THUMB_WIDTH, GALLERY_THUMB_HEIGHT
            )
        except self.GLib.Error as error:
            self.set_gallery_preview_error(str(error), generation)
            return False
        self.schedule_preview_cache_status()
        return False

    def clear_steam_workshop_selection(self):
        self.selected_steam_item = None
        self.steam_detail_preview_item_id = None
        self.stop_preview_area(self.steam_detail_preview)
        self.steam_detail_preview.preview_pixbuf = None
        self.steam_detail_preview.preview_animation = None
        self.steam_detail_preview.preview_iter = None
        self.steam_detail_preview.queue_draw()
        self.steam_detail_title.set_text("")
        self.steam_detail_type.set_text("")
        self.steam_detail_description.set_text("")
        self.steam_detail_stats.set_text("")
        self.steam_detail_tags.set_text("")
        self.steam_detail_subscribe_button.set_label(tr("Suscribirse"))
        self.steam_detail_subscribe_button.set_sensitive(False)

    def on_steam_workshop_selection_changed(self, flow):
        selected = flow.get_selected_children()
        if not selected:
            self.clear_steam_workshop_selection()
            return
        card = selected[0].get_child()
        item = card.workshop_item
        self.selected_steam_item = item
        self.steam_detail_title.set_text(item["title"])
        self.steam_detail_type.set_text(tr("Video"))
        description = item.get("description")
        self.steam_detail_description.set_text(
            description.strip()
            if isinstance(description, str) and description.strip()
            else tr("Sin descripción disponible.")
        )

        stats = []
        subscribers = item.get("subscriptions")
        if (
            isinstance(subscribers, int)
            and not isinstance(subscribers, bool)
            and subscribers >= 0
        ):
            stats.append(tr("Suscriptores: {count}", count=subscribers))
        file_size = item.get("file_size")
        if (
            isinstance(file_size, int)
            and not isinstance(file_size, bool)
            and file_size > 0
        ):
            stats.append(
                tr("Tamaño: {size}", size=self.format_cache_size(file_size))
            )
        views = item.get("views")
        if isinstance(views, int) and not isinstance(views, bool) and views > 0:
            stats.append(tr("Vistas: {count}", count=views))
        favorited = item.get("favorited")
        if (
            isinstance(favorited, int)
            and not isinstance(favorited, bool)
            and favorited > 0
        ):
            stats.append(tr("Favoritos: {count}", count=favorited))
        self.steam_detail_stats.set_text("\n".join(stats))
        tags = item.get("tags", [])
        self.steam_detail_tags.set_text(
            tr("Etiquetas: {tags}", tags=", ".join(tags))
            if tags
            else ""
        )
        self.stop_preview_area(self.steam_detail_preview)
        self.steam_detail_preview.preview_pixbuf = None
        self.steam_detail_preview.preview_animation = None
        self.steam_detail_preview.preview_iter = None
        self.steam_detail_preview_item_id = None
        animation = getattr(card.preview_area, "preview_animation", None)
        preview_data = getattr(card.preview_area, "preview_data", None)
        if animation is not None:
            self.steam_detail_preview_item_id = item["id"]
            self.set_preview_animation(self.steam_detail_preview, animation)
        elif preview_data is not None:
            self.load_steam_detail_preview(
                item["id"], preview_data, self.steam_result_generation
            )
        else:
            self.steam_detail_preview.queue_draw()
        installed = self.refresh_wallpaper_engine_state()
        has_session_id = bool(self.steam_cookies.get("sessionid"))
        self.steam_detail_subscribe_button.set_label(tr("Suscribirse"))
        self.steam_detail_subscribe_button.set_sensitive(
            installed and has_session_id
        )
        self.steam_detail_subscribe_button.set_tooltip_text(
            tr("Instala Wallpaper Engine para suscribirte desde Xalive.")
            if not installed
            else tr("Steam aún no proporcionó un identificador de sesión; actualiza Workshop.")
            if not has_session_id
            else ""
        )

    def on_steam_detail_subscribe_clicked(self, button):
        if self.selected_steam_item is not None:
            self.on_steam_subscribe_clicked(button, self.selected_steam_item)

    def create_preview_area(self, width, height):
        area = self.Gtk.DrawingArea()
        area.set_size_request(width, height)
        area.set_hexpand(True)
        area.preview_pixbuf = None
        area.preview_animation = None
        area.preview_iter = None
        area.preview_animation_source = None
        area.preview_scaled_source = None
        area.preview_scaled_pixbuf = None
        area.preview_scaled_size = None
        area.connect("draw", self.draw_preview_area)
        area.connect("map", self.on_preview_area_map)
        area.connect("unmap", self.on_preview_area_unmap)
        area.connect("destroy", self.stop_preview_area)
        return area

    def draw_preview_area(self, area, context):
        allocation = area.get_allocation()
        context.set_source_rgb(0.06, 0.06, 0.07)
        context.paint()
        pixbuf = (
            area.preview_iter.get_pixbuf()
            if area.preview_iter is not None
            else area.preview_pixbuf
        )
        if pixbuf is None or allocation.width <= 0 or allocation.height <= 0:
            return False
        scale = min(
            allocation.width / pixbuf.get_width(),
            allocation.height / pixbuf.get_height(),
        )
        scaled_size = (
            max(1, round(pixbuf.get_width() * scale)),
            max(1, round(pixbuf.get_height() * scale)),
        )
        if (
            area.preview_scaled_source is not pixbuf
            or area.preview_scaled_size != scaled_size
        ):
            area.preview_scaled_source = pixbuf
            area.preview_scaled_size = scaled_size
            area.preview_scaled_pixbuf = pixbuf.scale_simple(
                *scaled_size, self.GdkPixbuf.InterpType.BILINEAR
            )
        scaled = area.preview_scaled_pixbuf
        x = (allocation.width - scaled.get_width()) / 2
        y = (allocation.height - scaled.get_height()) / 2
        self.Gdk.cairo_set_source_pixbuf(context, scaled, x, y)
        context.paint()
        return False

    def schedule_preview_animation(self, area):
        if (
            area.preview_iter is None
            or area.preview_animation_source is not None
            or not area.get_mapped()
        ):
            return
        delay = area.preview_iter.get_delay_time()
        if delay < 0:
            return
        area.preview_animation_source = self.GLib.timeout_add(
            max(30, delay if delay > 0 else 100),
            self.advance_preview_animation,
            area,
        )

    def advance_preview_animation(self, area):
        area.preview_animation_source = None
        if area.preview_iter is None:
            return False
        now = self.GLib.get_real_time()
        current_time = self.GLib.TimeVal()
        current_time.tv_sec = now // 1_000_000
        current_time.tv_usec = now % 1_000_000
        area.preview_iter.advance(current_time)
        area.queue_draw()
        self.schedule_preview_animation(area)
        return False

    def on_preview_area_map(self, area):
        self.schedule_preview_animation(area)

    def on_preview_area_unmap(self, area):
        self.stop_preview_area(area)

    def stop_preview_area(self, area):
        source = area.preview_animation_source
        if source is not None:
            self.GLib.source_remove(source)
            area.preview_animation_source = None

    def set_bounded_preview_image(self, image, data, width, height, animate=True):
        animation = self.decode_preview_animation(data)
        self.set_preview_animation(image, animation, animate)

    def decode_preview_pixbuf(self, data, width, height):
        stream = self.Gio.MemoryInputStream.new_from_bytes(self.GLib.Bytes.new(data))
        return self.GdkPixbuf.Pixbuf.new_from_stream_at_scale(
            stream, width, height, True, None
        )

    def decode_preview_animation(self, data):
        stream = self.Gio.MemoryInputStream.new_from_bytes(self.GLib.Bytes.new(data))
        return self.GdkPixbuf.PixbufAnimation.new_from_stream(stream, None)

    def set_preview_animation(self, image, animation, animate=True):
        self.stop_preview_area(image)
        if not animate:
            image.preview_pixbuf = animation.get_static_image()
            image.preview_animation = None
            image.preview_iter = None
            image.queue_draw()
            return
        image.preview_pixbuf = None
        image.preview_animation = animation
        image.preview_iter = None
        if animation.is_static_image():
            image.preview_pixbuf = animation.get_static_image()
        else:
            image.preview_iter = animation.get_iter(None)
            self.schedule_preview_animation(image)
        image.queue_draw()

    def set_preview_pixbuf(self, image, pixbuf):
        self.stop_preview_area(image)
        image.preview_pixbuf = pixbuf
        image.preview_animation = None
        image.preview_iter = None
        image.queue_draw()

    def load_steam_detail_preview(self, item_id, data, generation):
        if self.steam_detail_preview_item_id == item_id:
            return
        self.steam_detail_preview_item_id = item_id

        def decode():
            try:
                animation = self.decode_preview_animation(data)
            except self.GLib.Error as error:
                self.GLib.idle_add(
                    self.on_steam_detail_preview_failed,
                    item_id,
                    generation,
                    str(error),
                )
                return
            self.GLib.idle_add(
                self.on_steam_detail_preview_loaded,
                item_id,
                generation,
                animation,
            )

        threading.Thread(target=decode, daemon=True).start()

    def on_steam_detail_preview_loaded(self, item_id, generation, animation):
        if (
            generation != self.steam_result_generation
            or self.selected_steam_item is None
            or self.selected_steam_item["id"] != item_id
        ):
            return False
        self.set_preview_animation(self.steam_detail_preview, animation)
        return False

    def on_steam_detail_preview_failed(self, item_id, generation, message):
        if (
            generation == self.steam_result_generation
            and self.selected_steam_item is not None
            and self.selected_steam_item["id"] == item_id
        ):
            self.steam_detail_preview_item_id = None
            self.set_steam_preview_error(message, generation)
        return False

    # --- downloads -----------------------------------------------------------

    def download_folder(self):
        folder = self.preferences.data["library_folder"]
        if folder and Path(folder).is_dir():
            return Path(folder)
        return None

    def on_card_download(self, _button, item):
        folder = self.download_folder()
        if folder is None:
            self.gallery_status.set_text(
                tr("Elige primero una carpeta en la pestaña Biblioteca.")
            )
            return
        source = next(s for s in sources.SOURCES if s.name == item.source)
        if source.needs_browser:
            self.start_helper_download(item)
        else:
            self.start_direct_download(source, item, folder)

    def new_download_row(self, name, on_cancel):
        row = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=8)
        label = self.Gtk.Label(label=name)
        label.set_xalign(0)
        label.set_ellipsize(self.Pango.EllipsizeMode.MIDDLE)
        label.set_max_width_chars(28)
        bar = self.Gtk.ProgressBar()
        bar.set_hexpand(True)
        bar.set_show_text(True)
        bar.set_text(tr("Preparando…"))
        cancel = self.Gtk.Button(label=tr("Cancelar"))
        cancel.connect("clicked", lambda *_: on_cancel())
        row.pack_start(label, False, False, 0)
        row.pack_start(bar, True, True, 0)
        row.pack_start(cancel, False, False, 0)
        self.downloads_box.pack_start(row, False, False, 0)
        row.show_all()
        return row, bar, cancel

    def end_download_row(self, entry, text, ok):
        row, bar, cancel = entry
        if ok:
            bar.set_fraction(1.0)
        bar.set_text(text)
        cancel.hide()
        self.GLib.timeout_add_seconds(8, self.remove_download_row, row)

    def remove_download_row(self, row):
        row.destroy()
        return False

    def start_direct_download(self, source, item, folder):
        cancel_flag = threading.Event()
        entry = self.new_download_row(item.title, cancel_flag.set)
        bar = entry[1]

        def progress(done, total):
            fraction = done / total if total else 0
            text = f"{int(fraction * 100)} %" if total else f"{done // 1048576} MB"
            self.GLib.idle_add(self.update_bar, bar, fraction, text)

        def work():
            try:
                url = source.resolve(item)
                target = sources.download_file(
                    url, folder, progress, cancel_flag.is_set, referer=item.page
                )
                self.GLib.idle_add(self.direct_download_done, entry, target.name, None)
            except Exception as exc:
                self.GLib.idle_add(self.direct_download_done, entry, None, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def update_bar(self, bar, fraction, text):
        bar.set_fraction(fraction)
        bar.set_text(text)
        return False

    def direct_download_done(self, entry, name, error):
        if error:
            self.end_download_row(entry, error, False)
        else:
            self.end_download_row(entry, tr("Completado"), True)
            self.reload_library()
        return False

    def start_helper_download(self, item):
        # The site only reveals its file link through its own download button,
        # so a hidden, ad-blocked browser view presses it for the user.
        if not self.ensure_web():
            self.gallery_status.set_text(self.web_error or "")
            return
        view, guard = self.new_web_view()
        window = self.Gtk.OffscreenWindow()
        window.set_default_size(1000, 700)
        window.add(view)
        window.show_all()
        state = {
            "view": view,
            "window": window,
            "item": item,
            "clicks": 0,
            "started": False,
            "timer": None,
            "entry": self.new_download_row(item.title, lambda: self.cancel_helper(state)),
        }
        self.helpers[view] = state
        view.connect("load-changed", self.on_helper_loaded, state)
        guard.navigate(view, item.page)
        state["timer"] = self.GLib.timeout_add_seconds(4, self.helper_tick, state)
        state["deadline"] = self.GLib.timeout_add_seconds(
            45, self.helper_timeout, state
        )

    def on_helper_loaded(self, view, event, state):
        if event == self.web_modules.LoadEvent.FINISHED:
            state["loaded"] = True

    def helper_tick(self, state):
        if state["view"] not in self.helpers or state["started"]:
            state["timer"] = None
            return False
        if state.get("loaded") and state["clicks"] < 4:
            state["clicks"] += 1
            state["view"].run_javascript(
                "var b=document.getElementById('moe-download'); if(b){b.click();}",
                None,
                None,
                None,
            )
        return True

    def helper_timeout(self, state):
        state["deadline"] = None
        if not state["started"]:
            self.close_helper(state, tr("No se pudo iniciar la descarga"))
        return False

    def close_helper(self, state, text=None):
        view = state["view"]
        if self.helpers.pop(view, None) is None:
            return
        for key in ("timer", "deadline"):
            if state.get(key):
                self.GLib.source_remove(state[key])
                state[key] = None
        if text:
            self.end_download_row(state["entry"], text, False)
        state["window"].destroy()

    def cancel_helper(self, state):
        download = state.get("download")
        if download is not None:
            download.cancel()
        else:
            self.close_helper(state, tr("Cancelado"))

    def on_download_started(self, _context, download):
        state = self.helpers.get(download.get_web_view())
        ctx = {"entry": None, "helper": state}
        if state is not None:
            state["started"] = True
            state["download"] = download
            ctx["entry"] = state["entry"]
        download.connect("decide-destination", self.on_decide_destination, ctx)
        download.connect("received-data", self.on_download_progress, ctx)
        download.connect("finished", self.on_download_finished, ctx)
        download.connect("failed", self.on_download_failed, ctx)

    def on_decide_destination(self, download, suggested, ctx):
        folder = self.download_folder()
        if folder is None:
            download.cancel()
            self.gallery_status.set_text(
                tr("Elige primero una carpeta en la pestaña Biblioteca.")
            )
            return True
        target = sources.unique_target(folder, suggested or "wallpaper.mp4")
        download.set_destination(target.as_uri())
        if ctx["entry"] is None:
            ctx["entry"] = self.new_download_row(target.name, download.cancel)
        return True

    def on_download_progress(self, download, _length, ctx):
        if ctx["entry"] is None:
            return
        fraction = download.get_estimated_progress()
        ctx["entry"][1].set_fraction(fraction)
        ctx["entry"][1].set_text(f"{int(fraction * 100)} %")

    def finish_web_download(self, ctx, text, ok):
        if ctx["entry"] is not None:
            self.end_download_row(ctx["entry"], text, ok)
        if ctx["helper"] is not None:
            self.close_helper(ctx["helper"])

    def on_download_finished(self, _download, ctx):
        self.finish_web_download(ctx, tr("Completado"), True)
        self.reload_library()

    def on_download_failed(self, download, _error, ctx):
        self.finish_web_download(ctx, "Cancelado o fallido", False)
        destination = download.get_destination()
        if destination:
            try:
                Path(self.GLib.filename_from_uri(destination)[0]).unlink(missing_ok=True)
            except (OSError, self.GLib.Error):
                pass

    def build_library_tab(self):
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(6)
        box.get_style_context().add_class("library-page")
        folder_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.folder_label = Gtk.Label()
        self.folder_label.set_xalign(0)
        self.folder_label.set_hexpand(True)
        self.folder_label.set_ellipsize(self.Pango.EllipsizeMode.MIDDLE)
        folder_row.pack_start(self.folder_label, True, True, 0)
        folder_button = Gtk.Button(label=tr("Elegir carpeta…"))
        folder_button.connect("clicked", self.choose_folder)
        folder_row.pack_start(folder_button, False, False, 0)
        self.favorites_toggle = Gtk.ToggleButton(label=tr("★ Favoritos"))
        self.favorites_toggle.set_active(self.preferences.data["favorites_only"])
        self.favorites_toggle.connect("toggled", self.on_favorites_filter_toggled)
        folder_row.pack_start(self.favorites_toggle, False, False, 0)
        box.pack_start(folder_row, False, False, 0)

        self.library_search = Gtk.SearchEntry()
        self.library_search.set_placeholder_text(tr("Buscar en la biblioteca…"))
        self.library_search.connect(
            "search-changed", lambda *_: self.library_flow.invalidate_filter()
        )
        box.pack_start(self.library_search, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(190)
        self.library_flow = Gtk.FlowBox()
        self.library_flow.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.library_flow.set_homogeneous(True)
        self.library_flow.set_valign(Gtk.Align.START)
        self.library_flow.set_max_children_per_line(6)
        self.library_flow.set_min_children_per_line(2)
        self.library_flow.set_row_spacing(4)
        self.library_flow.set_column_spacing(4)
        self.library_flow.connect("child-activated", self.on_library_selected)
        self.library_flow.connect("selected-children-changed", self.on_library_selected)
        self.active_flow = self.library_flow
        self.library_flow.set_filter_func(self.filter_library_child)
        scroll.add(self.library_flow)
        box.pack_start(scroll, True, True, 0)
        self.library_page = box
        self.main_stack.add_titled(box, "library", tr("Biblioteca"))
        self.main_stack.child_set_property(box, "icon-name", "folder-symbolic")
        self.generations = {"library": 0, "workshop": 0, "selection": 0}
        self.reload_library()
        self.build_workshop_tab()

    def add_main_navigation_button(self, sidebar, page_name, label, icon_name):
        Gtk = self.Gtk
        button = Gtk.Button()
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_halign(Gtk.Align.FILL)
        button.set_focus_on_click(False)
        button.get_style_context().add_class("navigation-item")
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        content.pack_start(
            Gtk.Image.new_from_icon_name(icon_name, Gtk.IconSize.BUTTON),
            False,
            False,
            0,
        )
        text = Gtk.Label(label=label, xalign=0)
        text.set_hexpand(True)
        content.pack_start(text, True, True, 0)
        button.add(content)
        button.connect("clicked", self.on_main_navigation_clicked, page_name)
        sidebar.pack_start(button, False, False, 0)
        self.main_nav_buttons[page_name] = button

    def add_workshop_navigation_menu(self, sidebar):
        Gtk = self.Gtk
        button = Gtk.MenuButton()
        button.set_relief(Gtk.ReliefStyle.NONE)
        button.set_halign(Gtk.Align.FILL)
        button.set_focus_on_click(False)
        button.get_style_context().add_class("navigation-item")
        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        content.pack_start(
            Gtk.Image.new_from_icon_name(
                "applications-games-symbolic", Gtk.IconSize.BUTTON
            ),
            False,
            False,
            0,
        )
        text = Gtk.Label(label=tr("Workshop"), xalign=0)
        text.set_hexpand(True)
        content.pack_start(text, True, True, 0)
        button.add(content)

        menu = Gtk.Menu()
        menu.get_style_context().add_class("workshop-menu")
        for child_name, label in (
            ("installed", tr("Suscritos")),
            ("browse", tr("Explorar")),
        ):
            choice = Gtk.MenuItem(label=label)
            choice.connect(
                "activate",
                self.on_workshop_navigation_choice,
                child_name,
                menu,
            )
            menu.append(choice)
        menu.show_all()
        button.set_direction(Gtk.ArrowType.DOWN)
        button.set_popup(menu)
        sidebar.pack_start(button, False, False, 0)
        self.main_nav_buttons["workshop"] = button

    def on_main_navigation_clicked(self, _button, page_name):
        self.main_stack.set_visible_child_name(page_name)

    def on_workshop_navigation_choice(self, _menu_item, child_name, menu):
        self.main_stack.set_visible_child_name("workshop")
        self.workshop_stack.set_visible_child_name(child_name)
        if (
            child_name == "browse"
            and not self.steam_authenticated
            and not self.steam_session_checked
            and not self.steam_session_check_pending
        ):
            self.check_saved_steam_session()
        menu.popdown()

    def build_workshop_tab(self):
        Gtk = self.Gtk
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(6)
        box.get_style_context().add_class("workshop-page")
        engine_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.workshop_engine_notice = Gtk.Label(xalign=0)
        self.workshop_engine_notice.set_line_wrap(True)
        self.workshop_engine_notice.set_hexpand(True)
        engine_row.pack_start(self.workshop_engine_notice, True, True, 0)
        self.workshop_engine_button = Gtk.Button(label=tr("Instalar Wallpaper Engine"))
        self.workshop_engine_button.connect("clicked", self.on_install_wallpaper_engine)
        self.workshop_engine_button.set_no_show_all(True)
        engine_row.pack_start(self.workshop_engine_button, False, False, 0)
        box.pack_start(engine_row, False, False, 0)
        self.workshop_stack = Gtk.Stack()
        box.pack_start(self.workshop_stack, True, True, 0)

        installed = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.workshop_label = Gtk.Label()
        self.workshop_label.set_xalign(0)
        self.workshop_label.set_hexpand(True)
        self.workshop_label.set_line_wrap(True)
        row.pack_start(self.workshop_label, True, True, 0)
        refresh_button = Gtk.Button(label=tr("Actualizar"))
        refresh_button.connect("clicked", lambda *_: self.reload_workshop())
        row.pack_start(refresh_button, False, False, 0)
        self.workshop_favorites_toggle = Gtk.ToggleButton(label=tr("★ Favoritos"))
        self.workshop_favorites_toggle.set_active(self.preferences.data["workshop_favorites_only"])
        self.workshop_favorites_toggle.connect("toggled", self.on_favorites_filter_toggled)
        row.pack_start(self.workshop_favorites_toggle, False, False, 0)
        self.workshop_delete_button = Gtk.Button(label=tr("Eliminar"))
        self.workshop_delete_button.set_tooltip_text(
            tr("Borra el wallpaper seleccionado si lo descargó Xalive")
        )
        self.workshop_delete_button.set_sensitive(False)
        self.workshop_delete_button.connect("clicked", self.on_delete_workshop_item)
        row.pack_start(self.workshop_delete_button, False, False, 0)
        installed.pack_start(row, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_min_content_height(190)
        self.workshop_flow = Gtk.FlowBox()
        self.workshop_flow.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.workshop_flow.set_homogeneous(True)
        self.workshop_flow.set_valign(Gtk.Align.START)
        self.workshop_flow.set_max_children_per_line(7)
        self.workshop_flow.set_min_children_per_line(1)
        self.workshop_flow.set_row_spacing(6)
        self.workshop_flow.set_column_spacing(6)
        self.workshop_flow.connect("child-activated", self.on_library_selected)
        self.workshop_flow.connect("selected-children-changed", self.on_library_selected)
        scroll.add(self.workshop_flow)
        installed.pack_start(scroll, True, True, 0)
        self.workshop_stack.add_titled(installed, "installed", tr("Suscritos"))
        self.build_workshop_search_page()
        self.workshop_page = box
        self.main_stack.add_titled(box, "workshop", tr("Workshop"))
        self.main_stack.child_set_property(box, "icon-name", "applications-games-symbolic")
        self.reload_workshop()

    def build_workshop_search_page(self):
        Gtk = self.Gtk
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.set_border_width(4)
        page.get_style_context().add_class("workshop-search-page")

        self.steam_browser_status = Gtk.Label(xalign=0)
        self.steam_browser_status.set_line_wrap(True)
        self.steam_browser_status.get_style_context().add_class("dim-label")
        self.steam_browser_status.set_no_show_all(True)
        self.steam_browser_status.hide()
        page.pack_start(self.steam_browser_status, False, False, 0)

        self.steam_browse_stack = Gtk.Stack()
        self.steam_browse_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        gate = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        gate.set_halign(Gtk.Align.CENTER)
        gate.set_valign(Gtk.Align.CENTER)
        gate.set_vexpand(True)
        gate.set_border_width(24)
        gate.get_style_context().add_class("steam-account-dialog")
        gate_title = Gtk.Label(label=tr("Explora Steam Workshop"), xalign=0.5)
        gate_title.get_style_context().add_class("hero-title")
        gate.pack_start(gate_title, False, False, 0)
        gate_text = Gtk.Label(
            label=tr(
                "Inicia sesión con QR una vez. Xalive intentará restaurar la sesión "
                "automáticamente; los wallpapers solo aparecen al iniciar sesión."
            ),
            xalign=0.5,
        )
        gate_text.set_line_wrap(True)
        gate_text.set_max_width_chars(55)
        gate_text.get_style_context().add_class("dim-label")
        gate.pack_start(gate_text, False, False, 0)
        self.steam_login_button = Gtk.Button(label=tr("Iniciar sesión con QR"))
        self.steam_login_button.set_image(
            Gtk.Image.new_from_icon_name("avatar-default-symbolic", Gtk.IconSize.BUTTON)
        )
        self.steam_login_button.get_style_context().add_class("suggested-action")
        self.steam_login_button.connect("clicked", self.on_steam_account_clicked)
        gate.pack_start(self.steam_login_button, False, False, 0)
        self.steam_browse_stack.add_named(gate, "signed-out")

        gallery = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        filters = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        filters.get_style_context().add_class("workshop-toolbar")
        filters_title = Gtk.Label(label=tr("Filtros:"), xalign=0)
        filters_title.get_style_context().add_class("section-title")
        search_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_row.pack_start(filters_title, False, False, 0)
        self.workshop_entry = Gtk.SearchEntry()
        self.workshop_entry.set_placeholder_text(tr("Buscar en Wallpaper Engine Workshop…"))
        self.workshop_entry.connect("activate", lambda *_: self.load_steam_workshop())
        self.workshop_entry.set_hexpand(True)
        search_row.pack_start(self.workshop_entry, True, True, 0)
        search_button = Gtk.Button(label=tr("Buscar"))
        search_button.get_style_context().add_class("suggested-action")
        search_button.connect("clicked", lambda *_: self.load_steam_workshop())
        search_row.pack_start(search_button, False, False, 0)
        filters.pack_start(search_row, False, False, 0)

        options_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        sort_label = Gtk.Label(label=tr("Ordenar por:"), xalign=0)
        options_row.pack_start(sort_label, False, False, 0)
        self.workshop_sort_combo = Gtk.ComboBoxText()
        self.workshop_sort_combo.append("trend", tr("Tendencias"))
        self.workshop_sort_combo.append("recent", tr("Más recientes"))
        self.workshop_sort_combo.append("popular", tr("Más suscritos"))
        self.workshop_sort_combo.set_active_id("trend")
        self.workshop_sort_combo.connect(
            "changed", lambda *_: self.load_steam_workshop()
        )
        options_row.pack_start(self.workshop_sort_combo, False, False, 0)
        type_label = Gtk.Label(label=tr("Tipo: vídeos"), xalign=0)
        type_label.get_style_context().add_class("dim-label")
        options_row.pack_start(type_label, False, False, 4)
        options_row.pack_start(Gtk.Box(), True, True, 0)
        self.steam_reload_button = Gtk.Button.new_from_icon_name(
            "view-refresh-symbolic", Gtk.IconSize.BUTTON
        )
        self.steam_reload_button.set_tooltip_text(tr("Actualizar Workshop"))
        self.steam_reload_button.connect("clicked", lambda *_: self.load_steam_workshop())
        self.steam_reload_button.set_sensitive(False)
        options_row.pack_start(self.steam_reload_button, False, False, 0)
        self.steam_account_button = Gtk.Button(label=tr("Cerrar sesión"))
        self.steam_account_button.set_tooltip_text(tr("Cerrar sesión de Steam en Xalive"))
        self.steam_account_button.connect("clicked", self.on_steam_logout_clicked)
        self.steam_account_button.set_no_show_all(True)
        self.steam_account_button.hide()
        options_row.pack_start(self.steam_account_button, False, False, 0)
        filters.pack_start(options_row, False, False, 0)
        page.pack_start(filters, False, False, 0)

        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.steam_results_flow = Gtk.FlowBox()
        self.steam_results_flow.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.steam_results_flow.set_homogeneous(True)
        self.steam_results_flow.set_valign(Gtk.Align.START)
        self.steam_results_flow.set_hexpand(True)
        self.steam_results_flow.set_max_children_per_line(6)
        self.steam_results_flow.set_min_children_per_line(1)
        self.steam_results_flow.set_row_spacing(6)
        self.steam_results_flow.set_column_spacing(6)
        self.steam_results_flow.connect(
            "selected-children-changed", self.on_steam_workshop_selection_changed
        )
        results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        results_box.set_hexpand(True)
        results_box.pack_start(self.steam_results_flow, False, False, 0)
        self.steam_more_button = Gtk.Button(label=tr("Cargar más"))
        self.steam_more_button.set_halign(Gtk.Align.CENTER)
        self.steam_more_button.set_no_show_all(True)
        self.steam_more_button.connect(
            "clicked", lambda *_: self.load_steam_workshop(self.steam_result_page + 1)
        )
        results_box.pack_start(self.steam_more_button, False, False, 0)
        scroll.add(results_box)
        self.steam_details_box = Gtk.Box(
            orientation=Gtk.Orientation.VERTICAL, spacing=8
        )
        self.steam_details_box.set_size_request(176, -1)
        self.steam_details_box.set_border_width(6)
        self.steam_details_box.get_style_context().add_class("wallpaper-card")
        self.steam_detail_preview = self.create_preview_area(160, 120)
        self.steam_detail_preview.set_hexpand(False)
        self.steam_detail_preview.set_halign(Gtk.Align.CENTER)
        self.steam_details_box.pack_start(
            self.steam_detail_preview, False, False, 0
        )
        self.steam_detail_title = Gtk.Label(xalign=0)
        self.steam_detail_title.set_line_wrap(True)
        self.steam_detail_title.set_max_width_chars(24)
        self.steam_detail_title.get_style_context().add_class("hero-title")
        self.steam_details_box.pack_start(
            self.steam_detail_title, False, False, 0
        )
        self.steam_detail_type = Gtk.Label(xalign=0)
        self.steam_detail_type.get_style_context().add_class("dim-label")
        self.steam_details_box.pack_start(
            self.steam_detail_type, False, False, 0
        )
        self.steam_detail_description = Gtk.Label(xalign=0)
        self.steam_detail_description.set_line_wrap(True)
        self.steam_detail_description.set_max_width_chars(24)
        self.steam_details_box.pack_start(
            self.steam_detail_description, False, False, 0
        )
        self.steam_detail_stats = Gtk.Label(xalign=0)
        self.steam_detail_stats.set_line_wrap(True)
        self.steam_details_box.pack_start(
            self.steam_detail_stats, False, False, 0
        )
        self.steam_detail_tags = Gtk.Label(xalign=0)
        self.steam_detail_tags.set_line_wrap(True)
        self.steam_detail_tags.get_style_context().add_class("dim-label")
        self.steam_details_box.pack_start(
            self.steam_detail_tags, False, False, 0
        )
        self.steam_detail_subscribe_button = Gtk.Button(
            label=tr("Suscribirse")
        )
        self.steam_detail_subscribe_button.get_style_context().add_class(
            "suggested-action"
        )
        self.steam_detail_subscribe_button.connect(
            "clicked", self.on_steam_detail_subscribe_clicked
        )
        self.steam_details_box.pack_end(
            self.steam_detail_subscribe_button, False, False, 0
        )
        gallery_split = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        gallery_split.set_wide_handle(True)
        gallery_split.pack1(scroll, True, False)
        gallery_split.pack2(self.steam_details_box, False, False)
        gallery.pack_start(gallery_split, True, True, 0)

        self.steam_browse_stack.add_named(gallery, "gallery")
        self.steam_browse_stack.set_visible_child_name("signed-out")
        page.pack_start(self.steam_browse_stack, True, True, 0)
        self.workshop_stack.add_titled(page, "browse", tr("Explorar"))
        self.steam_authenticated = False
        self.steam_cookies = {}
        self.selected_steam_item = None
        self.steam_detail_preview_item_id = None
        self.steam_session_checked = False
        self.steam_session_check_pending = False
        self.steam_login_after_check = False
        self.steam_session_path = None
        self.steam_session_refresh = None
        self.steam_reload_button.set_sensitive(False)
        self.steam_account_button.hide()
        self.steam_account_button.set_no_show_all(True)
        self.steam_result_page = 1
        self.steam_result_pages = 1
        self.steam_result_generation = 0
        self.steam_web_context = None
        self.steam_guard = None
        self.workshop_signature = None
        self.workshop_poll_source = self.GLib.timeout_add_seconds(
            5, self.poll_workshop_downloads
        )
        self.workshop_stack.connect(
            "notify::visible-child", self.on_workshop_subtab_changed
        )

    def ensure_steam_web(self):
        if self.steam_web_context is not None:
            return True
        if not self.load_webkit_modules():
            self.set_steam_browser_status(self.web_error or "")
            return False

        data_home = Path(
            os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")
        ) / "xalive" / "steam-web"
        cache_home = THUMB_CACHE.parent / "steam-web"
        try:
            data_home.mkdir(parents=True, exist_ok=True)
            cache_home.mkdir(parents=True, exist_ok=True)
            data_home.chmod(0o700)
            self.steam_session_path = data_home / "sessionid"
            manager = self.web_modules.WebsiteDataManager(
                base_data_directory=str(data_home),
                base_cache_directory=str(cache_home),
            )
            self.steam_web_context = (
                self.web_modules.WebContext.new_with_website_data_manager(manager)
            )
            configure_steam_cookie_storage(
                self.steam_web_context.get_cookie_manager(),
                self.web_modules,
                data_home,
            )
        except (OSError, self.GLib.Error) as error:
            self.set_steam_browser_status(
                tr("No se pudo iniciar el acceso QR de Steam: {error}", error=error)
            )
            return False
        return True

    def set_steam_browser_status(self, message):
        self.steam_browser_status.set_text(message)
        self.steam_browser_status.set_visible(bool(message))

    def on_workshop_subtab_changed(self, stack, _param):
        self.preserve_workshop_window_state()
        if (
            stack.get_visible_child_name() == "browse"
            and not self.steam_authenticated
            and not self.steam_session_checked
            and not self.steam_session_check_pending
        ):
            self.check_saved_steam_session()

    def preserve_workshop_window_state(self):
        xwindow = self.window.get_window()
        if xwindow is None:
            return
        state = xwindow.get_state()
        was_fullscreen = bool(state & self.Gdk.WindowState.FULLSCREEN)
        was_maximized = bool(state & self.Gdk.WindowState.MAXIMIZED)
        if was_fullscreen or was_maximized:
            self.GLib.timeout_add(
                500,
                self.restore_workshop_window_state,
                was_fullscreen,
                was_maximized,
            )

    def restore_workshop_window_state(self, was_fullscreen, was_maximized):
        xwindow = self.window.get_window()
        if xwindow is None:
            return False
        state = xwindow.get_state()
        if was_fullscreen and not state & self.Gdk.WindowState.FULLSCREEN:
            self.window.fullscreen()
        elif was_maximized and not state & self.Gdk.WindowState.MAXIMIZED:
            self.window.maximize()
        return False

    def check_saved_steam_session(self):
        if not self.ensure_steam_web():
            return
        self.steam_session_check_pending = True
        self.set_steam_browser_status(tr("Comprobando sesión guardada…"))
        cookie_manager = self.steam_web_context.get_cookie_manager()
        cookie_manager.get_cookies(
            "https://steamcommunity.com/",
            None,
            self.on_saved_steam_session_checked,
            None,
        )

    def on_saved_steam_session_checked(self, cookie_manager, result, _data=None):
        self.steam_session_check_pending = False
        try:
            cookies = cookie_manager.get_cookies_finish(result)
        except self.GLib.Error as error:
            self.set_steam_browser_status(
                tr("No se pudo comprobar la sesión de Steam: {error}", error=error)
            )
            if self.steam_login_after_check:
                self.steam_login_after_check = False
                self.show_steam_qr_dialog()
            return
        show_login = self.steam_login_after_check
        self.steam_login_after_check = False
        self.steam_session_checked = True
        try:
            steam_cookies = self.restore_steam_cookies(cookies)
        except workshop.WorkshopAuthenticationError:
            self.set_steam_browser_status("")
            if show_login:
                self.show_steam_qr_dialog()
            return
        except (OSError, ValueError) as error:
            self.set_steam_browser_status(
                tr("No se pudo leer la sesión guardada: {error}", error=error)
            )
            return
        if not steam_cookies.get("sessionid"):
            self.refresh_saved_steam_session(steam_cookies)
            return
        self.activate_steam_session(steam_cookies)

    def refresh_saved_steam_session(self, cookies):
        if self.steam_session_refresh is not None:
            return
        view = self.web_modules.WebView(web_context=self.steam_web_context)
        guard = sources.WebGuard(self.web_modules, self.GLib)
        guard.attach(view)
        window = self.Gtk.OffscreenWindow()
        window.set_default_size(800, 600)
        window.add(view)
        state = {
            "cookies": cookies,
            "guard": guard,
            "view": view,
            "window": window,
            "cookie_check_pending": False,
            "timeout": None,
        }
        self.steam_session_refresh = state
        view.connect("load-changed", self.on_saved_steam_session_page_loaded, state)
        window.show_all()
        self.set_steam_browser_status(tr("Restaurando sesión guardada…"))
        guard.navigate(view, "https://steamcommunity.com/")
        state["timeout"] = self.GLib.timeout_add_seconds(
            12, self.on_saved_steam_session_refresh_timeout, state
        )

    def on_saved_steam_session_page_loaded(self, _view, event, state):
        if (
            self.steam_session_refresh is not state
            or event != self.web_modules.LoadEvent.FINISHED
            or state["cookie_check_pending"]
        ):
            return
        state["cookie_check_pending"] = True
        cookie_manager = self.steam_web_context.get_cookie_manager()
        cookie_manager.get_cookies(
            "https://steamcommunity.com/",
            None,
            self.on_saved_steam_session_refreshed,
            state,
        )

    def on_saved_steam_session_refreshed(
        self, cookie_manager, result, state
    ):
        website_cookies = None
        error_message = None
        try:
            website_cookies = cookie_manager.get_cookies_finish(result)
        except self.GLib.Error as error:
            error_message = tr(
                "No se pudo renovar el identificador de Steam: {error}",
                error=error,
            )
        if self.steam_session_refresh is not state:
            return
        cookies = state["cookies"]
        if website_cookies is not None:
            try:
                restored = self.restore_steam_cookies(website_cookies)
                if restored.get("sessionid"):
                    cookies = restored
            except workshop.WorkshopAuthenticationError:
                pass
            except (OSError, ValueError) as error:
                error_message = tr(
                    "No se pudo leer la sesión guardada: {error}", error=error
                )
        self.finish_saved_steam_session_refresh(state, cookies, error_message)

    def on_saved_steam_session_refresh_timeout(self, state):
        if self.steam_session_refresh is state:
            state["timeout"] = None
            message = tr("Steam no generó un identificador de sesión a tiempo.")
            self.finish_saved_steam_session_refresh(
                state, state["cookies"], message
            )
        return False

    def finish_saved_steam_session_refresh(self, state, cookies, error_message=None):
        if self.steam_session_refresh is not state:
            return
        self.steam_session_refresh = None
        if state["timeout"] is not None:
            self.GLib.source_remove(state["timeout"])
        state["window"].destroy()
        if not cookies.get("sessionid") and error_message is None:
            error_message = tr("Steam no generó un identificador de sesión a tiempo.")
        self.activate_steam_session(cookies)
        if error_message:
            self.set_steam_browser_status(error_message)

    def restore_steam_cookies(self, website_cookies):
        steam_cookies = workshop.steam_cookies_from_website_data(website_cookies)
        if not steam_cookies.get("sessionid") and self.steam_session_path is not None:
            session_id = workshop.load_steam_session_id(self.steam_session_path)
            if session_id:
                steam_cookies["sessionid"] = session_id
        return steam_cookies

    def on_steam_account_clicked(self, *_args):
        if self.steam_authenticated:
            return
        if not self.steam_session_checked:
            self.steam_login_after_check = True
            if not self.steam_session_check_pending:
                self.check_saved_steam_session()
            return
        self.show_steam_qr_dialog()

    def activate_steam_session(self, cookies):
        self.steam_cookies = cookies
        self.steam_authenticated = True
        self.steam_session_checked = True
        persistence_error = None
        session_id = cookies.get("sessionid")
        if session_id and self.steam_session_path is not None:
            try:
                workshop.save_steam_session_id(self.steam_session_path, session_id)
            except (OSError, ValueError) as error:
                persistence_error = error
        self.steam_reload_button.set_sensitive(True)
        self.steam_account_button.set_no_show_all(False)
        self.steam_account_button.show()
        self.steam_browse_stack.set_visible_child_name("gallery")
        self.set_steam_browser_status("")
        self.load_steam_workshop()
        if persistence_error is not None:
            self.set_steam_browser_status(
                tr("No se pudo guardar la sesión de Steam: {error}", error=persistence_error)
            )

    def show_steam_qr_dialog(self):
        if not self.ensure_steam_web():
            return
        parent_window = self.window.get_window()
        parent_state = parent_window.get_state() if parent_window is not None else 0
        Gtk = self.Gtk
        dialog = Gtk.Dialog(
            title=tr("Iniciar sesión con QR"),
            transient_for=self.window,
            flags=Gtk.DialogFlags.MODAL,
        )
        dialog.get_style_context().add_class("steam-account-dialog")
        dialog.set_default_size(520, 540)
        dialog.add_button(tr("Cerrar"), Gtk.ResponseType.CLOSE)
        content = dialog.get_content_area()
        content.set_border_width(8)
        instruction = Gtk.Label(
            label=tr(
                "Escanea y aprueba el QR con la aplicación móvil de Steam. "
                "Xalive no solicita ni guarda tu contraseña."
            ),
            xalign=0.5,
        )
        instruction.set_line_wrap(True)
        instruction.set_max_width_chars(52)
        instruction.get_style_context().add_class("dim-label")
        content.pack_start(instruction, False, False, 4)

        login_content = self.web_modules.UserContentManager()
        qr_only_style = self.web_modules.UserStyleSheet.new(
            "html, body { min-width: 440px !important; }"
            "section[aria-labelledby] { width: 100% !important; "
            "min-width: 440px !important; }"
            "section[aria-labelledby] form { display: none !important; }"
            "section[aria-labelledby] > div:nth-child(2), "
            "section[aria-labelledby] > div:nth-child(2) > div:first-child "
            "{ width: 100% !important; min-width: 400px !important; }",
            self.web_modules.UserContentInjectedFrames.TOP_FRAME,
            self.web_modules.UserStyleLevel.USER,
            None,
            None,
        )
        login_content.add_style_sheet(qr_only_style)
        login_view = self.web_modules.WebView(
            web_context=self.steam_web_context,
            user_content_manager=login_content,
        )
        login_view.set_hexpand(True)
        login_view.set_vexpand(True)
        login_view.set_size_request(440, 420)
        login_guard = sources.WebGuard(self.web_modules, self.GLib)
        login_guard.attach(login_view)
        content.pack_start(login_view, True, True, 0)
        self.steam_guard = login_guard
        self.steam_login_cookie_check_pending = False
        dialog.show_all()
        login_guard.navigate(login_view, "https://steamcommunity.com/login/home/?l=english")
        self.GLib.timeout_add_seconds(1, self.poll_steam_login, dialog)
        dialog.run()
        dialog.destroy()
        login_view.destroy()
        self.steam_guard = None
        if parent_state & self.Gdk.WindowState.FULLSCREEN:
            self.window.fullscreen()
        elif parent_state & self.Gdk.WindowState.MAXIMIZED:
            self.window.maximize()

    def poll_steam_login(self, dialog):
        if not dialog.get_visible() or self.steam_authenticated:
            return False
        if self.steam_login_cookie_check_pending:
            return True
        self.steam_login_cookie_check_pending = True
        cookie_manager = self.steam_web_context.get_cookie_manager()
        cookie_manager.get_cookies(
            "https://steamcommunity.com/",
            None,
            self.on_steam_login_cookies,
            dialog,
        )
        return True

    def on_steam_login_cookies(self, cookie_manager, result, dialog):
        self.steam_login_cookie_check_pending = False
        if not dialog.get_visible():
            return
        try:
            cookies = cookie_manager.get_cookies_finish(result)
        except self.GLib.Error as error:
            self.set_steam_browser_status(
                tr("No se pudo comprobar la sesión de Steam: {error}", error=error)
            )
            return
        try:
            steam_cookies = self.restore_steam_cookies(cookies)
        except workshop.WorkshopAuthenticationError:
            return
        except (OSError, ValueError) as error:
            self.set_steam_browser_status(
                tr("No se pudo leer la sesión guardada: {error}", error=error)
            )
            return
        self.activate_steam_session(steam_cookies)
        dialog.response(self.Gtk.ResponseType.ACCEPT)

    def on_steam_logout_clicked(self, *_args):
        self.steam_authenticated = False
        self.steam_cookies = {}
        self.clear_steam_workshop_selection()
        self.steam_session_checked = True
        self.steam_login_after_check = False
        self.steam_reload_button.set_sensitive(False)
        self.steam_account_button.hide()
        self.steam_account_button.set_no_show_all(True)
        self.steam_result_generation += 1
        for child in self.steam_results_flow.get_children():
            self.steam_results_flow.remove(child)
        self.steam_more_button.hide()
        self.steam_browse_stack.set_visible_child_name("signed-out")
        self.set_steam_browser_status("")
        if self.steam_session_path is not None:
            try:
                workshop.clear_steam_session_id(self.steam_session_path)
            except OSError as error:
                self.set_steam_browser_status(
                    tr("No se pudo borrar la sesión guardada: {error}", error=error)
                )
        if self.steam_web_context is not None:
            manager = self.steam_web_context.get_cookie_manager()
            manager.delete_all_cookies(
                None,
                self.on_steam_cookies_deleted,
                None,
            )

    def on_steam_cookies_deleted(self, cookie_manager, result, _data=None):
        try:
            cookie_manager.delete_all_cookies_finish(result)
        except self.GLib.Error as error:
            self.set_steam_browser_status(
                tr("No se pudo cerrar la sesión de Steam: {error}", error=error)
            )

    def load_steam_workshop(self, page=1):
        if not self.steam_authenticated:
            self.steam_browse_stack.set_visible_child_name("signed-out")
            return
        append = page > 1
        if not append:
            page = 1
            for child in self.steam_results_flow.get_children():
                self.steam_results_flow.remove(child)
            self.clear_steam_workshop_selection()
            self.steam_more_button.hide()
        else:
            self.steam_more_button.set_sensitive(False)
        self.steam_result_generation += 1
        generation = self.steam_result_generation
        self.set_steam_browser_status(tr("Cargando Workshop…"))
        query = self.workshop_entry.get_text().strip()
        sort = self.workshop_sort_combo.get_active_id() or "trend"
        cookies = dict(self.steam_cookies)
        future = self.thumb_pool.submit(
            workshop.search_workshop, query, sort, page, cookies
        )
        future.add_done_callback(
            lambda completed: self.GLib.idle_add(
                self.on_steam_workshop_loaded,
                completed,
                generation,
                page,
                append,
            )
        )

    def on_steam_workshop_loaded(self, future, generation, page, append):
        if generation != self.steam_result_generation or not self.steam_authenticated:
            return False
        try:
            result = future.result()
        except workshop.WorkshopAuthenticationError:
            self.on_steam_logout_clicked()
            self.set_steam_browser_status(tr("La sesión expiró. Inicia sesión de nuevo con QR."))
            return False
        except (OSError, ValueError, RuntimeError) as error:
            self.steam_more_button.set_sensitive(True)
            self.set_steam_browser_status(
                tr("No se pudo cargar Steam Workshop: {error}", error=error)
            )
            return False
        session_id = result.get("sessionid")
        persistence_error = None
        if session_id:
            self.steam_cookies["sessionid"] = session_id
            if self.steam_session_path is not None:
                try:
                    workshop.save_steam_session_id(
                        self.steam_session_path, session_id
                    )
                except (OSError, ValueError) as error:
                    persistence_error = error
        items = result["items"]
        if not append and not items:
            self.clear_steam_workshop_selection()
            self.set_steam_browser_status(
                tr("No se pudo guardar la sesión de Steam: {error}", error=persistence_error)
                if persistence_error
                else tr("No se encontraron wallpapers.")
            )
            self.steam_result_pages = result["pages"]
            return False
        if not append:
            self.clear_steam_workshop_selection()
        self.refresh_wallpaper_engine_state()
        for item in items:
            self.steam_results_flow.add(
                self.create_steam_workshop_card(item, generation)
            )
        self.steam_results_flow.show_all()
        if not append and self.steam_results_flow.get_children():
            first = self.steam_results_flow.get_children()[0]
            self.steam_results_flow.select_child(first)
        self.steam_result_page = page
        self.steam_result_pages = result["pages"]
        self.steam_more_button.set_visible(page < self.steam_result_pages)
        self.steam_more_button.set_sensitive(True)
        details_error = result.get("details_error")
        self.set_steam_browser_status(
            tr("No se pudo guardar la sesión de Steam: {error}", error=persistence_error)
            if persistence_error
            else tr(
                "No se pudieron cargar las vistas previas animadas de Steam: {error}",
                error=details_error,
            )
            if details_error
            else ""
        )
        return False

    def create_steam_workshop_card(self, item, generation):
        Gtk = self.Gtk
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.set_size_request(160, 160)
        card.set_border_width(5)
        card.get_style_context().add_class("wallpaper-card")
        image = self.create_preview_area(
            WORKSHOP_THUMB_WIDTH, WORKSHOP_THUMB_HEIGHT
        )
        image.workshop_item_id = item["id"]
        image.preview_poster_pixbuf = None
        card.pack_start(image, False, False, 0)
        preview_status = Gtk.Label(label=tr("Cargando…"))
        preview_status.set_max_width_chars(16)
        preview_status.set_ellipsize(self.Pango.EllipsizeMode.END)
        preview_status.set_no_show_all(True)
        preview_status.show()
        card.pack_start(preview_status, False, False, 0)
        image.preview_status_label = preview_status
        title = Gtk.Label(label=item["title"])
        title.set_max_width_chars(12)
        title.set_ellipsize(self.Pango.EllipsizeMode.END)
        title.set_tooltip_text(item["title"])
        card.pack_start(title, False, False, 0)
        card.workshop_item = item
        card.preview_area = image

        def fetch_preview():
            try:
                data = cached_preview_data(
                    item["preview"],
                    lambda: workshop.fetch_workshop_preview(item["preview"]),
                    self.preferences.data["preview_cache"],
                )
                pixbuf = self.decode_preview_pixbuf(
                    data, WORKSHOP_THUMB_WIDTH, WORKSHOP_THUMB_HEIGHT
                )
                animation = self.decode_preview_animation(data)
            except (OSError, ValueError, RuntimeError, self.GLib.Error) as error:
                self.GLib.idle_add(
                    self.set_steam_preview_error, str(error), generation
                )
                self.GLib.idle_add(
                    self.set_steam_workshop_card_preview_unavailable,
                    image,
                    generation,
                )
                return
            self.GLib.idle_add(
                self.set_steam_workshop_card_image,
                image,
                data,
                pixbuf,
                animation,
                generation,
            )

        self.thumb_pool.submit(fetch_preview)
        return card

    def set_steam_preview_error(self, message, generation):
        if generation == self.steam_result_generation and self.steam_authenticated:
            self.set_steam_browser_status(
                tr("No se pudo cargar una vista previa: {error}", error=message)
            )
        return False

    def set_steam_workshop_card_preview_unavailable(self, image, generation):
        if generation == self.steam_result_generation and self.steam_authenticated:
            image.preview_status_label.set_text(tr("Sin vista previa"))
            image.preview_status_label.show()
        return False

    def set_steam_workshop_card_image(
        self, image, data, pixbuf, animation, generation
    ):
        if generation != self.steam_result_generation or not self.steam_authenticated:
            return False
        image.preview_poster_pixbuf = pixbuf
        image.preview_data = data
        self.set_preview_animation(image, animation)
        image.preview_status_label.hide()
        if (
            self.selected_steam_item is not None
            and self.selected_steam_item["id"] == image.workshop_item_id
        ):
            self.steam_detail_preview_item_id = image.workshop_item_id
            self.set_preview_animation(self.steam_detail_preview, animation)
        self.schedule_preview_cache_status()
        return False

    def on_steam_subscribe_clicked(self, button, item):
        button.set_sensitive(False)
        button.set_label(tr("Suscribiendo…"))
        cookies = dict(self.steam_cookies)
        future = self.thumb_pool.submit(
            self.subscribe_and_request_steam_download, item["id"], cookies
        )
        future.add_done_callback(
            lambda completed: self.GLib.idle_add(
                self.on_steam_subscribe_finished, completed, button, item["id"]
            )
        )

    def subscribe_and_request_steam_download(self, item_id, cookies):
        workshop.subscribe_workshop_item(item_id, cookies)
        try:
            return workshop.launch_wallpaper_engine_for_workshop_sync(), None
        except (OSError, RuntimeError, subprocess.SubprocessError) as error:
            return False, str(error)

    def on_steam_subscribe_finished(self, future, button, item_id):
        if not self.steam_authenticated:
            return False
        is_current_item = (
            self.selected_steam_item is not None
            and self.selected_steam_item["id"] == item_id
        )
        try:
            opened_in_steam, launch_error = future.result()
        except workshop.WorkshopAuthenticationError:
            self.on_steam_logout_clicked()
            self.set_steam_browser_status(tr("La sesión expiró. Inicia sesión de nuevo con QR."))
            return False
        except (OSError, ValueError, RuntimeError) as error:
            if is_current_item:
                button.set_label(tr("Suscribirse"))
                button.set_sensitive(True)
            self.set_steam_browser_status(
                tr("No se pudo suscribir al wallpaper: {error}", error=error)
            )
            return False
        if is_current_item:
            button.set_label(tr("Suscrito"))
        if opened_in_steam:
            self.set_steam_browser_status(
                tr(
                    "Suscripción añadida. Se pidió a Steam abrir Wallpaper Engine "
                    "para procesarla; Steam gestiona la descarga."
                )
            )
        else:
            self.set_steam_browser_status(
                tr(
                    "Suscrito, pero no se pudo iniciar Wallpaper Engine para procesar "
                    "la descarga: {error}",
                    error=launch_error or tr("No se encontró el cliente de Steam."),
                )
            )
        return False

    def refresh_wallpaper_engine_state(self):
        installed = workshop.wallpaper_engine_installed()
        self.workshop_engine_button.set_visible(not installed)
        self.workshop_engine_notice.set_text(
            ""
            if installed
            else tr(
                "Instala Wallpaper Engine en Steam para que Steam descargue los wallpapers suscritos."
            )
        )
        return installed

    def on_install_wallpaper_engine(self, *_args):
        try:
            opened = workshop.open_wallpaper_engine_install()
        except (OSError, subprocess.SubprocessError) as error:
            self.set_steam_browser_status(
                tr("No se pudo abrir la instalación de Steam: {error}", error=error)
            )
            return
        if opened == "steam":
            message = tr(
                "Steam abrió la página de Wallpaper Engine. Instálalo y luego "
                "suscríbete desde la Workshop."
            )
        else:
            message = tr("Se abrió la página de Wallpaper Engine en el navegador.")
        self.set_steam_browser_status(message)

    def reload_steam_folders(self):
        Gtk = self.Gtk
        for child in self.steam_folders_list.get_children():
            self.steam_folders_list.remove(child)
        for folder in self.preferences.data["steam_folders"]:
            line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            label = Gtk.Label(label=folder, xalign=0)
            label.set_ellipsize(self.Pango.EllipsizeMode.MIDDLE)
            line.pack_start(label, True, True, 0)
            remove = Gtk.Button(label=tr("Quitar"))
            remove.connect("clicked", self.on_remove_steam_folder, folder)
            line.pack_end(remove, False, False, 0)
            self.steam_folders_list.add(line)
        self.steam_folders_list.show_all()
        workshop.extra_roots[:] = [Path(f) for f in self.preferences.data["steam_folders"]]

    def on_add_steam_folder(self, _button):
        Gtk = self.Gtk
        dialog = Gtk.FileChooserDialog(
            title=tr("Carpeta de Steam o de Wallpaper Engine"),
            transient_for=self.window,
            action=Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_OPEN, Gtk.ResponseType.ACCEPT
        )
        chosen = dialog.get_filename() if dialog.run() == Gtk.ResponseType.ACCEPT else None
        dialog.destroy()
        if not chosen:
            return
        if workshop.library_root(chosen) is None:
            warning = Gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=Gtk.MessageType.WARNING,
                buttons=Gtk.ButtonsType.OK,
                text=tr("No se encontró «steamapps» en esa carpeta."),
            )
            warning.format_secondary_text(
                tr("Elige la carpeta donde está instalado Steam o la biblioteca de Steam.")
            )
            warning.run()
            warning.destroy()
            return
        folders = self.preferences.data["steam_folders"]
        if chosen not in folders:
            folders.append(chosen)
            self.preferences.save()
        self.reload_steam_folders()
        self.reload_workshop()

    def on_remove_steam_folder(self, _button, folder):
        folders = self.preferences.data["steam_folders"]
        if folder in folders:
            folders.remove(folder)
            self.preferences.save()
        self.reload_steam_folders()
        self.reload_workshop()

    def choose_folder(self, *_args):
        dialog = self.Gtk.FileChooserDialog(
            title=tr("Carpeta de wallpapers"),
            parent=self.window,
            action=self.Gtk.FileChooserAction.SELECT_FOLDER,
        )
        dialog.add_buttons(
            self.Gtk.STOCK_CANCEL,
            self.Gtk.ResponseType.CANCEL,
            self.Gtk.STOCK_OPEN,
            self.Gtk.ResponseType.ACCEPT,
        )
        current = self.preferences.data["library_folder"]
        if current:
            dialog.set_filename(current)
        if dialog.run() == self.Gtk.ResponseType.ACCEPT:
            self.preferences.data["library_folder"] = dialog.get_filename()
            self.preferences.save()
            self.reload_library()
        dialog.destroy()

    def reload_library(self):
        folder = self.preferences.data["library_folder"]
        entries = []
        if folder and Path(folder).is_dir():
            self.folder_label.set_text(folder)
            try:
                entries = [
                    (path, path.stem, path.name)
                    for path in sorted(
                        Path(folder).iterdir(), key=lambda path: path.name.casefold()
                    )
                    if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
                ]
                if self.preferences.data["favorites_only"]:
                    favorites = set(self.preferences.data["favorites"])
                    entries = [entry for entry in entries if str(entry[0]) in favorites]
            except OSError as error:
                self.folder_label.set_text(tr("No se pudo leer la carpeta: {error}", error=error))
        else:
            self.folder_label.set_text(tr("Ninguna carpeta seleccionada"))
        self.fill_flow("library", self.library_flow, entries)

    def filter_library_child(self, child, _data=None):
        query = self.library_search.get_text().strip().casefold()
        if not query:
            return True
        path = child.get_child().video_path
        return query in Path(path).name.casefold()

    def workshop_files_signature(self, videos):
        signature = []
        for _title, video in videos:
            try:
                stat = video.stat()
            except OSError:
                continue
            signature.append((str(video), _title, stat.st_mtime_ns, stat.st_size))
        return tuple(sorted(signature))

    def poll_workshop_downloads(self):
        if self.main_stack.get_visible_child() is self.workshop_page:
            self.refresh_wallpaper_engine_state()
            videos = workshop.workshop_videos()
            if self.workshop_files_signature(videos) != self.workshop_signature:
                self.reload_workshop(videos)
        return True

    def reload_workshop(self, videos=None):
        videos = workshop.workshop_videos() if videos is None else videos
        self.workshop_signature = self.workshop_files_signature(videos)
        entries = [(video, title, f"{title}\n{video}") for title, video in videos]
        if entries and self.preferences.data["workshop_favorites_only"]:
            favorites = set(self.preferences.data["favorites"])
            entries = [entry for entry in entries if str(entry[0]) in favorites]
        installed = self.refresh_wallpaper_engine_state()
        if entries:
            self.workshop_label.set_text(
                tr("{count} wallpapers de video de Wallpaper Engine", count=len(entries))
            )
        elif not installed:
            self.workshop_label.set_text(
                tr("Instala Wallpaper Engine en Steam para descargar sus wallpapers.")
            )
        else:
            self.workshop_label.set_text(
                tr(
                    "Todavía no hay wallpapers suscritos. Explora la Workshop, inicia sesión "
                    "con QR y pulsa Suscribirse."
                )
            )
        self.fill_flow("workshop", self.workshop_flow, entries)
        self.update_delete_button()

    def fill_flow(self, key, flow, entries):
        for child in flow.get_children():
            flow.remove(child)
        self.generations[key] += 1
        items = []
        for video, text, tooltip in entries:
            card = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=4)
            card.set_size_request(144, 144)
            card.set_border_width(4)
            card.get_style_context().add_class("wallpaper-card")
            if key == "workshop":
                image = self.create_preview_area(THUMB_WIDTH, THUMB_HEIGHT)
            else:
                image = self.Gtk.Image.new_from_icon_name(
                    "video-x-generic", self.Gtk.IconSize.DIALOG
                )
                image.set_size_request(THUMB_WIDTH, THUMB_HEIGHT)
            card.pack_start(image, False, False, 0)
            label = self.Gtk.Label(label=text)
            label.set_max_width_chars(10)
            label.set_ellipsize(self.Pango.EllipsizeMode.END)
            line = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=4)
            line.pack_start(label, True, True, 0)
            star = self.Gtk.Button(
                label="★" if str(video) in self.preferences.data["favorites"] else "☆"
            )
            star.set_relief(self.Gtk.ReliefStyle.NONE)
            star.set_focus_on_click(False)
            star.set_size_request(24, 24)
            star.set_tooltip_text(tr("Favorito"))
            star.connect("clicked", self.on_star_clicked, str(video), key)
            line.pack_start(star, False, False, 0)
            card.pack_start(line, False, False, 0)
            card.set_tooltip_text(tooltip)
            card.video_path = video
            flow.add(card)
            if video == self.video:
                flow.select_child(card.get_parent())
            items.append((video, image))
        flow.show_all()
        threading.Thread(
            target=self.generate_thumbnails,
            args=(
                items,
                key,
                self.generations[key],
                self.preferences.data["preview_cache"],
            ),
            daemon=True,
        ).start()
        self.update_navigation_buttons()

    def on_star_clicked(self, button, video, key):
        favorites = self.preferences.data["favorites"]
        if video in favorites:
            favorites.remove(video)
        else:
            favorites.append(video)
        self.preferences.save()
        if self.preferences.data[
            "favorites_only" if key == "library" else "workshop_favorites_only"
        ]:
            self.GLib.idle_add(
                self.reload_library_once if key == "library" else self.reload_workshop_once
            )
        else:
            button.set_label("★" if video in favorites else "☆")

    def reload_library_once(self):
        self.reload_library()
        return False

    def reload_workshop_once(self):
        self.reload_workshop()
        return False

    def on_favorites_filter_toggled(self, button):
        if button is self.favorites_toggle:
            self.preferences.data["favorites_only"] = button.get_active()
            self.preferences.save()
            self.reload_library()
        else:
            self.preferences.data["workshop_favorites_only"] = button.get_active()
            self.preferences.save()
            self.reload_workshop()

    def thumbnail_path(self, video):
        stat = video.stat()
        key = hashlib.sha1(f"{video}:{stat.st_mtime_ns}:{stat.st_size}".encode()).hexdigest()
        return THUMB_CACHE / f"{key}.jpg"

    def thumbnail_paths(self, video):
        first = self.thumbnail_path(video)
        return [first] + [
            first.with_name(f"{first.stem}-{index}{first.suffix}")
            for index in range(1, THUMBNAIL_FRAME_COUNT)
        ]

    def generate_thumbnails(self, items, key, generation, cache_enabled):
        if cache_enabled:
            THUMB_CACHE.mkdir(parents=True, exist_ok=True)
        for video, image in items:
            if generation != self.generations[key]:
                return
            try:
                targets = self.thumbnail_paths(video)
                if cache_enabled and all(path.exists() for path in targets):
                    frame_data = [path.read_bytes() for path in targets]
                    self.GLib.idle_add(
                        self.set_thumbnail_frames, image, frame_data, key, generation
                    )
                    continue
                with tempfile.TemporaryDirectory() as tmp:
                    subprocess.run(
                        [
                            self.controller.mpv,
                            "--no-config",
                            "--no-audio",
                            "--vo=image",
                            "--vo-image-format=jpg",
                            f"--vo-image-outdir={tmp}",
                            "--frames=8",
                            "--start=10%",
                            "--vf=fps=4,scale=480:-2",
                            str(video),
                        ],
                        capture_output=True,
                        timeout=30,
                    )
                    frames = sorted(Path(tmp).glob("*.jpg"))
                    if not frames:
                        continue
                    frames = frames[:THUMBNAIL_FRAME_COUNT]
                    if cache_enabled:
                        for frame, target in zip(frames, targets):
                            shutil.copyfile(frame, target)
                    frame_data = [frame.read_bytes() for frame in frames]
                    self.GLib.idle_add(
                        self.set_thumbnail_frames,
                        image,
                        frame_data,
                        key,
                        generation,
                    )
            except (OSError, subprocess.SubprocessError):
                continue

    def set_thumbnail_frames(self, image, frame_data, key, generation):
        if generation != self.generations[key]:
            return False
        if isinstance(image, self.Gtk.Image):
            frame_data = frame_data[:1]
        try:
            pixbufs = []
            for data in frame_data:
                stream = self.Gio.MemoryInputStream.new_from_bytes(
                    self.GLib.Bytes.new(data)
                )
                pixbufs.append(
                    self.GdkPixbuf.Pixbuf.new_from_stream_at_scale(
                        stream, THUMB_WIDTH, THUMB_HEIGHT, True, None
                    )
                )
        except self.GLib.Error:
            return False
        if isinstance(image, self.Gtk.Image):
            image.set_from_pixbuf(pixbufs[0])
        elif len(pixbufs) > 1:
            width, height = pixbufs[0].get_width(), pixbufs[0].get_height()
            animation = self.GdkPixbuf.PixbufSimpleAnim.new(width, height, 4.0)
            for pixbuf in pixbufs:
                if pixbuf.get_width() != width or pixbuf.get_height() != height:
                    pixbuf = pixbuf.scale_simple(
                        width, height, self.GdkPixbuf.InterpType.BILINEAR
                    )
                animation.add_frame(pixbuf)
            animation.set_loop(True)
            self.set_preview_animation(image, animation)
        else:
            self.stop_preview_area(image)
            image.preview_pixbuf = pixbufs[0]
            image.preview_animation = None
            image.preview_iter = None
            image.queue_draw()
        self.schedule_preview_cache_status()
        return False

    def on_library_selected(self, flow, child=None):
        if child is None:
            selected = flow.get_selected_children()
            child = selected[0] if selected else None
        if child is None:
            return
        if self.pick_desktop is not None:
            video = child.get_child().video_path
            flow.unselect_all()
            desktop, self.pick_desktop = self.pick_desktop, None
            self.GLib.idle_add(self.finish_pick, video, desktop)
            return
        for other in (self.library_flow, getattr(self, "workshop_flow", None)):
            if other is not None and other is not flow:
                other.unselect_all()
        self.active_flow = flow
        self.video = child.get_child().video_path
        self.update_selected_video()
        self.update_delete_button()
        self.update_navigation_buttons()

    def update_navigation_buttons(self):
        if not hasattr(self, "previous_button"):
            return
        available = bool(
            self.active_flow is not None
            and any(
                child.get_child_visible()
                for child in self.active_flow.get_children()
            )
        )
        self.previous_button.set_sensitive(available)
        self.next_button.set_sensitive(available)

    def navigate_wallpapers(self, _button, direction):
        flow = self.active_flow
        children = (
            [child for child in flow.get_children() if child.get_child_visible()]
            if flow is not None
            else []
        )
        if not children:
            return
        selected = flow.get_selected_children()
        current_index = None
        if selected:
            selected_video = selected[0].get_child().video_path
            current_index = next(
                (
                    index
                    for index, child in enumerate(children)
                    if child.get_child().video_path == selected_video
                ),
                None,
            )
        if current_index is None and self.video is not None:
            current_index = next(
                (
                    index
                    for index, child in enumerate(children)
                    if child.get_child().video_path == self.video
                ),
                None,
            )
        if current_index is None:
            current_index = -1 if direction > 0 else 0
        target = children[(current_index + direction) % len(children)]
        flow.select_child(target)
        self.active_flow = flow
        self.video = target.get_child().video_path
        self.update_selected_video()
        self.apply_wallpaper()

    def update_delete_button(self):
        if not hasattr(self, "workshop_delete_button"):
            return
        selected = self.workshop_flow.get_selected_children()
        self.workshop_delete_button.set_sensitive(
            bool(selected)
            and workshop.downloaded_folder(selected[0].get_child().video_path) is not None
        )

    def on_delete_workshop_item(self, *_args):
        selected = self.workshop_flow.get_selected_children()
        if not selected:
            return
        card = selected[0].get_child()
        video = card.video_path
        in_use = {str(self.controller.active_video)} | set(
            self.preferences.data["monitor_videos"].values()
        )
        if self.controller.running and str(video) in in_use:
            self.workshop_label.set_text(
                tr("Ese wallpaper está en uso. Detén el fondo o cambia de video antes.")
            )
            return
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.OK_CANCEL,
            text=tr("¿Eliminar este wallpaper?"),
        )
        dialog.format_secondary_text(
            tr("Se borrará de tu equipo: {name}", name=video.parent.name)
            + "\n"
            + tr("Si sigues suscrito en Steam, podría volver a descargarlo.")
        )
        accepted = dialog.run() == self.Gtk.ResponseType.OK
        dialog.destroy()
        if not accepted:
            return
        try:
            workshop.delete_downloaded(video)
        except (OSError, ValueError) as error:
            self.workshop_label.set_text(tr("No se pudo eliminar: {error}", error=error))
            return
        if self.video == video:
            self.video = None
            self.update_selected_video()
        self.reload_workshop()

    def update_selected_video(self):
        if hasattr(self, "generations"):
            self.generations["selection"] += 1
        if self.video is None:
            self.file_label.set_text(tr("Ningún video seleccionado"))
            self.file_label.set_tooltip_text(tr("Selecciona un archivo de video"))
            if hasattr(self, "selected_preview"):
                self.stop_preview_area(self.selected_preview)
                self.selected_preview.preview_pixbuf = None
                self.selected_preview.preview_animation = None
                self.selected_preview.preview_iter = None
                self.selected_preview.queue_draw()
            return
        self.file_label.set_text(self.video.name)
        self.file_label.set_tooltip_text(str(self.video))
        if not hasattr(self, "generations") or not self.video.is_file():
            return
        generation = self.generations["selection"]
        threading.Thread(
            target=self.generate_thumbnails,
            args=(
                [(self.video, self.selected_preview)],
                "selection",
                generation,
                self.preferences.data["preview_cache"],
            ),
            daemon=True,
        ).start()

    def pick_video_file(self, title, current=None):
        dialog = self.Gtk.FileChooserDialog(
            title=title,
            parent=self.window,
            action=self.Gtk.FileChooserAction.OPEN,
        )
        dialog.add_buttons(
            self.Gtk.STOCK_CANCEL,
            self.Gtk.ResponseType.CANCEL,
            self.Gtk.STOCK_OPEN,
            self.Gtk.ResponseType.ACCEPT,
        )
        video_filter = self.Gtk.FileFilter()
        video_filter.set_name(tr("Archivos de video"))
        video_filter.add_mime_type("video/*")
        for pattern in (
            "*.mp4",
            "*.mkv",
            "*.webm",
            "*.mov",
            "*.avi",
            "*.m4v",
            "*.ogv",
            "*.wmv",
            "*.flv",
            "*.mpg",
            "*.mpeg",
        ):
            video_filter.add_pattern(pattern)
        dialog.add_filter(video_filter)
        dialog.set_filter(video_filter)
        all_filter = self.Gtk.FileFilter()
        all_filter.set_name(tr("Todos los archivos"))
        all_filter.add_pattern("*")
        dialog.add_filter(all_filter)
        if current is not None:
            dialog.set_filename(str(current))
        chosen = None
        if dialog.run() == self.Gtk.ResponseType.ACCEPT:
            chosen = Path(dialog.get_filename())
        dialog.destroy()
        return chosen

    def choose_video(self, *_args):
        chosen = self.pick_video_file(tr("Seleccionar video"), self.video)
        if chosen is not None:
            self.video = chosen
            self.update_selected_video()
            self.status.set_text("")

    def choose_monitor_video(self, _button, name):
        videos = self.preferences.data["monitor_videos"]
        current = videos.get(name)
        chosen = self.pick_video_file(
            tr("Video para {name}", name=name), Path(current) if current else self.video
        )
        if chosen is None:
            return
        videos[name] = str(chosen)
        self.after_monitor_video_change(f"{name}: {chosen.name}")

    def clear_monitor_video(self, _button, name):
        if self.preferences.data["monitor_videos"].pop(name, None) is None:
            return
        self.after_monitor_video_change(tr("{name}: usa el video general.", name=name))

    def after_monitor_video_change(self, message):
        self.preferences.save()
        self.status.set_text(message)
        self.GLib.idle_add(self.reload_monitors)
        if self.controller.running:
            self.GLib.idle_add(self.controller.restart)

    def desktop_video(self, desktop):
        if desktop is None or not self.preferences.data["per_desktop"]:
            return None
        path = self.preferences.data["desktop_videos"].get(str(desktop))
        return Path(path) if path and Path(path).is_file() else None

    def on_desktop_changed(self, desktop):
        video = self.desktop_video(desktop)
        if video is None or str(video) == str(self.controller.active_video):
            return
        self.GLib.idle_add(self.show_desktop_video, video, desktop)

    def show_desktop_video(self, video, desktop):
        if not self.controller.running or self.controller.current_desktop_index != desktop:
            return False
        try:
            self.controller.start(
                video,
                self.fit_combo.get_active_id(),
                self.audio_switch.get_active(),
                self.icon_size,
                self.preferences,
            )
        except (OSError, RuntimeError) as error:
            self.show_error(str(error))
            return False
        self.video = video
        self.update_selected_video()
        self.status.set_text(tr("Fondo activo: {name}", name=video.name))
        return False

    def on_per_desktop_changed(self, switch, _param):
        enabled = switch.get_active()
        data = self.preferences.data
        data["per_desktop"] = enabled
        self.controller.watch_desktops = enabled
        if enabled:
            desktop = self.controller.current_desktop()
            self.controller.current_desktop_index = desktop
            active = self.controller.active_video
            if desktop is not None and active is not None:
                data["desktop_videos"].setdefault(str(desktop), str(active))
        self.preferences.save()
        self.refresh_desktop_summary()

    def clear_desktop_videos(self, *_args):
        self.preferences.data["desktop_videos"].clear()
        self.preferences.save()
        self.refresh_desktop_summary()

    def refresh_desktop_summary(self):
        for child in self.desktop_rows.get_children():
            self.desktop_rows.remove(child)
        assigned = self.preferences.data["desktop_videos"]
        names = self.controller.desktop_names() or [""]
        for index, name in enumerate(names):
            line = self.Gtk.Box(spacing=8)
            title = tr("Escritorio {number}", number=index + 1)
            if name and name != str(index + 1):
                title = f"{title} ({name})"
            label = self.Gtk.Label(label=title, xalign=0)
            label.set_hexpand(True)
            line.pack_start(label, True, True, 0)
            path = assigned.get(str(index))
            current = self.Gtk.Label(
                label=Path(path).stem if path else tr("Sin asignar"), xalign=1
            )
            current.set_ellipsize(self.Pango.EllipsizeMode.END)
            current.set_max_width_chars(28)
            current.get_style_context().add_class("dim-label")
            line.pack_start(current, False, False, 0)
            button = self.Gtk.Button(label=tr("Elegir"))
            button.connect("clicked", self.on_pick_desktop, index)
            line.pack_start(button, False, False, 0)
            self.desktop_rows.pack_start(line, False, False, 0)
        self.desktop_rows.show_all()
        self.desktop_clear_button.set_sensitive(bool(assigned))

    def on_pick_desktop(self, button, desktop):
        menu = self.Gtk.Menu()
        for title, page in (
            (tr("Biblioteca"), self.library_page),
            (tr("Workshop"), self.workshop_page),
        ):
            item = self.Gtk.MenuItem(label=title)
            item.connect("activate", self.begin_pick, desktop, page)
            menu.append(item)
        menu.show_all()
        menu.popup_at_widget(button, self.Gdk.Gravity.SOUTH_WEST, self.Gdk.Gravity.NORTH_WEST, None)

    def begin_pick(self, _item, desktop, page):
        self.pick_desktop = desktop
        self.main_stack.set_visible_child(page)
        self.status.set_text(
            tr("Elige el wallpaper para el escritorio {number}.", number=desktop + 1)
        )

    def finish_pick(self, video, desktop):
        data = self.preferences.data
        data["desktop_videos"][str(desktop)] = str(video)
        self.preferences.save()
        if not self.per_desktop_switch.get_active():
            self.per_desktop_switch.set_active(True)
        self.refresh_desktop_summary()
        self.main_stack.set_visible_child(self.settings_page)
        self.status.set_text(
            tr("Escritorio {number}: {name}", number=desktop + 1, name=video.stem)
        )
        if self.controller.running and self.controller.current_desktop() == desktop:
            self.controller.current_desktop_index = desktop
            self.show_desktop_video(video, desktop)
        return False

    def apply_wallpaper(self, *_args, quiet=False):
        if quiet:
            assigned = self.desktop_video(self.controller.current_desktop())
            if assigned is not None:
                self.video = assigned
                self.update_selected_video()
        if self.video is None:
            self.status.set_text(tr("Primero elige un video."))
            return
        self.quiet_start = quiet
        try:
            self.controller.start(
                self.video,
                self.fit_combo.get_active_id(),
                self.audio_switch.get_active(),
                self.icon_size,
                self.preferences,
            )
        except (OSError, RuntimeError) as error:
            if quiet:
                self.status.set_text(str(error))
            else:
                self.show_error(str(error))
            return
        finally:
            self.quiet_start = False
        data = self.preferences.data
        data["last_video"] = str(self.video)
        data["last_fit"] = self.fit_combo.get_active_id()
        data["last_audio"] = self.audio_switch.get_active()
        desktop = self.controller.current_desktop()
        self.controller.current_desktop_index = desktop
        if data["per_desktop"] and not quiet and desktop is not None:
            data["desktop_videos"][str(desktop)] = str(self.video)
            self.refresh_desktop_summary()
        self.preferences.save()
        self.status.set_text(tr("Fondo activo: {name}", name=self.video.name))
        self.update_running_state()

    def stop_wallpaper(self, *_args):
        self.controller.stop()
        self.status.set_text(tr("Fondo detenido."))
        self.update_running_state()

    def on_stopped(self):
        self.status.set_text(tr("Fondo detenido."))
        self.update_running_state()
        if (
            not self.quiet_start
            and not self.window.get_visible()
            and self.Gtk.main_level() > 0
        ):
            self.Gtk.main_quit()

    def show_error(self, message):
        self.status.set_text(message)
        self.update_running_state()
        if not self.window.get_visible():
            self.present()

    def toggle_fullscreen(self, *_args):
        xwindow = self.window.get_window()
        if xwindow is not None and xwindow.get_state() & self.Gdk.WindowState.FULLSCREEN:
            self.window.unfullscreen()
        else:
            self.window.fullscreen()

    def on_window_key_press(self, _window, event):
        if event.keyval == self.Gdk.KEY_F11:
            self.toggle_fullscreen()
            return True
        xwindow = self.window.get_window()
        if (
            event.keyval == self.Gdk.KEY_Escape
            and xwindow is not None
            and xwindow.get_state() & self.Gdk.WindowState.FULLSCREEN
        ):
            self.window.unfullscreen()
            return True
        return False

    def running_window_classes(self):
        result = subprocess.run(["wmctrl", "-lx"], capture_output=True, text=True)
        classes = set()
        for line in result.stdout.splitlines():
            parts = line.split(None, 4)
            if len(parts) >= 3 and "." in parts[2]:
                classes.add(parts[2].split(".", 1)[1])
        for own_class in ("Live Wallpaper", "Xalive Wallpaper", "xalive.py", "Xalive-layer", "xalive-layer"):
            classes.discard(own_class)
        return sorted(classes, key=str.casefold)

    def reload_exceptions(self):
        for row in self.exceptions_list.get_children():
            self.exceptions_list.remove(row)
        for name in self.preferences.data["pause_exceptions"]:
            row = self.Gtk.ListBoxRow()
            label = self.Gtk.Label(label=name)
            label.set_xalign(0)
            label.set_margin_start(6)
            row.add(label)
            row.exception_name = name
            self.exceptions_list.add(row)
        self.exceptions_list.show_all()
        self.exception_combo.remove_all()
        for name in self.running_window_classes():
            self.exception_combo.append_text(name)

    def add_exception(self, *_args):
        name = self.exception_combo.get_child().get_text().strip()
        names = self.preferences.data["pause_exceptions"]
        if name and name.casefold() not in {item.casefold() for item in names}:
            names.append(name)
            self.preferences.save()
            self.reload_exceptions()
        self.exception_combo.get_child().set_text("")

    def remove_exception(self, *_args):
        row = self.exceptions_list.get_selected_row()
        if row is not None:
            self.preferences.data["pause_exceptions"].remove(row.exception_name)
            self.preferences.save()
            self.reload_exceptions()

    def reload_monitors(self):
        Gtk = self.Gtk
        for child in self.monitors_grid.get_children():
            self.monitors_grid.remove(child)
        saved = self.preferences.data["monitor_modes"]
        outputs = [
            output for output in query_outputs() if output["geometry"] is not None
        ]
        videos = self.preferences.data["monitor_videos"]
        for number, output in enumerate(outputs):
            row = number * 2
            name = output["name"]
            current = (output["mode"] or "?").replace("x", "×", 1)
            label = Gtk.Label(label=f"{name}  (ahora {current})", xalign=0)
            label.set_hexpand(True)
            self.monitors_grid.attach(label, 0, row, 1, 1)
            combo = Gtk.ComboBoxText()
            combo.append("auto", tr("Automática (se adapta sola)"))
            for mode in sorted(
                output["modes"],
                key=lambda m: tuple(int(v) for v in re.findall(r"\d+", m)[:2]),
                reverse=True,
            ):
                text = mode.replace("x", "×", 1)
                if mode == output["preferred"]:
                    text += " (recomendada)"
                combo.append(mode, text)
            wanted = saved.get(name)
            combo.set_active_id(wanted if wanted in output["modes"] else "auto")
            combo.connect("changed", self.on_monitor_mode_changed, name, output["mode"])
            self.monitors_grid.attach(combo, 1, row, 1, 1)

            custom = videos.get(name)
            video_label = Gtk.Label(
                label=f"Video: {Path(custom).name}" if custom else "Video: el general",
                xalign=0,
            )
            video_label.set_ellipsize(self.Pango.EllipsizeMode.MIDDLE)
            if custom:
                video_label.set_tooltip_text(custom)
            self.monitors_grid.attach(video_label, 0, row + 1, 1, 1)
            buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            buttons.set_halign(Gtk.Align.END)
            choose = Gtk.Button(label=tr("Elegir video…"))
            choose.connect("clicked", self.choose_monitor_video, name)
            buttons.pack_start(choose, False, False, 0)
            if custom:
                clear = Gtk.Button(label=tr("Usar el general"))
                clear.connect("clicked", self.clear_monitor_video, name)
                buttons.pack_start(clear, False, False, 0)
            self.monitors_grid.attach(buttons, 1, row + 1, 1, 1)
        note = Gtk.Label(
            label=tr("Cada monitor puede tener su propio video; sin elegir uno usa el "
            "general. Los monitores en espejo comparten un solo video. El fondo se "
            "adapta solo a la resolución, y una resolución menor reduce la carga "
            "de la GPU."),
            xalign=0,
        )
        note.set_line_wrap(True)
        self.monitors_grid.attach(note, 0, len(outputs) * 2, 2, 1)
        self.monitors_grid.show_all()

    def on_monitor_mode_changed(self, combo, name, previous_mode):
        choice = combo.get_active_id()
        saved = self.preferences.data["monitor_modes"]
        if choice is None:
            return
        if choice == "auto":
            saved.pop(name, None)
            self.preferences.save()
            self.status.set_text(tr("{name}: resolución automática.", name=name))
            return
        if choice != previous_mode:
            ok, message = set_output_mode(name, choice)
            if not ok:
                self.status.set_text(tr("No se pudo cambiar {name} a {choice}: {message}", name=name, choice=choice, message=message))
                self.GLib.idle_add(self.reload_monitors)
                return
            if not self.confirm_mode(name, choice):
                if previous_mode:
                    set_output_mode(name, previous_mode)
                self.status.set_text(tr("{name}: se revirtió a {mode}.", name=name, mode=previous_mode))
                self.GLib.idle_add(self.reload_monitors)
                return
        saved[name] = choice
        self.preferences.save()
        self.status.set_text(f"{name}: {choice.replace('x', '×')}.")
        self.GLib.idle_add(self.reload_monitors)

    def confirm_mode(self, name, mode, seconds=10):
        Gtk = self.Gtk
        dialog = Gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=Gtk.MessageType.QUESTION,
            buttons=Gtk.ButtonsType.NONE,
            text=tr("¿Mantener {mode} en {name}?", mode=mode.replace("x", "×"), name=name),
        )
        dialog.add_button(tr("Revertir"), Gtk.ResponseType.CANCEL)
        dialog.add_button(tr("Mantener"), Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        state = {"left": seconds, "timer": None}

        def tick():
            state["left"] -= 1
            if state["left"] <= 0:
                state["timer"] = None
                dialog.response(Gtk.ResponseType.CANCEL)
                return False
            dialog.format_secondary_text(
                tr("Si no confirmas, se revertirá en {seconds} s.", seconds=state["left"])
            )
            return True

        dialog.format_secondary_text(tr("Si no confirmas, se revertirá en {seconds} s.", seconds=seconds))
        state["timer"] = self.GLib.timeout_add_seconds(1, tick)
        response = dialog.run()
        if state["timer"] is not None:
            self.GLib.source_remove(state["timer"])
        dialog.destroy()
        return response == Gtk.ResponseType.OK

    def on_transition_changed(self, switch, _param):
        self.preferences.data["transition"] = switch.get_active()
        self.preferences.save()

    def on_volume_changed(self, scale):
        volume = int(scale.get_value())
        self.preferences.data["volume"] = volume
        self.preferences.save()
        self.controller.set_volume(volume)

    def on_fps_changed(self, combo):
        limit = int(combo.get_active_id() or 0)
        if limit == self.preferences.data["fps_limit"]:
            return
        self.preferences.data["fps_limit"] = limit
        self.preferences.save()
        # mpv only takes the filter at launch, so a running wallpaper is restarted.
        active = self.controller.active_video
        if self.controller.running and active is not None:
            try:
                self.controller.start(
                    Path(active),
                    self.fit_combo.get_active_id(),
                    self.audio_switch.get_active(),
                    self.icon_size,
                    self.preferences,
                )
            except (OSError, RuntimeError) as error:
                self.show_error(str(error))
                return
            self.status.set_text(tr("Fondo activo: {name}", name=Path(active).name))
            self.update_running_state()

    def on_pause_switch_changed(self, switch, _param):
        enabled = switch.get_active()
        self.preferences.data["pause_on_activity"] = enabled
        self.preferences.save()
        self.controller.set_pause_on_activity(enabled)

    def on_icons_switch_changed(self, switch, _param):
        enabled = switch.get_active()
        self.preferences.data["show_icons"] = enabled
        self.preferences.save()
        self.icon_size_box.set_sensitive(enabled)
        if self.controller.running:
            self.controller.restart()

    def on_language_changed(self, combo):
        self.preferences.data["language"] = combo.get_active_id()
        self.preferences.save()
        self.status.set_text(tr("El idioma cambia al reiniciar Xalive Wallpaper."))

    def format_cache_size(self, size):
        if size == 0:
            return tr("0 KB")
        if size < 1024:
            return tr("<1 KB")
        if size < 1024 * 1024:
            return tr("{size} KB", size=size // 1024)
        return tr("{size} MB", size=f"{size / (1024 * 1024):.1f}")

    def refresh_preview_cache_status(self):
        try:
            size = preview_cache_size(extra_dirs=(THUMB_CACHE,))
        except OSError as error:
            self.preview_cache_status.set_text(
                tr("No se pudo leer el tamaño de la caché: {error}", error=error)
            )
            return
        state = (
            tr("activada")
            if self.preferences.data["preview_cache"]
            else tr("desactivada")
        )
        self.preview_cache_status.set_text(
            tr("{size} · {state}", size=self.format_cache_size(size), state=state)
        )

    def schedule_preview_cache_status(self):
        if self.preview_cache_status_source is None:
            self.preview_cache_status_source = self.GLib.timeout_add(
                300, self.refresh_preview_cache_status_deferred
            )

    def refresh_preview_cache_status_deferred(self):
        self.preview_cache_status_source = None
        self.refresh_preview_cache_status()
        return False

    def on_preview_cache_changed(self, switch, _param):
        self.preferences.data["preview_cache"] = switch.get_active()
        self.preferences.save()
        self.refresh_preview_cache_status()

    def on_clear_preview_cache_clicked(self, *_args):
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            modal=True,
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.OK_CANCEL,
            text=tr("¿Borrar la caché de vistas previas?"),
        )
        dialog.format_secondary_text(
            tr("Se borrarán las miniaturas guardadas, pero no los videos descargados.")
        )
        accepted = dialog.run() == self.Gtk.ResponseType.OK
        dialog.destroy()
        if not accepted:
            return
        try:
            clear_preview_cache(extra_dirs=(THUMB_CACHE,))
        except OSError as error:
            self.preview_cache_status.set_text(
                tr("No se pudo borrar la caché: {error}", error=error)
            )
            return
        self.refresh_preview_cache_status()

    def on_restore_switch_changed(self, switch, _param):
        self.preferences.data["restore_last"] = switch.get_active()
        self.preferences.save()

    def on_autostart_switch_changed(self, switch, _param):
        try:
            set_autostart(switch.get_active())
        except OSError as error:
            self.status.set_text(tr("No se pudo cambiar el inicio automático: {error}", error=error))
            switch.handler_block_by_func(self.on_autostart_switch_changed)
            switch.set_active(autostart_enabled())
            switch.handler_unblock_by_func(self.on_autostart_switch_changed)

    def on_icon_size_changed(self, scale):
        self.icon_size = round(scale.get_value() / 8) * 8
        self.icon_size = max(ICON_SIZE_MIN, min(self.icon_size, ICON_SIZE_MAX))
        self.preferences.data["icon_size"] = self.icon_size
        self.preferences.save()
        self.controller.set_icon_size(self.icon_size)

    def build_tray(self):
        """Optional status-area icon; silently skipped when AppIndicator is not installed."""
        self.tray_items = {}
        try:
            import gi

            try:
                gi.require_version("AyatanaAppIndicator3", "0.1")
                from gi.repository import AyatanaAppIndicator3 as AppIndicator
            except (ImportError, ValueError):
                gi.require_version("AppIndicator3", "0.1")
                from gi.repository import AppIndicator3 as AppIndicator
        except (ImportError, ValueError):
            return
        Gtk = self.Gtk
        indicator = AppIndicator.Indicator.new(
            "xalive", "video-display", AppIndicator.IndicatorCategory.APPLICATION_STATUS
        )
        indicator.set_status(AppIndicator.IndicatorStatus.ACTIVE)
        indicator.set_title("Xalive")
        menu = Gtk.Menu()
        entries = (
            ("open", tr("Abrir Xalive"), self.present),
            ("pause", tr("Pausar"), self.toggle_manual_pause),
            ("stop", tr("Detener fondo"), self.stop_wallpaper),
            ("quit", tr("Salir"), self.quit_app),
        )
        for name, label, handler in entries:
            if name == "quit":
                menu.append(Gtk.SeparatorMenuItem())
            item = Gtk.MenuItem(label=label)
            item.connect("activate", handler)
            menu.append(item)
            self.tray_items[name] = item
        menu.show_all()
        indicator.set_menu(menu)
        self.indicator = indicator
        self.update_running_state()

    def toggle_manual_pause(self, *_args):
        if self.controller.running:
            self.controller.set_manual_pause(not self.controller.manual_paused)
            self.update_running_state()

    def quit_app(self, *_args):
        if self.Gtk.main_level() > 0:
            self.Gtk.main_quit()

    def update_running_state(self):
        running = self.controller.running
        if getattr(self, "tray_items", None):
            self.tray_items["pause"].set_label(
                tr("Reanudar") if self.controller.manual_paused else tr("Pausar")
            )
            for name in ("pause", "stop"):
                self.tray_items[name].set_sensitive(running)
        self.stop_button.set_sensitive(running)
        self.apply_button.set_tooltip_text(
            tr("Cambiar fondo") if running else tr("Aplicar fondo")
        )

    def on_close(self, *_args):
        # With an active wallpaper the program keeps running in the background.
        if self.controller.running:
            self.window.hide()
            return True
        if self.Gtk.main_level() > 0:
            self.Gtk.main_quit()
        return True

    def present(self):
        self.window.show_all()
        self.window.present()


def load_gtk():
    try:
        import gi

        gi.require_version("Gdk", "3.0")
        gi.require_version("Gio", "2.0")
        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkX11", "3.0")
        gi.require_version("Pango", "1.0")
        from gi.repository import Gdk, GdkPixbuf, GdkX11, Gio, GLib, Gtk, Pango
    except (ImportError, ValueError) as error:
        print(
            "GTK 3 with its Python GObject bindings is required "
            "(on Linux Mint: sudo apt install python3-gi gir1.2-gtk-3.0).",
            file=sys.stderr,
        )
        print(error, file=sys.stderr)
        return None
    return Gdk, GdkPixbuf, GdkX11, Gio, GLib, Gtk, Pango


def restore_last_wallpaper(app, GLib, attempts=40):
    # At session start xfdesktop or the compositor may not be ready yet, so retry for a while.
    state = {"left": attempts}

    def attempt():
        if app.controller.running:
            return False
        app.apply_wallpaper(quiet=True)
        if app.controller.running:
            return False
        state["left"] -= 1
        if state["left"] > 0:
            return True
        app.present()
        return False

    if attempt():
        GLib.timeout_add_seconds(1, attempt)


def main():
    args = parse_args()
    mpv = shutil.which(args.mpv)
    if mpv is None:
        print(f"Could not find mpv executable: {args.mpv}", file=sys.stderr)
        return 2

    gtk = load_gtk()
    if gtk is None:
        return 2
    Gdk, GdkPixbuf, GdkX11, Gio, GLib, Gtk, Pango = gtk

    initialized, _ = Gtk.init_check([])
    if not initialized:
        print("Could not connect to the graphical display.", file=sys.stderr)
        return 2

    display = Gdk.Display.get_default()
    if not isinstance(display, GdkX11.X11Display):
        print("This prototype currently requires an X11 session.", file=sys.stderr)
        return 2
    if display.get_n_monitors() < 1:
        print("No monitors were found on the current display.", file=sys.stderr)
        return 2

    gtk_app = Gtk.Application(application_id="io.github.xalive")
    try:
        gtk_app.register(None)
    except GLib.Error as error:
        print(f"Single-instance check unavailable: {error.message}", file=sys.stderr)
    else:
        if gtk_app.get_is_remote():
            if not args.background:
                gtk_app.activate()
            return 0

    controller = WallpaperController(
        Gtk,
        Gdk,
        GdkX11,
        Gio,
        GLib,
        GdkPixbuf,
        Pango,
        display,
        mpv,
    )
    preferences = WallpaperPreferences()
    apply_saved_modes(preferences)
    signal.signal(signal.SIGINT, lambda *_: Gtk.main_quit())
    signal.signal(signal.SIGTERM, lambda *_: Gtk.main_quit())
    signal.signal(signal.SIGHUP, lambda *_: Gtk.main_quit())

    if args.video is None:
        last = Path(preferences.data["last_video"]) if preferences.data["last_video"] else None
        restore = preferences.data["restore_last"] and last is not None and last.is_file()
        background = args.background and restore
        app = WallpaperApp(Gtk, Pango, controller, preferences, background=background)
        app.build_tray()
        if not background:
            app.window.present()
        gtk_app.connect("activate", lambda *_: app.present())
        if restore:
            restore_last_wallpaper(app, GLib)
    else:
        try:
            controller.start(
                args.video,
                args.fit,
                args.audio,
                preferences.data["icon_size"],
                preferences,
            )
        except (OSError, RuntimeError) as error:
            print(f"Could not start Xalive Wallpaper: {error}", file=sys.stderr)
            return 1

    try:
        Gtk.main()
    finally:
        controller.stop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
