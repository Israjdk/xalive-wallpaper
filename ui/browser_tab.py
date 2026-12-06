"""Browser tab for Xalive Wallpaper (download from web)."""

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Gio', '2.0')
gi.require_version('GLib', '2.0')
gi.require_version('Pango', '1.0')
gi.require_version('WebKit2', '4.1')

import concurrent.futures
import hashlib
import os
import re
import shutil
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from gi.repository import Gtk, Pango, Gdk, GdkPixbuf, Gio, GLib, WebKit2

from core.i18n import tr
from sources import (
    BROWSER_SITES,
    SOURCES,
    WEB_SOURCES,
    VIDEO_TYPES,
    WebGuard,
    adblock_rules_json,
    download_file,
    fetch_preview,
)

THUMB_WIDTH = 112
THUMB_HEIGHT = 84
GALLERY_THUMB_WIDTH = 164
GALLERY_THUMB_HEIGHT = 92
THUMB_CACHE = Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache')) / 'xalive' / 'thumbs'
PREVIEW_CACHE = THUMB_CACHE.parent / 'previews'
PREVIEW_CACHE_LIMIT = 128 * 1024 * 1024
PREVIEW_DATA_LIMIT = 8 * 1024 * 1024
PREVIEW_CACHE_LOCK = threading.Lock()


