"""Tests for scripts/audit_grapheme_taxonomy.py."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def load_script():
    path = Path(__file__).resolve().parents[1] / "scripts" / "audit_grapheme_taxonomy.py"
    spec = importlib.util.spec_from_file_location("audit_grapheme_taxonomy", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def write_tsv(path: Path, header: list[str], rows: list[list[str]]) -> None:
    lines = ["\t".join(header), *("\t".join(row) for row in rows)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_audit_flags_indirect_shuowen_guangyun_conflicts_matthews_and_moves(tmp_path: Path):
    mod = load_script()
    vocab = tmp_path / "vocab"
    vocab.mkdir()

    write_tsv(
        vocab / "headword-readings.tsv",
        ["dictionary", "entry", "char", "role", "reading"],
        [
            ["shuowen", "sw1", "甲", "head", "r1"],
            ["shuowen", "sw2", "乙", "head", "r1"],
            ["guangyun", "gy1", "丙", "head", "g1"],
            ["guangyun", "gy2", "丁", "head", "g2"],
        ],
    )
    write_tsv(
        vocab / "grapheme-families.tsv",
        ["head", "a", "b", "relation", "source", "role", "detail"],
        [
            # 甲 and 乙 meet indirectly through 戊
            ["U+7532", "甲", "戊", "variant", "cjkvi-variants", "merge", "甲→戊 twedu/variant"],
            ["U+7532", "戊", "乙", "variant", "cjkvi-variants", "merge", "戊→乙 twedu/variant"],
            # 丙 and 丁 have disjoint Guangyun readings and neither is in Shuowen
            ["U+4E19", "丙", "丁", "variant", "cjkvi-variants", "merge", "丙→丁 hydzd/variant"],
            # 己 and 庚 merge solely on Unihan kMatthews
            ["U+5DF1", "己", "庚", "semantic", "unihan", "merge", "己→庚 kSemanticVariant<kMatthews"],
        ],
    )
    write_tsv(
        vocab / "characters.tsv",
        ["code_point", "char", "grapheme"],
        [
            ["U+5807", "堇", "U+5807"],
            ["U+5890", "墐", "U+5890"],
        ],
    )
    baseline = tmp_path / "old-characters.tsv"
    write_tsv(
        baseline,
        ["code_point", "char", "grapheme"],
        [
            ["U+5807", "堇", "U+5807"],
            ["U+5890", "墐", "U+5807"],
        ],
    )

    report = mod.audit(vocab, baseline)
    assert report["counts"] == {
        "indirect_shuowen": 1,
        "guangyun_only_conflicts": 1,
        "matthews_only": 1,
        "moved": 1,
    }
    assert report["indirect_shuowen"][0]["a"] == "乙" and report["indirect_shuowen"][0]["b"] == "甲"
    assert report["guangyun_only_conflicts"][0]["a"] == "丙" and report["guangyun_only_conflicts"][0]["b"] == "丁"
    assert report["matthews_only"][0]["a"] == "己" and report["matthews_only"][0]["b"] == "庚"
    assert report["moved"][0] == {"code_point": "U+5890", "char": "墐", "old": "U+5807", "new": "U+5890"}
