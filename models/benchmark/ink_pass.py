"""Read verified scans and stage an independent set of dictionary predictions and visibility planes."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import cv2
import numpy as np
from dictionary import load_alpha, plane_path, read_scans
from PIL import Image


def opaque_masks(scan):
    masks = {}
    for cut in scan.cuts:
        x, y, r, b = cut.box
        masks[cut.id] = np.full((b - y, r - x), 255, np.uint8)
    return masks


def _write(process, scan, images, stage, log, predictions, alpha, protected):
    masks = load_alpha(alpha, scan) if alpha is not None else opaque_masks(scan)
    matches = list((images / scan.sha256[:2]).glob(scan.sha256 + ".*"))
    if len(matches) != 1:
        raise ValueError(f"expected one cached image for {scan.page}")
    with matches[0].open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != scan.sha256:
            raise ValueError(f"wrong image digest for {scan.page}")
        file.seek(0)
        with Image.open(file) as image:
            revised, masks, changes = process(scan, image, masks, protected)
    for entry in changes:
        print(json.dumps({"page": scan.page, **entry}, ensure_ascii=False), file=log)
    print(revised.model_dump_json(), file=predictions)
    planes = [masks[c.id].ravel() for c in revised.cuts]
    data = np.concatenate(planes) if planes else np.empty(0, np.uint8)
    np.save(plane_path(stage, revised), data)


def run(
    process,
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
        with (
            (stage / "changes.jsonl").open("x", encoding="utf-8") as log,
            (stage / "predictions.jsonl").open("x", encoding="utf-8") as revised,
        ):
            for scan in scans.values():
                keep = protected[scan.page]
                if keep.difference(c.id for c in scan.cuts):
                    raise ValueError(f"unknown protected cut on {scan.page}")
                _write(process, scan, images, stage, log, revised, alpha, keep)
        stage.rename(output)


def main(process, description):
    parser = argparse.ArgumentParser(description=description)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("images", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--protect", type=Path, help="JSONL of page and id pairs to leave unchanged")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--alpha", type=Path)
    mode.add_argument("--opaque", action="store_true")
    cv2.setNumThreads(1)
    run(process, **vars(parser.parse_args()))
