"""Character candidates at the seams of a dictionary leaf, without a checkpoint."""

from __future__ import annotations

from itertools import pairwise

import pytest
from PIL import Image

np = pytest.importorskip("numpy")

from glyph_atlas.detect import Detector
from glyph_atlas.dictionary_leaf import (
    Candidate,
    GlossGap,
    RowGap,
    candidates,
    gloss_gaps,
    origins,
    row_gaps,
    split_candidates,
)
from glyph_atlas.schema import Box


class Tiles:
    def __init__(self, *outputs):
        self.outputs = iter(outputs)

    def run(self, names, feeds):
        return [np.array(next(self.outputs), dtype=np.float32).reshape(1, -1, 5)]


def detector(*rows, ink=0):
    return Detector("stub.onnx", session=Tiles(*rows), ink=ink, tile=100, overlap=30)


def leaf(model, width=150, height=100):
    return candidates(
        model,
        Image.new("RGB", (width, height), "white"),
        Box(x=0, y=0, w=width, h=height),
        width=width,
        pad=0,
    )


@pytest.mark.parametrize("length", [1, 1024, 1025, 1270, 1920, 1921, 4040])
def test_tiles_reach_leaf_edges(length):
    offsets = origins(length, 1024, 128)
    assert offsets[0] == 0
    assert offsets[-1] == max(0, length - 1024)
    assert all(0 < right - left <= 896 for left, right in pairwise(offsets))


@pytest.mark.parametrize("vertical", [False, True])
def test_partial_with_higher_score_is_retained_separately(vertical):
    partial = [76, 30, 97, 66, 0.99]
    whole = [26, 30, 65, 66, 0.45]
    if vertical:
        partial, whole = [[b, a, d, c, s] for a, b, c, d, s in (partial, whole)]
    result = leaf(detector([partial], [whole]), *((100, 150) if vertical else (150, 100)))
    assert [p.kind for p in result] == ["gloss", "seam"]
    assert result[0].box == (Box(x=30, y=76, w=36, h=39) if vertical else Box(x=76, y=30, w=39, h=36))
    assert result[1].score > result[0].score


def test_unmatched_seam_and_outer_edge():
    result = leaf(detector([], [[4, 0, 40, 22, 0.8], [78, 63, 100, 100, 0.9]]))
    assert [p.kind for p in result] == ["gloss", "seam"]
    assert result[0].box == Box(x=128, y=63, w=22, h=37)
    assert result[1].origin == (50, 0)


def test_one_candidate_per_view_survives_a_corner():
    result = leaf(
        detector(
            [[88, 82, 99, 98, 0.8]], [[38, 82, 70, 97, 0.7]], [[89, 32, 98, 70, 0.9]], [[38, 32, 70, 70, 0.6]]
        ),
        150,
        150,
    )
    assert [p.kind for p in result] == ["gloss", "seam", "seam", "seam"]
    assert result[0].box == Box(x=88, y=82, w=32, h=38)


def test_duplicate_and_nested_detections_are_reviewable():
    result = leaf(
        detector(
            [
                [12, 10, 50, 50, 0.95],
                [12, 10, 49, 49, 0.9],
                [16, 15, 26, 25, 0.8],
                [60, 12, 77, 29, 0.75],
                [60, 30, 77, 47, 0.6],
            ]
        ),
        100,
    )
    assert [p.kind for p in result] == ["headword", "gloss", "gloss", "overlap", "nested"]


def test_preserve_pale_candidate():
    im = Image.new("RGB", (100, 100), "white")
    im.paste("black", (12, 12, 28, 28))
    model = detector([[10, 10, 30, 30, 0.9], [52, 52, 72, 72, 0.8]], ink=0.4)
    result = candidates(model, im, Box(x=0, y=0, w=100, h=100), width=100, pad=0)
    assert [p.kind for p in result] == ["gloss", "weak"]


def test_padded_leaf_mapped_to_scan_and_outside_padding_ignored():
    model = detector([[10, 10, 90, 90, 0.7], [52, 72, 68, 80, 0.8]])
    result = candidates(model, Image.new("RGB", (300, 200)), Box(x=100, y=60, w=160, h=60), width=100, pad=20)
    assert [p.box for p in result] == [Box(x=100, y=60, w=160, h=80)]


