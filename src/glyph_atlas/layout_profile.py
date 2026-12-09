"""Source layout profiles and book-level consensus geometry for `glyph-cutter`.

Routes each corpus/book prefix to its appropriate layout profile (`auto`, `framed`, `plates`,
`full-frame`) and provides book-level median `page_box` consensus so single-page lighting or
asymmetric-spread outliers snap back to the book's shared camera geometry.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from statistics import median
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from glyph_cutter.schema import PageLayout

FRAMED_PREFIXES = (
    "longkan-",
    "guangyun-",
    "jiyun-",
    "leipian-",
    "yupian-",
    "wuyin-jiyun-",
    "yunhui-",
    "hdic-",
    "codh-tensho",
    "ganlu-",
    "wujing-",
    "jiujing-",
    "peixi-",
    "hanjian-",
    "kangxi-",
    "pianhai-",
    "zihui-",
    "zihuibu-",
    "zhengzitong-",
)

PLATES_PREFIXES = ("ecang-heishuicheng",)


def prefix_of(source_or_key: str) -> str:
    """Extract the leading corpus prefix from a book/page/document key."""
    key = source_or_key.strip()
    return key.split(":", 1)[0] if ":" in key else key


def profile_for(source_or_key: str) -> str:
    """Choose the layout profile (`plates`, `framed`, `full-frame`, or `auto`) for a source key."""
    prefix = prefix_of(source_or_key)
    if any(prefix == p or prefix.startswith(p) for p in PLATES_PREFIXES):
        return "plates"
    if any(prefix == p or prefix.startswith(p) for p in FRAMED_PREFIXES):
        return "framed"
    return "auto"


def cutter_profile(profile: str) -> str:
    """Map a `glyph-atlas` source profile to the `glyph_cutter.layout.analyze` profile argument."""
    if profile in ("plates", "full-frame"):
        return profile
    return "auto"


def find_paper_sheet_box(image) -> tuple[int, int, int, int] | None:
    """Locate the physical book paper sheet (`紙面`) inside a photography-table scan.

    Separates the main paper sheet from neutral-gray or dark photography tables, detached metric
    rulers (`尺子`), library call-number strips, cutting mats, and color charts. Returns
    `(x1, y1, x2, y2)` in `image` pixel coordinates, or `None` when the scan fills the frame
    without a photography-table surround.
    """
    try:
        import numpy as np
        from PIL import Image
        from scipy import ndimage
    except ImportError:
        return None

    if not isinstance(image, Image.Image):
        return None
    rgb = image if image.mode == "RGB" else image.convert("RGB")
    iw, ih = rgb.size
    if iw < 64 or ih < 64:
        return None

    sc = min(1.0, 512.0 / max(iw, ih))
    sw, sh = max(32, round(iw * sc)), max(32, round(ih * sc))
    arr = np.asarray(rgb.resize((sw, sh), Image.Resampling.BILINEAR), dtype=np.float32)

    # 1. Strip pure black letterbox sidebars (e.g. NDL wide-aspect frames) before sampling table color.
    lum = arr.mean(axis=2)
    col_ok = (lum > 18.0).mean(axis=0) > 0.25
    row_ok = (lum > 18.0).mean(axis=1) > 0.25
    if not col_ok.any() or not row_ok.any():
        return None
    cx1, cx2 = int(np.argmax(col_ok)), int(sw - np.argmax(col_ok[::-1]))
    ry1, ry2 = int(np.argmax(row_ok)), int(sh - np.argmax(row_ok[::-1]))
    sub = arr[ry1:ry2, cx1:cx2]
    sub_h, sub_w = sub.shape[:2]
    if sub_w < 32 or sub_h < 32:
        return None

    # 2. Sample outer border strips to estimate the photography table color.
    bw, bh = max(2, sub_w // 40), max(2, sub_h // 40)
    border_px = np.concatenate(
        [
            sub[:bh, :, :].reshape(-1, 3),
            sub[-bh:, :, :].reshape(-1, 3),
            sub[:, :bw, :].reshape(-1, 3),
            sub[:, -bw:, :].reshape(-1, 3),
        ],
        axis=0,
    )
    lum_b = border_px.mean(axis=1)
    lo_p, hi_p = np.percentile(lum_b, [15, 75])
    mid_b = border_px[(lum_b >= lo_p) & (lum_b <= hi_p)]
    if len(mid_b) == 0:
        return None
    bg_rgb = np.median(mid_b, axis=0)
    bg_lum = float(bg_rgb.mean())
    # Bright paper-colored border (> 205) means no table surround.
    if bg_lum > 205.0:
        return None
    dist_b = np.linalg.norm(border_px - bg_rgb, axis=1)
    if float((dist_b < 38.0).mean()) < 0.35:
        return None

    # 3. Separate table pixels from foreground (book paper / cover).
    bg_chroma = float(bg_rgb.max() - bg_rgb.min())
    dist = np.linalg.norm(sub - bg_rgb, axis=2)
    pix_chroma = sub.max(axis=2) - sub.min(axis=2)
    if bg_chroma < 14.0 and bg_lum > 70.0:
        # Neutral gray table: require a color scan so grayscale paper is never confused with a gray table.
        if float(np.percentile(pix_chroma, 90)) < 12.0:
            return None
        is_fg = ~((dist < 42.0) & (pix_chroma < 14.0))
    else:
        is_fg = dist > 28.0
        # On dark/black tables, 3x3 closing seals thin black-ink strokes inside the paper before opening.
        is_fg = ndimage.binary_closing(is_fg, structure=np.ones((3, 3)))

    # Morphological opening breaks cutting-mat grid lines and thin shadow bridges to detached rulers/labels.
    is_fg = ndimage.binary_opening(is_fg, structure=np.ones((5, 5)))
    labeled, ncomp = ndimage.label(is_fg)
    if ncomp == 0:
        return None

    slices = ndimage.find_objects(labeled)
    best_cid = 0
    best_bbox: tuple[int, int, int, int] | None = None
    best_area = 0
    total_px = sub_w * sub_h
    for cid, sl in enumerate(slices, 1):
        if sl is None:
            continue
        ys, xs = sl
        cw, ch = xs.stop - xs.start, ys.stop - ys.start
        if cw < 0.14 * sub_w or ch < 0.14 * sub_h:
            continue
        area = int((labeled[sl] == cid).sum())
        if area < 0.08 * total_px:
            continue
        if area > best_area:
            best_area = area
            best_cid = cid
            best_bbox = (xs.start, ys.start, xs.stop, ys.stop)

    if best_bbox is None:
        return None

    # 4. Fill ink holes inside the winning sheet, then trim shadow-bridged edge strips
    # where foreground coverage drops below 35% inside the outer 15% of the component.
    x1, y1, x2, y2 = best_bbox
    comp = ndimage.binary_fill_holes(labeled[y1:y2, x1:x2] == best_cid)
    ch, cw = comp.shape
    row_fill = comp.mean(axis=1)
    col_fill = comp.mean(axis=0)
    margin_y = max(2, int(0.15 * ch))
    margin_x = max(2, int(0.15 * cw))
    top_gaps = np.where(row_fill[:margin_y] < 0.35)[0]
    if len(top_gaps):
        y1 += int(top_gaps[-1]) + 1
    bot_gaps = np.where(row_fill[ch - margin_y :] < 0.35)[0]
    if len(bot_gaps):
        y2 -= margin_y - int(bot_gaps[0])
    left_gaps = np.where(col_fill[:margin_x] < 0.35)[0]
    if len(left_gaps):
        x1 += int(left_gaps[-1]) + 1
    right_gaps = np.where(col_fill[cw - margin_x :] < 0.35)[0]
    if len(right_gaps):
        x2 -= margin_x - int(right_gaps[0])
    if x2 <= x1 + 16 or y2 <= y1 + 16:
        x1, y1, x2, y2 = best_bbox

    return (
        max(0, round((x1 + cx1) / sc)),
        max(0, round((y1 + ry1) / sc)),
        min(iw, round((x2 + cx1) / sc)),
        min(ih, round((y2 + ry1) / sc)),
    )


def _clip_layout_to_paper_sheet(page_layout: PageLayout, paper_box: tuple[int, int, int, int]) -> PageLayout:
    """Intersect `page_layout.page_box` (and `inner_areas`) with the physical paper sheet box."""
    from glyph_cutter.schema import Box

    px1, py1, px2, py2 = paper_box
    pb = page_layout.page_box
    ix1, iy1 = max(pb.x, float(px1)), max(pb.y, float(py1))
    ix2, iy2 = min(pb.x2, float(px2)), min(pb.y2, float(py2))
    w, h = page_layout.page_size
    if ix2 <= ix1 or iy2 <= iy1 or (ix2 - ix1) * (iy2 - iy1) < 0.08 * max(1, w * h):
        return page_layout
    clipped_pb = Box(ix1, iy1, ix2 - ix1, iy2 - iy1)
    clipped_inners = []
    for ia in page_layout.inner_areas:
        ax1, ay1 = max(ia.x, ix1), max(ia.y, iy1)
        ax2, ay2 = min(ia.x2, ix2), min(ia.y2, iy2)
        if ax2 > ax1 and ay2 > ay1:
            clipped_inners.append(Box(ax1, ay1, ax2 - ax1, ay2 - ay1))
    return replace(
        page_layout,
        page_box=clipped_pb,
        inner_areas=tuple(clipped_inners) if clipped_inners else page_layout.inner_areas,
    )


def analyze_for_source(image, source_or_key: str) -> tuple[PageLayout, str]:
    """Run `glyph_cutter.layout.analyze` using the profile configured for `source_or_key`."""
    from glyph_cutter import layout

    profile = profile_for(source_or_key)
    cp = cutter_profile(profile)
    try:
        page_layout = layout.analyze(image, profile=cp)
    except TypeError:
        # Fallback for older glyph-cutter builds without the `profile` keyword argument.
        page_layout = layout.analyze(image)
    if profile != "full-frame":
        paper_box = find_paper_sheet_box(image)
        if paper_box is not None:
            page_layout = _clip_layout_to_paper_sheet(page_layout, paper_box)
    return page_layout, profile


def classify_zone(page_layout: PageLayout, box, *, min_overlap: float = 0.5) -> str:
    """Classify `box` into a typed layout zone (`inner`, `head`, `foot`, `margin`, `gutter`, `border`, `outside`)."""
    classify = getattr(page_layout, "classify_box", None)
    if callable(classify):
        return classify(box, min_overlap=min_overlap)
    area = box.area
    if area <= 0 or box.intersection(page_layout.page_box) / area < min_overlap:
        return "outside"
    return "inner" if page_layout.contains_box(box, min_overlap=min_overlap) else "margin"


def consensus_page_boxes(
    layouts: Mapping[str, PageLayout],
    *,
    min_pages: int = 5,
    max_inward_trim: float = 0.08,
) -> dict[str, PageLayout]:
    """Snap outlier pages whose `page_box` trims further inward than the book's median geometry.

    Camera framing is nearly constant across pages of a digitized volume. When a single page trims
    more than `max_inward_trim` (fraction of width/height) further inward than the book's median
    `page_box`, replace that trimmed edge with the book median so asymmetric spreads or low-contrast
    margins do not clip real text.
    """
    from glyph_cutter.schema import Box

    out = dict(layouts)
    if len(layouts) < min_pages:
        return out

    norm_edges: list[tuple[float, float, float, float]] = []
    for lay in layouts.values():
        w, h = lay.page_size
        if w <= 0 or h <= 0:
            continue
        pb = lay.page_box
        norm_edges.append((pb.x / w, pb.y / h, pb.x2 / w, pb.y2 / h))
    if len(norm_edges) < min_pages:
        return out

    med_x1 = median(e[0] for e in norm_edges)
    med_y1 = median(e[1] for e in norm_edges)
    med_x2 = median(e[2] for e in norm_edges)
    med_y2 = median(e[3] for e in norm_edges)

    for key, lay in layouts.items():
        w, h = lay.page_size
        if w <= 0 or h <= 0:
            continue
        pb = lay.page_box
        nx1, ny1, nx2, ny2 = pb.x / w, pb.y / h, pb.x2 / w, pb.y2 / h
        new_x1 = med_x1 if nx1 - med_x1 > max_inward_trim else nx1
        new_y1 = med_y1 if ny1 - med_y1 > max_inward_trim else ny1
        new_x2 = med_x2 if med_x2 - nx2 > max_inward_trim else nx2
        new_y2 = med_y2 if med_y2 - ny2 > max_inward_trim else ny2
        if (new_x1, new_y1, new_x2, new_y2) != (nx1, ny1, nx2, ny2) and new_x2 > new_x1 and new_y2 > new_y1:
            snapped = Box(
                new_x1 * w,
                new_y1 * h,
                (new_x2 - new_x1) * w,
                (new_y2 - new_y1) * h,
            )
            out[key] = replace(lay, page_box=snapped)
    return out


def _in_gutter(bx1: float, by1: float, bx2: float, by2: float, page_layout: PageLayout) -> bool:
    gb = page_layout.gutter_box
    if gb is None:
        return False
    b_area = (bx2 - bx1) * (by2 - by1)
    if b_area <= 0:
        return False
    inter = max(0.0, min(bx2, gb.x2) - max(bx1, gb.x)) * max(0.0, min(by2, gb.y2) - max(by1, gb.y))
    return inter / b_area >= 0.5


def filter_on_page(boxes, page_layout: PageLayout, *, enlarge: int = 1, min_keep: int = 1):
    """Drop detections outside `page_layout.page_box` or inside `page_layout.gutter_box`."""
    pb = page_layout.page_box
    kept = []
    for item in boxes:
        b = getattr(item, "box", item)
        if b.w <= 0 or b.h <= 0:
            continue
        bx1, by1, bx2, by2 = b.x / enlarge, b.y / enlarge, (b.x + b.w) / enlarge, (b.y + b.h) / enlarge
        b_area = (bx2 - bx1) * (by2 - by1)
        if b_area <= 0:
            continue
        if _in_gutter(bx1, by1, bx2, by2, page_layout):
            continue
        overlap = (
            max(0.0, min(bx2, pb.x2) - max(bx1, pb.x))
            * max(0.0, min(by2, pb.y2) - max(by1, pb.y))
            / b_area
        )
        if overlap >= 0.5:
            kept.append(item)
    return kept if len(kept) >= min_keep else boxes


def filter_page_detections(image, boxes, source_or_key: str = "", *, framed: bool = False, min_keep: int = 1):
    """Analyze `image` with `glyph-cutter` and drop off-page (and optionally outside-border) detections."""
    if not boxes:
        return boxes
    try:
        page_layout, _ = analyze_for_source(image, source_or_key)
    except ImportError:
        return boxes
    kept = filter_on_page(boxes, page_layout, min_keep=min_keep)
    return filter_boxes_by_layout(kept, page_layout) if framed else kept


def filter_boxes_by_layout(boxes, page_layout: PageLayout, *, enlarge: int = 1, min_keep: int = 10):
    """Keep detections inside kyokaku inner areas and outside the physical gutter, falling back if too few remain."""
    has_inner = bool(page_layout.has_border and page_layout.inner_areas)
    if not has_inner and page_layout.gutter_box is None:
        return boxes
    kept = []
    for b in boxes:
        if b.w <= 0 or b.h <= 0:
            continue
        bx1, by1, bx2, by2 = b.x / enlarge, b.y / enlarge, (b.x + b.w) / enlarge, (b.y + b.h) / enlarge
        b_area = (bx2 - bx1) * (by2 - by1)
        if b_area <= 0:
            continue
        if _in_gutter(bx1, by1, bx2, by2, page_layout):
            continue
        if has_inner:
            best = max(
                max(0.0, min(bx2, inner.x2) - max(bx1, inner.x))
                * max(0.0, min(by2, inner.y2) - max(by1, inner.y))
                / b_area
                for inner in page_layout.inner_areas
            )
            if best < 0.5:
                continue
        kept.append(b)
    return kept if len(kept) >= min_keep else boxes


def gutter_split_x(page_layout: PageLayout, width: int, *, enlarge: int = 1) -> float | None:
    """Detected physical fold x-coordinate in enlarged pixels, or None if not a spread / out of range."""
    if not page_layout.is_spread or page_layout.gutter_box is None:
        return None
    gx = page_layout.gutter_box.centre[0] * enlarge
    return gx if 0.25 * width <= gx <= 0.75 * width else None
