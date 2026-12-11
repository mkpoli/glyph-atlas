"""Import Shadowscript (古籍影文) Kandian-API Pascal VOC XML annotations onto IIIF scans.

Hellohistory/Shadowscript releases CC-BY-4.0 per-character bounding boxes generated via the
Kandian Guji (看典古籍) API as Pascal VOC XML files (`<name>`, `<bndbox>`). When the paired
PDF images are not stored locally, this importer aligns each XML page directly onto the
corresponding public-domain IIIF scan (v2 or v3) via two-pass uniform-scale ink-projection
alignment:

1. Pass 1 estimates the uniform scale `s` and translation `(tx, ty)` on dense double-page
   spreads and computes the book-wide median scale and offset.
2. Pass 2 refines `(s, tx, ty)` for every page with `s` tightly constrained around the book
   median (preventing scale drift on sparse half-leaf pages), falling back to the book median
   on covers or near-blank pages.

Boxes whose centers fall outside the detected book-paper rectangle (e.g. digital library
watermarks appended to PDF exports) are excluded; every box on the book paper is preserved
under the keep-all-cuts policy (non-CJK/ASCII OCR noise is kept as unlabelled).
"""

from __future__ import annotations

import argparse
import json
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import numpy as np
import yaml
from PIL import Image

from .. import images, refs, tables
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
from .kandian import PUNCTUATION_CHARS

PAGE_NUM_RE = re.compile(r"(\d+)$")
CJK_SCRIPTS = frozenset({Script.HAN, Script.HIRAGANA, Script.KATAKANA})
KEEP_LABEL_EXTRA = frozenset({"々", "〇", "〆", "ヶ", "ヵ"})


@dataclass(frozen=True)
class XmlObject:
    name: str
    xmin: int
    ymin: int
    xmax: int
    ymax: int


@dataclass(frozen=True)
class XmlPage:
    page_no: int
    path: Path
    width: int
    height: int
    objects: tuple[XmlObject, ...]


@dataclass(frozen=True)
class CanvasRef:
    seq: int
    canvas_id: str
    image_url: str
    width: int
    height: int
    local_image: Path


def parse_voc_xml(path: Path) -> XmlPage:
    """Parse a Pascal VOC XML file into an `XmlPage`."""
    match = PAGE_NUM_RE.search(path.stem)
    if not match:
        raise ValueError(f"cannot extract trailing page number from {path.name}")
    page_no = int(match.group(1))
    root = ET.fromstring(path.read_bytes())
    size_el = root.find("size")
    width = int(size_el.findtext("width") or 0) if size_el is not None else 0
    height = int(size_el.findtext("height") or 0) if size_el is not None else 0
    objs: list[XmlObject] = []
    for obj in root.findall("object"):
        name = (obj.findtext("name") or "").strip()
        bb = obj.find("bndbox")
        if bb is None:
            continue
        x1 = int(float(bb.findtext("xmin") or 0))
        y1 = int(float(bb.findtext("ymin") or 0))
        x2 = int(float(bb.findtext("xmax") or 0))
        y2 = int(float(bb.findtext("ymax") or 0))
        if x2 > x1 and y2 > y1:
            objs.append(XmlObject(name=name, xmin=x1, ymin=y1, xmax=x2, ymax=y2))
    return XmlPage(page_no=page_no, path=path, width=width, height=height, objects=tuple(objs))


