"""Web Wallpaper renderer for X11 using WebKitGTK offscreen rendering."""

# gi.require_version() calls must run before importing gi.repository modules.
# ruff: noqa: E402, I001

import contextlib
import os
import threading
import time
from pathlib import Path

import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkPixbuf', '2.0')
gi.require_version('Gio', '2.0')
gi.require_version('GLib', '2.0')
gi.require_version('Pango', '1.0')
try:
    gi.require_version('WebKit2', '4.1')
except (ImportError, ValueError):
    # Ubuntu 22.04 and the AppImage provide the 4.0 API with the same features
    # used by this renderer. Keep both paths aligned with the download browser.
    gi.require_version('WebKit2', '4.0')

from gi.repository import Gdk, GLib, Gtk, WebKit2

from .exceptions import XaliveError

# Keep this in sync with the video crossfade duration in xalive.py.
FADE_SECONDS = 1.0
FADE_START_DELAY = 0.15
FADE_INTERVAL_MS = 33
# If a page never fires "load finished" (streams, broken pages), reveal it anyway.
READY_FALLBACK_SECONDS = 2.5

# WebKitGTK/GStreamer can seek back to zero too early when a <video loop> uses
# its native segment looping (notably with WebM). Restart full-screen background
# videos from the real "ended" event instead. Do not add a canvas or a crossfade:
# the wallpaper's own first and last frames should be shown without alteration.
VIDEO_LOOP_SCRIPT = r"""
(function () {
  'use strict';

  function setup(video) {
    if (video.__xaliveNaturalLoop) {
      return;
    }
    var style = window.getComputedStyle(video);
    if (style.objectFit !== 'cover') {
      return;
    }
    var rect = video.getBoundingClientRect();
    var fullscreen = style.position === 'fixed'
      || (rect.width >= window.innerWidth * 0.9 && rect.height >= window.innerHeight * 0.9);
    if (!fullscreen) {
      return;
    }

    video.__xaliveNaturalLoop = true;

    // Remove autoplay attribute to prevent WebKit from trying to autoplay and blocking.
    if (video.hasAttribute('autoplay')) {
      video.removeAttribute('autoplay');
    }

    // Native looping uses a GStreamer segment seek. With some WebM files that
    // seek happens several seconds before duration, repeatedly discarding the
    // rest of the video. A flushed seek after EOS plays the complete file.
    function restart() {
      if (!video.isConnected) {
        return;
      }
      video.currentTime = 0;
      var playback = video.play();
      if (playback && playback.catch) {
        playback.catch(function () {
          // Retry once after a short delay if play was blocked.
          setTimeout(function () {
            var retry = video.play();
            if (retry && retry.catch) {
              retry.catch(function () {});
            }
          }, 250);
        });
      }
    }
    video.loop = false;
    video.addEventListener('ended', restart);

    // Force play immediately in case autoplay was blocked.
    var playback = video.play();
    if (playback && playback.catch) {
      playback.catch(function () {
        setTimeout(function () {
          var retry = video.play();
          if (retry && retry.catch) {
            retry.catch(function () {});
          }
        }, 250);
      });
    }

  }

  function scan() {
    var videos = document.querySelectorAll('video[loop]');
    for (var index = 0; index < videos.length; index++) {
      if (videos[index].muted) {
        setup(videos[index]);
      }
    }
  }

  function forcePlayAll() {
    // Force play on all muted videos with loop, regardless of fullscreen check.
    var videos = document.querySelectorAll('video[loop][muted]');
    for (var index = 0; index < videos.length; index++) {
      if (!videos[index].__xaliveNaturalLoop) {
        setup(videos[index]);
      }
    }
  }

  if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', function () {
      scan();
      // Additional force play after a short delay to handle late-loading videos.
      setTimeout(forcePlayAll, 500);
      setTimeout(forcePlayAll, 2000);
    });
  } else {
    scan();
    setTimeout(forcePlayAll, 500);
    setTimeout(forcePlayAll, 2000);
  }
  new MutationObserver(scan).observe(document.documentElement, {
    childList: true,
    subtree: true
  });
})();
"""


