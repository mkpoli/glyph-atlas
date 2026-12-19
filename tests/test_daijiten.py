"""Tests for the Daijiten (上田万年等編『大字典』, 1917) importer."""

from __future__ import annotations

import csv
import hashlib
import json
import subprocess
from pathlib import Path
from urllib.parse import quote

import pytest
from PIL import Image

from glyph_atlas import tables
from glyph_atlas.corpus.crops import CropResolver
from glyph_atlas.importers import daijiten
from glyph_atlas.schema import Classification, Document, Licence, Page, Unit


def _write_img(path: Path, shade: int, fmt: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("L", (8, 8), shade).save(path, fmt)


def _build_clone(clone: Path) -> Path:
    clone.mkdir(parents=True, exist_ok=True)
    db_rows = [
        ["字種コード", "大字典番号", "部首番号", "文字", "x0208", "包摂・備考", "UCS", "大漢和番号", ""],
        ["00001", "00001", "001", "一", "16-76", "", "4E00", "M00001", ""],
        ["00003", "00003", "001", "", "", "", "4E02", "M00003", ""],
        ["03366", "00012", "001", "", "", "", "", "M00017", ""],
        ["03462", "00012", "001", "", "", "", "", "M00017", ""],
        ["00108", "00108", "005", "乞", "24-80", "", "4E5E", "M00170", ""],
        ["02730", "02730", "044", "履", "", "", "5C65", "M07834", ""],
        ["01947", "00019y4", "001", "天", "37-23", "▽E・D", "5929", "", ""],
    ]
    with (clone / daijiten.INDEX).open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle, delimiter="\t").writerows(db_rows)

    page_rows = [
        ["ページ", "印字頁", "大字典番号"],
        ["1", "?/1", "1"],
        ["13", "7", "3-4"],
        ["53", "47", "108-109"],
    ]
    with (clone / daijiten.PAGES).open("w", encoding="utf-8-sig", newline="") as handle:
        csv.writer(handle).writerows(page_rows)

    glyphs = clone / daijiten.GLYPHS_DIR
    _write_img(glyphs / "00001.gif", 10, "GIF")
    _write_img(glyphs / "00003.gif", 20, "GIF")
    _write_img(glyphs / "00012.gif", 30, "GIF")
    _write_img(glyphs / "00021.gif", 40, "GIF")  # unindexed numbered glyph: must be kept
    _write_img(glyphs / "00108.gif", 50, "GIF")
    # Multi-extension stem: PNG should win over GIF and JPEG.
    _write_img(glyphs / "02730.gif", 60, "GIF")
    _write_img(glyphs / "02730.png", 70, "PNG")
    _write_img(glyphs / "02730.jpeg", 80, "JPEG")
    # Non-headword backup files: skipped.
    _write_img(glyphs / "02730_04730.gif", 90, "GIF")
    _write_img(glyphs / "04055_orig.gif", 100, "GIF")
    return clone


@pytest.fixture
def imported(tmp_path: Path) -> tuple[dict[str, int], dict[str, Unit], dict[str, Document], Path]:
    clone = _build_clone(tmp_path / "clone")
    counts = daijiten.import_all(tmp_path / "out", clone=clone, use_unihan=False)
    units = {unit.id: unit for unit in tables.read(tmp_path / "out" / "units.parquet", Unit)}
    documents = {doc.id: doc for doc in tables.read(tmp_path / "out" / "documents.parquet", Document)}
    return counts, units, documents, clone


def test_counts(imported) -> None:
    counts, units, documents, _ = imported
    assert counts["documents"] == len(documents) == 1
    assert counts["units"] == len(units) == 6
    assert counts["code_points"] == 4
    assert counts["unencoded"] == 1
    assert counts["unidentified"] == 1
    assert counts["unindexed"] == 1
    assert counts["skipped_non_headword"] == 2


def test_document(imported) -> None:
    _, _, documents, _ = imported
    doc = documents[daijiten.DOCUMENT_ID]
    assert doc.title == "大字典"
    assert doc.origin == "japan"
    assert doc.production == "printed"
    assert doc.genre == ["dictionary"]
    assert doc.source_refs == {"daijiten": "1917", "ndl": "info:ndljp/pid/950498"}
    assert len(doc.dating) == 1 and (doc.dating[0].start, doc.dating[0].end) == (1917, 1917)
    assert doc.image_rights.licence == Licence.PUBLIC_DOMAIN
    assert doc.image_rights.holder_terms is None


