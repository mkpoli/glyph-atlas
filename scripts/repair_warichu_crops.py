"""Repair merged double-column 割註 (warichū) crops on published `printed/type` pages.

Detects pixel-only warichū blocks (`glyph_cutter.typeset.find_line_warichu_blocks`) on each page, finds any
existing pending `hl-gap:`/`gap:` crops that merged multiple warichū glyphs into one box (such as
`於保加倍` or `(和地ならんか)`), and writes:

1. `<output>/withdraw.sqlite`: withdraws only those merged pending crops (`origin='withdrawn'`).
2. `<output>/dataset/`: replacement individual warichū `Unit` records in right-then-left reading
   order, labeled via `koji` `《割書：…｜…》` + NDL OCR-Lite + single-crop ensemble.

Usage:
    python scripts/repair_warichu_crops.py work/warichu-repair \
        --book hl:B862AA9124244EB9D088F63F0069DED3 \
        --honkoku-lines work/honkoku-lines/lines \
        --ndlocr-bin /path/to/ndlocr-lite
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import sqlite3
import time
from pathlib import Path

import numpy as np
from glyph_cutter import typeset
from glyph_cutter.schema import Box as CutterBox
from glyph_cutter.schema import Line as CutterLine
from PIL import Image

from glyph_atlas import cutter_meta, production, tables, type_ocr
from glyph_atlas.review.atlas import script_of_identity
from glyph_atlas.schema import Box, Document, Licence, Line, Page, ReviewState, Rights, Script, Unit

PAGE_STRIDE = 1 << 24
PROPOSER = "typeset-warichu-repair-v1"
WITHDRAW_COLUMNS = (
    "id",
    "origin",
    "character",
    "visual_group",
    "production",
    "category",
    "state",
    "revision",
    "quiz",
    "document",
    "style",
    "data",
)


def _load_honkoku_lines_for_page(hl_path: Path, pkey: str) -> list[dict]:
    """Load `honkoku-lines` rows for `pkey` from a parquet directory or `.jsonl`/`.jsonl.gz` file."""
    if hl_path.is_dir():
        import pyarrow.parquet as pq

        rows: list[dict] = []
        for shard in sorted(hl_path.glob("*.parquet")):
            tbl = pq.read_table(shard, filters=[("page_id", "=", pkey)])
            if tbl.num_rows > 0:
                rows.extend(tbl.to_pylist())
        return rows
    if not hl_path.is_file():
        return []
    parts = pkey.removeprefix("hl:").rsplit(":", 1)
    if len(parts) != 2 or not parts[1].isdigit():
        return []
    item_id, page_idx = parts[0], int(parts[1])
    opener = gzip.open if hl_path.suffix == ".gz" else Path.open
    rows = []
    with opener(hl_path, "rt", encoding="utf-8") as f:
        for raw in f:
            if item_id not in raw:
                continue
            obj = json.loads(raw)
            if obj.get("item_id") == item_id and obj.get("image_index") == page_idx:
                rows.append(obj)
    return rows


def _find_cached_image(image_root: Path, sha: str) -> Path | None:
    if not sha:
        return None
    matches = glob.glob(str(image_root / sha[:2] / f"{sha}.*"))
    return Path(matches[0]) if matches else None


def _box_overlap_ratio(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> float:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ix1, iy1 = max(ax1, bx1), max(ay1, by1)
    ix2, iy2 = min(ax1 + aw, bx1 + bw), min(ay1 + ah, by1 + bh)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0
    return ((ix2 - ix1) * (iy2 - iy1)) / max(1.0, aw * ah)


def _next_gap_seq(pkey: str, existing_crops: list[dict]) -> int:
    prefix = (f"hl-gap:{pkey}:" if pkey.startswith("hl:") else f"gap:{pkey}:")
    max_seq = -1
    for c in existing_crops:
        cid = str(c.get("id") or "")
        if cid.startswith(prefix):
            tail = cid[len(prefix) :]
            if tail.isdigit():
                max_seq = max(max_seq, int(tail))
    return max_seq + 1


def _unit_id(pkey: str, seq: int) -> str:
    return f"hl-gap:{pkey}:{seq}" if pkey.startswith("hl:") else f"gap:{pkey}:{seq}"


def _document_from_bundle(pkey: str, pmeta: dict, crops: list[dict]) -> Document:
    doc_id = pmeta.get("document") or pkey.rsplit(":", 1)[0]
    first_crop = next((c for c in crops if isinstance(c, dict)), {})
    lic = pmeta.get("licence") or first_crop.get("licence")
    attribution = pmeta.get("attribution") or first_crop.get("attribution")
    rights_url = pmeta.get("rights_url") or first_crop.get("rights_url")
    image_rights = (
        Rights(licence=Licence(lic), attribution=attribution, evidence=rights_url) if lic else None
    )
    source_refs: dict[str, str] = {}
    if doc_id.startswith("hl:"):
        source_refs["honkoku-data"] = doc_id.removeprefix("hl:")
    if pmeta.get("manifest"):
        source_refs["iiif-manifest"] = str(pmeta["manifest"])
    prod_info = production.production_info({"id": doc_id, "source_refs": source_refs})
    return Document(
        id=doc_id,
        title=pmeta.get("title") or first_crop.get("source") or doc_id,
        source_refs=source_refs,
        holder=pmeta.get("holder"),
        production=prod_info["production"],
        image_rights=image_rights,
        meta={k: pmeta[k] for k in ("catalogue_url",) if pmeta.get(k)},
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path, help="Output directory for withdraw.sqlite and dataset/")
    parser.add_argument("--atlas-db", type=Path, default=Path("work/atlas-v3/out/atlas.sqlite"))
    parser.add_argument("--pages-dir", type=Path, default=Path("work/atlas-v3/out/pages"))
    parser.add_argument("--image-root", type=Path, default=Path("cache/images"))
    parser.add_argument("--page", action="append", dest="pages", default=None)
    parser.add_argument("--book", action="append", dest="books", default=None)
    parser.add_argument("--honkoku-lines", type=Path, default=None)
    parser.add_argument("--ndlocr-bin", default="ndlocr-lite")
    parser.add_argument("--ndl-cache", type=Path, default=None)
    parser.add_argument("--atlas-classifier", type=Path, default=None)
    parser.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    conn = sqlite3.connect(f"file:{args.atlas_db}?mode=ro", uri=True)
    if args.pages:
        marks = ",".join("?" * len(args.pages))
        page_rows = conn.execute(
            f"SELECT id, key, book, rev FROM pages WHERE key IN ({marks}) ORDER BY id", args.pages
        ).fetchall()
    elif args.books:
        marks = ",".join("?" * len(args.books))
        page_rows = conn.execute(
            f"SELECT p.id, p.key, p.book, p.rev FROM pages p JOIN books b ON b.id = p.book "
            f"WHERE b.key IN ({marks}) ORDER BY p.id",
            args.books,
        ).fetchall()
    else:
        raise SystemExit("Pass --page or --book")

    rapid_rec = type_ocr.RapidCropRecognizer(use_cuda=(args.device == "cuda"))
    recs = [rapid_rec]
    if args.atlas_classifier and args.atlas_classifier.exists():
        recs.append(type_ocr.AtlasCropClassifier(args.atlas_classifier))
    recognizer = type_ocr.EnsembleCropRecognizer(recs) if len(recs) > 1 else rapid_rec

    withdraw_rows: list[tuple] = []
    docs_by_id: dict[str, Document] = {}
    out_pages: list[Page] = []
    out_lines: list[Line] = []
    out_units: list[Unit] = []
    repaired_blocks = 0

    for pid_num, pkey, _bid, rev in page_rows:
        pfile = args.pages_dir / f"{pid_num}-{rev}.json.gz"
        if not pfile.exists():
            continue
        pdata = json.loads(gzip.decompress(pfile.read_bytes()))
        pmeta = pdata.get("page") or {}
        crops = pdata.get("crops") or []
        sha = next((c.get("image_sha256") for c in crops if c.get("image_sha256")), None)
        img_path = _find_cached_image(args.image_root, sha or "")
        if img_path is None:
            continue

        # Look up state & revision for every crop on this page.
        crop_meta = {
            cid % PAGE_STRIDE: (state, revision)
            for cid, state, revision in conn.execute(
                "SELECT id, state, revision FROM crops WHERE id >= ? AND id < ?",
                (pid_num * PAGE_STRIDE, (pid_num + 1) * PAGE_STRIDE),
            ).fetchall()
        }

        ndl_lines = type_ocr.run_ndlocr_lite_batch(
            [img_path], ndlocr_bin=args.ndlocr_bin, cache_dir=args.ndl_cache
        ).get(img_path, [])
        if args.honkoku_lines and args.honkoku_lines.exists():
            hl_rows = _load_honkoku_lines_for_page(args.honkoku_lines, pkey)
            if hl_rows:
                ndl_lines = type_ocr.enrich_lines_with_honkoku_koji(ndl_lines, hl_rows)

        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            iw, ih = rgb.size
            gray = np.asarray(rgb.convert("L"), dtype=np.uint8)

            to_withdraw_slots: set[int] = set()
            replacement_boxes: list[Box] = []
            for ln in ndl_lines:
                cutter_line = CutterLine(
                    id="",
                    text=ln.text,
                    vertical=ln.vertical,
                    box=CutterBox(ln.x1, ln.y1, ln.width, ln.height),
                )
                for blk in typeset.find_line_warichu_blocks(gray, cutter_line):
                    blk_rect = (float(blk.box.x), float(blk.box.y), float(blk.box.w), float(blk.box.h))
                    overlapping = []
                    for c in crops:
                        b = c.get("box")
                        if not b:
                            continue
                        sx, sy = (c.get("source_scale") or [1.0, 1.0])[:2]
                        crect = (float(b["x"]) * sx, float(b["y"]) * sy, float(b["w"]) * sx, float(b["h"]) * sy)
                        if _box_overlap_ratio(crect, blk_rect) >= 0.35:
                            overlapping.append((c, crect))
                    # Only repair when at least one overlapping gapfill crop spans >= 2 warichū glyphs
                    # (or the overlapping count is smaller than the split warichū glyph count).
                    has_merged = any(
                        sum(
                            1
                            for wb in blk.boxes
                            if _box_overlap_ratio((wb.x, wb.y, wb.w, wb.h), crect) >= 0.40
                        )
                        >= 2
                        for _, crect in overlapping
                    )
                    if not has_merged:
                        continue
                    # Never touch human-reviewed crops (state != 0) or non-gapfill crops.
                    if any(
                        not str(c["id"]).startswith(("hl-gap:", "gap:"))
                        or crop_meta.get(int(c["slot"]), (0, 0))[0] != 0
                        for c, _ in overlapping
                    ):
                        continue
                    repaired_blocks += 1
                    for c, _ in overlapping:
                        to_withdraw_slots.add(int(c["slot"]))
                    for wb in blk.boxes:
                        replacement_boxes.append(
                            Box(x=round(wb.x), y=round(wb.y), w=round(wb.w), h=round(wb.h))
                        )

            if not replacement_boxes:
                continue

            doc = _document_from_bundle(pkey, pmeta, crops)
            docs_by_id.setdefault(doc.id, doc)
            for slot in sorted(to_withdraw_slots):
                c = next(x for x in crops if int(x["slot"]) == slot)
                _state, rev_num = crop_meta.get(slot, (0, 0))
                withdraw_rows.append(
                    (c["id"], "withdrawn", None, None, None, None, None, rev_num, None, doc.id, None, "{}")
                )

            kept_items = type_ocr.crops_from_bundle([c for c in crops if int(c["slot"]) not in to_withdraw_slots])
            start_seq = _next_gap_seq(pkey, crops)
            new_items = [
                type_ocr.CropItem(
                    id=_unit_id(pkey, start_seq + seq),
                    x=float(box.x),
                    y=float(box.y),
                    w=float(box.w),
                    h=float(box.h),
                    label=None,
                )
                for seq, box in enumerate(replacement_boxes)
            ]
            all_items = kept_items + new_items
            single_preds = recognizer.recognize_crops(rgb, all_items)
            ocr_preds = type_ocr.align_page_crops(all_items, ndl_lines, single_preds, use_existing_anchors=True)

            seq_idx = int(pmeta.get("canvas_index") or "".join(ch for ch in pkey.rsplit(":", 1)[-1] if ch.isdigit()) or 0)
            out_pages.append(
                Page(
                    id=pkey,
                    document_id=doc.id,
                    seq=seq_idx,
                    canvas=pmeta.get("canvas"),
                    image=pmeta.get("service") or "",
                    width=iw,
                    height=ih,
                    sha256=sha,
                )
            )
            line_id = f"{pkey}:warichu-repair"
            bx1 = min(b.x for b in replacement_boxes)
            by1 = min(b.y for b in replacement_boxes)
            bx2 = max(b.x + b.w for b in replacement_boxes)
            by2 = max(b.y + b.h for b in replacement_boxes)
            out_lines.append(
                Line(
                    id=line_id,
                    page_id=pkey,
                    seq=9998,
                    vertical=True,
                    box=Box(x=bx1, y=by1, w=max(1, bx2 - bx1), h=max(1, by2 - by1)),
                    text_raw="",
                    text="",
                    match_method=PROPOSER,
                    meta={"proposer": PROPOSER},
                )
            )
            for seq, box in enumerate(replacement_boxes):
                uid = _unit_id(pkey, start_seq + seq)
                pred = ocr_preds.get(uid)
                # For warichū glyphs, ignore uncorroborated line-only guesses from raw NDL OCR
                # (which often scrambles double-column annotations like `(昭和五)`), while keeping
                # human-transcribed koji-enriched line alignments (`confidence >= 0.99`) and
                # single-crop ensemble predictions.
                if pred and pred.source == "line" and pred.confidence < 0.99:
                    pred = None
                pred_char = pred.grapheme if pred else None
                unit_script = Script(script_of_identity(pred_char)) if pred_char else Script.HAN
                unit_meta: dict[str, object] = {"proposer": PROPOSER}
                if pred:
                    unit_meta["ocr_source"] = pred.source
                    unit_meta["ocr_confidence"] = round(pred.confidence, 4)
                out_units.append(
                    Unit(
                        id=uid,
                        document_id=doc.id,
                        page_id=pkey,
                        line_id=line_id,
                        seq=start_seq + seq,
                        box=box,
                        unicode=pred_char,
                        script=unit_script,
                        method="detect-align" if pred_char else "detect",
                        review=ReviewState.MACHINE,
                        meta=unit_meta,
                    )
                )

    conn.close()
    args.output.mkdir(parents=True, exist_ok=True)
    withdraw_db = args.output / "withdraw.sqlite"
    if withdraw_db.exists():
        withdraw_db.unlink()
    wdb = sqlite3.connect(withdraw_db)
    wdb.execute(f"CREATE TABLE units({','.join(WITHDRAW_COLUMNS)})")
    wdb.executemany(f"INSERT INTO units VALUES({','.join('?' * len(WITHDRAW_COLUMNS))})", withdraw_rows)
    wdb.commit()
    wdb.close()

    ds_dir = args.output / "dataset"
    ds_dir.mkdir(parents=True, exist_ok=True)
    stamped_docs = cutter_meta.stamp_documents(
        list(docs_by_id.values()),
        cutter_meta.build_cutter_meta("repair_warichu_crops", segmentation=PROPOSER, layout=True),
    )
    tables.write(ds_dir / "documents.parquet", stamped_docs, Document)
    tables.write(ds_dir / "pages.parquet", out_pages, Page)
    tables.write(ds_dir / "lines.parquet", out_lines, Line)
    tables.write(ds_dir / "units.parquet", out_units, Unit)

    print(
        json.dumps(
            {
                "repaired_blocks": repaired_blocks,
                "withdrawn_crops": len(withdraw_rows),
                "replacement_units": len(out_units),
                "labeled_units": sum(1 for u in out_units if u.unicode),
                "elapsed_s": round(time.monotonic() - t0, 2),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
