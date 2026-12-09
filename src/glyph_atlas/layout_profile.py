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
