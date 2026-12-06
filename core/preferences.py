"""Preferences management for Xalive Wallpaper."""

import json
import math
import os
import shutil
from pathlib import Path

from .exceptions import PreferencesLoadError, PreferencesSaveError

FPS_LIMITS = (0, 60, 30, 24, 15)
ICON_SIZE_MIN = 24
ICON_SIZE_MAX = 128

MODE_PATTERN = __import__('re').compile(r'\d{3,5}x\d{3,5}(?:_\d+(?:\.\d+)?)?')


class WallpaperPreferences:
    """Manages user preferences with JSON persistence."""

    DEFAULTS = {
        'icon_size': 48,
        'show_icons': True,
        'language': 'auto',
        'icon_positions': {},
        'pause_on_activity': True,
        'pause_exceptions': [],
        'library_folder': '',
        'restore_last': True,
        'last_video': '',
        'last_fit': 'cover',
        'last_audio': False,
        'fps_limit': 0,
        'volume': 100,
        'favorites': [],
        'favorites_only': False,
        'workshop_favorites_only': False,
        'transition': True,
        'per_desktop': False,
        'desktop_videos': {},
        'desktop_positions': {},
        'resume_on_desktop_switch': True,
        'steam_folders': [],
        'monitor_modes': {},
        'monitor_videos': {},
        'preview_cache': True,
    }

    def __init__(self):
        config_home = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config'))
        self.path = config_home / 'xalive' / 'settings.json'
        legacy_path = config_home / 'livewallpaper' / 'settings.json'
        self.data = self.DEFAULTS.copy()

        if not self.path.exists() and legacy_path.is_file():
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(legacy_path, self.path)
            except OSError:
                pass

        self._load()

    def _load(self):
        try:
            saved = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return
        except (OSError, json.JSONDecodeError) as e:
            raise PreferencesLoadError(f'Failed to load preferences: {e}') from e

        if not isinstance(saved, dict):
            return

        self._merge_saved(saved)

    def _merge_saved(self, saved: dict):
        # Simple scalar values
        scalar_keys = {
            'icon_size': (int, ICON_SIZE_MIN, ICON_SIZE_MAX),
            'show_icons': bool,
            'language': ('auto', 'es', 'en'),
            'library_folder': str,
            'last_video': str,
            'last_fit': ('cover', 'contain'),
            'last_audio': bool,
            'fps_limit': FPS_LIMITS,
            'volume': (int, 0, 100),
            'transition': bool,
            'per_desktop': bool,
            'resume_on_desktop_switch': bool,
            'restore_last': bool,
            'preview_cache': bool,
            'pause_on_activity': bool,
        }

        for key, validator in scalar_keys.items():
            if key not in saved:
                continue
            value = saved[key]
            if isinstance(validator, tuple) and len(validator) == 3 and isinstance(validator[0], type):
                # (type, min, max)
                if isinstance(value, validator[0]) and validator[1] <= value <= validator[2]:
                    self.data[key] = value
            elif isinstance(validator, tuple):
                # enum
                if value in validator:
                    self.data[key] = value
            elif isinstance(validator, type) and isinstance(value, validator):
                self.data[key] = value

        # icon_size special handling
        if 'icon_size' in saved:
            size = saved['icon_size']
            if isinstance(size, int) and ICON_SIZE_MIN <= size <= ICON_SIZE_MAX:
                self.data['icon_size'] = size

        # volume special handling
        if 'volume' in saved:
            vol = saved['volume']
            if isinstance(vol, int) and not isinstance(vol, bool) and 0 <= vol <= 100:
                self.data['volume'] = vol

        # fps_limit
        if 'fps_limit' in saved and saved['fps_limit'] in FPS_LIMITS:
            self.data['fps_limit'] = saved['fps_limit']

        # last_fit
        if 'last_fit' in saved and saved['last_fit'] in ('cover', 'contain'):
            self.data['last_fit'] = saved['last_fit']

        # language
        if 'language' in saved and saved['language'] in ('auto', 'es', 'en'):
            self.data['language'] = saved['language']

        # Lists
        for key in ('pause_exceptions', 'favorites', 'steam_folders'):
            if key in saved and isinstance(saved[key], list):
                self.data[key] = [v for v in saved[key] if isinstance(v, str) and v]

        # Dicts with validation
        dict_validators = {
            'icon_positions': self._validate_positions,
            'desktop_videos': self._validate_desktop_videos,
            'desktop_positions': self._validate_desktop_positions,
            'monitor_modes': self._validate_monitor_modes,
            'monitor_videos': self._validate_monitor_videos,
        }

        for key, validator in dict_validators.items():
            if key in saved and isinstance(saved[key], dict):
                self.data[key] = validator(saved[key])

        # Booleans
        for key in (
            'favorites_only',
            'workshop_favorites_only',
            'transition',
            'per_desktop',
            'resume_on_desktop_switch',
            'restore_last',
            'last_audio',
            'show_icons',
            'preview_cache',
            'pause_on_activity',
        ):
            if key in saved and isinstance(saved[key], bool):
                self.data[key] = saved[key]

    def _validate_positions(self, data: dict) -> dict:
        result = {}
        for path, position in data.items():
            if (
                isinstance(path, str)
                and isinstance(position, list)
                and len(position) == 2
                and all(isinstance(v, int) for v in position)
            ):
                result[path] = position
        return result

    def _validate_desktop_videos(self, data: dict) -> dict:
        result = {}
        for index, path in data.items():
            if isinstance(index, str) and index.isdigit() and isinstance(path, str) and path:
                result[index] = path
        return result

    def _validate_desktop_positions(self, data: dict) -> dict:
        result = {}
        for desktop, pos in data.items():
            if isinstance(desktop, str) and isinstance(pos, list):
                valid = [
                    float(p)
                    for p in pos
                    if isinstance(p, (int, float)) and math.isfinite(p) and p >= 0
                ]
                if valid:
                    result[str(desktop)] = valid
        return result

    def _validate_monitor_modes(self, data: dict) -> dict:
        result = {}
        for name, mode in data.items():
            if isinstance(name, str) and isinstance(mode, str) and MODE_PATTERN.fullmatch(mode):
                result[name] = mode
        return result

    def _validate_monitor_videos(self, data: dict) -> dict:
        result = {}
        for name, path in data.items():
            if isinstance(name, str) and isinstance(path, str) and path:
                result[name] = path
        return result

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(
                json.dumps(self.data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8'
            )
            self.path.chmod(0o600)
        except OSError as e:
            raise PreferencesSaveError(f'Failed to save preferences: {e}') from e
