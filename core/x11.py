"""X11/WM utilities: xrandr, wmctrl, XProps."""

import ctypes
import ctypes.util
import re
import subprocess

from .exceptions import X11DisplayError, X11Error, X11WindowError

MODE_PATTERN = re.compile(r'\d{3,5}x\d{3,5}(?:_\d+(?:\.\d+)?)?')
OUTPUT_PATTERN = re.compile(
    r'^(\S+) (connected|disconnected)(?: primary)?(?: (\d+)x(\d+)\+(-?\d+)\+(-?\d+))?'
)

_X_ERROR_HANDLER_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_X_ERROR_HANDLER = _X_ERROR_HANDLER_TYPE(lambda *_: 0)


class XProps:
    """Minimal libX11 reader for window manager properties."""

    def __init__(self):
        lib = ctypes.util.find_library('X11')
        if lib is None:
            raise X11DisplayError('libX11 not found')
        x = self.x = ctypes.CDLL(lib)
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XInternAtom.restype = ctypes.c_ulong
        x.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
        x.XGetAtomName.restype = ctypes.c_void_p
        x.XGetAtomName.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        x.XFree.argtypes = [ctypes.c_void_p]
        x.XGetWindowProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_long,
            ctypes.c_long,
            ctypes.c_int,
            ctypes.c_ulong,
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_int),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_ulong),
            ctypes.POINTER(ctypes.c_void_p),
        ]
        x.XSetErrorHandler.restype = ctypes.c_void_p
        x.XSetErrorHandler.argtypes = [_X_ERROR_HANDLER_TYPE]
        x.XSetErrorHandler(_X_ERROR_HANDLER)
        self.display = x.XOpenDisplay(None)
        if not self.display:
            raise X11DisplayError('cannot open X display')
        self.root = x.XDefaultRootWindow(self.display)
        self.atoms = {}
        self.names = {}

    def atom(self, name: str) -> int:
        value = self.atoms.get(name)
        if value is None:
            value = self.atoms[name] = self.x.XInternAtom(self.display, name.encode(), 0)
            self.names[value] = name
        return int(value)

    def get(self, window: int, name: str, kind: str = 'cardinal') -> list[int | str]:
        x = self.x
        actual, fmt = ctypes.c_ulong(), ctypes.c_int()
        count, after = ctypes.c_ulong(), ctypes.c_ulong()
        data = ctypes.c_void_p()
        status = x.XGetWindowProperty(
            self.display,
            window,
            self.atom(name),
            0,
            4096,
            0,
            0,
            ctypes.byref(actual),
            ctypes.byref(fmt),
            ctypes.byref(count),
            ctypes.byref(after),
            ctypes.byref(data),
        )
        if status != 0 or not data.value or fmt.value == 0:
            return []
        try:
            n = count.value
            if fmt.value == 32:
                values = ctypes.cast(data, ctypes.POINTER(ctypes.c_long))[:n]
                values = [v & 0xFFFFFFFF for v in values]
                if kind == 'atom':
                    return [self.atom_name(v) for v in values]
                return values
            if fmt.value == 8:
                raw = ctypes.string_at(data.value, n)
                return [s.decode('utf-8', 'replace') for s in raw.split(b'\0') if s]
            return []
        finally:
            x.XFree(data)

    def atom_name(self, value: int) -> str:
        name = self.names.get(value)
        if name is None:
            ptr = self.x.XGetAtomName(self.display, value)
            name = ctypes.string_at(ptr).decode() if ptr else ''
            if ptr:
                self.x.XFree(ptr)
            self.names[value] = name
        return str(name)

    def delete(self, window: int, name: str):
        self.x.XDeleteProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
        self.x.XDeleteProperty(self.display, window, self.atom(name))
        self.x.XFlush.argtypes = [ctypes.c_void_p]
        self.x.XFlush(self.display)

    def set_cardinal(self, window: int, name: str, value: int):
        self.x.XChangeProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_long),
            ctypes.c_int,
        ]
        data = (ctypes.c_long * 1)(value)
        self.x.XChangeProperty(self.display, window, self.atom(name), 6, 32, 0, data, 1)
        self.x.XFlush.argtypes = [ctypes.c_void_p]
        self.x.XFlush(self.display)


