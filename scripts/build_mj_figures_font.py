"""Build the MJ figure font: the registered ideographic variation sequences the form picker offers.

The Moji_Joho collection of the IVD registers one sequence per MJ文字図形 (所 has 所󠄂 and 所󠄃), and
data/vocab/mj-kanji.tsv lists them. A browser draws such a sequence only with a font that maps it, so
this script cuts IPAmj明朝 Ver.006.01, the collection's reference font, down to the code points with
more than one registered figure, in files of `CHUNK` code points by code point order. The IPA Font
License v1.0 lets a derived font be redistributed under its terms and under a name that is not the
original's, so the subset is named `MJ Figures` (family and files alike) and ships the licence and
the way back to the original font (apps/review/static/fonts/README.md).

  uv run scripts/build_mj_figures_font.py

Writes apps/review/static/fonts/mj/: the fonts, beside each font a JSON of its code points'
sequences with their MJ figure names, the default figure marked and each figure's IDS where the IVD
descriptions give one, `figures.json` with each file's
first and last code point, and the licence.
"""
import argparse
import gzip
import hashlib
import io
import json
import re
import unicodedata
import urllib.request
import zipfile
from collections import Counter, defaultdict
from pathlib import Path

from fontTools import subset
from fontTools.ttLib import TTFont

ROOT = Path(__file__).resolve().parents[1]
TABLE = ROOT / 'data/vocab/mj-kanji.tsv'
HAN_IDS = ROOT / 'data/vocab/han-ids.tsv'
OUT = ROOT / 'apps/review/static/fonts/mj'
CACHE = ROOT / 'cache/fonts'
CHUNK = 40   # code points per file: one picker reads one file
FAMILY = 'MJ Figures'
# IPAmj明朝 Ver.006.01, distributed by 文字情報技術促進協議会 through 窓の杜
# (https://moji.or.jp/mojikiban/font/ links https://forest.watch.impress.co.jp/library/software/ipamjfont/).
SOURCE = {'url': 'https://dforest.watch.impress.co.jp/library/i/ipamjfont/10750/ipamjm00601.zip',
          'sha256': '35494e0f2896f38b3f7369a8421a895cea6440a42c0a66ac95eab47d6ed25b68',
          'font': 'ipamjm.ttf', 'licence': 'IPA_Font_License_Agreement_v1.0.txt'}
# Each sequence's IDS, read from GlyphWiki, Noto Sans CJK and IPAmj明朝 (ids-input's open data, CC0).
IVD_BASE = 'https://raw.githubusercontent.com/mkpoli/ids-input/1e5dd49caecd5ba4461b7ccf84e236ef6e666000/data/open-data/ivd'
DESCRIPTIONS = {'url': f'{IVD_BASE}/sequences.tsv.gz',
                'sha256': 'a236925162a70751987bb3ee86d5e3c0ee25a275109202b91b44f1d9a30c6930'}
READINGS = {'url': f'{IVD_BASE}/readings.tsv.gz',
            'sha256': 'b981ac599bc50147f6608118243c0b6f3db4fb4c69b89f44edd778b2067791b2'}
RELATIONS = {'url': f'{IVD_BASE}/relations.tsv.gz',
             'sha256': '0d1a8a08b7c4cb7d892b1d446746ad1c89514d29482b976c57615297039af1a2'}
