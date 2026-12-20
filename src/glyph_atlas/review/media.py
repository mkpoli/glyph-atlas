"""Persistent, immutable display crops shared by the gallery and review UI.

A descriptor names the source file, its stamp and the box to cut, so the URL a page holds keeps
naming the same crop. They go in `descriptors.sqlite` beside the rendered images, one row per crop:
millions of them were one small JSON file each, which cost a 4 KiB block apiece.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
import sqlite3
import threading
from functools import lru_cache
from pathlib import Path
from uuid import uuid4

from fastapi import Request
from PIL import Image

from .. import images

VERSION = 1
#: A IIIF region request of a service whose full-size scan the image cache may hold.
_REGION = re.compile(r"(?P<service>https://.+)/(?P<x>\d+),(?P<y>\d+),(?P<w>\d+),(?P<h>\d+)/(?P<edge>\d+),/0/default\.jpg")
CACHE_CONTROL = "public, max-age=31536000, immutable"
_LOCKS = [threading.Lock() for _ in range(64)]

#: The descriptor store's file name under the display crop directory.
STORE = "descriptors.sqlite"
_SCHEMA = "CREATE TABLE IF NOT EXISTS descriptors (key TEXT PRIMARY KEY, spec TEXT NOT NULL) WITHOUT ROWID"


def open_store(directory: Path) -> sqlite3.Connection:
    """A connection to the descriptor store in `directory`, created if it is absent."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(directory / STORE, timeout=30.0, isolation_level=None)
    connection.execute("PRAGMA journal_mode = WAL")
    connection.execute("PRAGMA synchronous = NORMAL")
    connection.execute(_SCHEMA)
    return connection


@lru_cache(maxsize=8192)
def _resolved(path, device, inode):
    # Inode/device changes invalidate symlink resolution, without walking the
    # mounted source directory again for every crop of the same page.
    return Path(path).resolve()


@lru_cache(maxsize=8192)
def _transparent(path: Path, stamp: int, size: int) -> bool:
    """Read the header once per source version, even when many crops share a page."""
    with Image.open(path) as image:
        return image.has_transparency_data


