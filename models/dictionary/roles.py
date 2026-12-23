"""Resolve competing dictionary readings without removing detector proposals."""

from itertools import pairwise

import cv2
import numpy as np
from scipy.spatial import cKDTree

from glyph_atlas.dictionary_separators import has_headword_separator, isolated_separator_above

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


def _confirmed_pair(head, row, views, pitch):
    """Require both glosses to beat the whole within one secondary crop."""
    if len(row) != 2 or any(c.get("view") != "page" for c in (head, *row)):
        return False
    if any(g["joint_score"] < 0.5 for g in row):
        return False

    def matches(page, other):
        # Ink recovery can extend the active box after detection.
        box = page.get("detected_box", page["box"])
        return all(abs(x - y) <= 0.15 * pitch for x, y in zip(box, other["box"], strict=True))

    whole = head["joint_score"]
    pair = 0.0
    for view in views:
        # Overlapping leaves at the fold are separate observations.
        scores = [0.0, 0.0]
        for other in view:
            if other["role"] == "headword" and matches(head, other):
                if other["joint_score"] >= 0.6:
                    return False
                whole = max(whole, other["joint_score"])
            if other["role"] != "gloss" or other["review"] != "overlap":
                continue
            if other["joint_score"] < 0.5 or other.get("body_score", 0) < 0.9:
                continue
            for i, gloss in enumerate(row):
                if matches(gloss, other):
                    scores[i] = max(scores[i], other["joint_score"])
                    break
        pair = max(pair, min(scores))
    return pair > whole


def _paper_gap(image, box, row, pitch):
    """Look for an uninterrupted strip of paper between two corroborated glosses."""
    gray = np.asarray(image.crop(box).convert("L"))
    threshold = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[0]
    mid = round(sum(_center(g)[0] for g in row) / 2 - box[0])
    radius = round(0.16 * pitch)
    band = slice(max(0, mid - radius), mid + radius + 1)
    strip = gray[:, band]

    def spans(mask):
        # Four-way paths can bend around strokes but cannot cross diagonal ink.
        stats = cv2.connectedComponentsWithStats(mask.astype(np.uint8), connectivity=4)[2]
        return np.any(stats[1:, cv2.CC_STAT_HEIGHT] == len(strip))

    # Require clearance on both sides of the path. A single missing ink
    # pixel in a horizontal stroke must not split the character.
    width = max(3, round(0.05 * pitch))
    clear = cv2.erode(gray, np.ones((width, width), np.uint8))
    if strip.shape[1] < width or not spans(clear[:, band] > threshold):
        return False
    # Look for faint bridges against the local paper above and below each
    # pixel, even when the global threshold missed the connecting stroke.
    height = 2 * round(0.1 * pitch) + 1
    contrast = cv2.morphologyEx(strip, cv2.MORPH_BLACKHAT, np.ones((height, 1), np.uint8))
    return spans((strip > threshold) & (contrast < 16))


def _covering_glosses(head, glosses, pitch, image, views):
    """Find a stronger row of separate readings covering one wide proposal."""
    box = head["box"]
    l, t, r, b = box
    x, y = _center(head)
    if r - l < 1.6 * pitch:
        return None
    row = []
    for gloss in glosses:
        u, v = _center(gloss)
        if l < u < r and t < v < b and abs(v - y) <= 0.2 * pitch:
            row.append(gloss)
    if len(row) < 2:
        return None
    row.sort(key=_center)
    if not _center(row[0])[0] < x - 0.2 * pitch < x + 0.2 * pitch < _center(row[-1])[0]:
        return None
    centers_y = [_center(g)[1] for g in row]
    if max(centers_y) - min(centers_y) > 0.2 * pitch:
        return None

    clipped = []
    for gloss in row:
        a = gloss["box"]
        if not all(0.55 * pitch <= size <= round(1.5 * pitch) for size in (a[2] - a[0], a[3] - a[1])):
            return None
        part = _intersection(box, a)
        if _area(part) < 0.80 * _area(a):
            return None
        if len(clipped) >= 2 and part[0] < clipped[-2][2]:
            return None
        clipped.append(part)

    # Count shared area once. Duplicate views of one cell cannot outvote a headword.
    covered = sum(map(_area, clipped))
    for left, right in pairwise(clipped):
        common = _area(_intersection(left, right))
        if 3 * common > min(_area(left), _area(right)):
            return None
        covered -= common
    if covered < 0.75 * _area(box) or has_headword_separator(image, box, pitch):
        return None

    stronger = all(g["joint_score"] > head["joint_score"] for g in row)
    joined = _joined_strokes(image, box, row)
    if stronger and not joined:
        return row
    # Apparent joins need stronger glosses in both views and a clear path.
    if joined and (head["joint_score"] >= 0.6 or not stronger):
        return None
    if not _confirmed_pair(head, row, views, pitch):
        return None
    return row if not joined or _paper_gap(image, box, row, pitch) else None


