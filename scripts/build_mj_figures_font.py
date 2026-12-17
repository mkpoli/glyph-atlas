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
import urllib.request
import zipfile
from collections import defaultdict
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
# Verified IDS corrections where the upstream IVD descriptions are nested or inaccurate.
IDS_OVERRIDES = {
    '器\U000E0104': '⿳𫩏大𫩏',  # MJ057164: flat ⿳ rather than nested ⿱⿱𫩏大𫩏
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


def descriptions():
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
    # Pass 2: fixed-point propagation across same-glyph IVS siblings so row order never matters.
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
    args = parser.parse_args()
    wanted = figures()
    described, aliases = descriptions()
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
