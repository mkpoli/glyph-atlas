"""Regression checks for IVD distinct-sibling indifference in the Sans font index."""
from __future__ import annotations

import gzip
import json
from collections import defaultdict
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
TSV_PATH = ROOT / "data/vocab/ivd-regional-fonts.tsv"
IVD_SANS_DIR = ROOT / "apps/review/static/fonts/ivd-sans"
IVD_RELATIONS = Path.home() / "projects/Philology/ids-input/data/open-data/ivd/relations.tsv.gz"


def load_tsv() -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for line in TSV_PATH.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or line.startswith("sequence\t"):
            continue
        cols = line.split("\t")
        rows[cols[0]] = cols
    return rows


def map_entry(base: int, sel: int) -> list[str] | None:
    block = f"{base >> 10:02x}"
    data = json.loads((IVD_SANS_DIR / f"map-{block}.json").read_text(encoding="utf-8"))
    return data.get(f"{base:X}:{sel - 0xE0100}")


def test_blind_jp_ivs_and_collisions_resolved():
    rows = load_tsv()

    # Registered returning-hook Noto Sans cuts remain intact (34 across 18 bases)
    for seq in ("65A7 E0100", "54AC E0100", "723A E0100", "72E1 E0100", "99C1 E0100", "9BAB E0100"):
        assert rows[seq][2] == "noto-cut", f"{seq} should remain noto-cut"
        base, sel = (int(x, 16) for x in seq.split())
        assert map_entry(base, sel)[0] == "h"

    # Blind Noto Sans JP / regional collisions promoted to Dotum
    for seq in ("5EFB E0100", "633A E0100", "5168 E0103"):
        assert rows[seq][2] == "dotum", f"{seq} should resolve to dotum"
        base, sel = (int(x, 16) for x in seq.split())
        assert map_entry(base, sel)[0] == "d"

    # Blind Noto Sans JP CIDs promoted to distinct regional Noto Sans
    assert rows["6268 E0101"][2] == "regional"
    assert "(TC)" in rows["6268 E0101"][5]
    assert rows["696F E0100"][2] == "regional"
    assert "(SC)" in rows["696F E0100"][5]

    # Blind Noto Sans JP CIDs & distinct-sibling collisions marked looks-plain (`x`)
    for seq in ("5264 E0101", "59FF E0102", "5EF6 E0101", "57F4 E0101", "57F4 E0102",
                "5099 E0101", "5168 E0102", "4ED7 E0104"):
        assert rows[seq][2] == "looks-plain", f"{seq} should be marked looks-plain"
        base, sel = (int(x, 16) for x in seq.split())
        assert map_entry(base, sel) == ["x", "", ""]

    # Sibling A keeps its direct jp-ivs
    for seq in ("65A7 E0101", "54AC E0101", "5264 E0100", "59FF E0100", "5EF6 E0100",
                "5099 E0100", "5168 E0100", "4ED7 E0100"):
        assert rows[seq][2] == "jp-ivs", f"{seq} should remain jp-ivs"

    # Ambiguous Plangothic collisions are left unmapped (neither claims U+20255)
    assert "20255 E0100" not in rows
    assert "20255 E0101" not in rows

    assert sum(1 for r in rows.values() if r[2] == "noto-cut") == 34


@pytest.mark.skipif(not IVD_RELATIONS.exists(), reason="ids-input IVD relations not present locally")
def test_zero_distinct_same_base_glyph_collisions():
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    with gzip.open(IVD_RELATIONS, "rt", encoding="utf-8") as f:
        f.readline()
        for line in f:
            seq, rel, other, _w, _g = line.rstrip("\n").split("\t")
            if rel == "same-glyph" and " " in other:
                ra, rb = find(seq), find(other)
                if ra != rb:
                    parent[ra] = rb

    rows = load_tsv()
    by_base: dict[str, list[tuple[str, list[str]]]] = defaultdict(list)
    for seq, row in rows.items():
        if row[2] != "looks-plain" and row[6]:
            by_base[seq.split()[0]].append((seq, row))

    collisions = []
    for base, items in by_base.items():
        for i, (sa, ra) in enumerate(items):
            ca = find(sa)
            for sb, rb in items[i + 1:]:
                if ca == find(sb):
                    continue
                if (ra[3], ra[6]) == (rb[3], rb[6]):
                    collisions.append((sa, sb, ra[2], rb[2], ra[3], ra[6]))

    assert collisions == [], f"Found {len(collisions)} distinct-sibling glyph collisions: {collisions[:5]}"
