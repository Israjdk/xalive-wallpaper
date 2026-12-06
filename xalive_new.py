#!/usr/bin/env python3
"""New entry point using modular structure."""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from ui.main_window import MainWindow


def parse_args():
    parser = argparse.ArgumentParser(
        description='Set a video as the live wallpaper on an X11 desktop.'
    )
    parser.add_argument(
        'video',
        type=Path,
        nargs='?',
        help='video file to play directly instead of opening the graphical interface',
    )
    parser.add_argument(
        '--fit',
        choices=('contain', 'cover'),
        default='cover',
        help='fit the video inside each monitor or fill it by cropping (default: cover)',
    )
    parser.add_argument(
        '--audio', action='store_true', help="enable the video's audio (muted by default)"
    )
    parser.add_argument('--mpv', default='mpv', help='mpv executable to use (default: mpv)')
    parser.add_argument(
        '--background',
        action='store_true',
        help='start without showing the window (used by session autostart)',
    )
    return parser.parse_args()


def main():
    args = parse_args()

    # Initialize GTK
    import gi

    gi.require_version('Gtk', '3.0')
    gi.require_version('Gdk', '3.0')
    gi.require_version('GdkX11', '3.0')
    gi.require_version('GdkPixbuf', '2.0')
    gi.require_version('Gio', '2.0')
    gi.require_version('GLib', '2.0')
    gi.require_version('Pango', '1.0')
    from gi.repository import Gdk, GdkPixbuf, GdkX11, Gio, GLib, Gtk, Pango

    initialized, _ = Gtk.init_check([])
    if not initialized:
        print('Could not connect to the graphical display.', file=sys.stderr)
        return 2

    display = Gdk.Display.get_default()
    if not isinstance(display, GdkX11.X11Display):
        print('This prototype currently requires an X11 session.', file=sys.stderr)
        return 2
    if display.get_n_monitors() < 1:
        print('No monitors found.', file=sys.stderr)
        return 2

    # CLI mode: direct video playback
    if args.video:
        from core.wallpaper import WallpaperController

        controller = WallpaperController(
            Gtk, Gdk, GdkX11, Gio, GLib, GdkPixbuf, Pango, display, args.mpv
        )
        try:
            controller.start(args.video, args.fit, args.audio, icon_size=48, preferences=None)
            Gtk.main()
        except Exception as e:
            print(f'Error: {e}', file=sys.stderr)
            return 1
        return 0

    # GUI mode
    try:
        app = MainWindow(
            Gtk,
            Gdk,
            GdkX11,
            Gio,
            GLib,
            GdkPixbuf,
            Pango,
            display,
            args.mpv,
            background=args.background,
        )
        Gtk.main()
    except Exception as e:
        print(f'Error: {e}', file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
