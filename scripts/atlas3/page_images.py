"""Put the page images of corpus-only books back in the image cache from the files they were cut from.

    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/page_images.py [--dry-run] [--book KEY ...]

A corpus page whose image is a page of a PDF (`<pdf>#page=<n>`) or a plain image URL, with no Image
API service and no file left in the image cache, gets no hosted photograph from `corpus_pages.py`,
and the crop viewer shows only the crop's own surroundings there. This downloads each such source
once (`work/page-sources/`), takes the page at the size the page records, and registers it in the
cache under the page's image URL, where `corpus_pages.py --pack-dir` finds it. Only pages whose book
may host its photographs are read, as `corpus_pages.py` decides. A page whose image cannot be taken
at its recorded size is reported and left as it was.

A PDF page is the one embedded image of the page's size when there is one, and otherwise the page
drawn at the scale that gives that size.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import sys
import tempfile
from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote, urlsplit

import pyarrow as pa
from corpus_pages import (
    CORPUS_ROOT,
    OUT,
    _extract_rights,
    _hosted_photo,
    _load_corpus_only_books,
    _load_image_index,
    _page_file,
    _parquet_files,
    _read_parquet_rows,
)
from PIL import Image

from glyph_atlas import images, net, registry
from glyph_atlas.corpus.api import PROXYABLE
from glyph_atlas.corpus.crops import CropResolver

#: How far, in pixels, a taken page may differ from the size its boxes were drawn on.
SIZE_SLACK = 2
#: The least interval between requests to one host.
PAUSE = 1.0


@dataclass(frozen=True)
class Wanted:
    """A page image to restore: its URL, the size the page records and the corpus folder it is in."""

    url: str
    width: int
    height: int
    corpus: str = ""


def split_page(url: str) -> tuple[str, int | None]:
    """The file a page image URL names and the PDF page number after `#page=`, if any."""
    base, _, fragment = url.partition("#")
    if fragment.startswith("page=") and fragment[5:].isdigit():
        return base, int(fragment[5:])
    return base, None


def fits(size: tuple[int, int], wanted: Wanted) -> bool:
    return abs(size[0] - wanted.width) <= SIZE_SLACK and abs(size[1] - wanted.height) <= SIZE_SLACK


def missing_pages(corpus_root: Path, atlas_path: Path, books: Iterable[str] | None = None) -> list[Wanted]:
    """The page images of hostable corpus-only books that the image cache cannot serve."""
    corpus_books = _load_corpus_only_books(atlas_path)
    if books:
        corpus_books = {key: title for key, title in corpus_books.items() if key in set(books)}
    unhosted_docs = registry.unhosted_documents()
    unhosted_srcs = registry.unhosted_sources()
    url_to_sha = _load_image_index()
    img_root = images.images_root()
    resolver = CropResolver(corpus_root)
    wanted: dict[str, Wanted] = {}
    sizes: dict[str, set[tuple[int, int]]] = defaultdict(set)
    for entry in sorted(corpus_root.iterdir()):
        if not entry.is_dir():
            continue
        pfiles = _parquet_files(entry, "pages")
        if not pfiles:
            continue
        try:
            rows = [
                row
                for row in _read_parquet_rows(
                    pfiles, ["id", "document_id", "image", "width", "height", "sha256", "photo"]
                )
                if row.get("document_id") in corpus_books and row.get("id")
            ]
        except (OSError, ValueError, pa.ArrowException) as exc:
            print(f"skip {entry.name}: {exc}", file=sys.stderr)
            continue
        if not rows:
            continue
        documents = {
            row["id"]: row
            for row in _read_parquet_rows(_parquet_files(entry, "documents"), ["id", "image_rights"])
            if row.get("id") in corpus_books
        }
        for row in rows:
            image, width, height = row.get("image"), row.get("width"), row.get("height")
            if not image or not width or not height or images.service_of(str(image)):
                continue
            if _hosted_photo(row.get("photo")):
                continue
            doc_id = row["document_id"]
            if registry.is_page_hosting_opted_out(
                doc_id, unhosted=unhosted_docs, unhosted_source_ids=unhosted_srcs
            ):
                continue
            if _extract_rights(documents.get(doc_id)).get("licence") not in PROXYABLE:
                continue
            url = str(image)
            if not url.startswith(("http://", "https://")):
                continue
            if _page_file(row, entry.name, resolver, url_to_sha, img_root) is not None:
                continue
            sizes[url].add((int(width), int(height)))
            wanted.setdefault(url, Wanted(url, int(width), int(height), entry.name))
    # Copies of a book that record one image at two sizes leave no size to take it at.
    for url, found in sizes.items():
        if len(found) > 1:
            print(f"skip {url}: recorded at {sorted(found)}", file=sys.stderr)
            del wanted[url]
    return list(wanted.values())


def source_path(directory: Path, url: str) -> Path:
    """Where a downloaded source is kept: named by its URL's hash, with the URL's file suffix."""
    suffix = Path(unquote(urlsplit(url).path)).suffix.lower() or ".bin"
    return directory / f"{hashlib.sha256(url.encode()).hexdigest()[:24]}{suffix}"


def whole_page_images(page: Any) -> list[int]:
    """The images drawn over the whole page upright and unmirrored: the scans a page may be taken as."""
    found = []
    for info in page.get_image_info(xrefs=True):
        a, b, c, d, _, _ = info["transform"]
        bbox, rect = info["bbox"], page.rect
        upright = a > 0 and d > 0 and abs(b) < 1e-6 and abs(c) < 1e-6 and page.rotation == 0
        covers = all(abs(bbox[k] - rect[k]) <= 0.01 * max(rect.width, rect.height) for k in range(4))
        if info.get("xref") and upright and covers:
            found.append(info["xref"])
    return found


def pdf_pages(
    path: Path, pages: list[tuple[int, Wanted]], scratch: Path
) -> tuple[list[tuple[Path, Wanted]], list[str]]:
    """Each asked page of the PDF at `path` as an image file of its recorded size, and the pages that
    could not be taken so."""
    import pymupdf

    taken: list[tuple[Path, Wanted]] = []
    failed: list[str] = []
    with pymupdf.open(path) as document:
        for number, wanted in pages:
            if not 1 <= number <= document.page_count:
                failed.append(f"{wanted.url}: the PDF has {document.page_count} pages")
                continue
            page = document[number - 1]
            body, suffix = None, None
            for xref in whole_page_images(page):
                info = document.extract_image(xref)
                if info and fits((info["width"], info["height"]), wanted):
                    try:
                        Image.open(io.BytesIO(info["image"])).verify()
                    except (OSError, SyntaxError):  # an embedded format Pillow cannot read is drawn instead
                        break
                    body, suffix = info["image"], f".{info['ext']}"
                    break
            if body is None:
                zoom = wanted.width / page.rect.width
                pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False)
                if not fits((pixmap.width, pixmap.height), wanted):
                    failed.append(
                        f"{wanted.url}: drawn {pixmap.width}x{pixmap.height}, recorded {wanted.width}x{wanted.height}"
                    )
                    continue
                body, suffix = pixmap.tobytes("jpeg", jpg_quality=92), ".jpg"
            target = scratch / f"{len(taken)}{suffix}"
            target.write_bytes(body)
            taken.append((target, wanted))
    return taken, failed


def archive_original(url: str) -> str | None:
    """The one original PDF of the archive.org item `url` names, where the file it names is not in
    the item: a copy cut from a renamed download names the file as it was saved."""
    parts = urlsplit(url)
    segments = parts.path.split("/")
    if parts.netloc != "archive.org" or len(segments) < 4 or segments[1] != "download":
        return None
    item = segments[2]
    with tempfile.TemporaryDirectory() as scratch:
        answer = net.download(
            f"https://archive.org/metadata/{item}", Path(scratch) / "item.json", pause=PAUSE, expected="json"
        )
        metadata = json.loads(answer.read_text(encoding="utf-8"))
    names = [
        entry["name"]
        for entry in metadata.get("files", [])
        if entry.get("source") == "original"
        and entry["name"].lower().endswith(".pdf")
        and not entry["name"].lower().endswith("_text.pdf")
    ]
    return f"https://archive.org/download/{item}/{quote(names[0])}" if len(names) == 1 else None


def fetch_source(url: str, path: Path, corpus_root: Path, corpus: str, *, pdf: bool) -> Path:
    """The source file of `url`: the corpus folder's own download (`<corpus>/upstream/<name>`) where it
    kept one, else a download to `path`, through the archive.org item's original where the named file
    is missing there."""
    name = Path(unquote(urlsplit(url).path)).name
    local = corpus_root / corpus / "upstream" / name if corpus and name else None
    if local is not None and local.is_file():
        return local
    if path.exists():
        return path
    # `net` checks images itself; a PDF is checked here by its signature.
    expected = None if pdf else "image"
    try:
        found = net.download(url, path, pause=PAUSE, timeout=300.0, expected=expected)
    except net.DownloadError as error:
        original = archive_original(url) if " 404 " in str(error) else None
        if original is None:
            raise
        found = net.download(original, path, pause=PAUSE, timeout=300.0, expected=expected)
    if pdf:
        with found.open("rb") as handle:
            if handle.read(5) != b"%PDF-":
                found.unlink()
                raise net.DownloadError(f"{url}: the server sent no PDF")
    return found


def restore(
    wanted: list[Wanted], directory: Path, *, dry_run: bool = False, corpus_root: Path = CORPUS_ROOT
) -> dict[str, Any]:
    """Download each source once, take its pages and register them, one source at a time."""
    by_source: dict[str, list[tuple[int | None, Wanted]]] = defaultdict(list)
    for item in wanted:
        base, number = split_page(item.url)
        by_source[base].append((number, item))
    stats: dict[str, Any] = {"sources": len(by_source), "pages": len(wanted), "registered": 0, "failed": []}
    if dry_run:
        return stats
    directory.mkdir(parents=True, exist_ok=True)
    scratch = directory / ".pages"
    for index, (base, items) in enumerate(sorted(by_source.items()), start=1):
        path = source_path(directory, base)
        pdf = [(number, item) for number, item in items if number is not None]
        plain = [item for number, item in items if number is None]
        scratch.mkdir(parents=True, exist_ok=True)
        taken: list[tuple[Path, Wanted]] = []
        failed: list[str] = []
        try:
            path = fetch_source(base, path, corpus_root, items[0][1].corpus, pdf=bool(pdf))
            if pdf:
                taken, failed = pdf_pages(path, pdf, scratch)
            for item in plain:
                with Image.open(path) as image:
                    size = image.size
                if fits(size, item):
                    taken.append((path, item))
                else:
                    failed.append(f"{item.url}: {size[0]}x{size[1]}, recorded {item.width}x{item.height}")
            images.register_all([(file, item.url, {}) for file, item in taken])
            stats["registered"] += len(taken)
            stats["failed"].extend(failed)
        except Exception as error:  # noqa: BLE001 - one bad source is reported and the others still run
            taken, failed = [], [f"{item.url}: {error}" for _, item in items]
            stats["failed"].extend(failed)
        finally:
            for leftover in scratch.iterdir():
                leftover.unlink()
        print(f"{index}/{len(by_source)} {base}: {len(taken)} registered, {len(failed)} not", flush=True)
    return stats


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="list what would be downloaded; fetch nothing")
    ap.add_argument("--book", action="append", default=[], help="only this corpus-only book key (repeatable)")
    ap.add_argument(
        "--sources", type=Path, default=CORPUS_ROOT / "page-sources", help="where sources are kept"
    )
    args = ap.parse_args()
    wanted = missing_pages(CORPUS_ROOT, OUT / "atlas.sqlite", args.book or None)
    stats = restore(wanted, args.sources, dry_run=args.dry_run)
    print(
        f"{stats['pages']} pages from {stats['sources']} sources; {stats['registered']} registered",
        flush=True,
    )
    for line in stats["failed"]:
        print(f"  not restored: {line}", file=sys.stderr)
    if args.dry_run:
        print("dry run: nothing downloaded or registered", flush=True)


if __name__ == "__main__":
    main()
