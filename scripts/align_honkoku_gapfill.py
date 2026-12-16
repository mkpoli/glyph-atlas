"""Align and label `hl:`/`hk:` gapfill crops using human-proofread Honkoku transcriptions.

Reads page transcriptions from `work/honkoku-collection/books/<doc>/page_texts.parquet`,
scores unlabelled or OCR-polluted unreviewed `hl-gap:` crops with the local ONNX classifier
(`CUDAExecutionProvider` when available), and runs two-level visual-anchored DP alignment
against the Honkoku text using existing `ex:` crops as anchors.

Usage:
    # Reconcile OCR-polluted hl-gap crops (fixes OCR misreads like 器 -> 囂) and emit relabels JSON:
    uv run python scripts/align_honkoku_gapfill.py work/honkoku-reconcile.json --reconcile-ocr

    # Align a single book (e.g. 東参名勝案内):
    uv run python scripts/align_honkoku_gapfill.py work/honkoku-tosan.json \
        --book hl:0B334CE8C1E66994B5442D53CCA993C0 --reconcile-ocr

    # Build a publishable atlas3 catalogue from the relabels JSON:
    uv run python scripts/atlas3/relabel.py work/honkoku-reconcile.json work/honkoku-reconcile.sqlite
    uv run python scripts/atlas3/publish.py work/honkoku-reconcile.sqlite --dry-run
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import sqlite3
import sys
import time
from pathlib import Path
from typing import Any

from PIL import Image

from glyph_atlas import honkoku_align
from glyph_atlas.classify import Classifier

ATLAS3_DIR = Path(__file__).resolve().parent / "atlas3"


def _find_cached_image(image_root: Path, sha: str) -> Path | None:
    if not sha:
        return None
    matches = glob.glob(str(image_root / sha[:2] / f"{sha}.*"))
    return Path(matches[0]) if matches else None


def _is_gap_id(uid: str) -> bool:
    return uid.startswith(("hl-gap:", "gap:hk:"))


def select_target_books(
    atlas: sqlite3.Connection,
    mirror: sqlite3.Connection,
    *,
    books: list[str] | None = None,
    reconcile_ocr: bool = False,
) -> list[tuple[int, str, str]]:
    """Return `(book_id, book_key, title)` rows to align."""
    if books:
        marks = ",".join("?" * len(books))
        return atlas.execute(
            f"SELECT id, key, title FROM books WHERE key IN ({marks}) ORDER BY id",
            books,
        ).fetchall()

    if reconcile_ocr:
        # Select all hl:/hk: books that have unreviewed kind=8 (batch-relabel/OCR) events on hl-gap: crops.
        gap_ids = {
            r[0]
            for r in mirror.execute(
                "SELECT id FROM ids WHERE text LIKE 'hl-gap:%' OR text LIKE 'gap:hk:%'"
            ).fetchall()
        }
        book_ids: set[int] = set()
        for cid, bid in atlas.execute(
            """
            SELECT DISTINCT c.id, c.book
            FROM crops c
            JOIN events e ON e.crop = c.id AND e.kind = 8
            WHERE c.state = 0
              AND NOT EXISTS (SELECT 1 FROM events e2 WHERE e2.crop = c.id AND e2.actor > 0)
            """
        ).fetchall():
            if cid in gap_ids:
                book_ids.add(bid)
        if not book_ids:
            return []
        marks = ",".join("?" * len(book_ids))
        return atlas.execute(
            f"SELECT id, key, title FROM books WHERE id IN ({marks}) ORDER BY id",
            sorted(book_ids),
        ).fetchall()

    return atlas.execute(
        """
        SELECT DISTINCT b.id, b.key, b.title
        FROM books b
        JOIN crops c ON c.book = b.id
        WHERE (b.key LIKE 'hl:%' OR b.key LIKE 'hk:%')
          AND (c.char IS NULL OR c.char = 0)
          AND c.state = 0
        ORDER BY b.id
        """
    ).fetchall()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path, help="Output relabels JSON path for scripts/atlas3/relabel.py")
    parser.add_argument("--atlas-db", type=Path, default=Path("work/atlas-v3/out/atlas.sqlite"))
    parser.add_argument("--mirror-db", type=Path, default=Path("work/atlas-v3/out/mirror.sqlite"))
    parser.add_argument("--pages-dir", type=Path, default=Path("work/atlas-v3/out/pages"))
    parser.add_argument("--honkoku-root", type=Path, default=honkoku_align.DEFAULT_HONKOKU_ROOT)
    parser.add_argument("--classifier", type=Path, default=Path("models/classifier/artifacts/classifier.onnx"))
    parser.add_argument("--image-root", type=Path, default=Path("cache/images"))
    parser.add_argument("--book", action="append", dest="books", default=None, help="Specific hl:/hk: book key(s)")
    parser.add_argument("--page", action="append", dest="pages", default=None, help="Specific page key(s) to align")
    parser.add_argument(
        "--reconcile-ocr",
        action="store_true",
        help="Also re-align unreviewed OCR-labeled (kind=8) hl-gap: crops against Honkoku text",
    )
    parser.add_argument(
        "--no-preserve-variants",
        action="store_true",
        help="Overwrite variant-equivalent OCR labels (e.g. 樓 -> 楼) with Honkoku form",
    )
    parser.add_argument("--limit-pages", type=int, default=0)
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args(argv)

    if str(ATLAS3_DIR) not in sys.path:
        sys.path.insert(0, str(ATLAS3_DIR))
    from build import PAGE
    from relabel import CATEGORIES, script_of, styled

    t0 = time.monotonic()
    atlas = sqlite3.connect(f"file:{args.atlas_db}?mode=ro", uri=True)
    mirror = sqlite3.connect(f"file:{args.mirror_db}?mode=ro", uri=True)

    graphemes = {
        r[0]: r[1]
        for r in atlas.execute(
            "SELECT g.text, h.text FROM graphemes g JOIN graphemes h ON h.id=coalesce(g.head, g.id)"
        ).fetchall()
    }
    known_graphemes = set(graphemes)

    target_books = select_target_books(atlas, mirror, books=args.books, reconcile_ocr=args.reconcile_ocr)
    if not target_books:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text("[]\n", encoding="utf-8")
        print("No matching Honkoku books found.")
        return 0

    clf = Classifier(args.classifier)
    cls_index = {c: i for i, c in enumerate(clf.classes)}
    other_idx = cls_index.get("other", -1)
    print(f"Classifier providers: {clf.providers()}", flush=True)

    relabels: list[dict[str, Any]] = []
    stats: dict[str, Any] = {
        "books": len(target_books),
        "pages_scanned": 0,
        "pages_aligned": 0,
        "pages_no_text": 0,
        "pages_no_image": 0,
        "unlabeled_aligned": 0,
        "ocr_fixed": 0,
        "skipped_unknown_grapheme": 0,
        "examples": [],
    }
    pages_seen = 0

    page_filter = set(args.pages) if args.pages else None
    for bid, bkey, btitle in target_books:
        pages = atlas.execute("SELECT id, key, rev FROM pages WHERE book=? ORDER BY id", (bid,)).fetchall()
        for pid, pkey, prev in pages:
            if page_filter and pkey not in page_filter:
                continue
            if args.limit_pages and pages_seen >= args.limit_pages:
                break
            pfile = args.pages_dir / f"{pid}-{prev}.json.gz"
            if not pfile.exists():
                continue
            raw_text = honkoku_align.honkoku_page_text(pkey, collection_root=args.honkoku_root)
            if not raw_text:
                stats["pages_no_text"] += 1
                continue
            honkoku_lines = honkoku_align.extract_honkoku_lines(raw_text)
            if not honkoku_lines:
                stats["pages_no_text"] += 1
                continue

            bundle = json.loads(gzip.decompress(pfile.read_bytes()))
            by_slot = {e["slot"]: e for e in bundle.get("crops") or []}

            crops_db = atlas.execute(
                """
                SELECT c.id, g.text, c.state
                FROM crops c
                LEFT JOIN graphemes g ON g.id = c.char
                WHERE c.id >= ? AND c.id < ? AND c.kind = 0
                ORDER BY c.id
                """,
                (pid * PAGE, (pid + 1) * PAGE),
            ).fetchall()

            ocr_page_cids: set[int] = set()
            if args.reconcile_ocr:
                ocr_page_cids = {
                    r[0]
                    for r in atlas.execute(
                        """
                        SELECT DISTINCT e.crop
                        FROM events e
                        WHERE e.crop >= ? AND e.crop < ? AND e.kind = 8
                          AND NOT EXISTS (
                              SELECT 1 FROM events e2 WHERE e2.crop = e.crop AND e2.actor > 0
                          )
                        """,
                        (pid * PAGE, (pid + 1) * PAGE),
                    ).fetchall()
                }

            live_entries: list[dict[str, Any]] = []
            anchor_ids: set[str] = set()
            target_entries: list[dict[str, Any]] = []

            for cid, char_text, state in crops_db:
                entry = by_slot.get(cid % PAGE)
                if not entry or entry.get("retired") or entry.get("withdrawn") or not entry.get("box"):
                    continue
                merged = {**entry, "label": char_text or ""}
                live_entries.append(merged)
                uid = entry["id"]
                is_gap = _is_gap_id(uid)
                is_pending = state == 0 and not styled(atlas, cid)
                if not is_gap and char_text:
                    anchor_ids.add(uid)
                elif is_gap and is_pending and (not char_text or (args.reconcile_ocr and cid in ocr_page_cids)):
                    target_entries.append(merged)

            if not target_entries:
                continue

            sha = next((e.get("image_sha256") for e in live_entries if e.get("image_sha256")), "")
            img_path = _find_cached_image(args.image_root, sha)
            if img_path is None:
                stats["pages_no_image"] += 1
                continue

            pages_seen += 1
            stats["pages_scanned"] += 1
            probs_by_id: dict[str, Any] = {}
            with Image.open(img_path) as img:
                batch_size = 64
                for start in range(0, len(target_entries), batch_size):
                    chunk = target_entries[start : start + batch_size]
                    imgs = [
                        img.crop(
                            (
                                e["box"]["x"],
                                e["box"]["y"],
                                e["box"]["x"] + e["box"]["w"],
                                e["box"]["y"] + e["box"]["h"],
                            )
                        )
                        for e in chunk
                    ]
                    for e, p in zip(chunk, clf.probabilities_many(imgs)):
                        probs_by_id[e["id"]] = p
            target_ids = {e["id"] for e in target_entries}

            aligned = honkoku_align.align_honkoku_page(
                live_entries,
                honkoku_lines,
                probs_by_id,
                cls_index,
                other_idx,
                anchor_ids=anchor_ids,
                target_ids=target_ids,
                family_head=graphemes,
                preserve_variants=not args.no_preserve_variants,
            )
            if aligned:
                stats["pages_aligned"] += 1
            for crop, ch, sc in aligned:
                if ch not in known_graphemes or script_of(ch) not in CATEGORIES:
                    stats["skipped_unknown_grapheme"] += 1
                    continue
                cur = crop.get("label") or None
                relabels.append({"id": crop["id"], "label": cur, "other": ch})
                if cur is None:
                    stats["unlabeled_aligned"] += 1
                else:
                    stats["ocr_fixed"] += 1
                    if len(stats["examples"]) < 30:
                        stats["examples"].append(
                            {
                                "id": crop["id"],
                                "book": btitle,
                                "page": pkey,
                                "from": cur,
                                "to": ch,
                                "score": round(sc, 4),
                            }
                        )
        if args.limit_pages and pages_seen >= args.limit_pages:
            break

    atlas.close()
    mirror.close()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(relabels, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stats["relabels_total"] = len(relabels)
    stats["elapsed_s"] = round(time.monotonic() - t0, 2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in stats.items() if k != "examples"}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
