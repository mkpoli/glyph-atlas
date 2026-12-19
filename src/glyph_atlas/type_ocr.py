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


def _sort_vertical_line_crops_warichu(crops: list[CropItem], line_width: float) -> list[CropItem]:
    """Sort crops in a vertical line top-to-bottom, ordering double-column warichū right-column then left-column."""
    if len(crops) < 2 or line_width <= 0:
        return sorted(crops, key=lambda c: c.cy)
    # Use the 75th-percentile character width (capped by line_width) so skewed/wide OCR line boxes
    # do not misclassify normal kanji as narrow, and warichū-heavy lines still estimate full-char width.
    col_w = min(line_width, float(np.percentile([c.w for c in crops], 75)))
    narrow_max = 0.78 * col_w
    by_y = sorted(crops, key=lambda c: c.cy)
    out: list[CropItem] = []
    i = 0
    n = len(by_y)
    while i < n:
        c = by_y[i]
        # Check if `c` starts a narrow double-column warichū cluster (y-overlapping narrow crops).
        if c.w <= narrow_max:
            j = i + 1
            cluster = [c]
            max_y2 = c.y + c.h
            while j < n and by_y[j].w <= narrow_max and by_y[j].y <= max_y2 + 0.55 * col_w:
                cluster.append(by_y[j])
                max_y2 = max(max_y2, by_y[j].y + by_y[j].h)
                j += 1
            if len(cluster) >= 2:
                xs = [k.cx for k in cluster]
                if max(xs) - min(xs) >= 0.35 * col_w:
                    mid_x = (min(xs) + max(xs)) / 2.0
                    right = sorted([k for k in cluster if k.cx >= mid_x], key=lambda k: k.cy)
                    left = sorted([k for k in cluster if k.cx < mid_x], key=lambda k: k.cy)
                    if right and left:
                        r_y1, r_y2 = min(k.y for k in right), max(k.y + k.h for k in right)
                        l_y1, l_y2 = min(k.y for k in left), max(k.y + k.h for k in left)
                        if min(r_y2, l_y2) > max(r_y1, l_y1):
                            out.extend(right)
                            out.extend(left)
                            i = j
                            continue
        out.append(c)
        i += 1
    return out


def koji_line_text(raw_text: str) -> str:
    """Extract clean reading-order Han/kana text (main + 割書 columns) from みんなで翻刻 koji markup."""
    from . import koji

    parsed = koji.parse(raw_text)
    return "".join(
        ch.text for ch in parsed.chars if ch.role in ("main", "warigaki") and is_han_or_kana(ch.text)
    )


def enrich_lines_with_honkoku_koji(
    ocr_lines: Sequence[OcrLine],
    honkoku_lines: Sequence[dict[str, Any]],
) -> list[OcrLine]:
    """Replace `OcrLine.text` with human-transcribed `koji` reading-order text when boxes overlap.

    Especially improves 割註 (`《割書：於保｜加倍》`, `(《割書：和地な｜らんか》)`) where line OCR
    often scrambles or drops double-column inline annotations.
    """
    if not honkoku_lines:
        return list(ocr_lines)
    out: list[OcrLine] = []
    for ln in ocr_lines:
        best_text: str | None = None
        best_ov = 0.0
        for hl in honkoku_lines:
            hb = hl.get("box") or hl.get("bbox")
            raw = hl.get("text_raw") or hl.get("text") or ""
            if not hb or not raw:
                continue
            if isinstance(hb, dict):
                hx1, hy1, hw, hh = float(hb["x"]), float(hb["y"]), float(hb["w"]), float(hb["h"])
            elif isinstance(hb, (list, tuple)) and len(hb) >= 4:
                hx1, hy1, hw, hh = float(hb[0]), float(hb[1]), float(hb[2]), float(hb[3])
            else:
                continue
            hx2, hy2 = hx1 + hw, hy1 + hh
            ix1, iy1 = max(ln.x1, hx1), max(ln.y1, hy1)
            ix2, iy2 = min(ln.x2, hx2), min(ln.y2, hy2)
            if ix2 <= ix1 or iy2 <= iy1:
                continue
            inter = (ix2 - ix1) * (iy2 - iy1)
            ov = inter / max(1.0, min(ln.width * ln.height, hw * hh))
            if ov >= 0.45 and ov > best_ov:
                clean = koji_line_text(str(raw))
                if clean:
                    best_ov = ov
                    best_text = clean
        if best_text is not None:
            out.append(
                OcrLine(
                    x1=ln.x1,
                    y1=ln.y1,
                    x2=ln.x2,
                    y2=ln.y2,
                    text=best_text,
                    vertical=ln.vertical,
                    confidence=max(ln.confidence, 0.99),
                )
            )
        else:
            out.append(ln)
    return out


