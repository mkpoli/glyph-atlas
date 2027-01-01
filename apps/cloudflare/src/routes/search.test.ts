import { structureId } from './claims';
import { Database } from 'bun:sqlite';
import { afterAll, afterEach, describe, expect, it } from 'bun:test';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { IDS_DIGITS, SUMMARY_DIGITS, componentMatches, referenceShard } from '../atlas3Reference';
import { formNamed } from './claims';
import { WORKING_SET_TABLE, forgetWorkingSet } from '../irgWorkingSet';
import { TABLE } from '../irgWorkingSet.fixture';
import { HAN_INPUT_ORIGIN, codeBucket, fold, forgetHanInputCache, partBucket, runBucket, wordBucket } from '../hanInput';
import { choiceSpellingsQuery, headsQuery, namesQuery, idsOf, structuresOf, substitutesQuery, suggest, unlistedForms, wordChoices, wordChoicesQuery } from './search';

// Nothing leaves the process: a test that reads a remote table answers it itself. The client holds the
// Han Input tables per isolate, so each test starts with none of another test's answers.
const realFetch = globalThis.fetch;
globalThis.fetch = (async (input: RequestInfo | URL, init?: RequestInit) =>
  String(input instanceof Request ? input.url : input).startsWith('https://') ? new Response('', { status: 404 }) : realFetch(input, init)) as typeof fetch;
afterAll(() => { globalThis.fetch = realFetch; });
afterEach(forgetHanInputCache);

// The edge cache.
const edge = new Map<string, Response>();
(globalThis as any).caches = { default: {
  match: async (request: Request) => edge.get(request.url)?.clone(),
  put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
  delete: async (request: Request) => edge.delete(request.url),
} };

