"""Hybrid OCR and crop-to-line alignment for movable-type (`printed/type`) books.

Combines line-level OCR (NDL OCR-Lite 2.0, which preserves Meiji/Taishō kyūjitai and
vertical layout) with single-crop recognition (PaddleOCR PP-OCRv6 via RapidOCR) in a
visual-anchored dynamic-programming aligner:

1. Line-level OCR reads full vertical/horizontal text lines in context.
2. Single-crop recognition scores each existing character crop, anchoring the DP
   alignment so indented/spaced/tabular lines do not drift off-by-one, and correcting
   rare single-character line-OCR typos when single-crop confidence is very high.
3. Uncovered crops outside detected text lines (such as bracket diagrams or tables)
   fall back to high-confidence single-crop recognition.
4. Existing labels on the page act as anchors and are never overwritten.
5. Every cut is kept (寧濫毋缺): crops that cannot be read confidently remain unlabeled.
"""

from __future__ import annotations

import itertools
import json
import os
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any, ClassVar

import numpy as np
from PIL import Image


@dataclass(frozen=True)
class OcrLine:
    """One detected text line from a page-level OCR engine."""

    x1: float
    y1: float
    x2: float
    y2: float
    text: str
    vertical: bool = True
    confidence: float = 1.0

    @property
    def width(self) -> float:
        return max(1.0, self.x2 - self.x1)

    @property
    def height(self) -> float:
        return max(1.0, self.y2 - self.y1)


@dataclass(frozen=True)
class CropItem:
    """Minimal crop geometry and optional existing label for alignment."""

    id: str
    x: float
    y: float
    w: float
    h: float
    label: str | None = None

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0


@dataclass(frozen=True)
class CropPrediction:
    """Predicted grapheme for a single crop."""

    crop_id: str
    grapheme: str
    source: str  # "line", "line+single", or "single"
    confidence: float


def is_han_or_kana(ch: str) -> bool:
    """Return True if `ch` is a single Han ideograph, kana, or CJK/kana iteration mark."""
    if len(ch) != 1:
        return False
    cp = ord(ch)
    return (
        0x3041 <= cp <= 0x3096  # Hiragana
        or 0x30A1 <= cp <= 0x30FA  # Katakana
        or 0x309D <= cp <= 0x309E  # Hiragana iteration marks (ゝ, ゞ)
        or 0x30FD <= cp <= 0x30FE  # Katakana iteration marks (ヽ, ヾ)
        or cp == 0x3005  # 々
        or 0x4E00 <= cp <= 0x9FFF  # CJK Unified Ideographs
        or 0x3400 <= cp <= 0x4DBF  # CJK Extension A
        or 0x20000 <= cp <= 0x323AF  # CJK Extensions B–I
        or 0xF900 <= cp <= 0xFAFF  # CJK Compatibility Ideographs
        or 0x1B000 <= cp <= 0x1B16F  # Kana Supplement / Hentaigana
    )


def crops_from_bundle(bundle_crops: Sequence[dict[str, Any]]) -> list[CropItem]:
    """Convert published page-bundle crop dicts into `CropItem` records in image coordinates."""
    out: list[CropItem] = []
    for c in bundle_crops:
        b = c.get("box")
        if not b or b.get("w", 0) <= 0 or b.get("h", 0) <= 0:
            continue
        sx, sy = (c.get("source_scale") or [1.0, 1.0])[:2]
        label = (c.get("label") or "").strip() or None
        out.append(
            CropItem(
                id=str(c["id"]),
                x=float(b["x"]) * float(sx),
                y=float(b["y"]) * float(sy),
                w=float(b["w"]) * float(sx),
                h=float(b["h"]) * float(sy),
                label=label,
            )
        )
    return out


