#!/usr/bin/env python3
"""Extract dictionary 俗字/訛字/古文/或體 -> grapheme links and write a dry-run audit report.

    uv run scripts/extract_dict_graphemes.py \
        --cache cache --out work/dict-graphemes \
        --mirror work/atlas-v3/out/mirror.sqlite

Outputs under `--out`:
- `links.tsv`        — extracted `attested` (and optional LLM `derived`) grapheme links
- `ambiguous.jsonl`  — entries with variant cues not settled by deterministic rules
- `report.md`        — per-dictionary counts, published crop coverage, and stratified samples
"""
from __future__ import annotations

import argparse
import csv
import json
import shlex
import sqlite3
import sys
from collections import Counter, defaultdict
from dataclasses import asdict
from pathlib import Path

import yaml

from glyph_atlas.dict_graphemes import (
    AmbiguousEntry,
    GraphemeLink,
    classify_ambiguous,
    discover_sources,
    extract_links,
    load_llm_decisions,
    subprocess_llm_runner,
)

LINK_COLUMNS = (
    "source",
    "entry_id",
    "char",
    "char_grapheme",
    "target_char",
    "target_grapheme",
    "relation",
    "tier",
    "confidence",
    "method",
    "reason",
    "gloss",
)


def source_prefixes(sources_dir: Path) -> dict[str, list[str]]:
    """Map each dictionary `source_id` to the `<prefix>-<copy>` unit ID prefixes used in `mirror.sqlite`."""
    out: dict[str, list[str]] = {}
    for p in sorted(sources_dir.glob("*.yaml")):
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            continue
        pref = data.get("prefix")
        copies = data.get("copies")
        if not pref or not isinstance(copies, list):
            continue
        prefixes = [f"{pref}-{c['id']}" for c in copies if isinstance(c, dict) and c.get("id")]
        if prefixes:
            out[p.stem] = prefixes
    # Guangyun uses `gy-<copy>` across editions.
    out.setdefault("guangyun-zecuntang", ["gy-chongxiu", "gy-naj", "gy-jusong", "gy-photographs", "gy-song", "gy-ioc"])
    return out


def count_published_crops(
    mirror_path: Path,
    links: list[GraphemeLink],
    prefixes_by_source: dict[str, list[str]],
) -> dict[str, int]:
    """Count how many live published crops in `mirror.sqlite` each source's links match."""
    if not mirror_path.exists():
        return {}
    by_source: dict[str, set[str]] = defaultdict(set)
    for lnk in links:
        by_source[lnk.source].add(lnk.entry_id)

    db = sqlite3.connect(f"file:{mirror_path}?mode=ro", uri=True)
    counts: dict[str, int] = {}
    try:
        for source, entry_ids in by_source.items():
            prefixes = prefixes_by_source.get(source, [])
            if not prefixes:
                continue
            matched = 0
            # Batch lookup `<prefix>:<entry_id>:0` in mirror.sqlite `ids`.
            candidates = [f"{pref}:{eid}:0" for pref in prefixes for eid in entry_ids]
            for i in range(0, len(candidates), 900):
                chunk = candidates[i : i + 900]
                qs = ",".join("?" for _ in chunk)
                row = db.execute(f"SELECT count(*) FROM ids WHERE text IN ({qs})", chunk).fetchone()
                matched += int(row[0]) if row else 0
            counts[source] = matched
    finally:
        db.close()
    return counts


