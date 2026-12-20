"""Tests for cut_dainam_headwords.py alignment and keep-every-cut retention."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import numpy as np
import pytest

from glyph_atlas.schema import Box


@pytest.fixture(scope="module")
def dainam():
    spec = importlib.util.spec_from_file_location(
        "cut_dainam_headwords",
        Path(__file__).parents[1] / "scripts" / "cut_dainam_headwords.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_build_page_entries_keeps_unmatched_margin_candidates(dainam):
    cands = [
        Box(x=10, y=100, w=40, h=40),
        Box(x=10, y=200, w=40, h=40),  # e.g. 㕸 Lặp with NaN/low font similarity
        Box(x=10, y=300, w=40, h=40),
    ]
    heads = [
        {"head": "拉", "quoc_ngu": "Lạp"},
        {"head": "㕸", "quoc_ngu": "Lặp"},
        {"head": "立", "quoc_ngu": "Lập"},
    ]
    h_chars = ["拉", "㕸", "立"]
    sim = np.array([
        [0.82, 0.10, 0.12],
        [np.nan, np.nan, np.nan],
        [0.05, 0.15, 0.79],
    ], dtype=np.float32)

    pairs = dainam.align_page(sim, floor=0.30)
    assert [(hi, cj) for hi, cj, _ in pairs] == [(0, 0), (2, 2)]

    entries = dainam.build_page_entries(cands, heads, h_chars, pairs)
    assert len(entries) == 3
    assert entries[0]["ch"] == "拉"
    assert entries[0]["quoc_ngu"] == "Lạp"
    # Middle candidate is retained unlabelled rather than discarded.
    assert entries[1]["ch"] is None
    assert entries[1]["box"] == cands[1]
    assert entries[1]["similarity"] is None
    assert entries[2]["ch"] == "立"


def test_docstring_makes_no_blanket_proofread_claim(dainam):
    assert "proofread Wikisource" not in (dainam.__doc__ or "")
