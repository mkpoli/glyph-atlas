"""Triage existing crops into in-place polish (`polish_inplace`) vs whole-page recut (`flag_recut`).

Reads a JSONL of existing crops (`{"id", "image", "box": {"x", "y", "w", "h"}}`),
runs the guarded RGB box refiner (`glyph_atlas.refine.Refiner.refine_inplace`), and writes
one proposal per row preserving every crop ID and original box. Pages with clustered
out-of-range detections can optionally be written to `--recut-pages`.

    python scripts/refine_crops_inplace.py --input crops.jsonl --output proposals.jsonl --recut-pages recut.jsonl
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

import numpy as np
from PIL import Image

from glyph_atlas import refine
from glyph_atlas.schema import Box


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--input", type=Path, required=True, help="JSONL of crops with id, image, and box")
    parser.add_argument("--output", type=Path, required=True, help="JSONL of proposed in-place adjustments")
    parser.add_argument("--recut-pages", type=Path, help="optional JSONL of pages flagged for whole-page recut")
    parser.add_argument("--model", type=Path, default=refine.MODEL, help="ONNX refiner model path")
    parser.add_argument("--rounds", type=int, default=2, help="refinement rounds")
    parser.add_argument("--min-gain", type=float, default=0.04, help="minimum expected IoU gain to polish in place")
    parser.add_argument("--polish-min-iou", type=float, default=0.45, help="minimum starting expected IoU to polish")
    parser.add_argument("--polish-min-overlap", type=float, default=0.50, help="minimum IoU with original box to polish")
    parser.add_argument("--recut-iou", type=float, default=0.35, help="starting expected IoU below which to flag recut")
    parser.add_argument("--recut-overlap", type=float, default=0.40, help="IoU below which a moved box flags recut")
    parser.add_argument("--no-guard-radicals", action="store_true", help="disable horizontal radical shrink veto")
    args = parser.parse_args()

    rows = [json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines() if line.strip()]
    by_image: dict[str, list[tuple[int, dict]]] = defaultdict(list)
    for idx, row in enumerate(rows):
        by_image[row["image"]].append((idx, row))

    refiner = refine.Refiner(args.model, rounds=args.rounds)
    out: list[dict | None] = [None] * len(rows)
    counts: Counter[str] = Counter()
    vetoed = 0
    recut_pages: list[dict] = []

    for image_path, items in by_image.items():
        with Image.open(image_path) as handle:
            rgb = np.asarray(handle.convert("RGB"))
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
            rgb,
            boxes,
            min_gain=args.min_gain,
            polish_min_iou=args.polish_min_iou,
            polish_min_overlap=args.polish_min_overlap,
            recut_iou=args.recut_iou,
            recut_overlap=args.recut_overlap,
            guard_radicals=not args.no_guard_radicals,
        )
        if refine.should_recut_page(proposals):
            recut_pages.append({
                "image": image_path,
                "total": len(proposals),
                "flagged": sum(1 for p in proposals if p.triage == "flag_recut"),
                "polished": sum(1 for p in proposals if p.triage == "polish_inplace"),
            })
        for (idx, row), prop in zip(items, proposals, strict=True):
            counts[prop.triage] += 1
            if prop.vetoed_sides:
                vetoed += 1
            out[idx] = {
                "id": row["id"],
                "image": image_path,
                "triage": prop.triage,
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
    if args.recut_pages:
        args.recut_pages.parent.mkdir(parents=True, exist_ok=True)
        args.recut_pages.write_text(
            "\n".join(json.dumps(item, ensure_ascii=False) for item in recut_pages) + "\n",
            encoding="utf-8",
        )
    print(
        f"Processed {len(rows)} crops -> polish_inplace={counts['polish_inplace']}, "
        f"flag_recut={counts['flag_recut']}, keep={counts['keep']}, "
        f"vetoed={vetoed}, recut_pages={len(recut_pages)} -> {args.output}"
    )


if __name__ == "__main__":
    main()
