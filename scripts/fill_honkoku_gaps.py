"""Fill missed columns and character gaps on published pages using `glyph-cutter`.

Reads existing published page bundles (`work/atlas-v3/out/pages/<id>-<rev>.json.gz`),
runs `glyph-cutter` v0.4 (`layout_profile` + per-column Kai/Cursive routing) on cached page scans,
and emits unlabelled `Unit` records only for genuinely missing on-page characters that do not
overlap any existing published crop.

Usage:
    # Single-page test (e.g. 豆腐百珍. 続編 page 51):
    uv run python scripts/fill_honkoku_gaps.py work/honkoku-gapfill-test \
        --page hl:46090BE02EBA8DB6B0088EDD459598CF:51

    # All sparse/gapped published `hl:` pages:
    uv run python scripts/fill_honkoku_gaps.py work/honkoku-gapfill --device cuda

    # Other published corpora (`ws:`, `ndl:`, `hk:`):
    uv run python scripts/fill_honkoku_gaps.py work/ws-gapfill --prefix ws: --device cuda
"""

from __future__ import annotations

import argparse
import glob
import gzip
import json
import sqlite3
import time
from pathlib import Path
from statistics import median

import numpy as np
from glyph_cutter import cut, models, segment
from glyph_cutter.classify import Classifier
from glyph_cutter.detect import Detector
from glyph_cutter.schema import Box as CutterBox
from glyph_cutter.schema import Detection, PageLayout
from PIL import Image

from glyph_atlas import layout_profile, tables
from glyph_atlas.schema import Box, Document, Licence, Line, Page, ReviewState, Rights, Script, Unit

PROPOSER = "glyph-cutter-gapfill-v1"


def _ink_density(gray: np.ndarray, box: CutterBox) -> float:
    h, w = gray.shape[:2]
    x1 = max(0, min(w, round(box.x)))
    y1 = max(0, min(h, round(box.y)))
    x2 = max(0, min(w, round(box.x2)))
    y2 = max(0, min(h, round(box.y2)))
    if x2 <= x1 or y2 <= y1:
        return 0.0
    patch = gray[y1:y2, x1:x2]
    bg = float(np.percentile(patch, 85))
    thresh = max(30.0, bg - 35.0)
    return float((patch < thresh).mean())


def _clamp_box(box: CutterBox, width: int, height: int) -> Box | None:
    x1 = max(0, min(width - 1, round(box.x)))
    y1 = max(0, min(height - 1, round(box.y)))
    x2 = max(x1 + 1, min(width, round(box.x2)))
    y2 = max(y1 + 1, min(height, round(box.y2)))
    if x2 <= x1 or y2 <= y1:
        return None
    return Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1)


def select_gap_pieces(
    *,
    pieces: list,
    existing_boxes: list[CutterBox],
    page_layout: PageLayout,
    gray: np.ndarray,
    width: int,
    height: int,
) -> list[Box]:
    """Keep only on-page, inked, non-overlapping `glyph-cutter` pieces missing from `existing_boxes`."""
    on_page = [
        p.box
        for p in pieces
        if p.box.area > 0 and layout_profile.classify_zone(page_layout, p.box) not in ("outside", "gutter")
    ]
    if not on_page:
        return []

    ref_areas = [b.area for b in (existing_boxes or on_page) if b.area > 0]
    med_area = float(median(ref_areas)) if ref_areas else 0.0

    selected_cutter: list[CutterBox] = []
    selected_boxes: list[Box] = []

    for pb in on_page:
        if pb.w < 14 or pb.h < 14:
            continue
        if med_area > 0 and pb.area < 0.15 * med_area:
            continue

        # Never overlap any existing published crop.
        overlaps_existing = False
        for eb in existing_boxes:
            if eb.area <= 0:
                continue
            inter = pb.intersection(eb)
            if inter <= 0:
                continue
            if pb.iou(eb) >= 0.15 or inter / min(pb.area, eb.area) >= 0.35:
                overlaps_existing = True
                break
        if overlaps_existing:
            continue

        # Never overlap another newly selected piece.
        if any(pb.iou(sb) >= 0.30 for sb in selected_cutter):
            continue

        ink_d = _ink_density(gray, pb)
        if ink_d < 0.05:
            continue
        if med_area > 0 and pb.area >= 6.0 * med_area and ink_d < 0.10:
            continue

        clamped = _clamp_box(pb, width, height)
        if clamped is None:
            continue
        selected_cutter.append(pb)
        selected_boxes.append(clamped)

    return selected_boxes


