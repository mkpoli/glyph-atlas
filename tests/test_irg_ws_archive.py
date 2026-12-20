"""Tests for the archived IRG Working Sets (`irg-ws-archive`: WS2017 & WS2021) importer."""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw

from glyph_atlas import images as review_images
from glyph_atlas import tables
from glyph_atlas.corpus.crops import CropResolver
from glyph_atlas.corpus.index import UNIT_CORPORA
from glyph_atlas.corpus.sources import ID_FAMILIES, KNOWN, UNIT_ID_PREFIXES
from glyph_atlas.importers import irg_ws_archive
from glyph_atlas.review.media import MediaCache
from glyph_atlas.schema import Classification, Document, ReviewState, Unit


def _make_boxed_image(path: Path, size: tuple[int, int], boxes: list[tuple[int, int, int, int]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    img = Image.new("RGB", size, (250, 248, 240))
    draw = ImageDraw.Draw(img)
    for x, y, w, h in boxes:
        draw.rectangle([x, y, x + w, y + h], outline=(220, 20, 20), width=4)
        draw.line([x + 12, y + 12, x + w - 12, y + h - 12], fill=(20, 20, 20), width=3)
    img.save(path, format="PNG")


def _build_fixture(cache: Path) -> Path:
    tsv_text = (
        "# IRG Working Sets 2017 & 2021 archive\n"
        "# ws\tserial\tids\tradical\tstrokes\tsources\tstatus\tunifiedTo\n"
        "ws2021\t00014\t⿰⿳一巛⿸厂二少\t1\t12\tGKJ-00944\tpending\t\n"
        "ws2017\t00004\t⿱一丛\t1\t6\tGXM-00417\tpending\t\n"
        "ws2017\t00047\t⿱𠂉𢌬\t1\t5\tV-F07C1\tunified\tWS2017-00046\n"
        "ws2017\t00046\t⿱𠂉𢌬\t1\t5\tV-F07C0\tunified\tU+4E00\n"
    )
    tsv_path = cache / irg_ws_archive.TSV_FILE
    tsv_path.parent.mkdir(parents=True, exist_ok=True)
    tsv_path.write_text(tsv_text, encoding="utf-8")

    # WS2021 red-boxed evidence
    _make_boxed_image(
        cache / irg_ws_archive.EVIDENCE_DIR / "ws2021" / "g-evidence" / "GKJ-00944.jpg",
        (360, 220),
        [(40, 30, 80, 90)],
    )
    # WS2017 red-boxed evidence (resolved by URL hash cache key)
    ws2017_url = "https://hc.jsecs.org/irg/ws2017/data/g-evidence/GXM-00417.jpg"
    ws2017_key = irg_ws_archive._cache_key_for_url("ws2017", ws2017_url)
    _make_boxed_image(
        cache / irg_ws_archive.EVIDENCE_DIR / ws2017_key,
        (320, 200),
        [(100, 40, 70, 80)],
    )
    # WS2017 unified unboxed fallback evidence
    v_url = "https://hc.jsecs.org/irg/ws2017/data/v-evidence/V-F07C1.png"
    v_key = irg_ws_archive._cache_key_for_url("ws2017", v_url)
    _make_boxed_image(
        cache / irg_ws_archive.EVIDENCE_DIR / v_key,
        (140, 120),
        [],
    )

    ort21 = cache / irg_ws_archive.ORT_DIR / "ws2021"
    ort21.mkdir(parents=True, exist_ok=True)
    (ort21 / "00014.json").write_text(
        json.dumps(
            {
                "GKJ-00944": {
                    "evidence": [
                        {
                            "source_reference": "GKJ-00944",
                            "region": "G",
                            "evidence_no": "0",
                            "path": "/g-evidence/GKJ-00944.jpg",
                            "description": "WS2021 evidence",
                        }
                    ],
                    "info": {"data": {"IDS": "⿰⿳一巛⿸厂二少"}},
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    ort17 = cache / irg_ws_archive.ORT_DIR / "ws2017"
    ort17.mkdir(parents=True, exist_ok=True)
    (ort17 / "00004.json").write_text(
        json.dumps(
            {
                "GXM-00417": {
                    "source_identifier": "GXM-00417",
                    "region": "G",
                    "data": {
                        "G Ref. to Evidence doc": "公安部治安管理局",
                        "G file name of evidence image": "GXM-00417.jpg",
                    },
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    (ort17 / "00047.json").write_text(
        json.dumps(
            {
                "V-F07C1": {
                    "source_identifier": "V-F07C1",
                    "region": "V",
                    "data": {
                        "V Evidence": "Nom Dictionary",
                        "V Evidence File": "V-F07C1.png",
                    },
                }
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    return tsv_path


def _crop_path(cache: Path, unit: Unit) -> Path:
    prefix = irg_ws_archive.source_file()["access"]["crop"].split("{path}", 1)[0]
    assert unit.crop is not None and unit.crop.startswith(prefix)
    return cache / unit.crop.removeprefix(prefix)


def test_ws2017_evidence_url_resolution() -> None:
    assert irg_ws_archive._ws2017_evidence_urls(
        "T", {"T File name of evidence image": "TCA_CJK_2015 page 7\nT13-1234.png"}
    ) == [
        f"{irg_ws_archive.WS2015_RAW_BASE}/t-evidence/IRGN2128A4Evidences-007.png",
        "https://hc.jsecs.org/irg/ws2017/data/t-evidence/T13-1234.png",
    ]
    # Keep-every-cut: Deleted K entries still retain their evidence URL and record the deletion note.
    assert irg_ws_archive._ws2017_evidence_urls(
        "K",
        {"K file name of evidence image": "KC-0001.jpg", "K Revised information (2018.03.16)": "Deleted"},
    ) == ["https://hc.jsecs.org/irg/ws2017/data/k-evidence/KC-0001.jpg"]
    assert "Deleted" in irg_ws_archive._ws2017_description({"K Revised information (2018.03.16)": "Deleted"})


def test_ensure_tsv_respects_offline_flag(tmp_path: Path) -> None:
    import pytest

    with pytest.raises(FileNotFoundError):
        irg_ws_archive.ensure_tsv(tmp_path, irg_ws_archive.source_file(), offline=True)


def test_import_irg_ws_archive_handles_ws2017_and_ws2021(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "irg-ws-archive"
    tsv_path = _build_fixture(cache)
    out = tmp_path / "work" / "irg-ws-archive"

    counts = irg_ws_archive.import_all(out, cache=cache, tsv_path=tsv_path, offline=True)
    assert counts["documents"] == 1
    assert counts["units"] == 3
    assert counts["red_box"] == 2
    assert counts["fallback_full"] == 1
    assert counts["archive_entries"] == 3
    assert counts["code_points"] == 1
    assert counts["unencoded"] == 2

    docs = {d.id: d for d in tables.read(out / "documents.parquet", Document)}
    assert irg_ws_archive.DOCUMENT_ID in docs

    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    assert set(units) == {
        "irg-ws-archive:ws2021:00014:GKJ-00944:e0:p0:b0",
        "irg-ws-archive:ws2017:00004:GXM-00417:e0:p0:b0",
        "irg-ws-archive:ws2017:00047:V-F07C1:e0:p0:full",
    }

    u21 = units["irg-ws-archive:ws2021:00014:GKJ-00944:e0:p0:b0"]
    assert u21.classification == Classification.UNENCODED
    assert u21.text_source == "⿰⿳一巛⿸厂二少"
    assert u21.upstream["irg_code"] == "WS2021-00014"

    u17 = units["irg-ws-archive:ws2017:00004:GXM-00417:e0:p0:b0"]
    assert u17.classification == Classification.UNENCODED
    assert u17.text_source == "⿱一丛"
    assert u17.upstream["irg_code"] == "WS2017-00004"
    assert u17.upstream["description"] == "公安部治安管理局"

    unified = units["irg-ws-archive:ws2017:00047:V-F07C1:e0:p0:full"]
    assert unified.classification == Classification.IDENTIFIED
    assert unified.unicode == "U+4E00"
    assert unified.review == ReviewState.MACHINE
    assert unified.meta["box_method"] == "fallback"


def test_crop_resolver_and_media_cache_serve_irg_ws_archive(tmp_path: Path, monkeypatch) -> None:
    cache_root = tmp_path / "cache"
    cache = cache_root / "irg-ws-archive"
    tsv_path = _build_fixture(cache)
    out = tmp_path / "work" / "irg-ws-archive"
    irg_ws_archive.import_all(out, cache=cache, tsv_path=tsv_path, offline=True)
    monkeypatch.setattr(irg_ws_archive, "default_cache", lambda: cache)
    monkeypatch.setattr(review_images, "cache_root", lambda: cache_root)

    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    crop_url = units["irg-ws-archive:ws2021:00014:GKJ-00944:e0:p0:b0"].crop
    assert crop_url is not None

    resolver = CropResolver(tmp_path / "work")
    available, reason, mode = resolver.row_availability(
        {"crop": crop_url, "box": None, "image": None},
        "irg-ws-archive",
    )
    assert available is True
    assert reason is None
    assert mode == "local_crop"

    media = MediaCache(corpus_root=tmp_path / "work", directory=tmp_path / "display-crops")
    media_url = media.corpus_image(
        {
            "corpus": "irg-ws-archive",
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


def test_irg_ws_archive_registered_as_corpus() -> None:
    assert "irg-ws-archive" in UNIT_CORPORA
    assert "irg-ws-archive" in ID_FAMILIES
    assert UNIT_ID_PREFIXES.get("irg-ws-archive:") == "irg-ws-archive"
    assert any(known["name"] == "irg-ws-archive" for known in KNOWN)


def test_archive_multibox_evidence_keeps_cuts_unlabelled(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "irg-ws-archive"
    tsv_path = _build_fixture(cache)
    ws2017_url = "https://hc.jsecs.org/irg/ws2017/data/g-evidence/GXM-00417.jpg"
    ws2017_key = irg_ws_archive._cache_key_for_url("ws2017", ws2017_url)
    _make_boxed_image(
        cache / irg_ws_archive.EVIDENCE_DIR / ws2017_key,
        (400, 220),
        [(30, 40, 70, 80), (220, 40, 70, 80)],
    )
    out = tmp_path / "work" / "irg-ws-archive"
    counts = irg_ws_archive.import_all(out, cache=cache, tsv_path=tsv_path, sets={"ws2017"}, offline=True)
    assert counts["ambiguous_multi_box"] == 2
    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    for idx in (0, 1):
        u = units[f"irg-ws-archive:ws2017:00004:GXM-00417:e0:p0:b{idx}"]
        assert u.classification == Classification.UNIDENTIFIED
        assert u.text_source is None
        assert u.unicode is None
        assert u.meta["ambiguous_multi_box"] is True
        assert u.upstream["candidate_ids"] == "⿱一丛"


def test_archive_multibox_disambiguated_by_reference_glyph(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "irg-ws-archive"
    tsv_path = _build_fixture(cache)
    ws2017_url = "https://hc.jsecs.org/irg/ws2017/data/g-evidence/GXM-00417.jpg"
    ws2017_key = irg_ws_archive._cache_key_for_url("ws2017", ws2017_url)
    img = Image.new("RGB", (400, 220), (250, 248, 240))
    draw = ImageDraw.Draw(img)
    draw.rectangle([30, 40, 110, 120], outline=(220, 20, 20), width=4)
    draw.line([70, 52, 70, 108], fill=(15, 15, 15), width=8)
    draw.line([42, 80, 98, 80], fill=(15, 15, 15), width=8)
    draw.rectangle([220, 40, 300, 120], outline=(220, 20, 20), width=4)
    draw.ellipse([232, 52, 288, 108], outline=(15, 15, 15), width=8)
    img.save(cache / irg_ws_archive.EVIDENCE_DIR / ws2017_key, format="PNG")

    ref_path = cache / irg_ws_archive.BITMAPS_DIR / "ws2017" / "GXM-00417.png"
    ref_path.parent.mkdir(parents=True, exist_ok=True)
    ref = Image.new("RGB", (100, 100), (255, 255, 255))
    rdraw = ImageDraw.Draw(ref)
    rdraw.line([50, 15, 50, 85], fill=(0, 0, 0), width=10)
    rdraw.line([15, 50, 85, 50], fill=(0, 0, 0), width=10)
    ref.save(ref_path, format="PNG")

    out = tmp_path / "work" / "irg-ws-archive"
    counts = irg_ws_archive.import_all(out, cache=cache, tsv_path=tsv_path, sets={"ws2017"}, offline=True)
    assert counts["ref_disambiguated"] == 1
    assert counts["ambiguous_multi_box"] == 1
    units = {u.id: u for u in tables.read(out / "units.parquet", Unit)}
    matched = units["irg-ws-archive:ws2017:00004:GXM-00417:e0:p0:b0"]
    assert matched.classification == Classification.UNENCODED
    assert matched.text_source == "⿱一丛"
    assert matched.meta["box_method"] == "red_box_ref"
    unmatched = units["irg-ws-archive:ws2017:00004:GXM-00417:e0:p0:b1"]
    assert unmatched.classification == Classification.UNIDENTIFIED
    assert unmatched.meta["ambiguous_multi_box"] is True
