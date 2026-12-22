"""Review printed dictionary margins and refine high-resolution ink edges."""

import cv2
import numpy as np
from scipy.spatial import cKDTree

from glyph_atlas.dictionary_separators import is_separator_cap
from glyph_atlas.schema import Box


def _fold(image, pitch):
    """Find the half fish-tail outside the long printed edge of a single leaf."""
    if image.width >= image.height or not 16 <= image.width / pitch <= 40:
        return
    g = np.asarray(image.convert("L").resize((480, 640)))
    bw = cv2.threshold(g, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    for edge, mask in enumerate([bw, np.fliplr(bw)]):
        # Long vertical boundary with a triangular wedge on the blank side.
        support = mask[90:545].mean(0)
        for x in range(40, 80):
            if max(support[x - 1 : x + 2]) < 0.3 or support[x - 38 : x - 22].mean() > 0.02:
                continue
            if support[x + 6 : x + 38].mean() < 0.05:
                continue
            if support[x - 18 : x - 3].mean() > 0.19:
                continue
            # Dark wedge at mid-height, separate from the text.
            tab = mask[172:280, x - 8 : x + 1]
            density = cv2.blur(tab.astype("float32"), (9, 6))[:, 4]
            if density.max() <= max(0.45, np.median(density) + 0.2):
                break
            return (x + 1 if not edge else 479 - x) * image.width / 480, edge


def _center(c):
    l, t, r, b = c["box"]
    return ((l + r) / 2, (t + b) / 2)


def _glyph_mask(image, cut):
    gray = np.asarray(image.crop(cut["box"]).convert("L").resize((48, 48)))[4:-4, 4:-4]
    return cv2.threshold(gray, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]


def relabel(cut, role):
    """Keep the checkpoint reading alongside the effective role."""
    cut.setdefault("detected_role", cut["role"])
    cut["role"] = role


def _numerals(image, run):
    """Check for a wide 十 in a numeric prefix before a large entry."""
    if not any(t["role"] == "headword" for t in run[1:4]):
        return
    for n, t in enumerate(run[:2]):
        if t["role"] != "gloss":
            return
        mask = _glyph_mask(image, t)
        if mask.mean() >= 0.14 or mask.mean(0)[10:30].max() <= 0.7 or mask.mean(1)[7:33].max() <= 0.45:
            continue
        for number in run[: n + 1]:
            relabel(number, "heading")
        if n and len(run) >= 4 and run[3]["role"] == "headword" and _glyph_mask(image, run[2]).mean() < 0.12:
            relabel(run[2], "heading")
        return


def review_columns(cuts, pitch, image):
    """Identify printed folds and titles before refining active text."""
    active = [c for c in cuts if not c["review"]]
    side = _fold(image, pitch)
    if side:
        x, right = side
        for c in cuts:
            if c["role"] in ("mark", "banxin"):
                continue
            if (_center(c)[0] - x) * (1 if right else -1) > 0:
                relabel(c, "banxin")
                c["review"] = "banxin"
    # Use the original column tops throughout. A flagged title must not expose a second one.
    active = [c for c in active if c["review"] is None]
    if not active:
        return
    centers = np.array([_center(c) for c in active])
    index = cKDTree(centers[:, :1])
    for c in active:
        x, y = _center(c)
        if c["review"] or y > image.height * 0.32:
            continue
        wide = c["box"][2] - c["box"][0] >= 1.5 * pitch
        if not (side and c["role"] == "headword" or wide and c["role"] == "gloss"):
            continue
        indices = index.query_ball_point([x], 0.8 * pitch)
        col = sorted([active[i] for i in indices], key=lambda t: _center(t)[1])
        if len(col) < 2 or col[0] is not c:
            continue
        run = []
        for t in col:
            if abs(_center(t)[0] - x) > 0.28 * pitch or t["box"][2] - t["box"][0] < 1.4 * pitch:
                break
            if run and not 0.8 * pitch < _center(t)[1] - _center(run[-1])[1] < 2.7 * pitch:
                break
            run.append(t)
        if side and 2 <= len(run) <= 4 and all(t["role"] == "headword" for t in run[:2]):
            # A short single annotation in an otherwise empty title column.
            rest = col[len(run) :]
            annotation = (
                len(run) >= 3
                and 0 < len(rest) <= 4
                and all(t["role"] == "gloss" and _center(t)[0] > x + 0.25 * pitch for t in rest)
            )
            if annotation:
                run.extend(rest)
            elif any(t["role"] != "headword" for t in run):
                continue
            for t in run:
                relabel(t, "heading")
        elif len(run) >= 2 and c["role"] == "gloss":
            _numerals(image, run)


def _extension(lines, pad):
    """Follow a stroke reaching the edge up to the nearest blank line."""
    stripe = lines[: pad + 1, 2 * pad : -2 * pad]
    if stripe.size == 0 or not stripe[pad].any():
        return 0
    gaps = np.flatnonzero(~stripe[:pad].any(axis=1))
    if not len(gaps):
        return 0
    amount = int(pad - gaps[-1] - 1)
    if not amount:
        return 0
    # Every component entering the strip must touch the original edge.
    band = lines[pad - amount : pad + 1]
    count, components = cv2.connectedComponents(band)
    if len(np.unique(components[-1][band[-1] != 0])) != count - 1:
        return 0
    return amount


def extend_strokes(cuts, pitch, image):
    """Restrict asymmetric growth to detailed scans and protect other glyphs' inner 80%."""
    if pitch < 96:
        return
    pad = round(0.1 * pitch)
    gray = np.asarray(image.convert("L"))
    active = [c for c in cuts if not c["review"]]
    if not active:
        return
    blockers = active + [c for c in cuts if c["role"] in ("mark", "banxin")]
    tree = cKDTree([_center(c) for c in blockers])
    span = max(max(c["box"][2] - c["box"][0], c["box"][3] - c["box"][1]) for c in blockers)
    for c in active:
        x, y, r, b = c["box"]
        if min(x, y, image.width - r, image.height - b) < pad:
            continue
        patch = gray[y - pad : b + pad, x - pad : r + pad]
        mask = cv2.threshold(patch, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
        extra = [_extension(t, pad) for t in (mask.T, mask, mask.T[::-1], mask[::-1])]
        if any(extra):
            l, t, u, v = extra
            box = [x - l, y - t, r + u, b + v]
            for idx in tree.query_ball_point(_center(c), 2 * (span + pad)):
                other = blockers[idx]
                if other is c:
                    continue
                a, m, z, n = other["box"]
                inset = 0 if other["review"] else 0.10
                dx, dy = (z - a) * inset, (n - m) * inset
                if box[0] < z - dx and box[1] < n - dy and box[2] > a + dx and box[3] > m + dy:
                    break
            else:
                c.setdefault("detected_box", c["box"])
                c["box"] = box


def _stroke_tips(mask, pad, cut, pitch, image):
    """Find bounded components extending from the middle half of a character."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    rows, cols = mask.shape
    dy, dx = (pad + round((size - 2 * pad) / 4) for size in mask.shape)
    votes = np.bincount(labels[dy:-dy, dx:-dx].ravel(), minlength=count)
    x, y, w, h, _ = stats.T
    crossing = (x < pad) | (y < pad) | (x + w > cols - pad) | (y + h > rows - pad)
    # A small separator ring can reach a corner of the central region.
    # Require a stroke spanning at least half a character along one axis.
    spans = (2 * w >= cols - 2 * pad) | (2 * h >= rows - 2 * pad)
    strokes = crossing & spans & (votes >= 4)
    strokes[0] = False
    if not strokes.any():
        return
    x, y, w, h, _ = stats[strokes].T
    gaps = (x.min(), y.min(), cols - (x + w).max(), rows - (y + h).max())
    if min(gaps) == 0:  # The component continues beyond the search window.
        return
    l, t, r, b = (min(pad, int(gap)) for gap in gaps)
    # Protect both the entire new strip (including its corners) and the
    # connecting strokes inside the old box, even in an existing overlap.
    protected = strokes[labels]
    added = np.zeros_like(protected)
    added[t : rows - b, l : cols - r] = True
    added[pad:-pad, pad:-pad] = False
    if np.any(added & (mask != 0) & ~protected):
        return
    # Broken column rules can join the glyph and stop just outside a corner.
    # Stay one search radius away from the ends of each edge.
    margin = 2 * pad - 1
    ys, xs = np.nonzero(added & protected)
    if np.any(((xs < margin) | (xs >= cols - margin)) & ((ys < margin) | (ys >= rows - margin))):
        return
    protected |= added
    if t < pad and cut["role"] == "headword":
        x, y, right, bottom = cut["box"]
        head = Box(x=x, y=y, w=right - x, h=bottom - y)
        if is_separator_cap(image, head, pitch, mask[t:pad, pad:-pad]):
            if l == r == b == pad:
                return
            # Check blockers and the crop threshold only on the retained edges.
            t = pad
            protected[:pad] = False
    return (l, t, cols - r, rows - b), protected


def recover_tips(cuts, pitch, image):
    """Finish clipped body strokes after resolving roles on the original boxes."""
    pad = round(0.08 * pitch) + 1  # One extra pixel to observe the end of the stroke.
    active = [c for c in cuts if not c["review"] and c["role"] in ("headword", "gloss")]
    if not active or pad < 2:
        return
    blockers = [c for c in cuts if not c["review"] or c["role"] in ("mark", "banxin")]
    tree = cKDTree([_center(c) for c in blockers])
    span = max(max(r - x, b - y) for x, y, r, b in (c["box"] for c in blockers))
    gray = np.asarray(image.convert("L"))
    for cut in active:
        x, y, r, b = cut["box"]
        if min(x, y, image.width - r, image.height - b) < pad:
            continue
        left, top = x - pad, y - pad
        patch = gray[top : b + pad, left : r + pad]
        level, mask = cv2.threshold(patch, 0, 1, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
        result = _stroke_tips(mask, pad, cut, pitch, image)
        if result is None:
            continue
        (l, t, u, v), protected = result
        # Nearby columns can shift the threshold. The proposed crop must
        # independently support the same ends without picking up loose ink.
        local = cv2.threshold(patch[t:v, l:u], 0, 1, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)[0]
        if local != level:
            local_mask = cv2.threshold(patch, local, 1, cv2.THRESH_BINARY_INV)[1]
            check = _stroke_tips(local_mask, pad, cut, pitch, image)
            if check is None or check[0] != result[0]:
                continue
            protected |= check[1]
        rgb = np.asarray(image.crop((left, top, r + pad, b + pad)).convert("RGB"))
        red = rgb[:, :, 0].astype(np.int16) - rgb[:, :, 1] > 42
        if np.any(red & protected):
            continue
        for idx in tree.query_ball_point(_center(cut), 2 * (span + pad)):
            other = blockers[idx]
            if other is cut:
                continue
            a, m, z, n = other["box"]
            inset = 0.10 if other["role"] in ("headword", "gloss") else 0
            dx, dy = int((z - a) * inset), int((n - m) * inset)
            if z - dx <= left or n - dy <= top:
                continue
            if protected[max(0, m + dy - top) : n - dy - top, max(0, a + dx - left) : z - dx - left].any():
                break
        else:
            cut.setdefault("detected_box", cut["box"])
            cut["box"] = [left + l, top + t, left + u, top + v]