def query_outputs():
    """Connected monitors from xrandr: name, current mode, position and available modes."""
    try:
        result = subprocess.run(['xrandr', '--query'], capture_output=True, text=True, timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        return []
    outputs = []
    current = None
    for line in result.stdout.splitlines():
        if line[:1].isspace():
            if current is None:
                continue
            parts = line.split()
            if parts and MODE_PATTERN.fullmatch(parts[0]):
                if parts[0] not in current['modes']:
                    current['modes'].append(parts[0])
                if any('*' in rate for rate in parts[1:]):
                    current['mode'] = parts[0]
                if any('+' in rate for rate in parts[1:]):
                    current['preferred'] = parts[0]
            continue
        match = OUTPUT_PATTERN.match(line)
        if match is None or match.group(2) != 'connected':
            current = None
            continue
        current = {
            'name': match.group(1),
            'mode': None,
            'preferred': None,
            'modes': [],
            'geometry': tuple(int(v) for v in match.group(3, 4, 5, 6)) if match.group(3) else None,
        }
        outputs.append(current)
    for output in outputs:
        if output['mode'] is None and output['geometry'] is not None:
            output['mode'] = f'{output["geometry"][0]}x{output["geometry"][1]}'
    return outputs


def set_output_mode(name: str, mode: str) -> tuple[bool, str]:
    output = next((item for item in query_outputs() if item['name'] == name), None)
    if output is None or output['geometry'] is None:
        return False, f'{name} is not an active monitor'
    try:
        result = subprocess.run(
            ['xrandr', '--output', name, '--mode', mode], capture_output=True, text=True, timeout=15
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, str(error)
    return result.returncode == 0, result.stderr.strip()


def apply_saved_modes(preferences):
    for output in query_outputs():
        if output['geometry'] is None:
            continue
        mode = preferences.data['monitor_modes'].get(output['name'])
        if mode and mode in output['modes'] and mode != output['mode']:
            ok, message = set_output_mode(output['name'], mode)
            if not ok:
                pass  # logged elsewhere


def find_xfdesktop_window(display, GdkX11):
    wmctrl = shutil.which('wmctrl')
    if wmctrl is None:
        raise X11WindowError(
            'wmctrl is required for XFCE desktop stacking (on Linux Mint: sudo apt install wmctrl).'
        )

    result = subprocess.run([wmctrl, '-l', '-x'], capture_output=True, text=True, check=False)
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip()
        raise X11WindowError(f'Could not inspect XFCE windows with wmctrl: {message}')

    for line in result.stdout.splitlines():
        fields = line.split(maxsplit=3)
        if len(fields) < 3 or fields[2].casefold() != 'xfdesktop.xfdesktop':
            continue
        try:
            xid = int(fields[0], 16)
        except ValueError as error:
            raise X11WindowError('wmctrl returned an invalid XFCE window ID.') from error
        window = GdkX11.X11Window.foreign_new_for_display(display, xid)
        if window is None:
            raise X11WindowError("Could not access XFCE's desktop window.")
        return window

    raise X11WindowError("Could not find XFCE's desktop window for video stacking.")


def query_style(self) -> int | None:
    result = subprocess.run(
        ['xfconf-query', '-c', 'xfce4-desktop', '-p', '/desktop-icons/style'],
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode == 0:
        try:
            return int(result.stdout.strip())
        except ValueError as error:
            raise X11Error('XFCE returned an invalid desktop icon style.') from error

    message = (result.stderr + result.stdout).lower()
    if 'does not exist' in message or 'no existe' in message:
        return None
    raise X11Error(f'Could not read XFCE desktop settings: {message.strip()}')


def set_style(self, value: int, create: bool = False):
    command = ['xfconf-query', '-c', 'xfce4-desktop', '-p', '/desktop-icons/style']
    if create:
        command.extend(['-n', '-t', 'int'])
    command.extend(['-s', str(value)])
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode != 0:
        message = (result.stderr or result.stdout).strip()
        raise X11Error(f'Could not change XFCE desktop icon style: {message}')


import shutil
