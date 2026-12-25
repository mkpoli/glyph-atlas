// A publication's answers beyond the per-character counts (scripts/atlas3/answers.py): the browse page's
// counts by character and book, the corpus counts by character and material, each book's crops and
// glyphs, and the homepage sample. A count is the answer plus the `tally` rows above the pointer's
// generation, so a review shows at once.
import { codeNames } from './atlas3';
import { catalogueStamps, publicationKey } from './atlas3Stamps';
import { STYLE_NAMES, groupOf, type StyleGroup } from './atlas3Gallery';
import { categoryOf } from './category';
import { CountRows, NONE, readCells, valuesOf, type Column } from './countRows';
import type { Timing } from './timing';

type Json = any;

// The publication the answers come from, `v3/pointer.json` (scripts/atlas3/answers.py). An isolate
// reads it again after POINTER_HELD milliseconds, so a new publication shows within a minute.
export type Pointer = { pub: string; through_gen: number };
const POINTER_HELD = 60_000, POINTER_EDGE_SECONDS = 60;
const POINTER_EDGE = new Request('https://glyphatlas.org/_answers/v3/pointer.json');
let pointer: { until: number; value: Pointer } | null = null;
export async function currentPointer(env: Env, now?: number): Promise<Pointer> {
  const clock = now ?? Date.now();
  if (pointer && clock < pointer.until) return pointer.value;
  const hit = now === undefined && typeof caches !== 'undefined'
    ? await caches.default.match(POINTER_EDGE).catch(() => undefined)
    : undefined;
  let bytes: ArrayBuffer | null = hit ? await hit.arrayBuffer().catch(() => null) : null;
  let until = clock + POINTER_HELD;
  if (hit && bytes) {
    const cachedAt = Number(hit.headers.get('x-cached-at'));
    if (Number.isFinite(cachedAt)) until = Math.min(until, cachedAt + POINTER_HELD);
    else {
      const age = Number(hit.headers.get('age'));
      if (Number.isFinite(age) && age > 0) until = Math.min(until, clock + Math.max(0, POINTER_HELD - age * 1000));
    }
  }
  if (!bytes) {
    const object = await env.MEDIA.get('v3/pointer.json');
    if (!object) throw new Error('v3/pointer.json is missing');
    bytes = await new Response(object.body).arrayBuffer();
    if (typeof caches !== 'undefined') {
      await caches.default.put(POINTER_EDGE, new Response(bytes, {
        headers: { 'cache-control': `public, max-age=${POINTER_EDGE_SECONDS}`, 'x-cached-at': String(clock) },
      })).catch(() => {});
    }
  }
  const value = await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).json() as Pointer;
  if (!pointer || pointer.until <= clock) pointer = { until, value };
  return value;
}

/** A text's code points as the site keys a grapheme: `U+306F U+3099`. */
export const codePoints = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');

