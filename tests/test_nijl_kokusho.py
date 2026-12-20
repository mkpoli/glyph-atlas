"""Tests for the NIJL「日本古典籍体現系オープンデータセット」(`nijl-kokusho`) importer."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from glyph_atlas import tables
from glyph_atlas.importers import nijl_kokusho
from glyph_atlas.schema import Document, Licence, Line, Page


def _write_repo(cache: Path, bid: str, *, include_manifest: bool = True) -> Path:
    repo = cache / f"{bid}_text"
    json_dir = repo / "kotenocr3bid" / bid / "json"
    json_dir.mkdir(parents=True, exist_ok=True)

    with (repo / "kotenocr3bid" / f"corresp_{bid}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["path", "uri"])
        writer.writerow([
            f"{bid}/00001.jpg",
            f"https://kokusho.nijl.ac.jp/api/iiif/{bid}/v4/KYUS/KYUS-00000.tif/full/full/0/default.jpg",
        ])

    page1 = {
        "imginfo": {"img_width": 5728, "img_height": 4032, "img_name": "00001.jpg"},
        "contents": [
            [2101, 744, 2354, 1515, "風氷林"],
            [100, 100, 100, 200, "零幅"],  # degenerate box: x2 == x1
        ],
    }
    page2 = {
        "imginfo": {"img_width": 5728, "img_height": 4032, "img_name": "00002.jpg"},
        "contents": [[400, 500, 600, 1200, "次頁"]],
    }
    (json_dir / "00001.json").write_text(json.dumps(page1, ensure_ascii=False), encoding="utf-8")
    (json_dir / "00002.json").write_text(json.dumps(page2, ensure_ascii=False), encoding="utf-8")

    if include_manifest:
        manifest = {
            "label": {"ja": ["風氷林集"]},
            "attribution": "九州大学附属図書館",
            "license": "https://creativecommons.org/publicdomain/mark/1.0/",
        }
        (cache / f"{bid}_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    return repo


def test_import_book_and_offline_cache(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    _write_repo(cache, "300096401")
    out = tmp_path / "out"

    counts = nijl_kokusho.import_all(out, bids=["300096401"], cache=cache, offline=True)
    assert counts["documents"] == 1
    assert counts["pages"] == 2
    assert counts["lines"] == 3
    assert counts["degenerate_boxes"] == 1
    assert counts["missing_corresp"] == 1

    docs = {d.id: d for d in tables.read(out / "documents.parquet", Document)}
    doc = docs["nijl-kokusho:300096401"]
    assert doc.title == "風氷林集"
    assert doc.holder == "九州大学附属図書館"
    assert doc.image_rights.licence == Licence.PDM
    assert doc.text_rights.licence == Licence.PUBLIC_DOMAIN
    assert doc.source_refs["kokusho"] == "https://kokusho.nijl.ac.jp/biblio/300096401"

    pages = {p.id: p for p in tables.read(out / "pages.parquet", Page)}
    p1 = pages["nijl-kokusho:300096401:00001"]
    assert (p1.width, p1.height) == (5728, 4032)
    assert p1.image.startswith("https://kokusho.nijl.ac.jp/api/iiif/300096401/")
    p2 = pages["nijl-kokusho:300096401:00002"]
    assert p2.image == "file:300096401/00002.jpg"

    lines = {ln.id: ln for ln in tables.read(out / "lines.parquet", Line)}
    l0 = lines["nijl-kokusho:300096401:00001:0000"]
    assert l0.text == "風氷林"
    assert l0.box is not None and (l0.box.x, l0.box.y, l0.box.w, l0.box.h) == (2101, 744, 253, 771)
    assert l0.match_method == "ndlkotenocr-v3"

    l1 = lines["nijl-kokusho:300096401:00001:0001"]
    assert l1.box is None
    assert l1.meta["raw_box"] == [100, 100, 100, 200]


def test_offline_discovery_limit_and_missing_bid(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    _write_repo(cache, "300096401", include_manifest=False)
    _write_repo(cache, "300096402", include_manifest=False)

    counts = nijl_kokusho.import_all(tmp_path / "limited", limit=1, cache=cache, offline=True)
    assert counts["documents"] == 1

    with pytest.raises(FileNotFoundError):
        nijl_kokusho.import_all(tmp_path / "missing", bids=["999999999"], cache=cache, offline=True)


def test_discover_bids_and_manifest_use_net_download(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[str, str | None]] = []

    def fake_download(url: str, dest: Path, *, expected: str | None = None, refresh: bool = False, **_: object) -> Path:
        calls.append((url, expected))
        dest.parent.mkdir(parents=True, exist_ok=True)
        if "groups/Kokusho/projects" in url:
            payload = [{"path": "300096393_text"}, {"path": "other_repo"}, {"path": "300096392_text"}]
            dest.write_text(json.dumps(payload), encoding="utf-8")
            return dest
        if "300096393/manifest" in url:
            dest.write_text(json.dumps({"label": "風詠林", "attribution": "九州大学"}), encoding="utf-8")
            return dest
        raise nijl_kokusho.net.DownloadError("404")

    monkeypatch.setattr(nijl_kokusho.net, "download", fake_download)
    raw = nijl_kokusho.source_file()

    bids = nijl_kokusho.discover_bids(2, raw=raw, cache=tmp_path)
    assert bids == ["300096393", "300096392"]

    meta = nijl_kokusho._fetch_manifest_meta("300096393", tmp_path, offline=False, raw=raw)
    assert meta["label"] == "風詠林"

    missing = nijl_kokusho._fetch_manifest_meta("999999999", tmp_path, offline=False, raw=raw)
    assert missing == {}
    assert all(expected == "json" for _, expected in calls)


def test_import_book_skips_nijl_catalog_cards(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    bid = "300096397"
    repo = cache / f"{bid}_text"
    json_dir = repo / "kotenocr3bid" / bid / "json"
    json_dir.mkdir(parents=True, exist_ok=True)

    with (repo / "kotenocr3bid" / f"corresp_{bid}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["path", "uri"])
        writer.writerow([
            f"{bid}/00001.jpg",
            f"https://kokusho.nijl.ac.jp/api/iiif/{bid}/v4/KYUS/KYUS-13969/KYUS-13969-00000.tif/full/full/0/default.jpg",
        ])
        writer.writerow([
            f"{bid}/00002.jpg",
            f"https://kokusho.nijl.ac.jp/api/iiif/{bid}/v4/KYUS/KYUS-13969/KYUS-13969-00001.tif/full/full/0/default.jpg",
        ])

    # Modern A4 400-DPI NIJL library catalog card — must be excluded.
    card_page = {
        "imginfo": {"img_width": 3307, "img_height": 4677, "img_name": "00001.jpg"},
        "contents": [[100, 100, 300, 200, "書名"], [100, 300, 300, 400, "刊本"]],
    }
    # Real woodblock cover spread — must be kept with seq=0.
    cover_page = {
        "imginfo": {"img_width": 5728, "img_height": 4032, "img_name": "00002.jpg"},
        "contents": [[200, 300, 400, 900, "物覺秘密傳"]],
    }
    (json_dir / "00001.json").write_text(json.dumps(card_page, ensure_ascii=False), encoding="utf-8")
    (json_dir / "00002.json").write_text(json.dumps(cover_page, ensure_ascii=False), encoding="utf-8")

    out = tmp_path / "out"
    counts = nijl_kokusho.import_all(out, bids=[bid], cache=cache, offline=True)
    assert counts["catalog_cards_skipped"] == 1
    assert counts["pages"] == 1
    assert counts["lines"] == 1

    pages = list(tables.read(out / "pages.parquet", Page))
    assert [p.id for p in pages] == [f"nijl-kokusho:{bid}:00002"]
    assert pages[0].seq == 0

    lines = list(tables.read(out / "lines.parquet", Line))
    assert [ln.page_id for ln in lines] == [f"nijl-kokusho:{bid}:00002"]
    assert lines[0].text == "物覺秘密傳"

    assert nijl_kokusho.is_catalog_card("https://example.org/KYUS-00000.tif/full/full/0/default.jpg", 3307, 4677)
    assert nijl_kokusho.is_catalog_card("https://example.org/KYUS-00000.tif?download=1", 2480, 3508)
    # Non-card pages must be retained (no false-positive drops).
    assert not nijl_kokusho.is_catalog_card("https://example.org/KYUS-00000.tif/full/full/0/default.jpg", 5728, 4032)
    assert not nijl_kokusho.is_catalog_card("https://example.org/KYUS-00001.tif/full/full/0/default.jpg", 3307, 4677)
    assert not nijl_kokusho.is_catalog_card("https://example.org/KYUS-00000.tif/full/full/0/default.jpg", 3307, 4677, page_index=1)
    assert not nijl_kokusho.is_catalog_card("", 3307, 4677)
    assert not nijl_kokusho.is_catalog_card("https://example.org/KYUS-00000.tif/full/full/0/default.jpg", 0, 0)
    assert not nijl_kokusho.is_catalog_card("https://example.org/KYUS-00000.tif/full/full/0/default.jpg", 2000, 2200)


def test_import_book_all_catalog_cards_skipped(tmp_path: Path) -> None:
    cache = tmp_path / "cache"
    bid = "300096398"
    repo = cache / f"{bid}_text"
    json_dir = repo / "kotenocr3bid" / bid / "json"
    json_dir.mkdir(parents=True, exist_ok=True)
    with (repo / "kotenocr3bid" / f"corresp_{bid}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["path", "uri"])
        writer.writerow([f"{bid}/00001.jpg", f"https://kokusho.nijl.ac.jp/api/iiif/{bid}/v4/KYUS/KYUS-13970-00000.tif/full/full/0/default.jpg"])
    (json_dir / "00001.json").write_text(
        json.dumps({"imginfo": {"img_width": 3307, "img_height": 4677, "img_name": "00001.jpg"}, "contents": [[10, 10, 50, 50, "書名"]]}),
        encoding="utf-8",
    )
    out = tmp_path / "out"
    counts = nijl_kokusho.import_all(out, bids=[bid], cache=cache, offline=True)
    assert counts["catalog_cards_skipped"] == 1
    assert counts["pages"] == 0
    assert counts["lines"] == 0
