"""Unit tests for `scripts/fill_honkoku_gaps.py`."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from glyph_cutter.schema import Box as CutterBox
from glyph_cutter.schema import PageLayout
from PIL import Image, ImageDraw

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "fill_honkoku_gaps.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("fill_honkoku_gaps", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_select_gap_pieces_keeps_only_missing_on_page_inked_boxes():
    mod = _load_module()
    img = Image.new("RGB", (500, 500), (20, 20, 20))
    dr = ImageDraw.Draw(img)
    dr.rectangle([60, 40, 440, 460], fill=(240, 235, 224))
    # Inked existing char at (120..160, 120..160)
    dr.rectangle([120, 120, 160, 160], fill=(25, 25, 25))
    # Inked missing char in missed column at (260..300, 120..160)
    dr.rectangle([260, 120, 300, 160], fill=(25, 25, 25))
    gray = np.asarray(img.convert("L"), dtype=np.uint8)

    lay = PageLayout(
        page_size=(500, 500),
        page_box=CutterBox(60.0, 40.0, 380.0, 420.0),
        inner_areas=(CutterBox(80.0, 60.0, 340.0, 380.0),),
        gutter_box=CutterBox(245.0, 40.0, 10.0, 420.0),
        is_spread=True,
    )
    existing = [CutterBox(118.0, 118.0, 44.0, 44.0)]
    # Inked gutter line at x=245..255
    dr.rectangle([245, 80, 255, 220], fill=(20, 20, 20))
    gray = np.asarray(img.convert("L"), dtype=np.uint8)
    pieces = [
        SimpleNamespace(box=CutterBox(10.0, 10.0, 40.0, 40.0)),  # outside page -> drop
        SimpleNamespace(box=CutterBox(245.0, 100.0, 10.0, 90.0)),  # inside gutter -> drop
        SimpleNamespace(box=CutterBox(120.0, 120.0, 42.0, 42.0)),  # overlaps existing -> drop
        SimpleNamespace(box=CutterBox(260.0, 260.0, 42.0, 42.0)),  # blank paper -> drop
        SimpleNamespace(box=CutterBox(258.0, 118.0, 44.0, 44.0)),  # genuine missing char -> keep
    ]
    kept = mod.select_gap_pieces(
        pieces=pieces, existing_boxes=existing, page_layout=lay, gray=gray, width=500, height=500
    )
    assert len(kept) == 1
    assert (kept[0].x, kept[0].y, kept[0].w, kept[0].h) == (258, 118, 44, 44)


def test_is_gapped_page_detects_low_count_and_column_gaps():
    mod = _load_module()
    # Low crop count (< 120) -> gapped
    assert mod.is_gapped_page([{"box": {"x": 100, "y": 100, "w": 40, "h": 40}}] * 50, 1000) is True
    # 150 crops all packed on right half (narrow span) -> gapped
    right_only = [{"box": {"x": 600 + (i % 5) * 60, "y": 50 + (i // 5) * 30, "w": 40, "h": 25}} for i in range(150)]
    assert mod.is_gapped_page(right_only, 1000) is True
    # 150 crops evenly spread across full page -> not gapped
    even = [{"box": {"x": 100 + (i % 10) * 80, "y": 50 + (i // 10) * 40, "w": 40, "h": 35}} for i in range(150)]
    assert mod.is_gapped_page(even, 1000) is False


def test_document_from_bundle_falls_back_to_crop_rights_for_ws_pages():
    mod = _load_module()
    crops = [
        {
            "licence": "PD",
            "attribution": "Wikimedia Commons",
            "rights_url": "https://commons.wikimedia.org/wiki/File:example.djvu",
            "source": "明實錄",
        }
    ]
    doc = mod.document_from_bundle("ws:zh:scan:37f0b2b3:68", {}, crops)
    assert doc.id == "ws:zh:scan:37f0b2b3"
    assert doc.title == "明實錄"
    assert doc.image_rights is not None
    assert doc.image_rights.licence.value == "PD"
    assert doc.image_rights.attribution == "Wikimedia Commons"


def test_document_from_bundle_preserves_honkoku_production_override():
    mod = _load_module()
    doc = mod.document_from_bundle(
        "hl:B862AA9124244EB9D088F63F0069DED3:11",
        {"document": "hl:B862AA9124244EB9D088F63F0069DED3", "title": "豊橋志要"},
        [],
    )
    assert doc.source_refs.get("honkoku-data") == "B862AA9124244EB9D088F63F0069DED3"
    assert doc.production == "printed/type"


def test_parse_seq_index_and_gap_unit_id():
    mod = _load_module()
    assert mod.parse_seq_index("hl:abc:51", {"canvas_index": 51}) == 51
    assert mod.parse_seq_index("ws:zh:scan:abc:68", {"page_number": 68}) == 67
    assert mod.parse_seq_index("ws:zh:scan:abc:68", {}) == 67
    assert mod.parse_seq_index("codh-tensho:TE00039:p0016", {}) == 16
    assert mod.parse_seq_index("misc:foo:bar", {}) == 0
    assert mod.gap_unit_id("hl:abc:51", 0) == "hl-gap:hl:abc:51:0"
    assert mod.gap_unit_id("ws:zh:scan:abc:68", 3) == "gap:ws:zh:scan:abc:68:3"
    assert mod.next_gap_seq("hl:abc:51", [{"id": "ex:1"}, {"id": "hl-gap:hl:abc:51:0"}, {"id": "hl-gap:hl:abc:51:126"}]) == 127
    assert mod.next_gap_seq("hl:abc:51", [{"id": "ex:1"}]) == 0


def test_document_from_bundle_prefers_canonical_book_title():
    mod = _load_module()
    doc = mod.document_from_bundle(
        "ws:zh:scan:ec70dc355fe3a7088d8e15e6:95",
        {"document": "ws:zh:scan:ec70dc355fe3a7088d8e15e6", "title": "Sibu Congkan0099-司馬光-資治通鑑-80-01"},
        [],
        book_title="資治通鑑　第1冊（四部叢刊本）",
    )
    assert doc.title == "資治通鑑　第1冊（四部叢刊本）"


def test_select_gap_pieces_keeps_thin_and_isolated_inked_glyphs():
    mod = _load_module()
    img = Image.new("RGB", (800, 800), (225, 215, 195))
    dr = ImageDraw.Draw(img)

    existing = [CutterBox(120.0, 200.0, 40.0, 40.0)]
    dr.rectangle([124, 204, 156, 236], fill=(35, 35, 35))

    # 1. Thin horizontal 一 (45x8) -> KEEP (寧濫毋缺)
    dr.rectangle([200, 216, 244, 222], fill=(35, 35, 35))
    thin_yi = SimpleNamespace(box=CutterBox(198.0, 214.0, 48.0, 10.0), kind="box", detections=(1,))

    # 2. Narrow vertical く (20x48) -> KEEP
    dr.rectangle([280, 204, 296, 248], fill=(35, 35, 35))
    narrow_ku = SimpleNamespace(box=CutterBox(278.0, 202.0, 20.0, 48.0), kind="box", detections=(2,))

    # 3. Standalone isolated inked character -> KEEP
    dr.rectangle([600, 500, 636, 536], fill=(35, 35, 35))
    isolated_char = SimpleNamespace(box=CutterBox(598.0, 498.0, 40.0, 40.0), kind="ink", detections=())

    # 4. Tiny 3x3 pixel dust -> DROP
    dr.rectangle([400, 400, 402, 402], fill=(35, 35, 35))
    dust = SimpleNamespace(box=CutterBox(400.0, 400.0, 3.0, 3.0), kind="ink", detections=())

    lay = PageLayout(
        page_size=(800, 800),
        page_box=CutterBox(0.0, 0.0, 800.0, 800.0),
        inner_areas=(CutterBox(0.0, 0.0, 800.0, 800.0),),
        gutter_box=None,
        is_spread=False,
    )
    rgb_arr = np.asarray(img, dtype=np.uint8)
    gray_arr = np.asarray(img.convert("L"), dtype=np.uint8)

    kept = mod.select_gap_pieces(
        pieces=[thin_yi, narrow_ku, isolated_char, dust],
        existing_boxes=existing,
        page_layout=lay,
        gray=gray_arr,
        rgb=rgb_arr,
        width=800,
        height=800,
    )
    assert [(b.x, b.y) for b in kept] == [(198, 214), (278, 202), (598, 498)]


def test_partition_existing_crops_replaces_only_live_unreviewed_gaps():
    mod = _load_module()
    crops = [
        {"id": "ex:hl:abc:1:0", "slot": 1},
        {"id": "hl-gap:hl:abc:1:0", "slot": 2},
        {"id": "hl-gap:hl:abc:1:1", "slot": 3},
        {"id": "gap:ws:abc:1:0", "slot": 4},
        {"id": "hl-gap:hl:abc:1:2", "slot": 5, "retired": True},
        {"id": "hl-gap:hl:abc:1:3", "slot": 6, "withdrawn": True},
    ]
    crop_meta = {
        1: (0, 0),  # unreviewed ex: -> keep
        2: (0, 2),  # unreviewed hl-gap: -> replace (rev 2)
        3: (1, 4),  # human-reviewed hl-gap: -> keep
        4: (0, 1),  # unreviewed gap: -> replace (rev 1)
        5: (0, 0),  # retired -> keep (not withdrawn again)
        6: (0, 0),  # already withdrawn -> keep
    }

    kept_default, replaced_default = mod.partition_existing_crops(
        crops, crop_meta, replace_unreviewed_gaps=False
    )
    assert len(kept_default) == len(crops)
    assert replaced_default == []

    kept, replaced = mod.partition_existing_crops(
        crops, crop_meta, replace_unreviewed_gaps=True
    )
    assert [c["id"] for c in kept] == [
        "ex:hl:abc:1:0",
        "hl-gap:hl:abc:1:1",
        "hl-gap:hl:abc:1:2",
        "hl-gap:hl:abc:1:3",
    ]
    assert [(c["id"], rev) for c, rev in replaced] == [
        ("hl-gap:hl:abc:1:0", 2),
        ("gap:ws:abc:1:0", 1),
    ]


def test_merge_detector_and_typeset_boxes_prefers_detector_but_splits_merged_warichu_and_fills_gaps():
    mod = _load_module()
    Box = mod.Box
    # 1. Clean single char from detector (kept even when typeset box is slightly shifted)
    clean_det = Box(x=100, y=100, w=26, h=28)
    shifted_ts = Box(x=103, y=100, w=25, h=28)
    # 2. Merged 2-char warichū box from detector (replaced by 2 smaller typeset boxes inside it)
    merged_det = Box(x=200, y=100, w=50, h=28)
    ts_right = Box(x=226, y=101, w=22, h=26)
    ts_left = Box(x=202, y=101, w=22, h=26)
    # 3. Missed thin kana (ノ) only found by typeset (appended)
    missed_kana_ts = Box(x=300, y=100, w=18, h=20)

    out = mod.merge_detector_and_typeset_boxes(
        [clean_det, merged_det],
        [shifted_ts, ts_right, ts_left, missed_kana_ts],
    )
    assert out == [clean_det, ts_right, ts_left, missed_kana_ts]