def assign_crops_to_lines(
    crops: Sequence[CropItem],
    lines: Sequence[OcrLine],
    *,
    min_cross_ratio: float = 0.52,
) -> dict[int, list[CropItem]]:
    """Assign each crop to its best-matching OCR line, preserving warichū and narrow kana."""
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
            # Exclude only tiny stray specks (small in both dimensions) sitting outside the line core;
            # keep warichū half-size glyphs (typically 0.35–0.55 * line_cross) inside the line box.
            inside_core = (
                (line.x1 <= crop.cx <= line.x2) if line.vertical else (line.y1 <= crop.cy <= line.y2)
            )
            ratio_gate = 0.30 if inside_core else min_cross_ratio
            if line_cross > 0 and cross_dim < ratio_gate * line_cross and along_dim < ratio_gate * line_cross:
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
            # keeping narrow full-height kana (く, し, り, い), thin 一, and half-size warichū glyphs.
            med_cross = median(c.w if line.vertical else c.h for c in line_crops[idx])
            line_crops[idx] = [
                c for c in line_crops[idx] if max(c.w, c.h) >= 0.32 * med_cross
            ]
        if line.vertical:
            line_crops[idx] = _sort_vertical_line_crops_warichu(line_crops[idx], line.width)
        else:
            line_crops[idx].sort(key=lambda c: c.cx)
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


def _extract_1d_runs(proj: np.ndarray) -> list[list[int]]:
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
        runs.append([start, len(proj)])
    return runs


def _merge_and_split_runs(
    runs: list[list[int]],
    proj: np.ndarray,
    pitch: float,
    *,
    merge_span_ratio: float = 0.92,
    merge_gap_ratio: float = 0.28,
    split_ratio: float = 1.55,
) -> list[tuple[int, int]]:
    if not runs:
        return []
    merged: list[list[int]] = [list(runs[0])]
    for s, e in runs[1:]:
        prev_s, prev_e = merged[-1]
        if (e - prev_s) <= merge_span_ratio * pitch and (s - prev_e) <= max(4.0, merge_gap_ratio * pitch):
            merged[-1][1] = e
        else:
            merged.append([s, e])

    segments: list[tuple[int, int]] = []
    for s, e in merged:
        length = e - s
        if length >= split_ratio * pitch:
            k = max(2, round(length / pitch))
            cuts = [s]
            for i in range(1, k):
                target = s + (length * i) / k
                lo = max(cuts[-1] + 4, round(target - 0.3 * (length / k)))
                hi = min(e - 4, round(target + 0.3 * (length / k)))
                if hi > lo:
                    cuts.append(lo + int(np.argmin(proj[lo:hi])))
            cuts.append(e)
            for a, b in itertools.pairwise(cuts):
                if b > a:
                    segments.append((a, b))
        else:
            segments.append((s, e))
    return segments


