"""OCR unlabeled crops on movable-type (`printed/type`) books and emit `atlas3/relabel.py` JSON.

Uses `glyph_atlas.type_ocr` (NDL OCR-Lite 2.0 line OCR + PaddleOCR PP-OCRv6 single-crop
recognition in a visual-anchored DP aligner) to read unlabeled crops such as `hl-gap:` cuts
on `printed/type` books while keeping every cut (寧濫毋缺).

Usage:
    # Single book (e.g. 豊橋志要):
    python scripts/ocr_type_books.py work/ocr-toyohashi.json \
        --book hl:B862AA9124244EB9D088F63F0069DED3 \
        --ndlocr-bin /path/to/ndlocr-lite

    # Build publishable atlas3 catalogue:
    python scripts/atlas3/relabel.py work/ocr-toyohashi.json work/ocr-toyohashi.sqlite
    python scripts/atlas3/publish.py work/ocr-toyohashi.sqlite --dry-run
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import sqlite3
import time
from pathlib import Path
from typing import Any

from PIL import Image

from glyph_atlas import honkoku_align, production, type_ocr


def _find_cached_image(image_root: Path, sha: str) -> Path | None:
    if not sha:
        return None
    matches = glob.glob(str(image_root / sha[:2] / f"{sha}.*"))
    return Path(matches[0]) if matches else None


def select_target_books(
    conn: sqlite3.Connection,
    *,
    books: list[str] | None = None,
    all_printed_type: bool = False,
) -> list[tuple[int, str, str]]:
    """Return `(book_id, book_key, title)` rows to process."""
    if books:
        marks = ",".join("?" * len(books))
        return conn.execute(
            f"SELECT id, key, title FROM books WHERE key IN ({marks}) ORDER BY id",
            books,
        ).fetchall()
    if all_printed_type:
        rows = conn.execute(
            """
            SELECT DISTINCT b.id, b.key, b.title
            FROM books b
            JOIN crops c ON c.book = b.id
            WHERE b.id IN (
                SELECT DISTINCT book FROM crops WHERE production IN (
                    SELECT id FROM productions WHERE key = 'printed/type' OR key LIKE 'printed/type/%'
                )
            )
            AND (c.char IS NULL OR c.char = 0)
            ORDER BY b.id
            """
        ).fetchall()
        by_id = {r[0]: r for r in rows}
        # Also include books classified as printed/type in production-overrides.yaml.
        all_unlabeled_books = conn.execute(
            """
            SELECT DISTINCT b.id, b.key, b.title
            FROM books b
            JOIN crops c ON c.book = b.id
            WHERE c.char IS NULL OR c.char = 0
            ORDER BY b.id
            """
        ).fetchall()
        for bid, key, title in all_unlabeled_books:
            if bid in by_id:
                continue
            refs = {"honkoku-data": key.removeprefix("hl:")} if key.startswith("hl:") else {}
            info = production.production_info({"id": key, "source_refs": refs})
            if production.within(info["production"], "printed/type"):
                by_id[bid] = (bid, key, title)
        return [by_id[bid] for bid in sorted(by_id)]
    raise SystemExit("Pass --book <key> or --all-printed-type")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path, help="Output relabels JSON path for scripts/atlas3/relabel.py")
    parser.add_argument("--atlas-db", type=Path, default=Path("work/atlas-v3/out/atlas.sqlite"))
    parser.add_argument("--pages-dir", type=Path, default=Path("work/atlas-v3/out/pages"))
    parser.add_argument("--image-root", type=Path, default=Path("cache/images"))
    parser.add_argument("--book", action="append", dest="books", default=None, help="Book key(s) to OCR")
    parser.add_argument("--all-printed-type", action="store_true", help="OCR all printed/type books with unlabeled crops")
    parser.add_argument("--ndlocr-bin", default="ndlocr-lite", help="Path to ndlocr-lite binary")
    parser.add_argument("--ndl-cache", type=Path, default=None, help="Optional cache directory for ndlocr-lite JSONs")
    parser.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    parser.add_argument("--ocr-version", default="PP-OCRv6", choices=("PP-OCRv5", "PP-OCRv6"))
    parser.add_argument("--model-type", default="medium", choices=("tiny", "small", "medium", "mobile", "server"))
    parser.add_argument("--single-fallback-threshold", type=float, default=0.80)
    parser.add_argument("--single-override-threshold", type=float, default=0.97)
    parser.add_argument(
        "--atlas-classifier",
        type=Path,
        default=None,
        help="Optional path to local Atlas ConvNeXt classifier.onnx for ensemble single-crop scoring",
    )
    parser.add_argument("--eval-blind", action="store_true", help="Also score blind accuracy against existing labeled crops")
    parser.add_argument(
        "--honkoku-root",
        type=Path,
        default=honkoku_align.DEFAULT_HONKOKU_ROOT,
        help="Honkoku collection root used to guard transcribed pages against blind OCR",
    )
    parser.add_argument(
        "--allow-transcribed",
        action="store_true",
        help="Allow blind OCR on pages that already have ground-truth Honkoku transcription text (not recommended)",
    )
    parser.add_argument("--report", type=Path, default=None, help="Optional JSON report path")
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    conn = sqlite3.connect(f"file:{args.atlas_db}?mode=ro", uri=True)
    known_graphemes = {r[0] for r in conn.execute("SELECT text FROM graphemes").fetchall()}
    target_books = select_target_books(conn, books=args.books, all_printed_type=args.all_printed_type)
    if not target_books:
        print("No matching books with unlabeled crops.")
        return 0

    # Collect pages that have at least one unlabeled crop (or all pages if --eval-blind).
    page_jobs: list[dict[str, Any]] = []
    skipped_transcribed = 0
    for bid, bkey, btitle in target_books:
        pages = conn.execute(
            "SELECT id, key, rev FROM pages WHERE book = ? ORDER BY id",
            (bid,),
        ).fetchall()
        for pid, pkey, rev in pages:
            if not args.allow_transcribed and honkoku_align.has_ground_truth_transcription(
                pkey, honkoku_root=args.honkoku_root
            ):
                skipped_transcribed += 1
                continue
            pfile = args.pages_dir / f"{pid}-{rev}.json.gz"
            if not pfile.exists():
                continue
            bundle = json.loads(gzip.decompress(pfile.read_bytes()))
            raw_crops = bundle.get("crops") or []
            crops = type_ocr.crops_from_bundle(raw_crops)
            n_unlabeled = sum(1 for c in crops if not c.label)
            if n_unlabeled == 0 and not args.eval_blind:
                continue
            sha = next((c.get("image_sha256") for c in raw_crops if c.get("image_sha256")), None)
            img_path = _find_cached_image(args.image_root, sha or "")
            if img_path is None:
                continue
            page_jobs.append(
                {
                    "book_key": bkey,
                    "book_title": btitle,
                    "page_key": pkey,
                    "img_path": img_path,
                    "crops": crops,
                    "n_unlabeled": n_unlabeled,
                }
            )
    conn.close()

    if skipped_transcribed:
        print(
            f"Skipped {skipped_transcribed} page(s) with existing Honkoku transcriptions "
            "(use scripts/align_honkoku_gapfill.py instead of blind OCR)."
        )
    if not page_jobs:
        print("No cached pages with unlabeled crops found.")
        return 0

    lines_by_img = type_ocr.run_ndlocr_lite_batch(
        [j["img_path"] for j in page_jobs],
        ndlocr_bin=args.ndlocr_bin,
        cache_dir=args.ndl_cache,
    )
    rapid_rec = type_ocr.RapidCropRecognizer(
        use_cuda=(args.device == "cuda"),
        ocr_version=args.ocr_version,
        model_type=args.model_type,
    )
    recognizers: list[Any] = [rapid_rec]
    if args.atlas_classifier and args.atlas_classifier.exists():
        recognizers.append(type_ocr.AtlasCropClassifier(args.atlas_classifier))
    recognizer = type_ocr.EnsembleCropRecognizer(recognizers) if len(recognizers) > 1 else rapid_rec

    relabels: list[dict[str, Any]] = []
    stats = {
        "books": len(target_books),
        "pages": len(page_jobs),
        "unlabeled_total": 0,
        "labeled_new": 0,
        "skipped_unknown_grapheme": 0,
        "by_source": {"line": 0, "line+single": 0, "single": 0},
        "blind_gt_exact": 0,
        "blind_gt_total": 0,
    }

    for job in page_jobs:
        img_path: Path = job["img_path"]
        crops: list[type_ocr.CropItem] = job["crops"]
        lines = lines_by_img.get(img_path, [])
        with Image.open(img_path) as im:
            single_preds = recognizer.recognize_crops(im, crops)

        if args.eval_blind:
            blind = type_ocr.align_page_crops(
                crops,
                lines,
                single_preds,
                use_existing_anchors=False,
                single_fallback_threshold=args.single_fallback_threshold,
                single_override_threshold=args.single_override_threshold,
            )
            for c in crops:
                if c.label and c.id in blind:
                    stats["blind_gt_total"] += 1
                    if blind[c.id].grapheme == c.label:
                        stats["blind_gt_exact"] += 1

        if job["n_unlabeled"] == 0:
            continue

        preds = type_ocr.align_page_crops(
            crops,
            lines,
            single_preds,
            use_existing_anchors=True,
            single_fallback_threshold=args.single_fallback_threshold,
            single_override_threshold=args.single_override_threshold,
        )
        for c in crops:
            if c.label:
                continue
            stats["unlabeled_total"] += 1
            pred = preds.get(c.id)
            if pred is None:
                continue
            if pred.grapheme not in known_graphemes:
                stats["skipped_unknown_grapheme"] += 1
                continue
            relabels.append({"id": c.id, "label": None, "other": pred.grapheme})
            stats["labeled_new"] += 1
            stats["by_source"][pred.source] = stats["by_source"].get(pred.source, 0) + 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(relabels, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    stats["elapsed_s"] = round(time.monotonic() - t0, 2)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