// Answers are immutable under their publication, so an isolate keeps the last few it read: the counts
// apart from the sample's shards, so a run of homepage visits never pushes the counts out. Only the
// publication the pointer last named is kept, whether the pointer moved on or back: the counts of two would
// not fit in an isolate's memory with the rest of the site.
const COUNTS_HELD = 8, SHARDS_HELD = 48, ANSWER_EDGE_SECONDS = 86400;
const counts = new Map<string, Json>(), shards = new Map<string, Json>();
const publicationOf = (key: string) => key.split('/')[2];
export async function answer<T = Json>(env: Env, pub: string, name: string, answers: Map<string, T> = counts, kept = COUNTS_HELD,
  read: (file: Response) => Promise<T> = file => file.json()): Promise<T> {
  const key = `v3/pub/${pub}/${name}`;
  if (answers.has(key)) {
    const hit = answers.get(key)!;
    answers.delete(key);
    answers.set(key, hit);
    return hit;
  }
  const named = () => (pointer?.value.pub ?? pub) === pub;
  const dropOthers = () => { for (const held of answers.keys()) if (publicationOf(held) !== pub) answers.delete(held); };
  if (named()) dropOthers();
  // A publication's answers never change once the pointer names it (answers.py moves the pointer last),
  // so the edge keeps each one it served for a day, as it keeps page bundles: an isolate new to a
  // publication reads it from R2 once per location.
  const edge = new Request(`https://glyphatlas.org/_answers/${key}`);
  let bytes = await caches.default.match(edge).then(hit => hit?.arrayBuffer() ?? null);
  if (!bytes) {
    const object = await env.MEDIA.get(key);
    if (!object) throw new Error(`${key} is missing`);
    bytes = await new Response(object.body).arrayBuffer();
    await caches.default.put(edge, new Response(bytes, { headers: { 'cache-control': `public, max-age=${ANSWER_EDGE_SECONDS}, immutable` } }))
      .catch(() => {});
  }
  const value = await read(new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))));
  // The pointer may have moved during the read, which then answers and is not kept.
  if (!named()) return value;
  // It may also have moved away and back, and another publication's answers been kept meanwhile.
  dropOthers();
  answers.delete(key);
  answers.set(key, value);
  while (answers.size > kept) answers.delete(answers.keys().next().value!);
  return value;
}

// A character's text and the key of the grapheme it is filed under.
export type CharInfo = { text: string; grapheme: string };
// The characters the answers do not name (one a review gave its first crop since the publication): one
// primary-key read each, with its family head.
export const charsQuery = () => `SELECT g.id,g.text,coalesce(h.text,g.text) AS head FROM json_each(?) j
  JOIN graphemes g ON g.id=j.value LEFT JOIN graphemes h ON h.id=g.head`;
function knownChars(known: Record<string, [string, string]> | undefined): Map<number, CharInfo> {
  return new Map(Object.entries(known ?? {}).map(([id, [text, grapheme]]) => [Number(id), { text, grapheme }]));
}

async function charsFor(env: Env, base: Map<number, CharInfo>, baseMissing: readonly number[], extraIds: Iterable<number>): Promise<Map<number, CharInfo>> {
  let missing: number[] | null = baseMissing.length ? [...baseMissing] : null;
  for (const id of extraIds) {
    if (id === -1 || base.has(id)) continue;
    if (!missing) missing = [];
    missing.push(id);
  }
  if (!missing || !missing.length) return base;
  const unique = [...new Set(missing)];
  const out = new Map(base);
  for (const row of (await env.ATLAS.prepare(charsQuery()).bind(JSON.stringify(unique))
    .all<{ id: number; text: string; head: string }>()).results) out.set(row.id, { text: row.text, grapheme: codePoints(row.head) });
  return out;
}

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
/** Narrow an 8-part `catalogueKey` (`gen:import:event:submission:undos:ledger:decision:damage`) to the stamps
 *  that can write `tally` (`gen:import:event:decision`), dropping `submission`, `undos`, `ledger` and `damage`. */
export function deltasVersion(stamps: string): string {
  const parts = stamps.split(':');
  return parts.length === 8 ? `${parts[0]}:${parts[1]}:${parts[2]}:${parts[6]}` : stamps;
}
const DELTAS_EDGE_SECONDS = 300;
let deltasHeld: { key: string; value: Delta[] } | null = null;
export async function tallyDeltas(env: Env, pub: string, through: number, stamps: string): Promise<Delta[]> {
  const key = `${pub}|${through}|${deltasVersion(stamps)}`;
  if (deltasHeld?.key === key) return deltasHeld.value;
  const edge = new Request(`https://glyphatlas.org/_deltas/${encodeURIComponent(key)}?s=3`);
  const kept = await caches.default.match(edge).then(hit => hit ? hit.json() as Promise<Delta[]> : null).catch(() => null);
  const rows = kept ?? (await env.ATLAS.prepare(tallyDeltasQuery()).bind(through).all<Delta>()).results;
  if (!kept) await caches.default.put(edge, Response.json(rows, { headers: { 'cache-control': `public, max-age=${DELTAS_EDGE_SECONDS}` } })).catch(() => {});
  deltasHeld = { key, value: rows };
  return rows;
}

