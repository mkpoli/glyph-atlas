// A publication's answers beyond the per-character counts (scripts/atlas3/answers.py): the browse page's
// counts by character and book, the corpus counts by character and material, each book's crops and
// glyphs, and the homepage sample. A count is the answer plus the `tally` rows above the pointer's
// generation, so a review shows at once.
import { codeNames } from './atlas3';
import { STYLE_NAMES, groupOf, type StyleGroup } from './atlas3Gallery';
import { categoryOf } from './category';
import type { Timing } from './timing';

type Json = any;

// The publication the answers come from, `v3/pointer.json` (scripts/atlas3/answers.py). An isolate
// reads it again after POINTER_HELD milliseconds, so a new publication shows within a minute.
export type Pointer = { pub: string; through_gen: number };
const POINTER_HELD = 60_000;
let pointer: { at: number; read: Promise<Pointer> } | null = null;
export function currentPointer(env: Env, now = Date.now()): Promise<Pointer> {
  if (pointer && now - pointer.at < POINTER_HELD) return pointer.read;
  const read = env.MEDIA.get('v3/pointer.json').then(async object => {
    if (!object) throw new Error('v3/pointer.json is missing');
    return await new Response(object.body.pipeThrough(new DecompressionStream('gzip'))).json() as Pointer;
  });
  const held = { at: now, read };
  read.catch(() => { if (pointer === held) pointer = null; });
  pointer = held;
  return read;
}

/** A text's code points as the site keys a grapheme: `U+306F U+3099`. */
export const codePoints = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');

// Answers are immutable under their publication, so an isolate keeps the last few it read: the counts
// (a few hundred kilobytes each) apart from the sample's shards, so a run of homepage visits never
// pushes the counts out.
const COUNTS_HELD = 8, SHARDS_HELD = 48, ANSWER_EDGE_SECONDS = 86400;
const counts = new Map<string, Promise<Json>>(), shards = new Map<string, Promise<Json>>();
export function answer(env: Env, pub: string, name: string, answers = counts, kept = COUNTS_HELD): Promise<Json> {
  const key = `v3/pub/${pub}/${name}`, hit = answers.get(key);
  if (hit) { answers.delete(key); answers.set(key, hit); return hit; }
  // A publication's answers never change once the pointer names it (answers.py moves the pointer last),
  // so the edge keeps each one it served for a day, as it keeps page bundles: an isolate new to a
  // publication reads it from R2 once per location.
  const read = (async () => {
    const edge = new Request(`https://glyphatlas.org/_answers/${key}`);
    let bytes = await caches.default.match(edge).then(hit => hit?.arrayBuffer() ?? null);
    if (!bytes) {
      const object = await env.MEDIA.get(key);
      if (!object) throw new Error(`${key} is missing`);
      bytes = await new Response(object.body).arrayBuffer();
      await caches.default.put(edge, new Response(bytes, { headers: { 'cache-control': `public, max-age=${ANSWER_EDGE_SECONDS}, immutable` } }))
        .catch(() => {});
    }
    return await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).json();
  })();
  read.catch(() => { if (answers.get(key) === read) answers.delete(key); });
  answers.set(key, read);
  while (answers.size > kept) answers.delete(answers.keys().next().value!);
  return read;
}

// A character's text and the key of the grapheme it is filed under.
export type CharInfo = { text: string; grapheme: string };
// The characters the answers do not name (one a review gave its first crop since the publication): one
// primary-key read each, with its family head.
export const charsQuery = () => `SELECT g.id,g.text,coalesce(h.text,g.text) AS head FROM json_each(?) j
  JOIN graphemes g ON g.id=j.value LEFT JOIN graphemes h ON h.id=g.head`;
export async function charsOf(env: Env, known: Record<string, [string, string]>, ids: Iterable<number>): Promise<Map<number, CharInfo>> {
  const out = new Map<number, CharInfo>(), missing: number[] = [];
  for (const id of new Set(ids)) {
    if (id === -1) continue;
    const found = known[id];
    if (found) out.set(id, { text: found[0], grapheme: found[1] });
    else missing.push(id);
  }
  if (missing.length) for (const row of (await env.ATLAS.prepare(charsQuery()).bind(JSON.stringify(missing))
    .all<{ id: number; text: string; head: string }>()).results) out.set(row.id, { text: row.text, grapheme: codePoints(row.head) });
  return out;
}

