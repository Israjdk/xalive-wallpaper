"""Autostart management for Xalive Wallpaper."""

import os
import sys
from pathlib import Path

AUTOSTART_FILE = (
    Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config'))
    / 'autostart'
    / 'xalive.desktop'
)
LEGACY_AUTOSTART_FILE = AUTOSTART_FILE.with_name('livewallpaper.desktop')


def desktop_quote(text: str) -> str:
    return (
        '"'
        + text.replace('\\', '\\\\').replace('"', '\\"').replace('`', '\\`').replace('$', '\\$')
        + '"'
    )


class AutostartManager:
    """Manages XDG autostart entry for Xalive Wallpaper."""

    def __init__(self):
        self.path = AUTOSTART_FILE
        self.legacy_path = LEGACY_AUTOSTART_FILE

    @property
    def enabled(self) -> bool:
        return self.path.is_file()

    def set_enabled(self, enabled: bool):
        self.legacy_path.unlink(missing_ok=True)
        if not enabled:
            self.path.unlink(missing_ok=True)
            return

        script = Path(sys.argv[0]).resolve()
        command = f'{desktop_quote(sys.executable)} {desktop_quote(str(script))} --background'
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            '[Desktop Entry]\n'
            'Type=Application\n'
            'Name=Xalive Wallpaper\n'
            'Comment=Animated video wallpaper\n'
            f'Exec={command}\n'
            'Icon=video-display\n'
            'Terminal=false\n'
            'X-GNOME-Autostart-enabled=true\n'
            'X-GNOME-Autostart-Delay=3\n',
            encoding='utf-8',
        )
