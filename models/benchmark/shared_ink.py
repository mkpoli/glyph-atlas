"""Propose masks for ink shared by overlapping dictionary crops on the original scan."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from dictionary import TARGETS, Scan, load_alpha, plane_path, read_scans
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
    _, labels, stats, _ = cv2.connectedComponentsWithStats(((fine >= 21) | (broad >= 43)).astype("uint8"))
    sizes = stats[:, cv2.CC_STAT_AREA]
    homes = _owners(scan, labels, sizes, fine, pitch, alpha)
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
        # Require the whole fragment to stay on the fringe, including previously masked pixels.
        changed = {}
        for i in np.unique(tile[away]):
            hit = tile == i
            if hit[pad:-pad, pad:-pad].any() or hit.sum() > 0.12 * sizes[i]:
                continue
            # Each connected component can have just one home. It never loses its own
            # pixels, even when both crops receive other proposals in the same pass.
            other = scan.cuts[homes[i] - 1]
            l, t, p, q = other.box
            # Long strokes parallel to the boundary can belong to this character.
            ys, xs = np.where(hit)
            if max(np.ptp(ys), np.ptp(xs)) >= 0.2 * pitch:
                continue
            yy, xx = np.nonzero(hit & (fine[y:b, x:r] >= 28) & (alpha[cut.id] == 255))
            if not len(xx):
                continue
            dy, dx = yy + y - t, xx + x - l
            if dy.min() < 0 or dx.min() < 0 or dy.max() >= q - t or dx.max() >= p - l:
                continue
            if not (alpha[other.id][dy, dx] == 255).all():
                continue
            changed.setdefault(other.id, []).extend((yy * (r - x) + xx).tolist())
        if changed and sum(map(len, changed.values())) < 0.12 * np.count_nonzero(
            (tile > 0) & (alpha[cut.id] > 0)
        ):
            result[cut.id] = changed
    return result


def _opaque(scan):
    masks = {}
    for cut in scan.cuts:
        x, y, r, b = cut.box
        masks[cut.id] = np.full((b - y, r - x), 255, np.uint8)
    return masks


def _write(scan, images, stage, log, alpha, protected):
    masks = load_alpha(alpha, scan) if alpha is not None else _opaque(scan)
    matches = list((images / scan.sha256[:2]).glob(scan.sha256 + ".*"))
    if len(matches) != 1:
        raise ValueError(f"expected one cached image for {scan.page}")
    with matches[0].open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != scan.sha256:
            raise ValueError(f"wrong image digest for {scan.page}")
        file.seek(0)
        with Image.open(file) as image:
            changes = propose(scan, image, masks, protected)
    for uid, by_owner in changes.items():
        for indices in by_owner.values():
            masks[uid].flat[indices] = 0
        print(json.dumps({"page": scan.page, "id": uid, "owners": by_owner}, ensure_ascii=False), file=log)
    planes = [masks[c.id].ravel() for c in scan.cuts]
    data = np.concatenate(planes) if planes else np.empty(0, np.uint8)
    np.save(plane_path(stage, scan), data)


def run(
    predictions: Path,
    images: Path,
    output: Path,
    *,
    alpha: Path | None = None,
    opaque: bool = False,
    protect: Path | None = None,
):
    """Write a separate set of visibility arrays, leaving every original input intact."""
    if (alpha is None) != opaque:
        raise ValueError("supply exactly one of --alpha or --opaque")
    if output.exists():
        raise FileExistsError(output)
    scans = read_scans(predictions)
    protected = {s.page: set() for s in scans.values()}
    if protect is not None:
        with protect.open(encoding="utf-8") as file:
            for line in file:
                row = json.loads(line)
                if row["page"] not in protected:
                    raise ValueError(f"unknown protected page {row['page']}")
                protected[row["page"]].add(row["id"])
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "visibility"
        stage.mkdir()
        with (stage / "changes.jsonl").open("x", encoding="utf-8") as log:
            for scan in scans.values():
                keep = protected[scan.page]
                if keep.difference(c.id for c in scan.cuts):
                    raise ValueError(f"unknown protected cut on {scan.page}")
                _write(scan, images, stage, log, alpha, keep)
        stage.rename(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("images", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--protect", type=Path, help="JSONL of page and id pairs to leave unchanged")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--alpha", type=Path)
    mode.add_argument("--opaque", action="store_true")
    cv2.setNumThreads(1)
    run(**vars(parser.parse_args()))
