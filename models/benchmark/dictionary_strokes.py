"""Estimate stroke ownership from original scan pixels and overlapping dictionary boxes."""

from __future__ import annotations

from collections.abc import Iterator

import cv2
import numpy as np
from dictionary import TARGETS, Scan
from PIL import Image

Bounds = tuple[int, int, int, int]
LIGHT = 28
DARK = 43


def _assign(ink: np.ndarray, boxes: list[Bounds], pitch: float):
    """Rank possible owners by coverage, downweighting pixels near a crop boundary."""
    n, components, stats, _ = cv2.connectedComponentsWithStats(ink.astype("uint8"))
    best = np.zeros(n)
    second = np.zeros(n)
    anchors = np.zeros(n, "int32")
    owner = np.zeros(n, "int32")
    for j, (x, y, right, bottom) in enumerate(boxes, 1):
        patch = components[y:bottom, x:right]
        py, px = np.nonzero(patch)
        ids, inv, count = np.unique(patch[py, px], return_counts=True, return_inverse=True)
        depth = np.minimum(np.minimum(px + 1, right - x - px), np.minimum(py + 1, bottom - y - py))
        core = np.bincount(inv, weights=np.minimum(depth / (pitch * 0.13), 1), minlength=len(ids))
        # A thin stroke joined to a much larger neighbour can lose an area vote.
        deep = np.bincount(inv[depth >= pitch * 0.15], minlength=len(ids))
        anchors[ids] += deep >= max(4, 0.004 * pitch**2)
        score = (0.38 * count + 0.62 * core) / stats[ids, cv2.CC_STAT_AREA]
        wins = score > best[ids]
        second[ids] = np.where(wins, best[ids], np.maximum(second[ids], score))
        best[ids[wins]] = score[wins]
        owner[ids[wins]] = j
    return components, stats, best, second, owner, anchors > 1


def _circles(cc, stats, heads, pitch) -> dict[int, Bounds]:
    """Look for a hollow, nearly circular component immediately above a headword."""
    if not heads:
        return {}
    centres = np.array([[(x + r) / 2, y] for x, y, r, _ in heads])
    rings = {}
    for i, (left, top, w, h, size) in enumerate(stats):
        if i == 0 or not 0.23 * pitch < min(w, h) <= max(w, h) < 0.55 * pitch or min(w, h) < 0.75 * max(w, h):
            continue
        if not 0.20 * w * h < size < 0.61 * w * h:
            continue
        dx = abs(centres[:, 0] - (left + w / 2))
        dy = centres[:, 1] - top
        if not np.any((dx < pitch * 0.24) & (dy > 0.46 * h) & (dy < 1.9 * h)):
            continue
        yy, xx = np.where(cc[top : top + h, left : left + w] == i)
        yy = (yy + 0.5) / h - 0.5
        xx = (xx + 0.5) / w - 0.5
        radius = np.hypot(yy, xx)
        if radius.min() < 0.17 or np.mean((radius < 0.29) | (radius > 0.56)) > 0.12:
            continue
        angles = np.arctan2(yy, xx)
        if np.count_nonzero(np.histogram(angles, bins=16, range=(-np.pi, np.pi))[0]) >= 15:
            rings[i] = (int(left), int(top), int(left + w), int(top + h))
    return rings


def _owners(field, boxes, heads, pitch, unknown):
    # A faint bridge can join two characters. Reject a component if a darker
    # subcomponent points to a competing owner. Zero means undecided.
    cc, stats, top, runner, owner, joined = _assign(field >= LIGHT, boxes, pitch)
    dark, sd, t2, r2, o2, _ = _assign(field >= DARK, boxes, pitch)
    core = np.where((t2 > 0.6) & (t2 - r2 > 0.26) & (sd[:, 4] >= 3), o2, 0)[dark]
    n = len(stats)
    conflict = np.bincount(cc[(core > 0) & (core != owner[cc])], minlength=n)
    votes = np.bincount(cc[core > 0], minlength=n)
    joined |= conflict > 0
    # Unknown cuts can veto attribution but cannot cause a mask in another cut.
    eligible = ~joined & ~unknown[owner]
    certain = eligible & (votes >= 2) & (top >= 0.72) & (top - runner >= 0.38)
    # A component can warrant expanding a box with weaker evidence than hiding ink.
    support = np.bincount(cc[field >= DARK], minlength=n)
    tentative = eligible & (support >= 3) & (top > 0.56) & (top - runner > 0.15)
    labels = np.where(certain, owner, 0)
    growth = np.where(tentative, owner, 0)
    rings = _circles(cc, stats, heads, pitch)
    # A circular component may itself be part of a character.
    rings = {i: b for i, b in rings.items() if not certain[i] and eligible[i]}
    labels[list(rings)] = -1
    growth[list(rings)] = 0
    return cc, stats, labels[cc], growth, rings, joined


