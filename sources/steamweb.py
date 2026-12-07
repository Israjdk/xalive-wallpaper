"""Steam Workshop Web Wallpaper source - search and download HTML/CSS/JS wallpapers."""

import gzip
import html
import json
import os
import re
import shutil
import tempfile
import threading
import urllib.parse
import urllib.request
from pathlib import Path

from core.exceptions import SourceError, SourceFetchError, SourceParseError
from .base import Source, Item, fetch_text, fetch_preview, unique_target, download_file, VIDEO_TYPES


class SteamWebWallpaperSource(Source):
    """Steam Workshop Web Wallpaper source (HTML/CSS/JS wallpapers)."""

    name = 'Steam Workshop (Web)'
    needs_browser = False
    WALLPAPER_ENGINE_ID = '431960'
    WORKSHOP_BROWSE_URL = 'https://steamcommunity.com/workshop/browse/'
    WORKSHOP_DETAILS_URL = (
        'https://api.steampowered.com/ISteamRemoteStorage/'
        'GetPublishedFileDetails/v1/'
    )
    USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) Xalive/1.0'

    WORKSHOP_SORTS = {
        'trend': 'trend',
        'recent': 'mostrecent',
        'popular': 'totaluniquesubscribers',
        'updated': 'lastupdated',
    }

    def search(
        self,
        query: str = '',
        page: int = 1,
        sort: str = 'trend',
        wallpaper_type: str = 'Web',
        cookies: dict | None = None,
        *,
        days: str = 'auto',
        required_tags: list[str] | tuple[str, ...] | None = None,
        excluded_tags: list[str] | tuple[str, ...] | None = None,
    ) -> list[Item]:
        """Search for wallpapers on Steam Workshop."""
        if not isinstance(page, int) or page < 1 or page > 1000:
            raise ValueError('Invalid Steam Workshop page')

        # Valid wallpaper types for Steam Workshop ('All' or '' searches all types)
        VALID_TYPES = {'Video', 'Web', 'Scene', 'Audio', 'Application', 'Game', 'Software'}
        selected_type = wallpaper_type if wallpaper_type in VALID_TYPES else None
        if wallpaper_type not in VALID_TYPES and wallpaper_type not in ('', 'All', None):
            selected_type = 'Web'

        browsesort = self.WORKSHOP_SORTS.get(sort, self.WORKSHOP_SORTS['trend'])
        clean_query = query.strip()[:100]
        params = [
            ('appid', self.WALLPAPER_ENGINE_ID),
            ('browsesort', browsesort),
            ('section', 'readytouseitems'),
            ('p', str(page)),
            ('numperpage', '30'),
            ('l', 'english'),
        ]
        if browsesort == 'trend':
            days_str = str(days) if days is not None else 'auto'
            effective_days = ('-1' if clean_query else '7') if days_str == 'auto' else days_str
            params.append(('days', effective_days))
        if clean_query:
            params.append(('searchtext', clean_query))

        all_required: list[str] = []
        if selected_type is not None:
            all_required.append(selected_type)
        for tag in required_tags or ():
            if isinstance(tag, str) and tag.strip() and tag.strip()[:80] not in all_required:
                all_required.append(tag.strip()[:80])
        for tag in all_required:
            params.append(('requiredtags[]', tag))
        for tag in excluded_tags or ():
            if isinstance(tag, str) and tag.strip() and tag.strip()[:80] not in all_required:
                params.append(('excludedtags[]', tag.strip()[:80]))

        url = self.WORKSHOP_BROWSE_URL + '?' + urllib.parse.urlencode(params)

        try:
            # Use custom request with proper headers
            headers = {
                'User-Agent': self.USER_AGENT,
                'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                'Accept-Language': 'en-US,en;q=0.5',
                'Accept-Encoding': 'gzip, deflate, br',
                'DNT': '1',
                'Connection': 'keep-alive',
                'Upgrade-Insecure-Requests': '1',
            }
            if cookies:
                cookie_header = steam_cookie_header(cookies)
                if cookie_header:
                    headers['Cookie'] = cookie_header

            request = urllib.request.Request(url, headers=headers)
            opener = urllib.request.build_opener(
                SteamWebRedirectHandler(lambda host: host == 'steamcommunity.com')
            )
            with opener.open(request, timeout=20) as response:
                data = response.read()
                # Handle gzip compression
                encoding = response.headers.get('Content-Encoding', '')
                if encoding == 'gzip':
                    data = gzip.decompress(data)
                elif encoding == 'deflate':
                    import zlib
                    data = zlib.decompress(data)
                text = data.decode('utf-8', 'replace')
            return self._parse_workshop_browse(text, wallpaper_type=selected_type)
        except urllib.error.HTTPError as e:
            if e.code == 403:
                raise SourceFetchError('Steam blocked the request (403). Try logging in with QR.')
            elif e.code == 429:
                raise SourceFetchError('Rate limited by Steam. Please wait.')
            raise SourceFetchError(f'HTTP error: {e}')
        except Exception as e:
            raise SourceFetchError(f'Failed to search Steam Workshop: {e}')

    def _parse_workshop_browse(self, html_text: str, wallpaper_type: str | None = 'Web') -> list[Item]:
        """Parse Steam Workshop browse response for web wallpapers."""
        script = None
        for match in re.finditer(r'<script\b([^>]*)>(.*?)</script\s*>', html_text, re.I | re.S):
            if re.search(r'\bid=["\']valve-ssr-data["\']', match.group(1), re.I):
                script = match.group(2)
                break

        if script is None:
            # Fallback: try to find data in other script tags
            for match in re.finditer(r'<script\b[^>]*>(.*?)</script\s*>', html_text, re.I | re.S):
                content = match.group(1)
                if 'workshop_browse' in content or 'publishedfileid' in content:
                    script = content
                    break

        if script is None:
            # Debug: save HTML for debugging
            import tempfile
            debug_path = Path(tempfile.gettempdir()) / 'steam_debug.html'
            debug_path.write_text(html_text[:50000], encoding='utf-8')
            raise SourceParseError(
                'Steam Workshop response did not contain result data. '
                f'Debug HTML saved to {debug_path}'
            )

        try:
            payload = json.loads(script)
            if not isinstance(payload, dict):
                raise SourceParseError('Invalid payload type')

            user_config = payload.get('UserConfig')
            if not isinstance(user_config, dict) or user_config.get('logged_in') is not True:
                raise SourceError('Steam QR login is required')

            render_context = payload.get('renderContext')
            if not isinstance(render_context, dict) or not isinstance(render_context.get('queryData'), str):
                raise SourceParseError('Invalid render context')

            query_data = json.loads(render_context['queryData'])
            response = None
            queries = query_data.get('queries') if isinstance(query_data, dict) else None

            if not isinstance(queries, list):
                raise SourceParseError('Invalid queries data')

            for query in queries:
                if not isinstance(query, dict):
                    continue
                key = query.get('queryKey')
                if isinstance(key, list) and key and key[0] == 'workshop_browse':
                    response = (query.get('state') or {}).get('data')
                    break

            if not isinstance(response, dict) or not isinstance(response.get('results'), list):
                raise SourceParseError('No results in response')

            total = response.get('total_count', 0)
            pages = response.get('total_pages', 1)

            items = []
            for item in response['results']:
                if not isinstance(item, dict):
                    continue

                # Filter by wallpaper type when specified
                tags = item.get('tags', [])
                if wallpaper_type is not None and (
                    not isinstance(tags, list)
                    or not any(
                        isinstance(tag, dict) and tag.get('tag') == wallpaper_type for tag in tags
                    )
                ):
                    continue

                item_id = str(item.get('publishedfileid', ''))
                preview = item.get('preview_url', '')
                preview_host = urllib.parse.urlsplit(preview).hostname if isinstance(preview, str) else None

                if (
                    not item_id.isdigit()
                    or not isinstance(preview, str)
                    or urllib.parse.urlsplit(preview).scheme != 'https'
                    or not preview_host
                    or not self._is_steam_image_host(preview_host)
                ):
                    continue

                items.append(Item(
                    title=item.get('title', item_id) if isinstance(item.get('title'), str) and item.get('title') else item_id,
                    thumb=preview,
                    page=f'https://steamcommunity.com/sharedfiles/filedetails/?id={item_id}',
                    source=self.name,
                    detail=item.get('short_description', ''),
                ))

            return items

        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as e:
            raise SourceParseError(f'Failed to parse Steam Workshop response: {e}')

    def resolve(self, item: Item) -> str | None:
        """Get download URL for a web wallpaper item."""
        # For web wallpapers, we need to download the actual HTML/CSS/JS files
        # This is done via the workshop download mechanism
        # The actual files are downloaded by Steam when subscribed
        # We need to trigger subscription and then find the downloaded files
        return None  # Handled by subscription

    def _is_steam_image_host(self, host: str) -> bool:
        return (
            host.endswith('.steamusercontent.com')
            or host == 'steamusercontent.com'
            or host.endswith('.steamstatic.com')
            or host == 'steamstatic.com'
        )

    def fetch_preview(self, url: str, timeout: int = 20) -> bytes:
        """Fetch preview image from Steam CDN."""
        return fetch_preview(url, timeout)