/** A collected crop count: character, book, production and category (-1 unknown; a review's delta has
 *  no category, `null`), review priority (a review's delta has none, `null`), state code and withheld
 *  flag (`quiz` 0). */
export type Facet = { char: number; book: number; production: number; category: number | null; priority: number | null;
  state: number; quiz: number; style: StyleGroup | null; n: number };
export type FacetMeta = {
  productions: Set<number>;
  states: Set<number>;
  categories: Set<number>;
  priorities: number[];
  hasStyles: boolean;
};

const orNull = (value: number) => value === NONE ? null : value;
const styleAt = (value: number) => STYLE_NAMES[value] ?? null;
/** The ids a column names that `chars` does not. */
function unnamed(column: Iterable<number>, chars: Map<number, CharInfo>): number[] {
  const missing = new Set<number>();
  let last = -1;
  for (const id of column) if (id !== last && id !== -1 && !chars.has(last = id)) missing.add(id);
  return [...missing];
}

type FacetsAnswer = { cells: CountRows<Facet>; chars: Map<number, CharInfo>; missing: number[]; meta: FacetMeta };
async function readFacets(file: Response): Promise<FacetsAnswer> {
  const { columns, body } = readCells(new Uint8Array(await file.arrayBuffer()), 9);
  const [char, book, production, category, priority, state, quiz, n, style] = columns, chars = knownChars(body.chars);
  const cells = new CountRows<Facet>(char.length,
    () => ({ char: 0, book: 0, production: 0, category: null, priority: null, state: 0, quiz: 0, style: null, n: 0 }),
    (row, at) => {
      row.char = char[at]; row.book = book[at]; row.production = production[at]; row.category = orNull(category[at]);
      row.priority = orNull(priority[at]); row.state = state[at]; row.quiz = quiz[at]; row.style = styleAt(style[at]); row.n = n[at];
    });
  const named = (column: Column) => { const values = valuesOf(column); values.delete(NONE); return values; };
  const categories = named(category);
  categories.delete(-1);
  return { cells, chars, missing: unnamed(char, chars), meta: { productions: named(production), states: named(state), categories,
    priorities: [...new Set([0, 1, 2, ...named(priority)])].sort((a, b) => a - b), hasStyles: [...valuesOf(style)].every(value => styleAt(value) !== null) } };
}
const facetsAnswer = (env: Env, pub: string): Promise<FacetsAnswer> => answer(env, pub, 'facets.json.gz', counts, COUNTS_HELD, readFacets);

type CorpusAnswer = { cells: CountRows<GlyphCell>; chars: Map<number, CharInfo>; missing: number[]; filed: { cells: FiledCell[]; missing: number[] } | null };
async function readCorpus(file: Response): Promise<CorpusAnswer> {
  const { columns, body } = readCells(new Uint8Array(await file.arrayBuffer()), 6);
  const [char, production, state, quiz, n, style] = columns, chars = knownChars(body.chars);
  const cells = new CountRows<GlyphCell>(char.length, () => ({ char: 0, production: 0, state: 0, quiz: 0, style: null, n: 0 }), (row, at) => {
    row.char = char[at]; row.production = production[at]; row.state = state[at]; row.quiz = quiz[at]; row.style = styleAt(style[at]); row.n = n[at];
  });
  const filed = body.filed ? (body.filed as number[][]).map(([family, kind, n]) => ({ family, kind, n })) : null;
  return { cells, chars, missing: unnamed(char, chars), filed: filed && { cells: filed, missing: unnamed(filed.map(c => c.family), chars) } };
}
const corpusAnswer = (env: Env, pub: string): Promise<CorpusAnswer> => answer(env, pub, 'corpus.json.gz', counts, COUNTS_HELD, readCorpus);