def is_gapped_page(
    crops: list[dict],
    page_width: int,
    *,
    max_crops: int = 120,
    min_gap: float = 0.14,
    min_span: float = 0.55,
) -> bool:
    """Return True if a published page has low crop count, a wide horizontal gap, or narrow coverage."""
    if len(crops) < max_crops:
        return True
    if page_width <= 0:
        return False
    xs, x2s, centers = [], [], []
    for c in crops:
        b = c.get("box")
        if not b or b.get("w", 0) <= 0 or b.get("h", 0) <= 0:
            continue
        sx = float((c.get("source_scale") or [1.0, 1.0])[0])
        x1 = float(b["x"]) * sx
        w = float(b["w"]) * sx
        xs.append(x1)
        x2s.append(x1 + w)
        centers.append((x1 + w / 2.0) / page_width)
    if not xs:
        return True
    span = (max(x2s) - min(xs)) / page_width
    centers.sort()
    max_gap = max((centers[i + 1] - centers[i] for i in range(len(centers) - 1)), default=0.0)
    return max_gap > min_gap or span < min_span


def _find_cached_image(image_root: Path, sha: str) -> Path | None:
    if not sha:
        return None
    matches = glob.glob(str(image_root / sha[:2] / f"{sha}.*"))
    return Path(matches[0]) if matches else None


def _union_box(boxes: list[Box]) -> Box:
    x1 = min(b.x for b in boxes)
    y1 = min(b.y for b in boxes)
    x2 = max(b.x + b.w for b in boxes)
    y2 = max(b.y + b.h for b in boxes)
    return Box(x=x1, y=y1, w=max(1, x2 - x1), h=max(1, y2 - y1))


def gap_unit_id(pkey: str, seq: int) -> str:
    if pkey.startswith("hl:"):
        return f"hl-gap:{pkey}:{seq}"
    return f"gap:{pkey}:{seq}"


def parse_seq_index(pkey: str, pmeta: dict) -> int:
    if pmeta.get("canvas_index") is not None:
        return int(pmeta["canvas_index"])
    tail = pkey.rsplit(":", 1)[-1]
    digits = "".join(ch for ch in tail if ch.isdigit())
    return int(digits) if digits else 0


