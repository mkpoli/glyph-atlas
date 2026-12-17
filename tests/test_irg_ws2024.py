"""Tests for the IRG Working Set 2024 (`irg-ws2024`) evidence importer."""

from __future__ import annotations

import html as html_lib
import json
from pathlib import Path

from PIL import Image, ImageDraw

from glyph_atlas import images as review_images
from glyph_atlas import tables
from glyph_atlas.corpus.crops import CropResolver
from glyph_atlas.corpus.index import UNIT_CORPORA
from glyph_atlas.corpus.sources import ID_FAMILIES, KNOWN, UNIT_ID_PREFIXES
from glyph_atlas.importers import irg_ws2024
from glyph_atlas.review.media import MediaCache
from glyph_atlas.schema import Classification, Document, ReviewState, Unit


def _make_boxed_image(path: Path, size: tuple[int, int], boxes: list[tuple[int, int, int, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, (250, 248, 240))
    draw = ImageDraw.Draw(img)
    for x, y, w, h in boxes:
        draw.rectangle([x, y, x + w, y + h], outline=(220, 20, 20), width=4)
        # Draw a dark glyph stroke inside the red box.
        draw.line([x + 12, y + 12, x + w - 12, y + h - 12], fill=(20, 20, 20), width=3)
    img.save(path, format="PNG")


def _build_fixture(cache: Path) -> Path:
    tsv_text = (
        "# IRG Working Set 2024\n"
        "# serial\tids\tradical\tstrokes\tsources\tstatus\tunifiedTo\n"
        "00001\t⿰㐅丂\t1\t4\tGZ-3932501\tactive\t\n"
        "00002\t⿻十丿\t1\t2\tUTC-03396\tunified\tWS2024-00003\n"
        "00003\t⿻十丿\t1\t2\tSAT-05947\tunified\tU+4E00\n"
    )
    tsv_path = cache / irg_ws2024.TSV_FILE
    tsv_path.parent.mkdir(parents=True, exist_ok=True)
    tsv_path.write_text(tsv_text, encoding="utf-8")

    # Evidence 1: red-boxed scan
    _make_boxed_image(
        cache / irg_ws2024.EVIDENCE_DIR / "gz-evidence" / "GZ-3932501.jpg",
        (400, 240),
        [(30, 40, 80, 90)],
    )
    # Evidence 2: unboxed grayscale/plain scan (fallback)
    _make_boxed_image(
        cache / irg_ws2024.EVIDENCE_DIR / "utc-evidence" / "UTC-03396-001.jpg",
        (160, 140),
        [],
    )

    ort_dir = cache / irg_ws2024.ORT_DIR
    ort_dir.mkdir(parents=True, exist_ok=True)
    (ort_dir / "00001.json").write_text(
        json.dumps(
            {
                "GZ-3932501": {
                    "evidence": [
                        {
                            "source_reference": "GZ-3932501",
                            "region": "G",
                            "evidence_no": "0",
                            "path": "/gz-evidence/GZ-3932501.jpg",
                            "description": "《古壮字字典》page 393",
                        }
                    ],
                    "info": {"data": {"IDS": "⿰㐅丂"}},
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (ort_dir / "00002.json").write_text(
        json.dumps(
            {
                "UTC-03396": {
                    "evidence": [
                        {
                            "source_reference": "UTC-03396",
                            "region": "UTC",
                            "evidence_no": "0",
                            "path": "/utc-evidence/UTC-03396-001.jpg",
                            "description": "Music score",
                        }
                    ],
                    "info": {"data": {"IDS": "⿻十丿"}},
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return tsv_path


def _crop_path(cache: Path, unit: Unit) -> Path:
    prefix = irg_ws2024.source_file()["access"]["crop"].split("{path}", 1)[0]
    assert unit.crop is not None and unit.crop.startswith(prefix)
    return cache / unit.crop.removeprefix(prefix)


def test_parse_ort_evidence_extracts_data_evidence_json() -> None:
    payload = {"SAT-05947": {"evidence": [{"path": "/sat-evidence/SAT-05947-01.jpg"}]}}
    encoded = html_lib.escape(json.dumps(payload), quote=True)
    page = f'<div data-evidence="{encoded}"></div>'
    assert irg_ws2024.parse_ort_evidence(page) == payload


def test_import_irg_ws2024_detects_red_box_and_keeps_fallback(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "irg-ws2024"
    tsv_path = _build_fixture(cache)
    out = tmp_path / "work" / "irg-ws2024"

    counts = irg_ws2024.import_all(out, cache=cache, tsv_path=tsv_path, offline=True)
    assert counts["documents"] == 1
    assert counts["units"] == 2
    assert counts["red_box"] == 1
    assert counts["fallback_full"] == 1
    assert counts["ws2024_serials"] == 2
    assert counts["code_points"] == 1
    assert counts["unencoded"] == 1
    assert counts["missing_evidence"] == 0

    docs = {d.id: d for d in tables.read(out / "documents.parquet", Document)}
    assert irg_ws2024.DOCUMENT_ID in docs

    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    assert set(units) == {
        "irg-ws2024:00001:GZ-3932501:e0:p0:b0",
        "irg-ws2024:00002:UTC-03396:e0:p0:full",
    }

    boxed = units["irg-ws2024:00001:GZ-3932501:e0:p0:b0"]
    assert boxed.classification == Classification.UNENCODED
    assert boxed.text_source == "⿰㐅丂"
    assert boxed.unicode is None
    assert boxed.meta["box_method"] == "red_box"
    assert boxed.review == ReviewState.MACHINE
    assert boxed.upstream["ws2024_code"] == "WS2024-00001"
    with Image.open(_crop_path(cache, boxed)) as cropped:
        # Inset past the 4px red border on an 80x90 box -> roughly 70x80
        assert 60 <= cropped.size[0] <= 80
        assert 70 <= cropped.size[1] <= 90

    # Serial 00002 unifies through WS2024-00003 -> U+4E00
    fallback = units["irg-ws2024:00002:UTC-03396:e0:p0:full"]
    assert fallback.classification == Classification.IDENTIFIED
    assert fallback.unicode == "U+4E00"
    assert fallback.text_source == "一"
    assert fallback.meta["box_method"] == "fallback"
    assert fallback.meta["unboxed"] is True
    with Image.open(_crop_path(cache, fallback)) as cropped:
        assert cropped.size == (160, 140)


def test_crop_resolver_and_media_cache_serve_irg_ws2024_crops(tmp_path: Path, monkeypatch) -> None:
    cache_root = tmp_path / "cache"
    cache = cache_root / "irg-ws2024"
    tsv_path = _build_fixture(cache)
    out = tmp_path / "work" / "irg-ws2024"
    irg_ws2024.import_all(out, cache=cache, tsv_path=tsv_path, offline=True)
    monkeypatch.setattr(irg_ws2024, "default_cache", lambda: cache)
    monkeypatch.setattr(review_images, "cache_root", lambda: cache_root)

    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    crop_url = units["irg-ws2024:00001:GZ-3932501:e0:p0:b0"].crop
    assert crop_url is not None

    resolver = CropResolver(tmp_path / "work")
    available, reason, mode = resolver.row_availability(
        {"crop": crop_url, "box": None, "image": None},
        "irg-ws2024",
    )
    assert available is True
    assert reason is None
    assert mode == "local_crop"

    media = MediaCache(corpus_root=tmp_path / "work", directory=tmp_path / "display-crops")
    media_url = media.corpus_image(
        {
            "corpus": "irg-ws2024",
            "crop": crop_url,
            "box": None,
            "image": None,
            "image_licence": "bespoke-free",
            "thumbnail": {"available": True},
        },
        resolver,
        edge=480,
    )
    assert media_url is not None and media_url.startswith("/atlas/media/")
    key = media_url.rsplit("/", 1)[-1].removesuffix(".webp")
    assert media.materialize(key).is_file()


def test_irg_ws2024_registered_as_corpus() -> None:
    assert "irg-ws2024" in UNIT_CORPORA
    assert "irg-ws2024" in ID_FAMILIES
    assert UNIT_ID_PREFIXES.get("irg-ws2024:") == "irg-ws2024"
    assert any(known["name"] == "irg-ws2024" for known in KNOWN)


def test_detect_red_boxes_keeps_all_mixed_boxes_and_rejects_diagonal_stroke() -> None:
    # 9 boxes (mixed strict red + softer red) must all be detected without an 8-box cap.
    img = Image.new("RGB", (600, 600), (250, 248, 240))
    draw = ImageDraw.Draw(img)
    for idx in range(9):
        col, row = idx % 3, idx // 3
        x, y = 30 + col * 180, 30 + row * 180
        color = (220, 20, 20) if idx % 2 == 0 else (175, 115, 115)
        draw.rectangle([x, y, x + 80, y + 80], outline=color, width=4)
    assert len(irg_ws2024.detect_red_boxes(img)) == 9

    # A bare diagonal red stroke is not an enclosed box and must yield [] (triggering fallback).
    slash = Image.new("RGB", (300, 300), (250, 248, 240))
    ImageDraw.Draw(slash).line([40, 40, 160, 160], fill=(220, 20, 20), width=4)
    assert irg_ws2024.detect_red_boxes(slash) == []


def test_detect_red_boxes_ignores_warm_sepia_parchment_patches() -> None:
    # Warm sepia paper patches (R=210, G=165, B=110) must not trigger false boxes, while a real
    # red box on the same sepia page is still detected cleanly.
    img = Image.new("RGB", (500, 400), (225, 195, 145))
    draw = ImageDraw.Draw(img)
    draw.rectangle([40, 40, 120, 120], outline=(210, 165, 110), width=5)
    draw.rectangle([260, 140, 350, 230], outline=(215, 30, 30), width=4)
    boxes = irg_ws2024.detect_red_boxes(img)
    assert len(boxes) == 1
    x, y, w, h = boxes[0]
    assert 255 <= x <= 275 and 135 <= y <= 155 and 70 <= w <= 95 and 70 <= h <= 95


def test_detect_red_boxes_downscales_by_pixel_budget_with_per_axis_rescaling(monkeypatch) -> None:
    monkeypatch.setattr(irg_ws2024, "MAX_DETECT_PIXELS", 20_000)
    img = Image.new("RGB", (800, 100), (250, 248, 240))
    ImageDraw.Draw(img).rectangle([400, 10, 480, 90], outline=(220, 20, 20), width=6)
    boxes = irg_ws2024.detect_red_boxes(img)
    assert len(boxes) == 1
    x, y, w, h = boxes[0]
    assert 395 <= x <= 420 and 5 <= y <= 25 and 55 <= w <= 85 and 55 <= h <= 85


def test_multibox_evidence_keeps_cuts_unlabelled(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "irg-ws2024"
    tsv_path = _build_fixture(cache)
    # Overwrite evidence 1 with a 2-box multi-character sheet.
    _make_boxed_image(
        cache / irg_ws2024.EVIDENCE_DIR / "gz-evidence" / "GZ-3932501.jpg",
        (400, 240),
        [(30, 40, 80, 90), (220, 40, 80, 90)],
    )
    out = tmp_path / "work" / "irg-ws2024"
    counts = irg_ws2024.import_all(out, cache=cache, tsv_path=tsv_path, serials={"00001"}, offline=True)
    assert counts["units"] == 2
    assert counts["ambiguous_multi_box"] == 2
    assert counts["unidentified"] == 2
    units = list(tables.read(out / "units.parquet", Unit))
    for u in units:
        assert u.classification == Classification.UNIDENTIFIED
        assert u.text_source is None
        assert u.unicode is None
        assert u.meta["ambiguous_multi_box"] is True
        assert u.upstream["candidate_ids"] == "⿰㐅丂"


def test_select_matching_boxes_thresholds() -> None:
    assert irg_ws2024.select_matching_boxes([0.76, 0.72]) == {0, 1}
    assert irg_ws2024.select_matching_boxes([0.52, 0.15, 0.48]) == {0, 2}
    assert irg_ws2024.select_matching_boxes([0.36, 0.16, 0.02]) == {0}
    assert irg_ws2024.select_matching_boxes([0.36, 0.28, 0.10]) == set()
    assert irg_ws2024.select_matching_boxes([0.25, 0.05]) == set()


def test_multibox_disambiguated_by_reference_glyph(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "irg-ws2024"
    tsv_path = _build_fixture(cache)
    # Build a 2-box evidence page: box 0 contains a '+' cross, box 1 contains an 'O' ring.
    ev_path = cache / irg_ws2024.EVIDENCE_DIR / "gz-evidence" / "GZ-3932501.jpg"
    img = Image.new("RGB", (400, 240), (250, 248, 240))
    draw = ImageDraw.Draw(img)
    # Box 0: '+' glyph
    draw.rectangle([30, 40, 110, 120], outline=(220, 20, 20), width=4)
    draw.line([70, 52, 70, 108], fill=(15, 15, 15), width=8)
    draw.line([42, 80, 98, 80], fill=(15, 15, 15), width=8)
    # Box 1: 'O' ring
    draw.rectangle([220, 40, 300, 120], outline=(220, 20, 20), width=4)
    draw.ellipse([232, 52, 288, 108], outline=(15, 15, 15), width=8)
    img.save(ev_path, format="PNG")

    # Cache a '+' reference glyph PNG for GZ-3932501.
    ref_path = cache / irg_ws2024.BITMAPS_DIR / "GZ-3932501.png"
    ref_path.parent.mkdir(parents=True, exist_ok=True)
    ref = Image.new("RGB", (100, 100), (255, 255, 255))
    rdraw = ImageDraw.Draw(ref)
    rdraw.line([50, 15, 50, 85], fill=(0, 0, 0), width=10)
    rdraw.line([15, 50, 85, 50], fill=(0, 0, 0), width=10)
    ref.save(ref_path, format="PNG")

    out = tmp_path / "work" / "irg-ws2024"
    counts = irg_ws2024.import_all(out, cache=cache, tsv_path=tsv_path, serials={"00001"}, offline=True)
    assert counts["units"] == 2
    assert counts["ref_disambiguated"] == 1
    assert counts["ambiguous_multi_box"] == 1

    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    matched = units["irg-ws2024:00001:GZ-3932501:e0:p0:b0"]
    assert matched.classification == Classification.UNENCODED
    assert matched.text_source == "⿰㐅丂"
    assert matched.meta["box_method"] == "red_box_ref"
    assert matched.meta["ref_ncc"] >= 0.45

    unmatched = units["irg-ws2024:00001:GZ-3932501:e0:p0:b1"]
    assert unmatched.classification == Classification.UNIDENTIFIED
    assert unmatched.text_source is None
    assert unmatched.meta["ambiguous_multi_box"] is True
    assert unmatched.upstream["candidate_ids"] == "⿰㐅丂"


def test_reference_glyph_handles_transparent_png_and_sparse_stroke(tmp_path: Path) -> None:
    # Black single horizontal stroke (<5% ink) on transparent black background.
    ref_path = tmp_path / "sparse.png"
    rgba = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
    ImageDraw.Draw(rgba).line([16, 64, 112, 64], fill=(0, 0, 0, 255), width=3)
    rgba.save(ref_path, format="PNG")
    loaded = irg_ws2024.load_reference_glyph(ref_path)
    assert loaded is not None
    assert irg_ws2024._ink_ncc_vector(loaded) is not None