class WebWallpaper:
    """Renders a web page (HTML/CSS/JS) as an X11 wallpaper using WebKitGTK."""

    def __init__(
        self,
        display,
        mpv_path: str = 'mpv',
        desktop_layer: bool = True,
        fade_in: bool = True,
        on_context_menu=None,
        on_button_press=None,
    ):
        self.display = display
        self.mpv_path = mpv_path
        self.desktop_layer = desktop_layer
        self.fade_in = fade_in
        self.on_context_menu = on_context_menu
        self.on_button_press = on_button_press
        self._interaction_timer_id = None
        self._ready_timer_id = None
        self._ready_reported = False
        self._ready_callback = None
        self._can_fade_in = False
        self._fade_timer_id = None
        self._fade_started_at = None
        self._fade_done = False
        self._suspended = False
        self._muted_before_suspend = False
        self.webview = None
        self.web_context = None
        self.window = None
        self.window_xid = None
        self.url = None
        self.running = False
        self.render_timer_id = None
        self.fps = 60
        self.zoom = 1.0
        self._last_draw = 0
        self._draw_lock = threading.Lock()

        # Initialize WebKit
        self._init_webkit()

    def _init_webkit(self):
        """Initialize WebKit2 WebContext with offscreen rendering."""
        data_dir = Path(
            os.environ.get('XDG_DATA_HOME', Path.home() / '.local' / 'share')
        ) / 'xalive' / 'web'
        data_dir.mkdir(parents=True, exist_ok=True)

        # Use default WebContext with custom data directory
        # WebsiteDataManager.new() API varies; fallback to default context
        try:
            manager = WebKit2.WebsiteDataManager.new(
                base_data_directory=str(data_dir),
                base_cache_directory=str(data_dir / 'cache'),
            )
            self.web_context = WebKit2.WebContext.new_with_website_data_manager(manager)
        except (AttributeError, TypeError):
            # Fallback: use default context
            self.web_context = WebKit2.WebContext.get_default()
        
        self.web_context.set_cache_model(WebKit2.CacheModel.DOCUMENT_VIEWER)

        # Ad blocking
        from sources.base import adblock_rules_json
        try:
            filter_dir = Path.home() / '.cache' / 'xalive' / 'filters'
            filter_dir.mkdir(parents=True, exist_ok=True)
            store = WebKit2.UserContentFilterStore.new(str(filter_dir))
            store.save(
                'ads',
                GLib.Bytes.new(adblock_rules_json().encode()),
                None,
                lambda _s, _r, *_a: None,
                store,
            )
        except Exception:
            pass  # Ad blocking optional

        self.web_content = WebKit2.UserContentManager()
        self.web_content.add_script(
            WebKit2.UserScript.new(
                VIDEO_LOOP_SCRIPT,
                WebKit2.UserContentInjectedFrames.TOP_FRAME,
                WebKit2.UserScriptInjectionTime.END,
                None,
                None,
            )
        )
        self.web_context.connect('download-started', self._on_download_started)

    def _create_webview(self):
        """Create a WebKit WebView configured for offscreen rendering."""
        # Create webview with context and user content manager
        self.webview = WebKit2.WebView.new_with_user_content_manager(self.web_content)
        # Note: WebView created with user_content_manager inherits its context

        # Settings for wallpaper use
        settings = self.webview.get_settings()
        settings.set_allow_file_access_from_file_urls(True)
        settings.set_javascript_can_open_windows_automatically(True)
        settings.set_enable_write_console_messages_to_stdout(False)
        settings.set_enable_developer_extras(False)
        settings.set_enable_media_stream(False)
        settings.set_media_playback_requires_user_gesture(False)
        settings.set_enable_page_cache(True)

        # Transparent background
        self.webview.set_background_color(Gdk.RGBA(0, 0, 0, 0))

        # xfwm4 ignores _NET_WM_WINDOW_OPACITY on DOCK/DESKTOP windows, but GTK
        # composites widget opacity inside the window, which does fade the page
        # over whatever is behind it (the video layer or the desktop).
        screen = self.display.get_default_screen()
        self._can_fade_in = bool(self.fade_in and screen.is_composited())
        if self._can_fade_in:
            self.webview.set_opacity(0.0)

        # User agent
        self.webview.get_settings().set_user_agent(
            'Mozilla/5.0 (X11; Linux x86_64) Xalive/1.0 WebWallpaper'
        )

        # Right-click: let the app show its desktop menu instead of WebKit's.
        self.webview.connect('context-menu', self._on_context_menu)

        # Clicking the page makes the window manager raise it above the DOCK
        # icon layer; tell the app so it can restore the icon stacking.
        self.webview.connect('button-press-event', self._on_button_press)

        # Inject CSS for fullscreen wallpaper behavior
        css = """
        html, body {
            margin: 0;
            padding: 0;
            width: 100vw;
            height: 100vh;
            overflow: hidden;
            background: transparent;
        }
        * {
            -webkit-user-select: none;
            user-select: none;
        }
        """
        self.webview.get_user_content_manager().add_style_sheet(
            WebKit2.UserStyleSheet.new(
                css,
                WebKit2.UserContentInjectedFrames.TOP_FRAME,
                WebKit2.UserStyleLevel.USER,
                None,
                None,
            )
        )

        # Set initial size (will be updated in load_url)
        self.webview.set_size_request(1, 1)

    def load_url(
        self, url: str, width: int, height: int, fps: int = 60, zoom: float = 1.0,
        x: int = 0, y: int = 0, desktop: int = None, on_ready=None,
    ):
        """Load a URL and show it as a full-monitor wallpaper window."""
        self.url = url
        self.fps = fps
        self.zoom = zoom
        self.desktop = desktop
        self._ready_callback = on_ready

        # Create webview if needed
        if self.webview is None:
            self._create_webview()

        # Size the view before it is added/mapped so the window allocates it fully.
        self.webview.set_size_request(width, height)

        # Create X11 window for rendering
        self._create_x11_window(width, height, x, y)

        # Resize webview to match window
        self.webview.set_size_request(width, height)
        if self.zoom != 1.0:
            self.webview.set_zoom_level(max(0.1, min(5.0, self.zoom)))

        # Load URL
        self.webview.load_uri(url)
        self.webview.connect('load-changed', self._on_load_changed)
        self._schedule_ready_fallback()
        self.running = True

    def _create_x11_window(self, width: int, height: int, x: int = 0, y: int = 0):
        """Create the X11 window that hosts the WebKit view."""
        from gi.repository import GdkX11

        self.window = Gtk.Window(type=Gtk.WindowType.TOPLEVEL)
        self.window.set_title('Xalive Web Wallpaper')
        # Same WM_CLASS as the mpv layers so the window manager treats it as a
        # wallpaper layer and docks do not group it with the main window.
        self.window.set_wmclass('xalive-layer', 'Xalive-layer')
        self.window.set_decorated(False)
        self.window.set_app_paintable(True)
        # Do NOT use stick(); instead bind to a specific desktop so the wallpaper
        # only appears on the workspace where it was chosen.
        self.window.set_skip_taskbar_hint(True)
        self.window.set_skip_pager_hint(True)
        # Interactive pages need keyboard focus when clicked; focus_on_map keeps
        # it from stealing focus when the wallpaper is applied.
        self.window.set_accept_focus(True)
        self.window.set_focus_on_map(False)
        self.window.set_resizable(False)
        if self.desktop_layer:
            # DOCK covers the full monitor, including the area behind the panel.
            # ``keep_below`` keeps it in xfwm4's BELOW layer, under normal
            # windows, the panel and the DOCK icon layer, so it never hides the
            # taskbar even though it paints the whole screen.
            self.window.set_type_hint(Gdk.WindowTypeHint.DOCK)
            self.window.set_keep_below(True)

        # RGBA visual for transparency
        screen = self.display.get_default_screen()
        visual = screen.get_rgba_visual()
        if visual and screen.is_composited():
            self.window.set_visual(visual)

        self.window.set_default_size(width, height)
        self.window.move(x, y)

        # The WebView paints itself; GTK/WebKit handle the whole render loop.
        if self.webview:
            self.window.add(self.webview)

        self.window.realize()

        # Get XID
        gdk_window = self.window.get_window()
        if isinstance(gdk_window, GdkX11.X11Window):
            self.window_xid = gdk_window.get_xid()
        else:
            raise XaliveError('Failed to create X11 window for web wallpaper')

        # Own group leader, exactly like the mpv layers, so the layer is not
        # grouped with the main application window.
        gdk_window.set_group(gdk_window)

        # Use stick() like video layers: window is sticky but only exists for
        # the current desktop's wallpaper. Workspace switching destroys/recreates.
        self.window.stick()

        # Stacking: keep_below leaves the page above the desktop background;
        # the DOCK icon layer and the panel stay above it.
        self.window.show_all()
        self.window.resize(width, height)
        self.window.move(x, y)
        # Do not raise the layer: keep_below already places it above the
        # desktop and a raise request can pull it over the panel/icons.

    def _start_render_loop(self):
        """Kept for compatibility: WebKit drives rendering on its own."""
        self.render_timer_id = None

    def _schedule_ready_fallback(self):
        """Reveal the page after load, with a timeout in case load never ends."""
        if self._ready_timer_id is not None:
            GLib.source_remove(self._ready_timer_id)
        self._ready_timer_id = GLib.timeout_add(
            int(READY_FALLBACK_SECONDS * 1000), self._ready_timeout
        )

    def _ready_timeout(self):
        self._ready_timer_id = None
        self._page_ready()
        return GLib.SOURCE_REMOVE

    def _page_ready(self):
        """Report that the page is about to paint, then start the fade-in."""
        if self._ready_reported or not self.running:
            return
        self._ready_reported = True
        if self._ready_timer_id is not None:
            GLib.source_remove(self._ready_timer_id)
            self._ready_timer_id = None
        callback = self._ready_callback
        self._ready_callback = None
        if callback is not None:
            # Give WebKit one main-loop turn to paint the first frame before
            # the app starts fading out whatever is covering the page.
            GLib.timeout_add(80, self._run_ready_callback, callback)
        if self._can_fade_in:
            GLib.timeout_add(int(FADE_START_DELAY * 1000), self._begin_fade)

    def _run_ready_callback(self, callback):
        with contextlib.suppress(Exception):
            callback()
        return GLib.SOURCE_REMOVE

    def _begin_fade(self):
        if self._fade_done or self._fade_timer_id is not None or not self.running:
            return GLib.SOURCE_REMOVE
        self._fade_started_at = time.monotonic()
        self._fade_timer_id = GLib.timeout_add(FADE_INTERVAL_MS, self._fade_tick)
        return GLib.SOURCE_REMOVE

    def _fade_tick(self):
        if not self.running or self.webview is None:
            self._fade_timer_id = None
            return GLib.SOURCE_REMOVE
        elapsed = time.monotonic() - self._fade_started_at
        progress = min(1.0, elapsed / FADE_SECONDS)
        eased = progress * progress * (3.0 - 2.0 * progress)
        self.webview.set_opacity(eased)
        if progress >= 1.0:
            self._fade_done = True
            self._fade_timer_id = None
            return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def _on_load_changed(self, webview, event):
        """Handle page load events."""
        if event == WebKit2.LoadEvent.FINISHED:
            self._page_ready()

    def _on_context_menu(self, webview, context_menu, event, hit_test_result):
        """Delegate right-click to the app (desktop menu) when configured."""
        if self.on_context_menu is None:
            return False
        try:
            return bool(self.on_context_menu(event))
        except Exception:  # pragma: no cover - menu is best effort
            return False

    def _on_button_press(self, webview, event):
        """Notify the app after the page gets a click (without eating it)."""
        if self.on_button_press is None:
            return False
        if self._interaction_timer_id is None:
            # Give the window manager time to raise the clicked window before
            # the app puts the icon layer back on top.
            self._interaction_timer_id = GLib.timeout_add(
                80, self._notify_interaction
            )
        return False

    def _notify_interaction(self):
        self._interaction_timer_id = None
        if self.on_button_press is not None:
            with contextlib.suppress(Exception):
                self.on_button_press()
        return False

    def _on_download_started(self, context, download):
        """Handle downloads from webview."""
        download.connect('decide-destination', self._on_decide_destination)
        download.connect('finished', self._on_download_finished)

    def _on_decide_destination(self, download, suggested_filename):
        """Set download destination."""
        pass  # Ignore downloads for now

    def _on_download_finished(self, download):
        pass

    def set_zoom(self, zoom: float):
        """Set zoom level."""
        self.zoom = max(0.1, min(5.0, zoom))

    def set_fps(self, fps: int):
        """Change render FPS."""
        self.fps = max(1, min(120, fps))
        if self.render_timer_id:
            GLib.source_remove(self.render_timer_id)
        self._start_render_loop()

    def suspend(self):
        """Hide the page without destroying its media or JavaScript state."""
        if self._suspended:
            return
        self._suspended = True
        if self.webview is not None:
            self._muted_before_suspend = self.webview.get_is_muted()
            self.webview.set_is_muted(True)
        if self.window is not None:
            # WebKit pauses hidden media and resumes it when mapped again.
            self.window.hide()

    def resume(self):
        """Show the same page instance after a workspace switch."""
        if not self._suspended:
            return
        self._suspended = False
        if self.window is not None:
            self.window.show_all()
        if self.webview is not None:
            self.webview.set_is_muted(self._muted_before_suspend)

    def stop(self):
        """Stop rendering and cleanup."""
        self.running = False
        self._suspended = False
        if self.render_timer_id:
            GLib.source_remove(self.render_timer_id)
            self.render_timer_id = None
        if self._interaction_timer_id is not None:
            GLib.source_remove(self._interaction_timer_id)
            self._interaction_timer_id = None
        if self._ready_timer_id is not None:
            GLib.source_remove(self._ready_timer_id)
            self._ready_timer_id = None
        if self._fade_timer_id is not None:
            GLib.source_remove(self._fade_timer_id)
            self._fade_timer_id = None

        if self.webview:
            self.webview.stop_loading()
            self.webview = None

        if self.window:
            self.window.destroy()
            self.window = None
            self.window_xid = None

    def __del__(self):
        self.stop()


