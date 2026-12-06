"""MoeWalls source."""

import html
import re
import urllib.parse

from .base import Item, Source, fetch_text


class MoeWalls(Source):
    name = 'MoeWalls'
    needs_browser = True

    ARTICLE = re.compile(
        r'<article[^>]*>.*?<a title="([^"]*)" class="g1-frame" href="([^"]+)">.*?'
        r'<img[^>]* src="([^"]+)"',
        re.S,
    )

    def search(self, query: str, page: int) -> list:
        path = 'https://moewalls.com/' + (f'page/{page}/' if page > 1 else '')
        if query:
            path += '?s=' + urllib.parse.quote_plus(query)
        text, _ = fetch_text(path)
        items = []
        for chunk in text.split('<article')[1:]:
            match = self.ARTICLE.search('<article' + chunk.split('</article>')[0] + '</article>')
            if match:
                title, page_url, thumb = match.groups()
                resolution = re.search(r'entry-resolutions"><a[^>]*>([^<]*)<', chunk)
                resolution = resolution.group(1) if resolution else ''
                items.append(
                    Item(
                        html.unescape(title).replace(' Live Wallpaper', ''),
                        thumb,
                        page_url,
                        self.name,
                        resolution or '',
                    )
                )
        return items

    def resolve(self, item):
        return None  # Handled by browser
