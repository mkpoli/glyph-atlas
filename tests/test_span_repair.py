"""Unit tests for geometry-first, topology-aware crop box span repair."""
from __future__ import annotations

import numpy as np

from glyph_atlas.review.span_repair import (
    CutRecord,
    InkMetrics,
    PageInk,
    RepairChild,
    RepairProposal,
    propose_page_repairs,
    resolve_proposals,
)


def _blank_page(h: int = 240, w: int = 160) -> np.ndarray:
    return np.full((h, w), 235, dtype=np.uint8)


def _draw_rect(img: np.ndarray, x0: int, y0: int, x1: int, y1: int, val: int = 30) -> None:
    img[y0:y1, x0:x1] = val


def _draw_glyph_block(img: np.ndarray, x0: int, y0: int, w: int = 24, h: int = 28) -> None:
    """Draw a hollow square glyph with interior cross (single connected component)."""
    _draw_rect(img, x0, y0, x0 + w, y0 + 3)
    _draw_rect(img, x0, y0 + h - 3, x0 + w, y0 + h)
    _draw_rect(img, x0, y0, x0 + 3, y0 + h)
    _draw_rect(img, x0 + w - 3, y0, x0 + w, y0 + h)
    _draw_rect(img, x0, y0 + h // 2 - 1, x0 + w, y0 + h // 2 + 2)


def test_refit_trims_neighbor_ink_without_clipping() -> None:
    img = _blank_page()
    # Target glyph at (40, 60, 64, 88); neighbor glyph directly below at (40, 98, 64, 126)
    _draw_glyph_block(img, 40, 60)
    _draw_glyph_block(img, 40, 98)

    # Target cut extends too far down and clips into neighbor's top stroke
    cuts = [
        CutRecord("c1", "gloss", (36, 56, 68, 104), text="音", ok=False, score=0.10),
        CutRecord("c2", "gloss", (37, 95, 67, 129), text="切", ok=True, score=0.95),
    ]

    def scorer(box, target):
        # High score only when box cleanly covers (40..64, 60..88) without reaching y>=98
        if target == "音" and box[1] <= 61 and box[3] >= 87 and box[3] <= 95:
            return 0.92, None
        return 0.10, None

    props = propose_page_repairs(img, cuts, scorer)
    assert len(props) == 1
    pr = props[0]
    assert pr.op == "refit"
    assert pr.parents == ("c1",)
    assert pr.children[0].metrics.split_72 == 0.0
    assert pr.children[0].box[3] <= 95


def test_merge_v_rejoins_split_character() -> None:
    img = _blank_page()
    # Two-part vertical glyph (like 音: top component + bottom component)
    _draw_rect(img, 42, 60, 66, 72)
    _draw_rect(img, 42, 76, 66, 90)
    # Normal-height reference cuts to establish page median H ~ 32
    _draw_glyph_block(img, 90, 58, 26, 32)
    _draw_glyph_block(img, 90, 104, 26, 32)

    cuts = [
        CutRecord("a", "gloss", (39, 57, 69, 75), text="音", ok=False, score=0.0),
        CutRecord("b", "gloss", (39, 74, 69, 93), text="音", ok=False, score=0.0),
        CutRecord("r1", "gloss", (87, 55, 119, 93), text="一", ok=True, score=0.95),
        CutRecord("r2", "gloss", (87, 101, 119, 139), text="二", ok=True, score=0.95),
    ]

    def scorer(box, target):
        if target == "音" and box[1] <= 60 and box[3] >= 90:
            return 0.90, None
        return 0.05, None

    props = propose_page_repairs(img, cuts, scorer)
    assert any(p.op == "merge_v" and p.parents == ("a", "b") for p in props)
    m = next(p for p in props if p.op == "merge_v")
    assert len(m.children) == 1
    assert m.children[0].box[1] <= 60 and m.children[0].box[3] >= 90


def test_merge_v_rejects_dropping_separate_top_stroke() -> None:
    """A merge whose refitted child drops a separate top character (like '一' above '文') must be rejected."""
    img = _blank_page()
    # Separate '一' bar well above '文' block, with a neighbor box overlapping '一'
    _draw_rect(img, 42, 46, 66, 51)
    _draw_glyph_block(img, 42, 68, 24, 26)
    _draw_glyph_block(img, 90, 40, 26, 34)
    _draw_glyph_block(img, 90, 86, 26, 34)

    cuts = [
        CutRecord("top_one", "gloss", (40, 42, 68, 56), text="一", ok=False, score=0.0),
        CutRecord("wen", "gloss", (40, 65, 68, 97), text="文", ok=False, score=0.0),
        CutRecord("r1", "gloss", (87, 37, 119, 77), text="甲", ok=True, score=0.95),
        CutRecord("r2", "gloss", (87, 83, 119, 123), text="乙", ok=True, score=0.95),
    ]

    # Even if an oracle scores 'wen' high, merge_v must not drop top_one's ink
    props = propose_page_repairs(img, cuts, lambda box, t: (0.95, None) if t == "文" and box[1] > 60 else (0.0, None))
    assert not any(p.op == "merge_v" for p in props)


def test_reboundary_v_conserves_all_ccs() -> None:
    img = _blank_page()
    # Two stacked glyphs; initial shared boundary cuts through the lower glyph
    _draw_glyph_block(img, 42, 40, 24, 28)
    _draw_glyph_block(img, 42, 78, 24, 28)

    cuts = [
        CutRecord("a", "gloss", (39, 37, 69, 86), text="工", ok=False, score=0.05),
        CutRecord("b", "gloss", (39, 86, 69, 109), text="兮", ok=False, score=0.05),
    ]

    def scorer(box, target):
        if target == "工" and box[1] <= 40 and 68 <= box[3] <= 76:
            return 0.90, None
        if target == "兮" and 70 <= box[1] <= 78 and box[3] >= 106:
            return 0.91, None
        return 0.05, None

    props = propose_page_repairs(img, cuts, scorer)
    assert len(props) == 1
    pr = props[0]
    assert pr.op == "reboundary_v"
    assert pr.parents == ("a", "b")
    assert len(pr.children) == 2
    assert pr.children[0].box[3] <= pr.children[1].box[1] + 1


def test_cc_conservation_rejects_dropped_middle_bar() -> None:
    """Dropping one horizontal stroke of '三' between two boxes fails CC-level conservation."""
    img = _blank_page()
    _draw_rect(img, 42, 50, 66, 54)
    _draw_rect(img, 42, 60, 66, 64)
    _draw_rect(img, 42, 70, 66, 74)
    pink = PageInk(img, {"gloss": (28.0, 28.0)})
    parent = (39, 47, 69, 77)
    # Child drops top bar (y=50..54)
    child_missing_top = (39, 57, 69, 77)
    assert not pink.conserves_unowned_ccs(parent, [child_missing_top], [])
    # Child keeping all three bars passes
    assert pink.conserves_unowned_ccs(parent, [parent], [])


def test_split_v_splits_overmerged_two_char_box() -> None:
    img = _blank_page()
    _draw_glyph_block(img, 42, 40, 24, 28)
    _draw_glyph_block(img, 42, 78, 24, 28)
    # Normal-height reference cuts to establish median H ~ 32
    _draw_glyph_block(img, 90, 40, 24, 28)
    _draw_glyph_block(img, 90, 78, 24, 28)

    cuts = [
        CutRecord("m", "gloss", (39, 37, 69, 109), text="切", ok=False, score=0.05, entry="e1", at=1),
        CutRecord("r1", "gloss", (87, 37, 117, 71), text="甲", ok=True, score=0.95),
        CutRecord("r2", "gloss", (87, 75, 117, 109), text="乙", ok=True, score=0.95),
    ]

    def scorer(box, target):
        if target == "切" and box[1] <= 40 and 68 <= box[3] <= 76:
            return 0.88, None
        if target == "二" and 70 <= box[1] <= 78 and box[3] >= 106:
            return 0.92, None
        return 0.05, None

    props = propose_page_repairs(img, cuts, scorer, ref_sequences={"e1": ["頭", "切", "二"]})
    assert any(p.op == "split_v" and p.parents == ("m",) for p in props)


def test_span_dp_resegments_three_char_run_between_anchors() -> None:
    img = _blank_page(h=300, w=160)
    # 5 stacked glyphs in one half-column: anchor_top, g1, g2, g3, anchor_bot
    ys = [20, 62, 104, 146, 188]
    for y in ys:
        _draw_glyph_block(img, 42, y, 24, 28)

    # Middle 3 glyphs were badly cut into 2 straddling boxes
    cuts = [
        CutRecord("a_top", "gloss", (39, 17, 69, 51), text="首", ok=True, score=0.95, entry="e1", at=1),
        CutRecord("bad1", "gloss", (39, 59, 69, 118), text="甲", ok=False, score=0.05, entry="e1", at=2),
        CutRecord("bad2", "gloss", (39, 118, 69, 177), text="丙", ok=False, score=0.05, entry="e1", at=4),
        CutRecord("a_bot", "gloss", (39, 185, 69, 219), text="尾", ok=True, score=0.95, entry="e1", at=5),
    ]
    expected_y = {"甲": 62, "乙": 104, "丙": 146}

    def scorer(box, target):
        if target in expected_y:
            ey = expected_y[target]
            if abs(box[1] - (ey - 3)) <= 4 and abs(box[3] - (ey + 31)) <= 4:
                return 0.90, None
        return 0.05, None

    props = propose_page_repairs(
        img, cuts, scorer, ref_sequences={"e1": ["頭", "首", "甲", "乙", "丙", "尾"]}
    )
    assert any(p.op == "span_dp" and p.parents == ("bad1", "bad2") and len(p.children) == 3 for p in props)


def test_resolve_proposals_enforces_disjoint_parents_and_non_overlap() -> None:
    m = InkMetrics(0.0, 0.0, 0.0, 0.2)
    p1 = RepairProposal(
        op="merge_v", role="gloss", parents=("a", "b"),
        parent_boxes=((0, 0, 20, 15), (0, 15, 20, 30)),
        parent_scores=(0.0, 0.0), parent_metrics=(m, m),
        children=(RepairChild((0, 0, 20, 30), "音", 0.9, m),),
        gain=0.9,
    )
    p2 = RepairProposal(
        op="refit", role="gloss", parents=("a",),
        parent_boxes=((0, 0, 20, 15),),
        parent_scores=(0.0,), parent_metrics=(m,),
        children=(RepairChild((0, 0, 20, 18), "立", 0.95, m),),
        gain=0.95,
    )
    p3 = RepairProposal(
        op="refit", role="gloss", parents=("c",),
        parent_boxes=((5, 5, 25, 25),),
        parent_scores=(0.0,), parent_metrics=(m,),
        children=(RepairChild((5, 5, 25, 25), "日", 0.85, m),),
        gain=0.85,
    )
    resolved = resolve_proposals([p2, p3, p1])
    # merge_v outranks refit; p2 shares parent 'a'; p3 overlaps p1's child box
    assert resolved == [p1]


def test_custom_role_and_min_gain_respected() -> None:
    img = _blank_page()
    _draw_glyph_block(img, 42, 40, 24, 28)
    _draw_glyph_block(img, 42, 78, 24, 28)
    _draw_glyph_block(img, 90, 40, 24, 28)
    _draw_glyph_block(img, 90, 78, 24, 28)

    cuts = [
        CutRecord("m", "glyph", (39, 37, 69, 109), text="切", ok=False, score=0.05, entry="e1", at=1),
        CutRecord("r1", "glyph", (87, 37, 117, 71), text="甲", ok=True, score=0.95),
        CutRecord("r2", "glyph", (87, 75, 117, 109), text="乙", ok=True, score=0.95),
    ]

    def scorer(box, target):
        if target == "切" and box[1] <= 40 and 68 <= box[3] <= 76:
            return 0.88, None
        if target == "二" and 70 <= box[1] <= 78 and box[3] >= 106:
            return 0.92, None
        return 0.05, None

    # Custom role 'glyph' does not raise KeyError, and min_gain=10 rejects gain=1.75
    props = propose_page_repairs(img, cuts, scorer, ref_sequences={"e1": ["頭", "切", "二"]}, min_gain=10.0)
    assert props == []
    props_ok = propose_page_repairs(img, cuts, scorer, ref_sequences={"e1": ["頭", "切", "二"]}, min_gain=0.35)
    assert any(p.op == "split_v" for p in props_ok)

