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
witness says the sequence does: Noto draws its alias 交 E0101 with the Japanese crossing, while
GlyphWiki's Korean 交 E0104 crosses high. The editorial cut draws the Korean returning head in step 5; when no route
remains, the sequence is marked `x`, and the site draws it from the Serif figure. Two glyphs look
alike when their difference at 192 px, eroded twice, leaves fewer than 5 pixels: a moved stroke end
is gone, a stroke added, removed or joined is not.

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
    source_glyph: str | None = None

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
    0x6589: HookCut((0xE0101,),
        ((512, 567), (439, 599), (375, 637), (326, 681)),
        ((238, 681), (289, 623), (355, 574), (431, 533)),
        ((262, 681), (336, 681)), ((170, 598), (205, 560)), 0.65, 0.28, (10, 29),
        entry_controls=(((245, 658), (212, 622)), ((228, 578), (255, 602)), (326, 689))),
    0x658E: HookCut((0xE0101,),
        ((494, 588), (425, 619), (365, 656), (319, 700)),
        ((230, 700), (277, 643), (339, 596), (411, 556)),
        ((254, 700), (329, 700)), ((164, 620), (199, 582)), 0.65, 0.28, (10, 29),
        entry_controls=(((238, 678), (204, 643)), ((220, 600), (246, 623)), (319, 708))),
    0x6E08: HookCut((0xE0101,),
        ((639, 561), (590, 589), (546, 624), (506, 669)),
        ((424, 669), (467, 609), (516, 562), (571, 524)),
        ((444, 669), (514, 669)), ((368, 590), (400, 554)), 0.65, 0.28, (10, 29),
        entry_controls=(((430, 648), (402, 614)), ((420, 572), (442, 594)), (506, 677))),
    0x5264: HookCut((0xE0101,),
        ((331, 575), (288, 602), (247, 637), (210, 680)),
        ((130, 680), (172, 621), (217, 575), (266, 538)),
        ((150, 680), (218, 680)), ((78, 602), (110, 566)), 0.65, 0.28, (10, 29),
        entry_controls=(((136, 658), (110, 626)), ((128, 584), (150, 606)), (210, 688))),
    0x53C9: HookCut((0xE0100, 0xE0103),
        ((503, 239), (393, 351), (314, 491), (263, 653)),
        ((191, 632), (249, 455), (330, 306), (442, 187)),
        ((255, 634), (322, 609)), ((96, 434), (146, 382)), 0.45, 0.35),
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
    0x5065: HookCut((0xE0101, 0xE0104),
        ((359, 184), (340, 225), (324, 276), (312, 337)),
        ((254, 319), (272, 231), (296, 163), (326, 110)),
        ((286, 336), (338, 316)), ((224, 200), (268, 175)), 0.34, 0.4, (20, 18)),
    0x5EAD: HookCut((0xE0101, 0xE0104),
        ((347, 128), (321, 163), (299, 209), (283, 267)),
        ((227, 247), (248, 174), (275, 117), (309, 73)),
        ((266, 266), (318, 246)), ((186, 150), (229, 125)), 0.35, 0.4, (18, 20)),
    0x5EF6: HookCut((0xE0101,),
        ((217, 183), (186, 225), (160, 279), (140, 345)),
        ((80, 322), (107, 237), (141, 170), (182, 118)),
        ((120, 343), (176, 320)), ((35, 196), (82, 169)), 0.35, 0.4, (18, 22)),
    0x5EF7: HookCut((0xE0101, 0xE0104),
        ((206, 178), (173, 222), (146, 277), (126, 345)),
        ((67, 322), (94, 235), (129, 167), (171, 114)),
        ((106, 343), (162, 320)), ((32, 196), (79, 169)), 0.39, 0.4, (18, 22)),
    0x5EFA: HookCut((0xE0101, 0xE0104),
        ((203, 194), (176, 235), (154, 284), (136, 344)),
        ((76, 322), (101, 240), (133, 175), (171, 125)),
        ((114, 343), (170, 320)), ((35, 198), (82, 171)), 0.38, 0.4, (18, 22)),
    0x5EFB: HookCut((0xE0100, 0xE0103),
        ((203, 191), (174, 232), (150, 283), (132, 346)),
        ((72, 323), (97, 240), (130, 174), (169, 123)),
        ((112, 345), (168, 322)), ((32, 198), (79, 171)), 0.35, 0.4, (18, 22)),
    0x633A: HookCut((0xE0100, 0xE0103),
        ((431, 176), (410, 218), (393, 270), (380, 333)),
        ((322, 314), (341, 227), (366, 160), (396, 107)),
        ((354, 332), (406, 312)), ((282, 194), (327, 169)), 0.35, 0.4, (20, 18)),
    0x7B75: HookCut((0xE0100, 0xE0103, 0xE0104),
        ((223, 124), (191, 156), (166, 197), (146, 247)),
        ((88, 223), (113, 161), (144, 112), (181, 74)),
        ((126, 246), (180, 224)), ((40, 134), (84, 109)), 0.35, 0.4, (18, 20)),
    0x8171: HookCut((0xE0100, 0xE0102),
        ((443, 196), (426, 234), (413, 279), (402, 332)),
        ((351, 315), (368, 235), (390, 172), (416, 121)),
        ((375, 331), (424, 312)), ((323, 202), (366, 178)), 0.36, 0.4, (18, 16)),
    0x8247: HookCut((0xE0101, 0xE0103),
        ((502, 191), (487, 233), (475, 283), (465, 344)),
        ((412, 329), (427, 236), (448, 164), (474, 109)),
        ((436, 343), (485, 324)), ((376, 210), (419, 186)), 0.38, 0.4, (18, 16)),
    0x9375: HookCut((0xE0100, 0xE0103),
        ((475, 204), (462, 243), (450, 290), (441, 346)),
        ((389, 330), (403, 246), (422, 179), (445, 127)),
        ((411, 345), (460, 326)), ((356, 210), (399, 186)), 0.35, 0.4, (18, 16)),
    0x6268: HookCut((0xE0101, 0xE0105),
        ((546, 445), (512, 494), (484, 547), (461, 602)),
        ((397, 581), (432, 498), (476, 420), (529, 351)),
        ((438, 604), (504, 578)), ((356, 464), (411, 429)), 0.31, 0.4, (20, 20)),
    0x9771: HookCut((0xE0100, 0xE0106),
        ((625, 429), (592, 484), (566, 545), (546, 610)),
        ((484, 594), (514, 494), (555, 404), (608, 328)),
        ((524, 610), (588, 585)), ((458, 484), (510, 452)), 0.32, 0.4, (20, 20)),
    0x7526: HookCut((0xE0100, 0xE0102),
        ((211, 153), (188, 181), (168, 215), (152, 256)),
        ((98, 232), (120, 177), (147, 132), (178, 95)),
        ((128, 258), (190, 234)), ((40, 142), (92, 110)), 0.4, 0.4, (20, 18)),
    # 更 family returning-hook cuts (5 AJ1 variant glyphs + 8 base glyphs)
    0x66F4: HookCut((0xE0101, 0xE0103),
        ((397, 135), (360, 167), (328, 205), (302, 253)),
        ((237, 230), (267, 173), (302, 127), (345, 89)),
        ((277, 258), (344, 232)), ((174, 139), (241, 96)), 0.43, 0.4, (22, 19),
        source_glyph='cid62378'),
    0x4FBF: HookCut((0xE0101, 0xE0103),
        ((546, 134), (512, 164), (486, 199), (466, 239)),
        ((400, 219), (426, 166), (460, 120), (502, 82)),
        ((442, 242), (505, 218)), ((342, 132), (404, 91)), 0.43, 0.4, (21, 19),
        source_glyph='cid62083'),
    0x6897: HookCut((0xE0100, 0xE0103),
        ((584, 130), (551, 162), (524, 199), (505, 241)),
        ((439, 226), (464, 169), (498, 120), (540, 79)),
        ((482, 246), (543, 222)), ((383, 139), (443, 98)), 0.43, 0.4, (20, 19),
        source_glyph='cid61942'),
    0x786C: HookCut((0xE0101, 0xE0103),
        ((598, 140), (575, 166), (556, 195), (542, 227)),
        ((478, 212), (499, 164), (526, 122), (559, 86)),
        ((520, 232), (579, 208)), ((424, 127), (482, 87)), 0.43, 0.4, (19, 18),
        source_glyph='cid62557'),
    0x97AD: HookCut((0xE0100, 0xE0103),
        ((693, 131), (667, 164), (646, 202), (632, 244)),
        ((577, 232), (597, 169), (626, 115), (665, 70)),
        ((611, 249), (666, 225)), ((526, 147), (580, 107)), 0.43, 0.4, (18, 18),
        source_glyph='cid62048'),
    0x54FD: HookCut((0xE0100, 0xE0101),
        ((544, 128), (505, 161), (475, 200), (453, 245)),
        ((386, 226), (413, 169), (449, 122), (493, 82)),
        ((429, 246), (492, 221)), ((328, 137), (390, 95)), 0.43, 0.4, (21, 19)),
    0x5CFA: HookCut((0xE0100, 0xE0101),
        ((594, 146), (566, 175), (543, 208), (526, 244)),
        ((463, 225), (487, 174), (518, 130), (556, 92)),
        ((503, 249), (564, 224)), ((408, 138), (467, 97)), 0.43, 0.4, (20, 19)),
    0x7A09: HookCut((0xE0100, 0xE0101),
        ((596, 144), (561, 176), (534, 212), (516, 249)),
        ((458, 220), (480, 173), (512, 130), (553, 90)),
        ((493, 252), (554, 228)), ((403, 133), (462, 92)), 0.43, 0.4, (20, 19)),
    0x7CB3: HookCut((0xE0100, 0xE0101),
        ((575, 128), (540, 159), (513, 197), (493, 240)),
        ((428, 222), (454, 165), (488, 117), (529, 77)),
        ((470, 245), (531, 220)), ((373, 135), (432, 94)), 0.43, 0.4, (20, 19)),
    0x7D86: HookCut((0xE0100, 0xE0101),
        ((582, 131), (549, 163), (523, 200), (504, 242)),
        ((443, 227), (467, 170), (500, 121), (541, 80)),
        ((481, 247), (542, 222)), ((388, 140), (447, 99)), 0.43, 0.4, (20, 19)),
    0x8384: HookCut((0xE0100,),
        ((385, 92), (346, 112), (309, 136), (274, 165)),
        ((220, 128), (252, 99), (286, 75), (321, 53)),
        ((251, 170), (312, 152)), ((165, 64), (224, 34)), 0.43, 0.4, (20, 14)),
    0x9ABE: HookCut((0xE0100, 0xE0101),
        ((642, 148), (620, 176), (601, 207), (587, 242)),
        ((527, 228), (548, 176), (575, 131), (609, 92)),
        ((566, 247), (622, 223)), ((475, 143), (530, 103)), 0.43, 0.4, (18, 18)),
    0x9BC1: HookCut((0xE0100, 0xE0101),
        ((625, 135), (596, 165), (573, 199), (556, 238)),
        ((493, 223), (517, 168), (548, 120), (587, 80)),
        ((534, 241), (592, 216)), ((440, 136), (497, 95)), 0.43, 0.4, (19, 19)),
    # 廴 returning-hook cut (誕)
    0x8A95: HookCut((0xE0101, 0xE0105),
        ((466, 178), (446, 220), (429, 272), (417, 337)),
        ((360, 319), (378, 228), (402, 158), (432, 105)),
        ((391, 336), (443, 316)), ((329, 200), (373, 175)), 0.34, 0.4, (20, 18)),
    # 又 returning-hook cuts (隻, 雙): inner_t=1.0 retains 100% of Noto Sans's untouched inner curve
    0x96BB: HookCut((0xE0101, 0xE0103),
        ((509, 72), (433, 101), (369, 137), (322, 180)),
        ((247, 164), (292, 116), (350, 76), (417, 43)),
        ((264, 180), (322, 180)), ((186, 98), (224, 62)), 1.0, 0.294495, (10, 29),
        entry_controls=(((250, 152), (224, 120)), ((253.01, 78.79), (275.02, 101.42)), (322, 180))),
    0x96D9: HookCut((0xE0101, 0xE0102),
        ((511, 91), (427, 126), (357, 171), (307, 224)),
        ((228, 203), (278, 145), (342, 97), (416, 56)),
        ((248, 224), (307, 224)), ((168, 134), (208, 96)), 1.0, 0.271545, (10, 29),
        entry_controls=(((234, 194), (206, 158)), ((234.62, 112.81), (256.33, 135.51)), (307, 224))),
}


