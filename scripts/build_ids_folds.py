"""Write the curated lossless IDS component folds as the Worker reads them.

Reads `data/vocab/ids-folds.tsv`, validates every entry against `glyph_atlas.custom_parts` and
`glyph_atlas.representation`, and writes `apps/cloudflare/src/idsFoldsData.ts`.

    uv run scripts/build_ids_folds.py
"""

from __future__ import annotations

import json
from pathlib import Path

from glyph_atlas import custom_parts, ids_folds, representation

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "apps" / "cloudflare" / "src" / "idsFoldsData.ts"


def validate() -> dict[str, str]:
    """Validate every entry in `data/vocab/ids-folds.tsv` and return the fold mapping."""
    folds = ids_folds.table()
    cp_folded = custom_parts.table().folded
    for sequence, component in folds.items():
        if not representation.described(sequence):
            raise ValueError(f"IDS fold sequence is not a well-formed IDS: {sequence!r}")
        if not representation.described(component) and (len(component) != 1 or representation.is_sequence(component)):
            raise ValueError(f"IDS fold target must be a single component character or a well-formed IDS: {sequence!r} -> {component!r}")
        if sequence in cp_folded:
            raise ValueError(f"IDS fold {sequence!r} collides with custom_parts fold {cp_folded[sequence]!r}")
    return folds


def module() -> str:
    """The curated lossless IDS component folds as a TypeScript data module."""
    folds = validate()
    return (
        "// Written by scripts/build_ids_folds.py from data/vocab/ids-folds.tsv; edit neither here.\n"
        "/** Curated lossless IDS component folds (e.g. ⿰口口 -> 吅, ⿱艹⿱歮糸 -> ⿱蕋糸) applied to IDS forms. */\n"
        f"export const IDS_COMPONENT_FOLDS: Record<string, string> = {json.dumps(folds, ensure_ascii=False, separators=(',', ':'))};\n"
    )


def main() -> int:
    MODULE.write_text(module(), encoding="utf-8")
    print(f"{len(ids_folds.table())} curated lossless IDS component folds")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
