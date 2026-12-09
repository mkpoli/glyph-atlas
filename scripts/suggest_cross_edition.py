#!/usr/bin/env python3
"""Generate non-overwriting cross-edition headword suggestions for confirmed same-lineage printings.

Reads explicit `lineage` groups from `data/sources/*.yaml` and per-edition ordered headword TSVs
from `out/edition-headwords/<edition>.tsv` (produced by `scripts/export_edition_headwords.py`),
and writes a JSON summary of verified-to-unverified suggestions.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from glyph_atlas.edition_suggestions import (
    load_excluded_volumes,
    load_lineages,
    read_edition_tsv,
    suggest_for_lineage,
)

REPO = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sources", type=Path, default=REPO / "data/sources")
    parser.add_argument("--headwords", type=Path, default=REPO / "out/edition-headwords")
    parser.add_argument("--out", type=Path, default=REPO / "out/edition-headwords/cross-edition-suggestions.json")
    parser.add_argument("--corpus", help="restrict to one corpus (e.g. yunhui, guangyun)")
    parser.add_argument("--min-bracket-anchors", type=int, default=2)
    args = parser.parse_args(argv)
    if args.min_bracket_anchors < 1:
        parser.error("--min-bracket-anchors must be >= 1")

    lineages = load_lineages(args.sources)
    excluded_volumes = load_excluded_volumes(args.sources)
    all_suggestions: list[dict] = []
    summary: dict[str, dict] = {}

    for (corpus, lineage), edition_keys in lineages.items():
        if args.corpus and corpus != args.corpus:
            continue
        editions = {}
        for key in edition_keys:
            tsv = args.headwords / f"{key}.tsv"
            if tsv.exists():
                editions[key] = read_edition_tsv(tsv)
        if len(editions) < 2:
            continue
        found = suggest_for_lineage(
            f"{corpus}:{lineage}",
            editions,
            excluded_volumes=excluded_volumes,
            min_bracket_anchors=args.min_bracket_anchors,
        )
        kinds = Counter(s.match_kind for s in found)
        diffs = sum(1 for s in found if s.suggested_char != s.target_char)
        summary[f"{corpus}:{lineage}"] = {
            "editions": sorted(editions),
            "suggestions": len(found),
            "relabel_or_fill": diffs,
            "by_kind": dict(sorted(kinds.items())),
        }
        all_suggestions.extend(s.to_dict() for s in found)

    payload = {
        "lineages": summary,
        "total_suggestions": len(all_suggestions),
        "suggestions": all_suggestions,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"lineages": summary, "total_suggestions": len(all_suggestions)}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
