"""Tests for same-lineage cross-edition headword review suggestions."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

from glyph_atlas.edition_suggestions import (
    HeadwordRow,
    align_volume_suggestions,
    load_excluded_volumes,
    load_lineages,
    read_edition_tsv,
    suggest_for_lineage,
)


def _rows(items: list[tuple[str, str, str]], *, volume: str = "1") -> list[HeadwordRow]:
    return [
        HeadwordRow(char=ch, locator=f"{volume}:1:{i}", tier=tier, crop_id=cid)
        for i, (ch, tier, cid) in enumerate(items, start=1)
    ]


def test_exact_anchor_and_bracketed_substitution_suggestions():
    src = _rows([
        ("東", "reviewed", "s1"),
        ("同", "reviewed", "s2"),
        ("菄", "reviewed", "s3"),
        ("鶇", "reviewed", "s4"),
        ("䍶", "machine", "s5"),
        ("凍", "reviewed", "s6"),
    ])
    tgt = _rows([
        ("東", "reviewed", "t1"),  # already reviewed: never suggested over
        ("同", "reviewed", "t2"),
        ("", "machine", "t3"),     # blank unverified: bracketed 1:1 suggestion (2 left, 3 right)
        ("鶇", "flagged", "t4"),   # flagged exact match: confirmation hint from s4
        ("䍶", "machine", "t5"),   # source is not reviewed: no suggestion
        ("凍", "machine", "t6"),   # unverified exact match: confirmation hint from s6
    ])
    got = align_volume_suggestions("guangyun-naj", src, "guangyun-jusong", tgt, lineage="guangyun:jusong-1169")
    by_target = {s.target_crop_id: s for s in got}
    assert set(by_target) == {"t3", "t4", "t6"}
    assert by_target["t3"].suggested_char == "菄"
    assert by_target["t3"].match_kind == "bracketed-substitution"
    assert by_target["t3"].left_anchors == 2 and by_target["t3"].right_anchors == 3
    assert by_target["t4"].suggested_char == "鶇" and by_target["t4"].match_kind == "exact-anchor"
    assert by_target["t6"].suggested_char == "凍" and by_target["t6"].match_kind == "exact-anchor"


def test_later_edition_insertions_do_not_force_false_substitutions():
    src = _rows([
        ("東", "reviewed", "s1"),
        ("中", "reviewed", "s2"),
        ("同", "reviewed", "s3"),
        ("童", "reviewed", "s4"),
    ])
    tgt = _rows([
        ("東", "machine", "t1"),
        ("中", "machine", "t2"),
        ("增", "machine", "t3"),
        ("補", "machine", "t4"),
        ("同", "machine", "t5"),
        ("童", "machine", "t6"),
    ])
    got = align_volume_suggestions("yunhui-zhsy", src, "yunhui-ncl", tgt, lineage="yunhui:yuan-recension")
    assert {(s.target_crop_id, s.suggested_char) for s in got} == {
        ("t1", "東"),
        ("t2", "中"),
        ("t5", "同"),
        ("t6", "童"),
    }


def test_validation_and_duplicate_adjacent_guard():
    src = _rows([("甲", "reviewed", "s1"), ("乙", "reviewed", "s2"), ("乙", "reviewed", "s3"), ("丙", "reviewed", "s4"), ("丁", "reviewed", "s5")])
    tgt = _rows([("甲", "machine", "t1"), ("乙", "machine", "t2"), ("戊", "machine", "t3"), ("丙", "machine", "t4"), ("丁", "machine", "t5")])
    # Duplicate adjacent 乙 in source must not overwrite distinct 戊 in target.
    got = align_volume_suggestions("a", src, "b", tgt, lineage="test:l")
    assert all(s.target_crop_id != "t3" for s in got)

    with pytest.raises(ValueError):
        align_volume_suggestions("a", src, "b", tgt, lineage="test:l", min_bracket_anchors=0)


def test_load_lineages_and_volume_exclusion(tmp_path: Path):
    (tmp_path / "yunhui.yaml").write_text(
        "corpus: yunhui\ncopies:\n  - id: zhsy\n    lineage: yuan-recension\n  - id: ncl\n    lineage: yuan-recension\n",
        encoding="utf-8",
    )
    (tmp_path / "yupian.yaml").write_text(
        "corpus: yupian\ncopies:\n  - id: yuan\n    lineage: yuansha\n  - id: ming\n",
        encoding="utf-8",
    )
    assert load_lineages(tmp_path) == {("yunhui", "yuan-recension"): ["yunhui-zhsy", "yunhui-ncl"]}

    sources = Path(__file__).resolve().parents[1] / "data/sources"
    lineages = load_lineages(sources)
    excluded = load_excluded_volumes(sources)
    assert ("yunhui", "yuan-recension") in lineages
    assert ("guangyun", "jusong-1169") in lineages
    assert "4" in excluded.get("guangyun-jusong", set())

    # Volume 4 of guangyun-jusong (Yuan replacement) is excluded from jusong-1169 cross-referencing.
    editions = {
        "guangyun-naj": _rows([("甲", "reviewed", "n1"), ("乙", "reviewed", "n2")], volume="4"),
        "guangyun-jusong": _rows([("甲", "machine", "j1"), ("乙", "machine", "j2")], volume="4"),
    }
    assert suggest_for_lineage("guangyun:jusong-1169", editions, excluded_volumes=excluded) == []


def test_read_edition_tsv_and_cli(tmp_path: Path):
    sources = tmp_path / "sources"
    headwords = tmp_path / "headwords"
    sources.mkdir()
    headwords.mkdir()
    (sources / "demo.yaml").write_text(
        "corpus: demo\ncopies:\n  - id: a\n    lineage: rec1\n  - id: b\n    lineage: rec1\n",
        encoding="utf-8",
    )
    (headwords / "demo-a.tsv").write_text(
        "char\tlocator\ttier\tcrop_id\n東\t1:1:1\treviewed\ta1\n同\t1:1:2\treviewed\ta2\n",
        encoding="utf-8",
    )
    (headwords / "demo-b.tsv").write_text(
        "char\tlocator\ttier\tcrop_id\n東\t1:1:1\tmachine\tb1\n同\t1:1:2\tmachine\tb2\n",
        encoding="utf-8",
    )
    rows = read_edition_tsv(headwords / "demo-a.tsv")
    assert len(rows) == 2 and rows[0].char == "東" and rows[0].volume == "1"

    bad = tmp_path / "bad.tsv"
    bad.write_text("char\tlocator\n東\t1:1:1\n", encoding="utf-8")
    with pytest.raises(ValueError):
        read_edition_tsv(bad)

    import importlib.util
    cli_path = Path(__file__).resolve().parents[1] / "scripts/suggest_cross_edition.py"
    spec = importlib.util.spec_from_file_location("suggest_cross_edition", cli_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    out_json = tmp_path / "out.json"
    assert mod.main(["--sources", str(sources), "--headwords", str(headwords), "--out", str(out_json)]) == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["total_suggestions"] == 2
