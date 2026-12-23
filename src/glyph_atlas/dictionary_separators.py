"""Find small printed separator rings misread as 內文 immediately above a 字頭.

Use after layout assignment on vertical dictionaries with smaller double-column glosses.
Proposals refer to input indices. Keep the original candidates for review.
"""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache

import cv2
import numpy as np
from PIL import Image

from .dictionary_leaf import Candidate
from .schema import Box


@dataclass(frozen=True)
class Separator:
    gloss: int
    headword: int
    box: Box
    correlation: float


@dataclass(frozen=True)
class _Ring:
    x: int
    y: int
    radius: int
    score: float

    def bounds(self, width: int, height: int) -> Box:
        pad = self.radius + max(2, round(self.radius * 0.28))
        x, y = max(0, self.x - pad), max(0, self.y - pad)
        return Box(x=x, y=y, w=min(width, self.x + pad + 1) - x, h=min(height, self.y + pad + 1) - y)


def _contrast(page: Image.Image, pitch: float) -> np.ndarray:
    gray = np.asarray(page.convert("L"))
    diameter = min(65, max(5, round(pitch * 0.53) | 1))
    paper = cv2.dilate(gray, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (diameter, diameter)))
    return ((paper - gray) * np.float32(255) / np.maximum(paper, 110)).astype(np.uint8)


