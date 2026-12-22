import numpy as np
import pytest

from glyph_atlas import refine
from glyph_atlas.schema import Box


def test_edges_move_by_shares_of_the_box():
    assert refine.moved((100, 100, 40, 80), (0.25, -0.5, 0, 0.25)) == (110, 60, 30, 140)
    assert refine.moved((100, 100, 40, 80), (0, 0, 5, 0))[2] == 40 + refine.REACH * 40, "one round reaches no further"
    assert refine.moved((100, 100, 40, 80), (0.75, 0, -0.75, 0)) == (100, 100, 40, 80), "a box is never emptied"


def test_the_box_lands_on_the_centre_of_its_window():
    pytest.importorskip("cv2")
    grey = np.full((300, 300), 200, dtype=np.uint8)
    grey[100:180, 120:160] = 0
    seen = refine.window(grey, (120, 100, 40, 80), 200)
    assert seen.shape == (refine.SIZE, refine.SIZE)
    edge = round(refine.SIZE * refine.MARGIN / (1 + 2 * refine.MARGIN))
    assert seen[edge + 4:-edge - 4, edge + 4:-edge - 4].max() < 30, "the box fills the centre whatever its shape"
    assert seen[:edge - 4].min() > 170 and seen[:, :edge - 4].min() > 170
    outside = refine.window(grey, (-30, -30, 40, 40), 200)
    assert outside[:10, :10].min() == 200, "beyond the page is paper"


def test_boxes_are_moved_round_by_round_and_kept_on_the_page():
    pytest.importorskip("cv2")

    class Session:
        """Asks every box to grow downward by a quarter, and expects a higher IoU each time it is asked."""

        calls = 0

        def run(self, _, feed):
            count = len(feed["pixels"])
            self.calls += 1
            return [np.tile(np.array([[0, 0, 0, .25]], dtype=np.float32), (count, 1)),
                    np.full(count, .5 + .1 * self.calls, dtype=np.float32)]

    refiner = refine.Refiner("unused.onnx", session=Session(), rounds=2)
    grey = np.full((200, 200), 255, dtype=np.uint8)
    (box, after, before), (low, _, _) = refiner.refine(grey, [Box(x=10, y=10, w=40, h=64), Box(x=10, y=150, w=40, h=40)])
    assert (box.x, box.y, box.w, box.h) == (10, 10, 40, 100)
    assert before == pytest.approx(.6) and after == pytest.approx(.8)
    assert low.y + low.h == 200
    assert refiner.refine(grey, []) == []


def test_horizontal_radical_veto_protects_split_radical_but_allows_rule_trim():
    pytest.importorskip("cv2")
    # Synthetic wide left-right character (like ⿰𢢐力): two dark vertical radicals inside (20, 20, 80, 80).
    grey = np.full((120, 120), 230, dtype=np.uint8)
    grey[26:94, 24:56] = 20  # left radical
    grey[26:94, 68:94] = 20  # right radical (tall, wide, dark)
    orig = Box(x=20, y=20, w=80, h=80)
    dropped_right = Box(x=20, y=20, w=50, h=80)
    guarded, vetoed = refine.horizontal_radical_veto(grey, orig, dropped_right, paper=230)
    assert vetoed == ("right",)
    assert guarded == orig

    # A thin vertical column rule on the right edge (3 px wide) must NOT be vetoed.
    grey_rule = np.full((120, 120), 230, dtype=np.uint8)
    grey_rule[26:94, 24:64] = 20  # character body
    grey_rule[10:110, 95:98] = 20  # thin 3 px column rule
    trimmed_rule = Box(x=20, y=20, w=60, h=80)
    guarded_rule, vetoed_rule = refine.horizontal_radical_veto(grey_rule, orig, trimmed_rule, paper=230)
    assert vetoed_rule == ()
    assert guarded_rule == trimmed_rule


def test_refine_inplace_gates_gain_overlap_and_radical_veto():
    pytest.importorskip("cv2")

    class ShrinkSession:
        calls = 0

        def run(self, _, feed):
            self.calls += 1
            n = len(feed["pixels"])
            # Box 0: small gain (+0.02) -> rejected by min_gain
            # Box 1: huge teleport (right shift +0.75 twice) -> rejected by min_overlap
            # Box 2: drops right radical with big gain -> right edge vetoed
            deltas = np.array([[0, 0, 0.1, 0], [0.75, 0, 0.75, 0], [0, 0, -0.35, 0]], dtype=np.float32)[:n]
            q = np.array([0.70, 0.50, 0.60], dtype=np.float32)[:n] if self.calls == 1 else np.array([0.72, 0.90, 0.85], dtype=np.float32)[:n]
            return [deltas, q]

    grey = np.full((300, 300), 230, dtype=np.uint8)
    # Put a wide left-right character inside box 2 (20, 160, 80, 80)
    grey[166:234, 24:54] = 20
    grey[166:234, 66:94] = 20
    boxes = [Box(x=20, y=20, w=60, h=60), Box(x=20, y=90, w=40, h=40), Box(x=20, y=160, w=80, h=80)]
    refiner = refine.Refiner("unused.onnx", session=ShrinkSession(), rounds=1)
    props = refiner.refine_inplace(grey, boxes, min_gain=0.04, min_overlap=0.35, guard_radicals=True)
    assert not props[0].changed and props[0].box == boxes[0]
    assert not props[1].changed and props[1].box == boxes[1]
    assert props[2].vetoed_sides == ("right",)
    assert props[2].box == boxes[2]
