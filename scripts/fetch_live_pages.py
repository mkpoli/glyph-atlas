#!/usr/bin/env python3
"""Save the live pages of a book, with their boxes and pictures, before its scans are replaced.

    fetch_live_pages.py OUT jiyun-song:29 jiyun-song:60    follow the page chain both ways from each page

The chain ends with the volume, so name one page of every volume.

Writes OUT/pages.jsonl (the site's own page records) and OUT/pictures/<page>.webp. Runs again where it stopped.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

SITE = 'https://glyphatlas.org'


def get(path: str) -> bytes:
    for wait in (5, 30, 90, None):
        try:
            with urllib.request.urlopen(urllib.request.Request(SITE + path, headers={'User-Agent': 'atlas-rescan/1.0'}), timeout=60) as answer:
                return answer.read()
        except OSError as error:
            if wait is None or getattr(error, 'code', None) == 404:
                raise
            time.sleep(wait)
    raise AssertionError


def main() -> None:
    out, starts = Path(sys.argv[1]), sys.argv[2:]
    (out / 'pictures').mkdir(parents=True, exist_ok=True)
    store = out / 'pages.jsonl'
    seen = {p['id']: p for p in map(json.loads, store.open())} if store.exists() else {}
    with store.open('a') as sink:
        for start in starts:
            for step in ('next', 'previous'):
                key = start
                while key:
                    if key not in seen:
                        try:
                            seen[key] = json.loads(get('/atlas/pages/' + key))
                        except urllib.error.HTTPError as error:
                            if error.code != 404:
                                raise
                            print(key, 'is not served; name the pages after it')
                            break
                        sink.write(json.dumps(seen[key], ensure_ascii=False) + '\n')
                        sink.flush()
                        time.sleep(.4)
                    page, picture = seen[key], out / 'pictures' / (key.replace(':', '_') + '.webp')
                    if page.get('image_url') and not picture.exists():
                        if not page['image_url'].startswith('/'):
                            sys.exit(f"{key}: its picture is not hosted by the site: {page['image_url']}")
                        picture.write_bytes(get(page['image_url']))
                        time.sleep(.3)
                    key = page.get(step)
    print(len(seen), 'pages', sum(len(p['units']) for p in seen.values()), 'crops')


if __name__ == '__main__':
    main()