const databases: Database[] = [];
afterAll(() => { for (const db of databases.splice(0)) db.close(); });
function migrated(folder: string) {
  const db = new Database(':memory:'); databases.push(db);
  const migrations = new URL(`../../${folder}/`, import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  return db;
}
// The part of D1 the routes use, over SQLite, counting statements.
function d1(db: Database, statements: string[] = []) {
  return { prepare: (sql: string) => {
    const bound = (values: unknown[]) => ({
      all: async () => { statements.push(sql); return { results: db.query(sql).all(...(values as never[])) }; },
      first: async () => { statements.push(sql); return db.query(sql).get(...(values as never[])) ?? null; },
    });
    return { ...bound([]), bind: (...values: unknown[]) => bound(values) };
  } } as unknown as D1Database;
}
const cp = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');
const points = (code: string) => code.split(' ').map(p => parseInt(p.slice(2), 16));
const byPoints = (a: string, b: string) => {
  const x = points(a), y = points(b);
  for (let i = 0; i < Math.min(x.length, y.length); i++) if (x[i] !== y[i]) return x[i] - y[i];
  return x.length - y.length;
};

// ---- One universe of reference data, as reference.py writes the layout. The isolate holds every reference object a test file reads, so this file reads one set,
// apart from the objects atlas3Reference.test.ts reads (checked below).
type Card = { char: string; occurrences: number; name?: string; family?: string[]; ligature?: string };
const cards: Card[] = [
  { char: 'ね', occurrences: 50, name: 'HIRAGANA LETTER NE', family: ['ね', 'ネ', '𛂒', '𛄧'] },
  { char: 'ネ', occurrences: 40, name: 'KATAKANA LETTER NE', family: ['ね', 'ネ', '𛂒', '𛄧'] },
  { char: '𛂒', occurrences: 30, name: 'HENTAIGANA LETTER NE-1', family: ['ね', 'ネ', '𛂒', '𛄧'] },
  { char: '𛄧', occurrences: 20, name: 'HENTAIGANA LETTER NE-5', family: ['ね', 'ネ', '𛂒', '𛄧'] },
  { char: 'ぬ', occurrences: 5, name: 'HIRAGANA LETTER NU' },
  { char: 'と', occurrences: 70, name: 'HIRAGANA LETTER TO' },
  { char: 'き', occurrences: 60, name: 'HIRAGANA LETTER KI' },
  { char: '𛄤', occurrences: 3, name: 'HENTAIGANA LETTER TO-KI' },
  { char: '時', occurrences: 900, family: ['時', '时', '旹'] },
  { char: '时', occurrences: 4, family: ['時', '时', '旹'] },
  { char: '旹', occurrences: 2, family: ['時', '时', '旹'] },
  { char: '刻', occurrences: 80 },
  // 說 U+F96F stands for 說 and holds no crop; 突 U+FA55 stands for 突 and holds forty.
  { char: '説', occurrences: 482, family: ['説', '說', '\uf96f'] }, { char: '說', occurrences: 133, family: ['説', '說', '\uf96f'] },
  { char: '\uf96f', occurrences: 0, name: 'CJK COMPATIBILITY IDEOGRAPH-F96F', family: ['説', '說', '\uf96f'] },
  { char: '突', occurrences: 66, family: ['突', '\ufa55'] },
  { char: '\ufa55', occurrences: 40, name: 'CJK COMPATIBILITY IDEOGRAPH-FA55', family: ['突', '\ufa55'] },
  { char: '鴇', occurrences: 1 },
  // A reference load has filed 𽌇 under 春 in `graphemes`, and its card is still in its own shard.
  { char: '春', occurrences: 3 }, { char: '\u{3D307}', occurrences: 2, name: 'SMALL SEAL CHARACTER-3D307' },
  { char: '鯡', occurrences: 7 }, { char: '𩹉', occurrences: 2 },
  { char: '鮓', occurrences: 9 }, { char: '鮺', occurrences: 3 }, { char: '鮨', occurrences: 3 }, { char: '蚱', occurrences: 1 },
  { char: 'か゚', occurrences: 6, name: '' }, { char: 'か', occurrences: 300, name: 'HIRAGANA LETTER KA' },
  { char: 'ア', occurrences: 10, name: 'KATAKANA LETTER A' }, { char: 'ア゙', occurrences: 0, name: '' },
  { char: '候', occurrences: 50 }, { char: '滑', occurrences: 12 }, { char: '骨', occurrences: 30 }, { char: '月', occurrences: 400 },
  { char: '﨑', occurrences: 2, name: 'CJK COMPATIBILITY IDEOGRAPH-FA11' },
  { char: '𠀀', occurrences: 0 },
  { char: 'ﾈ', occurrences: 0, name: 'HALFWIDTH KATAKANA LETTER NE', ligature: 'ﾈ' },
  { char: '⿰木木', occurrences: 5, name: '' },
];
// Every seventh character of the component spread has a card, most frequent first by its place.
for (let point = 0x4E00; point < 0x4E00 + 5000; point += 7)
  if (!cards.some(card => card.char === String.fromCodePoint(point))) cards.push({ char: String.fromCodePoint(point), occurrences: (point * 31) % 97 });
for (const card of cards) if (card.name === undefined) {
  const point = card.char.codePointAt(0)!;
  card.name = `CJK UNIFIED IDEOGRAPH-${point.toString(16).toUpperCase()}`;
}
cards.sort((a, b) => byPoints(cp(a.char), cp(b.char)));
const dataOf = (card: Card) => {
  const members = card.family ?? [card.char], head = members[0];
  return { code_point: cp(card.char), char: card.char, name: card.name, occurrence_count: card.occurrences, ligature: card.ligature ?? null,
    grapheme: { code_point: cp(head), char: head, label: members.join(' = '), character_count: members.length,
      members: members.map(c => ({ code_point: cp(c), char: c })) } };
};
const aliases: [string, string, number][] = [];
for (const card of cards) aliases.push([card.char, cp(card.char), 0], [cp(card.char).toLowerCase(), cp(card.char), 0]);
aliases.push(['ね', cp('𛂒'), 4], ['ね', cp('ぬ'), 4], ['ね', cp('ネ'), 1], ['ね', cp('𛄧'), 4], ['とき', cp('𛄤'), 4],
  ['時', cp('时'), 2], ['じ', cp('时'), 5], ['ne', cp('ね'), 6], ['ne', cp('ネ'), 6]);
// [a, b, relation, source, widens]
const edges: [string, string, string, string, number][] = [
  ['鯡', '𩹉', 'variant', 'cjkvi-variants', 1], ['鮓', '鮺', 'variant', 'cjkvi-variants', 1], ['鮺', '鮓', 'variant', 'wikidata', 1],
  ['蚱', '鮓', 'borrowed', 'cjkvi-variants', 0], ['鮓', '𩼮', 'variant', 'wikidata', 1], ['鮓', '鮨', 'variant', 'cjkvi-variants', 1],
  ['鮓', '鮨', 'simplified', 'unihan', 0], ['時', '旹', 'variant', 'unihan', 1], ['時', '刻', 'variant', 'other', 1], ['時', '鴇', 'variant', 'other', 1],
  ['時', '鴇', 'variant', 'third', 1],
];
const readings = { 'とき': ['時', '刻', '鴇', '朱鷺'], 'ね': ['子', '音', '値'], 'じ': ['時', '事'], 'こく': ['刻', '黒'], 'そうろう': ['候'] };
const structures: [string, string[], { text: string; regions: string }[] | null, [string, string]?, string[][]?, unknown[]?][] = [
  ['滑', ['⿰氵骨'], [{ text: '⿰氵骨', regions: 'GTJ' }, { text: '⿰氵⿵冖月', regions: 'K' }], ['st:76da637d51dd3fa8c2692cfa10742c81', '⿰水骨']],
  ['骨', ['⿱⿵冂⿰丨𠃌月'], null],
  ['遇', ['⿺辶禺'], null, ['st:8809517f55e2790006eb57615ce80656', '⿺辶禺']],
  ['𽓻', [], null, ['st:ad2b2b78de86a82256b5b47ad68053dd', '⿰辵禺']],
  ['磆', ['⿰石骨'], null, ['st:76da637d51dd3fa8c2692cfa10742c81', '⿰水骨']],
  // UCV 184 unifies 黑 and 黒, so 儻 (⿰亻黨, 黨 ⿱𫩠黑) may be written with 黒; {68} is the top of 黑.
  ['儻', ['⿰亻黨'], null, ['st:00000000000000000000000000000184', '⿰人黨'], [['⿰亻⿱𫩠黒', '184', '黑', '黒']]],
  ['𭴬', ['⿱里火'], null, ['st:00000000000000000000000000000185', '⿱里火'], [['⿱{68}火', '184', '里', '&X-00067;']]],
  // UCV 188's grid for 噲: 會 with its 一 on the middle stroke is 會󠄃, and no figure has 㑹's box under 亼 here.
  ['噲', ['⿰口會'], null, ['st:00000000000000000000000000000188', '⿰口會'], [],
    ['188', ['亼', '丁'], ['會', '㑹'], [['亼', '會', [['噲', 'char', '']]], ['丁', '會', [['⿰口會\u{E0103}', 'ids', '']]], ['亼', '㑹', []], ['丁', '㑹', []]]]],
  // A description the site names a form by, kept under its own text.
  ['⿰氵⿵冖月', ['⿰氵⿵冖月'], null, ['st:76da637d51dd3fa8c2692cfa10742c81', '⿰水骨']],
  // A character written as one component: nothing for the editor to start from, and a structure.
  ['一', [], null, ['st:00000000000000000000000000000002', '一']],
  ['島', ['⿹{47}山'], [{ text: '⿹{47}山', regions: 'GHTJKPV' }], ['st:00000000000000000000000000000047', '⿹{47}山']],
  ['岛', ['⿹{53}山'], null, ['st:00000000000000000000000000000053', '⿹{53}山']],
];
const substitutions: [string, string, number][] = [['氵', '水', 40], ['月', '⺼', 12], ['骨', '𩨗', 3], ['冂', '月', 2], ['{47}', '{53}', 5]];

// The component spread of atlas3Reference.test.ts's component tests: five components over the
// spread of characters, 一 past the component scan limit, and 滑 with its parts.
type Row = [string, number, number, number, number, number];
let seed = 7;
const random = () => (seed = (seed * 1103515245 + 12345) % 2 ** 31) / 2 ** 31;
const rows: Row[] = [['氵', 0, 3, 0x6ED1, 1, 1], ['水', 0, 3, 0x6ED1, 1, 1], ['骨', 0, 3, 0x6ED1, 1, 1], ['骨', 0, 3, 0x9AB0, 1, 1]];
for (let point = 0x4E00; point < 0x4E00 + 5000; point++) {
  const tier = Math.floor(random() * 3), size = 2 + Math.floor(random() * 12);
  for (const c of ['一', '口', '木', '水', '𠂉']) {
    if (c === '一' ? random() < 0.8 : random() < 0.15)
      rows.push([c, tier, size, point, 1 + Math.floor(random() * random() * 3), random() < 0.4 ? 1 : 0]);
  }
}
const W = 'ja/ばかり/副助詞', OTHER = 'ja/のみ/副助詞';


// The new layout: graphemes numbered in code point order with their family heads, the single code
// point names, 0004's tables, and the R2 objects.
const atlasDb = migrated('migrations-atlas');
const ids = new Map(cards.map((card, i) => [card.char, i + 1]));
for (const card of cards) {
  const head = (card.family ?? [card.char])[0];
  atlasDb.query('INSERT INTO graphemes(id,text,head) VALUES(?,?,?)').run(ids.get(card.char)!, card.char, head === card.char ? null : ids.get(head)!);
}
atlasDb.query('UPDATE graphemes SET head=? WHERE id=?').run(ids.get('春')!, ids.get('\u{3D307}')!);
for (const [query, code, rank] of aliases) if (!code.includes(' '))
  atlasDb.query('INSERT OR IGNORE INTO names(text,code_point,rank) VALUES(?,?,?)').run(query, parseInt(code.slice(2), 16), rank);
for (const [a, b, count] of substitutions) atlasDb.query('INSERT INTO component_variants(a,b,count) VALUES(?,?,?)').run(a, b, count);

const objects: Record<string, unknown> = {};
const summaries: Record<string, Record<string, Record<string, unknown>>> = {};
for (const card of cards) {
  const head = cp((card.family ?? [card.char])[0]), shard = await referenceShard(head, SUMMARY_DIGITS);
  ((summaries[shard] ??= {})[head] ??= {})[cp(card.char)] = dataOf(card);
}
for (const [shard, families] of Object.entries(summaries)) objects[`v3/reference/summary/${shard}.json.gz`] = families;
// names.json.gz as reference.names_list writes it.
const named: [string, string, number][] = [], plain = new Map<string, [string, number[], number[], number]>();
for (const card of cards) {
  const code = cp(card.char), found = /^(.*IDEOGRAPH-)([0-9A-F]{4,6})$/.exec(card.name ?? '');
  const point = card.char.codePointAt(0)!;
  if (!code.includes(' ') && found && parseInt(found[2], 16) === point && found[2].length === point.toString(16).toUpperCase().padStart(4, '0').length) {
    const group = plain.get(found[1]) ?? [found[1], [], [], 0];
    group[1].push(point - group[3]); group[2].push(card.occurrences); group[3] = point;
    plain.set(found[1], group);
  } else named.push([code, card.name ?? '', card.occurrences]);
}
objects['v3/reference/names.json.gz'] = { names: named, plain: [...plain.values()].map(g => g.slice(0, 3)) };
// Each card's object with its edges from both ends, in the order reference.py writes them.
const sortedEdges = [...edges].sort((x, y) => (x[0] < y[0] ? -1 : x[0] > y[0] ? 1 : 0) || (x[1] < y[1] ? -1 : x[1] > y[1] ? 1 : 0)
  || (x[2] < y[2] ? -1 : x[2] > y[2] ? 1 : 0) || (x[3] < y[3] ? -1 : x[3] > y[3] ? 1 : 0));
// The families of the cards of `chars`, each family whole, as reference.families_text writes them.
const familiesOf = (chars: string[]) => {
  const families: Record<string, Record<string, unknown>> = {};
  for (const char of chars) {
    const card = cards.find(c => c.char === char);
    if (!card) continue;
    const head = (card.family ?? [card.char])[0];
    families[cp(head)] ??= Object.fromEntries(cards.filter(c => (c.family ?? [c.char])[0] === head).map(c => [cp(c.char), dataOf(c)]));
  }
  return families;
};
for (const card of cards) {
  const variants = sortedEdges.flatMap(([a, b, relation, source, widens]) => [
    ...(a === card.char ? [[b, relation, source, '', 1, widens]] : []), ...(b === card.char ? [[a, relation, source, '', 1, widens]] : [])]);
  objects[`v3/reference/char/${cp(card.char).split(' ').join('-')}.json.gz`] = { grapheme: ids.get(card.char), data: dataOf(card), detail: {},
    variants, variant_families: familiesOf(variants.map(v => v[0] as string)), derived: [], substitutions: [], writes: [], writers: [], ids: {} };
}
for (const [reading, kanji] of Object.entries(readings)) {
  const name = `v3/reference/readings/${await referenceShard(reading, SUMMARY_DIGITS)}.json.gz`;
  objects[name] = { ...(objects[name] as object ?? {}), [reading]: { kanji, families: familiesOf(kanji.slice(0, 49)) } };
}
for (const [char, sequences, shapes, structure, ucv, grid] of structures) {
  const name = `v3/reference/ids/${await referenceShard(char, IDS_DIGITS)}.json.gz`;
  objects[name] = { ...(objects[name] as object ?? {}), [char]: grid ? [sequences, shapes, structure, ucv, grid] : ucv ? [sequences, shapes, structure, ucv] : structure ? [sequences, shapes, structure] : [sequences, shapes] };
}
// Component lists as reference.component_list writes them.
const byComponent = new Map<string, Row[]>();
for (const row of rows) byComponent.set(row[0], [...(byComponent.get(row[0]) ?? []), row]);
objects['v3/reference/structure.json.gz'] = { scheme: 'babelstone-ids', version: '2025-06-27', policy: 'structure-v1' };
objects['v3/reference/components/names.json.gz'] = { same: [...byComponent.keys()].join(''), other: { '⺡': '氵' } };
for (const [c, list] of byComponent) {
  const groups: [number, number, number[], number[]][] = [];
  let last = 0;
  for (const [, tier, size, point, n, direct] of [...list].sort((a, b) => a[1] - b[1] || a[2] - b[2] || a[3] - b[3])) {
    const group = groups.at(-1);
    if (group && group[0] === tier && group[1] === size) { group[2].push(point - last); group[3].push(n * 2 + direct); }
    else groups.push([tier, size, [point], [n * 2 + direct]]);
    last = point;
  }
  objects[`v3/reference/components/${cp(c)}.json.gz`] = { total: list.length, groups };
}

const reads: string[] = [];
const MEDIA = { get: async (name: string) => {
  reads.push(name);
  const value = objects[name];
  return value === undefined ? null : { arrayBuffer: async () => new Uint8Array(gzipSync(JSON.stringify(value))).buffer };
} };
const statements: string[] = [];
const newEnv = { ATLAS: d1(atlasDb, statements), MEDIA, CATALOGUE_LAG: '0' } as unknown as Env;
const ctx = { waitUntil: () => {}, passThroughOnException: () => {} } as unknown as ExecutionContext;
const ask = (q: string, limit?: number) => new URLSearchParams(limit === undefined ? { q } : { q, limit: String(limit) });

describe('the search fixture', () => {
  it('reads no object atlas3Reference.test.ts reads with other contents', async () => {
    const theirs = new Set([await referenceShard('U+3044', SUMMARY_DIGITS), await referenceShard('U+3046', SUMMARY_DIGITS)]);
    for (const shard of Object.keys(summaries)) expect(theirs.has(shard)).toBe(false);
    for (const [char] of structures) expect(await referenceShard(char, IDS_DIGITS)).not.toBe(await referenceShard('姥', IDS_DIGITS));
    expect(objects['v3/reference/char/U+3042-U+3099.json.gz']).toBeUndefined();
  });
});

describe('a character search', () => {
  // First in the file, so the isolate holds none of the objects yet.
  it('reads the name list, the summary shards of the families the query names, and one object for its kanji or 異体字', async () => {
    const summary = async (chars: string[]) => new Set(await Promise.all(chars.map(async c => `v3/reference/summary/${await referenceShard(cp(c), SUMMARY_DIGITS)}.json.gz`)));
    reads.length = 0;
    await suggest(newEnv, ask('とき', 8), ctx);
    expect(reads.filter(r => !r.includes('/summary/'))).toEqual(['v3/reference/names.json.gz',
      `v3/reference/readings/${await referenceShard('とき', SUMMARY_DIGITS)}.json.gz`]);
    expect(new Set(reads.filter(r => r.includes('/summary/')))).toEqual(await summary(['𛄤']));
    reads.length = 0;
    await suggest(newEnv, ask('鮓', 48), ctx);
    expect(reads.filter(r => !r.includes('/summary/'))).toEqual([`v3/reference/char/${cp('鮓')}.json.gz`]);
    expect(new Set(reads.filter(r => r.includes('/summary/')))).toEqual(await summary(['鮓']));
  });

  it('refuses a limit past 48', async () => {
    await expect(suggest(newEnv, ask('ね', 49), ctx)).rejects.toThrow('Invalid limit.');
  });

  it('lists each grapheme with all its forms, the forms the query found first', async () => {
    const chars = async (q: string) => (await suggest(newEnv, ask(q, 8), ctx)).items.map((item: { char: string }) => item.char);
    expect(await chars('𛄧')).toEqual(['𛄧', 'ね', 'ネ', '𛂒']);
    expect(await chars('ね')).toEqual(['ね', 'ネ', '𛂒', '𛄧', 'ぬ']);
    expect(await chars('とき')).toEqual(['𛄤', '時', '时', '旹', '刻', '鴇']);
    expect(await chars('鯡')).toEqual(['鯡', '𩹉']);
  });

  it('finds a character filed under a family whose shard does not hold it yet', async () => {
    const found = await suggest(newEnv, ask('\u{3D307}', 8), ctx);
    expect(found.items.map((item: { char: string }) => item.char)).toEqual(['\u{3D307}']);
    expect((await suggest(newEnv, ask('春', 8), ctx)).items.map((item: { char: string }) => item.char)).toEqual(['春']);
  });

  it('lists a small seal character only where every other form has its place', () => {
    // 殺's family and 箕's, from the character table: 53 Han forms and 12 small seal characters.
    const table = readFileSync(new URL('../../../../data/vocab/characters.tsv', import.meta.url), 'utf8').split('\n').map(line => line.split('\t'));
    const family = (head: string) => ({ code_point: head, grapheme: { code_point: head,
      members: table.filter(row => row[10] === head).map(row => ({ code_point: row[0], char: row[1] })).reverse() } });
    const found = [family('U+6BBA'), family('U+7B95')], cards = new Map(found.flatMap(f => f.grapheme.members).map(m => [m.code_point, m]));
    expect([found[0].grapheme.members.length, found[1].grapheme.members.length]).toEqual([42, 23]);
    const seal = (code: string) => /^U\+3[D-F]/.test(code);
    const listed = [...unlistedForms(found, cards).keys()];
    expect(listed.length).toBe(48);
    expect(listed.some(seal)).toBe(false);
    // 殺 alone leaves room for all of them, after the rest.
    const alone = [...unlistedForms([found[0]], cards).keys()];
    expect([alone.length, alone.slice(-6).every(seal), alone.slice(0, -6).some(seal)]).toEqual([41, true, false]);
  });

  it('finds the unified ideograph a compatibility ideograph stands for, and lists one only with crops', async () => {
    const answer = await suggest(newEnv, ask('\uf96f', 8), ctx);
    expect(answer.query).toBe('\uf96f');
    expect(answer.items.map((item: { char: string }) => item.char)).toEqual(['說', '説']);
    const chars = async (q: string) => (await suggest(newEnv, ask(q, 8), ctx)).items.map((item: { char: string }) => item.char);
    expect(await chars('説')).toEqual(['説', '說']);
    expect(await chars('\ufa55')).toEqual(['突', '\ufa55']);
    // 﨑 U+FA11 is a unified ideograph of the compatibility block.
    expect(await chars('\ufa11')).toEqual(['\ufa11']);
  });

  it('finds the kanji of a reading typed in historical kana by its modern spelling', async () => {
    const chars = async (q: string) => (await suggest(newEnv, ask(q, 8), ctx)).items.map((item: { char: string }) => item.char);
    expect(await chars('そうろう')).toEqual(['候']);
    expect(await chars('さふらふ')).toEqual(['候']);
    expect(await chars('サウラフ')).toEqual(['候']);
  });

  it('asks D1 for the names and the family heads only, each by key', async () => {
    statements.length = 0;
    await suggest(newEnv, ask('とき', 8), ctx);
    expect(statements).toEqual([namesQuery(), headsQuery()]);
    statements.length = 0;
    // A list of kanji alone has their cards from the reading's shard: no family head is asked for.
    expect((await suggest(newEnv, ask('こく', 8), ctx)).items.map((item: { char: string }) => item.char)).toEqual(['刻']);
    expect(statements).toEqual([namesQuery()]);
    const plan = (sql: string, ...args: unknown[]) => (atlasDb.query('EXPLAIN QUERY PLAN ' + sql).all(...(args as never[])) as { detail: string }[]).map(r => r.detail);
    expect(plan(namesQuery(), 'a', 'b', 'c')).toEqual(['SEARCH names USING PRIMARY KEY (text=?)', 'USE TEMP B-TREE FOR GROUP BY']);
    const heads = plan(headsQuery(), JSON.stringify(['時']));
    expect(heads.filter(d => d.startsWith('SCAN') && !d.includes('json_each'))).toEqual([]);
    expect(heads).toContain('SEARCH g USING INDEX sqlite_autoindex_graphemes_1 (text=?)');
    expect(heads).toContain('SEARCH h USING INTEGER PRIMARY KEY (rowid=?) LEFT-JOIN');
  });

  it('finds CJK Extension J characters (U+323B0–U+3347F) by character or code point even when absent from the reference table', async () => {
    for (const [query, char, code] of [
      ['𲴳', '𲴳', 'U+32D33'],
      ['U+32D33', '𲴳', 'U+32D33'],
      ['\u{323B0}', '\u{323B0}', 'U+323B0'],
      ['\u{3347F}', '\u{3347F}', 'U+3347F'],
    ]) {
      const found = await suggest(newEnv, ask(query, 8), ctx);
      expect(found.total).toBe(1);
      expect(found.items).toHaveLength(1);
      expect(found.items[0]).toMatchObject({
        code_point: code,
        char,
        name: `CJK UNIFIED IDEOGRAPH-${code.slice(2)}`,
        script: 'han',
        kind: 'han',
        age: '17.0',
        block: 'CJK Unified Ideographs Extension J',
        rank: 0,
      });
    }
    const outside = await suggest(newEnv, ask('\u{33480}', 8), ctx);
    expect(outside.items).toEqual([]);
  });

  it('finds the character a Rare Character Compendium code names by its record description', async () => {
    const real = globalThis.fetch, asked: string[] = [];
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input); asked.push(url);
      if (url === WORKING_SET_TABLE) return new Response('', { status: 404 });
      const body = url.endsWith('R%2B1929') ? [{ id: 6441, ids: '⿰石解', layout: null, cover_key: null }] : [];
      return Response.json(body);
    }) as typeof fetch;
    try {
      for (const query of ['R+1929', 'r+1929', 'R 1929']) {
        const found = await suggest(newEnv, ask(query, 8), ctx);
        expect(found.items).toHaveLength(1);
        expect(found.items[0]).toMatchObject({ char: '⿰石解', script: 'han', kind: 'han', name: null, rare: { code: 'R+1929' }, rank: 0 });
      }
      expect(asked.filter(url => url !== WORKING_SET_TABLE).every(url => url === 'https://rare.glyphatlas.org/api/records?q=R%2B1929')).toBe(true);
      // A code no record has leaves the search to its other answers.
      expect((await suggest(newEnv, ask('R+0FFF', 8), ctx)).items.some((item: { rare?: unknown }) => item.rare)).toBe(false);
    } finally {
      globalThis.fetch = real;
      forgetWorkingSet();
    }
  });

  it('finds an IRG Working Set 2024 candidate by serial, source reference or description, labelled Extension K (planned)', async () => {
    const real = globalThis.fetch;
    globalThis.fetch = (async (input: RequestInfo | URL) => String(input) === WORKING_SET_TABLE
      ? new Response(TABLE) : new Response('', { status: 404 })) as typeof fetch;
    try {
      const first = async (query: string) => (await suggest(newEnv, ask(query, 8), ctx)).items[0];
      for (const query of ['WS2024-00003', 'ws2024-3', 'GZ-3932501', 'UTC-03396', '⿰㐅丂']) {
        expect(await first(query)).toMatchObject({ char: '⿰㐅丂', name: null, rank: 0,
          irg: [{ code: 'WS2024-00003', sources: ['GZ-3932501'], status: 'active', planned: 'ext_k' }] });
      }
      // A withdrawn candidate keeps its serial without the label.
      expect((await first('TC-1234')).irg).toMatchObject([{ code: 'WS2024-00005', status: 'withdrawn', planned: null }]);
      // A candidate unified into an encoded character is that character.
      expect(await first('KC-07952')).toMatchObject({ char: '刻', code_point: 'U+523B' });
      expect((await first('KC-07952')).irg).toBeUndefined();
      // No code point is ever made up for a candidate.
      expect((await first('WS2024-00003')).code_point).toBe('U+2FF0 U+3405 U+4E02');
    } finally {
      globalThis.fetch = real;
      forgetWorkingSet();
    }
  });

  it('attaches Rare Character Compendium records when searching by IDS, whether attested or unattested', async () => {
    const real = globalThis.fetch, asked: string[] = [];
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input); asked.push(url);
      if (url === WORKING_SET_TABLE) return new Response('', { status: 404 });
      if (url === 'https://rare.glyphatlas.org/api/match?ids=%E2%BF%B0%E7%9F%B3%E8%A7%A3') {
        return Response.json([{ id: 6441, ids: '⿰石解' }]);
      }
      if (url === 'https://rare.glyphatlas.org/api/match?ids=%E2%BF%B1%E5%B1%B1%E5%8C%96') {
        return Response.json([{ id: 9, ids: '⿱山化' }, { id: 42, ids: '⿱山化' }]);
      }
      if (url === 'https://rare.glyphatlas.org/api/match?ids=%E2%BF%B0%E6%9C%A8%E6%9C%A8') {
        return Response.json([{ id: 16, ids: '⿰木木' }]);
      }
      if (url.startsWith(HAN_INPUT_ORIGIN)) return new Response('', { status: 404 });
      return Response.json([]);
    }) as typeof fetch;
    try {
      // Unattested IDS (typed directly or as code points) gets composed card tagged with R+1929.
      for (const query of ['⿰石解', 'U+2FF0 U+77F3 U+89E3']) {
        const found = await suggest(newEnv, ask(query, 8), ctx);
        expect(found.items).toHaveLength(1);
        expect(found.items[0]).toMatchObject({ char: '⿰石解', code_point: 'U+2FF0 U+77F3 U+89E3', rare: { code: 'R+1929' }, rank: 0 });
      }
      const long = '⿰'.repeat(26) + '&X-00087;'.repeat(27);
      expect((await suggest(newEnv, ask(long, 8), ctx)).items[0]).toMatchObject({ char: long });
      // Homographs sharing an IDS keep the primary code and list all matched codes.
      const homographs = await suggest(newEnv, ask('⿱山化', 8), ctx);
      expect(homographs.items).toHaveLength(1);
      expect(homographs.items[0]).toMatchObject({ char: '⿱山化', rare: { code: 'R+0009', codes: ['R+0009', 'R+002A'] }, rank: 0 });
      // Attested IDS already in Glyph Atlas attaches `rare` to the existing card without duplicating rows.
      const attested = await suggest(newEnv, ask('⿰木木', 8), ctx);
      expect(attested.items).toHaveLength(1);
      expect(attested.items[0]).toMatchObject({ char: '⿰木木', occurrence_count: 5, rare: { code: 'R+0010' }, rank: 0 });
      // Graceful fallback when rare.glyphatlas.org is unavailable.
      globalThis.fetch = (async () => { throw new Error('offline'); }) as unknown as typeof fetch;
      const fallbackUnattested = await suggest(newEnv, ask('⿰石解', 8), ctx);
      expect(fallbackUnattested.items).toHaveLength(1);
      expect(fallbackUnattested.items[0].rare).toBeUndefined();
      const fallbackAttested = await suggest(newEnv, ask('⿰木木', 8), ctx);
      expect(fallbackAttested.items).toHaveLength(1);
      expect(fallbackAttested.items[0]).toMatchObject({ char: '⿰木木', occurrence_count: 5 });
      expect(fallbackAttested.items[0].rare).toBeUndefined();
    } finally {
      globalThis.fetch = real;
      forgetWorkingSet();
    }
  });

  it('supports han-input parity: bare code points, IDS-to-char matching, arithmetic composition, multi-clue, roles, strokes, codes, and glosses', async () => {
    const real = globalThis.fetch;
    const files: Record<string, string> = {
      'chars.tsv.gz': '滑\t20\t13\t水\n候\t30\t10\t人\n時\t10\t10\t日\n',
      'variants.json.gz': JSON.stringify({ component: {} }),
      'roles.tsv.gz': '滑\t氵\t骨\trcc\t⿰氵骨\tcmn\thuá\t\n',
      ...Object.fromEntries(Object.entries(Object.groupBy([['氵', '滑'], ['石', '磆'], ['骨', '磆']], ([part]) => `p/${partBucket(part)}.gz`))
        .map(([key, rows]) => [key, rows!.map(row => row.join('\t') + '\n').join('')])),
      [`c/${codeBucket(fold('ebbb'))}.gz`]: 'ebbb\tebbb\tcangjie5\t滑\n',
      [`m/${wordBucket('slippery')}.gz`]: 'slippery\t滑\n',
    };
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url === `https://rare.glyphatlas.org/api/match?ids=${encodeURIComponent('⿰氵骨')}`) return Response.json([{ id: 7, ids: '⿰氵骨' }]);
      if (url === `https://rare.glyphatlas.org/api/match?ids=${encodeURIComponent('⿱氵骨')}`)
        return Response.json([{ id: 8, ids: '⿱氵骨', relations: [{ character: '巖', relationship: 'homograph' }, { character: '候', relationship: 'erroneous' }] },
          { id: 11, ids: '⿱氵骨', relations: [{ character: '巖', relationship: 'variant' }] }]);
      if (url === `https://rare.glyphatlas.org/api/match?ids=${encodeURIComponent('⿰石骨')}`)
        return Response.json([{ id: 9, ids: '⿰石骨', relations: [{ character: '時', relationship: 'homograph' }] }]);
      if (url === `https://rare.glyphatlas.org/api/match?ids=${encodeURIComponent('⿰氵⿵冖月')}`) return Response.json([{ id: 10, ids: '⿰氵⿵冖月', encoded: '滑' }]);
      if (url.startsWith(`${HAN_INPUT_ORIGIN}/data/`)) {
        const key = url.slice(`${HAN_INPUT_ORIGIN}/data/`.length);
        if (key in files) {
          return new Response(gzipSync(Buffer.from(files[key], 'utf8')), {
            status: 200,
            headers: { 'content-type': 'application/gzip' },
          });
        }
      }
      return new Response('', { status: 404 });
    }) as typeof fetch;
    try {
      // Bare code point without `+`
      expect((await suggest(newEnv, ask('u6ed1', 8), ctx)).items.map((i: { char: string }) => i.char)).toEqual(['滑']);
      // An encoded character a typed or composed IDS sequence describes leads; the sequence's own card stays
      expect((await suggest(newEnv, ask('⿰氵骨', 8), ctx)).items).toMatchObject([{ char: '滑', rank: 0, spelled: true }, { char: '⿰氵骨', rank: 0, rare: { code: 'R+0007' } }]);
      // The canonical reading of the IDS finds the same character though the components are written
      // in their unified shapes rather than the description's own.
      expect((await suggest(newEnv, ask('⿰水骨', 8), ctx)).items).toMatchObject([{ char: '滑', rank: 0, spelled: true }, { char: '⿰水骨', rank: 0 }]);
      // A character described by the same parts grouped otherwise leads too: 突 is ⿱穴犬, and 穴 ⿱宀八
      expect((await suggest(newEnv, ask('⿳宀八犬', 8), ctx)).items).toMatchObject([{ char: '突', rank: 0, spelled: true }, { char: '⿳宀八犬', rank: 0 }]);
      // A Compendium record encoded as a character is that character, coded; it is no grapheme of its own
      expect((await suggest(newEnv, ask('⿰氵⿵冖月', 8), ctx)).items).toMatchObject([{ char: '滑', rank: 0, spelled: true, rare: { code: 'R+000A' } }]);
      expect((await suggest(newEnv, ask('氵+骨', 8), ctx)).items).toMatchObject([{ char: '滑', rank: 0, spelled: true }, { char: '⿰氵骨', rare: { code: 'R+0007' } }]);
      // A character the sequence spells that has no card of its own (磆) leaves the described card, and a
      // homograph record keeps it a grapheme of its own
      expect((await suggest(newEnv, ask('⿰石骨', 8), ctx)).items).toMatchObject([{ char: '⿰石骨', rare: { code: 'R+0009' } }]);
      // A record that is a written form of an encoded character files under it: the character leads, the
      // record's form follows in its grapheme, then the matching encoded characters. Each record files: one
      // under a character with no card of its own (巖) files under the bare character
      const filed = (await suggest(newEnv, ask('⿱氵骨', 8), ctx)).items;
      expect(filed.map((i: { char: string }) => i.char)).toEqual(['候', '⿱氵骨', '巖', '⿱氵骨', '滑']);
      expect(filed[1]).toMatchObject({ rank: 0, spelled: true, rare: { code: 'R+0008' }, grapheme: { char: filed[0].grapheme?.char ?? '候' } });
      expect(filed[3]).toMatchObject({ rank: 0, spelled: true, rare: { code: 'R+000B' }, grapheme: { char: '巖' } });
      // Multi-clue intersection (component + stroke count)
      expect((await suggest(newEnv, ask('氵 13畫', 8), ctx)).items.map((i: { char: string }) => i.char)).toEqual(['滑']);
      // Scoped input method code, component role, and Wiktionary meaning
      expect((await suggest(newEnv, ask('cangjie5:ebbb', 8), ctx)).items.map((i: { char: string }) => i.char)).toEqual(['滑']);
      expect((await suggest(newEnv, ask('形旁:氵 聲旁:骨', 8), ctx)).items.map((i: { char: string }) => i.char)).toEqual(['滑']);
      expect((await suggest(newEnv, ask('slippery', 8), ctx)).items.map((i: { char: string }) => i.char)).toEqual(['滑']);
    } finally {
      globalThis.fetch = real;
      forgetWorkingSet();
    }
  });

  it('recombines components across 2–3 Han characters in suggest() (部件重組: 搖木 -> 榣, 𢪮)', async () => {
    const real = globalThis.fetch;
    forgetHanInputCache();
    const files: Record<string, string> = {
      'chars.tsv.gz': '搖\t100\t13\t手\n木\t50\t4\t木\n扌\t999\t3\t手\n䍃\t999\t10\t缶\n榣\t200\t14\t木\n𢪮\t300\t7\t手\n',
      'variants.json.gz': JSON.stringify({ component: {} }),
      [`i/${partBucket('搖')}.gz`]: '搖\t⿰扌䍃\tGHTJKV\tsrc\n',
      [`g/${runBucket('木䍃')}.gz`]: '木䍃\t榣\t⿰榣\n',
      [`g/${runBucket('扌木')}.gz`]: '扌木\t𢪮\t⿰𢪮\n',
    };
    globalThis.fetch = (async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.startsWith(`${HAN_INPUT_ORIGIN}/data/`)) {
        const key = url.slice(`${HAN_INPUT_ORIGIN}/data/`.length);
        if (key in files) {
          return new Response(gzipSync(Buffer.from(files[key], 'utf8')), {
            status: 200,
            headers: { 'content-type': 'application/gzip' },
          });
        }
      }
      return new Response('', { status: 404 });
    }) as typeof fetch;
    try {
      const res = await suggest(newEnv, ask('搖木', 8), ctx);
      expect(res.match_kind).toBe('components');
      expect(res.more).toBe(0);
      expect(res.recombination).toEqual({ elements: ['搖', '木', '扌', '䍃'], exact_count: 2, within_count: 0 });
      expect(res.items).toMatchObject([
        { char: '榣', code_point: 'U+69A3', rank: 7, recombined: 'exact', recombined_ids: '⿰木䍃' },
        { char: '𢪮', code_point: 'U+22AAE', rank: 7, recombined: 'exact', recombined_ids: '⿰扌木' },
      ]);
      // Pagination overflow sets more > 0 when additional recombined hits exist
      const paged = await suggest(newEnv, ask('搖木', 1), ctx);
      expect(paged.items).toHaveLength(1);
      expect(paged.more).toBe(1);
    } finally {
      globalThis.fetch = real;
      forgetHanInputCache();
    }
  });
});

