"""XFCE Desktop Icon Layer for Xalive Wallpaper."""

import contextlib
import shutil
import subprocess
from pathlib import Path

ICON_SIZE_MIN = 24
ICON_SIZE_MAX = 128


def keep_layer_visible(Gdk, GLib, window, event):
    if (
        event.changed_mask & Gdk.WindowState.ICONIFIED
        and event.new_window_state & Gdk.WindowState.ICONIFIED
    ):
        GLib.idle_add(lambda: window.deiconify() and False)
    return False


def detach_from_app(window):
    try:
        from .x11 import XProps

        props = XProps()
        xid = window.get_window().get_xid()
        props.set_cardinal(xid, '_NET_WM_PID', 1)
        props.delete(xid, 'WM_CLIENT_LEADER')
    except OSError:
        pass


class XfceIconLayer:
    style_property = '/desktop-icons/style'
    _xfdesktop_pid = None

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
            b'window.live-wallpaper-icons {'
            b' background-color: transparent; background-image: none;'
            b'}'
            b'eventbox.live-wallpaper-icon {'
            b' background-color: transparent; background-image: none;'
            b' border: none;'
            b'}'
            b'label.live-wallpaper-icon-label { font-size: 8pt; }'
        )
        self.wallpaper_windows = wallpaper_windows
        self.desktop_path = Path(
            GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DESKTOP)
            or Path.home() / 'Desktop'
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
        cls = XfceIconLayer
        if cls._xfdesktop_pid is not None:
            try:
                if Path(f'/proc/{cls._xfdesktop_pid}/comm').read_text().strip() == 'xfdesktop':
                    return True
            except OSError:
                pass
            cls._xfdesktop_pid = None
        try:
            processes = list(Path('/proc').iterdir())
        except OSError:
            return False

        for process in processes:
            if not process.name.isdigit():
                continue
            try:
                if (process / 'comm').read_text().strip() == 'xfdesktop':
                    cls._xfdesktop_pid = process.name
                    return True
            except OSError:
                continue
        return False

    @staticmethod
    def ensure_xfdesktop():
        if XfceIconLayer.xfdesktop_is_running():
            return
        executable = shutil.which('xfdesktop')
        if executable is None:
            return
        with contextlib.suppress(OSError):
            subprocess.Popen(
                [executable],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )

    @classmethod
    def available(cls):
        return shutil.which('xfconf-query') is not None and cls.xfdesktop_is_running()

    @staticmethod
    def find_xfdesktop_window(display, GdkX11):
        wmctrl = shutil.which('wmctrl')
        if wmctrl is None:
            raise RuntimeError(
                'wmctrl is required for XFCE desktop stacking '
                '(on Linux Mint: sudo apt install wmctrl).'
            )

        result = subprocess.run([wmctrl, '-l', '-x'], capture_output=True, text=True, check=False)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise RuntimeError(f'Could not inspect XFCE windows with wmctrl: {message}')

        for line in result.stdout.splitlines():
            fields = line.split(maxsplit=3)
            if len(fields) < 3 or fields[2].casefold() != 'xfdesktop.xfdesktop':
                continue
            try:
                xid = int(fields[0], 16)
            except ValueError as error:
                raise RuntimeError('wmctrl returned an invalid XFCE window ID.') from error
            window = GdkX11.X11Window.foreign_new_for_display(display, xid)
            if window is None:
                raise RuntimeError("Could not access XFCE's desktop window.")
            return window

        raise RuntimeError("Could not find XFCE's desktop window for video stacking.")

    def query_style(self):
        result = subprocess.run(
            ['xfconf-query', '-c', 'xfce4-desktop', '-p', self.style_property],
            capture_output=True,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            try:
                return int(result.stdout.strip())
            except ValueError as error:
                raise RuntimeError('XFCE returned an invalid desktop icon style.') from error

        message = (result.stderr + result.stdout).lower()
        if 'does not exist' in message or 'no existe' in message:
            return None
        raise RuntimeError(f'Could not read XFCE desktop settings: {message.strip()}')

    def set_style(self, value, create=False):
        command = ['xfconf-query', '-c', 'xfce4-desktop', '-p', self.style_property]
        if create:
            command.extend(['-n', '-t', 'int'])
        command.extend(['-s', str(value)])
        result = subprocess.run(command, capture_output=True, text=True, check=False)
        if result.returncode != 0:
            message = (result.stderr or result.stdout).strip()
            raise RuntimeError(f'Could not change XFCE desktop icon style: {message}')

    def hide_native_icons(self):
        self.original_style = self.query_style()
        self.style_was_missing = self.original_style is None
        if self.original_style != 0:
            self.set_style(0, create=self.style_was_missing)

    def restore_native_icons(self):
        try:
            current_style = self.query_style()
        except RuntimeError:
            return
        if current_style != 0:
            return

        if self.original_style is None:
            if not self.style_was_missing:
                return
            result = subprocess.run(
                ['xfconf-query', '-c', 'xfce4-desktop', '-p', self.style_property, '-r'],
                capture_output=True,
                text=True,
                check=False,
            )
        elif self.original_style != 0:
            result = subprocess.run(
                [
                    'xfconf-query',
                    '-c',
                    'xfce4-desktop',
                    '-p',
                    self.style_property,
                    '-s',
                    str(self.original_style),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
        else:
            return

        if result.returncode != 0:
            (result.stderr or result.stdout).strip()

    def desktop_app_for_path(self, path):
        if path.suffix.lower() != '.desktop':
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
                    'standard::icon', self.Gio.FileQueryInfoFlags.NONE, None
                )
                icon = info.get_icon()
            if icon is not None:
                icon_info = self.Gtk.IconTheme.get_default().lookup_by_gicon(
                    icon, size, self.Gtk.IconLookupFlags.FORCE_SIZE
                )
                if icon_info is not None:
                    return icon_info.load_icon()
        except self.GLib.Error:
            pass

        fallback = 'folder' if path.is_dir() else 'text-x-generic'
        try:
            return self.Gtk.IconTheme.get_default().load_icon(
                fallback, size, self.Gtk.IconLookupFlags.FORCE_SIZE
            )
        except self.GLib.Error:
            return None

    def refresh(self):
        try:
            current_paths = sorted(
                (path for path in self.desktop_path.iterdir() if not path.name.startswith('.')),
                key=lambda path: path.name.casefold(),
            )
        except FileNotFoundError:
            current_paths = []
        except OSError:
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
            if path.suffix.lower() == '.desktop':
                desktop_app = self.desktop_app_for_path(path)
                if desktop_app is not None:
                    desktop_app.launch([], None)
                    return
            self.Gio.AppInfo.launch_default_for_uri(path.as_uri(), None)
        except (self.GLib.Error, OSError):
            pass

    def show_error_dialog(self, text):
        dialog = self.Gtk.MessageDialog(
            message_type=self.Gtk.MessageType.ERROR, buttons=self.Gtk.ButtonsType.CLOSE, text=text
        )
        dialog.set_keep_above(True)
        dialog.run()
        dialog.destroy()

    def rename_path(self, path):
        Gtk = self.Gtk
        dialog = Gtk.Dialog(title='Rename')
        dialog.add_button('Cancel', Gtk.ResponseType.CANCEL)
        dialog.add_button('Rename', Gtk.ResponseType.OK)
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
        if '/' in new_name:
            self.show_error_dialog("The name cannot contain '/'.")
            return
        try:
            self.Gio.File.new_for_path(str(path)).set_display_name(new_name, None)
        except self.GLib.Error as error:
            self.show_error_dialog(f'Could not rename: {error.message}')
            return
        self.refresh()

    def trash_path(self, path):
        dialog = self.Gtk.MessageDialog(
            message_type=self.Gtk.MessageType.QUESTION,
            buttons=self.Gtk.ButtonsType.NONE,
            text=f'Move \u201c{path.name}\u201d to the Trash?',
        )
        dialog.add_button('Cancel', self.Gtk.ResponseType.CANCEL)
        dialog.add_button('Move to Trash', self.Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        response = dialog.run()
        dialog.destroy()
        if response != self.Gtk.ResponseType.OK:
            return
        try:
            self.Gio.File.new_for_path(str(path)).trash(None)
        except self.GLib.Error as error:
            self.show_error_dialog(f'Could not move to the Trash: {error.message}')
            return
        self.refresh()

    def show_context_menu(self, path, event):
        selected = path
        menu = self.Gtk.Menu()
        open_item = self.Gtk.MenuItem(label='Open')
        open_item.connect('activate', lambda *_: self.launch_path(selected))
        menu.append(open_item)
        folder_item = self.Gtk.MenuItem(label='Open containing folder')
        folder_item.connect('activate', lambda *_: self.launch_path(selected.parent))
        menu.append(folder_item)
        menu.append(self.Gtk.SeparatorMenuItem())
        rename_item = self.Gtk.MenuItem(label='Rename\u2026')
        rename_item.connect('activate', lambda *_: self.rename_path(selected))
        menu.append(rename_item)
        trash_item = self.Gtk.MenuItem(label='Move to Trash')
        trash_item.connect('activate', lambda *_: self.trash_path(selected))
        menu.append(trash_item)
        menu.append(self.Gtk.SeparatorMenuItem())

        refresh_item = self.Gtk.MenuItem(label='Refresh icons')
        refresh_item.connect('activate', lambda *_: self.refresh())
        menu.append(refresh_item)
        folder_item = self.Gtk.MenuItem(label='Open Desktop folder')
        folder_item.connect('activate', lambda *_: self.launch_path(self.desktop_path))
        menu.append(folder_item)
        self.popup_menu(menu, event)
        return True

    def take_focus(self, event):
        self.window.set_accept_focus(True)
        self.window.get_window().focus(event.time)

    def dismiss_menu(self):
        menu, self.active_menu = self.active_menu, None
        if menu is not None and menu.get_visible():
            menu.popdown()
            return True
        return False

    def popup_menu(self, menu, event):
        self.active_menu = menu
        menu.connect('deactivate', lambda *_: setattr(self, 'active_menu', None))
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
            item = self.Gtk.MenuItem(label=label)
            item.connect('activate', lambda *_: callback())
            menu.append(item)

        from .i18n import tr

        add(tr('Crear carpeta'), lambda: self.create_entry(True))
        add(tr('Crear documento vac\u00edo'), lambda: self.create_entry(False))
        menu.append(self.Gtk.SeparatorMenuItem())
        add(tr('Abrir terminal'), self.open_terminal)
        add(
            tr('Configuraci\u00f3n de pantalla'),
            lambda: self.spawn_tool(['xfce4-display-settings']),
        )
        add(tr('Ajustes del escritorio'), lambda: self.spawn_tool(['xfdesktop-settings']))
        menu.append(self.Gtk.SeparatorMenuItem())
        add(tr('Actualizar iconos'), self.refresh)
        add(tr('Abrir carpeta Escritorio'), lambda: self.launch_path(self.desktop_path))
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
            self.show_error_dialog(f'{command[0]}: {error}')

    def open_terminal(self):
        from .i18n import tr

        for terminal in ('xfce4-terminal', 'x-terminal-emulator', 'gnome-terminal'):
            if shutil.which(terminal):
                self.spawn_tool([terminal], cwd=str(Path.home()))
                return
        self.show_error_dialog(tr('No se encontr\u00f3 un emulador de terminal.'))

    def create_entry(self, folder):
        Gtk = self.Gtk
        from .i18n import tr

        base = tr('Carpeta nueva') if folder else tr('Documento nuevo')
        dialog = Gtk.Dialog(
            title=tr('Crear carpeta') if folder else tr('Crear documento vac\u00edo')
        )
        dialog.add_button(tr('Cancelar'), Gtk.ResponseType.CANCEL)
        dialog.add_button(tr('Crear'), Gtk.ResponseType.OK)
        dialog.set_default_response(Gtk.ResponseType.OK)
        dialog.set_keep_above(True)
        dialog.set_position(Gtk.WindowPosition.CENTER)
        entry = Gtk.Entry(text=base if folder else base + '.txt')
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
        if '/' in name:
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
        columns = max(1, (self.screen_width - self.grid_origin - width) // self.grid_step_x + 1)
        rows = max(1, (self.screen_height - self.grid_origin - height) // self.grid_step_y + 1)
        return columns, rows

    def snap_to_grid(self, x, y, width=None, height=None, exclude_path=None):
        width = width or self.icon_size + 48
        height = height or self.icon_size + 64
        columns, rows = self.grid_dimensions(width, height)
        target_column = max(0, min(round((x - self.grid_origin) / self.grid_step_x), columns - 1))
        target_row = max(0, min(round((y - self.grid_origin) / self.grid_step_y), rows - 1))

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
                (candidate[0] - target_column) ** 2 + (candidate[1] - target_row) ** 2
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
        item.get_style_context().add_class('live-wallpaper-icon')
        item.get_style_context().add_provider(
            self.icon_provider, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        item.add_events(
            self.Gdk.EventMask.BUTTON_PRESS_MASK
            | self.Gdk.EventMask.BUTTON_RELEASE_MASK
            | self.Gdk.EventMask.POINTER_MOTION_MASK
        )
        item.connect('button-press-event', self.on_icon_button_press, path)
        item.connect('button-release-event', self.on_icon_button_release, path)
        item.connect('motion-notify-event', self.on_icon_motion, path)

        content = self.Gtk.Box(orientation=self.Gtk.Orientation.VERTICAL, spacing=2)
        content.set_border_width(2)
        image = self.Gtk.Image.new_from_pixbuf(pixbuf) if pixbuf else self.Gtk.Image()
        image.set_halign(self.Gtk.Align.CENTER)
        content.pack_start(image, False, False, 0)
        text = self.Gtk.Label(label=label)
        cell_width = self.cell_width_for_size(self.icon_size)
        text.get_style_context().add_class('live-wallpaper-icon-label')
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
            x = self.fixed.child_get_property(widget, 'x')
            y = self.fixed.child_get_property(widget, 'y')
            self.drag = {
                'widget': widget,
                'path': str(path),
                'offset_x': int(event.x),
                'offset_y': int(event.y),
                'x': x,
                'y': y,
                'moved': False,
                'width': allocation.width,
                'height': allocation.height,
            }
        return False

    def on_icon_motion(self, _widget, event, _path):
        if self.drag is None or not event.state & self.Gdk.ModifierType.BUTTON1_MASK:
            return False
        x, y = self.snap_to_grid(
            event.x_root - self.drag['offset_x'],
            event.y_root - self.drag['offset_y'],
            self.drag['width'],
            self.drag['height'],
            exclude_path=self.drag['path'],
        )
        self.fixed.move(self.drag['widget'], x, y)
        self.drag['moved'] = True
        return True

    def on_icon_button_release(self, _widget, _event, _path):
        if self.drag is None:
            return False
        if self.drag['moved']:
            x = self.fixed.child_get_property(self.drag['widget'], 'x')
            y = self.fixed.child_get_property(self.drag['widget'], 'y')
            self.icon_positions[self.drag['path']] = [int(x), int(y)]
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
                'XFCE transparency is unavailable; enable the desktop compositor '
                'to show icons above the live wallpaper.'
            )

        self.window = self.Gtk.Window(type=self.Gtk.WindowType.TOPLEVEL)
        self.window.set_title('Xalive Desktop Icons')
        self.window.set_wmclass('xalive-layer', 'Xalive-layer')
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
        self.window.connect('window-state-event', self.on_layer_state)
        self.screen_width = screen.get_width()
        self.screen_height = screen.get_height()
        self.window.set_default_size(self.screen_width, self.screen_height)

        monitor = screen.get_display().get_primary_monitor() or screen.get_display().get_monitor(0)
        work = monitor.get_workarea()
        self.window.move(work.x, work.y)
        self.window.connect('delete-event', self.on_delete)
        self.window.add_events(self.Gdk.EventMask.BUTTON_PRESS_MASK)
        self.window.connect('button-press-event', self.on_background_button_press)

        self.window.get_style_context().add_class('live-wallpaper-icons')
        self.window.get_style_context().add_provider(
            self.icon_provider, self.Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

        self.fixed = self.Gtk.Fixed()
        self.window.add(self.fixed)
        self.refresh()
        self.window.realize()
        self.window.get_window().set_group(self.window.get_window())
        from .x11 import detach_from_app as detach

        detach(self.window)
        self.window.show_all()
        self.window.get_window().restack(self.wallpaper_windows[-1].get_window(), True)
        self.start_watching()

    def on_layer_state(self, window, event):
        return keep_layer_visible(self.Gdk, self.GLib, window, event)

    def start_watching(self):
        try:
            self.monitor = self.Gio.File.new_for_path(str(self.desktop_path)).monitor_directory(
                self.Gio.FileMonitorFlags.NONE, None
            )
            self.monitor.connect('changed', self.on_desktop_changed)
        except self.GLib.Error:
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
        for name in ('refresh_timer_id', 'debounce_id'):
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
