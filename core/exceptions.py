"""Exception hierarchy for Xalive Wallpaper."""


class XaliveError(Exception):
    """Base exception for Xalive Wallpaper."""

    pass


class MpvError(XaliveError):
    """Errors related to MPV player."""

    pass


class MpvStartError(MpvError):
    """Failed to start MPV player."""

    pass


class MpvIpcError(MpvError):
    """MPV IPC communication error."""

    pass


class X11Error(XaliveError):
    """Errors related to X11/WM operations."""

    pass


class X11DisplayError(X11Error):
    """Cannot connect to X11 display."""

    pass


class X11WindowError(X11Error):
    """Window management error (stacking, properties, etc.)."""

    pass


class X11PropertyError(X11Error):
    """X11 property read/write error."""

    pass


class SteamError(XaliveError):
    """Errors related to Steam Workshop integration."""

    pass


class SteamAuthError(SteamError):
    """Steam authentication failed (QR login, cookies, etc.)."""

    pass


class SteamApiError(SteamError):
    """Steam Web API error."""

    pass


class SteamDownloadError(SteamError):
    """Steam Workshop download error."""

    pass


class WorkshopAuthenticationError(SteamError):
    """Steam Workshop authentication failed (QR login, session expired, etc.)."""

    pass


class PreferencesError(XaliveError):
    """Configuration/preferences error."""

    pass


class PreferencesLoadError(PreferencesError):
    """Failed to load preferences."""

    pass


class PreferencesSaveError(PreferencesError):
    """Failed to save preferences."""

    pass


class SourceError(XaliveError):
    """Wallpaper source (download/catalog) error."""

    pass


class SourceFetchError(SourceError):
    """Failed to fetch from wallpaper source."""

    pass


class SourceParseError(SourceError):
    """Failed to parse wallpaper source response."""

    pass


class SourceDownloadError(SourceError):
    """Failed to download wallpaper."""

    pass
