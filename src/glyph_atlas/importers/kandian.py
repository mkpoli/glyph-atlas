"""Import a Kandian Guji (看典古籍) OCR export zip aligned to NAJ/IIIF page scans.

A Kandian export zip contains `<prefix>/<n>.jpg` and `<prefix>/<n>.json` for 1-based page
numbers (often alongside macOS `._*` AppleDouble entries, which are skipped). Each JSON holds
`text_lines` with 4-corner line polygons and per-character `words` (`text`, `position`
`[x1, y1, x2, y2]`, `confidence`, `det_confidence`, `choices`).

Because Kandian exports are frequently run on cropped PDFs (e.g. Shuge releases) derived from
a public-domain IIIF archive such as the National Archives of Japan (内閣文庫), this importer
estimates a per-page 2D similarity transform (SIFT + RANSAC) from each zip image onto the
corresponding local IIIF page image, falling back to the volume median transform for sparse
pages. The resulting dataset points directly at the public IIIF canvas and image URLs.
"""

from __future__ import annotations

import argparse
import io
import json
import math
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml
from PIL import Image

try:
    import cv2  # type: ignore[import-not-found]
except ImportError:  # pragma: no cover - optional fast path
    cv2 = None

from .. import refs, tables
from ..schema import (
    Box,
    Classification,
    Confidence,
    Dating,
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

SIFT_MAX_WIDTH = 800.0
MIN_SIFT_INLIERS = 12
MIN_INLIER_RATIO = 0.35
MAX_ROTATION_RAD = 0.1
PUNCTUATION_CHARS = frozenset("。、，．；：？！「」『』（）()[]【】《》〈〉—…·・.,;:!?-\"'`~")


@dataclass(frozen=True)
class AlignedPage:
    page_no: int
    volume_index: int
    volume_seq: int
    item_id: str
    canvas_id: str
    image_url: str
    local_image: Path
    width: int
    height: int
    json_member: str
    jpg_member: str


def _parse_zip_pages(zf: zipfile.ZipFile) -> dict[int, tuple[str, str]]:
    """Return `{page_no: (json_member, jpg_member)}` ignoring AppleDouble `._*` entries."""
    jsons: dict[int, str] = {}
    jpgs: dict[int, str] = {}
    for info in zf.infolist():
        if info.is_dir():
            continue
        name = Path(info.filename).name
        if name.startswith("._"):
            continue
        stem = Path(name).stem
        if not stem.isascii() or not stem.isdigit():
            continue
        page_no = int(stem)
        suffix = Path(name).suffix.lower()
        if suffix == ".json":
            jsons[page_no] = info.filename
        elif suffix in (".jpg", ".jpeg", ".png"):
            jpgs[page_no] = info.filename
    return {no: (jsons[no], jpgs[no]) for no in sorted(jsons.keys() & jpgs.keys())}


def _estimate_crop_scale_numpy(zip_gray: np.ndarray, target_gray: np.ndarray) -> tuple[np.ndarray | None, int, float]:
    """Pure-NumPy/PIL fallback estimating `(scale, tx, ty)` via gradient FFT correlation."""
    zh, zw = zip_gray.shape[:2]
    nh, nw = target_gray.shape[:2]
    work_w = 240
    ds_n = min(1.0, work_w / nw)
    n_w = max(16, round(nw * ds_n))
    n_h = max(16, round(nh * ds_n))
    n_small = np.asarray(Image.fromarray(target_gray).resize((n_w, n_h), Image.Resampling.BILINEAR), dtype=np.float32)
    n_grad = np.hypot(np.diff(n_small, axis=1, append=n_small[:, -1:]), np.diff(n_small, axis=0, append=n_small[-1:, :]))
    n_grad -= n_grad.mean()

    best_score = -1.0
    best_params: tuple[float, float, float] | None = None
    # Expected width ratio of cropped book inside full NAJ scan is typically 0.55..0.98 of NAJ width.
    for frac in np.linspace(0.55, 0.98, 22):
        tw = max(8, round(n_w * float(frac)))
        th = max(8, round(tw * (zh / zw)))
        if tw >= n_w or th >= n_h:
            continue
        z_small = np.asarray(Image.fromarray(zip_gray).resize((tw, th), Image.Resampling.BILINEAR), dtype=np.float32)
        z_grad = np.hypot(np.diff(z_small, axis=1, append=z_small[:, -1:]), np.diff(z_small, axis=0, append=z_small[-1:, :]))
        z_grad -= z_grad.mean()
        z_norm = float(np.linalg.norm(z_grad))
        if z_norm < 1e-6:
            continue
        # 2D FFT cross-correlation of z_grad inside n_grad
        padded_z = np.zeros_like(n_grad)
        padded_z[:th, :tw] = z_grad
        corr = np.fft.irfft2(np.fft.rfft2(n_grad) * np.conj(np.fft.rfft2(padded_z)), s=n_grad.shape)
        valid = corr[: n_h - th + 1, : n_w - tw + 1]
        flat_idx = int(np.argmax(valid))
        y_off, x_off = divmod(flat_idx, valid.shape[1])
        patch = n_grad[y_off : y_off + th, x_off : x_off + tw]
        p_norm = float(np.linalg.norm(patch))
        score = float(valid[y_off, x_off]) / (z_norm * p_norm + 1e-6)
        if score > best_score:
            best_score = score
            scale = (tw / ds_n) / zw
            best_params = (scale, x_off / ds_n, y_off / ds_n)
    if best_params is None or best_score < 0.40:
        return None, 0, max(0.0, best_score)
    scale, tx, ty = best_params
    mat = np.array([[scale, 0.0, tx], [0.0, scale, ty]], dtype=np.float64)
    return mat, 100, best_score


def estimate_similarity(zip_gray: np.ndarray, target_gray: np.ndarray) -> tuple[np.ndarray | None, int, float]:
    """Estimate a 2x3 similarity transform mapping `zip_gray` coordinates to `target_gray`."""
    zh, zw = zip_gray.shape[:2]
    nh, nw = target_gray.shape[:2]
    if zw <= 0 or zh <= 0 or nw <= 0 or nh <= 0:
        return None, 0, 0.0
    if cv2 is None:
        return _estimate_crop_scale_numpy(zip_gray, target_gray)
    ds_z = min(1.0, SIFT_MAX_WIDTH / zw)
    ds_n = min(1.0, SIFT_MAX_WIDTH / nw)
    z_small = cv2.resize(zip_gray, (max(1, int(zw * ds_z)), max(1, int(zh * ds_z))))
    n_small = cv2.resize(target_gray, (max(1, int(nw * ds_n)), max(1, int(nh * ds_n))))
    sift = cv2.SIFT_create(nfeatures=2000)
    kp1, des1 = sift.detectAndCompute(z_small, None)
    kp2, des2 = sift.detectAndCompute(n_small, None)
    if des1 is None or des2 is None or len(kp1) < 4 or len(kp2) < 4:
        return None, 0, 0.0
    matches = cv2.BFMatcher().knnMatch(des1, des2, k=2)
    good = [m for pair in matches if len(pair) == 2 for m, n in (pair,) if m.distance < 0.7 * n.distance]
    if len(good) < MIN_SIFT_INLIERS:
        return None, 0, 0.0
    pts1 = np.float32([kp1[m.queryIdx].pt for m in good]) / ds_z
    pts2 = np.float32([kp2[m.trainIdx].pt for m in good]) / ds_n
    matrix, inliers = cv2.estimateAffinePartial2D(
        pts1, pts2, method=cv2.RANSAC, ransacReprojThreshold=5.0
    )
    if matrix is None or inliers is None:
        return None, 0, 0.0
    inlier_count = int(inliers.sum())
    inlier_ratio = inlier_count / len(good)
    scale = math.hypot(float(matrix[0, 0]), float(matrix[1, 0]))
    rotation = abs(math.atan2(float(matrix[1, 0]), float(matrix[0, 0])))
    if (
        inlier_count < MIN_SIFT_INLIERS
        or inlier_ratio < MIN_INLIER_RATIO
        or not (0.1 <= scale <= 4.0)
        or rotation > MAX_ROTATION_RAD
    ):
        return None, inlier_count, inlier_ratio
    return matrix, inlier_count, inlier_ratio


def map_rect(matrix: np.ndarray, rect: list[float], width: int, height: int) -> Box | None:
    """Map `[x1, y1, x2, y2]` through a 2x3 affine matrix and clamp to image bounds."""
    if len(rect) != 4:
        return None
    x1, y1, x2, y2 = (float(v) for v in rect)
    pts = np.array([[x1, y1, 1.0], [x2, y1, 1.0], [x2, y2, 1.0], [x1, y2, 1.0]], dtype=np.float64)
    mapped = (matrix @ pts.T).T
    nx1 = max(0, min(width, round(float(mapped[:, 0].min()))))
    ny1 = max(0, min(height, round(float(mapped[:, 1].min()))))
    nx2 = max(0, min(width, round(float(mapped[:, 0].max()))))
    ny2 = max(0, min(height, round(float(mapped[:, 1].max()))))
    bw, bh = nx2 - nx1, ny2 - ny1
    if bw < 4 or bh < 4:
        return None
    return Box(x=nx1, y=ny1, w=bw, h=bh)


def map_polygon_bbox(matrix: np.ndarray, poly: list[list[float]], width: int, height: int) -> Box | None:
    """Map a polygon `[[x, y], ...]` through a 2x3 affine matrix to a clamped bounding box."""
    if not poly:
        return None
    pts = np.array([[float(pt[0]), float(pt[1]), 1.0] for pt in poly], dtype=np.float64)
    mapped = (matrix @ pts.T).T
    nx1 = max(0, min(width, round(float(mapped[:, 0].min()))))
    ny1 = max(0, min(height, round(float(mapped[:, 1].min()))))
    nx2 = max(0, min(width, round(float(mapped[:, 0].max()))))
    ny2 = max(0, min(height, round(float(mapped[:, 1].max()))))
    bw, bh = nx2 - nx1, ny2 - ny1
    if bw < 4 or bh < 4:
        return None
    return Box(x=nx1, y=ny1, w=bw, h=bh)


def _load_naj_volumes(source: dict[str, Any], cache_dir: Path) -> list[tuple[dict[str, Any], list[dict[str, Any]]]]:
    copies = source.get("copies") or []
    copy = next((c for c in copies if c.get("kind") == "iiif-manifests"), None)
    if copy is None:
        raise ValueError("source YAML has no iiif-manifests copy")
    volumes_meta = copy.get("volumes") or []
    result: list[tuple[dict[str, Any], list[dict[str, Any]]]] = []
    for idx, m_url in enumerate(copy["manifests"]):
        item_id = str(m_url).rstrip("/").split("/")[-2]
        manifest_path = cache_dir / item_id / "manifest.json"
        if not manifest_path.is_file():
            raise FileNotFoundError(f"missing cached manifest: {manifest_path}")
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        canvases = manifest["sequences"][0]["canvases"]
        vol_meta = volumes_meta[idx] if idx < len(volumes_meta) else {"volume": str(idx + 1), "label": manifest.get("label", str(idx + 1))}
        result.append(({**vol_meta, "item_id": item_id}, canvases))
    return result


def import_kandian_zip(
    zip_path: Path,
    source_yaml: Path,
    cache_dir: Path,
    output_dir: Path,
    *,
    prefix: str | None = None,
    min_confidence: float = 0.95,
    min_det_confidence: float = 0.80,
    genre: list[str] | None = None,
) -> dict[str, int]:
    """Import a Kandian OCR zip aligned against cached NAJ/IIIF page images."""
    source = yaml.safe_load(source_yaml.read_text(encoding="utf-8"))
    source_id = str(source["id"])
    unit_prefix = prefix or source_id
    copy = next(c for c in source["copies"] if c.get("kind") == "iiif-manifests")
    volumes = _load_naj_volumes(source, cache_dir)

    dating = [Dating(**d) for d in (source.get("dating") or [])]
    image_rights = Rights(
        licence=Licence(copy.get("licence") or source.get("licence") or "PD"),
        holder=copy.get("holder") or source.get("holder") or "",
        attribution=copy.get("attribution") or source.get("attribution") or "",
        evidence=copy.get("licence_evidence") or source.get("licence_evidence") or "",
    )
    text_rights = Rights(
        licence=Licence.UNKNOWN,
        holder="看典古籍 OCR",
        attribution="看典古籍 OCR export (user-supplied)",
    )

    documents: list[Document] = []
    aligned_pages: list[AlignedPage] = []

    with zipfile.ZipFile(zip_path) as zf:
        zip_pages = _parse_zip_pages(zf)
        global_page = 0
        for vol_idx, (vol_meta, canvases) in enumerate(volumes, start=1):
            vol_num = str(vol_meta.get("volume") or vol_idx)
            vol_label = str(vol_meta.get("label") or f"卷{vol_num}")
            doc_id = f"{source_id}:{vol_num}"
            work_title = str(source.get("work") or source["title"]).strip()
            edition_note = "，".join(part for part in (str(source.get("printing") or "").strip(), str(copy.get("of") or "").strip()) if part)
            doc_title = f"{work_title} {vol_label}（{edition_note}）" if edition_note else f"{work_title} {vol_label}"
            documents.append(
                Document(
                    id=doc_id,
                    title=doc_title,
                    source_refs={source_id: vol_label, "images": str(copy.get("repository") or source.get("url") or "")},
                    holder=copy.get("holder") or source.get("holder"),
                    shelfmark=copy.get("shelfmark") or source.get("shelfmark"),
                    production="printed/woodblock",
                    origin="china",
                    genre=genre or ["dictionary"],
                    text_register=Register(source.get("register") or "kanbun"),
                    dating=dating,
                    image_kind=copy.get("image_kind") or "flat-reproduction",
                    image_rights=image_rights,
                    text_rights=text_rights,
                    meta={"copy": copy.get("id", "naj"), "volume": vol_label, "item_id": vol_meta["item_id"]},
                )
            )
            for seq, canvas in enumerate(canvases):
                global_page += 1
                if global_page not in zip_pages:
                    continue
                local_img = cache_dir / vol_meta["item_id"] / f"{seq + 1:04d}.jpg"
                if not local_img.is_file():
                    raise FileNotFoundError(f"missing cached page image: {local_img}")
                with Image.open(local_img) as im:
                    w, h = im.size
                json_member, jpg_member = zip_pages[global_page]
                aligned_pages.append(
                    AlignedPage(
                        page_no=global_page,
                        volume_index=vol_idx,
                        volume_seq=seq,
                        item_id=vol_meta["item_id"],
                        canvas_id=str(canvas.get("@id") or ""),
                        image_url=str(canvas["images"][0]["resource"]["@id"]),
                        local_image=local_img,
                        width=w,
                        height=h,
                        json_member=json_member,
                        jpg_member=jpg_member,
                    )
                )

        # Pass 1: estimate per-page similarity transforms and collect volume medians.
        transforms: dict[int, tuple[np.ndarray | None, int, float]] = {}
        vol_matrices: dict[int, list[np.ndarray]] = {}
        for ap in aligned_pages:
            z_data = zf.read(ap.jpg_member)
            with Image.open(io.BytesIO(z_data)) as zim:
                z_gray = np.asarray(zim.convert("L"))
            with Image.open(ap.local_image) as nim:
                n_gray = np.asarray(nim.convert("L"))
            mat, inliers, ratio = estimate_similarity(z_gray, n_gray)
            transforms[ap.page_no] = (mat, inliers, ratio)
            if mat is not None:
                vol_matrices.setdefault(ap.volume_index, []).append(mat)

        vol_medians: dict[int, np.ndarray] = {
            v_idx: np.median(np.stack(mats, axis=0), axis=0)
            for v_idx, mats in vol_matrices.items()
            if mats
        }
        all_mats = [m for mats in vol_matrices.values() for m in mats]
        global_median = np.median(np.stack(all_mats, axis=0), axis=0) if all_mats else None

        # Pass 2: build Page, Line, Unit records.
        pages: list[Page] = []
        lines: list[Line] = []
        units: list[Unit] = []
        sift_aligned = 0
        fallback_aligned = 0
        low_confidence = 0

        doc_ids_by_vol = {i + 1: doc.id for i, doc in enumerate(documents)}

        for ap in aligned_pages:
            mat, inliers, ratio = transforms[ap.page_no]
            method_tag = "sift"
            if mat is not None:
                sift_aligned += 1
            else:
                mat = vol_medians.get(ap.volume_index, global_median)
                method_tag = "volume-median"
                fallback_aligned += 1
            doc_id = doc_ids_by_vol[ap.volume_index]
            page_id = f"{source_id}:{ap.page_no}"
            pages.append(
                Page(
                    id=page_id,
                    document_id=doc_id,
                    seq=ap.volume_seq,
                    canvas=ap.canvas_id or None,
                    image=ap.image_url,
                    width=ap.width,
                    height=ap.height,
                    image_kind="flat-reproduction",
                    meta={
                        "kandian_page": ap.page_no,
                        "alignment": method_tag,
                        "sift_inliers": inliers,
                        "sift_inlier_ratio": round(ratio, 4),
                    },
                )
            )
            if mat is None:
                continue
            payload = json.loads(zf.read(ap.json_member).decode("utf-8"))
            for line_idx, raw_line in enumerate(payload.get("text_lines") or []):
                raw_words = raw_line.get("words") or []
                line_text = "".join(str(w.get("text") or "") for w in raw_words)
                line_box = map_polygon_bbox(mat, raw_line.get("position") or [], ap.width, ap.height)
                if line_box is None:
                    continue
                line_id = f"{unit_prefix}:p{ap.page_no:04d}:l{line_idx:03d}"
                line_units: list[Unit] = []
                for char_idx, word in enumerate(raw_words):
                    ch = str(word.get("text") or "").strip()
                    if len(ch) == 1 and ch in PUNCTUATION_CHARS:
                        continue
                    box = map_rect(mat, word.get("position") or [], ap.width, ap.height)
                    if box is None:
                        continue
                    conf = float(word.get("confidence") or 0.0)
                    det_conf = float(word.get("det_confidence") or 0.0)
                    is_confident = len(ch) == 1 and conf >= min_confidence and det_conf >= min_det_confidence
                    if is_confident:
                        unicode_val: str | None = f"U+{ord(ch):04X}"
                        classification = Classification.IDENTIFIED
                        script = refs.script_of(ch)
                        if script is Script.UNKNOWN:
                            script = Script.HAN
                    else:
                        low_confidence += 1
                        unicode_val = None
                        classification = Classification.AMBIGUOUS if ch else Classification.UNIDENTIFIED
                        script = refs.script_of(ch[0]) if ch else Script.HAN
                        if script is Script.UNKNOWN:
                            script = Script.HAN
                    meta: dict[str, Any] = {"kandian_page": ap.page_no}
                    if not is_confident:
                        meta["low_confidence"] = True
                    choices = str(word.get("choices") or "").strip()
                    if choices:
                        meta["kandian_choices"] = choices
                    line_units.append(
                        Unit(
                            id=f"{line_id}:{char_idx}",
                            document_id=doc_id,
                            page_id=page_id,
                            line_id=line_id,
                            seq=char_idx,
                            box=box,
                            kind=UnitKind.CHAR,
                            granularity="char",
                            text_source=ch or None,
                            unicode=unicode_val,
                            classification=classification,
                            script=script,
                            method="import",
                            confidence=Confidence(
                                detection=round(det_conf, 4),
                                text=round(conf, 4),
                                model="kandian-ocr",
                            ),
                            review=ReviewState.MACHINE,
                            upstream={"source": source_id, "kandian_page": str(ap.page_no)},
                            active=True,
                            meta=meta,
                        )
                    )
                if line_units:
                    lines.append(
                        Line(
                            id=line_id,
                            page_id=page_id,
                            seq=line_idx,
                            box=line_box,
                            vertical=True,
                            role="main",
                            text_raw=line_text,
                            text=line_text,
                            match_method="kandian-ocr",
                            meta={"kandian_page": ap.page_no},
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
        "sift_aligned": sift_aligned,
        "fallback_aligned": fallback_aligned,
        "low_confidence": low_confidence,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import a Kandian Guji OCR export zip aligned to NAJ/IIIF scans.")
    parser.add_argument("--zip", type=Path, required=True, help="Path to Kandian export zip")
    parser.add_argument("--source", type=Path, required=True, help="Path to data/sources/<id>.yaml")
    parser.add_argument("--cache-dir", type=Path, default=Path("cache/naj"), help="Local cache of NAJ IIIF volumes")
    parser.add_argument("--output", type=Path, required=True, help="Output dataset directory")
    parser.add_argument("--prefix", type=str, default=None, help="Unit/line ID prefix (defaults to source id)")
    parser.add_argument("--min-confidence", type=float, default=0.95)
    parser.add_argument("--min-det-confidence", type=float, default=0.80)
    args = parser.parse_args(argv)
    stats = import_kandian_zip(
        args.zip,
        args.source,
        args.cache_dir,
        args.output,
        prefix=args.prefix,
        min_confidence=args.min_confidence,
        min_det_confidence=args.min_det_confidence,
    )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