IDS_OPS = set('⿰⿱⿲⿳⿴⿵⿶⿷⿸⿹⿺⿻⿼⿽㇯⿾⿿〾')
ARITY = {**dict.fromkeys('⿰⿱⿴⿵⿶⿷⿸⿹⿺⿻⿼⿽㇯', 2), **dict.fromkeys('⿲⿳', 3), **dict.fromkeys('⿾⿿〾', 1)}
DEFAULT_GW_DUMP = Path.home() / '.cache/han-decompose/glyphwiki/dump/dump_newest_only.txt'
# Verified IDS corrections where the upstream IVD descriptions are nested or inaccurate.
IDS_OVERRIDES = {
    '器\U000E0104': '⿳𫩏大𫩏',      # MJ057164: flat ⿳ rather than nested ⿱⿱𫩏大𫩏
    '𫟘\U000E0102': '⿲彳⿱五󠄀吊󠄀亍',  # MJ060164: flat 行-frame ⿲ rather than nested ⿰彳⿰...亍
    '卿\U000E0104': '⿲𠂎{74}卩',    # MJ007915: flat ⿲ rather than nested ⿰𠂎⿰{74}卩
    '徽\U000E0102': '⿲彳⿱山糸攵',  # MJ011362: flat ⿲ rather than nested ⿰彳⿰⿱山糸攵
    '鄕\U000E0102': '⿲乡皀阝',      # MJ026366: flat ⿲ rather than nested ⿰乡⿰皀阝
}


def download(source, name):
    path = CACHE / name
    if not (path.exists() and hashlib.sha256(path.read_bytes()).hexdigest() == source['sha256']):
        data = urllib.request.urlopen(source['url'], timeout=300).read()
        assert hashlib.sha256(data).hexdigest() == source['sha256'], f'{name} does not match its pinned hash'
        CACHE.mkdir(parents=True, exist_ok=True); path.write_bytes(data)
    return path


def fetch():
    return zipfile.ZipFile(download(SOURCE, SOURCE['url'].rsplit('/', 1)[1]))


def unambiguous_han_ids():
    """Encoded character -> its single unambiguous IDS from data/vocab/han-ids.tsv."""
    out = {}
    for line in HAN_IDS.read_text(encoding='utf-8').splitlines():
        if not line.startswith('U+'):
            continue
        parts = line.split('\t')
        if len(parts) < 3:
            continue
        char = parts[1]
        cands = []
        for tok in parts[2].split():
            m = re.match(r'^([^\(]+)', tok)
            if m:
                val = m.group(1)
                if val != char and any(op in IDS_OPS for op in val):
                    cands.append(val)
        unique = list(dict.fromkeys(cands))
        if len(unique) == 1:
            out[char] = unique[0]
    return out


def whole_ids(text):
    tokens = re.findall(r'\{\d+\}|.[\U000E0100-\U000E01EF]?', text or '')
    if not tokens or tokens[0] not in ARITY or '？' in text or '〓' in text:
        return False
    need = 1
    for token in tokens:
        if need == 0:
            return False
        need += ARITY.get(token, 0) - 1
    return need == 0


