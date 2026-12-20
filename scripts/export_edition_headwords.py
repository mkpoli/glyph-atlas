#!/usr/bin/env python3
"""Export per-edition ordered headword lists and SHA-256 manifest from atlas.sqlite.

Each classical dictionary edition is written to `<out>/<edition>.tsv` in reading
order (`volume`, `page_seq`, `slot`) with columns:
  char      UTF-8 grapheme text (encoded scalar or IDS sequence; empty if unlabelled)
  locator   `<volume>:<page_seq>:<slot>` within the edition
  tier      `reviewed` (state=checked), `flagged` (state=flagged), or `machine`
  crop_id   Crockford base-32 public crop ID (links to `/crop/<crop_id>`)

No crop images are exported; per-edition holder terms stay with the hosted media.
`<out>/manifest.json` records each TSV's SHA-256 digest, counts, and edition metadata.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sqlite3
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
DEFAULT_DB = REPO / "work/atlas-v3/out/atlas.sqlite"
DEFAULT_SOURCES = REPO / "data/sources"
DEFAULT_OUT = REPO / "out/edition-headwords"

CROCKFORD = "0123456789abcdefghjkmnpqrstvwxyz"

sys.path.insert(0, str(Path(__file__).resolve().parent))
from edition_stemma import DICTIONARY_EDITIONS, EDITION_LABELS, public_id


def parse_vol_key(book_key: str) -> tuple[int, str]:
    tail = book_key.split(":", 1)[1] if ":" in book_key else ""
    m = re.search(r"\d+", tail)
    return (int(m.group(0)) if m else 999999, tail)


def parse_page_seq(page_key: str) -> int:
    tail = page_key.rsplit(":", 1)[-1]
    return int(tail) if tail.isdigit() else 0


def is_encoded_scalar(text: str) -> bool:
    """True when `text` is a single assigned Unicode character (not IDS/PUA/empty)."""
    if len(text) != 1:
        return False
    cp = ord(text)
    if 0xE000 <= cp <= 0xF8FF or 0xF0000 <= cp <= 0x10FFFF:
        return False
    if 0x2FF0 <= cp <= 0x2FFF:
        return False
    return True


def state_to_tier(state: int, checked_code: int = 1, flagged_code: int = 2) -> str:
    if state == checked_code:
        return "reviewed"
    if state == flagged_code:
        return "flagged"
    return "machine"


def load_source_metadata(sources_dir: Path) -> dict[str, dict]:
    meta: dict[str, dict] = {}
    if not sources_dir.exists():
        return meta
    for p in sorted(sources_dir.glob("*.yaml")):
        with open(p, encoding="utf-8") as f:
            d = yaml.safe_load(f) or {}
        copies = d.get("copies")
        if isinstance(copies, list):
            stem = d.get("corpus") or d.get("id") or p.stem
            prefixes = {stem, p.stem}
            if p.stem == "guangyun-zecuntang":
                prefixes.add("guangyun")
            if p.stem in ("daguangyi-yupian", "xinxiu-yupian"):
                prefixes.add("yupian")
            if p.stem == "longkan-shoujing":
                prefixes.add("longkan")
            for c in copies:
                if not isinstance(c, dict) or not c.get("id"):
                    continue
                info = {
                    "printing": c.get("printing") or "",
                    "holder": c.get("holder") or c.get("of") or "",
                    "licence": c.get("licence") or d.get("licence") or "",
                }
                for pref in prefixes:
                    meta[f"{pref}-{c['id']}"] = info
                if p.stem == "dainam-quac-am-tu-vi":
                    meta["dainam-quac-am-tu-vi"] = info
        else:
            sid = d.get("id") or p.stem
            meta[sid] = {
                "printing": d.get("printing") or d.get("name") or "",
                "holder": d.get("holder") or d.get("publisher") or "",
                "licence": d.get("licence") or "",
            }
    return meta


def export_editions(
    db_path: Path,
    out_dir: Path,
    sources_dir: Path = DEFAULT_SOURCES,
    min_crops: int = 1,
) -> dict:
    """Export per-edition ordered headword TSVs and return the manifest dict."""
    out_dir.mkdir(parents=True, exist_ok=True)
    source_meta = load_source_metadata(sources_dir)

    db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        # Read state codes if codes table is present
        checked_code, flagged_code = 1, 2
        try:
            code_map = dict(
                db.execute("SELECT key, code FROM codes WHERE field='state'").fetchall()
            )
            checked_code = code_map.get("checked", 1)
            flagged_code = code_map.get("flagged", 2)
        except sqlite3.OperationalError:
            pass

        book_rows = db.execute("SELECT id, key, title FROM books").fetchall()
        edition_books: dict[str, list[tuple[int, str, str]]] = defaultdict(list)
        for bid, bkey, btitle in book_rows:
            prefix = bkey.split(":", 1)[0]
            if prefix in DICTIONARY_EDITIONS:
                edition_books[prefix].append((bid, bkey, btitle or ""))

        manifest_editions = []
        for prefix in sorted(edition_books.keys()):
            books = sorted(edition_books[prefix], key=lambda r: parse_vol_key(r[1]))
            bid_to_vol = {bid: parse_vol_key(bkey)[1] for bid, bkey, _ in books}
            bids = [b[0] for b in books]
            b_ph = ",".join("?" * len(bids))

            page_rows = db.execute(
                f"SELECT id, book, key FROM pages WHERE book IN ({b_ph})", bids
            ).fetchall()
            pid_meta = {
                pid: (
                    parse_vol_key(f"{prefix}:{bid_to_vol[bid]}")[0],
                    parse_page_seq(pkey),
                    pid,
                    bid_to_vol[bid],
                )
                for pid, bid, pkey in page_rows
            }

            crop_rows = db.execute(
                f"""
                SELECT c.id, c.book, c.state, g.text
                FROM crops c
                LEFT JOIN graphemes g ON g.id = c.char
                WHERE c.book IN ({b_ph}) AND c.kind < 2
                """,
                bids,
            ).fetchall()

            if len(crop_rows) < min_crops:
                continue

            # Order by (volume_num, page_seq, page_id, slot)
            ordered = []
            for cid, bid, state, text in crop_rows:
                pid = cid >> 24
                slot = cid & 0xFFFFFF
                vnum, pseq, _, vstr = pid_meta.get(
                    pid, (parse_vol_key(f"{prefix}:{bid_to_vol[bid]}")[0], 0, pid, bid_to_vol[bid])
                )
                ordered.append(((vnum, pseq, pid, slot), cid, vstr, pseq, slot, state, text or ""))
            ordered.sort(key=lambda x: x[0])

            encoded_set: set[str] = set()
            unencoded_set: set[str] = set()
            reviewed_n = 0
            flagged_n = 0
            unlabelled_n = 0

            lines = ["char\tlocator\ttier\tcrop_id\n"]
            for _, cid, vstr, pseq, slot, state, text in ordered:
                tier = state_to_tier(state, checked_code, flagged_code)
                if tier == "reviewed":
                    reviewed_n += 1
                elif tier == "flagged":
                    flagged_n += 1
                if not text:
                    unlabelled_n += 1
                elif is_encoded_scalar(text):
                    encoded_set.add(text)
                else:
                    unencoded_set.add(text)
                locator = f"{vstr}:{pseq}:{slot}"
                lines.append(f"{text}\t{locator}\t{tier}\t{public_id(cid)}\n")

            tsv_bytes = "".join(lines).encode("utf-8")
            tsv_name = f"{prefix}.tsv"
            (out_dir / tsv_name).write_bytes(tsv_bytes)
            sha256 = hashlib.sha256(tsv_bytes).hexdigest()

            work_id, work_title, family = DICTIONARY_EDITIONS[prefix]
            m = source_meta.get(prefix, {})
            manifest_editions.append({
                "id": prefix,
                "work_id": work_id,
                "work_title": work_title,
                "family": family,
                "label": EDITION_LABELS.get(prefix, m.get("printing") or prefix),
                "holder": m.get("holder", ""),
                "licence": m.get("licence", ""),
                "file": tsv_name,
                "sha256": sha256,
                "bytes": len(tsv_bytes),
                "volumes": len(books),
                "pages": len(page_rows),
                "total_crops": len(ordered),
                "unique_encoded": len(encoded_set),
                "unique_unencoded": len(unencoded_set),
                "unlabelled_crops": unlabelled_n,
                "reviewed_crops": reviewed_n,
                "flagged_crops": flagged_n,
            })

        manifest = {
            "schema": "glyph-atlas-edition-headwords/1",
            "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "editions_count": len(manifest_editions),
            "editions": manifest_editions,
        }
        (out_dir / "manifest.json").write_text(
            json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        return manifest
    finally:
        db.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to atlas.sqlite")
    ap.add_argument("--sources", type=Path, default=DEFAULT_SOURCES, help="Path to data/sources/")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output directory")
    ap.add_argument("--min-crops", type=int, default=100, help="Minimum crops per edition")
    args = ap.parse_args()

    manifest = export_editions(args.db, args.out, args.sources, min_crops=args.min_crops)
    total_crops = sum(e["total_crops"] for e in manifest["editions"])
    print(
        f"Exported {manifest['editions_count']} editions ({total_crops:,} crops) to {args.out}"
    )


if __name__ == "__main__":
    main()
