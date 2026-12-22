"""Propose non-destructive in-place box readjustments without recropping a book.

Reads a JSONL of existing crops (`{"id", "image", "box": {"x", "y", "w", "h"}}`),
runs the guarded box refiner (`glyph_atlas.refine.Refiner.refine_inplace`), and writes
one proposal per row preserving every crop ID and original box.

    python scripts/refine_crops_inplace.py --input crops.jsonl --output proposals.jsonl
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

from glyph_atlas import refine
from glyph_atlas.schema import Box


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, required=True, help="JSONL of crops with id, image, and box")
    parser.add_argument("--output", type=Path, required=True, help="JSONL of proposed in-place adjustments")
    parser.add_argument("--model", type=Path, default=refine.MODEL, help="ONNX refiner model path")
    parser.add_argument("--rounds", type=int, default=2, help="refinement rounds")
    parser.add_argument("--min-gain", type=float, default=0.04, help="minimum expected IoU gain to accept a move")
    parser.add_argument("--min-overlap", type=float, default=0.35, help="minimum IoU with original box to prevent drift")
    parser.add_argument("--no-guard-radicals", action="store_true", help="disable horizontal radical shrink veto")
    args = parser.parse_args()

    rows = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_image: dict[str, list[tuple[int, dict]]] = defaultdict(list)
    for idx, row in enumerate(rows):
        by_image[row["image"]].append((idx, row))

    refiner = refine.Refiner(args.model, rounds=args.rounds)
    out: list[dict | None] = [None] * len(rows)
    changed = 0
    vetoed = 0

    for image_path, items in by_image.items():
        with Image.open(image_path) as handle:
            grey = np.asarray(handle.convert("L"))
        boxes = [
            Box(
                x=round(row["box"]["x"]),
                y=round(row["box"]["y"]),
                w=max(1, round(row["box"]["w"])),
                h=max(1, round(row["box"]["h"])),
            )
            for _, row in items
        ]
        proposals = refiner.refine_inplace(
            grey,
            boxes,
            min_gain=args.min_gain,
            min_overlap=args.min_overlap,
            guard_radicals=not args.no_guard_radicals,
        )
        for (idx, row), prop in zip(items, proposals, strict=True):
            if prop.changed:
                changed += 1
            if prop.vetoed_sides:
                vetoed += 1
            out[idx] = {
                "id": row["id"],
                "image": image_path,
                "changed": prop.changed,
                "original_box": prop.original.model_dump(),
                "box": prop.box.model_dump(),
                "expected_before": round(prop.expected_before, 4),
                "expected_after": round(prop.expected_after, 4),
                "vetoed_sides": list(prop.vetoed_sides),
            }

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "\n".join(json.dumps(item, ensure_ascii=False) for item in out if item is not None) + "\n",
        encoding="utf-8",
    )
    print(f"Processed {len(rows)} crops -> {changed} adjusted, {vetoed} radical-shrink vetoes -> {args.output}")


if __name__ == "__main__":
    main()