def load_iiif_canvases(manifest_path: Path, image_dir: Path, prefer_max: bool = True) -> list[CanvasRef]:
    """Load IIIF Presentation v2 or v3 canvases paired with local cached page images."""
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    raw_canvases: list[dict[str, Any]]
    is_v3 = "items" in manifest and "sequences" not in manifest
    if is_v3:
        raw_canvases = list(manifest.get("items") or [])
    else:
        raw_canvases = list((manifest.get("sequences") or [{}])[0].get("canvases") or [])

    canvases: list[CanvasRef] = []
    for seq, canvas in enumerate(raw_canvases):
        local_img = image_dir / f"{seq + 1:04d}.jpg"
        if is_v3:
            canvas_id = str(canvas.get("id") or "")
            width = int(canvas.get("width") or 0)
            height = int(canvas.get("height") or 0)
            body = (canvas.get("items") or [{}])[0].get("items", [{}])[0].get("body") or {}
            image_url = str(body.get("id") or "")
            if prefer_max and "/full/" in image_url:
                image_url = re.sub(r"/full/[^/]+/0/", "/full/max/0/", image_url)
        else:
            canvas_id = str(canvas.get("@id") or "")
            width = int(canvas.get("width") or 0)
            height = int(canvas.get("height") or 0)
            image_url = str(((canvas.get("images") or [{}])[0].get("resource") or {}).get("@id") or "")
        if (width <= 0 or height <= 0) and local_img.is_file():
            with Image.open(local_img) as im:
                width, height = im.size
        canvases.append(
            CanvasRef(
                seq=seq,
                canvas_id=canvas_id,
                image_url=image_url,
                width=width,
                height=height,
                local_image=local_img,
            )
        )
    return canvases


def detect_paper_bounds(rgb: np.ndarray) -> tuple[int, int, int, int]:
    """Return `(x1, y1, x2, y2)` of the warm book paper inside a library scan."""
    h, w = rgb.shape[:2]
    arr = rgb.astype(np.float32)
    # Library desk backgrounds (e.g. Kyoto purple/blue mat) have B - R > 12; warm paper has B - R < 12.
    is_paper = (arr[:, :, 2] - arr[:, :, 0]) < 12.0
    ys = np.where(is_paper.mean(axis=1) > 0.25)[0]
    xs = np.where(is_paper.mean(axis=0) > 0.25)[0]
    if len(xs) < 10 or len(ys) < 10:
        return 0, 0, w, h
    return int(xs[0]), int(ys[0]), int(xs[-1]), int(ys[-1])


def _ink_integral(rgb: np.ndarray) -> np.ndarray:
    arr = rgb.astype(np.float32)
    gray = arr.mean(axis=2)
    is_paper = (arr[:, :, 2] - arr[:, :, 0]) < 12.0
    ink = np.where(is_paper, np.clip((155.0 - gray) / 90.0, 0.0, 1.0), 0.0)
    return np.pad(ink, ((1, 0), (1, 0))).cumsum(axis=0).cumsum(axis=1)


def _score_boxes(ii: np.ndarray, boxes: np.ndarray, s: float, tx: float, ty: float, iw: int, ih: int) -> float:
    x1 = np.clip((boxes[:, 0] * s + tx).astype(np.int32), 0, iw - 1)
    y1 = np.clip((boxes[:, 1] * s + ty).astype(np.int32), 0, ih - 1)
    x2 = np.clip((boxes[:, 2] * s + tx).astype(np.int32), 1, iw)
    y2 = np.clip((boxes[:, 3] * s + ty).astype(np.int32), 1, ih)
    valid = (x2 > x1) & (y2 > y1)
    if not np.any(valid):
        return 0.0
    x1, y1, x2, y2 = x1[valid], y1[valid], x2[valid], y2[valid]
    inside = ii[y2, x2] - ii[y1, x2] - ii[y2, x1] + ii[y1, x1]
    area = np.maximum(1.0, (x2 - x1).astype(np.float32) * (y2 - y1).astype(np.float32))
    # Scale-invariant contrast: mean ink inside box minus mean ink in a 3px halo around it.
    ox1 = np.clip(x1 - 3, 0, iw - 1)
    oy1 = np.clip(y1 - 3, 0, ih - 1)
    ox2 = np.clip(x2 + 3, 1, iw)
    oy2 = np.clip(y2 + 3, 1, ih)
    outer = ii[oy2, ox2] - ii[oy1, ox2] - ii[oy2, ox1] + ii[oy1, ox1]
    ring_area = np.maximum(1.0, (ox2 - ox1).astype(np.float32) * (oy2 - oy1).astype(np.float32) - area)
    ring = np.maximum(0.0, outer - inside)
    return float(((inside / area) - 0.6 * (ring / ring_area)).sum())


