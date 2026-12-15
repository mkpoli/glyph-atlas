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


def test_document_from_bundle_prefers_canonical_book_title():
    mod = _load_module()
    doc = mod.document_from_bundle(
        "ws:zh:scan:ec70dc355fe3a7088d8e15e6:95",
        {"document": "ws:zh:scan:ec70dc355fe3a7088d8e15e6", "title": "Sibu Congkan0099-司馬光-資治通鑑-80-01"},
        [],
        book_title="資治通鑑　第1冊（四部叢刊本）",
    )
    assert doc.title == "資治通鑑　第1冊（四部叢刊本）"


def test_select_gap_pieces_rejects_stamps_map_blocks_slivers_and_isolated_blobs():
    mod = _load_module()
    # Warm yellowed paper background (225, 215, 195)
    img = Image.new("RGB", (800, 800), (225, 215, 195))
    dr = ImageDraw.Draw(img)

    # 15 existing characters forming 3 vertical columns in y=200..650
    existing = []
    for col_x in (120, 200, 280):
        for row_y in (200, 280, 360, 440, 520):
            dr.rectangle([col_x + 4, row_y + 4, col_x + 36, row_y + 36], fill=(35, 35, 35))
            existing.append(CutterBox(float(col_x), float(row_y), 40.0, 40.0))

    # 1. Genuine missing black-ink character in column x=200 at y=600 -> KEEP
    dr.rectangle([206, 606, 234, 634], fill=(35, 35, 35))
    good_black = SimpleNamespace(box=CutterBox(200.0, 600.0, 40.0, 40.0), kind="box", detections=(1,))

    # 2. Genuine red-ink (朱筆) character strokes in column x=280 at y=600 -> KEEP
    dr.line([(288, 606), (312, 606)], fill=(175, 45, 40), width=4)
    dr.line([(300, 606), (300, 634)], fill=(175, 45, 40), width=4)
    dr.line([(286, 634), (314, 634)], fill=(175, 45, 40), width=4)
    good_red = SimpleNamespace(box=CutterBox(280.0, 600.0, 40.0, 40.0), kind="box", detections=(2,))

    # 3. Purple modern library stamp in top margin -> DROP (non-ink chroma)
    dr.rectangle([420, 40, 460, 80], outline=(115, 85, 145), width=5)
    dr.line([(425, 60), (455, 60)], fill=(115, 85, 145), width=5)
    bad_purple_stamp = SimpleNamespace(box=CutterBox(418.0, 38.0, 44.0, 44.0), kind="ink", detections=())

    # 4. Solid red-brown city-map block -> DROP (solid colored fill)
    dr.rectangle([500, 300, 544, 334], fill=(125, 78, 62))
    bad_map_block = SimpleNamespace(box=CutterBox(500.0, 300.0, 44.0, 34.0), kind="part", detections=(3,))

    # 5. Tall vertical contour/border sliver (20x120, ar=6.0) -> DROP
    dr.rectangle([600, 250, 616, 370], fill=(35, 35, 35))
    bad_sliver = SimpleNamespace(box=CutterBox(598.0, 250.0, 20.0, 120.0), kind="box", detections=(4,))

    # 6. Isolated oversized illustration pine-tree blob (110x110 > 3x med_area) -> DROP
    dr.ellipse([640, 450, 740, 550], fill=(40, 40, 40))
    bad_illus_blob = SimpleNamespace(box=CutterBox(635.0, 445.0, 110.0, 110.0), kind="box", detections=(5,))

    # 7. Isolated top-margin wormhole above existing text band (y=40..80) -> DROP
    dr.ellipse([540, 45, 575, 75], fill=(80, 65, 45))
    bad_wormhole = SimpleNamespace(box=CutterBox(535.0, 40.0, 44.0, 44.0), kind="box", detections=(6,))

    # 8. Isolated unconfirmed CC fallback (kind="ink", detections=()) -> DROP
    dr.rectangle([660, 260, 690, 290], fill=(40, 40, 40))
    bad_cc_ink = SimpleNamespace(box=CutterBox(655.0, 255.0, 40.0, 40.0), kind="ink", detections=())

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
        pieces=[
            good_black,
            good_red,
            bad_purple_stamp,
            bad_map_block,
            bad_sliver,
            bad_illus_blob,
            bad_wormhole,
            bad_cc_ink,
        ],
        existing_boxes=existing,
        page_layout=lay,
        gray=gray_arr,
        rgb=rgb_arr,
        width=800,
        height=800,
    )
    kept_coords = {(b.x, b.y) for b in kept}
    assert kept_coords == {(200, 600), (280, 600)}
