"""Import evidence glyph crops from IRG Working Set 2024 (Ext. K planned, etc.) via IRG ORT.

Reads `irg-ws2024.tsv` (serial, ids, radical, strokes, sources, status, unifiedTo), fetches
per-serial `data-evidence` metadata from the IRG Online Review Tool
(`https://hc.jsecs.org/irg/ws2024/app/index.php?id=<serial>`), downloads the referenced evidence
images/PDFs into `cache/irg-ws2024/evidence/`, detects submitter red-box annotations, and cuts
each target character into a standalone WebP crop under `cache/irg-ws2024/crops/`.

Every evidence item is kept per the keep-every-cut policy (寧濫毋缺):
- When one or more red-bordered boxes are detected on an evidence page, each box is inset past its
  red stroke and cut into a standalone WebP crop (`meta["box_method"] = "red_box"`).
- When no red box is detected (grayscale scan, unboxed excerpt, or non-red highlight), the full
  evidence image is kept as a fallback crop flagged with `review=ReviewState.MACHINE` and
  `meta["box_method"] = "fallback"` for on-site recutting.
"""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
import subprocess
import tempfile
import unicodedata
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote

import yaml
from PIL import Image

from .. import rights, style, tables
from ..registry import SOURCES
from ..schema import (
    Classification,
    Document,
    Licence,
    ReviewState,
    Rights,
    Script,
    Unit,
    UnitKind,
)
from .honkoku_data import cache_root

#: The source id of `data/sources/irg-ws2024.yaml`.
SOURCE = "irg-ws2024"
SOURCE_FILE = SOURCES / f"{SOURCE}.yaml"
DOCUMENT_ID = "irg-ws2024:evidence"

TSV_FILE = "irg-ws2024.tsv"
ORT_DIR = "ort"
EVIDENCE_DIR = "evidence"
BITMAPS_DIR = "bitmaps"
CROPS_DIR = "crops"

USER_AGENT = "glyph-atlas-importer/1.0 (+https://glyphatlas.org)"
WEBP_QUALITY = 92
PDF_DPI = 200
MAX_DETECT_PIXELS = 16_000_000
REF_NCC_HIGH = 0.45
REF_NCC_UNIQUE = 0.32
REF_NCC_MARGIN = 0.12

DATA_EVIDENCE_RE = re.compile(r'data-evidence="([^"]+)"')
UCS_RE = re.compile(r"^U\+([0-9A-Fa-f]{4,6})$")
WS_REF_RE = re.compile(r"^WS2024-(\d{5})$", re.IGNORECASE)
SAFE_TOKEN_RE = re.compile(r"[^A-Za-z0-9._-]+")


@dataclass(frozen=True)
class WsRow:
    """One row of `irg-ws2024.tsv`."""

    serial: str
    ids: str
    radical: str
    strokes: str
    sources: tuple[str, ...]
    status: str
    unified_to: str


@dataclass(frozen=True)
class EvidenceItem:
    """One evidence file attached to a WS2024 source reference."""

    serial: str
    source_ref: str
    region: str
    evidence_no: str
    path: str
    description: str
    ids: str | None
    unicode: str | None
    status: str
    unified_to: str


def source_file() -> dict[str, Any]:
    """`data/sources/irg-ws2024.yaml`: licence, URLs, and access templates."""
    return yaml.safe_load(SOURCE_FILE.read_text(encoding="utf-8"))


def default_cache() -> Path:
    """`cache/irg-ws2024`, the local cache directory for TSV, ORT JSON, evidence, and crops."""
    return cache_root() / SOURCE


