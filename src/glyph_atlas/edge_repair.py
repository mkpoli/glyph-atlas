"""Propose outward-only changes to visible crop windows on local scans.

Run python -m glyph_atlas.edge_repair ATLAS.sqlite requests.jsonl > proposals.jsonl
with the marks extra. Each request names a public crop id, revision, cut, page_revision,
image (local scan path), visible (registered image window) and neighbours (other glyph
boxes on that scan). Rectangles are integer [x,y,width,height] in scan pixels. Supply
all intersecting neighbours within a character of the window, without their margins.
Use null for unavailable neighbourhoods. Inputs must come from the same trusted
snapshot. Revision checks cannot detect a mismatched scan or incomplete box list.
Discard the entire output on failure and recheck human protections before any use.

The output is an overlay. It never rewrites a record or changes a label. The visible
window already includes any published margin. Do not pad it again or substitute it
for an unscaled catalogue box.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from .crop_ids import crop_of, page_of
from .field_locks import cut_writable_sql


def _extension(ink: np.ndarray, blocked: np.ndarray, edge: int) -> int:
    """Look down a strip. Row edge is the first row outside the visible window."""
    occupied = ink[edge:].any(axis=1)
    gaps = np.flatnonzero(~occupied)
    if not gaps.size:
        return 0
    depth = int(gaps[0])
    # Ignore one-pixel fringes and require enough context to verify the gap.
    if depth < 2 or depth + 2 >= len(occupied):
        return 0
    # A single clear row is sufficient only at a known adjacent glyph.
    beyond = edge + depth + 1
    if (ink[beyond : beyond + 2] & ~blocked[beyond : beyond + 2]).any():
        return 0
    band = ink[edge : edge + depth]
    # Reject broad rails, strokes running off the side and other boxes' ink.
    if band[:, [0, -1]].any() or band.mean(axis=1).max() > 0.5:
        return 0
    if blocked[edge : edge + depth].any():
        return 0
    # Every newly exposed component must cross the edge and reach well inside
    # this glyph. Exclude neighbouring ink inside the margin from the seeds.
    trace = ink[: edge + depth] & ~blocked[: edge + depth]
    _, labels = cv2.connectedComponents(trace.astype(np.uint8), connectivity=8)
    margin = max(1, round(0.10 * ink.shape[1]))
    roots = set(labels[0, margin:-margin])
    outside = set(labels[edge:][band])
    if not outside.issubset(roots):
        return 0
    return depth + 1


def _rect(values: Sequence[int], size: tuple[int, int]) -> tuple[int, int, int, int]:
    x, y, w, h = values
    if (
        not all(type(n) is int for n in values)
        or min(w, h) <= 0
        or min(x, y) < 0
        or x + w > size[0]
        or y + h > size[1]
    ):
        raise ValueError(f"Invalid scan rectangle {values}")
    return x, y, w, h


def extend(
    image: Image.Image, visible: Sequence[int], neighbours: Sequence[Sequence[int]] | None
) -> list[int]:
    """Move only proven sides. A pair of perpendicular moves must leave their corner empty."""
    x, y, w, h = _rect(visible, image.size)
    if min(w, h) < 12 or neighbours is None:
        return list(visible)
    reach = round(max(w, h) * 0.25)
    left, top = max(0, x - reach), max(0, y - reach)
    patch = image.crop((left, top, min(image.width, x + w + reach), min(image.height, y + h + reach)))
    gray = np.asarray(patch.convert("L"))
    u, v = x - left, y - top
    core = gray[v : v + h, u : u + w]
    fg, bg = np.percentile(core, [5, 85])
    if bg - fg < 32:
        return list(visible)
    t, _ = cv2.threshold(core, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    # On a two-tone page Otsu can select pure black. Keep possible faint
    # continuations out of the paper test, without using them as anchors.
    ink = gray <= min(t, bg - 0.35 * (bg - fg))
    possible = (gray <= bg - 0.24 * (bg - fg)) if t <= fg + 0.1 * (bg - fg) else ink
    blocked = np.zeros_like(ink)
    for box in neighbours:
        i, j, a, b = _rect(box, image.size)
        blocked[max(0, j - top) : max(0, j + b - top), max(0, i - left) : max(0, i + a - left)] = True

    def ends(
        mask: np.ndarray, faint: np.ndarray, other: np.ndarray, start: int, length: int
    ) -> tuple[int, int]:
        anchor = max(3, round(0.22 * length))
        end = start + length

        first = slice(max(0, start - round(length * 0.25)), start + anchor)
        before = _extension(mask[first][::-1], other[first][::-1], anchor)
        last = slice(end - anchor, end + round(length * 0.25))
        after = _extension(mask[last], other[last], anchor)
        if not (before or after):
            return 0, 0
        # A broken or skewed rail can stop just beyond an edge. Bridge
        # pinholes only for the veto, never to manufacture a crossing.
        closed = cv2.morphologyEx(
            mask[start:end].astype(np.uint8), cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8)
        )
        _, labels = cv2.connectedComponents(closed, connectivity=8)
        through = (set(labels[0]) & set(labels[-1])) - {0}
        if through:
            return 0, 0
        if before and faint[start - before].any():
            before = 0
        if after and faint[end + after - 1].any():
            after = 0
        return before, after

    n, s = ends(ink[:, u : u + w], possible[:, u : u + w], blocked[:, u : u + w], v, h)
    west, east = ends(ink[v : v + h].T, possible[v : v + h].T, blocked[v : v + h].T, u, w)
    for rows in (slice(v - n, v), slice(v + h, v + h + s)):
        for cols in (slice(u - west, u), slice(u + w, u + w + east)):
            if possible[rows, cols].any() or blocked[rows, cols].any():
                return list(visible)
    return [x - west, y - n, w + west + east, h + n + s]


def propose(db: sqlite3.Connection, request: dict) -> dict:
    cid = crop_of(request["id"])
    original = request["visible"]
    row = db.execute(
        f"""SELECT c.revision,c.cut,p.rev,
        c.state=(SELECT code FROM codes WHERE field='state' AND key='pending')
        AND NOT EXISTS (SELECT 1 FROM reviews WHERE crop=c.id)
        AND {cut_writable_sql("c")}
        FROM crops c JOIN pages p ON p.id=? WHERE c.id=?""",
        (page_of(cid), cid),
    ).fetchone()
    new = original
    if not row or tuple(row[:3]) != tuple(request[k] for k in ("revision", "cut", "page_revision")):
        reason = "stale"
    elif not row[3]:
        reason = "protected"
    elif request["neighbours"] is None:
        reason = "missing neighbours"
    else:
        with Image.open(request["image"]) as image:
            new = extend(image, original, request["neighbours"])
        reason = "extend" if new != original else "hold"
    return {k: request[k] for k in ("id", "revision", "cut", "page_revision", "visible")} | {
        "proposed": new,
        "reason": reason,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("atlas", type=Path)
    parser.add_argument("requests", type=Path)
    args = parser.parse_args()
    db = sqlite3.connect(args.atlas.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        with args.requests.open() as requests:
            for line in requests:
                print(json.dumps(propose(db, json.loads(line))))
    finally:
        db.close()


if __name__ == "__main__":
    main()