def _trim_edge_bleed(sub: np.ndarray, pitch: float) -> tuple[int, int]:
    """Return `(ix1, ix2)` of the main column ink cluster inside `sub`, stripping neighbor-column bleed.

    Wide OCR line strips on skewed pages occasionally include a narrow sliver of an adjacent
    vertical column separated by a wide inter-column white gap (`> 0.30 * pitch`). Grouping
    horizontal ink runs by gaps `<= 0.30 * pitch` and selecting the cluster with the largest
    ink mass isolates the target column while keeping double-column warichū halves together
    (whose central gutter is typically `<= 0.22 * pitch`).
    """
    hproj = sub.sum(axis=0)
    c_runs = _extract_1d_runs(hproj)
    if not c_runs:
        return 0, 0
    if len(c_runs) == 1:
        return c_runs[0][0], c_runs[0][1]
    gap_thresh = max(10.0, 0.30 * pitch)
    clusters: list[tuple[int, int, int]] = []  # (start, end, ink_mass)
    cur_s, cur_e = c_runs[0]
    cur_mass = int(hproj[cur_s:cur_e].sum())
    for s, e in c_runs[1:]:
        if (s - cur_e) > gap_thresh:
            clusters.append((cur_s, cur_e, cur_mass))
            cur_s, cur_e = s, e
            cur_mass = int(hproj[s:e].sum())
        else:
            cur_e = e
            cur_mass += int(hproj[s:e].sum())
    clusters.append((cur_s, cur_e, cur_mass))
    best = max(clusters, key=lambda c: c[2])
    return best[0], best[1]