/** The collected crops by character, book, production, category, priority, state and withheld flag,
 *  with the characters they name, as they stand now. `stamps` is the catalogue key the deltas are held by.
 *  With `timing`, the pointer, the answer, the deltas, the codes and the characters are timed, and the
 *  deltas and the characters the answer does not name are counted. */
export type SharedCountsInput = { pointer: Pointer; deltas: Promise<Delta[]> };

// `published` counts the cells of the publication itself, which come first; the reviews since follow as signed cells.
export async function collectedCounts(env: Env, stamps: string, timing?: Timing, shared?: SharedCountsInput): Promise<{ pub: string; through_gen: number; cells: CountRows<Facet>; published: number; chars: Map<number, CharInfo>; meta: FacetMeta }> {
  const timed = <T>(name: string, work: Promise<T>) => timing ? timing.beside(name, work) : work;
  const { pub, through_gen } = shared?.pointer ?? await timed('pointer', currentPointer(env));
  const [body, deltas, names] = await Promise.all([timed('facets-answer', facetsAnswer(env, pub)),
    timed('deltas', shared?.deltas ?? tallyDeltas(env, pub, through_gen, stamps)), timed('codes', codeNames(env))]);
  timing?.note('deltas-read', `rows ${deltas.length}`);
  const { cells: baseCells, missing, meta: baseMeta } = body;
  const collected = deltas.filter(d => d.kind === 0);
  const chars = await timed('chars', charsFor(env, body.chars, missing, collected.map(d => d.char)));
  if (!collected.length) return { pub, through_gen, cells: baseCells, published: baseCells.length, chars, meta: baseMeta };
  const categories = new Map([...names].filter(([key]) => key.startsWith('category:')).map(([key, name]) => [name, Number(key.slice(9))]));
  const extra: Facet[] = [];
  let extraProds: Set<number> | null = null, extraStates: Set<number> | null = null, extraCats: Set<number> | null = null;
  let hasStyles = baseMeta.hasStyles;
  for (const { kind: _, filed: __, style, ...d } of collected) {
    const text = chars.get(d.char)?.text;
    const cat = text ? categories.get(categoryOf(text)) ?? null : null;
    const styleGroup = groupOf(style === -1 ? null : style);
    if (!baseMeta.productions.has(d.production)) (extraProds ??= new Set(baseMeta.productions)).add(d.production);
    if (!baseMeta.states.has(d.state)) (extraStates ??= new Set(baseMeta.states)).add(d.state);
    if (cat !== null && cat !== -1 && !baseMeta.categories.has(cat)) (extraCats ??= new Set(baseMeta.categories)).add(cat);
    if (styleGroup === null) hasStyles = false;
    extra.push({ ...d, style: styleGroup, category: cat, priority: null });
  }
  const meta: FacetMeta = extraProds || extraStates || extraCats || hasStyles !== baseMeta.hasStyles
    ? { productions: extraProds ?? baseMeta.productions, states: extraStates ?? baseMeta.states,
      categories: extraCats ?? baseMeta.categories, priorities: baseMeta.priorities, hasStyles }
    : baseMeta;
  return { pub, through_gen, cells: baseCells.with(extra), published: baseCells.length, chars, meta };
}

/** A corpus glyph count: character, production (-1 unknown), state code, withheld flag and style group. */
export type GlyphCell = { char: number; production: number; state: number; quiz: number; style: StyleGroup | null; n: number };
/** The crops with no character that are filed under a family, of one kind. */
export type FiledCell = { family: number; kind: number; n: number };
/** The corpus glyphs with a character by character, production, state and withheld flag. With the
 *  catalogue key `stamps`, the reviews since the publication are added. */