class MediaCache:
    def __init__(self, *, corpus_root=None, directory=None):
        self.directory = Path(directory) if directory else images.cache_root() / "display-crops"
        self.roots = {"images": images.images_root().resolve()}
        self.roots["hilab"] = (images.cache_root() / "hilab").resolve()
        self.roots["hng"] = (images.cache_root() / "hng-basic-data").resolve()
        self.roots["daijiten"] = (images.cache_root() / "daijiten-data").resolve()
        self.roots["rare-compendium"] = (images.cache_root() / "rare-compendium").resolve()
        self.roots["irg-ws2024"] = (images.cache_root() / "irg-ws2024").resolve()
        self.roots["irg-ws-archive"] = (images.cache_root() / "irg-ws-archive").resolve()
        if corpus_root is not None:
            self.roots["corpus"] = Path(corpus_root).resolve()
        self.path = self.directory / STORE
        self._local = threading.local()
        self._known = set()

    def _connection(self):
        """The calling thread's store connection; SQLite connections do not cross threads."""
        connection = getattr(self._local, "connection", None)
        if connection is None:
            connection = open_store(self.directory)
            self._local.connection = connection
        return connection

    def _register(self, spec, write=True):
        raw = json.dumps({"version": VERSION, **spec}, sort_keys=True, separators=(",", ":"))
        key = hashlib.sha256(raw.encode()).hexdigest()
        if write and key not in self._known:
            self._connection().execute(
                "INSERT OR IGNORE INTO descriptors(key, spec) VALUES (?, ?)", (key, raw))
            if len(self._known) > 32768:
                self._known.clear()
            self._known.add(key)
        return f"/atlas/media/{key}.webp"

    @staticmethod
    def _write(path, data):
        temp = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
        try:
            temp.write_bytes(data)
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)

    def local(self, path, box=None, *, context=False, edge=None, exact=False, quality=None, scope=None, write=True):
        """The display crop's URL, its key naming the source file, its stamp and the box; with `write`
        false its descriptor is not written, so the key can be counted without rendering. `quality` is
        the WebP quality of an image that is not cut at the usual one. `scope` names what the image is
        kept for, so that two holders of one file have an image each and either can give its own up."""
        path = Path(path)
        stat = path.stat()
        path = _resolved(str(path), stat.st_dev, stat.st_ino)
        for name, root in self.roots.items():
            if path.is_relative_to(root):
                spec = {"source": name, "path": path.relative_to(root).as_posix(),
                    "stamp": stat.st_mtime_ns, "size": stat.st_size,
                    "box": list(box) if box else None, "context": context, "edge": edge}
                try:
                    if _transparent(path, stat.st_mtime_ns, stat.st_size):
                        spec["matte"] = "white"
                except (OSError, ValueError, Image.DecompressionBombError):
                    # Defer unreadable sources to materialization as for existing descriptors.
                    pass
                if context:
                    # The reach is part of what a context image is, so a wider reach is a new image.
                    from ..context import CONTEXT_REACH
                    spec["reach"] = list(CONTEXT_REACH)
                if exact:
                    # A requested region is cut as given, without the display margin.
                    spec["exact"] = True
                if quality is not None:
                    spec["quality"] = quality
                if scope is not None:
                    spec["scope"] = scope
                return self._register(spec, write)
        raise ValueError("display crop outside registered image roots")

    def region(self, url):
        """A holder IIIF region request, cut from the full-size scan the image cache holds."""
        found = _REGION.fullmatch(url or "")
        if not found:
            return None
        path = images.held(found["service"])
        if path is None:
            return None
        box = [int(found[k]) for k in ("x", "y", "w", "h")]
        return self.local(path, box, exact=True, edge=int(found["edge"]))

    def _descriptor(self, key):
        row = self._connection().execute(
            "SELECT spec FROM descriptors WHERE key = ?", (key,)).fetchone()
        if row is not None:
            return row[0]
        legacy = self.directory / key[:2] / f"{key}.json"
        if legacy.is_file():
            return legacy.read_text()
        raise FileNotFoundError(f"unknown display crop: {key}")

    def descriptor(self, key):
        """Return the parsed descriptor dict for `key` from SQLite (or legacy `.json` fallback)."""
        return json.loads(self._descriptor(key))

    def materialize(self, key):
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise FileNotFoundError("unknown display crop")
        output = self.directory / key[:2] / f"{key}.webp"
        if output.is_file():
            return output
        with _LOCKS[int(key[:2], 16) % len(_LOCKS)]:
            if output.is_file():
                return output
            spec = json.loads(self._descriptor(key))
            from .atlas import _IMAGE_SLOTS, crop_bounds, decoded_image
            root = self.roots[spec["source"]]
            source = (root / spec["path"]).resolve()
            if not source.is_relative_to(root):
                raise ValueError("invalid display source")
            stat = source.stat()
            if (stat.st_mtime_ns, stat.st_size) != (spec["stamp"], spec["size"]):
                raise ValueError("display source changed before rendering")
            with _IMAGE_SLOTS:
                # Existing descriptors without a matte retain their original RGB rendering.
                if "matte" not in spec and _transparent(source, spec["stamp"], spec["size"]):
                    page = decoded_image(str(source), spec["stamp"], None)
                else:
                    page = decoded_image(str(source), spec["stamp"])
                if not spec["box"]:
                    picture = page.copy()
                elif spec.get("exact"):
                    x, y, w, h = spec["box"]
                    bounds = (max(0, x), max(0, y), min(page.width, x + w), min(page.height, y + h))
                    if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                        raise ValueError("The region falls outside the image.")
                    picture = page.crop(bounds)
                else:
                    picture = page.crop(crop_bounds(page, spec["box"], spec["context"]))
            edge = spec["edge"]
            bounds = (edge, edge) if edge else (960, 1280) if spec["context"] else (240, 280)
            needs_resize = picture.width > bounds[0] or picture.height > bounds[1]
            if picture.mode == "1" and needs_resize:
                # Downscaling a bilevel scan uses grayscale LANCZOS so thin strokes do not drop out.
                picture = picture.convert("L")
            if needs_resize:
                picture.thumbnail(bounds, Image.Resampling.LANCZOS)
            buffer = io.BytesIO()
            if picture.mode == "1":
                picture.save(buffer, format="WEBP", lossless=True, quality=100, method=4)
            else:
                picture.save(buffer, format="WEBP", quality=spec.get("quality", 90), method=4)
            output.parent.mkdir(parents=True, exist_ok=True)
            self._write(output, buffer.getvalue())
            return output

    def corpus_image(self, row, crops, *, edge=240):
        """Register a decorated corpus row directly, avoiding a table scan per image."""
        thumb = row.get("thumbnail") or {}
        from ..corpus.api import PROXYABLE
        if row.get("image_licence") not in PROXYABLE or not thumb.get("available"):
            return None
        path = crops.archive_member_path(row.get("crop")) if row.get("crop") else None
        if path:
            return self.local(path, edge=edge)
        path = crops.page_image_path(row.get("image"), row.get("corpus"))
        box = row.get("box")
        if path and box:
            return self.local(path, [box[k] for k in ("x", "y", "w", "h")], edge=edge)
        return None


