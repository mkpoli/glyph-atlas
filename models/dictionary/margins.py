"""Review non-body ink and unfilled half rows in printed dictionaries."""

from functools import cache
from itertools import pairwise
from pathlib import Path

import cv2
import numpy as np
from PIL import Image
from scipy.spatial import cKDTree

from glyph_atlas.dictionary_separators import has_headword_separator, separates_heading

from .columns import _center, _glyph_mask, relabel
from .roles import _area, _core, _intersection, _isolated_stroke, _small_stroke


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
    # One layout cell of uncertainty at the edge of a soft frame. Only
    # strongly red writing qualifies in that band.
    near = cv2.dilate((outside[1:-1, 1:-1] == 2).astype(np.uint8), np.ones((3, 3), np.uint8))
    for c in cuts:
        if c["role"] not in ("gloss", "headword"):
            continue
        x, y = _center(c)
        row, col = int(y * rows / image.height), int(x * cols / image.width)
        exterior = outside[row + 1, col + 1] == 2
        if not exterior and (frame[row, col] >= 0.7 or not near[row, col]):
            continue
        rgb = np.asarray(image.crop(c["box"]).convert("RGB"))
        green = _core(rgb[:, :, 1])
        pigment = _core(rgb[:, :, 0]).astype(np.int16) - green
        ink = green < int(np.median(green)) - 24
        # Warm paper can already exceed the absolute red threshold.
        red = max(35, np.median(pigment[~ink]) + 8)
        if ink.mean() < 0.025 or (pigment[ink] > red).mean() < (0.60 if exterior else 0.80):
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
    if not other.size:
        return False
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


def _faint_marks(page, cell, middle, free):
    """Find strokes and dots darker than the grain of the cell's own paper.

    Averaging along a stroke suppresses grain. The spread above the median measures
    the grain, because ink only darkens the paper."""
    left, top, right, bottom = cell
    gray = page[top:bottom, left:right].astype(np.float32)
    h, w = gray.shape
    dx = round(0.28 * w)

    def darker(width, height):
        mean = cv2.blur(gray, (width, height))
        paper = np.median(mean[middle])
        return (mean < 2 * paper - np.percentile(mean[middle], 95) - 3).astype(np.uint8)

    flat = cv2.dilate(darker(max(5, round(0.12 * w)), 1), np.ones((3, 1), np.uint8))
    # Opening separates a stroke from a column rule which it touches.
    opened = cv2.morphologyEx(flat, cv2.MORPH_OPEN, np.ones((1, round(0.3 * w)), np.uint8))
    for mask in (flat, opened):
        for x, y, width, height, _ in cv2.connectedComponentsWithStats(mask)[2][1:]:
            inside = y > 0 and y + height < h and x + width > dx and x < w - dx
            if inside and width >= 0.3 * w and height <= 0.3 * h:
                return True
    tall = cv2.dilate(darker(1, max(5, round(0.12 * h))), np.ones((1, 3), np.uint8))
    side = round(0.15 * w)
    tall[:, :side] = tall[:, w - side :] = 0
    for x, y, width, height, _ in cv2.connectedComponentsWithStats(tall)[2][1:]:
        if height < 0.3 * h or width > 0.3 * w or free[y : y + height, x : x + width].mean() <= 0.5:
            continue
        # Off center, a column rule also continues above and below the cell.
        if x + width <= dx or x >= w - dx:
            strip = page[max(0, top - h) : bottom + h, left + x : left + x + width]
            outside = np.concatenate([strip[: min(top, h)], strip[min(top, h) + h :]])
            limit = np.median(gray[middle]) - 8
            if (outside < limit).any(axis=1).sum() >= 0.6 * h:
                continue
        return True
    _, labels, stats, _ = cv2.connectedComponentsWithStats(darker(3, 3))
    for label, (x, y, width, height, area) in enumerate(stats[1:], 1):
        inside = x > 0 and y > 0 and x + width < w and y + height < h
        if inside and area >= max(6, 0.004 * w * h) and (middle & (labels == label)).sum() >= 0.6 * area:
            return True
    return False


