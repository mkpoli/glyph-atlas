"""The images of this site that other sites show from their addresses here.

Such a site hands over, with each release, the list of every image key it shows, and its release mark names
the list by hash:

    <site>/data/build.json   {"commit": ..., "atlas_images": {"path": ..., "sha256": ..., "count": ..., "since": ...}}
    <site>/data/<path>       gzipped, one 64-digit image key a line

`sha256` is that of the served file and `since` the ISO time when this very list went live. A list that is
missing, belongs to another release, or went live less than `REST` ago stops the caller: cached pages may still
show images of the release before. Whatever deletes a pack reads `shown_elsewhere` first, and calls
`check_current` right before each batch it removes. A withdrawal is never stopped; it warns (`withdrawn_images.py`).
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
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

SITES = {"han-input": "https://han.mkpo.li/data/"}
KEY = re.compile(r"[0-9a-f]{64}")
REST = timedelta(hours=48)


class Shown(NamedTuple):
    keys: set[str]
    base: str
    mark: dict  # `atlas_images` of the release the keys were read from


def fetch(url: str) -> bytes:
    request = urllib.request.Request(f"{url}?{int(time.time())}", headers={"User-Agent": "glyph-atlas"})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


class NoList(Exception):
    """A site's list of images is missing, damaged or not the live release's."""


def live_mark(site: str, base: str, read: Callable[[str], bytes]) -> tuple[str, dict]:
    """The commit and the image list the live release of `site` names."""
    try:
        release = json.loads(read(base + "build.json"))
        commit, mark = str(release.get("commit"))[:9], release.get("atlas_images")
    except (urllib.error.URLError, OSError, ValueError, AttributeError) as error:
        raise NoList(f"{site}: the release mark cannot be read ({error})") from error
    if not mark:
        raise NoList(f"{site}: the live release {commit} hands over no list of images")
    return commit, mark


def read_list(site: str, base: str, read: Callable[[str], bytes] | None = None) -> Shown:
    """Every image key `site` shows in the release that is live now, however new its list is."""
    read = read or fetch
    commit, mark = live_mark(site, base, read)
    try:
        raw = read(base + mark["path"])
        digest, count = mark["sha256"], mark["count"]
    except (urllib.error.URLError, OSError, ValueError, KeyError, TypeError) as error:
        raise NoList(f"{site}: the list of images it shows cannot be read ({error!r})") from error
    if hashlib.sha256(raw).hexdigest() != digest:
        raise NoList(f"{site}: the list of images does not belong to the live release {commit}")
    keys = gzip.decompress(raw).decode().split()
    if not keys or len(keys) != count or not all(map(KEY.fullmatch, keys)):
        raise NoList(f"{site}: the list of images is damaged")
    return Shown(set(keys), base, mark)


def shown_by(site: str, base: str, read: Callable[[str], bytes] = fetch, now: datetime | None = None) -> Shown:
    """`read_list` for a caller that removes images: stops it when there is no list, or one too new to trust."""
    try:
        shown = read_list(site, base, read)
        since = datetime.fromisoformat(shown.mark["since"])
        age = (now or datetime.now(UTC)) - since
    except NoList as error:
        sys.exit(f"{error}; nothing may be removed")
    except (ValueError, KeyError, TypeError) as error:
        sys.exit(f"{site}: when the list of images went live cannot be read ({error!r}); nothing may be removed")
    if age < REST:
        sys.exit(f"{site}: the list of images went live at {shown.mark['since']}; nothing may be removed before {since + REST:%Y-%m-%d %H:%M %Z}")
    return shown


def shown_elsewhere(sites: dict[str, str] = SITES, read: Callable[[str], bytes] = fetch, now: datetime | None = None) -> dict[str, Shown]:
    return {site: shown_by(site, base, read, now) for site, base in sites.items()}


def check_current(shown: dict[str, Shown], read: Callable[[str], bytes] = fetch) -> None:
    """Stop when a site has handed over another list since `shown` was read, or no longer serves that one.

    A site withdraws its list before it changes its data and names the next one only once the new release is
    live. In between, the release mark still names the withdrawn list.
    """
    for site, held in shown.items():
        try:
            mark = live_mark(site, held.base, read)[1]
        except NoList as error:
            sys.exit(f"{error}; nothing more may be removed")
        if mark != held.mark:
            sys.exit(f"{site}: another list of images went live meanwhile; nothing more may be removed")
        try:
            raw = read(held.base + held.mark["path"])
        except (urllib.error.URLError, OSError) as error:
            sys.exit(f"{site}: the list of images was withdrawn meanwhile ({error}); nothing more may be removed")
        if hashlib.sha256(raw).hexdigest() != held.mark["sha256"]:
            sys.exit(f"{site}: the list of images is served with other contents; nothing more may be removed")
