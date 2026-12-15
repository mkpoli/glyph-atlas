"""Unit tests for `scripts/align_ws_gapfill.py`."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import numpy as np

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "align_ws_gapfill.py"


def _load_module():
    spec = importlib.util.spec_from_file_location("align_ws_gapfill", SCRIPT_PATH)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_dp_align_labels_unlabelled_boxes_using_anchors_and_probs():
    mod = _load_module()
    cls_index = {f"U+{ord(ch):04X}": i for i, ch in enumerate("天地玄黃")}
    probs_tian = np.array([0.9, 0.03, 0.03, 0.04], dtype=np.float32)
    probs_xuan = np.array([0.02, 0.02, 0.92, 0.04], dtype=np.float32)
    probs_huang = np.array([0.0, 0.0, 0.0, 0.0], dtype=np.float32)  # low prob, not sandwiched

    col_boxes = [
        {"id": "gap:0", "label": "", "box": {"x": 100, "y": 10, "w": 60, "h": 60}},
        {"id": "ex:1", "label": "地", "box": {"x": 100, "y": 80, "w": 60, "h": 60}},
        {"id": "gap:2", "label": "", "box": {"x": 100, "y": 150, "w": 60, "h": 60}},
        {"id": "gap:3", "label": "", "box": {"x": 100, "y": 220, "w": 60, "h": 60}},
    ]
    col_probs = [probs_tian, None, probs_xuan, probs_huang]

    aligned = mod.dp_align(col_boxes, col_probs, "天地玄黃", cls_index, other_idx=-1)
    by_id = {c["id"]: ch for c, ch, _ in aligned}
    assert by_id == {"gap:0": "天", "gap:2": "玄"}


def test_dp_align_keeps_sandwiched_box_between_anchors():
    mod = _load_module()
    cls_index = {f"U+{ord(ch):04X}": i for i, ch in enumerate("甲乙丙")}
    weak = np.array([0.005, 0.005, 0.005], dtype=np.float32)
    col_boxes = [
        {"id": "ex:0", "label": "甲", "box": {"x": 100, "y": 10, "w": 60, "h": 60}},
        {"id": "gap:1", "label": "", "box": {"x": 100, "y": 80, "w": 60, "h": 60}},
        {"id": "ex:2", "label": "丙", "box": {"x": 100, "y": 150, "w": 60, "h": 60}},
    ]
    aligned = mod.dp_align(col_boxes, [None, weak, None], "甲乙丙", cls_index, other_idx=-1)
    assert [(c["id"], ch) for c, ch, _ in aligned] == [("gap:1", "乙")]


def test_assign_columns_groups_unlabelled_boxes_by_anchor_x():
    mod = _load_module()
    crops = [
        {"id": "ex:c0", "label": "天", "line_id": "p:c0", "box": {"x": 800, "y": 100, "w": 60, "h": 60}},
        {"id": "ex:c1", "label": "地", "line_id": "p:c1", "box": {"x": 600, "y": 100, "w": 60, "h": 60}},
        {"id": "gap:0", "label": "", "line_id": "p:gapfill", "box": {"x": 795, "y": 200, "w": 60, "h": 60}},
        {"id": "gap:1", "label": "", "line_id": "p:gapfill", "box": {"x": 605, "y": 200, "w": 60, "h": 60}},
    ]
    buckets = mod.assign_columns(crops, ["p:c0", "p:c1"], page_width=1000)
    assert {c["id"] for c in buckets["p:c0"]} == {"ex:c0", "gap:0"}
    assert {c["id"] for c in buckets["p:c1"]} == {"ex:c1", "gap:1"}


def test_merged_page_crop_ids_and_canonical_page_number():
    mod = _load_module()
    assert mod.canonical_page_number("ws:zh:scan:ec70dc355fe3a7088d8e15e6:95") == 95
    assert mod.canonical_page_number("ws:zh:scan:ec70dc355fe3a7088d8e15e6:cover") is None
    assert mod.merged_page_crop_ids(["ex:1", "gone"], ["ex:1", "gap:0", "ex:2"]) == ["ex:1", "gap:0", "ex:2"]


def test_repair_page_crops_finds_only_missing_live_ids():
    atlas3_dir = Path(__file__).resolve().parents[1] / "scripts" / "atlas3"
    if str(atlas3_dir) not in sys.path:
        sys.path.insert(0, str(atlas3_dir))
    spec = importlib.util.spec_from_file_location("repair_page_crops", atlas3_dir / "repair_page_crops.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    bundle = {
        "page": {"crops": ["gap:0"]},
        "crops": [
            {"slot": 0, "id": "ex:0"},
            {"slot": 1, "id": "ex:retired", "retired": True},
            {"slot": 2, "id": "gap:0"},
            {"slot": 3, "id": "ex:notlive"},
        ],
    }
    assert mod.missing_live_ids(bundle, {0, 1, 2}) == ["ex:0"]
