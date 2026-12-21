"""Regression checks for shipped Korean Sans cuts and their IVD mappings."""
import json
from collections import Counter
from functools import cache
from io import BytesIO
from itertools import pairwise
from math import hypot
from pathlib import Path

import pytest
from fontTools.misc.bezierTools import solveQuadratic
from fontTools.pens.basePen import BasePen
from fontTools.pens.pointInsidePen import PointInsidePen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.ttLib import TTFont


@pytest.fixture(scope="module")
def hook_font():
    path = Path(__file__).resolve().parents[1] / "apps/review/static/fonts/ivd-sans/regional-00.woff2"
    with TTFont(path) as font:
        yield font


HOOK_EXPECTED = {
    0x4E08: (0xE0101, 0xE0103), 0x6587: (0xE0101, 0xE0103),
    0x6286: (0xE0100,), 0x6590: (0xE0103,),
    0x7D0B: (0xE0101, 0xE0103), 0x868A: (0xE0101, 0xE0103),
    0x6589: (0xE0101,), 0x658E: (0xE0101,),
    0x6E08: (0xE0101,), 0x5264: (0xE0101,),
    0x53C9: (0xE0100, 0xE0103),
    0x4EA4: (0xE0101, 0xE0104), 0x6821: (0xE0101, 0xE0103),
    0x7D5E: (0xE0101, 0xE0103), 0x8F03: (0xE0101, 0xE0103),
    0x54AC: (0xE0100, 0xE0102), 0x72E1: (0xE0100, 0xE0102),
    0x99C1: (0xE0100, 0xE0102), 0x9BAB: (0xE0100, 0xE0104),
    0x7236: (0xE0101, 0xE0103), 0x65A7: (0xE0100, 0xE0103),
    0x723A: (0xE0100, 0xE0102), 0x91DC: (0xE0100, 0xE0103),
    0x5065: (0xE0101, 0xE0104), 0x5EAD: (0xE0101, 0xE0104),
    0x5EF6: (0xE0101,), 0x5EF7: (0xE0101, 0xE0104),
    0x5EFA: (0xE0101, 0xE0104), 0x5EFB: (0xE0100, 0xE0103),
    0x633A: (0xE0100, 0xE0103), 0x7B75: (0xE0100, 0xE0103, 0xE0104),
    0x8171: (0xE0100, 0xE0102), 0x8247: (0xE0101, 0xE0103),
    0x9375: (0xE0100, 0xE0103),
    0x6268: (0xE0101, 0xE0105), 0x9771: (0xE0100, 0xE0106),
    0x7526: (0xE0100, 0xE0102),
}

JP_HOOK_BASES = {0x6589, 0x658E, 0x6E08, 0x5264, 0x53C9, 0x5065, 0x5EF6, 0x9771}
TC_HOOK_BASES = {0x6268}