def _glosses_before_separator(head, nearby, heads, tops, pitch, image, views):
    """Check whether a wide proposal extends over the next entry's separator."""
    l, t, r, b = head["box"]
    if head["joint_score"] >= 0.6 or r - l < 1.6 * pitch:
        return None
    row = [g for g in nearby if l < _center(g)[0] < r and t < _center(g)[1] < b]
    if len(row) != 2 or any(g["joint_score"] <= head["joint_score"] for g in row):
        return None
    x = (l + r) / 2
    following = tops.query_ball_point([x, b], 0.25 * pitch)
    if len(following) != 1:
        return None
    entry = heads[following[0]]
    if entry["joint_score"] < 0.6 or not _confirmed_pair(head, row, views, pitch):
        return None
    mark = isolated_separator_above(image, entry["box"], pitch)
    if mark is None or not mark.x < x < mark.x + mark.w:
        return None
    end = mark.y + mark.h // 2
    if not t + pitch < end < b or max(g["box"][3] for g in row) > mark.y + mark.h:
        return None
    # Measure coverage to the ring centre, and check the paper between the
    # two readings only above the arc. Keep every detector box intact.
    upper = dict(head, box=[l, t, r, end])
    if not _covering_glosses(upper, row, pitch, image, ()):
        return None
    return row if _paper_gap(image, [l, t, r, mark.y], row, pitch) else None


def _joined_strokes(image, box, row):
    """Check for a continuous stroke between neighboring gloss centers."""
    l, t, r, b = box
    gray = np.asarray(image.crop(box).convert("L"))
    ink = cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    ink[gray.astype(int) < np.percentile(gray, 85) - 16] = 1
    radius = max(1, round(0.16 * (r - l) / len(row)))
    _, labels, stats, _ = cv2.connectedComponentsWithStats(ink)
    for left, right in pairwise(row):
        mid = round((_center(left)[0] + _center(right)[0]) / 2 - l)
        top = max(t, left["box"][1], right["box"][1]) - t
        bottom = min(b, left["box"][3], right["box"][3]) - t
        for k, (x, start, width, height, _) in enumerate(stats[1:], 1):
            if x > mid - radius or x + width <= mid + radius:
                continue
            # A clipped neighbor may reach into the gap from above or below.
            # Keep a connecting arch if both sides enter the shared row.
            if start == 0 or start + height == b - t:
                inset = (bottom - top) // 6
                shared = labels[top + inset : bottom - inset]
                if not (
                    np.any(shared[:, : mid - radius + 1] == k) and np.any(shared[:, mid + radius :] == k)
                ):
                    continue
            return True
    return False


def _core(mask):
    h, w = mask.shape
    dy, dx = h // 6, w // 6
    return mask[dy : h - dy, dx : w - dx]


def _supported_rows(strip, threshold, span):
    """Look for a collinear run beyond the crop, without padding at page edges."""
    ink = strip < threshold
    # Broken rules can have gaps, but scattered dots provide no support.
    adjacent = (ink[:, 1:] & ink[:, :-1]).sum(axis=1)
    return (ink.sum(axis=1) >= 0.4 * span) & (adjacent >= 0.2 * span)


def _continues(strip, threshold, span):
    return _supported_rows(strip, threshold, span).any()


