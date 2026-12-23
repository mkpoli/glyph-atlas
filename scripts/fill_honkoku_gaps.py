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
import sys
import time
from pathlib import Path

import numpy as np
from glyph_cutter import cut, models, segment, typeset
from glyph_cutter.classify import Classifier
from glyph_cutter.detect import Detector
from glyph_cutter.schema import Box as CutterBox
from glyph_cutter.schema import Detection, PageLayout
from glyph_cutter.schema import Line as CutterLine
from PIL import Image

from glyph_atlas import cutter_meta, honkoku_align, layout_profile, production, tables, type_ocr
from glyph_atlas.review.atlas import script_of_identity
from glyph_atlas.schema import Box, Document, Licence, Line, Page, ReviewState, Rights, Script, Unit

PROPOSER = "glyph-cutter-gapfill-v1"
PAGE_STRIDE = 1 << 24
WITHDRAW_COLUMNS = (
    "id", "origin", "character", "visual_group", "production", "category",
    "state", "revision", "quiz", "document", "style", "data",
)


def partition_existing_crops(
    crops: list[dict],
    crop_meta: dict[int, tuple[int, int]],
    *,
    replace_unreviewed_gaps: bool,
) -> tuple[list[dict], list[tuple[dict, int]]]:
    """Split a page bundle's crops into `(kept, replaced_with_revision)`.

    When `replace_unreviewed_gaps` is enabled, live unreviewed (`state == 0`) prior gap-fill crops
    (`hl-gap:` / `gap:`) are moved to `replaced` so the cutter re-segments their regions and writes
    a matching `withdraw.sqlite`. All `ex:` crops and every human-reviewed crop (`state != 0`) stay
    in `kept`.
    """
    if not replace_unreviewed_gaps:
        return list(crops), []
    kept: list[dict] = []
    replaced: list[tuple[dict, int]] = []
    for c in crops:
        cid = str(c.get("id") or "")
        slot = c.get("slot")
        if (
            not c.get("retired")
            and not c.get("withdrawn")
            and cid.startswith(("hl-gap:", "gap:"))
            and slot is not None
            and int(slot) in crop_meta
            and crop_meta[int(slot)][0] == 0
        ):
            replaced.append((c, int(crop_meta[int(slot)][1])))
        else:
            kept.append(c)
    return kept, replaced


def _ink_density(gray: np.ndarray, box: CutterBox, *, page_bg: float | None = None) -> float:
    h, w = gray.shape[:2]
    x1 = max(0, min(w, round(box.x)))
    y1 = max(0, min(h, round(box.y)))
    x2 = max(0, min(w, round(box.x2)))
    y2 = max(0, min(h, round(box.y2)))
    if x2 <= x1 or y2 <= y1:
        return 0.0
    patch = gray[y1:y2, x1:x2]
    bg = float(np.percentile(patch, 85))
    if page_bg is not None:
        bg = max(bg, page_bg)
    thresh = max(30.0, bg - 35.0)
    return float((patch < thresh).mean())


def _is_non_ink_chroma(
    rgb: np.ndarray | None,
    gray: np.ndarray,
    box: CutterBox,
    *,
    page_bg: float,
) -> bool:
    """Return True for non-ink chromatic artifacts (purple/blue/green library stamps or solid colored map blocks).

    Preserves black/brown sumi ink and red-ink (`朱筆` / `朱点`) calligraphy strokes.
    """
    if rgb is None:
        return False
    h, w = gray.shape[:2]
    x1 = max(0, min(w, round(box.x)))
    y1 = max(0, min(h, round(box.y)))
    x2 = max(0, min(w, round(box.x2)))
    y2 = max(0, min(h, round(box.y2)))
    if x2 <= x1 or y2 <= y1:
        return False
    g = gray[y1:y2, x1:x2]
    local_bg = float(np.percentile(g, 85))
    page_thresh = max(30.0, page_bg - 35.0)
    mask = g < max(30.0, min(local_bg, page_bg) - 35.0)
    if not mask.any():
        return False
    dark = rgb[y1:y2, x1:x2][mask].astype(np.float32)
    chroma = float((dark.max(axis=1) - dark.min(axis=1)).mean())
    mean_r, mean_g, mean_b = float(dark[:, 0].mean()), float(dark[:, 1].mean()), float(dark[:, 2].mean())
    # Modern purple/blue/green library stamps (sumi ink on warm paper has R >= G >= B; red ink has R >> G ~ B).
    if chroma > 20.0 and (mean_b > mean_g + 4.0 or mean_g > mean_r + 10.0):
        return True
    # Solid filled colored map/illustration blocks (e.g. colored city-grid squares), not thin red-ink strokes.
    page_dark_frac = float((g < page_thresh).mean())
    return chroma > 30.0 and page_dark_frac > 0.65


