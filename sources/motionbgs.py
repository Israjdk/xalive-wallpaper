"""MotionBGs source."""

import html
import re
import urllib.parse

from core.exceptions import SourceParseError

from .base import Item, Source, fetch_text


class MotionBGs(Source):
    name = 'MotionBGs'
    needs_browser = False

    CARD = re.compile(
        r'<a title="([^"]*)" href=(/[^ >]+)>.*?<img [^>]*?src=([^ >]+)[^>]*>(.*?)</a>', re.S
    )

    def __init__(self):
        self.search_bases = {}

    def search(self, query: str, page: int) -> list:
        base = 'https://motionbgs.com/'
        if query:
            if query not in self.search_bases:
                _text, final = fetch_text(
                    'https://motionbgs.com/search?q=' + urllib.parse.quote_plus(query)
                )
                self.search_bases[query] = final
            base = self.search_bases[query]
        url = base if page == 1 else base.rstrip('/') + f'/{page}/'
        text, _ = fetch_text(url)
        items = []
        for title, href, thumb, rest in self.CARD.findall(text):
            if href.startswith(('/page/', '/dl/', '/tag:')):
                continue
            quality = re.search(r'class=frm>\s*([^<]*?)\s*<', rest)
            items.append(
                Item(
                    html.unescape(title).replace(' live wallpaper', ''),
                    urllib.parse.urljoin('https://motionbgs.com/', thumb),
                    urllib.parse.urljoin('https://motionbgs.com/', href),
                    self.name,
                    quality.group(1) if quality else '',
                )
            )
        return items

    def resolve(self, item):
        text, _ = fetch_text(item.page)
        for quality in ('4k', 'hd'):
            match = re.search(r'href=["\']?(/dl/%s/\d+/?)' % quality, text)
            if match:
                return urllib.parse.urljoin('https://motionbgs.com/', match.group(1))
        raise SourceParseError('No download link found.')
