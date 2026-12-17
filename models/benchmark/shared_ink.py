"""Propose masks for ink shared by overlapping dictionary crops on the original scan."""

from __future__ import annotations

import cv2
import ink_pass
import numpy as np
from dictionary import TARGETS, Scan
from PIL import Image


def _owners(scan, labels, sizes, field, pitch, alpha):
    """A detached component needs one unambiguous home with a dark interior."""
    homes = np.zeros(len(sizes), dtype=np.int32)
    for index, cut in enumerate(scan.cuts, 1):
        x, y, r, b = cut.box
        tile = labels[y:b, x:r]
        pad = max(2, round(min(pitch, r - x, b - y) * 0.1))
        core = np.s_[pad:-pad, pad:-pad]
        dark = field[y:b, x:r][core] >= 43
        ids, deep = np.unique(tile[core][dark], return_counts=True)
        visible = alpha[cut.id] == 255
        for i in ids[(ids > 0) & (deep >= 3)]:
            # A second deep claim vetoes ownership even when it is an unclassified cut.
            if (
                homes[i]
                or cut.role not in TARGETS
                or np.count_nonzero((tile == i) & visible) < 0.9 * sizes[i]
                or not visible[core][dark & (tile[core] == i)].all()
            ):
                homes[i] = -1
            else:
                homes[i] = index
    return homes


def propose(
    scan: Scan,
    image: Image.Image,
    alpha: dict[str, np.ndarray],
    protected: set[str] | frozenset[str] = frozenset(),
) -> dict[str, dict[str, list[int]]]:
    """Return masks keyed by cut ID. Each removed pixel stays opaque in its other crop."""
    if image.size != (scan.width, scan.height):
        raise ValueError(f"wrong dimensions for {scan.page}")
    dims = []
    for cut in scan.cuts:
        if cut.role == "gloss":
            x, y, r, b = cut.box
            dims.append(max(r - x, b - y))
    if not dims:
        return {}
    pitch = float(np.median(dims))
    # A small black hat can miss a thick stroke, splitting a connected character.
    # Use a wider window and fainter threshold to veto transfers across such joins.
    gray = np.asarray(image.convert("L"))

    def contrast(span):
        kernel = np.ones((round(span * pitch) | 1,) * 2, np.uint8)
        return cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, kernel)

    fine = contrast(0.45)
    broad = contrast(1.05)

    def components(ink):
        _, labels, stats, _ = cv2.connectedComponentsWithStats(ink.astype("uint8"))
        sizes = stats[:, cv2.CC_STAT_AREA]
        return labels, sizes, _owners(scan, labels, sizes, fine, pitch, alpha)

    # The wider contour keeps faint and thick connections as ownership vetoes.
    # The dark contour prevents a detached dot from borrowing a nearby stroke's area.
    labels, sizes, homes = components((fine >= 21) | (broad >= 43))
    dark, dark_sizes, confirmed = components(fine >= 28)

    def on_fringe(hit, area, pad):
        if hit[pad:-pad, pad:-pad].any() or hit.sum() > 0.12 * area:
            return False
        # Long strokes parallel to the boundary can belong to this character.
        ys, xs = np.where(hit)
        return max(np.ptp(ys), np.ptp(xs)) < 0.2 * pitch

    result = {}
    for index, cut in enumerate(scan.cuts, 1):
        if cut.role not in TARGETS or cut.id in protected:
            continue
        x, y, r, b = cut.box
        if min(r - x, b - y) < 0.5 * pitch:
            continue
        tile = labels[y:b, x:r]
        owner = homes[tile]
        away = (owner > 0) & (owner != index)
        if not away.any():
            continue
        pad = max(2, round(0.1 * min(pitch, r - x, b - y)))
        # Check the entire fragment, including previously masked pixels.
        dark_tile = dark[y:b, x:r]
        proposed = 0
        changed = {}
        for i in np.unique(tile[away]):
            hit = tile == i
            if not on_fringe(hit, sizes[i], pad):
                continue
            # Each connected component can have just one home. It never loses its own
            # pixels, even when both crops receive other proposals in the same pass.
            other = scan.cuts[homes[i] - 1]
            l, t, p, q = other.box
            yy, xx = np.nonzero(hit & (dark_tile > 0) & (alpha[cut.id] == 255))
            if not len(xx):
                continue
            dy, dx = yy + y - t, xx + x - l
            if dy.min() < 0 or dx.min() < 0 or dy.max() >= q - t or dx.max() >= p - l:
                continue
            if not (alpha[other.id][dy, dx] == 255).all():
                continue
            # Count the whole proposal against the cap before vetoing individual dots.
            # A veto must never enable other transfers that failed the original checks.
            proposed += len(xx)
            ids = dark_tile[yy, xx]
            for j in np.unique(ids):
                if confirmed[j] != homes[i] or not on_fringe(dark_tile == j, dark_sizes[j], pad):
                    continue
                indices = (yy * (r - x) + xx)[ids == j]
                changed.setdefault(other.id, []).extend(indices.tolist())
        if changed and proposed < 0.12 * np.count_nonzero((tile > 0) & (alpha[cut.id] > 0)):
            result[cut.id] = changed
    return result


def process(scan, image, masks, protected):
    changes = propose(scan, image, masks, protected)
    for uid, by_owner in changes.items():
        for indices in by_owner.values():
            masks[uid].flat[indices] = 0
    return scan, masks, [{"id": uid, "owners": owners} for uid, owners in changes.items()]


if __name__ == "__main__":
    ink_pass.main(process, __doc__)
