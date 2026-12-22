"""Tests for scripts/ingest_guangyun_allen.py (#3162)."""

from __future__ import annotations

import csv
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import ingest_guangyun_allen as iga

from glyph_atlas import images, tables
from glyph_atlas.schema import Unit


def _make_jpeg_bytes(width: int = 200, height: int = 160) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (width, height), color=(240, 232, 210)).save(buf, format="JPEG")
    return buf.getvalue()


def _csv_bytes(fieldnames: list[str], rows: list[dict[str, object]]) -> bytes:
    buf = io.StringIO()
    writer = csv.DictWriter(buf, fieldnames=fieldnames)
    writer.writeheader()
    for row in rows:
        writer.writerow(row)
    return buf.getvalue().encode("utf-8-sig")


HEAD_FIELDS = [
    "字头编号", "字图归字或IDS", "备注", "卷", "韵序", "韵目",
    "原图号", "右起栏号", "栏内字头序", "原图路径", "原图宽", "原图高",
    "x0", "y0", "x1", "y1", "字条编号", "条内字次", "同条头数",
]
ENTRY_FIELDS = [
    "字条编号", "卷", "韵序", "韵目", "字头数", "段次", "总段数",
    "原图号", "右起栏号", "原图路径", "原图宽", "原图高",
    "x0", "y0", "x1", "y1",
]


def _build_fixture_zip(
    path: Path,
    *,
    heads: list[dict[str, object]] | None = None,
    entries: list[dict[str, object]] | None = None,
) -> Path:
    if heads is None:
        heads = [
            {
                "字头编号": "01_006_24_01", "字图归字或IDS": "東", "备注": "",
                "卷": 1, "韵序": 1, "韵目": "東", "原图号": 6, "右起栏号": 24, "栏内字头序": 1,
                "原图路径": "原页/01/0006.jpg", "原图宽": 200, "原图高": 160,
                "x0": 10, "y0": 20, "x1": 40, "y1": 50,
                "字条编号": "01_006_24_01", "条内字次": 1, "同条头数": 1,
            },
            {
                "字头编号": "04_031_19_03", "字图归字或IDS": "⿱敖身", "备注": "同聱",
                "卷": 4, "韵序": 12, "韵目": "號", "原图号": 31, "右起栏号": 19, "栏内字头序": 3,
                "原图路径": "原页/04/0031.jpg", "原图宽": 200, "原图高": 160,
                "x0": 50, "y0": 30, "x1": 90, "y1": 70,
                "字条编号": "04_031_19_03", "条内字次": 1, "同条头数": 1,
            },
        ]
    if entries is None:
        entries = [
            {
                "字条编号": "01_006_24_01", "卷": 1, "韵序": 1, "韵目": "東",
                "字头数": 1, "段次": 1, "总段数": 2, "原图号": 6, "右起栏号": 24,
                "原图路径": "原页/01/0006.jpg", "原图宽": 200, "原图高": 160,
                "x0": 10, "y0": 20, "x1": 45, "y1": 140,
            },
            {
                "字条编号": "01_006_24_01", "卷": 1, "韵序": 1, "韵目": "東",
                "字头数": 1, "段次": 2, "总段数": 2, "原图号": 7, "右起栏号": 1,
                "原图路径": "原页/01/0007.jpg", "原图宽": 200, "原图高": 160,
                "x0": 150, "y0": 10, "x1": 190, "y1": 120,
            },
            {
                "字条编号": "04_031_19_03", "卷": 4, "韵序": 12, "韵目": "號",
                "字头数": 1, "段次": 1, "总段数": 1, "原图号": 31, "右起栏号": 19,
                "原图路径": "原页/04/0031.jpg", "原图宽": 200, "原图高": 160,
                "x0": 50, "y0": 30, "x1": 95, "y1": 130,
            },
        ]

    img_bytes = _make_jpeg_bytes(200, 160)
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("字头坐标.csv", _csv_bytes(HEAD_FIELDS, heads))
        zf.writestr("字条坐标.csv", _csv_bytes(ENTRY_FIELDS, entries))
        for rel in ("原页/01/0006.jpg", "原页/01/0007.jpg", "原页/04/0031.jpg"):
            zf.writestr(rel, img_bytes)
    return path