def write_report(
    out_path: Path,
    per_source_stats: dict[str, dict[str, int]],
    links: list[GraphemeLink],
    published_counts: dict[str, int],
    samples_per_source: int,
) -> None:
    by_source: dict[str, list[GraphemeLink]] = defaultdict(list)
    for lnk in links:
        by_source[lnk.source].append(lnk)

    lines = [
        "# Dictionary Auto-Grapheme Audit Report",
        "",
        "| Source | Entries | Links | Already Same | Ambiguous | Published Crops Matched |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ]
    tot_entries = tot_links = tot_same = tot_amb = tot_pub = 0
    for src, st in sorted(per_source_stats.items()):
        pub = published_counts.get(src, 0)
        tot_entries += st["entries"]
        tot_links += len(by_source[src])
        tot_same += st["already_same_grapheme"]
        tot_amb += st["ambiguous"]
        tot_pub += pub
        lines.append(
            f"| `{src}` | {st['entries']:,} | {len(by_source[src]):,} | "
            f"{st['already_same_grapheme']:,} | {st['ambiguous']:,} | {pub:,} |"
        )
    lines.append(
        f"| **Total** | **{tot_entries:,}** | **{tot_links:,}** | "
        f"**{tot_same:,}** | **{tot_amb:,}** | **{tot_pub:,}** |"
    )

    rel_counts = Counter(lnk.relation for lnk in links)
    tier_counts = Counter(lnk.tier for lnk in links)
    lines += [
        "",
        "## Breakdown",
        "",
        "- **By tier:** " + ", ".join(f"`{k}`: {v:,}" for k, v in tier_counts.most_common()),
        "- **By relation:** " + ", ".join(f"`{k}`: {v:,}" for k, v in rel_counts.most_common()),
        "",
        "## Samples by Source",
    ]

    for src in sorted(by_source):
        src_links = by_source[src]
        if not src_links:
            continue
        lines += [
            "",
            f"### `{src}` ({len(src_links):,} links)",
            "",
            "| Entry | Headword | Target | Target Grapheme | Relation | Rule | Gloss |",
            "| --- | --- | --- | --- | --- | --- | --- |",
        ]
        step = max(1, len(src_links) // max(1, samples_per_source))
        for lnk in src_links[::step][:samples_per_source]:
            gloss = lnk.gloss.replace("|", "\\|").replace("\n", " ")[:48]
            lines.append(
                f"| `{lnk.entry_id}` | {lnk.char} | {lnk.target_char} | `{lnk.target_grapheme}` | "
                f"`{lnk.relation}` | `{lnk.reason}` | {gloss} |"
            )

    out_path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--cache", type=Path, default=Path("cache"), help="Path to cached dictionary texts")
    ap.add_argument("--sources-dir", type=Path, default=Path("data/sources"), help="Path to data/sources YAML directory")
    ap.add_argument("--sources", nargs="*", help="Subset of source IDs to process (default: all discovered)")
    ap.add_argument("--out", type=Path, required=True, help="Output directory for links.tsv, ambiguous.jsonl, report.md")
    ap.add_argument("--mirror", type=Path, default=None, help="Optional path to atlas3 mirror.sqlite for published crop counts")
    ap.add_argument("--llm-jsonl", type=Path, default=None, help="Optional pre-computed LLM decisions JSONL to merge")
    ap.add_argument("--llm-cmd", type=str, default=None, help="Optional shell command reading ambiguous JSONL on stdin and writing LLMDecision JSONL on stdout")
    ap.add_argument("--min-confidence", type=float, default=0.7, help="Minimum confidence for LLM decisions (default: 0.7)")
    ap.add_argument("--samples", type=int, default=12, help="Sample rows per dictionary in report.md")
    args = ap.parse_args(argv)

    readers = discover_sources(args.cache)
    if args.sources:
        missing = [s for s in args.sources if s not in readers]
        if missing:
            print(f"error: unknown or uncached sources: {', '.join(missing)}", file=sys.stderr)
            print(f"available: {', '.join(sorted(readers))}", file=sys.stderr)
            return 2
        selected = args.sources
    else:
        selected = sorted(readers)

    all_links: list[GraphemeLink] = []
    all_ambiguous: list[AmbiguousEntry] = []
    per_source_stats: dict[str, dict[str, int]] = {}

    for src in selected:
        entries = readers[src]()
        links, ambiguous, stats = extract_links(entries)
        all_links.extend(links)
        all_ambiguous.extend(ambiguous)
        per_source_stats[src] = stats

    if args.llm_jsonl:
        from glyph_atlas.dict_graphemes import decisions_to_links
        decisions = load_llm_decisions(args.llm_jsonl)
        all_links.extend(decisions_to_links(all_ambiguous, decisions, min_confidence=args.min_confidence))
    elif args.llm_cmd:
        runner = subprocess_llm_runner(shlex.split(args.llm_cmd))
        all_links.extend(classify_ambiguous(all_ambiguous, runner, min_confidence=args.min_confidence))

    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "links.tsv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh, delimiter="\t")
        w.writerow(LINK_COLUMNS)
        for lnk in all_links:
            w.writerow([getattr(lnk, col) or "" for col in LINK_COLUMNS])

    with (args.out / "ambiguous.jsonl").open("w", encoding="utf-8") as fh:
        for amb in all_ambiguous:
            fh.write(json.dumps(asdict(amb), ensure_ascii=False) + "\n")

    published_counts = (
        count_published_crops(args.mirror, all_links, source_prefixes(args.sources_dir))
        if args.mirror
        else {}
    )
    write_report(args.out / "report.md", per_source_stats, all_links, published_counts, args.samples)

    print(
        f"wrote {len(all_links):,} links, {len(all_ambiguous):,} ambiguous entries "
        f"across {len(selected)} sources to {args.out}"
    )
    if published_counts:
        print(f"published crops matched in mirror: {sum(published_counts.values()):,}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
