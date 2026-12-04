import sys
import unittest
import warnings
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import xalive  # noqa: E402


class PreviewAnimationTests(unittest.TestCase):
    @staticmethod
    def create_frame(GdkPixbuf):
        pixbuf = GdkPixbuf.Pixbuf.new(
            GdkPixbuf.Colorspace.RGB, False, 8, 2, 2
        )
        pixbuf.fill(0x33AAFFFF)
        _success, frame = pixbuf.save_to_bufferv("png", [], [])
        return frame

    def test_local_thumbnail_animation_supports_drawing_areas(self):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, Gio, GLib, Gtk

        frame = self.create_frame(GdkPixbuf)
        image = Gtk.DrawingArea()
        image.preview_pixbuf = None
        image.preview_animation = None
        image.preview_iter = None
        image.preview_animation_source = None
        app = object.__new__(xalive.WallpaperApp)
        app.GdkPixbuf = GdkPixbuf
        app.Gio = Gio
        app.GLib = GLib
        app.Gtk = Gtk
        app.generations = {"workshop": 1}
        app.schedule_preview_cache_status = Mock()

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                self.assertFalse(
                    app.set_thumbnail_frames(
                        image, [frame, frame], "workshop", 1
                    )
                )
            self.assertIsNotNone(image.preview_animation)
            self.assertIsNotNone(image.preview_iter)
        finally:
            if image.preview_animation_source is not None:
                GLib.source_remove(image.preview_animation_source)
            image.destroy()

    def test_animation_advances_with_glib_timeval(self):
        from gi.repository import GLib

        iterator = Mock()
        area = Mock()
        area.preview_iter = iterator
        area.preview_animation_source = 1
        app = object.__new__(xalive.WallpaperApp)
        app.GLib = GLib
        app.schedule_preview_animation = Mock()

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            self.assertFalse(app.advance_preview_animation(area))

        current_time = iterator.advance.call_args.args[0]
        self.assertIsInstance(current_time, GLib.TimeVal)
        self.assertGreater(current_time.tv_sec, 0)
        area.queue_draw.assert_called_once()

    def test_subscribed_cards_use_animated_preview_areas(self):
        import gi

        gi.require_version("Gtk", "3.0")
        from gi.repository import Gtk, Pango

        app = object.__new__(xalive.WallpaperApp)
        app.Gtk = Gtk
        app.Pango = Pango
        app.generations = {"library": 0, "workshop": 0}
        app.preferences = SimpleNamespace(
            data={"favorites": [], "preview_cache": True}
        )
        app.video = None
        app.update_navigation_buttons = Mock()
        video = Path("/tmp/subscribed-preview-test.mp4")
        flow = Gtk.FlowBox()

        with patch.object(xalive.threading, "Thread"):
            app.fill_flow("workshop", flow, [(video, "Subscribed", "")])
            card = flow.get_children()[0].get_child()
            self.assertIsInstance(card.get_children()[0], Gtk.DrawingArea)

            app.fill_flow("library", flow, [(video, "Library", "")])
            card = flow.get_children()[0].get_child()
            self.assertIsInstance(card.get_children()[0], Gtk.Image)

        flow.destroy()

    def test_grid_thumbnail_uses_a_static_image(self):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, Gio, GLib, Gtk

        frame = self.create_frame(GdkPixbuf)
        image = Gtk.Image()
        app = object.__new__(xalive.WallpaperApp)
        app.GdkPixbuf = GdkPixbuf
        app.Gio = Gio
        app.GLib = GLib
        app.Gtk = Gtk
        app.generations = {"workshop": 1}
        app.schedule_preview_cache_status = Mock()

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", DeprecationWarning)
            app.set_thumbnail_frames(
                image, [frame, frame], "workshop", 1
            )

        self.assertEqual(image.get_storage_type(), Gtk.ImageType.PIXBUF)
        image.destroy()

    def test_unselected_steam_card_plays_animated_preview(self):
        import gi

        gi.require_version("Gtk", "3.0")
        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf, Gio, GLib, Gtk

        frame_data = self.create_frame(GdkPixbuf)
        frame_stream = Gio.MemoryInputStream.new_from_bytes(
            GLib.Bytes.new(frame_data)
        )
        frame = GdkPixbuf.Pixbuf.new_from_stream(frame_stream, None)
        animation = GdkPixbuf.PixbufSimpleAnim.new(
            frame.get_width(), frame.get_height(), 4.0
        )
        animation.add_frame(frame)
        animation.add_frame(frame)
        animation.set_loop(True)

        card_preview = Gtk.DrawingArea()
        card_preview.preview_pixbuf = None
        card_preview.preview_animation = None
        card_preview.preview_iter = None
        card_preview.preview_animation_source = None
        card_preview.workshop_item_id = "123"
        card_preview.preview_status_label = Mock()
        card_preview.preview_poster_pixbuf = None
        app = object.__new__(xalive.WallpaperApp)
        app.GLib = GLib
        app.steam_result_generation = 2
        app.steam_authenticated = True
        app.selected_steam_item = None
        app.schedule_preview_cache_status = Mock()

        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", DeprecationWarning)
                self.assertFalse(
                    app.set_steam_workshop_card_image(
                        card_preview, frame_data, frame, animation, 2
                    )
                )

            self.assertIsNotNone(card_preview.preview_iter)
        finally:
            if card_preview.preview_animation_source is not None:
                GLib.source_remove(card_preview.preview_animation_source)
            card_preview.destroy()


if __name__ == "__main__":
    unittest.main()