def recover_from_glyphwiki(unread_seqs, gw_dump_path):
    """Recover unread IVD sequences from a local GlyphWiki KAGE dump by:
    1. Following exact 1:1 `head()` aliases for non-`uXXXX` component names (koseki/aj1/jmj/j83/j90/juki).
    2. Allowing NFC-normalized enclosure lookup (recovering 辶 U+FA66 -> ⿺).
    3. Stripping place suffixes (-02, -03, etc.) on `u2ff*` named IDS components."""
    if not gw_dump_path or not gw_dump_path.exists() or not unread_seqs:
        return {}
    enclosing = '⿴⿵⿶⿷⿸⿹⿺⿼⿽'
    around_counts = defaultdict(Counter)
    for line in HAN_IDS.read_text(encoding='utf-8').splitlines():
        if not line.startswith('U+'):
            continue
        parts = line.split('\t')
        if len(parts) < 3:
            continue
        for tok in parts[2].split():
            m = re.match(r'^([^\(]+)', tok)
            if m and len(m.group(1)) > 1 and m.group(1)[0] in enclosing:
                around_counts[m.group(1)[1]][m.group(1)[0]] += 1
    enclosure = {p: c.most_common(1)[0][0] for p, c in around_counts.items()
                 if c.most_common(1)[0][1] >= 0.9 * sum(c.values())}

    glyphs = {}
    with gw_dump_path.open(encoding='utf-8') as f:
        for line in f:
            fields = line.split('|')
            if len(fields) == 3:
                name = fields[0].strip()
                if name and name != 'name' and not name.startswith('-'):
                    glyphs[name] = fields[2].strip()

    alias_re = re.compile(r'99:0:0:0:0:200:200:([^:$]+)(?::0:0:0)?')
    def head(name):
        seen = set()
        name = name.split('@')[0]
        while name not in seen:
            seen.add(name)
            m = alias_re.fullmatch(glyphs.get(name, ''))
            if not m:
                return name
            name = m.group(1).split('@')[0]
        return name

    def named_ids(name):
        name = re.sub(r'(?:-[a-z]{1,2})?(?:-\d\d)?(?:-var-\d+)*$', '', name.split('@')[0])
        if not name.startswith('u2ff'):
            return None
        parts = [re.fullmatch(r'u([0-9a-f]{4,6})', p) for p in name.split('-')]
        return ''.join(chr(int(p.group(1), 16)) for p in parts) if all(parts) else None

    def comp_char(name, of):
        base = name.split('@')[0]
        # Follow exact 1:1 GlyphWiki aliases (`head`) only — never `related`, which can name a
        # superset character for partial components (e.g. `cdp-8b7a` = 亻丨 has related = 攸).
        for cand in (base, head(base)):
            if not cand:
                continue
            ni = named_ids(cand)
            if ni:
                return ni
            m = re.fullmatch(r'u([0-9a-f]{4,6})-u(e01[0-9a-f]{2})', cand)
            if m:
                t = chr(int(m.group(1), 16)) + chr(int(m.group(2), 16))
                if t[0] != of and t[0] != '〓':
                    return t
            m = re.match(r'u([0-9a-f]{4,6})(?:-|$)', cand)
            if m:
                cp = int(m.group(1), 16)
                if 0x2FF0 <= cp <= 0x2FFF or cp == 0x3013:
                    continue
                t = chr(cp)
                if t != of:
                    return t
        return None

    ink_boxes = {}
    def ink(name, depth=0):
        name = head(name)
        if name in ink_boxes:
            return ink_boxes[name]
        ink_boxes[name] = None
        xs, ys = [], []
        for row in glyphs.get(name, '').split('$') if depth < 12 else ():
            fields = row.split(':')
            try:
                if fields[0] == '99':
                    x1, y1, x2, y2 = map(float, fields[3:7])
                    box = ink(fields[7], depth + 1)
                    if box:
                        sx, sy = (x2 - x1) / 200, (y2 - y1) / 200
                        xs += [x1 + box[0] * sx, x1 + box[2] * sx]
                        ys += [y1 + box[1] * sy, y1 + box[3] * sy]
                elif fields[0] not in ('0', ''):
                    pts = list(map(float, fields[3:]))
                    xs += pts[0::2]
                    ys += pts[1::2]
            except ValueError:
                continue
        ink_boxes[name] = (min(xs), min(ys), max(xs), max(ys)) if xs else None
        return ink_boxes[name]

    across, down, around = {'01', '02', '07', '08'}, {'03', '04', '09', '14'}, {'05', '06', '10', '11'}
    tol = 12
    def place(name):
        name = re.sub(r'-(?:ue01[0-9a-f]{2}|var-\d+)', '', name.split('@')[0])
        m = re.fullmatch(r'u[0-9a-f]+-(?:[a-z]{1,2})?(\d\d)(?:-.*)?', name)
        return m.group(1) if m else ''

    def cut(items, axis, loose):
        low, high = axis, axis + 2
        order = sorted(items, key=lambda it: (it[0][low] + it[0][high]) / 2)
        cuts = []
        for at in range(1, len(order)):
            before, after = order[:at], order[at:]
            end, start = max(i[0][high] for i in before), min(i[0][low] for i in after)
            extent = min(end - min(i[0][low] for i in before), max(i[0][high] for i in after) - start)
            if end - start <= (max(tol, 0.45 * extent) if loose else tol):
                cuts.append(at)
        return order, cuts

    def arrange(items):
        if len(items) == 1:
            return items[0][1]
        places = {place(it[2]) for it in items}
        around_items = [it for it in items if place(it[2]) in around]
        if not around_items:
            axes = [1] if places & down and not places & across else [0] if places & across and not places & down else [1, 0]
            for loose in (False, True):
                for axis in axes:
                    two, three = ('⿱', '⿳') if axis else ('⿰', '⿲')
                    order, cuts = cut(items, axis, loose or len(axes) == 1)
                    if not cuts:
                        continue
                    if len(order) == 3 and cuts == [1, 2]:
                        parts = [arrange([it]) for it in order]
                        return three + ''.join(parts) if all(parts) else None
                    first, rest = arrange(order[:cuts[0]]), arrange(order[cuts[0]:])
                    return two + first + rest if first and rest else None
        outer = around_items[0] if around_items else max(items, key=lambda it: (it[0][2] - it[0][0]) * (it[0][3] - it[0][1]))
        ch0 = outer[1][0]
        op = enclosure.get(ch0) or enclosure.get(unicodedata.normalize('NFC', ch0)) if len(outer[1]) <= 2 else None
        inner = [it for it in items if it is not outer]
        inside = arrange(inner) if op else None
        if not inside:
            return None
        x1, y1, x2, y2 = outer[0]
        if not all(x1 - tol <= i[0][0] and y1 - tol <= i[0][1] and i[0][2] <= x2 + tol and i[0][3] <= y2 + tol for i in inner):
            return None
        return op + outer[1] + inside

    recovered = {}
    for seq, text in unread_seqs.items():
        cp = text[0]
        h = head(f'u{ord(text[0]):x}-u{ord(text[1]):x}')
        data = glyphs.get(h, '')
        if not data:
            continue
        rows = data.split('$')
        if any(not r.startswith('99:') for r in rows):
            continue
        items = []
        ok = True
        for r in rows:
            fields = r.split(':')
            if len(fields) < 8:
                ok = False
                break
            x1, y1, x2, y2 = map(float, fields[3:7])
            box, comp = ink(fields[7]), comp_char(fields[7], cp)
            if not box or not comp:
                ok = False
                break
            sx, sy = (x2 - x1) / 200, (y2 - y1) / 200
            items.append(((x1 + box[0] * sx, y1 + box[1] * sy, x1 + box[2] * sx, y1 + box[3] * sy), comp, fields[7]))
        if not ok:
            continue
        res = arrange(items)
        if whole_ids(res):
            recovered[seq] = res
    return recovered


