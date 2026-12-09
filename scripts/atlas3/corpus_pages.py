"""Build and upload real IIIF page indexes for corpus-only books (`v3/corpus-pages/`).

    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/corpus_pages.py
    ATLAS3_DIR=work/atlas-v3 uv run python scripts/atlas3/corpus_pages.py --send

Corpus glyphs live in synthetic 256-glyph storage chunks (`corpus:*`) in D1 `pages`, so their
numeric crop IDs remain stable across publications. This script reads each corpus-only book's real
page metadata (`pages*.parquet`, `documents*.parquet`, `units*.parquet` under `work/`) and maps
published unit IDs through `out/mirror.sqlite` to emit:

- `v3/corpus-pages/index.json.gz` — `{ bookKey: pageCount }` for `/atlas/books`
- `v3/corpus-pages/map/<0..f>.json.gz` — FNV-1a sharded `{ pageKey: bookKey }` for `/atlas/pages/:key`
- `v3/corpus-pages/books/<bookKey>.json.gz` — per-book page list, IIIF service URLs, and unit boxes
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import pyarrow.dataset as ds

from glyph_atlas import images

REPO = Path(__file__).resolve().parents[2]
HERE = Path(os.environ.get("ATLAS3_DIR", str(REPO / "work" / "atlas-v3"))).resolve()
OUT = HERE / "out"
CORPUS_ROOT = Path(os.environ.get("CORPUS_ROOT", str(REPO / "work"))).resolve()
R2_REMOTE = os.environ.get("ATLAS3_R2_REMOTE", "r2")
BUCKET = os.environ.get("ATLAS3_BUCKET", "glyph-atlas")
R2_PREFIX = "v3/corpus-pages"


def fnv1a_shard(key: str) -> str:
    """4-bit hex shard matching `corpusPageShard()` in `apps/cloudflare/src/corpusPages.ts`."""
    h = 0x811C9DC5
    for b in key.encode("utf-8"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h & 0xF:x}"


def _parquet_files(directory: Path, stem: str) -> list[Path]:
    return sorted(directory.glob(f"{stem}*.parquet")) + sorted(directory.glob(f"{stem}/*.parquet"))


def _read_parquet_rows(files: list[Path], wanted_cols: list[str]) -> list[dict[str, Any]]:
    if not files:
        return []
    dataset = ds.dataset([str(p) for p in files], format="parquet")
    cols = [c for c in wanted_cols if c in dataset.schema.names]
    if not cols:
        return []
    return dataset.to_table(columns=cols).to_pylist()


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
            return [int(round(x)), int(round(y)), int(round(w)), int(round(h))]
    return None


def build(corpus_root: Path, atlas_path: Path, mirror_path: Path, out_dir: Path) -> dict[str, int]:
    corpus_books = _load_corpus_only_books(atlas_path)
    mirror = sqlite3.connect(f"file:{mirror_path}?mode=ro", uri=True)

    # Candidate directories per bookKey: pick the directory with the most published units in mirror.sqlite.
    best_book: dict[str, tuple[int, dict[str, Any]]] = {}

    for entry in sorted(corpus_root.iterdir()):
        if not entry.is_dir():
            continue
        pfiles = _parquet_files(entry, "pages")
        if not pfiles:
            continue
        try:
            page_rows = _read_parquet_rows(
                pfiles, ["id", "document_id", "seq", "canvas", "image", "width", "height"]
            )
        except Exception as exc:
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
        units_by_page: dict[str, list[dict[str, Any]]] = defaultdict(list)
        all_unit_ids: list[str] = []
        if ufiles:
            for urow in _read_parquet_rows(ufiles, ["id", "document_id", "page_id", "line_id", "seq", "box"]):
                doc_id = urow.get("document_id")
                pid = urow.get("page_id")
                uid = urow.get("id")
                if doc_id in pages_by_doc and pid and uid:
                    units_by_page[pid].append(urow)
                    all_unit_ids.append(uid)

        cid_map = _lookup_crop_ids(mirror, all_unit_ids) if all_unit_ids else {}

        for doc_id, doc_pages in pages_by_doc.items():
            matched_units = 0
            built_pages: list[dict[str, Any]] = []
            doc_pages.sort(key=lambda r: (r.get("seq") if isinstance(r.get("seq"), int) else 10**9, str(r["id"])))
            for idx, prow in enumerate(doc_pages):
                pid = str(prow["id"])
                seq = prow["seq"] if isinstance(prow.get("seq"), int) and prow["seq"] >= 0 else idx
                img = prow.get("image")
                service = images.service_of(str(img)) if img else None
                raw_units = units_by_page.get(pid, [])
                raw_units.sort(key=lambda u: (u.get("seq") if isinstance(u.get("seq"), int) else 10**9, str(u["id"])))
                packed_units: list[list[Any]] = []
                for u in raw_units:
                    cid = cid_map.get(u["id"])
                    if cid is None:
                        continue
                    matched_units += 1
                    box = _clean_box(u.get("box"))
                    line_id = u.get("line_id") or None
                    if box:
                        packed_units.append([cid, box[0], box[1], box[2], box[3], line_id])
                    else:
                        packed_units.append([cid, None, None, None, None, line_id])
                built_pages.append(
                    {
                        "id": pid,
                        "seq": seq,
                        "page_number": seq + 1,
                        "width": int(prow["width"]) if isinstance(prow.get("width"), (int, float)) and prow["width"] > 0 else None,
                        "height": int(prow["height"]) if isinstance(prow.get("height"), (int, float)) and prow["height"] > 0 else None,
                        "service": service,
                        "source_url": str(prow["canvas"]) if prow.get("canvas") else None,
                        "units": packed_units,
                    }
                )
            if not built_pages:
                continue
            prev = best_book.get(doc_id)
            if prev is None or matched_units > prev[0] or (matched_units == prev[0] and len(built_pages) > len(prev[1]["pages"])):
                doc_meta = docs_by_id.get(doc_id)
                rights = _extract_rights(doc_meta)
                best_book[doc_id] = (
                    matched_units,
                    {
                        "document": doc_id,
                        "title": corpus_books.get(doc_id) or (doc_meta.get("title") if doc_meta else None),
                        **rights,
                        "pages": built_pages,
                    },
                )

    mirror.close()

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

    for doc_id in sorted(best_book):
        matched_units, payload = best_book[doc_id]
        if "/" in doc_id:
            continue
        index[doc_id] = len(payload["pages"])
        total_pages += len(payload["pages"])
        total_units += matched_units
        for p in payload["pages"]:
            shards[fnv1a_shard(p["id"])][p["id"]] = doc_id
        (books_dir / f"{doc_id}.json.gz").write_bytes(
            gzip.compress(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        )

    (out_dir / "index.json.gz").write_bytes(
        gzip.compress(json.dumps(index, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    )
    for shard, mapping in shards.items():
        (map_dir / f"{shard}.json.gz").write_bytes(
            gzip.compress(json.dumps(mapping, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        )

    return {"books": len(index), "pages": total_pages, "units": total_units}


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


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--send", action="store_true", help="upload generated corpus-pages bundles to R2")
    args = ap.parse_args()

    out_dir = OUT / "corpus-pages"
    stats = build(CORPUS_ROOT, OUT / "atlas.sqlite", OUT / "mirror.sqlite", out_dir)
    print(
        f"built {stats['books']} corpus books, {stats['pages']} pages, {stats['units']} published units -> {out_dir}",
        flush=True,
    )
    if args.send:
        print(f"uploading to {R2_REMOTE}:{BUCKET}/{R2_PREFIX}/ ...", flush=True)
        upload_dir(out_dir, "")
        print("upload complete", flush=True)


if __name__ == "__main__":
    main()
