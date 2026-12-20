# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools[woff]==4.63.0", "brotli==1.2.0", "freetype-py==2.5.1", "numpy==2.3.5", "scipy==1.16.3", "skia-pathops==0.9.2"]
# ///
"""Build the IVD regional Sans font index and compact regional WOFF2 chunks.

Maps every Unicode IVD variation sequence to the native Sans font that already
implements its glyph, across Noto Sans CJK 2.004 (JP, SC, TC, HK, KR), Dotum
(KR), custom Noto Sans returning-hook cuts, and Plangothic P1/P2, using ids-input's CC0
IVD same-glyph relations:

  1. jp-ivs        Direct IVS in Atlas Sans Figures (Noto Sans CJK JP)
  2. jp-ivs-alias  Same-glyph as an Adobe-Japan1 IVS already in Atlas Sans Figures
  3. jp-char       Same-glyph as an encoded character already in Atlas Sans (JP)
  4. regional      Same-glyph as an encoded character in Noto Sans CJK SC/TC/HK/KR
                   (extracted into small WOFF2 chunks under apps/review/static/fonts/ivd-sans/)
  5. noto-cut      Editorial Noto Sans CJK JP returning heads for 丈 / 文 / 交 / 父 families;
                   covering entry referenced from Nanum Gothic, drawn in Noto Sans contours
  6. dotum         Same-glyph as the Korean character in Dotum, where Noto Sans CJK KR only
                   repeats the Japanese glyph
  7. plangothic    Same-glyph as an encoded character already in Atlas Sans (Plangothic)

A route is skipped when its glyph looks like the plain character in Noto Sans CJK JP while no
witness says the sequence does, or when it visually collides with another non-same-glyph IVD
sequence of the same base: Noto draws its alias 交 E0101 with the Japanese crossing, while
GlyphWiki's Korean 交 E0104 crosses high, and Noto draws several distinct AJ1 CIDs identically to
their plain character. Registered editorial cuts take priority over blind direct IVS; when no
non-colliding Sans route remains, the sequence is marked `x` (or left unmapped for ambiguous
Plangothic collisions), and the site draws it from strict composition or the Serif figure. Two
glyphs look alike when their difference at 192 px, eroded twice, leaves fewer than 5 pixels: a
moved stroke end is gone, a stroke added, removed or joined is not.

Outputs:
  - data/vocab/ivd-regional-fonts.tsv   Human-readable index of all native/regional Sans matches
  - apps/review/static/fonts/ivd-sans/  Block-sharded JSON lookup maps + regional WOFF2 chunks
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

import pathops
from fontTools.fontBuilder import FontBuilder
from fontTools.misc.bezierTools import curveCurveIntersections, splitCubicAtT
from fontTools.pens.cu2quPen import Cu2QuPen
from fontTools.pens.freetypePen import FreeTypePen
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.transformPen import TransformPen
from fontTools.pens.ttGlyphPen import TTGlyphPen
from fontTools.ttLib import TTCollection, TTFont
from scipy.ndimage import binary_erosion

ROOT = Path(__file__).resolve().parents[1]
MAIN_CACHE = Path('/home/mkpoli/projects/Philology/glyph-atlas/cache/fonts')
IVD_DATA = Path('/home/mkpoli/projects/Philology/ids-input/data/open-data/ivd')
NOTO_TTC = Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc')
# Google Fonts' Dotum (OFL 1.1), github.com/google/fonts/ofl/dotum.
DOTUM = 'Dotum-Regular.ttf'
DOTUM_SHA256 = '12f749ac462e547e3f4073227bb3b2b4c116062fc7546fbdadaa04e5e9f88b12'


@dataclass(frozen=True)
class HookCut:
    """Version-specific Noto curves and editorial entry landmarks, in font units."""
    selectors: tuple[int, ...]
    inner: tuple
    outer: tuple
    head: tuple
    terminal: tuple
    inner_t: float = 0.45
    outer_t: float = 0.4
    shoulder_inset: tuple[int, int] = (24, 29)
    entry_controls: tuple | None = None

    @property
    def shoulder(self):
        right = self.head[1]
        return tuple(right[i] - self.shoulder_inset[i] for i in (0, 1))


# Inner runs from the crossing to the entry; outer runs back to the crossing.
# Head pairs are left/right; terminal pairs are tip/heel. All other
# contours and the lower portions of these exact source cubics remain intact.
HOOK_CUTS = {
    0x4E08: HookCut((0xE0101, 0xE0103),
        ((457, 187), (369, 272), (310, 384), (274, 526)),
        ((203, 508), (247, 349), (310, 226), (404, 132)),
        ((241, 490), (308, 465)), ((100, 315), (146, 265)), 0.6, 0.3,
        shoulder_inset=(14, 29),
        entry_controls=(((211, 419), (163, 362)), ((187, 297), (225, 338)), (304, 412))),
    0x6587: HookCut((0xE0101, 0xE0103),
        ((498, 246), (403, 343), (331, 461), (281, 597)),
        ((199, 597), (256, 437), (334, 300), (438, 190)),
        ((205, 597), (291, 597)), ((100, 455), (151, 403)), 0.7, 0.187775, (10, 29),
        entry_controls=(((188, 556), (158, 497)), ((189.14, 430.62), (215.18, 465.59)), (281, 605))),
    0x6286: HookCut((0xE0100,),
        ((656, 244), (597, 339), (556, 453), (528, 580)),
        ((454, 580), (488, 426), (536, 291), (606, 181)),
        ((454, 580), (538, 580)), ((385, 447), (436, 407)), 0.7, 0.211365, (10, 29),
        entry_controls=(((443, 550), (415, 495)), ((450.95, 430.93), (465.41, 456.59)), (528, 588))),
    0x6590: HookCut((0xE0103,),
        ((502, 108), (427, 146), (364, 191), (316, 244)),
        ((231, 244), (282, 177), (348, 121), (425, 74)),
        ((254, 244), (326, 244)), ((195, 178), (230, 135)), 0.65, 0.258728, (10, 29),
        entry_controls=(((244, 237), (221, 200)), ((246.6, 149.05), (261.98, 169.21)), (316, 252))),
    0x7D0B: HookCut((0xE0101, 0xE0103),
        ((676, 250), (618, 345), (575, 455), (545, 576)),
        ((471, 576), (508, 426), (558, 293), (628, 183)),
        ((469, 576), (555, 576)), ((429, 445), (485, 417)), 0.7, 0.249573, (10, 29),
        entry_controls=(((461, 550), (446, 490)), ((490.7, 432.09), (496.17, 448.86)), (545, 584))),
    0x868A: HookCut((0xE0101, 0xE0103),
        ((691, 236), (632, 336), (592, 456), (565, 589)),
        ((496, 589), (528, 426), (576, 285), (646, 170)),
        ((498, 589), (575, 589)), ((437, 455), (490, 420)), 0.7, 0.224182, (10, 29),
        entry_controls=(((488, 565), (465, 505)), ((500.92, 439.5), (511.08, 460.53)), (565, 597))),
    0x4EA4: HookCut((0xE0101, 0xE0104),
        ((502, 207), (440, 269), (392, 343), (359, 428)),
        ((288, 406), (327, 309), (379, 226), (444, 157)),
        ((359, 412), (426, 387)), ((200, 255), (246, 204)), 0.45, 0.35),
    0x6821: HookCut((0xE0101, 0xE0103),
        ((671, 210), (627, 270), (591, 338), (565, 410)),
        ((500, 392), (531, 304), (573, 222), (625, 152)),
        ((565, 394), (626, 371)), ((427, 257), (470, 210))),
    0x7D5E: HookCut((0xE0101, 0xE0103),
        ((673, 206), (627, 269), (591, 340), (566, 417)),
        ((502, 399), (532, 307), (574, 223), (626, 150)),
        ((566, 401), (627, 378)), ((433, 268), (476, 221))),
    0x8F03: HookCut((0xE0101, 0xE0103),
        ((712, 207), (670, 272), (638, 345), (615, 423)),
        ((550, 407), (579, 311), (618, 223), (667, 148)),
        ((615, 407), (675, 385)), ((470, 269), (512, 222))),
    0x54AC: HookCut((0xE0100, 0xE0102),
        ((646, 206), (597, 268), (558, 338), (531, 414)),
        ((463, 394), (496, 304), (540, 223), (595, 153)),
        ((531, 398), (592, 375)), ((395, 260), (438, 213))),
    0x72E1: HookCut((0xE0100, 0xE0102),
        ((651, 204), (604, 266), (568, 337), (543, 415)),
        ((476, 397), (507, 303), (550, 220), (603, 149)),
        ((543, 399), (604, 376)), ((408, 262), (451, 215))),
    0x99C1: HookCut((0xE0100, 0xE0102),
        ((719, 197), (671, 270), (635, 355), (610, 446)),
        ((544, 430), (574, 320), (617, 222), (672, 138)),
        ((610, 430), (670, 408)), ((496, 298), (534, 253)), 0.48, 0.4),
    0x9BAB: HookCut((0xE0100, 0xE0104),
        ((702, 208), (663, 270), (632, 339), (610, 414)),
        ((546, 398), (573, 305), (611, 220), (658, 148)),
        ((610, 398), (670, 376)), ((466, 260), (508, 213))),
    0x7236: HookCut((0xE0101, 0xE0103),
        ((502, 254), (429, 337), (372, 434), (333, 543)),
        ((259, 521), (305, 396), (366, 288), (445, 197)),
        ((333, 524), (400, 499)), ((160, 320), (210, 266)), 0.45, 0.35),
    0x65A7: HookCut((0xE0100, 0xE0103),
        ((498, 601), (439, 634), (388, 672), (350, 714)),
        ((288, 684), (327, 640), (376, 600), (431, 565)),
        ((338, 705), (398, 677)), ((188, 594), (228, 548)), 0.35, 0.5, (12, 13)),
    0x723A: HookCut((0xE0100, 0xE0102),
        ((498, 623), (444, 650), (399, 681), (365, 718)),
        ((304, 692), (337, 654), (378, 621), (426, 593)),
        ((353, 710), (413, 684)), ((204, 616), (242, 574)), 0.4, 0.5, (12, 12)),
    0x91DC: HookCut((0xE0100, 0xE0103),
        ((499, 589), (446, 623), (402, 660), (367, 701)),
        ((305, 670), (342, 627), (387, 587), (437, 551)),
        ((355, 692), (415, 664)), ((205, 580), (245, 534)), 0.35, 0.5, (12, 13)),
}


def hook_glyph_name(base: int) -> str:
    return 'noto-cut-hook' if base == 0x4E08 else f'noto-cut-hook-{base:04X}'
OUT_TSV = ROOT / 'data/vocab/ivd-regional-fonts.tsv'
OUT_DIR = ROOT / 'apps/review/static/fonts/ivd-sans'

FAMILY = 'Atlas Sans Regional'
UPEM, ASCENT, DESCENT = 1000, 880, -120
FIRST_VS = 0xE0100
REGIONAL_CHUNK_BASES = 120
REGION_NAMES = {'J': 'JP', 'G': 'SC', 'T': 'TC', 'H': 'HK', 'K': 'KR'}
REGION_ORDER = ('G', 'T', 'H', 'K')
RASTER, ALIKE_PIXELS = 192, 5


def find_font(name: str) -> Path:
    for base in (ROOT / 'cache/fonts', MAIN_CACHE):
        p = base / name
        if p.exists():
            return p
    raise FileNotFoundError(f'Missing font {name} in cache/fonts')


def draw_tt_glyph(font: TTFont, glyph_set, name: str):
    scale = UPEM / font['head'].unitsPerEm
    cubic = 'glyf' not in font
    pen = TTGlyphPen(None)
    to = TransformPen(pen, (scale, 0, 0, scale, 0, 0)) if scale != 1 else pen
    glyph_set[name].draw(Cu2QuPen(to, 0.5, reverse_direction=True) if cubic else to)
    return pen.glyph(dropImpliedOnCurves=True), round(font['hmtx'][name][0] * scale)


def hook_entry(cut: HookCut):
    """Retain exact lower cubics and join the branch along the inner tangent."""
    inner_lower, _ = splitCubicAtT(*cut.inner, cut.inner_t)
    _, outer_lower = splitCubicAtT(*cut.outer, cut.outer_t)
    join = inner_lower[-1]
    tangent = tuple(join[i] + 0.3 * (join[i] - inner_lower[-2][i]) for i in (0, 1))
    left, right = cut.head
    tip, heel = cut.terminal
    shoulder = cut.shoulder
    notch = outer_lower[0]
    connected = cut.inner[-1][1] == cut.outer[0][1]
    if connected:
        # Bury the cap and shoulder inside the bar before cubic union.
        left = (left[0], left[1] + 40)
        right = (right[0], right[1] + 40)
        shoulder = (shoulder[0], right[1] - 10)
    def between(a, b, x, y):
        return (a[0] + x * (b[0] - a[0]), a[1] + y * (b[1] - a[1]))
    # Preserve the approved 丈 outline exactly; narrower and shallower entries
    # use the same proportions within their own component's available space.
    if cut.entry_controls is not None:
        top_controls, bottom_controls, shoulder_control = cut.entry_controls
    else:
        top_controls = (between(left, tip, .21, .40), between(left, tip, .55, .73))
        bottom_controls = (between(heel, notch, .40, .29), between(heel, notch, .78, .67))
        if not connected:
            # A translated sweep keeps both edges parallel. Trim it at its
            # intersection with the source outer curve so the branch cannot
            # pinch or fold back at an independently chosen endpoint.
            offset = tuple(heel[i] - tip[i] for i in (0, 1))
            parallel = tuple(tuple(p[i] + offset[i] for i in (0, 1))
                             for p in (left, *top_controls, tip))
            intersections = curveCurveIntersections(parallel, cut.outer)
            if len(intersections) != 1:
                raise ValueError('Returning arm must meet the outer sweep once')
            intersection = intersections[0]
            _, bottom = splitCubicAtT(*parallel, intersection.t1)
            _, outer_lower = splitCubicAtT(*cut.outer, intersection.t2)
            notch = outer_lower[0]
            bottom_controls = (bottom[2], bottom[1])
        shoulder_control = between(shoulder, tangent, .5, .5)
    return [
        ('curveTo', inner_lower[1:]),
        ('curveTo', (tangent, shoulder_control, shoulder)),
        ('lineTo', (right,)), ('lineTo', (left,)),
        ('curveTo', (*top_controls, tip)), ('lineTo', (heel,)),
        ('curveTo', (*bottom_controls, notch)),
        ('curveTo', outer_lower[1:]),
    ]


def cut_hook_outline(recording: RecordingPen, cut: HookCut):
    """Replace the entry and union bar-connected cubic outlines."""
    contours = []
    for operation in recording.value:
        if operation[0] == 'moveTo':
            contours.append([])
        contours[-1].append(operation)
    def locate(curve):
        matches = [(ci, i) for ci, contour in enumerate(contours)
                   for i, (op, points) in enumerate(contour)
                   if op == 'curveTo' and points == curve[1:]
                   and contour[i - 1][1][-1] == curve[0]]
        if len(matches) != 1:
            raise ValueError('The hook cut requires the Noto Sans CJK 2.004 source outline')
        return matches[0]
    ic, ii = locate(cut.inner)
    oc, oi = locate(cut.outer)
    replacement = hook_entry(cut)
    if ic == oc:
        # Rotate a closed contour to the inner crossing endpoint, then walk
        # the replacement and the untouched remainder back to that endpoint.
        contour = contours[ic]
        edges = contour[1:-1]
        if edges[-1][1][-1] != contour[0][1][-1]:
            edges = edges + [('lineTo', contour[0][1])]
        inner_i, outer_i = ii - 1, oi - 1
        between = (outer_i - inner_i) % len(edges)
        bridge = [edges[(inner_i + j) % len(edges)] for j in range(1, between)]
        if bridge != [('lineTo', (cut.outer[0],))]:
            raise ValueError('Unexpected free-entry connector')
        remainder = []
        i = (outer_i + 1) % len(edges)
        while i != inner_i:
            remainder.append(edges[i])
            i = (i + 1) % len(edges)
        # 丈 has no contour-boundary crossing: retain its original order.
        if ii < oi:
            contour[ii:oi + 1] = replacement
        else:
            contours[ic] = [('moveTo', (cut.inner[0],)), *replacement, *remainder, ('closePath', ())]
    else:
        # Open the old attachment, then union the replacement's overlapping
        # cap with the bar while the outlines still contain native cubics.
        if cut.inner[-1][1] != cut.outer[0][1]:
            raise ValueError('The connected entry requires a horizontal bar')
        if contours[oc][oi - 1] != ('lineTo', (cut.outer[0],)):
            raise ValueError('Unexpected bar-connected entry')
        hole = contours[ic]
        edges = hole[1:-1]
        if edges[-1][1][-1] != hole[0][1][-1]:
            edges = edges + [('lineTo', hole[0][1])]
        inner_i = ii - 1
        rest = edges[inner_i + 1:] + edges[:inner_i]
        contours[oc][oi - 1:oi + 1] = rest + replacement
        contours[ic] = []
    if ic != oc:
        # Union only the edited component; retain every unrelated contour's
        # original commands, including collinear vertices.
        path = pathops.Path()
        component = RecordingPen()
        component.value = contours[oc]
        component.replay(path.getPen())
        merged = RecordingPen()
        pathops.union([path], merged)
        contours[oc] = merged.value
    recording.value = [operation for contour in contours for operation in contour]


def custom_noto_hook_face(jp: TTFont, jp_glyphs, copyright_text: str) -> tuple[TTFont, object]:
    """Native Sans returning entries for 丈 and the 文 / 交 / 父 families.

    All contours derive from Noto Sans CJK JP 2.004. Dotum, Nanum Gothic and
    Noto Serif are visual references only. The covering head and shorter branch
    share sharp junctions and tangent-continuous joins into the original sweep.
    """
    if jp['head'].unitsPerEm != UPEM:
        raise ValueError('The custom cuts require a 1000-unit Noto Sans CJK source')
    cmap, glyf, metrics = {}, {'.notdef': TTGlyphPen(None).glyph()}, {'.notdef': (UPEM, 0)}
    for base, cut in HOOK_CUTS.items():
        source_name = jp.getBestCmap()[base]
        recording = RecordingPen()
        jp_glyphs[source_name].draw(recording)
        cut_hook_outline(recording, cut)
        tt_pen = TTGlyphPen(None)
        recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
        glyph = tt_pen.glyph(dropImpliedOnCurves=True)
        name = hook_glyph_name(base)
        cmap[base], glyf[name] = name, glyph
        glyph.recalcBounds(None)
        metrics[name] = (jp['hmtx'][source_name][0], glyph.xMin)
    builder = FontBuilder(UPEM, isTTF=True)
    builder.setupGlyphOrder(list(glyf))
    builder.setupCharacterMap(cmap)
    builder.setupGlyf(glyf)
    builder.setupHorizontalMetrics(metrics)
    builder.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    builder.setupNameTable({
        'familyName': 'Atlas Sans Noto Hook', 'styleName': 'Regular', 'copyright': copyright_text,
    })
    builder.setupOS2(usWeightClass=400, sTypoAscender=ASCENT, sTypoDescender=DESCENT,
                     sTypoLineGap=0, usWinAscent=ASCENT, usWinDescent=-DESCENT)
    builder.setupPost(keepGlyphNames=False)
    font = builder.font
    return font, font.getGlyphSet()


def build_regional_woff2(path: Path, ttc_faces: dict[str, TTFont], glyph_sets: dict[str, object],
                         entries: list[tuple[int, int, str, str]], copyright_text: str):
    """Build one WOFF2 chunk mapping `(base, selector)` -> regional Sans glyph."""
    order = ['.notdef']
    glyf = {'.notdef': TTGlyphPen(None).glyph()}
    advances = {'.notdef': UPEM}
    glyph_keys: dict[tuple[str, str], str] = {}
    cmap: dict[int, str] = {}
    uvs: list[tuple[int, int, str]] = []

    def add_glyph(reg: str, src_name: str) -> str:
        key = (reg, src_name)
        if key not in glyph_keys:
            gname = f'g{len(order):04d}'
            glyph_keys[key] = gname
            order.append(gname)
            glyf[gname], advances[gname] = draw_tt_glyph(ttc_faces[reg], glyph_sets[reg], src_name)
        return glyph_keys[key]

    # Map each base code point in cmap (required by cmap format 14) to its JP glyph if available,
    # else its first regional glyph in this chunk.
    jp_cmap = ttc_faces['J'].getBestCmap()
    for base, sel, reg, src_name in sorted(entries):
        if base not in cmap:
            if base in jp_cmap:
                cmap[base] = add_glyph('J', jp_cmap[base])
            else:
                cmap[base] = add_glyph(reg, src_name)
        gname = add_glyph(reg, src_name)
        uvs.append((base, sel, gname))

    builder = FontBuilder(UPEM, isTTF=True)
    builder.setupGlyphOrder(order)
    builder.setupCharacterMap(cmap, uvs=uvs)
    builder.setupGlyf(glyf)
    bounds = builder.font['glyf']
    builder.setupHorizontalMetrics({n: (adv, getattr(bounds[n], 'xMin', 0)) for n, adv in advances.items()})
    builder.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    builder.setupNameTable({
        'familyName': FAMILY,
        'styleName': 'Regular',
        'copyright': copyright_text.strip(),
        'licenseDescription': 'This Font Software is licensed under the SIL Open Font License, Version 1.1 (https://openfontlicense.org).',
        'licenseInfoURL': 'https://openfontlicense.org',
    })
    builder.setupOS2(usWeightClass=400, sTypoAscender=ASCENT, sTypoDescender=DESCENT,
                     sTypoLineGap=0, usWinAscent=ASCENT, usWinDescent=-DESCENT)
    builder.setupPost(keepGlyphNames=False)
    if path.exists():
        with TTFont(path, recalcTimestamp=False) as previous:
            builder.font['head'].created = previous['head'].created
            builder.font['head'].modified = previous['head'].modified
        builder.font.recalcTimestamp = False
    builder.font.flavor = 'woff2'
    path.parent.mkdir(parents=True, exist_ok=True)
    builder.save(path)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--ivd-dir', type=Path, default=IVD_DATA)
    parser.add_argument('--noto-ttc', type=Path, default=NOTO_TTC)
    args = parser.parse_args()

    ttc = TTCollection(str(args.noto_ttc))
    # 0:JP, 1:KR, 2:SC, 3:TC, 4:HK
    faces = {'J': ttc.fonts[0], 'K': ttc.fonts[1], 'G': ttc.fonts[2], 'T': ttc.fonts[3], 'H': ttc.fonts[4]}
    cmaps = {r: f.getBestCmap() for r, f in faces.items()}
    glyph_sets = {r: f.getGlyphSet() for r, f in faces.items()}
    dotum_path = find_font(DOTUM)
    assert hashlib.sha256(dotum_path.read_bytes()).hexdigest() == DOTUM_SHA256
    faces['D'] = TTFont(str(dotum_path), lazy=True)
    cmaps['D'] = faces['D'].getBestCmap()
    glyph_sets['D'] = faces['D'].getGlyphSet()
    dotum_cmap = cmaps['D']
    dotum_copyright = faces['D']['name'].getDebugName(0) or ''
    hook_copyright = f"Noto Sans CJK 2.004: {faces['J']['name'].getDebugName(0) or ''} (SIL OFL 1.1)."
    faces['N'], glyph_sets['N'] = custom_noto_hook_face(faces['J'], glyph_sets['J'], hook_copyright)
    copyright_text = f'{hook_copyright}\nDotum: {dotum_copyright} (SIL OFL 1.1).'

    jp_uvs: dict[tuple[int, int], str] = {}
    for table in faces['J']['cmap'].tables:
        if table.format == 14:
            for sel, pairs in table.uvsDict.items():
                for base, g in pairs:
                    if g or base in cmaps['J']:
                        jp_uvs[(base, sel)] = g or cmaps['J'][base]

    p1 = TTFont(str(find_font('PlangothicP1-Regular.ttf')), lazy=True).getBestCmap()
    p2 = TTFont(str(find_font('PlangothicP2-Regular.ttf')), lazy=True).getBestCmap()
    plangothic = set(p1) | set(p2)

    same_seq: dict[str, set[tuple[str, str]]] = defaultdict(set)
    same_reg: dict[str, set[tuple[int, str, str]]] = defaultdict(set)
    with gzip.open(args.ivd_dir / 'relations.tsv.gz', 'rt', encoding='utf-8') as f:
        f.readline()
        for line in f:
            seq, rel, other, witness, _glyph = line.rstrip('\n').split('\t')
            if rel != 'same-glyph':
                continue
            if other.startswith('U+'):
                if '(' in other:
                    cp_s, reg = other[:-1].split('(')
                    same_reg[seq].add((int(cp_s[2:], 16), reg, witness))
                else:
                    same_reg[seq].add((int(other[2:], 16), '', witness))
            elif ' ' in other:
                same_seq[seq].add((other, witness))
                same_seq[other].add((seq, witness))

    # Equivalence classes of sequences attested as same-glyph (allowed to share a glyph).
    # Distinct sequences of the same base must never resolve to visually identical Sans glyphs.
    parent: dict[str, str] = {}

    def eq_class(x: str) -> str:
        while parent.get(x, x) != x:
            parent[x] = parent.get(parent[x], parent[x])
            x = parent[x]
        return x

    for a, others in same_seq.items():
        for b, _ in others:
            ra, rb = eq_class(a), eq_class(b)
            if ra != rb:
                parent[ra] = rb

    rasters: dict[tuple[str, str], object] = {}

    def raster(region: str, gname: str):
        if (region, gname) not in rasters:
            pen = FreeTypePen(glyph_sets[region])
            glyph_sets[region][gname].draw(pen)
            scale = RASTER / UPEM
            rasters[(region, gname)] = pen.array(width=RASTER, height=RASTER,
                                                 transform=(scale, 0, 0, scale, 0, -DESCENT * scale)) > 0.5
        return rasters[(region, gname)]

    def visually_alike(r1: str, g1: str, r2: str, g2: str) -> bool:
        if (r1, g1) == (r2, g2):
            return True
        if r1 in glyph_sets and r2 in glyph_sets:
            apart = raster(r1, g1) ^ raster(r2, g2)
            return int(binary_erosion(apart, iterations=2).sum()) < ALIKE_PIXELS
        return False

    def looks_plain(seq: str, base: int, seen: frozenset = frozenset()) -> bool:
        """Whether a witness says `seq` looks like its plain character as Japan draws it."""
        if any(cp == base and reg in ('', 'J') for cp, reg, _ in same_reg[seq]):
            return True
        return any(other not in seen and looks_plain(other, base, seen | {seq}) for other, _ in same_seq[seq])

    def blind(seq: str, base: int, region: str, gname: str) -> bool:
        """Whether the glyph `gname` cannot show `seq`: it looks like the plain character, and the
        witnesses place the sequence only on other glyphs."""
        if base not in cmaps['J'] or not (same_reg[seq] or same_seq[seq]) or looks_plain(seq, base):
            return False
        return visually_alike(region, gname, 'J', cmaps['J'][base])

    def witness_rank(witness: str) -> int:
        return 0 if witness == 'noto' else 1 if witness == 'glyphwiki' else 2

    tsv_rows: list[tuple[str, str, str, str, str, str, str, str]] = []
    # Runtime lookup entries for non-direct sequences: block -> { "HEX:selIdx": [code, target, regions] }
    runtime_maps: dict[str, dict[str, list[str]]] = defaultdict(dict)
    regional_entries: list[tuple[int, int, str, str, str, str]] = []  # (base, sel, reg, glyph, regions_label, seq_key)
    dotum_keys: set[tuple[int, int]] = set()
    custom_keys: set[tuple[int, int]] = set()
    stats = Counter()

    def region_label_for(seq: str, fallback: str) -> str:
        regs = []
        for r_code in ('J', 'G', 'T', 'H', 'K'):
            if any(reg == r_code for _, reg, _ in same_reg[seq]):
                regs.append(REGION_NAMES[r_code])
        return '/'.join(regs) if regs else fallback

    all_seqs: list[tuple[str, str, int, int]] = []
    by_base_seqs: dict[int, list[tuple[str, str, int, int]]] = defaultdict(list)
    with gzip.open(args.ivd_dir / 'sequences.tsv.gz', 'rt', encoding='utf-8') as f:
        f.readline()
        for line in f:
            cols = line.rstrip('\n').split('\t')
            seq, text = cols[0], cols[1]
            base, sel = (int(x, 16) for x in seq.split())
            item = (seq, text, base, sel)
            all_seqs.append(item)
            by_base_seqs[base].append(item)

    # Resolve each base's sequences across tiers together so distinct equivalence classes
    # of the same base never collapse onto visually identical Sans glyphs.
    results: dict[str, tuple[str, tuple[str, str, str, str, str, str, str, str], tuple | None]] = {}

    for base, items in by_base_seqs.items():
        claimed: list[tuple[str, str, str]] = []  # (eq_cls, reg_code, gname)
        hidden = {seq: False for seq, *_ in items}
        resolved: dict[str, tuple[str, tuple[str, str, str, str, str, str, str, str], tuple | None]] = {}
        rejected_jp_ivs: set[tuple[int, int]] = set()

        def collides_claimed(seq: str, reg: str, gname: str) -> bool:
            cls = eq_class(seq)
            return any(c_cls != cls and visually_alike(reg, gname, c_reg, c_g) for c_cls, c_reg, c_g in claimed)

        def commit_tier(cands: dict[str, tuple], mark_hidden: bool = True) -> set[str]:
            """Commit non-colliding candidates; on distinct-class visual collisions, higher rank
            wins and equal rank rejects both."""
            seq_list = list(cands)
            losers: set[str] = set()
            for i, sa in enumerate(seq_list):
                ra, rega, ga = cands[sa][:3]
                ca = eq_class(sa)
                for sb in seq_list[i + 1:]:
                    rb, regb, gb = cands[sb][:3]
                    if ca == eq_class(sb):
                        continue
                    if visually_alike(rega, ga, regb, gb):
                        if ra < rb:
                            losers.add(sb)
                        elif rb < ra:
                            losers.add(sa)
                        else:
                            losers.add(sa)
                            losers.add(sb)
            if mark_hidden:
                for s in losers:
                    hidden[s] = True
            for s, val in cands.items():
                if s in losers:
                    continue
                _, reg, gname, stat_key, row, side_effect = val
                resolved[s] = (stat_key, row, side_effect)
                claimed.append((eq_class(s), reg, gname))
            return losers

        # 0. Registered native Noto Sans returning-hook cuts override blind direct JP IVS/aliases
        for seq, text, b, sel in items:
            if b in HOOK_CUTS and sel in HOOK_CUTS[b].selectors:
                kr_witnesses = sorted(w for cp, reg, w in same_reg[seq] if reg == 'K' and cp == b)
                if kr_witnesses:
                    witness = kr_witnesses[0]
                    gname = hook_glyph_name(b)
                    row = (seq, text, 'noto-cut', 'noto-sans', region_label_for(seq, 'KR'),
                           f'U+{b:04X}(KR)', gname, witness)
                    resolved[seq] = ('noto-cut', row, ('regional', 'N', gname, 'Noto Sans cut', False, True))
                    claimed.append((eq_class(seq), 'N', gname))

        # 1. Direct IVS in Noto Sans CJK JP (Atlas Sans Figures)
        plain_jp = cmaps['J'].get(base)
        t1: dict[str, tuple] = {}
        for seq, text, b, sel in items:
            if seq in resolved:
                continue
            if (b, sel) in jp_uvs:
                gname = jp_uvs[(b, sel)]
                if blind(seq, b, 'J', gname) or collides_claimed(seq, 'J', gname):
                    hidden[seq] = True
                    rejected_jp_ivs.add((b, sel))
                else:
                    rank = (0 if gname == plain_jp else 1,)
                    row = (seq, text, 'jp-ivs', 'noto-sans-cjk', region_label_for(seq, 'JP'), seq, gname, 'noto')
                    t1[seq] = (rank, 'J', gname, 'jp-ivs', row, None)
        for s in commit_tier(t1):
            _, sel = (int(x, 16) for x in s.split())
            rejected_jp_ivs.add((base, sel))

        # 2. Same-glyph alias to an AJ1 IVS already in Atlas Sans Figures
        t2: dict[str, tuple] = {}
        for seq, text, b, sel in items:
            if seq in resolved:
                continue
            aj1_hits = []
            for other, witness in sorted(same_seq[seq]):
                ob, os_ = (int(x, 16) for x in other.split())
                if (ob, os_) not in jp_uvs:
                    continue
                gname = jp_uvs[(ob, os_)]
                if (ob, os_) in rejected_jp_ivs or blind(seq, b, 'J', gname) or collides_claimed(seq, 'J', gname):
                    hidden[seq] = True
                else:
                    aj1_hits.append((0 if ob == b else 1, witness_rank(witness), ob, os_, other, gname, witness))
            if aj1_hits:
                aj1_hits.sort()
                same_b, wr, ob, os_, other, gname, witness = aj1_hits[0]
                alias_text = chr(ob) + chr(os_)
                rlabel = region_label_for(seq, 'JP')
                row = (seq, text, 'jp-ivs-alias', 'noto-sans-cjk', rlabel, other, gname, witness)
                t2[seq] = ((same_b, wr), 'J', gname, 'jp-ivs-alias', row, ('map', ['a', alias_text, rlabel]))
        commit_tier(t2)

        # 3. Same-glyph encoded char in Noto Sans CJK JP (Atlas Sans)
        t3: dict[str, tuple] = {}
        for seq, text, b, sel in items:
            if seq in resolved:
                continue
            jp_hits = []
            for cp, reg, w in same_reg[seq]:
                if reg != 'J' or cp not in cmaps['J']:
                    continue
                gname = cmaps['J'][cp]
                if blind(seq, b, 'J', gname) or collides_claimed(seq, 'J', gname):
                    hidden[seq] = True
                else:
                    jp_hits.append((0 if cp == b else 1, witness_rank(w), cp, gname, w))
            if jp_hits:
                jp_hits.sort()
                _, wr, cp, gname, witness = jp_hits[0]
                rlabel = region_label_for(seq, 'JP')
                row = (seq, text, 'jp-char', 'noto-sans-cjk', rlabel, f'U+{cp:04X}', gname, witness)
                t3[seq] = ((wr,), 'J', gname, 'jp-char', row, ('map', ['c', chr(cp), rlabel]))
        commit_tier(t3)

        # 4. Same-glyph encoded char in Noto Sans CJK SC / TC / HK / KR
        t4: dict[str, tuple] = {}
        for seq, text, b, sel in items:
            if seq in resolved:
                continue
            reg_hit = None
            for pref in REGION_ORDER:
                hits = []
                for cp, reg, w in same_reg[seq]:
                    if reg != pref or cp not in cmaps[pref]:
                        continue
                    gname = cmaps[pref][cp]
                    if blind(seq, b, pref, gname) or collides_claimed(seq, pref, gname):
                        hidden[seq] = True
                    else:
                        hits.append((0 if cp == b else 1, witness_rank(w), cp, pref, gname, w))
                if hits:
                    hits.sort()
                    reg_hit = hits[0]
                    break
            if reg_hit:
                _, wr, cp, reg, gname, witness = reg_hit
                rlabel = region_label_for(seq, REGION_NAMES[reg])
                row = (seq, text, 'regional', 'noto-sans-cjk', rlabel, f'U+{cp:04X}({REGION_NAMES[reg]})', gname, witness)
                t4[seq] = ((wr,), reg, gname, f'regional-{REGION_NAMES[reg]}', row, ('regional', reg, gname, rlabel, False, False))
        commit_tier(t4)

        # 5. Same-glyph encoded char in Dotum (Korean Sans)
        t6: dict[str, tuple] = {}
        for seq, text, b, sel in items:
            if seq in resolved:
                continue
            dotum_hits = []
            for cp, reg, witness in same_reg[seq]:
                if reg != 'K' or cp not in dotum_cmap:
                    continue
                noto_k = cmaps['K'].get(cp)
                if noto_k is not None and not blind(seq, b, 'K', noto_k) and not collides_claimed(seq, 'K', noto_k):
                    continue
                gname = dotum_cmap[cp]
                if blind(seq, b, 'D', gname) or collides_claimed(seq, 'D', gname):
                    hidden[seq] = True
                    continue
                dotum_hits.append((0 if cp == b else 1, witness_rank(witness), cp, gname, witness))
            if dotum_hits:
                dotum_hits.sort()
                _, wr, cp, gname, witness = dotum_hits[0]
                row = (seq, text, 'dotum', 'dotum', region_label_for(seq, 'KR'), f'U+{cp:04X}(KR)', gname, witness)
                t6[seq] = ((wr,), 'D', gname, 'dotum', row, ('regional', 'D', gname, 'Dotum', True, False))
        commit_tier(t6)

        # 6. Same-glyph encoded char in Plangothic P1/P2 (already in Atlas Sans)
        t7: dict[str, tuple] = {}
        for seq, text, b, sel in items:
            if seq in resolved:
                continue
            pg_hits = []
            for cp, _reg, w in same_reg[seq]:
                if cp in plangothic and cp not in cmaps['J']:
                    gname = f'U+{cp:04X}'
                    if not collides_claimed(seq, 'P', gname):
                        pg_hits.append((0 if cp == b else 1, cp, gname, w))
            if pg_hits:
                pg_hits.sort()
                _, cp, gname, witness = pg_hits[0]
                row = (seq, text, 'plangothic', 'plangothic', 'Plangothic', gname, gname, witness)
                t7[seq] = ((0,), 'P', gname, 'plangothic', row, ('map', ['p', chr(cp), 'Plangothic']))
        # Plangothic has no region-specific witness; leave ambiguous collisions unmapped so
        # strict han-compose or Serif can still distinguish them.
        commit_tier(t7, mark_hidden=False)

        for seq, text, b, sel in items:
            if seq in resolved:
                results[seq] = resolved[seq]
            elif hidden[seq]:
                row = (seq, text, 'looks-plain', '', region_label_for(seq, ''), '', '', '')
                results[seq] = ('looks-plain', row, ('map', ['x', '', '']))

    for seq, text, base, sel in all_seqs:
        res = results.get(seq)
        if res is None:
            stats['unmapped'] += 1
            continue
        stat_key, row, side_effect = res
        stats[stat_key] += 1
        tsv_rows.append(row)
        if side_effect is None:
            continue
        sel_idx = sel - FIRST_VS
        blk = f'{base >> 10:02x}'
        key = f'{base:X}:{sel_idx}'
        if side_effect[0] == 'map':
            runtime_maps[blk][key] = side_effect[1]
        elif side_effect[0] == 'regional':
            _, reg, gname, rlabel, is_dotum, is_custom = side_effect
            regional_entries.append((base, sel, reg, gname, rlabel, key))
            if is_dotum:
                dotum_keys.add((base, sel))
            if is_custom:
                custom_keys.add((base, sel))

    # Write data/vocab/ivd-regional-fonts.tsv
    OUT_TSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_TSV.open('w', encoding='utf-8') as out:
        out.write('# IVD variation sequences implemented by native or regional Sans fonts\n')
        out.write('# Sources: Unicode IVD 2026-08-03, ids-input ivd-ids (CC0), Noto Sans CJK 2.004 (OFL 1.1), Dotum (OFL 1.1), Plangothic V2.9.5795 (OFL 1.1)\n')
        out.write('sequence\ttext\ttier\tfont\tregion\ttarget\tglyph\twitness\n')
        for row in tsv_rows:
            out.write('\t'.join(row) + '\n')

    # Retain existing chunk epochs during rebuild; remove obsolete shards below.
    OUT_DIR.mkdir(parents=True, exist_ok=True)

    # Build regional WOFF2 chunks grouped by base code point
    by_base: dict[int, list[tuple[int, int, str, str, str, str]]] = defaultdict(list)
    for item in regional_entries:
        by_base[item[0]].append(item)
    sorted_bases = sorted(by_base)
    chunk_files = []
    for i in range(0, len(sorted_bases), REGIONAL_CHUNK_BASES):
        bases = sorted_bases[i:i + REGIONAL_CHUNK_BASES]
        chunk_name = f'regional-{i // REGIONAL_CHUNK_BASES:02d}'
        chunk_items = [entry for b in bases for entry in by_base[b]]
        woff_entries = [(b, s, reg, gname) for b, s, reg, gname, _, _ in chunk_items]
        woff_path = OUT_DIR / f'{chunk_name}.woff2'
        build_regional_woff2(woff_path, faces, glyph_sets, woff_entries, copyright_text)
        chunk_files.append([chunk_name, bases[0], bases[-1]])
        for b, s, _reg, _gname, rlabel, key in chunk_items:
            blk = f'{b >> 10:02x}'
            kind = 'h' if (b, s) in custom_keys else 'd' if (b, s) in dotum_keys else 'r'
            runtime_maps[blk][key] = [kind, chunk_name, rlabel]

    # Write block-sharded runtime JSON maps
    for blk, entries in sorted(runtime_maps.items()):
        (OUT_DIR / f'map-{blk}.json').write_text(
            json.dumps(entries, ensure_ascii=False, separators=(',', ':')) + '\n',
            encoding='utf-8',
        )

    # Write index.json
    (OUT_DIR / 'index.json').write_text(json.dumps({
        'source': 'Noto Sans CJK 2.004 (SIL OFL 1.1) + Dotum (SIL OFL 1.1) + Plangothic V2.9.5795 (SIL OFL 1.1) via ids-input IVD same-glyph index (CC0)',
        'family': FAMILY,
        'files': chunk_files,
        'blocks': sorted(runtime_maps),
    }, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')

    expected_files = {'index.json', *(f'{name}.woff2' for name, _, _ in chunk_files),
                      *(f'map-{blk}.json' for blk in runtime_maps)}
    for old in [*OUT_DIR.glob('*.woff2'), *OUT_DIR.glob('*.json')]:
        if old.name not in expected_files:
            old.unlink()

    woff_bytes = sum(p.stat().st_size for p in OUT_DIR.glob('*.woff2'))
    json_bytes = sum(p.stat().st_size for p in OUT_DIR.glob('*.json'))
    print('Stats:', dict(sorted(stats.items())))
    print(f'TSV rows: {len(tsv_rows)} ({OUT_TSV.stat().st_size:,} bytes)')
    print(f'WOFF2 chunks: {len(chunk_files)} ({woff_bytes:,} bytes total)')
    print(f'JSON maps: {len(runtime_maps)} blocks ({json_bytes:,} bytes total)')


if __name__ == '__main__':
    main()
