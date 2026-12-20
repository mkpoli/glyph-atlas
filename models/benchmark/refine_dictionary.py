"""Propose scan-pixel corrections to dictionary predictions. Run before scoring, without references.

predictions.jsonl includes all suggested changes. unflagged.jsonl restores the
original roles and boxes of flagged cuts. review.jsonl records the evidence,
including unchanged cuts on a cover so the entire layout can be checked.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from dictionary import Scan, plane_path, read_scans
from PIL import Image

from glyph_atlas import dictionary_separators
from glyph_atlas.dictionary_cover import cover_regions
from glyph_atlas.dictionary_ink import propose
from glyph_atlas.dictionary_leaf import Candidate
from glyph_atlas.schema import Box


def refine(
    scan: Scan,
    page: Image.Image,
    *,
    review_covers: bool = False,
    separators_only: bool = False,
    trim_rules: bool = False,
) -> tuple[Scan, list[dict]]:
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
    if review_covers:
        regions = cover_regions(page, [candidate.box for candidate in candidates])
        # A sparse text page can also have a scale and a shelf label. Defer the
        # entire page if any headword or text in the title column is at risk.
        if regions and not any(
            cut.role == "headword" or (region == "title" and cut.role == "gloss")
            for cut, region in zip(targets, regions, strict=True)
        ):
            for cut, region in zip(targets, regions, strict=True):
                role = {"ruler": "mark", "title": "heading", "label": "unknown"}[region]
                flags = [f"cover_{region}"]
                if cut.role in ("heading", "mark") and cut.role != role:
                    flags.append("role_preserved")
                    role = cut.role
                audit.append(
                    {
                        "page": scan.page,
                        "id": cut.id,
                        "role": cut.role,
                        "proposed_role": role,
                        "was": cut.box,
                        "box": cut.box,
                        "flags": flags,
                    }
                )
                cut.role = role
            return Scan.model_validate(result.model_dump()), audit
    if separators_only:
        known = [c.box for c, cut in zip(candidates, targets, strict=True) if cut.role == "mark"]
        for mark in dictionary_separators.propose(page, candidates, known_marks=known):
            cut = targets[mark.gloss]
            box = mark.box
            revised = box.x, box.y, box.x + box.w, box.y + box.h
            audit.append(
                {
                    "page": scan.page,
                    "id": cut.id,
                    "role": cut.role,
                    "proposed_role": "mark",
                    "was": cut.box,
                    "box": revised,
                    "flags": ["separator"],
                    "headword": targets[mark.headword].id,
                    "correlation": mark.correlation,
                }
            )
            cut.box, cut.role = revised, "mark"
        return Scan.model_validate(result.model_dump()), audit

    for cut, suggestion in zip(targets, propose(page, candidates, trim_rules=trim_rules), strict=True):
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


def run(
    source: Path,
    images: Path,
    output: Path,
    *,
    review_covers: bool = False,
    separators_only: bool = False,
    trim_rules: bool = False,
    strokes: bool = False,
) -> None:
    """Use original scans from the sha256/first-two-digit cache layout."""
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "staged"
        stage.mkdir()
        _write(
            source,
            images,
            stage,
            review_covers=review_covers,
            separators_only=separators_only,
            trim_rules=trim_rules,
            strokes=strokes,
        )
        stage.rename(output)


def _write(
    source: Path,
    images: Path,
    output: Path,
    *,
    review_covers: bool = False,
    separators_only: bool = False,
    trim_rules: bool = False,
    strokes: bool = False,
) -> None:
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
                        updated, changes = refine(
                            scan,
                            page,
                            review_covers=review_covers,
                            separators_only=separators_only,
                            trim_rules=trim_rules,
                        )
            print(updated.model_dump_json(), file=predictions)
            flagged = {row["id"] for row in changes if row["flags"]}
            for cut, previous in zip(updated.cuts, scan.cuts, strict=True):
                if cut.id in flagged:
                    cut.box, cut.role = previous.box, previous.role
            print(updated.model_dump_json(), file=unflagged)
            for row in changes:
                print(json.dumps(row, ensure_ascii=False), file=review)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("predictions", type=Path)
    parser.add_argument("images", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument(
        "--review-covers",
        action="store_true",
        help="Propose roles on photographed covers with a ruler and shelf label",
    )
    parser.add_argument(
        "--separators-only",
        action="store_true",
        help="Review separator roles on existing cuts without adjusting other boundaries",
    )
    parser.add_argument(
        "--trim-rules", action="store_true", help="Propose separated vertical rule trims for review"
    )
    parser.add_argument(
        "--strokes",
        action="store_true",
        help="Propose bounds and optional visibility masks using stroke ownership",
    )
    args = parser.parse_args()
    run(
        args.predictions,
        args.images,
        args.output,
        review_covers=args.review_covers,
        separators_only=args.separators_only,
        trim_rules=args.trim_rules,
        strokes=args.strokes,
    )
