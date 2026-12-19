"""Drop per-crop context cutouts from corpus records whose page has a hosted photograph.

    ATLAS3_DIR=work/atlas-v3 python3 scripts/atlas3/strip_record_contexts.py <output> --packs <dir>
    for batch in <output>/batch-*; do python3 scripts/atlas3/publish.py "$batch/records.sqlite" --dry-run; done
    for batch in <output>/batch-*; do python3 scripts/atlas3/publish.py "$batch/records.sqlite"; done

Each live corpus glyph whose record names a packed context cutout and whose source page carries a
hosted `photo` in `out/corpus-pages` is written again without `context_image` and `context_box`, with
`context_basis` `page_photo`: the Worker derives the context viewport from the page photo, as it
does for a newly exported hosted-page crop. New records are packed into content-addressed record
packs under `<output>/batch-NNNN/packs/`, with a `records.sqlite` holding `record_places` for one
`publish.py` run per batch. The dropped context keys are written to `<output>/context-keys.txt` for
`reclaim_context_packs.py plan --dead-keys-file`.

The old record packs must be in `--packs` or fetched from R2 first; `--list` names the packs the
live records sit in. The hosted `photo` entries must already be published in `v3/corpus-pages`
(`corpus_pages.py --send`) before the records are written again.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import mmap
import os
import re
import sqlite3
import sys
from collections import Counter
from pathlib import Path

import reclaim_context_packs as reclaim

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(os.environ.get("ATLAS3_DIR", ROOT / "work/atlas-v3"))
OUT = HERE / "out"
PACK = 32 * 1024**2
HOSTED = re.compile(r"^/atlas/media/([0-9a-f]{64})\.webp$")


def media_key(url: object) -> str | None:
    """The 64-hex media key of a hosted `/atlas/media/<key>.webp` URL, or None."""
    match = HOSTED.fullmatch(url) if isinstance(url, str) else None
    return match.group(1) if match else None


def hosted_page_ids(corpus_pages: Path) -> set[str]:
    """The ids of corpus pages whose published entry holds a hosted page photograph."""
    pages: set[str] = set()
    for path in sorted((corpus_pages / "books").glob("*.json.gz")):
        book = json.loads(gzip.decompress(path.read_bytes()))
        for page in book.get("pages") or []:
            if (isinstance(page, dict) and isinstance(page.get("id"), str) and media_key(page.get("photo")) is not None
                    and _number(page.get("width")) and _number(page.get("height"))
                    and page["width"] > 0 and page["height"] > 0):
                pages.add(page["id"])
    return pages


def _number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _valid_box(box: object) -> bool:
    if not isinstance(box, dict):
        return False
    if not all(_number(box.get(k)) for k in ("x", "y", "w", "h")):
        return False
    return box["w"] > 0 and box["h"] > 0


def _valid_scale(scale: object) -> bool:
    if scale is None:
        return True  # the Worker defaults a missing source_scale to [1, 1]
    if not isinstance(scale, list) or len(scale) < 2:
        return False
    return all(_number(value) and value > 0 for value in scale[:2])


def strip_record(record: object, hosted_pages: set[str]) -> tuple[dict | None, str]:
    """`(rewritten_record, dropped_key)` or `(None, reason)` for one published corpus record."""
    if not isinstance(record, dict) or not isinstance(record.get("id"), str):
        return None, "not_record"
    source = record.get("source") if isinstance(record.get("source"), dict) else {}
    if source.get("page_id") not in hosted_pages:
        return None, "page_not_hosted"
    if record.get("context") is False or record.get("proxyable") is False:
        return None, "context_not_derivable"
    if media_key(record.get("image")) is None:
        return None, "image_not_hosted"
    if not _valid_box(record.get("crop_box")) or not _valid_scale(record.get("source_scale")):
        return None, "context_not_derivable"
    key = media_key(record.get("context_image"))
    if key is None:
        return None, "no_hosted_context"
    new = dict(record)
    new["context_image"] = None
    new["context_box"] = None
    new["context_basis"] = "page_photo"
    new.pop("context_image_place", None)
    return new, key


class PackReader:
    """Read a byte range from the record packs in a local folder (`<dir>/packs/<name>` or `<dir>/<name>`)."""

    def __init__(self, root: Path):
        self.root = root
        self._paths: dict[str, Path | None] = {}
        self._maps: dict[str, mmap.mmap] = {}

    def path(self, obj: str) -> Path | None:
        if obj not in self._paths:
            name = Path(obj).name
            found = next((p for p in (self.root / obj, self.root / "packs" / name, self.root / name) if p.is_file()), None)
            self._paths[obj] = found
        return self._paths[obj]

    def read(self, obj: str, offset: int, size: int) -> bytes:
        path = self.path(obj)
        if path is None:
            raise FileNotFoundError(obj)
        if obj not in self._maps:
            handle = path.open("rb")
            self._maps[obj] = mmap.mmap(handle.fileno(), 0, prot=mmap.PROT_READ)
        raw = self._maps[obj][offset:offset + size]
        if len(raw) != size:
            raise RuntimeError(f"short record read in {obj}@{offset}: expected {size}, got {len(raw)}")
        return raw

    def close(self) -> None:
        for mapping in self._maps.values():
            mapping.close()
        self._maps.clear()


class AddressedPacks:
    """Write immutable bytes into content-addressed `packs/<sha256>.bin` files."""

    def __init__(self, output: Path, limit: int = PACK):
        self.output = output
        self.limit = limit
        (output / "packs").mkdir(parents=True, exist_ok=True)
        self._buf = bytearray()
        self._pending: list[tuple[object, int, int]] = []
        self.rows: list[tuple[object, str, int, int]] = []

    def add(self, tag: object, raw: bytes) -> None:
        if self._buf and len(self._buf) + len(raw) > self.limit:
            self.flush()
        self._pending.append((tag, len(self._buf), len(raw)))
        self._buf.extend(raw)

    def flush(self) -> None:
        if not self._buf:
            return
        name = f"packs/{hashlib.sha256(self._buf).hexdigest()}.bin"
        (self.output / name).write_bytes(self._buf)
        self.rows.extend((tag, name, offset, size) for tag, offset, size in self._pending)
        self._buf.clear()
        self._pending.clear()


class Batch:
    """One `records.sqlite` catalogue and the record packs it points into."""

    def __init__(self, root: Path, number: int):
        self.dir = root / f"batch-{number:04d}"
        if self.dir.exists():
            raise FileExistsError(self.dir)
        self.packs = AddressedPacks(self.dir)
        self.db = sqlite3.connect(self.dir / "records.sqlite")
        self.db.execute(
            "CREATE TABLE record_places(id TEXT PRIMARY KEY, object TEXT NOT NULL, offset INTEGER NOT NULL, "
            "size INTEGER NOT NULL, old_object TEXT NOT NULL, old_offset INTEGER NOT NULL, old_size INTEGER NOT NULL)"
        )
        self.count = 0

    def add(self, glyph: str, old: tuple[str, int, int], record: dict) -> None:
        raw = json.dumps(record, ensure_ascii=False, separators=(",", ":")).encode()
        self.packs.add((glyph, old), raw)
        self.count += 1

    def finish(self) -> int:
        self.packs.flush()
        self.db.executemany(
            "INSERT INTO record_places VALUES(?, ?, ?, ?, ?, ?, ?)",
            [(glyph, obj, offset, size, *old) for (glyph, old), obj, offset, size in self.packs.rows],
        )
        self.db.commit()
        self.db.close()
        return len(self.packs.rows)


def iter_live_record_places():
    """Every live corpus glyph's record pointer, in page order."""
    for _pid, _rev, bundle in reclaim.iter_live_page_bundles(OUT / "atlas.sqlite", OUT / "pages"):
        for entry in bundle.get("crops") or []:
            if not isinstance(entry, dict) or entry.get("retired"):
                continue
            place = entry.get("record_place")
            if isinstance(place, list) and len(place) >= 3:
                yield str(place[0]), int(place[1]), int(place[2])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path, help="folder to write the batches into (must not exist)")
    parser.add_argument("--packs", type=Path, help="folder with the record packs the live records sit in")
    parser.add_argument("--corpus-pages", type=Path, default=OUT / "corpus-pages",
                        help="published corpus-pages folder whose `books/*.json.gz` name the hosted photos")
    parser.add_argument("--batch-size", type=int, default=100000, help="records per records.sqlite batch")
    parser.add_argument("--limit", type=int, default=0, help="stop after this many rewritten records (0: all)")
    parser.add_argument("--list", action="store_true", help="name the record packs of the live records and write nothing")
    parser.add_argument("--dry-run", action="store_true", help="report what would be rewritten and write nothing")
    args = parser.parse_args(argv)
    if args.batch_size <= 0:
        parser.error("--batch-size must be positive")

    if args.list:
        print("\n".join(sorted({obj for obj, _off, _size in iter_live_record_places()})))
        return 0
    if args.packs is None:
        parser.error("--packs names the folder with the records' packs (--list names them)")
    if args.output.exists() and not args.dry_run:
        sys.exit(f"{args.output} exists; write each pass into a new folder")

    hosted = hosted_page_ids(args.corpus_pages)
    print(f"hosted corpus pages {len(hosted)}", flush=True)
    reader = PackReader(args.packs)
    reasons: Counter[str] = Counter()
    keys: set[str] = set()
    written_ids: set[str] = set()
    rewritten = 0
    live = 0
    batch: Batch | None = None
    batches: list[dict[str, object]] = []
    number = 0
    try:
        for obj, offset, size in iter_live_record_places():
            live += 1
            if live % 100000 == 0:
                print(f"scanned {live} live records, rewritten {rewritten}", flush=True)
            if args.limit and rewritten >= args.limit:
                break
            try:
                raw = reader.read(obj, offset, size)
            except FileNotFoundError:
                sys.exit(f"record pack {obj} is missing under {args.packs}; fetch it first (--list names the packs)")
            try:
                record = json.loads(raw)
            except ValueError:
                reasons["bad_record_json"] += 1
                continue
            new, detail = strip_record(record, hosted)
            if new is None:
                reasons[detail] += 1
                continue
            glyph = record["id"]
            if glyph in written_ids:
                reasons["duplicate"] += 1
                continue
            written_ids.add(glyph)
            keys.add(detail)
            rewritten += 1
            if args.dry_run:
                continue
            if batch is None or batch.count >= args.batch_size:
                if batch is not None:
                    rows = batch.finish()
                    batches.append({"name": batch.dir.name, "records": rows})
                number += 1
                batch = Batch(args.output, number)
            batch.add(glyph, (obj, offset, size), new)
    finally:
        reader.close()
    if batch is not None:
        rows = batch.finish()
        batches.append({"name": batch.dir.name, "records": rows})

    summary = {
        "live_records": live,
        "rewritten": rewritten,
        "batches": batches,
        "dropped_context_keys": len(keys),
        "skipped": dict(reasons.most_common()),
        "dry_run": args.dry_run,
    }
    if rewritten and not args.dry_run:
        args.output.mkdir(parents=True, exist_ok=True)
        (args.output / "context-keys.txt").write_text("".join(key + "\n" for key in sorted(keys)))
        (args.output / "manifest.json").write_text(json.dumps(summary, indent=1) + "\n")
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