def document_from_bundle(pkey: str, pmeta: dict, crops: list[dict]) -> Document:
    doc_id = pmeta.get("document") or pkey.rsplit(":", 1)[0]
    first_crop = next((c for c in crops if isinstance(c, dict)), {})
    lic = pmeta.get("licence") or first_crop.get("licence")
    attribution = pmeta.get("attribution") or first_crop.get("attribution")
    rights_url = pmeta.get("rights_url") or first_crop.get("rights_url")
    image_rights = (
        Rights(
            licence=Licence(lic),
            attribution=attribution,
            evidence=rights_url,
        )
        if lic
        else None
    )
    return Document(
        id=doc_id,
        title=pmeta.get("title") or first_crop.get("source") or doc_id,
        holder=pmeta.get("holder"),
        manifest=pmeta.get("manifest"),
        image_rights=image_rights,
        meta={k: pmeta[k] for k in ("catalogue_url",) if pmeta.get(k)},
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("output", type=Path, help="Output dataset directory for gap-fill units")
    parser.add_argument("--atlas-db", type=Path, default=Path("work/atlas-v3/out/atlas.sqlite"))
    parser.add_argument("--pages-dir", type=Path, default=Path("work/atlas-v3/out/pages"))
    parser.add_argument("--image-root", type=Path, default=Path("cache/images"))
    parser.add_argument("--prefix", default="hl:", help="Page key prefix to scan (default: hl:)")
    parser.add_argument("--page", action="append", dest="pages", default=None, help="Specific page key(s)")
    parser.add_argument("--book", action="append", dest="books", default=None, help="Specific book key(s)")
    parser.add_argument("--max-crops", type=int, default=120)
    parser.add_argument("--min-gap", type=float, default=0.14)
    parser.add_argument("--min-span", type=float, default=0.55)
    parser.add_argument("--min-new", type=int, default=5, help="Skip pages with fewer than N new missing chars")
    parser.add_argument("--script", default="han", help="Script for unread gap-fill units (default: han)")
    parser.add_argument("--limit-pages", type=int, default=None)
    parser.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    conn = sqlite3.connect(f"file:{args.atlas_db}?mode=ro", uri=True)
    if args.pages:
        marks = ",".join("?" * len(args.pages))
        rows = conn.execute(
            f"SELECT id, key, book, rev FROM pages WHERE key IN ({marks}) ORDER BY id", args.pages
        ).fetchall()
    elif args.books:
        marks = ",".join("?" * len(args.books))
        rows = conn.execute(
            f"SELECT p.id, p.key, p.book, p.rev FROM pages p JOIN books b ON b.id = p.book "
            f"WHERE b.key IN ({marks}) ORDER BY p.id",
            args.books,
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT id, key, book, rev FROM pages WHERE key LIKE ? ORDER BY id",
            (f"{args.prefix}%",),
        ).fetchall()
    conn.close()

    providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if args.device == "cuda" else ["CPUExecutionProvider"]
    mdir = models.ensure()
    detector = Detector(mdir / "detector.onnx", score=0.02, nms=0.2, providers=providers)
    classifier = Classifier(mdir / "classifier.onnx", providers=providers)
    framing = cut.Logistic(mdir / "frame.json")

    docs_by_id: dict[str, Document] = {}
    out_pages: list[Page] = []
    out_lines: list[Line] = []
    out_units: list[Unit] = []
    scanned = 0
    gapped_checked = 0
    pages_filled = 0

    for pid_num, pkey, _bid, rev in rows:
        if args.limit_pages is not None and gapped_checked >= args.limit_pages:
            break
        pfile = args.pages_dir / f"{pid_num}-{rev}.json.gz"
        if not pfile.exists():
            continue
        scanned += 1
        pdata = json.loads(gzip.decompress(pfile.read_bytes()))
        pmeta = pdata.get("page") or {}
        crops = pdata.get("crops") or []
        pw = int(pmeta.get("width") or 0)

        sha = next((c.get("image_sha256") for c in crops if c.get("image_sha256")), None)
        img_path = _find_cached_image(args.image_root, sha or "")
        if img_path is None:
            continue

        if pw <= 0:
            with Image.open(img_path) as im_head:
                pw = im_head.size[0]

        if not args.pages and not is_gapped_page(
            crops, pw, max_crops=args.max_crops, min_gap=args.min_gap, min_span=args.min_span
        ):
            continue

        gapped_checked += 1
        existing_boxes: list[CutterBox] = []
        for c in crops:
            b = c.get("box")
            if not b or b.get("w", 0) <= 0 or b.get("h", 0) <= 0:
                continue
            sx, sy = (c.get("source_scale") or [1.0, 1.0])[:2]
            existing_boxes.append(
                CutterBox(float(b["x"]) * float(sx), float(b["y"]) * float(sy), float(b["w"]) * float(sx), float(b["h"]) * float(sy))
            )

        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            iw, ih = rgb.size
            lay, _ = layout_profile.analyze_for_source(rgb, pkey)
            found = detector.boxes_sized(rgb)
            dets = [
                Detection(box=b, score=float(s))
                for b, s in found
                if b.area > 0 and layout_profile.classify_zone(lay, b) not in ("outside", "gutter")
            ]
            style = segment.detect_style(dets)
            pieces = segment.cut_page(dets, rgb, classifier, framing, style="auto")
            gray = np.asarray(rgb.convert("L"), dtype=np.uint8)
            new_boxes = select_gap_pieces(
                pieces=pieces,
                existing_boxes=existing_boxes,
                page_layout=lay,
                gray=gray,
                width=iw,
                height=ih,
            )

        if len(new_boxes) < args.min_new:
            continue

        pages_filled += 1
        doc = document_from_bundle(pkey, pmeta, crops)
        doc_id = doc.id
        if doc_id not in docs_by_id:
            docs_by_id[doc_id] = doc
        seq_idx = parse_seq_index(pkey, pmeta)
        out_pages.append(
            Page(
                id=pkey,
                document_id=doc_id,
                seq=seq_idx,
                canvas=pmeta.get("canvas"),
                image=pmeta.get("service") or "",
                width=iw,
                height=ih,
                sha256=sha,
            )
        )
        line_id = f"{pkey}:gapfill"
        out_lines.append(
            Line(
                id=line_id,
                page_id=pkey,
                seq=9999,
                vertical=True,
                box=_union_box(new_boxes),
                text_raw="",
                text="",
                match_method=PROPOSER,
                meta={"proposer": PROPOSER, "style": style},
            )
        )
        for seq, box in enumerate(new_boxes):
            out_units.append(
                Unit(
                    id=gap_unit_id(pkey, seq),
                    document_id=doc_id,
                    page_id=pkey,
                    line_id=line_id,
                    seq=seq,
                    box=box,
                    unicode=None,
                    script=Script(args.script),
                    method="detect",
                    review=ReviewState.MACHINE,
                    meta={"proposer": PROPOSER, "style": style},
                )
            )
        if pages_filled % 50 == 0:
            print(
                f"progress: checked={gapped_checked} filled_pages={pages_filled} "
                f"new_units={len(out_units)} ({time.monotonic() - t0:.1f}s)",
                flush=True,
            )

    args.output.mkdir(parents=True, exist_ok=True)
    tables.write(args.output / "documents.parquet", list(docs_by_id.values()), Document)
    tables.write(args.output / "pages.parquet", out_pages, Page)
    tables.write(args.output / "lines.parquet", out_lines, Line)
    tables.write(args.output / "units.parquet", out_units, Unit)
    print(
        json.dumps(
            {
                "scanned": scanned,
                "gapped_checked": gapped_checked,
                "pages_filled": pages_filled,
                "documents": len(docs_by_id),
                "new_units": len(out_units),
                "elapsed_s": round(time.monotonic() - t0, 2),
            }
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