def align_xml_page(
    xml_page: XmlPage,
    rgb: np.ndarray,
    *,
    prior_scale: float | None = None,
    prior_tx: float | None = None,
    prior_ty: float | None = None,
) -> tuple[float, float, float, float, str]:
    """Estimate `(scale, tx, ty, score, method)` mapping `xml_page` coords onto `rgb`."""
    ih, iw = rgb.shape[:2]
    px1, py1, px2, py2 = detect_paper_bounds(rgb)
    # Filter to character-sized boxes for alignment scoring.
    min_dim = max(20.0, min(xml_page.width, xml_page.height) * 0.015) if xml_page.width and xml_page.height else 40.0
    cjk_boxes = [
        [o.xmin, o.ymin, o.xmax, o.ymax]
        for o in xml_page.objects
        if (o.xmax - o.xmin) >= min_dim and (o.ymax - o.ymin) >= min_dim
    ]
    if len(cjk_boxes) < 5:
        if prior_scale is not None and prior_tx is not None and prior_ty is not None:
            return prior_scale, prior_tx, prior_ty, 0.0, "book-median"
        s_init = (py2 - py1) / max(1, xml_page.height)
        return s_init, float(px1), float(py1), 0.0, "paper-bounds"

    boxes = np.asarray(cjk_boxes, dtype=np.float32)
    ii = _ink_integral(rgb)

    if prior_scale is not None:
        # Tightly constrain scale around book median; check whether boxes span both halves.
        x_span = float(boxes[:, 2].max() - boxes[:, 0].min())
        spans_both = xml_page.width > 0 and x_span > 0.55 * xml_page.width and len(cjk_boxes) >= 35
        scales = np.linspace(prior_scale * 0.985, prior_scale * 1.015, 7) if spans_both else np.array([prior_scale])
        tx_center = prior_tx if prior_tx is not None else float(px1)
        ty_center = prior_ty if prior_ty is not None else float(py1)
        tx_range = range(int(tx_center) - 35, int(tx_center) + 36, 3)
        ty_range = range(int(ty_center) - 25, int(ty_center) + 26, 3)
    else:
        s_y = (py2 - py1) / max(1, xml_page.height)
        s_x = (px2 - px1) / max(1, xml_page.width)
        s_lo = min(s_x, s_y) * 0.88
        s_hi = max(s_x, s_y) * 1.12
        scales = np.linspace(s_lo, s_hi, 21)
        tx_range = range(max(-40, px1 - 40), px1 + 61, 4)
        ty_range = range(max(-40, py1 - 30), py1 + 41, 4)

    best = (-1.0, float(scales[0]), float(px1), float(py1))
    for s in scales:
        sf = float(s)
        for tx in tx_range:
            for ty in ty_range:
                sc = _score_boxes(ii, boxes, sf, float(tx), float(ty), iw, ih)
                if sc > best[0]:
                    best = (sc, sf, float(tx), float(ty))

    # Fine refinement around best.
    _, bs, btx, bty = best
    fine_scales = np.linspace(bs * 0.992, bs * 1.008, 7) if prior_scale is None else np.array([bs])
    for s in fine_scales:
        sf = float(s)
        for tx in range(int(btx) - 4, int(btx) + 5):
            for ty in range(int(bty) - 4, int(bty) + 5):
                sc = _score_boxes(ii, boxes, sf, float(tx), float(ty), iw, ih)
                if sc > best[0]:
                    best = (sc, sf, float(tx), float(ty))

    method = "ink-align-constrained" if prior_scale is not None else "ink-align"
    return best[1], best[2], best[3], best[0], method