def test_empty_leaf():
    assert leaf(detector([], [])) == []


def test_both_tiles_agree_near_opposite_edges():
    result = leaf(detector([[75, 40, 95, 60, 0.7]], [[5, 40, 25, 60, 0.9]]), 170)
    assert [p.kind for p in result] == ["gloss", "overlap"]
    assert result[0].box == result[1].box == Box(x=75, y=40, w=20, h=20)


def test_repeated_same_edge_cannot_confirm_itself():
    result = leaf(detector([[75, 40, 95, 60, 0.7], [75, 40, 95, 60, 0.9]], []), 170)
    assert [p.kind for p in result] == ["seam", "seam"]


def test_fractional_box_includes_thin_edge_stroke():
    im = Image.new("RGB", (100, 100), "white")
    im.paste("black", (29, 8, 31, 32))
    im.paste("black", (60, 20, 74, 36))
    model = detector([[10.9, 10, 30.1, 30, 0.9], [50, 10, 80, 40, 0.8]], ink=0.4)
    out = candidates(model, im, Box(x=0, y=0, w=100, h=100), width=100, pad=0)
    assert out[0].box == Box(x=10, y=10, w=21, h=20)
    assert all(p.kind == "gloss" for p in out)


def test_internal_frame_edge_is_not_the_page_edge():
    model = detector([[20, 95, 50, 100, 0.8]])
    out = candidates(model, Image.new("RGB", (100, 150)), Box(x=0, y=0, w=100, h=100), width=100, pad=0)
    assert out[0].kind == "seam"


def test_near_equal_gloss_pair_survives_compound():
    result = leaf(detector([[10, 10, 50, 30, 0.91], [10, 10, 30, 30, 0.90], [30, 10, 50, 30, 0.89]]), 100)
    assert [p.kind for p in result] == ["gloss", "gloss", "nested"]


def test_split_view_recovers_a_character_between_two_partial_leaf_views():
    page = Image.new("L", (200, 100), 255)
    model = detector(
        [[0, 30, 16, 65, 0.99]],
        [[82, 30, 100, 65, 0.97]],
        [[32, 30, 66, 65, 0.8], [32, 30, 66, 65, 0.7], [0, 4, 20, 28, 0.95]],
    )
    halves = [candidates(model, page, Box(x=x, y=0, w=100, h=100), width=100, pad=0) for x in (100, 0)]
    assert [leaf[0].kind for leaf in halves] == ["seam", "seam"]
    assert all(leaf[0].box.w < 34 for leaf in halves)

    view = split_candidates(model, page, width=100)
    assert view.area == Box(x=50, y=0, w=100, h=100)
    assert view.split == 100
    assert [c.kind for c in view.candidates] == ["gloss", "overlap", "seam"]
    assert view.crossings == (0, 1)
    assert view.candidates[0].box == Box(x=82, y=30, w=34, h=35)


@pytest.mark.parametrize(("split", "left"), [(None, 50), (65, 15), (1, 0), (200, 101)])
def test_split_view_stays_inside_an_odd_scan(split, left):
    page = Image.new("L", (201, 100), 255)
    view = split_candidates(detector([]), page, width=100, split=split)
    assert view.area == Box(x=left, y=0, w=100, h=100)
    assert view.split == (100 if split is None else split)
    assert not view.candidates and not view.crossings


def test_split_view_uses_scan_pixels_and_ignores_contact_only():
    page = Image.new("L", (400, 200), 255)
    model = detector([[30, 5, 50, 25, 0.9], [50, 32, 70, 52, 0.9], [38, 60, 62, 84, 0.9]])
    view = split_candidates(model, page, split=160, width=100)
    assert len(view.candidates) == 3
    assert [view.candidates[i].box for i in view.crossings] == [Box(x=136, y=120, w=48, h=48)]


@pytest.mark.parametrize(("width", "split"), [(1, None), (200, 0), (200, 200), (200, -1)])
def test_split_view_requires_two_nonempty_sides(width, split):
    with pytest.raises(ValueError, match="split"):
        split_candidates(detector(), Image.new("L", (width, 100)), width=100, split=split)


