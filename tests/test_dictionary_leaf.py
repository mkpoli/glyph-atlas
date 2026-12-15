"""Character candidates at the seams of a dictionary leaf, without a checkpoint."""

from __future__ import annotations

from itertools import pairwise

import pytest
from PIL import Image

np = pytest.importorskip("numpy")

from glyph_atlas.detect import Detector
from glyph_atlas.dictionary_leaf import candidates, origins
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
