"""Trim straight page rules from dictionary crop edges where paper separates them from the ink."""

from __future__ import annotations

import cv2
import ink_pass
import numpy as np
from dictionary import TARGETS, Scan
from PIL import Image


def _rules(dark: np.ndarray, length: int) -> np.ndarray:
    """Allow small gaps in a rule, but require a long straight run on the original scan."""
    kernel = np.ones((1, 3), np.uint8)
    joined = cv2.morphologyEx(dark, cv2.MORPH_CLOSE, kernel, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    line = np.ones((1, length | 1), np.uint8)
    support = cv2.morphologyEx(joined, cv2.MORPH_OPEN, line, borderType=cv2.BORDER_CONSTANT, borderValue=0)
    return dark & cv2.dilate(support, np.ones((3, 1), np.uint8))


def _depth(rules: np.ndarray) -> int:
    # Stop at the first continuous strip. Never jump a gap to another line.
    h, w = rules.shape
    strip = rules[: max(1, h // 5) + 1].sum(axis=1) >= 0.60 * w
    hits = np.flatnonzero(strip)
    if not len(hits) or hits[0] > min(3, h // 12):
        return 0
    end = int(hits[0])
    while end < len(strip) and strip[end]:
        end += 1
    # The final row may only cross part of the crop on a slightly skewed page.
    if end >= len(strip) or strip[end:].any():
        return 0
    while end < len(strip) and rules[end].sum() > 0.12 * w:
        end += 1
    return end if end < len(strip) else 0


def _separated(dark, faint):
    # A light fringe may touch the rule. It must end before the character begins.
    if dark[0].any():
        return False
    edge = faint[0]
    return not (edge & (faint[1] | np.r_[False, faint[1, :-1]] | np.r_[faint[1, 1:], False])).any()


def _continues(page, row, start, stop, depth):
    """Compare the strip with the same rows immediately beyond the character."""
    if not depth:
        return True
    reach = (stop - start) // 2
    # A thick dark gutter can look like a rule at the very edge of a box.
    band = page[max(0, row - reach) : row + depth, max(0, start - reach) : stop + reach]
    if (band.mean(axis=1) > 0.6).sum() > max(3, reach // 3):
        return False
    lines = page[row : row + depth]
    inside = lines[:, start:stop].mean(axis=1)
    sides = (lines[:, max(0, start - reach) : start], lines[:, stop : stop + reach])
    for side in sides:
        if side.shape[1] < reach:
            continue
        # Reject an extra stroke that locally thickens a printed rule.
        if np.maximum(0, inside - side.mean(axis=1)).sum() <= 0.6:
            return True
    return False


def _bounds(horizontal, vertical, dark, faint, visible):
    height, width = dark.shape
    top, bottom = _depth(horizontal), _depth(horizontal[::-1])
    left, right = _depth(vertical.T), _depth(vertical.T[::-1])
    if not (left or top or right or bottom):
        return None
    x, y = width - right, height - bottom
    ink = dark & visible
    inner = faint[top:y, left:x]
    core = dark[top:y, left:x]
    if not ink[top:y, left:x].any():
        return None
    if (
        (top and not _separated(core, inner))
        or (bottom and not _separated(core[::-1], inner[::-1]))
        or (left and not _separated(core.T, inner.T))
        or (right and not _separated(core.T[::-1], inner.T[::-1]))
    ):
        return None
    # Reject even faint ink off the rule, including strokes hidden by a previous mask.
    removed = np.ones_like(visible)
    removed[top:y, left:x] = False

    # A faded portion can interrupt the same row of a line. Never extend across rows.
    def band(rule, ink):
        near = cv2.dilate(rule.astype(np.uint8), np.ones((1, 3), np.uint8)).astype(bool)
        return rule | (near & ~ink)

    supported = band(horizontal, dark)
    supported[top:y] = False
    sides = band(vertical.T, dark.T).T
    sides[:, left:x] = False
    supported |= sides
    if not (removed & ink).any() or (removed & faint & ~supported).any():
        return None
    return left, top, x, y


def process(scan: Scan, image: Image.Image, masks: dict[str, np.ndarray], protected):
    if image.size != (scan.width, scan.height):
        raise ValueError(f"wrong dimensions for {scan.page}")
    if image.mode not in ("L", "RGB"):
        raise ValueError(f"expected grayscale or RGB scan for {scan.page}")
    gray = np.asarray(image.convert("L"))
    paper = np.percentile(gray[::8, ::8], 75)
    dark = (gray < 0.61 * paper).astype(np.uint8)
    run = max(48, min(image.size) // 8)
    horizontal = _rules(dark, run).astype(bool)
    vertical = _rules(dark.T, run).T.astype(bool)
    candidates = cv2.integral((horizontal | vertical).astype(np.uint8))
    result = scan.model_copy(deep=True)
    revised = masks.copy()
    changes = []
    for cut in result.cuts:
        if cut.id in protected or cut.role not in TARGETS:
            continue
        left, top, right, bottom = cut.box
        size = (right - left, bottom - top)
        if max(size) * 2 > run or min(size) < 10:
            continue
        if (
            candidates[bottom, right] - candidates[top, right]
            == candidates[bottom, left] - candidates[top, left]
        ):
            continue
        tile = np.s_[top:bottom, left:right]
        mask = masks[cut.id]
        bounds = _bounds(
            horizontal[tile], vertical[tile], dark[tile].astype(bool), gray[tile] < 0.75 * paper, mask > 0
        )
        if bounds is None:
            continue
        x, y, r, b = bounds
        if not (
            _continues(dark, top, left, right, y)
            and _continues(dark[::-1], scan.height - bottom, left, right, bottom - top - b)
            and _continues(dark.T, left, top, bottom, x)
            and _continues(dark.T[::-1], scan.width - right, top, bottom, right - left - r)
        ):
            continue
        if image.mode == "RGB":
            rgb = np.asarray(image.crop(cut.box))
            colour = np.ptp(rgb, axis=2) > 80
            colour[y:b, x:r] = False
            if colour.any():
                continue
        box = (left + x, top + y, left + r, top + b)
        changes.append({"id": cut.id, "was": cut.box, "box": box, "paper": float(paper), "run": run})
        cut.box = box
        revised[cut.id] = mask[y:b, x:r].copy()
    return result, revised, changes


if __name__ == "__main__":
    ink_pass.main(process, __doc__)