def select_typeset_gap_boxes(
    *,
    cuts: list[dict],
    existing_boxes: list[CutterBox],
    width: int,
    height: int,
) -> list[tuple[Box, dict]]:
    """Filter Typeset Detector v2 predictions against existing published crops while keeping native roles."""
    selected: list[tuple[Box, dict]] = []
    selected_cutter: list[CutterBox] = []
    for cut_item in cuts:
        x1, y1, x2, y2 = cut_item["box"]
        cb = CutterBox(float(x1), float(y1), float(x2 - x1), float(y2 - y1))
        if cb.area <= 0 or max(cb.w, cb.h) < 6 or min(cb.w, cb.h) < 4:
            continue
        overlaps_existing = False
        for eb in existing_boxes:
            if eb.area <= 0:
                continue
            inter = cb.intersection(eb)
            if inter > 0 and (cb.iou(eb) >= 0.15 or inter / min(cb.area, eb.area) >= 0.35):
                overlaps_existing = True
                break
        if overlaps_existing:
            continue
        if any(cb.iou(sb) >= 0.30 for sb in selected_cutter):
            continue
        clamped = _clamp_box(cb, width, height)
        if clamped is None:
            continue
        selected_cutter.append(cb)
        selected.append((clamped, cut_item))
    return selected


def _estimate_ndl_pitch(ndl_lines: list[type_ocr.OcrLine]) -> float | None:
    if not ndl_lines:
        return None
    lp = [
        ln.height / max(1, len(ln.text.strip()))
        for ln in ndl_lines
        if ln.height > ln.width and len(ln.text.strip()) >= 6
    ]
    if not lp:
        return None
    return max(18.0, min(64.0, round(float(np.median(lp)) * 0.78, 1)))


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
    rgb: np.ndarray | None = None,
) -> list[Box]:
    """Keep every on-page, inked, non-overlapping piece missing from `existing_boxes` (寧濫毋缺)."""
    gutter = getattr(page_layout, "gutter_box", None)
    on_page = [
        p
        for p in pieces
        if p.box.area > 0
        and layout_profile.classify_zone(page_layout, p.box) not in ("outside", "gutter")
        and not (gutter is not None and p.box.intersection(gutter) / p.box.area >= 0.5)
    ]
    if not on_page:
        return []

    page_bg = float(np.percentile(gray, 85)) if gray.size else 255.0
    selected_cutter: list[CutterBox] = []
    selected_boxes: list[Box] = []

    for p in on_page:
        pb = p.box
        # Reject only sub-stroke pixel dust; keep thin/small glyphs like 一, く, し, り, ゝ.
        if max(pb.w, pb.h) < 8 or min(pb.w, pb.h) < 4:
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

        ink_d = _ink_density(gray, pb, page_bg=page_bg)
        if ink_d < 0.02:
            continue

        # Never overlap another newly selected piece.
        if any(pb.iou(sb) >= 0.30 for sb in selected_cutter):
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


def next_gap_seq(pkey: str, existing_crops: list[dict]) -> int:
    """Return the next non-colliding gapfill sequence number for `pkey`."""
    prefix = gap_unit_id(pkey, 0).rsplit(":", 1)[0] + ":"
    max_seq = -1
    for c in existing_crops:
        cid = str(c.get("id") or "")
        if cid.startswith(prefix):
            tail = cid[len(prefix) :]
            if tail.isdigit():
                max_seq = max(max_seq, int(tail))
    return max_seq + 1


