"""Tests for scripts/cut_dainam_headwords.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "cut_dainam_headwords.py"
_SPEC = importlib.util.spec_from_file_location("cut_dainam_headwords_mod", _SCRIPT)
assert _SPEC is not None and _SPEC.loader is not None
_MOD = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _MOD
_SPEC.loader.exec_module(_MOD)


def test_align_page_selects_strictly_increasing_high_sim_pairs() -> None:
    sim = np.array(
        [
            [0.80, 0.10, 0.05, 0.05],
            [0.10, 0.15, 0.75, 0.10],
            [0.05, 0.10, 0.20, 0.85],
        ],
        dtype=np.float32,
    )
    pairs = _MOD.align_page(sim, floor=0.30)
    assert [(i, j) for i, j, _ in pairs] == [(0, 0), (1, 2), (2, 3)]


def test_is_cjk_filters_latin_and_punctuation() -> None:
    assert _MOD.is_cjk("盎")
    assert _MOD.is_cjk("𣘁")
    assert not _MOD.is_cjk("A")
    assert not _MOD.is_cjk("□")


def test_align_page_handles_empty_nan_and_below_floor() -> None:
    assert _MOD.align_page(np.zeros((0, 3), dtype=np.float32)) == []
    sim = np.array([[np.nan, 0.10], [0.20, np.nan]], dtype=np.float32)
    assert _MOD.align_page(sim, floor=0.30) == []
