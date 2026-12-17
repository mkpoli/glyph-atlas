"""Build apps/cloudflare/src/graphemeIdsVariantsData.ts from data/vocab/grapheme-ids-variants.yaml."""
from __future__ import annotations

import json
from pathlib import Path

import yaml

from glyph_atlas import representation

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data" / "vocab" / "grapheme-ids-variants.yaml"
TARGET = ROOT / "apps" / "cloudflare" / "src" / "graphemeIdsVariantsData.ts"


def build() -> str:
    raw = yaml.safe_load(SOURCE.read_text(encoding="utf-8")) or {}
    out: dict[str, list[str]] = {}
    for head, entries in (raw.get("graphemes") or {}).items():
        seen: list[str] = []
        for entry in entries or []:
            ids = entry["ids"] if isinstance(entry, dict) else str(entry)
            ids = representation.typed(ids).value
            if ids not in seen:
                seen.append(ids)
        if seen:
            out[head] = seen
    return (
        "// Written by scripts/build_grapheme_ids_variants.py from data/vocab/grapheme-ids-variants.yaml; edit neither here.\n"
        f"export const GRAPHEME_IDS_VARIANTS: Record<string, readonly string[]> = {json.dumps(out, ensure_ascii=False, indent=2)};\n"
    )


def main() -> int:
    TARGET.write_text(build(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
