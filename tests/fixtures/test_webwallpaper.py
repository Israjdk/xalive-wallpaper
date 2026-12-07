#!/usr/bin/env python3
"""Test script to launch a web wallpaper using WebKitGTK."""

# ruff: noqa
import gi
gi.require_version('Gtk', '3.0')
gi.require_version('Gdk', '3.0')
gi.require_version('GdkX11', '3.0')
gi.require_version('WebKit2', '4.1')
from gi.repository import Gtk, Gdk, GdkX11, GLib, WebKit2

import os
import signal
import time
from pathlib import Path
from core.webwallpaper import WebWallpaperManager

def test_web_wallpaper(url=None):
    """Test web wallpaper rendering."""
    if url is None:
        # Use local test file
        test_file = Path(__file__).parent / 'test_web_wallpaper.html'
        url = test_file.as_uri()
    
    print(f"Loading: {url}")
    
    # Initialize GTK
    Gtk.init([])
    display = Gdk.Display.get_default()
    
    # Get primary monitor geometry
    monitor = display.get_primary_monitor()
    if monitor is None:
        monitor = display.get_monitor(0)
    geometry = monitor.get_geometry()
    
    print(f"Monitor: {geometry.width}x{geometry.height} at {geometry.x},{geometry.y}")
    
    # Create manager and start wallpaper. The standalone test uses a regular
    # window because it does not own the Xfce desktop/icon layers.
    manager = WebWallpaperManager(display, desktop_layer=False)
    manager.start_wallpaper('test', url, geometry, fps=60, zoom=1.0)
    
    print("Web wallpaper started. Running for 10 seconds...")
    
    # Run for 10 seconds
    start_time = time.time()
    while time.time() - start_time < 10:
        # Process GTK events
        while Gtk.events_pending():
            Gtk.main_iteration()
        time.sleep(0.01)
    
    print("Stopping...")
    manager.stop_all()

if __name__ == '__main__':
    import sys
    url = sys.argv[1] if len(sys.argv) > 1 else None
    test_web_wallpaper(url)