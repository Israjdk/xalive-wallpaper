"""Finds video wallpapers downloaded from the Steam Workshop of Wallpaper Engine."""

import contextlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from http.cookies import SimpleCookie
from pathlib import Path
from urllib.parse import urlsplit

WALLPAPER_ENGINE_ID = '431960'
WORKSHOP_BROWSE_URL = 'https://steamcommunity.com/workshop/browse/'
WORKSHOP_DETAILS_URL = (
    'https://api.steampowered.com/ISteamRemoteStorage/GetPublishedFileDetails/v1/'
)
STEAM_ROOTS = (
    '~/.steam/steam',
    '~/.local/share/Steam',
    '~/.var/app/com.valvesoftware.Steam/.local/share/Steam',
    '~/.local/share/xalive/steam-content',
)


# Folders the user added by hand (set from the preferences).
extra_roots: list[str] = []
MOUNT_PARENTS = ('/media', '/run/media', '/mnt')
LIBRARY_NAMES = ('', 'SteamLibrary', 'Steam', 'steam', 'Games', 'games')
WORKSHOP_SORTS = {'trend': 'trend', 'recent': 'mostrecent', 'popular': 'totaluniquesubscribers'}
WORKSHOP_TYPES = {'Video': 'Video', 'Web': 'Web', 'Scene': 'Scene'}
# project.json "type" values that can be detected once Steam downloads an item.
INSTALLED_ITEM_TYPES = {'video': 'video', 'web': 'web', 'html': 'web', 'scene': 'scene'}
USER_AGENT = 'Mozilla/5.0 (X11; Linux x86_64) Xalive/1.0'


class SteamRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, allowed_host):
        super().__init__()
        self.allowed_host = allowed_host

    def redirect_request(self, request, file, code, message, headers, new_url):
        target = urlsplit(new_url)
        if target.scheme != 'https' or not self.allowed_host(target.hostname or ''):
            raise urllib.error.HTTPError(
                new_url, code, 'Refusing redirect outside Steam', headers, file
            )
        return super().redirect_request(request, file, code, message, headers, new_url)


class WorkshopAuthenticationError(RuntimeError):
    """Raised when Steam does not recognize the saved QR login session."""


def steam_login_cookie_header(cookies):
    """Build an authenticated Steam cookie header; sessionid is optional for GETs."""
    secure = cookies.get('steamLoginSecure')
    if not isinstance(secure, str) or not secure or any(char in secure for char in '\r\n;'):
        raise WorkshopAuthenticationError('Steam QR login is required')
    header = f'steamLoginSecure={secure}'
    session = cookies.get('sessionid')
    if session:
        if not isinstance(session, str) or any(char in session for char in '\r\n;'):
            raise WorkshopAuthenticationError('Steam QR login is required')
        header += f'; sessionid={session}'
    return header


def steam_cookie_header(cookies):
    """Build a Steam-only Cookie header from WebKit's authenticated session."""
    session = cookies.get('sessionid')
    if not isinstance(session, str) or not session:
        raise WorkshopAuthenticationError('Steam QR login is required')
    return steam_login_cookie_header(cookies)


def steam_cookies_from_website_data(cookies):
    steam_cookies = {}
    for cookie in cookies:
        domain = (cookie.get_domain() or '').lstrip('.')
        if domain == 'steamcommunity.com':
            steam_cookies[cookie.get_name()] = cookie.get_value()
    steam_login_cookie_header(steam_cookies)
    return steam_cookies


def steam_session_id_from_headers(headers):
    cookie_headers = (
        headers.get_all('Set-Cookie', [])
        if hasattr(headers, 'get_all')
        else [headers.get('Set-Cookie', '')]
    )
    for header in cookie_headers:
        parsed = SimpleCookie()
        parsed.load(header)
        session = parsed.get('sessionid')
        if (
            session is not None
            and session.value
            and not any(char in session.value for char in '\r\n;')
        ):
            return session.value
    return None