def hook_glyph_name(base: int) -> str:
    return 'noto-cut-hook' if base == 0x4E08 else f'noto-cut-hook-{base:04X}'


# 3-stroke 艹 -> 4-stroke split 艹 (十十) cuts for Korean IVD variants that
# otherwise fall back to Dotum. Excludes 廿/䒑 bases (暵 0x66B5, 茲 0x8332, 菫 0x83EB).
GRASS_CUT_EXCLUDED = frozenset({0x66B5, 0x8332, 0x83EB})
GRASS_CUT_COMPOUNDS = frozenset({0x5854, 0x60F9, 0x614C, 0x6479})


def is_grass_cut_base(base: int) -> bool:
    return (0x8279 <= base <= 0x864C or base in GRASS_CUT_COMPOUNDS) and base not in GRASS_CUT_EXCLUDED


def grass_glyph_name(base: int) -> str:
    return f'noto-cut-grass-{base:04X}'


# Verified native Noto Sans CJK regional faces ('H'=HK, 'T'=TC, 'G'=SC) for
# Korean IVD variants whose KR glyph in Noto Sans matches JP but whose exact
# traditional/variant form already exists natively in another Noto Sans region.
NOTO_REGIONAL_KR_OVERRIDES: dict[int, str] = {
    0x4F7E: 'H', 0x5AB5: 'H', 0x5BD7: 'H', 0x5DCD: 'H', 0x6050: 'H',
    0x620E: 'H', 0x6460: 'H', 0x651D: 'H', 0x66B5: 'H', 0x6B72: 'H',
    0x6F51: 'H', 0x74A3: 'H', 0x7A19: 'H', 0x807E: 'H',
    0x80AD: 'H', 0x80BA: 'H', 0x8353: 'H', 0x83EB: 'H', 0x885B: 'H',
    0x8F2F: 'H', 0x9041: 'H', 0x990C: 'H', 0x9ABF: 'H', 0x9B4D: 'H',
    0x9F22: 'H',
    0x7247: 'T', 0x8332: 'T',
    0x6998: 'G', 0x90E2: 'G',
}

# Verified 4-stroke split 艹 (十十) cuts for IVD sequences that were previously
# marked looks-plain (missing from Dotum) or inverted with their 3-stroke sibling:
# 62 KR looks-plain sequences + 6 inverted E0101 (KS) sequences.
GRASS_EXPLICIT_CUTS: dict[int, tuple[int, ...]] = {
    # 6 inverted SC/JP pairs where E0101 (KS) is 4-stroke 十十 and E0100 is 3-stroke 艹
    0x44C6: (0xE0101,), 0x44C7: (0xE0101,), 0x44E1: (0xE0101,),
    0x7479: (0xE0101,), 0x8372: (0xE0101,), 0x8480: (0xE0101,),
    # 62 KR looks-plain 4-stroke 十十 sequences (absent from Dotum)
    0x453C: (0xE0101,), 0x454C: (0xE0101,), 0x457A: (0xE0102,),
    0x827B: (0xE0102,), 0x827D: (0xE0102,), 0x827F: (0xE0102,),
    0x8280: (0xE0102,), 0x8283: (0xE0102,), 0x8284: (0xE0102,),
    0x8287: (0xE0102,), 0x8289: (0xE0102,), 0x8291: (0xE0102,),
    0x8293: (0xE0102,), 0x829B: (0xE0102,), 0x82A4: (0xE0102,),
    0x82B4: (0xE0102,), 0x82BA: (0xE0102,), 0x82D0: (0xE0102,),
    0x82D9: (0xE0102,), 0x82E2: (0xE0102,),
    0x82E4: (0xE0102,), 0x82E8: (0xE0102,), 0x82ED: (0xE0102,),
    0x82EF: (0xE0102,), 0x82F6: (0xE0102,), 0x82F7: (0xE0102,),
    0x8306: (0xE0102,), 0x8307: (0xE0102,),
    0x8316: (0xE0102,), 0x8318: (0xE0102,), 0x831E: (0xE0102,),
    0x831F: (0xE0102,), 0x8322: (0xE0102,), 0x8324: (0xE0101,),
    0x8325: (0xE0100,), 0x832C: (0xE0102,),
    0x8337: (0xE0102,), 0x8344: (0xE0103,), 0x8345: (0xE0103,),
    0x834D: (0xE0102,), 0x8354: (0xE0102,), 0x8356: (0xE0102,),
    0x8357: (0xE0102,), 0x8370: (0xE0102,), 0x837C: (0xE0102,),
    0x8394: (0xE0102,), 0x83A7: (0xE0102,), 0x83FB: (0xE0102,),
    0x8413: (0xE0102,), 0x8436: (0xE0101,), 0x8464: (0xE0102,),
    0x8495: (0xE0102,), 0x84A6: (0xE0102,), 0x8512: (0xE0101,),
    0x8548: (0xE0103,), 0x856C: (0xE0101,), 0x85B5: (0xE0101,),
    0x85DF: (0xE0102,), 0x85E1: (0xE0102,), 0x8624: (0xE0102,),
    0x8640: (0xE0102,), 0x8646: (0xE0102,),
}

# 4-stroke 十十 -> 3-stroke 艹 joins for the 4 bases whose Noto Sans JP glyph is
# already natively 4-stroke 十十 (艼 0x827C, 苖 0x82D6, 苼 0x82FC, 茦 0x8326).
GRASS_JOIN_CUTS: dict[int, tuple[int, ...]] = {
    0x827C: (0xE0100,), 0x82D6: (0xE0100,), 0x82FC: (0xE0101,), 0x8326: (0xE0100,),
}


def grass_join_glyph_name(base: int) -> str:
    return f'noto-cut-grass-join-{base:04X}'


