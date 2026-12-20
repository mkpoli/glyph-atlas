"""Regression checks for the shipped Korean 丈 Sans cut and its IVD mappings."""
from pathlib import Path
from math import hypot

from fontTools.misc.bezierTools import solveQuadratic
from fontTools.pens.basePen import BasePen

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
    assert not inside(hook_font, plain, (200, 390))
    assert inside(hook_font, revised, (200, 390))
    # The old Serif splice intruded into this clearance with a pointed flare.
    for x in range(150, 401, 5):
        for y in range(535, 566, 5):
            assert not inside(hook_font, revised, (x, y))
    assert hook_font["glyf"][revised].numberOfContours == 1


class QuadraticSegments(BasePen):
    """Expose each TrueType segment, including implied on-curve points."""
    def __init__(self, glyphs):
        super().__init__(glyphs)
        self.segments = []

    def _moveTo(self, point):
        self.start = point

    def _lineTo(self, end):
        start = self._getCurrentPoint()
        middle = tuple((a + b) / 2 for a, b in zip(start, end))
        self.segments.append((start, middle, end))

    def _qCurveToOne(self, control, end):
        self.segments.append((self._getCurrentPoint(), control, end))

    def _closePath(self):
        self._lineTo(self.start)


def stroke_edges_at_y(segments, y):
    edges = []
    for start, control, end in segments:
        roots = solveQuadratic(start[1] - 2 * control[1] + end[1],
                               2 * (control[1] - start[1]), start[1] - y)
        for t in roots:
            if 0 <= t < 1:
                x = (1-t)**2 * start[0] + 2*t*(1-t)*control[0] + t*t*end[0]
                if 240 < x < 480:
                    edges.append(x)
    return sorted(edges)


def test_lower_diagonal_preserves_both_edges_through_the_crossing(hook_font):
    edges = []
    for name in (hook_font.getBestCmap()[0x4E08], variants(hook_font)[0xE0103]):
        pen = QuadraticSegments(hook_font.getGlyphSet())
        recording = RecordingPen()
        hook_font.getGlyphSet()[name].draw(recording)
        previous = None
        for operation, points in recording.value:
            if operation == "qCurveTo" and (previous == (404, 132) or points[-1] == (457, 187)):
                pen.moveTo(previous)
                pen.qCurveTo(*points)
            if points:
                previous = points[-1]
        edges.append([stroke_edges_at_y(pen.segments, y) for y in range(190, 366, 5)])
    for plain, revised in zip(*edges):
        assert len(plain) == len(revised) == 2
        # Independent cubic-to-quadratic subdivisions may round differently.
        assert revised == pytest.approx(plain, abs=1.0)


def test_shortened_inner_branch_joins_the_lower_sweep_smoothly(hook_font):
    name = variants(hook_font)[0xE0103]
    coordinates, _, flags = hook_font["glyf"][name].getCoordinates(hook_font["glyf"])
    indices = [i for i, (x, y) in enumerate(coordinates)
               if flags[i] & 1 and 325 <= x <= 333 and 366 <= y <= 374]
    assert len(indices) == 1
    i = indices[0]
    incoming = tuple(coordinates[i][a] - coordinates[i-1][a] for a in (0, 1))
    outgoing = tuple(coordinates[i+1][a] - coordinates[i][a] for a in (0, 1))
    cosine = sum(a*b for a, b in zip(incoming, outgoing)) / (hypot(*incoming)*hypot(*outgoing))
    assert cosine > 0.999, "The lower inner join must remain tangent-continuous after rounding"


def test_bar_stem_crossing_and_feet_are_unchanged(hook_font):
    recordings = []
    for name in (hook_font.getBestCmap()[0x4E08], variants(hook_font)[0xE0103]):
        pen = RecordingPen()
        hook_font.getGlyphSet()[name].draw(pen)
        recordings.append(pen.value)
    plain, revised = recordings
    # The edited entry lies between the two crossing endpoints.
    def outside_entry(recording):
        begin = next(i for i, (_, points) in enumerate(recording) if points[-1:] == ((404, 132),))
        end = next(i for i, (_, points) in enumerate(recording) if points[-1:] == ((457, 187),))
        return recording[:begin+1], recording[end+1:]
    assert outside_entry(revised) == outside_entry(plain)


def test_serif_is_absent_from_regional_donor_notice(hook_font):
    notice = hook_font["name"].getDebugName(0)
    assert "Noto Sans CJK" in notice
    assert "Noto Serif" not in notice


@pytest.mark.parametrize("bounds", [(289, 431, 299, 441), (243, 369, 253, 379)],
                         ids=["branch-shoulder", "lower-notch"])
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


def test_lowered_covering_head_and_inset_terminal(hook_font):
    name = variants(hook_font)[0xE0103]
    coordinates, _, flags = hook_font["glyf"][name].getCoordinates(hook_font["glyf"])
    head = [(x, y) for (x, y), flag in zip(coordinates, flags)
            if flag & 1 and 120 <= x <= 350 and 270 <= y <= 565]
    assert max(y for _, y in head) == 490  # 82 units below the bar at y=572.
    for x in range(120, 401, 5):
        for y in range(495, 566, 5):
            assert not inside(hook_font, name, (x, y))
    assert inside(hook_font, name, (245, 470))
    assert inside(hook_font, name, (170, 330))
    assert not inside(hook_font, name, (240, 350))  # Open notch under the branch.
    for x in range(65, 96, 5):
        for y in range(260, 491, 5):
            assert not inside(hook_font, name, (x + 0.25, y + 0.25))
    terminal = [(x, y) for (x, y), flag in zip(coordinates, flags)
                if flag & 1 and 95 <= x <= 150 and 260 <= y <= 320]
    assert len(terminal) == 2
    assert 65 <= hypot(*(a-b for a, b in zip(*terminal))) <= 72