describe('a component search', () => {
  it('reads a typed form as its component and finds nothing for a component no name gives', async () => {
    expect(await componentMatches(newEnv, new Map([['⺡', 1], ['骨', 1]]), 8)).toEqual({ codes: ['U+6ED1'], more: false });
    expect(await componentMatches(newEnv, new Map([['⺡', 1], ['月', 1]]), 8)).toEqual({ codes: [], more: false });
  });
});

describe("the IDS editor's structure", () => {
  it('answers with its sequences, shapes and substitutes, kept at the edge by the catalogue version', async () => {
    expect(await idsOf(newEnv, ctx, 'https://new.test', '滑')).toEqual({ char: '滑', sequences: ['⿰氵骨'],
      shapes: [{ text: '⿰氵骨', regions: 'GTJ' }, { text: '⿰氵⿵冖月', regions: 'K' }],
      structure: { id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨' }, ucv: [], grid: null,
      substitutes: { '氵': [{ char: '水', count: 40 }], '骨': [{ char: '𩨗', count: 3 }] } });
    expect([...edge.keys()].some(key => key.startsWith('https://new.test/layers/ids?c=%E6%BB%91&v='))).toBe(true);
    // Its UCV forms, with a numbered part written as its identifier.
    expect((await idsOf(newEnv, ctx, 'https://new.test', '儻')).ucv).toEqual([{ text: '⿰亻⿱𫩠黒', ucv: '184', was: '黑', became: '黒' }]);
    expect((await idsOf(newEnv, ctx, 'https://new.test', '𭴬')).ucv).toEqual([{ text: '⿱&X-00067;火', ucv: '184', was: '里', became: '&X-00067;' }]);
    // Its UCV grid, every row and column kept, an empty cell included.
    expect((await idsOf(newEnv, ctx, 'https://new.test', '噲')).grid).toEqual({ ucv: '188', rows: ['亼', '丁'], cols: ['會', '㑹'], cells: [
      { row: '亼', col: '會', forms: [{ text: '噲', kind: 'char', mj: '' }] },
      { row: '丁', col: '會', forms: [{ text: '⿰口會\u{E0103}', kind: 'ids', mj: '' }] },
      { row: '亼', col: '㑹', forms: [] }, { row: '丁', col: '㑹', forms: [] }] });
    await expect(idsOf(newEnv, ctx, 'https://new.test', '')).rejects.toThrow('Name one character.');
    await expect(idsOf(newEnv, ctx, 'https://new.test', '滑骨')).rejects.toThrow('Name one character.');
  });

  it('groups a structure under the one it is another layout of, unless a reader folded that one into it', async () => {
    const meet = 'st:8809517f55e2790006eb57615ce80656', beside = 'st:ad2b2b78de86a82256b5b47ad68053dd', other = 'st:00000000000000000000000000000009', at = '2026-11-24T00:00:00Z';
    const part = { id: beside, label: '⿰辵禺', by: [], chars: ['𽓻'] };
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '遇𽓻')).toEqual({ items: [{ id: meet, label: '⿺辶禺', chars: ['遇', '𽓻'], folded: [part] }] });
    expect((await idsOf(newEnv, ctx, 'https://new.test', '𽓻') as any).structure).toEqual({ id: beside, label: '⿰辵禺' });
    for (const [id, label] of [[meet, '⿺辶禺'], [beside, '⿰辵禺'], [other, '骨']])
      atlasDb.query("INSERT OR IGNORE INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES(?,?,'babelstone-ids','v','structure-v1','u',?)").run(id, label, at);
    const fold = (from: string, into: string) => atlasDb.query("INSERT OR REPLACE INTO current_claims(subject,predicate,scope,slot,status,object,members,supporting,claims,resolver,at) VALUES(?,'folds_into','','','asserted',?,'[]','[]',?,'ledger-r1',?)")
      .run(from, into, JSON.stringify([{ asserted_by: 'reader', standing: true }]), at);
    fold(meet, other);
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '遇𽓻')).toEqual({ items: [{ id: other, label: '骨', chars: ['遇', '𽓻'],
      folded: [{ id: meet, label: '⿺辶禺', by: ['reader'], chars: ['遇'] }, { ...part, parent: meet }] }] });
    // What stands there does not depend on what else is asked for, and folds and layouts lead to one end, preserving intermediate ancestors.
    expect((await structuresOf(newEnv, ctx, 'https://new.test', '𽓻')).items).toEqual([{ id: other, label: '骨', chars: ['𽓻'],
      folded: [{ id: meet, label: '⿺辶禺', by: ['reader'], chars: [] }, { ...part, parent: meet }] }]);
    const ji = await structureId('⿰辵丌', 'babelstone-ids', 'structure-v1'), end = await structureId('⿺辶丌', 'babelstone-ids', 'structure-v1');
    atlasDb.query("INSERT OR IGNORE INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES(?,'⿰辵丌','babelstone-ids','v','structure-v1','u',?)").run(ji, at);
    fold(meet, ji);
    expect((await structuresOf(newEnv, ctx, 'https://new.test', '遇𽓻')).items.map(group => [group.id, group.label, group.chars])).toEqual([[end, '⿺辶丌', ['遇', '𽓻']]]);
    fold(meet, beside);
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '遇𽓻')).toEqual({ items: [{ id: beside, label: '⿰辵禺', chars: ['遇', '𽓻'],
      folded: [{ id: meet, label: '⿺辶禺', by: ['reader'], chars: ['遇'] }] }] });
    atlasDb.run("DELETE FROM current_claims WHERE predicate='folds_into'");
  });

  it('groups the characters and descriptions named by the structure they share and leaves out one with none', async () => {
    // 滑 U+F904 is a compatibility ideograph of 滑.
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '滑磆骨滑\uf904⿰氵⿵冖月⿰石月')).toEqual({ items: [
      { id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', chars: ['滑', '磆', '\uf904', '⿰氵⿵冖月'] },
      { id: await structureId('⿰石月', 'babelstone-ids', 'structure-v1'), label: '⿰石月', chars: ['⿰石月'] }] });
    expect([...edge.keys()].some(key => key.startsWith('https://new.test/layers/structures/derived?c='))).toBe(true);
    // A form a reader filed stands under that structure, whatever its description gives, and one with
    // no description stands where it was filed.
    const at = '2026-11-16T00:00:00Z', other = 'st:00000000000000000000000000000002';
    for (const [id, label] of [['st:76da637d51dd3fa8c2692cfa10742c81', '⿰水骨'], [other, '一']])
      atlasDb.query("INSERT INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES(?,?,'babelstone-ids','v','structure-v1','u',?)").run(id, label, at);
    for (const [name, structure] of [['磆', other], ['⿰石月', 'st:76da637d51dd3fa8c2692cfa10742c81']] as const) {
      atlasDb.query("INSERT INTO current_claims(subject,predicate,scope,slot,status,object,members,supporting,claims,resolver,at) VALUES(?,'has_structure','',?,'asserted',?,?,'[]',?,'ledger-r1',?)")
        .run((await formNamed(name))!, structure, structure, JSON.stringify([{ object: structure }]), JSON.stringify([{ asserted_by: 'reader', standing: true }]), at);
    }
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '滑磆⿰石月')).toEqual({ items: [
      { id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', chars: ['滑', '⿰石月'], claimed: { '⿰石月': ['reader'] } },
      { id: other, label: '一', chars: ['磆'], claimed: { '磆': ['reader'] } }] });
    // A form readers filed under two structures stands under the one more of them name; the other is listed.
    atlasDb.query("INSERT INTO current_claims(subject,predicate,scope,slot,status,object,members,supporting,claims,resolver,at) VALUES(?,'has_structure','',?,'asserted',?,?,'[]',?,'ledger-r1',?)")
      .run((await formNamed('⿰石月'))!, other, other, JSON.stringify([{ object: other }]),
        JSON.stringify([{ asserted_by: 'ann', standing: true }, { asserted_by: 'bob', standing: true }, { asserted_by: 'gone', standing: false }]), at);
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '滑⿰石月')).toEqual({ items: [
      { id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', chars: ['滑'] },
      { id: other, label: '一', chars: ['⿰石月'], claimed: { '⿰石月': ['ann', 'bob'] } }],
      filed: { '⿰石月': [{ id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', by: ['reader'] }] } });
    // Claims that cannot be read leave what the descriptions give.
    const broken = { ...newEnv, ATLAS: { prepare: (sql: string) => /has_structure|folds_into/.test(sql) ? { bind: () => ({ all: async () => { throw new Error('D1 busy') } }) } : newEnv.ATLAS.prepare(sql) } } as unknown as Env;
    expect(await structuresOf(broken, ctx, 'https://new.test', '滑⿰石月')).toEqual({ items: [
      { id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', chars: ['滑'] },
      { id: await structureId('⿰石月', 'babelstone-ids', 'structure-v1'), label: '⿰石月', chars: ['⿰石月'] }] });
    atlasDb.run("DELETE FROM current_claims WHERE predicate='has_structure' AND object=? AND subject=?", [other, (await formNamed('⿰石月'))!]);
    // A structure a reader folded stands under the other: its names join that group, listed in `folded`.
    atlasDb.query("INSERT INTO current_claims(subject,predicate,scope,slot,status,object,members,supporting,claims,resolver,at) VALUES(?,'folds_into','','','asserted',?,'[]','[]',?,'ledger-r1',?)")
      .run(other, 'st:76da637d51dd3fa8c2692cfa10742c81', JSON.stringify([{ asserted_by: 'reader', standing: true }]), at);
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '滑磆⿰石月')).toEqual({ items: [
      { id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', chars: ['滑', '磆', '⿰石月'], claimed: { '磆': ['reader'], '⿰石月': ['reader'] },
        folded: [{ id: other, label: '一', by: ['reader'], chars: ['磆'] }] }] });
    // Another structure the form was filed under is listed with where it stands, when it is folded.
    const third = 'st:00000000000000000000000000000003';
    atlasDb.query("INSERT INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES(?,'二','babelstone-ids','v','structure-v1','u',?)").run(third, at);
    atlasDb.query("INSERT INTO current_claims(subject,predicate,scope,slot,status,object,members,supporting,claims,resolver,at) VALUES(?,'has_structure','',?,'asserted',?,?,'[]',?,'ledger-r1',?)")
      .run((await formNamed('磆'))!, third, third, JSON.stringify([{ object: third }]), JSON.stringify([{ asserted_by: 'ann', standing: true }, { asserted_by: 'bob', standing: true }]), at);
    expect((await structuresOf(newEnv, ctx, 'https://new.test', '滑磆') as any).filed).toEqual({ '磆': [{ id: other, label: '一', by: ['reader'], head: 'st:76da637d51dd3fa8c2692cfa10742c81' }] });
    atlasDb.run("DELETE FROM current_claims WHERE predicate IN ('has_structure','folds_into')");
    // A regional shape is no key of the shards: named with its character, it has that character's structure.
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '⿰氵⿵冖月⿰氵骨')).toEqual({ items: [
      { id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', chars: ['⿰氵⿵冖月', '⿰氵骨'] }] });
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '⿰氵⿵冖月⿰氵骨', '滑')).toEqual({ items: [
      { id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', chars: ['⿰氵⿵冖月', '⿰氵骨'] }] });
    // Named with several, each has its own character's.
    const several = await structuresOf(newEnv, ctx, 'https://new.test', '⿰氵⿵冖月⿰氵骨', '遇滑骨');
    expect(several.items).toEqual([{ id: 'st:76da637d51dd3fa8c2692cfa10742c81', label: '⿰水骨', chars: ['⿰氵⿵冖月', '⿰氵骨'] }]);
    await expect(structuresOf(newEnv, ctx, 'https://new.test', '')).rejects.toThrow('Name a character.');
  });

  it('derives the structure of a description the reference shards do not hold from its IDS', async () => {
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '⿰山今')).toEqual({ items: [
      { id: await structureId('⿰山今', 'babelstone-ids', 'structure-v1'), label: '⿰山今', chars: ['⿰山今'] }] });
    // A component shape the IRG unifies, a named part, and a character a description spells.
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '⿰户今⿱⿰亻匕木⿱自大')).toEqual({ items: [
      { id: await structureId('⿰戶今', 'babelstone-ids', 'structure-v1'), label: '⿰戶今', chars: ['⿰户今'] },
      { id: await structureId('⿱化木', 'babelstone-ids', 'structure-v1'), label: '⿱化木', chars: ['⿱⿰亻匕木'] },
      { id: await structureId('⿱自犬', 'babelstone-ids', 'structure-v1'), label: '⿱自犬', chars: ['⿱自大'] }] });
  });

  it('auto-assigns supplemental Extension J and seal-ids characters while leaving undecomposable ones unassigned', async () => {
    const res = await structuresOf(newEnv, ctx, 'https://new.test', '\u{33053}\u{33059}\u{3E8BD}\u{3E8BE}');
    expect(res).toEqual({
      items: [
        { id: await structureId('⿸𬼀見', 'babelstone-ids', 'structure-v1'), label: '⿸𬼀見', chars: ['\u{33053}'] },
        { id: await structureId('⿰雐見', 'babelstone-ids', 'structure-v1'), label: '⿰雐見', chars: ['\u{33059}'] },
        { id: await structureId('⿰雚見', 'babelstone-ids', 'structure-v1'), label: '⿰雚見', chars: ['\u{3E8BD}'] },
      ],
    });
  });

  it('derives one structure for an IDS, its expanded name and its regional component shape', async () => {
    const one = { id: await structureId('⿰目墨', 'babelstone-ids', 'structure-v1'), label: '⿰目墨' };
    for (const label of ['⿰目墨', '⿰目⿱黑土', '⿰目⿱黒土']) {
      expect(await structuresOf(newEnv, ctx, 'https://new.test', label, '', '', true)).toEqual({
        items: [{ ...one, chars: [label] }],
      });
    }
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '⿹&X-00047;山', '', '', true)).toEqual({
      items: [{ id: await structureId('⿹{47}山', 'babelstone-ids', 'structure-v1'), label: '⿹&X-00047;山', chars: ['⿹&X-00047;山'] }],
    });
    // A derived label keeps its own structure instead of standing under its layout head.
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '⿰辵禺', '', '', true)).toEqual({
      items: [{ id: await structureId('⿰辵禺', 'babelstone-ids', 'structure-v1'), label: '⿰辵禺', chars: ['⿰辵禺'] }],
    });
    // A custom-ids row written before the canonical identity keeps its id for the label, including
    // when written with a non-canonical regional spelling.
    const legacy = await structureId('⿰木𡗗', 'custom-ids', 'custom-v1');
    const regionalLegacy = await structureId('⿰户木', 'custom-ids', 'custom-v1');
    const at = '2026-12-06T00:00:00Z';
    atlasDb.query("INSERT OR IGNORE INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES(?,?,'custom-ids','1','custom-v1','u',?)")
      .run(legacy, '⿰木𡗗', at);
    atlasDb.query("INSERT OR IGNORE INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES(?,?,'custom-ids','1','custom-v1','u',?)")
      .run(regionalLegacy, '⿰户木', at);
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '⿰木𡗗⿰户木', '', '', true)).toEqual({
      items: [
        { id: legacy, label: '⿰木𡗗', chars: ['⿰木𡗗'] },
        { id: regionalLegacy, label: '⿰户木', chars: ['⿰户木'] },
      ],
    });
  });

  it('normalises BabelStone numbered parts in sequences, shapes and structure labels to &X-NNNNN;', async () => {
    expect(await idsOf(newEnv, ctx, 'https://new.test', '島')).toMatchObject({
      char: '島',
      sequences: ['⿹&X-00047;山'],
      shapes: [{ text: '⿹&X-00047;山', regions: 'GHTJKPV' }],
      structure: { id: 'st:00000000000000000000000000000047', label: '⿹&X-00047;山' },
      substitutes: { '&X-00047;': [{ char: '&X-00053;', count: 5 }] },
    });
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '島岛')).toEqual({
      items: [
        { id: 'st:00000000000000000000000000000047', label: '⿹&X-00047;山', chars: ['島'] },
        { id: 'st:00000000000000000000000000000053', label: '⿹&X-00053;山', chars: ['岛'] },
      ],
    });
  });

  it('answers the structure of a character with no description to edit', async () => {
    const one = { id: 'st:00000000000000000000000000000002', label: '一' };
    expect(await idsOf(newEnv, ctx, 'https://new.test', '一')).toEqual({ char: '一', sequences: [], shapes: [], structure: one, ucv: [], grid: null, substitutes: {} });
    expect(await structuresOf(newEnv, ctx, 'https://new.test', '一')).toEqual({ items: [{ ...one, chars: ['一'] }] });
  });

  it('keeps board-added forms in structuresOf even when base chars fill the 48-char chunk limit', async () => {
    atlasDb.query(`INSERT OR REPLACE INTO structure_board_forms (grapheme, form, added_by, added_at) VALUES ('觀', '⿰山今', 'reader', '2026-12-22T00:00:00.000Z')`).run();
    try {
      const filler = Array.from({ length: 48 }, (_, i) => String.fromCodePoint(0x4E00 + i)).join('');
      const found = await structuresOf(newEnv, ctx, 'https://new.test', filler, '', '觀');
      expect(found.added).toContain('⿰山今');
      expect(found.items.some(group => group.chars.includes('⿰山今'))).toBe(true);
    } finally {
      atlasDb.query(`DELETE FROM structure_board_forms WHERE grapheme='觀' AND form='⿰山今'`).run();
    }
  });

  it('lists a substitute once where the description names both ends of its pair', async () => {
    // 骨 names 冂 and 月, which stand for each other.
    expect((await idsOf(newEnv, ctx, 'https://new.test', '骨') as { substitutes: unknown }).substitutes).toEqual({
      '冂': [{ char: '月', count: 2 }], '月': [{ char: '⺼', count: 12 }, { char: '冂', count: 2 }] });
  });

  it('reads the substitutes by either end of the pair', () => {
    const plan = (atlasDb.query('EXPLAIN QUERY PLAN ' + substitutesQuery(2)).all('氵', '骨', '氵', '骨') as { detail: string }[]).map(r => r.detail);
    expect(plan.filter(d => d.startsWith('SCAN'))).toEqual([]);
    expect(plan.some(d => /SEARCH component_variants USING (COVERING )?INDEX component_variant_b/.test(d))).toBe(true);
    expect(plan.some(d => /SEARCH component_variants USING PRIMARY KEY \(a=\?\)/.test(d))).toBe(true);
  });
});

