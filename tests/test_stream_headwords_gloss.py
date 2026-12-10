"""Unit tests for double-line interlinear gloss (`雙行小字`) detection in `cut_stream_headwords.py`."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "cut_stream_headwords.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("cut_stream_headwords", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_is_double_column_gloss_flags_2x2_and_flat_1x2_only():
    mod = _load_module()

    # 2x2 double-line gloss cluster (4 small characters separated by vertical & horizontal whitespace).
    im_2x2 = Image.new("L", (90, 90), 235)
    dr = ImageDraw.Draw(im_2x2)
    for x1, y1 in ((8, 8), (52, 8), (8, 52), (52, 52)):
        dr.rectangle([x1, y1, x1 + 28, y1 + 28], fill=30)
    assert mod.is_double_column_gloss(np.asarray(im_2x2, dtype=np.float32), 90, 90) is True

    # Flat 1x2 double-line gloss pair (h/w < 0.75 with clean vertical gap).
    im_1x2 = Image.new("L", (92, 56), 235)
    dr = ImageDraw.Draw(im_1x2)
    dr.rectangle([8, 8, 36, 48], fill=30)
    dr.rectangle([54, 8, 84, 48], fill=30)
    assert mod.is_double_column_gloss(np.asarray(im_1x2, dtype=np.float32), 92, 56) is True

    # Normal single headword (connected horizontal & vertical strokes across centre).
    im_head = Image.new("L", (90, 90), 235)
    dr = ImageDraw.Draw(im_head)
    dr.rectangle([15, 40, 75, 50], fill=30)
    dr.rectangle([40, 15, 50, 75], fill=30)
    assert mod.is_double_column_gloss(np.asarray(im_head, dtype=np.float32), 90, 90) is False


def test_apply_gloss_penalty_penalizes_flagged_columns_only():
    mod = _load_module()
    alike = np.array([[0.8, 0.5, 0.7], [0.4, 0.6, 0.2]], dtype=np.float32)
    out = mod.apply_gloss_penalty(alike, [False, True, False], penalty=0.25)
    assert np.allclose(out[:, 0], [0.8, 0.4])
    assert np.allclose(out[:, 1], [0.25, 0.35])
    assert np.allclose(out[:, 2], [0.7, 0.2])


def test_match_sparse_chains_across_kangxi_zhengzitong_entry_gap():
    mod = _load_module()
    # 2 candidates matching stream indices 5 and 50 (gap=45, common when aligning Zhengzitong to kKangXi).
    rng = np.random.default_rng(7)
    mat = rng.normal(size=(80, 128)).astype(np.float32)
    mat /= np.linalg.norm(mat, axis=1, keepdims=True)
    valid = np.ones(80, dtype=bool)
    crops = np.stack([mat[5], mat[50]])
    chain = mod.match_sparse(crops, mat, valid, 0, 80, sim_min=0.52)
    assert [(j, s) for j, s, _ in chain] == [(0, 5), (1, 50)]
