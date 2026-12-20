"""Run a one-class character detector on a framed dictionary leaf.

The first and last tiles end at the edges of the padded leaf. Spreading the overlap across
the intervening tiles lets the detector see the character on both sides of a seam. A cut near
an internal tile boundary is retained for review, separately from the complete candidates.
All returned coordinates refer to the original scan.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

import numpy as np
from PIL import Image

from . import detect
from .schema import Box

# A detector can leave a few pixels between a partial glyph and the edge of its tile.
SEAM = 10
# 字頭 and the two lanes of smaller text are provisional until the page layout is checked.
HEAD_RATIO = 1.5
NESTED = 0.7


@dataclass(frozen=True)
class Candidate:
    box: Box
    score: float
    origin: tuple[int, int]  # Tile origin on the resized leaf.
    kind: Literal["headword", "gloss", "seam", "weak", "overlap", "nested"]


def origins(length: int, tile: int, overlap: int) -> list[int]:
    """Space the minimum number of tiles evenly, preserving at least the requested overlap."""
    if length <= 0 or not 0 <= overlap < tile:
        raise ValueError("expected positive length and 0 <= overlap < tile")
    span = max(0, length - tile)
    intervals = math.ceil(span / (tile - overlap))
    return np.linspace(0, span, intervals + 1).round().astype(int).tolist()


def _confirm_seams(
    boxes: np.ndarray, starts: np.ndarray, seam: np.ndarray, tile: int, width: int, height: int, margin: int
) -> None:
    """A seam candidate needs a view clear of each internal edge, even at four-tile corners."""
    ids = np.flatnonzero(seam)
    if not len(ids):
        return
    local = boxes[ids] - np.tile(starts[ids], (1, 2))
    near = np.column_stack(
        (
            (starts[ids] > 0) & (local[:, :2] <= margin),
            (starts[ids] + tile < [width, height]) & (local[:, 2:] >= tile - margin),
        )
    )
    for i, candidate in enumerate(boxes[ids]):
        same = detect.iou(candidate, boxes[ids]) >= 0.9
        if not near[same].all(axis=0).any():
            seam[ids[i]] = False


def _pairs(boxes: np.ndarray, scores: np.ndarray) -> np.ndarray:
    """Find a wide box spanning two independently detected, adjacent gloss characters."""
    w, h = (boxes[:, 2:] - boxes[:, :2]).T
    merged = np.zeros(len(boxes), dtype=bool)
    for i in np.flatnonzero(w >= 1.65 * h):
        # Both lanes must have a near-equal score, fill the height, and cover opposite halves.
        l, t, r, b = boxes[i]
        mid = (l + r) / 2
        likely = (scores >= 0.9 * scores[i]) & (w >= 0.35 * w[i]) & (w <= 0.6 * w[i])
        likely &= (np.abs(boxes[:, 1] - t) <= 0.15 * h[i]) & (np.abs(boxes[:, 3] - b) <= 0.15 * h[i])
        x1, x2 = boxes[likely, 0], boxes[likely, 2]
        left = (np.abs(x1 - l) <= 0.1 * w[i]) & (np.abs(x2 - mid) <= 0.06 * w[i])
        right = (np.abs(x1 - mid) <= 0.06 * w[i]) & (np.abs(x2 - r) <= 0.1 * w[i])
        merged[i] = left.any() and right.any()
    return merged


def _nested(boxes: np.ndarray, scores: np.ndarray) -> np.ndarray:
    """Resolve a large glyph seen as parts and a pair of glosses seen as one wide glyph."""
    keep = np.ones(len(boxes), dtype=bool)
    area = (boxes[:, 2:] - boxes[:, :2]).prod(axis=1)
    for i in np.argsort(-area, kind="stable"):
        if not keep[i]:
            continue
        size = np.minimum(boxes[:, 2:], boxes[i, 2:]) - np.maximum(boxes[:, :2], boxes[i, :2])
        inside = (size.clip(min=0).prod(axis=1) >= NESTED * area) & (area < area[i]) & keep
        if inside.any():
            if scores[inside].mean() > scores[i]:
                keep[i] = False
            else:
                keep[inside] = False
    return keep


def candidates(
    detector: detect.Detector,
    page: Image.Image,
    area: Box,
    *,
    width: int,
    pad: int = 42,
    margin: int = SEAM,
    nms: float = 0.25,
    frame_margin: float = 0.5,
) -> list[Candidate]:
    """Keep every on-page detection that passes the detector score floor and per-tile cap.

    The input area is the inner frame in scan pixels. Padding gives edge characters context.
    The frame margin marks possible fragments near artificial crop edges in resized pixels.
    Only primary candidates contribute to the size estimate. A narrow character can be a
    headword, so these size-based roles should be refined against the column layout.
    """
    if min(area.w, area.h, width) <= 0 or pad < 0 or not 0 <= nms <= 1:
        raise ValueError("invalid area, leaf width, padding or suppression threshold")
    if not math.isfinite(frame_margin) or frame_margin < 0:
        raise ValueError("invalid frame margin")
    if margin < 0 or 2 * margin >= detector.overlap:
        raise ValueError("seam margins must leave an overlap between tiles")
    x, y = max(0, area.x - pad), max(0, area.y - pad)
    right = min(page.width, area.x + area.w + pad)
    bottom = min(page.height, area.y + area.h + pad)
    if x >= right or y >= bottom:
        raise ValueError("leaf outside the page")
    height = max(1, round(width * (bottom - y) / (right - x)))
    leaf = page.crop((x, y, right, bottom)).convert("RGB").resize((width, height), Image.Resampling.LANCZOS)
    tile = detector.tile
    parts = []
    for top in origins(height, tile, detector.overlap):
        for left in origins(width, tile, detector.overlap):
            region = Box(x=left, y=top, w=tile, h=tile)
            local, scores = detector._detect_tile(leaf, region)
            seam = detect.clipped_by_border(local, region, width, height, margin=margin)
            boxes = local + np.array([left, top, left, top], dtype=np.float32)
            boxes[:, ::2] = boxes[:, ::2].clip(0, width)
            boxes[:, 1::2] = boxes[:, 1::2].clip(0, height)
            valid = (boxes[:, 2:] > boxes[:, :2]).all(axis=1)
            parts.append((boxes[valid], scores[valid], seam[valid], np.tile([left, top], (valid.sum(), 1))))
    boxes, scores, seam, starts = (np.concatenate(part) for part in zip(*parts, strict=True))
    _confirm_seams(boxes, starts, seam, tile, width, height, margin)
    # A frame boundary can cut the glyph too. Only the actual scan edge has no further context.
    seam |= ((x > 0) & (boxes[:, 0] <= frame_margin)) | ((y > 0) & (boxes[:, 1] <= frame_margin))
    seam |= (right < page.width) & (boxes[:, 2] >= width - frame_margin)
    seam |= (bottom < page.height) & (boxes[:, 3] >= height - frame_margin)
    scale = [(right - x) / width, (bottom - y) / height] * 2
    mapped = boxes * scale + [x, y, x, y]
    mapped = np.column_stack((np.floor(mapped[:, :2]), np.ceil(mapped[:, 2:]))).astype(int)
    # A subpixel box at a page edge still needs an in-bounds source pixel for review.
    mapped[:, :2] = np.minimum(mapped[:, :2], [right - 1, bottom - 1])
    mapped[:, 2:] = np.clip(mapped[:, 2:], mapped[:, :2] + 1, [right, bottom])
    kinds = np.full(len(boxes), "seam", dtype=object)
    ids = np.flatnonzero(~seam)
    regions = [
        Box(x=math.floor(l), y=math.floor(t), w=math.ceil(r) - math.floor(l), h=math.ceil(b) - math.floor(t))
        for l, t, r, b in boxes[ids]
    ]
    kinds[ids] = "weak"
    ids = ids[np.asarray(detect.inked(leaf, regions, detector.ink), dtype=bool)]
    kinds[ids] = "nested"
    ids = ids[~_pairs(boxes[ids], scores[ids])]
    kinds[ids] = "overlap"
    ids = ids[detect.suppress(boxes[ids], scores[ids], nms)]
    kinds[ids] = "nested"
    ids = ids[_nested(boxes[ids], scores[ids])]
    if len(ids):
        sides = np.sqrt((boxes[ids, 2:] - boxes[ids, :2]).prod(axis=1))
        kinds[ids] = np.where(sides >= HEAD_RATIO * np.median(sides), "headword", "gloss")
    order = np.concatenate([ids, np.flatnonzero(~np.isin(kinds, ["headword", "gloss"]))])
    return [
        Candidate(
            Box(x=l, y=t, w=r - l, h=b - t),
            float(scores[i]),
            (int(starts[i, 0]), int(starts[i, 1])),
            kinds[i],
        )
        for i in order
        for l, t, r, b in [mapped[i].tolist()]
    ]


@dataclass(frozen=True)
class SplitView:
    """Additional observations from a strip spanning the gap between two leaves.

    The area and split use original scan coordinates. Tile origins are local to the resized strip.
    """

    area: Box
    split: int
    candidates: tuple[Candidate, ...]

    @property
    def crossings(self) -> tuple[int, ...]:
        """Index all scan boxes spanning the split, including seam fragments after outward rounding."""
        return tuple(i for i, c in enumerate(self.candidates) if c.box.x < self.split < c.box.x + c.box.w)


def split_candidates(
    detector: detect.Detector, page: Image.Image, *, width: int, split: int | None = None
) -> SplitView:
    """Recheck a spread whose leaf boundary may run through a column of text.

    Use the same detector width as the two original leaves. A half-scan strip gives the detector
    comparable character sizes and context from both sides. Keep this view separate so its extra
    observations cannot suppress a leaf candidate or change its position in the original list.
    """
    if split is None:
        split = page.width // 2
    if not 0 < split < page.width:
        raise ValueError("split must lie inside the scan")
    span = max(2, page.width // 2)
    left = min(max(0, split - span // 2), page.width - span)
    area = Box(x=left, y=0, w=span, h=page.height)
    # The strip can end inside a column. Apply the same buffer as for an internal tile edge.
    observations = candidates(detector, page, area, width=width, pad=0, frame_margin=SEAM)
    return SplitView(area, split, tuple(observations))


@dataclass(frozen=True)
class GlossGap:
    """An inked cell opposite a detected gloss. Indices refer to the original candidate list."""

    box: Box
    opposite: int
    alternatives: tuple[int, ...]


def _scan_boxes(page: Image.Image, observations: list[Candidate], columns: list[Box]) -> np.ndarray:
    for i, col in enumerate(columns):
        if not (0 <= col.x < col.x + col.w <= page.width and 0 <= col.y < col.y + col.h <= page.height):
            raise ValueError("expected a column inside the scan")
        if any(
            c.x < col.x + col.w and col.x < c.x + c.w and c.y < col.y + col.h and col.y < c.y + c.h
            for c in columns[:i]
        ):
            raise ValueError("body columns must not overlap")
    boxes = np.array([(c.box.x, c.box.y, c.box.w, c.box.h) for c in observations], dtype=np.int64).reshape(
        -1, 4
    )
    if (boxes[:, 2:] <= 0).any():
        raise ValueError("expected positive candidate dimensions")
    return boxes


def gloss_gaps(page: Image.Image, observations: list[Candidate], *, columns: list[Box]) -> list[GlossGap]:
    """Propose missing characters in double-lane glosses on a ruled dictionary scan.

    Supply the body columns in scan pixels, one rectangle per full-width headword column.
    The right lane reads first and can have an unpaired last character. Only primary detections
    establish rows. Other observations remain available as alternatives for the same cell.
    """
    boxes = _scan_boxes(page, observations, columns)
    if not columns or not observations:
        return []
    x, y = (boxes[:, :2] + boxes[:, 2:] / 2).T
    primary = np.array([c.kind in ("headword", "gloss") for c in observations])
    gloss = np.array([c.kind == "gloss" for c in observations])
    pixels = np.asarray(page.convert("L"))
    gaps = []
    for col in columns:
        local = primary & (x >= col.x) & (x < col.x + col.w) & (y >= col.y) & (y < col.y + col.h)
        dx = (x - col.x) / col.w - 0.5
        lanes = local & gloss & (np.abs(np.abs(dx) - 0.25) <= 0.1)
        lanes &= (boxes[:, 2] >= col.w * 0.3) & (boxes[:, 2] <= col.w * 0.67)
        if lanes.sum() < 3:
            continue
        height = int(np.median(boxes[lanes, 3]))
        width = round(col.w * 0.48)
        if min(height, width) < 8:
            continue
        heads = y[local & ~gloss]
        claimed = np.zeros((col.h, col.w), dtype=bool)
        for i in sorted(np.flatnonzero(lanes), key=lambda j: -observations[j].score):
            if not 0.7 * height <= boxes[i, 3] <= 1.31 * height:
                continue
            if (np.abs(heads - y[i]) < 1.1 * height).any():
                continue
            if (local & gloss & (dx * dx[i] <= 0) & (np.abs(y - y[i]) < 0.57 * height)).any():
                continue
            if dx[i] > 0:
                end = heads[heads > y[i]].min(initial=col.y + col.h)
                if not (lanes & (y > y[i] + 0.65 * height) & (y < end)).any():
                    continue
            left = round(col.x + col.w * (0.25 if dx[i] > 0 else 0.75)) - width // 2
            left = max(col.x, min(left, col.x + col.w - width))
            top = round(y[i]) - height // 2
            if top < col.y or top + height > col.y + col.h:
                continue
            start = np.array([left, top])
            extent = np.minimum(boxes[:, :2] + boxes[:, 2:], start + [width, height])
            overlap = (extent - np.maximum(boxes[:, :2], start)).clip(min=0).prod(axis=1)
            if (overlap[primary] >= 0.17 * width * height).any():
                continue
            # Ignore the ruled edges. A dark inner patch can be a stamp or a stain, so keep
            # this as a review proposal even when a weaker detector observation agrees.
            patch = pixels[top : top + height, left : left + width]
            paper = np.percentile(patch, 75)
            ink = patch < 0.72 * paper
            inner = ink[height // 10 : height - height // 10, width // 8 : width - width // 8]
            if paper <= 70 or not 0.013 < inner.mean() < 0.59:
                continue
            # A second view of the same anchor can point to the same printed strokes.
            u, v = left - col.x, top - col.y
            used = claimed[v : v + height, u : u + width]
            if used[ink].mean() >= 0.5:
                continue
            used |= ink
            nearby = np.flatnonzero(~primary & (overlap >= 0.5 * width * height))
            box = Box(x=left, y=top, w=width, h=height)
            gaps.append(GlossGap(box, int(i), tuple(nearby.tolist())))
    return gaps


@dataclass(frozen=True)
class RowGap:
    """Full-width review area between text rows. All indices refer to the input observations."""

    box: Box
    above: int
    below: int
    overlaps: tuple[int, ...]


def _row_ink(patch: np.ndarray, height: float) -> bool:
    paper = np.percentile(patch, 80)
    if paper < 80:
        return False
    # A single line near either end of a long blank strip must still be visible.
    dx = round(patch.shape[1] * 0.10)
    dy = max(1, round(min(len(patch), height) * 0.12))
    ink = patch[dy : len(patch) - dy, dx : patch.shape[1] - dx] < 0.70 * paper
    rows = min(len(ink), round(height))
    sums = np.cumsum(ink.sum(axis=1), dtype=np.int64)
    totals = sums[rows - 1 :].copy()
    totals[1:] -= sums[:-rows]
    return bool(totals.max() >= 0.018 * rows * ink.shape[1])


def row_gaps(page: Image.Image, observations: list[Candidate], *, columns: list[Box]) -> list[RowGap]:
    """Locate ink between rows when both gloss lanes lack a primary detection.

    Supply non-overlapping body columns in scan pixels. Each gap may contain several
    characters, a headword or part of an adjacent cut. Review it as a single region
    before assigning roles. Overlaps include detections centred in another column.
    """
    boxes = _scan_boxes(page, observations, columns)
    if not columns or not observations:
        return []
    x, y = (boxes[:, :2] + boxes[:, 2:] / 2).T
    right, bottom = (boxes[:, :2] + boxes[:, 2:]).T
    primary = np.array([c.kind in ("headword", "gloss") for c in observations])
    gloss = np.array([c.kind == "gloss" for c in observations])
    pixels = np.asarray(page.convert("L"))
    gaps = []
    for col in columns:
        end = col.x + col.w
        local = primary & (x >= col.x) & (x < end) & (y >= col.y) & (y < col.y + col.h)
        small = local & gloss & (boxes[:, 2] >= col.w * 0.30) & (boxes[:, 2] <= col.w * 0.67)
        if col.w < 16 or small.sum() < 3:
            continue
        height = np.median(boxes[small, 3])
        if height < 8:
            continue
        # Neighbouring boxes can overlap. A missing row then leaves about two
        # centre spacings minus one box height, with some allowance for drift.
        right_lane = x >= col.x + col.w / 2
        steps = np.concatenate([np.diff(np.sort(y[small & side])) for side in (right_lane, ~right_lane)])
        steps = steps[(steps >= 0.5 * height) & (steps <= 1.45 * height)]
        minimum = 0.68 * height
        if len(steps) >= 4:
            minimum = np.clip(2 * np.median(steps) - 1.33 * height, 0.42 * height, minimum)
        # The two lanes can be staggered. Track the union of all occupied intervals
        # so a short nested box never moves the lower edge of a row upwards.
        indices = sorted(np.flatnonzero(local).tolist(), key=lambda i: boxes[i, 1])
        above = indices[0]
        for below in indices[1:]:
            top, stop = int(bottom[above]), int(boxes[below, 1])
            if stop - top >= minimum:
                patch = pixels[top:stop, col.x : end]
                if _row_ink(patch, height):
                    overlap = (boxes[:, 0] < end) & (right > col.x) & (boxes[:, 1] < stop) & (bottom > top)
                    box = Box(x=col.x, y=top, w=col.w, h=stop - top)
                    gaps.append(RowGap(box, above, below, tuple(np.flatnonzero(overlap).tolist())))
            if bottom[below] > bottom[above]:
                above = below
    return gaps