describe('word choices', () => {
  const db = migrated('migrations-atlas');
  db.exec(`INSERT INTO words VALUES('${W}','ja','ばかり','副助詞'),('${OTHER}','ja','のみ','副助詞');`);
  const spelling = (word: string, char: string, source = 'dictionary') => db.query(`INSERT INTO word_spellings
    VALUES(?,?,?,'entry','attested','source','','','',NULL,NULL)`).run(word, char, source);
  const env = { ATLAS: d1(db) } as unknown as Env;

  it('offers the crop spellings first, narrows them to a typed reading, folds katakana, and lists distinct spellings', async () => {
    spelling(W, '計'); spelling(W, '計', 'other'); spelling(W, '許'); spelling(OTHER, '而已');
    expect(await wordChoices(env, '', ['計'])).toEqual([{ id: W, reading: 'ばかり', class: '副助詞', spellings: ['計', '許'] }]);
    expect(await wordChoices(env, 'ノ', ['計'])).toEqual([{ id: OTHER, reading: 'のみ', class: '副助詞', spellings: ['而已'] }]);
    expect((await wordChoices(env, 'バ', ['許', '許'])).map(r => r.id)).toEqual([W]);
    expect(await wordChoices(env, '', [])).toEqual([]);
    expect(await wordChoices(env, '%', [])).toEqual([]);
    expect(await wordChoices(env, '\u{10ffff}', [])).toEqual([]);
    expect(await wordChoices(env, '', ['a', 'b', 'c', 'd', '計'])).toEqual([]);
  });

  it('limits choices to twenty, keeping words spelled by the crop first', async () => {
    for (let i = 0; i < 25; i++) { db.query("INSERT INTO words VALUES(?,'ja',?,'名詞')").run('ja/あ' + i + '/名詞', 'あ' + i); spelling('ja/あ' + i + '/名詞', i % 2 ? '計' : '許') }
    const found = await wordChoices(env, 'ア', ['計']);
    expect(found).toHaveLength(20);
    expect(found.slice(0, 12).every(r => r.spellings.includes('計'))).toBe(true);
    // A crop spelling twenty words or more still finds the one a reading names.
    expect((await wordChoices(env, 'あ24', ['計', '許'])).map(r => r.id)).toEqual(['ja/あ24/名詞']);
  });

  it('uses keys and the spelling index without scanning', () => {
    const plans = [
      [wordChoicesQuery('spelling'), [JSON.stringify(['計'])]], [wordChoicesQuery('both'), [JSON.stringify(['計']), 'ja/ば', 'ja/ぱ']],
      [wordChoicesQuery('reading'), ['ja/ば', 'ja/ぱ']], [choiceSpellingsQuery(), [JSON.stringify([W])]],
    ] as [string, string[]][];
    const details = plans.map(([sql, args]) => (db.query('EXPLAIN QUERY PLAN ' + sql).all(...args) as { detail: string }[]).map(r => r.detail));
    for (const plan of details) expect(plan.filter(d => /^SCAN (words|word_spellings)\b/.test(d))).toEqual([]);
    expect(details[0].some(d => /SEARCH word_spellings USING COVERING INDEX word_spelling_spelling/.test(d))).toBe(true);
    expect(details[1].some(d => /SEARCH word_spellings USING COVERING INDEX word_spelling_spelling/.test(d))).toBe(true);
    expect(details[2]).toContain('SEARCH words USING PRIMARY KEY (id>? AND id<?)');
  });
});
