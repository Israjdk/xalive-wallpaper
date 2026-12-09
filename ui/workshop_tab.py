"""Workshop tab for Xalive Wallpaper (Steam Workshop integration)."""

import json
import os
import re
import shutil
import subprocess
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from gi.repository import Gdk, Gio, Gtk, Pango

from core.exceptions import WorkshopAuthenticationError
from core.i18n import tr
from xalive_workshop import (
    WORKSHOP_AGE_RATINGS,
    WORKSHOP_CATEGORIES,
    WORKSHOP_GENRE_TAGS,
    WORKSHOP_MISC_TAGS,
    WORKSHOP_RESOLUTIONS,
    workshop_wallpapers,
)

WALLPAPER_ENGINE_ID = '431960'
WORKSHOP_BROWSE_URL = 'https://steamcommunity.com/workshop/browse/'
WORKSHOP_DETAILS_URL = (
    'https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/'
)
STEAM_ROOTS = (
    '~/.steam/steam',
    '~/.local/share/Steam',
    '~/.var/app/com.valvesoftware.Steam/.local/share/Steam',
    '~/.local/share/xalive/steam-content',
)

extra_roots = []
MOUNT_PARENTS = ('/media', '/run/media', '/mnt')
LIBRARY_NAMES = ('', 'SteamLibrary', 'Steam', 'steam', 'Games', 'games')
WORKSHOP_SORTS = {'trend': 'trend', 'recent': 'mostrecent', 'popular': 'totaluniquesubscribers'}
USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) Xalive/1.0'