def _side_dot(page, cell, ink, free):
    """Find a solid dot beside the middle of the cell which is no part of a broken column rule."""
    left, top, right, bottom = cell
    h, w = ink.shape
    paper = float(np.median(page[top:bottom, left:right]))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink.astype(np.uint8))
    for label, (x, y, width, height, area) in enumerate(stats[1:], 1):
        inside = x > 0 and y > 0 and x + width < w and y + height < h
        # A long thin piece belongs to a rule or stem.
        if height > 3 * width:
            continue
        if not inside or area < max(6, 0.004 * w * h) or (free & (labels == label)).sum() <= 0.5 * area:
            continue
        strip = page[max(0, top - h) : bottom + h, left + x : left + x + width]
        start = min(top, h) + y
        dot = int(strip[start : start + height].min())
        limit = min(dot + 48, (dot + paper) / 2)
        rows = (strip < limit).any(axis=1)
        # A column rule continues both above and below, unlike the foot of a neighbor.
        if min(rows[: start - 1].sum(), rows[start + height + 1 :].sum()) < 0.3 * h:
            return True
    return False


def _spare_cell(page, cell, right, others):
    """Find a cell whose middle holds no ink, whatever its neighbors push over its edges.

    `others` are the remaining accepted boxes. Ink below them belongs to their characters,
    except for a flat stroke, which can be 一 under the box of the character above."""
    x, y, r, b = cell
    patch = page[y:b, x:r].astype(np.int16)
    h, w = patch.shape
    l, t, u, v = right
    other = page[t:v, l:u]
    if min(h, w) < 16 or not other.size:
        return False
    dark, light = np.percentile(other, [3, 80])
    dy, dx = round(0.12 * h), round(0.28 * w)
    free = np.ones((h, w), dtype=bool)
    for l, t, u, v in others:
        free[max(0, t - y) : max(0, v - y), max(0, l - x) : max(0, u - x)] = False
    middle = np.zeros((h, w), dtype=bool)
    middle[dy : h - dy, dx : w - dx] = True
    paper = np.percentile(patch[middle], 75)
    middle &= free
    if middle.sum() < 0.2 * h * w:
        return False
    if paper < 90 or paper - dark < 40 or abs(paper - light) > 24:
        return False
    # A worn 一 can be a few specks close to the character above.
    specks = patch < dark + 0.55 * (paper - dark)
    dy = round(0.04 * h)
    if (specks & free)[dy : h - dy, dx : w - dx].sum() >= max(4, 0.001 * h * w):
        return False
    if _side_dot(page, cell, specks, free):
        return False
    # Opening along the row separates a flat stroke from ink which crosses or touches it.
    ink = (patch < dark + 0.6 * (paper - dark)).astype(np.uint8)
    ink = cv2.dilate(ink, np.ones((3, 1), np.uint8))
    ink = cv2.morphologyEx(ink, cv2.MORPH_CLOSE, np.ones((1, 3), np.uint8))
    ink = cv2.morphologyEx(ink, cv2.MORPH_OPEN, np.ones((1, round(0.4 * w)), np.uint8))
    for _, t, _, height, _ in cv2.connectedComponentsWithStats(ink)[2][1:]:
        if t > 0 and t + height < h:
            return False
    return not _faint_marks(page, cell, middle, free)


def _review_spare_cells(active, pitch, page):
    """Send the unprinted last cell of a note with an odd number of characters to review.

    The detector completes the pair beside the last printed character. The cell follows the
    left lane and stands above a headword or at the end of the column."""
    centers = np.array([_center(c) for c in active]) / pitch
    tree = cKDTree(centers)
    spare = []
    for i, left in enumerate(active):
        if left["role"] != "gloss" or left["review"] or left["joint_score"] >= 0.75:
            continue
        cx, cy = centers[i]
        rights = [
            j
            for j in tree.query_ball_point((cx + 1, cy), 0.55)
            if active[j]["role"] == "gloss" and abs(centers[j, 0] - cx - 1) < 0.32
        ]
        if not rights:
            continue
        below = tree.query_ball_point((cx + 0.5, cy + 1.2), 0.85)
        if below and not any(active[j]["role"] == "headword" for j in below):
            continue
        lane = tree.query_ball_point((cx, cy + 1), 0.35)
        if any(active[j]["role"] == "gloss" and abs(centers[j, 0] - cx) < 0.3 for j in lane):
            continue
        right = min(rights, key=lambda j: abs(centers[j, 1] - cy))
        others = [active[j]["box"] for j in tree.query_ball_point((cx, cy), 2.2) if j != i]
        if _spare_cell(page, left["box"], active[right]["box"], others):
            spare.append(left)
    for left in spare:
        left["review"] = "blank"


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


