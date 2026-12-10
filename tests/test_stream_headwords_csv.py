from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "cut_stream_headwords", ROOT / "scripts" / "cut_stream_headwords.py"
)
assert SPEC and SPEC.loader
MOD = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = MOD
SPEC.loader.exec_module(MOD)


def test_read_guangyun_csv_edition_page_and_ordering(tmp_path: Path) -> None:
    csv_file = tmp_path / "广韵.csv"
    csv_file.write_text(
        "\ufeff卷序,韵目序,小韵序,韵目,反切,字头,注文,校对状态,地位,广韵ID,高宗本（国图）,高宗本（网传）,宁宗本,钜宋本,泽存堂本\n"
        "1,1,1,東,德紅,東,春方也。,,端一東平,gy_01_007_b_06_01,26,2,2,12,2\n"
        "1,1,1,東,德紅,菄,東風菜。,,端一東平,gy_01_007_b_10_01,26,2,2,13,2\n"
        "1,1,1,東,德紅,凍,凍凌。,,端一東平,gy_01_008_a_02_04,27,3,3,13,3\n",
        encoding="utf-8",
    )
    entries = MOD.read_stream("guangyun-csv", csv_file, edition="钜宋本")
    assert [e.char for e in entries] == ["東", "菄", "凍"]
    assert [e.edition_page for e in entries] == [12, 13, 13]
    assert entries[0].gloss == 3
    spans = MOD.build_edition_page_spans(entries)
    assert spans == {12: (0, 1), 13: (1, 3)}
    assert MOD.edition_page_window(spans, 12, pad_pages=1) == (0, 3)


def test_read_jiyun_csv_dedupes_positions_and_splits_variants(tmp_path: Path) -> None:
    csv_file = tmp_path / "集韵.csv"
    csv_file.write_text(
        "\ufeff字头,训释,反切,韵目,述古明州索引,述古堂页码,明州页码,集韵校本页码,备注\n"
        "鶇,鳥名。,都籠切,一東,06行4字,4,4,6,\n"
        "鶇,〖同上〗,都籠切,一東,06行4字,4,4,6,\n"
        "䍶｜𤟈,獸名。,都籠切,一東,06行5字,4,4,6,\n"
        "䍶｜𤟈,〖同上〗,都籠切,一東,06行6字,4,4,6,\n"
        "虞,騶虞也。,元俱切,十虞,01行1字,60,60,90,\n",
        encoding="utf-8",
    )
    entries = MOD.read_stream("jiyun-csv", csv_file, edition="明州页码")
    assert [e.char for e in entries] == ["鶇", "䍶", "𤟈", "虞"]
    assert [e.volume for e in entries] == ["1", "1", "1", "2"]
    assert [e.edition_page for e in entries] == [4, 4, 4, 60]
    assert [(e.meta.get("col"), e.meta.get("col_pos")) for e in entries] == [
        (6, 4),
        (6, 5),
        (6, 6),
        (1, 1),
    ]
    spans = MOD.build_edition_page_spans(entries)
    assert spans == {4: (0, 3), 60: (3, 4)}
    assert MOD.edition_page_window(spans, 5, pad_pages=1) == (0, 3)
    assert MOD.edition_page_window(spans, 20, pad_pages=1) is None
