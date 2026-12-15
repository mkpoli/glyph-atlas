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
# 頭字 and the two lanes of smaller text are provisional until the page layout is checked.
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
) -> list[Candidate]:
    """Return every on-page detection, including competing views of the same glyph.

    The input area is the inner frame in scan pixels. Padding gives edge characters context.
    Only primary candidates contribute to the size estimate. A narrow character can be a
    headword, so these size-based roles should be refined against the column layout.
    """
    if min(area.w, area.h, width) <= 0 or pad < 0 or not 0 <= nms <= 1:
        raise ValueError("invalid area, leaf width, padding or suppression threshold")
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
    scale = [(right - x) / width, (bottom - y) / height] * 2
    mapped = np.rint(boxes * scale + [x, y, x, y]).astype(int)
    # A subpixel box at a page edge still needs an in-bounds source pixel for review.
    mapped[:, :2] = np.minimum(mapped[:, :2], [right - 1, bottom - 1])
    mapped[:, 2:] = np.maximum(mapped[:, 2:], mapped[:, :2] + 1)
    kinds = np.full(len(boxes), "seam", dtype=object)
    ids = np.flatnonzero(~seam)
    regions = [
        Box(x=int(l), y=int(t), w=max(1, int(r - l)), h=max(1, int(b - t))) for l, t, r, b in boxes[ids]
    ]
    kinds[ids] = "weak"
    ids = ids[np.asarray(detect.inked(leaf, regions, detector.ink), dtype=bool)]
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