def assign_crops_to_lines(
    crops: Sequence[CropItem],
    lines: Sequence[OcrLine],
    *,
    min_cross_ratio: float = 0.52,
) -> dict[int, list[CropItem]]:
    """Assign each crop to its best-matching OCR line, excluding tiny ruby/interlinear crops."""
    line_crops: dict[int, list[CropItem]] = {i: [] for i in range(len(lines))}
    for crop in crops:
        best_idx: int | None = None
        best_dist = float("inf")
        for idx, line in enumerate(lines):
            pad_x = max(15.0, line.width * (0.25 if line.vertical else 0.05))
            pad_y = max(15.0, line.height * (0.05 if line.vertical else 0.25))
            if not (
                line.x1 - pad_x <= crop.cx <= line.x2 + pad_x
                and line.y1 - pad_y <= crop.cy <= line.y2 + pad_y
            ):
                continue
            cross_dim = crop.w if line.vertical else crop.h
            along_dim = crop.h if line.vertical else crop.w
            line_cross = line.width if line.vertical else line.height
            # Exclude tiny furigana/ruby boxes (small in both dimensions) while keeping thin main-line kana like し/り.
            if line_cross > 0 and cross_dim < min_cross_ratio * line_cross and along_dim < min_cross_ratio * line_cross:
                continue
            dist = abs(crop.cx - (line.x1 + line.x2) / 2.0) if line.vertical else abs(crop.cy - (line.y1 + line.y2) / 2.0)
            if dist < best_dist:
                best_dist = dist
                best_idx = idx
        if best_idx is not None:
            line_crops[best_idx].append(crop)

    for idx, line in enumerate(lines):
        if len(line_crops[idx]) >= 3:
            # Guard only against tiny sub-glyph specks (small in both dimensions),
            # keeping narrow full-height kana (く, し, り, い) and thin horizontal strokes (一).
            med_cross = median(c.w if line.vertical else c.h for c in line_crops[idx])
            line_crops[idx] = [
                c for c in line_crops[idx] if max(c.w, c.h) >= 0.45 * med_cross
            ]
        line_crops[idx].sort(key=lambda c: c.cy if line.vertical else c.cx)
    return line_crops


def align_line_crops(
    line: OcrLine,
    crops: Sequence[CropItem],
    single_preds: dict[str, tuple[str, float]],
    *,
    use_existing_anchors: bool = True,
    single_override_threshold: float = 0.97,
) -> list[CropPrediction]:
    """Align sorted crops in one OCR line to `line.text` using visual-anchored DP."""
    text = line.text.strip()
    m, n = len(crops), len(text)
    if m == 0 or n == 0:
        return []

    inf = 1e9
    dp = [[inf] * (n + 1) for _ in range(m + 1)]
    bt: list[list[str | None]] = [[None] * (n + 1) for _ in range(m + 1)]
    dp[0][0] = 0.0
    span = line.height if line.vertical else line.width
    origin = line.y1 if line.vertical else line.x1

    for j in range(m + 1):
        for k in range(n + 1):
            base = dp[j][k]
            if base >= inf:
                continue
            if j < m and k < n:
                crop = crops[j]
                ch = text[k]
                pos_c = ((crop.cy if line.vertical else crop.cx) - origin) / span
                pos_t = (k + 0.5) / n
                spatial = min(2.0, abs(pos_c - pos_t) * n * 0.25)

                stxt, ssc = single_preds.get(crop.id, ("", 0.0))
                if stxt == ch:
                    vis = -2.0 * max(0.5, ssc)
                elif ch in stxt and len(stxt) <= 2:
                    vis = -0.5
                elif ssc >= 0.85 and is_han_or_kana(stxt):
                    vis = 1.5
                else:
                    vis = 0.2

                anchor = 0.0
                if use_existing_anchors and crop.label:
                    anchor = -3.0 if crop.label == ch else 1.5

                cost = spatial + vis + anchor
                if base + cost < dp[j + 1][k + 1]:
                    dp[j + 1][k + 1] = base + cost
                    bt[j + 1][k + 1] = "M"
            if j < m and base + 0.8 < dp[j + 1][k]:
                dp[j + 1][k] = base + 0.8
                bt[j + 1][k] = "SC"
            if k < n and base + 0.8 < dp[j][k + 1]:
                dp[j][k + 1] = base + 0.8
                bt[j][k + 1] = "ST"

    preds: list[CropPrediction] = []
    j, k = m, n
    while j > 0 or k > 0:
        op = bt[j][k]
        if op == "M":
            crop = crops[j - 1]
            ch = text[k - 1]
            stxt, ssc = single_preds.get(crop.id, ("", 0.0))
            chosen = ch
            source = "line"
            conf = float(line.confidence)
            # Correct rare single-char line-OCR typos when single-crop recognizer is near-certain.
            if (
                stxt != ch
                and ssc >= single_override_threshold
                and is_han_or_kana(stxt)
            ):
                chosen = stxt
                source = "line+single"
                conf = ssc
            elif stxt == ch:
                conf = max(conf, ssc)
            if is_han_or_kana(chosen):
                preds.append(CropPrediction(crop_id=crop.id, grapheme=chosen, source=source, confidence=conf))
            j -= 1
            k -= 1
        elif op == "SC":
            j -= 1
        else:
            k -= 1
    preds.reverse()
    return preds