def save_steam_session_id(path, session_id):
    if (
        not isinstance(session_id, str)
        or not session_id
        or any(char in session_id for char in '\r\n;')
    ):
        raise ValueError('Invalid Steam session ID')
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary_path = tempfile.mkstemp(prefix='.sessionid-', dir=path.parent)
    temporary = Path(temporary_path)
    try:
        os.fchmod(descriptor, 0o600)
        with os.fdopen(descriptor, 'w', encoding='utf-8') as session_file:
            session_file.write(session_id)
            session_file.flush()
            os.fsync(session_file.fileno())
        temporary.replace(path)
    except Exception:
        with contextlib.suppress(OSError):
            os.close(descriptor)
        with contextlib.suppress(FileNotFoundError):
            temporary.unlink()
        raise


def load_steam_session_id(path):
    try:
        with Path(path).open(encoding='utf-8') as session_file:
            session_id = session_file.read(1025)
    except FileNotFoundError:
        return None
    if len(session_id) > 1024 or not session_id or any(char in session_id for char in '\r\n;'):
        raise ValueError('Invalid saved Steam session ID')
    return session_id


def clear_steam_session_id(path):
    with contextlib.suppress(FileNotFoundError):
        Path(path).unlink()


def parse_workshop_browse_response(page, wallpaper_type='Video'):
    """Read native Workshop cards from Steam's server-rendered page data."""
    selected_type = WORKSHOP_TYPES.get(wallpaper_type)
    if selected_type is None:
        raise ValueError('Invalid Steam Workshop type')
    script = None
    for match in re.finditer(r'<script\b([^>]*)>(.*?)</script\s*>', page, re.I | re.S):
        if re.search(r'\bid=["\']valve-ssr-data["\']', match.group(1), re.I):
            script = match.group(2)
            break
    if script is None:
        raise ValueError('Steam Workshop response did not contain result data')

    try:
        payload = json.loads(script)
        if not isinstance(payload, dict):
            raise ValueError('Steam Workshop returned invalid result data')
        user_config = payload.get('UserConfig')
        if not isinstance(user_config, dict):
            raise ValueError('Steam Workshop returned invalid session data')
        if user_config.get('logged_in') is not True:
            raise WorkshopAuthenticationError('Steam QR login is required')
        render_context = payload.get('renderContext')
        if not isinstance(render_context, dict) or not isinstance(
            render_context.get('queryData'), str
        ):
            raise ValueError('Steam Workshop returned invalid result data')
        query_data = json.loads(render_context['queryData'])
    except WorkshopAuthenticationError:
        raise
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('Steam Workshop returned invalid result data') from error

    response = None
    queries = query_data.get('queries') if isinstance(query_data, dict) else None
    if not isinstance(queries, list):
        raise ValueError('Steam Workshop returned invalid result data')
    for query in queries:
        if not isinstance(query, dict):
            continue
        key = query.get('queryKey')
        if isinstance(key, list) and key and key[0] == 'workshop_browse':
            response = (query.get('state') or {}).get('data')
            break
    if not isinstance(response, dict) or not isinstance(response.get('results'), list):
        raise ValueError('Steam Workshop response did not contain results')
    total = response.get('total_count', 0)
    pages = response.get('total_pages', 1)
    if not isinstance(total, int) or not isinstance(pages, int) or pages < 1:
        raise ValueError('Steam Workshop returned invalid pagination')

    items = []
    for item in response['results']:
        if not isinstance(item, dict):
            continue
        tags = item.get('tags', [])
        if not isinstance(tags, list) or not any(
            isinstance(tag, dict) and tag.get('tag') == selected_type for tag in tags
        ):
            continue
        item_id = str(item.get('publishedfileid', ''))
        preview = item.get('preview_url', '')
        preview_host = urlsplit(preview).hostname if isinstance(preview, str) else None
        if (
            not item_id.isdigit()
            or not isinstance(preview, str)
            or urlsplit(preview).scheme != 'https'
            or not preview_host
            or not _is_steam_image_host(preview_host)
        ):
            continue
        title = item.get('title')
        items.append(
            {
                'id': item_id,
                'title': title if isinstance(title, str) and title else item_id,
                'preview': preview,
                'description': item.get('short_description', ''),
                'subscriptions': item.get('subscriptions', 0),
                'tags': [
                    tag['tag'][:80]
                    for tag in tags
                    if isinstance(tag, dict)
                    and isinstance(tag.get('tag'), str)
                    and tag['tag'].strip()
                ],
                'file_size': item.get('file_size', 0),
                'favorited': item.get('favorited', 0),
                'views': item.get('views', 0),
            }
        )
    return {'items': items, 'total': total, 'pages': pages}


