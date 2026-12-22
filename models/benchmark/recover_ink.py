"""Propose extensions for strokes clipped by dictionary crop boundaries."""

from __future__ import annotations

from typing import NamedTuple

import cv2
import ink_pass
import numpy as np
from dictionary import TARGETS, Scan
from PIL import Image


def _conflicts(scan, labels, count, pad):
    """Detect competing claims across faint bridges or solid strokes wider than the fine window."""
    owner = np.zeros(count, np.int32)
    covered = np.zeros(labels.shape, bool)
    for index, cut in enumerate(scan.cuts, 1):
        x, y, r, b = cut.box
        covered[y:b, x:r] = True
        # A narrow cut or a mark can veto even when it has no eroded interior.
        inset = pad if cut.role in TARGETS and min(r - x, b - y) > 2 * pad else 0
        ids = np.unique(labels[y + inset : b - inset, x + inset : r - inset])
        owner[ids] = np.where(owner[ids] == 0, index, -1)
    return owner, covered


def _supported(outside, field):
    """A strong tip on one side cannot justify a faint extension on another."""
    count, parts = cv2.connectedComponents(outside.astype(np.uint8))
    for label in range(1, count):
        values = field[parts == label]
        if values.size > 3 and np.count_nonzero(values >= 38) * 3 < values.size:
            return False
    return True


class _Page(NamedTuple):
    pitch: float
    contrast: np.ndarray
    labels: np.ndarray
    stats: np.ndarray
    broad: np.ndarray
    owners: np.ndarray
    covered: np.ndarray
    red: np.ndarray


def _possible_ring(component, pitch, interior):
    """Protect closed separators even when a character touches their rim."""
    contours, hierarchy = cv2.findContours(
        component.astype(np.uint8), cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE
    )
    for contour, neighbours in zip(contours, hierarchy[0], strict=True):
        if neighbours[3] == -1:
            continue
        a, t, w, h = cv2.boundingRect(contour)
        x, y, r, b = interior
        gap = min(a - x, t - y, r - a - w, b - t - h)
        if gap > 0.08 * pitch:
            continue
        if 0.16 * pitch <= min(w, h) and max(w, h) <= 0.5 * pitch and min(w, h) >= 0.75 * max(w, h):
            return True
    return False


def _on_rule(labels, rows, cols, pitch):
    """Look for a broken rule continuing along an extension on both sides."""
    reach = round(1.5 * pitch)
    for col in np.unique(cols):
        positions = np.sort(rows[cols == col])
        component = labels[positions[0], col]
        # Each tip needs its own window, including when one stroke exits twice.
        for run in np.split(positions, np.flatnonzero(np.diff(positions) > 1) + 1):
            start, stop = int(run[0]), int(run[-1]) + 1
            before = labels[max(0, start - reach) : start, col]
            after = labels[stop : stop + reach, col]
            if min(len(before), len(after)) < 0.5 * pitch:
                continue
            if len(before) + len(after) < 2 * pitch:
                continue
            if all(
                np.count_nonzero((side != 0) & (side != component)) >= 0.75 * len(side)
                for side in (before, after)
            ):
                return True
    return False


def _margin_tip(page, scan, masks, protected, yy, xx):
    """A single neighbouring margin may contain the tip of an otherwise owned stroke."""
    left, top, right, bottom = xx.min(), yy.min(), xx.max(), yy.max()
    if max(right - left, bottom - top) >= 0.2 * page.pitch:
        return False
    neighbour = None
    for index, cut in enumerate(scan.cuts, 1):
        x, y, r, b = cut.box
        if right < x or bottom < y or left >= r or top >= b:
            continue
        hit = (xx >= x) & (xx < r) & (yy >= y) & (yy < b)
        if not hit.any():
            continue
        if neighbour is not None or not hit.all() or cut.role not in TARGETS or cut.id in protected:
            return False
        if min(r - x, b - y) < 0.6 * page.pitch or not (masks[cut.id][yy - y, xx - x] == 255).all():
            return False
        # The adjacent character must have separate, visible ink of its own.
        pad = max(2, round(0.2 * min(r - x, b - y)))
        core = np.s_[y + pad : b - pad, x + pad : r - pad]
        visible = masks[cut.id][pad:-pad, pad:-pad] == 255
        owned = page.owners[page.broad[core]] == index
        if np.count_nonzero(visible & owned & ~page.red[core] & (page.contrast[core] >= 48)) < 3:
            return False
        neighbour = cut
    return neighbour is not None


