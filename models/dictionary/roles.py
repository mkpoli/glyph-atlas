"""Resolve competing dictionary readings without removing detector proposals."""

import cv2
import numpy as np
from scipy.spatial import cKDTree

from .columns import _center, relabel


def _fold_strip(cuts, layout, image, pitch):
    if layout is None or layout.get("banxin") is None:
        return
    if layout.get("spread", 0) <= 0.5 or layout.get("support", 0) <= 0.25:
        return
    mask = np.asarray(layout["banxin"])
    frame = np.asarray(layout["frame"])
    if mask.ndim != 2 or not mask.size or mask.shape != frame.shape or not np.isfinite(mask).all():
        raise ValueError("Expected a finite banxin mask on the frame grid")
    if not (frame > 0.5).any() or "line" not in layout:
        return
    top, bottom = layout["line"]
    if min(top, 1 - top, bottom, 1 - bottom) * image.width <= 2 * pitch:
        return
    rows, cols = mask.shape
    for cut in cuts:
        if cut["role"] in ("mark", "banxin"):
            continue
        x, y = _center(cut)
        fy = y / image.height
        seam = (top + (bottom - top) * fy) * image.width
        if abs(x - seam) > 0.45 * pitch:
            continue
        row, col = int(fy * rows), int(x / image.width * cols)
        if mask[row, col] >= 0.8 and frame[row, col] < 0.5:
            if cut["review"] is not None:
                cut["previous_review"] = cut["review"]
            relabel(cut, "banxin")
            cut["review"] = "banxin"


def _area(box):
    l, t, r, b = box
    return max(0, r - l) * max(0, b - t)


def _intersection(a, b):
    return (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))


def _pair(head, glosses, pitch, image):
    """Two independent gloss readings must account for the same row of ink."""
    box = head["box"]
    l, t, r, b = box
    x, y = _center(head)
    inside = [g for g in glosses if l < _center(g)[0] < r and t < _center(g)[1] < b]
    if len(inside) != 2:
        return None
    left, right = sorted(inside, key=_center)
    u, v = _center(left)
    z, w = _center(right)
    if not u < x - 0.2 * pitch < x + 0.2 * pitch < z or max(abs(v - y), abs(w - y), abs(v - w)) > 0.2 * pitch:
        return None
    if min(g["joint_score"] for g in inside) < max(0.60, head["joint_score"] + 0.10):
        return None
    if any(
        not 0.55 * pitch <= g["box"][2] - g["box"][0] <= 1.5 * pitch
        or not 0.55 * pitch <= g["box"][3] - g["box"][1] <= 1.5 * pitch
        for g in inside
    ):
        return None
    a, c = (_intersection(box, g["box"]) for g in (left, right))
    if _area(a) < 0.80 * _area(left["box"]) or _area(c) < 0.80 * _area(right["box"]):
        return None
    common = _area(_intersection(a, c))
    if common > 0.25 * min(_area(a), _area(c)) or _area(a) + _area(c) - common < 0.75 * _area(box):
        return None
    # A stroke joining both halves is evidence for a single compound character.
    gray = np.asarray(image.crop(box).convert("L"))
    ink = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    ink[gray.astype(int) < np.percentile(gray, 85) - 16] = 1
    mid = round((u + z) / 2 - l)
    radius = max(1, round(0.08 * (r - l)))
    gap = ~ink[:, max(0, mid - radius) : mid + radius + 1].any(axis=0)
    return (left, right) if gap.any() else None


def _blank_slot(image, left, right):
    """Require uniform paper beside a clearly printed right-hand gloss."""
    patch = np.asarray(image.crop(left["box"]).convert("L"))
    h, w = patch.shape
    if min(w, h) < 16:
        return False
    other = np.asarray(image.crop(right["box"]).convert("L"))
    paper = int(np.median(patch))
    if abs(paper - int(np.percentile(other, 85))) > 24:
        return False
    if paper < 100 or paper - int(np.percentile(other, 5)) < 48:
        return False
    # Check the full width for faint horizontal strokes even near the top or bottom.
    if np.any((patch < paper - 8).sum(axis=1) >= 0.3 * w):
        return False
    # Keep isolated vertical strokes near the rim, including a narrow numeral.
    faint = (patch < paper - 8).astype(np.uint8)
    for x, y, width, height, _ in cv2.connectedComponentsWithStats(faint)[2][1:]:
        if height >= 0.3 * h and y > 0 and y + height < h:
            return False
        if height >= 0.75 * h and x > 0 and x + width < w:
            return False
    # Protect thinner strokes in the interior, clear of adjacent columns and rulings.
    core = patch[h // 6 : h - h // 6, w // 6 : w - w // 6]
    dark = (core < paper - 16).astype(np.uint8)
    stats = cv2.connectedComponentsWithStats(dark)[2][1:]
    if np.any(stats[:, 2:4] >= 0.12 * min(w, h)):
        return False
    return not np.any((core < paper - 8).sum(axis=0) >= 0.3 * h)


def resolve_roles(cuts, pitch, image, layout=None):
    """Refine fold, paired-gloss and end-of-column decisions in source coordinates."""
    _fold_strip(cuts, layout, image, pitch)
    heads = [c for c in cuts if c["role"] == "headword" and c["review"] is None]
    glosses = [c for c in cuts if c["role"] == "gloss" and c["review"] is None]
    if not heads or not glosses:
        return
    tree = cKDTree([_center(c) for c in glosses])
    pairs = []
    blanks = []
    for head in heads:
        x, y = _center(head)
        nearby = [glosses[i] for i in tree.query_ball_point([x, y], 2 * pitch)]
        pair = _pair(head, nearby, pitch, image)
        if pair:
            pairs.append((head, pair))
            continue
        # An odd gloss count can leave the last left-hand cell empty before a large entry.
        above = [
            g
            for g in nearby
            if 0.75 * pitch < y - _center(g)[1] < 1.6 * pitch and abs(_center(g)[0] - x) < 0.75 * pitch
        ]
        if len(above) != 2:
            continue
        left, right = sorted(above, key=_center)
        u, v = _center(left)
        z, w = _center(right)
        if (
            u < x < z
            and 0.7 * pitch < z - u < 1.3 * pitch
            and abs(v - w) < 0.25 * pitch
            and left["joint_score"] < 0.65
            and _blank_slot(image, left, right)
        ):
            blanks.append(left)
    for left in blanks:
        left["review"] = "blank"
    for head, pair in pairs:
        if all(g["review"] is None for g in pair):
            head["review"] = "overlap"