def descriptions(gw_dump_path=DEFAULT_GW_DUMP):
    """Each sequence's most accurate IDS by its text:
    1. Verified manual overrides (IDS_OVERRIDES).
    2. `finer` (IVS-qualified component IDS) or `ids` from ids-input sequences.tsv.gz.
    3. Witness readings from readings.tsv.gz for `conflict` rows (preferring IPAmj for Moji_Joho).
    4. `same-glyph` relations from relations.tsv.gz for `unread` rows (to a described sibling IVS
       or an encoded character with a single unambiguous IDS in han-ids.tsv)."""
    seq_rows = {}
    by_seq = {}
    aliases = {}
    for row in gzip.decompress(download(DESCRIPTIONS, 'ivd-sequences.tsv.gz').read_bytes()).decode('utf-8').splitlines()[1:]:
        fields = row.split('\t')
        seq_rows[fields[0]] = fields
        coarse, finer = fields[3], fields[4]
        ids = finer or coarse
        if ids:
            by_seq[fields[0]] = ids
            if finer and coarse and re.sub(r'[\U000E0100-\U000E01EF]', '', finer) != coarse:
                aliases[fields[0]] = coarse

    # Resolve `conflict` sequences from per-witness readings (preferring IPAmj for Moji_Joho figures).
    witness_readings = defaultdict(list)
    for row in gzip.decompress(download(READINGS, 'ivd-readings.tsv.gz').read_bytes()).decode('utf-8').splitlines()[1:]:
        fields = row.split('\t')
        witness_readings[fields[0]].append(fields)
    for seq, fields in seq_rows.items():
        if seq in by_seq or fields[5] != 'conflict':
            continue
        rds = witness_readings.get(seq, ())
        chosen = (
            next((r[5] for r in rds if r[1] == 'ipamj' and r[5]), None)
            or next((r[5] for r in rds if r[1] == 'glyphwiki' and r[3] == 'component-forms' and r[5]), None)
            or next((r[5] for r in rds if r[1] == 'glyphwiki' and r[3] == 'components' and r[5]), None)
        )
        if chosen:
            by_seq[seq] = chosen

    # Recover `unread` sequences that share an exact glyph (`same-glyph`) with a described sibling IVS
    # or an encoded character whose han-ids.tsv entry has a single unambiguous IDS.
    adj = defaultdict(list)
    for row in gzip.decompress(download(RELATIONS, 'ivd-relations.tsv.gz').read_bytes()).decode('utf-8').splitlines()[1:]:
        a, rel, b, witness, _glyph = row.split('\t')
        if rel == 'same-glyph':
            adj[a].append((b, witness))
            if ' ' in b:
                adj[b].append((a, witness))
    unambig = unambiguous_han_ids()
    witness_rank = {'ipamj': 0, 'glyphwiki': 1, 'noto': 2}
    sorted_neighbors = {
        seq: sorted(adj.get(seq, ()), key=lambda item: (witness_rank.get(item[1], 9), item[0]))
        for seq in seq_rows
    }
    # Pass 1: direct same-glyph encoded character matches (unambiguous single IDS in han-ids.tsv).
    for seq in seq_rows:
        if seq in by_seq:
            continue
        for b, _ in sorted_neighbors[seq]:
            m = re.match(r'^U\+([0-9A-F]+)', b)
            if m:
                char = chr(int(m.group(1), 16))
                if char in unambig:
                    by_seq[seq] = unambig[char]
                    break
    def propagate_siblings():
        changed = True
        while changed:
            changed = False
            for seq in seq_rows:
                if seq in by_seq:
                    continue
                sib_ids = next((by_seq[b] for b, _ in sorted_neighbors[seq] if b in by_seq), None)
                if sib_ids:
                    by_seq[seq] = sib_ids
                    changed = True

    # Pass 2: fixed-point propagation across same-glyph IVS siblings before GlyphWiki recovery.
    propagate_siblings()
    # Pass 3: recover remaining unread sequences from local GlyphWiki KAGE dump (exact aliases, 辶, suffixed u2ff*).
    unread = {seq: fields[1] for seq, fields in seq_rows.items() if seq not in by_seq}
    by_seq.update(recover_from_glyphwiki(unread, gw_dump_path))
    propagate_siblings()

    by_text = {seq_rows[seq][1]: ids for seq, ids in by_seq.items()}
    alias_by_text = {seq_rows[seq][1]: alias for seq, alias in aliases.items() if seq_rows[seq][1] not in IDS_OVERRIDES}
    return {**by_text, **IDS_OVERRIDES}, alias_by_text


