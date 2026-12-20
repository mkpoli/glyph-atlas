"""Build a pages-only atlas3 catalogue restoring live crop IDs dropped from `page["crops"]`.

Earlier incremental publishes (such as gapfill batches) replaced `page["crops"]` instead of
merging with the page's previously published live crops, hiding those earlier crops from
`/atlas/pages/:key` even though they remain live in `crops` and the page bundle.

Usage:
    python scripts/atlas3/repair_page_crops.py work/repair-page-crops.sqlite
    python scripts/atlas3/publish.py work/repair-page-crops.sqlite --dry-run
"""

from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
from pathlib import Path

from build import OUT, PAGE


def missing_live_ids(bundle: dict, live_slots: set[int]) -> list[str]:
    page = bundle.get("page")
    if not isinstance(page, dict) or not isinstance(page.get("crops"), list):
        return []
    listed = set(page["crops"])
    return [
        entry["id"]
        for entry in bundle.get("crops") or ()
        if entry.get("slot") in live_slots
        and not entry.get("retired")
        and not entry.get("withdrawn")
        and entry.get("id") not in listed
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path, help="Output pages-only atlas3 catalogue SQLite path")
    parser.add_argument("--atlas-db", type=Path, default=OUT / "atlas.sqlite")
    parser.add_argument("--pages-dir", type=Path, default=OUT / "pages")
    parser.add_argument("--prefix", default="", help="Optional page key prefix filter (e.g. hl:, ws:)")
    args = parser.parse_args(argv)

    atlas = sqlite3.connect(f"file:{args.atlas_db}?mode=ro", uri=True)
    if args.prefix:
        rows = atlas.execute(
            "SELECT p.id, p.key, b.key, p.rev FROM pages p JOIN books b ON b.id = p.book WHERE p.key LIKE ? ORDER BY p.id",
            (f"{args.prefix}%",),
        ).fetchall()
    else:
        rows = atlas.execute(
            "SELECT p.id, p.key, b.key, p.rev FROM pages p JOIN books b ON b.id = p.book ORDER BY p.id"
        ).fetchall()

    page_rows: list[tuple[str, str, str]] = []
    restored_crops = 0
    for pid, pkey, doc_key, rev in rows:
        bundle_path = args.pages_dir / f"{pid}-{rev}.json.gz"
        if not bundle_path.exists():
            continue
        bundle = json.loads(gzip.decompress(bundle_path.read_bytes()))
        page = bundle.get("page")
        if not isinstance(page, dict) or not isinstance(page.get("crops"), list):
            continue
        live_slots = {
            cid % PAGE
            for (cid,) in atlas.execute(
                "SELECT id FROM crops WHERE id >= ? AND id < ? AND kind = 0",
                (pid * PAGE, (pid + 1) * PAGE),
            ).fetchall()
        }
        missing = missing_live_ids(bundle, live_slots)
        if not missing:
            continue
        restored_crops += len(missing)
        # Put non-gapfill original crops first, then existing listed crops, deduplicated.
        orig_missing = [cid for cid in missing if not cid.startswith(("gap:", "hl-gap:"))]
        other_missing = [cid for cid in missing if cid.startswith(("gap:", "hl-gap:"))]
        combined = [*orig_missing, *page["crops"], *other_missing]
        seen: set[str] = set()
        deduped = [cid for cid in combined if not (cid in seen or seen.add(cid))]
        clean_page = {k: v for k, v in page.items() if k not in ("previous", "next")}
        clean_page["crops"] = deduped
        page_rows.append((pkey, doc_key, json.dumps(clean_page, ensure_ascii=False, separators=(",", ":"))))

    args.output.parent.mkdir(parents=True, exist_ok=True)
    if args.output.exists():
        args.output.unlink()
    db = sqlite3.connect(args.output)
    db.execute("CREATE TABLE units(id,origin,character,family,visual_group,production,category,state,revision,quiz,document,style,data)")
    db.execute("CREATE TABLE unit_ngrams(size,graphemes,text,hand_order,first,second,third,document,vertical)")
    db.execute("CREATE TABLE pages(id TEXT PRIMARY KEY, document TEXT NOT NULL, data TEXT NOT NULL)")
    db.executemany("INSERT INTO pages VALUES(?,?,?)", page_rows)
    db.commit()
    db.close()
    print(json.dumps({"pages_repaired": len(page_rows), "restored_crops": restored_crops}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
