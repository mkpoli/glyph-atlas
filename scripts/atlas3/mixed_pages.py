"""Index existing corpus cuts on scans that also carry collected cuts.

    python scripts/atlas3/mixed_pages.py --book guangyun-photographs:1 --list
    python scripts/atlas3/mixed_pages.py --book guangyun-photographs:1 --packs <pack-directory> --output <folder>

Each v3/mixed-pages/<book>.json.gz projects the published record packs onto
physical page keys. Keep the original crop IDs. Labels, reviews and redraws
come from the live rows. Rebuild after changing the book's corpus records.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import re
import sqlite3
from collections import defaultdict
from pathlib import Path
from tempfile import NamedTemporaryFile

OUT = Path(os.environ.get("ATLAS3_DIR", Path(__file__).resolve().parents[2] / "work/atlas-v3")) / "out"


def locations(out: Path, book: str):
    if not book or book in {".", ".."} or "/" in book or "\\" in book:
        raise ValueError("Invalid book key")
    db = sqlite3.connect((out / "atlas.sqlite").resolve().as_uri() + "?mode=ro", uri=True)
    try:
        doc = db.execute("SELECT id FROM books WHERE key=?", (book,)).fetchone()
        if not doc:
            raise ValueError(f"Unknown book {book}")
        pages = {
            key: (pid, rev)
            for key, pid, rev in db.execute(
                "SELECT key,id,rev FROM pages WHERE book=? AND key NOT LIKE 'corpus:%'", doc
            )
        }
        if not pages:
            raise ValueError(f"No physical pages for {book}")
        packs = defaultdict(list)
        live = dict(db.execute("SELECT id,cut FROM crops WHERE book=? AND kind<2 AND kind=1", doc))
        for pid, rev in db.execute("SELECT id,rev FROM pages WHERE book=? AND key LIKE 'corpus:%'", doc):
            bundle = json.loads(gzip.decompress((out / "pages" / f"{pid}-{rev}.json.gz").read_bytes()))
            if (bundle["book"], bundle["rev"]) != (doc[0], rev):
                raise ValueError(f"Wrong bundle for page {pid}")
            for entry in bundle["crops"]:
                cid = (pid << 24) + entry["slot"]
                if cid not in live or entry.get("retired"):
                    continue
                name, offset, size = entry["record_place"]
                if not re.fullmatch(r"packs/[a-f0-9]{64}\.bin", name):
                    raise ValueError(f"Invalid record pack for {cid}")
                packs[Path(name).name].append((offset, size, entry["id"], cid, live.pop(cid), rev))
        if live:
            raise ValueError(f"{len(live)} live corpus cuts without records in {book}")
        return pages, packs
    finally:
        db.close()


def build(out: Path, book: str, packs: Path, output: Path) -> tuple[int, int]:
    pages, records = locations(out, book)
    scans = defaultdict(list)
    dimensions = {}
    for name, entries in sorted(records.items()):
        with (packs / name).open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != Path(name).stem:
                raise ValueError(f"Wrong digest for {name}")
            for offset, size, uid, cid, cut, rev in sorted(entries):
                if offset < 0 or size <= 0 or offset + size > os.fstat(stream.fileno()).st_size:
                    raise ValueError(f"Invalid record extent for crop {cid}")
                stream.seek(offset)
                record = json.loads(stream.read(size))
                source = record["source"]
                if record["id"] != uid or source["document_id"] != book:
                    raise ValueError(f"Record does not match crop {cid}")
                key = source["page_id"]
                if key not in pages:
                    raise ValueError(f"Missing physical page {key} for crop {cid}")
                if key not in dimensions:
                    pid, version = pages[key]
                    scan = json.loads(
                        gzip.decompress((out / "pages" / f"{pid}-{version}.json.gz").read_bytes())
                    )["page"]
                    if scan["id"] != key or scan["document"] != book:
                        raise ValueError(f"Wrong scan for {key}")
                    dimensions[key] = scan["width"], scan["height"]
                width, height = dimensions[key]
                x, y, w, h = (record["box"][k] for k in "xywh")
                if not (0 <= x < x + w <= width and 0 <= y < y + h <= height):
                    raise ValueError(f"Crop {cid} outside {key}")
                item = {
                    "place": ["packs/" + name, offset, size],
                    "id": cid,
                    "cut": cut,
                    "rev": rev,
                    "line_id": source.get("line_id"),
                    "box": record["box"],
                }
                for field in ("role", "tone", "source_damage"):
                    if record.get(field):
                        item[field] = record[field]
                if record.get("proxyable") and re.fullmatch(
                    r"/atlas/media/[a-f0-9]{64}\.webp", record.get("image") or ""
                ):
                    item.update(image=record["image"], image_size=record.get("image_size"))
                scans[key].append(item)
    for items in scans.values():
        items.sort(key=lambda item: (item["line_id"] or "", item["id"]))
    dest = output / "v3/mixed-pages" / f"{book}.json.gz"
    dest.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps({"document": book, "pages": scans}, ensure_ascii=False, separators=(",", ":"))
    with NamedTemporaryFile(dir=dest.parent, delete_on_close=False) as tmp:
        tmp.write(gzip.compress(body.encode(), mtime=0))
        tmp.close()
        os.replace(tmp.name, dest)
    return len(scans), sum(map(len, scans.values()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--book", action="append", required=True)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--packs", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.list:
        for pack in sorted({name for key in args.book for name in locations(OUT, key)[1]}):
            print(pack)
    elif args.packs and args.output:
        for key in args.book:
            count, units = build(OUT, key, args.packs, args.output)
            print(f"{key} · {units} cuts on {count} scans")
    else:
        parser.error("supply --list or both --packs and --output")
