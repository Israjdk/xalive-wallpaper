"""Base classes and utilities for wallpaper sources."""

import gzip
import hashlib
import json
import os
import re
import threading
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from core.exceptions import SourceDownloadError, SourceFetchError

USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) Xalive/1.0'
VIDEO_TYPES = ('video/', 'application/octet-stream', 'binary/octet-stream')
PREVIEW_MAX_BYTES = 8 * 1024 * 1024

BROWSER_SITES = [
    ('MoeWalls', 'https://moewalls.com/'),
    ('MyLiveWallpapers', 'https://mylivewallpapers.com/'),
    ('MotionBGs', 'https://motionbgs.com/'),
    ('Pixabay (videos)', 'https://pixabay.com/videos/'),
    ('Internet Archive', 'https://archive.org/'),
]


@dataclass
class Item:
    title: str
    thumb: str
    page: str
    source: str
    detail: str = ''


def fetch(url: str, timeout: int = 20) -> tuple[bytes, str]:
    request = urllib.request.Request(url, headers={
        'User-Agent': USER_AGENT,
        'Accept-Encoding': 'gzip, deflate, br',
        'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
        'Accept-Language': 'en-US,en;q=0.5',
        'DNT': '1',
        'Connection': 'keep-alive',
        'Upgrade-Insecure-Requests': '1',
    })
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read()
        # Handle gzip compression
        encoding = response.headers.get('Content-Encoding', '')
        if encoding == 'gzip':
            data = gzip.decompress(data)
        elif encoding == 'deflate':
            import zlib
            data = zlib.decompress(data)
        return data, response.geturl()


def fetch_text(url: str, timeout: int = 20) -> tuple[str, str]:
    data, final_url = fetch(url, timeout)
    return data.decode('utf-8', 'replace'), final_url


def fetch_preview(url: str, timeout: int = 20) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        data = response.read(PREVIEW_MAX_BYTES + 1)
    if len(data) > PREVIEW_MAX_BYTES:
        raise SourceFetchError('Wallpaper preview is too large')
    return data


class Source:
    """Base class for wallpaper sources."""

    name = 'Unknown'
    needs_browser = False

    def search(self, query: str, page: int) -> list:
        raise NotImplementedError

    def resolve(self, item: 'Item') -> str | None:
        raise NotImplementedError


def unique_target(folder: str | Path, name: str) -> Path:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', '_', name).strip('. ') or 'wallpaper.mp4'
    target = Path(folder) / name
    counter = 1
    while target.exists():
        target = Path(folder) / f'{Path(name).stem} ({counter}){Path(name).suffix}'
        counter += 1
    return target