def group_vertical_columns(items: list[tuple[XmlObject, Box]]) -> list[list[tuple[XmlObject, Box]]]:
    """Group `(XmlObject, Box)` pairs into right-to-left vertical columns, top-to-bottom."""
    if not items:
        return []
    widths = [b.w for _, b in items]
    med_w = float(np.median(widths)) if widths else 40.0
    col_thresh = max(12.0, med_w * 0.65)

    # Sort right-to-left by x-center.
    by_x = sorted(items, key=lambda pair: -(pair[1].x + pair[1].w * 0.5))
    columns: list[list[tuple[XmlObject, Box]]] = []
    col_x_means: list[float] = []
    for pair in by_x:
        cx = pair[1].x + pair[1].w * 0.5
        if columns and abs(cx - col_x_means[-1]) <= col_thresh:
            columns[-1].append(pair)
            col_x_means[-1] = float(np.mean([b.x + b.w * 0.5 for _, b in columns[-1]]))
        else:
            columns.append([pair])
            col_x_means.append(cx)

    for col in columns:
        col.sort(key=lambda pair: pair[1].y + pair[1].h * 0.5)
    return columns


def _is_cjk_label(ch: str) -> bool:
    if len(ch) != 1:
        return False
    if ch in KEEP_LABEL_EXTRA:
        return True
    return refs.script_of(ch) in CJK_SCRIPTS


