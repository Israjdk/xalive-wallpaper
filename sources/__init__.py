"""Wallpaper source modules."""

from .base import (
    Item, Source, BROWSER_SITES, VIDEO_TYPES, WebGuard,
    adblock_rules_json, registrable_domain, cached_preview_data,
    unique_target, download_file, fetch_preview, fetch, fetch_text,
)
from .moewalls import MoeWalls
from .motionbgs import MotionBGs
from .internet_archive import InternetArchive
from .steamweb import SteamWebWallpaperSource

SOURCES = [MoeWalls(), MotionBGs(), InternetArchive()]
WEB_SOURCES = [SteamWebWallpaperSource()]

__all__ = [
    'Source', 'Item', 'BROWSER_SITES', 'VIDEO_TYPES', 'WebGuard',
    'adblock_rules_json', 'registrable_domain', 'cached_preview_data',
    'unique_target', 'download_file', 'fetch_preview', 'fetch', 'fetch_text',
    'MoeWalls', 'MotionBGs', 'InternetArchive', 'SteamWebWallpaperSource',
    'SOURCES', 'WEB_SOURCES',
]