def document_of(raw: dict[str, Any]) -> Document:
    """The single collection document representing IRG WS2024 evidence glyph crops."""
    image_rights = Rights(
        licence=Licence(raw["licence"]),
        holder=raw["holder"],
        attribution=raw["attribution"],
        evidence=raw.get("licence_evidence"),
        checked=rights.resolve(licence=raw.get("licence"), url=raw.get("licence_evidence")).checked,
    )
    text_licence = raw.get("text_licence", "CC0-1.0")
    text_rights = Rights(
        licence=Licence(text_licence),
        holder=raw["holder"],
        attribution=raw["attribution"],
        evidence=raw.get("licence_evidence"),
        checked=rights.resolve(licence=text_licence, url=raw.get("licence_evidence")).checked,
    )
    return Document(
        id=DOCUMENT_ID,
        title="IRG Working Set 2024",
        origin="unknown",
        source_refs={SOURCE: "ws2024"},
        holder=raw["holder"],
        production="unknown",
        genre=["dictionary"],
        image_rights=image_rights,
        text_rights=text_rights,
        meta={"url": raw["url"]},
    )


def parse_tsv(text: str) -> dict[str, WsRow]:
    """Parse `irg-ws2024.tsv` into `{serial: WsRow}`."""
    rows: dict[str, WsRow] = {}
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 6:
            continue
        serial = parts[0].strip().zfill(5)
        ids = unicodedata.normalize("NFC", parts[1].strip())
        radical = parts[2].strip()
        strokes = parts[3].strip()
        sources = tuple(s for s in parts[4].strip().split() if s)
        status = parts[5].strip().lower()
        unified_to = parts[6].strip() if len(parts) > 6 else ""
        rows[serial] = WsRow(
            serial=serial,
            ids=ids,
            radical=radical,
            strokes=strokes,
            sources=sources,
            status=status,
            unified_to=unified_to,
        )
    return rows


def resolve_unified_ucs(serial: str, rows: dict[str, WsRow]) -> str | None:
    """Follow `unifiedTo` chains (`WS2024-xxxxx` -> `U+XXXX`) with loop detection."""
    seen: set[str] = set()
    current: str | None = serial
    while current and current not in seen:
        seen.add(current)
        row = rows.get(current)
        if row is None or not row.unified_to:
            return None
        target = row.unified_to.strip()
        if m := UCS_RE.fullmatch(target):
            return f"U+{m.group(1).upper()}"
        if m := WS_REF_RE.fullmatch(target):
            current = m.group(1)
            continue
        return None
    return None


def primary_ids(raw_ids: str | None) -> str | None:
    """Return the first non-empty IDS alternative from a `;`-separated string."""
    if not raw_ids:
        return None
    for part in raw_ids.split(";"):
        cleaned = unicodedata.normalize("NFC", part.strip())
        if cleaned:
            return cleaned
    return None


def parse_ort_evidence(page_html: str) -> dict[str, Any]:
    """Extract the `data-evidence` JSON object from an IRG ORT `index.php?id=...` page."""
    match = DATA_EVIDENCE_RE.search(page_html)
    if not match:
        return {}
    try:
        parsed = json.loads(html_lib.unescape(match.group(1)))
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def detect_red_boxes(image: Image.Image) -> list[tuple[int, int, int, int]]:
    """Detect submitter red highlight boxes on an IRG evidence image and inset past the red stroke.

    Returns all detected `(x, y, w, h)` integer rectangles in pixel coordinates, sorted top-to-bottom,
    left-to-right. Returns `[]` when no enclosed red box is found.
    """
    import numpy as np

    orig_w, orig_h = image.size
    if orig_w < 16 or orig_h < 16:
        return []

    work_img = image.convert("RGB")
    if orig_w * orig_h > MAX_DETECT_PIXELS:
        scale = (MAX_DETECT_PIXELS / float(orig_w * orig_h)) ** 0.5
        work_img = work_img.resize(
            (max(16, round(orig_w * scale)), max(16, round(orig_h * scale))),
            Image.Resampling.BILINEAR,
        )

    rgb = np.asarray(work_img, dtype=np.int16)
    height, width = rgb.shape[:2]

    r, g, b = rgb[:, :, 0], rgb[:, :, 1], rgb[:, :, 2]
    # Hue-purity gate: require (R - G) >= 0.7 * (R - B) so warm sepia/ochre paper (where G >> B)
    # never triggers false red-box detections while pure red, crimson, and soft pink-red pass.
    pure_red = 10 * (r - g) >= 7 * (r - b)
    strict = (r >= 150) & ((r - g) >= 60) & ((r - b) >= 60) & pure_red
    relaxed = (r >= 130) & ((r - g) >= 40) & ((r - b) >= 40) & pure_red
    boxes = _extract_boxes_from_mask(strict, width, height)
    extra = _extract_boxes_from_mask(relaxed, width, height)
    merged = list(boxes)
    for cand in extra:
        if not any(_boxes_overlap(cand, existing) for existing in merged):
            merged.append(cand)
    if width != orig_w or height != orig_h:
        inv_x = orig_w / float(width)
        inv_y = orig_h / float(height)
        rescaled: list[tuple[int, int, int, int]] = []
        for x, y, w, h in merged:
            x0 = max(0, min(orig_w - 1, round(x * inv_x)))
            y0 = max(0, min(orig_h - 1, round(y * inv_y)))
            x1 = max(x0 + 1, min(orig_w, round((x + w) * inv_x)))
            y1 = max(y0 + 1, min(orig_h, round((y + h) * inv_y)))
            rescaled.append((x0, y0, x1 - x0, y1 - y0))
        merged = rescaled
    merged.sort(key=lambda b: (b[1], b[0]))
    return merged