# Counterparts whose exact form is already drawn natively by Noto Sans JP:
# - 6 inverted 3-stroke 艹 E0100 counterparts (44C6, 44C7, 44E1, 7479, 8372, 8480)
# - 4 already-4-stroke 十十 counterparts (827C E0101, 82D6 E0101, 82FC E0100, 8326 E0101)
# - 1 hookless 更 counterpart (7CB3 E0102, whose E0100/E0101 siblings get a returning-hook cut)
# - 3 no-dot 者 counterparts (556B E0100, 743D E0101, 876B E0101, whose 者 siblings get native dot cuts)
GRASS_PLAIN_JP_OVERRIDES: dict[int, tuple[int, ...]] = {
    0x44C6: (0xE0100,), 0x44C7: (0xE0100,), 0x44E1: (0xE0100,),
    0x7479: (0xE0100,), 0x8372: (0xE0100,), 0x8480: (0xE0100,),
    0x827C: (0xE0101,), 0x82D6: (0xE0101,), 0x82FC: (0xE0100,), 0x8326: (0xE0101,),
    0x7CB3: (0xE0102,),
    0x556B: (0xE0100,), 0x743D: (0xE0101,), 0x876B: (0xE0101,),
    0x3B36: (0xE0101,),
    0x477C: (0xE0101,),
    0x52C2: (0xE0101,),
    0x57E5: (0xE0101,),
    0x5CFC: (0xE0101,),
    0x6721: (0xE0100,),
    0x7883: (0xE0101,),
    0x7970: (0xE0103,),
    0x8F24: (0xE0100,),
    0x270F0: (0xE0102,),
    0x291D5: (0xE0101,),
}

# Dotted 者 cuts for left-right 者 bases whose Noto Sans JP glyph lacks the dot
# (keeps each base's left radical verbatim and transplants Noto Sans JP's native 者 from U+FA22 諸).
ZHE_DOT_CUTS: dict[int, tuple[tuple[int, ...], int]] = {
    0x556B: ((0xE0101,), -16),  # 啫 (MSARG:ME_556B_001)
    0x743D: ((0xE0100,), -12),  # 琽 (Hanyo-Denshi:IP743D)
    0x876B: ((0xE0100,), -2),   # 蝫 (Hanyo-Denshi:IP876B)
}


def zhe_dot_glyph_name(base: int) -> str:
    return f'noto-cut-zhe-{base:04X}'


# Native Noto Sans 靑 (円) cuts derived from Noto Sans JP 青 (月) by converting the two
# stacked horizontal chambers of 月 into the two side-by-side upper chambers + single bar of 円.
QING_YUAN_CUTS: dict[int, tuple[int, ...]] = {
    0x477C: (0xE0100,),
    0x57E5: (0xE0100,),
    0x7883: (0xE0100,),
    0x8F24: (0xE0101,),
    0x291D5: (0xE0100,),
}


def qing_yuan_glyph_name(base: int) -> str:
    return f'noto-cut-qing-yuan-{base:04X}'


# Native Noto Sans 吿 (piercing 牛, disconnected from 口, matching native JP 悎 608E's
# 22-unit gap above 口) cuts derived from Noto Sans JP non-piercing 告.
GAO_PIERCING_CUTS: dict[int, tuple[int, ...]] = {
    0x3B36: (0xE0100,),
    0x52C2: (0xE0100,),
    0x5CFC: (0xE0100,),
    0x7970: (0xE0100,),
}

# Native Noto Sans non-piercing 告 cuts derived from Noto Sans JP piercing 吿 (悎 608E).
GAO_NONPIERCING_CUTS: dict[int, tuple[int, ...]] = {
    0x608E: (0xE0102,),
}


def gao_piercing_glyph_name(base: int) -> str:
    return f'noto-cut-gao-{base:04X}'

# Custom Noto Sans outline cuts for the 3 KR variants absent from all Noto regions:
# 淏 (U+6DCF E0102): 天 -> 夭 top sweep; 犳 (U+72B3 E0100): 勺 dot -> horizontal bar;
# 窬 (U+7AAC E0103): keep JP 巜 while replacing 兪's 人 roof with Noto Sans HK's 入 roof.
MISC_NOTO_CUTS: dict[int, tuple[int, ...]] = {
    0x5910: (0xE0103,),
    0x6721: (0xE0101,),
    0x6DCF: (0xE0102,),
    0x72B3: (0xE0100,),
    0x7AAC: (0xE0103,),
    0x270F0: (0xE0103,),
}


def misc_glyph_name(base: int) -> str:
    return f'noto-cut-misc-{base:04X}'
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


def hook_entry(cut: HookCut, connected: bool | None = None):
    """Retain exact lower cubics and join the branch along the inner tangent."""
    _, outer_lower = splitCubicAtT(*cut.outer, cut.outer_t)
    left, right = cut.head
    tip, heel = cut.terminal
    notch = outer_lower[0]
    if connected is None:
        connected = cut.inner[-1][1] == cut.outer[0][1]
    if connected and cut.inner_t >= 1.0 and cut.entry_controls is not None:
        # Retain 100% of the source inner cubic untouched and start the returning
        # arm directly at the bar bottom, burying only a rectangular cap inside the bar.
        top_controls, bottom_controls, _ = cut.entry_controls
        bar_y = left[1]
        return [
            ('curveTo', cut.inner[1:]),
            ('lineTo', ((cut.inner[-1][0], bar_y + 30),)),
            ('lineTo', ((left[0], bar_y + 30),)),
            ('lineTo', (left,)),
            ('curveTo', (*top_controls, tip)), ('lineTo', (heel,)),
            ('curveTo', (*bottom_controls, notch)),
            ('curveTo', outer_lower[1:]),
        ]
    inner_lower, _ = splitCubicAtT(*cut.inner, cut.inner_t)
    join = inner_lower[-1]
    tangent = tuple(join[i] + 0.3 * (join[i] - inner_lower[-2][i]) for i in (0, 1))
    shoulder = cut.shoulder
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
    replacement = hook_entry(cut, connected=(ic != oc))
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


def find_grass_cut_box(recording: RecordingPen) -> tuple[int, int, int, int] | None:
    """Locate the central gap rectangle inside a 3-stroke 艹 horizontal bar."""
    contours = []
    for op in recording.value:
        if op[0] == 'moveTo':
            contours.append([])
        contours[-1].append(op)
    h_segs = []
    for c in contours:
        pts = [p for _, ps in c for p in ps]
        c_xmin = min(p[0] for p in pts)
        c_xmax = max(p[0] for p in pts)
        segs = []
        cur = start = None
        for op, ps in c:
            if op == 'moveTo':
                cur = start = ps[0]
            elif op == 'lineTo':
                p = ps[0]
                segs.append((cur, p))
                cur = p
            elif op == 'curveTo':
                cur = ps[-1]
            elif op == 'closePath':
                if cur != start:
                    segs.append((cur, start))
        for (x0, y0), (x1, y1) in segs:
            if abs(y0 - y1) <= 2 and y0 >= 580 and abs(x1 - x0) >= 60:
                h_segs.append((min(x0, x1), max(x0, x1), (y0 + y1) / 2, c_xmin, c_xmax))
    best = None
    for ax0, ax1, ay, _axmin, _axmax in h_segs:
        for bx0, bx1, by, bxmin, bxmax in h_segs:
            if by <= ay:
                continue
            th = by - ay
            if not (40 <= th <= 95):
                continue
            ox0, ox1 = max(ax0, bx0), min(ax1, bx1)
            if ox1 - ox0 < 60:
                continue
            # Require the top bar's outer contour to extend strictly beyond both sides
            # of the bridge (rejecting outer arms of already-split 4-stroke 十十).
            if (abs(ax0 - bx0) < 40 and abs(ax1 - bx1) < 40
                    and ox0 > 200 and ox1 < 850
                    and bxmin < ox0 - 50 and bxmax > ox1 + 50):
                score = (by, ox1 - ox0)
                if best is None or score > best[0]:
                    best = (score, ox0, ox1, ay, by)
    if best is None:
        return None
    _, ox0, ox1, y0, y1 = best
    mid = (ox0 + ox1) / 2
    gap = max(38, min(54, round(0.20 * (ox1 - ox0))))
    return (round(mid - gap / 2), round(y0 - 2), round(mid + gap / 2), round(y1 + 2))


def join_grass_outline(recording: RecordingPen) -> tuple[int, int, int, int]:
    """Join an already-split 4-stroke 十十 top radical into a 3-stroke 艹 bar."""
    contours = []
    for op in recording.value:
        if op[0] == 'moveTo':
            contours.append([])
        contours[-1].append(op)
    left_i = right_i = None
    left_box = right_box = None
    for ci, c in enumerate(contours):
        pts = [p for _, ps in c for p in ps]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        if y1 > 740 and y0 > 450:
            if x1 < 515 and x0 < 200:
                left_i, left_box = ci, (x0, x1, y0, y1)
            elif x0 > 485 and x1 > 800:
                right_i, right_box = ci, (x0, x1, y0, y1)
    if left_i is None or right_i is None:
        raise ValueError('Could not locate left/right 十 contours for 3-stroke 艹 join')

    def inner_bar_ys(c, target_x):
        ys = []
        cur = start = None
        for op, ps in c:
            if op == 'moveTo':
                cur = start = ps[0]
            elif op == 'lineTo':
                p = ps[0]
                if abs(cur[0] - target_x) <= 6 and abs(p[0] - target_x) <= 6 and abs(p[1] - cur[1]) >= 40:
                    ys.append((min(cur[1], p[1]), max(cur[1], p[1])))
                cur = p
            elif op == 'curveTo':
                cur = ps[-1]
            elif op == 'closePath':
                if cur != start and abs(cur[0] - target_x) <= 6 and abs(start[0] - target_x) <= 6 and abs(start[1] - cur[1]) >= 40:
                    ys.append((min(cur[1], start[1]), max(cur[1], start[1])))
        if not ys:
            raise ValueError('Could not locate inner horizontal crossbar edge')
        return max(ys, key=lambda pair: pair[1])

    ly0, ly1 = inner_bar_ys(contours[left_i], left_box[1])
    ry0, ry1 = inner_bar_ys(contours[right_i], right_box[0])
    by0, by1 = round((ly0 + ry0) / 2), round((ly1 + ry1) / 2)
    bx0, bx1 = round(left_box[1] - 15), round(right_box[0] + 15)

    merged = pathops.Path()
    for ci in (left_i, right_i):
        rp = RecordingPen()
        rp.value = contours[ci]
        rp.replay(merged.getPen())
    bridge = pathops.Path()
    bp = bridge.getPen()
    bp.moveTo((bx0, by0))
    bp.lineTo((bx1, by0))
    bp.lineTo((bx1, by1))
    bp.lineTo((bx0, by1))
    bp.closePath()
    res = RecordingPen()
    pathops.union([merged, bridge], res)
    unaffected = [c for ci, c in enumerate(contours) if ci not in (left_i, right_i)]
    recording.value = [op for c in unaffected for op in c] + res.value
    return (bx0, by0, bx1, by1)


