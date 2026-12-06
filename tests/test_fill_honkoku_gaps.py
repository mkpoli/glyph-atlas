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


def test_parse_seq_index_and_gap_unit_id():
    mod = _load_module()
    assert mod.parse_seq_index("hl:abc:51", {"canvas_index": 51}) == 51
    assert mod.parse_seq_index("ws:zh:scan:abc:68", {}) == 68
    assert mod.parse_seq_index("codh-tensho:TE00039:p0016", {}) == 16
    assert mod.parse_seq_index("misc:foo:bar", {}) == 0
    assert mod.gap_unit_id("hl:abc:51", 0) == "hl-gap:hl:abc:51:0"
    assert mod.gap_unit_id("ws:zh:scan:abc:68", 3) == "gap:ws:zh:scan:abc:68:3"
