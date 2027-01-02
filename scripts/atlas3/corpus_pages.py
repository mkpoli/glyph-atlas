"""Build and upload real page indexes for corpus-only books (`v3/corpus-pages/`).

    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/corpus_pages.py
    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/corpus_pages.py --pack-dir work/atlas-v3/corpus-page-photos
    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/corpus_pages.py --send
    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/corpus_pages.py --new-book KEY --send

For a first publication, --new-book builds only the selected scans and merges their addresses into
the current maps. For locally hosted photos, run with --pack-dir first, upload the addressed packs
and publish media.sqlite with media_map.py. Then send the list and publish the cuts.

Corpus glyphs live in synthetic 256-glyph storage chunks (`corpus:*`) in D1 `pages`, so their
numeric crop IDs remain stable across publications. This script reads each corpus-only book's real
page metadata (`pages*.parquet`, `documents*.parquet`, `units*.parquet` under `work/`) and maps
published unit IDs through `out/mirror.sqlite` to emit:

- `v3/corpus-pages/index.json.gz` — `{ bookKey: pageCount }` for `/atlas/books`
- `v3/corpus-pages/map/<0..f>.json.gz` — FNV-1a sharded `{ pageKey: bookKey }` for `/atlas/pages/:key`
- `v3/corpus-pages/books/<bookKey>.json.gz` — per-book page list, IIIF service URLs, linked holder
  page images, or hosted page photographs (`/atlas/media/<sha256>.webp`), and unit boxes
"""

from __future__ import annotations

import argparse
import fcntl
import gzip
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from collections.abc import Collection
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.dataset as ds
import pyarrow.parquet as pq

from glyph_atlas import images, registry
from glyph_atlas.corpus.api import PROXYABLE
from glyph_atlas.corpus.crops import CropResolver
from glyph_atlas.damage import damage_fields
from glyph_atlas.review.media import MediaCache

REPO = Path(__file__).resolve().parents[2]
HERE = Path(os.environ.get("ATLAS3_DIR", str(REPO / "work" / "atlas-v3"))).resolve()
OUT = HERE / "out"
CORPUS_ROOT = Path(os.environ.get("CORPUS_ROOT", str(REPO / "work"))).resolve()
R2_REMOTE = os.environ.get("ATLAS3_R2_REMOTE", "r2")
BUCKET = os.environ.get("ATLAS3_BUCKET", "glyph-atlas")
R2_PREFIX = "v3/corpus-pages"
PAGE_PHOTO_EDGE = 3000
PAGE_PHOTO_QUALITY = 80
PACK_LIMIT = 32 * 1024**2
_HOSTED_PHOTO_RE = re.compile(r"^/atlas/media/[a-f0-9]{64}\.webp$")


def fnv1a_shard(key: str) -> str:
    """4-bit hex shard matching `corpusPageShard()` in `apps/cloudflare/src/corpusPages.ts`."""
    h = 0x811C9DC5
    for b in key.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h & 0xF:x}"


def _parquet_files(directory: Path, stem: str) -> list[Path]:
    return sorted(directory.glob(f"{stem}*.parquet")) + sorted(directory.glob(f"{stem}/*.parquet"))


def _iter_parquet_batches(
    files: list[Path],
    wanted_cols: list[str],
    *,
    filter_expr: ds.Expression | None = None,
    batch_size: int = 8192,
):
    if not files:
        return
    dataset = ds.dataset([str(p) for p in files], format="parquet")
    cols = [c for c in wanted_cols if c in dataset.schema.names]
    if not cols:
        return
    for batch in dataset.to_batches(columns=cols, filter=filter_expr, batch_size=batch_size):
        yield batch.to_pylist()