def cut_grass_outline(recording: RecordingPen) -> tuple[int, int, int, int]:
    """Split a 3-stroke 艹 horizontal bar into two 4-stroke 十 halves."""
    box = find_grass_cut_box(recording)
    if box is None:
        raise ValueError('No 3-stroke 艹 inner bridge found in Noto Sans CJK source')
    x0, y0, x1, y1 = box
    contours = []
    for op in recording.value:
        if op[0] == 'moveTo':
            contours.append([])
        contours[-1].append(op)
    cutter = pathops.Path()
    cp_pen = cutter.getPen()
    cp_pen.moveTo((x0, y0))
    cp_pen.lineTo((x1, y0))
    cp_pen.lineTo((x1, y1))
    cp_pen.lineTo((x0, y1))
    cp_pen.closePath()
    affected = pathops.Path()
    unaffected = []
    hits = 0
    for c in contours:
        pts = [p for _, ps in c for p in ps]
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if max(xs) >= x0 and min(xs) <= x1 and max(ys) >= y0 and min(ys) <= y1:
            hits += 1
            rp = RecordingPen()
            rp.value = c
            rp.replay(affected.getPen())
        else:
            unaffected.append(c)
    if hits < 1:
        raise ValueError('Grass cut box did not intersect any contour')
    res = RecordingPen()
    pathops.difference([affected], [cutter], res)
    recording.value = [op for c in unaffected for op in c] + res.value
    return box


def cut_misc_outline(base: int, recording: RecordingPen, hk_glyphs=None, hk_cmap=None,
                     tc_glyphs=None, tc_cmap=None) -> None:
    """Apply targeted Noto Sans outline cuts for 淏 (天->夭), 犳 (勺 丶->一), and 窬 (人->入)."""
    contours = []
    for op in recording.value:
        if op[0] == 'moveTo':
            contours.append([])
        contours[-1].append(op)
    if base == 0x72B3:
        # Replace the isolated dot contour inside 勺 (x=[475,726], y=[198,460]) with a
        # horizontal Noto Sans bar (64u stroke height).
        replaced = False
        for ci, c in enumerate(contours):
            pts = [p for _, ps in c for p in ps]
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            if 450 <= min(xs) and max(xs) <= 760 and 180 <= min(ys) and max(ys) <= 480:
                contours[ci] = [
                    ('moveTo', ((472, 362),)),
                    ('lineTo', ((472, 298),)),
                    ('lineTo', ((756, 298),)),
                    ('lineTo', ((756, 362),)),
                    ('closePath', ()),
                ]
                replaced = True
                break
        if not replaced:
            raise ValueError('Could not locate 勺 dot contour in Noto Sans CJK 犳')
    elif base == 0x6DCF:
        # Replace the flat top bar of 天 in 淏 (x=[341,915], y=[314,379]) with a slanted
        # 夭 top sweep matching Noto Sans 笑/沃.
        replaced = False
        for ci, c in enumerate(contours):
            if len(c) == 20 and c[13] == ('lineTo', ((915, 314),)) and c[15] == ('lineTo', ((341, 379),)):
                c[13:18] = [
                    ('curveTo', ((742, 323), (822, 336), (886, 353))),
                    ('lineTo', ((846, 408),)),
                    ('curveTo', ((722, 372), (512, 352), (336, 344))),
                    ('curveTo', ((342, 329), (347, 305), (347, 290))),
                    ('curveTo', ((428, 294), (508, 300), (586, 308))),
                ]
                replaced = True
                break
        if not replaced:
            raise ValueError('Could not locate 天 top bar in Noto Sans CJK 淏')
    elif base == 0x7AAC:
        # Replace JP 窬's isolated 人 roof contour (y=[301,544]) with HK 窬's native 入 roof
        # contour shifted down -24u so it sits cleanly under JP 穴 while keeping JP 巜 intact.
        hk_rec = RecordingPen()
        hk_glyphs[hk_cmap[0x7AAC]].draw(hk_rec)
        hk_contours = []
        for op in hk_rec.value:
            if op[0] == 'moveTo':
                hk_contours.append([])
            hk_contours[-1].append(op)
        ru_roof = None
        for c in hk_contours:
            pts = [p for _, ps in c for p in ps]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if 580 <= max(ys) <= 640 and 280 <= min(ys) <= 360 and (max(xs) - min(xs)) > 800:
                ru_roof = [(op, tuple((pt[0], pt[1] - 24) for pt in ps)) for op, ps in c]
                break
        if ru_roof is None:
            raise ValueError('Could not locate 入 roof contour in Noto Sans CJK HK 窬')
        replaced = False
        for ci, c in enumerate(contours):
            pts = [p for _, ps in c for p in ps]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if 520 <= max(ys) <= 570 and 280 <= min(ys) <= 340 and (max(xs) - min(xs)) > 800:
                contours[ci] = ru_roof
                replaced = True
                break
        if not replaced:
            raise ValueError('Could not locate 人 roof contour in Noto Sans CJK JP 窬')
    elif base == 0x5910:
        # 夐 (U+5910 E0103, TC): separate 目 bottom bar at y=206, shift native 丿 down-right
        # (+75, -22) flush into 目, and extend native ㇏ up-left across 丿 for crossing 夊.
        c3, c4 = contours[3], contours[4]
        c3_upper = [c3[0], c3[1], ('lineTo', ((819, 206),)), *c3[19:]]
        dx, dy = 75, -22
        def sh(pt):
            return (pt[0] + dx, pt[1] + dy)
        def sh_op(op):
            return (op[0], tuple(sh(p) for p in op[1]))
        need_y = max(6, 212 - (206 + dy))
        top_l = (round(350 + dx + 1.51 * need_y), 212)
        top_r = (round(449 + dx + 1.15 * need_y), 212)
        pie = [
            ('moveTo', (top_l,)),
            ('lineTo', (sh((350, 206)),)),
            sh_op(c3[3]),
            sh_op(c3[4]),
            sh_op(c3[5]),
            ('curveTo', (sh((310, 118)), sh((360, 144)), sh((400, 169)))),
            sh_op(c3[17]),
            ('lineTo', (top_r,)),
            ('closePath', ()),
        ]
        body = [
            ('moveTo', ((256, 166),)),
            ('lineTo', ((206, 135),)),
            ('lineTo', ((263, 94),)),
            *c3[6:16],
            ('lineTo', ((min(650, 385 + dx), 169),)),
            ('lineTo', ((min(650, 325 + dx), 124),)),
            ('lineTo', ((665, 124),)),
            c4[4],
            c4[1],
            ('closePath', ()),
        ]
        p = pathops.Path()
        for c in (c3_upper, pie, body):
            pen = p.getPen()
            for op, pts in c:
                getattr(pen, op)(*pts)
        p = pathops.simplify(p, fix_winding=True)
        u_rec = RecordingPen()
        p.draw(u_rec)
        u_contours = []
        for op in u_rec.value:
            if op[0] == 'moveTo':
                u_contours.append([])
            u_contours[-1].append(op)
        contours = [c for i, c in enumerate(contours) if i not in (3, 4)] + u_contours
    elif base == 0x6721:
        # 朡 (U+6721 E0101, JP): keep JP flat 月 + upper 㚇, shift JP's unbroken native 丿
        # down-right (+35, -24), and union with TC 朡's native ㇇+㇏ body (crossing head
        # trimmed to 5% along its exact native cubics) for clean clearance below 八.
        if tc_glyphs is None or tc_cmap is None:
            raise ValueError('朡 cut requires Noto Sans CJK TC glyph set')
        tc_rec = RecordingPen()
        tc_glyphs[tc_cmap[0x6721]].draw(tc_rec)
        tc_contours = []
        for op in tc_rec.value:
            if op[0] == 'moveTo':
                tc_contours.append([])
            tc_contours[-1].append(op)
        sui_tc = [
            c for c in tc_contours
            if min(p[0] for _, ps in c for p in ps) >= 350
            and min(p[1] for _, ps in c for p in ps) < 250
        ]
        jp_zhi = [
            c for c in contours
            if min(p[0] for _, ps in c for p in ps) >= 350
            and min(p[1] for _, ps in c for p in ps) < 250
        ]
        if len(sui_tc) != 2 or not jp_zhi:
            raise ValueError('Could not locate native 夊/夂 contours for 朡')
        tc_c1, tc_c2 = sui_tc[0], sui_tc[1]
        jp_c7 = jp_zhi[0]
        dx, dy, head_frac = 35, -24, 0.05
        def sh(pt):
            return (pt[0] + dx, pt[1] + dy)
        def sh_op(op):
            return (op[0], tuple(sh(p) for p in op[1]))
        pie = [
            ('moveTo', (sh((595, 383)),)),
            sh_op(jp_c7[1]),
            sh_op(jp_c7[2]),
            sh_op(jp_c7[3]),
            ('curveTo', (sh((548, 224)), sh((585, 260)), sh((615, 296)))),
            sh_op(jp_c7[15]),
            ('closePath', ()),
        ]
        top_pt = (round(506 + head_frac * (486 - 506)), round(268 + head_frac * (308 - 268)))
        _, bot_part = splitCubicAtT((425, 289), (436, 266), (447, 243), (460, 222), 1.0 - head_frac)
        body = [
            ('moveTo', ((506, 268),)),
            ('lineTo', (top_pt,)),
            ('lineTo', (bot_part[0],)),
            ('curveTo', bot_part[1:]),
            ('lineTo', ((496, 170),)),
            *tc_c1[8:18],
            ('lineTo', ((580 + dx, 302),)),
            ('lineTo', ((530 + dx, 244),)),
            ('lineTo', ((791, 244),)),
            tc_c2[1],
            tc_c2[2],
            ('closePath', ()),
        ]
        p = pathops.Path()
        for c in (pie, body):
            pen = p.getPen()
            for op, pts in c:
                getattr(pen, op)(*pts)
        p = pathops.simplify(p, fix_winding=True)
        u_rec = RecordingPen()
        p.draw(u_rec)
        u_contours = []
        for op in u_rec.value:
            if op[0] == 'moveTo':
                u_contours.append([])
            u_contours[-1].append(op)
        contours = [
            c for c in contours
            if not (
                min(p[0] for _, ps in c for p in ps) >= 350
                and min(p[1] for _, ps in c for p in ps) < 250
            )
        ] + u_contours
    elif base == 0x270F0:
        # 𧃰 (U+270F0 E0103, MSARG:ME_270F0_001, TC): compose native Noto Sans crossing 夊
        # from JP 𧃰's unbroken native 丿 shifted down-right (+35, -20) and TC 夔's (U+5914)
        # native ㇇+㇏ body (crossing head trimmed to 45% along its exact native cubics) so
        # 丿 retreats down-right to match the Serif E0103 skeleton while leaving clean room below 八.
        if tc_glyphs is None or tc_cmap is None:
            raise ValueError('𧃰 cut requires Noto Sans CJK TC glyph set')
        tc_rec = RecordingPen()
        tc_glyphs[tc_cmap[0x5914]].draw(tc_rec)
        tc_contours = []
        for op in tc_rec.value:
            if op[0] == 'moveTo':
                tc_contours.append([])
            tc_contours[-1].append(op)
        sui_contours = [c for c in tc_contours if min(p[1] for _, ps in c for p in ps) < 150]
        jp_zhi = [c for c in contours if min(p[1] for _, ps in c for p in ps) < 150]
        if len(sui_contours) != 2 or not jp_zhi:
            raise ValueError('Could not locate native 夊/夂 contours for 𧃰')
        c9, c10 = sui_contours[0], sui_contours[1]
        jp_c9 = jp_zhi[0]
        dx, dy = 35, -20
        pie = [
            (op, tuple((p[0] + dx, p[1] + dy) for p in pts))
            for op, pts in [
                ('moveTo', ((413, 266),)),
                jp_c9[1],
                jp_c9[2],
                jp_c9[3],
                ('curveTo', ((347, 139), (390, 169), (425, 197))),
                jp_c9[15],
                ('closePath', ()),
            ]
        ]
        top_part, _ = splitCubicAtT((302, 178), (292, 187), (283, 197), (275, 207), 0.45)
        _, bot_part = splitCubicAtT((217, 182), (227, 170), (237, 159), (248, 148), 0.55)
        body = [
            ('moveTo', ((302, 178),)),
            ('curveTo', top_part[1:]),
            ('lineTo', (bot_part[0],)),
            ('curveTo', bot_part[1:]),
            ('lineTo', ((289, 111),)),
            *c9[8:18],
            ('lineTo', ((440, 204),)),
            ('lineTo', ((380, 152),)),
            ('lineTo', ((659, 152),)),
            c10[4],
            c10[1],
            ('closePath', ()),
        ]
        p = pathops.Path()
        for c in (pie, body):
            pen = p.getPen()
            for op, pts in c:
                getattr(pen, op)(*pts)
        p = pathops.simplify(p, fix_winding=True)
        u_rec = RecordingPen()
        p.draw(u_rec)
        u_contours = []
        for op in u_rec.value:
            if op[0] == 'moveTo':
                u_contours.append([])
            u_contours[-1].append(op)
        contours = [c for c in contours if min(p[1] for _, ps in c for p in ps) >= 150] + u_contours
    else:
        raise ValueError(f'Unsupported misc cut U+{base:04X}')
    recording.value = [op for c in contours for op in c]