def _boxes_overlap(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    ix = max(0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0, min(ay + ah, by + bh) - max(ay, by))
    if ix == 0 or iy == 0:
        return False
    inter = ix * iy
    return inter / float(min(aw * ah, bw * bh)) >= 0.3


def _is_enclosed_frame(sub: Any, w: int, h: int) -> bool:
    """Return True when red pixels span at least three edges of the candidate bounding box."""
    import numpy as np

    band = max(2, min(16, min(w, h) // 5))
    top_cov = float(np.any(sub[:band, :], axis=0).mean())
    bot_cov = float(np.any(sub[-band:, :], axis=0).mean())
    left_cov = float(np.any(sub[:, :band], axis=1).mean())
    right_cov = float(np.any(sub[:, -band:], axis=1).mean())
    strong_edges = sum(cov >= 0.35 for cov in (top_cov, bot_cov, left_cov, right_cov))
    return strong_edges >= 3


def _extract_boxes_from_mask(mask: Any, width: int, height: int) -> list[tuple[int, int, int, int]]:
    import numpy as np
    from scipy import ndimage

    # Close tiny 1-2px JPEG breaks in box borders.
    structure = np.ones((3, 3), dtype=bool)
    closed = ndimage.binary_closing(mask, structure=structure)
    labeled, num_labels = ndimage.label(closed, structure=structure)
    if num_labels == 0:
        return []

    slices = ndimage.find_objects(labeled)
    candidates: list[tuple[int, int, int, int]] = []
    min_side = max(12, int(min(width, height) * 0.01))

    for label_idx, slc in enumerate(slices, start=1):
        if slc is None:
            continue
        ys, xs = slc
        x, y = int(xs.start), int(ys.start)
        w, h = int(xs.stop - xs.start), int(ys.stop - ys.start)
        if w < min_side or h < min_side:
            continue
        if w > width * 0.95 and h > height * 0.95:
            continue
        aspect = max(w / h, h / w)
        if aspect > 4.0:
            continue
        area = int(np.count_nonzero(labeled[slc] == label_idx))
        # A hollow box/circle has a modest fill ratio (< 0.75) and spans at least 3 edges.
        fill_ratio = area / float(w * h)
        if fill_ratio > 0.75:
            continue

        sub = mask[y : y + h, x : x + w]
        if not _is_enclosed_frame(sub, w, h):
            continue

        # Estimate border stroke thickness by measuring contiguous red runs from each edge inward.
        inset = _estimate_border_inset(sub, w, h)
        ix = x + inset
        iy = y + inset
        iw = w - 2 * inset
        ih = h - 2 * inset
        if iw >= 8 and ih >= 8:
            candidates.append((ix, iy, iw, ih))

    # Drop boxes wholly nested inside another detected box (e.g. inner contour artifacts).
    filtered = [
        box
        for i, box in enumerate(candidates)
        if not any(
            i != j
            and other[0] <= box[0]
            and other[1] <= box[1]
            and other[0] + other[2] >= box[0] + box[2]
            and other[1] + other[3] >= box[1] + box[3]
            for j, other in enumerate(candidates)
        )
    ]
    filtered.sort(key=lambda b: (b[1], b[0]))
    return filtered


def _estimate_border_inset(sub: Any, w: int, h: int) -> int:
    """Estimate red border stroke width in pixels to inset cleanly inside the box."""
    import numpy as np

    max_probe = max(2, min(20, min(w, h) // 6))
    runs: list[int] = []
    mid_y, mid_x = h // 2, w // 2
    for line in (
        sub[mid_y, :max_probe],
        sub[mid_y, -max_probe:][::-1],
        sub[:max_probe, mid_x],
        sub[-max_probe:, mid_x][::-1],
    ):
        run = 0
        for px in line:
            if px:
                run += 1
            elif run > 0:
                break
        if run > 0:
            runs.append(run)
    if not runs:
        return max(1, min(4, min(w, h) // 20))
    return min(max_probe, int(np.median(runs)) + 1)


def _ink_ncc_vector(image: Image.Image) -> Any:
    """Return a unit-norm, zero-mean 32x32 ink vector for NCC glyph comparison, or None if blank."""
    import numpy as np

    arr = np.asarray(image.convert("L"), dtype=np.float32)
    lo = float(arr.min())
    hi = float(np.percentile(arr, 95))
    if hi - lo < 10:
        return None
    ink = np.clip((hi - arr) / (hi - lo), 0.0, 1.0)
    ys, xs = np.where(ink > 0.25)
    if len(xs) >= 4:
        ink = ink[int(ys.min()) : int(ys.max()) + 1, int(xs.min()) : int(xs.max()) + 1]
    # Add a small zero-ink border so single-stroke glyphs retain non-zero variance after resize.
    pad = max(1, min(ink.shape[0], ink.shape[1]) // 8)
    ink = np.pad(ink, pad_width=pad, mode="constant", constant_values=0.0)
    tile = Image.fromarray((ink * 255).astype(np.uint8)).resize((32, 32), Image.Resampling.BILINEAR)
    vec = np.asarray(tile, dtype=np.float32).ravel()
    vec = vec - float(vec.mean())
    norm = float(np.linalg.norm(vec))
    return vec / norm if norm > 1e-6 else None


def score_boxes_against_reference(
    page_img: Image.Image,
    boxes: list[tuple[int, int, int, int]],
    ref_img: Image.Image,
) -> list[float]:
    """Compute mean-centered NCC scores in [-1, 1] between `ref_img` and each box on `page_img`."""
    import numpy as np

    rv = _ink_ncc_vector(ref_img)
    if rv is None:
        return [-1.0] * len(boxes)
    width, height = page_img.size
    scores: list[float] = []
    for x, y, w, h in boxes:
        left, top = max(0, x), max(0, y)
        right, bottom = min(x + w, width), min(y + h, height)
        if right <= left or bottom <= top:
            scores.append(-1.0)
            continue
        cv = _ink_ncc_vector(page_img.crop((left, top, right, bottom)))
        scores.append(float(np.dot(rv, cv)) if cv is not None else -1.0)
    return scores


def select_matching_boxes(scores: list[float]) -> set[int]:
    """Select box indices that confidently match the ORT reference glyph on a multi-box page.

    Accepts all boxes clearing `REF_NCC_HIGH` (0.45), or—when none clear 0.45—the single best box
    when it clears `REF_NCC_UNIQUE` (0.32) and beats the runner-up by at least `REF_NCC_MARGIN` (0.12).
    """
    if not scores:
        return set()
    high = {i for i, s in enumerate(scores) if s >= REF_NCC_HIGH}
    if high:
        return high
    order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
    best_i = order[0]
    best = scores[best_i]
    second = scores[order[1]] if len(order) > 1 else -1.0
    if best >= REF_NCC_UNIQUE and (best - second) >= REF_NCC_MARGIN:
        return {best_i}
    return set()


def load_reference_glyph(path: Path) -> Image.Image | None:
    """Load a cached ORT reference glyph (SVG via PyMuPDF, or PNG/JPEG via Pillow)."""
    if not path.is_file() or path.stat().st_size == 0:
        return None
    if path.suffix.lower() == ".svg" or path.read_bytes()[:256].lstrip().startswith((b"<svg", b"<?xml")):
        try:
            import pymupdf

            with pymupdf.open(path) as doc:
                if len(doc) == 0:
                    return None
                pix = doc[0].get_pixmap(dpi=150, alpha=False)
                return Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
        except (ImportError, OSError, RuntimeError, ValueError):
            return None
    try:
        with Image.open(path) as img:
            img.load()
            if img.mode in ("RGBA", "LA") or "transparency" in img.info:
                rgba = img.convert("RGBA")
                bg = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
                return Image.alpha_composite(bg, rgba).convert("RGB")
            return img.convert("RGB")
    except OSError:
        return None


def ensure_reference_glyph(
    cache: Path,
    source_ref: str,
    raw: dict[str, Any],
    *,
    offline: bool = False,
) -> Image.Image | None:
    """Return the ORT reference glyph image for `source_ref`, downloading unless `offline=True`."""
    safe = _safe_token(source_ref)
    for ext in (".png", ".svg"):
        existing = cache / BITMAPS_DIR / f"{safe}{ext}"
        if existing.is_file() and existing.stat().st_size > 0:
            loaded = load_reference_glyph(existing)
            if loaded is not None:
                return loaded
    if offline:
        return None
    template = raw.get("access", {}).get("bitmap")
    if not template:
        return None
    url = template.format(ref=quote(source_ref))
    dest = cache / BITMAPS_DIR / f"{safe}.svg"
    try:
        _download(url, dest, timeout=20.0)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None
    return load_reference_glyph(dest)


def _download(url: str, dest: Path, *, timeout: float = 30.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    tmp = dest.with_suffix(dest.suffix + ".part")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = resp.read()
    if not data:
        raise ValueError(f"empty response from {url}")
    tmp.write_bytes(data)
    tmp.replace(dest)
    return dest


def ensure_tsv(cache: Path, raw: dict[str, Any], *, refresh: bool = False) -> Path:
    path = cache / TSV_FILE
    if refresh or not path.is_file():
        _download(raw["access"]["tsv"], path, timeout=60.0)
    return path


def ensure_ort_evidence(
    cache: Path,
    serial: str,
    raw: dict[str, Any],
    *,
    offline: bool = False,
    refresh: bool = False,
) -> dict[str, Any]:
    dest = cache / ORT_DIR / f"{serial}.json"
    if not refresh and dest.is_file():
        try:
            return json.loads(dest.read_text(encoding="utf-8"))
        except ValueError:
            pass
    if offline:
        return {}
    url = raw["access"]["ort_page"].format(serial=quote(serial))
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=30.0) as resp:
            page_html = resp.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError, OSError):
        return {}
    parsed = parse_ort_evidence(page_html)
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".json.part")
    tmp.write_text(json.dumps(parsed, ensure_ascii=False), encoding="utf-8")
    tmp.replace(dest)
    return parsed


def _evidence_cache_path(cache: Path, evidence_path: str) -> Path | None:
    norm = evidence_path.lstrip("/")
    if not norm or ".." in Path(norm).parts:
        return None
    return cache / EVIDENCE_DIR / norm


def ensure_evidence_file(
    cache: Path,
    evidence_path: str,
    raw: dict[str, Any],
    *,
    offline: bool = False,
) -> Path | None:
    dest = _evidence_cache_path(cache, evidence_path)
    if dest is None:
        return None
    if dest.is_file() and dest.stat().st_size > 0:
        return dest
    if offline:
        return None
    norm = "/" + evidence_path.lstrip("/")
    url = raw["access"]["evidence"].format(path=quote(norm, safe="/"))
    try:
        return _download(url, dest, timeout=30.0)
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        return None


def rasterize_evidence(path: Path) -> list[Image.Image]:
    """Open an image or rasterize every page of a PDF into RGB PIL Images."""
    if path.suffix.lower() == ".pdf" or path.read_bytes()[:5] == b"%PDF-":
        try:
            import pymupdf

            pages: list[Image.Image] = []
            with pymupdf.open(path) as doc:
                for page in doc:
                    pix = page.get_pixmap(dpi=PDF_DPI, alpha=False)
                    pages.append(Image.frombytes("RGB", (pix.width, pix.height), pix.samples))
            return pages
        except ImportError:
            with tempfile.TemporaryDirectory() as tmpdir:
                prefix = Path(tmpdir) / "page"
                subprocess.run(
                    [
                        "pdftoppm",
                        "-png",
                        "-r",
                        str(PDF_DPI),
                        str(path),
                        str(prefix),
                    ],
                    check=True,
                    capture_output=True,
                )
                pages = []
                for png in sorted(Path(tmpdir).glob("page-*.png")):
                    with Image.open(png) as img:
                        img.load()
                        pages.append(img.convert("RGB"))
                return pages
    with Image.open(path) as img:
        img.load()
        return [img.convert("RGB")]


def _safe_token(value: str) -> str:
    return SAFE_TOKEN_RE.sub("_", value.strip()) or "item"


def _crop_spec_hash(evidence_path: str, page_idx: int, box: tuple[int, int, int, int] | None) -> str:
    tail = f"{box[0]},{box[1]},{box[2]},{box[3]}" if box is not None else "full"
    return hashlib.sha256(f"{evidence_path}:p{page_idx}:{tail}".encode()).hexdigest()[:12]


def materialize_crop(
    image: Image.Image,
    dest: Path,
    box: tuple[int, int, int, int] | None,
) -> str:
    """Save `box` (or full `image` when `box is None`) as WebP at `dest` and return SHA-256."""
    if dest.is_file() and dest.stat().st_size > 0:
        return _sha256(dest)
    if box is not None:
        x, y, w, h = box
        width, height = image.size
        left = max(0, x)
        top = max(0, y)
        right = min(x + w, width)
        bottom = min(y + h, height)
        cropped = image.crop((left, top, right, bottom)) if (right > left and bottom > top) else image
    else:
        cropped = image
    if cropped.mode not in ("RGB", "RGBA"):
        cropped = cropped.convert("RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".webp.part")
    cropped.save(tmp, format="WEBP", quality=WEBP_QUALITY, method=4)
    tmp.replace(dest)
    return _sha256(dest)


def iter_evidence_items(
    rows: dict[str, WsRow],
    cache: Path,
    raw: dict[str, Any],
    *,
    serials: set[str] | None = None,
    offline: bool = False,
    refresh_ort: bool = False,
) -> Iterator[EvidenceItem]:
    """Yield every `EvidenceItem` listed in ORT `data-evidence` for the selected WS2024 serials."""
    for serial in sorted(rows):
        if serials is not None and serial not in serials:
            continue
        row = rows[serial]
        ev_map = ensure_ort_evidence(cache, serial, raw, offline=offline, refresh=refresh_ort)
        if not ev_map:
            continue
        code_point = resolve_unified_ucs(serial, rows)
        tsv_ids = primary_ids(row.ids)

        for source_ref, payload in sorted(ev_map.items()):
            if not isinstance(payload, dict):
                continue
            info_data = (payload.get("info") or {}).get("data") or {}
            ids = tsv_ids or primary_ids(str(info_data.get("IDS") or ""))
            for idx, ev in enumerate(payload.get("evidence") or ()):
                if not isinstance(ev, dict):
                    continue
                ev_path = str(ev.get("path") or "").strip()
                if not ev_path:
                    continue
                yield EvidenceItem(
                    serial=serial,
                    source_ref=str(ev.get("source_reference") or source_ref),
                    region=str(ev.get("region") or ""),
                    evidence_no=str(ev.get("evidence_no") if ev.get("evidence_no") is not None else idx),
                    path=ev_path,
                    description=str(ev.get("description") or "").strip(),
                    ids=ids,
                    unicode=code_point,
                    status=row.status,
                    unified_to=row.unified_to,
                )


def unit_of(
    item: EvidenceItem,
    raw: dict[str, Any],
    *,
    page_idx: int,
    box_idx: int | None,
    box: tuple[int, int, int, int] | None,
    rel_path: str,
    sha256: str,
    ambiguous_multi_box: bool = False,
    ref_ncc: float | None = None,
) -> Unit:
    """Convert one materialized IRG WS2024 evidence cut into a `Unit`."""
    if ambiguous_multi_box:
        classification = Classification.UNIDENTIFIED
        text_source = None
        code_point = None
    elif item.unicode is not None:
        classification = Classification.IDENTIFIED
        text_source = chr(int(item.unicode.removeprefix("U+"), 16))
        code_point = item.unicode
    elif item.ids is not None:
        classification = Classification.UNENCODED
        text_source = item.ids
        code_point = None
    else:
        classification = Classification.UNIDENTIFIED
        text_source = None
        code_point = None

    ws_code = f"WS2024-{item.serial}"
    suffix = f"b{box_idx}" if box_idx is not None else "full"
    unit_id = f"{SOURCE}:{item.serial}:{item.source_ref}:e{item.evidence_no}:p{page_idx}:{suffix}"
    norm_path = "/" + item.path.lstrip("/")

    upstream: dict[str, str] = {
        "source": SOURCE,
        "ref": f"{ws_code}/{item.source_ref}",
        "ws2024_serial": item.serial,
        "ws2024_code": ws_code,
        "source_reference": item.source_ref,
        "evidence_no": item.evidence_no,
        "ws2024_status": item.status,
        "ort_url": raw["access"]["ort_page"].format(serial=quote(item.serial)),
        "evidence_url": raw["access"]["evidence"].format(path=quote(norm_path, safe="/")),
    }
    if item.region:
        upstream["region"] = item.region
    if item.ids:
        upstream["candidate_ids" if ambiguous_multi_box else "ids"] = item.ids
    if ambiguous_multi_box and item.unicode:
        upstream["candidate_unicode"] = item.unicode
    if item.unified_to:
        upstream["unified_to"] = item.unified_to
    if item.description:
        upstream["description"] = item.description
    if box is not None:
        upstream["box"] = ",".join(str(v) for v in box)

    meta: dict[str, Any] = {
        "ws2024_serial": item.serial,
        "source_reference": item.source_ref,
        "box_method": "red_box" if box is not None else "fallback",
    }
    if box is None:
        meta["unboxed"] = True
    if ambiguous_multi_box:
        meta["ambiguous_multi_box"] = True
    if ref_ncc is not None:
        meta["ref_ncc"] = round(ref_ncc, 3)
        if not ambiguous_multi_box and box is not None:
            meta["box_method"] = "red_box_ref"

    return Unit(
        id=unit_id,
        document_id=DOCUMENT_ID,
        page_id=None,
        crop=raw["access"]["crop"].format(path=quote(rel_path)),
        crop_sha256=sha256,
        kind=UnitKind.CHAR,
        granularity="char",
        text_source=text_source,
        unicode=code_point,
        classification=classification,
        script=Script.HAN,
        style=style.UNASSESSED,
        method="detect" if box is not None else "import",
        review=ReviewState.MACHINE,
        upstream=upstream,
        meta=meta,
    )


def import_all(
    out: Path,
    *,
    cache: Path | None = None,
    tsv_path: Path | None = None,
    serials: set[str] | None = None,
    refresh: bool = False,
    offline: bool = False,
    limit: int | None = None,
) -> dict[str, int]:
    """Import IRG WS2024 evidence crops into `out` (`documents.parquet`, `units.parquet`)."""
    out = Path(out)
    cache = Path(cache) if cache is not None else default_cache()
    raw = source_file()

    src_tsv = Path(tsv_path) if tsv_path is not None else ensure_tsv(cache, raw, refresh=refresh)
    rows = parse_tsv(src_tsv.read_text(encoding="utf-8"))

    counts: Counter[str] = Counter(
        red_box=0,
        ref_disambiguated=0,
        ambiguous_multi_box=0,
        fallback_full=0,
        missing_evidence=0,
    )
    units: list[Unit] = []
    seen_serials: set[str] = set()

    for item in iter_evidence_items(
        rows,
        cache,
        raw,
        serials=serials,
        offline=offline,
        refresh_ort=refresh,
    ):
        if limit is not None and len(units) >= limit:
            break
        ev_file = ensure_evidence_file(cache, item.path, raw, offline=offline)
        if ev_file is None:
            counts["missing_evidence"] += 1
            continue
        try:
            pages = rasterize_evidence(ev_file)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
            counts["missing_evidence"] += 1
            continue

        for page_idx, page_img in enumerate(pages):
            if limit is not None and len(units) >= limit:
                break
            boxes = detect_red_boxes(page_img)
            if boxes:
                ref_scores: list[float] | None = None
                matched_indices: set[int] = set()
                if len(boxes) > 1:
                    ref_img = ensure_reference_glyph(cache, item.source_ref, raw, offline=offline)
                    if ref_img is not None:
                        ref_scores = score_boxes_against_reference(page_img, boxes, ref_img)
                        matched_indices = select_matching_boxes(ref_scores)
                for box_idx, box in enumerate(boxes):
                    if limit is not None and len(units) >= limit:
                        break
                    ambiguous = len(boxes) > 1 and box_idx not in matched_indices
                    score = ref_scores[box_idx] if ref_scores is not None else None
                    spec = _crop_spec_hash(item.path, page_idx, box)
                    fname = f"{item.serial}_{_safe_token(item.source_ref)}_e{item.evidence_no}_p{page_idx}_b{box_idx}_{spec}.webp"
                    rel_path = f"{CROPS_DIR}/{fname}"
                    sha256 = materialize_crop(page_img, cache / rel_path, box)
                    units.append(
                        unit_of(
                            item,
                            raw,
                            page_idx=page_idx,
                            box_idx=box_idx,
                            box=box,
                            rel_path=rel_path,
                            sha256=sha256,
                            ambiguous_multi_box=ambiguous,
                            ref_ncc=score,
                        )
                    )
                    counts["red_box"] += 1
                    if ambiguous:
                        counts["ambiguous_multi_box"] += 1
                    elif len(boxes) > 1:
                        counts["ref_disambiguated"] += 1
                    seen_serials.add(item.serial)
            else:
                spec = _crop_spec_hash(item.path, page_idx, None)
                fname = f"{item.serial}_{_safe_token(item.source_ref)}_e{item.evidence_no}_p{page_idx}_full_{spec}.webp"
                rel_path = f"{CROPS_DIR}/{fname}"
                sha256 = materialize_crop(page_img, cache / rel_path, None)
                units.append(
                    unit_of(
                        item,
                        raw,
                        page_idx=page_idx,
                        box_idx=None,
                        box=None,
                        rel_path=rel_path,
                        sha256=sha256,
                    )
                )
                counts["fallback_full"] += 1
                seen_serials.add(item.serial)

    documents = [document_of(raw)]
    tables.write(out / "documents.parquet", documents, Document)
    tables.write(out / "units.parquet", units, Unit)
    counts.update(tables.Dataset(out).merge([], out, command=_command(limit, offline)))
    counts["ws2024_serials"] = len(seen_serials)
    counts["code_points"] = len({u.unicode for u in units if u.unicode})
    counts["unencoded"] = sum(1 for u in units if u.classification == Classification.UNENCODED)
    counts["unidentified"] = sum(1 for u in units if u.classification == Classification.UNIDENTIFIED)
    return dict(sorted(counts.items()))


def _command(limit: int | None, offline: bool) -> str:
    parts = ["atlas import irg-ws2024"]
    if offline:
        parts.append("--offline")
    if limit is not None:
        parts.append(f"--limit {limit}")
    return " ".join(parts)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()