def align_page_crops(
    crops: Sequence[CropItem],
    lines: Sequence[OcrLine],
    single_preds: dict[str, tuple[str, float]],
    *,
    use_existing_anchors: bool = True,
    single_fallback_threshold: float = 0.80,
    single_override_threshold: float = 0.97,
) -> dict[str, CropPrediction]:
    """Produce predicted graphemes for crops on a page using line alignment + single-crop fallback."""
    line_crops = assign_crops_to_lines(crops, lines)
    assigned: dict[str, CropPrediction] = {}
    for idx, line in enumerate(lines):
        for pred in align_line_crops(
            line,
            line_crops[idx],
            single_preds,
            use_existing_anchors=use_existing_anchors,
            single_override_threshold=single_override_threshold,
        ):
            assigned[pred.crop_id] = pred

    for crop in crops:
        if crop.id in assigned:
            continue
        stxt, ssc = single_preds.get(crop.id, ("", 0.0))
        if is_han_or_kana(stxt) and ssc >= single_fallback_threshold:
            assigned[crop.id] = CropPrediction(
                crop_id=crop.id,
                grapheme=stxt,
                source="single",
                confidence=ssc,
            )
    return assigned


def parse_ndlocr_json(data: dict[str, Any]) -> list[OcrLine]:
    """Parse one `ndlocr-lite` JSON output file into `OcrLine` objects."""
    contents = data.get("contents") or []
    raw_lines = contents[0] if contents and isinstance(contents[0], list) else []
    lines: list[OcrLine] = []
    for item in raw_lines:
        pts = item.get("boundingBox") or []
        if not pts:
            continue
        xs = [float(p[0]) for p in pts]
        ys = [float(p[1]) for p in pts]
        text = str(item.get("text") or "").strip()
        if not text:
            continue
        lines.append(
            OcrLine(
                x1=min(xs),
                y1=min(ys),
                x2=max(xs),
                y2=max(ys),
                text=text,
                vertical=str(item.get("isVertical", "true")).lower() == "true",
                confidence=float(item.get("confidence") or 0.0),
            )
        )
    return lines


