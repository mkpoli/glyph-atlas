"""Review non-body ink and unfilled half rows in printed dictionaries."""

import cv2
import numpy as np
from scipy.spatial import cKDTree

from .columns import _center, relabel
from .roles import _core, _isolated_stroke, _small_stroke


def _outer_rule(page, box):
    """A heavy outer rail stays in the same band above and below a break."""
    x, y, r, b = box
    h, w = b - y, r - x
    if min(x, page.shape[1] - r) > w // 2 or y < h or b + h > len(page):
        return False
    strip = page[y - h : b + h, x:r]
    _, ink = cv2.threshold(strip, 0, 1, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    above, middle, below = ink.reshape(3, h, w).mean(axis=1)
    rail = (above > 0.7) & (below > 0.7) & (middle > 0.5)
    cols = np.flatnonzero(rail)
    if len(cols) < 0.18 * w or np.ptp(cols) > 1.2 * len(cols):
        return False
    margin = round(0.05 * w)
    rest = ink[h : 2 * h].copy()
    rest[:, max(0, cols[0] - margin) : cols[-1] + margin + 1] = 0
    if rest.mean() >= 0.025:
        return False
    # A second thin rail can flank the frame. Protect any independent strokes.
    for span in (slice(0, max(0, cols[0] - margin)), slice(cols[-1] + margin + 1, w)):
        side = strip[h : 2 * h, span]
        supported = np.maximum(above[span], below[span]) > 0.4
        if not side.size:
            continue
        paper = int(np.median(side))
        delta = int(np.clip(4 * np.median(cv2.absdiff(side, paper)), 2, 24))
        if _line(side) or _line(side.T, supported):
            return False
        components = cv2.connectedComponentsWithStats((side < paper - delta).astype(np.uint8))[2]
        for l, _, width, _, area in components[1:]:
            if not supported[l : l + width].any() and (width >= 0.25 * side.shape[1] or area >= 0.01 * h * w):
                return False
    return True


def _marginalia(cuts, image, frame):
    """Check for predominantly red ink in the exterior of the layout mask."""
    rows, cols = frame.shape
    # Close narrow gaps before tracing the exterior from a padded edge.
    body = np.pad((frame >= 0.5).astype(np.uint8), 1)
    outside = 1 - cv2.morphologyEx(body, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8), borderValue=0)
    cv2.floodFill(outside, None, (0, 0), 2)
    for c in cuts:
        if c["role"] not in ("gloss", "headword"):
            continue
        x, y = _center(c)
        row, col = int(y * rows / image.height), int(x * cols / image.width)
        if outside[row + 1, col + 1] != 2:
            continue
        rgb = np.asarray(image.crop(c["box"]).convert("RGB"))
        green = _core(rgb[:, :, 1])
        pigment = _core(rgb[:, :, 0]).astype(np.int16) - green
        ink = green < int(np.median(green)) - 24
        # Warm paper can already exceed the absolute red threshold.
        red = max(35, np.median(pigment[~ink]) + 8)
        if ink.mean() < 0.025 or (pigment[ink] > red).mean() < 0.60:
            continue
        relabel(c, "other_text")
        if not c["review"]:
            c["review"] = "non_body"