def _fish_tail_rows(view, x, pitch):
    """Find the dark wedge on the exterior side of a printed boundary."""
    h = len(view)
    span = round(1.5 * pitch)
    band = view[h // 4 : 4 * h // 5]
    paper = np.percentile(band[:, x : x + span], 85)
    # A uniformly shaded column lacks the persistent vertical edge
    # of the leaf. Measure the transition independently of the type.
    profile = np.median(band[:, x - span : x], axis=0)
    if np.median(profile) > 0.8 * paper or np.ptp(profile) < 0.2 * paper:
        return np.empty(0)
    strip = view[round(0.23 * h) : round(0.40 * h), x - round(0.8 * pitch) : x]
    if len(strip) < 2 * pitch:
        return np.empty(0)
    # A fish-tail starts with a dark block after a clear vertical gap.
    # Compare with the darkest point of the preceding pitch on each line.
    block = cv2.blur(strip, (max(1, round(pitch * 0.26)), max(1, round(pitch * 0.16))))
    gap = round(pitch)
    preceding = cv2.erode(block, np.ones((gap, 1), np.uint8), anchor=(0, gap - 1))
    lead = round(0.22 * pitch)
    dark = (block[gap + lead :] < 0.8 * preceding[gap:-lead]).sum(axis=1) >= 0.16 * pitch
    return np.flatnonzero(dark) + round(0.23 * h) + gap + lead


def _outer_folds(active, page, pitch):
    """Find narrow running text beside the outermost well-populated columns."""
    h, w = page.shape
    if pitch < 8 or len(active) < 2:
        return
    bounds = np.array([c["box"] for c in active])
    left, top, right, bottom = bounds.T
    # Sum heights over horizontal intervals without rasterizing all the boxes.
    coverage = np.zeros(w + 1)
    np.add.at(coverage, left, bottom - top)
    np.add.at(coverage, right, top - bottom)
    body = np.flatnonzero(coverage.cumsum() > 0.44 * h)
    if not body.size or body[-1] - body[0] < w / 2:
        return
    for edge, direction in ((body[0], -1), (body[-1] + 1, 1)):
        distances = direction * ((left + right) / 2 - edge) / pitch
        group = [active[i] for i in np.flatnonzero(distances > 0.05)]
        if not group or distances.max() > 1.4 or len(group) > 0.3 * h / pitch:
            continue
        if any(c["role"] == "headword" and c["joint_score"] >= 0.5 for c in group):
            continue
        if not any(c["role"] == "gloss" and 0.28 * h < _center(c)[1] < 0.41 * h for c in group):
            continue
        # In photographs the turned leaf or stack of page edges is darker
        # than the paper inside the frame. Protect short columns on flat paper.
        view = page if direction == -1 else page[:, ::-1]
        x = edge if direction == -1 else w - edge
        gap, span = round(pitch), round(1.5 * pitch)
        if x < span:
            continue
        rows = _fish_tail_rows(view, x, pitch)
        if not any((abs(rows - _center(c)[1]) < 1.5 * pitch).any() for c in group):
            continue
        # Skew and short final columns can move the page edge. Confirm
        # both the shadow and adjacent body type again at each candidate.
        inner = (distances < 0) & (distances > -1.7) & (bottom - top < 2.5 * pitch)
        for c in group:
            y = round(_center(c)[1])
            if not np.any(inner & (abs((top + bottom) / 2 - y) < 1.8 * pitch)):
                continue
            local = view[max(0, y - gap) : y + gap]
            if np.median(local[:, x - span : x]) > 0.85 * np.percentile(local[:, x : x + span], 85):
                continue
            # The cut itself must straddle the page edge. A horizontal
            # stroke on shaded paper cannot establish a vertical boundary.
            l, t, r, b = c["box"]
            inset = round((r - l) / 8)
            patch = page[max(0, t - gap) : b + gap, l + inset : r - inset]
            profile = np.median(patch, axis=0)
            if np.ptp(profile) <= 0.15 * profile.max():
                continue
            relabel(c, "banxin")
            c["review"] = "banxin"


def _title_gap(image, x, y, pitch):
    """Require clear paper between two printed column rules."""
    if y < 0 or y + 2 * pitch > image.height or min(x, image.width - x) < 1.5 * pitch:
        return False
    box = (round(x - 1.5 * pitch), round(y), round(x + 1.5 * pitch), round(y + 2 * pitch))
    gray = np.asarray(image.crop(box).convert("L"))
    ink = gray < np.median(gray) - 24
    margin = round(0.8 * pitch)
    return (
        ink[:, margin:-margin].mean() < 0.01
        and ink[:, :margin].mean(axis=0).max() >= 0.4
        and ink[:, -margin:].mean(axis=0).max() >= 0.4
    )


def _title_seven(mask):
    """A single rising bar crosses the stem of 七 above a rightward foot."""
    if cv2.connectedComponents(mask)[0] != 2:
        return False
    # On the normalized 40px glyph, sample beyond the stem on both sides.
    left = np.flatnonzero(mask[:, :10].any(axis=1))
    right = np.flatnonzero(mask[:, 26:].any(axis=1))
    if not len(left) or left[-1] - left[0] > 10:
        return False
    bands = np.split(right, np.flatnonzero(np.diff(right) > 1) + 1)
    if len(bands) != 2:
        return False
    arm, foot = bands
    return (
        10 <= arm.mean() <= 21
        and arm.mean() + 4 <= left.mean() <= 30
        and foot[0] >= 28
        and mask[arm, 34:].any()
        and mask[foot, 22:31].all(axis=1).any()
    )


@cache
def _printed_forms(filename):
    """Each 40px panel averages ink masks from other 四庫 titles."""
    with Image.open(Path(__file__).with_name(filename)) as strip:
        masks = np.hsplit(np.asarray(strip.convert("L"), dtype=np.float32), strip.width // 40)
    return tuple(cv2.GaussianBlur(mask, (5, 5), 1.1) for mask in masks)


def _matches_print(mask, forms):
    if not np.ptp(mask):
        return False
    # Allow a three-pixel shift in the 40px glyph without stretching narrow strokes.
    padded = np.pad(cv2.GaussianBlur(mask.astype(np.float32), (5, 5), 1.1), 3)
    return any(cv2.matchTemplate(padded, template, cv2.TM_CCOEFF_NORMED).max() >= 0.8 for template in forms)


def _sparse_numeral(mask):
    """Recognize horizontal bars, 十 or 七 in a sparse number."""
    rows, cols = mask.mean(axis=1), mask.mean(axis=0)
    if mask.mean() > 0.24:
        return False
    if cols[14:26].max() >= 0.7 and _title_seven(mask):
        return True
    if rows[5:-5].max() < 0.55:
        return False
    if cols.max() < 0.48:
        stats = cv2.connectedComponentsWithStats(mask)[2][1:]
        bars = [(w, h) for _, _, w, h, area in stats if area >= 8]
        return 1 <= len(bars) <= 3 and all(w >= 2 * h for w, h in bars)
    if cols[10:30].max() < 0.7:
        return False
    # A 十 has little ink outside the two principal strokes.
    y, x = rows.argmax(), cols.argmax()
    rest = mask.copy()
    rest[max(0, y - 5) : y + 6] = 0
    rest[:, max(0, x - 5) : x + 6] = 0
    return rest.sum() < 0.08 * mask.sum()


def _title_numeral(mask):
    return _sparse_numeral(mask) or _matches_print(mask, _printed_forms("rhyme-numerals.png"))


def _rhyme_title(column, head, pitch, image):
    """Find an indented title like 十九隱 with a short right-hand annotation."""
    if not 3 <= len(column) <= 8:
        return False
    column.sort(key=lambda c: _center(c)[1])
    n = column.index(head)
    notes = column[n + 1 :]
    if not 1 <= n <= 3 or not 1 <= len(notes) <= 4:
        return False
    x, _ = _center(head)
    top, bottom = column[0]["box"][1], column[-1]["box"][3]
    if not 0.16 * image.height <= top <= 0.30 * image.height or bottom > 0.62 * image.height:
        return False
    for c in column[: n + 1]:
        if c["role"] not in ("heading", "gloss", "headword"):
            return False
        if abs(_center(c)[0] - x) > 0.28 * pitch or c["box"][2] - c["box"][0] < 1.3 * pitch:
            return False
    if len(notes) == 1 and notes[0]["role"] != "heading":
        return False
    for c in notes:
        if c["role"] not in ("heading", "gloss") or c["box"][2] - c["box"][0] > 1.35 * pitch:
            return False
        if not 0.2 * pitch < _center(c)[0] - x < 0.65 * pitch:
            return False
    # A low-confidence numeral or annotation may leave a single gap.
    gaps = np.diff([_center(c)[1] for c in column])
    if gaps.min() < 0.75 * pitch or gaps.max() > 3 * pitch:
        return False
    # A missed left-hand gloss must not make a body pair look like 獨用.
    start = head["box"][3] + round(0.08 * pitch)
    if start >= bottom:
        return False
    lane = image.crop((round(x - 0.72 * pitch), start, round(x - 0.17 * pitch), bottom))
    gray = np.asarray(lane.convert("L"))
    if (gray < np.median(gray) - 24).mean() > 0.01:
        return False
    if not (
        _title_gap(image, x, top - 2.4 * pitch, pitch) and _title_gap(image, x, bottom + 1.5 * pitch, pitch)
    ):
        return False
    if any(has_headword_separator(image, c["box"], pitch) for c in column[: n + 1]):
        return False
    return any(_title_numeral(_glyph_mask(image, c)) for c in column[:n])


def _title_views(candidates, pitch):
    """Require a unique page reading and one corroborating crop."""
    primary = [c for c in candidates if c.get("view") == "page"]
    secondary = [c for c in candidates if c.get("view") in ("leaf", "reduced")]
    if len(primary) != 1 or len(secondary) != 1:
        return None
    page, other = primary[0], secondary[0]
    if any(abs(a - b) > 0.12 * pitch for a, b in zip(page["box"], other["box"], strict=True)):
        return None
    return page, other


def _title_ending(column, head, cuts, pitch, image):
    """Complete a right-hand 同用 note only from two existing gloss readings."""
    if len(column) - column.index(head) - 1 not in (2, 3):
        return None
    last = column[-1]
    l, t, r, b = last["box"]
    x, y = _center(last)
    next_y = y + (b - t)
    candidates = [
        c
        for c in cuts
        if c["review"] == "low_confidence"
        and abs(_center(c)[0] - x) < 0.2 * pitch
        and abs(_center(c)[1] - next_y) < 0.3 * pitch
    ]
    pair = _title_views(candidates, pitch)
    if not pair or any(c["role"] != "gloss" for c in pair):
        return None
    scores = [c.get("score", 0) for c in pair]
    if min(scores) < 0.55 or max(scores) < 0.75:
        return None
    cut = pair[0]
    left, top, right, bottom = cut["box"]
    if max(abs(left - l), abs(right - r), abs(top - b), abs(bottom - top - (b - t))) > 0.2 * pitch:
        return None
    # Leave the ending in review if any competing box reaches its interior.
    pad = 0.15 * pitch
    interior = (left + pad, top + pad, right - pad, bottom - pad)
    if any(_area(_intersection(c["box"], interior)) for c in cuts if c is not cut and c is not pair[1]):
        return None
    # The outer frames look alike. Only 用 has a long central stem.
    tong, yong = _printed_forms("rhyme-ending.png")
    prefix = _glyph_mask(image, last)
    if prefix[:, 13:27].mean(axis=0).max() >= 0.55 or not _matches_print(prefix, (tong,)):
        return None
    for c in pair:
        mask = _glyph_mask(image, c)
        if mask[:, 13:27].mean(axis=0).max() < 0.6 or not _matches_print(mask, (yong,)):
            return None
    if has_headword_separator(image, cut["box"], pitch):
        return None
    # Recheck the left lane and trailing whitespace with the proposed ending.
    return cut if _rhyme_title([*column, cut], head, pitch, image) else None


def _title_gap_candidates(column, cuts, pitch, image):
    """Recover a missing interior title cell only when both views locate it."""
    for above, below in pairwise(column):
        x, y = _center(below)
        gap = y - _center(above)[1]
        if gap < 2.1 * pitch:
            continue
        # A missing number follows the title axis. A missing annotation
        # shares the right-hand lane with the following character.
        candidates = [
            c
            for c in cuts
            if c["review"] == "low_confidence"
            and c["role"] in ("headword", "gloss", "heading")
            and c.get("score", 0) >= 0.6
            and abs(_center(c)[0] - x) < 0.2 * pitch
            and abs(_center(c)[1] - (y - gap / 2)) < 0.2 * pitch
        ]
        pair = _title_views(candidates, pitch)
        if not pair:
            continue
        cut = pair[0]
        l, t, r, b = cut["box"]
        if max(abs(t - above["box"][3]), abs(b - below["box"][1])) > 0.2 * pitch:
            continue
        if max(abs(l - below["box"][0]), abs(r - below["box"][2])) > 0.25 * pitch:
            continue
        if _glyph_mask(image, cut).mean() < 0.1:
            continue
        yield cut


def _under_top_rule(image, number, head, pitch):
    """Check the top rail and the paper where the two cells meet."""
    x, _ = _center(number)
    l, t, r, b = number["box"]
    # The rail continues past both column edges, unlike a stroke of 一.
    span = round(1.25 * pitch)
    if min(x, image.width - x) < span or t < 1:
        return False
    top = max(0, t - max(1, round(0.75 * pitch)))
    strip = image.crop((round(x) - span, top, round(x) + span, t))
    gray = np.asarray(strip.convert("L"))
    if (gray < np.median(gray) - 24).mean(axis=1).max() < 0.9:
        return False
    # Reject unboxed commentary or ink crossing the shared boundary.
    start, end = sorted((b, head["box"][1]))
    pad = max(1, round(0.03 * pitch))
    l, r = min(l, head["box"][0]), max(r, head["box"][2])
    joint = np.asarray(image.crop((l, start - pad, r, end + pad)).convert("L"))
    paper = np.median(joint)
    return paper >= np.median(gray) - 24 and (joint < paper - 24).mean() < 0.01


def _uncircled_prefix(column, head, cuts, pitch, image):
    """Recognize a lone section number in a run like 三鍾 followed by paired glosses."""
    if len(column) < 4:
        return False
    number, entry, *row = sorted(column, key=lambda c: _center(c)[1])[:4]
    if entry is not head or number.get("view") != "page":
        return False
    x, _ = _center(head)
    if abs(_center(number)[0] - x) > 0.2 * pitch:
        return False
    for c in (number, head):
        l, t, r, b = c["box"]
        if r - l < 1.32 * pitch or not pitch <= b - t <= 2 * pitch:
            return False
    if abs(number["box"][3] - head["box"][1]) > 0.2 * pitch:
        return False
    # A numeral entry has its own glosses. Here both lanes start under the
    # next full-width character, with no intervening text or separator.
    for c, side in zip(sorted(row, key=lambda c: _center(c)[0]), (-1, 1), strict=True):
        if c["role"] != "gloss" or not 0.2 * pitch < side * (_center(c)[0] - x) < 0.75 * pitch:
            return False
        if abs(c["box"][1] - head["box"][3]) > 0.25 * pitch:
            return False
    if any(has_headword_separator(image, c["box"], pitch) for c in (number, head)):
        return False
    if not _title_numeral(_glyph_mask(image, number)) or _title_numeral(_glyph_mask(image, head)):
        return False
    if not _under_top_rule(image, number, head, pitch):
        return False
    # A numeral can itself be a dictionary entry. Require a competing gloss
    # for this exact box on the page and in a second view.
    votes = [
        c
        for c in cuts
        if c["review"] == "overlap"
        and all(abs(a - b) <= 0.15 * pitch for a, b in zip(c["box"], number["box"], strict=True))
    ]
    pair = _title_views(votes, pitch)
    if not pair or any(c["role"] != "gloss" for c in pair):
        return False
    return min(head["joint_score"], pair[1]["joint_score"]) >= max(0.5, number["joint_score"] + 0.1)


def _section_headings(cuts, pitch, image):
    """Recognize isolated title columns and numbers above the first entry."""
    active = [c for c in cuts if not c["review"]]
    if len(active) < 2:
        return
    centers = np.array([_center(c) for c in active]) / pitch
    tree = cKDTree(centers[:, :1])
    for head, (x, y) in zip(active, centers, strict=True):
        if head["role"] != "headword" or y * pitch > 0.45 * image.height:
            continue
        indices = tree.query_ball_point([x], 0.82)
        column = [active[i] for i in indices]
        if _rhyme_title(column, head, pitch, image):
            recovered = list(_title_gap_candidates(column, cuts, pitch, image))
            if any(has_headword_separator(image, c["box"], pitch) for c in recovered):
                continue
            ending = _title_ending(column, head, cuts, pitch, image)
            if ending is not None:
                recovered.append(ending)
            for c in column + recovered:
                if c["review"]:
                    c["previous_review"] = c["review"]
                    c["review"] = None
                if c["role"] != "heading":
                    relabel(c, "heading")
            continue
        above = sorted((i for i in indices if centers[i, 1] < y - 0.4), key=lambda i: centers[i, 1])
        if not above or centers[above[0], 1] * pitch > 0.30 * image.height:
            continue
        if len(above) == 1 and active[above[0]]["role"] == "headword":
            if _uncircled_prefix(column, head, cuts, pitch, image):
                relabel(active[above[0]], "heading")
            continue
        if not any(active[i]["role"] == "gloss" for i in above):
            continue
        rows = []
        for i in above:
            c = active[i]
            l, t, r, b = c["box"]
            if (
                c["role"] not in ("gloss", "heading", "headword")
                or abs(centers[i, 0] - x) > 0.28
                or r - l < 1.32 * pitch
                or b - t > 1.65 * pitch
            ):
                break
            # Duplicate views of the same numeral count as a single row.
            if not rows or centers[i, 1] - centers[rows[-1], 1] > 0.3:
                rows.append(i)
            elif abs(centers[i, 0] - centers[rows[-1], 0]) > 0.2:
                break
            elif c["role"] == "gloss":
                rows[-1] = i
        else:
            if len(rows) > 3 or any(active[i]["role"] not in ("gloss", "heading") for i in rows):
                continue
            gaps = np.diff([centers[i, 1] for i in rows] + [y])
            if min(gaps) < 0.75 or max(gaps) > 2.1:
                continue
            if separates_heading(image, active[rows[-1]]["box"], head["box"], pitch):
                for i in above:
                    if active[i]["role"] != "heading":
                        relabel(active[i], "heading")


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
    _review_spare_cells([c for c in active if not c["review"]], pitch, page)


def review_page_roles(cuts, pitch, image):
    """Resolve page structure after tip recovery so role changes cannot clip strokes."""
    body = [c for c in cuts if not c["review"] and c["role"] in ("gloss", "headword")]
    _outer_folds(body, np.asarray(image.convert("L")), pitch)
    _section_headings(cuts, pitch, image)
