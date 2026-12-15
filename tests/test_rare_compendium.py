"""Tests for the Rare Character Compendium (`rare-compendium`) importer."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image

from glyph_atlas import tables
from glyph_atlas.corpus.crops import CropResolver
from glyph_atlas.corpus.index import UNIT_CORPORA
from glyph_atlas.corpus.sources import ID_FAMILIES, KNOWN, UNIT_ID_PREFIXES
from glyph_atlas.importers import rare_compendium
from glyph_atlas.schema import Classification, Document, ReviewState, Unit


def _make_image(path: Path, size: tuple[int, int], color: tuple[int, int, int]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path, format="PNG")


def _build_fixture(cache: Path) -> Path:
    media = cache / rare_compendium.MEDIA_DIR
    _make_image(media / "img1.png", (200, 120), (240, 235, 220))
    _make_image(media / "img2.png", (80, 90), (200, 210, 220))
    _make_image(media / "img3.png", (64, 64), (255, 255, 255))

    export_data = {
        "dataset": {"name": "Rare Character Compendium"},
        "entries": [
            {
                "id": 1,
                "code": "R+0001",
                "status": None,
                "ids": "⿰木魚",
                "claims": [],
                "evidence": [
                    {
                        "id": 101,
                        "style": "regular",
                        "title": "Sample Dictionary",
                        "author": "Editor A",
                        "original_date": "1880",
                        "url": "https://rare.glyphatlas.org/R+0001",
                        "vias": [],
                        "media": [
                            {
                                "image_key": "img1.png",
                                "box": json.dumps([[10, 20, 40, 50], [100, 15, 30, 35]]),
                            }
                        ],
                    },
                    {
                        "id": 102,
                        "style": "regular",
                        "title": "Circular Atlas Sync",
                        "url": "https://glyphatlas.org/en/crop/abc",
                        "vias": [],
                        "media": [{"image_key": "img1.png", "box": "[[0,0,20,20]]"}],
                    },
                ],
            },
            {
                "id": 2,
                "code": "R+0002",
                "status": "encoded",
                "ids": "⿰口我",
                "claims": [{"kind": "encoding", "value": "U+4E00", "data": {"charset": "unicode"}}],
                "evidence": [
                    {
                        "id": 201,
                        "style": "semi_cursive",
                        "title": "Encoded Note",
                        "vias": [],
                        "media": [{"image_key": "img2.png", "box": None}],
                    }
                ],
            },
            {
                "id": 3,
                "code": "R+0003",
                "status": None,
                "ids": None,
                "claims": [],
                "evidence": [
                    {
                        "id": 301,
                        "style": None,
                        "title": "Unlabelled Sighting",
                        "vias": [],
                        "media": [{"image_key": "img3.png", "box": "[[4,4,48,48]]"}],
                    },
                    {
                        "id": 302,
                        "style": None,
                        "title": "Via Atlas Sync",
                        "vias": [{"url": "https://glyphatlas.org/en/character/U+4E00"}],
                        "media": [{"image_key": "img3.png", "box": "[[0,0,16,16]]"}],
                    },
                ],
            },
        ],
        "merged": [],
    }
    export_path = cache / rare_compendium.EXPORT_FILE
    export_path.parent.mkdir(parents=True, exist_ok=True)
    export_path.write_text(json.dumps(export_data, ensure_ascii=False), encoding="utf-8")
    return export_path


def test_import_rare_compendium_keeps_every_cut_and_skips_atlas_loop(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "rare-compendium"
    export_path = _build_fixture(cache)
    out = tmp_path / "work" / "rare-compendium"

    counts = rare_compendium.import_all(out, cache=cache, export_path=export_path, offline=True)

    assert counts["documents"] == 1
    assert counts["units"] == 4
    assert counts["rcc_entries"] == 3
    assert counts["skipped_atlas_loop"] == 2
    assert counts["unboxed"] == 1
    assert counts["unencoded"] == 2
    assert counts["code_points"] == 1
    assert counts["unidentified"] == 1
    assert counts["missing_media"] == 0

    documents = {d.id: d for d in tables.read(out / "documents.parquet", Document)}
    assert rare_compendium.DOCUMENT_ID in documents
    doc = documents[rare_compendium.DOCUMENT_ID]
    assert doc.title == "珍字集覽"
    assert doc.image_rights is not None
    assert doc.image_rights.licence.value == "bespoke-free"

    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    assert set(units) == {
        "rare-compendium:s101:m0:b0",
        "rare-compendium:s101:m0:b1",
        "rare-compendium:s201:m0:full",
        "rare-compendium:s301:m0:b0",
    }

    first = units["rare-compendium:s101:m0:b0"]
    assert first.classification == Classification.UNENCODED
    assert first.text_source == "⿰木魚"
    assert first.unicode is None
    assert first.style == "regular"
    assert first.review == ReviewState.TRANSCRIBER
    assert first.upstream["rcc_code"] == "R+0001"
    assert first.upstream["box"] == "10,20,40,50"
    assert first.crop_sha256 is not None
    with Image.open(cache / "crops" / "s101_m0_b0.webp") as cropped:
        assert cropped.size == (40, 50)

    encoded = units["rare-compendium:s201:m0:full"]
    assert encoded.classification == Classification.IDENTIFIED
    assert encoded.unicode == "U+4E00"
    assert encoded.text_source == "一"
    assert encoded.style == "running"
    assert encoded.review == ReviewState.MACHINE
    assert encoded.meta["unboxed"] is True
    with Image.open(cache / "crops" / "s201_m0_full.webp") as cropped:
        assert cropped.size == (80, 90)

    unidentified = units["rare-compendium:s301:m0:b0"]
    assert unidentified.classification == Classification.UNIDENTIFIED
    assert unidentified.text_source is None
    assert unidentified.unicode is None


def test_crop_resolver_finds_local_rare_compendium_crops(tmp_path: Path, monkeypatch) -> None:
    cache = tmp_path / "cache" / "rare-compendium"
    export_path = _build_fixture(cache)
    out = tmp_path / "work" / "rare-compendium"
    rare_compendium.import_all(out, cache=cache, export_path=export_path, offline=True)
    monkeypatch.setattr(rare_compendium, "default_cache", lambda: cache)

    resolver = CropResolver(tmp_path / "work")
    crop_url = rare_compendium.source_file()["access"]["crop"].format(path="crops/s101_m0_b0.webp")
    found = resolver.archive_member_path(crop_url)
    assert found == (cache / "crops" / "s101_m0_b0.webp").resolve()

    available, reason, mode = resolver.row_availability(
        {"crop": crop_url, "box": None, "image": None},
        "rare-compendium",
    )
    assert available is True
    assert reason is None
    assert mode == "local_crop"

    missing_url = rare_compendium.source_file()["access"]["crop"].format(path="crops/does_not_exist.webp")
    available, reason, mode = resolver.row_availability(
        {"crop": missing_url, "box": None, "image": None},
        "rare-compendium",
    )
    assert available is False
    assert mode == "archive_member"


def test_rare_compendium_registered_as_corpus() -> None:
    assert "rare-compendium" in UNIT_CORPORA
    assert "rare-compendium" in ID_FAMILIES
    assert UNIT_ID_PREFIXES.get("rare-compendium:") == "rare-compendium"
    assert any(known["name"] == "rare-compendium" for known in KNOWN)