def search_workshop(query='', sort='trend', page=1, cookies=None, wallpaper_type='Video'):
    """Fetch one authenticated Workshop page without rendering the Steam website."""
    if not isinstance(page, int) or page < 1 or page > 1000:
        raise ValueError('Invalid Steam Workshop page')
    selected_type = WORKSHOP_TYPES.get(wallpaper_type)
    if selected_type is None:
        raise ValueError('Invalid Steam Workshop type')
    cookie_header = steam_login_cookie_header(cookies or {})
    params = {
        'appid': WALLPAPER_ENGINE_ID,
        'browsesort': WORKSHOP_SORTS.get(sort, WORKSHOP_SORTS['trend']),
        'section': 'readytouseitems',
        'p': str(page),
        'l': 'english',
        'requiredtags[]': selected_type,
    }
    if query.strip():
        params['searchtext'] = query.strip()[:100]
    url = WORKSHOP_BROWSE_URL + '?' + urllib.parse.urlencode(params)
    request = urllib.request.Request(
        url, headers={'User-Agent': USER_AGENT, 'Accept': 'text/html', 'Cookie': cookie_header}
    )
    opener = urllib.request.build_opener(
        SteamRedirectHandler(lambda host: host == 'steamcommunity.com')
    )
    with opener.open(request, timeout=20) as response:
        final_host = urlsplit(response.geturl()).hostname
        if final_host != 'steamcommunity.com':
            raise WorkshopAuthenticationError('Steam QR login is required')
        session_id = steam_session_id_from_headers(response.headers)
        body = response.read(5 * 1024 * 1024 + 1)
    if len(body) > 5 * 1024 * 1024:
        raise ValueError('Steam Workshop response is too large')
    result = parse_workshop_browse_response(
        body.decode('utf-8', 'replace'), wallpaper_type=selected_type
    )
    if session_id:
        result['sessionid'] = session_id
    if result['items']:
        try:
            details = fetch_workshop_item_details([item['id'] for item in result['items']])
        except (OSError, ValueError, RuntimeError) as error:
            result['details_error'] = str(error)
        else:
            for item in result['items']:
                detail = details.get(item['id'])
                if detail is not None:
                    item.update(detail)
    return result


def fetch_workshop_item_details(item_ids):
    """Fetch public item metadata, including animated preview URLs, without cookies."""
    ids = list(dict.fromkeys(str(item_id) for item_id in item_ids))
    if not ids or len(ids) > 100 or any(not item_id.isdigit() for item_id in ids):
        raise ValueError('Invalid Steam Workshop item IDs')
    form = {'itemcount': str(len(ids))}
    form.update({f'publishedfileids[{index}]': item_id for index, item_id in enumerate(ids)})
    request = urllib.request.Request(
        WORKSHOP_DETAILS_URL,
        data=urllib.parse.urlencode(form).encode(),
        headers={
            'User-Agent': USER_AGENT,
            'Accept': 'application/json',
            'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
        },
    )
    opener = urllib.request.build_opener(
        SteamRedirectHandler(lambda host: host == 'api.steampowered.com')
    )
    with opener.open(request, timeout=20) as response:
        if urlsplit(response.geturl()).hostname != 'api.steampowered.com':
            raise ValueError('Invalid Steam Workshop details response')
        body = response.read(5 * 1024 * 1024 + 1)
    if len(body) > 5 * 1024 * 1024:
        raise ValueError('Steam Workshop details response is too large')
    try:
        payload = json.loads(body.decode('utf-8', 'replace'))
    except ValueError as error:
        raise ValueError('Steam returned invalid Workshop details') from error
    details = (
        payload.get('response', {}).get('publishedfiledetails', [])
        if isinstance(payload, dict) and isinstance(payload.get('response'), dict)
        else None
    )
    if not isinstance(details, list):
        raise ValueError('Steam returned invalid Workshop details')

    requested = set(ids)
    found = {}
    for detail in details:
        if not isinstance(detail, dict) or detail.get('result') != 1:
            continue
        item_id = str(detail.get('publishedfileid', ''))
        preview = detail.get('preview_url')
        host = urlsplit(preview).hostname if isinstance(preview, str) else None
        if (
            item_id not in requested
            or str(detail.get('consumer_app_id', '')) != WALLPAPER_ENGINE_ID
            or not isinstance(preview, str)
            or urlsplit(preview).scheme != 'https'
            or not host
            or not _is_steam_image_host(host)
        ):
            continue
        metadata = {'preview': preview}
        for field in ('subscriptions', 'favorited', 'views', 'file_size'):
            value = detail.get(field)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                metadata[field] = value
        found[item_id] = metadata
    return found


