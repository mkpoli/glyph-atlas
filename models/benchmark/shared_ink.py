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

    def outside_joins(tile, dark_tile, index, pad, cut, owner, proposed):
        """Find short tips joined to a different character beyond this crop."""
        claim = confirmed[dark_tile]
        possible = (owner < 0) & (claim > 0) & (claim != index)
        if not possible.any():
            return []
        x, y, r, b = cut.box
        core = np.s_[pad:-pad, pad:-pad]
        # Require a stroke of this crop’s own, even in sparse margins.
        inside = (claim[core] == index) & (alpha[cut.id][core] == 255)
        if np.count_nonzero(inside & (fine[y:b, x:r][core] >= 43)) < 3:
            return []
        # Count prior masks and all eligible tips before applying any dot veto.
        # An ordinary transfer cannot free up capacity on the next run.
        cost = proposed + np.count_nonzero((tile > 0) & (alpha[cut.id] == 0))
        limit = 0.12 * np.count_nonzero(tile)
        extra = []
        for parent in np.unique(tile[possible]):
            # The same stroke can enter the crop twice. Check its entire span,
            # including faint paths that loop back into the interior.
            hit = tile == parent
            if not on_fringe(hit, sizes[parent], pad):
                continue
            tip = hit & (dark_tile > 0)
            indices = np.flatnonzero(tip & (alpha[cut.id] == 255))
            cost += len(indices)
            if cost >= limit:
                return []
            if not len(indices):
                continue
            ids = np.unique(dark_tile[tip])
            if len(ids) != 1:
                continue
            j = ids[0]
            if not on_fringe(dark_tile == j, dark_sizes[j], pad):
                continue
            yy, xx = np.nonzero(tip)
            if xx.min() > 0 and yy.min() > 0 and xx.max() < r - x - 1 and yy.max() < b - y - 1:
                continue
            other = scan.cuts[confirmed[j] - 1]
            l, t, p, q = other.box
            # Two substantially overlapping boxes may describe one split glyph.
            overlap = (min(p, r) - max(l, x)) * (min(q, b) - max(t, y))
            if min(p - l, q - t) < 0.6 * pitch or overlap > 0.2 * min((r - x) * (b - y), (p - l) * (q - t)):
                continue
            if preserved(other, xx + x, yy + y):
                extra.append((other.id, indices))
        return extra

    def preserved(other, xx, yy):
        l, t, p, q = other.box
        if xx.min() < l or yy.min() < t or xx.max() >= p or yy.max() >= q:
            return False
        return (alpha[other.id][yy - t, xx - l] == 255).all()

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
        if not away.any() and not (owner < 0).any():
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
            yy, xx = np.nonzero(hit & (dark_tile > 0) & (alpha[cut.id] == 255))
            if not len(xx):
                continue
            if not preserved(other, xx + x, yy + y):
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
        limit = 0.12 * np.count_nonzero((tile > 0) & (alpha[cut.id] > 0))
        if proposed >= limit:
            continue
        # Additional tips cannot displace previously accepted transfers.
        for uid, indices in outside_joins(tile, dark_tile, index, pad, cut, owner, proposed):
            changed.setdefault(uid, []).extend(indices.tolist())
        if changed:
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
