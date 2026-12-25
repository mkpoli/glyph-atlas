"""List the roles of a movable-type dataset's published crops, for `crop_roles.py` to prepare.

    python3 scripts/atlas3/type_roles.py work/DATASET roles.jsonl [--skip DOCUMENT ...]
    python3 scripts/atlas3/crop_roles.py roles.jsonl planned --packs work/atlas-v3/out/packs

Each crop's detected role is read from the dataset and kept where the published page's layout bears it out
(`glyph_atlas.type_roles`). A detected crop that was redrawn, removed or given a role since is left as it is. A
crop cut from a transcribed line has no detected role, and is judged as running text by its present box.
`--skip` names a document whose pages are no running text, such as a map.
"""

from __future__ import annotations

import argparse
import gzip
import json
import sqlite3
from collections import Counter, defaultdict
from contextlib import closing
from pathlib import Path

import pyarrow.parquet as pq
from build import OUT, PAGE

from glyph_atlas import type_roles


def bindings(out: Path, dataset: Path, skip: set[str]):
    """Each crop's binding, or the reason a detected role is not given."""
    detected: dict[str, dict[str, tuple[str, tuple]]] = defaultdict(dict)
    units = pq.read_table(dataset / "units.parquet", columns=["id", "document_id", "page_id", "box", "meta"])
    for unit in units.to_pylist():
        role = json.loads(unit["meta"] or "{}").get("typeset_role")
        if role and unit["document_id"] not in skip:
            box = tuple(round(unit["box"][k]) for k in "xywh")
            detected[unit["page_id"]][unit["id"]] = role, box
    with closing(sqlite3.connect((out / "atlas.sqlite").resolve().as_uri() + "?mode=ro", uri=True)) as atlas:
        for key, roles in sorted(detected.items()):
            page = atlas.execute("SELECT id, rev FROM pages WHERE key=?", (key,)).fetchone()
            if not page:
                raise SystemExit(f"{key}: not published")
            first = page[0] * PAGE
            cuts = dict(
                atlas.execute(
                    "SELECT id - ?, cut FROM crops WHERE id >= ? AND id < ?", (first, first, first + PAGE)
                )
            )
            with gzip.open(out / "pages" / f"{page[0]}-{page[1]}.json.gz") as f:
                crops = [c for c in json.load(f)["crops"] if not c.get("retired") and c.get("box")]
            boxes = [tuple(c["box"][k] for k in "xywh") for c in crops]
            # A crop with a character and no detected role was cut from a transcribed line.
            now = [
                roles.get(c["id"]) or (type_roles.LINE if c.get("label") else None, box)
                for c, box in zip(crops, boxes, strict=True)
            ]
            # A role given since stands in for the detector's, and a redrawn box has none.
            seen = [
                c.get("role") or (role if box == drawn else None)
                for c, box, (role, drawn) in zip(crops, boxes, now, strict=True)
            ]
            settled = type_roles.settle(boxes, seen)
            for crop, box, (role, drawn), kept in zip(crops, boxes, now, settled, strict=True):
                if role is None:
                    continue
                if box != drawn or crop.get("role") or crop.get("record_place") or crop["slot"] not in cuts:
                    yield "changed", None
                elif kept is None:
                    yield f"{role} not borne out", None
                else:
                    x, y, w, h = box
                    yield (
                        kept.value,
                        {
                            "id": crop["id"],
                            "page": key,
                            "image": crop["image"],
                            "cut": cuts[crop["slot"]],
                            "box": [x, y, x + w, y + h],
                            "role": kept.value,
                        },
                    )


def main():
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--skip", nargs="*", default=[], metavar="DOCUMENT")
    args = parser.parse_args()
    counts = Counter()
    with args.output.open("x", encoding="utf-8") as out:
        for outcome, binding in bindings(OUT, args.dataset, set(args.skip)):
            counts[outcome] += 1
            if binding:
                out.write(json.dumps(binding, ensure_ascii=False) + "\n")
    for outcome, count in counts.most_common():
        print(f"{count:>8} {outcome}")


if __name__ == "__main__":
    main()