def test_split_view_keeps_rounded_tile_fragments_separate_from_whole_glyphs():
    model = detector(
        [[84, 30, 100, 66, 0.99]],
        [[34, 30, 66, 66, 0.7]],
        [[0, 30, 16, 66, 0.98]],
    )
    view = split_candidates(model, Image.new("L", (402, 100)), width=200)
    assert view.area == Box(x=101, y=0, w=201, h=100)
    assert [c.origin for c in view.candidates] == [(50, 0), (0, 0), (100, 0)]
    # At this scale the left tile ends at 201.5. Its source box spans the split by one pixel.
    assert view.crossings == (0, 1)
    whole, partial, other = view.candidates
    assert whole.kind == "gloss" and partial.kind == other.kind == "seam"
    assert partial.box.x + partial.box.w == view.split + 1


def test_strip_boundary_fragments_do_not_set_character_scale():
    model = detector([[2, 6, 13, 16, 0.9], [39, 30, 66, 57, 0.9], [84, 70, 96, 82, 0.9]])
    view = split_candidates(model, Image.new("L", (200, 100)), width=100)
    assert [c.kind for c in view.candidates] == ["gloss", "seam", "seam"]
    assert view.crossings == (0,)


def test_strip_at_scan_edge_preserves_real_page_margin():
    model = detector([[1, 6, 13, 16, 0.9], [84, 70, 96, 82, 0.9]])
    view = split_candidates(model, Image.new("L", (200, 100)), width=100, split=5)
    assert [c.kind for c in view.candidates] == ["gloss", "seam"]
    assert view.crossings == (0,)


@pytest.mark.parametrize("margin", [-1, float("nan"), float("inf")])
def test_invalid_frame_margin(margin):
    with pytest.raises(ValueError, match="frame margin"):
        candidates(
            detector(),
            Image.new("L", (200, 100)),
            Box(x=50, y=0, w=100, h=100),
            width=100,
            frame_margin=margin,
        )


def sight(x, y, kind="gloss", w=18, h=20):
    return Candidate(Box(x=x, y=y, w=w, h=h), 0.8, (0, 0), kind)


def ruled_page():
    page = Image.new("RGB", (130, 160), "white")
    column = Box(x=30, y=10, w=40, h=140)
    # Two lanes with the second row missing its right-hand glyph.
    observed = [sight(31, 20), sight(51, 20), sight(31, 40), sight(51, 60)]
    page.paste("black", (57, 45, 63, 56))
    return page, column, observed


def test_gloss_gap_in_scan_coordinates_preserves_alternatives():
    page, col, seen = ruled_page()
    seen.extend([sight(51, 40, "seam"), sight(51, 40, "nested"), sight(67, 40, "overlap")])
    original = [c.box.model_copy() for c in seen]
    assert gloss_gaps(page, seen, columns=[col]) == [GlossGap(Box(x=51, y=40, w=19, h=20), 2, (4, 5))]
    assert [c.box for c in seen] == original


def test_gloss_gap_respects_column_rules_and_existing_text():
    page, col, seen = ruled_page()
    for other in [sight(51, 40), sight(31, 40, w=38), sight(31, 42, "headword", w=37, h=35)]:
        assert gloss_gaps(page, [*seen, other], columns=[col]) == []
    page.paste("white", (0, 0, 130, 160))
    page.paste("black", (68, 10, 70, 150))
    assert gloss_gaps(page, seen, columns=[col]) == []


def test_gloss_gap_ignores_trailing_blank_until_another_row_in_the_same_entry():
    page, col, seen = ruled_page()
    page.paste("black", (38, 65, 43, 75))
    seen.append(sight(51, 123))
    head = sight(31, 82, "headword", w=37, h=36)
    assert [g.opposite for g in gloss_gaps(page, [*seen, head], columns=[col])] == [2]
    assert [g.opposite for g in gloss_gaps(page, seen, columns=[col])] == [2, 3]


def test_gloss_gap_requires_a_complete_in_column_cell():
    page, col, seen = ruled_page()
    assert gloss_gaps(page, [], columns=[col]) == []
    assert gloss_gaps(page, seen[:2], columns=[col]) == []
    assert gloss_gaps(page, seen, columns=[col.model_copy(update={"y": 41, "h": 100})]) == []
    with pytest.raises(ValueError, match="overlap"):
        gloss_gaps(page, seen, columns=[col, col])
    with pytest.raises(ValueError, match="inside"):
        gloss_gaps(page, seen, columns=[col.model_copy(update={"x": -1})])
    with pytest.raises(ValueError, match="positive"):
        gloss_gaps(page, [sight(31, 20, w=0)], columns=[col])


