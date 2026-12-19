"""Propose scan-pixel corrections to dictionary predictions. Run before scoring, without references."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from dictionary import Scan, plane_path, read_scans
from PIL import Image

from glyph_atlas.dictionary_ink import propose
from glyph_atlas.dictionary_leaf import Candidate
from glyph_atlas.schema import Box


def refine(scan: Scan, page: Image.Image) -> tuple[Scan, list[dict]]:
    if page.size != (scan.width, scan.height):
        raise ValueError(f"wrong dimensions for {scan.page}")
    result = scan.model_copy(deep=True)
    # Non-text regions protect their ink without supplying scale or receiving proposals.
    targets = result.cuts
    candidates = []
    for cut in targets:
        x, y, right, bottom = cut.box
        kind = cut.role if cut.role in ("headword", "gloss") else "weak"
        candidates.append(Candidate(Box(x=x, y=y, w=right - x, h=bottom - y), 1.0, (0, 0), kind))
    audit = []
    for cut, suggestion in zip(targets, propose(page, candidates), strict=True):
        box = suggestion.box
        revised = box.x, box.y, box.x + box.w, box.y + box.h
        if suggestion.flags or revised != cut.box:
            audit.append(
                {
                    "page": scan.page,
                    "id": cut.id,
                    "role": cut.role,
                    "was": cut.box,
                    "box": revised,
                    "flags": sorted(suggestion.flags),
                }
            )
        cut.box = revised
    return Scan.model_validate(result.model_dump()), audit


def refine_strokes(scan: Scan, page: Image.Image, directory: Path) -> tuple[Scan, list[dict]]:
    """Save optional masks in exactly the order consumed by the ink scorer."""
    from dictionary_strokes import proposals

    result = scan.model_copy(deep=True)
    masks = {}
    audit = []
    for index, box, hidden, flags in proposals(scan, page):
        cut = result.cuts[index]
        if hidden.any():
            flags.add("mask")
            masks[index] = hidden
        audit.append(
            {
                "page": scan.page,
                "id": cut.id,
                "role": cut.role,
                "was": cut.box,
                "box": box,
                "flags": sorted(flags),
                "hidden_pixels": int(hidden.sum()),
            }
        )
        cut.box = box
    result = Scan.model_validate(result.model_dump())
    directory.mkdir(exist_ok=True)
    sizes = [(r - x) * (b - y) for x, y, r, b in (c.box for c in result.cuts)]
    alpha = np.full(sum(sizes), 255, dtype=np.uint8)
    offset = 0
    for index, size in enumerate(sizes):
        if index in masks:
            alpha[offset : offset + size][masks[index].ravel()] = 0
        offset += size
    np.save(plane_path(directory, result), alpha)
    return result, audit


def run(source: Path, images: Path, output: Path, *, strokes: bool = False) -> None:
    """Use original scans from the sha256/first-two-digit cache layout."""
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "staged"
        stage.mkdir()
        _write(source, images, stage, strokes)
        stage.rename(output)


def _write(source: Path, images: Path, output: Path, strokes: bool) -> None:
    scans = read_scans(source)
    with (
        (output / "predictions.jsonl").open("x", encoding="utf-8") as predictions,
        (output / "unflagged.jsonl").open("x", encoding="utf-8") as unflagged,
        (output / "review.jsonl").open("x", encoding="utf-8") as review,
    ):
        for scan in scans.values():
            matches = list((images / scan.sha256[:2]).glob(f"{scan.sha256}.*"))
            if len(matches) != 1:
                raise ValueError(f"expected one cached image for {scan.page}, found {len(matches)}")
            with matches[0].open("rb") as file:
                if hashlib.file_digest(file, "sha256").hexdigest() != scan.sha256:
                    raise ValueError(f"wrong image digest for {scan.page}")
                file.seek(0)
                with Image.open(file) as page:
                    if strokes:
                        updated, changes = refine_strokes(scan, page, output / "visibility")
                    else:
                        updated, changes = refine(scan, page)
            print(updated.model_dump_json(), file=predictions)
            flagged = {row["id"] for row in changes if row["flags"]}
            for cut, previous in zip(updated.cuts, scan.cuts, strict=True):
                if cut.id in flagged:
                    cut.box = previous.box
            print(updated.model_dump_json(), file=unflagged)
            for row in changes:
                print(json.dumps(row, ensure_ascii=False), file=review)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("predictions", type=Path)
    parser.add_argument("images", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--strokes",
        action="store_true",
        help="Propose bounds and optional visibility masks using stroke ownership",
    )
    args = parser.parse_args()
    run(args.predictions, args.images, args.output, strokes=args.strokes)
