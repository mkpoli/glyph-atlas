"""Separate round entry marks from adjacent dictionary characters in a local trial."""

from __future__ import annotations

from functools import lru_cache
from typing import NamedTuple

import cv2
import ink_pass
import numpy as np
from dictionary import TARGETS, Cut, Scan
from PIL import Image

# Relative darkness on an 8-bit scale after local paper normalization.
FAINT = 26
INK = 33


class Ring(NamedTuple):
    center: tuple[int, int]
    score: float
    box: tuple[int, int, int, int]
    mask: np.ndarray
    method: str


@lru_cache(maxsize=16)
def _templates(pitch):
    pad = round(0.20 * pitch)
    y, x = np.mgrid[-pad : pad + 1, -pad : pad + 1]
    distance = np.hypot(y, x)
    square = np.maximum(abs(x), abs(y))
    sector = np.floor((np.arctan2(y, x) + np.pi) * 8 / np.pi).astype(int) % 16
    sigma = max(0.85, pitch * 0.014)

    def stencil(d, radius):
        return np.exp(-0.5 * ((d - radius) / sigma) ** 2).astype(np.float32)

    circles = [(r, stencil(distance, r)) for r in range(round(0.082 * pitch), round(0.145 * pitch) + 1)]
    squares = [stencil(square, r * f) for r, _ in circles for f in (0.85, 1)]
    return distance, sector, circles, squares


