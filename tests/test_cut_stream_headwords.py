"""Tests for scripts/cut_stream_headwords.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cut_stream_headwords.py"
_SPEC = importlib.util.spec_from_file_location("cut_stream_headwords_mod", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)


def test_kanripo_reader_handles_circles_entities_ids_and_colophons(tmp_path: Path) -> None:
    (tmp_path / "KR1j0057_000.txt").write_text("# header\n總目\n", encoding="utf-8")
    (tmp_path / "KR1j0057_001.txt").write_text(
        "# header\n"
        "<pb:1a>\n"
        "欽定四庫全書¶集韻卷一¶"
        "一○東(德紅切)(春方也)二○冬&KR0001;(都宗切)"
        "十一○孺[孑*(焉-正+?)](儒遇切或作[孑*(焉-正+?)]文七)"
        "\u3000集韻卷一\n",
        encoding="utf-8",
    )
    entries = _MOD.read_stream("kanripo", tmp_path)
    chars = [(e.char, e.encoded) for e in entries]
    assert chars == [
        ("東", True),
        ("冬", True),
        ("&KR0001;", False),
        ("孺", True),
        ("[孑*(焉-正+?)]", False),
    ]
    assert entries[0].gloss == len("德紅切春方也")
    assert entries[1].gloss == 0
    assert entries[2].gloss == len("都宗切")


def test_unihan_kangxi_reader_filters_virtual_and_maps_volumes(tmp_path: Path) -> None:
    (tmp_path / "Unihan_DictionaryIndices.txt").write_text(
        "# comment\n"
        "U+4E00\tkKangXi\t0075.010\n"
        "U+4E01\tkKangXi\t0075.021\n"
        "U+4EBA\tkKangXi\t0091.010\n"
        "U+670D\tkKangXi\t0505.020\n"
        "U+9FA0\tkKangXi\t1538.250\n"
        "U+2CE75\tkKangXi\t1631.010\n",
        encoding="utf-8",
    )
    entries = _MOD.read_stream("unihan-kangxi", tmp_path)
    assert [(e.char, e.volume, e.entry_id) for e in entries] == [
        ("一", "2", "kx-0075-01"),
        ("人", "3", "kx-0091-01"),
        ("服", "14", "kx-0505-02"),
        ("龠", "37", "kx-1538-25"),
        ("𬹵", "39", "kx-1631-01"),
    ]


def test_wikisource_zyyy_reader_strips_markup_and_notes(tmp_path: Path) -> None:
    (tmp_path / "zhengwen.wikitext").write_text(
        "{{Header|title=中原音韻}}\n"
        "==東鍾==\n"
        "===【平聲】===\n"
        "東冬\n"
        "凶{{!|兇|囟兒}}胸（人聲）囪[煙突]\n",
        encoding="utf-8",
    )
    entries = _MOD.read_stream("wikisource-zyyy", tmp_path)
    assert [e.char for e in entries] == ["東", "冬", "凶", "兇", "胸", "囪"]
    assert all(e.meta["rhyme"] == "東鍾" for e in entries)


def test_match_sparse_finds_strictly_increasing_chain() -> None:
    import numpy as np

    mat = np.eye(6, dtype=np.float32)
    valid = np.ones(6, dtype=bool)
    # Candidates match stream slots 1, 3, 4 in order, with a noisy candidate in between.
    crops = np.array([mat[1], np.zeros(6, dtype=np.float32), mat[3], mat[4]], dtype=np.float32)
    chain = _MOD.match_sparse(crops, mat, valid, 0, 6, sim_min=0.55)
    assert [(j, i) for j, i, _ in chain] == [(0, 1), (2, 3), (3, 4)]


def test_wangsan_reader_marks_placeholders_unencoded(tmp_path: Path) -> None:
    csv_path = tmp_path / "王三.csv"
    csv_path.write_text(
        "頁號,韻目原貌,字頭,釋義\n"
        "2,東,東,德紅反\n"
        "2,東,□,缺字\n",
        encoding="utf-8",
    )
    entries = _MOD.read_stream("wangsan", csv_path)
    assert [(e.char, e.encoded, e.gloss) for e in entries] == [("東", True, 3), ("□", False, 2)]


def test_longkan_reader_expands_heads_and_filters_edition(tmp_path: Path) -> None:
    csv_path = tmp_path / "龙龛手镜.csv"
    csv_path.write_text(
        "\ufeff字头,注文,校勘记,四声,部首,卷序,高丽本\n"
        "鏒,七南反,,平聲,金,1,9\n"
        "𨬒銎,魯甘反,,平聲,金,1,8\n"
        ",二或作,,平聲,金,1,\n"
        "⿰金東,俗,,平聲,金,1,8\n",
        encoding="utf-8",
    )
    all_entries = _MOD.read_stream("longkan", tmp_path)
    assert [(e.char, e.encoded, e.gloss) for e in all_entries] == [
        ("鏒", True, 3),
        ("𨬒", True, 0),
        ("銎", True, 3),
        ("", False, 3),
        ("⿰金東", False, 1),
    ]
    koryo = _MOD.read_stream("longkan", tmp_path, edition="高丽本")
    assert [e.char for e in koryo] == ["𨬒", "銎", "⿰金東", "鏒"]
