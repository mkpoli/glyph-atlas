"""Suggest dictionary crop boundaries on original scan pixels after layout and role assignment.

Use the OCR extra. Each result retains its input candidate. A change is a proposal for
review, including when a small circle above a headword appears to be a separator.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

import cv2
import numpy as np
from PIL import Image

from .dictionary_leaf import Candidate
from .schema import Box

Flag = Literal["unclear", "touching", "circle"]
Bounds = tuple[int, int, int, int]


@dataclass(frozen=True)
class Proposal:
    original: Candidate
    box: Box
    flags: frozenset[Flag] = frozenset()


def _ink(page: Image.Image, pitch: float) -> np.ndarray:
    """Threshold against the local paper tone and suppress long horizontal and vertical rules."""
    gray = np.asarray(page.convert("L"))
    diameter = max(5, round(0.45 * pitch) | 1)
    paper = cv2.dilate(gray, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter)))
    ink = ((paper - gray > 26) & (paper - gray > paper // 5)).astype(np.uint8)
    length = max(15, round(1.95 * pitch))
    for shape in [(1, length), (length, 1)]:
        ink &= ~cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones(shape, np.uint8))
    return ink


def _circle(mask: np.ndarray, bounds: Bounds, flags: set[Flag]) -> Bounds | None:
    """Look for the enclosed white centre of a small ring aligned with the headword."""
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    size = max(width, height)
    contours, tree = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    for i, contour in enumerate(contours):
        parent = tree[0, i, 3]
        if parent < 0:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        if not (0.14 * size <= w <= 0.32 * size and 0.78 <= h / w <= 1.25):
            continue
        if abs(x + w / 2 - (left + right) / 2) > 0.22 * width or y + h / 2 > top + 0.10 * height:
            continue
        if cv2.contourArea(contour) * 4 * np.pi < 0.70 * cv2.arcLength(contour, True) ** 2:
            continue
        a, b, outer_w, outer_h = cv2.boundingRect(contours[parent])
        if max(outer_w - w, outer_h - h) > 0.10 * size or b + outer_h >= top + height * 0.25:
            flags.add("touching")
            continue
        return a, b, a + outer_w, b + outer_h
    return None


def _margin(mask: np.ndarray, bounds: Bounds, strokes: np.ndarray, size: int) -> Bounds:
    """Allow for faint edges. Stop as soon as more than a speck would enter the crop."""
    left, top, right, bottom = bounds
    step = max(1, round(0.042 * size))
    x, y = strokes[:, :2].min(axis=0).tolist()
    r, b = (strokes[:, :2] + strokes[:, 2:4]).max(axis=0).tolist()
    left, top = min(left, x), min(top, y)
    right, bottom = max(right, r), max(bottom, b)

    def clear(strip: np.ndarray) -> int:
        return int((strip.sum(axis=1).cumsum() <= max(1, 0.035 * size)).sum())

    left -= clear(mask[top:bottom, max(0, x - step) : left].T[::-1])
    right += clear(mask[top:bottom, right : r + step].T)
    top -= clear(mask[max(0, y - step) : top, left:right][::-1])
    bottom += clear(mask[bottom : b + step, left:right])
    return left, top, right, bottom


def _propose(mask: np.ndarray, candidate: Candidate) -> Proposal:
    box = candidate.box
    size = max(box.w, box.h)
    core = max(1, round(0.075 * size))
    if min(box.w, box.h) <= 2 * core:
        return Proposal(candidate, box, frozenset({"unclear"}))
    pad = max(4, round(0.31 * size))
    x, y = max(0, box.x - pad), max(0, box.y - pad)
    local = mask[y : box.y + box.h + pad, x : box.x + box.w + pad]
    left, top = box.x - x, box.y - y
    right, bottom = left + box.w, top + box.h
    bounds = left, top, right, bottom
    flags: set[Flag] = set()
    ring = _circle(local, bounds, flags) if candidate.kind == "headword" else None

    count, labels, stats, _ = cv2.connectedComponentsWithStats(local)
    crop = labels[top:bottom, left:right]
    inside = np.bincount(crop.ravel(), minlength=count)
    central = np.bincount(crop[core:-core, core:-core].ravel(), minlength=count)
    reach = max(2, round(0.17 * size))
    owned = []
    for i in np.flatnonzero(central[1:]) + 1:
        a, b, w, h, area = stats[i].tolist()
        r, end = a + w, b + h
        if area < max(4, size * size * 0.001) or (a, b, r, end) == ring:
            continue
        # A component running into the next character or the context edge has uncertain ownership.
        extent = max(left - a, top - b, r - right, end - bottom)
        if inside[i] < 0.65 * area or central[i] < 0.18 * area or extent > reach:
            if central[i] > 0.04 * area:
                flags.add("touching")
            continue
        if min(a, b) == 0 or r == local.shape[1] or end == local.shape[0]:
            flags.add("touching")
            continue
        if (
            candidate.kind == "headword"
            and b <= top
            and w < 0.4 * box.w
            and h < 0.4 * box.h
            and abs(a + w / 2 - (left + right) / 2) < 0.24 * box.w
        ):
            flags.add("touching")
            continue
        owned.append(i)
    if not owned:
        return Proposal(candidate, box, frozenset(flags | {"unclear"}))

    left, top, right, bottom = _margin(local, bounds, stats[owned], size)
    if ring and ring[3] > top:
        a, _, r, end = ring
        outside = local[top:end, left:right].copy()
        outside[:, max(0, a - left) : max(0, r - left)] = 0
        if not outside.any() and end < bottom and not local[end, left:right].any():
            top = end
            flags.add("circle")
        else:
            flags.add("touching")
    proposed = Box(x=x + left, y=y + top, w=right - left, h=bottom - top)
    return Proposal(candidate, proposed, frozenset(flags))


def propose(page: Image.Image, candidates: Sequence[Candidate]) -> list[Proposal]:
    """Return one proposal per input, in the same order. Only 字頭 and 內文 supply scale and ink."""
    sizes = []
    for item in candidates:
        box = item.box
        if not (0 <= box.x < box.x + box.w <= page.width and 0 <= box.y < box.y + box.h <= page.height):
            raise ValueError("candidate outside the original scan")
        if item.kind in ("headword", "gloss"):
            sizes.append(box.w * box.h)
    if not sizes:
        return [Proposal(item, item.box) for item in candidates]
    mask = _ink(page, float(np.median(np.sqrt(sizes))))
    return [
        _propose(mask, item) if item.kind in ("headword", "gloss") else Proposal(item, item.box)
        for item in candidates
    ]