@lru_cache(maxsize=32)
def _stencil(radius: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    span = round(radius * 1.38)
    y, x = np.mgrid[-span : span + 1, -span : span + 1]
    distance = np.hypot(x, y) / radius
    template = np.exp(-0.5 * ((distance - 1) / 0.146) ** 2)
    sectors = np.floor((np.arctan2(y, x) + np.pi) * 12 / np.pi).astype(int) % 24
    return template.astype(np.float32), distance, sectors


def _square(tile: np.ndarray, radius: int, peak: float) -> bool:
    """A small square 口 can also have a clear centre and cover all angular sectors."""
    span = len(tile) // 2
    y, x = np.ogrid[-span : span + 1, -span : span + 1]
    distance = np.maximum(abs(x), abs(y)) / radius
    for size in (0.8, 0.9, 1.0):
        template = np.exp(-0.5 * ((distance - size) / 0.146) ** 2).astype(np.float32)
        if cv2.matchTemplate(tile, template, cv2.TM_CCOEFF_NORMED)[0, 0] >= peak:
            return True
    return False


def _locate(field: np.ndarray, head: Box, pitch: float, *, straddling: bool = False) -> _Ring | None:
    """Search around the headword axis, including rings that straddle two gloss lanes."""
    return _match_ring(field, head.x + head.w / 2, head.y, pitch, straddling=straddling)


def _match_ring(
    field: np.ndarray, center: float, baseline: float, pitch: float, *, straddling: bool = False
) -> _Ring | None:
    left = max(0, round(center - 0.6 * pitch))
    top = max(0, round(baseline - 0.83 * pitch))
    roi = field[top : round(baseline + 0.58 * pitch), left : round(center + 0.6 * pitch)]
    values = np.minimum(roi, 100).astype(np.float32)
    best = None
    for radius in range(max(3, round(0.125 * pitch)), round(0.234 * pitch) + 1):
        template, distance, sectors = _stencil(radius)
        size = len(template)
        if min(roi.shape) < size:
            continue
        score = cv2.matchTemplate(values, template, cv2.TM_CCOEFF_NORMED)
        offset = size // 2
        yy, xx = np.ogrid[: score.shape[0], : score.shape[1]]
        dx = (xx + offset + left - center) / pitch
        dy = yy + offset + top - baseline
        low, high = (0, radius) if straddling else (-0.47 * pitch, 0.16 * pitch)
        score[(abs(dx) > 0.29) | (dy < low) | (dy > high)] = -1
        _, peak, _, (x, y) = cv2.minMaxLoc(score)
        if peak < 0.54 or (best and peak <= best.score):
            continue
        # Require an empty centre and ink in at least three quarters of the angular sectors.
        tile = roi[y : y + size, x : x + size]
        paper = np.percentile(tile, 36)
        ink = (distance >= 0.75) & (distance <= 1.23) & (tile >= max(48, paper + 22))
        if len(np.unique(sectors[ink])) < 18:
            continue
        if (tile[distance < 0.61] >= max(58, paper + 38)).mean() > 0.15:
            continue
        if _square(values[y : y + size, x : x + size], radius, peak):
            continue
        best = _Ring(x + left + offset, y + top + offset, radius, peak)
    return best


def _head_field(page: Image.Image, head: Box, pitch: float) -> tuple[np.ndarray, Box]:
    margin = round(pitch)
    left, top = max(0, head.x - margin), max(0, head.y - margin)
    crop = page.crop(
        (left, top, min(page.width, head.x + head.w + margin), min(page.height, head.y + margin))
    )
    local = Box(x=head.x - left, y=head.y - top, w=head.w, h=head.h)
    return _contrast(crop, pitch), local


def has_headword_separator(page: Image.Image, box: list[int], pitch: float) -> bool:
    """A ring above a wide reading distinguishes it from two adjacent glosses."""
    x, y, r, b = box
    field, local = _head_field(page, Box(x=x, y=y, w=r - x, h=b - y), pitch)
    return _locate(field, local, pitch) is not None


def isolated_separator_above(page: Image.Image, box: list[int], pitch: float) -> Box | None:
    """Return the padded bounds of a detached ring above the next entry."""
    x, y, r, b = box
    field, head = _head_field(page, Box(x=x, y=y, w=r - x, h=b - y), pitch)
    ring = _locate(field, head, pitch)
    if ring is None or ring.score < 0.65 or ring.y >= head.y:
        return None
    # An attached stem or neighboring stroke makes this boundary ambiguous.
    yy, xx = np.ogrid[: field.shape[0], : field.shape[1]]
    distance = np.hypot(xx - ring.x, yy - ring.y) / ring.radius
    if np.any((distance >= 1.35) & (distance <= 1.6) & (field >= 38)):
        return None
    mark = ring.bounds(field.shape[1], field.shape[0])
    return Box(x=mark.x + x - head.x, y=mark.y + y - head.y, w=mark.w, h=mark.h)


def is_separator_cap(page: Image.Image, head: Box, pitch: float, strip: np.ndarray) -> bool:
    """Check the full-width ink mask immediately above a headword for a ring's upper arc."""
    field, local = _head_field(page, head, pitch)
    ring = _locate(field, local, pitch, straddling=True)
    if ring is None:
        return False
    # A separate stroke beside the ring still needs the extension.
    y, x = np.nonzero(strip)
    dx = x + local.x - ring.x
    # A short vertical stem can project above a round component. Require
    # ink on both sides of the centre and keep all of it on the arc.
    wing = max(3, round(ring.radius / 4))
    if not dx.size or dx.min() > -wing or dx.max() < wing:
        return False
    distance = np.hypot(dx, y + local.y - len(strip) - ring.y) / ring.radius
    return bool(np.all((distance >= 0.65) & (distance <= 1.38)))


def _has_numeral(field: np.ndarray, box: Box, ring: _Ring) -> bool:
    """Protect thin strokes above and touching a circle, including cropped ends of 一."""
    radius = ring.radius
    # Include both sides and the preceding row to distinguish a clipped 一 from
    # the bottom of a previous glyph entering the crop.
    left, top = max(0, box.x - 2 * radius), max(0, box.y - radius)
    strip = field[top : ring.y, left : box.x + box.w + 2 * radius]
    dark = strip >= max(35, np.percentile(strip, 50) + 25)
    yy, xx = np.ogrid[top : ring.y, left : left + strip.shape[1]]
    outside = np.hypot(xx - ring.x, yy - ring.y) > 1.35 * radius
    bridge = np.ones((1, max(3, radius // 2 | 1)), np.uint8)
    strokes = (dark & outside).astype(np.uint8)
    # Bridging a break may also connect a genuine 一 to a column rule.
    for mask in (strokes, cv2.morphologyEx(strokes, cv2.MORPH_CLOSE, bridge)):
        _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        for x, y, w, h, area in stats[1:]:
            shared = min(left + x + w, box.x + box.w) - max(left + x, box.x)
            if shared < 0.5 * radius or w < 2 * radius or top + y + h / 2 < box.y:
                continue
            if h <= 0.38 * w and area >= w:
                return True
    # A touching numeral can form a single component with the ring. Allow
    # short breaks and a slight slope along an otherwise continuous stroke.
    band = field[
        max(box.y, ring.y - round(1.5 * radius)) : min(box.y + box.h, ring.y + radius + 1),
        left : box.x + box.w + 2 * radius,
    ]
    dark = (band >= max(38, np.percentile(band, 50) + 32)).astype(np.uint8)
    # Detached specks can otherwise extend the arc into a horizontal stroke.
    _, labels, stats, _ = cv2.connectedComponentsWithStats(dark)
    dark[stats[labels, cv2.CC_STAT_WIDTH] < max(3, radius // 2)] = 0
    joined = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, bridge)
    joined = cv2.dilate(joined, np.ones((3, 1), np.uint8))
    length = max(3 * radius, round(0.33 * box.w))
    centers = cv2.erode(joined, np.ones((1, length), np.uint8), borderValue=0)
    # Ignore runs confined to the adjacent lane.
    pad = (length - radius) // 2
    return bool(centers[:, max(0, box.x - left - pad) : box.x + box.w - left + pad].any())


def _isolated(field: np.ndarray, box: Box, ring: _Ring, *, repeated: bool = False) -> bool:
    x, y = ring.x - box.x, ring.y - box.y
    if not -0.85 * ring.radius <= x <= box.w + 0.85 * ring.radius or not 0.26 <= y / box.h <= 0.84:
        return False
    ink = field[box.y : box.y + box.h, box.x : box.x + box.w]
    yy, xx = np.ogrid[: box.h, : box.w]
    around = np.hypot(xx - x, yy - y) <= 1.35 * ring.radius
    if (around & (ink >= 38)).sum() < 8:
        return False
    focus = (yy >= 0.17 * box.h) & (yy < 0.83 * box.h) & (xx >= 0.12 * box.w) & (xx < 0.88 * box.w)
    other = focus & ~around & (ink >= max(60, np.percentile(ink, 35) + 34))
    if other.mean() > 0.05:
        return False
    _, _, stats, _ = cv2.connectedComponentsWithStats(other.astype(np.uint8))
    if (stats[1:, cv2.CC_STAT_WIDTH] > 0.38 * box.w).any():
        return False
    # Narrow vertical characters can share a box with a ring from the next lane.
    # Ignore a thin ruling only if it continues beyond both ends of the crop.
    faint = focus & ~around & (ink >= max(38, np.percentile(ink, 35) + 30))
    _, _, stats, _ = cv2.connectedComponentsWithStats(faint.astype(np.uint8))
    for u, _, w, h, _ in stats[1:]:
        if h <= 0.38 * box.h or h < 2 * w:
            continue
        col = field[:, max(0, box.x + u - 2) : box.x + u + w + 2]
        top = col[max(0, box.y - ring.radius) : box.y]
        bottom = col[box.y + box.h : box.y + box.h + ring.radius]
        if any(len(a) == 0 or (a.max(axis=1) >= 38).mean() < 0.75 for a in (top, bottom)):
            # A broken rule at the very edge can resume just beyond the gap.
            if not repeated or (u > 0.2 * box.w and u + w < 0.8 * box.w):
                return False
            top = col[max(0, box.y - 2 * ring.radius) : box.y]
            bottom = col[box.y + box.h : box.y + box.h + 2 * ring.radius]
            if any(len(a) < 2 * ring.radius or (a.max(axis=1) >= 38).mean() < 0.6 for a in (top, bottom)):
                return False
    return not _has_numeral(field, box, ring)


def _ring_cell(field: np.ndarray, box: Box, ring: _Ring, pitch: float) -> bool:
    """Check each detector crop separately, including neighbors clipped by its edges."""
    x, y = ring.x - box.x, ring.y - box.y
    if not 0.32 * box.h <= y <= 0.68 * box.h or not -0.15 * box.w <= x <= 1.15 * box.w:
        return False
    if _isolated(field, box, ring, repeated=True):
        return True
    # A partly visible ring needs the full numeral and adjacent-lane checks.
    if ring.score < 0.6 or not 0.18 * box.w < x < 0.82 * box.w:
        return False
    pad = round(0.4 * box.w)
    left = max(0, box.x - pad)
    rows = field[box.y : box.y + box.h, left : box.x + box.w + pad]
    ink = rows[:, box.x - left : box.x - left + box.w]
    yy, xx = np.ogrid[: box.h, : box.w]
    distance = np.hypot(xx - x, yy - y)
    # A top frame rule continues well past both sides of the gloss.
    rule = (rows >= 38).sum(axis=1) > 0.78 * (box.w + 2 * pad)
    rule = cv2.dilate(rule[:, None].astype(np.uint8), np.ones((5, 1), np.uint8))
    strokes = (ink >= 38) & (rule == 0)
    outside = distance > 1.35 * ring.radius
    # A pale streak can cross the lower arc (紹興本0038). Follow it through
    # the ring before testing the slope and contrast of the two exposed ends.
    if strokes[:, 0].any() and strokes[:, -1].any():
        _, labels, stats, _ = cv2.connectedComponentsWithStats(strokes.astype(np.uint8))
        for k, (_, _, w, h, _) in enumerate(stats[1:], 1):
            if w != box.w or h <= 0.3 * box.h:
                continue
            v, u = np.nonzero((labels == k) & outside)
            arc = ink[np.abs(distance - ring.radius) <= 0.25 * ring.radius]
            if (
                u.size
                and np.ptp(u) == box.w - 1
                and np.ptp(v) > 0.3 * box.h
                and abs(np.corrcoef(u, v)[0, 1]) > 0.8
                and np.median(v) > y
                and np.percentile(ink[v, u], 90) < 0.7 * np.percentile(arc, 90)
            ):
                strokes[v, u] = False
    bridge = np.ones((1, 3), np.uint8)
    strokes = cv2.morphologyEx(strokes.astype(np.uint8), cv2.MORPH_CLOSE, bridge)
    _, _, stats, _ = cv2.connectedComponentsWithStats((outside & strokes).astype(np.uint8))
    for start, top, w, h, area in stats[1:]:
        if max(w, h) < 0.26 * pitch or area < 3:
            continue
        # The headword's first stroke may enter the very bottom of the box.
        if top + h == box.h and top >= 0.75 * box.h and w < 0.55 * box.w:
            base = box.y + box.h
            below = field[base : base + ring.radius, box.x + start : box.x + start + w]
            if len(below) and (below.max(axis=1) >= 38).mean() >= 0.5:
                continue
        if w >= 2 * ring.radius and h <= 0.38 * w:
            return False
        if top == 0 and h <= 0.28 * box.h and w < 0.45 * box.w:
            continue
        return False
    # Removing the ring can split a touching 一 into two short fragments.
    # Check the intact band as well before accepting a noisy cell.
    band = cv2.dilate(strokes, np.ones((3, 1), np.uint8))
    runs = cv2.erode(band, np.ones((1, 3 * ring.radius), np.uint8), borderValue=0)
    return not runs.any()


def _frame_ring(field: np.ndarray, box: Box, pitch: float) -> _Ring | None:
    """A column can start or end with a ring against the horizontal frame."""
    x, y = box.x + box.w / 2, box.y + box.h / 2
    pad = round(pitch)
    left, top = round(x) - pad, round(y) - pad
    if left < 0 or top < 0:
        return None
    patch = field[top : top + 2 * pad, left : left + 2 * pad]
    if patch.shape != (2 * pad, 2 * pad):
        return None
    density = (patch >= 38).mean(axis=1)
    for rows in (density, density[::-1]):
        edge = rows[: round(0.65 * pad)]
        if edge.max() < 0.56 or rows[: max(1, edge.argmax() - round(0.1 * pad))].mean() > 0.10:
            continue
        ring = _match_ring(field, x, y, pitch)
        if ring and ring.score >= 0.6 and abs(ring.x - x) < 0.2 * pitch:
            return ring
        break
    return None


def standalone_glosses(
    page: Image.Image, heads: Sequence[Box], glosses: Sequence[Box], pitch: float
) -> list[int]:
    """Find residual ring-only crops after layout, including several cuts of one mark."""
    if not heads or not glosses or pitch < 20:
        return []
    rings = []
    axes = []
    for head in heads:
        if not 1.4 * pitch <= head.w <= 2.6 * pitch:
            continue
        axes.append(head.x + head.w / 2)
        field, local = _head_field(page, head, pitch)
        ring = _locate(field, local, pitch)
        if ring and ring.radius >= 5:
            absolute = _Ring(ring.x + head.x - local.x, ring.y + head.y - local.y, ring.radius, ring.score)
            rings.append((absolute, head.y))

    # The page must show the same convention at distinct locations. Small
    # rings need stronger support because a few pixels can round off a 口.
    good = [r for r, _ in rings if r.score >= 0.6]
    if not good or not any(np.hypot(r.x - good[0].x, r.y - good[0].y) > pitch for r in good):
        return []
    typical = float(np.median([r.radius for r in good]))
    axes.sort()
    bins = {}
    for ring, head_top in rings:
        if abs(ring.radius - typical) <= 0.3 * typical and (ring.radius > 5 or ring.score >= 0.6):
            bins.setdefault((ring.x // pitch, ring.y // pitch), []).append((ring, head_top))

    result = []
    for i, box in enumerate(glosses):
        if not (0.7 * pitch <= box.w <= 1.5 * pitch and 0.55 * pitch <= box.h <= 1.2 * pitch):
            continue
        x, y = box.x + box.w / 2, box.y + box.h / 2
        col, row = int(x // pitch), int(y // pitch)
        nearby = [
            (r, head_top)
            for u in range(col - 1, col + 2)
            for v in range(row - 1, row + 2)
            for r, head_top in bins.get((u, v), ())
            if abs(x - r.x) < pitch and abs(y - r.y) < 0.2 * box.h
        ]
        # A small 〇 can occupy its own full cell above an entry. A stroke
        # of the following headword must not be mistaken for the frame.
        if box.h >= 0.9 * pitch and any(
            abs(x - r.x) < 0.2 * pitch and head_top - r.y > 1.5 * r.radius for r, head_top in nearby
        ):
            continue
        axis = bisect_left(axes, x - 0.25 * pitch)
        centered = axis < len(axes) and axes[axis] <= x + 0.25 * pitch
        if not nearby and not centered:
            continue
        pad = round(pitch)
        l, t = max(0, box.x - pad), max(0, box.y - pad)
        crop = page.crop((l, t, min(page.width, box.x + box.w + pad), min(page.height, box.y + box.h + pad)))
        field = _contrast(crop, pitch)
        local = Box(x=box.x - l, y=box.y - t, w=box.w, h=box.h)
        candidates = [_Ring(r.x - l, r.y - t, r.radius, r.score) for r, _ in nearby]
        if not candidates and centered:
            ring = _frame_ring(field, local, pitch)
            if ring and ring.radius >= 5 and abs(ring.radius - typical) <= 0.3 * typical:
                candidates.append(ring)
        if any(_ring_cell(field, local, r, pitch) for r in candidates):
            result.append(i)
    return result


def separates_heading(page: Image.Image, last: list[int], head: list[int], pitch: float) -> bool:
    """Require a separator below the final title character, protecting 一 beside the ring."""
    x, y, r, b = head
    l, t, u, v = last
    margin = round(pitch)
    left, top = max(0, min(l, x) - margin), max(0, t - margin)
    patch = page.crop((left, top, min(page.width, max(r, u) + margin), min(page.height, b + margin)))
    field = _contrast(patch, pitch)
    ring = _locate(field, Box(x=x - left, y=y - top, w=r - x, h=b - y), pitch)
    if ring is None or ring.score < 0.65:
        return False
    # Disregard the upper frame where it continues beyond both sides.
    width = round(pitch * 0.25)
    band = field[t - top : ring.y, max(0, l - left - width) : u - left + width]
    rule = (band >= 48).mean(axis=1) > 0.8
    if ring.y + top > (t + v) / 2 + 0.35 * pitch:
        # An off-centre separator can occupy the foot of an empty box.
        dx, dy = (u - l) // 8, (v - t) // 8
        end = min(v - top - dy, ring.y - round(1.35 * ring.radius))
        core = field[t - top + dy : end, l - left + dx : u - left - dx]
        return bool(core.size and ((core >= 48) & ~rule[dy : dy + len(core), None]).mean() > 0.025)
    # A circle can share a box with 一. Require a separate horizontal stroke.
    box = Box(x=l - left, y=t - top, w=u - l, h=v - t)
    return ring.y > box.y and not rule.any() and _has_numeral(field, box, ring)


def propose(
    page: Image.Image, candidates: Sequence[Candidate], *, known_marks: Sequence[Box] = ()
) -> list[Separator]:
    """Propose one review per isolated ring. Abstain on ambiguous overlaps and unsupported scales."""
    heads = {}
    glosses = {}
    for i, item in enumerate(candidates):
        box = item.box
        if not (0 <= box.x < box.x + box.w <= page.width and 0 <= box.y < box.y + box.h <= page.height):
            raise ValueError("candidate outside page or empty")
        if item.kind == "headword":
            heads[i] = box
        elif item.kind == "gloss":
            glosses[i] = box
    if not heads or not glosses:
        return []
    width = float(np.median([b.w for b in heads.values()]))
    if not 34 < width < 230:
        return []
    # The nominal pitch of a gloss is just over half the width of a large character.
    pitch = 0.535 * width
    field = _contrast(page, pitch)
    bins = {}
    cell = round(2 * pitch)
    for i, b in glosses.items():
        if max(b.w, b.h) <= 2 * pitch:
            # A matching centre must lie within one grid cell in each direction.
            key = (b.x + b.w // 2) // cell, (b.y + b.h // 2) // cell
            bins.setdefault(key, []).append(i)
    results = []
    for j, head in heads.items():
        if not 0.62 * width < head.w < 1.45 * width:
            continue
        ring = _locate(field, head, pitch)
        if ring is None:
            continue
        if any(b.x <= ring.x < b.x + b.w and b.y <= ring.y < b.y + b.h for b in known_marks):
            continue
        col, row = ring.x // cell, ring.y // cell
        hits = [
            i
            for x in range(col - 1, col + 2)
            for y in range(row - 1, row + 2)
            for i in bins.get((x, y), ())
            if _isolated(field, glosses[i], ring)
        ]
        if len(hits) == 1:
            results.append(Separator(hits[0], j, ring.bounds(*page.size), ring.score))
    # Two headword detections can point to the same gloss.
    counts = Counter(q.gloss for q in results)
    return [q for q in results if counts[q.gloss] == 1]
