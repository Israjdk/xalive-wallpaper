import ctypes
import ctypes.util

_X_ERROR_HANDLER_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p)
_X_ERROR_HANDLER = _X_ERROR_HANDLER_TYPE(lambda *_: 0)


class _XClientMessageData(ctypes.Union):
    _fields_ = [
        ('b', ctypes.c_char * 20),
        ('s', ctypes.c_short * 10),
        ('l', ctypes.c_long * 5),
    ]


class _XClientMessageEvent(ctypes.Structure):
    _fields_ = [
        ('type', ctypes.c_int),
        ('serial', ctypes.c_ulong),
        ('send_event', ctypes.c_int),
        ('display', ctypes.c_void_p),
        ('window', ctypes.c_ulong),
        ('message_type', ctypes.c_ulong),
        ('format', ctypes.c_int),
        ('data', _XClientMessageData),
    ]


class _XEvent(ctypes.Union):
    # XSendEvent expects a pointer to the full XEvent union.
    _fields_ = [('xclient', _XClientMessageEvent), ('pad', ctypes.c_long * 24)]


class XProps:
    """Minimal libX11 reader for window manager properties, without spawning xprop."""

    def __init__(self):
        lib = ctypes.util.find_library('X11')
        if lib is None:
            raise OSError('libX11 not found')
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
        # Windows can vanish between listing and querying; ignore those X errors.
        x.XSetErrorHandler(_X_ERROR_HANDLER)
        x.XChangeProperty.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.POINTER(ctypes.c_long),
            ctypes.c_int,
        ]
        x.XSendEvent.restype = ctypes.c_int
        x.XSendEvent.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_long,
            ctypes.POINTER(_XEvent),
        ]
        x.XMoveWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
        ]
        x.XMoveResizeWindow.argtypes = [
            ctypes.c_void_p,
            ctypes.c_ulong,
            ctypes.c_int,
            ctypes.c_int,
            ctypes.c_uint,
            ctypes.c_uint,
        ]
        x.XFlush.argtypes = [ctypes.c_void_p]
        self.display = x.XOpenDisplay(None)
        if not self.display:
            raise OSError('cannot open X display')
        self.root = x.XDefaultRootWindow(self.display)
        self.atoms = {}
        self.names = {}
        self._closed = False

    def close(self):
        """Close the X11 display connection."""
        if not self._closed and self.display:
            try:
                self.x.XCloseDisplay(self.display)
            except Exception:
                pass
            self.display = None
            self._closed = True

    def __del__(self):
        # Don't close in __del__ to avoid segfaults during interpreter shutdown
        # The display will be closed when the process exits
        pass

    def atom(self, name):
        value = self.atoms.get(name)
        if value is None:
            value = self.atoms[name] = self.x.XInternAtom(self.display, name.encode(), 0)
            self.names[value] = name
        return value

    def get(self, window, name, kind='cardinal'):
        # Returns a list of ints, atom names, or (for kind="text") a list of strings.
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

    def atom_name(self, value):
        name = self.names.get(value)
        if name is None:
            ptr = self.x.XGetAtomName(self.display, value)
            name = ctypes.string_at(ptr).decode() if ptr else ''
            if ptr:
                self.x.XFree(ptr)
            self.names[value] = name
        return name

    def delete(self, window, name):
        self.x.XDeleteProperty.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong]
        self.x.XDeleteProperty(self.display, window, self.atom(name))
        self.x.XFlush.argtypes = [ctypes.c_void_p]
        self.x.XFlush(self.display)

    def set_cardinal(self, window, name, value):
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

    def set_atoms(self, window, name, values):
        """Replace an ATOM-list property (for example ``_NET_WM_WINDOW_TYPE``)."""
        atoms = [self.atom(value) for value in values]
        data = (ctypes.c_long * len(atoms))(*atoms)
        self.x.XChangeProperty(self.display, window, self.atom(name), 4, 32, 0, data, len(atoms))
        self.x.XFlush(self.display)

    def send_client_message(self, window, message, values):
        """Send a root-window EWMH ClientMessage, the way wmctrl does."""
        event = _XEvent()
        event.xclient.type = 33  # ClientMessage
        event.xclient.send_event = 1
        event.xclient.window = window
        event.xclient.message_type = self.atom(message)
        event.xclient.format = 32
        for index, value in enumerate(values[:5]):
            event.xclient.data.l[index] = value
        # SubstructureRedirectMask | SubstructureNotifyMask
        self.x.XSendEvent(self.display, self.root, 0, (1 << 20) | (1 << 19), ctypes.byref(event))
        self.x.XFlush(self.display)

    def set_wm_state(self, window, atoms, add=True):
        """Add or remove EWMH window states, at most two per ClientMessage."""
        for index in range(0, len(atoms), 2):
            pair = [self.atom(value) for value in atoms[index : index + 2]]
            if len(pair) == 1:
                pair.append(0)
            self.send_client_message(window, '_NET_WM_STATE', [1 if add else 0, *pair, 1])

    def set_window_type(self, window, value='_NET_WM_WINDOW_TYPE_DESKTOP'):
        self.set_atoms(window, '_NET_WM_WINDOW_TYPE', [value])

    def active_window(self):
        values = self.get(self.root, '_NET_ACTIVE_WINDOW')
        return values[0] if values else 0

    def activate_window(self, window):
        # Source indication 2 (pager), no timestamp, no currently-active window hint.
        self.send_client_message(window, '_NET_ACTIVE_WINDOW', [2, 0, 0, 0, 0])

    def move_window(self, window, x, y):
        self.x.XMoveWindow(self.display, window, int(x), int(y))
        self.x.XFlush(self.display)

    def move_resize_window(self, window, x, y, width, height):
        self.x.XMoveResizeWindow(
            self.display, window, int(x), int(y), int(width), int(height)
        )
        self.x.XFlush(self.display)