def download_file(
    url: str, folder: str | Path, progress: callable, cancelled: callable, referer: str = None
) -> Path:
    headers = {'User-Agent': USER_AGENT}
    if referer:
        headers['Referer'] = referer
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=30) as response:
        mime = (response.headers.get_content_type() or '').lower()
        if not mime.startswith(VIDEO_TYPES):
            raise SourceDownloadError('The link did not return a video.')
        name = (
            response.headers.get_filename()
            or Path(urllib.parse.unquote(urllib.parse.urlparse(response.geturl()).path)).name
        )
        target = unique_target(folder, name)
        partial = target.with_name(target.name + '.part')
        total = int(response.headers.get('Content-Length') or 0)
        done = 0
        try:
            with open(partial, 'wb') as out:
                while True:
                    if cancelled():
                        raise SourceDownloadError('Cancelled')
                    chunk = response.read(256 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    progress(done, total)
            partial.replace(target)
        except BaseException:
            partial.unlink(missing_ok=True)
            raise
    return target


AD_DOMAINS = [
    'doubleclick.net',
    'googlesyndication.com',
    'googleadservices.com',
    'adservice.google.com',
    'google-analytics.com',
    'googletagmanager.com',
    'adnxs.com',
    'taboola.com',
    'outbrain.com',
    'popads.net',
    'popcash.net',
    'propellerads.com',
    'exoclick.com',
    'exosrv.com',
    'juicyads.com',
    'adsterra.com',
    'highperformanceformat.com',
    'clickadu.com',
    'hilltopads.net',
    'onclickads.net',
    'trafficjunky.net',
    'trafficstars.com',
    'adcash.com',
    'mgid.com',
    'revcontent.com',
    'criteo.com',
    'criteo.net',
    'pubmatic.com',
    'rubiconproject.com',
    'openx.net',
    'amazon-adsystem.com',
    '2mdn.net',
    'adsrvr.org',
    'ad-maven.com',
    'admaven.com',
    'monetag.com',
    'a-ads.com',
    'bidvertiser.com',
    'yllix.com',
    'tsyndicate.com',
    'adskeeper.com',
    'adform.net',
    'smartadserver.com',
    'casalemedia.com',
    'advertising.com',
    'moatads.com',
    'scorecardresearch.com',
    'quantserve.com',
    'hotjar.com',
    'yandex.ru',
    'mc.yandex.ru',
    'pushnews.eu',
    'profitableratecpm.com',
    'effectivegatecpm.com',
    'pagead2.googlesyndication.com',
    'ezoic.net',
    'ezodn.com',
    'mediavine.com',
    'adthrive.com',
    'sharethrough.com',
    'tapad.com',
    'bluekai.com',
    'nr-data.net',
    'clarity.ms',
]
HIDE_SELECTORS = [
    '.adsbygoogle',
    'ins.adsbygoogle',
    "[id^='google_ads']",
    "[id^='div-gpt-ad']",
    "[class*='ad-banner']",
    "[class*='adsbox']",
    "[id*='ad-container']",
    '.advertisement',
    '.ad-slot',
    "iframe[src*='doubleclick']",
]


def adblock_rules_json() -> str:
    rules = []
    for domain in AD_DOMAINS:
        escaped = re.escape(domain).replace('\\-', '-')
        rules.append(
            {
                'trigger': {
                    'url-filter': r'^https?://([^/]+\.)?' + escaped + r'[:/]',
                    'load-type': ['third-party'],
                },
                'action': {'type': 'block'},
            }
        )
    rules.append(
        {
            'trigger': {'url-filter': '.*'},
            'action': {'type': 'css-display-none', 'selector': ', '.join(HIDE_SELECTORS)},
        }
    )
    return json.dumps(rules)


def registrable_domain(uri: str) -> str:
    host = urllib.parse.urlparse(uri or '').hostname or ''
    parts = host.split('.')
    if len(parts) >= 3 and parts[-2] in ('co', 'com', 'org', 'net', 'gov', 'ac'):
        return '.'.join(parts[-3:])
    return '.'.join(parts[-2:]) if len(parts) >= 2 else host


class WebGuard:
    """Stops pop-ups and page redirects to other sites that the user did not ask for."""

    def __init__(self, WebKit2, GLib):
        self.WebKit2 = WebKit2
        self.GLib = GLib
        self.trusted = ''

    def attach(self, view):
        view.connect('decide-policy', self.on_policy)
        view.connect('create', self.on_create)

    def navigate(self, view, uri):
        self.trusted = registrable_domain(uri)
        view.load_uri(uri)

    def on_policy(self, view, decision, kind):
        W = self.WebKit2
        if kind == W.PolicyDecisionType.NAVIGATION_ACTION:
            action = decision.get_navigation_action()
            nav = action.get_navigation_type()
            T = W.NavigationType
            if nav in (T.BACK_FORWARD, T.RELOAD) or (
                nav in (T.LINK_CLICKED, T.FORM_SUBMITTED) and action.is_user_gesture()
            ):
                self.trusted = registrable_domain(action.get_request().get_uri())
            return False
        if kind == W.PolicyDecisionType.RESPONSE:
            response = decision.get_response()
            mime = response.get_mime_type() or ''
            if mime.startswith('video/') or not decision.is_mime_type_supported():
                decision.download()
                return True
            if (
                decision.is_main_frame_main_resource()
                and mime.startswith('text/html')
                and self.trusted
                and registrable_domain(response.get_uri()) != self.trusted
            ):
                decision.ignore()
                return True
        return False

    def on_create(self, view, action):
        uri = action.get_request().get_uri()
        if registrable_domain(uri) == self.trusted and uri != view.get_uri():
            self.GLib.idle_add(view.load_uri, uri)
        elif (
            action.get_navigation_type() == self.WebKit2.NavigationType.LINK_CLICKED
            and action.is_user_gesture()
        ):
            self.GLib.idle_add(self.navigate, view, uri)
        return None


# Preview cache utilities (moved from xalive.py)

PREVIEW_CACHE = (
    Path(os.environ.get('XDG_CACHE_HOME', Path.home() / '.cache'))
    / 'xalive' / 'previews'
)
PREVIEW_DATA_LIMIT = 8 * 1024 * 1024
PREVIEW_CACHE_LOCK = threading.Lock()


def cached_preview_data(url, loader, enabled=True, cache_dir=PREVIEW_CACHE):
    cache_path = cache_dir / (hashlib.sha256(url.encode('utf-8')).hexdigest() + '.bin')
    if enabled:
        with PREVIEW_CACHE_LOCK:
            try:
                data = cache_path.read_bytes()
            except FileNotFoundError:
                pass
            else:
                if len(data) > PREVIEW_DATA_LIMIT:
                    raise ValueError('Cached preview is too large')
                os.utime(cache_path, None)
                return data

    data = loader()
    if not isinstance(data, bytes):
        raise ValueError('Preview loader returned invalid data')
    if len(data) > PREVIEW_DATA_LIMIT:
        raise ValueError('Preview image is too large to cache')
    if enabled:
        with PREVIEW_CACHE_LOCK:
            cache_dir.mkdir(parents=True, exist_ok=True)
            temporary = cache_path.with_name(
                f'.{cache_path.name}.{os.getpid()}.{threading.get_ident()}.tmp'
            )
            try:
                temporary.write_bytes(data)
                temporary.replace(cache_path)
                _trim_preview_cache(cache_dir)
            finally:
                temporary.unlink(missing_ok=True)
    return data


def _trim_preview_cache(cache_dir):
    files = [
        entry for entry in cache_dir.iterdir()
        if entry.is_file() and not entry.is_symlink()
    ]
    size = sum(entry.stat().st_size for entry in files)
    for entry in sorted(files, key=lambda path: path.stat().st_atime_ns):
        if size <= PREVIEW_CACHE_LIMIT:
            break
        size -= entry.stat().st_size
        entry.unlink()
