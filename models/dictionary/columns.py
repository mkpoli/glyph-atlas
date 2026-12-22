"""Review printed dictionary margins and refine high-resolution ink edges."""

import cv2
import numpy as np
from scipy.spatial import cKDTree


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