class WebWallpaperManager:
    """Manages multiple web wallpapers across monitors."""

    def __init__(
        self,
        display,
        mpv_path: str = 'mpv',
        desktop_layer: bool = True,
        fade_in: bool = True,
        on_context_menu=None,
        on_button_press=None,
    ):
        self.display = display
        self.mpv_path = mpv_path
        self.desktop_layer = desktop_layer
        self.fade_in = fade_in
        self.on_context_menu = on_context_menu
        self.on_button_press = on_button_press
        self.wallpapers = {}  # monitor_name -> WebWallpaper
        self.current_urls = {}  # monitor_name -> url

    def start_wallpaper(
        self,
        monitor_name: str,
        url: str,
        geometry,
        fps: int = 60,
        zoom: float = 1.0,
        desktop: int = None,
        fade_in: bool | None = None,
        on_ready=None,
    ):
        """Start a web wallpaper on a specific monitor."""
        # Stop existing wallpaper on this monitor
        self.stop_wallpaper(monitor_name)

        # Create new wallpaper
        wallpaper = WebWallpaper(
            self.display,
            desktop_layer=self.desktop_layer,
            fade_in=self.fade_in if fade_in is None else fade_in,
            on_context_menu=self.on_context_menu,
            on_button_press=self.on_button_press,
        )
        self.wallpapers[monitor_name] = wallpaper
        self.current_urls[monitor_name] = url

        # Load and start
        wallpaper.load_url(
            url,
            geometry.width,
            geometry.height,
            fps=fps,
            zoom=zoom,
            x=getattr(geometry, 'x', 0),
            y=getattr(geometry, 'y', 0),
            desktop=desktop,
            on_ready=on_ready,
        )

    def stop_wallpaper(self, monitor_name: str):
        """Stop wallpaper on a monitor."""
        if monitor_name in self.wallpapers:
            self.wallpapers[monitor_name].stop()
            del self.wallpapers[monitor_name]
        if monitor_name in self.current_urls:
            del self.current_urls[monitor_name]

    def stop_all(self):
        for name in list(self.wallpapers.keys()):
            self.stop_wallpaper(name)

    def suspend_all(self):
        for wallpaper in self.wallpapers.values():
            wallpaper.suspend()

    def resume_all(self):
        for wallpaper in self.wallpapers.values():
            wallpaper.resume()

    def set_zoom(self, monitor_name: str, zoom: float):
        if monitor_name in self.wallpapers:
            self.wallpapers[monitor_name].set_zoom(zoom)

    def set_fps(self, monitor_name: str, fps: int):
        if monitor_name in self.wallpapers:
            self.wallpapers[monitor_name].set_fps(fps)