def _is_vertical_paren_arch(band: np.ndarray, *, top: bool) -> bool:
    """Return True if `band` has the continuous curved arch geometry of `︵` (top) or `︶` (bottom)."""
    bh, bw = band.shape[:2]
    if bh < 4 or bw < 12:
        return False
    col_cov = float((band.sum(axis=0) > 0).mean())
    if col_cov < 0.75:
        return False
    third = max(1, bw // 3)
    ys = np.arange(bh, dtype=np.float32)[:, None]

    def _mean_y(sl: np.ndarray) -> float | None:
        tot = int(sl.sum())
        if tot == 0:
            return None
        return float((sl * ys).sum() / tot)

    ly = _mean_y(band[:, :third])
    cy = _mean_y(band[:, third : bw - third])
    ry = _mean_y(band[:, bw - third :])
    if ly is None or cy is None or ry is None:
        return False
    # `︵` curves downward at the outer thirds (center higher than both ends);
    # `︶` curves upward at the outer thirds (center lower than both ends).
    if top:
        return (min(ly, ry) - cy) >= 1.2
    return (cy - max(ly, ry)) >= 1.2


def _peel_vertical_paren_arc(sub: np.ndarray, pitch: float) -> tuple[int, int]:
    """Detect a curved vertical parenthesis arc (`︵` at top or `︶` at bottom) touching a warichū row.

    Returns `(trim_top, trim_bot)` row offsets to peel off before checking for a central vertical gutter.
    """
    h, w = sub.shape[:2]
    if h < 0.65 * pitch or w < 0.70 * pitch:
        return 0, 0
    max_trim = min(h // 2, round(0.42 * pitch))
    trim_top = 0
    trim_bot = 0
    # Check if peeling a thin top band (︵) exposes a clean central vertical zero-ink gutter.
    ix1, ix2 = _trim_edge_bleed(sub, pitch)
    ink_w = ix2 - ix1
    if ink_w < 0.70 * pitch:
        return 0, 0
    lo = ix1 + max(4, round(0.30 * ink_w))
    hi = ix1 + min(ink_w - 4, round(0.70 * ink_w))
    if hi <= lo:
        return 0, 0
    full_min = int(sub.sum(axis=0)[lo:hi].min())
    if full_min > 0:
        vproj = sub[:, ix1:ix2].sum(axis=1)
        for t in range(4, max_trim + 1):
            if int(sub[t:, :].sum(axis=0)[lo:hi].min()) == 0:
                # Advance t to the local ink-projection valley so the full curved ︵ arch is peeled cleanly.
                valley_hi = min(max_trim, t + 14)
                if valley_hi > t:
                    t = t + int(np.argmin(vproj[t : valley_hi + 1]))
                top_band = sub[:t, ix1:ix2]
                if top_band.mean() < 0.48 and t <= 0.40 * pitch and _is_vertical_paren_arch(top_band, top=True):
                    trim_top = t
                break
        if trim_top == 0:
            for b in range(4, max_trim + 1):
                if int(sub[: h - b, :].sum(axis=0)[lo:hi].min()) == 0:
                    valley_hi = min(max_trim, b + 14)
                    if valley_hi > b:
                        rev_slice = vproj[h - valley_hi : h - b + 1][::-1]
                        b = b + int(np.argmin(rev_slice))
                    bot_band = sub[h - b :, ix1:ix2]
                    if bot_band.mean() < 0.48 and b <= 0.40 * pitch and _is_vertical_paren_arch(bot_band, top=False):
                        trim_bot = b
                    break
    return trim_top, trim_bot


def _find_warichu_split_x(sub: np.ndarray, pitch: float) -> tuple[int, bool, int, int] | None:
    """Detect a vertical double-column warichū slice purely from pixels.

    Returns `(split_x, is_strong, ix1, ix2)` where `split_x` is the column index of the central
    vertical gutter inside `sub`, `is_strong` is True when both halves contain >= 2 vertically
    stacked small glyphs (unambiguously warichū) vs a single short-wide candidate row, and
    `(ix1, ix2)` are the bleed-trimmed horizontal bounds of the warichū column.
    """
    h, w = sub.shape[:2]
    if h < 12 or w < 24:
        return None
    ix1, ix2 = _trim_edge_bleed(sub, pitch)
    ink_w = ix2 - ix1
    if ink_w < 0.70 * pitch or ink_w > 1.60 * pitch:
        return None

    lo = ix1 + max(4, round(0.30 * ink_w))
    hi = ix1 + min(ink_w - 4, round(0.70 * ink_w))
    if hi <= lo:
        return None
    hproj = sub.sum(axis=0)
    split_x = lo + int(np.argmin(hproj[lo:hi]))
    # Require a clean vertical gutter (0 ink pixels, or <= 1px noise on taller multi-row blocks).
    if int(hproj[split_x]) > (1 if h >= 0.9 * pitch else 0):
        return None

    left = sub[:, ix1:split_x]
    right = sub[:, split_x + 1 : ix2]
    l_xs = np.flatnonzero(left.any(axis=0))
    r_xs = np.flatnonzero(right.any(axis=0))
    if l_xs.size == 0 or r_xs.size == 0:
        return None
    w_left = int(l_xs[-1]) - int(l_xs[0]) + 1
    w_right = int(r_xs[-1]) - int(r_xs[0]) + 1
    if w_left < 0.22 * pitch or w_right < 0.22 * pitch:
        return None
    if min(w_left, w_right) / max(w_left, w_right) < 0.42:
        return None

    # Case A: Merged multi-row warichū block (strictly taller than one kanji, with >= 2 stacked
    # half-size glyphs in BOTH left and right sub-columns; never triggers on single kanji like 海/距/橋).
    if h >= 1.25 * pitch:
        half_pitch = max(10.0, 0.52 * pitch)
        l_runs = _merge_and_split_runs(_extract_1d_runs(left.sum(axis=1)), left.sum(axis=1), half_pitch, split_ratio=1.65)
        r_runs = _merge_and_split_runs(_extract_1d_runs(right.sum(axis=1)), right.sum(axis=1), half_pitch, split_ratio=1.65)
        if len(l_runs) >= 2 and len(r_runs) >= 2:
            l_med = median([b - a for a, b in l_runs])
            r_med = median([b - a for a, b in r_runs])
            if 0.25 * pitch <= l_med <= 0.75 * pitch and 0.25 * pitch <= r_med <= 0.75 * pitch:
                return split_x, True, ix1, ix2

    # Case B: Single short-wide warichū row (e.g. 加於, 倍保, ら和, ん地, かな): half-size glyph height
    # (0.36..0.68 * pitch, rejecting thin radicals like 艹/丷 or full kanji like 往), with two roughly
    # square halves separated by a central vertical gutter.
    l_ys = np.flatnonzero(left.any(axis=1))
    r_ys = np.flatnonzero(right.any(axis=1))
    h_left = int(l_ys[-1]) - int(l_ys[0]) + 1 if l_ys.size else 0
    h_right = int(r_ys[-1]) - int(r_ys[0]) + 1 if r_ys.size else 0
    if (
        0.36 * pitch <= h <= 0.68 * pitch
        and min(h_left, h_right) >= 0.22 * pitch
        and max(h_left, h_right) >= 0.34 * pitch
        and ink_w >= 1.25 * h
        and 0.45 <= (w_left / max(1, h)) <= 1.85
        and 0.45 <= (w_right / max(1, h)) <= 1.85
    ):
        return split_x, False, ix1, ix2
    return None


def _detect_vertical_warichu_blocks(
    mask: np.ndarray,
    raw_runs: list[list[int]],
    pitch: float,
) -> list[tuple[str, int, int, int | None, int, int]]:
    """Classify vertical 1D ink runs into `("normal"|"warichu", s, e, split_x, ix1, ix2)` blocks."""
    run_info: list[tuple[int, int, tuple[int, bool, int, int] | None]] = []
    for s, e in raw_runs:
        sub = mask[s:e, :]
        winfo = _find_warichu_split_x(sub, pitch)
        if winfo is None:
            # Check if a touching vertical parenthesis arc (︵ or ︶) bridged across the central gutter.
            tt, tb = _peel_vertical_paren_arc(sub, pitch)
            if tt > 0 or tb > 0:
                inner_w = _find_warichu_split_x(mask[s + tt : e - tb, :], pitch)
                if inner_w is not None:
                    if tt > 0:
                        run_info.append((s, s + tt, None))
                    run_info.append((s + tt, e - tb, inner_w))
                    if tb > 0:
                        run_info.append((e - tb, e, None))
                    continue
        run_info.append((s, e, winfo))

    # Group contiguous warichū runs (a strong multi-row block, or >= 2 horizontally-aligned short rows).
    blocks: list[tuple[str, int, int, int | None, int, int]] = []
    i = 0
    while i < len(run_info):
        s, e, winfo = run_info[i]
        if winfo is not None:
            j = i + 1
            splits = [winfo[0]]
            ix1s = [winfo[2]]
            ix2s = [winfo[3]]
            has_strong = winfo[1]
            prev_e = e
            while (
                j < len(run_info)
                and run_info[j][2] is not None
                and (run_info[j][0] - prev_e) <= 0.60 * pitch
                and abs(run_info[j][2][0] - median(splits)) <= 0.22 * pitch
            ):
                splits.append(run_info[j][2][0])
                ix1s.append(run_info[j][2][2])
                ix2s.append(run_info[j][2][3])
                has_strong = has_strong or run_info[j][2][1]
                prev_e = run_info[j][1]
                j += 1
            if (has_strong or (j - i) >= 2) and (prev_e - s) >= 0.95 * pitch:
                blocks.append(("warichu", s, prev_e, round(median(splits)), min(ix1s), max(ix2s)))
                i = j
                continue
        blocks.append(("normal", s, e, None, 0, mask.shape[1]))
        i += 1
    return blocks


def _cut_warichu_subcolumn(
    sub_mask: np.ndarray,
    *,
    x_origin: int,
    y_origin: int,
    half_pitch: float,
    iw: int,
    ih: int,
    pad: int,
) -> list[tuple[int, int, int, int]]:
    vproj = sub_mask.sum(axis=1)
    segs = _merge_and_split_runs(
        _extract_1d_runs(vproj),
        vproj,
        half_pitch,
        merge_span_ratio=1.05,
        merge_gap_ratio=0.32,
        split_ratio=1.60,
    )
    boxes: list[tuple[int, int, int, int]] = []
    for s, e in segs:
        patch = sub_mask[s:e, :]
        if not patch.any():
            continue
        ys_nz = np.flatnonzero(patch.any(axis=1))
        xs_nz = np.flatnonzero(patch.any(axis=0))
        if ys_nz.size == 0 or xs_nz.size == 0:
            continue
        bx1 = max(0, x_origin + int(xs_nz[0]) - pad)
        by1 = max(0, y_origin + s + int(ys_nz[0]) - pad)
        bx2 = min(iw, x_origin + int(xs_nz[-1]) + 1 + pad)
        by2 = min(ih, y_origin + s + int(ys_nz[-1]) + 1 + pad)
        bw, bh = bx2 - bx1, by2 - by1
        if max(bw, bh) >= 6 and min(bw, bh) >= 3:
            boxes.append((bx1, by1, bw, bh))
    return boxes


def cut_line_characters(
    gray: np.ndarray,
    line: OcrLine,
    *,
    pad: int = 2,
) -> list[tuple[int, int, int, int]]:
    """Segment every character inside a movable-type `OcrLine` via 1D ink projection.

    Automatically detects and splits double-column inline annotations (割註 / warichū) purely
    from pixel geometry (right sub-column top-to-bottom, then left sub-column top-to-bottom),
    with zero area/aspect drop gates so thin strokes (`一`) and narrow kana (`く`, `し`, `り`)
    are always preserved.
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

    raw_runs = _extract_1d_runs(proj)
    if not raw_runs:
        return []

    # For vertical lines, detect warichū (double-column inline annotation) runs before normal merging,
    # so short warichū rows (加於 + 倍保, ら和 + ん地 + かな) are cut into right/left sub-columns
    # instead of merged into a single wide box.
    if line.vertical:
        blocks = _detect_vertical_warichu_blocks(mask, raw_runs, pitch)
        boxes: list[tuple[int, int, int, int]] = []
        normal_buf: list[list[int]] = []

        def _flush_normal() -> None:
            if not normal_buf:
                return
            segs = _merge_and_split_runs(normal_buf, proj, pitch)
            normal_buf.clear()
            for s, e in segs:
                sub = mask[s:e, :]
                if not sub.any():
                    continue
                ys_nz = np.flatnonzero(sub.any(axis=1))
                xs_nz = np.flatnonzero(sub.any(axis=0))
                if ys_nz.size == 0 or xs_nz.size == 0:
                    continue
                cross_span = int(xs_nz[-1]) - int(xs_nz[0]) + 1
                if cross_span > 1.35 * pitch:
                    col_mask = sub.any(axis=0)
                    center = sub.shape[1] / 2.0
                    c_runs = _extract_1d_runs(col_mask.astype(np.uint8))
                    if len(c_runs) > 1:
                        anchor = min(c_runs, key=lambda r: abs((r[0] + r[1] - 1) / 2.0 - center))
                        ac = (anchor[0] + anchor[1] - 1) / 2.0
                        kept_runs = [r for r in c_runs if abs((r[0] + r[1] - 1) / 2.0 - ac) <= 0.65 * pitch]
                        if kept_runs:
                            xs_nz = np.array([kept_runs[0][0], kept_runs[-1][1] - 1])
                bx1 = max(0, x1 + int(xs_nz[0]) - pad)
                by1 = max(0, y1 + s + int(ys_nz[0]) - pad)
                bx2 = min(iw, x1 + int(xs_nz[-1]) + 1 + pad)
                by2 = min(ih, y1 + s + int(ys_nz[-1]) + 1 + pad)
                bw, bh = bx2 - bx1, by2 - by1
                if max(bw, bh) >= 6 and min(bw, bh) >= 3:
                    boxes.append((bx1, by1, bw, bh))

        half_pitch = max(10.0, 0.55 * pitch)
        for kind, s, e, split_x, ix1, ix2 in blocks:
            if kind == "normal":
                normal_buf.append([s, e])
            else:
                _flush_normal()
                assert split_x is not None
                # Reading order: right sub-column top-to-bottom, then left sub-column top-to-bottom.
                right_mask = mask[s:e, split_x + 1 : ix2]
                left_mask = mask[s:e, ix1:split_x]
                boxes.extend(
                    _cut_warichu_subcolumn(
                        right_mask,
                        x_origin=x1 + split_x + 1,
                        y_origin=y1 + s,
                        half_pitch=half_pitch,
                        iw=iw,
                        ih=ih,
                        pad=pad,
                    )
                )
                boxes.extend(
                    _cut_warichu_subcolumn(
                        left_mask,
                        x_origin=x1 + ix1,
                        y_origin=y1 + s,
                        half_pitch=half_pitch,
                        iw=iw,
                        ih=ih,
                        pad=pad,
                    )
                )
        _flush_normal()
        return boxes

    segments = _merge_and_split_runs(raw_runs, proj, pitch)
    boxes = []
    for s, e in segments:
        sub = mask[:, s:e]
        if not sub.any():
            continue
        ys_nz = np.flatnonzero(sub.any(axis=1))
        xs_nz = np.flatnonzero(sub.any(axis=0))
        if ys_nz.size == 0 or xs_nz.size == 0:
            continue
        bx1 = max(0, x1 + s + int(xs_nz[0]) - pad)
        by1 = max(0, y1 + int(ys_nz[0]) - pad)
        bx2 = min(iw, x1 + s + int(xs_nz[-1]) + 1 + pad)
        by2 = min(ih, y1 + int(ys_nz[-1]) + 1 + pad)
        bw, bh = bx2 - bx1, by2 - by1
        if max(bw, bh) >= 6 and min(bw, bh) >= 3:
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


@dataclass(frozen=True)
class WarichuBlock:
    """One detected double-column 割註 region and its individual character boxes in reading order."""

    x: int
    y: int
    w: int
    h: int
    boxes: tuple[tuple[int, int, int, int], ...]


def find_line_warichu_blocks(
    gray: np.ndarray,
    line: OcrLine,
    *,
    pad: int = 2,
) -> list[WarichuBlock]:
    """Return every detected pixel-only double-column 割註 block inside a vertical `OcrLine`."""
    if not line.vertical:
        return []
    ih, iw = gray.shape[:2]
    x1 = max(0, min(iw - 1, round(line.x1) - pad))
    y1 = max(0, min(ih - 1, round(line.y1) - pad))
    x2 = max(x1 + 1, min(iw, round(line.x2) + pad))
    y2 = max(y1 + 1, min(ih, round(line.y2) + pad))
    strip = gray[y1:y2, x1:x2]
    if strip.size == 0:
        return []
    bg = float(np.percentile(strip, 85))
    mask = strip < max(30.0, bg - 40.0)
    if not mask.any():
        return []
    proj = mask.sum(axis=1)
    n_chars = len(line.text.strip())
    est_pitch = (len(proj) / n_chars) if n_chars >= 2 else line.width
    pitch = max(12.0, min(line.width * 1.35, est_pitch))
    raw_runs = _extract_1d_runs(proj)
    if not raw_runs:
        return []

    half_pitch = max(10.0, 0.55 * pitch)
    blocks: list[WarichuBlock] = []
    for kind, s, e, split_x, ix1, ix2 in _detect_vertical_warichu_blocks(mask, raw_runs, pitch):
        if kind != "warichu" or split_x is None:
            continue
        right_boxes = _cut_warichu_subcolumn(
            mask[s:e, split_x + 1 : ix2],
            x_origin=x1 + split_x + 1,
            y_origin=y1 + s,
            half_pitch=half_pitch,
            iw=iw,
            ih=ih,
            pad=pad,
        )
        left_boxes = _cut_warichu_subcolumn(
            mask[s:e, ix1:split_x],
            x_origin=x1 + ix1,
            y_origin=y1 + s,
            half_pitch=half_pitch,
            iw=iw,
            ih=ih,
            pad=pad,
        )
        all_boxes = tuple(right_boxes + left_boxes)
        if len(all_boxes) >= 2:
            bx1 = min(b[0] for b in all_boxes)
            by1 = min(b[1] for b in all_boxes)
            bx2 = max(b[0] + b[2] for b in all_boxes)
            by2 = max(b[1] + b[3] for b in all_boxes)
            blocks.append(WarichuBlock(x=bx1, y=by1, w=bx2 - bx1, h=by2 - by1, boxes=all_boxes))
    return blocks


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