def run_ndlocr_lite_batch(
    image_paths: Sequence[Path],
    *,
    ndlocr_bin: str = "ndlocr-lite",
    cache_dir: Path | None = None,
    batch_size: int = 25,
) -> dict[Path, list[OcrLine]]:
    """Run `ndlocr-lite` in bounded chunks over page images and return parsed lines per image path."""
    if not image_paths:
        return {}
    unique_paths = list(dict.fromkeys(Path(p).resolve() for p in image_paths))
    results: dict[Path, list[OcrLine]] = {}
    missing: list[Path] = []

    if cache_dir is not None:
        cache_dir.mkdir(parents=True, exist_ok=True)
        for p in unique_paths:
            jf = cache_dir / f"{p.stem}.json"
            if jf.exists():
                results[p] = parse_ndlocr_json(json.loads(jf.read_text(encoding="utf-8")))
            else:
                missing.append(p)
    else:
        missing = unique_paths

    chunk_sz = max(1, batch_size)
    for start in range(0, len(missing), chunk_sz):
        chunk = missing[start : start + chunk_sz]
        with tempfile.TemporaryDirectory(prefix="ndlocr-batch-") as tmp:
            tmp_path = Path(tmp)
            in_dir = tmp_path / "imgs"
            out_dir = cache_dir if cache_dir is not None else tmp_path / "out"
            in_dir.mkdir(parents=True, exist_ok=True)
            out_dir.mkdir(parents=True, exist_ok=True)
            for p in chunk:
                link = in_dir / p.name
                if not link.exists():
                    os.symlink(p, link)
            subprocess.run(
                [ndlocr_bin, "--sourcedir", str(in_dir), "--output", str(out_dir)],
                check=True,
            )
            for p in chunk:
                jf = out_dir / f"{p.stem}.json"
                if jf.exists():
                    results[p] = parse_ndlocr_json(json.loads(jf.read_text(encoding="utf-8")))
                else:
                    results[p] = []

    return {Path(p): results.get(Path(p).resolve(), []) for p in image_paths}


class RapidCropRecognizer:
    """Batched single-crop recognizer backed by RapidOCR (PP-OCRv6 medium by default)."""

    def __init__(
        self,
        *,
        use_cuda: bool = True,
        ocr_version: str = "PP-OCRv6",
        model_type: str = "medium",
    ) -> None:
        from rapidocr import ModelType, OCRVersion, RapidOCR

        ver_map = {
            "PP-OCRv5": OCRVersion.PPOCRV5,
            "PP-OCRv6": OCRVersion.PPOCRV6,
        }
        type_map = {
            "mobile": ModelType.MOBILE,
            "server": ModelType.SERVER,
            "tiny": ModelType.TINY,
            "small": ModelType.SMALL,
            "medium": ModelType.MEDIUM,
        }
        self._engine = RapidOCR(
            params={
                "Global.use_det": False,
                "Global.use_cls": False,
                "Global.use_rec": True,
                "Rec.ocr_version": ver_map[ocr_version],
                "Rec.model_type": type_map[model_type],
                "EngineConfig.onnxruntime.use_cuda": use_cuda,
            }
        )

    def recognize_crops(
        self,
        image: Image.Image,
        crops: Sequence[CropItem],
        *,
        pad: int = 4,
    ) -> dict[str, tuple[str, float]]:
        """Recognize every crop on `image` in a single batched pass."""
        if not crops:
            return {}
        rgb = image.convert("RGB")
        iw, ih = rgb.size
        patches: list[np.ndarray] = []
        valid_ids: list[str] = []
        for c in crops:
            x1 = max(0, int(c.x) - pad)
            y1 = max(0, int(c.y) - pad)
            x2 = min(iw, int(c.x + c.w) + pad)
            y2 = min(ih, int(c.y + c.h) + pad)
            if x2 <= x1 or y2 <= y1:
                continue
            patches.append(np.asarray(rgb.crop((x1, y1, x2, y2)))[:, :, ::-1])
            valid_ids.append(c.id)
        if not patches:
            return {}
        out = self._engine.recognize_txt(patches)
        txts = out.txts or []
        scores = out.scores or []
        return {
            cid: ((txt or "").strip(), float(sc))
            for cid, txt, sc in zip(valid_ids, txts, scores)
        }