def import_shadowscript_dir(
    xml_dir: Path,
    source_yaml: Path,
    manifest_path: Path,
    image_dir: Path,
    output_dir: Path,
    *,
    prefix: str | None = None,
    genre: list[str] | None = None,
    origin: str | None = None,
    page_offset: int = 0,
    max_pages: int | None = None,
) -> dict[str, int]:
    """Import a directory of Shadowscript Pascal VOC XML files aligned onto IIIF scans."""
    source = yaml.safe_load(source_yaml.read_text(encoding="utf-8"))
    source_id = str(source["id"])
    unit_prefix = prefix or source_id
    copy = next(c for c in source["copies"] if c.get("kind") == "iiif-manifests")
    canvases = load_iiif_canvases(manifest_path, image_dir)

    xml_files = sorted(xml_dir.glob("*.xml"))
    xml_pages = {xp.page_no: xp for xp in (parse_voc_xml(p) for p in xml_files)}

    dating = [Dating(**d) for d in (source.get("dating") or [])]
    image_rights = Rights(
        licence=Licence(copy.get("licence") or source.get("licence") or "PD"),
        holder=copy.get("holder") or source.get("holder") or "",
        attribution=copy.get("attribution") or source.get("attribution") or "",
        evidence=copy.get("licence_evidence") or source.get("licence_evidence") or "",
    )
    text_rights = Rights(
        licence=Licence.CC_BY_4,
        holder="Hellohistory/Shadowscript (看典古籍 API)",
        attribution="Hellohistory/Shadowscript (CC-BY-4.0, annotated via 看典古籍 API)",
        evidence="https://github.com/Hellohistory/Shadowscript",
    )

    vol_meta = (copy.get("volumes") or [{}])[0]
    vol_num = str(vol_meta.get("volume") or "1")
    vol_label = str(vol_meta.get("label") or source.get("title") or source_id)
    doc_id = f"{source_id}:{vol_num}"
    work_title = str(source.get("work") or source["title"]).strip()
    edition_note = "，".join(
        part for part in (str(source.get("printing") or "").strip(), str(copy.get("of") or "").strip()) if part
    )
    doc_title = f"{work_title}（{edition_note}）" if edition_note else work_title

    document = Document(
        id=doc_id,
        title=doc_title,
        source_refs={
            source_id: vol_label,
            "images": str(copy.get("repository") or source.get("url") or ""),
            "annotations": "https://github.com/Hellohistory/Shadowscript",
        },
        holder=copy.get("holder") or source.get("holder"),
        shelfmark=copy.get("shelfmark") or source.get("shelfmark"),
        production=str(source.get("production") or "printed/woodblock"),
        origin=origin or str(source.get("origin") or "china"),
        genre=genre or list(source.get("genre") or ["miscellany"]),
        text_register=Register(source.get("register") or "kanbun"),
        dating=dating,
        image_kind=str(copy.get("image_kind") or "flat-reproduction"),
        image_rights=image_rights,
        text_rights=text_rights,
        meta={"copy": copy.get("id", "iiif"), "volume": vol_label, "item_id": str(vol_meta.get("item") or "")},
    )

    paired: list[tuple[XmlPage, CanvasRef]] = []
    for page_no in sorted(xml_pages):
        canvas_idx = page_no - 1 + page_offset
        if 0 <= canvas_idx < len(canvases):
            canvas = canvases[canvas_idx]
            if canvas.local_image.is_file():
                paired.append((xml_pages[page_no], canvas))
        if max_pages is not None and len(paired) >= max_pages:
            break

    # Pass 1: estimate scale & offset on dense double-page spreads.
    dense_estimates: list[tuple[float, float, float]] = []
    for xp, canvas in paired:
        min_dim = max(20.0, min(xp.width, xp.height) * 0.015) if xp.width and xp.height else 40.0
        big = [o for o in xp.objects if (o.xmax - o.xmin) >= min_dim and (o.ymax - o.ymin) >= min_dim]
        if len(big) < 40 or xp.width <= 0:
            continue
        x_span = max(o.xmax for o in big) - min(o.xmin for o in big)
        if x_span < 0.55 * xp.width:
            continue
        with Image.open(canvas.local_image) as im:
            rgb = np.asarray(im.convert("RGB"))
            cw = im.width
        s, tx, ty, _, _ = align_xml_page(xp, rgb)
        # Normalize to full canvas width so median is resolution-independent.
        factor = canvas.width / cw
        dense_estimates.append((s * factor, tx * factor, ty * factor))

    med_s = float(np.median([e[0] for e in dense_estimates])) if dense_estimates else None
    med_tx = float(np.median([e[1] for e in dense_estimates])) if dense_estimates else None
    med_ty = float(np.median([e[2] for e in dense_estimates])) if dense_estimates else None

    # Pass 2: align every page with constrained scale and emit records.
    pages: list[Page] = []
    lines: list[Line] = []
    units: list[Unit] = []
    aligned_pages = 0
    fallback_pages = 0
    unlabelled = 0
    watermark_skipped = 0

    for xp, canvas in paired:
        with Image.open(canvas.local_image) as im:
            rgb = np.asarray(im.convert("RGB"))
            cw, ch = im.size
        fx = canvas.width / cw
        fy = canvas.height / ch
        prior_s = med_s / fx if med_s is not None else None
        prior_tx = med_tx / fx if med_tx is not None else None
        prior_ty = med_ty / fy if med_ty is not None else None

        s_loc, tx_loc, ty_loc, sc, method = align_xml_page(
            xp, rgb, prior_scale=prior_s, prior_tx=prior_tx, prior_ty=prior_ty
        )
        if method == "book-median":
            fallback_pages += 1
        else:
            aligned_pages += 1

        px1, py1, px2, py2 = detect_paper_bounds(rgb)
        # Convert paper bounds + transform to full IIIF canvas coordinates.
        paper_x1 = px1 * fx - canvas.width * 0.015
        paper_y1 = py1 * fy - canvas.height * 0.015
        paper_x2 = px2 * fx + canvas.width * 0.015
        paper_y2 = py2 * fy + canvas.height * 0.015

        sx = s_loc * fx
        sy = s_loc * fy
        tx = tx_loc * fx
        ty = ty_loc * fy

        page_id = f"{source_id}:{xp.page_no}"
        pages.append(
            Page(
                id=page_id,
                document_id=doc_id,
                seq=canvas.seq,
                canvas=canvas.canvas_id or None,
                image=canvas.image_url,
                width=canvas.width,
                height=canvas.height,
                image_kind="flat-reproduction",
                meta={
                    "kandian_page": xp.page_no,
                    "alignment": method,
                    "align_score": round(sc, 2),
                },
            )
        )

        mapped_items: list[tuple[XmlObject, Box]] = []
        for obj in xp.objects:
            if len(obj.name) == 1 and obj.name in PUNCTUATION_CHARS:
                continue
            x1 = max(0, min(canvas.width - 1, round(obj.xmin * sx + tx)))
            y1 = max(0, min(canvas.height - 1, round(obj.ymin * sy + ty)))
            x2 = max(0, min(canvas.width, round(obj.xmax * sx + tx)))
            y2 = max(0, min(canvas.height, round(obj.ymax * sy + ty)))
            if x2 - x1 < 4 or y2 - y1 < 4:
                continue
            cx = (x1 + x2) * 0.5
            cy = (y1 + y2) * 0.5
            if not (paper_x1 <= cx <= paper_x2 and paper_y1 <= cy <= paper_y2):
                watermark_skipped += 1
                continue
            mapped_items.append((obj, Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1)))

        columns = group_vertical_columns(mapped_items)
        for col_idx, col in enumerate(columns):
            lx1 = min(b.x for _, b in col)
            ly1 = min(b.y for _, b in col)
            lx2 = max(b.x + b.w for _, b in col)
            ly2 = max(b.y + b.h for _, b in col)
            line_id = f"{unit_prefix}:p{xp.page_no:04d}:l{col_idx:03d}"
            line_text = "".join(o.name for o, _ in col)
            line_units: list[Unit] = []
            for char_idx, (obj, box) in enumerate(col):
                ch_str = obj.name
                if _is_cjk_label(ch_str):
                    unicode_val: str | None = f"U+{ord(ch_str):04X}"
                    classification = Classification.IDENTIFIED
                    script = refs.script_of(ch_str)
                    if script is Script.UNKNOWN:
                        script = Script.HAN
                    meta: dict[str, Any] = {"kandian_page": xp.page_no}
                else:
                    unlabelled += 1
                    unicode_val = None
                    classification = Classification.AMBIGUOUS if ch_str else Classification.UNIDENTIFIED
                    script = Script.HAN
                    meta = {"kandian_page": xp.page_no, "low_confidence": True}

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
                        text_source=ch_str or None,
                        unicode=unicode_val,
                        classification=classification,
                        script=script,
                        method="import",
                        confidence=Confidence(model="kandian-ocr"),
                        review=ReviewState.MACHINE,
                        upstream={"source": source_id, "kandian_page": str(xp.page_no)},
                        active=True,
                        meta=meta,
                    )
                )
            if line_units:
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
                        match_method="kandian-ocr",
                        meta={"kandian_page": xp.page_no},
                    )
                )
                units.extend(line_units)

    output_dir.mkdir(parents=True, exist_ok=True)
    tables.write(output_dir / "documents.parquet", [document], Document)
    tables.write(output_dir / "pages.parquet", pages, Page)
    tables.write(output_dir / "lines.parquet", lines, Line)
    tables.write(output_dir / "units.parquet", units, Unit)
    return {
        "documents": 1,
        "pages": len(pages),
        "lines": len(lines),
        "units": len(units),
        "labelled": len(units) - unlabelled,
        "unlabelled": unlabelled,
        "aligned_pages": aligned_pages,
        "fallback_pages": fallback_pages,
        "watermark_skipped": watermark_skipped,
    }


