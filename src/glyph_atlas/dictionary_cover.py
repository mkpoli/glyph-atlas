"""Identify photographed dictionary covers for review before tracing character strokes.

Look for a single upright volume beside a measuring scale. Require a pale shelf
label low on the cover and a vertical column of similarly sized title characters.
"""

from __future__ import annotations

from collections.abc import Sequence
from itertools import pairwise
from typing import Literal

import cv2
import numpy as np
from PIL import Image

from .schema import Box

Region = Literal["title", "ruler", "label"]


def _patches(mask: np.ndarray) -> list[Box]:
    # Bridge isolated pen strokes and small gaps between graduation marks.
    closed = cv2.morphologyEx(mask.astype(np.uint8), cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
    _, _, stats, _ = cv2.connectedComponentsWithStats(closed)
    return [
        Box(x=int(x), y=int(y), w=int(w), h=int(h))
        for x, y, w, h, area in stats[1:]
        if w >= 6 and h >= 12 and area >= 0.6 * w * h
    ]


def _inside(box: Box, region: Box, pad: int = 0) -> bool:
    return (
        region.x - pad <= box.x
        and region.y - pad <= box.y
        and box.x + box.w <= region.x + region.w + pad
        and box.y + box.h <= region.y + region.h + pad
    )


def cover_regions(page: Image.Image, boxes: Sequence[Box]) -> list[Region] | None:
    """Return regions in input order or None when any cut is ambiguous."""
    if len(boxes) < 3 or page.width <= page.height or page.height < 200:
        return None

    height = 400
    scale = height / page.height
    width = round(scale * page.width)
    if width > 2.5 * height:
        return None
    rgb = np.asarray(page.resize((width, height)).convert("RGB"))
    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    chroma = np.ptp(rgb, axis=2)
    books = [
        b
        for b in _patches((gray > 86) & (chroma > 24))
        if b.h >= 0.7 * height and 0.45 < b.w / b.h < 0.9 and b.x < width / 2 < b.x + b.w
    ]
    if len(books) != 1:
        return None
    book = books[0]
    neutral = _patches((gray > 105) & (chroma < 28))
    rulers = [
        b
        for b in neutral
        if b.h >= 0.7 * height and b.w < 0.1 * b.h and (b.x + b.w < book.x or b.x > book.x + book.w)
    ]
    labels = [
        b
        for b in neutral
        if _inside(b, book)
        and b.y > book.y + 0.65 * book.h
        and 0.06 < b.h / book.h < 0.22
        and 0.06 < b.w / book.w < 0.28
    ]
    if len(rulers) != 1 or len(labels) != 1:
        return None

    regions: list[Region] = []
    titles = []
    for original in boxes:
        x = round(original.x * scale)
        y = round(original.y * scale)
        b = Box(
            x=x,
            y=y,
            w=round((original.x + original.w) * scale) - x,
            h=round((original.y + original.h) * scale) - y,
        )
        if min(b.w, b.h) <= 0:
            return None
        if _inside(b, rulers[0], pad=3):
            regions.append("ruler")
        elif _inside(b, labels[0], pad=2):
            regions.append("label")
        elif _inside(b, book) and b.y + b.h <= labels[0].y:
            titles.append(b)
            regions.append("title")
        else:
            return None

    # Dense pages, widely spaced annotations and split titles need separate review.
    if not 3 <= len(titles) <= 12:
        return None
    titles.sort(key=lambda b: b.y)
    if any(not (0.05 * book.w <= b.w <= 0.22 * book.w and 0.5 < b.h / b.w < 2) for b in titles):
        return None
    if max(b.w for b in titles) > 1.65 * min(b.w for b in titles):
        return None
    if max(b.x for b in titles) >= min(b.x + b.w for b in titles):
        return None
    median_height = float(np.median([b.h for b in titles]))
    if any(not 0 <= b.y - (a.y + a.h) < median_height for a, b in pairwise(titles)):
        return None
    return regions