def _locate(field, head, pitch, *, broad=None):
    compact = broad is not None
    distance, sector, circles, squares = _templates(pitch)
    pad = len(distance) // 2
    left, top, right, _ = head.box
    mid = (left + right) // 2
    dx = round(0.22 * pitch)
    x0, y0 = max(0, mid - dx - pad), max(0, top - round(0.40 * pitch) - pad)
    bottom = top
    if compact:
        bottom = min(top + round(0.26 * pitch), head.box[3] - round(0.45 * pitch))
        if bottom <= top:
            return None
    patch = field[y0 : bottom + pad, x0 : mid + dx + pad + 1].astype(np.float32)
    if min(patch.shape) < len(distance):
        return None

    def inset(radius):
        return max(0, pad - radius - round(0.04 * pitch)) if compact else 0

    def peak(radius, template):
        # Keep the whole tile for checking connections but score only the circle and its rim.
        window = patch
        trim = inset(radius)
        if trim:
            window = patch[trim:-trim, trim:-trim]
            template = template[trim:-trim, trim:-trim]
        _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(window, template, cv2.TM_CCOEFF_NORMED))
        return score, radius, x, y

    score, radius, x, y = max(peak(r, template) for r, template in circles)
    if score < (0.66 if compact else 0.56):
        return None
    tile = patch[y : y + len(distance), x : x + len(distance)]
    # A square 口 can have an empty centre and ink in every direction.
    trim = inset(radius)
    core = slice(trim, len(distance) - trim)
    if any(
        cv2.matchTemplate(tile[core, core], t[core, core], cv2.TM_CCOEFF_NORMED)[0, 0] >= score
        for t in squares
    ):
        return None
    scale = max(0.8, pitch / 80)
    arc = (abs(distance - radius) < 2.3 * scale) & (tile >= 42)
    if (
        arc.sum() < 25
        or np.unique(sector[arc]).size != 16
        or (tile[distance < min(radius * 0.53, radius - 2)] >= 43).any()
    ):
        return None
    # Follow every stroke touching the arc. Reject tails, attached characters and clipped windows.
    weak = cv2.connectedComponents((tile >= FAINT).astype(np.uint8))[1]
    connected = np.isin(weak, np.unique(weak[arc]))
    if distance[connected].max() > radius + 4.6 * scale:
        return None
    labels = cv2.connectedComponents((tile >= INK).astype(np.uint8))[1]
    ring = np.isin(labels, np.unique(labels[arc]))
    if (abs(distance[ring] - radius) > 3 * scale).mean() > 0.05:
        return None
    halo = cv2.dilate(ring.astype(np.uint8), np.ones((3, 3), np.uint8))
    contours, _ = cv2.findContours(halo, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    mask = cv2.drawContours(np.zeros_like(halo), contours, -1, 255, cv2.FILLED)
    if ((mask > 0) & ~ring & (tile >= INK)).any():
        return None
    margin = 1
    if compact:
        # Local normalization can hide a faint bridge to a stronger stroke.
        # Require a clear space outside the mark in the original contrast field.
        margin = max(2, round(0.025 * pitch))
        rim = cv2.dilate(mask, np.ones((2 * margin + 1,) * 2, np.uint8))
        surrounding = broad[y0 + y : y0 + y + len(distance), x0 + x : x0 + x + len(distance)]
        if (surrounding[distance < min(radius * 0.53, radius - 2)] >= INK).any():
            return None
        # A weak connection that continues across the gap in the wider field
        # is evidence of a stroke, even if it faded out in the smaller window.
        groups = cv2.connectedComponents((surrounding >= INK).astype(np.uint8))[1]
        attached = np.isin(groups, np.unique(groups[arc]))
        if distance[attached].max() > radius + 4.6 * scale:
            return None
        if ((rim > mask) & (surrounding >= 58)).any():
            return None
    x1, y1, w, h = cv2.boundingRect(mask)
    if min(x1, y1, len(distance) - x1 - w, len(distance) - y1 - h) < margin:
        return None
    l, t = x0 + x + x1, y0 + y + y1
    return Ring(
        (x0 + x + pad, y0 + y + pad),
        score,
        (l, t, l + w, t + h),
        mask[y1 : y1 + h, x1 : x1 + w],
        "compact" if compact else "wide",
    )


def _proposal(scan, masks, protected, field, boxes, head, mark, pitch):
    x, y, r, b = mark.box
    _, cy = mark.center
    left, top, right, bottom = boxes.T
    hits = np.flatnonzero((left < r) & (top < b) & (right > x) & (bottom > y))
    yy, xx = np.nonzero(mark.mask)
    yy, xx = yy + y, xx + x
    # A pixel seen by several crops may already be hidden in one of them.
    # Treat only unclaimed scan pixels as opaque by default.
    visibility = np.full(len(yy), -1, np.int16)
    changes = {}
    for j in hits:
        c = scan.cuts[j]
        l, t, u, v = c.box
        if c.id in protected or c.role not in TARGETS or (c.role == "headword" and c.id != head.id):
            return None
        if c.role == "gloss" and cy < t + 0.52 * (v - t):
            return None
        active = masks[c.id]
        inside = (xx >= l) & (xx < u) & (yy >= t) & (yy < v)
        rows, cols = yy[inside] - t, xx[inside] - l
        visibility[inside] = np.maximum(visibility[inside], active[rows, cols])
        visible = active[rows, cols] > 0
        rows, cols = rows[visible], cols[visible]
        if not (field[rows + t, cols + l] >= INK).any():
            continue
        dark = (field[t:v, l:u] >= 58) & (active > 0)
        dark[rows, cols] = False
        if c.role == "headword" and cy >= t and dark[: (cy + b) // 2 - t].any():
            # Ink beside a circle inside the box can belong to a compound character.
            return None
        if c.role == "gloss" and l <= x and r <= u and t <= y and b <= v:
            # A round component in a syllable can resemble a detached mark.
            gap = round(0.18 * (v - t))
            if dark[max(0, y - t - gap) :].any():
                return None
        # Require a separate character on the expected side of the separator.
        remaining = dark[: max(0, y - t)] if c.role == "gloss" else dark[max(0, b - t) :]
        if remaining.sum() < max(28, 0.009 * pitch**2):
            return None
        changes[c.id] = (rows * (u - l) + cols).tolist()
    if ((visibility >= 0) & (visibility < 255)).any():
        return None
    return changes


def _intersects(first, second):
    x, y, r, b = first
    l, t, u, v = second
    return l < r and u > x and t < b and v > y


def process(scan: Scan, image: Image.Image, masks: dict[str, np.ndarray], protected):
    """Append isolated marks and stage visibility changes without mutating the input."""
    if image.size != (scan.width, scan.height):
        raise ValueError("image dimensions differ from scan")
    heads = [c for c in scan.cuts if c.role == "headword"]
    if not heads:
        return scan, masks, []
    pitch = int(np.median([c.box[2] - c.box[0] for c in heads]))
    if not 40 <= pitch <= 220:
        return scan, masks, []
    gray = cv2.GaussianBlur(np.asarray(image.convert("L")), (3, 3), 0.85)

    def contrast(fraction):
        d = round(pitch * fraction) | 1
        paper = cv2.dilate(gray, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (d, d)))
        return cv2.divide(cv2.subtract(paper, gray), np.maximum(paper, 90), scale=255)

    field = contrast(0.25)
    local = contrast(0.13)
    boxes = np.array([c.box for c in scan.cuts])
    proposals = []
    for head in heads:
        l, t, r, b = head.box
        if not 0.62 * pitch < r - l < 1.45 * pitch:
            continue
        if np.count_nonzero((field[t:b, l:r] >= 58) & (masks[head.id] > 0)) < 0.02 * pitch**2:
            continue
        mark = _locate(field, head, pitch)
        if mark is None:
            mark = _locate(local, head, pitch, broad=field)
        if mark is not None:
            proposals.append((head, mark))
    revised = masks.copy()
    cuts = list(scan.cuts)
    log = []
    for head, mark in proposals:
        if head.id in protected or any(
            other.id != head.id and _intersects(mark.box, candidate.box) for other, candidate in proposals
        ):
            continue
        cx, cy = mark.center
        uid = f"{head.id}:ring:{cx}:{cy}"
        if uid in revised:
            continue
        changes = _proposal(scan, revised, protected, field, boxes, head, mark, pitch)
        if changes is None:
            continue
        for crop, pixels in changes.items():
            revised[crop] = revised[crop].copy()
            revised[crop].flat[pixels] = 0
        cuts.append(Cut(id=uid, role="mark", box=mark.box))
        revised[uid] = mark.mask
        log.append(
            {
                "id": uid,
                "head": head.id,
                "box": mark.box,
                "score": mark.score,
                "method": mark.method,
                "hidden": changes,
            }
        )
    return scan.model_copy(update={"cuts": cuts}), revised, log


if __name__ == "__main__":
    ink_pass.main(process, __doc__)