def _isolated_stroke(ink, first=None, last=None):
    h, w = ink.shape
    for x, y, width, height, _ in cv2.connectedComponentsWithStats(ink.astype(np.uint8))[2][1:]:
        if first is not None and y <= last and y + height > first:
            continue
        if x > 0 and x + width < w and y > 0 and y + height < h and max(width / w, height / h) >= 0.12:
            return True
        if width >= 0.3 * w and y > 0 and y + height < h:
            return True
        if height >= 0.3 * h and x > 0 and x + width < w:
            return True
    return False


def _small_stroke(patch, paper):
    """Protect compact dots and hairlines even on a ruled or shaded cell."""
    # Test the contrast against surrounding paper. Scanned texture can make
    # tiny connected islands which barely differ from their immediate neighbors.
    h, w = patch.shape
    noise = int(np.median(cv2.absdiff(patch, paper)))
    delta = min(8, 3 + 3 * noise)
    faint = patch < paper - delta
    _, labels, stats, _ = cv2.connectedComponentsWithStats(faint.astype(np.uint8))
    for label, (x, y, width, height, area) in enumerate(stats[1:], 1):
        if min(x, y, w - x - width, h - y - height) < 2:
            continue
        extent = max(width / w, height / h)
        dot = area >= max(4, 0.0012 * w * h) and extent < 0.12
        hairline = min(width, height) <= 2 and extent >= 0.3
        if not (dot or hairline):
            continue
        # A broken rule or neighboring stroke can leave little islands along
        # its path. A detached dot has clear paper around its contour.
        if dot and faint[:, x : x + width].sum(axis=0).max() - height >= 0.15 * h:
            continue
        margin = max(2, min(h, w) // 12) if dot else 2
        window = np.s_[max(0, y - margin) : y + height + margin, max(0, x - margin) : x + width + margin]
        region = patch[window]
        component = labels[window] == label
        inside = region[component]
        if hairline and inside.min() < paper - 8:
            continue  # Already visible to the line and frame geometry checks.
        if int(region[~component].min()) - int(inside.max()) > delta:
            return True
    return False


def _edge_rule(page, x, y, ink, threshold, *, allow_corner):
    """Check horizontal lines. Transpose both arrays for vertical lines."""
    h, w = ink.shape
    rows = np.flatnonzero(ink.sum(axis=1) >= 0.75 * w)
    if not len(rows) or rows[-1] - rows[0] > 0.10 * h:
        return False
    first, last = int(rows[0]), int(rows[-1])
    edge = min(first, h - 1 - last)
    if edge > 0.25 * h:
        return False
    band = page[y + first : y + last + 1]
    extended = _continues(band[:, max(0, x - w) : x], threshold, w) or _continues(
        band[:, x + w : x + 2 * w], threshold, w
    )
    if not extended and (edge or not (ink[0].all() or ink[-1].all())):
        return False
    # Ignore one isolated paper speck. A separate stroke near the rim still counts.
    if edge < h // 6 and _core(ink).sum() <= 1:
        patch = page[y : y + h, x : x + w]
        return not _isolated_stroke(ink, first, last) and not _small_stroke(patch, int(np.median(patch)))

    # A padded frame corner can put both rules inside the crop. Require a
    # detached, broken perpendicular trace aligned with a second external rule.
    if not allow_corner or not extended or edge < h // 6:
        return False
    gap = max(1, round(0.05 * h))
    rest = ink.copy()
    rest[first - gap : last + gap + 1] = False
    ys, xs = np.nonzero(rest)
    if not len(xs) or np.ptp(xs) > 0.10 * w or len(np.unique(ys)) > 0.35 * h:
        return False
    if rest[first - gap - 1 : last + gap + 2].any() or np.ptp(ys) < 0.25 * h:
        return False
    stem = page[:, x + xs.min() : x + xs.max() + 1].T
    return _continues(
        stem[:, max(0, y - h) : y] if first > h / 2 else stem[:, y + h : y + 2 * h], threshold, h
    )


def _reaches_rim(band):
    """A rule reaches a crop boundary even when its print breaks in the middle."""
    margin = max(1, len(band) // 12)
    return band[:margin].any(axis=0) | band[-margin:].any(axis=0)


def _detached_rule(page, x, y, ink, threshold):
    """Test a narrow segment that ends inside the box, as on 四庫全書407."""
    h, w = ink.shape
    cols = np.flatnonzero(ink.any(axis=0))
    if cols[-1] - cols[0] + 1 > 0.12 * w:
        return False
    left, right = x + cols[0], x + cols[-1] + 1
    pad = max(2, round(0.08 * w))
    if left < pad or right + pad > page.shape[1]:
        return False

    # Even a thin crossbar can identify the stem of a neighboring 十.
    # Exclude the entire connected stroke when it reaches either flank.
    start = max(0, y - 3 * h)
    region = page[start : y + 4 * h]
    band = region[:, left - pad : right + pad] < threshold
    count, labels = cv2.connectedComponents(band.astype(np.uint8))
    touches = np.zeros(count, dtype=bool)
    touches[labels[:, [0, -1]]] = True
    strip = region[:, left:right].copy()
    strip[touches[labels[:, pad:-pad]]] = 255
    sides = (strip[: y - start][::-1], strip[y - start + h :])
    support = [
        _supported_rows(side[:h].T, threshold, h) & _supported_rows(side[h : 2 * h].T, threshold, h)
        for side in sides
    ]
    if (support[0] & support[1]).any():
        return True

    # A torn outer frame may survive on just one side. Require open
    # margin all the way to the page edge and a run longer than one cell.
    margin = min(x, page.shape[1] - x - w)
    if not w // 2 <= margin <= 3 * w:
        return False
    exterior = region[:, :margin] if margin == x else region[:, -margin:]
    if (exterior < threshold).any():
        return False
    for side, aligned in zip(sides, support, strict=True):
        if aligned.any():
            gaps = np.flatnonzero(np.r_[True, (side >= threshold).all(axis=1), True])
            if np.diff(gaps).max() - 1 > 1.2 * h:
                return True
    return False


def _vertical_rules(page, x, y, ink, threshold, dark_threshold):
    """Follow a column ruling or both rails of a double frame through a damaged print."""
    h, w = ink.shape
    density = ink.sum(axis=0)
    if density.max() < 0.5 * h:
        return False
    # Group the dark columns of each rail, including its less regular edges.
    columns = np.flatnonzero(density >= 0.2 * h)
    groups = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    if len(groups) > 2 or (len(groups) == 2 and any(density[g].max() < 0.6 * h for g in groups)):
        return False
    if len(groups) == 1:
        # Even a single vertical stroke inside a cell can be 丨.
        g = groups[0]
        if len(g) > 0.1 * w:
            return False
        if not _reaches_rim(ink[:, g]).any() or min(g[-1], w - 1 - g[0]) > 0.2 * w:
            return _detached_rule(page, x, y, ink, dark_threshold)
    else:
        # A glyph can have two dense halves. Require distinct straight bands
        # separated by open paper, with at least one narrow ruling.
        thin, thick = sorted(range(2), key=lambda i: len(groups[i]))
        if len(groups[thin]) > 0.12 * w or len(groups[thick]) > 0.3 * w:
            return False
        if groups[1][0] - groups[0][-1] < 0.12 * w:
            return False
    rest = ink.copy()
    through = []
    ends = []
    for g in groups:
        strip = page[:, x + g[0] : x + g[-1] + 1].T
        above = _supported_rows(strip[:, max(0, y - h) : y], threshold, h)
        below = _supported_rows(strip[:, y + h : y + 2 * h], threshold, h)
        # The single ruling can lean across the band. Keep stricter alignment
        # for a double border, where either rail could be part of a character.
        drift = 2 if len(groups) == 1 and min(g[-1], w - 1 - g[0]) < w / 6 else 1
        through.append(any(abs(a - b) <= drift for a in np.flatnonzero(above) for b in np.flatnonzero(below)))
        ends.append(max(above.mean(), below.mean()) >= 0.5)
        # Remove the rail and only the ink directly attached to its edges.
        rest[:, g] = False
        for edge, step in ((g[0], -1), (g[-1], 1)):
            attached = ink[:, edge].copy()
            for delta in range(1, 1 + round(0.03 * w)):
                col = edge + step * delta
                if 0 <= col < w:
                    attached &= ink[:, col]
                    rest[attached, col] = False

    if len(groups) == 1:
        if not through[0]:
            return False
        # Paper texture can leave isolated specks inside the inset.
        core = _core(rest)
        dark = _core(page[y : y + h, x : x + w]) < dark_threshold
        return core.mean() <= 0.01 and (core & dark).sum() <= 1 and not _isolated_stroke(rest)

    # At a torn outer edge a heavy rail may end while its thin partner continues.
    if rest.sum() > 1:
        return False
    return through[thin] and (through[thick] or (ends[thick] and len(groups[thick]) >= 2 * len(groups[thin])))


def _mask_rim(page, x, y, ink, threshold):
    """Mask rulings inside the rim only, allowing for skew and broken print."""
    h, w = ink.shape
    margin = w // 6
    if not margin:
        return
    for start, col, neighbor in ((0, 0, x - 1), (w - margin, -1, x + w)):
        band = ink[:, start : start + margin]
        if not band.any():
            continue
        strip = page[:, x + start : x + start + margin]
        # The last ruling in a column may continue on just one side. Require
        # aligned ink at that end and support outside, allowing for skew.
        dense = band.sum(axis=0) >= 0.2 * h
        if dense.any() and band.any(axis=1).sum() >= 0.3 * h:
            depth = max(1, h // 12)
            for end, outside in (
                (band[:depth], strip[max(0, y - h) : y]),
                (band[-depth:], strip[y + h : y + 2 * h]),
            ):
                cols = np.flatnonzero(dense & end.any(axis=0))
                if not len(cols):
                    continue
                run = outside[:, max(0, cols[0] - 1) : cols[-1] + 2].min(axis=1, keepdims=True)
                if _continues(run.T, threshold, h):
                    # A separate stroke in the same rim still counts.
                    band[:, cols] = False
        # A wide tip from the adjacent cell can lie entirely within the rim.
        # Only remove a component whose cut edge is visibly attached outside.
        if not 0 <= neighbor < page.shape[1]:
            continue
        joins = band[:, col] & (page[y : y + h, neighbor] < threshold)
        if not joins.any():
            continue
        _, labels, stats, _ = cv2.connectedComponentsWithStats(band.astype(np.uint8))
        for label in np.unique(labels[joins, col]):
            if (labels[joins, col] == label).sum() >= 0.3 * stats[label, cv2.CC_STAT_HEIGHT]:
                band[labels == label] = False


def _inkless(page, x, y, ink, threshold):
    """Distinguish paper and clipped neighbor tips from sparse character strokes."""
    h, w = ink.shape
    core = _core(ink)
    if core.sum() > 0.01 * core.size:
        return False
    # Even a small cluster can be 丶. Ignore only disconnected paper specks.
    if core.any():
        if cv2.connectedComponentsWithStats(core.astype(np.uint8))[2][1:, 4].max() >= 3:
            return False
        if core.mean(axis=0).max() >= 0.3 or core.mean(axis=1).max() >= 0.3:
            return False
    if not ink.any():
        return True
    rest = ink.copy()
    _mask_rim(page, x, y, rest, threshold)
    _mask_rim(page.T, y, x, rest.T, threshold)
    # A broken 一 or 丨 can sit entirely in the rim.
    if np.any(rest.sum(axis=1) >= 0.3 * w) or np.any(rest.sum(axis=0) >= 0.3 * h):
        return False
    return not _isolated_stroke(rest)


def _horizontal_frame_rule(page, x, y, ink, threshold):
    """Route broken top/bottom horizontal page-frame strips with open exterior margin to blank review."""
    h, w = ink.shape
    page_h, page_w = page.shape
    ext_x0, ext_x1 = max(0, x - w), min(page_w, x + 2 * w)
    below_start, below_end = min(page_h, y + h + h // 2), min(page_h, y + 3 * h)
    below_blank = (below_end - below_start >= h // 2) and (
        page[below_start:below_end, ext_x0:ext_x1] < threshold
    ).mean() < 0.005
    above_start, above_end = max(0, y - 2 * h), max(0, y - h // 2)
    above_blank = (above_end - above_start >= h // 2) and (
        page[above_start:above_end, ext_x0:ext_x1] < threshold
    ).mean() < 0.005
    if not (below_blank or above_blank):
        return False

    rest = ink.copy()
    _mask_rim(page, x, y, rest, threshold)
    _mask_rim(page.T, y, x, rest.T, threshold)
    # Remove narrow vertical column-ruling stubs near the inner rim that continue into the column
    if rest.any():
        _, labels, stats, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8))
        for lbl, (cx, cy, cw, ch, _) in enumerate(stats[1:], 1):
            if cw > max(6, round(0.12 * w)) or ch > h // 3:
                continue
            near_inner = (below_blank and cy <= 2) or (above_blank and cy + ch >= h - 2)
            if not near_inner:
                continue
            col_band = page[max(0, y - h) : y, x + cx : x + cx + cw] if below_blank else page[
                y + h : min(page_h, y + 2 * h), x + cx : x + cx + cw
            ]
            if col_band.size and _continues(col_band.T, threshold, h):
                rest[labels == lbl] = False
    if not rest.any():
        return True
    _, _, stats, _ = cv2.connectedComponentsWithStats(rest.astype(np.uint8))
    if len(stats) > 1 and int(stats[1:, cv2.CC_STAT_HEIGHT].max()) > max(10, round(0.16 * h)):
        return False
    if rest.mean() > 0.12:
        return False

    x0, x1 = max(0, x - 3 * w), min(page_w, x + 4 * w)
    if x1 - x0 < 3 * w:
        return False
    outside = np.concatenate([page[y : y + h, x0:x], page[y : y + h, x + w : x1]], axis=1)
    # Use _supported_rows (collinear horizontal adjacency) so vertical strokes of neighbor
    # characters (e.g. 馬/若 flanking 一/二) never masquerade as a horizontal frame rail.
    out_ink = outside < threshold
    dil_ink = cv2.dilate(out_ink.astype(np.uint8), np.ones((3, 1), np.uint8)) > 0
    span = outside.shape[1]
    adj = (dil_ink[:, 1:] & dil_ink[:, :-1]).sum(axis=1)
    rail_rows = (dil_ink.sum(axis=1) >= 0.40 * span) & (adj >= 0.32 * span)
    if not rail_rows.any():
        return False
    # Outside flanking rows away from the thin horizontal rail must be mostly open paper
    # (rejects text rows flanked by full-height neighbor characters such as 一/二/三).
    pad_rail = cv2.dilate(rail_rows.astype(np.uint8).reshape(-1, 1), np.ones((9, 1), np.uint8)).ravel() > 0
    clear_mask = pad_rail.copy()
    if below_blank:
        clear_mask[: max(1, h // 6)] = True
    else:
        clear_mask[h - max(1, h // 6) :] = True
    clear_rows = ~clear_mask
    if clear_rows.sum() < max(6, h // 6) or float(out_ink[clear_rows].mean()) > 0.04:
        return False
    # Every interior stroke must belong to the continuing horizontal rail itself;
    # if a detached glyph (e.g. 一/二/文 inside the frame rim) remains after masking rails, keep it active.
    after_rails = rest.copy()
    after_rails[pad_rail, :] = False
    return after_rails.mean() <= 0.005 and not _isolated_stroke(after_rails)


def _review_rules(cuts, page):
    """Review empty body cells independently of role confidence or column layout."""
    dark, light = np.percentile(page[::4, ::4], [1, 85])
    # Scale the faint-stroke threshold to print contrast and use local paper
    # for uneven lighting. Cap it to preserve washed-out strokes on dark prints.
    delta = int(np.clip(round((light - dark) / 12), 3, 8))
    for cut in cuts:
        if cut["role"] not in ("headword", "gloss") or cut["review"] is not None:
            continue
        x, y, r, b = cut["box"]
        patch = page[y:b, x:r]
        if not patch.size:
            continue
        paper = int(np.median(patch))
        # A tight or heavy stroke can occupy more than half the patch and
        # become its median. Bright paper elsewhere in the patch exposes it.
        if paper < 1 or np.count_nonzero(patch > min(255, paper + 2 * delta)) > 0.15 * patch.size:
            continue
        threshold = paper - delta
        ink = patch < threshold
        ruled = min(patch.shape) >= 16
        if _inkless(page, x, y, ink, threshold) or (
            ruled and _vertical_rules(page, x, y, ink, threshold, paper - 16)
        ):
            if not _small_stroke(patch, paper):
                cut["review"] = "blank"
            continue
        # Only the ambiguous padded corner needs a weak detector vote.
        corner = cut["joint_score"] < 0.65
        support = max(paper - 16, int(patch.min()) + 1)
        if ruled and (
            _edge_rule(page, x, y, ink, support, allow_corner=corner)
            or _edge_rule(page.T, y, x, ink.T, support, allow_corner=corner)
            or (corner and _horizontal_frame_rule(page, x, y, ink, threshold))
        ):
            cut["review"] = "blank"


def _blank_slot(page, left, right):
    """Require uniform paper beside a clearly printed right-hand gloss."""
    l, t, r, b = left["box"]
    patch = page[t:b, l:r]
    h, w = patch.shape
    if min(w, h) < 16:
        return False
    x0, y0, x1, y1 = right["box"]
    other = page[y0:y1, x0:x1]
    paper = int(np.median(patch))
    if abs(paper - int(np.percentile(other, 85))) > 24:
        return False
    if paper < 100 or paper - int(np.percentile(other, 5)) < 48:
        return False
    # Protect isolated strokes in the rim. Tips clipped by the crop can belong to a neighbor.
    faint = (patch < paper - 8).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(faint)
    for label, (x, y, width, height, _) in enumerate(stats[1:], 1):
        if width >= 0.3 * w:
            above = y == 0 and t > 0 and (page[t - 1, l + x : l + x + width] < paper - 8).sum() >= 0.3 * width
            below = (
                y + height == h
                and b < len(page)
                and (page[b, l + x : l + x + width] < paper - 8).sum() >= 0.3 * width
            )
            if not (above or below):
                return False
            faint[labels == label] = 0
        if height >= 0.3 * h and y > 0 and y + height < h:
            return False
        if height >= 0.75 * h and x > 0 and x + width < w:
            return False
    # A broken horizontal stroke may consist entirely of short components.
    if np.any(faint.sum(axis=1) >= 0.3 * w):
        return False
    # Protect thinner strokes in the interior, clear of adjacent columns and rulings.
    core = _core(patch)
    dark = (core < paper - 16).astype(np.uint8)
    stats = cv2.connectedComponentsWithStats(dark)[2][1:]
    if np.any(stats[:, 2:4] >= 0.12 * min(w, h)):
        return False
    if _small_stroke(patch, paper):
        return False
    faint_core = core < paper - 8
    return not (np.any(faint_core.sum(axis=0) >= 0.3 * h) or np.any(faint_core.sum(axis=1) >= 0.3 * w))


def resolve_roles(cuts, pitch, image, layout=None, *, views=()):
    """Refine fold, paired-gloss and end-of-column decisions in source coordinates."""
    _fold_strip(cuts, layout, image, pitch)
    page = np.asarray(image.convert("L"))
    _review_rules(cuts, page)
    heads = [c for c in cuts if c["role"] == "headword" and c["review"] is None]
    glosses = [c for c in cuts if c["role"] == "gloss" and c["review"] is None]
    if not heads or not glosses:
        return
    tree = cKDTree([_center(c) for c in glosses])
    tops = cKDTree([(_center(c)[0], c["box"][1]) for c in heads])
    rows = []
    blanks = []
    for head in heads:
        x, y = _center(head)
        radius = max(2 * pitch, (head["box"][2] - head["box"][0]) / 2 + 0.2 * pitch)
        nearby = [glosses[i] for i in tree.query_ball_point([x, y], radius)]
        row = _covering_glosses(head, nearby, pitch, image, views)
        if not row and views:
            row = _glosses_before_separator(head, nearby, heads, tops, pitch, image, views)
        if row:
            rows.append((head, row))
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
            and _blank_slot(page, left, right)
        ):
            blanks.append(left)
    for left in blanks:
        left["review"] = "blank"
    for head, row in rows:
        if all(g["review"] is None for g in row):
            head["review"] = "overlap"