def cut_line_characters(
    gray: np.ndarray,
    line: OcrLine,
    *,
    pad: int = 2,
) -> list[tuple[int, int, int, int]]:
    """Segment every character inside a movable-type `OcrLine` via 1D ink projection.

    Returns `(x, y, w, h)` boxes in page coordinates with zero area/aspect drop gates
    so thin strokes (`一`) and narrow kana (`く`, `し`, `り`) are always preserved.
    """
    ih, iw = gray.shape[:2]
    x1 = max(0, min(iw - 1, round(line.x1) - pad))
    y1 = max(0, min(ih - 1, round(line.y1) - pad))
    x2 = max(x1 + 1, min(iw, round(line.x2) + pad))
    y2 = max(y1 + 1, min(ih, round(line.y2) + pad))
    strip = gray[y1:y2, x1:x2]
    if strip.size == 0:
        return []

    bg = float(np.percentile(strip, 85))
    thresh = max(30.0, bg - 40.0)
    mask = strip < thresh
    if not mask.any():
        return []

    proj = mask.sum(axis=1) if line.vertical else mask.sum(axis=0)
    span_len = len(proj)
    line_cross = line.width if line.vertical else line.height
    n_chars = len(line.text.strip())
    est_pitch = (span_len / n_chars) if n_chars >= 2 else line_cross
    pitch = max(12.0, min(line_cross * 1.35, est_pitch))

    # 1. Extract contiguous non-zero ink runs along the reading axis.
    runs: list[list[int]] = []
    in_run = False
    start = 0
    for idx, val in enumerate(proj):
        if val > 0 and not in_run:
            start = idx
            in_run = True
        elif val == 0 and in_run:
            runs.append([start, idx])
            in_run = False
    if in_run:
        runs.append([start, span_len])
    if not runs:
        return []

    # 2. Merge top-bottom (or left-right) split radicals (e.g. 二, 三, 艹+早, 宀+子) within one glyph pitch.
    merged: list[list[int]] = [runs[0]]
    for s, e in runs[1:]:
        prev_s, prev_e = merged[-1]
        gap = s - prev_e
        combined = e - prev_s
        if combined <= 0.92 * pitch and gap <= max(6.0, 0.28 * pitch):
            merged[-1][1] = e
        else:
            merged.append([s, e])

    # 3. Split rare touching consecutive glyphs at the ink valley nearest expected pitch boundaries.
    segments: list[tuple[int, int]] = []
    for s, e in merged:
        length = e - s
        if length >= 1.55 * pitch:
            k = max(2, round(length / pitch))
            cuts = [s]
            for i in range(1, k):
                target = s + (length * i) / k
                lo = max(cuts[-1] + 4, round(target - 0.3 * (length / k)))
                hi = min(e - 4, round(target + 0.3 * (length / k)))
                if hi > lo:
                    best = lo + int(np.argmin(proj[lo:hi]))
                    cuts.append(best)
            cuts.append(e)
            for a, b in itertools.pairwise(cuts):
                if b > a:
                    segments.append((a, b))
        else:
            segments.append((s, e))

    # 4. Tightly bound each segment in 2D image coordinates.
    boxes: list[tuple[int, int, int, int]] = []
    for s, e in segments:
        sub = mask[s:e, :] if line.vertical else mask[:, s:e]
        if not sub.any():
            continue
        ys_nz = np.flatnonzero(sub.any(axis=1))
        xs_nz = np.flatnonzero(sub.any(axis=0))
        if ys_nz.size == 0 or xs_nz.size == 0:
            continue
        if line.vertical:
            # Trim stray edge bleed from an adjacent column when a line box is slightly wide.
            cross_span = int(xs_nz[-1]) - int(xs_nz[0]) + 1
            if cross_span > 1.35 * pitch:
                col_mask = sub.any(axis=0)
                center = sub.shape[1] / 2.0
                c_runs: list[tuple[int, int]] = []
                in_c = False
                cs = 0
                for ci, val in enumerate(col_mask):
                    if val and not in_c:
                        cs = ci
                        in_c = True
                    elif not val and in_c:
                        c_runs.append((cs, ci - 1))
                        in_c = False
                if in_c:
                    c_runs.append((cs, len(col_mask) - 1))
                # Keep runs within 0.65 * pitch of the run closest to the line center.
                if len(c_runs) > 1:
                    anchor = min(c_runs, key=lambda r: abs((r[0] + r[1]) / 2.0 - center))
                    ac = (anchor[0] + anchor[1]) / 2.0
                    kept_runs = [r for r in c_runs if abs((r[0] + r[1]) / 2.0 - ac) <= 0.65 * pitch]
                    if kept_runs:
                        xs_nz = np.array([kept_runs[0][0], kept_runs[-1][1]])
            bx1 = max(0, x1 + int(xs_nz[0]) - pad)
            by1 = max(0, y1 + s + int(ys_nz[0]) - pad)
            bx2 = min(iw, x1 + int(xs_nz[-1]) + 1 + pad)
            by2 = min(ih, y1 + s + int(ys_nz[-1]) + 1 + pad)
        else:
            bx1 = max(0, x1 + s + int(xs_nz[0]) - pad)
            by1 = max(0, y1 + int(ys_nz[0]) - pad)
            bx2 = min(iw, x1 + s + int(xs_nz[-1]) + 1 + pad)
            by2 = min(ih, y1 + int(ys_nz[-1]) + 1 + pad)
        bw, bh = bx2 - bx1, by2 - by1
        if max(bw, bh) < 6 or min(bw, bh) < 3:
            continue
        boxes.append((bx1, by1, bw, bh))
    return boxes