def test_ingest_guangyun_allen_full_roundtrip(tmp_path: Path) -> None:
    pkg = _build_fixture_zip(tmp_path / "jusong.zip")
    out_dir = tmp_path / "out"
    cache_dir = tmp_path / "cache"

    report = iga.ingest_guangyun_allen(
        pkg,
        out_dir,
        verify_images=True,
        stage_images=True,
        cache_dir=cache_dir,
    )

    assert report["documents"] == 2
    assert report["pages"] == 3
    assert report["lines"] == 3
    assert report["entries"] == 2
    assert report["units"] == 2
    assert report["classifications"] == {"identified": 1, "unencoded": 1}
    assert report["notes"] == 1
    assert report["verified_jpegs"] == 3
    assert report["staged_images"] == 3
    assert report["validation_errors"] == 0

    ds = tables.Dataset(out_dir)
    assert ds.validate() == []

    units = {u.id: u for u in tables.read(out_dir / "units.parquet", Unit)}
    dong = units["gy-naj:allen-01_006_24_01:0"]
    assert dong.unicode == "U+6771"
    assert dong.classification == "identified"
    assert dong.text_source == "東"
    assert dong.line_id == "gy-naj:entry-01_006_24_01:s01"
    assert dong.box.x == 10 and dong.box.w == 30

    ids_unit = units["gy-naj:allen-04_031_19_03:0"]
    assert ids_unit.unicode is None
    assert ids_unit.classification == "unencoded"
    assert ids_unit.text_source == "⿱敖身"
    assert ids_unit.meta["ids"] == "⿱敖身"
    assert ids_unit.meta["allen"]["note"] == "同聱"
    assert ids_unit.line_id == "gy-naj:entry-04_031_19_03:s01"

    idx = images._read_index(images.images_root(cache_dir))
    assert len(idx) == 3

    saved_report = json.loads((out_dir / "report.json").read_text(encoding="utf-8"))
    assert saved_report == report


def test_ingest_guangyun_allen_rejects_out_of_bounds_headword(tmp_path: Path) -> None:
    bad_head = [
        {
            "字头编号": "01_006_24_01", "字图归字或IDS": "東", "备注": "",
            "卷": 1, "韵序": 1, "韵目": "東", "原图号": 6, "右起栏号": 24, "栏内字头序": 1,
            "原图路径": "原页/01/0006.jpg", "原图宽": 200, "原图高": 160,
            "x0": 10, "y0": 20, "x1": 250, "y1": 50,
            "字条编号": "01_006_24_01", "条内字次": 1, "同条头数": 1,
        }
    ]
    pkg = _build_fixture_zip(tmp_path / "bad.zip", heads=bad_head, entries=[])
    with pytest.raises(ValueError, match="Out-of-bounds headword"):
        iga.ingest_guangyun_allen(pkg, tmp_path / "out", verify_images=False)


def test_ingest_guangyun_allen_rejects_duplicate_headword(tmp_path: Path) -> None:
    dup_row = {
        "字头编号": "01_006_24_01", "字图归字或IDS": "東", "备注": "",
        "卷": 1, "韵序": 1, "韵目": "東", "原图号": 6, "右起栏号": 24, "栏内字头序": 1,
        "原图路径": "原页/01/0006.jpg", "原图宽": 200, "原图高": 160,
        "x0": 10, "y0": 20, "x1": 40, "y1": 50,
        "字条编号": "01_006_24_01", "条内字次": 1, "同条头数": 1,
    }
    pkg = _build_fixture_zip(tmp_path / "dup.zip", heads=[dup_row, dup_row], entries=[])
    with pytest.raises(ValueError, match="Duplicate 字头编号"):
        iga.ingest_guangyun_allen(pkg, tmp_path / "out", verify_images=False)
