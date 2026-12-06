"""Settings tab for Xalive Wallpaper."""

from gi.repository import Gtk

from core.i18n import tr


class SettingsTab:
    """Settings configuration tab."""

    def __init__(self, Gtk, Pango, GLib, GdkPixbuf, preferences, controller):
        self.Gtk = Gtk
        self.Pango = Pango
        self.GLib = GLib
        self.GdkPixbuf = GdkPixbuf
        self.preferences = preferences
        self.controller = controller

        self.widget = self._build_widget()

    def widget(self):
        return self.widget

    def _build_widget(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        box.set_border_width(10)
        settings_scroll = Gtk.ScrolledWindow()
        settings_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        settings_scroll.add(box)
        self.widget = settings_scroll

        # Build sections
        self._build_playback_section(box)
        self._build_desktop_section(box)
        self._build_virtual_desktops_section(box)
        self._build_general_section(box)
        self._build_cache_section(box)
        self._build_monitors_section(box)
        self._build_exceptions_section(box)

        return settings_scroll

    def _section(self, box, title, hint=None):
        header = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title_label = Gtk.Label(xalign=0)
        title_label.set_markup(f'<b>{self.GLib.markup_escape_text(title)}</b>')
        title_label.get_style_context().add_class('section-title')
        header.pack_start(title_label, False, False, 0)
        if hint:
            hint_label = Gtk.Label(label=hint, xalign=0)
            hint_label.set_line_wrap(True)
            hint_label.get_style_context().add_class('dim-label')
            header.pack_start(hint_label, False, False, 0)
        header.pack_start(Gtk.Separator(), False, False, 4)
        grid = Gtk.Grid(column_spacing=14, row_spacing=7)
        grid.set_margin_start(6)
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        card.get_style_context().add_class('section-card')
        card.pack_start(header, False, False, 0)
        card.pack_start(grid, False, False, 0)
        box.pack_start(card, False, False, 0)
        return grid

    def _row(self, grid, index, text, widget, hint=None):
        label_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        label = Gtk.Label(label=text, xalign=0)
        label.set_line_wrap(True)
        label_box.pack_start(label, False, False, 0)
        if hint:
            hint_label = Gtk.Label(label=hint, xalign=0)
            hint_label.set_line_wrap(True)
            hint_label.get_style_context().add_class('dim-label')
            label_box.pack_start(hint_label, False, False, 0)
        label_box.set_hexpand(True)
        label_box.set_valign(Gtk.Align.CENTER)
        widget.set_halign(Gtk.Align.END)
        widget.set_valign(Gtk.Align.CENTER)
        grid.attach(label_box, 0, index, 1, 1)
        grid.attach(widget, 1, index, 1, 1)

    def _switch(self, active, handler=None):
        toggle = Gtk.Switch()
        toggle.set_active(active)
        if handler:
            toggle.connect('notify::active', handler)
        return toggle

    def _build_playback_section(self, box):
        playback = self._section(box, tr('Reproducci\u00f3n'))

        self.fit_combo = Gtk.ComboBoxText()
        self.fit_combo.append('cover', tr('Cubrir (recorta los bordes)'))
        self.fit_combo.append('contain', tr('Contener (puede dejar m\u00e1rgenes)'))
        self.fit_combo.set_active_id(self.preferences.data['last_fit'])
        self._row(playback, 0, tr('Ajuste a pantalla'), self.fit_combo)

        self.audio_switch = self._switch(self.preferences.data['last_audio'])
        self._row(playback, 1, tr('Reproducir audio'), self.audio_switch)

        self.volume_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 0, 100, 5)
        self.volume_scale.set_digits(0)
        self.volume_scale.set_value(self.preferences.data['volume'])
        self.volume_scale.set_size_request(200, -1)
        self.volume_scale.connect('value-changed', self.on_volume_changed)
        self._row(playback, 2, tr('Volumen'), self.volume_scale)

        self.fps_combo = Gtk.ComboBoxText()
        self.fps_combo.append('0', tr('Sin l\u00edmite'))
        for fps in (60, 30, 24, 15):
            self.fps_combo.append(str(fps), f'{fps} FPS')
        self.fps_combo.set_active_id(str(self.preferences.data['fps_limit']))
        self.fps_combo.connect('changed', self.on_fps_changed)
        self._row(
            playback,
            3,
            tr('L\u00edmite de FPS'),
            self.fps_combo,
            tr('Menos FPS ahorran CPU y bater\u00eda.'),
        )

        self.transition_switch = self._switch(
            self.preferences.data['transition'], self.on_transition_changed
        )
        self._row(
            playback,
            4,
            tr('Transici\u00f3n suave al cambiar de fondo'),
            self.transition_switch,
            tr('Necesita un compositor activo (el de XFCE lo es por defecto).'),
        )

        self.pause_switch = self._switch(
            self.preferences.data['pause_on_activity'], self.on_pause_switch_changed
        )
        self._row(
            playback,
            5,
            tr('Pausar con ventanas maximizadas'),
            self.pause_switch,
            tr('Tambien con ventanas a pantalla completa; ahorra CPU y bater\u00eda.'),
        )

    def _build_desktop_section(self, box):
        desktop = self._section(box, tr('Escritorio'))

        self.icons_switch = self._switch(
            self.preferences.data['show_icons'], self.on_icons_switch_changed
        )
        self._row(desktop, 0, tr('Mostrar iconos del escritorio'), self.icons_switch)

        size_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self.icon_size_scale = Gtk.Scale.new_with_range(Gtk.Orientation.HORIZONTAL, 24, 128, 8)
        self.icon_size_scale.set_digits(0)
        self.icon_size_scale.set_size_request(220, -1)
        self.icon_size_scale.set_value(self.preferences.data['icon_size'])
        self.icon_size_scale.connect('value-changed', self.on_icon_size_changed)
        size_box.pack_start(self.icon_size_scale, True, True, 0)

        range_labels = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        for text, pack in (
            (tr('Peque\u00f1o ({size} px)', size=24), range_labels.pack_start),
            (tr('Grande ({size} px)', size=128), range_labels.pack_end),
        ):
            small = Gtk.Label(label=text)
            small.get_style_context().add_class('dim-label')
            pack(small, False, False, 0)
        size_box.pack_start(range_labels, False, False, 0)
        self._row(desktop, 1, tr('Tama\u00f1o de los iconos'), size_box)
        size_box.set_sensitive(self.preferences.data['show_icons'])
        self.icon_size_box = size_box

    def _build_virtual_desktops_section(self, box):
        virtual = self._section(box, tr('Escritorios virtuales'))

        self.per_desktop_switch = self._switch(
            self.preferences.data['per_desktop'], self.on_per_desktop_changed
        )
        self._row(
            virtual,
            0,
            tr('Un fondo distinto por escritorio'),
            self.per_desktop_switch,
            tr(
                'El fondo que apliques se asigna al escritorio actual; '
                'al cambiar de escritorio se muestra el suyo.'
            ),
        )

        self.resume_switch = self._switch(
            self.preferences.data.get('resume_on_desktop_switch', True),
            self.on_resume_switch_changed,
        )
        self.resume_switch.set_sensitive(self.preferences.data['per_desktop'])
        self._row(
            virtual,
            1,
            tr('Continuar reproducci\u00f3n al cambiar de escritorio'),
            self.resume_switch,
            tr(
                'Al volver a un escritorio, el video continua donde se qued\u00f3. '
                'Si est\u00e1 desactivado, siempre empieza desde el principio.'
            ),
        )

        self.desktop_rows = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.desktop_rows.set_hexpand(True)
        virtual.attach(self.desktop_rows, 0, 3, 2, 1)

        self.desktop_clear_button = Gtk.Button(label=tr('Olvidar asignaciones'))
        self.desktop_clear_button.set_halign(Gtk.Align.END)
        self.desktop_clear_button.connect('clicked', self.clear_desktop_videos)
        virtual.attach(self.desktop_clear_button, 0, 4, 2, 1)

        self.refresh_desktop_summary()

    def _build_general_section(self, box):
        general = self._section(box, tr('General'))

        self.restore_switch = self._switch(
            self.preferences.data['restore_last'], self.on_restore_switch_changed
        )
        self._row(general, 0, tr('Recordar el \u00faltimo fondo al abrir'), self.restore_switch)

        from system.autostart import AutostartManager

        autostart = AutostartManager()
        self.autostart_switch = self._switch(autostart.enabled, self.on_autostart_switch_changed)
        self._row(general, 1, tr('Iniciar con la sesi\u00f3n'), self.autostart_switch)

        self.language_combo = Gtk.ComboBoxText()
        self.language_combo.append('auto', tr('Autom\u00e1tico'))
        self.language_combo.append('es', tr('Espa\u00f1ol'))
        self.language_combo.append('en', tr('Ingl\u00e9s'))
        self.language_combo.set_active_id(self.preferences.data['language'])
        self.language_combo.connect('changed', self.on_language_changed)
        self._row(
            general,
            2,
            tr('Idioma'),
            self.language_combo,
            tr('El idioma cambia al reiniciar Xalive Wallpaper.'),
        )

    def _build_cache_section(self, box):
        cache = self._section(
            box,
            tr('Cach\u00e9'),
            tr('Guarda miniaturas y portadas; no almacena los videos completos.'),
        )

        self.preview_cache_switch = self._switch(
            self.preferences.data['preview_cache'], self.on_preview_cache_changed
        )
        self._row(cache, 0, tr('Guardar miniaturas en cach\u00e9'), self.preview_cache_switch)

        cache_controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.preview_cache_status = Gtk.Label(xalign=0)
        cache_controls.pack_start(self.preview_cache_status, True, True, 0)
        clear_cache_button = Gtk.Button(label=tr('Borrar cach\u00e9'))
        clear_cache_button.connect('clicked', self.on_clear_preview_cache_clicked)
        cache_controls.pack_start(clear_cache_button, False, False, 0)
        self._row(cache, 1, tr('Espacio utilizado'), cache_controls)
        self.refresh_preview_cache_status()

    def _build_monitors_section(self, box):
        self.monitors_grid = self._section(box, tr('Monitores'))
        self.reload_monitors()

    def _build_exceptions_section(self, box):
        exceptions_grid = self._section(
            box, tr('Excepciones'), tr('Estas aplicaciones nunca pausan el fondo.')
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
            tr('Clase de la ventana (WM_CLASS), p. ej. mpv o vlc')
        )
        add_row.pack_start(self.exception_combo, True, True, 0)
        add_button = Gtk.Button(label=tr('A\u00f1adir'))
        add_button.connect('clicked', self.add_exception)
        add_row.pack_start(add_button, False, False, 0)
        remove_button = Gtk.Button(label=tr('Quitar'))
        remove_button.connect('clicked', self.remove_exception)
        add_row.pack_start(remove_button, False, False, 0)
        exceptions_box.pack_start(add_row, False, False, 0)
        self.reload_exceptions()

    # ==================== Event handlers ====================

    def on_volume_changed(self, scale):
        self.preferences.data['volume'] = int(scale.get_value())
        self.preferences.save()
        if self.controller:
            self.controller.set_volume(int(scale.get_value()))

    def on_fps_changed(self, combo):
        fps = int(combo.get_active_id())
        self.preferences.data['fps_limit'] = fps
        self.preferences.save()
        if self.controller:
            self.controller.set_paused(self.controller.paused)  # restart with new limit

    def on_transition_changed(self, switch, _param):
        self.preferences.data['transition'] = switch.get_active()
        self.preferences.save()

    def on_pause_switch_changed(self, switch, _param):
        self.preferences.data['pause_on_activity'] = switch.get_active()
        self.preferences.save()
        if self.controller:
            self.controller.set_pause_on_activity(switch.get_active())

    def on_icons_switch_changed(self, switch, _param):
        enabled = switch.get_active()
        self.preferences.data['show_icons'] = enabled
        self.preferences.save()
        self.icon_size_box.set_sensitive(enabled)
        if self.controller:
            self.controller.set_show_icons(enabled)

    def on_icon_size_changed(self, scale):
        size = round(scale.get_value() / 8) * 8
        size = max(24, min(size, 128))
        self.preferences.data['icon_size'] = size
        self.preferences.save()
        if self.controller:
            self.controller.set_icon_size(size)

    def on_per_desktop_changed(self, switch, _param):
        enabled = switch.get_active()
        self.preferences.data['per_desktop'] = enabled
        self.resume_switch.set_sensitive(enabled)
        if not enabled:
            self.resume_switch.set_active(False)
            self.preferences.data['resume_on_desktop_switch'] = False
        self.preferences.save()
        if self.controller:
            self.controller.set_per_desktop(enabled)
        self.refresh_desktop_summary()

    def on_resume_switch_changed(self, switch, _param):
        self.preferences.data['resume_on_desktop_switch'] = switch.get_active()
        self.preferences.save()

    def on_restore_switch_changed(self, switch, _param):
        self.preferences.data['restore_last'] = switch.get_active()
        self.preferences.save()

    def on_autostart_switch_changed(self, switch, _param):
        from system.autostart import AutostartManager

        AutostartManager().set_enabled(switch.get_active())

    def on_language_changed(self, combo):
        self.preferences.data['language'] = combo.get_active_id()
        self.preferences.save()

    def on_preview_cache_changed(self, switch, _param):
        self.preferences.data['preview_cache'] = switch.get_active()
        self.preferences.save()

    def on_clear_preview_cache_clicked(self, _button):
        from core.wallpaper import WallpaperController

        WallpaperController.clear_preview_cache()
        self.refresh_preview_cache_status()

    def refresh_preview_cache_status(self):
        from core.wallpaper import WallpaperController

        size = WallpaperController.preview_cache_size()
        if size < 1024:
            text = f'{size} {tr("KB")}'
        elif size < 1024 * 1024:
            text = f'{size // 1024} {tr("MB")}'
        else:
            text = f'{size // (1024 * 1024)} {tr("MB")}'
        state = tr('activada') if self.preferences.data['preview_cache'] else tr('desactivada')
        self.preview_cache_status.set_text(f'{text} \u00b7 {state}')

    def reload_monitors(self):
        # Clear existing
        for child in self.monitors_grid.get_children():
            self.monitors_grid.remove(child)
        # TODO: Implement monitor configuration UI
        pass

    def reload_exceptions(self):
        for child in self.exceptions_list.get_children():
            self.exceptions_list.remove(child)
        for exc in self.preferences.data['pause_exceptions']:
            row = Gtk.ListBoxRow()
            label = Gtk.Label(label=exc, xalign=0)
            row.add(label)
            self.exceptions_list.add(row)
        self.exceptions_list.show_all()

    def add_exception(self, _button):
        text = self.exception_combo.get_entry().get_text().strip()
        if text and text not in self.preferences.data['pause_exceptions']:
            self.preferences.data['pause_exceptions'].append(text)
            self.preferences.save()
            self.reload_exceptions()
            self.exception_combo.get_entry().set_text('')

    def remove_exception(self, _button):
        selected = self.exceptions_list.get_selected_row()
        if selected:
            label = selected.get_child()
            exc = label.get_text()
            self.preferences.data['pause_exceptions'].remove(exc)
            self.preferences.save()
            self.reload_exceptions()

    def clear_desktop_videos(self, _button):
        self.preferences.data['desktop_videos'].clear()
        self.preferences.save()
        self.refresh_desktop_summary()

    def refresh_desktop_summary(self):
        for child in self.desktop_rows.get_children():
            self.desktop_rows.remove(child)

        assigned = self.preferences.data.get('desktop_videos', {})
        names = self.controller.desktop_names() or ['']
        for index, name in enumerate(names):
            line = Gtk.Box(spacing=8)
            title = tr('Escritorio {number}', number=index + 1)
            if name and name != str(index + 1):
                title = f'{title} ({name})'
            label = Gtk.Label(label=title, xalign=0)
            label.set_hexpand(True)
            line.pack_start(label, True, True, 0)

            video_path = assigned.get(str(index))
            if video_path:
                video_name = Path(video_path).name
                status = tr('Escritorio {number}: {name}', number=index + 1, name=video_name)
            else:
                status = tr('Sin asignar')
            status_label = Gtk.Label(label=status, xalign=0)
            status_label.get_style_context().add_class('dim-label')
            line.pack_start(status_label, True, True, 0)

            choose_btn = Gtk.Button(label=tr('Elegir'))
            choose_btn.connect('clicked', self.on_choose_desktop_video, index)
            line.pack_start(choose_btn, False, False, 0)

            self.desktop_rows.pack_start(line, False, False, 0)
        self.desktop_rows.show_all()

    def on_choose_desktop_video(self, _button, desktop_index):
        # Open library/workshop tab and mark desktop for assignment
        pass

    def get_fit(self):
        return self.fit_combo.get_active_id()

    def get_audio(self):
        return self.audio_switch.get_active()

    def get_icon_size(self):
        return self.icon_size_scale.get_value()

    def reload_monitors(self):
        pass
