"""Cross-edition review suggestions between confirmed same-lineage dictionary printings.

For two editions belonging to the same explicitly declared textual lineage (`lineage` in
`data/sources/*.yaml`), human-verified headwords (`tier == "reviewed"`) in one edition can
propose non-overwriting hints for unverified, flagged, or unlabelled counterparts in another.

Only editions sharing both `corpus` and an explicit `lineage` key are compared, per-volume
`lineage: null` overrides exclude replacement volumes (such as `guangyun-jusong` vol. 4), and
matches require surrounding anchor headwords so later additions, omissions, or unrelated
recensions never cross-pollinate.
"""
from __future__ import annotations

import csv
import difflib
from collections import defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import yaml

REQUIRED_TSV_COLUMNS = frozenset({"char", "locator", "tier", "crop_id"})


@dataclass(frozen=True)
class HeadwordRow:
    """One headword entry from an edition's ordered TSV (`char`, `locator`, `tier`, `crop_id`)."""

    char: str
    locator: str
    tier: str
    crop_id: str

    @property
    def volume(self) -> str:
        return self.locator.split(":", 1)[0] if ":" in self.locator else ""


@dataclass(frozen=True)
class EditionSuggestion:
    """A non-overwriting label suggestion from a verified same-lineage edition crop."""

    lineage: str
    target_edition: str
    target_crop_id: str
    target_locator: str
    target_char: str
    target_tier: str
    source_edition: str
    source_crop_id: str
    source_locator: str
    suggested_char: str
    match_kind: str
    left_anchors: int
    right_anchors: int

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def load_lineages(sources_dir: Path) -> dict[tuple[str, str], list[str]]:
    """Return `(corpus, lineage) -> [edition_key, ...]` for lineages with at least two copies."""
    groups: dict[tuple[str, str], list[str]] = defaultdict(list)
    for path in sorted(sources_dir.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        corpus = raw.get("corpus")
        copies = raw.get("copies")
        if not corpus or not isinstance(copies, list):
            continue
        for copy in copies:
            if not isinstance(copy, dict):
                continue
            lineage = copy.get("lineage")
            copy_id = copy.get("id")
            if isinstance(lineage, str) and lineage.strip() and copy_id:
                edition = f"{corpus}-{copy_id}"
                if edition not in groups[(corpus, lineage.strip())]:
                    groups[(corpus, lineage.strip())].append(edition)
    return {k: v for k, v in sorted(groups.items()) if len(v) >= 2}


def load_excluded_volumes(sources_dir: Path) -> dict[str, set[str]]:
    """Return `edition_key -> {volume, ...}` for volumes explicitly excluded via `lineage: null`."""
    excluded: dict[str, set[str]] = defaultdict(set)
    for path in sorted(sources_dir.glob("*.yaml")):
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        corpus = raw.get("corpus")
        copies = raw.get("copies")
        if not corpus or not isinstance(copies, list):
            continue
        for copy in copies:
            if not isinstance(copy, dict) or not copy.get("id"):
                continue
            copy_lineage = copy.get("lineage")
            vols = copy.get("volumes")
            if not isinstance(vols, list):
                continue
            edition = f"{corpus}-{copy['id']}"
            for v in vols:
                if isinstance(v, dict) and "lineage" in v and v["lineage"] != copy_lineage and v.get("volume"):
                    excluded[edition].add(str(v["volume"]))
    return dict(excluded)


def read_edition_tsv(path: Path) -> list[HeadwordRow]:
    """Read an unquoted edition headword TSV produced by `scripts/export_edition_headwords.py`."""
    rows: list[HeadwordRow] = []
    with path.open(encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh, delimiter="\t", quoting=csv.QUOTE_NONE)
        fields = set(reader.fieldnames or ())
        missing = REQUIRED_TSV_COLUMNS - fields
        if missing:
            raise ValueError(f"{path} is missing required TSV columns: {sorted(missing)}")
        for row in reader:
            rows.append(
                HeadwordRow(
                    char=(row.get("char") or "").strip(),
                    locator=(row.get("locator") or "").strip(),
                    tier=(row.get("tier") or "").strip(),
                    crop_id=(row.get("crop_id") or "").strip(),
                )
            )
    return rows


def _group_by_volume(rows: list[HeadwordRow]) -> dict[str, list[HeadwordRow]]:
    by_vol: dict[str, list[HeadwordRow]] = defaultdict(list)
    for row in rows:
        if row.volume:
            by_vol[row.volume].append(row)
    return by_vol


def align_volume_suggestions(
    source_edition: str,
    source_rows: list[HeadwordRow],
    target_edition: str,
    target_rows: list[HeadwordRow],
    *,
    lineage: str,
    min_bracket_anchors: int = 2,
    min_exact_block: int = 2,
) -> list[EditionSuggestion]:
    """Align one volume of two same-lineage editions and emit non-overwriting suggestions.

    - `exact-anchor`: `SequenceMatcher` matched a contiguous block of at least `min_exact_block`
      identical characters; emitted when `source` is `reviewed` and `target` is unreviewed.
    - `bracketed-substitution`: a 1:1 `replace` hunk flanked by at least `min_bracket_anchors`
      matching characters on BOTH sides (handles OCR/alignment errors or blank target labels
      while refusing ambiguous insertions, deletions, or adjacent duplicate characters).
    """
    if min_bracket_anchors < 1:
        raise ValueError("min_bracket_anchors must be >= 1")
    if min_exact_block < 1:
        raise ValueError("min_exact_block must be >= 1")
    if not source_rows or not target_rows:
        return []
    if not any(r.tier == "reviewed" and r.char for r in source_rows):
        return []
    if not any(r.tier != "reviewed" for r in target_rows):
        return []

    # Use distinct sentinel strings for blank target/source chars so blanks never spuriously match.
    src_seq = [r.char if r.char else f"\0s{i}" for i, r in enumerate(source_rows)]
    tgt_seq = [r.char if r.char else f"\0t{j}" for j, r in enumerate(target_rows)]
    opcodes = difflib.SequenceMatcher(None, src_seq, tgt_seq, autojunk=False).get_opcodes()

    out: list[EditionSuggestion] = []
    for idx, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        left_len = opcodes[idx - 1][2] - opcodes[idx - 1][1] if idx > 0 and opcodes[idx - 1][0] == "equal" else 0
        right_len = (
            opcodes[idx + 1][2] - opcodes[idx + 1][1]
            if idx + 1 < len(opcodes) and opcodes[idx + 1][0] == "equal"
            else 0
        )

        if tag == "equal":
            block_len = i2 - i1
            if block_len < min_exact_block:
                continue
            for offset in range(block_len):
                s_row = source_rows[i1 + offset]
                t_row = target_rows[j1 + offset]
                if s_row.tier != "reviewed" or not s_row.char:
                    continue
                if t_row.tier == "reviewed":
                    continue
                out.append(
                    EditionSuggestion(
                        lineage=lineage,
                        target_edition=target_edition,
                        target_crop_id=t_row.crop_id,
                        target_locator=t_row.locator,
                        target_char=t_row.char,
                        target_tier=t_row.tier,
                        source_edition=source_edition,
                        source_crop_id=s_row.crop_id,
                        source_locator=s_row.locator,
                        suggested_char=s_row.char,
                        match_kind="exact-anchor",
                        left_anchors=offset,
                        right_anchors=block_len - 1 - offset,
                    )
                )
        elif tag == "replace" and (i2 - i1) == (j2 - j1) == 1:
            if left_len < min_bracket_anchors or right_len < min_bracket_anchors:
                continue
            s_row = source_rows[i1]
            t_row = target_rows[j1]
            if s_row.tier != "reviewed" or not s_row.char:
                continue
            if t_row.tier == "reviewed":
                continue
            # Avoid propagating a duplicate character from the source onto an adjacent distinct target headword.
            prev_tgt = target_rows[j1 - 1].char if j1 > 0 else ""
            next_tgt = target_rows[j1 + 1].char if j1 + 1 < len(target_rows) else ""
            if s_row.char in (prev_tgt, next_tgt):
                continue
            out.append(
                EditionSuggestion(
                    lineage=lineage,
                    target_edition=target_edition,
                    target_crop_id=t_row.crop_id,
                    target_locator=t_row.locator,
                    target_char=t_row.char,
                    target_tier=t_row.tier,
                    source_edition=source_edition,
                    source_crop_id=s_row.crop_id,
                    source_locator=s_row.locator,
                    suggested_char=s_row.char,
                    match_kind="bracketed-substitution",
                    left_anchors=left_len,
                    right_anchors=right_len,
                )
            )
    return out


def suggest_for_lineage(
    lineage: str,
    editions: dict[str, list[HeadwordRow]],
    *,
    excluded_volumes: dict[str, set[str]] | None = None,
    min_bracket_anchors: int = 2,
    min_exact_block: int = 2,
) -> list[EditionSuggestion]:
    """Generate all directed cross-edition suggestions across editions in one lineage."""
    excluded = excluded_volumes or {}
    by_vol = {ed: _group_by_volume(rows) for ed, rows in editions.items()}
    suggestions: list[EditionSuggestion] = []
    names = sorted(editions)
    for src in names:
        src_excl = excluded.get(src, set())
        for tgt in names:
            if src == tgt:
                continue
            tgt_excl = excluded.get(tgt, set())
            shared_vols = sorted((set(by_vol[src]) & set(by_vol[tgt])) - src_excl - tgt_excl)
            for vol in shared_vols:
                suggestions.extend(
                    align_volume_suggestions(
                        src,
                        by_vol[src][vol],
                        tgt,
                        by_vol[tgt][vol],
                        lineage=lineage,
                        min_bracket_anchors=min_bracket_anchors,
                        min_exact_block=min_exact_block,
                    )
                )
    return suggestions
