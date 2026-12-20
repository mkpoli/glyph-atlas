"""Regression checks for the shipped Korean 丈 Sans cut and its IVD mappings."""
from pathlib import Path

import pytest
from fontTools.pens.pointInsidePen import PointInsidePen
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
    assert not inside(hook_font, plain, (195, 370))
    assert inside(hook_font, revised, (195, 370))
    # The old Serif splice intruded into this clearance with a pointed flare.
    for x in range(150, 401, 5):
        for y in range(535, 566, 5):
            assert not inside(hook_font, revised, (x, y))
    assert hook_font["glyf"][revised].numberOfContours == 1


def test_serif_is_absent_from_regional_donor_notice(hook_font):
    notice = hook_font["name"].getDebugName(0)
    assert "Noto Sans CJK" in notice
    assert "Noto Serif" not in notice
