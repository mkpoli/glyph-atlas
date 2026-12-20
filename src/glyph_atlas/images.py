"""IIIF image services and the local image cache.

`service_of` turns an Image API request into the service base it belongs to, `info` reads `info.json`
for the pixel size, the API version and the tile sizes, and `full_url` builds the full-size request
for a version. `fetch` downloads a full-size image into `cache/images/<sha256[:2]>/<sha256>.<ext>`
and records it in `cache/images/index.parquet`; `register` puts a file that is already on disk in the
same cache under a URL key without a request, and `crop` reads a cached image and cuts a box from it
without writing anything.

Rows are keyed by checksum and never updated in place. A refetch whose image changed appends a new
row and marks the old one with `superseded_by`, so a checksum that a table already refers to stays
readable.

The cache directory is `cache/images` of the repository, or `$GLYPH_ATLAS_CACHE/images`, or the
`root` argument. The index keeps its model here rather than in `schema.py`, and goes to disk through
`tables.write` like every other table. The module reads and writes no dataset table of its own; the
three functions the command line calls, `fill_sizes`, `fetch_pages` and `write_crops`, take a pages
or units table as an argument and write back only what they were given.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tempfile
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, quote, urlsplit
from uuid import uuid4

import httpx
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field

from . import net, tables
from .schema import Box, Page, Unit

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_CACHE = "GLYPH_ATLAS_CACHE"
CHUNK = 1 << 20

IMAGE_FORMATS = frozenset({".jpg", ".jpeg", ".png", ".tif", ".tiff", ".gif", ".webp", ".jp2", ".bmp"})
MEDIA_SUFFIX = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/tiff": ".tif",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/jp2": ".jp2",
    "image/jpeg2000": ".jp2",
}

FORMAT = r"(?:jpg|jpeg|png|gif|webp|tif|tiff|jp2|bmp)"
QUALITY = r"(?:default|native|color|gray|grey|bitonal)"
REGION = r"(?:full|square|\d+,\d+,\d+,\d+|pct:\d+(?:\.\d+)?)"
SIZE = r"(?:full|max|square|\d+,|,\d+|\d+,\d+|pct:\d+(?:\.\d+)?|!\d+,\d+)"
ROTATION = r"!?\d+(?:\.\d+)?"
REQUEST_SUFFIX = re.compile(rf"/{REGION}/{SIZE}/{ROTATION}/{QUALITY}\.{FORMAT}$", re.IGNORECASE)
INFO_SUFFIX = re.compile(r"/info\.json$", re.IGNORECASE)
#: Path segments that mark an Image API service, so that a bare service URL is not read as a file.
IIIF_MARKERS = ("iiif", "image-api", "imageapi")
#: A whole image sent at most this share of the width `info.json` states is read as capped by a limit
#: the server does not state; one a few pixels short is a rounding of the stated size and kept.
SILENT_CAP = 0.95


class ImageError(RuntimeError):
    """An image that cannot be served from the cache."""


class ImageRecord(BaseModel):
    """One image in the cache: a downloaded full-size image, or a local file registered under a key."""

    model_config = ConfigDict(extra="forbid")

    url: str = Field(description="the URL it was fetched from, or the key a local file was registered under")
    service: str | None = Field(
        default=None, description="Image API service base, when the URL belongs to one"
    )
    sha256: str = Field(description="checksum of the file, which is also its name in the cache")
    width: int = Field(description="pixels of the stored image, which is a crop when a box was asked for")
    height: int
    bytes: int = Field(description="size of the stored file")
    fetched_at: datetime
    etag: str | None = None
    last_modified: str | None = None
    superseded_by: str | None = Field(default=None, description="sha256 of the row that replaced this one")


def _bare(url: str) -> str:
    """`url` without its fragment, its trailing slash and any query that is not the identifier.

    IIPImage servers carry the IIIF identifier in an `IIIF=` query parameter (e国宝:
    `https://emuseum.nich.go.jp/iiif/?IIIF=/100173035001.tif/full/max/0/default.jpg`, and
    `…/iipsrv/iipsrv.fcgi?IIIF=/…tif/…` elsewhere). That parameter is part of the address, written
    back as the only query; any other parameter is a cache-buster or a session and goes.
    """
    address, _, query = url.split("#", 1)[0].partition("?")
    identifier = _iiif_parameter(query)
    if identifier is not None:
        # Re-encoded so that `&`, `+` and `#` in an identifier stay part of it on the next parse.
        return f"{address}?IIIF={quote(identifier, safe="/,:;=@!$'()*~")}".rstrip("/")
    return address.rstrip("/")


def _iiif_parameter(query: str) -> str | None:
    """The decoded value of an `IIIF=` query parameter, in any letter case, or None."""
    for name, value in parse_qsl(query, keep_blank_values=True):
        if name.lower() == "iiif" and value:
            return value
    return None


def service_of(url: str) -> str | None:
    """The Image API service base of `url`, or None when it is a plain file URL.

    A request suffix (`/{region}/{size}/{rotation}/{quality}.{format}`), an `info.json` suffix, a
    query string other than an IIPImage identifier, and a trailing slash are removed. A URL whose
    path carries a IIIF marker, or ends in a `.jp2` identifier, and has no request suffix is a service
    base itself, which is how the `.../{bid}/{image}.tif` services of CODH are read. Anything else is a
    file that is fetched as it stands.
    """
    base = _bare(url)
    if not base:
        return None
    for pattern in (INFO_SUFFIX, REQUEST_SUFFIX):
        found = pattern.search(base)
        if found:
            return base[: found.start()].rstrip("/") or None
    parts = urlsplit(base)
    if _iiif_parameter(parts.query) is not None:
        # An IIPImage identifier with no request suffix names the service itself, whatever the path.
        return base
    segments = [segment.lower() for segment in parts.path.split("/") if segment]
    if "iiif" in (parts.hostname or "").lower() or any(
        marker in segment for segment in segments for marker in IIIF_MARKERS
    ):
        return base
    if segments and segments[-1].endswith(".jp2"):
        # A JPEG 2000 file is an image server's source, named as the identifier (EAP's
        # `images.eap.bl.uk/EAP140/EAP140_1_52/5.jp2`); browsers cannot show one as it stands.
        return base
    return None


def info(
    service: str,
    *,
    client: httpx.Client | None = None,
    pause: float | None = None,
    clock: Callable[[], float] | None = None,
    sleeper: Callable[[float], None] | None = None,
    timeout: float = 30.0,
    retries: int = 5,
) -> dict:
    """Read `info.json` of a service: `width`, `height`, `version` (1, 2 or 3), `tiles` and `sizes`.

    Image API 1 has no `sizes` and states its version in `@context`; it describes its tiles with
    `tile_width`, `tile_height` and `scale_factors`, which are returned in the shape version 2 uses.
    """
    base = service_of(service)
    if base is None:
        raise ImageError(f"{service}: not an Image API service URL")
    url = f"{base}/info.json"
    with tempfile.TemporaryDirectory(prefix="kuzushiji-info-") as scratch:
        path = Path(scratch) / "info.json"
        net.download(url, path, expected="json", client=client, pause=pause, clock=clock, sleeper=sleeper,
                     timeout=timeout, retries=retries)
        document = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(document, dict):
        raise ImageError(f"{url}: info.json is not a JSON object")
    width, height = document.get("width"), document.get("height")
    if not isinstance(width, int) or not isinstance(height, int):
        raise ImageError(f"{url}: info.json states no width and height")
    sizes = document.get("sizes")
    return {
        "width": width,
        "height": height,
        "version": _version_of(document),
        "tiles": _tiles_of(document),
        "sizes": [dict(size) for size in sizes if isinstance(size, dict)] if isinstance(sizes, list) else [],
        "limits": _limits_of(document),
    }


def _limits_of(document: dict) -> dict[str, int]:
    """`maxWidth`, `maxHeight` and `maxArea` a server states, at the top (Image API 3) or in `profile` (2)."""
    places = [document] + [item for item in document.get("profile") or [] if isinstance(item, dict)] \
        if isinstance(document.get("profile"), list) else [document]
    limits: dict[str, int] = {}
    for place in places:
        for key in ("maxWidth", "maxHeight", "maxArea"):
            value = place.get(key)
            if isinstance(value, int) and value > 0:
                limits[key] = min(value, limits.get(key, value))
    return limits


def full_url(service: str, version: int | str) -> str:
    """The full-size image request of a service: `/full/max/0/default.jpg` for 3, `full` for 1 and 2."""
    base = service_of(service) or _bare(service)
    return f"{base}/full/{_size_keyword(version)}/0/default.jpg"


def fetch(
    url: str,
    *,
    box: Box | None = None,
    client: httpx.Client | None = None,
    refresh: bool = False,
    root: Path | None = None,
    pause: float | None = None,
    clock: Callable[[], float] | None = None,
    sleeper: Callable[[float], None] | None = None,
) -> ImageRecord:
    """Download the image at `url` into the cache and return its row.

    A service base is resolved through `info.json` to the full-size request of its API version, and a
    URL that already names a request is downloaded as it stands. `box` asks the service for that
    region instead of the whole image; that row is stored under the region request, never under `url`.
    A URL already in the index is returned without a request unless `refresh` is set.
    """
    cache = images_root(root)
    if box is None and not refresh:
        known = _current(cache, url)
        if known is not None and _file_for(cache, known).exists():
            return known

    service = service_of(url)
    if box is not None and service is None:
        raise ImageError(f"{url}: a box needs an Image API service URL")
    version = None
    described: dict | None = None
    if service is not None and (box is not None or _is_bare(url, service)):
        described = info(service, client=client, pause=pause, clock=clock, sleeper=sleeper)
        version = described["version"]
    request_url = _request_url(url, service=service, version=version, box=box)
    if box is not None:
        # A region is kept under its own request, so the page URL always names the whole image.
        url = request_url
        if not refresh:
            known = _current(cache, url)
            if known is not None and _file_for(cache, known).exists():
                return known

    scratch = cache / ".tmp"
    scratch.mkdir(parents=True, exist_ok=True)
    temporary = scratch / uuid4().hex
    seen: dict[str, Any] = {}

    def stitch() -> Path:
        return _stitch(service, described, scratch, client=client, pause=pause, clock=clock, sleeper=sleeper)

    try:
        if service is not None and box is None and described is not None and _capped(described, described["width"]):
            # `info.json` already shows the server caps the whole image (国立公文書館 sends 3,000 px of
            # a 6,700 px scan), so the capped copy is never downloaded.
            target, _ = _store(cache, stitch(), ".jpg")
        else:
            path = net.download(request_url, temporary, expected="image", client=client, refresh=True,
                                pause=pause, clock=clock, sleeper=sleeper, meta=seen)
            target, created = _store(cache, path, _extension(request_url, seen.get("content_type")))
            wanted = None
            if service is not None and box is None:
                wanted = _wanted_width(request_url) or (described["width"] if described is not None else None)
            if wanted is not None and _image_size(target)[0] < wanted:
                # A request URL that names a width the server did not send; when its stated limits
                # explain the shortfall, region requests at full resolution add up to that image.
                capped = target
                try:
                    described = described or info(service, client=client, pause=pause, clock=clock,
                                                  sleeper=sleeper)
                    served = _image_size(capped)
                    if (described["width"] == wanted and not _capped(described, wanted)
                            and served[0] <= SILENT_CAP * wanted
                            and abs(served[0] * described["height"] - served[1] * described["width"])
                            <= 0.01 * served[1] * described["width"]):
                        # A server that caps without saying so (EAP sends 1,200 px of a 2,027 px scan,
                        # and shrinks larger regions too) sends the whole image scaled down. The size
                        # it sent is within whatever it limits, width, height or area, so regions no
                        # wider and no taller than that come back whole.
                        described = {**described, "limits": {"maxWidth": served[0], "maxHeight": served[1]}}
                    if described["width"] == wanted and _capped(described, wanted):
                        target, _ = _store(cache, stitch(), ".jpg")
                        seen = {}
                except Exception:
                    if created:
                        capped.unlink(missing_ok=True)
                    raise
                if target != capped and created:
                    # Nothing indexes the capped copy once the stitched image replaces it.
                    capped.unlink(missing_ok=True)
        digest, size = _digest(target)
        width, height = _image_size(target)
    finally:
        for leftover in (temporary, temporary.with_name(temporary.name + net.PART_SUFFIX)):
            leftover.unlink(missing_ok=True)

    record = ImageRecord(
        url=url,
        service=service,
        sha256=digest,
        width=width,
        height=height,
        bytes=size,
        fetched_at=datetime.now(UTC),
        etag=seen.get("etag"),
        last_modified=seen.get("last_modified"),
    )
    _upsert(cache, record)
    return record


def register(path: Path, url: str, **fields: Any) -> ImageRecord:
    """Put `path`, a file that is already on disk, in the cache under `url`, without a request.

    The file is copied to `cache/images/<sha256[:2]>/<sha256>.<ext>`, so that a later `fetch` of `url`
    finds it. `fields` are the remaining `ImageRecord` fields and fill in what the file cannot say:
    `etag`, `last_modified`, `fetched_at`, or `width` and `height` for a file Pillow cannot open.
    `root` names the cache directory.
    """
    root = fields.pop("root", None)
    return register_all([(path, url, fields)], root=root)[0]


def register_all(
    entries: list[tuple[Path, str, dict[str, Any]]], *, root: Path | None = None
) -> list[ImageRecord]:
    """`register` for many files at once, with one write of the index for all of them.

    Each entry is a file, the URL it goes under and its remaining `ImageRecord` fields.
    """
    cache = images_root(root)
    records = [_stored_record(cache, Path(path), url, dict(fields)) for path, url, fields in entries]
    if records:
        _upsert_all(cache, records)
    return records


def _stored_record(cache: Path, source: Path, url: str, fields: dict[str, Any]) -> ImageRecord:
    """Copy `source` into the cache and return the row that names it under `url`."""
    if not source.is_file():
        raise ImageError(f"{source}: no such file")
    digest, size = _digest(source)
    if fields.get("width") is None or fields.get("height") is None:
        width, height = _image_size(source)
        fields.setdefault("width", width)
        fields.setdefault("height", height)
    suffix = source.suffix.lower()
    target = cache / digest[:2] / f"{digest}{suffix if suffix in IMAGE_FORMATS else '.bin'}"
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copyfile(source, target)

    values: dict[str, Any] = {
        "url": url,
        "service": service_of(url),
        "sha256": digest,
        "bytes": size,
        "fetched_at": datetime.now(UTC),
    }
    values.update(fields)
    return ImageRecord(**values)


def resolver(*, root: Path | None = None):
    """A lookup from a page image to its cached file and that file's sha256, reading the index once.

    A page that records its image's sha256 finds that very file: the cache is content-addressed and
    keeps superseded files, so it is the image the page's boxes were drawn on whatever its URL now
    resolves to. A page without one is matched by URL, then by service, as `path_for` matches it.
    """
    cache = images_root(root)
    rows = index(cache)
    by_sha = {row.sha256: row for row in rows}
    by_url, by_service = defaultdict(list), defaultdict(list)
    for row in rows:
        if row.superseded_by is None:
            by_url[row.url].append(row)
            service = _service_of_row(row)
            if service is not None:
                by_service[service].append(row)

    def lookup(url: str, sha256: str | None = None) -> tuple[Path, str] | None:
        if sha256:
            found = [by_sha[sha256]] if sha256 in by_sha else []
        else:
            found = by_url.get(url) or by_service.get(service_of(url) or "", [])
        for row in reversed(found):
            path = _file_for(cache, row)
            if path.exists():
                return path, row.sha256
        return None

    return lookup


def path_for(url: str, *, root: Path | None = None) -> Path | None:
    """The cached file of `url`, or None.

    A URL is matched as it stands first, then through the service it belongs to, so that a page which
    names a service base finds the full-size image fetched from a request of that service.
    The service match takes any row of the service, a scaled request included (龍谷大学's manifests
    name `…/full/1350,/0/default.jpg`); `held` is the lookup that insists on the whole image.
    """
    cache = images_root(root)
    rows = [row for row in index(cache) if row.superseded_by is None]
    found = [row for row in rows if row.url == url]
    if not found:
        service = service_of(url)
        found = [row for row in rows if service is not None and _service_of_row(row) == service]
    for row in reversed(found):
        path = _file_for(cache, row)
        if path.exists():
            return path
    return None


def crop(url: str, box: Box, *, root: Path | None = None) -> Image.Image:
    """Cut `box` out of the cached image of `url` and return it. Nothing is written.

    The box is clamped to the image; a box that lies outside it fails. The full-size image has to be
    in the cache already, through `fetch` or `register`.
    """
    path = path_for(url, root=root)
    if path is None:
        raise ImageError(f"{url}: not in the image cache")
    with Image.open(path) as image:
        left, top = max(0, box.x), max(0, box.y)
        right, bottom = min(image.width, box.x + box.w), min(image.height, box.y + box.h)
        if right <= left or bottom <= top:
            size = f"{image.width}x{image.height}"
            raise ImageError(f"{url}: box {box.x},{box.y},{box.w},{box.h} lies outside the {size} image")
        return image.crop((left, top, right, bottom))


def index(root: Path | None = None) -> list[ImageRecord]:
    """Every row of the cache index, superseded rows included, oldest first."""
    return _read_index(images_root(root))


def held(url: str, *, root: Path | None = None) -> Path | None:
    """The full-size file the cache holds for a page `url`, or None.

    A file stored under `url` itself is the image the page names, even when `url` is a scaled
    request, as some manifests give (龍谷大学's `…/full/1350,/0/default.jpg`). Otherwise `url` has to
    name the whole image, a bare service or a full-size request, and the file is the one stored under
    its service base or under a full-size request of that service. A region or a scaled request of
    another URL names other pixels and resolves to nothing.

    The map is read once per version of the cache index, so a scan fetched while a server runs is
    found without a restart.
    """
    cache = images_root(root)
    try:
        stat = index_path(cache).stat()
    except OSError:
        return None
    files = _held_files(str(cache.resolve()), (stat.st_mtime_ns, stat.st_ino, stat.st_size))
    path = files.get(url)
    if path is None:
        service = service_of(url)
        if service is None or not _names_whole_image(url, service):
            return None
        path = files.get(service)
    if path is None or not path.is_file() or not path.resolve().is_relative_to(cache.resolve()):
        return None
    return path


def _names_whole_image(url: str, service: str) -> bool:
    return _is_bare(url, service) or _bare(url) in (
        full_url(service, 2), full_url(service, 3))


@lru_cache(maxsize=2)
def _held_files(cache: str, stamp: tuple[int, int, int]) -> dict[str, Path]:
    root = Path(cache)
    files: dict[str, Path] = {}
    for row in _read_index(root):
        if row.superseded_by is not None:
            continue
        files[row.url] = _file_for(root, row)
        service = _whole_service(row)
        if service is not None:
            files[service] = files[row.url]
    return files


def fill_sizes(pages: Path, *, limit: int | None = None) -> tuple[int, int]:
    """Fill `width` and `height` of a pages table from each page's IIIF service.

    A page whose `image` is a service base is read through `info.json`; a page that is already sized
    is left alone, so the command can be rerun. Returns the number of pages filled and the number
    that could not be read.
    """
    records = _pages_of(pages)
    filled = failed = 0
    for page in records:
        if page.width and page.height:
            continue
        service = service_of(page.image)
        if service is None:
            failed += 1
            continue
        try:
            found = info(service)
        except (ImageError, net.DownloadError):
            failed += 1
            continue
        page.width, page.height = int(found["width"]), int(found["height"])
        filled += 1
        if limit is not None and filled >= limit:
            break
    if filled:
        tables.write(_table_path(pages, "pages"), records, Page)
    return filled, failed


def fetch_pages(
    pages: Path,
    *,
    limit: int | None = None,
    document: str | None = None,
    pages_filter: list[str] | None = None,
) -> tuple[int, int, int]:
    """Fetch the full-size image of every page of a pages table into the cache.

    Pages already in the cache are skipped without a request, and a page that had no size of its own
    takes the size of the image. `limit` counts the pages fetched and skipped together. Returns the
    numbers fetched, skipped and failed.
    """
    records = _pages_of(pages)
    wanted = set(pages_filter) if pages_filter else None
    fetched = skipped = failed = 0
    for page in records:
        if document is not None and page.document_id != document:
            continue
        if wanted is not None and page.id not in wanted:
            continue
        if limit is not None and fetched + skipped >= limit:
            break
        try:
            if path_for(page.image) is not None:
                skipped += 1
                continue
            record = fetch(page.image)
        except (ImageError, net.DownloadError):
            failed += 1
            continue
        fetched += 1
        if not page.width or not page.height:
            page.width, page.height = record.width, record.height
    if fetched:
        tables.write(_table_path(pages, "pages"), records, Page)
    return fetched, skipped, failed


def write_crops(
    units: Path,
    out: Path,
    *,
    limit: int | None = None,
    images: dict[str, str] | None = None,
) -> tuple[int, int]:
    """Write one JPEG per unit that has a box, named after the unit id with `:` replaced by `_`.

    `units` is a units table, or a dataset directory that holds one beside its pages, and the image
    URL of each page is read from that pages table; `images` supplies page id to image URL when there
    is none. A unit with no box, whose page image is not cached, or whose crop is already on disk, is
    skipped and counted. Returns the numbers written and skipped.
    """
    records, page_images = _units_of(units, images)
    out.mkdir(parents=True, exist_ok=True)
    written = skipped = 0
    for unit in records:
        if unit.box is None:
            skipped += 1
            continue
        if limit is not None and written >= limit:
            break
        url = page_images.get(unit.page_id or "")
        if not url:
            skipped += 1
            continue
        target = out / f"{unit.id.replace(':', '_')}.jpg"
        if target.exists():
            skipped += 1
            continue
        try:
            crop(url, unit.box).convert("RGB").save(target, format="JPEG", quality=95)
        except (ImageError, OSError):
            skipped += 1
            continue
        written += 1
    return written, skipped


def _pages_of(path: Path) -> list[Page]:
    """The pages of a pages table, or of the pages table of a dataset directory."""
    path = Path(path)
    if path.is_dir():
        return list(tables.Dataset(path).read("pages"))
    return list(tables.read(path, Page))


def _units_of(path: Path, images: dict[str, str] | None) -> tuple[list[Unit], dict[str, str]]:
    """The units of a units table or dataset, and the image URL of each page they sit on.

    A dataset directory is read for both tables; a units file takes the pages table beside it, which
    is where the importer leaves one. `images` overrides both, for a table that travels alone.
    """
    path = Path(path)
    if path.is_dir():
        dataset = tables.Dataset(path)
        records = list(dataset.read("units"))
        pages = dataset.tables["pages"]
    else:
        records = list(tables.read(path, Unit))
        pages = path.with_name("pages.parquet")
    page_images: dict[str, str] = {}
    if pages is not None and Path(pages).is_file():
        page_images = {page.id: page.image for page in tables.read(pages, Page)}
    page_images.update(images or {})
    return records, page_images


def _table_path(path: Path, name: str) -> Path:
    """The file a table is written to: the path itself, or `<name>.parquet` in a dataset directory."""
    path = Path(path)
    return path / f"{name}.parquet" if path.is_dir() else path


def cache_root() -> Path:
    """The directory that holds `images/`: `$GLYPH_ATLAS_CACHE`, or `cache/` of the repository."""
    override = os.environ.get(ENV_CACHE)
    return Path(override) if override else REPO_ROOT / "cache"


def images_root(root: Path | None = None) -> Path:
    """The image cache directory: `root`, or `$GLYPH_ATLAS_CACHE/images`, or `cache/images`."""
    return Path(root) if root is not None else cache_root() / "images"


def index_path(root: Path | None = None) -> Path:
    """The Parquet index of the cache."""
    return images_root(root) / "index.parquet"


def _request_url(url: str, *, service: str | None, version: int | None, box: Box | None) -> str:
    if service is None:
        return url
    if box is not None:
        return f"{service}/{box.iiif_region()}/{_size_keyword(version)}/0/default.jpg"
    if version is not None:
        return full_url(service, version)
    return url


def _is_bare(url: str, service: str) -> bool:
    """True when `url` names its service without a region, a size or `info.json`."""
    return _bare(url) in (service, f"{service}/info.json")


def _size_keyword(version: int | str | None) -> str:
    if version is None:
        return "full"
    return "max" if _version_number(version) >= 3 else "full"


def _version_number(version: int | str) -> int:
    """A version the caller stated, as a number: 3, "3", "v3" and a profile URL all give 3."""
    if isinstance(version, int):
        return version
    found = re.search(r"[123]", str(version))
    return int(found.group()) if found else 2


def _version_of(document: dict) -> int:
    """The Image API version of an `info.json`, 2 when it does not say."""
    for key in ("@context", "profile"):
        found = _version_in(document.get(key))
        if found is not None:
            return found
    if str(document.get("type", "")).lower() == "imageservice3":
        return 3
    if "tile_width" in document or "tile_height" in document:
        return 1
    return 2


def _version_in(value: Any) -> int | None:
    if isinstance(value, (list, tuple)):
        for item in value:
            found = _version_in(item)
            if found is not None:
                return found
        return None
    if isinstance(value, str):
        found = re.search(r"/image/(\d)", value)
        if found:
            return int(found.group(1))
    return None


def _tiles_of(document: dict) -> list[dict]:
    tiles = document.get("tiles")
    if isinstance(tiles, list):
        return [dict(tile) for tile in tiles if isinstance(tile, dict)]
    width = document.get("tile_width")
    if not isinstance(width, int):
        return []
    height = document.get("tile_height")
    factors = document.get("scale_factors")
    return [
        {
            "width": width,
            "height": height if isinstance(height, int) else width,
            "scaleFactors": [factor for factor in factors if isinstance(factor, int)]
            if isinstance(factors, list)
            else [],
        }
    ]


def _current(cache: Path, url: str) -> ImageRecord | None:
    rows = [row for row in _read_index(cache) if row.superseded_by is None and row.url == url]
    return rows[-1] if rows else None


def _upsert(cache: Path, record: ImageRecord) -> None:
    """Write a row, retiring with `superseded_by` the row it replaces when the checksum changed."""
    _upsert_all(cache, [record])


def _upsert_all(cache: Path, records: list[ImageRecord]) -> None:
    """Write rows, each retiring with `superseded_by` the row it replaces when the checksum changed.

    The index's lock is held from the read to the swap, so processes fetching at once each keep the
    rows the others added. Rows are written in order, as one `_upsert` after another would write them.
    """
    with tables.locked(cache / "index.parquet"):
        rows = _read_index(cache)
        current = {row.url: index for index, row in enumerate(rows) if row.superseded_by is None}
        for record in records:
            index = current.get(record.url)
            if index is not None:
                if rows[index].sha256 == record.sha256:
                    rows[index] = None  # the same image, with fresh headers
                else:
                    rows[index] = rows[index].model_copy(update={"superseded_by": record.sha256})
            current[record.url] = len(rows)
            rows.append(record)
        _write_index(cache, [row for row in rows if row is not None])


def _read_index(cache: Path) -> list[ImageRecord]:
    path = cache / "index.parquet"
    if not path.exists():
        return []
    return list(tables.read(path, ImageRecord))


def _write_index(cache: Path, rows: list[ImageRecord]) -> int:
    """Write the whole index through the table store, and swap the file into place.

    Parquet is not appendable and the index is small next to the images, so a fetch rewrites it; the
    swap keeps the old file readable if the write is interrupted. The caller holds the index's lock;
    the scratch file is named for this write alone all the same.
    """
    path = cache / "index.parquet"
    path.parent.mkdir(parents=True, exist_ok=True)
    scratch = path.with_name(f"{path.name}.{uuid4().hex}.tmp")
    written = tables._write_unlocked(scratch, rows, ImageRecord)
    os.replace(scratch, path)
    return written


def _service_of_row(row: ImageRecord) -> str | None:
    """The service a row was fetched from.

    Rows written by a `service_of` that did not recognise the server (IIPImage `?IIIF=` addresses)
    carry none, so the service is read from the URL instead.
    """
    return row.service or service_of(row.url)


def _whole_service(row: ImageRecord) -> str | None:
    """The service a row is the whole scan of, or None for a region, a scaled copy or a plain file."""
    service = _service_of_row(row)
    if service is None or not _names_whole_image(row.url, service):
        return None
    return service


def _file_for(cache: Path, record: ImageRecord) -> Path:
    """The cached file of a row, found by checksum: the extension is not part of the row."""
    folder = cache / record.sha256[:2]
    for candidate in sorted(folder.glob(f"{record.sha256}.*")):
        if candidate.is_file():
            return candidate
    return folder / record.sha256


def _digest(path: Path) -> tuple[str, int]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(CHUNK), b""):
            digest.update(block)
            size += len(block)
    return digest.hexdigest(), size


#: The region and size of a request URL.
_SIZE_OF = re.compile(rf"/({REGION})/({SIZE})/{ROTATION}/{QUALITY}\.{FORMAT}$", re.IGNORECASE)


def _wanted_width(request_url: str) -> int | None:
    """The width a whole-image request asks for in pixels (`full/5616,`, `full/5616,4000`), or None."""
    found = _SIZE_OF.search(_bare(request_url))
    if found is None or found.group(1).lower() != "full":
        return None
    width = found.group(2).split(",", 1)[0]
    return int(width) if width.isdigit() else None


def _store(cache: Path, path: Path, extension: str) -> tuple[Path, bool]:
    """Move a downloaded file to its content address; returns the cached path and whether it is new."""
    digest, _ = _digest(path)
    target = cache / digest[:2] / f"{digest}{extension}"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        path.unlink()
        return target, False
    os.replace(path, target)
    return target, True


def _capped(described: dict, wanted: int) -> bool:
    """Whether the server's stated limits forbid a whole image `wanted` pixels wide."""
    limits = described.get("limits") or {}
    height = described["height"] * wanted // max(described["width"], 1)
    return (wanted > limits.get("maxWidth", wanted) or height > limits.get("maxHeight", height)
            or wanted * height > limits.get("maxArea", wanted * height))


def _stitch(
    service: str,
    described: dict,
    scratch: Path,
    *,
    client: httpx.Client | None,
    pause: float | None,
    clock: Callable[[], float] | None,
    sleeper: Callable[[float], None] | None,
) -> Path:
    """The full-resolution image of `service`, assembled from region requests within its limits."""
    width, height = described["width"], described["height"]
    if Image.MAX_IMAGE_PIXELS is not None and width * height > 2 * Image.MAX_IMAGE_PIXELS:
        # Pillow would refuse to open the result; better to say so before fetching every region.
        raise ImageError(f"{service}: {width}x{height} is larger than Pillow opens")
    limits = described.get("limits") or {}
    step = min(limits.get("maxWidth", 2048), limits.get("maxHeight", limits.get("maxWidth", 2048)))
    if "maxArea" in limits:
        step = min(step, int(limits["maxArea"] ** 0.5))
    canvas = Image.new("RGB", (width, height))
    for y in range(0, height, step):
        for x in range(0, width, step):
            w, h = min(step, width - x), min(step, height - y)
            part = scratch / uuid4().hex
            try:
                net.download(f"{service}/{x},{y},{w},{h}/{w},/0/default.jpg", part, expected="image",
                             client=client, refresh=True, pause=pause, clock=clock, sleeper=sleeper)
                try:
                    with Image.open(part) as tile:
                        if tile.size != (w, h):
                            raise ImageError(f"{service}: region {x},{y},{w},{h} came back {tile.size}")
                        canvas.paste(tile.convert("RGB"), (x, y))
                except OSError as exc:  # a truncated or unreadable region
                    raise ImageError(f"{service}: region {x},{y},{w},{h} is not a readable image ({exc})") from exc
            finally:
                part.unlink(missing_ok=True)
                part.with_name(part.name + net.PART_SUFFIX).unlink(missing_ok=True)
    stitched = scratch / f"{uuid4().hex}.jpg"
    canvas.save(stitched, "JPEG", quality=95)
    return stitched


def _image_size(path: Path) -> tuple[int, int]:
    try:
        with Image.open(path) as image:
            return image.width, image.height
    except Exception as exc:  # Pillow raises a family of errors for a file that is not an image
        raise ImageError(f"{path}: cannot read an image size ({exc})") from exc


def _extension(url: str, content_type: str | None) -> str:
    media = (content_type or "").split(";", 1)[0].strip().lower()
    if media in MEDIA_SUFFIX:
        return MEDIA_SUFFIX[media]
    suffix = Path(urlsplit(url).path).suffix.lower()
    return suffix if suffix in IMAGE_FORMATS else ".bin"