# Explicit on-curve landmarks computed from the cut recipes, including the
# rounded cubic split points for the notch and tangent join.
HOOK_LANDMARKS = {
    0x4E08: ((241, 490), (308, 465), (100, 315), (146, 265), (294, 436), (248, 374), (329, 370)),
    0x6587: ((205, 597), (291, 597), (100, 455), (151, 403), (281, 627), (233, 509), (332, 480)),
    0x6286: ((454, 580), (538, 580), (385, 447), (436, 407), (528, 610), (478, 485), (557, 469)),
    0x6590: ((254, 244), (326, 244), (195, 178), (230, 135), (316, 274), (274, 194), (372, 191)),
    0x7D0B: ((469, 576), (555, 576), (429, 445), (485, 417), (545, 606), (501, 467), (576, 470)),
    0x868A: ((498, 589), (575, 589), (437, 455), (490, 420), (565, 619), (520, 483), (593, 473)),
    0x6589: ((262, 681), (336, 681), (170, 598), (205, 560), (326, 711), (284, 634), (383, 637)),
    0x658E: ((254, 700), (329, 700), (164, 620), (199, 582), (319, 730), (273, 654), (372, 656)),
    0x6E08: ((444, 669), (514, 669), (368, 590), (400, 554), (504, 699), (462, 622), (550, 625)),
    0x5264: ((150, 680), (218, 680), (78, 602), (110, 566), (208, 710), (166, 633), (250, 638)),
    0x53C9: ((255, 634), (322, 609), (96, 434), (146, 382), (298, 580), (248, 483), (373, 407)),
    0x4EA4: ((359, 412), (426, 387), (200, 255), (246, 204), (402, 358), (348, 284), (427, 298)),
    0x6821: ((565, 394), (626, 371), (427, 257), (470, 210), (602, 342), (551, 272), (617, 295)),
    0x7D5E: ((566, 401), (627, 378), (433, 268), (476, 221), (603, 349), (551, 277), (617, 296)),
    0x8F03: ((615, 407), (675, 385), (470, 269), (512, 222), (651, 356), (595, 282), (661, 299)),
    0x54AC: ((531, 398), (592, 375), (395, 260), (438, 213), (568, 346), (517, 274), (586, 294)),
    0x72E1: ((543, 399), (604, 376), (408, 262), (451, 215), (580, 347), (527, 273), (594, 293)),
    0x99C1: ((610, 430), (670, 408), (496, 298), (534, 253), (646, 379), (588, 299), (658, 310)),
    0x9BAB: ((610, 398), (670, 376), (466, 260), (508, 213), (646, 347), (591, 273), (654, 296)),
    0x7236: ((333, 524), (400, 499), (160, 320), (210, 266), (376, 470), (325, 373), (413, 374)),
    0x65A7: ((338, 705), (398, 677), (188, 594), (228, 548), (386, 664), (349, 625), (439, 637)),
    0x723A: ((353, 710), (413, 684), (204, 616), (242, 574), (401, 672), (360, 638), (438, 657)),
    0x91DC: ((355, 692), (415, 664), (205, 580), (245, 534), (403, 651), (364, 610), (447, 626)),
    0x5065: ((286, 336), (338, 316), (224, 200), (268, 175), (318, 298), (286, 201), (341, 229)),
    0x5EAD: ((266, 266), (318, 246), (186, 150), (229, 125), (300, 226), (260, 156), (321, 169)),
    0x5EF6: ((120, 343), (176, 320), (35, 196), (82, 169), (158, 298), (121, 217), (186, 232)),
    0x5EF7: ((106, 343), (162, 320), (32, 196), (79, 169), (144, 298), (110, 212), (170, 235)),
    0x5EFA: ((114, 343), (170, 320), (35, 198), (82, 171), (152, 298), (116, 216), (174, 244)),
    0x5EFB: ((112, 345), (168, 322), (32, 198), (79, 171), (150, 300), (113, 215), (174, 238)),
    0x633A: ((354, 332), (406, 312), (282, 194), (327, 169), (386, 294), (353, 203), (410, 224)),
    0x7B75: ((126, 246), (180, 224), (40, 134), (84, 109), (162, 204), (125, 148), (192, 161)),
    0x8171: ((375, 331), (424, 312), (323, 202), (366, 178), (406, 296), (381, 204), (426, 240)),
    0x8247: ((436, 343), (485, 324), (376, 210), (419, 186), (467, 308), (437, 212), (486, 243)),
    0x9375: ((411, 345), (460, 326), (356, 210), (399, 186), (442, 310), (415, 212), (462, 248)),
    0x6268: ((445, 602), (504, 578), (362, 462), (408, 434), (486, 556), (446, 480), (512, 498)),
    0x9771: ((530, 608), (586, 585), (460, 482), (502, 456), (568, 563), (524, 483), (590, 494)),
    0x7526: ((128, 258), (190, 234), (40, 142), (92, 110), (170, 216), (137, 153), (185, 190)),
}


