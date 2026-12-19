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

from dictionary import Scan, read_scans
from PIL import Image

from glyph_atlas.dictionary_cover import cover_regions
from glyph_atlas.dictionary_ink import propose
from glyph_atlas.dictionary_leaf import Candidate
from glyph_atlas.schema import Box


def refine(scan: Scan, page: Image.Image, *, review_covers: bool = False) -> tuple[Scan, list[dict]]:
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


def run(source: Path, images: Path, output: Path, *, review_covers: bool = False) -> None:
    """Use original scans from the sha256/first-two-digit cache layout."""
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as folder:
        stage = Path(folder) / "staged"
        stage.mkdir()
        _write(source, images, stage, review_covers=review_covers)
        stage.rename(output)


def _write(source: Path, images: Path, output: Path, *, review_covers: bool) -> None:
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
                    updated, changes = refine(scan, page, review_covers=review_covers)
            print(updated.model_dump_json(), file=predictions)
            flagged = {row["id"] for row in changes if row["flags"]}
            for cut, previous in zip(updated.cuts, scan.cuts, strict=True):
                if cut.id in flagged:
                    cut.box = previous.box
                    cut.role = previous.role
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
    args = parser.parse_args()
    run(args.predictions, args.images, args.output, review_covers=args.review_covers)