def _read_parquet_rows(files: list[Path], wanted_cols: list[str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for batch in _iter_parquet_batches(files, wanted_cols, batch_size=4096):
        for row in batch:
            if "meta" in row:
                row.update(damage_fields(row.pop("meta")))
            rows.append(row)
    return rows


def _load_corpus_only_books(atlas_path: Path) -> dict[str, str | None]:
    db = sqlite3.connect(f"file:{atlas_path}?mode=ro", uri=True)
    try:
        rows = db.execute(
            """
            SELECT b.key, b.title
            FROM books b
            JOIN pages p ON p.book = b.id
            GROUP BY b.id
            HAVING sum(substr(p.key, 1, 7) = 'corpus:') = count(p.id)
            """
        ).fetchall()
        return {k: t for k, t in rows}
    finally:
        db.close()


def _lookup_crop_ids(mirror: sqlite3.Connection, text_ids: list[str]) -> dict[str, int]:
    found: dict[str, int] = {}
    CHUNK = 900
    for i in range(0, len(text_ids), CHUNK):
        chunk = text_ids[i : i + CHUNK]
        q = ",".join("?" * len(chunk))
        for text, cid in mirror.execute(f"SELECT text, id FROM ids WHERE text IN ({q})", chunk):
            found[text] = cid
    return found


def _extract_rights(doc: dict[str, Any] | None) -> dict[str, str | None]:
    if not doc:
        return {}
    rights = doc.get("image_rights")
    if isinstance(rights, str):
        try:
            rights = json.loads(rights)
        except json.JSONDecodeError:
            rights = None
    out: dict[str, str | None] = {}
    for field in ("holder", "shelfmark", "production"):
        if doc.get(field):
            out[field] = str(doc[field])
    if isinstance(rights, dict):
        if rights.get("attribution"):
            out["attribution"] = str(rights["attribution"])
        if rights.get("licence") or rights.get("license"):
            out["licence"] = str(rights.get("licence") or rights.get("license"))
        if rights.get("url"):
            out["rights_url"] = str(rights["url"])
    return out


def _clean_box(box: Any) -> list[int] | None:
    if isinstance(box, dict):
        x, y, w, h = box.get("x"), box.get("y"), box.get("w"), box.get("h")
        if all(isinstance(v, (int, float)) for v in (x, y, w, h)) and w > 0 and h > 0:
            return [round(x), round(y), round(w), round(h)]
    return None


def _hosted_photo(value: Any) -> str | None:
    if isinstance(value, str) and _HOSTED_PHOTO_RE.match(value):
        return value
    return None


def _linked_page_image(
    image: Any,
    width: int | None,
    height: int | None,
    linked: bool,
    service: str | None,
) -> str | None:
    """The holder's own whole-page image URL for a source that links its pages (`link_pages`)."""
    if not linked or service is not None or width is None or height is None:
        return None
    if isinstance(image, str) and image.startswith("https://"):
        return image
    return None


def _load_image_index() -> dict[str, str]:
    """Read `cache/images/index.parquet` once via PyArrow to map active URLs and IIIF services to sha256."""
    idx_path = images.images_root() / "index.parquet"
    if not idx_path.exists():
        return {}
    tbl = pq.read_table(idx_path, columns=["url", "service", "sha256", "superseded_by"])
    url_to_sha: dict[str, str] = {}
    for url, service, sha, sup in zip(
        tbl["url"].to_pylist(),
        tbl["service"].to_pylist(),
        tbl["sha256"].to_pylist(),
        tbl["superseded_by"].to_pylist(),
        strict=False,
    ):
        if sup is None and sha:
            if url:
                url_to_sha[url] = sha
            if service:
                url_to_sha[service] = sha
    return url_to_sha


_IMAGE_EXTS = (".jpg", ".png", ".webp", ".jpeg", ".tif", ".tiff", ".gif", ".bin")


def _cached_by_sha(sha: str | None, img_root: Path) -> Path | None:
    if isinstance(sha, str) and len(sha) >= 2:
        folder = img_root / sha[:2]
        for ext in _IMAGE_EXTS:
            candidate = folder / f"{sha}{ext}"
            if candidate.is_file():
                return candidate
    return None


def _page_file(
    prow: dict[str, Any],
    corpus_name: str,
    resolver: CropResolver,
    url_to_sha: dict[str, str],
    img_root: Path,
) -> Path | None:
    """The cached or local file of a page image: checksum in image cache, URL/service in image cache, or `file:`."""
    found = _cached_by_sha(prow.get("sha256"), img_root)
    if found is not None:
        return found
    img = prow.get("image")
    if not img:
        return None
    img_str = str(img)
    sha = url_to_sha.get(img_str)
    if sha is None:
        svc = images.service_of(img_str)
        if svc:
            sha = url_to_sha.get(svc)
    found = _cached_by_sha(sha, img_root)
    if found is not None:
        return found
    if img_str.startswith("file:"):
        return resolver.page_image_path(img_str, corpus_name)
    return None


def _mapped_media_keys(media_dir: Path | None, keys: list[str]) -> set[str]:
    """Keys already present in `out/media/<prefix>.json.gz` shards."""
    if media_dir is None or not media_dir.exists():
        return set()
    needed_prefixes = {k[:3] for k in keys if len(k) >= 3}
    mapped: set[str] = set()
    for prefix in sorted(needed_prefixes):
        shard_file = media_dir / f"{prefix}.json.gz"
        if not shard_file.exists():
            continue
        shard = json.loads(gzip.decompress(shard_file.read_bytes()))
        for rest in shard.get("keys", ()):
            mapped.add(prefix + rest)
    return mapped


def _write_photo_packs(
    pack_dir: Path,
    keys: list[str],
    media: MediaCache,
    *,
    existing_media_dir: Path | None = None,
) -> int:
    """Materialize hosted page photos into content-addressed packs and a `media.sqlite` for `media_map.py`."""
    unique_keys = sorted(set(keys))
    already_mapped = _mapped_media_keys(existing_media_dir, unique_keys)
    to_pack = [k for k in unique_keys if k not in already_mapped]
    packs_dir = pack_dir / "packs"
    packs_dir.mkdir(parents=True, exist_ok=True)
    buf = bytearray()
    pending: list[tuple[str, int, int]] = []
    rows: list[tuple[str, str, int, int, str]] = []

    def flush() -> None:
        if not buf:
            return
        name = f"packs/{hashlib.sha256(buf).hexdigest()}.bin"
        (pack_dir / name).write_bytes(buf)
        rows.extend((k, name, off, sz, "image/webp") for k, off, sz in pending)
        buf.clear()
        pending.clear()

    total = len(to_pack)
    print(f"packing {total} new page photos ({len(already_mapped)} already mapped)", flush=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        for i, (key, raw) in enumerate(
            zip(to_pack, pool.map(lambda k: media.materialize(k).read_bytes(), to_pack), strict=True),
            1,
        ):
            if buf and len(buf) + len(raw) > PACK_LIMIT:
                flush()
            pending.append((key, len(buf), len(raw)))
            buf.extend(raw)
            if i % 500 == 0 or i == total:
                print(f"packed {i}/{total} page photos", flush=True)
    flush()

    db_path = pack_dir / "media.sqlite"
    db_path.unlink(missing_ok=True)
    db = sqlite3.connect(db_path)
    try:
        db.execute(
            "CREATE TABLE media (key TEXT PRIMARY KEY, object TEXT NOT NULL, offset INTEGER NOT NULL, "
            "size INTEGER NOT NULL, content_type TEXT NOT NULL)"
        )
        db.executemany("INSERT INTO media VALUES (?, ?, ?, ?, ?)", rows)
        db.commit()
    finally:
        db.close()
    return len(rows)


def build(
    corpus_root: Path,
    atlas_path: Path,
    mirror_path: Path,
    out_dir: Path,
    *,
    new_book: str | None = None,
    unhosted: Collection[str] | None = None,
    unhosted_sources: Collection[str] | None = None,
    media: MediaCache | None = None,
    pack_dir: Path | None = None,
    existing_media_dir: Path | None = None,
) -> dict[str, int]:
    corpus_books = {new_book: None} if new_book else _load_corpus_only_books(atlas_path)
    mirror = sqlite3.connect(f"file:{mirror_path}?mode=ro", uri=True)
    unhosted_docs = registry.unhosted_documents() if unhosted is None else frozenset(unhosted)
    unhosted_srcs = registry.unhosted_sources() if unhosted_sources is None else frozenset(unhosted_sources)
    linked_srcs = registry.linked_sources()
    img_root = images.images_root()
    url_to_sha = _load_image_index()
    resolver = CropResolver(corpus_root)
    media_cache = media
    registered_photo_keys: set[str] = set()

    # Candidate directories per bookKey: pick the directory with the most published units in mirror.sqlite.
    # Store compressed JSON + lightweight page refs so large runs stay within bounded memory.
    best_book: dict[str, tuple[int, int, list[tuple[str, str | None]], bytes]] = {}

    for entry in sorted(corpus_root.iterdir()):
        if not entry.is_dir():
            continue
        pfiles = _parquet_files(entry, "pages")
        if not pfiles:
            continue
        try:
            page_rows = _read_parquet_rows(
                pfiles, ["id", "document_id", "seq", "canvas", "image", "width", "height", "sha256", "photo"]
            )
        except (OSError, ValueError, pa.ArrowException) as exc:
            print(f"skip {entry.name}: {exc}", file=sys.stderr)
            continue

        pages_by_doc: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for row in page_rows:
            doc_id = row.get("document_id")
            if doc_id in corpus_books and row.get("id"):
                pages_by_doc[doc_id].append(row)
        if not pages_by_doc:
            continue

        docs_by_id: dict[str, dict[str, Any]] = {}
        dfiles = _parquet_files(entry, "documents")
        if dfiles:
            for drow in _read_parquet_rows(
                dfiles, ["id", "title", "holder", "shelfmark", "production", "image_rights"]
            ):
                if drow.get("id") in pages_by_doc:
                    docs_by_id[drow["id"]] = drow

        ufiles = _parquet_files(entry, "units")
        units_by_page: dict[str, list[tuple[int, str, list[Any]]]] = defaultdict(list)
        if ufiles:
            unit_dataset = ds.dataset([str(p) for p in ufiles], format="parquet")
            doc_field = (
                unit_dataset.schema.field("document_id")
                if "document_id" in unit_dataset.schema.names
                else None
            )
            unit_filter = (
                ds.field("document_id").isin(list(pages_by_doc))
                if doc_field is not None
                and (pa.types.is_string(doc_field.type) or pa.types.is_large_string(doc_field.type))
                else None
            )
            for batch in _iter_parquet_batches(
                ufiles,
                ["id", "document_id", "page_id", "line_id", "seq", "box", "role", "meta"],
                filter_expr=unit_filter,
            ):
                candidates = [
                    urow
                    for urow in batch
                    if urow.get("document_id") in pages_by_doc and urow.get("page_id") and urow.get("id")
                ]
                if not candidates:
                    continue
                cid_map = _lookup_crop_ids(mirror, [urow["id"] for urow in candidates])
                if not cid_map:
                    continue
                for urow in candidates:
                    uid = urow["id"]
                    cid = cid_map.get(uid)
                    if cid is None:
                        continue
                    box = _clean_box(urow.get("box"))
                    line_id = urow.get("line_id") or None
                    dmg = damage_fields(urow.get("meta")).get("source_damage") if "meta" in urow else None
                    packed: list[Any] = [cid, *(box or [None] * 4), line_id]
                    if urow.get("role") or dmg:
                        packed.append(urow.get("role"))
                    if dmg:
                        packed.append(dmg)
                    seq_val = urow.get("seq")
                    sort_seq = seq_val if isinstance(seq_val, int) else 10**9
                    units_by_page[urow["page_id"]].append((sort_seq, str(uid), packed))

        for doc_id, doc_pages in pages_by_doc.items():
            matched_units = 0
            built_pages: list[dict[str, Any]] = []
            doc_meta = docs_by_id.get(doc_id)
            rights = _extract_rights(doc_meta)
            opted_out = registry.is_page_hosting_opted_out(
                doc_id,
                unhosted=unhosted_docs,
                unhosted_source_ids=unhosted_srcs,
            )
            linked = doc_id.split(":", 1)[0] in linked_srcs
            can_host_photo = not opted_out and not linked and rights.get("licence") in PROXYABLE
            doc_pages.sort(key=lambda r: (r.get("seq") if isinstance(r.get("seq"), int) else 10**9, str(r["id"])))
            for idx, prow in enumerate(doc_pages):
                pid = str(prow["id"])
                seq = prow["seq"] if isinstance(prow.get("seq"), int) and prow["seq"] >= 0 else idx
                img = prow.get("image")
                service = images.service_of(str(img)) if img else None
                width = int(prow["width"]) if isinstance(prow.get("width"), (int, float)) and prow["width"] > 0 else None
                height = int(prow["height"]) if isinstance(prow.get("height"), (int, float)) and prow["height"] > 0 else None
                link = _linked_page_image(img, width, height, linked, service)
                photo: str | None = None
                if service is None and not opted_out and not linked:
                    photo = _hosted_photo(prow.get("photo"))
                    if photo is None and can_host_photo:
                        path = _page_file(prow, entry.name, resolver, url_to_sha, img_root)
                        if path is not None:
                            if media_cache is None:
                                cache_dir = pack_dir / "media-cache" if pack_dir is not None else None
                                media_cache = MediaCache(corpus_root=corpus_root, directory=cache_dir)
                            photo = media_cache.local(
                                path,
                                edge=PAGE_PHOTO_EDGE,
                                quality=PAGE_PHOTO_QUALITY,
                                scope=doc_id,
                            )
                            registered_photo_keys.add(photo.rsplit("/", 1)[-1].removesuffix(".webp"))
                raw_units = units_by_page.get(pid, [])
                raw_units.sort(key=lambda item: (item[0], item[1]))
                packed_units = [item[2] for item in raw_units]
                matched_units += len(packed_units)
                page_entry: dict[str, Any] = {
                    "id": pid,
                    "seq": seq,
                    "page_number": seq + 1,
                    "width": width,
                    "height": height,
                    "service": service,
                    "source_url": str(prow["canvas"]) if prow.get("canvas") else None,
                    "units": packed_units,
                }
                if photo:
                    page_entry["photo"] = photo
                if link:
                    page_entry["link"] = link
                built_pages.append(page_entry)
            if not built_pages:
                continue
            prev = best_book.get(doc_id)
            if prev is None or matched_units > prev[0] or (matched_units == prev[0] and len(built_pages) > prev[1]):
                payload = {
                    "document": doc_id,
                    "title": corpus_books.get(doc_id) or (doc_meta.get("title") if doc_meta else None),
                    **rights,
                    "pages": built_pages,
                }
                page_refs = [(p["id"], p.get("photo")) for p in built_pages]
                blob = gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                best_book[doc_id] = (matched_units, len(built_pages), page_refs, blob)

    mirror.close()

    if new_book and (new_book not in best_book or "/" in new_book):
        raise ValueError(f"no scans for {new_book}")
    if out_dir.exists():
        shutil.rmtree(out_dir)
    books_dir = out_dir / "books"
    map_dir = out_dir / "map"
    books_dir.mkdir(parents=True)
    map_dir.mkdir(parents=True)

    index: dict[str, int] = {}
    shards: dict[str, dict[str, str]] = {f"{i:x}": {} for i in range(16)}
    total_pages = 0
    total_units = 0
    hosted_photos = 0
    pack_keys: list[str] = []

    for doc_id in sorted(best_book):
        matched_units, page_count, page_refs, blob = best_book[doc_id]
        if "/" in doc_id:
            continue
        index[doc_id] = page_count
        total_pages += page_count
        total_units += matched_units
        for pid, photo_url in page_refs:
            shards[fnv1a_shard(pid)][pid] = doc_id
            if photo_url:
                hosted_photos += 1
                key = photo_url.rsplit("/", 1)[-1].removesuffix(".webp")
                if key in registered_photo_keys:
                    pack_keys.append(key)
        (books_dir / f"{doc_id}.json.gz").write_bytes(blob)

    (out_dir / "index.json.gz").write_bytes(
        gzip.compress(json.dumps(index, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    )
    for shard, mapping in shards.items():
        (map_dir / f"{shard}.json.gz").write_bytes(
            gzip.compress(json.dumps(mapping, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        )

    packed = 0
    if pack_dir is not None and pack_keys and media_cache is not None:
        packed = _write_photo_packs(pack_dir, pack_keys, media_cache, existing_media_dir=existing_media_dir)

    return {
        "books": len(index),
        "pages": total_pages,
        "units": total_units,
        "hosted_photos": hosted_photos,
        "packed_photos": packed,
    }


def upload_dir(local_dir: Path, r2_subprefix: str) -> None:
    target = f"{R2_REMOTE}:{BUCKET}/{R2_PREFIX}/{r2_subprefix}".rstrip("/")
    for attempt in range(4):
        done = subprocess.run(
            [
                "rclone",
                "copy",
                str(local_dir),
                target,
                "--transfers",
                "16",
                "--s3-no-check-bucket",
                "--header-upload",
                "Content-Type: application/json",
                "--header-upload",
                "Content-Encoding: gzip",
            ],
            check=False,
        )
        if done.returncode == 0:
            return
        time.sleep(5 * (attempt + 1))
    sys.exit(f"rclone upload to {target} failed")


def prepare_book(folder: Path, book: str, upload) -> None:
    """Publish just an unpublished book's scans. A retry may find its identical list already in place."""
    import page_lists
    import unlisted
    from page_volumes import read, write

    page_lists.check_key(book)
    path = folder / "books" / f"{book}.json.gz"
    data = read(path)
    if data["document"] != book or not data["pages"] or any(p["units"] for p in data["pages"]):
        raise ValueError(f"expected a new book with scans and no published cuts for {book}")
    photos = [Path(p["photo"]).stem for p in data["pages"] if p.get("photo")]
    if set(photos) - _mapped_media_keys(OUT / "media", photos):
        raise ValueError("upload the page photo packs and publish their keys with media_map.py first")
    remote = "corpus-pages"
    index = page_lists.read(f"{remote}/index")
    names = unlisted.rclone("lsf", f"{unlisted.LISTS}/{remote}/books", "--files-only").decode().splitlines()
    if path.name in names:
        if page_lists.read(f"{remote}/books/{book}") != data:
            raise ValueError(f"a different page list already exists for {book}")
    elif book in index:
        raise ValueError(f"book already indexed: {book}")
    maps = {}
    for page in data["pages"]:
        pid = page["id"]
        shard = fnv1a_shard(pid)
        if shard not in maps:
            maps[shard] = page_lists.read(f"{remote}/map/{shard}")
        if maps[shard].setdefault(pid, book) != book:
            raise ValueError(f"{pid} already belongs to another book")
    index[book] = len(data["pages"])
    merged = folder / "merged"
    for shard, contents in maps.items():
        write(merged / "map" / f"{shard}.json.gz", contents)
    write(merged / "index.json.gz", index)
    upload([path], f"{R2_PREFIX}/books/")
    upload([merged / "map" / f"{key}.json.gz" for key in maps], f"{R2_PREFIX}/map/")
    upload([merged / "index.json.gz"], f"{R2_PREFIX}/")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--new-book", metavar="KEY",
                    help="include a new book’s scans before its first crop publication")
    ap.add_argument("--send", action="store_true", help="upload generated corpus-pages bundles to R2")
    ap.add_argument(
        "--pack-dir",
        type=Path,
        default=None,
        help="materialize hosted non-IIIF page photographs into content-addressed packs and media.sqlite",
    )
    args = ap.parse_args()

    if args.new_book is not None and not args.new_book:
        ap.error("a new book needs a key")
    out_dir = OUT / ("new-corpus-book" if args.new_book else "corpus-pages")
    if args.send:
        lock = open(OUT / "mirror.lock", "a")  # noqa: SIM115 -- held through the final upload
        fcntl.flock(lock, fcntl.LOCK_EX)
        with sqlite3.connect(f"file:{OUT / 'mirror.sqlite'}?mode=ro", uri=True) as mirror:
            pending = mirror.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='pending'").fetchone()
            if pending and mirror.execute("SELECT 1 FROM pending LIMIT 1").fetchone():
                ap.error("finish the pending publication before replacing page lists")
    stats = build(
        CORPUS_ROOT,
        OUT / "atlas.sqlite",
        OUT / "mirror.sqlite",
        out_dir,
        new_book=args.new_book,
        pack_dir=args.pack_dir,
        existing_media_dir=OUT / "media",
    )
    print(
        f"built {stats['books']} corpus books, {stats['pages']} pages, {stats['units']} published units, "
        f"{stats['hosted_photos']} hosted photos ({stats['packed_photos']} packed) -> {out_dir}",
        flush=True,
    )
    if args.send:
        print(f"uploading to {R2_REMOTE}:{BUCKET}/{R2_PREFIX}/ ...", flush=True)
        if args.new_book:
            import page_lists
            import publish

            page_lists.require_store(publish.R2_REMOTE, publish.BUCKET)

            if stats["packed_photos"]:
                ap.error("upload the page photo packs and publish their keys with media_map.py before sending the page list")
            prepare_book(out_dir, args.new_book, publish.upload)
        else:
            upload_dir(out_dir, "")
        print("upload complete", flush=True)


if __name__ == "__main__":
    main()