class WorkshopTab:
    """Workshop tab for Steam Workshop integration."""

    def __init__(self, Gtk, Pango, GLib, GdkPixbuf, preferences, controller):
        self.Gtk = Gtk
        self.Pango = Pango
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.preferences = preferences
        self.controller = controller

        self._steam_web_context = None
        self._steam_cookie_manager = None
        self._scene_thumb_lock = threading.Lock()

        self.widget = self._build_widget()
        self.reload_workshop()

    def _build_widget(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(6)
        box.get_style_context().add_class('workshop-page')

        # Engine notice
        engine_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.engine_notice = Gtk.Label(xalign=0)
        self.engine_notice.set_line_wrap(True)
        self.engine_notice.set_hexpand(True)
        engine_row.pack_start(self.engine_notice, True, True, 0)

        self.engine_button = Gtk.Button(label=tr('Instalar Wallpaper Engine'))
        self.engine_button.connect('clicked', self.on_install_wallpaper_engine)
        self.engine_button.set_no_show_all(True)
        engine_row.pack_start(self.engine_button, False, False, 0)
        box.pack_start(engine_row, False, False, 0)

        # Workshop stack (Subscribed / Browse)
        self.workshop_stack = Gtk.Stack()
        box.pack_start(self.workshop_stack, True, True, 0)

        # Subscribed page
        self._build_subscribed_page()
        # Browse page
        self._build_browse_page()

        self.widget = box
        return self.widget

    def _build_subscribed_page(self):
        installed = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.workshop_label = Gtk.Label()
        self.workshop_label.set_xalign(0)
        self.workshop_label.set_hexpand(True)
        self.workshop_label.set_line_wrap(True)
        row.pack_start(self.workshop_label, True, True, 0)

        refresh_button = Gtk.Button(label=tr('Actualizar'))
        refresh_button.connect('clicked', lambda *_: self.reload_workshop())
        row.pack_start(refresh_button, False, False, 0)

        self.workshop_favorites_toggle = Gtk.ToggleButton(label=tr('\u2605 Favoritos'))
        self.workshop_favorites_toggle.set_active(self.preferences.data['workshop_favorites_only'])
        self.workshop_favorites_toggle.connect('toggled', self.on_favorites_filter_toggled)
        row.pack_start(self.workshop_favorites_toggle, False, False, 0)

        self.workshop_delete_button = Gtk.Button(label=tr('Eliminar'))
        self.workshop_delete_button.set_tooltip_text(
            tr('Borra el wallpaper seleccionado si lo descarg\u00f3 Xalive')
        )
        self.workshop_delete_button.set_sensitive(False)
        self.workshop_delete_button.connect('clicked', self.on_delete_workshop_item)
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
        self.workshop_flow.connect('child-activated', self.on_library_selected)
        self.workshop_flow.connect('selected-children-changed', self.on_library_selected)
        scroll.add(self.workshop_flow)
        installed.pack_start(scroll, True, True, 0)
        self.workshop_stack.add_titled(installed, 'installed', tr('Suscritos'))

    def _build_browse_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.set_border_width(4)
        page.get_style_context().add_class('workshop-search-page')

        self.steam_browser_status = Gtk.Label(xalign=0)
        self.steam_browser_status.set_line_wrap(True)
        self.steam_browser_status.get_style_context().add_class('dim-label')
        self.steam_browser_status.set_no_show_all(True)
        self.steam_browser_status.hide()
        page.pack_start(self.steam_browser_status, False, False, 0)

        self.steam_browse_stack = Gtk.Stack()
        self.steam_browse_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)

        # Signed out gate
        gate = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        gate.set_halign(Gtk.Align.CENTER)
        gate.set_valign(Gtk.Align.CENTER)
        gate.set_vexpand(True)
        gate.set_border_width(24)
        gate.get_style_context().add_class('steam-account-dialog')
        gate_title = Gtk.Label(label=tr('Explora Steam Workshop'), xalign=0.5)
        gate_title.get_style_context().add_class('hero-title')
        gate.pack_start(gate_title, False, False, 0)
        gate_text = Gtk.Label(
            label=tr(
                'Inicia sesi\u00f3n con QR una vez. Xalive intentar\u00e1 restaurar la sesi\u00f3n '
                'autom\u00e1ticamente; los wallpapers solo aparecen al iniciar sesi\u00f3n.'
            ),
            xalign=0.5,
        )
        gate_text.set_line_wrap(True)
        gate_text.set_max_width_chars(55)
        gate_text.get_style_context().add_class('dim-label')
        gate.pack_start(gate_text, False, False, 0)
        self.steam_login_button = Gtk.Button(label=tr('Iniciar sesi\u00f3n con QR'))
        self.steam_login_button.set_image(
            self.Gtk.Image.new_from_icon_name('avatar-default-symbolic', self.Gtk.IconSize.BUTTON)
        )
        self.steam_login_button.get_style_context().add_class('suggested-action')
        self.steam_login_button.connect('clicked', self.on_steam_account_clicked)
        gate.pack_start(self.steam_login_button, False, False, 0)
        self.steam_browse_stack.add_named(gate, 'signed-out')

        # Gallery page
        gallery = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        filters = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        filters.get_style_context().add_class('workshop-toolbar')
        filters_title = Gtk.Label(label=tr('Filtros:'), xalign=0)
        filters_title.get_style_context().add_class('section-title')
        search_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        search_row.pack_start(filters_title, False, False, 0)
        self.workshop_entry = Gtk.SearchEntry()
        self.workshop_entry.set_placeholder_text(tr('Buscar en Wallpaper Engine Workshop\u2026'))
        self.workshop_entry.connect('activate', lambda *_: self.load_steam_workshop())
        self.workshop_entry.set_hexpand(True)
        search_row.pack_start(self.workshop_entry, True, True, 0)
        search_button = Gtk.Button(label=tr('Buscar'))
        search_button.get_style_context().add_class('suggested-action')
        search_button.connect('clicked', lambda *_: self.load_steam_workshop())
        search_row.pack_start(search_button, False, False, 0)
        self.workshop_filters_toggle = Gtk.ToggleButton(label=tr('Filtros Steam'))
        self.workshop_filters_toggle.set_tooltip_text(
            tr('Mostrar u ocultar filtros de Steam (resolución, categoría, género, etiquetas)')
        )
        self.workshop_filters_toggle.connect('toggled', self.on_workshop_filters_toggled)
        search_row.pack_start(self.workshop_filters_toggle, False, False, 0)
        self.workshop_clear_filters_button = Gtk.Button(label=tr('Limpiar'))
        self.workshop_clear_filters_button.set_tooltip_text(tr('Restablecer todos los filtros'))
        self.workshop_clear_filters_button.connect('clicked', self.on_workshop_clear_filters)
        search_row.pack_start(self.workshop_clear_filters_button, False, False, 0)
        filters.pack_start(search_row, False, False, 0)

        options_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        sort_label = Gtk.Label(label=tr('Ordenar:'), xalign=0)
        options_row.pack_start(sort_label, False, False, 0)
        self.workshop_sort_combo = Gtk.ComboBoxText()
        self.workshop_sort_combo.append('trend', tr('Tendencias'))
        self.workshop_sort_combo.append('recent', tr('M\u00e1s recientes'))
        self.workshop_sort_combo.append('popular', tr('M\u00e1s suscritos'))
        self.workshop_sort_combo.append('updated', tr('Última actualización'))
        self.workshop_sort_combo.set_active_id('trend')
        self.workshop_sort_combo.connect('changed', self.on_workshop_sort_changed)
        self.workshop_sort_combo.set_hexpand(False)
        options_row.pack_start(self.workshop_sort_combo, False, False, 0)

        days_label = Gtk.Label(label=tr('Período:'), xalign=0)
        days_label.set_margin_start(4)
        options_row.pack_start(days_label, False, False, 0)
        self.workshop_days_combo = Gtk.ComboBoxText()
        self.workshop_days_combo.append('auto', tr('Auto (7d / Todo al buscar)'))
        self.workshop_days_combo.append('-1', tr('Desde siempre'))
        self.workshop_days_combo.append('1', tr('Hoy'))
        self.workshop_days_combo.append('7', tr('7 días'))
        self.workshop_days_combo.append('30', tr('30 días'))
        self.workshop_days_combo.append('90', tr('3 meses'))
        self.workshop_days_combo.append('180', tr('6 meses'))
        self.workshop_days_combo.append('365', tr('1 año'))
        self.workshop_days_combo.set_active_id('auto')
        self.workshop_days_combo.connect('changed', lambda *_: self.load_steam_workshop())
        options_row.pack_start(self.workshop_days_combo, False, False, 0)

        type_label = Gtk.Label(label=tr('Tipo:'), xalign=0)
        options_row.pack_start(type_label, False, False, 4)
        self.workshop_type_combo = Gtk.ComboBoxText()
        self.workshop_type_combo.append('All', tr('Todos'))
        self.workshop_type_combo.append('Web', tr('Web (HTML/JS)'))
        self.workshop_type_combo.append('Video', tr('V\u00eddeos'))
        self.workshop_type_combo.append('Scene', tr('Escenas (WebGL)'))
        self.workshop_type_combo.append('Application', tr('Aplicación'))
        self.workshop_type_combo.append('Audio', tr('Audio'))
        self.workshop_type_combo.set_active_id('Web')
        self.workshop_type_combo.set_sensitive(True)
        self.workshop_type_combo.set_visible(True)
        self.workshop_type_combo.set_hexpand(False)
        self.workshop_type_combo.set_size_request(135, -1)
        self.workshop_type_combo.connect('changed', lambda *_: self.load_steam_workshop())
        options_row.pack_start(self.workshop_type_combo, False, False, 0)

        age_label = Gtk.Label(label=tr('Edad:'), xalign=0)
        age_label.set_margin_start(4)
        options_row.pack_start(age_label, False, False, 0)
        self.workshop_age_combo = Gtk.ComboBoxText()
        self.workshop_age_combo.append('', tr('Todas'))
        for rating in WORKSHOP_AGE_RATINGS:
            self.workshop_age_combo.append(rating, rating)
        self.workshop_age_combo.set_active_id('')
        self.workshop_age_combo.connect('changed', self.on_workshop_extra_filter_changed)
        options_row.pack_start(self.workshop_age_combo, False, False, 0)

        options_row.pack_start(Gtk.Box(), True, True, 0)
        self.steam_reload_button = Gtk.Button.new_from_icon_name(
            'view-refresh-symbolic', self.Gtk.IconSize.BUTTON
        )
        self.steam_reload_button.set_tooltip_text(tr('Actualizar Workshop'))
        self.steam_reload_button.connect('clicked', lambda *_: self.load_steam_workshop())
        self.steam_reload_button.set_sensitive(False)
        options_row.pack_start(self.steam_reload_button, False, False, 0)
        self.steam_account_button = Gtk.Button(label=tr('Cerrar sesi\u00f3n'))
        self.steam_account_button.set_tooltip_text(tr('Cerrar sesi\u00f3n de Steam en Xalive'))
        self.steam_account_button.connect('clicked', self.on_steam_logout_clicked)
        self.steam_account_button.set_no_show_all(True)
        self.steam_account_button.hide()
        options_row.pack_start(self.steam_account_button, False, False, 0)
        filters.pack_start(options_row, False, False, 0)

        self.workshop_active_chips_box = Gtk.FlowBox()
        self.workshop_active_chips_box.set_selection_mode(Gtk.SelectionMode.NONE)
        self.workshop_active_chips_box.set_row_spacing(4)
        self.workshop_active_chips_box.set_column_spacing(4)
        self.workshop_active_chips_box.set_no_show_all(True)
        self.workshop_active_chips_box.hide()
        filters.pack_start(self.workshop_active_chips_box, False, False, 0)
        page.pack_start(filters, False, False, 0)

        self.workshop_required_tags = set()
        self.workshop_excluded_tags = set()
        self.workshop_tag_buttons = {}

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
            'selected-children-changed', self.on_steam_workshop_selection_changed
        )
        results_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        results_box.set_hexpand(True)
        results_box.pack_start(self.steam_results_flow, False, False, 0)
        self.steam_more_button = Gtk.Button(label=tr('Cargar m\u00e1s'))
        self.steam_more_button.set_halign(Gtk.Align.CENTER)
        self.steam_more_button.set_no_show_all(True)
        self.steam_more_button.connect(
            'clicked', lambda *_: self.load_steam_workshop(self.steam_result_page + 1)
        )
        results_box.pack_start(self.steam_more_button, False, False, 0)
        scroll.add(results_box)

        # Add collapsible Steam filters + scroll to gallery box
        gallery_body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.workshop_filter_revealer = Gtk.Revealer()
        self.workshop_filter_revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_RIGHT)
        self.workshop_filter_revealer.set_reveal_child(False)
        self.workshop_filter_revealer.add(self._build_steam_filter_panel())
        gallery_body.pack_start(self.workshop_filter_revealer, False, False, 0)
        gallery_body.pack_start(scroll, True, True, 0)
        gallery.pack_start(gallery_body, True, True, 0)

        # Add gallery box to stack (not page!)
        self.steam_browse_stack.add_named(gallery, 'gallery')

        self.steam_details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.steam_details_box.set_size_request(400, -1)
        self.steam_details_box.set_hexpand(True)
        self.steam_details_box.set_border_width(6)
        self.steam_details_box.get_style_context().add_class('wallpaper-card')
        self.steam_detail_back_button = Gtk.Button.new_from_icon_name(
            'go-previous-symbolic', self.Gtk.IconSize.BUTTON
        )
        self.steam_detail_back_button.set_tooltip_text(tr('Volver a la galer\u00eda'))
        self.steam_detail_back_button.set_halign(Gtk.Align.START)
        self.steam_detail_back_button.connect('clicked', self.on_steam_detail_back_clicked)
        self.steam_details_box.pack_start(self.steam_detail_back_button, False, False, 0)
        self.steam_detail_title = Gtk.Label(xalign=0)
        self.steam_detail_title.set_line_wrap(True)
        self.steam_detail_title.set_max_width_chars(24)
        self.steam_detail_title.get_style_context().add_class('hero-title')
        self.steam_details_box.pack_start(self.steam_detail_title, False, False, 0)
        self.steam_detail_type = Gtk.Label(xalign=0)
        self.steam_detail_type.get_style_context().add_class('dim-label')
        self.steam_details_box.pack_start(self.steam_detail_type, False, False, 0)
        self.steam_detail_subscribe_button = Gtk.Button(label=tr('Suscribirse'))
        self.steam_detail_subscribe_button.get_style_context().add_class('suggested-action')
        self.steam_detail_subscribe_button.connect(
            'clicked', self.on_steam_detail_subscribe_clicked
        )
        self.steam_details_box.pack_start(self.steam_detail_subscribe_button, True, False, 0)
        self.steam_detail_preview = self.create_preview_area(160, 120)
        self.steam_detail_preview.set_hexpand(False)
        self.steam_detail_preview.set_halign(Gtk.Align.CENTER)
        self.steam_details_box.pack_start(self.steam_detail_preview, False, False, 0)
        self.steam_detail_description = Gtk.Label(xalign=0)
        self.steam_detail_description.set_line_wrap(True)
        self.steam_detail_description.set_max_width_chars(56)
        self.steam_details_box.pack_start(self.steam_detail_description, False, False, 0)
        self.steam_detail_stats = Gtk.Label(xalign=0)
        self.steam_detail_stats.set_line_wrap(True)
        self.steam_details_box.pack_start(self.steam_detail_stats, False, False, 0)
        self.steam_detail_tags = Gtk.Label(xalign=0)
        self.steam_detail_tags.set_line_wrap(True)
        self.steam_detail_tags.set_max_width_chars(56)
        self.steam_details_box.pack_start(self.steam_detail_tags, False, False, 0)

        # Wrap the details panel in a scrolled window so the subscribe button is
        # always reachable, and pack the browse stack into the page.
        details_scroll = Gtk.ScrolledWindow()
        details_scroll.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        details_scroll.add(self.steam_details_box)
        self.steam_browse_stack.add_named(details_scroll, 'details')
        page.pack_start(self.steam_browse_stack, True, True, 0)

        self.workshop_stack.add_titled(page, 'browse', tr('Explorar'))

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

    # ==================== Preview animation ====================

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
        Gdk.cairo_set_source_pixbuf(context, scaled, x, y)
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
        stream = Gio.MemoryInputStream.new_from_bytes(self.GLib.Bytes.new(data))
        return self.GdkPixbuf.Pixbuf.new_from_stream_at_scale(stream, width, height, True, None)

    def decode_preview_animation(self, data):
        stream = Gio.MemoryInputStream.new_from_bytes(self.GLib.Bytes.new(data))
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

    # ==================== Workshop logic ====================

    def connect_selection(self, callback):
        self.on_library_selected_callback = callback

    def reload_workshop(self):
        self.refresh_wallpaper_engine_state()
        self.reload_subscribed()
        if self.steam_browse_stack.get_visible_child_name() == 'gallery':
            self.load_steam_workshop()

    def refresh_wallpaper_engine_state(self):
        installed = self.is_wallpaper_engine_installed()
        self.engine_button.set_visible(not installed)
        self.engine_notice.set_text(
            ''
            if installed
            else tr(
                'Instala Wallpaper Engine en Steam para que Steam descargue los wallpapers suscritos.'
            )
        )
        self.workshop_label.set_text(
            tr('{count} wallpapers de video de Wallpaper Engine', count=len(self.workshop_videos()))
            if installed
            else tr(
                'No hay wallpapers de video. Instala Wallpaper Engine en Steam, '
                'suscr\u00edbete a algunos en su Workshop y pulsa Actualizar.'
            )
        )
        self.workshop_delete_button.set_sensitive(installed)
        return installed

    def on_favorites_filter_toggled(self, toggle):
        self.preferences.data['workshop_favorites_only'] = toggle.get_active()
        self.preferences.save()
        self.reload_subscribed()

    def reload_subscribed(self):
        for child in self.workshop_flow.get_children():
            self.workshop_flow.remove(child)
        wallpapers = workshop_wallpapers()
        favorites_only = self.preferences.data.get('workshop_favorites_only', False)
        for wallpaper_path, title, kind in wallpapers:
            if favorites_only and str(wallpaper_path) not in self.preferences.data.get('favorites', []):
                continue
            self.workshop_flow.add(self.create_subscribed_card(wallpaper_path, title, kind))
        self.workshop_flow.show_all()

    def create_subscribed_card(self, wallpaper_path, title, kind):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class('wallpaper-card')
        card.set_border_width(3)
        card.wallpaper_path = str(wallpaper_path)
        card.wallpaper_kind = kind

        image = self.create_preview_area(120, 90)
        card.pack_start(image, False, False, 0)

        type_labels = {'video': 'Vídeo', 'web': 'Web', 'scene': 'Escena'}
        display_title = f'{title}\n[{type_labels.get(kind, kind)}]'
        title_label = Gtk.Label(label=display_title)
        title_label.set_max_width_chars(22)
        title_label.set_ellipsize(Pango.EllipsizeMode.END)
        title_label.set_tooltip_text(str(title))
        card.pack_start(title_label, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.set_halign(Gtk.Align.CENTER)
        fav_button = Gtk.ToggleButton()
        fav_image = self.Gtk.Image.new_from_icon_name(
            'emblem-favorite-symbolic'
            if str(wallpaper_path) in self.preferences.data.get('favorites', [])
            else 'non-starred-symbolic',
            self.Gtk.IconSize.BUTTON,
        )
        fav_button.set_image(fav_image)
        fav_button.set_active(str(wallpaper_path) in self.preferences.data.get('favorites', []))
        fav_button.connect('toggled', self.on_favorite_toggled, str(wallpaper_path))
        row.pack_start(fav_button, False, False, 0)
        card.pack_start(row, False, False, 0)

        # Load thumbnail based on type
        if kind == 'video':
            self.load_video_thumbnail(image, wallpaper_path)
        elif kind == 'web':
            self.load_web_thumbnail(image, wallpaper_path)
        elif kind == 'scene':
            self.load_scene_thumbnail(image, wallpaper_path)

        return card

    def load_video_thumbnail(self, image, video):
        thumb_path = Path(video).with_suffix('.png')
        if thumb_path.exists():
            try:
                pixbuf = self.GdkPixbuf.Pixbuf.new_from_file_at_scale(
                    str(thumb_path), 120, 90, True
                )
                self.set_preview_pixbuf(image, pixbuf)
            except Exception:
                pass
        else:
            # Generate from video
            threading.Thread(
                target=self.generate_video_thumbnail, args=(image, video), daemon=True
            ).start()

    def generate_video_thumbnail(self, image, video):
        try:
            thumb_path = Path(video).with_suffix('.png')
            subprocess.run(
                [
                    'ffmpeg',
                    '-y',
                    '-i',
                    str(video),
                    '-ss',
                    '00:00:01',
                    '-vframes',
                    '1',
                    '-vf',
                    'scale=120:90:force_original_aspect_ratio=decrease',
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
            pixbuf = self.GdkPixbuf.Pixbuf.new_from_file_at_scale(str(thumb_path), 120, 90, True)
            self.set_preview_pixbuf(image, pixbuf)
        except Exception:
            pass

    def load_web_thumbnail(self, image, wallpaper_path):
        """Load thumbnail for web wallpaper (HTML)."""
        wallpaper_dir = Path(wallpaper_path).parent
        # Look for common thumbnail files
        for thumb_name in ['thumbnail.png', 'preview.png', 'thumb.png', 'cover.png']:
            thumb_path = wallpaper_dir / thumb_name
            if thumb_path.exists():
                try:
                    pixbuf = self.GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        str(thumb_path), 120, 90, True
                    )
                    self.set_preview_pixbuf(image, pixbuf)
                    return
                except Exception:
                    pass
        # No thumbnail found, leave empty (will show blank)
        # The "[Web]" label in the title identifies it
        pass

    def load_scene_thumbnail(self, image, wallpaper_path):
        """Load thumbnail for scene wallpaper using linux-wallpaperengine --screenshot."""
        wallpaper_dir = Path(wallpaper_path).parent
        # Look for existing thumbnail
        for thumb_name in ['thumbnail.png', 'preview.png', 'thumb.png', 'cover.png', 'scene.png']:
            thumb_path = wallpaper_dir / thumb_name
            if thumb_path.exists():
                try:
                    pixbuf = self.GdkPixbuf.Pixbuf.new_from_file_at_scale(
                        str(thumb_path), 120, 90, True
                    )
                    self.set_preview_pixbuf(image, pixbuf)
                    return
                except Exception:
                    pass
        # Generate thumbnail using linux-wallpaperengine
        threading.Thread(
            target=self.generate_scene_thumbnail, args=(image, wallpaper_dir), daemon=True
        ).start()

    def generate_scene_thumbnail(self, image, wallpaper_dir):
        try:
            thumb_path = wallpaper_dir / 'thumbnail.png'
            assets_dir = self.get_assets_dir()
            # Serialize scene thumbnail generation to avoid multiple
            # linux-wallpaperengine processes running simultaneously.
            if not self._scene_thumb_lock.acquire(blocking=False):
                return
            try:
                output_name = self.get_primary_output_name()
                if output_name:
                    # Use --screen-root (renders to root window, invisible) instead of --window
                    cmd = [
                        'linux-wallpaperengine',
                        '--scaling', 'fill',
                        '--screenshot', str(thumb_path),
                        '--screenshot-delay', '2',
                        '--assets-dir', assets_dir,
                        '--screen-root', output_name,
                        '--silent',
                        str(wallpaper_dir),
                    ]
                else:
                    # Fallback to off-screen window if output detection fails
                    cmd = [
                        'linux-wallpaperengine',
                        '--scaling', 'fill',
                        '--screenshot', str(thumb_path),
                        '--screenshot-delay', '2',
                        '--assets-dir', assets_dir,
                        '--window', '5000x5000x320x240',
                        '--silent',
                        str(wallpaper_dir),
                    ]
                # Reduced timeout: 30s should be enough for a screenshot
                subprocess.run(cmd, capture_output=True, timeout=30)
                if thumb_path.exists():
                    self.GLib.idle_add(self.set_thumbnail_from_file, image, thumb_path)
            finally:
                self._scene_thumb_lock.release()
        except Exception:
            pass

    def get_primary_output_name(self):
        """Get the XRandR output name (e.g., 'HDMI-1') of the primary monitor.
        Returns None if detection fails."""
        try:
            output = subprocess.run(
                ['xrandr', '--query'],
                capture_output=True,
                text=True,
                timeout=5,
            ).stdout
            for line in output.splitlines():
                # Look for "HDMI-1 connected 1366x768+0+0" or similar
                if ' connected ' in line and '+' in line:
                    name = line.split()[0]
                    if name and not name.startswith(' ') and name != 'connected':
                        return name
        except (OSError, subprocess.SubprocessError):
            pass
        return None

    def get_assets_dir(self):
        """Get Wallpaper Engine assets directory."""
        for lib in self.steam_libraries():
            assets = lib / 'steamapps' / 'common' / 'wallpaper_engine' / 'assets'
            if assets.is_dir():
                return str(assets)
        return ''

    def on_library_selected(self, flow):
        selected = flow.get_selected_children()
        if selected:
            card = selected[0].get_child()
            self.workshop_delete_button.set_sensitive(True)
            if hasattr(self, 'on_library_selected_callback'):
                self.on_library_selected_callback(card)
        else:
            self.workshop_delete_button.set_sensitive(False)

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

    def on_delete_workshop_item(self, _button):
        selected = self.workshop_flow.get_selected_children()
        if not selected:
            return
        card = selected[0].get_child()
        video = Path(card.video_path)

        dialog = self.Gtk.MessageDialog(
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.NONE,
            text=tr('\u00bfEliminar este wallpaper?'),
        )
        dialog.add_button(tr('Cancelar'), self.Gtk.ResponseType.CANCEL)
        dialog.add_button(tr('Eliminar'), self.Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        response = dialog.run()
        dialog.destroy()
        if response != self.Gtk.ResponseType.OK:
            return

        try:
            self.delete_downloaded(video)
            self.workshop_flow.remove(card.get_parent())
            self.refresh_wallpaper_engine_state()
        except Exception as e:
            dialog = self.Gtk.MessageDialog(
                message_type=self.Gtk.MessageType.ERROR,
                buttons=self.Gtk.ButtonsType.CLOSE,
                text=tr('No se pudo eliminar: {error}', error=e),
            )
            dialog.set_keep_above(True)
            dialog.run()
            dialog.destroy()

    def on_install_wallpaper_engine(self, *_args):
        import webbrowser

        try:
            subprocess.Popen(
                ['steam', f'steam://install/{WALLPAPER_ENGINE_ID}'],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            message = tr(
                'Steam abrió la página de Wallpaper Engine. Instálalo y luego '
                'suscríbete desde la Workshop.'
            )
        except (OSError, subprocess.SubprocessError):
            webbrowser.open('https://store.steampowered.com/app/431960/Wallpaper_Engine/')
            message = tr('Se abrió la página de Wallpaper Engine en el navegador.')
        self.engine_notice.set_text(message)

    # ==================== Steam Workshop (online) ====================

    def delete_downloaded(self, video):
        folder = video.parent
        content = folder.parent
        if content.name != WALLPAPER_ENGINE_ID:
            raise ValueError('not a Workshop item')
        shutil.rmtree(folder)

    def load_steam_detail_preview(self, item_id, data, generation):
        self.steam_detail_preview_item_id = item_id

        def decode():
            try:
                animation = self.decode_preview_animation(data)
            except Exception:
                return
            self.GLib.idle_add(self._on_steam_detail_preview_decoded, item_id, generation, animation)

        threading.Thread(target=decode, daemon=True).start()

    def _on_steam_detail_preview_decoded(self, item_id, generation, animation):
        if generation != self.steam_result_generation or item_id != self.steam_detail_preview_item_id:
            return False
        self.set_preview_animation(self.steam_detail_preview, animation)
        return False

    @property
    def authenticated(self):
        return bool(self.steam_cookies.get('steamLoginSecure'))

    @property
    def steam_cookies(self):
        return getattr(self, '_steam_cookies', {})

    @steam_cookies.setter
    def steam_cookies(self, value):
        self._steam_cookies = value

    steam_session_checked = False
    steam_session_check_pending = False
    steam_result_generation = 0
    steam_result_page = 1
    selected_steam_item = None
    steam_detail_preview_item_id = None
    steam_seen = set()

    def check_saved_steam_session(self):
        if self.steam_session_check_pending or self.steam_session_checked:
            return
        self.steam_session_check_pending = True
        self.steam_browser_status.set_text(tr('Comprobando sesi\u00f3n guardada\u2026'))
        self.steam_browser_status.show()

        def check():
            try:
                from sources.base import steam_cookies_from_website_data

                cookies = self.load_steam_cookies()
                self.steam_cookies = steam_cookies_from_website_data(cookies)
                self.GLib.idle_add(self.on_session_check_done, True, None)
            except WorkshopAuthenticationError as e:
                self.GLib.idle_add(self.on_session_check_done, False, str(e))
            except Exception as e:
                self.GLib.idle_add(self.on_session_check_done, False, str(e))

        threading.Thread(target=check, daemon=True).start()

    def load_steam_cookies(self):
        """Load Steam cookies from WebKit cookie manager."""
        try:
            import gi
            gi.require_version('WebKit2', '4.1')
            from gi.repository import GLib, WebKit2
            
            # Create a WebContext for Steam
            data_dir = Path(
                os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share')
            ) / 'xalive' / 'steam-web'
            data_dir.mkdir(parents=True, exist_ok=True)
            
            manager = WebKit2.WebsiteDataManager(
                base_data_directory=str(data_dir),
                base_cache_directory=str(Path.home() / '.cache' / 'xalive' / 'web'),
            )
            web_context = WebKit2.WebContext.new_with_website_data_manager(manager)
            cookie_manager = web_context.get_cookie_manager()
            
            # Synchronously get cookies
            cookies_result = []
            def callback(cookie_manager, result, user_data):
                try:
                    cookies = cookie_manager.get_cookies_finish(result)
                    for cookie in cookies:
                        domain = (cookie.get_domain() or '').lstrip('.')
                        if domain == 'steamcommunity.com':
                            user_data['cookies'][cookie.get_name()] = cookie.get_value()
                except Exception:
                    pass
                user_data['done'] = True
            
            user_data = {'cookies': {}, 'done': False}
            cookie_manager = web_context.get_cookie_manager()
            cookie_manager.get_cookies('https://steamcommunity.com/', None, callback, user_data)
            
            # Wait for async operation (with timeout)
            import time
            timeout = 5.0
            start = time.time()
            while not user_data['done'] and time.time() - start < timeout:
                GLib.main_context_iteration(False)
                time.sleep(0.01)
            
            if user_data['done'] and user_data['cookies']:
                return user_data['cookies']
        except Exception:
            pass
        return []

    def on_session_check_done(self, success, error):
        self.steam_session_check_pending = False
        self.steam_session_checked = True
        self.steam_browser_status.hide()
        if success:
            self.steam_browse_stack.set_visible_child_name('gallery')
            self.load_steam_workshop()
        else:
            self.steam_browse_stack.set_visible_child_name('signed-out')
            if error:
                self.steam_browser_status.set_text(
                    tr('No se pudo comprobar la sesi\u00f3n de Steam: {error}', error=error)
                )
                self.steam_browser_status.show()

    def on_steam_account_clicked(self, _button):
        self.steam_browser_status.set_text(tr('Comprobando sesi\u00f3n guardada\u2026'))
        self.steam_browser_status.show()
        # TODO: Implement QR login flow

    def on_steam_logout_clicked(self, _button):
        self.steam_cookies = {}
        self.steam_session_checked = False
        self.steam_browse_stack.set_visible_child_name('signed-out')

    def _build_steam_filter_panel(self):
        panel_scroll = Gtk.ScrolledWindow()
        panel_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        panel_scroll.set_size_request(235, -1)
        panel_scroll.get_style_context().add_class('workshop-filter-panel')

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_border_width(4)

        res_title = Gtk.Label(label=tr('RESOLUCIÓN'), xalign=0)
        res_title.get_style_context().add_class('section-title')
        box.pack_start(res_title, False, False, 0)
        self.workshop_resolution_combo = Gtk.ComboBoxText()
        self.workshop_resolution_combo.append('', tr('<ninguna seleccionada>'))
        for res in WORKSHOP_RESOLUTIONS:
            self.workshop_resolution_combo.append(res, res)
        self.workshop_resolution_combo.set_active_id('')
        self.workshop_resolution_combo.connect('changed', self.on_workshop_extra_filter_changed)
        box.pack_start(self.workshop_resolution_combo, False, False, 0)

        cat_title = Gtk.Label(label=tr('CATEGORÍA'), xalign=0)
        cat_title.get_style_context().add_class('section-title')
        cat_title.set_margin_top(4)
        box.pack_start(cat_title, False, False, 0)
        self.workshop_category_combo = Gtk.ComboBoxText()
        self.workshop_category_combo.append('', tr('<ninguna seleccionada>'))
        for category in WORKSHOP_CATEGORIES:
            self.workshop_category_combo.append(category, category)
        self.workshop_category_combo.set_active_id('')
        self.workshop_category_combo.connect('changed', self.on_workshop_extra_filter_changed)
        box.pack_start(self.workshop_category_combo, False, False, 0)

        self._append_tag_filter_section(box, tr('MISCELÁNEOS'), WORKSHOP_MISC_TAGS)
        self._append_tag_filter_section(box, tr('GÉNERO'), WORKSHOP_GENRE_TAGS)

        panel_scroll.add(box)
        return panel_scroll

    def _append_tag_filter_section(self, container, heading, tags):
        title = Gtk.Label(label=heading, xalign=0)
        title.get_style_context().add_class('section-title')
        title.set_margin_top(6)
        container.pack_start(title, False, False, 0)
        for tag in tags:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            inc_btn = Gtk.Button(label='+')
            inc_btn.set_tooltip_text(tr('Incluir etiqueta: {tag}', tag=tag))
            inc_btn.get_style_context().add_class('tag-toggle')
            inc_btn.get_style_context().add_class('tag-include')
            inc_btn.connect('clicked', self.on_workshop_tag_clicked, tag, True)
            exc_btn = Gtk.Button(label='-')
            exc_btn.set_tooltip_text(tr('Excluir etiqueta: {tag}', tag=tag))
            exc_btn.get_style_context().add_class('tag-toggle')
            exc_btn.get_style_context().add_class('tag-exclude')
            exc_btn.connect('clicked', self.on_workshop_tag_clicked, tag, False)
            label = Gtk.Label(label=tag, xalign=0)
            label.set_ellipsize(self.Pango.EllipsizeMode.END)
            row.pack_start(inc_btn, False, False, 0)
            row.pack_start(exc_btn, False, False, 0)
            row.pack_start(label, True, True, 0)
            container.pack_start(row, False, False, 0)
            self.workshop_tag_buttons[tag] = (inc_btn, exc_btn)

    def on_workshop_filters_toggled(self, button):
        if hasattr(self, 'workshop_filter_revealer'):
            self.workshop_filter_revealer.set_reveal_child(button.get_active())

    def on_workshop_sort_changed(self, _combo):
        sort = self.workshop_sort_combo.get_active_id() or 'trend'
        if hasattr(self, 'workshop_days_combo'):
            self.workshop_days_combo.set_sensitive(sort == 'trend')
        self.load_steam_workshop()

    def on_workshop_extra_filter_changed(self, _widget):
        self._refresh_workshop_filter_chips()
        self.load_steam_workshop()

    def on_workshop_tag_clicked(self, _button, tag, include):
        if include:
            if tag in self.workshop_required_tags:
                self.workshop_required_tags.remove(tag)
            else:
                self.workshop_required_tags.add(tag)
                self.workshop_excluded_tags.discard(tag)
        else:
            if tag in self.workshop_excluded_tags:
                self.workshop_excluded_tags.remove(tag)
            else:
                self.workshop_excluded_tags.add(tag)
                self.workshop_required_tags.discard(tag)
        self._sync_workshop_tag_buttons()
        self._refresh_workshop_filter_chips()
        self.load_steam_workshop()

    def on_workshop_clear_filters(self, _button=None):
        self.workshop_entry.set_text('')
        self.workshop_sort_combo.set_active_id('trend')
        if hasattr(self, 'workshop_days_combo'):
            self.workshop_days_combo.set_active_id('auto')
            self.workshop_days_combo.set_sensitive(True)
        self.workshop_type_combo.set_active_id('Web')
        if hasattr(self, 'workshop_age_combo'):
            self.workshop_age_combo.set_active_id('')
        if hasattr(self, 'workshop_resolution_combo'):
            self.workshop_resolution_combo.set_active_id('')
        if hasattr(self, 'workshop_category_combo'):
            self.workshop_category_combo.set_active_id('')
        self.workshop_required_tags.clear()
        self.workshop_excluded_tags.clear()
        self._sync_workshop_tag_buttons()
        self._refresh_workshop_filter_chips()
        self.load_steam_workshop()

    def _sync_workshop_tag_buttons(self):
        for tag, (inc_btn, exc_btn) in getattr(self, 'workshop_tag_buttons', {}).items():
            inc_ctx = inc_btn.get_style_context()
            exc_ctx = exc_btn.get_style_context()
            if tag in self.workshop_required_tags:
                inc_ctx.add_class('tag-active')
            else:
                inc_ctx.remove_class('tag-active')
            if tag in self.workshop_excluded_tags:
                exc_ctx.add_class('tag-active')
            else:
                exc_ctx.remove_class('tag-active')

    def _collect_workshop_tag_filters(self):
        required = []
        age_combo = getattr(self, 'workshop_age_combo', None)
        if age_combo is not None and age_combo.get_active_id():
            required.append(age_combo.get_active_id())
        res_combo = getattr(self, 'workshop_resolution_combo', None)
        if res_combo is not None and res_combo.get_active_id():
            required.append(res_combo.get_active_id())
        cat_combo = getattr(self, 'workshop_category_combo', None)
        if cat_combo is not None and cat_combo.get_active_id():
            required.append(cat_combo.get_active_id())
        for tag in sorted(getattr(self, 'workshop_required_tags', ())):
            if tag not in required:
                required.append(tag)
        excluded = sorted(getattr(self, 'workshop_excluded_tags', ()))
        return required, excluded

    def _refresh_workshop_filter_chips(self):
        chips_box = getattr(self, 'workshop_active_chips_box', None)
        if chips_box is None:
            return
        for child in chips_box.get_children():
            chips_box.remove(child)
        required, excluded = self._collect_workshop_tag_filters()
        for tag in required:
            chip = Gtk.Button(label=f'+ {tag} ×')
            chip.get_style_context().add_class('filter-chip')
            chip.connect('clicked', self._remove_workshop_filter_chip, tag, True)
            chips_box.add(chip)
        for tag in excluded:
            chip = Gtk.Button(label=f'- {tag} ×')
            chip.get_style_context().add_class('filter-chip')
            chip.connect('clicked', self._remove_workshop_filter_chip, tag, False)
            chips_box.add(chip)
        if required or excluded:
            chips_box.show_all()
        else:
            chips_box.hide()

    def _remove_workshop_filter_chip(self, _button, tag, include):
        if include:
            if getattr(self, 'workshop_age_combo', None) and self.workshop_age_combo.get_active_id() == tag:
                self.workshop_age_combo.set_active_id('')
                return
            if (
                getattr(self, 'workshop_resolution_combo', None)
                and self.workshop_resolution_combo.get_active_id() == tag
            ):
                self.workshop_resolution_combo.set_active_id('')
                return
            if (
                getattr(self, 'workshop_category_combo', None)
                and self.workshop_category_combo.get_active_id() == tag
            ):
                self.workshop_category_combo.set_active_id('')
                return
            self.workshop_required_tags.discard(tag)
        else:
            self.workshop_excluded_tags.discard(tag)
        self._sync_workshop_tag_buttons()
        self._refresh_workshop_filter_chips()
        self.load_steam_workshop()

    def load_steam_workshop(self, page=1):
        self.steam_result_page = page
        if page == 1:
            self.steam_seen.clear()
        self.steam_result_generation += 1
        self.steam_more_button.set_sensitive(False)
        self.steam_reload_button.set_sensitive(False)
        self.steam_browser_status.set_text(tr('Cargando Workshop\u2026'))
        self.steam_browser_status.show()

        def work():
            try:
                # Use real Steam Workshop API via SteamWebWallpaperSource
                from sources.steamweb import SteamWebWallpaperSource
                source = SteamWebWallpaperSource()
                
                # Build cookies dict from stored cookies
                cookies = {}
                if self.steam_cookies.get('steamLoginSecure'):
                    cookies['steamLoginSecure'] = self.steam_cookies['steamLoginSecure']
                if self.steam_cookies.get('sessionid'):
                    cookies['sessionid'] = self.steam_cookies['sessionid']
                
                # Build query from UI
                query = self.workshop_entry.get_text().strip() if hasattr(self, 'workshop_entry') else ''
                sort = self.workshop_sort_combo.get_active_id() if hasattr(self, 'workshop_sort_combo') else 'trend'
                wallpaper_type = self.workshop_type_combo.get_active_id() if hasattr(self, 'workshop_type_combo') else 'Web'
                days = self.workshop_days_combo.get_active_id() if hasattr(self, 'workshop_days_combo') else 'auto'
                required_tags, excluded_tags = self._collect_workshop_tag_filters()
                self._current_wallpaper_type = wallpaper_type

                items = source.search(
                    query,
                    page,
                    sort,
                    wallpaper_type=wallpaper_type,
                    cookies=cookies if cookies else None,
                    days=days or 'auto',
                    required_tags=required_tags or None,
                    excluded_tags=excluded_tags or None,
                )
                
                # Add extra fields expected by UI
                for item in items:
                    item['id'] = item.page.split('/')[-1] if item.page else ''
                    item['detail'] = item.detail or ''
                    item['subscriptions'] = 0
                    item['file_size'] = 0
                    item['favorited'] = 0
                    item['views'] = 0
                    item['tags'] = []
                    item['wallpaper_type'] = wallpaper_type
                
                self.GLib.idle_add(self.show_steam_items, items, None, self.steam_result_generation)
            except Exception as e:
                self.GLib.idle_add(self.show_steam_items, [], str(e), self.steam_result_generation)

        threading.Thread(target=work, daemon=True).start()

    def show_steam_items(self, items, error, generation):
        if generation != self.steam_result_generation:
            return False
        self.steam_more_button.set_sensitive(True)
        self.steam_reload_button.set_sensitive(True)
        if error:
            self.steam_browser_status.set_text(tr('No se pudo cargar: {error}', error=error))
            return False
        fresh = [item for item in items if item['id'] not in self.steam_seen]
        for item in fresh:
            self.steam_seen.add(item['id'])
            self.steam_results_flow.add(self.create_steam_card(item, generation))
        self.steam_results_flow.show_all()
        self.steam_result_page += 1
        self.steam_more_button.set_visible(bool(fresh))
        self.steam_browser_status.set_text('' if fresh else tr('No hay m\u00e1s resultados.'))
        return False

    def create_steam_card(self, item, generation):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class('wallpaper-card')
        card.set_border_width(3)
        card.workshop_item = item

        image = self.create_preview_area(160, 120)
        card.preview_area = image  # Store reference for detail view
        card.pack_start(image, False, False, 0)

        title = Gtk.Label(label=item['title'])
        title.set_max_width_chars(22)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_tooltip_text(item['title'])
        card.pack_start(title, False, False, 0)

        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.set_halign(Gtk.Align.CENTER)
        if item.get('detail'):
            detail = Gtk.Label(label=item['detail'])
            detail.get_style_context().add_class('dim-label')
            row.pack_start(detail, False, False, 0)
        button = Gtk.Button(label=tr('Suscribirse'))
        button.connect('clicked', self.on_card_subscribe, item)
        row.pack_start(button, False, False, 0)
        card.pack_start(row, False, False, 0)

        # Load preview
        self.load_steam_preview(card, item, generation)

        return card

    def load_steam_preview(self, card, item, generation):
        def fetch():
            try:
                data = self.fetch_steam_preview(item['preview'])
            except Exception as e:
                self.GLib.idle_add(self.set_steam_preview_error, str(e), generation)
                return
            self.GLib.idle_add(self.set_card_image, card, data, generation)

        threading.Thread(target=fetch, daemon=True).start()

    def fetch_steam_preview(self, url):
        request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
        with urllib.request.urlopen(request, timeout=20) as response:
            data = response.read(8 * 1024 * 1024 + 1)
        if len(data) > 8 * 1024 * 1024:
            raise ValueError('Preview too large')
        return data

    def set_steam_preview_error(self, message, generation):
        if generation == self.steam_result_generation:
            self.steam_browser_status.set_text(
                tr('No se pudo cargar una vista previa: {error}', error=message)
            )
        return False

    def set_card_image(self, card, data, generation):
        if generation != self.steam_result_generation:
            return False
        try:
            self.set_bounded_preview_image(card.preview_area, data, 160, 120)
        except self.GLib.Error as error:
            self.set_steam_preview_error(str(error), generation)
            return False
        return False

    def on_steam_workshop_selection_changed(self, flow):
        selected = flow.get_selected_children()
        if not selected:
            self.clear_steam_workshop_selection()
            return
        card = selected[0].get_child()
        item = card.workshop_item
        self.selected_steam_item = item
        self.steam_detail_title.set_text(item['title'])
        wallpaper_type = item.get('wallpaper_type', 'Video')
        type_labels = {'Web': tr('Web (HTML/JS)'), 'Video': tr('V\u00eddeo'), 'Scene': tr('Escena (WebGL)'), 'Audio': tr('Audio')}
        self.steam_detail_type.set_text(type_labels.get(wallpaper_type, wallpaper_type))
        description = item.get('description')
        self.steam_detail_description.set_text(
            description.strip()
            if isinstance(description, str) and description.strip()
            else tr('Sin descripci\u00f3n disponible.')
        )

        stats = []
        subscribers = item.get('subscriptions')
        if isinstance(subscribers, int) and subscribers >= 0:
            stats.append(tr('Suscriptores: {count}', count=subscribers))
        file_size = item.get('file_size')
        if isinstance(file_size, int) and file_size > 0:
            stats.append(tr('Tama\u00f1o: {size}', size=self.format_cache_size(file_size)))
        views = item.get('views')
        if isinstance(views, int) and views > 0:
            stats.append(tr('Vistas: {count}', count=views))
        favorited = item.get('favorited')
        if isinstance(favorited, int) and favorited > 0:
            stats.append(tr('Favoritos: {count}', count=favorited))
        self.steam_detail_stats.set_text('\n'.join(stats))
        tags = item.get('tags', [])
        self.steam_detail_tags.set_text(
            tr('Etiquetas: {tags}', tags=', '.join(tags)) if tags else ''
        )

        self.stop_preview_area(self.steam_detail_preview)
        self.steam_detail_preview_item_id = None
        animation = getattr(card.preview_area, 'preview_animation', None)
        preview_data = getattr(card.preview_area, 'preview_data', None)
        if animation is not None:
            self.steam_detail_preview_item_id = item['id']
            self.set_preview_animation(self.steam_detail_preview, animation)
        elif preview_data is not None:
            self.load_steam_detail_preview(item['id'], preview_data, self.steam_result_generation)
        else:
            self.steam_detail_preview.queue_draw()

        installed = self.refresh_wallpaper_engine_state()
        has_session_id = bool(self.steam_cookies.get('sessionid'))
        self.steam_detail_subscribe_button.set_label(tr('Suscribirse'))
        self.steam_detail_subscribe_button.set_sensitive(installed and has_session_id)
        self.steam_detail_subscribe_button.set_tooltip_text(
            tr('Instala Wallpaper Engine para suscribirte desde Xalive.')
            if not installed
            else tr(
                'Steam a\u00fan no proporcion\u00f3 un identificador de sesi\u00f3n; actualiza Workshop.'
            )
            if not has_session_id
            else ''
        )
        self.steam_browse_stack.set_visible_child_name('details')

    def clear_steam_workshop_selection(self):
        self.selected_steam_item = None
        self.steam_detail_preview_item_id = None
        self.stop_preview_area(self.steam_detail_preview)
        self.steam_detail_preview.preview_pixbuf = None
        self.steam_detail_preview.preview_animation = None
        self.steam_detail_preview.preview_iter = None
        self.steam_detail_preview.queue_draw()
        self.steam_detail_title.set_text('')
        self.steam_detail_type.set_text('')
        self.steam_detail_description.set_text('')
        self.steam_detail_stats.set_text('')
        self.steam_detail_tags.set_text('')
        self.steam_detail_subscribe_button.set_label(tr('Suscribirse'))
        self.steam_detail_subscribe_button.set_sensitive(False)

    def on_steam_detail_subscribe_clicked(self, button):
        if self.selected_steam_item is not None:
            self.on_steam_subscribe_clicked(button, self.selected_steam_item)

    def on_steam_detail_back_clicked(self, _button):
        self.clear_steam_workshop_selection()
        self.steam_browse_stack.set_visible_child_name('gallery')

    def on_card_subscribe(self, _button, item):
        self.on_steam_subscribe_clicked(_button, item)

    def on_steam_subscribe_clicked(self, button, item):
        if not self.steam_cookies.get('steamLoginSecure') or not self.steam_cookies.get('sessionid'):
            self.steam_browser_status.set_text(tr('Inicia sesión en Steam Workshop primero.'))
            self.steam_browser_status.show()
            return

        item_id = item.get('id', '')
        if not item_id.isdigit():
            self.steam_browser_status.set_text(tr('ID de workshop inválido.'))
            self.steam_browser_status.show()
            return

        button.set_sensitive(False)
        button.set_label(tr('Suscribiendo...'))
        self.steam_browser_status.set_text(tr('Suscribiendo a workshop {id}...', id=item_id))
        self.steam_browser_status.show()

        def work():
            try:
                from sources.steamweb import (
                    launch_wallpaper_engine_for_workshop,
                    subscribe_workshop_item,
                )
                subscribe_workshop_item(item_id, self.steam_cookies)
                launch_wallpaper_engine_for_workshop()
                self.GLib.idle_add(self.on_subscribe_done, button, item, None)
            except Exception as e:
                self.GLib.idle_add(self.on_subscribe_done, button, item, str(e))

        threading.Thread(target=work, daemon=True).start()

    def on_subscribe_done(self, button, item, error):
        button.set_sensitive(True)
        button.set_label(tr('Suscribirse'))
        if error:
            self.steam_browser_status.set_text(tr('Error al suscribirse: {error}', error=error))
        else:
            self.steam_browser_status.set_text(tr('Suscrito. Steam descargará el wallpaper.'))
            # Refresh subscribed list
            self.reload_subscribed()
            self.refresh_wallpaper_engine_state()
        return False

    def format_cache_size(self, size):
        if size < 1024:
            return f'{size} B'
        elif size < 1024 * 1024:
            return f'{size // 1024} KB'
        else:
            return f'{size // (1024 * 1024)} MB'

    # ==================== Steam Workshop backend ====================

    def is_wallpaper_engine_installed(self):
        return any(
            (Path(lib) / 'steamapps' / f'appmanifest_{WALLPAPER_ENGINE_ID}.acf').is_file()
            for lib in self.steam_libraries()
        )

    def steam_libraries(self):
        roots = []
        for root in STEAM_ROOTS:
            base = Path(root).expanduser()
            if (base / 'steamapps').is_dir():
                roots.append(base)
        roots.extend(self._mounted_libraries())
        for folder in extra_roots:
            root = self._library_root(folder)
            if root:
                roots.append(root)
        for base in list(roots):
            try:
                text = (base / 'steamapps' / 'libraryfolders.vdf').read_text(errors='replace')
            except OSError:
                continue
            roots.extend(
                Path(path)
                for path in re.findall(r'"path"\s+"([^"]+)"', text)
                if (Path(path) / 'steamapps').is_dir()
            )
        unique = []
        for root in roots:
            try:
                resolved = root.resolve()
            except OSError:
                continue
            if resolved not in unique:
                unique.append(resolved)
        return unique

    def _library_root(self, path):
        path = Path(path).expanduser()
        for candidate in (path, *path.parents)[:6]:
            if candidate.name == 'steamapps' and candidate.is_dir():
                return candidate.parent
            if (candidate / 'steamapps').is_dir():
                return candidate
        return None

    def _mounted_libraries(self):
        found = []
        user = os.environ.get('USER', '')
        bases = [Path(parent) for parent in ('/mnt',)]
        for parent in ('/media', '/run/media'):
            bases.append(Path(parent) / user)
            bases.append(Path(parent))
        for base in bases:
            try:
                drives = [entry for entry in base.iterdir() if entry.is_dir()]
            except OSError:
                continue
            for drive in drives:
                for name in LIBRARY_NAMES:
                    candidate = drive / name if name else drive
                    if (candidate / 'steamapps').is_dir():
                        found.append(candidate)
        return found

    def workshop_videos(self):
        found = []
        for library in self.steam_libraries():
            content = library / 'steamapps' / 'workshop' / 'content' / WALLPAPER_ENGINE_ID
            try:
                folders = sorted(p for p in content.iterdir() if p.is_dir())
            except OSError:
                continue
            for folder in folders:
                try:
                    project = json.loads((folder / 'project.json').read_text(encoding='utf-8'))
                except (OSError, ValueError):
                    continue
                if not isinstance(project, dict) or str(project.get('type', '')).lower() != 'video':
                    continue
                name = project.get('file')
                if not isinstance(name, str) or not name:
                    continue
                video = (folder / name).resolve()
                if folder.resolve() not in video.parents or not video.is_file():
                    continue
                title = project.get('title')
                found.append((video, title if isinstance(title, str) and title else folder.name))
        return found

    def is_wallpaper_engine_installed(self):
        return any(
            (lib / 'steamapps' / f'appmanifest_{WALLPAPER_ENGINE_ID}.acf').is_file()
            for lib in self.steam_libraries()
        )

    def _is_steam_image_host(self, host):
        return (
            host.endswith('.steamusercontent.com')
            or host == 'steamusercontent.com'
            or host.endswith('.steamstatic.com')
            or host == 'steamstatic.com'
        )