def cut_qing_yuan_outline(recording: RecordingPen) -> None:
    """Convert Noto Sans JP 青's 月 (two stacked horizontal chambers) into 靑's 円
    (two side-by-side upper chambers above a single native-thickness horizontal bar)."""
    contours = []
    for op in recording.value:
        if op[0] == 'moveTo':
            contours.append([])
        contours[-1].append(op)
    rects = []
    for ci, c in enumerate(contours):
        if len(c) == 5 and all(op in ('moveTo', 'lineTo', 'closePath') for op, _ in c):
            pts = [p for _, ps in c for p in ps]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if max(ys) < 400 and (max(xs) - min(xs)) > 200:
                rects.append((ci, min(xs), max(xs), min(ys), max(ys)))
    pair = None
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            if abs(rects[i][1] - rects[j][1]) <= 2 and abs(rects[i][2] - rects[j][2]) <= 2:
                pair = sorted([rects[i], rects[j]], key=lambda r: r[3])
                break
        if pair:
            break
    if pair is None:
        raise ValueError('Could not locate stacked 月 chambers for 靑 (円) cut')
    bot_i, x0, x1, y_b0, y_b1 = pair[0]
    top_i, _, _, y_t0, y_t1 = pair[1]
    outer_i = None
    for ci, c in enumerate(contours):
        if ci in (bot_i, top_i):
            continue
        pts = [p for _, ps in c for p in ps]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        if min(xs) < x0 and max(xs) > x1 and max(ys) > y_t1 and min(ys) < y_b0:
            outer_i = ci
            break
    if outer_i is None:
        raise ValueError('Could not locate enclosing 月 contour for 靑 (円) cut')
    bar_h = y_t0 - y_b1
    outer_pts = [p for _, ps in contours[outer_i] for p in ps]
    stem_w = x0 - min(p[0] for p in outer_pts)
    mid_bar_w = round(stem_w * 0.90)
    y_ch_bot = round(y_b1 - 14)
    y_bar_bot = y_ch_bot - bar_h
    cx = (x0 + x1) / 2.0
    lx1 = round(cx - mid_bar_w / 2.0)
    rx0 = round(cx + mid_bar_w / 2.0)
    orig_pts = [p for _, ps in contours[top_i] for p in ps]
    area = sum(
        orig_pts[k][0] * orig_pts[(k + 1) % len(orig_pts)][1]
        - orig_pts[(k + 1) % len(orig_pts)][0] * orig_pts[k][1]
        for k in range(len(orig_pts))
    )
    def make_rect(ax: int, bx: int, ay: int, by: int):
        pts = [(ax, ay), (bx, ay), (bx, by), (ax, by)] if area > 0 else [(ax, ay), (ax, by), (bx, by), (bx, ay)]
        return [
            ('moveTo', (pts[0],)),
            ('lineTo', (pts[1],)),
            ('lineTo', (pts[2],)),
            ('lineTo', (pts[3],)),
            ('closePath', ()),
        ]
    new_outer = []
    for op, pts in contours[outer_i]:
        new_pts = []
        for p in pts:
            if (x0 - 2 <= p[0] <= x1 + 2) and (y_b0 - bar_h - 20 <= p[1] <= y_b0 - 5):
                new_pts.append((p[0], y_bar_bot))
            else:
                new_pts.append(p)
        new_outer.append((op, tuple(new_pts)))
    contours[outer_i] = new_outer
    contours[top_i] = make_rect(x0, lx1, y_ch_bot, y_t1)
    contours[bot_i] = make_rect(rx0, x1, y_ch_bot, y_t1)
    recording.value = [op for c in contours for op in c]