def fetch_workshop_preview(url):
    """Fetch a bounded preview image from Steam's image CDN."""
    if not isinstance(url, str):
        raise ValueError('Invalid Steam Workshop preview URL')
    parsed = urlsplit(url)
    host = parsed.hostname
    if parsed.scheme != 'https' or not host or not _is_steam_image_host(host):
        raise ValueError('Invalid Steam Workshop preview URL')
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    opener = urllib.request.build_opener(SteamRedirectHandler(_is_steam_image_host))
    with opener.open(request, timeout=15) as response:
        final_host = urlsplit(response.geturl()).hostname
        if not final_host or not _is_steam_image_host(final_host):
            raise ValueError('Invalid Steam Workshop preview redirect')
        data = response.read(5 * 1024 * 1024 + 1)
    if len(data) > 5 * 1024 * 1024:
        raise ValueError('Steam Workshop preview is too large')
    return data


def subscribe_workshop_item(item_id, cookies):
    """Subscribe through Steam's authenticated community endpoint."""
    if not str(item_id).isdigit():
        raise ValueError('Invalid Steam Workshop item')
    cookie_header = steam_cookie_header(cookies)
    session_id = cookies.get('sessionid')
    request = urllib.request.Request(
        'https://steamcommunity.com/sharedfiles/subscribe',
        data=urllib.parse.urlencode(
            {'id': str(item_id), 'appid': WALLPAPER_ENGINE_ID, 'sessionid': session_id}
        ).encode(),
        headers={
            'User-Agent': USER_AGENT,
            'Accept': 'application/json, text/plain, */*',
            'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
            'Origin': 'https://steamcommunity.com',
            'Referer': f'https://steamcommunity.com/sharedfiles/filedetails/?id={item_id}',
            'Cookie': cookie_header,
        },
    )
    opener = urllib.request.build_opener(
        SteamRedirectHandler(lambda host: host == 'steamcommunity.com')
    )
    with opener.open(request, timeout=20) as response:
        if urlsplit(response.geturl()).hostname != 'steamcommunity.com':
            raise WorkshopAuthenticationError('Steam QR login is required')
        body = response.read(64 * 1024).decode('utf-8', 'replace')
    if not body:
        raise RuntimeError('Steam returned an empty subscription response')
    try:
        result = json.loads(body)
    except ValueError as error:
        raise ValueError('Steam returned an invalid subscription response') from error
    if not isinstance(result, dict) or result.get('success') not in (1, True, '1'):
        raise RuntimeError('Steam could not subscribe to this item')


def _is_steam_image_host(host):
    return (
        host.endswith('.steamusercontent.com')
        or host == 'steamusercontent.com'
        or host.endswith('.steamstatic.com')
        or host == 'steamstatic.com'
    )


def library_root(path):
    """Turn what the user picked into a Steam library root, or None.

    Accepts the library folder, its steamapps folder, or the workshop folder itself.
    """
    path = Path(path).expanduser()
    for candidate in (path, *path.parents)[:6]:
        if candidate.name == 'steamapps' and candidate.is_dir():
            return candidate.parent
        if (candidate / 'steamapps').is_dir():
            return candidate
    return None


def mounted_libraries():
    """Libraries on external or secondary drives, found by their usual mount points."""
    found = []
    user = os.environ.get('USER', '')
    bases = [Path(parent) for parent in ('/mnt',)]
    for parent in ('/media', '/run/media'):
        bases.append(Path(parent) / user)
        bases.append(Path(parent))
    for base in bases:
        try:
            drives = [entry for entry in base.iterdir() if entry.is_dir()]
        except OSError:
            continue
        for drive in drives:
            for name in LIBRARY_NAMES:
                candidate = drive / name if name else drive
                if (candidate / 'steamapps').is_dir():
                    found.append(candidate)
    return found