def figures():
    """Code point -> its registered sequences as (sequence, MJ figure name, default), for the code
    points with more than one, from mj-kanji.tsv (columns mj, code_point, implemented_code_point, ivs)."""
    found = defaultdict(list)
    for line in TABLE.read_text(encoding='utf-8').splitlines():
        if line.startswith(('#', 'mj\t')):
            continue
        mj, point, implemented, ivs = line.split('\t')
        # A figure registered on several bases (MJ059399 on U+2B9E4 and U+535A) is offered on its own;
        # it is the default when the font draws it for its base alone (MJ030260 is drawn for U+FA40).
        for sequence in ivs.split(';') if point and ivs else ():
            base, selector = sequence.split('_')
            if f'U+{base}' == point:
                found[int(base, 16)].append((chr(int(base, 16)) + chr(int(selector, 16)), mj, implemented == point))
    return {code: sorted(rows) for code, rows in sorted(found.items()) if len(rows) > 1}


def rename(font):
    """Name every record `MJ Figures`: the licence bars the original's name on a derived font."""
    names = {1: FAMILY, 2: 'Regular', 3: f'{FAMILY} Regular (subset of the MJ figures)', 4: f'{FAMILY} Regular',
             6: FAMILY.replace(' ', '') + '-Regular', 16: FAMILY, 17: 'Regular'}
    table = font['name']
    for record in list(table.names):
        if record.nameID in names:
            table.removeNames(nameID=record.nameID)
    for nameID, text in names.items():
        table.setName(text, nameID, 3, 1, 0x409)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--json-only', action='store_true', help='Regenerate mj-figures-*.json without re-subsetting .woff2 fonts')
    parser.add_argument('--glyphwiki-dump', type=Path, default=DEFAULT_GW_DUMP, help='Optional local GlyphWiki dump_newest_only.txt for unread recovery')
    args = parser.parse_args()
    wanted = figures()
    described, aliases = descriptions(args.glyphwiki_dump)
    OUT.mkdir(parents=True, exist_ok=True)
    codes, files = list(wanted), []
    def entry(text, mj, default):
        ids = described.get(text, '')
        alias = aliases.get(text, '')
        return [text, mj, default, ids, alias] if alias else [text, mj, default, ids]
    if args.json_only:
        for i in range(0, len(codes), CHUNK):
            part = codes[i:i + CHUNK]
            name = f'mj-figures-{i // CHUNK:02d}.json'
            (OUT / name).write_text(json.dumps(
                {chr(code): [entry(text, mj, default) for text, mj, default in wanted[code]] for code in part},
                ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
        total = sum(map(len, wanted.values()))
        with_ids = sum(1 for rows in wanted.values() for text, _, _ in rows if described.get(text))
        print(f'{len(codes)} code points, {total} sequences, {with_ids} with IDS ({with_ids / total * 100:.1f}%)')
        return
    archive = fetch()
    source = io.BytesIO(archive.read(SOURCE['font']))
    for old in [*OUT.glob('*.woff2'), *OUT.glob('*.json')]:
        old.unlink()
    (OUT / 'IPA_Font_License_Agreement_v1.0.txt').write_bytes(archive.read(SOURCE['licence']))
    for i in range(0, len(codes), CHUNK):
        part = codes[i:i + CHUNK]
        font = TTFont(source, recalcTimestamp=False)
        options = subset.Options(); options.flavor = 'woff2'; options.hinting = False
        options.layout_features = []; options.name_IDs = ['*']
        # The selectors are asked for too, or the subset drops the sequences' cmap (format 14).
        selectors = {ord(text[-1]) for code in part for text, _, _ in wanted[code]}
        sub = subset.Subsetter(options=options); sub.populate(unicodes=[*part, *selectors]); sub.subset(font)
        rename(font)
        font.flavor = 'woff2'   # the option only says what to load; the saved font takes its own
        name = f'mj-figures-{i // CHUNK:02d}.woff2'
        font.save(OUT / name)
        (OUT / name.replace('.woff2', '.json')).write_text(json.dumps(
            {chr(code): [entry(text, mj, default) for text, mj, default in wanted[code]] for code in part},
            ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
        files.append([name.removesuffix('.woff2'), part[0], part[-1]])
    (OUT / 'figures.json').write_text(json.dumps({
        'source': f'IPAmj明朝 Ver.006.01 ({SOURCE["sha256"][:12]}), IPA Font License v1.0; sequences from mj-kanji.tsv',
        'family': FAMILY, 'files': files,
    }, ensure_ascii=False, separators=(',', ':')) + '\n', encoding='utf-8')
    size = sum(path.stat().st_size for path in OUT.glob('*.woff2'))
    print(f'{len(codes)} code points, {sum(map(len, wanted.values()))} sequences, {len(files)} files, {size} bytes')


if __name__ == '__main__':
    main()
