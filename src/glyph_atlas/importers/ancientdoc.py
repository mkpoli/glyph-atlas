"""Import historical Chinese woodblock pages from `ByteDance/AncientDoc` (CC0-1.0).

`ByteDance/AncientDoc` provides CC0-1.0 digitized woodblock spreads (primarily Harvard-Yenching
Library scans) across 14 classical categories alongside page-level OCR transcriptions in
`label.csv`. This importer downloads a chosen category (or all categories), detects character
boxes on GPU via `glyph_atlas.detect.Detector` (at 1.5× upscale with containment NMS), classifies
each crop via `glyph_atlas.classify.Classifier`, and aligns the column-ordered detections to the
page's `label.csv` transcription via dynamic programming with `align-v1` character equivalence.

Every detected box is preserved under the keep-all-cuts policy (寧濫毋缺):
- Boxes that align cleanly to `label.csv` (or high-confidence classifier top-1 on simplified-OCR
  pages so Traditional woodblock glyphs are not mislabelled as Simplified) are emitted as
  `Classification.IDENTIFIED`.
- Unmatched boxes (e.g. running-title margins, folio numbers, or low-confidence cuts) are kept as
  unlabelled (`unicode=None`, `Classification.UNIDENTIFIED` / `AMBIGUOUS`).
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import re
import urllib.parse
import urllib.request
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from PIL import Image

from .. import images, refs, tables
from ..classify import Classifier
from ..detect import Detector
from ..schema import (
    Box,
    Classification,
    Confidence,
    Document,
    Licence,
    Line,
    Page,
    Register,
    ReviewState,
    Rights,
    Script,
    Unit,
    UnitKind,
)
from .nom_ocr_data import is_standard_cjk
from .shadowscript import group_vertical_columns

DATASET_URL = "https://huggingface.co/datasets/ByteDance/AncientDoc"
HF_API_URL = "https://huggingface.co/api/datasets/ByteDance/AncientDoc"
PAGE_RE = re.compile(r"page_(\d+)\.png$")

SIMPLIFIED_MARKERS = frozenset("师国为书与义经传论说见长门马鸟鱼龙风车东来时")
TRADITIONAL_MARKERS = frozenset("師國爲書與義經傳論說見長門馬鳥魚龍風車東來時")


@dataclass(frozen=True)
class AlignedBox:
    box: Box
    det_score: float
    unicode: str | None
    text_source: str | None
    match_prob: float | None
    aligned: bool
    top1_char: str | None
    top1_prob: float


def is_simplified_dominant(text: str) -> bool:
    """Return True if OCR text predominantly uses Simplified Chinese forms."""
    sc = sum(1 for ch in text if ch in SIMPLIFIED_MARKERS)
    tc = sum(1 for ch in text if ch in TRADITIONAL_MARKERS)
    return sc > tc and sc >= 3


def suppress_contained(
    boxes: Sequence[tuple[Box, float]],
    containment: float = 0.75,
) -> list[tuple[Box, float]]:
    """Drop smaller boxes mostly contained inside a larger detected box."""
    kept: list[tuple[Box, float]] = []
    for i, (bi, si) in enumerate(boxes):
        ai = bi.w * bi.h
        if ai <= 0:
            continue
        dropped = False
        for j, (bj, _) in enumerate(boxes):
            if i == j:
                continue
            aj = bj.w * bj.h
            if aj <= ai:
                continue
            ix1 = max(bi.x, bj.x)
            iy1 = max(bi.y, bj.y)
            ix2 = min(bi.x + bi.w, bj.x + bj.w)
            iy2 = min(bi.y + bi.h, bj.y + bj.h)
            if ix2 > ix1 and iy2 > iy1 and ((ix2 - ix1) * (iy2 - iy1)) / ai >= containment:
                dropped = True
                break
        if not dropped:
            kept.append((bi, si))
    return kept


def align_boxes_to_ocr(
    ordered_boxes: Sequence[tuple[Box, float]],
    probs: np.ndarray,
    classes: Sequence[str],
    ocr_text: str,
    *,
    gap_box: float = -3.8,
    gap_char: float = -3.8,
    oov_score: float = -2.2,
    prob_floor: float = 1e-3,
    min_align_prob: float = 0.01,
    simp_clf_threshold: float = 0.65,
) -> list[AlignedBox]:
    """Globally align column-ordered detected boxes to page OCR text via DP."""
    n = len(ordered_boxes)
    if n == 0:
        return []

    cls_to_idx: dict[str, int] = {}
    idx_to_char: dict[int, str] = {}
    for idx, name in enumerate(classes):
        if name.startswith("U+"):
            ch = chr(int(name.removeprefix("U+"), 16))
            cls_to_idx[ch] = idx
            idx_to_char[idx] = ch

    top_idx = np.argmax(probs, axis=1)
    top_p = probs[np.arange(n), top_idx]

    ocr_chars = [ch for ch in ocr_text if is_standard_cjk(ch)]
    m = len(ocr_chars)
    simplified_page = is_simplified_dominant(ocr_text)

    if m == 0:
        results: list[AlignedBox] = []
        for i, (box, sc) in enumerate(ordered_boxes):
            t1_ch = idx_to_char.get(int(top_idx[i]))
            t1_p = float(top_p[i])
            results.append(
                AlignedBox(
                    box=box,
                    det_score=sc,
                    unicode=None,
                    text_source=None,
                    match_prob=None,
                    aligned=False,
                    top1_char=t1_ch,
                    top1_prob=t1_p,
                )
            )
        return results

    ocr_cands: list[list[int]] = []
    for ch in ocr_chars:
        eqs = refs.equivalents(ch, "align-v1")
        ocr_cands.append([cls_to_idx[e] for e in eqs if e in cls_to_idx])

    dp = np.full((n + 1, m + 1), -1e9, dtype=np.float32)
    bt = np.zeros((n + 1, m + 1), dtype=np.int8)  # 1=match, 2=skip_box, 3=skip_char
    dp[0, 0] = 0.0
    for i in range(1, n + 1):
        dp[i, 0] = i * gap_box
        bt[i, 0] = 2
    for j in range(1, m + 1):
        dp[0, j] = j * gap_char
        bt[0, j] = 3

    for i in range(1, n + 1):
        pi = probs[i - 1]
        row_prev = dp[i - 1]
        row_cur = dp[i]
        for j in range(1, m + 1):
            idxs = ocr_cands[j - 1]
            if idxs:
                p = float(sum(pi[k] for k in idxs))
                sc = math.log(max(p, prob_floor))
            else:
                sc = oov_score
            m_val = row_prev[j - 1] + sc
            b_val = row_prev[j] + gap_box
            c_val = row_cur[j - 1] + gap_char
            if m_val >= b_val and m_val >= c_val:
                row_cur[j] = m_val
                bt[i, j] = 1
            elif b_val >= c_val:
                row_cur[j] = b_val
                bt[i, j] = 2
            else:
                row_cur[j] = c_val
                bt[i, j] = 3

    matched_for_box: dict[int, tuple[str, float | None]] = {}
    i, j = n, m
    while i > 0 or j > 0:
        act = int(bt[i, j])
        if act == 1:
            idxs = ocr_cands[j - 1]
            p_val: float | None = float(sum(probs[i - 1, k] for k in idxs)) if idxs else None
            matched_for_box[i - 1] = (ocr_chars[j - 1], p_val)
            i -= 1
            j -= 1
        elif act == 2:
            i -= 1
        else:
            j -= 1

    results = []
    for idx_b, (box, sc) in enumerate(ordered_boxes):
        t1_ch = idx_to_char.get(int(top_idx[idx_b]))
        t1_p = float(top_p[idx_b])
        if idx_b in matched_for_box:
            ocr_ch, p_val = matched_for_box[idx_b]
            if simplified_page:
                # On simplified-OCR pages, avoid forcing a Simplified codepoint onto a Traditional woodblock glyph.
                if t1_ch and is_standard_cjk(t1_ch) and t1_p >= simp_clf_threshold:
                    chosen = t1_ch
                    results.append(
                        AlignedBox(
                            box=box,
                            det_score=sc,
                            unicode=f"U+{ord(chosen):04X}",
                            text_source=ocr_ch,
                            match_prob=t1_p,
                            aligned=True,
                            top1_char=t1_ch,
                            top1_prob=t1_p,
                        )
                    )
                elif ocr_ch not in SIMPLIFIED_MARKERS and (p_val is None or p_val >= min_align_prob):
                    results.append(
                        AlignedBox(
                            box=box,
                            det_score=sc,
                            unicode=f"U+{ord(ocr_ch):04X}",
                            text_source=ocr_ch,
                            match_prob=p_val,
                            aligned=True,
                            top1_char=t1_ch,
                            top1_prob=t1_p,
                        )
                    )
                else:
                    results.append(
                        AlignedBox(
                            box=box,
                            det_score=sc,
                            unicode=None,
                            text_source=ocr_ch,
                            match_prob=p_val,
                            aligned=False,
                            top1_char=t1_ch,
                            top1_prob=t1_p,
                        )
                    )
            else:
                if p_val is None or p_val >= min_align_prob:
                    results.append(
                        AlignedBox(
                            box=box,
                            det_score=sc,
                            unicode=f"U+{ord(ocr_ch):04X}",
                            text_source=ocr_ch,
                            match_prob=p_val,
                            aligned=True,
                            top1_char=t1_ch,
                            top1_prob=t1_p,
                        )
                    )
                else:
                    results.append(
                        AlignedBox(
                            box=box,
                            det_score=sc,
                            unicode=None,
                            text_source=ocr_ch,
                            match_prob=p_val,
                            aligned=False,
                            top1_char=t1_ch,
                            top1_prob=t1_p,
                        )
                    )
        else:
            results.append(
                AlignedBox(
                    box=box,
                    det_score=sc,
                    unicode=None,
                    text_source=None,
                    match_prob=None,
                    aligned=False,
                    top1_char=t1_ch,
                    top1_prob=t1_p,
                )
            )
    return results


def fetch_hf_file_map(cache_path: Path) -> dict[tuple[str, str], str]:
    """Fetch (and cache) the mapping from `(category, book+page_N.png)` to HF rfilename."""
    if cache_path.exists():
        data = json.loads(cache_path.read_text(encoding="utf-8"))
    else:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(HF_API_URL, timeout=60) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        cache_path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    by_key: dict[tuple[str, str], str] = {}
    for sibling in data.get("siblings") or []:
        rf = str(sibling.get("rfilename") or "")
        if not rf.endswith(".png"):
            continue
        parts = rf.split("/")
        if len(parts) >= 3:
            cat, book, fname = parts[-3], parts[-2], parts[-1]
            by_key[(cat, book + fname)] = rf
    return by_key


def import_ancientdoc(
    label_csv: Path,
    source_yaml: Path,
    image_dir: Path,
    output_dir: Path,
    *,
    category: str | None = None,
    detector_onnx: Path = Path("models/detector/artifacts/detector.onnx"),
    classifier_onnx: Path = Path("models/classifier/artifacts/classifier.onnx"),
    scale: float = 1.5,
    cache_root: Path | None = None,
    register_images: bool = True,
    file_map: dict[tuple[str, str], str] | None = None,
    detector: Any | None = None,
    classifier: Any | None = None,
    limit: int | None = None,
) -> dict[str, int]:
    """Download, detect, classify, align, and write a ByteDance/AncientDoc category corpus."""
    source = yaml.safe_load(source_yaml.read_text(encoding="utf-8"))
    source_id = str(source["id"])
    unit_prefix = str(source.get("prefix") or source_id)
    target_category = category or source.get("category")
    works_meta: dict[str, dict[str, Any]] = dict(source.get("works") or {})

    rights = Rights(
        licence=Licence(source.get("licence") or "CC0-1.0"),
        attribution=str(source.get("attribution") or "ByteDance/AncientDoc (CC0 1.0)"),
        url=DATASET_URL,
    )

    with label_csv.open(encoding="utf-8-sig", newline="") as f:
        all_rows = list(csv.DictReader(f))
    rows = [r for r in all_rows if not target_category or r.get("type") == target_category]
    if limit is not None:
        rows = rows[:limit]

    fmap = file_map if file_map is not None else fetch_hf_file_map(label_csv.parent / "hf_files.json")
    det = detector if detector is not None else Detector(detector_onnx, score=0.02, nms=0.2)
    clf = classifier if classifier is not None else Classifier(classifier_onnx)

    rows_by_book: dict[str, list[tuple[int, dict[str, str], str]]] = defaultdict(list)
    for row in rows:
        name = str(row.get("name") or "")
        cat = str(row.get("type") or "")
        rf = fmap.get((cat, name))
        if not rf:
            continue
        m = PAGE_RE.search(name)
        page_no = int(m.group(1)) if m else 0
        book_name = name[: m.start()] if m else name
        rows_by_book[book_name].append((page_no, row, rf))

    documents: list[Document] = []
    pages: list[Page] = []
    lines: list[Line] = []
    units: list[Unit] = []
    labelled = 0
    unlabelled = 0

    for book_name in sorted(rows_by_book):
        wmeta = works_meta.get(book_name, {})
        short_id = str(wmeta.get("short_id") or book_name)
        doc_id = f"{source_id}:{short_id}"
        title = str(wmeta.get("title") or f"{book_name}（AncientDoc）")

        documents.append(
            Document(
                id=doc_id,
                title=title,
                source_refs={source_id: book_name, "dataset": DATASET_URL},
                holder=str(source.get("holder") or "Harvard-Yenching Library / ByteDance AncientDoc"),
                production=str(source.get("production") or "printed/woodblock"),
                origin=str(source.get("origin") or "china"),
                genre=list(wmeta.get("genre") or source.get("genre") or ["literature"]),
                text_register=Register(source.get("register") or "kanbun"),
                image_kind="flat-reproduction",
                image_rights=rights,
                text_rights=rights,
                meta={"ancientdoc_category": target_category or "", "ancientdoc_book": book_name},
            )
        )

        book_dir = image_dir / short_id
        book_dir.mkdir(parents=True, exist_ok=True)

        book_rows = sorted(rows_by_book[book_name], key=lambda item: item[0])
        for seq, (page_no, row, rf) in enumerate(book_rows):
            img_path = book_dir / f"p{page_no:04d}.jpg"
            page_url = f"{DATASET_URL}/resolve/main/{urllib.parse.quote(rf)}"
            if not img_path.exists():
                tmp_png = book_dir / f"p{page_no:04d}.png.tmp"
                for attempt in range(3):
                    try:
                        with urllib.request.urlopen(page_url, timeout=30) as resp:
                            tmp_png.write_bytes(resp.read())
                        break
                    except OSError:
                        if attempt == 2:
                            raise
                with Image.open(tmp_png) as im_src:
                    im_src.convert("RGB").save(img_path, format="JPEG", quality=92)
                tmp_png.unlink(missing_ok=True)

            with Image.open(img_path) as im_raw:
                im = im_raw.convert("RGB")
                iw, ih = im.size

            if register_images:
                images.register(img_path, page_url, root=cache_root, width=iw, height=ih)

            page_id = f"{source_id}:{short_id}:p{page_no:04d}"
            pages.append(
                Page(
                    id=page_id,
                    document_id=doc_id,
                    seq=seq,
                    canvas=None,
                    image=page_url,
                    width=iw,
                    height=ih,
                    image_kind="flat-reproduction",
                    meta={"ancientdoc_book": book_name, "ancientdoc_page": page_no},
                )
            )

            det_img = (
                im.resize((round(iw * scale), round(ih * scale)), Image.Resampling.BICUBIC)
                if scale != 1.0
                else im
            )
            raw_boxes = det.boxes(det_img)
            scaled_boxes: list[tuple[Box, float]] = []
            for b, sc in raw_boxes:
                x1 = max(0, min(iw - 1, round(b.x / scale)))
                y1 = max(0, min(ih - 1, round(b.y / scale)))
                x2 = max(0, min(iw, round((b.x + b.w) / scale)))
                y2 = max(0, min(ih, round((b.y + b.h) / scale)))
                if x2 - x1 >= 4 and y2 - y1 >= 4:
                    scaled_boxes.append((Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1), float(sc)))
            kept = suppress_contained(scaled_boxes)
            if not kept:
                continue

            cols = group_vertical_columns([(sc, b) for b, sc in kept])
            ordered_boxes = [(b, sc) for col in cols for sc, b in col]
            crops = [im.crop((b.x, b.y, b.x + b.w, b.y + b.h)) for b, _ in ordered_boxes]
            probs = clf.probabilities_many(crops)
            aligned = align_boxes_to_ocr(
                ordered_boxes,
                probs,
                clf.classes,
                str(row.get("OCR") or ""),
            )

            # Re-slice aligned results back into their original columns
            cursor = 0
            for col_idx, col in enumerate(cols):
                col_aligned = aligned[cursor : cursor + len(col)]
                cursor += len(col)
                if not col_aligned:
                    continue
                lx1 = min(a.box.x for a in col_aligned)
                ly1 = min(a.box.y for a in col_aligned)
                lx2 = max(a.box.x + a.box.w for a in col_aligned)
                ly2 = max(a.box.y + a.box.h for a in col_aligned)
                line_id = f"{unit_prefix}:{short_id}:p{page_no:04d}:l{col_idx:03d}"
                line_text = "".join(a.text_source or "" for a in col_aligned)
                line_units: list[Unit] = []

                for char_idx, a in enumerate(col_aligned):
                    meta: dict[str, Any] = {
                        "ancientdoc_book": book_name,
                        "ancientdoc_page": page_no,
                        "det_score": round(a.det_score, 4),
                    }
                    if a.top1_char:
                        meta["clf_top1"] = a.top1_char
                        meta["clf_top1_p"] = round(a.top1_prob, 4)

                    if a.unicode is not None:
                        labelled += 1
                        classification = Classification.IDENTIFIED
                        ch_char = chr(int(a.unicode.removeprefix("U+"), 16))
                        script = refs.script_of(ch_char)
                        if script is Script.UNKNOWN:
                            script = Script.HAN
                    else:
                        unlabelled += 1
                        meta["low_confidence"] = True
                        classification = (
                            Classification.AMBIGUOUS if a.text_source else Classification.UNIDENTIFIED
                        )
                        script = Script.HAN

                    line_units.append(
                        Unit(
                            id=f"{line_id}:{char_idx}",
                            document_id=doc_id,
                            page_id=page_id,
                            line_id=line_id,
                            seq=char_idx,
                            box=a.box,
                            kind=UnitKind.CHAR,
                            granularity="char",
                            text_source=a.text_source,
                            unicode=a.unicode,
                            classification=classification,
                            script=script,
                            method="detect-align",
                            confidence=Confidence(
                                score=a.match_prob if a.match_prob is not None else a.det_score,
                                detection=a.det_score,
                                text=a.match_prob,
                                model="detector+classifier+ancientdoc-ocr",
                            ),
                            review=ReviewState.MACHINE,
                            upstream={"source": source_id, "book": book_name, "page": str(page_no)},
                            active=True,
                            meta=meta,
                        )
                    )

                lines.append(
                    Line(
                        id=line_id,
                        page_id=page_id,
                        seq=col_idx,
                        box=Box(x=lx1, y=ly1, w=lx2 - lx1, h=ly2 - ly1),
                        vertical=True,
                        role="main",
                        text_raw=line_text,
                        text=line_text,
                        match_method="ancientdoc-align",
                        meta={"ancientdoc_book": book_name, "ancientdoc_page": page_no},
                    )
                )
                units.extend(line_units)

    output_dir.mkdir(parents=True, exist_ok=True)
    tables.write(output_dir / "documents.parquet", documents, Document)
    tables.write(output_dir / "pages.parquet", pages, Page)
    tables.write(output_dir / "lines.parquet", lines, Line)
    tables.write(output_dir / "units.parquet", units, Unit)
    return {
        "documents": len(documents),
        "pages": len(pages),
        "lines": len(lines),
        "units": len(units),
        "labelled": labelled,
        "unlabelled": unlabelled,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import a ByteDance/AncientDoc category corpus.")
    parser.add_argument("--label-csv", type=Path, default=Path("cache/ancientdoc/label.csv"))
    parser.add_argument("--source-yaml", type=Path, required=True)
    parser.add_argument("--image-dir", type=Path, default=Path("cache/ancientdoc/pages"))
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--category", type=str, default=None)
    parser.add_argument("--scale", type=float, default=1.5)
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--no-register", action="store_true")
    args = parser.parse_args(argv)
    stats = import_ancientdoc(
        label_csv=args.label_csv,
        source_yaml=args.source_yaml,
        image_dir=args.image_dir,
        output_dir=args.output_dir,
        category=args.category,
        scale=args.scale,
        register_images=not args.no_register,
        limit=args.limit,
    )
    print(stats)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
