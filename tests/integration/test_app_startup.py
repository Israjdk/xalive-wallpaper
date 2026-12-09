"""Smoke tests for the Xalive entry points under X11/Xvfb."""

import shutil
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[2]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def _gtk_stack():
    gi = pytest.importorskip('gi')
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
        pytest.skip('no X display available')
    display = Gdk.Display.get_default()
    if not isinstance(display, GdkX11.X11Display):
        pytest.skip('X11 display required')
    return Gtk, Gdk, GdkX11, Gio, GLib, GdkPixbuf, Pango, display


@pytest.fixture
def isolated_xdg(tmp_path, monkeypatch):
    for name in ('XDG_CONFIG_HOME', 'XDG_CACHE_HOME', 'XDG_DATA_HOME'):
        path = tmp_path / name.lower()
        path.mkdir(parents=True, exist_ok=True)
        monkeypatch.setenv(name, str(path))
    return tmp_path


@pytest.fixture
def no_steam(monkeypatch):
    """Keep the smoke tests from scanning the real Steam libraries."""

    import xalive_workshop

    monkeypatch.setattr(xalive_workshop, 'workshop_wallpapers', lambda: [])
    monkeypatch.setattr(xalive_workshop, 'steam_libraries', lambda: [])
    monkeypatch.setattr(xalive_workshop, 'mounted_libraries', lambda: [])
    monkeypatch.setattr(xalive_workshop, 'wallpaper_engine_installed', lambda: False)

    import ui.workshop_tab as workshop_tab

    monkeypatch.setattr(workshop_tab, 'workshop_wallpapers', lambda: [])
    monkeypatch.setattr(workshop_tab.WorkshopTab, 'steam_libraries', lambda *_: [])
    monkeypatch.setattr(workshop_tab.WorkshopTab, '_mounted_libraries', lambda *_: [])
    monkeypatch.setattr(
        workshop_tab.WorkshopTab, 'is_wallpaper_engine_installed', lambda *_: False
    )


def _pump(Gtk):
    for _ in range(3):
        while Gtk.events_pending():
            Gtk.main_iteration()


def test_monolith_entry_point_builds(isolated_xdg, no_steam):
    Gtk, Gdk, GdkX11, Gio, GLib, GdkPixbuf, Pango, display = _gtk_stack()
    import xalive

    controller = xalive.WallpaperController(
        Gtk,
        Gdk,
        GdkX11,
        Gio,
        GLib,
        GdkPixbuf,
        Pango,
        display,
        shutil.which('mpv') or 'mpv',
    )
    preferences = xalive.WallpaperPreferences()
    app = xalive.WallpaperApp(Gtk, Pango, controller, preferences, background=True)
    try:
        _pump(Gtk)
        assert app.window.get_title() == 'Xalive Wallpaper'
        # The window stays hidden in background mode; show the stack so GTK
        # marks its pages visible and switching works.
        app.main_stack.show_all()
        # Switching to the download tab normally starts a network gallery load.
        app.gallery_loaded = True
        for name in ('library', 'workshop', 'settings', 'download'):
            app.main_stack.set_visible_child_name(name)
            _pump(Gtk)
            assert app.main_stack.get_visible_child_name() == name
    finally:
        controller.stop()
        app.thumb_pool.shutdown(wait=False)
        app.window.destroy()
        _pump(Gtk)


def test_modular_entry_point_builds(isolated_xdg, no_steam):
    Gtk, Gdk, GdkX11, Gio, GLib, GdkPixbuf, Pango, display = _gtk_stack()
    from ui.main_window import MainWindow

    app = MainWindow(
        Gtk,
        Gdk,
        GdkX11,
        Gio,
        GLib,
        GdkPixbuf,
        Pango,
        display,
        shutil.which('mpv') or 'mpv',
        background=True,
    )
    try:
        _pump(Gtk)
        assert app.window.get_title() == 'Xalive Wallpaper'
        app.main_stack.show_all()
        for name in ('library', 'workshop', 'download', 'settings'):
            app.main_stack.set_visible_child_name(name)
            _pump(Gtk)
            assert app.main_stack.get_visible_child_name() == name
    finally:
        app.controller.stop()
        for tab in (app.library_tab, app.browser_tab):
            pool = getattr(tab, 'thumb_pool', None)
            if pool is not None:
                pool.shutdown(wait=False)
        app.window.destroy()
        _pump(Gtk)


def test_packaging_launchers_use_the_canonical_entry_point():
    expected = {
        'pyproject.toml': 'xalive = "xalive:main"',
        'install.sh': 'exec python3 "$APP_DIR/xalive.py"',
        'packaging/build.sh': 'exec python3 /usr/lib/xalive/xalive.py',
        'packaging/build-appimage.sh': '"$APPDIR/usr/lib/xalive/xalive.py"',
        'packaging/AppImageBuilder.yml': '${APPDIR}/usr/lib/xalive/xalive.py',
    }
    for relative, snippet in expected.items():
        text = (PROJECT_ROOT / relative).read_text(encoding='utf-8')
        assert snippet in text, f'{relative} does not launch the canonical entry point'