def _box_iou_and_overlap(a: tuple[float, float, float, float], b: tuple[float, float, float, float]) -> tuple[float, float]:
    ax1, ay1, aw, ah = a
    bx1, by1, bw, bh = b
    ix1 = max(ax1, bx1)
    iy1 = max(ay1, by1)
    ix2 = min(ax1 + aw, bx1 + bw)
    iy2 = min(ay1 + ah, by1 + bh)
    if ix2 <= ix1 or iy2 <= iy1:
        return 0.0, 0.0
    inter = (ix2 - ix1) * (iy2 - iy1)
    area_a = max(1.0, aw * ah)
    area_b = max(1.0, bw * bh)
    union = area_a + area_b - inter
    return inter / max(1.0, union), inter / min(area_a, area_b)


def cut_typeset_page(
    image: Image.Image,
    lines: Sequence[OcrLine],
    existing_boxes: Sequence[tuple[float, float, float, float]] = (),
) -> list[tuple[int, int, int, int]]:
    """Cut all non-overlapping missing characters across all OCR lines on a typeset page."""
    gray = np.asarray(image.convert("L"), dtype=np.uint8)
    selected: list[tuple[int, int, int, int]] = []
    for line in lines:
        for box in cut_line_characters(gray, line):
            if any(
                iou >= 0.15 or ov >= 0.35
                for eb in existing_boxes
                for iou, ov in (_box_iou_and_overlap(box, eb),)
            ):
                continue
            if any(
                iou >= 0.30 or ov >= 0.50
                for sb in selected
                for iou, ov in (_box_iou_and_overlap(box, sb),)
            ):
                continue
            selected.append(box)
    return selected


class AtlasCropClassifier:
    """Single-crop recognizer backed by Glyph Atlas's local ConvNeXt ONNX classifier."""

    def __init__(self, model_path: Path | None = None) -> None:
        from . import classify

        path = model_path or Path(__file__).resolve().parents[2] / "models/classifier/artifacts/classifier.onnx"
        self._clf = classify.Classifier(path)

    def recognize_crops(
        self,
        image: Image.Image,
        crops: Sequence[CropItem],
        *,
        pad: int = 4,
    ) -> dict[str, tuple[str, float]]:
        if not crops:
            return {}
        rgb = image.convert("RGB")
        iw, ih = rgb.size
        patches: list[Image.Image] = []
        valid_ids: list[str] = []
        for c in crops:
            x1 = max(0, int(c.x) - pad)
            y1 = max(0, int(c.y) - pad)
            x2 = min(iw, int(c.x + c.w) + pad)
            y2 = min(ih, int(c.y + c.h) + pad)
            if x2 <= x1 or y2 <= y1:
                continue
            patches.append(rgb.crop((x1, y1, x2, y2)))
            valid_ids.append(c.id)
        if not patches:
            return {}
        out: dict[str, tuple[str, float]] = {}
        probs = self._clf.probabilities_many(patches)
        classes = self._clf.classes
        other = self._clf.other
        for cid, row in zip(valid_ids, probs):
            # Pick highest-probability class excluding the abstention class ("other").
            order = np.argsort(row)[::-1]
            for idx in order[:3]:
                cp = classes[int(idx)]
                if cp == other:
                    continue
                try:
                    ch = chr(int(cp.removeprefix("U+"), 16))
                    out[cid] = (ch, float(row[int(idx)]))
                    break
                except ValueError:
                    continue
        return out