@pytest.mark.parametrize("top", [40, 52])
def test_duplicate_anchor_yields_one_proposal_for_shared_ink(top):
    page, col, seen = ruled_page()
    seen = seen[:3] + [sight(31, top)]
    assert [g.opposite for g in gloss_gaps(page, seen, columns=[col])] == [2]


def test_gloss_gap_rounding_stays_inside_a_narrow_column():
    page, col, _ = ruled_page()
    col.w = 18
    page.paste("black", (42, 46, 45, 54))
    seen = [sight(x, y, w=8) for x, y in [(30, 20), (39, 20), (30, 40)]]
    (gap,) = gloss_gaps(page, seen, columns=[col])
    assert gap.box.x + gap.box.w == col.x + col.w


def missing_rows():
    page = Image.new("L", (130, 160), 240)
    col = Box(x=30, y=10, w=40, h=140)
    seen = [sight(31, 20), sight(51, 20), sight(31, 80), sight(51, 80)]
    for x in (36, 56):
        for y in (45, 65):
            page.paste(32, (x, y, x + 5, y + 9))
    return page, col, seen


def test_both_lanes_missing():
    page, col, seen = missing_rows()
    assert gloss_gaps(page, seen, columns=[col]) == []
    assert row_gaps(page, seen, columns=[col]) == [RowGap(Box(x=30, y=40, w=40, h=40), 0, 2, ())]


def test_row_gaps_track_the_furthest_edge_and_report_secondary_or_cross_column_boxes():
    page, col, seen = missing_rows()
    seen.extend([sight(30, 22, h=9), sight(55, 45, "weak"), sight(65, 44, "headword", w=38)])
    original = [c.box.model_copy() for c in seen]
    assert row_gaps(page, seen, columns=[col]) == [RowGap(Box(x=30, y=40, w=40, h=40), 0, 2, (5, 6))]
    assert [c.box for c in seen] == original


def test_row_gaps_split_at_headwords_and_preserve_scan_coordinates():
    page, col, seen = missing_rows()
    seen.append(sight(30, 54, "headword", w=40, h=12))
    assert row_gaps(page, seen, columns=[col]) == [
        RowGap(Box(x=30, y=40, w=40, h=14), 0, 4, ()),
        RowGap(Box(x=30, y=66, w=40, h=14), 4, 2, ()),
    ]


def test_row_gaps_require_local_scale_and_interior_ink():
    page, col, seen = missing_rows()
    assert not row_gaps(page, seen[:2] + [sight(80, 90)], columns=[col])
    assert not row_gaps(page, seen + [sight(31, 51, h=20)], columns=[col])
    page.paste(240, (30, 40, 70, 80))
    page.paste(10, (67, 40, 70, 80))
    assert not row_gaps(page, seen, columns=[col])
    assert not row_gaps(page, [], columns=[col])
    with pytest.raises(ValueError, match="overlap"):
        row_gaps(page, seen, columns=[col, col])


@pytest.mark.parametrize("top", [45, 166, 286])
def test_extra_white_space_does_not_hide_a_row(top):
    page = Image.new("L", (130, 330), 240)
    col = Box(x=30, y=10, w=40, h=310)
    seen = [sight(31, 20), sight(51, 20), sight(31, 300)]
    for x in (36, 56):
        page.paste(32, (x, top, x + 5, top + 9))
    assert row_gaps(page, seen, columns=[col]) == [RowGap(Box(x=30, y=40, w=40, h=260), 0, 2, ())]


def test_overlapping_boxes_leave_less_than_a_character_height_between_rows():
    page = Image.new("L", (130, 160), 240)
    col = Box(x=30, y=10, w=40, h=140)
    # At a pitch of 16px, hiding both boxes at y=68 leaves only 12px exposed.
    seen = [sight(x, y) for y in (20, 36, 52, 84, 100) for x in (31, 51)]
    page.paste(32, (36, 74, 63, 82))
    assert row_gaps(page, seen, columns=[col]) == [RowGap(Box(x=30, y=72, w=40, h=12), 4, 6, ())]
    assert not row_gaps(page, seen + [sight(31, 68)], columns=[col])