def prepare_dataset(directory):
    """Render a newly extracted page before its characters enter the live gallery."""
    import shutil

    from .. import tables
    from ..schema import Page, Unit
    from .atlas import image_size
    from .server import cached_image

    media = MediaCache()
    if shutil.disk_usage(images.cache_root()).free < 1024**3:
        raise OSError("display crop storage has less than 1 GiB free")
    directory = Path(directory)
    pages = {p.id: p for p in tables.read(directory / "pages.parquet", Page)}
    prepared = 0
    for unit in tables.read(directory / "units.parquet", Unit):
        page = pages.get(unit.page_id)
        if not unit.active or unit.granularity != "char" or not page or not unit.box:
            continue
        path = cached_image(unit.crop_sha256 or page.sha256 or "")
        if path is None:
            continue
        size = image_size(str(path), path.stat().st_mtime_ns)
        if not size or not page.width or not page.height:
            continue
        box = None if unit.crop_sha256 else (
            unit.box.x * size[0] / page.width, unit.box.y * size[1] / page.height,
            unit.box.w * size[0] / page.width, unit.box.h * size[1] / page.height)
        for context in ([False, True] if box else [False]):
            url = media.local(path, box, context=context)
            media.materialize(url.rsplit("/", 1)[1].removesuffix(".webp"))
        prepared += 1
    return prepared


def router(media):
    from fastapi import APIRouter, HTTPException
    from fastapi.responses import FileResponse, Response

    api = APIRouter()

    @api.get("/atlas/media/{key}.webp")
    def display_crop(key: str, request: Request):
        if not re.fullmatch(r"[0-9a-f]{64}", key):
            raise HTTPException(404, "Unknown display crop")
        try:
            path = media.materialize(key)
        except FileNotFoundError:
            raise HTTPException(404, "Display crop unavailable") from None
        except (OSError, ValueError, KeyError, Image.DecompressionBombError):
            raise HTTPException(422, "Display crop could not be prepared") from None
        headers = {"Cache-Control": CACHE_CONTROL, "ETag": f'"{key}"'}
        if request.headers.get("if-none-match") in (headers["ETag"], f'W/{headers["ETag"]}', "*"):
            return Response(status_code=304, headers=headers)
        return FileResponse(path, media_type="image/webp", headers=headers)

    return api
