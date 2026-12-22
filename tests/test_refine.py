import numpy as np
import pytest

from glyph_atlas import refine
from glyph_atlas.schema import Box


def test_edges_move_by_shares_of_the_box():
    assert refine.moved((100, 100, 40, 80), (0.25, -0.5, 0, 0.25)) == (110, 60, 30, 140)
    assert refine.moved((100, 100, 40, 80), (0, 0, 5, 0))[2] == 40 + refine.REACH * 40, "one round reaches no further"
    assert refine.moved((100, 100, 40, 80), (0.75, 0, -0.75, 0)) == (100, 100, 40, 80), "a box is never emptied"


def test_the_box_lands_on_the_centre_of_its_window_grey_and_rgb():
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

    rgb = np.full((300, 300, 3), (240, 230, 210), dtype=np.uint8)
    rgb[100:180, 120:160] = (20, 20, 20)
    seen_rgb = refine.window(rgb, (120, 100, 40, 80), (240, 230, 210))
    assert seen_rgb.shape == (refine.SIZE, refine.SIZE, 3)
    batch = refine.pixels(np.stack([seen_rgb]))
    assert batch.shape == (1, 3, refine.SIZE, refine.SIZE)


def test_boxes_are_moved_round_by_round_and_kept_on_the_page():
    pytest.importorskip("cv2")

    class Session:
        """Asks every box to grow downward by a quarter, and expects a higher IoU each time it is asked."""

        calls = 0

        def run(self, _, feed):
            count = len(feed["pixels"])
            assert feed["pixels"].shape[1:] == (3, refine.SIZE, refine.SIZE)
            self.calls += 1
            return [np.tile(np.array([[0, 0, 0, .25]], dtype=np.float32), (count, 1)),
                    np.full(count, .5 + .1 * self.calls, dtype=np.float32)]

    refiner = refine.Refiner("unused.onnx", session=Session(), rounds=2)
    rgb = np.full((200, 200, 3), 255, dtype=np.uint8)
    (box, after, before), (low, _, _) = refiner.refine(rgb, [Box(x=10, y=10, w=40, h=64), Box(x=10, y=150, w=40, h=40)])
    assert (box.x, box.y, box.w, box.h) == (10, 10, 40, 100)
    assert before == pytest.approx(.6) and after == pytest.approx(.8)
    assert low.y + low.h == 200
    assert refiner.refine(rgb, []) == []


def test_horizontal_radical_veto_protects_split_radical_but_allows_rule_trim():
    pytest.importorskip("cv2")
    rgb = np.full((120, 120, 3), 230, dtype=np.uint8)
    rgb[26:94, 24:56] = 20  # left radical
    rgb[26:94, 68:94] = 20  # right radical (tall, wide, dark)
    orig = Box(x=20, y=20, w=80, h=80)
    dropped_right = Box(x=20, y=20, w=50, h=80)
    guarded, vetoed = refine.horizontal_radical_veto(rgb, orig, dropped_right, paper=230)
    assert vetoed == ("right",)
    assert guarded == orig

    grey_rule = np.full((120, 120), 230, dtype=np.uint8)
    grey_rule[26:94, 24:64] = 20
    grey_rule[10:110, 95:98] = 20  # thin 3 px column rule
    trimmed_rule = Box(x=20, y=20, w=60, h=80)
    guarded_rule, vetoed_rule = refine.horizontal_radical_veto(grey_rule, orig, trimmed_rule, paper=230)
    assert vetoed_rule == ()
    assert guarded_rule == trimmed_rule


def test_refine_inplace_two_lane_triage_and_page_recut_decision():
    pytest.importorskip("cv2")

    class TriageSession:
        calls = 0

        def run(self, _, feed):
            self.calls += 1
            n = len(feed["pixels"])
            # Box 0: small gain (+0.02) -> keep
            # Box 1: out-of-range starting IoU (0.20) -> flag_recut (untouched)
            # Box 2: roughly correct (0.65 -> 0.88) small polish (+0.15 right) -> polish_inplace
            # Box 3: drops right radical with big gain -> vetoed -> keep
            deltas = np.array([
                [0, 0, 0.10, 0],
                [0.40, 0, 0.40, 0],
                [0, 0, 0.15, 0],
                [0, 0, -0.35, 0],
            ], dtype=np.float32)[:n]
            q = (
                np.array([0.80, 0.20, 0.65, 0.60], dtype=np.float32)[:n]
                if self.calls == 1
                else np.array([0.82, 0.70, 0.88, 0.85], dtype=np.float32)[:n]
            )
            return [deltas, q]

    rgb = np.full((320, 320, 3), 230, dtype=np.uint8)
    rgb[206:274, 24:54] = 20
    rgb[206:274, 66:94] = 20
    boxes = [
        Box(x=20, y=20, w=60, h=60),
        Box(x=20, y=90, w=40, h=40),
        Box(x=20, y=140, w=50, h=50),
        Box(x=20, y=200, w=80, h=80),
    ]
    refiner = refine.Refiner("unused.onnx", session=TriageSession(), rounds=1)
    props = refiner.refine_inplace(rgb, boxes, min_gain=0.04, guard_radicals=True)
    assert props[0].triage == "keep" and not props[0].changed
    assert props[1].triage == "flag_recut" and not props[1].changed and props[1].box == boxes[1]
    assert props[2].triage == "polish_inplace" and props[2].changed and props[2].box.w > boxes[2].w
    assert props[3].triage == "keep" and props[3].vetoed_sides == ("right",) and props[3].box == boxes[3]
    assert not refine.should_recut_page(props, min_flagged=3)
    assert refine.should_recut_page(props, min_flagged=1)
