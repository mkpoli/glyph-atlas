"""Tests for the 《改併五音類聚四聲篇海》 headword stream reader and corpus registration."""

from __future__ import annotations

import csv
from pathlib import Path

import pytest
import yaml

from glyph_atlas import date_claims, pianhai
from glyph_atlas.corpus.index import UNIT_CORPORA
from glyph_atlas.corpus.sources import ID_FAMILIES, KNOWN, UNIT_ID_PREFIXES
from glyph_atlas.registry import SOURCES


def _write_sheet(tmp_path: Path, rows: list[list[str]]) -> Path:
    path = tmp_path / "headwords.csv"
    header = [
        "编号", "字头", "直音/反切", "义项", "卷目", "部首", "笔画数",
        "笔画字序", "异文", "引书符号", "关联字", "备注", "图", "版本-页码-字序", "", "",
    ]
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(header)
        writer.writerows(rows)
    return path


@pytest.mark.parametrize(("raw", "expected"), [
    ("金", ("金", True, None)),
    ("鈌{⿰金𡗒}", ("鈌", True, "⿰金𡗒")),
    ("⿰金⿱コ十", ("⿰金⿱コ十", False, None)),
    ("#(𠃊-◟)", ("#(𠃊-◟)", False, None)),
    ("\u2ffc弓一", ("\u2ffc弓一", False, None)),
    ("", ("", False, None)),
])
def test_parse_headword(raw, expected):
    assert pianhai.parse_headword(raw) == expected


def test_gloss_length_strips_edition_notes_and_counts_ids_trees():
    assert pianhai.gloss_length("") == pianhai.DEFAULT_GLOSS
    assert pianhai.gloss_length("音鍼義同") == 4
    # Parenthetical cross-edition variants are stripped; ⿰言兊 counts as 1 printed char.
    assert pianhai.gloss_length("餘力切⿰言兊文(餘力切說文[泰];餘力切[日])") == 5


def test_read_entries_handles_edition_variants_and_volume_carryover(tmp_path):
    table = _write_sheet(tmp_path, [
        ["", "金", "居音切", "居音切說文曰五色金也", "二", "金", "0", "1", "a", "", "", "", "", "成-37b-1", "至-19a-1", "日-36a-1"],
        ["", "釚", "渠牛切", "渠牛切弩牙", "二", "金", "2", "1", "a", "", "", "", "", "成-37b-8", "", "日-36a-8"],
        ["", "釻", "(渠牛切[泰])", "(渠牛切弩牙[泰])", "二", "金", "2", "1", "b", "", "", "", "", "", "至-19a-8", ""],
        ["", "⿰金⿱コ十", "", "", "", "", "", "", "", "", "", "", "", "", "", ""],
    ])
    default_entries = pianhai.read_entries(table)
    assert [e.char for e in default_entries] == ["金", "釚", "⿰金⿱コ十"]
    assert [e.volume for e in default_entries] == ["2", "2", "2"]
    assert [e.encoded for e in default_entries] == [True, True, False]
    assert default_entries[2].gloss == pianhai.DEFAULT_GLOSS

    zhiyuan_entries = pianhai.read_entries(table, edition="至")
    assert [e.char for e in zhiyuan_entries] == ["金", "釻", "⿰金⿱コ十"]

    taihe_entries = pianhai.read_entries(table, edition="泰")
    assert [e.char for e in taihe_entries] == ["金", "釻", "⿰金⿱コ十"]


def test_pianhai_source_and_corpora_are_registered():
    source = yaml.safe_load((SOURCES / "pianhai.yaml").read_text(encoding="utf-8"))
    assert source["id"] == "pianhai"
    assert source["corpus"] == "pianhai"
    assert source["prefix"] == "ph"
    known_names = {entry["name"] for entry in KNOWN}
    for copy in source["copies"]:
        corpus = f"{source['corpus']}-{copy['id']}"
        assert UNIT_ID_PREFIXES[f"{source['prefix']}-{copy['id']}:"] == corpus
        assert corpus in UNIT_CORPORA
        assert corpus in ID_FAMILIES
        assert corpus in known_names
        assert date_claims.CORPORA[corpus] == "pianhai"
        assert corpus in date_claims.OWN_DATING


def test_stream_keep_all_helpers():
    import importlib.util
    import sys

    from glyph_atlas.schema import Box

    spec = importlib.util.spec_from_file_location(
        "cut_stream_headwords",
        Path(__file__).resolve().parents[1] / "scripts" / "cut_stream_headwords.py",
    )
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    sys.modules["cut_stream_headwords"] = mod
    spec.loader.exec_module(mod)

    # Short gap [10, 11) across 3 half-leaves must not emit duplicate non-empty ranges or invalid spans.
    ranges = mod._split_gap_ranges(10, 11, [20, 20, 20])
    assert ranges == [(10, 11), (11, 11), (11, 11)]
    assert [(a, b) for a, b in ranges if a < b] == [(10, 11)]

    # Proportional split covers [0, 100) completely and monotonically.
    prop = mod._split_gap_ranges(0, 100, [1, 3])
    assert prop == [(0, 25), (25, 100)]

    # Geometry-derived unpaired IDs are stable and collision-safe.
    seen: set[str] = set()
    id1 = mod._unpaired_id(19, "left", Box(x=100, y=200, w=40, h=40), seen)
    id2 = mod._unpaired_id(19, "left", Box(x=102, y=201, w=40, h=40), seen)
    assert id1 == "u0019-l-0112-0208"
    assert id2 == "u0019-l-0112-0208-2"