export async function corpusCounts(env: Env, stamps: string | null, shared?: SharedCountsInput): Promise<{ pub: string; cells: CountRows<GlyphCell>; chars: Map<number, CharInfo> }> {
  const { pub, through_gen } = shared?.pointer ?? await currentPointer(env);
  const [body, deltas] = await Promise.all([corpusAnswer(env, pub), stamps === null ? [] : (shared?.deltas ?? tallyDeltas(env, pub, through_gen, stamps))]);
  const { cells: baseCells, missing } = body;
  const extra: Delta[] = [];
  for (const d of deltas) if (d.kind === 1 && d.char !== -1) extra.push(d);
  const chars = await charsFor(env, body.chars, missing, extra.map(d => d.char));
  if (!extra.length) return { pub, cells: baseCells, chars };
  return { pub, cells: baseCells.with(extra.map(d => ({ char: d.char, production: d.production, state: d.state, quiz: d.quiz,
    style: groupOf(d.style === -1 ? null : d.style), n: d.n }))), chars };
}
/** The crops of both kinds with no character by family, the reviews since the publication among them,
 *  with the families' texts and graphemes. A publication that does not count them has none, and its
 *  reviews nothing to be counted from. */
export async function filedCounted(env: Env, stamps: string, shared?: SharedCountsInput): Promise<{ cells: FiledCell[]; chars: Map<number, CharInfo> }> {
  const { pub, through_gen } = shared?.pointer ?? await currentPointer(env);
  const [body, deltas] = await Promise.all([corpusAnswer(env, pub), shared?.deltas ?? tallyDeltas(env, pub, through_gen, stamps)]);
  if (!body.filed) return { cells: [], chars: new Map() };
  const { cells: baseCells, missing } = body.filed;
  const extra: Delta[] = [];
  for (const d of deltas) if (d.char === -1 && d.filed !== -1) extra.push(d);
  const chars = await charsFor(env, body.chars, missing, extra.map(d => d.filed));
  if (!extra.length) return { cells: baseCells, chars };
  const cells = baseCells.slice();
  for (const d of extra) cells.push({ family: d.filed, kind: d.kind, n: d.n });
  return { cells, chars };
}

/** Per-book review-state count of corpus glyphs (`kind = 1`), with withheld flag (`quiz` 0). */
export type CorpusBookState = { book: number; state: number; quiz: number; n: number };

/** Each book's collected crops and corpus glyphs at the publication, by book id, plus per-book corpus states and the precomputed catalog when present. */
export async function bookCounts(env: Env, current?: Pointer): Promise<{ pub: string; books: Map<number, [number, number]>; corpusStates: CorpusBookState[] | null; catalog?: Record<string, any>[] }> {
  const { pub } = current ?? await currentPointer(env);
  const body = await answer(env, pub, 'books.json.gz');
  const corpusStates = Array.isArray(body.corpus_states)
    ? (body.corpus_states as number[][]).map(([book, state, quiz, n]) => ({ book, state, quiz, n }))
    : null;
  return {
    pub,
    books: new Map(Object.entries(body.books as Record<string, [number, number]>).map(([book, n]) => [Number(book), n])),
    corpusStates,
    catalog: Array.isArray(body.catalog) ? body.catalog : undefined,
  };
}

/** Per-book review-state counts of corpus glyphs (`kind = 1`), folding live `tally` deltas since publication.
 *  Returns `null` when the published `books.json.gz` predates `corpus_states`. */
export async function corpusBookStateCounts(env: Env, stamps: string, current?: Pointer): Promise<CorpusBookState[] | null> {
  const ptr = current ?? await currentPointer(env);
  const { corpusStates } = await bookCounts(env, ptr);
  if (!corpusStates) return null;
  const deltas = await tallyDeltas(env, ptr.pub, ptr.through_gen, stamps);
  const extra = deltas.filter(d => d.kind === 1);
  if (!extra.length) return corpusStates;
  const cells = corpusStates.slice();
  for (const d of extra) cells.push({ book: d.book, state: d.state, quiz: d.quiz, n: d.n });
  return cells;
}

