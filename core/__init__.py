"""Core modules for Xalive Wallpaper."""

from .exceptions import MpvError, PreferencesError, SteamError, X11Error, XaliveError
from .preferences import WallpaperPreferences
from .x11 import XProps, apply_saved_modes, query_outputs, set_output_mode

__all__ = [
    'XaliveError',
    'MpvError',
    'X11Error',
    'SteamError',
    'PreferencesError',
    'WallpaperPreferences',
    'XProps',
    'query_outputs',
    'set_output_mode',
    'apply_saved_modes',
]