def test_units(imported) -> None:
    _, units, _, clone = imported
    rev = daijiten.source_file()["revision"]

    first = units["daijiten:00001"]
    assert (first.unicode, first.text_source, first.classification) == ("U+4E00", "一", Classification.IDENTIFIED)
    assert first.crop == f"https://gitlab.hng-data.org/HNG/daijiten-data/-/raw/{rev}/{quote('glyphs/00001.gif')}"
    assert first.crop_sha256 == hashlib.sha256((clone / "glyphs/00001.gif").read_bytes()).hexdigest()
    assert first.upstream["daijiten_page"] == "1"
    assert first.upstream["printed_page"] == "?/1"
    assert first.upstream["daikanwa"] == "M00001"

    # Empty 文字 with valid UCS derives text_source from UCS.
    third = units["daijiten:00003"]
    assert (third.unicode, third.text_source, third.classification) == ("U+4E02", "丂", Classification.IDENTIFIED)
    assert third.upstream["daijiten_page"] == "13"

    # Multi-row DB entry without UCS is kept as UNENCODED with all char_codes.
    unencoded = units["daijiten:00012"]
    assert (unencoded.unicode, unencoded.text_source, unencoded.classification) == (None, None, Classification.UNENCODED)
    assert unencoded.upstream["char_codes"] == "03366,03462"
    assert unencoded.upstream["daikanwa"] == "M00017"

    # Unindexed numbered glyph is kept unlabelled (寧濫毋缺).
    unindexed = units["daijiten:00021"]
    assert (unindexed.unicode, unindexed.text_source, unindexed.classification) == (
        None,
        None,
        Classification.UNIDENTIFIED,
    )
    assert unindexed.upstream["ref"] == "DJT-00021"

    # Multi-extension stem chooses PNG.
    png_unit = units["daijiten:02730"]
    assert png_unit.crop.endswith("/glyphs/02730.png")
    assert png_unit.crop_sha256 == hashlib.sha256((clone / "glyphs/02730.png").read_bytes()).hexdigest()


def test_limit_and_revision_check(tmp_path: Path) -> None:
    clone = _build_clone(tmp_path / "clone")
    counts = daijiten.import_all(tmp_path / "limited", clone=clone, limit=2)
    assert counts["units"] == 2

    subprocess.run(["git", "init", "-q"], cwd=clone, check=True)
    subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=clone, check=True)
    subprocess.run(["git", "config", "user.name", "Test"], cwd=clone, check=True)
    subprocess.run(["git", "add", "."], cwd=clone, check=True)
    subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=clone, check=True)
    with pytest.raises(daijiten.RevisionError):
        daijiten.import_all(tmp_path / "bad-rev", clone=clone)


def test_crop_resolver_finds_local_daijiten_clone(tmp_path: Path, monkeypatch) -> None:
    clone = _build_clone(tmp_path / "cache" / "daijiten-data")
    monkeypatch.setenv("GLYPH_ATLAS_CACHE", str(tmp_path / "cache"))
    rev = daijiten.source_file()["revision"]
    crop_url = f"https://gitlab.hng-data.org/HNG/daijiten-data/-/raw/{rev}/glyphs/00108.gif"

    resolver = CropResolver(tmp_path)
    resolved = resolver.archive_member_path(crop_url)
    assert resolved == (clone / "glyphs/00108.gif").resolve()


def test_import_pages_from_ndl_manifest(tmp_path: Path) -> None:
    clone = _build_clone(tmp_path / "clone")
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "sequences": [
                    {
                        "canvases": [
                            {
                                "label": "1",
                                "width": 3973,
                                "height": 2757,
                                "images": [
                                    {
                                        "resource": {
                                            "@id": "https://dl.ndl.go.jp/api/iiif/950498/R0000001/full/full/0/default.jpg",
                                            "service": {"@id": "https://dl.ndl.go.jp/api/iiif/950498/R0000001"},
                                        }
                                    }
                                ],
                            },
                            {
                                "label": "2",
                                "width": 3973,
                                "height": 2757,
                                "images": [
                                    {
                                        "resource": {
                                            "@id": "https://dl.ndl.go.jp/api/iiif/950498/R0000002/full/full/0/default.jpg",
                                            "service": {"@id": "https://dl.ndl.go.jp/api/iiif/950498/R0000002"},
                                        }
                                    }
                                ],
                            },
                        ]
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    counts = daijiten.import_all(out, clone=clone, manifest=manifest, limit=2)
    assert counts["pages"] == 2
    pages = tables.read(out / "pages.parquet", Page)
    assert [p.id for p in pages] == ["daijiten:1917:0001", "daijiten:1917:0002"]
    assert pages[0].image == "https://dl.ndl.go.jp/api/iiif/950498/R0000001/full/full/0/default.jpg"
    assert (pages[0].width, pages[0].height) == (3973, 2757)
    assert pages[0].meta["iiif_service"] == "https://dl.ndl.go.jp/api/iiif/950498/R0000001"


def test_resolve_missing_ucs_via_unihan_morohashi(tmp_path: Path) -> None:
    clone = _build_clone(tmp_path / "clone")
    unihan = tmp_path / "Unihan_DictionaryIndices.txt"
    unihan.write_text(
        "U+20004\tkMorohashi\t00017\n"
        "U+20005\tkMorohashi\t00099\n"
        "U+20006\tkMorohashi\t00099\n"  # ambiguous: must be excluded
        "U+20007\tkMorohashi\t00017'\n",  # prime variant: must be excluded
        encoding="utf-8",
    )
    out = tmp_path / "out"
    counts = daijiten.import_all(out, clone=clone, unihan=unihan, use_unihan=True)
    assert counts["resolved_morohashi"] == 1
    assert counts["unencoded"] == 0
    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    resolved = units["daijiten:00012"]
    assert (resolved.unicode, resolved.text_source, resolved.classification) == (
        "U+20004",
        "\U00020004",
        Classification.IDENTIFIED,
    )
    assert resolved.upstream["ucs_source"] == "unihan-kMorohashi"