def steam_libraries():
    roots = []
    for root in STEAM_ROOTS:
        base = Path(root).expanduser()
        if (base / 'steamapps').is_dir():
            roots.append(base)
    roots.extend(mounted_libraries())
    for folder in extra_roots:
        root = library_root(folder)
        if root:
            roots.append(root)
    for base in list(roots):
        try:
            text = (base / 'steamapps' / 'libraryfolders.vdf').read_text(errors='replace')
        except OSError:
            continue
        roots.extend(
            Path(path)
            for path in re.findall(r'"path"\s+"([^"]+)"', text)
            if (Path(path) / 'steamapps').is_dir()
        )
    unique = []
    for root in roots:
        try:
            resolved = root.resolve()
        except OSError:
            continue
        if resolved not in unique:
            unique.append(resolved)
    return unique


def workshop_wallpapers():
    """Return [(title, path, kind)] for installed Workshop items.

    ``kind`` is one of ``'video'``, ``'web'`` or ``'scene'``. Web wallpapers are
    usually an ``index.html``/``index.json`` file, while Scenes are Wallpaper
    Engine packages (``scene.pkg``) that need the original engine to render.
    """
    found = []
    for library in steam_libraries():
        content = library / 'steamapps' / 'workshop' / 'content' / WALLPAPER_ENGINE_ID
        try:
            folders = sorted(path for path in content.iterdir() if path.is_dir())
        except OSError:
            continue
        for folder in folders:
            try:
                project = json.loads((folder / 'project.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                continue
            if not isinstance(project, dict):
                continue
            kind = INSTALLED_ITEM_TYPES.get(str(project.get('type', '')).lower())
            if kind is None:
                continue
            name = project.get('file')
            if not isinstance(name, str) or not name:
                continue
            wallpaper = (folder / name).resolve()
            # Never follow a "file" entry that points outside its own item folder.
            if folder.resolve() not in wallpaper.parents or not wallpaper.is_file():
                continue
            title = project.get('title')
            found.append(
                (title if isinstance(title, str) and title else folder.name, wallpaper, kind)
            )
    return found


def workshop_videos():
    """Return [(title, video_path)] for Workshop items whose type is video."""
    return [
        (title, path)
        for title, path, kind in workshop_wallpapers()
        if kind == 'video'
    ]


FLATPAK_STEAM = 'com.valvesoftware.Steam'


def steam_command():
    """Find the Steam client, preferring a native install."""
    if shutil.which('steam'):
        return ['steam']
    if shutil.which('flatpak'):
        listed = subprocess.run(['flatpak', 'info', FLATPAK_STEAM], capture_output=True, timeout=10)
        if listed.returncode == 0:
            return ['flatpak', 'run', FLATPAK_STEAM]
    return None


def launch_wallpaper_engine_for_workshop_sync():
    """Ask Steam to launch Wallpaper Engine and process pending subscriptions."""
    command = steam_command()
    if not command:
        return False
    subprocess.Popen(
        command + [f'steam://run/{WALLPAPER_ENGINE_ID}'],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    return True


def downloaded_folder(video):
    """The Workshop item folder of this video in a detected Steam library, else None."""
    folder = Path(video).resolve().parent
    if not folder.name.isdigit():
        return None
    contents = [
        library / 'steamapps' / 'workshop' / 'content' / WALLPAPER_ENGINE_ID
        for library in steam_libraries()
    ]
    return folder if folder.parent in contents else None


def delete_downloaded(video):
    """Delete a Workshop item folder. Only folders inside a Workshop content directory qualify."""
    folder = downloaded_folder(video)
    if folder is None:
        raise ValueError('not a Workshop item')
    shutil.rmtree(folder)


def wallpaper_engine_installed():
    """Whether Wallpaper Engine is installed in any detected Steam library."""
    return any(
        (library / 'steamapps' / f'appmanifest_{WALLPAPER_ENGINE_ID}.acf').is_file()
        for library in steam_libraries()
    )


def open_wallpaper_engine_install():
    """Open Wallpaper Engine's Steam install page without handling account credentials."""
    command = steam_command()
    if command:
        subprocess.Popen(
            command + [f'steam://install/{WALLPAPER_ENGINE_ID}'],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
        return 'steam'
    webbrowser.open('https://store.steampowered.com/app/431960/Wallpaper_Engine/')
    return 'web'