// The tally's deltas above a generation, both kinds in one primary-key range (`gen` leads the key).
// A delta of crops with no character (-1) names the family they are filed under.
export const tallyDeltasQuery = () => `SELECT kind,char,CASE WHEN char=-1 THEN family ELSE -1 END AS filed,book,production,style,state,quiz,sum(n) AS n FROM tally
  WHERE gen>? GROUP BY kind,char,filed,book,production,style,state,quiz`;
type Delta = { kind: number; char: number; filed: number; book: number; production: number; style: number; state: number; quiz: number; n: number };
// The deltas move only with a review, an undo or a publication, each of which moves the catalogue
// stamps, so an isolate keeps the last read under the publication, its generation and the stamps' key,
// and the edge keeps each read under the same key for DELTAS_EDGE_SECONDS: an isolate new to a key
// another has read takes its copy, and D1 reads every row above the generation once per location.
// A key is read before its deltas, so a copy is never older than the stamps that name it, and a
// reviewer's own save, which moves the stamps, is read afresh.
const DELTAS_EDGE_SECONDS = 300;
let deltasHeld: { key: string; read: Promise<Delta[]> } | null = null;
export function tallyDeltas(env: Env, pub: string, through: number, stamps: string): Promise<Delta[]> {
  const key = `${pub}|${through}|${stamps}`;
  if (deltasHeld?.key === key) return deltasHeld.read;
  const read = (async () => {
    const edge = new Request(`https://glyphatlas.org/_deltas/${encodeURIComponent(key)}?s=3`);
    const kept = await caches.default.match(edge).then(hit => hit ? hit.json() as Promise<Delta[]> : null).catch(() => null);
    if (kept) return kept;
    const rows = (await env.ATLAS.prepare(tallyDeltasQuery()).bind(through).all<Delta>()).results;
    await caches.default.put(edge, Response.json(rows, { headers: { 'cache-control': `public, max-age=${DELTAS_EDGE_SECONDS}` } })).catch(() => {});
    return rows;
  })();
  const held = { key, read };
  read.catch(() => { if (deltasHeld === held) deltasHeld = null; });
  deltasHeld = held;
  return read;
}

/** A collected crop count: character, book, production and category (-1 unknown; a review's delta has
 *  no category, `null`), review priority (a review's delta has none, `null`), state code and withheld
 *  flag (`quiz` 0). */
export type Facet = { char: number; book: number; production: number; category: number | null; priority: number | null;
  state: number; quiz: number; style: StyleGroup | null; n: number };
/** The collected crops by character, book, production, category, priority, state and withheld flag,
 *  with the characters they name, as they stand now. `stamps` is the catalogue key the deltas are held by.
 *  With `timing`, the pointer, the answer, the deltas, the codes and the characters are timed, and the
 *  deltas and the characters the answer does not name are counted. */
export async function collectedCounts(env: Env, stamps: string, timing?: Timing): Promise<{ pub: string; cells: Facet[]; chars: Map<number, CharInfo> }> {
  const timed = <T>(name: string, work: Promise<T>) => timing ? timing.beside(name, work) : work;
  const { pub, through_gen } = await timed('pointer', currentPointer(env));
  const [body, deltas, names] = await Promise.all([timed('facets-answer', answer(env, pub, 'facets.json.gz')),
    timed('deltas', tallyDeltas(env, pub, through_gen, stamps)), timed('codes', codeNames(env))]);
  timing?.note('deltas-read', `rows ${deltas.length}`);
  const categories = new Map([...names].filter(([key]) => key.startsWith('category:')).map(([key, name]) => [name, Number(key.slice(9))]));
  const cells: Facet[] = (body.cells as number[][]).map(([char, book, production, category, priority, state, quiz, n, styleGroup]) =>
    ({ char, book, production, category, priority, state, quiz, style: styleGroup !== undefined ? STYLE_NAMES[styleGroup] ?? null : null, n }));
  const collected = deltas.filter(d => d.kind === 0);
  const chars = await timed('chars', charsOf(env, body.chars, [...cells.map(c => c.char), ...collected.map(d => d.char)]));
  for (const { kind: _, filed: __, style, ...d } of collected) {
    const text = chars.get(d.char)?.text;
    cells.push({ ...d, style: groupOf(style === -1 ? null : style), category: text ? categories.get(categoryOf(text)) ?? null : null, priority: null });
  }
  return { pub, cells, chars };
}

