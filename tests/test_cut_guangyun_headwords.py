"""Tests for keep-every-cut classification in scripts/cut_guangyun_headwords.py."""
from __future__ import annotations

import importlib.util
from pathlib import Path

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
    # Unanchored column when anchored=True -> unlabelled (not dropped)
    assert mod.classify_cell_cut(None, error=0.1, fit=0.3, anchored=True, column_anchored=False, side_confirmed=True) == (False, "unanchored_column")
    # Reader disagreed -> unlabelled (not dropped)
    assert mod.classify_cell_cut(False, error=0.1, fit=0.3, anchored=False, column_anchored=True, side_confirmed=True) == (False, "reader_disagreed")
    # High gap error without reader agreement -> unlabelled (not dropped)
    assert mod.classify_cell_cut(None, error=0.5, fit=0.3, anchored=False, column_anchored=True, side_confirmed=True) == (False, "high_gap_error")
    # Half-leaf unconfirmed -> unlabelled (not dropped)
    assert mod.classify_cell_cut(True, error=0.0, fit=0.3, anchored=False, column_anchored=True, side_confirmed=False) == (False, "half_leaf_unconfirmed")
