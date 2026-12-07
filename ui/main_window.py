"""Main window for Xalive Wallpaper."""

from pathlib import Path

from gi.repository import Gtk, Pango

from core.i18n import tr
from core.preferences import WallpaperPreferences
from core.wallpaper import WallpaperController

from .browser_tab import BrowserTab
from .library_tab import LibraryTab
from .settings_tab import SettingsTab
from .workshop_tab import WorkshopTab


class MainWindow:
    """Main application window."""

    def __init__(
        self,
        Gtk,
        Gdk,
        GdkX11,
        Gio,
        GLib,
        GdkPixbuf,
        Pango,
        display,
        mpv_path: str,
        background: bool = False,
    ):
        self.Gtk = Gtk
        self.Gdk = Gdk
        self.GdkX11 = GdkX11
        self.Gio = Gio
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.Pango = Pango
        self.display = display
        self.mpv_path = mpv_path
        self.background = background
        self.video = None

        self.preferences = WallpaperPreferences()
        self.controller = WallpaperController(
            Gtk, Gdk, GdkX11, Gio, GLib, GdkPixbuf, Pango, display, mpv_path
        )
        self.controller.XfceIconLayer = self._import_xfce_icon_layer()

        self.controller.on_stopped = self.on_stopped
        self.controller.on_error = self.show_error
        self.controller.on_desktop_changed = self.on_desktop_changed
        self.controller.on_layout_changed = self.reload_monitors

        self._init_ui()
        self._init_controller()

        if not background:
            self.window.show_all()

    def _import_xfce_icon_layer(self):
        from core.icons import XfceIconLayer

        return XfceIconLayer

    def _init_ui(self):
        self.window = Gtk.Window(title='Xalive Wallpaper')
        self.window.set_icon_name('video-display')
        self.window.set_default_size(1080, 640)
        self.window.set_resizable(True)
        self.window.set_position(Gtk.WindowPosition.CENTER)
        self.window.get_style_context().add_class('xalive-window')
        self.window.add_events(self.Gdk.EventMask.KEY_PRESS_MASK)
        self.window.connect('delete-event', self.on_close)
        self.window.connect('key-press-event', self.on_window_key_press)

        self._apply_theme()

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        root.set_border_width(0)
        root.set_hexpand(True)
        root.set_halign(Gtk.Align.FILL)
        root.get_style_context().add_class('xalive-root')
        self.window.add(root)

        # File selection area
        file_box = self._create_file_box()
        root.pack_start(file_box, False, False, 0)

        # Main layout
        main_grid = Gtk.Grid(column_spacing=4)
        main_grid.set_hexpand(True)
        main_grid.set_halign(Gtk.Align.FILL)

        # Left sidebar
        left_panel = self._create_sidebar()
        main_grid.attach(left_panel, 0, 0, 1, 1)

        # Main content stack
        self.main_stack = Gtk.Stack()
        self.main_stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.main_stack.set_transition_duration(140)
        self.main_stack.set_hexpand(True)
        self.main_stack.set_vexpand(True)
        main_grid.attach(self.main_stack, 1, 0, 1, 1)

        root.pack_start(main_grid, True, True, 0)

        # Status bar
        self.status = Gtk.Label()
        self.status.set_xalign(0)
        self.status.set_line_wrap(False)
        self.status.set_ellipsize(Pango.EllipsizeMode.END)
        self.status.set_hexpand(True)
        self.status.get_style_context().add_class('status-bar')
        bottom = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bottom.pack_start(self.status, True, True, 0)
        root.pack_end(bottom, False, False, 0)

    def _apply_theme(self):
        theme = self.Gtk.CssProvider()
        theme.load_from_data(b"""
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
            window.xalive-window .workshop-filter-panel {
                background-color: #101012;
                border: 1px solid #28282e;
                border-radius: 12px;
                padding: 8px;
            }
            window.xalive-window button.tag-toggle {
                min-width: 24px;
                min-height: 22px;
                padding: 1px 6px;
                font-size: 0.85em;
            }
            window.xalive-window button.tag-include.tag-active {
                background-color: #2d6a4f;
                border-color: #52b788;
                color: #ffffff;
            }
            window.xalive-window button.tag-exclude.tag-active {
                background-color: #7f1d1d;
                border-color: #ef4444;
                color: #ffffff;
            }
            window.xalive-window button.filter-chip {
                padding: 2px 8px;
                font-size: 0.85em;
                border-radius: 10px;
                background-color: #1f1f26;
                border: 1px solid #3c3c4a;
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
            window.xalive-window .thumb-title {
                font-size: 0.94em;
            }
            window.xalive-window scrollbar slider {
                background-color: #45454e;
                border-radius: 8px;
            }
        """)
        self.Gtk.StyleContext.add_provider_for_screen(
            self.window.get_screen(), theme, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _create_file_box(self):
        file_box = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=6)
        file_box.get_style_context().add_class('selected-wallpaper')
        file_box.set_size_request(140, -1)

        self.selected_preview = self._create_preview_area(96, 96)
        self.selected_preview.set_hexpand(False)
        self.selected_preview.set_halign(self.Gtk.Align.CENTER)
        file_box.pack_start(self.selected_preview, False, False, 0)

        self.file_label = self.Gtk.Label()
        self.file_label.set_xalign(0.5)
        self.file_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.file_label.set_max_width_chars(14)
        self.file_label.set_tooltip_text(tr('Selecciona un archivo de video'))
        self.file_label.get_style_context().add_class('hero-title')
        file_box.pack_start(self.file_label, False, False, 0)

        controls = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=3)
        choose_button = self.Gtk.Button.new_from_icon_name(
            'document-open-symbolic', self.Gtk.IconSize.BUTTON
        )
        choose_button.set_tooltip_text(tr('Elegir video\u2026'))
        choose_button.connect('clicked', self.choose_video)
        controls.pack_start(choose_button, True, True, 0)

        self.previous_button = self.Gtk.Button.new_from_icon_name(
            'go-previous-symbolic', self.Gtk.IconSize.BUTTON
        )
        self.previous_button.set_tooltip_text(tr('Fondo anterior'))
        self.previous_button.connect('clicked', self.navigate_wallpapers, -1)
        controls.pack_start(self.previous_button, True, True, 0)

        self.next_button = self.Gtk.Button.new_from_icon_name(
            'go-next-symbolic', self.Gtk.IconSize.BUTTON
        )
        self.next_button.set_tooltip_text(tr('Siguiente fondo'))
        self.next_button.connect('clicked', self.navigate_wallpapers, 1)
        controls.pack_start(self.next_button, True, True, 0)

        self.stop_button = self.Gtk.Button.new_from_icon_name(
            'media-playback-stop-symbolic', self.Gtk.IconSize.BUTTON
        )
        self.stop_button.set_tooltip_text(tr('Detener fondo'))
        self.stop_button.connect('clicked', self.stop_wallpaper)
        controls.pack_start(self.stop_button, True, True, 0)

        self.apply_button = self.Gtk.Button.new_from_icon_name(
            'media-playback-start-symbolic', self.Gtk.IconSize.BUTTON
        )
        self.apply_button.set_tooltip_text(tr('Aplicar fondo'))
        self.apply_button.get_style_context().add_class('suggested-action')
        self.apply_button.connect('clicked', self.apply_wallpaper)
        controls.pack_start(self.apply_button, True, True, 0)

        file_box.pack_start(controls, False, False, 0)
        return file_box

    def _create_sidebar(self):
        left_panel = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=8)
        left_panel.set_size_request(140, -1)
        left_panel.set_halign(self.Gtk.Align.FILL)
        left_panel.set_hexpand(False)

        # File box
        file_box = self._create_file_box()
        left_panel.pack_start(file_box, False, False, 0)

        # Navigation sidebar
        sidebar = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=4)
        sidebar.set_size_request(132, -1)
        sidebar.set_halign(self.Gtk.Align.FILL)
        sidebar.get_style_context().add_class('main-navigation')

        self.main_nav_buttons = {}
        self.add_main_navigation_button(sidebar, 'library', tr('Biblioteca'), 'folder-symbolic')
        self.add_workshop_navigation_menu(sidebar)
        self.add_main_navigation_button(
            sidebar, 'settings', tr('Ajustes'), 'preferences-system-symbolic'
        )
        self.add_main_navigation_button(
            sidebar, 'download', tr('Descargar'), 'folder-download-symbolic'
        )

        left_panel.pack_start(sidebar, True, True, 0)
        return left_panel

    def add_main_navigation_button(self, sidebar, page_name, label, icon_name):
        button = self.Gtk.Button()
        button.set_relief(self.Gtk.ReliefStyle.NONE)
        button.set_halign(self.Gtk.Align.FILL)
        button.set_focus_on_click(False)
        button.get_style_context().add_class('navigation-item')
        content = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=8)
        content.pack_start(
            self.Gtk.Image.new_from_icon_name(icon_name, self.Gtk.IconSize.BUTTON), False, False, 0
        )
        text = self.Gtk.Label(label=label, xalign=0)
        text.set_hexpand(True)
        content.pack_start(text, True, True, 0)
        button.add(content)
        button.connect('clicked', self.on_main_navigation_clicked, page_name)
        sidebar.pack_start(button, False, False, 0)
        self.main_nav_buttons[page_name] = button

    def add_workshop_navigation_menu(self, sidebar):
        button = self.Gtk.MenuButton()
        button.set_relief(self.Gtk.ReliefStyle.NONE)
        button.set_halign(self.Gtk.Align.FILL)
        button.set_focus_on_click(False)
        button.get_style_context().add_class('navigation-item')
        content = self.Gtk.Box(orientation=self.Gtk.Orientation.HORIZONTAL, spacing=8)
        content.pack_start(
            self.Gtk.Image.new_from_icon_name(
                'applications-games-symbolic', self.Gtk.IconSize.BUTTON
            ),
            False,
            False,
            0,
        )
        text = self.Gtk.Label(label=tr('Workshop'), xalign=0)
        text.set_hexpand(True)
        content.pack_start(text, True, True, 0)
        button.add(content)

        menu = self.Gtk.Menu()
        menu.get_style_context().add_class('workshop-menu')
        for child_name, label in (('installed', tr('Suscritos')), ('browse', tr('Explorar'))):
            choice = self.Gtk.MenuItem(label=label)
            choice.connect('activate', self.on_workshop_navigation_choice, child_name, menu)
            menu.append(choice)
        menu.show_all()
        button.set_direction(self.Gtk.ArrowType.DOWN)
        button.set_popup(menu)
        sidebar.pack_start(button, False, False, 0)
        self.main_nav_buttons['workshop'] = button

    def _init_controller(self):
        self.controller.on_stopped = self.on_stopped
        self.controller.on_error = self.show_error
        self.controller.on_desktop_changed = self.on_desktop_changed
        self.controller.on_layout_changed = self.reload_monitors

        # Build tabs
        self.build_library_tab()
        self.build_workshop_tab()
        self.build_browser_tab()
        self.build_settings_tab()

        # Initialize
        self.update_selected_video()
        self.update_running_state()

    # ==================== Tab builders ====================

    def build_library_tab(self):
        self.library_tab = LibraryTab(
            self.Gtk, self.Pango, self.GLib, self.GdkPixbuf, self.preferences, self.controller
        )
        self.library_tab.connect_selection(self.on_library_selected)
        self.main_stack.add_titled(self.library_tab.widget, 'library', tr('Biblioteca'))
        self.main_stack.child_set_property(self.library_tab.widget, 'icon-name', 'folder-symbolic')

    def build_workshop_tab(self):
        self.workshop_tab = WorkshopTab(
            self.Gtk, self.Pango, self.GLib, self.GdkPixbuf, self.preferences, self.controller
        )
        self.workshop_tab.connect_selection(self.on_library_selected)
        self.main_stack.add_titled(self.workshop_tab.widget, 'workshop', tr('Workshop'))
        self.main_stack.child_set_property(
            self.workshop_tab.widget, 'icon-name', 'applications-games-symbolic'
        )

    def build_browser_tab(self):
        self.browser_tab = BrowserTab(
            self.Gtk, self.Pango, self.GLib, self.GdkPixbuf, self.preferences, self.controller
        )
        self.main_stack.add_titled(self.browser_tab.widget, 'download', tr('Descargar'))
        self.main_stack.child_set_property(
            self.browser_tab.widget, 'icon-name', 'folder-download-symbolic'
        )

    def build_settings_tab(self):
        self.settings_tab = SettingsTab(
            self.Gtk, self.Pango, self.GLib, self.GdkPixbuf, self.preferences, self.controller
        )
        self.main_stack.add_titled(self.settings_tab.widget, 'settings', tr('Ajustes'))
        self.main_stack.child_set_property(
            self.settings_tab.widget, 'icon-name', 'preferences-system-symbolic'
        )

    # ==================== Navigation ====================

    def on_main_navigation_clicked(self, _button, page_name):
        self.main_stack.set_visible_child_name(page_name)

    def on_workshop_navigation_choice(self, _menu_item, child_name, menu):
        self.main_stack.set_visible_child_name('workshop')
        self.workshop_tab.set_visible_child(child_name)
        if (
            child_name == 'browse'
            and not self.workshop_tab.authenticated
            and not self.workshop_tab.session_checked
            and not self.workshop_tab.session_check_pending
        ):
            self.workshop_tab.check_saved_session()
        menu.popdown()

    def on_main_page(self, stack, _param):
        stack.get_visible_child()
        active_page = stack.get_visible_child_name()
        for page_name, button in self.main_nav_buttons.items():
            style = button.get_style_context()
            if page_name == active_page:
                style.add_class('nav-active')
            else:
                style.remove_class('nav-active')
        self.update_navigation_buttons()

    def update_navigation_buttons(self):
        # Enable/disable navigation based on state
        pass

    # ==================== Wallpaper controls ====================

    def choose_video(self, _button):
        dialog = self.Gtk.FileChooserDialog(
            title=tr('Seleccionar video'),
            parent=self.window,
            action=self.Gtk.FileChooserAction.OPEN,
            buttons=(
                tr('Cancelar'),
                self.Gtk.ResponseType.CANCEL,
                tr('Seleccionar'),
                self.Gtk.ResponseType.OK,
            ),
        )
        dialog.set_current_folder(str(Path.home()))
        filter_video = self.Gtk.FileFilter()
        filter_video.set_name(tr('Archivos de video'))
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
            filter_video.add_pattern('*' + ext)
        dialog.add_filter(filter_video)
        filter_all = self.Gtk.FileFilter()
        filter_all.set_name(tr('Todos los archivos'))
        filter_all.add_pattern('*')
        dialog.add_filter(filter_all)

        response = dialog.run()
        if response == self.Gtk.ResponseType.OK:
            video = Path(dialog.get_filename())
            self.video = video
            self.update_selected_video()
        dialog.destroy()

    def apply_wallpaper(self, _button):
        if not self.video:
            self.status.set_text(tr('Primero elige un video.'))
            return
        fit = self.settings_tab.get_fit()
        audio = self.settings_tab.get_audio()
        icon_size = self.settings_tab.get_icon_size()
        try:
            self.controller.start(self.video, fit, audio, icon_size, self.preferences)
            self.status.set_text(tr('Fondo aplicado: {name}', name=self.video.name))
        except Exception as e:
            self.show_error(str(e))

    def stop_wallpaper(self, _button):
        self.controller.stop()
        self.status.set_text(tr('Fondo detenido.'))

    def navigate_wallpapers(self, _button, direction):
        # Implemented in library/workshop tabs
        pass

    def update_selected_video(self):
        if self.video:
            self.file_label.set_text(self.video.name)
            self.file_label.set_tooltip_text(str(self.video))
        else:
            self.file_label.set_text(tr('Ning\u00fan video seleccionado'))
            self.file_label.set_tooltip_text(tr('Selecciona un archivo de video'))

    def on_library_selected(self, card):
        if card is None or not hasattr(card, 'video_path'):
            return
        self.video = Path(card.video_path)
        self.update_selected_video()

    def update_running_state(self):
        running = self.controller.running
        self.apply_button.set_sensitive(not running)
        self.stop_button.set_sensitive(running)

    def on_stopped(self):
        self.update_running_state()
        self.status.set_text(tr('Fondo detenido.'))

    def show_error(self, message):
        dialog = self.Gtk.MessageDialog(
            transient_for=self.window,
            message_type=self.Gtk.MessageType.ERROR,
            buttons=self.Gtk.ButtonsType.CLOSE,
            text=message,
        )
        dialog.set_keep_above(True)
        dialog.run()
        dialog.destroy()

    def on_desktop_changed(self, desktop):
        self.workshop_tab.on_desktop_changed(desktop)
        self.library_tab.on_desktop_changed(desktop)

    def reload_monitors(self):
        self.settings_tab.reload_monitors()

    def on_close(self, *_args):
        self.controller.stop()
        return True

    def on_window_key_press(self, widget, event):
        if event.keyval == self.Gdk.KEY_F11:
            if self.window.get_window().get_state() & self.Gdk.WindowState.FULLSCREEN:
                self.window.unfullscreen()
            else:
                self.window.fullscreen()
            return True
        if (
            event.keyval == self.Gdk.KEY_Escape
            and self.window.get_window().get_state() & self.Gdk.WindowState.FULLSCREEN
        ):
            self.window.unfullscreen()
            return True
        return False

    def _create_preview_area(self, width, height):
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