def parse_seq_index(pkey: str, pmeta: dict) -> int:
    if pmeta.get("page_number") is not None:
        return max(0, int(pmeta["page_number"]) - 1)
    if pmeta.get("canvas_index") is not None:
        return int(pmeta["canvas_index"])
    tail = pkey.rsplit(":", 1)[-1]
    digits = "".join(ch for ch in tail if ch.isdigit())
    if digits and pkey.startswith("ws:"):
        return max(0, int(digits) - 1)
    return int(digits) if digits else 0


def document_from_bundle(
    pkey: str,
    pmeta: dict,
    crops: list[dict],
    *,
    book_title: str | None = None,
) -> Document:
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
    source_refs: dict[str, str] = {}
    if doc_id.startswith("hl:"):
        source_refs["honkoku-data"] = doc_id.removeprefix("hl:")
    if pmeta.get("manifest"):
        source_refs["iiif-manifest"] = str(pmeta["manifest"])
    prod_info = production.production_info({"id": doc_id, "source_refs": source_refs})
    return Document(
        id=doc_id,
        title=book_title or pmeta.get("title") or first_crop.get("source") or doc_id,
        source_refs=source_refs,
        holder=pmeta.get("holder"),
        production=prod_info["production"],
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
    parser.add_argument("--min-new", type=int, default=1, help="Minimum new missing chars to emit a page (default: 1)")
    parser.add_argument("--script", default="han", help="Script for unread gap-fill units (default: han)")
    parser.add_argument("--limit-pages", type=int, default=None)
    parser.add_argument("--device", default="cuda", choices=("cuda", "cpu"))
    parser.add_argument(
        "--ocr-type",
        action="store_true",
        help="Run hybrid NDL OCR-Lite + PP-OCRv6 on printed/type pages to label new gap-fill crops",
    )
    parser.add_argument("--ndlocr-bin", default="ndlocr-lite", help="Path to ndlocr-lite binary for --ocr-type")
    parser.add_argument("--ndl-cache", type=Path, default=None, help="Cache dir for ndlocr-lite JSONs")
    parser.add_argument(
        "--honkoku-lines",
        type=Path,
        default=None,
        help="Optional honkoku-lines Parquet directory to enrich OCR lines with koji 割書 transcriptions",
    )
    parser.add_argument(
        "--honkoku-root",
        type=Path,
        default=honkoku_align.DEFAULT_HONKOKU_ROOT,
        help="Honkoku collection root used to guard transcribed pages against blind OCR labeling",
    )
    parser.add_argument(
        "--allow-transcribed-ocr",
        action="store_true",
        help="Allow --ocr-type to assign blind OCR labels on pages with Honkoku transcriptions (not recommended)",
    )
    parser.add_argument(
        "--replace-unreviewed-gaps",
        action="store_true",
        help=(
            "Redo unreviewed (state=0) prior hl-gap:/gap: crops instead of only supplementing around them; "
            "writes <output>/withdraw.sqlite for replaced crops while keeping ex: and all reviewed crops"
        ),
    )
    parser.add_argument(
        "--typeset-model",
        type=Path,
        default=None,
        help="Path to Typeset Detector v2 .safetensors checkpoint for printed/type pages",
    )
    parser.add_argument(
        "--typeset-header-head",
        type=Path,
        default=None,
        help="Optional learned layout HeaderHead JSON for 柱/ノンブル classification",
    )
    parser.add_argument(
        "--typeset-threshold",
        type=float,
        default=0.35,
        help="Center score threshold for Typeset Detector v2 (default: 0.35)",
    )
    parser.add_argument(
        "--no-typeset-model",
        action="store_true",
        help="Disable Typeset Detector v2 and fall back to glyph-cutter + 1D typeset heuristics",
    )
    args = parser.parse_args(argv)

    t0 = time.monotonic()
    conn = sqlite3.connect(f"file:{args.atlas_db}?mode=ro", uri=True)
    if args.pages:
        marks = ",".join("?" * len(args.pages))
        rows = conn.execute(
            f"SELECT p.id, p.key, p.book, p.rev, b.title FROM pages p JOIN books b ON b.id = p.book "
            f"WHERE p.key IN ({marks}) ORDER BY p.id",
            args.pages,
        ).fetchall()
    elif args.books:
        marks = ",".join("?" * len(args.books))
        rows = conn.execute(
            f"SELECT p.id, p.key, p.book, p.rev, b.title FROM pages p JOIN books b ON b.id = p.book "
            f"WHERE b.key IN ({marks}) ORDER BY p.id",
            args.books,
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT p.id, p.key, p.book, p.rev, b.title FROM pages p JOIN books b ON b.id = p.book "
            "WHERE p.key LIKE ? ORDER BY p.id",
            (f"{args.prefix}%",),
        ).fetchall()
    if not args.replace_unreviewed_gaps:
        conn.close()

    providers = ["CUDAExecutionProvider", "CPUExecutionProvider"] if args.device == "cuda" else ["CPUExecutionProvider"]
    mdir = models.ensure()
    detector = Detector(mdir / "detector.onnx", score=0.02, nms=0.2, providers=providers)
    classifier = Classifier(mdir / "classifier.onnx", providers=providers)
    framing = cut.Logistic(mdir / "frame.json")
    crop_recognizer = (
        type_ocr.RapidCropRecognizer(use_cuda=(args.device == "cuda")) if args.ocr_type else None
    )

    default_ts_dir = Path.home() / ".local/share/glyph-atlas/models/typeset"
    ts_ckpt_path = args.typeset_model or (default_ts_dir / "typeset-v2.safetensors")
    ts_head_path = args.typeset_header_head or (default_ts_dir / "header-head.json")
    if not args.no_typeset_model:
        if args.typeset_model is not None and not ts_ckpt_path.exists():
            raise FileNotFoundError(f"Typeset checkpoint not found: {ts_ckpt_path}")
        if args.typeset_header_head is not None and not ts_head_path.exists():
            raise FileNotFoundError(f"Typeset header head not found: {ts_head_path}")

    typeset_loaded = False
    typeset_detector = None
    typeset_header_head = None
    typeset_predict_fn = None

    def _ensure_typeset_model() -> None:
        nonlocal typeset_loaded, typeset_detector, typeset_header_head, typeset_predict_fn
        if typeset_loaded or args.no_typeset_model or not ts_ckpt_path.exists():
            typeset_loaded = True
            return
        typeset_loaded = True
        repo_root = str(Path(__file__).resolve().parents[1])
        if repo_root not in sys.path:
            sys.path.insert(0, repo_root)
        try:
            import torch

            from models.typeset import predict as typeset_predict_mod
        except ImportError:
            if args.typeset_model is not None:
                raise
            return
        ts_device = "cuda" if (args.device == "cuda" and torch.cuda.is_available()) else "cpu"
        typeset_detector, typeset_header_head = typeset_predict_mod.load(
            ts_ckpt_path,
            header_head_path=ts_head_path if ts_head_path.exists() else None,
            device=ts_device,
        )
        typeset_predict_fn = typeset_predict_mod.predict

    docs_by_id: dict[str, Document] = {}
    out_pages: list[Page] = []
    out_lines: list[Line] = []
    out_units: list[Unit] = []
    withdraw_rows: list[tuple] = []
    scanned = 0
    gapped_checked = 0
    pages_filled = 0

    for pid_num, pkey, _bid, rev, book_title in rows:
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

        gapped_checked += 1
        crop_meta: dict[int, tuple[int, int]] = {}
        if args.replace_unreviewed_gaps:
            crop_meta = {
                cid % PAGE_STRIDE: (state, revision)
                for cid, state, revision in conn.execute(
                    "SELECT id, state, revision FROM crops WHERE id >= ? AND id < ?",
                    (pid_num * PAGE_STRIDE, (pid_num + 1) * PAGE_STRIDE),
                ).fetchall()
            }
        kept_crops, replaced_crops = partition_existing_crops(
            crops, crop_meta, replace_unreviewed_gaps=args.replace_unreviewed_gaps
        )
        existing_boxes: list[CutterBox] = []
        for c in kept_crops:
            if c.get("retired") or c.get("withdrawn"):
                continue
            b = c.get("box")
            if not b or b.get("w", 0) <= 0 or b.get("h", 0) <= 0:
                continue
            sx, sy = (c.get("source_scale") or [1.0, 1.0])[:2]
            existing_boxes.append(
                CutterBox(float(b["x"]) * float(sx), float(b["y"]) * float(sy), float(b["w"]) * float(sx), float(b["h"]) * float(sy))
            )

        doc = document_from_bundle(pkey, pmeta, crops, book_title=book_title)
        is_typeset = production.within(doc.production, "printed/type")
        ndl_lines: list[type_ocr.OcrLine] = []
        if args.ocr_type and is_typeset:
            ndl_lines = type_ocr.run_ndlocr_lite_batch(
                [img_path],
                ndlocr_bin=args.ndlocr_bin,
                cache_dir=args.ndl_cache,
            ).get(img_path, [])
            if args.honkoku_lines and args.honkoku_lines.exists():
                import pyarrow.parquet as pq

                hl_rows: list[dict] = []
                for shard in sorted(args.honkoku_lines.glob("*.parquet")):
                    tbl = pq.read_table(shard, filters=[("page_id", "=", pkey)])
                    if tbl.num_rows > 0:
                        hl_rows.extend(tbl.to_pylist())
                if hl_rows:
                    ndl_lines = type_ocr.enrich_lines_with_honkoku_koji(ndl_lines, hl_rows)

        with Image.open(img_path) as im:
            rgb = im.convert("RGB")
            iw, ih = rgb.size
            new_boxes: list[Box] = []
            typeset_meta_by_idx: dict[int, dict] = {}
            if is_typeset:
                _ensure_typeset_model()
            if is_typeset and typeset_detector is not None and typeset_predict_fn is not None:
                style = "typeset-v2"
                pitch = _estimate_ndl_pitch(ndl_lines)
                raw_cuts = typeset_predict_fn(
                    typeset_detector,
                    rgb,
                    pitch=pitch,
                    threshold=args.typeset_threshold,
                    deskew=True,
                    source_key=pkey,
                    header_head=typeset_header_head,
                )
                for box, cut_item in select_typeset_gap_boxes(
                    cuts=raw_cuts,
                    existing_boxes=existing_boxes,
                    width=iw,
                    height=ih,
                ):
                    typeset_meta_by_idx[len(new_boxes)] = cut_item
                    new_boxes.append(box)
            else:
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
                rgb_arr = np.asarray(rgb, dtype=np.uint8)
                if ndl_lines:
                    occupied = [CutterBox(b.x, b.y, b.w, b.h) for b in existing_boxes]
                    line_boxes = [
                        CutterLine(
                            id=f"{pkey}:{i}",
                            text=ln.text,
                            vertical=ln.vertical,
                            box=CutterBox(ln.x1, ln.y1, ln.width, ln.height),
                        )
                        for i, ln in enumerate(ndl_lines)
                    ]
                    for box in typeset.cut_typeset_page(rgb, line_boxes, existing_boxes=occupied):
                        new_boxes.append(
                            Box(x=round(box.x), y=round(box.y), w=round(box.w), h=round(box.h))
                        )
                all_existing_for_cutter = existing_boxes + [
                    CutterBox(float(b.x), float(b.y), float(b.w), float(b.h)) for b in new_boxes
                ]
                new_boxes.extend(
                    select_gap_pieces(
                        pieces=pieces,
                        existing_boxes=all_existing_for_cutter,
                        page_layout=lay,
                        gray=gray,
                        rgb=rgb_arr,
                        width=iw,
                        height=ih,
                    )
                )

        if len(new_boxes) < args.min_new:
            continue

        pages_filled += 1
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
        start_seq = next_gap_seq(pkey, crops)
        for rc, rev_num in replaced_crops:
            withdraw_rows.append(
                (rc["id"], "withdrawn", None, None, None, None, None, rev_num, None, doc_id, None, "{}")
            )
        ocr_preds: dict[str, type_ocr.CropPrediction] = {}
        if args.ocr_type and is_typeset and (
            args.allow_transcribed_ocr
            or not honkoku_align.has_ground_truth_transcription(pkey, honkoku_root=args.honkoku_root)
        ):
            existing_items = type_ocr.crops_from_bundle(kept_crops)
            new_items = [
                type_ocr.CropItem(
                    id=gap_unit_id(pkey, start_seq + seq),
                    x=float(box.x),
                    y=float(box.y),
                    w=float(box.w),
                    h=float(box.h),
                    label=None,
                )
                for seq, box in enumerate(new_boxes)
            ]
            all_items = existing_items + new_items
            with Image.open(img_path) as im_ocr:
                single_preds = crop_recognizer.recognize_crops(im_ocr, all_items) if crop_recognizer else {}
            ocr_preds = type_ocr.align_page_crops(all_items, ndl_lines, single_preds, use_existing_anchors=True)

        for seq, box in enumerate(new_boxes):
            uid = gap_unit_id(pkey, start_seq + seq)
            pred = ocr_preds.get(uid)
            pred_char = pred.grapheme if pred else None
            unit_script = Script(script_of_identity(pred_char)) if pred_char else Script(args.script)
            unit_meta: dict[str, object] = {"proposer": PROPOSER, "style": style}
            ts_item = typeset_meta_by_idx.get(seq)
            if ts_item is not None:
                unit_meta["typeset_role"] = ts_item["role"]
                unit_meta["typeset_score"] = round(float(ts_item["score"]), 4)
            if pred:
                unit_meta["ocr_source"] = pred.source
                unit_meta["ocr_confidence"] = round(pred.confidence, 4)
            out_units.append(
                Unit(
                    id=uid,
                    document_id=doc_id,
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
        if pages_filled % 50 == 0:
            print(
                f"progress: checked={gapped_checked} filled_pages={pages_filled} "
                f"new_units={len(out_units)} ({time.monotonic() - t0:.1f}s)",
                flush=True,
            )

    if args.replace_unreviewed_gaps:
        conn.close()

    args.output.mkdir(parents=True, exist_ok=True)
    if args.replace_unreviewed_gaps:
        withdraw_db = args.output / "withdraw.sqlite"
        if withdraw_db.exists():
            withdraw_db.unlink()
        wdb = sqlite3.connect(withdraw_db)
        wdb.execute(f"CREATE TABLE units({','.join(WITHDRAW_COLUMNS)})")
        wdb.executemany(f"INSERT INTO units VALUES({','.join('?' * len(WITHDRAW_COLUMNS))})", withdraw_rows)
        wdb.commit()
        wdb.close()

    stamped_docs = cutter_meta.stamp_documents(
        list(docs_by_id.values()),
        cutter_meta.build_cutter_meta(
            "fill_honkoku_gaps",
            segmentation=PROPOSER,
            layout=True,
            features=("paper-sheet", "gutter", "nonchar-chroma", "line-support"),
        ),
    )
    tables.write(args.output / "documents.parquet", stamped_docs, Document)
    tables.write(args.output / "pages.parquet", out_pages, Page)
    tables.write(args.output / "lines.parquet", out_lines, Line)
    tables.write(args.output / "units.parquet", out_units, Unit)
    summary: dict[str, object] = {
        "scanned": scanned,
        "gapped_checked": gapped_checked,
        "pages_filled": pages_filled,
        "documents": len(docs_by_id),
        "new_units": len(out_units),
        "elapsed_s": round(time.monotonic() - t0, 2),
    }
    if args.replace_unreviewed_gaps:
        summary["withdrawn_crops"] = len(withdraw_rows)
    print(json.dumps(summary))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
