"""Regression checks for the shipped Korean 丈 Sans cut and its IVD mappings."""
from pathlib import Path
from math import hypot

import pytest
from fontTools.pens.pointInsidePen import PointInsidePen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont


@pytest.fixture(scope="module")
def hook_font():
    path = Path(__file__).resolve().parents[1] / "apps/review/static/fonts/ivd-sans/regional-00.woff2"
    with TTFont(path) as font:
        yield font


def variants(font):
    return {
        selector: glyph
        for table in font["cmap"].tables if table.format == 14
        for selector, pairs in table.uvsDict.items()
        for base, glyph in pairs if base == 0x4E08
    }


def inside(font, name, point):
    glyphs = font.getGlyphSet()
    pen = PointInsidePen(glyphs, point)
    glyphs[name].draw(pen)
    return pen.getResult()


def test_both_selectors_share_a_distinct_sans_cut(hook_font):
    names = variants(hook_font)
    assert names[0xE0101] == names[0xE0103]
    assert names[0xE0103] != hook_font.getBestCmap()[0x4E08]


def test_cut_preserves_plain_advance_alignment_and_ink_bounds(hook_font):
    plain = hook_font.getBestCmap()[0x4E08]
    revised = variants(hook_font)[0xE0103]
    bounds = []
    for name in (plain, revised):
        glyph = hook_font["glyf"][name]
        assert hook_font["hmtx"][name] == (1000, glyph.xMin)
        bounds.append((glyph.xMin, glyph.yMin, glyph.xMax, glyph.yMax))
    assert bounds[0] == bounds[1] == (64, -80, 953, 825)


def test_return_has_ink_and_the_head_keeps_clear_of_the_bar(hook_font):
    plain = hook_font.getBestCmap()[0x4E08]
    revised = variants(hook_font)[0xE0103]
    assert not inside(hook_font, plain, (175, 390))
    assert inside(hook_font, revised, (175, 390))
    # The old Serif splice intruded into this clearance with a pointed flare.
    for x in range(150, 401, 5):
        for y in range(535, 566, 5):
            assert not inside(hook_font, revised, (x, y))
    assert hook_font["glyf"][revised].numberOfContours == 1


def test_inner_diagonal_matches_plain_from_cap_to_crossing(hook_font):
    def inner_edge(name):
        pen = RecordingPen()
        hook_font.getGlyphSet()[name].draw(pen)
        start = None
        for operation, points in pen.value:
            if operation == "qCurveTo" and points[-1] == (457, 187):
                return start, points
            if points:
                start = points[-1]
        raise AssertionError("Missing inner edge at the stroke crossing")

    plain = hook_font.getBestCmap()[0x4E08]
    revised = variants(hook_font)[0xE0103]
    # A shifted cap or an upright replacement curve creates an elbow even
    # when the joining tangent and the glyph's overall bounds are unchanged.
    assert inner_edge(revised) == inner_edge(plain)


def test_serif_is_absent_from_regional_donor_notice(hook_font):
    notice = hook_font["name"].getDebugName(0)
    assert "Noto Sans CJK" in notice
    assert "Noto Serif" not in notice


@pytest.mark.parametrize("bounds", [(198, 503, 208, 513), (218, 438, 228, 448)],
                         ids=["covering-apex", "lower-notch"])
def test_hook_junctions_are_sharp_vertices(hook_font, bounds):
    name = variants(hook_font)[0xE0103]
    coordinates, _, flags = hook_font["glyf"][name].getCoordinates(hook_font["glyf"])
    left, bottom, right, top = bounds
    vertices = [i for i, (x, y) in enumerate(coordinates)
                if flags[i] & 1 and left <= x <= right and bottom <= y <= top]
    assert len(vertices) == 1, "Each hook junction must have a single explicit vertex"
    i = vertices[0]
    incoming = tuple(coordinates[i][axis] - coordinates[i - 1][axis] for axis in (0, 1))
    outgoing = tuple(coordinates[i + 1][axis] - coordinates[i][axis] for axis in (0, 1))
    # Adjacent controls define the actual endpoint tangents. A rounded fillet
    # has aligned tangents; a crisp junction changes direction by over 45°.
    cosine = sum(a * b for a, b in zip(incoming, outgoing)) / (
        hypot(*incoming) * hypot(*outgoing)
    )
    assert cosine < 0.7


def test_return_covers_the_entry_and_stays_inset_from_the_bar(hook_font):
    name = variants(hook_font)[0xE0103]
    # Coverage beside the cap removes the upright stub; the inset tip leaves
    # open space beneath the bar's left end even with the longer entry stroke.
    assert inside(hook_font, name, (200, 480))
    for x in range(65, 121, 5):
        for y in range(315, 531, 5):
            assert not inside(hook_font, name, (x, y))
