#!/usr/bin/env python3
"""Build per-edition headword streams for /stemma's multi-book collation tab.

Writes one compact JSON file per edition of every multi-edition work under `--out-dir`
(default `out/stemma/editions/<edition>.json`), uploaded to R2 `stemma/editions/<edition>.json`
and served at `/atlas/stemma/editions/<edition>.json`.

    uv run python scripts/build_collation_editions.py --source local
    python3 scripts/build_collation_editions.py --source cloud --out-dir out/stemma/editions
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import build_edition_stemma as bes
import edition_stemma as es

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO / "work/atlas-v3/out/atlas.sqlite"
DEFAULT_SOURCES = REPO / "data/sources"
DEFAULT_OUT_DIR = REPO / "out/stemma/editions"


def format_loc(volume: str, page_key: str) -> str:
    seq = es.page_seq(page_key)
    pnum = seq[0] if isinstance(seq, tuple) else seq
    page_part = f"圖{pnum}" if isinstance(pnum, int) and pnum > 0 else ""
    if volume and volume != "1":
        vol_part = volume if any(c in volume for c in "卷冊部上下中") else f"卷{volume}"
        return f"{vol_part} {page_part}".strip()
    return page_part


def build_editions(reader: bes.Reader, sources_dir: Path, out_dir: Path, log=print) -> list[Path]:
    books = reader.query("SELECT id, key FROM books")
    registry = es.edition_registry(sources_dir, {es.book_base(r["key"]) for r in books})
    ed_books: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for r in books:
        base = es.book_base(r["key"])
        if base in registry:
            ed_books[base].append((int(r["id"]), str(r["key"])))

    # Keep only works that have at least two editions with books in the atlas.
    by_work: dict[str, list[str]] = defaultdict(list)
    for ed in ed_books:
        by_work[registry[ed].work_id].append(ed)
    multi_eds = sorted(ed for eds in by_work.values() if len(eds) >= 2 for ed in eds)
    volumes = [bid for ed in multi_eds for bid, _ in ed_books[ed]]
    log(f"{len(multi_eds)} editions across {sum(len(eds) >= 2 for eds in by_work.values())} multi-edition works ({len(volumes)} volumes)")

    crops: dict[int, list[tuple[int, int]]] = defaultdict(list)
    for k in range(0, len(volumes), bes.VOLUMES_PER_QUERY):
        group = volumes[k:k + bes.VOLUMES_PER_QUERY]
        for r in reader.query(
            "SELECT id, book, char FROM crops WHERE book IN (SELECT value FROM json_each(?)) AND kind < 2 AND kind = 1 AND char IS NOT NULL",
            [json.dumps(group)],
        ):
            crops[int(r["book"])].append((int(r["id"]), int(r["char"])))

    page_ids = sorted({cid >> es.PAGE_SHIFT for rows in crops.values() for cid, _ in rows})
    page_key = {int(r["id"]): str(r["key"]) for r in bes.by_ids(reader, "SELECT id, key FROM pages WHERE id IN (SELECT value FROM json_each(?))", page_ids)}
    gids = sorted({g for rows in crops.values() for _, g in rows})
    graphemes = {int(r["id"]): (str(r["text"]), r["head"]) for r in bes.by_ids(reader, "SELECT id, text, head FROM graphemes WHERE id IN (SELECT value FROM json_each(?))", gids)}
    head_ids = sorted({int(h) for _, h in graphemes.values() if h is not None} - set(graphemes))
    if head_ids:
        graphemes |= {int(r["id"]): (str(r["text"]), r["head"]) for r in bes.by_ids(reader, "SELECT id, text, head FROM graphemes WHERE id IN (SELECT value FROM json_each(?))", head_ids)}

    out_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for ed in multi_eds:
        stream: list[tuple[tuple, list[str]]] = []
        for bid, key in ed_books[ed]:
            vnum, vstr = es.volume_of(key)
            for cid, g in crops.get(bid, []):
                text, h = graphemes.get(g, ("", None))
                if not text:
                    continue
                head_text = graphemes[int(h)][0] if h is not None and int(h) in graphemes else text
                pid = cid >> es.PAGE_SHIFT
                pkey = page_key.get(pid, "")
                order = (vnum, es.page_seq(pkey), pid, cid & es.SLOT_MASK)
                loc = format_loc(vstr, pkey)
                stream.append((order, [es.public_id(cid), text, "" if head_text == text else head_text, loc]))
        if not stream:
            continue
        stream.sort(key=lambda t: t[0])
        info = registry[ed]
        payload = {
            "edition": ed,
            "work": info.work_id,
            "label": info.label,
            "heads": [row for _, row in stream],
        }
        dest = out_dir / f"{ed}.json"
        dest.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        written.append(dest)
    total_bytes = sum(p.stat().st_size for p in written)
    log(f"wrote {len(written)} edition files ({total_bytes / 1e6:.2f} MB uncompressed) -> {out_dir}")
    return written


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--source", choices=("local", "cloud"), default="local")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    ap.add_argument("--sources", type=Path, default=DEFAULT_SOURCES)
    ap.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR)
    args = ap.parse_args()
    reader = bes.LocalReader(args.db) if args.source == "local" else bes.cloud_reader()
    build_editions(reader, args.sources, args.out_dir)


if __name__ == "__main__":
    main()