def cut_gao_piercing_outline(recording: RecordingPen) -> None:
    """Extend 告's vertical stem below the horizontal bar while keeping a native 22-unit
    gap above 口 (Form 2: piercing 牛, disconnected from 口 — matching native JP 悎 608E)."""
    contours = []
    for op in recording.value:
        if op[0] == 'moveTo':
            contours.append([])
        contours[-1].append(op)
    kou_hole = None
    for c in contours:
        if len(c) == 5 and all(op in ('moveTo', 'lineTo', 'closePath') for op, _ in c):
            pts = [p for _, ps in c for p in ps]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if 10 <= min(ys) <= 80 and 180 <= max(ys) <= 260 and (max(xs) - min(xs)) >= 200:
                kou_hole = (min(xs), max(xs), min(ys), max(ys))
                break
    if kou_hole is None:
        raise ValueError('Could not locate 口 hole for 吿 piercing cut')
    kx0, kx1, _ky0, _ky1 = kou_hole
    kou_top = None
    for c in contours:
        pts = [p for _, ps in c for p in ps]
        xs, ys = [p[0] for p in pts], [p[1] for p in pts]
        if min(xs) < kx0 and max(xs) > kx1 and min(ys) < 0 and max(ys) < 340:
            kou_top = max(ys)
            break
    if kou_top is None:
        raise ValueError('Could not locate outer 口 contour for 吿 piercing cut')
    top_c = None
    for c in contours:
        pts = [p for _, ps in c for p in ps]
        ys = [p[1] for p in pts]
        if max(ys) > 780 and min(ys) > 250 and any(kx0 < p[0] < kx1 and p[1] > 780 for p in pts):
            top_c = c
            break
    if top_c is None:
        raise ValueError('Could not locate 𠂒 contour for 吿 piercing cut')
    in_x = [p for _, ps in top_c for p in ps if kx0 < p[0] < kx1]
    max_y = max(p[1] for p in in_x)
    stem_top = [p for p in in_x if p[1] >= max_y - 10]
    sx0, sx1 = min(p[0] for p in stem_top), max(p[0] for p in stem_top)
    y_tip = kou_top + 22
    bridge = [
        ('moveTo', ((sx0, y_tip),)),
        ('lineTo', ((sx1, y_tip),)),
        ('lineTo', ((sx1, 430),)),
        ('lineTo', ((sx0, 430),)),
        ('closePath', ()),
    ]
    p = pathops.Path()
    for c in contours + [bridge]:
        pen = p.getPen()
        for op, pts in c:
            getattr(pen, op)(*pts)
    p = pathops.simplify(p, fix_winding=True)
    out_rec = RecordingPen()
    p.draw(out_rec)
    recording.value = out_rec.value


def cut_gao_nonpiercing_outline(recording: RecordingPen) -> None:
    """Trim 吿's protruding 牛 stub below the horizontal bar flush to the bar underside
    (Form 1: non-piercing 𠂒, e.g. 悎 608E E0102)."""
    contours = []
    for op in recording.value:
        if op[0] == 'moveTo':
            contours.append([])
        contours[-1].append(op)
    kou_hole = None
    for c in contours:
        if len(c) == 5 and all(op in ('moveTo', 'lineTo', 'closePath') for op, _ in c):
            pts = [p for _, ps in c for p in ps]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            if 10 <= min(ys) <= 80 and 180 <= max(ys) <= 260 and (max(xs) - min(xs)) >= 200:
                kou_hole = (min(xs), max(xs), min(ys), max(ys))
                break
    if kou_hole is None:
        raise ValueError('Could not locate 口 hole for non-piercing 告 cut')
    kx0, kx1, _ky0, _ky1 = kou_hole
    top_i = None
    for ci, c in enumerate(contours):
        pts = [p for _, ps in c for p in ps]
        ys = [p[1] for p in pts]
        if max(ys) > 780 and min(ys) > 250 and any(kx0 < p[0] < kx1 and p[1] > 780 for p in pts):
            top_i = ci
            break
    if top_i is None:
        raise ValueError('Could not locate 吿 contour for non-piercing 告 cut')
    # Find the horizontal bar underside (rightmost points of top_c near y=370..410)
    top_pts = [p for _, ps in contours[top_i] for p in ps]
    max_x = max(p[0] for p in top_pts)
    bar_bot = min(p[1] for p in top_pts if p[0] >= max_x - 20)
    # Subtract the protruding stub rectangle inside [kx0..kx1] below bar_bot
    stub_cut = pathops.Path()
    spen = stub_cut.getPen()
    spen.moveTo((kx0, bar_bot - 120))
    spen.lineTo((kx1, bar_bot - 120))
    spen.lineTo((kx1, bar_bot))
    spen.lineTo((kx0, bar_bot))
    spen.closePath()
    top_path = pathops.Path()
    tpen = top_path.getPen()
    for op, pts in contours[top_i]:
        getattr(tpen, op)(*pts)
    trimmed = pathops.Path()
    pathops.difference([top_path], [stub_cut], trimmed.getPen())
    t_rec = RecordingPen()
    trimmed.draw(t_rec)
    t_cs = []
    for op in t_rec.value:
        if op[0] == 'moveTo':
            t_cs.append([])
        t_cs[-1].append(op)
    contours = [c for ci, c in enumerate(contours) if ci != top_i] + t_cs
    recording.value = [op for c in contours for op in c]