class EnsembleCropRecognizer:
    """Combine multiple single-crop recognizers, preferring Han/kana consensus over non-CJK noise."""

    def __init__(self, recognizers: Sequence[Any]) -> None:
        self._recognizers = list(recognizers)

    def recognize_crops(
        self,
        image: Image.Image,
        crops: Sequence[CropItem],
        *,
        pad: int = 4,
    ) -> dict[str, tuple[str, float]]:
        all_preds = [r.recognize_crops(image, crops, pad=pad) for r in self._recognizers]
        merged: dict[str, tuple[str, float]] = {}
        for c in crops:
            cands = [p[c.id] for p in all_preds if c.id in p and p[c.id][0]]
            if not cands:
                continue
            cjk = [(t, s) for t, s in cands if is_han_or_kana(t)]
            if cjk:
                # Boost consensus when two recognizers agree on the same Han/kana glyph.
                scores_by_ch: dict[str, list[float]] = {}
                for t, s in cjk:
                    scores_by_ch.setdefault(t, []).append(s)
                best_ch, best_sc = max(
                    ((ch, min(0.999, max(ss) + 0.08 * (len(ss) - 1))) for ch, ss in scores_by_ch.items()),
                    key=lambda kv: kv[1],
                )
                merged[c.id] = (best_ch, best_sc)
            else:
                merged[c.id] = max(cands, key=lambda kv: kv[1])
        return merged


class PaddleOCRVLRecognizer:
    """Region/page OCR and spotting backed by `PaddlePaddle/PaddleOCR-VL-1.8` via Transformers."""

    PROMPTS: ClassVar[dict[str, str]] = {
        "ocr": "OCR:",
        "table": "Table Recognition:",
        "spotting": "Spotting:",
        "seal": "Seal Recognition:",
    }

    def __init__(
        self,
        model_path: str | None = None,
        *,
        device: str = "cuda",
    ) -> None:
        import torch
        from transformers import AutoModelForImageTextToText, AutoProcessor

        repo = model_path or os.environ.get("PADDLEOCR_VL_MODEL", "PaddlePaddle/PaddleOCR-VL-1.8")
        use_cuda = device == "cuda" and torch.cuda.is_available()
        dtype = torch.bfloat16 if (use_cuda and torch.cuda.is_bf16_supported()) else torch.float32
        self._device = "cuda" if use_cuda else "cpu"
        self._model = AutoModelForImageTextToText.from_pretrained(repo, dtype=dtype).to(self._device).eval()
        self._processor = AutoProcessor.from_pretrained(repo)

    def recognize_image(
        self,
        image: Image.Image,
        *,
        task: str = "ocr",
        max_new_tokens: int = 1024,
    ) -> str:
        import torch

        rgb = image.convert("RGB")
        if task == "spotting" and rgb.width < 1500 and rgb.height < 1500:
            rgb = rgb.resize((rgb.width * 2, rgb.height * 2), Image.Resampling.LANCZOS)
        max_pixels = (2048 if task == "spotting" else 1280) * 28 * 28
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": rgb},
                    {"type": "text", "text": self.PROMPTS[task]},
                ],
            }
        ]
        inputs = self._processor.apply_chat_template(
            messages,
            add_generation_prompt=True,
            tokenize=True,
            return_dict=True,
            return_tensors="pt",
            processor_kwargs={
                "images_kwargs": {
                    "size": {
                        "shortest_edge": self._processor.image_processor.size["shortest_edge"],
                        "longest_edge": max_pixels,
                    }
                }
            },
        ).to(self._model.device)
        with torch.inference_mode():
            outputs = self._model.generate(**inputs, max_new_tokens=max_new_tokens)
        gen = outputs[0, inputs["input_ids"].shape[-1] :].tolist()
        if gen[-1:] == [self._processor.tokenizer.eos_token_id]:
            gen.pop()
        return self._processor.decode(gen)
