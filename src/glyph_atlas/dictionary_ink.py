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

Flag = Literal["unclear", "touching", "circle", "neighbor", "rule"]
Bounds = tuple[int, int, int, int]


@dataclass(frozen=True)
class Proposal:
    original: Candidate
    box: Box
    flags: frozenset[Flag] = frozenset()


def _threshold(page: Image.Image, pitch: float) -> np.ndarray:
    """Threshold against the local paper tone before suppressing ruling lines."""
    gray = np.asarray(page.convert("L"))
    diameter = min(65, max(5, round(0.45 * pitch) | 1))
    paper = cv2.dilate(gray, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter)))
    return ((paper - gray > 26) & (paper - gray > paper // 5)).astype(np.uint8)


def _suppress_rules(ink: np.ndarray, pitch: float, longest: int) -> None:
    # Dense glosses can outnumber large headwords. Preserve a full-width 一.
    length = max(15, round(1.95 * pitch), round(1.25 * longest)) | 1
    for shape in [(1, length), (length, 1)]:
        ink &= ~cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones(shape, np.uint8))


@dataclass(frozen=True)
class _Circle:
    detached: Bounds | None
    seed: tuple[int, int]


def _circles(mask: np.ndarray, bounds: Bounds) -> list[_Circle]:
    """Identify a possible separator by its white centre. Only isolated rings can be trimmed."""
    left, top, right, bottom = bounds
    width, height = right - left, bottom - top
    size = max(width, height)
    rings = []
    contours, tree = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    for i, contour in enumerate(contours):
        parent = tree[0, i, 3]
        if parent < 0:
            continue
        x, y, w, h = cv2.boundingRect(contour)
        if not (0.14 * size <= w <= 0.32 * size and 0.78 <= h / w <= 1.25):
            continue
        if abs(x + w / 2 - (left + right) / 2) > 0.22 * width or y + h / 2 > top + 0.20 * height:
            continue
        if y + h < top - round(0.17 * size):
            continue
        area = cv2.contourArea(contour)
        # Square holes can also pass a circularity test, particularly with worn corners.
        if area > 0.90 * (w - 1) * (h - 1) or area * 4 * np.pi < 0.70 * cv2.arcLength(contour, True) ** 2:
            continue
        outer = contours[parent]
        a, b, outer_w, outer_h = cv2.boundingRect(outer)
        isolated = max(outer_w - w, outer_h - h) <= 0.10 * size and b + outer_h < top + 0.32 * height
        if isolated and cv2.contourArea(outer) > 0.90 * (outer_w - 1) * (outer_h - 1):
            continue
        detached = (a, b, a + outer_w, b + outer_h) if isolated else None
        seed_x, seed_y = outer[0, 0]
        rings.append(_Circle(detached, (int(seed_y), int(seed_x))))
    return rings


def _margin(mask: np.ndarray, bounds: Bounds, strokes: np.ndarray, size: int) -> Bounds:
    """Allow for faint edges. Stop as soon as any ink would enter the crop."""
    left, top, right, bottom = bounds
    step = max(1, round(0.042 * size))
    x, y = strokes[:, :2].min(axis=0).tolist()
    r, b = (strokes[:, :2] + strokes[:, 2:4]).max(axis=0).tolist()
    left, top = min(left, x), min(top, y)
    right, bottom = max(right, r), max(bottom, b)

    def clear(strip: np.ndarray) -> int:
        return int((strip.sum(axis=1).cumsum() == 0).sum())

    left -= clear(mask[top:bottom, max(0, x - step) : left].T[::-1])
    right += clear(mask[top:bottom, right : r + step].T)
    top -= clear(mask[max(0, y - step) : top, left:right][::-1])
    bottom += clear(mask[bottom : b + step, left:right])
    return left, top, right, bottom


def _propose(mask: np.ndarray, candidate: Candidate, raw: np.ndarray) -> Proposal:
    box = candidate.box
    size = max(box.w, box.h)
    cx = max(1, round(0.075 * box.w))
    cy = max(1, round(0.075 * box.h))
    if box.w <= 2 * cx or box.h <= 2 * cy:
        return Proposal(candidate, box, frozenset({"unclear"}))
    pad = max(4, round(0.31 * size))
    x, y = max(0, box.x - pad), max(0, box.y - pad)
    local = mask[y : box.y + box.h + pad, x : box.x + box.w + pad]
    left, top = box.x - x, box.y - y
    right, bottom = left + box.w, top + box.h
    bounds = left, top, right, bottom
    flags: set[Flag] = set()
    circles = _circles(local, bounds) if candidate.kind == "headword" else []
    if len(circles) > 1:
        # Several round holes may be parts of the character.
        return Proposal(candidate, box, frozenset({"touching"}))
    circle = circles[0] if circles else None
    ring = circle.detached if circle else None
    if circle and not ring:
        flags.add("touching")

    count, labels, stats, _ = cv2.connectedComponentsWithStats(local)
    ring_label = labels[circle.seed] if circle else None
    crop = labels[top:bottom, left:right]
    inside = np.bincount(crop.ravel(), minlength=count)
    central = np.bincount(crop[cy:-cy, cx:-cx].ravel(), minlength=count)
    reach = max(2, round(0.17 * size))
    owned = []
    for i in np.flatnonzero(central[1:]) + 1:
        a, b, w, h, area = stats[i].tolist()
        r, end = a + w, b + h
        if area < max(4, size * size * 0.001) or i == ring_label:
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
        owned.append(i)
    if not owned:
        return Proposal(candidate, box, frozenset(flags | {"unclear"}))

    # A suppressed rule is still visible in the scan. Do not pad a clean crop onto it.
    visible = raw[y : y + local.shape[0], x : x + local.shape[1]]
    strokes = stats[owned]
    proposed_bounds = _margin(visible, bounds, strokes, size)
    if raw is not mask and proposed_bounds != _margin(local, bounds, strokes, size):
        flags.add("rule")
    left, top, right, bottom = proposed_bounds
    if ring and ring[3] > top:
        end = ring[3]
        strip = labels[top:end, left:right]
        isolated = not ((strip != 0) & (strip != ring_label)).any()
        if isolated and end < bottom and not local[end, left:right].any():
            top = end
            flags.add("circle")
        else:
            flags.add("touching")
    if circle and (ring is None or ring[3] > top):
        # Keep evidence from distinct strokes beside the ring, without adding a margin above.
        top = max(top, min(bounds[1], int(stats[owned, cv2.CC_STAT_TOP].min())))
    proposed = Box(x=x + left, y=y + top, w=right - left, h=bottom - top)
    return Proposal(candidate, proposed, frozenset(flags))


def _protect(proposal: Proposal, protected: np.ndarray) -> Proposal:
    """Keep the input boundary if an extension would include another crop's interior ink."""
    prev, box = proposal.original.box, proposal.box
    if prev == box:
        return proposal
    x, y, r, b = box.x, box.y, box.x + box.w, box.y + box.h
    if (
        protected[y:b, x : prev.x].any()
        or protected[y:b, prev.x + prev.w : r].any()
        or protected[y : prev.y, x:r].any()
        or protected[prev.y + prev.h : b, x:r].any()
    ):
        return Proposal(proposal.original, prev, (proposal.flags - {"circle"}) | {"neighbor"})
    return proposal


def _rule_width(strip: np.ndarray, top: int, height: int, max_width: int, min_length: int) -> int:
    """Scan inwards from one edge. All excluded ink must continue past both ends."""
    crop = strip[top : top + height]
    # The edge can start with whitespace. Stop at the first gap after the first ink.
    has_ink = crop.any(axis=0)
    columns = np.flatnonzero(has_ink)
    if not len(columns):
        return 0
    start = int(columns[0])
    gaps = np.flatnonzero(~has_ink[start:])
    if not len(gaps):
        return 0
    end = start + int(gaps[0])
    if end - start > max_width:
        return 0
    _, labels, stats, _ = cv2.connectedComponentsWithStats(strip[:, :end])
    ids = np.unique(labels[top : top + height])
    parts = stats[ids[ids != 0]]
    margin = max(3, round(height * 0.2))
    if (parts[:, cv2.CC_STAT_HEIGHT] < min_length).any():
        return 0
    starts = parts[:, cv2.CC_STAT_TOP]
    ends = starts + parts[:, cv2.CC_STAT_HEIGHT]
    if (starts > top - margin).any() or (ends < top + height + margin).any():
        return 0
    return end


def _rule_trim(raw: np.ndarray, mask: np.ndarray, box: Box, pitch: float, longest: int) -> Box | None:
    """Offer a separate crop only when a clear column separates a rule from the glyph."""
    if min(box.w, box.h) < 14 or box.h < box.w * 0.5:
        return None
    # A stroke in a large 字頭 may span both ends of a neighbouring 內文 crop.
    length = round(1.25 * longest)
    pad = max(round(0.25 * box.h), length - box.h)
    start = max(0, box.y - pad)
    area = raw[start : box.y + box.h + pad, box.x : box.x + box.w]
    depth = round(0.16 * box.w) + 1
    width = max(2, round(0.075 * pitch))
    top = box.y - start
    left = _rule_width(area[:, :depth], top, box.h, width, length)
    right = _rule_width(area[:, -depth:][:, ::-1], top, box.h, width, length)
    if not (left or right):
        return None
    interior = mask[box.y : box.y + box.h, box.x + left : box.x + box.w - right]
    if interior.sum() < max(4, 0.005 * box.w * box.h):
        return None
    return Box(x=box.x + left, y=box.y, w=box.w - left - right, h=box.h)


def propose(
    page: Image.Image, candidates: Sequence[Candidate], *, trim_rules: bool = False
) -> list[Proposal]:
    """Return one proposal per input, in the same order. Only 字頭 and 內文 supply scale and ink."""
    sizes = []
    longest = 0
    for item in candidates:
        box = item.box
        if not (0 <= box.x < box.x + box.w <= page.width and 0 <= box.y < box.y + box.h <= page.height):
            raise ValueError("candidate outside the original scan")
        if item.kind in ("headword", "gloss"):
            longest = max(longest, box.w, box.h)
            sizes.append(box.w * box.h)
    if not sizes:
        return [Proposal(item, item.box) for item in candidates]
    pitch = float(np.median(np.sqrt(sizes)))
    raw = _threshold(page, pitch)
    mask = raw.copy() if trim_rules else raw
    _suppress_rules(mask, pitch, longest)
    protected = np.zeros_like(mask)
    for item in candidates:
        box = item.box
        dx, dy = round(0.06 * box.w), round(0.06 * box.h)
        protected[box.y + dy : box.y + box.h - dy, box.x + dx : box.x + box.w - dx] = 1
    protected &= mask
    results = []
    for item in candidates:
        if item.kind not in ("headword", "gloss"):
            results.append(Proposal(item, item.box))
            continue
        result = _protect(_propose(mask, item, raw), protected)
        if (
            trim_rules
            and "unclear" not in result.flags
            and (trim := _rule_trim(raw, mask, result.box, pitch, longest))
        ):
            result = Proposal(item, trim, result.flags | {"rule"})
        results.append(result)
    return results