def _trim(box, ring, ring_box, cc, stats, match, j, pitch) -> Bounds:
    left, top, right, bottom = box
    x, y, r, b = ring_box
    if y < top + 0.50 * pitch:
        return box
    region = np.s_[top:bottom, left:right]
    z = cc[region]
    ink = (z != ring) & (z > 0) & ((match[region] == j) | (match[region] == 0))
    # Exclude long page rules and isolated specks when proposing a trim.
    ink &= (stats[z, 2] < 1.7 * pitch) & (stats[z, 3] < 1.7 * pitch) & (stats[z, 4] >= 3)
    cy, cx = np.where(ink)
    if not len(cy):
        return box
    if top + cy.max() < b - 2:
        bottom = min(bottom, top + int(cy.max()) + 2)
    if x >= left + 0.5 * pitch and left + cx.max() < r - 2:
        right = min(right, left + int(cx.max()) + 2)
    if r <= right - 0.5 * pitch and left + cx.min() > x + 2:
        left = max(left, left + int(cx.min()) - 1)
    return left, top, right, bottom


def proposals(scan: Scan, image: Image.Image) -> Iterator[tuple[int, Bounds, np.ndarray, set[str]]]:
    """Yield original index, bounds, boolean mask of ink to hide and review flags."""
    if image.size != (scan.width, scan.height):
        raise ValueError(f"wrong dimensions for {scan.page}")
    items = list(enumerate(scan.cuts))
    boxes = [c.box for _, c in items]
    heads = [c.box for _, c in items if c.role == "headword"]
    body = [c.box for c in scan.cuts if c.role == "gloss"]
    dims = [max(r - x, b - y) for x, y, r, b in body]
    if not dims:
        return
    pitch = float(np.median(dims))
    kernel = np.ones((round(pitch * 0.45) | 1,) * 2, "uint8")
    field = cv2.morphologyEx(np.asarray(image.convert("L")), cv2.MORPH_BLACKHAT, kernel)
    unknown = np.array([False] + [c.role == "unknown" for c in scan.cuts])
    cc, stats, match, growth, rings, joined = _owners(field, boxes, heads, pitch, unknown)
    occupied = np.zeros(field.shape, bool)
    for x, y, r, b in boxes:
        occupied[y:b, x:r] = True
    pad = round(pitch * 0.12) + 2
    for j, (index, cut) in enumerate(items, 1):
        if cut.role not in TARGETS:
            continue
        x, y, r, b = cut.box
        left = max(0, x - pad)
        top = max(0, y - pad)
        crop = np.s_[top : b + pad, left : r + pad]
        diff = field[crop]
        home = growth[cc[crop]] == j
        flags = set()
        if np.any(joined[cc[y:b, x:r]]):
            flags.add("touching")
        if home.sum() < 0.01 * pitch * pitch:
            yield index, cut.box, np.zeros((b - y, r - x), bool), flags or {"unclear"}
            continue
        away = (match[crop] != 0) & ~home
        reach = cv2.dilate(home.astype("uint8"), np.ones((3, 3), "uint8")).astype(bool)
        yy, xx = np.nonzero(reach & (diff >= 22) & ~away)
        if not len(xx):
            yield index, cut.box, np.zeros((b - y, r - x), bool), {"unclear"}
            continue
        if xx.min() == 0 or yy.min() == 0 or xx.max() == diff.shape[1] - 1 or yy.max() == diff.shape[0] - 1:
            flags.add("touching")
        # Keep the original edge if the stroke runs through the search window.
        expanded = (
            min(x, left + int(xx.min())) if xx.min() > 0 else x,
            min(y, top + int(yy.min())) if yy.min() > 0 else y,
            max(r, left + 1 + int(xx.max())) if xx.max() < diff.shape[1] - 1 else r,
            max(b, top + 1 + int(yy.max())) if yy.max() < diff.shape[0] - 1 else b,
        )
        if expanded != cut.box:
            a, t, u, v = expanded
            extra = occupied[t:v, a:u].copy()
            extra[y - t : b - t, x - a : r - a] = False
            if extra.any():
                flags.add("neighbor")
            outside = (xx + left < x) | (xx + left >= r) | (yy + top < y) | (yy + top >= b)
            if np.any(match[crop][yy[outside], xx[outside]] != j):
                flags.add("unclear")
        box = expanded
        circle = np.any(match[y:b, x:r] < 0)
        if cut.role == "gloss" and circle:
            for ring in sorted(set(np.unique(cc[y:b, x:r])) & rings.keys()):
                box = _trim(box, ring, rings[ring], cc, stats, match, j, pitch)
        x, y, r, b = box
        region = match[y:b, x:r]
        mask = (region != 0) & (region != j)
        if box != expanded or np.any(region < 0):
            flags.add("circle")
        if mask.sum() > 0.38 * np.sum(field[y:b, x:r] >= LIGHT):
            flags.add("unclear")
            mask[:] = False
        if mask.any() or box != cut.box or flags:
            yield index, box, mask, flags