def _line(view, supported=None):
    """Look for a thin stroke with lighter paper on both sides."""
    h, w = view.shape
    for width in range(1, min(h - 1, max(4, h // 16))):
        edges = np.minimum(view[: -width - 1], view[width + 1 :])
        stroke = np.maximum(view[1:-width], view[width:-1])
        strong = (cv2.subtract(edges, stroke) >= 4).sum(axis=1) >= 0.42 * w
        if width == 1:
            # Uneven paper can obscure one side of a one-pixel stroke.
            contrast = view[:-2].astype(np.int16) + view[2:] - 2 * view[1:-1].astype(np.int16)
            strong |= (contrast >= 8).sum(axis=1) >= 0.55 * w
        if supported is not None:
            strong &= ~supported[1:-width]
        if strong.any():
            return True
    return False


def _empty_half(page, left, right):
    """Use the printed half of the row as a local contrast reference."""
    x, y, r, b = left
    patch = page[y:b, x:r]
    h, w = patch.shape
    dy, dx = round(0.18 * h), round(0.18 * w)
    core = patch[dy:-dy, dx:-dx]
    paper = int(np.median(core))
    if paper < 90 or (core < paper - 32).mean() > 0.04:
        return False
    l, t, u, v = right
    other = page[t:v, l:u]
    dark, light = np.percentile(other, [3, 80])
    if paper - dark < 40 or abs(paper - light) > 24:
        return False
    threshold = dark + 0.35 * (paper - dark)
    if (core < threshold).mean() >= 0.015 or _small_stroke(patch, paper):
        return False
    if np.ptp(np.percentile(core, [5, 95])) <= 2 and _isolated_stroke(patch < paper - 3):
        return False
    # A separate stroke above or below the inset can be the only ink in 一.
    ink = (patch < min(threshold + 15, paper - 24)).astype(np.uint8)
    # A broken line can consist of shorter fragments on adjacent rows.
    band = cv2.dilate((patch < paper - 24).astype(np.uint8), np.ones((3, 1), np.uint8))
    if band[h // 5 : -(h // 5), dx:-dx].sum(axis=1).max() >= 0.28 * w:
        return False
    for l, t, width, height, _ in cv2.connectedComponentsWithStats(ink)[2][1:]:
        if t > 0 and t + height < h and width >= 0.2 * w:
            return False
        if l >= dx and l + width < w and height >= 0.25 * h:
            return False

    # Only discount vertical ink where the column rule continues outside.
    supported = np.zeros(core.shape[1], dtype=bool)
    for col in range(dx, round(0.28 * w)):
        band = page[:, x + col - 2 : x + col + 3]
        for outside in (band[max(0, y - h) : y], band[b : b + h]):
            if (outside < paper - 4).any(axis=1).sum() >= 0.3 * h:
                supported[col - dx] = True
    return not _line(core) and not _line(core.T, supported)


def _bleached_title(patch):
    """A damaged bilevel heading can leave only short fragments along its edges."""
    h, w = patch.shape
    if min(h, w) < 24 or np.any((patch != 0) & (patch != 255)):
        return False
    ink = patch == 0
    if ink.mean() >= 0.015 or ink[h // 5 : -(h // 5), w // 5 : -(w // 5)].any():
        return False
    stats = cv2.connectedComponentsWithStats(ink.astype(np.uint8))[2][1:]
    # Keep a solitary dot or an interrupted line on one side of the crop.
    return (
        len(stats) >= 2
        and np.ptp(stats[:, 0]) >= 0.5 * w
        and not np.any(stats[:, 2:4] >= 0.15 * np.array([w, h]))
    )


def review_margins(cuts, pitch, image, layout):
    """Keep original detections and roles available for review."""
    page = np.asarray(image.convert("L"))
    frame = None if layout is None else np.asarray(layout["frame"])
    if frame is not None and (frame > 0.5).any():
        _marginalia(cuts, image, frame)
    active = []
    for c in cuts:
        if c["review"]:
            continue
        if c["role"] == "heading" and c["joint_score"] < 0.5:
            x, y, r, b = c["box"]
            if _bleached_title(page[y:b, x:r]):
                c["review"] = "blank"
        if c["role"] not in ("gloss", "headword"):
            continue
        if c["role"] == "gloss" and _outer_rule(page, c["box"]):
            relabel(c, "mark")
            c["review"] = "non_body"
        else:
            active.append(c)
    if len(active) < 2:
        return
    centers = np.array([_center(c) for c in active]) / pitch
    tree = cKDTree(centers)
    for i, left in enumerate(active):
        x, y, r, b = left["box"]
        if left["role"] != "gloss" or min(r - x, b - y) < 24 or max(r - x, b - y) > 1.6 * pitch:
            continue
        cx, cy = centers[i]
        matches = tree.query_ball_point((cx + 1, cy), 0.32)
        if len(matches) != 1:
            continue
        right = active[matches[0]]
        if right["role"] != "gloss":
            continue
        # The left half of an odd final row precedes a full-width entry or ends the column.
        below = tree.query_ball_point((cx + 0.5, cy + 1.2), 0.85)
        if below and not any(active[j]["role"] == "headword" for j in below):
            continue
        if _empty_half(page, left["box"], right["box"]):
            left["review"] = "blank"