def _extensions(page, scan, masks, protected, index):
    pitch, contrast, labels, stats, broad, owners, covered, red = page
    cut = scan.cuts[index - 1]
    box, mask = cut.box, masks[cut.id]
    x, y, r, b = box
    tile = labels[y:b, x:r]
    edge = np.unique(np.concatenate([tile[0], tile[-1], tile[:, 0], tile[:, -1]]))
    # Require ink well inside this character. Rules, circles and side notes
    # crossing only its outer margin must not extend the box.
    depth = max(2, round(min(r - x, b - y) * 0.22))
    core = np.s_[depth:-depth, depth:-depth]
    ids, hits = np.unique(tile[core][contrast[y:b, x:r][core] >= 39], return_counts=True)
    for component in np.intersect1d(edge, ids[(ids > 0) & (hits >= 2)]):
        u, v, w, h, area = stats[component]
        reach = max(x - u, y - v, u + w - r, v + h - b)
        if reach <= 0 or reach > max(4, 0.13 * min(pitch, max(r - x, b - y))):
            continue
        inside = tile == component
        if np.any(mask[inside] != 255) or np.count_nonzero(inside) < 0.65 * area:
            continue
        region = np.s_[v : v + h, u : u + w]
        outside = labels[region] == component
        # Every fine component lies inside a single broad component.
        anchor = np.flatnonzero(outside)[0]
        if owners[broad[region].flat[anchor]] != index or _possible_ring(
            outside, pitch, (x - u, y - v, r - u, b - v)
        ):
            continue
        outside[max(y - v, 0) : min(b - v, h), max(x - u, 0) : min(r - u, w)] = False
        if np.any(red[region][outside]):
            continue
        if not _supported(outside, contrast[region]):
            continue
        # A gap can disconnect a rule from the tip inside the component map.
        yy, xx = np.nonzero(outside)
        yy += v
        xx += u
        if covered[yy, xx].any():
            # Only copy a short, connected tip. A broad claim reaching another
            # interior has already been rejected, even through a faint bridge.
            if reach > 2 or np.count_nonzero(contrast[yy, xx] >= 48) < 3:
                continue
            if cv2.connectedComponents(outside.astype(np.uint8))[0] != 2:
                continue
            if not _margin_tip(page, scan, masks, protected, yy, xx):
                continue
        # Only test lines alongside the crop. Ink in the crop itself can
        # otherwise make a clipped vertical or horizontal stroke look like a rule.
        side = (xx < x) | (xx >= r)
        end = (yy < y) | (yy >= b)
        if _on_rule(labels, yy[side], xx[side], pitch) or _on_rule(labels.T, xx[end], yy[end], pitch):
            continue
        yield component


def _analyse(scan, image, pitch):
    gray = np.asarray(image.convert("L"))
    k = max(5, int(0.42 * pitch) | 1)
    contrast = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((k, k), np.uint8))
    _, labels, stats, _ = cv2.connectedComponentsWithStats((contrast >= 29).astype(np.uint8))
    # Keep weak bridges for ownership only. They never supply new pixels.
    span = max(k, round(1.05 * pitch) | 1)
    wide = cv2.morphologyEx(gray, cv2.MORPH_BLACKHAT, np.ones((span, span), np.uint8))
    count, broad = cv2.connectedComponents(((contrast >= 21) | (wide >= 48)).astype(np.uint8))
    owners, covered = _conflicts(scan, broad, count, max(2, round(0.065 * pitch)))
    rgb = np.asarray(image.convert("RGB"))
    red = rgb[:, :, 0].astype(np.int16) - rgb[:, :, 1] > 42
    return _Page(pitch, contrast, labels, stats, broad, owners, covered, red)


def process(scan: Scan, image: Image.Image, masks: dict[str, np.ndarray], protected):
    """Keep the exact original visibility and expose only connected pixels beyond it."""
    if image.size != (scan.width, scan.height):
        raise ValueError(f"wrong dimensions for {scan.page}")
    sizes = [max(r - x, b - y) for c in scan.cuts if c.role in TARGETS for x, y, r, b in [c.box]]
    if not sizes:
        return scan, masks, []
    pitch = float(np.median(sizes))
    page = _analyse(scan, image, pitch)
    result = scan.model_copy(deep=True)
    revised = masks.copy()
    changes = []
    for index, cut in enumerate(result.cuts, 1):
        if cut.role not in TARGETS or cut.id in protected:
            continue
        mask = masks[cut.id]
        ids = list(_extensions(page, scan, masks, protected, index))
        if not ids:
            continue
        x, y, r, b = cut.box
        parts = page.stats[ids]
        left, top = np.minimum((x, y), parts[:, :2].min(axis=0)).tolist()
        right, bottom = np.maximum((r, b), (parts[:, :2] + parts[:, 2:4]).max(axis=0)).tolist()
        added = np.isin(page.labels[top:bottom, left:right], ids)
        original = np.s_[y - top : b - top, x - left : r - left]
        added[original] = False
        expanded = added.astype(np.uint8) * 255
        expanded[original] = mask
        revised[cut.id] = expanded
        new_box = (left, top, right, bottom)
        changes.append(
            {"id": cut.id, "was": cut.box, "box": new_box, "added": np.flatnonzero(added).tolist()}
        )
        cut.box = new_box
    return result, revised, changes


if __name__ == "__main__":
    ink_pass.main(process, __doc__)
