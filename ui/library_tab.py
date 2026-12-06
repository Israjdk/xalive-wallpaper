"""Library tab for Xalive Wallpaper."""

import concurrent.futures
import threading
from pathlib import Path

from gi.repository import Gtk, Pango

from core.i18n import tr


class LibraryTab:
    """Library tab - local video library management."""

    def __init__(self, Gtk, Pango, GLib, GdkPixbuf, preferences, controller):
        self.Gtk = Gtk
        self.Pango = Pango
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.preferences = preferences
        self.controller = controller

        self.generations = {'library': 0}
        self.thumb_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)
        self.widget = self._build_widget()
        self.reload_library()

    @property
    def widget(self):
        return self.widget

    def _build_widget(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_border_width(6)
        box.get_style_context().add_class('library-page')

        # Folder selection row
        folder_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.folder_label = Gtk.Label()
        self.folder_label.set_xalign(0)
        self.folder_label.set_hexpand(True)
        self.folder_label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        folder_row.pack_start(self.folder_label, True, True, 0)

        folder_button = Gtk.Button(label=tr('Elegir carpeta\u2026'))
        folder_button.connect('clicked', self.choose_folder)
        folder_row.pack_start(folder_button, False, False, 0)

        self.favorites_toggle = Gtk.ToggleButton(label=tr('\u2605 Favoritos'))
        self.favorites_toggle.set_active(self.preferences.data['favorites_only'])
        self.favorites_toggle.connect('toggled', self.on_favorites_filter_toggled)
        folder_row.pack_start(self.favorites_toggle, False, False, 0)
        box.pack_start(folder_row, False, False, 0)

        # Search entry
        self.library_search = Gtk.SearchEntry()
        self.library_search.set_placeholder_text(tr('Buscar en la biblioteca\u2026'))
        self.library_search.connect(
            'search-changed', lambda *_: self.library_flow.invalidate_filter()
        )
        box.pack_start(self.library_search, False, False, 0)

        # Flow box for videos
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
        self.library_flow.connect('child-activated', self.on_library_selected)
        self.library_flow.connect('selected-children-changed', self.on_library_selected)
        self.library_flow.set_filter_func(self.filter_library_child)
        scroll.add(self.library_flow)
        box.pack_start(scroll, True, True, 0)

        self.widget = box
        return self.widget

    def connect_selection(self, callback):
        self.on_library_selected = callback

    def choose_folder(self, _button):
        dialog = self.Gtk.FileChooserDialog(
            title=tr('Elegir carpeta\u2026'),
            parent=None,
            action=self.Gtk.FileChooserAction.SELECT_FOLDER,
            buttons=(
                tr('Cancelar'),
                self.Gtk.ResponseType.CANCEL,
                tr('Elegir'),
                self.Gtk.ResponseType.OK,
            ),
        )
        dialog.set_current_folder(self.preferences.data['library_folder'] or str(Path.home()))
        response = dialog.run()
        if response == self.Gtk.ResponseType.OK:
            folder = Path(dialog.get_filename())
            self.preferences.data['library_folder'] = str(folder)
            self.preferences.save()
            self.folder_label.set_text(str(folder))
            self.reload_library()
        dialog.destroy()

    def on_favorites_filter_toggled(self, toggle):
        self.preferences.data['favorites_only'] = toggle.get_active()
        self.preferences.save()
        self.library_flow.invalidate_filter()

    def filter_library_child(self, child):
        card = child.get_child()
        video_path = Path(card.video_path)

        # Favorites filter
        if self.preferences.data['favorites_only']:
            if str(video_path) not in self.preferences.data['favorites']:
                return False

        # Search filter
        query = self.library_search.get_text().strip().lower()
        if query and query not in video_path.name.lower():
            return False

        return True

    def reload_library(self):
        self.generations['library'] += 1
        for child in self.library_flow.get_children():
            self.library_flow.remove(child)

        folder = self.preferences.data['library_folder']
        if not folder or not Path(folder).is_dir():
            self.folder_label.set_text(tr('Ninguna carpeta seleccionada'))
            return

        self.folder_label.set_text(folder)

        self.library_flow.invalidate_filter()
        self._load_library_async(folder)

    def _load_library_async(self, folder):
        def work():
            items = []
            for ext in (
                '.mp4',
                '.mkv',
                '.webm',
                '.mov',
                '.avi',
                '.m4v',
                '.ogv',
                '.wmv',
                '.mpg',
                '.mpeg',
            ):
                for video in Path(folder).rglob(f'*{ext}'):
                    items.append(video)
            items.sort(key=lambda p: p.name.casefold())
            self.GLib.idle_add(self._populate_library, items, self.generations['library'])

        threading.Thread(target=work, daemon=True).start()

    def _populate_library(self, items, generation):
        if generation != self.generations['library']:
            return False
        for video in items:
            self.library_flow.add(self.create_card(video))
        self.library_flow.show_all()
        return False

    def create_card(self, video_path):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class('wallpaper-card')
        card.set_border_width(3)
        card.video_path = str(video_path)

        # Thumbnail
        image = self.create_preview_area(112, 84)
        card.pack_start(image, False, False, 0)

        # Title
        title = Gtk.Label(label=video_path.stem)
        title.set_max_width_chars(22)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_tooltip_text(video_path.stem)
        card.pack_start(title, False, False, 0)

        # Favorite button
        fav_button = Gtk.ToggleButton()
        fav_image = self.Gtk.Image.new_from_icon_name(
            'emblem-favorite-symbolic'
            if str(video_path) in self.preferences.data['favorites']
            else 'non-starred-symbolic',
            self.Gtk.IconSize.BUTTON,
        )
        fav_button.set_image(fav_image)
        fav_button.set_active(str(video_path) in self.preferences.data['favorites'])
        fav_button.connect('toggled', self.on_favorite_toggled, str(video_path))
        card.pack_start(fav_button, False, False, 0)

        # Load thumbnail async
        self.load_thumbnail(image, video_path)

        return card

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
        area.connect('draw', self.draw_preview_area)
        area.connect('map', self.on_preview_area_map)
        area.connect('unmap', self.on_preview_area_unmap)
        area.connect('destroy', self.stop_preview_area)
        return area

    def draw_preview_area(self, area, context):
        allocation = area.get_allocation()
        context.set_source_rgb(0.06, 0.06, 0.07)
        context.paint()
        pixbuf = (
            area.preview_iter.get_pixbuf() if area.preview_iter is not None else area.preview_pixbuf
        )
        if pixbuf is None or allocation.width <= 0 or allocation.height <= 0:
            return False
        scale = min(allocation.width / pixbuf.get_width(), allocation.height / pixbuf.get_height())
        scaled_size = (
            max(1, round(pixbuf.get_width() * scale)),
            max(1, round(pixbuf.get_height() * scale)),
        )
        if area.preview_scaled_source is not pixbuf or area.preview_scaled_size != scaled_size:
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

    def load_thumbnail(self, image, video_path):
        thumb_path = self.get_thumbnail_path(video_path)
        if thumb_path and thumb_path.exists():
            # Load from cache
            try:
                pixbuf = self.GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(thumb_path), 112, 84, True
                )
                self.set_preview_pixbuf(image, pixbuf)
            except Exception:
                pass
        else:
            # Generate thumbnail
            threading.Thread(
                target=self.generate_thumbnail, args=(image, video_path), daemon=True
            ).start()

    def get_thumbnail_path(self, video_path):
        cache_dir = Path(
            self.preferences.data.get(
                'thumbnail_cache', Path.home() / '.cache' / 'xalive' / 'thumbs'
            )
        )
        safe_name = hashlib.sha256(str(video_path).encode()).hexdigest()[:16]
        return cache_dir / f'{safe_name}.png'

    def generate_thumbnail(self, image, video_path):
        # Use ffmpeg to extract frame
        import subprocess

        try:
            thumb_path = self.get_thumbnail_path(video_path)
            thumb_path.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(
                [
                    'ffmpeg',
                    '-y',
                    '-i',
                    str(video_path),
                    '-ss',
                    '00:00:01',
                    '-vframes',
                    '1',
                    '-vf',
                    'scale=112:84:force_original_aspect_ratio=decrease',
                    str(thumb_path),
                ],
                capture_output=True,
                timeout=30,
            )
            self.GLib.idle_add(self.set_thumbnail_from_file, image, thumb_path)
        except Exception:
            pass

    def set_thumbnail_from_file(self, image, thumb_path):
        try:
            pixbuf = self.GdkPixbuf.Pixbuf.new_from_file_at_scale(str(thumb_path), 112, 84, True)
            self.set_preview_pixbuf(image, pixbuf)
        except Exception:
            pass

    # Preview animation methods (copied from main_window)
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
        area.connect('draw', self.draw_preview_area)
        area.connect('map', self.on_preview_area_map)
        area.connect('unmap', self.on_preview_area_unmap)
        area.connect('destroy', self.stop_preview_area)
        return area

    def draw_preview_area(self, area, context):
        allocation = area.get_allocation()
        context.set_source_rgb(0.06, 0.06, 0.07)
        context.paint()
        pixbuf = (
            area.preview_iter.get_pixbuf() if area.preview_iter is not None else area.preview_pixbuf
        )
        if pixbuf is None or allocation.width <= 0 or allocation.height <= 0:
            return False
        scale = min(allocation.width / pixbuf.get_width(), allocation.height / pixbuf.get_height())
        scaled_size = (
            max(1, round(pixbuf.get_width() * scale)),
            max(1, round(pixbuf.get_height() * scale)),
        )
        if area.preview_scaled_source is not pixbuf or area.preview_scaled_size != scaled_size:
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
            max(30, delay if delay > 0 else 100), self.advance_preview_animation, area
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
        return self.GdkPixbuf.Pixbuf.new_from_stream_at_scale(stream, width, height, True, None)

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

    def set_preview_pixbuf(self, image, pixbuf):
        self.stop_preview_area(image)
        image.preview_pixbuf = pixbuf
        image.preview_animation = None
        image.preview_iter = None
        image.queue_draw()

    def on_preview_area_map(self, area):
        self.schedule_preview_animation(area)

    def on_preview_area_unmap(self, area):
        self.stop_preview_area(area)

    def stop_preview_area(self, area):
        source = area.preview_animation_source
        if source is not None:
            self.GLib.source_remove(source)
            area.preview_animation_source = None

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

    def on_favorite_toggled(self, button, video_path):
        favs = self.preferences.data['favorites']
        path = str(video_path)
        if button.get_active():
            if path not in favs:
                favs.append(path)
        else:
            if path in favs:
                favs.remove(path)
        self.preferences.data['favorites'] = favs
        self.preferences.save()

    def on_library_selected(self, flow):
        selected = flow.get_selected_children()
        if selected:
            card = selected[0].get_child()
            # Notify main window
            if hasattr(self, 'on_library_selected_callback'):
                self.on_library_selected_callback(card)
