"""Internet Archive source."""

import json
import urllib.parse

from core.exceptions import SourceParseError

from .base import Item, Source, fetch_text


class InternetArchive(Source):
    name = 'Internet Archive'
    needs_browser = False
    ROWS = 24

    def search(self, query: str, page: int) -> list:
        terms = query or 'live wallpaper'
        q = f'title:({terms}) AND mediatype:movies'
        url = (
            'https://archive.org/advancedsearch.php?'
            + urllib.parse.urlencode(
                {
                    'q': q,
                    'rows': self.ROWS,
                    'page': page,
                    'output': 'json',
                    'sort[]': 'downloads desc',
                }
            )
            + '&fl[]=identifier&fl[]=title'
        )
        text, _ = fetch_text(url)
        docs = json.loads(text)['response']['docs']
        return [
            Item(
                doc.get('title', doc['identifier']),
                f'https://archive.org/services/img/{doc["identifier"]}',
                f'https://archive.org/details/{doc["identifier"]}',
                self.name,
            )
            for doc in docs
        ]

    def resolve(self, item):
        identifier = item.page.rsplit('/', 1)[-1]
        text, _ = fetch_text(f'https://archive.org/metadata/{identifier}')
        files = [
            f
            for f in json.loads(text).get('files', [])
            if f.get('source') == 'original'
            and f['name'].lower().endswith(('.mp4', '.webm', '.mkv', '.mov'))
        ]
        if not files:
            raise SourceParseError('This item has no original video.')
        best = max(files, key=lambda f: int(f.get('size', 0) or 0))
        return f'https://archive.org/download/{identifier}/' + urllib.parse.quote(best['name'])
