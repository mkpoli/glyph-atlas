# /// script
# requires-python = ">=3.11"
# dependencies = ["fonttools[woff]==4.63.0", "brotli==1.2.0", "freetype-py==2.5.1", "numpy==2.3.5", "scipy==1.16.3"]
# ///
"""Build the IVD regional Sans font index and compact regional WOFF2 chunks.

Maps every Unicode IVD variation sequence to the native Sans font that already
implements its glyph, across Noto Sans CJK 2.004 (JP, SC, TC, HK, KR), Dotum
(KR), a custom Noto Sans cut of 丈, and Plangothic P1/P2, using ids-input's CC0
IVD same-glyph relations:

  1. jp-ivs        Direct IVS in Atlas Sans Figures (Noto Sans CJK JP)
  2. jp-ivs-alias  Same-glyph as an Adobe-Japan1 IVS already in Atlas Sans Figures
  3. jp-char       Same-glyph as an encoded character already in Atlas Sans (JP)
  4. regional      Same-glyph as an encoded character in Noto Sans CJK SC/TC/HK/KR
                   (extracted into small WOFF2 chunks under apps/review/static/fonts/ivd-sans/)
  5. noto-cut      Editorial Noto Sans CJK JP cut of Korean 丈 with a returning head;
                   structure referenced from Dotum, drawn entirely in Sans contours
  6. dotum         Same-glyph as the Korean character in Dotum, where Noto Sans CJK KR only
                   repeats the Japanese glyph
  7. plangothic    Same-glyph as an encoded character already in Atlas Sans (Plangothic)

A route is skipped when its glyph looks like the plain character in Noto Sans CJK JP while no
witness says the sequence does: Noto draws its alias 交 E0101 with the Japanese crossing, while
GlyphWiki's Korean 交 E0104 crosses high. Dotum draws the Korean relation in step 6; when no route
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
from pathlib import Path

from fontTools.fontBuilder import FontBuilder
from fontTools.misc.bezierTools import splitCubicAtT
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
HOOK_BASE = 0x4E08
HOOK_GLYPH = 'noto-cut-hook'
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


def custom_noto_hook_face(jp: TTFont, jp_glyphs, copyright_text: str) -> tuple[TTFont, object]:
    """Reshape the entry of Noto Sans CJK 2.004's 丈 into a returning head.

    The Korean structure follows Dotum's 丈 (Google Fonts, Version 2.21).
    All outline coordinates are an editorial adaptation of Noto Sans CJK JP;
    Dotum and Noto Serif supply no contours. The lower 30% of each original
    cubic, the crossing, bar and outer bounds remain exactly as in Noto Sans.
    """
    name = jp.getBestCmap()[HOOK_BASE]
    recording = RecordingPen()
    jp_glyphs[name].draw(recording)
    # Guard the two source curves before reshaping this version-specific cut.
    inner = ((457, 187), (369, 272), (310, 384), (274, 526))
    outer = ((203, 508), (247, 349), (310, 226), (404, 132))
    expected = [
        ('curveTo', inner[1:]),
        ('lineTo', (outer[0],)),
        ('curveTo', outer[1:]),
    ]
    if recording.value[6:9] != expected or jp['head'].unitsPerEm != UPEM:
        raise ValueError('The custom 丈 cut requires the Noto Sans CJK 2.004 source outline')

    # Keep the lower sweep with exact de Casteljau subdivisions at the joins.
    # The entry has a 73-unit cap and a 65-unit diagonal terminal, matching
    # the Regular face's 73-unit bar and 73-unit original entry.
    inner_lower, _ = splitCubicAtT(*inner, 0.3)
    outer_upper, outer_lower = splitCubicAtT(*outer, 0.7)
    head_outer = ((281, 520), (279, 418), outer_upper[-2], outer_lower[0])
    neck, return_join, shoulder = splitCubicAtT(*head_outer, 0.16, 0.37)
    # Tangents at the retained lower sweeps are collinear with their originals.
    inner_control = tuple(
        inner_lower[-1][i] + (inner_lower[-1][i] - inner_lower[-2][i]) * 1.1
        for i in (0, 1)
    )
    # The upright inner handle also matches curvature at the lower join
    # (its ideal y is 323.018), keeping the entry free of a sudden bend.
    replacement = [
        ('curveTo', inner_lower[1:]),
        ('curveTo', (inner_control, (354, 323), (354, 526))),
        ('lineTo', (head_outer[0],)),
        ('curveTo', neck[1:]),
        ('curveTo', ((247, 437), (194, 398), (156, 370))),
        ('lineTo', ((196, 319),)),
        ('curveTo', ((227, 342), (263, 373), return_join[-1])),
        ('curveTo', shoulder[1:]),
        ('curveTo', outer_lower[1:]),
    ]
    recording.value[6:9] = replacement
    tt_pen = TTGlyphPen(None)
    recording.replay(Cu2QuPen(tt_pen, 0.5, reverse_direction=True))
    glyph = tt_pen.glyph(dropImpliedOnCurves=True)

    builder = FontBuilder(UPEM, isTTF=True)
    builder.setupGlyphOrder(['.notdef', HOOK_GLYPH])
    builder.setupCharacterMap({HOOK_BASE: HOOK_GLYPH})
    builder.setupGlyf({'.notdef': TTGlyphPen(None).glyph(), HOOK_GLYPH: glyph})
    builder.setupHorizontalMetrics({
        '.notdef': (UPEM, 0),
        # The TrueType glyph set offsets a glyph by `lsb - xMin`; keep the outline in place.
        HOOK_GLYPH: (jp['hmtx'][jp.getBestCmap()[HOOK_BASE]][0], glyph.xMin),
    })
    builder.setupHorizontalHeader(ascent=ASCENT, descent=DESCENT)
    builder.setupNameTable({
        'familyName': 'Atlas Sans Noto Hook',
        'styleName': 'Regular',
        'copyright': copyright_text,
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

            # 5. Custom Noto Sans cut of Korean 丈 (the Noto Sans faces lack the hook)
            if base == HOOK_BASE:
                kr_witnesses = sorted(w for _cp, reg, w in same_reg[seq] if reg == 'K')
                if kr_witnesses:
                    witness = kr_witnesses[0]
                    stats['noto-cut'] += 1
                    tsv_rows.append((seq, text, 'noto-cut', 'noto-sans', region_label_for(seq, 'KR'),
                                     f'U+{base:04X}(KR)', HOOK_GLYPH, witness))
                    regional_entries.append((base, sel, 'N', HOOK_GLYPH, 'Noto Sans cut', key))
                    custom_keys.add((base, sel))
                    continue

            # 6. Same-glyph encoded char in Dotum (Korean Sans)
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
                stats['dotum'] += 1
                tsv_rows.append((seq, text, 'dotum', 'dotum', region_label_for(seq, 'KR'), f'U+{cp:04X}(KR)', gname, witness))
                regional_entries.append((base, sel, 'D', gname, 'Dotum', key))
                dotum_keys.add((base, sel))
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

    # Write data/vocab/ivd-regional-fonts.tsv
    OUT_TSV.parent.mkdir(parents=True, exist_ok=True)
    with OUT_TSV.open('w', encoding='utf-8') as out:
        out.write('# IVD variation sequences implemented by native or regional Sans fonts\n')
        out.write('# Sources: Unicode IVD 2026-08-03, ids-input ivd-ids (CC0), Noto Sans CJK 2.004 (OFL 1.1), Dotum (OFL 1.1), Plangothic V2.9.5795 (OFL 1.1)\n')
        out.write('sequence\ttext\ttier\tfont\tregion\ttarget\tglyph\twitness\n')
        for row in tsv_rows:
            out.write('\t'.join(row) + '\n')

    # Clean old files in OUT_DIR
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for old in [*OUT_DIR.glob('*.woff2'), *OUT_DIR.glob('*.json')]:
        old.unlink()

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

    woff_bytes = sum(p.stat().st_size for p in OUT_DIR.glob('*.woff2'))
    json_bytes = sum(p.stat().st_size for p in OUT_DIR.glob('*.json'))
    print('Stats:', dict(sorted(stats.items())))
    print(f'TSV rows: {len(tsv_rows)} ({OUT_TSV.stat().st_size:,} bytes)')
    print(f'WOFF2 chunks: {len(chunk_files)} ({woff_bytes:,} bytes total)')
    print(f'JSON maps: {len(runtime_maps)} blocks ({json_bytes:,} bytes total)')


if __name__ == '__main__':
    main()