WEN_BASES = {0x6587: 2, 0x6286: 3, 0x6590: 4, 0x7D0B: 5, 0x868A: 4,
             0x6589: 4, 0x658E: 8, 0x6E08: 7, 0x5264: 6}


@cache
def hook_face(base):
    root = Path(__file__).resolve().parents[1]
    block = f"{base >> 10:02x}"
    mapping = json.loads((root / f"apps/review/static/fonts/ivd-sans/map-{block}.json").read_text())
    entry = mapping[f"{base:X}:{HOOK_EXPECTED[base][0] - 0xE0100}"]
    assert entry[0] == "h" and entry[2] == "Noto Sans cut"
    return TTFont(BytesIO((root / f"apps/review/static/fonts/ivd-sans/{entry[1]}.woff2").read_bytes()))


def variants(font, base=0x4E08):
    return {
        selector: glyph
        for table in font["cmap"].tables if table.format == 14
        for selector, pairs in table.uvsDict.items()
        for code, glyph in pairs if code == base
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


@pytest.mark.parametrize("base,selectors", HOOK_EXPECTED.items(), ids=[f"U+{base:04X}" for base in HOOK_EXPECTED])
def test_all_registered_hook_cuts_are_shipped_and_indexed(base, selectors):
    face = hook_face(base)
    names = variants(face, base)
    assert set(selectors).issubset(names)
    plain = face.getBestCmap()[base]
    assert len({names[selector] for selector in selectors}) == 1
    cut_name = names[selectors[0]]
    assert cut_name != plain
    for selector in selectors:
        assert names[selector] == cut_name

    block = f"{base >> 10:02x}"
    mapping = json.loads((Path(__file__).resolve().parents[1] / f"apps/review/static/fonts/ivd-sans/map-{block}.json").read_text())
    for selector in selectors:
        entry = mapping[f"{base:X}:{selector - 0xE0100}"]
        assert entry[0] == "h" and entry[2] == "Noto Sans cut"

    rows = (Path(__file__).resolve().parents[1] / "data/vocab/ivd-regional-fonts.tsv").read_text().splitlines()
    keyed = {row[0]: row for line in rows if line and not line.startswith("#")
             for row in [line.split("\t")]}
    for selector in selectors:
        row = keyed[f"{base:04X} {selector:05X}"]
        assert row[2:4] == ["noto-cut", "noto-sans"]
        if base in JP_HOOK_BASES:
            assert "JP" in row[4].split("/")
            assert row[5] == f"{base:04X} {selector:05X}"
        elif base in TC_HOOK_BASES:
            assert "TC" in row[4].split("/")
            assert row[5] == f"{base:04X} {selector:05X}"
        else:
            assert "KR" in row[4].split("/")
            assert row[5] == f"U+{base:04X}(KR)"
    notice = face["name"].getDebugName(0)
    assert "Noto Sans CJK" in notice and "Noto Serif" not in notice



@pytest.mark.parametrize("base", HOOK_EXPECTED, ids=lambda base: f"U+{base:04X}")
def test_hook_cut_preserves_advance_bounds_and_unedited_contours(base):
    face = hook_face(base)
    plain = face.getBestCmap()[base]
    revised = variants(face, base)[HOOK_EXPECTED[base][0]]
    plain_glyph, cut_glyph = (face["glyf"][name] for name in (plain, revised))
    plain_bounds = (plain_glyph.xMin, plain_glyph.yMin, plain_glyph.xMax, plain_glyph.yMax)
    cut_bounds = (cut_glyph.xMin, cut_glyph.yMin, cut_glyph.xMax, cut_glyph.yMax)
    assert face["hmtx"][revised] == (1000, cut_glyph.xMin)
    assert face["hmtx"][plain] == (1000, plain_glyph.xMin)
    assert cut_bounds == plain_bounds
    assert cut_glyph.numberOfContours == plain_glyph.numberOfContours


@pytest.mark.parametrize("base", HOOK_EXPECTED, ids=lambda base: f"U+{base:04X}")
def test_hook_vertices_and_join_landmarks_match_independent_recipes(base):
    left, right, tip, heel, shoulder, notch, join = HOOK_LANDMARKS[base]
    face = hook_face(base)
    name = variants(face, base)[HOOK_EXPECTED[base][0]]
    coordinates, _, flags = face["glyf"][name].getCoordinates(face["glyf"])
    on_curve = {tuple(point) for point, flag in zip(coordinates, flags) if flag & 1}
    landmarks = (tip, heel) if base in WEN_BASES else (left, right, tip, heel)
    assert all(point in on_curve for point in landmarks)
    if base not in WEN_BASES:
        assert shoulder in on_curve
    assert notch in on_curve

    def sharp(point):
        index = next(i for i, (xy, flag) in enumerate(zip(coordinates, flags))
                     if flag & 1 and tuple(xy) == point)
        before = coordinates[index - 1]
        after = coordinates[(index + 1) % len(coordinates)]
        a = tuple(coordinates[index][axis] - before[axis] for axis in (0, 1))
        b = tuple(after[axis] - coordinates[index][axis] for axis in (0, 1))
        return sum(x * y for x, y in zip(a, b)) / (hypot(*a) * hypot(*b))

    if base not in WEN_BASES:
        assert sharp(shoulder) < 0.7
    assert sharp(notch) < 0.7
    assert join in on_curve
    i = next(i for i, (point, flag) in enumerate(zip(coordinates, flags))
             if flag & 1 and tuple(point) == join)
    incoming = tuple(coordinates[i][axis] - coordinates[i - 1][axis] for axis in (0, 1))
    outgoing = tuple(coordinates[i + 1][axis] - coordinates[i][axis] for axis in (0, 1))
    cosine = sum(a * b for a, b in zip(incoming, outgoing)) / (hypot(*incoming) * hypot(*outgoing))
    assert cosine > 0.995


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


# Original Noto entry endpoints: inner crossing/head, outer head/crossing.
SOURCE_ENTRIES = {
    0x4E08: ((457, 187), (274, 526), (203, 508), (404, 132)),
    0x6587: ((498, 246), (281, 597), (199, 597), (438, 190)),
    0x6286: ((656, 244), (528, 580), (454, 580), (606, 181)),
    0x6590: ((502, 108), (316, 244), (231, 244), (425, 74)),
    0x7D0B: ((676, 250), (545, 576), (471, 576), (628, 183)),
    0x868A: ((691, 236), (565, 589), (496, 589), (646, 170)),
    0x4EA4: ((502, 207), (359, 428), (288, 406), (444, 157)),
    0x6821: ((671, 210), (565, 410), (500, 392), (625, 152)),
    0x7D5E: ((673, 206), (566, 417), (502, 399), (626, 150)),
    0x8F03: ((712, 207), (615, 423), (550, 407), (667, 148)),
    0x7236: ((502, 254), (333, 543), (259, 521), (445, 197)),
    0x54AC: ((646, 206), (531, 414), (463, 394), (595, 153)),
    0x72E1: ((651, 204), (543, 415), (476, 397), (603, 149)),
    0x99C1: ((719, 197), (610, 446), (544, 430), (672, 138)),
    0x9BAB: ((702, 208), (610, 414), (546, 398), (658, 148)),
    0x65A7: ((498, 601), (350, 714), (288, 684), (431, 565)),
    0x723A: ((498, 623), (365, 718), (304, 692), (426, 593)),
    0x6589: ((512, 567), (326, 681), (238, 681), (431, 533)),
    0x658E: ((494, 588), (319, 700), (230, 700), (411, 556)),
    0x6E08: ((639, 561), (506, 669), (424, 669), (571, 524)),
    0x5264: ((331, 575), (210, 680), (130, 680), (266, 538)),
    0x53C9: ((503, 239), (263, 653), (191, 632), (442, 187)),
    0x91DC: ((499, 589), (367, 701), (305, 670), (437, 551)),
    0x5065: ((359, 184), (312, 337), (254, 319), (326, 110)),
    0x5EAD: ((347, 128), (283, 267), (227, 247), (309, 73)),
    0x5EF6: ((217, 183), (140, 345), (80, 322), (182, 118)),
    0x5EF7: ((206, 178), (126, 345), (67, 322), (171, 114)),
    0x5EFA: ((203, 194), (136, 344), (76, 322), (171, 125)),
    0x5EFB: ((203, 191), (132, 346), (72, 323), (169, 123)),
    0x633A: ((431, 176), (380, 333), (322, 314), (396, 107)),
    0x7B75: ((223, 124), (146, 247), (88, 223), (181, 74)),
    0x8171: ((443, 196), (402, 332), (351, 315), (416, 121)),
    0x8247: ((502, 191), (465, 344), (412, 329), (474, 109)),
    0x9375: ((475, 204), (441, 346), (389, 330), (445, 127)),
    0x6268: ((546, 445), (461, 602), (397, 581), (529, 351)),
    0x9771: ((625, 429), (546, 610), (484, 594), (608, 328)),
    0x7526: ((211, 153), (152, 256), (98, 232), (178, 95)),
}


def outline_segments(face, name):
    pen = RecordingPen()
    face.getGlyphSet()[name].draw(pen)
    previous = start = None
    for operation, points in pen.value:
        if operation == "moveTo":
            previous = start = points[0]
        elif operation == "closePath":
            if previous != start:
                yield "lineTo", previous, (start,)
        else:
            yield operation, previous, points
            previous = points[-1]


@pytest.mark.parametrize("base", HOOK_EXPECTED, ids=lambda base: f"U+{base:04X}")
def test_surrounding_strokes_and_lower_sweeps_are_unchanged(base):
    face = hook_face(base)
    plain = face.getBestCmap()[base]
    revised = variants(face, base)[HOOK_EXPECTED[base][0]]
    inner_low, inner_head, outer_head, outer_low = SOURCE_ENTRIES[base]
    edited_curves = {frozenset((inner_low, inner_head)), frozenset((outer_head, outer_low))}
    expected = Counter()
    for operation, start, points in outline_segments(face, plain):
        endpoints = frozenset((start, points[-1]))
        if operation == "qCurveTo" and endpoints in edited_curves:
            continue
        if operation == "lineTo" and endpoints & {inner_head, outer_head}:
            continue
        expected[operation, start, points] += 1
    actual = Counter(outline_segments(face, revised))
    assert not expected - actual


class FlattenedContours(BasePen):
    """Sample the shipped quadratic outlines for intersection regressions."""
    def __init__(self, glyphs):
        super().__init__(glyphs)
        self.contours = []

    def _moveTo(self, point):
        self.contours.append([point])

    def _lineTo(self, point):
        self.contours[-1].append(point)

    def _qCurveToOne(self, control, end):
        start = self._getCurrentPoint()
        for step in range(1, 13):
            t = step / 12
            self.contours[-1].append(tuple(
                (1-t)**2 * start[a] + 2*(1-t)*t * control[a] + t*t * end[a]
                for a in (0, 1)
            ))

    def _closePath(self):
        if self.contours[-1][-1] == self.contours[-1][0]:
            self.contours[-1].pop()


def intersect(a, b, c, d):
    if any(max(a[i], b[i]) < min(c[i], d[i]) or max(c[i], d[i]) < min(a[i], b[i])
           for i in (0, 1)):
        return False
    def cross(p, q, r):
        return (q[0]-p[0])*(r[1]-p[1]) - (q[1]-p[1])*(r[0]-p[0])
    return cross(a, b, c) * cross(a, b, d) <= 0 and cross(c, d, a) * cross(c, d, b) <= 0


@pytest.mark.parametrize("base", HOOK_EXPECTED, ids=lambda base: f"U+{base:04X}")
def test_contours_are_simple_and_separate(base):
    face = hook_face(base)
    pen = FlattenedContours(face.getGlyphSet())
    face.getGlyphSet()[variants(face, base)[HOOK_EXPECTED[base][0]]].draw(pen)
    edges = []
    for contour, points in enumerate(pen.contours):
        pairs = list(zip(points, points[1:] + points[:1]))
        assert abs(sum(a[0]*b[1] - b[0]*a[1] for a, b in pairs)) > 1
        edges.extend((contour, i, len(pairs), a, b) for i, (a, b) in enumerate(pairs) if a != b)
    for index, (ci, i, count, a, b) in enumerate(edges):
        for cj, j, _, c, d in edges[index + 1:]:
            if ci == cj and (j - i == 1 or j - i == count - 1):
                continue
            assert not intersect(a, b, c, d), "Self-intersection or collision with a surrounding contour"


@pytest.mark.parametrize("base,bar_bottom", [(0x6587, 597), (0x6286, 580),
                                             (0x6590, 244), (0x7D0B, 576), (0x868A, 589)])
def test_wen_head_has_a_full_weight_clean_bar_union(base, bar_bottom):
    face = hook_face(base)
    name = variants(face, base)[HOOK_EXPECTED[base][0]]
    left, right, *_ = HOOK_LANDMARKS[base]
    assert face["glyf"][name].numberOfContours == WEN_BASES[base]
    assert left[1] == right[1] == bar_bottom
    # Measure the shipped union at the underside: a regular-weight attachment
    # must neither pinch into a hairline nor bulge beyond the source stroke.
    spans = [(a, b) for a, b in normal_cross_sections(face, name, (0, bar_bottom-0.25), (1, 0))
             if a < left[0] < b]
    assert len(spans) == 1
    a, b = spans[0]
    plain = face.getBestCmap()[base]
    source = [(x, y) for x, y in normal_cross_sections(face, plain, (0, bar_bottom-0.25), (1, 0))
              if abs((x+y)/2 - (a+b)/2) < 60]
    assert len(source) == 1
    source_width = source[0][1] - source[0][0]
    assert 0.85 * source_width <= b-a <= 1.2 * source_width
    center = (a+b)/2
    # A finite band crosses the seam without point contact or cancellation.
    for dx in (-20, 0, 20):
        for dy in (-3, -1, 0, 1, 3):
            assert inside(face, name, (center+dx, bar_bottom+dy))
    # The two stroke edges meet the underside without an exposed cap.
    assert not inside(face, name, (a-5, bar_bottom-1))
    assert not inside(face, name, (b+5, bar_bottom-1))


@pytest.mark.parametrize("base,min_reach,min_drop", [
    (0x4EA4, 155, 155), (0x6821, 135, 135), (0x7D5E, 130, 130),
    (0x8F03, 140, 135), (0x7236, 170, 200), (0x91DC, 145, 110),
])
def test_jiao_fu_returning_arms_have_confident_reach(base, min_reach, min_drop):
    left, _, tip, heel, *_ = HOOK_LANDMARKS[base]
    assert left[0] - tip[0] >= min_reach
    assert left[1] - tip[1] >= min_drop
    assert 50 <= hypot(tip[0] - heel[0], tip[1] - heel[1]) <= 76
    face = hook_face(base)
    name = variants(face, base)[HOOK_EXPECTED[base][0]]
    # Probe the solid terminal band near the longer tip in the shipped font.
    midpoint = tuple((tip[a] + heel[a]) / 2 for a in (0, 1))
    probe = tuple(midpoint[a] + .05 * (left[a] - midpoint[a]) for a in (0, 1))
    assert inside(face, name, probe)
    assert not inside(face, face.getBestCmap()[base], probe)


@pytest.mark.parametrize("base", WEN_BASES, ids=lambda base: f"U+{base:04X}")
def test_wen_bar_junction_has_no_exposed_cap_or_step(base):
    face = hook_face(base)
    name = variants(face, base)[HOOK_EXPECTED[base][0]]
    left, right, *_ = HOOK_LANDMARKS[base]
    bottom = left[1]
    # Both neck edges are curves terminating directly at the underside.
    # A diagonal cap/shoulder below the bar produces extra line segments here.
    edges = []
    for operation, start, points in outline_segments(face, name):
        end = points[-1]
        if left[0] - 25 <= start[0] <= right[0] + 15 and start[1] == bottom and end[1] < bottom:
            edges.append(operation)
        if left[0] - 25 <= end[0] <= right[0] + 15 and end[1] == bottom and start[1] < bottom:
            edges.append(operation)
        if operation == "lineTo" and start[1] != end[1]:
            assert not (left[0]-25 <= start[0] <= right[0]+15
                        and left[0]-25 <= end[0] <= right[0]+15
                        and bottom-35 <= min(start[1], end[1]) < bottom)
    assert edges == ["qCurveTo", "qCurveTo"]


def normal_cross_sections(face, name, origin, direction):
    """Intersect a normal ray with the shipped TrueType curves exactly."""
    pen = QuadraticSegments(face.getGlyphSet())
    face.getGlyphSet()[name].draw(pen)
    hits = []
    for start, control, end in pen.segments:
        def cross(point):
            return direction[0]*(point[1]-origin[1]) - direction[1]*(point[0]-origin[0])
        a, b, c = map(cross, (start, control, end))
        for t in solveQuadratic(a-2*b+c, 2*(b-a), a):
            if 0 <= t < 1:
                point = tuple((1-t)**2*start[i] + 2*t*(1-t)*control[i] + t*t*end[i]
                              for i in (0, 1))
                hits.append(sum((point[i]-origin[i])*direction[i] for i in (0, 1)))
    hits.sort()
    return [(a, b) for a, b in pairwise(hits)
            if inside(face, name, tuple(origin[i]+(a+b)/2*direction[i] for i in (0, 1)))]


@pytest.mark.parametrize("base,minimum,maximum", [
    (0x4EA4, 66, 72), (0x6821, 61, 67), (0x7D5E, 61, 67),
    (0x8F03, 60, 66), (0x7236, 71, 78), (0x91DC, 57, 64),
])
def test_jiao_fu_returning_arms_keep_regular_weight_without_pinching(base, minimum, maximum):
    face = hook_face(base)
    name = variants(face, base)[HOOK_EXPECTED[base][0]]
    head, _, tip, *_ = HOOK_LANDMARKS[base]
    delta = tuple(tip[i]-head[i] for i in (0, 1))
    length = hypot(*delta)
    normal = (-delta[1]/length, delta[0]/length)
    widths = []
    # Sample the exposed arm from the branch toward the terminal; the head
    # above this span joins the descending stroke and is necessarily wider.
    for step in range(12, 20):
        t = step / 20
        origin = tuple(head[i]+t*delta[i] for i in (0, 1))
        spans = [(a, b) for a, b in normal_cross_sections(face, name, origin, normal)
                 if 0 <= a < 30]
        assert len(spans) == 1
        widths.append(spans[0][1]-spans[0][0])
    assert min(widths) >= minimum
    assert max(widths) <= maximum
    assert max(widths)-min(widths) < 3


@pytest.mark.parametrize("base,crossing_y", [
    (0x6587, 190), (0x6286, 181), (0x6590, 74), (0x7D0B, 183), (0x868A, 170),
])
def test_wen_fork_branches_in_the_upper_third_of_the_sweep(base, crossing_y):
    head, _, _, _, _, notch, _ = HOOK_LANDMARKS[base]
    face = hook_face(base)
    name = variants(face, base)[HOOK_EXPECTED[base][0]]
    coords, _, flags = face["glyf"][name].getCoordinates(face["glyf"])
    assert notch in {tuple(p) for p, flag in zip(coords, flags) if flag & 1}
    # Glyph 4's fork sits close to the bar, leaving the steep original sweep
    # below it intact. The separate vertex check requires a sharp inner notch.
    assert 0 < head[1] - notch[1] < .3 * (head[1] - crossing_y)


def wen_returning_edge(face, name, base):
    """The visible upper edge, ordered from the bar toward the flat terminal."""
    head, _, tip, *_ = HOOK_LANDMARKS[base]
    matches = [(start, points) for operation, start, points in outline_segments(face, name)
               if operation == "qCurveTo" and tip in (start, points[-1])
               and max(start[1], points[-1][1]) == head[1]]
    assert len(matches) == 1
    start, points = matches[0]
    pen = QuadraticSegments(face.getGlyphSet())
    pen.moveTo(start)
    pen.qCurveTo(*points)
    segments = pen.segments
    if start == tip:
        segments = [(end, control, start) for start, control, end in reversed(segments)]
    return segments


@pytest.mark.parametrize("base", WEN_BASES, ids=lambda base: f"U+{base:04X}")
def test_wen_return_sweeps_from_steep_to_shallow_without_reversed_curvature(base):
    face = hook_face(base)
    name = variants(face, base)[HOOK_EXPECTED[base][0]]
    segments = wen_returning_edge(face, name, base)
    tangents = []
    for start, control, end in segments:
        incoming = tuple(control[i] - start[i] for i in (0, 1))
        outgoing = tuple(end[i] - control[i] for i in (0, 1))
        assert all(v < 0 for v in (*incoming, *outgoing))
        # Each quadratic must turn leftward; an inflection near the tip
        # would pass an endpoint-only slope comparison.
        assert incoming[0] * outgoing[1] - incoming[1] * outgoing[0] < 0
        tangents.extend((incoming, outgoing))
    slopes = [abs(dy / dx) for dx, dy in tangents]
    assert slopes[0] > 1.3 * slopes[-1]
    assert all(b <= a + .15 for a, b in pairwise(slopes))


@pytest.mark.parametrize("base,minimum,maximum", [
    (0x6587, 68, 74), (0x6286, 60, 67), (0x6590, 51, 58),
    (0x7D0B, 58, 65), (0x868A, 60, 67),
])
def test_wen_returning_arms_have_full_perpendicular_weight(base, minimum, maximum):
    face = hook_face(base)
    name = variants(face, base)[HOOK_EXPECTED[base][0]]
    segments = wen_returning_edge(face, name, base)
    notch = HOOK_LANDMARKS[base][5]
    widths = []
    for index, (start, control, end) in enumerate(segments):
        for step in range(1, 50):
            t = step / 50
            origin = tuple((1-t)**2 * start[i] + 2*(1-t)*t * control[i] + t*t * end[i]
                           for i in (0, 1))
            # Leave the flat cap's corner out of a perpendicular-width probe.
            if index == len(segments) - 1 and t > .85:
                continue
            tangent = tuple((1-t)*(control[i]-start[i]) + t*(end[i]-control[i])
                            for i in (0, 1))
            length = hypot(*tangent)
            normal = (-tangent[1]/length, tangent[0]/length)
            spans = [(a, b) for a, b in normal_cross_sections(face, name, origin, normal)
                     if abs(a) < .01]
            assert len(spans) == 1
            width = spans[0][1] - spans[0][0]
            # Above the fork a normal ray also crosses the falling stroke.
            # Measure only rays whose far endpoint is on the exposed arm.
            if origin[0] + spans[0][1] * normal[0] >= notch[0] - 5:
                continue
            widths.append(width)
    assert len(widths) >= 4
    assert minimum <= min(widths) <= max(widths) <= maximum
    assert max(widths) - min(widths) < 4