# Helper functions for Steam Workshop interaction
class SteamWebRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_host):
        super().__init__()
        self.allowed_host = allowed_host

    def redirect_request(self, request, file, code, message, headers, new_url):
        target = urllib.parse.urlsplit(new_url)
        if target.scheme != 'https' or not self.allowed_host(target.hostname or ''):
            raise urllib.error.HTTPError(
                new_url, code, 'Refusing redirect outside Steam', headers, file
            )
        return super().redirect_request(request, file, code, message, headers, new_url)


def steam_cookie_header(cookies: dict) -> str:
    """Build Steam cookie header for authenticated requests."""
    secure = cookies.get('steamLoginSecure')
    if not isinstance(secure, str) or not secure:
        raise ValueError('Steam login required')
    header = f'steamLoginSecure={secure}'
    session = cookies.get('sessionid')
    if session:
        header += f'; sessionid={session}'
    return header


def steam_cookies_from_website_data(cookies) -> dict:
    """Extract Steam cookies from WebKit cookie manager."""
    steam_cookies = {}
    for cookie in cookies:
        domain = (cookie.get_domain() or '').lstrip('.')
        if domain == 'steamcommunity.com':
            steam_cookies[cookie.get_name()] = cookie.get_value()
    return steam_cookies


def save_steam_session_id(path: str, session_id: str):
    """Save Steam session ID securely."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(prefix='.sessionid-', dir=path.parent)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as f:
            f.write(session_id)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary_path, path)
    except Exception:
        try:
            os.close(descriptor)
        except OSError:
            pass
        try:
            os.unlink(temporary_path)
        except FileNotFoundError:
            pass
        raise


def load_steam_session_id(path: str) -> str | None:
    try:
        with Path(path).open(encoding='utf-8') as f:
            session_id = f.read(1025)
    except FileNotFoundError:
        return None
    if len(session_id) > 1024 or not session_id or any(c in session_id for c in '\r\n;'):
        raise ValueError('Invalid saved Steam session ID')
    return session_id


def clear_steam_session_id(path: str):
    try:
        Path(path).unlink()
    except FileNotFoundError:
        pass


def workshop_videos() -> list[tuple[str, Path]]:
    """Get installed video wallpapers from Steam Workshop."""
    from .steam import steam_libraries
    found = []
    for library in steam_libraries():
        content = library / 'steamapps' / 'workshop' / 'content' / '431960'
        try:
            folders = sorted(p for p in content.iterdir() if p.is_dir())
        except OSError:
            continue
        for folder in folders:
            try:
                project = json.loads((folder / 'project.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if not isinstance(project, dict):
                continue
            ptype = str(project.get('type', '')).lower()
            if ptype not in ('web', 'html', 'scene'):
                continue
            name = project.get('file')
            if not isinstance(name, str) or not name:
                continue
            web_file = (folder / name).resolve()
            if folder.resolve() not in web_file.parents or not web_file.is_file():
                continue
            title = project.get('title')
            found.append((title if isinstance(title, str) and title else folder.name, web_file))
    return found


def download_web_wallpaper(url: str, folder: str | Path, progress: callable, cancelled: callable, referer: str = None) -> Path:
    """Download a web wallpaper (HTML/CSS/JS) from Steam Workshop."""
    # For web wallpapers, we subscribe via Steam and Steam downloads it
    # This function is a placeholder - actual download happens via Steam client
    raise NotImplementedError('Web wallpapers are downloaded via Steam subscription')


# Steam Workshop subscription (triggers download via Steam client)
def subscribe_workshop_item(item_id: str, cookies: dict) -> dict:
    """Subscribe to a Steam Workshop item."""
    if not str(item_id).isdigit():
        raise ValueError('Invalid Steam Workshop item')

    cookie_header = steam_cookie_header(cookies)
    session_id = cookies.get('sessionid')

    import urllib.parse
    request = urllib.request.Request(
        'https://steamcommunity.com/sharedfiles/subscribe',
        data=urllib.parse.urlencode({
            'id': str(item_id),
            'appid': '431960',
            'sessionid': session_id
        }).encode(),
        headers={
            'User-Agent': 'Mozilla/5.0 (X11; Linux x86_64) Xalive/1.0',
            'Accept': 'application/json, text/plain, */*',
            'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
            'Origin': 'https://steamcommunity.com',
            'Referer': f'https://steamcommunity.com/sharedfiles/filedetails/?id={item_id}',
            'Cookie': cookie_header,
        },
    )
    opener = urllib.request.build_opener(
        SteamWebRedirectHandler(lambda host: host == 'steamcommunity.com')
    )
    with opener.open(request, timeout=20) as response:
        if urllib.parse.urlsplit(response.geturl()).hostname != 'steamcommunity.com':
            raise ValueError('Steam QR login is required')
        body = response.read(64 * 1024).decode('utf-8', 'replace')
    if not body:
        raise RuntimeError('Steam returned an empty subscription response')
    try:
        result = json.loads(body)
    except ValueError as e:
        raise ValueError('Steam returned an invalid subscription response') from e
    if not isinstance(result, dict) or result.get('success') not in (1, True, '1'):
        raise RuntimeError('Steam could not subscribe to this item')
    return result


def launch_wallpaper_engine_for_workshop():
    """Ask Steam to launch Wallpaper Engine to process subscriptions."""
    import shutil, subprocess
    if shutil.which('steam'):
        subprocess.Popen(
            ['steam', 'steam://run/431960'],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            start_new_session=True
        )
        return True
    if shutil.which('flatpak'):
        listed = subprocess.run(
            ['flatpak', 'info', 'com.valvesoftware.Steam'],
            capture_output=True, timeout=10
        )
        if listed.returncode == 0:
            subprocess.Popen(
                ['flatpak', 'run', 'com.valvesoftware.Steam', 'steam://run/431960'],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                start_new_session=True
            )
            return True
    return False