def custom_noto_grass_face(jp: TTFont, jp_glyphs, bases: set[int], copyright_text: str,
                           hk_glyphs=None, hk_cmap=None, tc_glyphs=None, tc_cmap=None) -> tuple[TTFont, object]:
    """Native Noto Sans 4-stroke split 艹 cuts derived from Noto Sans CJK JP 2.004."""
    if jp['head'].unitsPerEm != UPEM:
        raise ValueError('The custom cuts require a 1000-unit Noto Sans CJK source')
    cmap, glyf, metrics = {}, {'.notdef': TTGlyphPen(None).glyph()}, {'.notdef': (UPEM, 0)}
    for base in sorted(bases):
        source_name = jp.getBestCmap()[base]
        recording = RecordingPen()
        jp_glyphs[source_name].draw(recording)
        cut_grass_outline(recording)
        tt_pen = TTGlyphPen(None)
        recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
        glyph = tt_pen.glyph(dropImpliedOnCurves=True)
        name = grass_glyph_name(base)
        cmap[base], glyf[name] = name, glyph
        glyph.recalcBounds(None)
        metrics[name] = (jp['hmtx'][source_name][0], glyph.xMin)
    for base in sorted(GRASS_JOIN_CUTS):
        source_name = jp.getBestCmap()[base]
        recording = RecordingPen()
        jp_glyphs[source_name].draw(recording)
        join_grass_outline(recording)
        tt_pen = TTGlyphPen(None)
        recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
        glyph = tt_pen.glyph(dropImpliedOnCurves=True)
        name = grass_join_glyph_name(base)
        cmap[base], glyf[name] = name, glyph
        glyph.recalcBounds(None)
        metrics[name] = (jp['hmtx'][source_name][0], glyph.xMin)
    for base in sorted(MISC_NOTO_CUTS):
        source_name = jp.getBestCmap()[base]
        recording = RecordingPen()
        jp_glyphs[source_name].draw(recording)
        cut_misc_outline(base, recording, hk_glyphs=hk_glyphs, hk_cmap=hk_cmap,
                         tc_glyphs=tc_glyphs, tc_cmap=tc_cmap)
        tt_pen = TTGlyphPen(None)
        recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
        glyph = tt_pen.glyph(dropImpliedOnCurves=True)
        name = misc_glyph_name(base)
        cmap[base], glyf[name] = name, glyph
        glyph.recalcBounds(None)
        metrics[name] = (jp['hmtx'][source_name][0], glyph.xMin)
    # Build dotted 者 cuts by combining each base's left radical with Noto Sans JP's pure native 者
    # extracted from U+FA22 (諸) contours 4..7 (omitting 言's 口 loop [23:30] in contour 4 so 丿 stays intact).
    fa22_rec = RecordingPen()
    jp_glyphs[jp.getBestCmap()[0xFA22]].draw(fa22_rec)
    fa22_cs = []
    for op in fa22_rec.value:
        if op[0] == 'moveTo':
            fa22_cs.append([])
        fa22_cs[-1].append(op)
    c4_clean = fa22_cs[4][:23] + [('lineTo', ((371, 258),))] + fa22_cs[4][30:]
    zhe_right = pathops.Path()
    zpen = zhe_right.getPen()
    for contour in (c4_clean, fa22_cs[5], fa22_cs[6], fa22_cs[7]):
        for op, pts in contour:
            getattr(zpen, op)(*pts)
    for base, (_sels, dx) in sorted(ZHE_DOT_CUTS.items()):
        source_name = jp.getBestCmap()[base]
        src_rec = RecordingPen()
        jp_glyphs[source_name].draw(src_rec)
        contours = []
        for op in src_rec.value:
            if op[0] == 'moveTo':
                contours.append([])
            contours[-1].append(op)
        left_path = pathops.Path()
        lpen = left_path.getPen()
        for contour in contours[4:]:
            for op, pts in contour:
                getattr(lpen, op)(*pts)
        right_shifted = pathops.Path()
        zhe_right.draw(TransformPen(right_shifted.getPen(), (1, 0, 0, 1, dx, 0)))
        merged = pathops.Path()
        pathops.union([left_path, right_shifted], merged.getPen())
        recording = RecordingPen()
        merged.draw(recording)
        tt_pen = TTGlyphPen(None)
        recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
        glyph = tt_pen.glyph(dropImpliedOnCurves=True)
        name = zhe_dot_glyph_name(base)
        cmap[base], glyf[name] = name, glyph
        glyph.recalcBounds(None)
        metrics[name] = (jp['hmtx'][source_name][0], glyph.xMin)
    for base in sorted(QING_YUAN_CUTS):
        source_name = jp.getBestCmap()[base]
        recording = RecordingPen()
        jp_glyphs[source_name].draw(recording)
        cut_qing_yuan_outline(recording)
        tt_pen = TTGlyphPen(None)
        recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
        glyph = tt_pen.glyph(dropImpliedOnCurves=True)
        name = qing_yuan_glyph_name(base)
        cmap[base], glyf[name] = name, glyph
        glyph.recalcBounds(None)
        metrics[name] = (jp['hmtx'][source_name][0], glyph.xMin)
    for base in sorted(GAO_PIERCING_CUTS):
        source_name = jp.getBestCmap()[base]
        recording = RecordingPen()
        jp_glyphs[source_name].draw(recording)
        cut_gao_piercing_outline(recording)
        tt_pen = TTGlyphPen(None)
        recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
        glyph = tt_pen.glyph(dropImpliedOnCurves=True)
        name = gao_piercing_glyph_name(base)
        cmap[base], glyf[name] = name, glyph
        glyph.recalcBounds(None)
        metrics[name] = (jp['hmtx'][source_name][0], glyph.xMin)
    for base in sorted(GAO_NONPIERCING_CUTS):
        source_name = jp.getBestCmap()[base]
        recording = RecordingPen()
        jp_glyphs[source_name].draw(recording)
        cut_gao_nonpiercing_outline(recording)
        tt_pen = TTGlyphPen(None)
        recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
        glyph = tt_pen.glyph(dropImpliedOnCurves=True)
        name = gao_piercing_glyph_name(base)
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
        'familyName': 'Atlas Sans Noto Grass', 'styleName': 'Regular', 'copyright': copyright_text,
    })
    builder.setupOS2(usWeightClass=400, sTypoAscender=ASCENT, sTypoDescender=DESCENT,
                     sTypoLineGap=0, usWinAscent=ASCENT, usWinDescent=-DESCENT)
    builder.setupPost(keepGlyphNames=False)
    font = builder.font
    return font, font.getGlyphSet()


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
        source_name = cut.source_glyph or jp.getBestCmap()[base]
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

    rasters: dict[tuple[str, str], object] = {}

    def raster(region: str, gname: str):
        if (region, gname) not in rasters:
            pen = FreeTypePen(glyph_sets[region])
            glyph_sets[region][gname].draw(pen)
            scale = RASTER / UPEM
            rasters[(region, gname)] = pen.array(width=RASTER, height=RASTER,
                                                 transform=(scale, 0, 0, scale, 0, -DESCENT * scale)) > 0.5
        return rasters[(region, gname)]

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
        apart = raster(region, gname) ^ raster('J', cmaps['J'][base])
        return int(binary_erosion(apart, iterations=2).sum()) < ALIKE_PIXELS

    tsv_rows: list[tuple[str, str, str, str, str, str, str, str]] = []
    # Runtime lookup entries for non-direct sequences: block -> { "HEX:selIdx": [code, target, regions] }
    runtime_maps: dict[str, dict[str, list[str]]] = defaultdict(dict)
    regional_entries: list[tuple[int, int, str, str, str, str]] = []  # (base, sel, reg, glyph, regions_label, seq_key)
    dotum_keys: set[tuple[int, int]] = set()
    custom_keys: set[tuple[int, int]] = set()
    grass_cut_bases: set[int] = set()
    stats = Counter()

    def region_label_for(seq: str, fallback: str) -> str:
        regs = []
        for r_code in ('J', 'G', 'T', 'H', 'K'):
            if any(reg == r_code for _, reg, _ in same_reg[seq]):
                regs.append(REGION_NAMES[r_code])
        return '/'.join(regs) if regs else fallback

    with gzip.open(args.ivd_dir / 'sequences.tsv.gz', 'rt', encoding='utf-8') as f:
        f.readline()
        for line in f:
            cols = line.rstrip('\n').split('\t')
            seq, text = cols[0], cols[1]
            base, sel = (int(x, 16) for x in seq.split())
            sel_idx = sel - FIRST_VS
            blk = f'{base >> 10:02x}'
            key = f'{base:X}:{sel_idx}'

            hidden = False

            # Registered native Noto Sans returning-hook cuts override blind direct JP IVS/aliases
            if base in HOOK_CUTS and sel in HOOK_CUTS[base].selectors:
                kr_witnesses = sorted(w for _cp, reg, w in same_reg[seq] if reg == 'K' and _cp == base)
                if kr_witnesses:
                    witness = kr_witnesses[0]
                    rlabel = region_label_for(seq, 'KR')
                    target_str = f'U+{base:04X}(KR)'
                else:
                    witness = 'noto'
                    rlabel = region_label_for(seq, 'JP')
                    target_str = seq
                stats['noto-cut'] += 1
                tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', rlabel,
                                 target_str, hook_glyph_name(base), witness))
                regional_entries.append((base, sel, 'N', hook_glyph_name(base), 'Noto Sans cut', key))
                custom_keys.add((base, sel))
                continue

            # Explicit 4-stroke split 艹 cuts (KR looks-plain + inverted KS E0101 pairs)
            if base in GRASS_EXPLICIT_CUTS and sel in GRASS_EXPLICIT_CUTS[base] and base in cmaps['J']:
                grass_cut_bases.add(base)
                cut_name = grass_glyph_name(base)
                witnesses = sorted(w for cp_, _reg, w in same_reg[seq] if cp_ == base)
                witness = witnesses[0] if witnesses else 'noto'
                rlabel = region_label_for(seq, 'KR')
                stats['noto-cut'] += 1
                tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', rlabel,
                                 f'U+{base:04X}(KR)', cut_name, witness))
                regional_entries.append((base, sel, 'C', cut_name, 'Noto Sans cut', key))
                custom_keys.add((base, sel))
                continue

            # 4-stroke 十十 -> 3-stroke 艹 joins for bases natively 4-stroke in Noto Sans JP
            if base in GRASS_JOIN_CUTS and sel in GRASS_JOIN_CUTS[base] and base in cmaps['J']:
                cut_name = grass_join_glyph_name(base)
                witnesses = sorted(w for cp_, _reg, w in same_reg[seq] if cp_ == base)
                witness = witnesses[0] if witnesses else 'noto'
                rlabel = region_label_for(seq, 'SC')
                stats['noto-cut'] += 1
                tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', rlabel,
                                 f'U+{base:04X}', cut_name, witness))
                regional_entries.append((base, sel, 'C', cut_name, 'Noto Sans cut', key))
                custom_keys.add((base, sel))
                continue

            # Dotted 者 cuts (啫 E0101, 琽 E0100, 蝫 E0100)
            if base in ZHE_DOT_CUTS and sel in ZHE_DOT_CUTS[base][0] and base in cmaps['J']:
                cut_name = zhe_dot_glyph_name(base)
                witnesses = sorted(w for cp_, _reg, w in same_reg[seq] if cp_ == base)
                witness = witnesses[0] if witnesses else 'glyphwiki'
                rlabel = region_label_for(seq, 'JP')
                stats['noto-cut'] += 1
                tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', rlabel,
                                 seq, cut_name, witness))
                regional_entries.append((base, sel, 'C', cut_name, 'Noto Sans cut', key))
                custom_keys.add((base, sel))
                continue

            # 靑 (円) cuts (䝼 E0100, 埥 E0100, 碃 E0100, 輤 E0101, 𩇕 E0100)
            if base in QING_YUAN_CUTS and sel in QING_YUAN_CUTS[base] and base in cmaps['J']:
                cut_name = qing_yuan_glyph_name(base)
                rlabel = region_label_for(seq, 'KR' if base == 0x8F24 else 'JP')
                stats['noto-cut'] += 1
                tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', rlabel,
                                 seq, cut_name, 'noto'))
                regional_entries.append((base, sel, 'C', cut_name, 'Noto Sans cut', key))
                custom_keys.add((base, sel))
                continue

            # 吿 (piercing 牛, disconnected from 口) & non-piercing 告 cuts
            if (
                (base in GAO_PIERCING_CUTS and sel in GAO_PIERCING_CUTS[base])
                or (base in GAO_NONPIERCING_CUTS and sel in GAO_NONPIERCING_CUTS[base])
            ) and base in cmaps['J']:
                cut_name = gao_piercing_glyph_name(base)
                rlabel = region_label_for(seq, 'KR' if base in GAO_NONPIERCING_CUTS else 'JP')
                stats['noto-cut'] += 1
                tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', rlabel,
                                 seq, cut_name, 'noto'))
                regional_entries.append((base, sel, 'C', cut_name, 'Noto Sans cut', key))
                custom_keys.add((base, sel))
                continue

            # Direct custom Noto Sans outline cuts (夐 5910 E0103, 朡 6721 E0101, 𧃰 270F0 E0103 crossing 夊)
            if base in (0x5910, 0x6721, 0x270F0) and sel in MISC_NOTO_CUTS[base] and base in cmaps['J']:
                cut_name = misc_glyph_name(base)
                rlabel = region_label_for(seq, 'JP' if base == 0x6721 else 'TC')
                stats['noto-cut'] += 1
                tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', rlabel,
                                 seq, cut_name, 'noto'))
                regional_entries.append((base, sel, 'C', cut_name, 'Noto Sans cut', key))
                custom_keys.add((base, sel))
                continue

            # Counterparts whose exact form is already drawn natively by Noto Sans JP
            if base in GRASS_PLAIN_JP_OVERRIDES and sel in GRASS_PLAIN_JP_OVERRIDES[base] and base in cmaps['J']:
                gname = cmaps['J'][base]
                witnesses = sorted(w for cp_, _reg, w in same_reg[seq] if cp_ == base)
                witness = witnesses[0] if witnesses else 'noto'
                rlabel = region_label_for(seq, 'SC')
                stats['jp-char'] += 1
                tsv_rows.append((seq, text, 'jp-char', 'noto-sans-cjk', rlabel, f'U+{base:04X}', gname, witness))
                runtime_maps[blk][key] = ['c', chr(base), rlabel]
                continue

            # 1. Direct IVS in Noto Sans CJK JP (Atlas Sans Figures)
            if (base, sel) in jp_uvs and blind(seq, base, 'J', jp_uvs[(base, sel)]):
                hidden = True
            elif (base, sel) in jp_uvs:
                stats['jp-ivs'] += 1
                tsv_rows.append((seq, text, 'jp-ivs', 'noto-sans-cjk', region_label_for(seq, 'JP'), seq, jp_uvs[(base, sel)], 'noto'))
                continue

            # 2. Same-glyph alias to an AJ1 IVS already in Atlas Sans Figures
            aj1_hits = []
            for other, witness in sorted(same_seq[seq]):
                ob, os_ = (int(x, 16) for x in other.split())
                if (ob, os_) in jp_uvs and blind(seq, base, 'J', jp_uvs[(ob, os_)]):
                    hidden = True
                elif (ob, os_) in jp_uvs:
                    # Prefer same base, then lowest selector, then noto witness
                    aj1_hits.append((0 if ob == base else 1, 0 if witness == 'noto' else 1, ob, os_, other, jp_uvs[(ob, os_)], witness))
            if aj1_hits:
                aj1_hits.sort()
                _, _, ob, os_, other, gname, witness = aj1_hits[0]
                alias_text = chr(ob) + chr(os_)
                rlabel = region_label_for(seq, 'JP')
                stats['jp-ivs-alias'] += 1
                tsv_rows.append((seq, text, 'jp-ivs-alias', 'noto-sans-cjk', rlabel, other, gname, witness))
                runtime_maps[blk][key] = ['a', alias_text, rlabel]
                continue

            # 3. Same-glyph encoded char in Noto Sans CJK JP (Atlas Sans)
            jp_hits = [(0 if cp == base else 1, 0 if w == 'noto' else 1, cp, cmaps['J'][cp], w)
                       for cp, reg, w in same_reg[seq] if reg == 'J' and cp in cmaps['J']]
            hidden = hidden or any(blind(seq, base, 'J', hit[3]) for hit in jp_hits)
            jp_hits = [hit for hit in jp_hits if not blind(seq, base, 'J', hit[3])]
            if jp_hits:
                jp_hits.sort()
                _, _, cp, gname, witness = jp_hits[0]
                rlabel = region_label_for(seq, 'JP')
                stats['jp-char'] += 1
                tsv_rows.append((seq, text, 'jp-char', 'noto-sans-cjk', rlabel, f'U+{cp:04X}', gname, witness))
                runtime_maps[blk][key] = ['c', chr(cp), rlabel]
                continue

            # 4. Same-glyph encoded char in Noto Sans CJK SC / TC / HK / KR
            reg_hit = None
            for pref in REGION_ORDER:
                hits = [(0 if cp == base else 1, 0 if w == 'noto' else 1, cp, pref, cmaps[pref][cp], w)
                        for cp, reg, w in same_reg[seq] if reg == pref and cp in cmaps[pref]]
                hidden = hidden or any(blind(seq, base, pref, hit[4]) for hit in hits)
                hits = [hit for hit in hits if not blind(seq, base, pref, hit[4])]
                if hits:
                    hits.sort()
                    reg_hit = hits[0]
                    break
            if reg_hit:
                _, _, cp, reg, gname, witness = reg_hit
                rlabel = region_label_for(seq, REGION_NAMES[reg])
                stats[f'regional-{REGION_NAMES[reg]}'] += 1
                tsv_rows.append((seq, text, 'regional', 'noto-sans-cjk', rlabel, f'U+{cp:04X}({REGION_NAMES[reg]})', gname, witness))
                regional_entries.append((base, sel, reg, gname, rlabel, key))
                continue

            # 5. Same-glyph encoded char in Dotum (Korean Sans)
            dotum_hits = []
            for cp, reg, witness in same_reg[seq]:
                if reg != 'K' or cp not in dotum_cmap:
                    continue
                noto_k = cmaps['K'].get(cp)
                if noto_k is not None and not blind(seq, base, 'K', noto_k):
                    continue
                gname = dotum_cmap[cp]
                if blind(seq, base, 'D', gname):
                    continue
                dotum_hits.append((0 if cp == base else 1, 0 if witness == 'noto' else 1, cp, gname, witness))
            if dotum_hits:
                dotum_hits.sort()
                _, _, cp, gname, witness = dotum_hits[0]
                if cp == base and is_grass_cut_base(base) and base in cmaps['J']:
                    grass_cut_bases.add(base)
                    cut_name = grass_glyph_name(base)
                    stats['noto-cut'] += 1
                    tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', region_label_for(seq, 'KR'),
                                     f'U+{cp:04X}(KR)', cut_name, witness))
                    regional_entries.append((base, sel, 'C', cut_name, 'Noto Sans cut', key))
                    custom_keys.add((base, sel))
                    continue
                if cp == base and base in MISC_NOTO_CUTS and sel in MISC_NOTO_CUTS[base] and base in cmaps['J']:
                    cut_name = misc_glyph_name(base)
                    stats['noto-cut'] += 1
                    tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', region_label_for(seq, 'KR'),
                                     f'U+{cp:04X}(KR)', cut_name, witness))
                    regional_entries.append((base, sel, 'C', cut_name, 'Noto Sans cut', key))
                    custom_keys.add((base, sel))
                    continue
                if cp == base and base in NOTO_REGIONAL_KR_OVERRIDES:
                    reg = NOTO_REGIONAL_KR_OVERRIDES[base]
                    reg_gname = cmaps[reg][base]
                    rlabel = region_label_for(seq, REGION_NAMES[reg])
                    stats[f'regional-{REGION_NAMES[reg]}'] += 1
                    tsv_rows.append((seq, text, 'regional', 'noto-sans-cjk', rlabel,
                                     f'U+{base:04X}({REGION_NAMES[reg]})', reg_gname, witness))
                    regional_entries.append((base, sel, reg, reg_gname, rlabel, key))
                    continue
                stats['dotum'] += 1
                tsv_rows.append((seq, text, 'dotum', 'dotum', region_label_for(seq, 'KR'), f'U+{cp:04X}(KR)', gname, witness))
                regional_entries.append((base, sel, 'D', gname, 'Dotum', key))
                dotum_keys.add((base, sel))
                continue

            # 6. Verified native Noto Sans CJK regional overrides for KR looks-plain sequences
            if base in NOTO_REGIONAL_KR_OVERRIDES and any(cp == base and reg == 'K' for cp, reg, _ in same_reg[seq]):
                reg = NOTO_REGIONAL_KR_OVERRIDES[base]
                reg_gname = cmaps[reg][base]
                witnesses = sorted(w for cp, r_, w in same_reg[seq] if cp == base and r_ == 'K')
                witness = witnesses[0] if witnesses else 'noto'
                rlabel = region_label_for(seq, REGION_NAMES[reg])
                stats[f'regional-{REGION_NAMES[reg]}'] += 1
                tsv_rows.append((seq, text, 'regional', 'noto-sans-cjk', rlabel,
                                 f'U+{base:04X}({REGION_NAMES[reg]})', reg_gname, witness))
                regional_entries.append((base, sel, reg, reg_gname, rlabel, key))
                continue

            # 7. Same-glyph encoded char in Plangothic P1/P2 (already in Atlas Sans)
            pg_hits = [(0 if cp == base else 1, cp, w)
                       for cp, _reg, w in same_reg[seq] if cp in plangothic and cp not in cmaps['J']]
            if pg_hits:
                pg_hits.sort()
                _, cp, witness = pg_hits[0]
                stats['plangothic'] += 1
                tsv_rows.append((seq, text, 'plangothic', 'plangothic', 'Plangothic', f'U+{cp:04X}', f'U+{cp:04X}', witness))
                runtime_maps[blk][key] = ['p', chr(cp), 'Plangothic']
                continue

            if hidden:
                stats['looks-plain'] += 1
                tsv_rows.append((seq, text, 'looks-plain', '', region_label_for(seq, ''), '', '', ''))
                runtime_maps[blk][key] = ['x', '', '']
                continue
            stats['unmapped'] += 1

    # Build native Noto Sans 4-stroke split 艹 cuts for all matched grass bases.
    faces['C'], glyph_sets['C'] = custom_noto_grass_face(
        faces['J'], glyph_sets['J'], grass_cut_bases, hook_copyright,
        hk_glyphs=glyph_sets['H'], hk_cmap=cmaps['H'],
        tc_glyphs=glyph_sets['T'], tc_cmap=cmaps['T'],
    )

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