// Productions by id, a few rows the isolate keeps; a count that names one it does not hold reads them
// again, once. -1 is unknown.
let productions: Map<number, string> | null = null;
export async function productionKeys(env: Env, ids: Iterable<number> = []): Promise<Map<number, string>> {
  const read = async () => {
    const r = await env.ATLAS.prepare('SELECT id,key FROM productions').all<{ id: number; key: string }>();
    return productions = new Map<number, string>([[-1, 'unknown'], ...r.results.map(row => [row.id, row.key] as [number, string])]);
  };
  let keys = productions ?? await read();
  if ([...ids].some(id => !keys.has(id))) keys = await read();
  return keys;
}

export type BookMeta = { id: number; key: string; title: string | null };
export const bookMetaQuery = () => 'SELECT id,key,title FROM books WHERE id IN (SELECT value FROM json_each(?))';
export const allBooksMetaQuery = () => 'SELECT id,key,title FROM books';
// Book keys and titles change only on a publication or import (`publicationKey`), so cached reads hold
// the full table in the edge cache (`caches.default`, 24h) and in isolate memory per `(env.ATLAS, pubKey)`
// when `CATALOGUE_LAG > 0`. Keep only settled values (never cross-request in-flight promises).
let bookMetaSeq = 0;
const bookMetaHeld = new WeakMap<D1Database, { pub: string; map: Map<number, BookMeta>; seq: number }>();
const pickBookMeta = (map: Map<number, BookMeta>, ids: number[]): Map<number, BookMeta> => {
  const out = new Map<number, BookMeta>();
  for (const id of ids) {
    const hit = map.get(id);
    if (hit) out.set(id, hit);
  }
  return out;
};
export async function bookMeta(env: Env, ids: Iterable<number>, pubKey?: string): Promise<Map<number, BookMeta>> {
  const unique = [...new Set(ids)];
  if (!unique.length) return new Map();
  const lag = Number(env.CATALOGUE_LAG);
  const keep = Number.isFinite(lag) && lag > 0;
  let resolvedPub = pubKey;
  if (keep && !resolvedPub) {
    try { resolvedPub = publicationKey(await catalogueStamps(env)); } catch { resolvedPub = undefined; }
  }
  const canCache = keep && Boolean(resolvedPub);
  if (!canCache) {
    const rows = (await env.ATLAS.prepare(bookMetaQuery()).bind(JSON.stringify(unique)).all<BookMeta>()).results;
    return new Map(rows.map(row => [row.id, row]));
  }
  const mem = bookMetaHeld.get(env.ATLAS);
  if (mem && mem.pub === resolvedPub) return pickBookMeta(mem.map, unique);

  const seq = ++bookMetaSeq;
  const remember = (rows: BookMeta[]) => {
    const map = new Map(rows.map(row => [row.id, row]));
    if (seq > (bookMetaHeld.get(env.ATLAS)?.seq ?? 0)) {
      bookMetaHeld.set(env.ATLAS, { pub: resolvedPub!, map, seq });
    }
    return map;
  };
  const edgeCache = typeof caches !== 'undefined' ? caches.default : null;
  const edge = new Request(`https://glyphatlas.org/_books/${encodeURIComponent(resolvedPub!)}`);
  const kept = edgeCache
    ? await edgeCache.match(edge).then(hit => hit ? hit.json() as Promise<unknown> : null).catch(() => null)
    : null;
  if (Array.isArray(kept) && (kept.length === 0 || (typeof kept[0]?.id === 'number' && typeof kept[0]?.key === 'string'))) {
    return pickBookMeta(remember(kept as BookMeta[]), unique);
  }

  const rows = (await env.ATLAS.prepare(allBooksMetaQuery()).all<BookMeta>()).results;
  const map = remember(rows);
  if (edgeCache) {
    await edgeCache.put(edge, Response.json(rows, { headers: { 'cache-control': 'public, max-age=86400' } })).catch(() => {});
  }
  return pickBookMeta(map, unique);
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
