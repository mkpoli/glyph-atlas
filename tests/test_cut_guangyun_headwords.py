"""Tests for keep-every-cut classification and ID helpers in scripts/cut_guangyun_headwords.py."""
from __future__ import annotations

import importlib.util
from pathlib import Path

from glyph_atlas.schema import Box

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/cut_guangyun_headwords.py"


def _load():
    spec = importlib.util.spec_from_file_location("cut_guangyun_headwords", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_classify_cell_cut_keeps_doubtful_cuts_unlabelled():
    mod = _load()

    # Confirmed half-leaf + anchored column + reader agreed -> labelled
    assert mod.classify_cell_cut(True, error=0.9, fit=0.3, anchored=True, column_anchored=True, side_confirmed=True) == (True, None)
    # Confirmed half-leaf + anchored column + no reader verdict + good gap fit -> labelled
    assert mod.classify_cell_cut(None, error=0.2, fit=0.3, anchored=True, column_anchored=True, side_confirmed=True) == (True, None)
    # Boundary: error == fit without reader verdict -> unlabelled
    assert mod.classify_cell_cut(None, error=0.3, fit=0.3, anchored=False, column_anchored=True, side_confirmed=True) == (False, "high_gap_error")
    # Unanchored column when anchored=True -> unlabelled (not dropped)
    assert mod.classify_cell_cut(None, error=0.1, fit=0.3, anchored=True, column_anchored=False, side_confirmed=True) == (False, "unanchored_column")
    # Reader disagreed -> unlabelled (not dropped)
    assert mod.classify_cell_cut(False, error=0.1, fit=0.3, anchored=False, column_anchored=True, side_confirmed=True) == (False, "reader_disagreed")
    # High gap error without reader agreement -> unlabelled (not dropped)
    assert mod.classify_cell_cut(None, error=0.5, fit=0.3, anchored=False, column_anchored=True, side_confirmed=True) == (False, "high_gap_error")
    # Half-leaf unconfirmed -> unlabelled (not dropped)
    assert mod.classify_cell_cut(True, error=0.0, fit=0.3, anchored=False, column_anchored=True, side_confirmed=False) == (False, "half_leaf_unconfirmed")


def test_unlabelled_line_id_disambiguates_collisions():
    mod = _load()
    used: set[str] = set()
    b1 = Box(x=100, y=200, w=50, h=60)
    b2 = Box(x=100, y=200, w=50, h=60)
    b3 = Box(x=100, y=200, w=52, h=60)

    id1 = mod.unlabelled_line_id("ioc", "2", 10, b1, used)
    used.add(id1)
    id2 = mod.unlabelled_line_id("ioc", "2", 10, b2, used)
    used.add(id2)
    id3 = mod.unlabelled_line_id("ioc", "2", 10, b3, used)

    assert id1 == "gy-ioc:u2-10-0100-0200-050x060"
    assert id2 == "gy-ioc:u2-10-0100-0200-050x060-2"
    assert id3 == "gy-ioc:u2-10-0100-0200-052x060"


def test_neighbour_hold_cannot_reserve_a_later_entry_id():
    mod = _load()
    options = {"error": 0, "fit": 0.3, "anchored": True, "column_anchored": True, "side_confirmed": True}
    assert mod.classify_cell_cut(True, neighbour_conflict=True, **options) == (False, "neighbour_conflict")
    assert mod.classify_cell_cut(True, neighbour_conflict=False, **options) == (True, None)
