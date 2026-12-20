#!/usr/bin/env python3
"""Audit generated grapheme families for questionable merges after a kanji-variants rebuild.

Surfaces four candidate review categories without mutating any data files:
1. Indirect Shuowen collisions: distinct Shuowen headwords sharing a grapheme family without a direct edge.
2. Guangyun-only reading conflicts: two Guangyun headwords in one family with disjoint readings where at least
   one is absent from the Shuowen (the automatic two-dictionary guard requires both dictionaries).
3. Thin Unihan kMatthews-only merges: merged pairs whose sole merge source is Unihan kMatthews.
4. Optional --diff <old-characters.tsv>: every character whose grapheme assignment moved.
"""

from __future__ import annotations

import argparse
import collections
import csv
import itertools
import json
from pathlib import Path
from typing import Any

from glyph_atlas.shape_families import Headwords

DEFAULT_VOCAB = Path(__file__).resolve().parents[1] / "data" / "vocab"


def read_tsv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8") as handle:
        header: list[str] | None = None
        for line in handle:
            if not line.startswith("#"):
                header = line.rstrip("\n").split("\t")
                break
        if not header:
            return []
        return list(csv.DictReader(handle, fieldnames=header, delimiter="\t"))


def audit(vocab: Path, baseline_characters: Path | None = None) -> dict[str, Any]:
    headwords_rows = read_tsv(vocab / "headword-readings.tsv")
    hw = Headwords(headwords_rows)

    sw_heads: set[str] = set()
    gy_readings: dict[str, set[str]] = collections.defaultdict(set)
    for row in headwords_rows:
        if row["role"] != "head":
            continue
        if row["dictionary"] == "shuowen":
            sw_heads.add(row["char"])
        elif row["dictionary"] == "guangyun":
            gy_readings[row["char"]].add(row["reading"])

    family_members: dict[str, set[str]] = collections.defaultdict(set)
    direct_pairs: set[frozenset[str]] = set()
    merge_edges: dict[tuple[str, str], list[dict[str, str]]] = collections.defaultdict(list)
    for row in read_tsv(vocab / "grapheme-families.tsv"):
        if row["role"] != "merge":
            continue
        head, a, b = row["head"], row["a"], row["b"]
        family_members[head].update((a, b))
        direct_pairs.add(frozenset((a, b)))
        pair = (a, b) if a <= b else (b, a)
        merge_edges[pair].append(row)

    indirect_shuowen: list[dict[str, Any]] = []
    guangyun_only_conflicts: list[dict[str, Any]] = []
    for head, members in sorted(family_members.items()):
        sw_in = sorted(m for m in members if m in sw_heads)
        for a, b in itertools.combinations(sw_in, 2):
            if frozenset((a, b)) in direct_pairs:
                continue
            if hw.entries_apart((a,), (b,)) and not hw.one_entry((a,), (b,)):
                indirect_shuowen.append({"head": head, "a": a, "b": b})

        gy_in = sorted(m for m in members if m in gy_readings)
        for a, b in itertools.combinations(gy_in, 2):
            if a in sw_heads and b in sw_heads:
                continue
            if gy_readings[a].isdisjoint(gy_readings[b]):
                guangyun_only_conflicts.append({
                    "head": head,
                    "a": a,
                    "b": b,
                    "a_readings": sorted(gy_readings[a]),
                    "b_readings": sorted(gy_readings[b]),
                })

    matthews_only: list[dict[str, Any]] = []
    for (a, b), rows in sorted(merge_edges.items()):
        sources = {r["source"] for r in rows}
        if sources == {"unihan"} and all("kMatthews" in r["detail"] for r in rows):
            matthews_only.append({"head": rows[0]["head"], "a": a, "b": b, "detail": rows[0]["detail"]})

    moved: list[dict[str, str]] = []
    if baseline_characters is not None:
        old = {r["code_point"]: r["grapheme"] for r in read_tsv(baseline_characters)}
        for r in read_tsv(vocab / "characters.tsv"):
            cp = r["code_point"]
            if cp in old and old[cp] != r["grapheme"]:
                moved.append({"code_point": cp, "char": r["char"], "old": old[cp], "new": r["grapheme"]})

    return {
        "counts": {
            "indirect_shuowen": len(indirect_shuowen),
            "guangyun_only_conflicts": len(guangyun_only_conflicts),
            "matthews_only": len(matthews_only),
            "moved": len(moved),
        },
        "indirect_shuowen": indirect_shuowen,
        "guangyun_only_conflicts": guangyun_only_conflicts,
        "matthews_only": matthews_only,
        "moved": moved,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--vocab", type=Path, default=DEFAULT_VOCAB)
    parser.add_argument("--diff", type=Path, default=None, help="Baseline characters.tsv to compare grapheme moves")
    parser.add_argument("--limit", type=int, default=20, help="Max sample rows printed per category in text mode")
    parser.add_argument("--json", action="store_true", help="Emit full machine-readable JSON")
    args = parser.parse_args(argv)

    report = audit(args.vocab, args.diff)
    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0

    for key, label in (
        ("indirect_shuowen", "Indirect Shuowen collisions"),
        ("guangyun_only_conflicts", "Guangyun-only reading conflicts"),
        ("matthews_only", "Unihan kMatthews-only merges"),
        ("moved", "Moved characters vs baseline"),
    ):
        items = report[key]
        if key == "moved" and args.diff is None:
            continue
        print(f"{label}: {len(items)}")
        for item in items[: args.limit]:
            if key == "moved":
                print(f"  {item['code_point']} {item['char']}: {item['old']} -> {item['new']}")
            else:
                print(f"  {item['head']} {item['a']}/{item['b']}")
        if len(items) > args.limit:
            print(f"  ... ({len(items) - args.limit} more)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