def import_shadowscript_commons_pages(
    xml_dir: Path,
    source_yaml: Path,
    image_dir: Path,
    output_dir: Path,
    *,
    prefix: str | None = None,
    cache_root: Path | None = None,
    register_images: bool = True,
) -> dict[str, int]:
    """Import Shadowscript Pascal VOC XMLs whose coordinates match rasterized Commons PDF pages 1:1."""
    source = yaml.safe_load(source_yaml.read_text(encoding="utf-8"))
    source_id = str(source["id"])
    unit_prefix = prefix or source_id
    copy = next(c for c in source["copies"] if c.get("kind") == "commons-pdf")
    commons_file = str(copy["file"])
    base_url = f"https://commons.wikimedia.org/wiki/Special:FilePath/{quote(commons_file.replace(' ', '_'))}"

    xml_files = sorted(xml_dir.glob("*.xml"))
    xml_pages = {xp.page_no: xp for xp in (parse_voc_xml(p) for p in xml_files)}

    # Match rendered page images by trailing page number (e.g. page-03.jpg -> 3).
    img_by_page: dict[int, Path] = {}
    for img_path in sorted(image_dir.iterdir()):
        if img_path.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            continue
        m = PAGE_NUM_RE.search(img_path.stem)
        if m:
            img_by_page[int(m.group(1))] = img_path

    dating = [Dating(**d) for d in (source.get("dating") or [])]
    image_rights = Rights(
        licence=Licence(copy.get("licence") or source.get("licence") or "PD"),
        holder=copy.get("holder") or source.get("holder") or "",
        attribution=copy.get("attribution") or source.get("attribution") or "",
        evidence=copy.get("licence_evidence") or source.get("licence_evidence") or "",
    )
    text_rights = Rights(
        licence=Licence.CC_BY_4,
        holder="Hellohistory/Shadowscript (看典古籍 API)",
        attribution="Hellohistory/Shadowscript (CC-BY-4.0, annotated via 看典古籍 API)",
        evidence="https://github.com/Hellohistory/Shadowscript",
    )

    doc_id = f"{source_id}:1"
    work_title = str(source.get("work") or source["title"]).strip()
    edition_note = "，".join(
        part for part in (str(source.get("printing") or "").strip(), str(copy.get("of") or "").strip()) if part
    )
    doc_title = f"{work_title}（{edition_note}）" if edition_note else work_title

    document = Document(
        id=doc_id,
        title=doc_title,
        source_refs={
            source_id: commons_file,
            "images": str(copy.get("repository") or source.get("url") or ""),
            "annotations": "https://github.com/Hellohistory/Shadowscript",
        },
        holder=copy.get("holder") or source.get("holder"),
        shelfmark=copy.get("shelfmark") or source.get("shelfmark"),
        production=str(source.get("production") or "printed/woodblock"),
        origin=str(source.get("origin") or "china"),
        genre=list(source.get("genre") or ["dictionary"]),
        text_register=Register(source.get("register") or "kanbun"),
        dating=dating,
        image_kind=str(copy.get("image_kind") or "flat-reproduction"),
        image_rights=image_rights,
        text_rights=text_rights,
        meta={"copy": copy.get("id", "commons"), "file": commons_file},
    )

    pages: list[Page] = []
    lines: list[Line] = []
    units: list[Unit] = []
    unlabelled = 0

    for seq, page_no in enumerate(sorted(xml_pages)):
        if page_no not in img_by_page:
            continue
        xp = xml_pages[page_no]
        img_path = img_by_page[page_no]
        with Image.open(img_path) as im:
            iw, ih = im.size
        sx = iw / xp.width if xp.width > 0 else 1.0
        sy = ih / xp.height if xp.height > 0 else 1.0
        page_url = f"{base_url}#page={page_no}"
        if register_images:
            images.register(img_path, page_url, root=cache_root, width=iw, height=ih)

        page_id = f"{source_id}:{page_no}"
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
                meta={"kandian_page": page_no, "alignment": "exact-1to1"},
            )
        )

        mapped_items: list[tuple[XmlObject, Box]] = []
        for obj in xp.objects:
            if len(obj.name) == 1 and obj.name in PUNCTUATION_CHARS:
                continue
            x1 = max(0, min(iw - 1, round(obj.xmin * sx)))
            y1 = max(0, min(ih - 1, round(obj.ymin * sy)))
            x2 = max(0, min(iw, round(obj.xmax * sx)))
            y2 = max(0, min(ih, round(obj.ymax * sy)))
            if x2 - x1 < 4 or y2 - y1 < 4:
                continue
            mapped_items.append((obj, Box(x=x1, y=y1, w=x2 - x1, h=y2 - y1)))

        columns = group_vertical_columns(mapped_items)
        for col_idx, col in enumerate(columns):
            lx1 = min(b.x for _, b in col)
            ly1 = min(b.y for _, b in col)
            lx2 = max(b.x + b.w for _, b in col)
            ly2 = max(b.y + b.h for _, b in col)
            line_id = f"{unit_prefix}:p{page_no:04d}:l{col_idx:03d}"
            line_text = "".join(o.name for o, _ in col)
            line_units: list[Unit] = []
            for char_idx, (obj, box) in enumerate(col):
                ch_str = obj.name
                if _is_cjk_label(ch_str):
                    unicode_val: str | None = f"U+{ord(ch_str):04X}"
                    classification = Classification.IDENTIFIED
                    script = refs.script_of(ch_str)
                    if script is Script.UNKNOWN:
                        script = Script.HAN
                    meta: dict[str, Any] = {"kandian_page": page_no}
                else:
                    unlabelled += 1
                    unicode_val = None
                    classification = Classification.AMBIGUOUS if ch_str else Classification.UNIDENTIFIED
                    script = Script.HAN
                    meta = {"kandian_page": page_no, "low_confidence": True}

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
                        text_source=ch_str or None,
                        unicode=unicode_val,
                        classification=classification,
                        script=script,
                        method="import",
                        confidence=Confidence(model="kandian-ocr"),
                        review=ReviewState.MACHINE,
                        upstream={"source": source_id, "kandian_page": str(page_no)},
                        active=True,
                        meta=meta,
                    )
                )
            if line_units:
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
                        match_method="kandian-ocr",
                        meta={"kandian_page": page_no},
                    )
                )
                units.extend(line_units)

    output_dir.mkdir(parents=True, exist_ok=True)
    tables.write(output_dir / "documents.parquet", [document], Document)
    tables.write(output_dir / "pages.parquet", pages, Page)
    tables.write(output_dir / "lines.parquet", lines, Line)
    tables.write(output_dir / "units.parquet", units, Unit)
    return {
        "documents": 1,
        "pages": len(pages),
        "lines": len(lines),
        "units": len(units),
        "labelled": len(units) - unlabelled,
        "unlabelled": unlabelled,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Import Shadowscript Kandian VOC XMLs aligned to IIIF or Commons PDF scans.")
    parser.add_argument("--xml-dir", type=Path, required=True, help="Directory of Pascal VOC .xml files")
    parser.add_argument("--source", type=Path, required=True, help="Path to data/sources/<id>.yaml")
    parser.add_argument("--manifest", type=Path, default=None, help="Local IIIF manifest.json (for IIIF alignment mode)")
    parser.add_argument("--image-dir", type=Path, required=True, help="Directory of cached page images")
    parser.add_argument("--output", type=Path, required=True, help="Output dataset directory")
    parser.add_argument("--prefix", type=str, default=None, help="Unit/line ID prefix (defaults to source id)")
    parser.add_argument("--page-offset", type=int, default=0, help="Canvas index offset relative to XML page number")
    parser.add_argument("--cache-root", type=Path, default=None, help="Override cache root for images.register")
    args = parser.parse_args(argv)
    if args.manifest is not None:
        stats = import_shadowscript_dir(
            args.xml_dir,
            args.source,
            args.manifest,
            args.image_dir,
            args.output,
            prefix=args.prefix,
            page_offset=args.page_offset,
        )
    else:
        stats = import_shadowscript_commons_pages(
            args.xml_dir,
            args.source,
            args.image_dir,
            args.output,
            prefix=args.prefix,
            cache_root=args.cache_root,
        )
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
