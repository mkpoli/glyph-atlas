"""Tests for same-lineage cross-edition headword review suggestions."""
from __future__ import annotations

from pathlib import Path

from glyph_atlas.edition_suggestions import (
    HeadwordRow,
    align_volume_suggestions,
    load_lineages,
    suggest_for_lineage,
)


def _rows(items: list[tuple[str, str, str]]) -> list[HeadwordRow]:
    return [
        HeadwordRow(char=ch, locator=f"1:1:{i}", tier=tier, crop_id=cid)
        for i, (ch, tier, cid) in enumerate(items, start=1)
    ]


def test_exact_anchor_and_bracketed_substitution_suggestions():
    src = _rows([
        ("東", "reviewed", "s1"),
        ("菄", "reviewed", "s2"),
        ("鶇", "reviewed", "s3"),
        ("䍶", "machine", "s4"),
        ("凍", "reviewed", "s5"),
    ])
    tgt = _rows([
        ("東", "reviewed", "t1"),  # already reviewed: never suggested over
        ("", "machine", "t2"),     # blank unverified: bracketed 1:1 suggestion from s2
        ("鶇", "flagged", "t3"),   # flagged exact match: confirmation hint from s3
        ("䍶", "machine", "t4"),   # source is not reviewed: no suggestion
        ("凍", "machine", "t5"),   # unverified exact match: confirmation hint from s5
    ])
    got = align_volume_suggestions("guangyun-naj", src, "guangyun-jusong", tgt, lineage="guangyun:jusong-1169")
    by_target = {s.target_crop_id: s for s in got}
    assert set(by_target) == {"t2", "t3", "t5"}
    assert by_target["t2"].suggested_char == "菄"
    assert by_target["t2"].match_kind == "bracketed-substitution"
    assert by_target["t2"].left_anchors == 1 and by_target["t2"].right_anchors == 3
    assert by_target["t3"].suggested_char == "鶇" and by_target["t3"].match_kind == "exact-anchor"
    assert by_target["t5"].suggested_char == "凍" and by_target["t5"].match_kind == "exact-anchor"


def test_later_edition_insertions_do_not_force_false_substitutions():
    src = _rows([
        ("東", "reviewed", "s1"),
        ("同", "reviewed", "s2"),
        ("童", "reviewed", "s3"),
    ])
    # Later edition inserted two extra headwords between 東 and 同.
    tgt = _rows([
        ("東", "machine", "t1"),
        ("增", "machine", "t2"),
        ("補", "machine", "t3"),
        ("同", "machine", "t4"),
        ("童", "machine", "t5"),
    ])
    got = align_volume_suggestions("yunhui-zhsy", src, "yunhui-ncl", tgt, lineage="yunhui:yuan-recension")
    assert {(s.target_crop_id, s.suggested_char) for s in got} == {
        ("t1", "東"),
        ("t4", "同"),
        ("t5", "童"),
    }


def test_load_lineages_requires_explicit_same_corpus_and_lineage(tmp_path: Path):
    (tmp_path / "yunhui.yaml").write_text(
        "corpus: yunhui\ncopies:\n  - id: zhsy\n    lineage: yuan-recension\n  - id: ncl\n    lineage: yuan-recension\n",
        encoding="utf-8",
    )
    (tmp_path / "yupian.yaml").write_text(
        "corpus: yupian\ncopies:\n  - id: yuan\n    lineage: yuansha\n  - id: ming\n",
        encoding="utf-8",
    )
    lineages = load_lineages(tmp_path)
    assert lineages == {("yunhui", "yuan-recension"): ["yunhui-zhsy", "yunhui-ncl"]}


def test_real_sources_lineages_and_directed_suggestions():
    sources = Path(__file__).resolve().parents[1] / "data/sources"
    lineages = load_lineages(sources)
    assert ("yunhui", "yuan-recension") in lineages
    assert ("guangyun", "jusong-1169") in lineages
    assert set(lineages[("guangyun", "jusong-1169")]) == {"guangyun-jusong", "guangyun-naj"}
    # Cross-work isolation: yupian and yunhui never share a lineage key.
    assert all(not (c == "yupian" and "yunhui-zhsy" in eds) for (c, _), eds in lineages.items())

    editions = {
        "yunhui-zhsy": _rows([("東", "reviewed", "a1"), ("同", "machine", "a2")]),
        "yunhui-ncl": _rows([("東", "machine", "b1"), ("同", "reviewed", "b2")]),
    }
    got = suggest_for_lineage("yunhui:yuan-recension", editions)
    assert {(s.source_edition, s.target_edition, s.suggested_char) for s in got} == {
        ("yunhui-zhsy", "yunhui-ncl", "東"),
        ("yunhui-ncl", "yunhui-zhsy", "同"),
    }
