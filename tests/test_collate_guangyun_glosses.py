"""Unit tests for scripts/collate_guangyun_glosses.py."""
from __future__ import annotations

import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from collate_guangyun_glosses import (  # noqa: E402
    crop_double_column_gloss,
    extract_fanqie,
    gloss_similarity,
    load_guangyun_reference,
)


def test_extract_fanqie():
    assert extract_fanqie("小飲也子芮切一") == "子芮"
    assert extract_fanqie("德紅反十七") == "德紅"
    assert extract_fanqie("東風菜義見上注") is None


def test_gloss_similarity():
    assert gloss_similarity("小飲也子芮切一", "小飲也子芮切一") == 1.0
    assert gloss_similarity("小歌也子苗切一", "小飲也子芮切一") > 0.7
    assert gloss_similarity("", "小飲也") == 0.0


def test_crop_double_column_gloss_splits_right_and_left():
    im = Image.new("L", (400, 1000), color=255)
    ctx = {"x": 0, "y": 0, "w": 400, "h": 1000}
    box = {"x": 100, "y": 100, "w": 100, "h": 100}
    res = crop_double_column_gloss(im, ctx, box, height_mult=3.0)
    assert res is not None
    full, right_col, left_col = res
    assert full.size == (100, 300)
    assert right_col.size == (50, 300)
    assert left_col.size == (50, 300)


def test_load_guangyun_reference_keeps_unique_entries(tmp_path: Path):
    csv_file = tmp_path / "gy.csv"
    csv_file.write_text(
        "小韻號,小韻字號,韻目原貌,音韻地位,反切,直音,字頭,字頭說明,釋義,釋義參照\n"
        "1,1,東,端一東平,德紅,,東,,春方也德紅切,\n"
        "1,2,東,端一東平,德紅,,菄,,東風菜,\n"
        "2,1,冬,端一冬平,都宗,,東,,重複字頭,\n",
        encoding="utf-8",
    )
    ref = load_guangyun_reference(csv_file)
    assert "菄" in ref
    assert "東" not in ref  # duplicate headword excluded
    assert ref["菄"]["fanqie"] == "德紅"