/** A corpus glyph count: character, production (-1 unknown), state code, withheld flag and style group. */
export type GlyphCell = { char: number; production: number; state: number; quiz: number; style: StyleGroup | null; n: number };
/** The crops with no character that are filed under a family, of one kind. */
export type FiledCell = { family: number; kind: number; n: number };
/** The corpus glyphs with a character by character, production, state and withheld flag. With the
 *  catalogue key `stamps`, the reviews since the publication are added. */
export async function corpusCounts(env: Env, stamps: string | null): Promise<{ pub: string; cells: GlyphCell[]; chars: Map<number, CharInfo> }> {
  const { pub, through_gen } = await currentPointer(env);
  const [body, deltas] = await Promise.all([answer(env, pub, 'corpus.json.gz'), stamps === null ? [] : tallyDeltas(env, pub, through_gen, stamps)]);
  const cells: GlyphCell[] = (body.cells as number[][]).map(([char, production, state, quiz, n, styleGroup]) =>
    ({ char, production, state, quiz, style: styleGroup !== undefined ? STYLE_NAMES[styleGroup] ?? null : null, n }));
  for (const d of deltas) if (d.kind === 1 && d.char !== -1) cells.push({ char: d.char, production: d.production, state: d.state, quiz: d.quiz, style: groupOf(d.style === -1 ? null : d.style), n: d.n });
  return { pub, cells, chars: await charsOf(env, body.chars, cells.map(c => c.char)) };
}
/** The crops of both kinds with no character by family, the reviews since the publication among them,
 *  with the families' texts and graphemes. A publication that does not count them has none, and its
 *  reviews nothing to be counted from. */
export async function filedCounted(env: Env, stamps: string): Promise<{ cells: FiledCell[]; chars: Map<number, CharInfo> }> {
  const { pub, through_gen } = await currentPointer(env);
  const [body, deltas] = await Promise.all([answer(env, pub, 'corpus.json.gz'), tallyDeltas(env, pub, through_gen, stamps)]);
  if (!body.filed) return { cells: [], chars: new Map() };
  const cells: FiledCell[] = (body.filed as number[][]).map(([family, kind, n]) => ({ family, kind, n }));
  for (const d of deltas) if (d.char === -1 && d.filed !== -1) cells.push({ family: d.filed, kind: d.kind, n: d.n });
  return { cells, chars: await charsOf(env, body.chars, cells.map(c => c.family)) };
}

/** Each book's collected crops and corpus glyphs at the publication, by book id. */
export async function bookCounts(env: Env): Promise<{ pub: string; books: Map<number, [number, number]> }> {
  const { pub } = await currentPointer(env);
  const body = await answer(env, pub, 'books.json.gz');
  return { pub, books: new Map(Object.entries(body.books as Record<string, [number, number]>).map(([book, n]) => [Number(book), n])) };
}

// Productions by id, a few rows the isolate keeps; a count that names one it does not hold reads them
// again, once. -1 is unknown.
let productions: Promise<Map<number, string>> | null = null;
export async function productionKeys(env: Env, ids: Iterable<number> = []): Promise<Map<number, string>> {
  const read = () => {
    const pending = env.ATLAS.prepare('SELECT id,key FROM productions').all<{ id: number; key: string }>()
      .then(r => new Map<number, string>([[-1, 'unknown'], ...r.results.map(row => [row.id, row.key] as [number, string])]));
    pending.catch(() => { if (productions === pending) productions = null; });
    return productions = pending;
  };
  let keys = await (productions ?? read());
  if ([...ids].some(id => !keys.has(id))) keys = await read();
  return keys;
}

// The homepage sample: `index.json.gz` names each pool's shuffle range and shards; shard k holds the
// glyphs from k * range / shards up, by shuffle and id, each [crop, shuffle, category, record].
export type Pool = { range: number; shards: number; glyphs: number; categories: Record<string, number>; styles?: Record<string, number> };
export type SampleEntry = [number, number, string, Json, StyleGroup?];
export async function galleryIndex(env: Env, pub: string): Promise<Record<string, Pool>> {
  return (await answer(env, pub, 'gallery/index.json.gz')).pools;
}
export async function galleryShard(env: Env, pub: string, pool: string, shard: number): Promise<SampleEntry[]> {
  return (await answer(env, pub, `gallery/${pool}/${shard}.json.gz`, shards, SHARDS_HELD)).entries;
}
