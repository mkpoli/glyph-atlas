"""The images of this site that other sites show from their addresses here.

Such a site hands over, with each release, the list of every image key it shows, and its release mark names
the list by hash:

    <site>/data/build.json            {"commit": ..., "atlas_images": {"path": "atlas-images.txt.gz", "sha256": ..., "count": ...}}
    <site>/data/atlas-images.txt.gz   one 64-digit image key a line

`sha256` is that of the served file. A list that is missing or belongs to another release stops the caller, so
no image is taken away on the word of an old list. Whatever removes an image or a pack reads `shown_elsewhere`.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable

SITES = {"han-input": "https://han.mkpo.li/data/"}
KEY = re.compile(r"[0-9a-f]{64}")


def fetch(url: str) -> bytes:
    request = urllib.request.Request(f"{url}?{int(time.time())}", headers={"User-Agent": "glyph-atlas"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def shown_by(site: str, base: str, read: Callable[[str], bytes] = fetch) -> set[str]:
    """Every image key `site` shows in the release that is live now."""
    try:
        mark = json.loads(read(base + "build.json"))
        named = mark.get("atlas_images")
        if not named:
            sys.exit(f"{site}: the live release {str(mark.get('commit'))[:9]} hands over no list of images; nothing may be removed")
        raw = read(base + named["path"])
    except (urllib.error.URLError, OSError, ValueError, KeyError) as error:
        sys.exit(f"{site}: the list of images it shows cannot be read ({error}); nothing may be removed")
    if hashlib.sha256(raw).hexdigest() != named["sha256"]:
        sys.exit(f"{site}: the list of images does not belong to the live release {str(mark.get('commit'))[:9]}; nothing may be removed")
    keys = gzip.decompress(raw).decode().split()
    if len(keys) != named["count"] or not all(map(KEY.fullmatch, keys)):
        sys.exit(f"{site}: the list of images is damaged; nothing may be removed")
    return set(keys)


def shown_elsewhere(sites: dict[str, str] = SITES, read: Callable[[str], bytes] = fetch) -> dict[str, set[str]]:
    return {site: shown_by(site, base, read) for site, base in sites.items()}