class BrowserTab:
    """Browser tab for downloading wallpapers from web."""

    def __init__(self, Gtk, Pango, GLib, GdkPixbuf, preferences, controller):
        self.Gtk = Gtk
        self.Pango = Pango
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.preferences = preferences
        self.controller = controller

        self.widget = self._build_widget()
        self.gallery_loaded = False
        self.gallery_generation = 0
        self.gallery_page = 1
        self.gallery_seen = set()
        self.thumb_pool = concurrent.futures.ThreadPoolExecutor(max_workers=4)

    def _build_widget(self):
        self.browser_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.browser_box.set_border_width(4)
        self.browser_box.get_style_context().add_class('browser-page')

        self.browser_stack = Gtk.Stack()
        switcher = Gtk.StackSwitcher()
        switcher.set_stack(self.browser_stack)
        switcher.set_halign(Gtk.Align.CENTER)
        self.browser_box.pack_start(switcher, False, False, 0)
        self.browser_box.pack_start(self.browser_stack, True, True, 0)

        self.build_gallery_page()
        self.build_web_page()

        self.browser_hint = Gtk.Label(
            label=tr('Las descargas se guardan sin modificar en la carpeta de la biblioteca.')
        )
        self.browser_hint.set_xalign(0)
        self.browser_hint.set_line_wrap(True)
        self.browser_box.pack_start(self.browser_hint, False, False, 0)

        self.downloads_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        self.browser_box.pack_start(self.downloads_box, False, False, 0)

        self.browser_stack.connect('notify::visible-child', self.on_stack_page)
        self.widget = self.browser_box
        return self.browser_box

    def build_gallery_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        page.get_style_context().add_class('gallery-page')
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.source_combo = Gtk.ComboBoxText()
        for source in SOURCES + WEB_SOURCES:
            self.source_combo.append_text(source.name)
        self.source_combo.set_active(0)
        self.source_combo.connect('changed', lambda *_: self.reload_gallery())
        bar.pack_start(self.source_combo, False, False, 0)

        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text(tr('Buscar wallpapers\u2026'))
        self.search_entry.connect('activate', lambda *_: self.reload_gallery())
        bar.pack_start(self.search_entry, True, True, 0)

        search_button = Gtk.Button(label=tr('Buscar'))
        search_button.get_style_context().add_class('suggested-action')
        search_button.connect('clicked', lambda *_: self.reload_gallery())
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
        self.more_button = Gtk.Button(label=tr('Cargar m\u00e1s'))
        self.more_button.connect('clicked', lambda *_: self.load_gallery_page())
        gallery_inner.pack_start(self.more_button, False, False, 0)
        scroll.add(gallery_inner)
        page.pack_start(scroll, True, True, 0)

        self.gallery_status = Gtk.Label()
        self.gallery_status.set_xalign(0)
        self.gallery_status.set_line_wrap(True)
        page.pack_start(self.gallery_status, False, False, 0)

        self.browser_stack.add_titled(page, 'gallery', tr('Explorar'))

    def build_web_page(self):
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        self.back_button = Gtk.Button.new_from_icon_name(
            'go-previous-symbolic', Gtk.IconSize.BUTTON
        )
        self.forward_button = Gtk.Button.new_from_icon_name('go-next-symbolic', Gtk.IconSize.BUTTON)
        self.reload_button = Gtk.Button.new_from_icon_name(
            'view-refresh-symbolic', Gtk.IconSize.BUTTON
        )
        self.back_button.connect('clicked', lambda *_: self.webview and self.webview.go_back())
        self.forward_button.connect(
            'clicked', lambda *_: self.webview and self.webview.go_forward()
        )
        self.reload_button.connect('clicked', lambda *_: self.webview and self.webview.reload())
        for button in (self.back_button, self.forward_button, self.reload_button):
            bar.pack_start(button, False, False, 0)
        self.sites_combo = Gtk.ComboBoxText()
        self.sites_combo.append_text(tr('Sitios\u2026'))
        for name, _url in BROWSER_SITES:
            self.sites_combo.append_text(name)
        self.sites_combo.set_active(0)
        self.sites_combo.connect('changed', self.on_site_selected)
        bar.pack_start(self.sites_combo, False, False, 0)
        self.url_entry = Gtk.Entry()
        self.url_entry.set_placeholder_text(tr('Direcci\u00f3n o texto a buscar'))
        self.url_entry.connect('activate', self.on_url_activate)
        bar.pack_start(self.url_entry, True, True, 0)
        page.pack_start(bar, False, False, 0)

        self.web_holder = Gtk.Box()
        self.web_holder.set_size_request(-1, 190)
        page.pack_start(self.web_holder, True, True, 0)
        self.browser_stack.add_titled(page, 'browser', tr('Navegador'))

    def on_stack_page(self, stack, _param):
        if stack.get_visible_child_name() == 'browser' and not hasattr(self, 'webview'):
            self.create_webview()

    def ensure_web(self):
        if getattr(self, 'web_context', None) is not None:
            return True
        return self.create_webview()

    def create_webview(self):
        try:
            import gi

            gi.require_version('WebKit2', '4.1')
            from gi.repository import WebKit2
        except (ImportError, ValueError):
            self.web_error = tr('Falta WebKitGTK: instala gir1.2-webkit2-4.1 o gir1.2-webkit2-4.0')
            self.browser_hint.set_text(self.web_error)
            return False

        data_dir = (
            Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share'))
            / 'xalive'
            / 'web'
        )
        manager = WebKit2.WebsiteDataManager(
            base_data_directory=str(data_dir), base_cache_directory=str(THUMB_CACHE.parent / 'web')
        )
        self.web_context = WebKit2.WebContext.new_with_website_data_manager(manager)
        self.web_context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)
        self.web_context.connect('download-started', self.on_download_started)
        self.web_content = WebKit2.UserContentManager()
        store = WebKit2.UserContentFilterStore.new(str(THUMB_CACHE.parent / 'filters'))
        store.save(
            'ads',
            self.GLib.Bytes.new(adblock_rules_json().encode()),
            None,
            self.on_filter_saved,
            store,
        )
        self.webview, self.guard = self.new_web_view()
        self.webview.connect('notify::uri', self.on_web_uri_changed)
        self.webview.connect('load-changed', self.on_web_load_changed)
        self.web_holder.pack_start(self.webview, True, True, 0)
        self.webview.show()
        self.guard.navigate(self.webview, BROWSER_SITES[0][1])
        return True

    def new_web_view(self):
        import gi

        gi.require_version('WebKit2', '4.1')
        from gi.repository import WebKit2

        view = WebKit2.WebView(web_context=self.web_context, user_content_manager=self.web_content)
        guard = WebGuard(WebKit2, self.GLib)
        guard.attach(view)
        return view, guard

    def on_filter_saved(self, store, result, _data=None):
        try:
            self.web_content.add_filter(store.save_finish(result))
        except self.GLib.Error as error:
            print(f'Could not load ad-blocking rules: {error}', file=sys.stderr)

    def on_site_selected(self, combo):
        index = combo.get_active() - 1
        if index >= 0 and hasattr(self, 'webview'):
            self.guard.navigate(self.webview, BROWSER_SITES[index][1])
        combo.handler_block_by_func(self.on_site_selected)
        combo.set_active(0)
        combo.handler_unblock_by_func(self.on_site_selected)

    def on_url_activate(self, entry):
        text = entry.get_text().strip()
        if not text or not hasattr(self, 'webview'):
            return
        if ' ' in text or '.' not in text:
            uri = 'https://duckduckgo.com/?q=' + urllib.parse.quote_plus(text)
        elif '://' not in text:
            uri = 'https://' + text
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

    def on_download_started(self, _context, download):
        state = {'entry': None, 'helper': None}
        download.connect('decide-destination', self.on_decide_destination, state)
        download.connect('received-data', self.on_download_progress, state)
        download.connect('finished', self.on_download_finished, state)
        download.connect('failed', self.on_download_failed, state)

    def on_decide_destination(self, download, suggested, state):
        folder = self.download_folder()
        if folder is None:
            download.cancel()
            self.gallery_status.set_text(
                tr('Elige primero una carpeta en la pesta\u00f1a Biblioteca.')
            )
            return True
        target = self.unique_target(folder, suggested or 'wallpaper.mp4')
        download.set_destination(target.as_uri())
        if state['entry'] is None:
            state['entry'] = self.new_download_row(target.name, download.cancel)
        return True

    def on_download_progress(self, download, _length, state):
        if state['entry'] is None:
            return
        fraction = download.get_estimated_progress()
        state['entry'][1].set_fraction(fraction)
        state['entry'][1].set_text(f'{int(fraction * 100)} %')

    def finish_web_download(self, state, text, ok):
        if state['entry'] is not None:
            self.end_download_row(state['entry'], text, ok)
        if state['helper'] is not None:
            self.close_helper(state['helper'])

    def on_download_finished(self, _download, state):
        self.finish_web_download(state, tr('Completado'), True)
        if hasattr(self, 'library_tab'):
            self.library_tab.reload_library()

    def on_download_failed(self, download, _error, state):
        self.finish_web_download(state, 'Cancelado o fallido', False)
        destination = download.get_destination()
        if destination:
            try:
                Path(self.GLib.filename_from_uri(destination)[0]).unlink(missing_ok=True)
            except (OSError, self.GLib.Error):
                pass

    # ==================== Gallery ====================

    def current_source(self):
        all_sources = SOURCES + WEB_SOURCES
        return all_sources[self.source_combo.get_active()]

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
        self.gallery_status.set_text(tr('Cargando\u2026'))

        def work():
            try:
                # Pass cookies for Steam Workshop search
                cookies = getattr(self, 'steam_cookies', None)
                if hasattr(source, 'search'):
                    import inspect
                    sig = inspect.signature(source.search)
                    if 'cookies' in sig.parameters:
                        items = source.search(query, page, cookies=cookies)
                    else:
                        items = source.search(query, page)
                else:
                    items = source.search(query, page)
                error = None
            except Exception as exc:
                items, error = [], str(exc)
            self.GLib.idle_add(self.show_gallery_items, items, error, generation)

        threading.Thread(target=work, daemon=True).start()

    def show_gallery_items(self, items, error, generation):
        if generation != self.gallery_generation:
            return False
        self.more_button.set_sensitive(True)
        if error:
            self.gallery_status.set_text(tr('No se pudo cargar: {error}', error=error))
            return False
        fresh = [item for item in items if item.page not in self.gallery_seen]
        for item in fresh:
            self.gallery_seen.add(item.page)
            self.gallery_flow.add(self.create_card(item, generation))
        self.gallery_flow.show_all()
        self.gallery_page += 1
        self.more_button.set_visible(bool(fresh))
        self.gallery_status.set_text('' if fresh else tr('No hay m\u00e1s resultados.'))
        return False

    def create_card(self, item, generation):
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class('wallpaper-card')
        card.set_border_width(3)
        image = self.create_preview_area(GALLERY_THUMB_WIDTH, GALLERY_THUMB_HEIGHT)
        card.pack_start(image, False, False, 0)
        title = Gtk.Label(label=item.title)
        title.set_max_width_chars(22)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.set_tooltip_text(item.title)
        card.pack_start(title, False, False, 0)
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        row.set_halign(Gtk.Align.CENTER)
        if item.detail:
            detail = Gtk.Label(label=item.detail)
            detail.get_style_context().add_class('dim-label')
            row.pack_start(detail, False, False, 0)
        button = Gtk.Button(label=tr('Descargar'))
        button.connect('clicked', self.on_card_download, item)
        row.pack_start(button, False, False, 0)
        card.pack_start(row, False, False, 0)

        def fetch_thumb():
            if generation != self.gallery_generation:
                return
            try:
                data = self.cached_preview_data(
                    item.thumb,
                    lambda: fetch_preview(item.thumb),
                    self.preferences.data['preview_cache'],
                )
            except (OSError, ValueError, RuntimeError) as error:
                self.GLib.idle_add(self.set_gallery_preview_error, str(error), generation)
                return
            self.GLib.idle_add(self.set_card_image, image, data, generation)

        self.thumb_pool.submit(fetch_thumb)
        return card

    def set_gallery_preview_error(self, message, generation):
        if generation == self.gallery_generation:
            self.gallery_status.set_text(
                tr('No se pudo cargar una vista previa: {error}', error=message)
            )
        return False

    def set_card_image(self, image, data, generation):
        if generation != self.gallery_generation:
            return False
        try:
            self.set_bounded_preview_image(image, data, GALLERY_THUMB_WIDTH, GALLERY_THUMB_HEIGHT)
        except self.GLib.Error as error:
            self.set_gallery_preview_error(str(error), generation)
            return False
        self.schedule_preview_cache_status()
        return False

    def cached_preview_data(self, url, loader, enabled=True, cache_dir=PREVIEW_CACHE):
        cache_path = cache_dir / (hashlib.sha256(url.encode('utf-8')).hexdigest() + '.bin')
        if enabled:
            with PREVIEW_CACHE_LOCK:
                try:
                    data = cache_path.read_bytes()
                except FileNotFoundError:
                    pass
                else:
                    if len(data) > PREVIEW_DATA_LIMIT:
                        raise ValueError('Cached preview is too large')
                    os.utime(cache_path, None)
                    return data

        data = loader()
        if not isinstance(data, bytes):
            raise ValueError('Preview loader returned invalid data')
        if len(data) > PREVIEW_DATA_LIMIT:
            raise ValueError('Preview image is too large to cache')
        if enabled:
            with PREVIEW_CACHE_LOCK:
                cache_dir.mkdir(parents=True, exist_ok=True)
                temporary = cache_path.with_name(
                    f'.{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp'
                )
                try:
                    temporary.write_bytes(data)
                    os.replace(temporary, cache_path)
                    self._trim_preview_cache(cache_dir)
                finally:
                    temporary.unlink(missing_ok=True)
        return data

    def _trim_preview_cache(self, cache_dir):
        files = [
            entry for entry in cache_dir.iterdir() if entry.is_file() and not entry.is_symlink()
        ]
        size = sum(entry.stat().st_size for entry in files)
        for entry in sorted(files, key=lambda path: path.stat().st_atime_ns):
            if size <= PREVIEW_CACHE_LIMIT:
                break
            size -= entry.stat().st_size
            entry.unlink()

    def schedule_preview_cache_status(self):
        if self.preview_cache_status_source is None:
            self.preview_cache_status_source = self.GLib.timeout_add(
                500, self.refresh_preview_cache_status
            )

    def refresh_preview_cache_status(self):
        self.preview_cache_status_source = None
        size = self.preview_cache_size()
        if size < 1024:
            text = f'{size} {tr("KB")}'
        elif size < 1024 * 1024:
            text = f'{size // 1024} {tr("MB")}'
        else:
            text = f'{size // (1024 * 1024)} {tr("MB")}'
        state = tr('activada') if self.preferences.data['preview_cache'] else tr('desactivada')
        self.preview_cache_status.set_text(f'{text} \u00b7 {state}')
        return False

    def preview_cache_size(self, cache_dir=PREVIEW_CACHE, extra_dirs=()):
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

    def clear_preview_cache(self, cache_dir=PREVIEW_CACHE, extra_dirs=()):
        with PREVIEW_CACHE_LOCK:
            for directory in (cache_dir, *extra_dirs):
                if directory.exists():
                    shutil.rmtree(directory)

    def on_card_download(self, _button, item):
        folder = self.download_folder()
        if folder is None:
            self.gallery_status.set_text(
                tr('Elige primero una carpeta en la pesta\u00f1a Biblioteca.')
            )
            return
        all_sources = SOURCES + WEB_SOURCES
        source = next(s for s in all_sources if s.name == item.source)
        if hasattr(source, 'needs_browser') and source.needs_browser:
            self.start_helper_download(item)
        elif source.name == 'Steam Workshop (Web)':
            self.start_steam_web_download(item)
        else:
            self.start_direct_download(source, item, folder)

    def download_folder(self):
        folder = self.preferences.data['library_folder']
        if folder and Path(folder).is_dir():
            return Path(folder)
        return None

    def start_direct_download(self, source, item, folder):
        cancel_flag = threading.Event()
        entry = self.new_download_row(item.title, cancel_flag.set)
        bar = entry[1]

        def progress(done, total):
            fraction = done / total if total else 0
            text = f'{int(fraction * 100)} %' if total else f'{done // 1048576} MB'
            self.GLib.idle_add(self.update_bar, bar, fraction, text)

        def work():
            try:
                url = source.resolve(item)
                target = download_file(url, folder, progress, cancel_flag.is_set, referer=item.page)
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
            self.end_download_row(entry, tr('Completado'), True)
            if hasattr(self, 'library_tab'):
                self.library_tab.reload_library()
        return False

    def start_steam_web_download(self, item):
        """Download a Steam Workshop web wallpaper by subscribing via Steam."""
        if not self.ensure_web():
            self.gallery_status.set_text(self.web_error or '')
            return

        # Check if user is authenticated with Steam
        if not hasattr(self, 'steam_cookies') or not self.steam_cookies.get('steamLoginSecure'):
            self.gallery_status.set_text(tr('Inicia sesión en Steam Workshop primero.'))
            return

        entry = self.new_download_row(item.title, lambda: None)
        bar = entry[1]
        bar.set_text(tr('Suscribiendo...'))

        def work():
            try:
                from sources.steamweb import subscribe_workshop_item, launch_wallpaper_engine_for_workshop
                subscribe_workshop_item(item.page.split('/')[-1], self.steam_cookies)
                self.GLib.idle_add(self.steam_subscribe_done, entry, item, None)
                # Launch Wallpaper Engine to process the subscription
                launch_wallpaper_engine_for_workshop()
            except Exception as exc:
                self.GLib.idle_add(self.steam_subscribe_done, entry, item, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def steam_subscribe_done(self, entry, item, error):
        if error:
            self.end_download_row(entry, tr('Error: {error}', error=error), False)
        else:
            self.end_download_row(entry, tr('Suscrito. Steam descargará el wallpaper.'), True)
            # Refresh workshop tab if available
            if hasattr(self, 'workshop_tab'):
                self.workshop_tab.reload_workshop()

    def start_helper_download(self, item):
        if not hasattr(self, 'webview') or self.webview is None:
            if not self.load_webkit():
                self.gallery_status.set_text(self.web_error or '')
                return
            self.create_webview()
        view, guard = self.new_web_view()
        window = self.Gtk.OffscreenWindow()
        window.set_default_size(1000, 700)
        window.add(view)
        window.show_all()
        state = {
            'view': view,
            'window': window,
            'item': item,
            'clicks': 0,
            'started': False,
            'timer': None,
            'entry': self.new_download_row(item.title, lambda: self.cancel_helper(state)),
        }
        self.helpers = getattr(self, 'helpers', {})
        self.helpers[view] = state
        view.connect('load-changed', self.on_helper_loaded, state)
        guard.navigate(view, item.page)
        state['timer'] = self.GLib.timeout_add_seconds(4, self.helper_tick, state)
        state['deadline'] = self.GLib.timeout_add_seconds(45, self.helper_timeout, state)

    def on_helper_loaded(self, view, event, state):
        if event == self.web_modules.LoadEvent.FINISHED:
            state['loaded'] = True

    def helper_tick(self, state):
        if state['view'] not in getattr(self, 'helpers', {}) or state['started']:
            state['timer'] = None
            return False
        if state.get('loaded') and state['clicks'] < 4:
            state['clicks'] += 1
            state['view'].run_javascript(
                "var b=document.getElementById('moe-download'); if(b){b.click();}",
                None,
                None,
                None,
                None,
            )
        return True

    def helper_timeout(self, state):
        state['deadline'] = None
        if not state['started']:
            self.close_helper(state, tr('No se pudo iniciar la descarga'))
        return False

    def close_helper(self, state, text=None):
        view = state['view']
        if self.helpers.pop(view, None) is None:
            return
        for key in ('timer', 'deadline'):
            if state.get(key):
                self.GLib.source_remove(state[key])
                state[key] = None
        if text:
            self.end_download_row(state['entry'], text, False)
        state['window'].destroy()

    def cancel_helper(self, state):
        download = state.get('download')
        if download is not None:
            download.cancel()
        else:
            self.close_helper(state, tr('Cancelado'))

    def new_download_row(self, name, on_cancel):
        row = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=8)
        label = self.Gtk.Label(label=name)
        label.set_xalign(0)
        label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        label.set_max_width_chars(28)
        bar = self.Gtk.ProgressBar()
        bar.set_hexpand(True)
        bar.set_show_text(True)
        bar.set_text(tr('Preparando\u2026'))
        cancel = self.Gtk.Button(label=tr('Cancelar'))
        cancel.connect('clicked', lambda *_: on_cancel())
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

    def load_webkit(self):
        import gi

        try:
            gi.require_version('WebKit2', '4.1')
            from gi.repository import WebKit2

            self.web_modules = WebKit2
        except (ImportError, ValueError):
            self.web_error = tr('Falta WebKitGTK: instala gir1.2-webkit2-4.1 o gir1.2-webkit2-4.0')
            return False
        return True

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

    def set_preview_pixbuf(self, image, pixbuf):
        self.stop_preview_area(image)
        image.preview_pixbuf = pixbuf
        image.preview_animation = None
        image.preview_iter = None
        image.queue_draw()

    # Helper methods for unique target and download file (from sources.base)
    def unique_target(self, folder, name):
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name).strip('. ') or 'wallpaper.mp4'
        target = Path(folder) / name
        counter = 1
        while target.exists():
            target = Path(folder) / f'{Path(name).stem} ({counter}){Path(name).suffix}'
            counter += 1
        return target

    def download_file(self, url, folder, progress, cancelled, referer=None):
        import urllib.parse

        headers = {'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Xalive/1.0'}
        if referer:
            headers['Referer'] = referer
        request = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            mime = (response.headers.get_content_type() or '').lower()
            if not mime.startswith(VIDEO_TYPES):
                raise RuntimeError(tr('El enlace no devolvi\u00f3 un video.'))
            name = (
                response.headers.get_filename()
                or Path(urllib.parse.unquote(urllib.parse.urlparse(response.geturl()).path)).name
            )
            target = self.unique_target(folder, name)
            partial = target.with_name(target.name + '.part')
            total = int(response.headers.get('Content-Length') or 0)
            done = 0
            try:
                with open(partial, 'wb') as out:
                    while True:
                        if cancelled():
                            raise RuntimeError('Cancelado')
                        chunk = response.read(256 * 1024)
                        if not chunk:
                            break
                        out.write(chunk)
                        done += len(chunk)
                        progress(done, total)
                partial.replace(target)
            except BaseException:
                partial.unlink(missing_ok=True)
                raise
        return target
