// The catalogue, the homepage and the site's status on the new storage layout (decision record 0005):
// `/atlas` (the browse page, the review rounds and the Flagged view), `/atlas/graphemes/counts`,
// `/layers/gallery`, `/atlas/dates/stats`, `/atlas/groups/stats`, `/atlas/collection/status`, `/layers/summary` and
// `/health`. Counts come from the publication's answers plus the reviews since (`atlas3Answers.ts`);
// listings deal crops in shuffle order from the indexes of migration 0011.
import { bundle, codeNames, cropId, cropOf, PAGE, pageOf, publicId, type Entry } from '../atlas3';
import { answer, bookCounts, bookMeta, bookMetaQuery, codePoints, collectedCounts, corpusBookStateCounts, corpusCounts, currentPointer, deltasVersion, filedCounted, galleryIndex, galleryShard, productionKeys, tallyDeltas, type CharInfo, type CorpusBookState, type Facet, type SampleEntry } from '../atlas3Answers';
import { FLAGGED_STATES, FINE_STYLE_ALIASES, FINE_STYLE_NAMES, REVIEWED_STATES, STYLE_GROUPS, STYLE_NAMES, filedClaimsKept, fineStyleOfName, groupOf, styleLookup, type FiledAt, type FineStyle, type StyleGroup } from '../atlas3Gallery';
import { corpusBookPages, mixedPages } from '../corpusPages';
import { addCrops, crops, fileClaims, type Rows, type Under } from '../graphemeTotals';
import { listingItems, marksOf, suspectOf } from '../atlas3Listing';
import { catalogueKey, catalogueStamps, claimsKey, publicationKey, type CatalogueStamps } from '../atlas3Stamps';
import { Problem } from '../busy';
import { categoryOf, isSeal } from '../category';
import { tallyDates } from '../dating';
import { idsPattern } from '../idsPattern';
import { idsMatches } from '../idsSearch';
import { compose, graphemeKey, graphemeText, integer, literal, text } from '../input';
import { orderPageUnits, pageSeq } from '../pageOrder';
import { digest } from '../representation';
import { ROUND_MAX } from '../rounds';
import { strokesOf } from '../strokes';
import { Timing } from '../timing';
import { getPageOrder } from './pageCrops';

type Json = any;

// ---- Values a publication states about the whole site (`site`, migration 0005) and the pointer.

export const siteQuery = () => 'SELECT value FROM site WHERE key=?';
// Keep settled `site` values in isolate memory for `CATALOGUE_LAG` seconds (never in-flight promises).
// An optional `version` pins the entry to a catalogue/publication version so long-lived edge caches never
// bake a previous publication's metadata under a newer version.
let siteSeq = 0;
const siteHeld = new WeakMap<D1Database, Map<string, { value: Json; until: number; seq: number; version?: string }>>();
export async function siteValue(env: Env, key: string, now = Date.now(), version?: string): Promise<Json> {
  const lag = Number(env.CATALOGUE_LAG);
  const keep = Number.isFinite(lag) && lag > 0;
  if (keep) {
    const entry = siteHeld.get(env.ATLAS)?.get(key);
    if (entry && now < entry.until && (version === undefined || entry.version === version)) return entry.value;
  }
  const seq = ++siteSeq;
  const row = await env.ATLAS.prepare(siteQuery()).bind(key).first<{ value: string }>();
  const value = row ? JSON.parse(row.value) : null;
  if (keep) {
    let byKey = siteHeld.get(env.ATLAS);
    if (!byKey) siteHeld.set(env.ATLAS, byKey = new Map());
    if (seq > (byKey.get(key)?.seq ?? 0)) byKey.set(key, { value, until: now + lag * 1000, seq, version });
  }
  return value;
}

// A publication is named by the second it was made (`20261019T130411Z`); `published_at` writes it as an
// ISO 8601 time.
export const publishedAt = (pub: string) =>
  pub.replace(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$/, '$1-$2-$3T$4:$5:$6+00:00');
// The pointer is read straight, so a site with no publication yet answers null rather than failing; an
// isolate keeps what it read for HEALTH_HELD milliseconds.
const HEALTH_HELD = 5000;
let healthHeld: { at: number; value: Json } | null = null;
export async function health(env: Env, now = Date.now()): Promise<Json> {
  if (healthHeld && now - healthHeld.at >= 0 && now - healthHeld.at < HEALTH_HELD) return healthHeld.value;
  const object = await env.MEDIA.get('v3/pointer.json');
  const value = object
    ? { ok: true, published_at: publishedAt((await new Response(object.body.pipeThrough(new DecompressionStream('gzip'))).json() as { pub: string }).pub) }
    : { ok: true, published_at: null };
  if (!healthHeld || healthHeld.at <= now) healthHeld = { at: now, value };
  return value;
}

// ---- Material scopes. A scope is `all`, a node of the production tree (everything under it too),
// `not:` a node, or a comma-separated list of terms (matches any positive term and no `not:` term).
// Productions are integer ids; -1 is unknown.

// A production is a node of the tree in `data/vocab/production.yaml`, written as its path
// (`printed/type/wood`); `tests/test_production.py` holds this list to the file.
export const PRODUCTIONS = ['handwritten','inscribed','inscribed/stone','inscribed/metal','inscribed/bone','inscribed/wood','printed','printed/woodblock','printed/type','printed/type/wood','printed/type/ceramic','printed/type/metal','printed/type/metal/copper','printed/type/metal/iron','printed/type/metal/lead','printed/engraved','printed/lithograph','printed/stencil','printed/phototype','printed/digital','typewritten','mixed','unknown'];
const validTerm = (term: string) => PRODUCTIONS.includes(term.replace(/^not:/, ''));
export const validScope = (scope: string) =>
  scope === 'all' || (scope.length > 0 && scope.split(',').every(validTerm));
const within = (value: string, node: string) => value === node || value.startsWith(node + '/');
export const inScope = (scope: string, key: string) => {
  if (scope === 'all') return true;
  const terms = scope.split(',');
  const positives = terms.filter(t => !t.startsWith('not:'));
  const negatives = terms.filter(t => t.startsWith('not:')).map(t => t.slice(4));
  if (negatives.some(n => within(key, n))) return false;
  return positives.length === 0 || positives.some(p => within(key, p));
};
// The production ids in a scope, or null for every one.
function scopeIds(scope: string, keys: Map<number, string>): Set<number> | null {
  return scope === 'all' ? null : new Set([...keys].filter(([, key]) => inScope(scope, key)).map(([id]) => id));
}

// SQLite orders text by its bytes, which is code point order; JavaScript's `<` is UTF-16 order.
export function byCodePoint(a: string, b: string): number {
  const x = [...a], y = [...b];
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const d = x[i].codePointAt(0)! - y[i].codePointAt(0)!;
    if (d) return d;
  }
  return x.length - y.length;
}

// ---- The statistics of the collection's dates.

// Each book's dating on both axes: one primary-key range per book of the answer.
export const bookDatesQuery = () => `SELECT b.id,b.key,d.axis,d.kind,d.start,d.end FROM json_each(?) j JOIN books b ON b.id=j.value
  LEFT JOIN book_dates d ON d.book=b.id`;
// The collection's dates in numbers: how many crops and works are dated, by hundred years and by decade
// of the year a work's copy is dated from, and by what the date dates (`tallyDates`). A work is a book;
// its collected crops and corpus glyphs are counted in the publication's answer, so no request reads a
// crop. The edge keeps one copy per publication and book-facts load.
export async function dateStats(env: Env, ctx: ExecutionContext, url: URL): Promise<Json> {
  const [stamps, { pub }] = await Promise.all([catalogueStamps(env), currentPointer(env)]);
  const key = new Request(`${url.origin}/atlas/dates/stats?v=${encodeURIComponent(`${pub}:${publicationKey(stamps)}`)}`);
  const cached = await caches.default.match(key);
  if (cached) return cached.json();
  const { books } = await bookCounts(env);
  const rows = (await env.ATLAS.prepare(bookDatesQuery()).bind(JSON.stringify([...books.keys()]))
    .all<{ id: number; key: string; axis: string | null; kind: string | null; start: number | null; end: number | null }>()).results;
  const facts = new Map<number, { document: string; kind: string | null; start: number | null; end: number | null; composed: number | null }>();
  for (const row of rows) {
    const fact = facts.get(row.id) ?? { document: row.key, kind: null, start: null, end: null, composed: null };
    if (row.axis === 'witness') Object.assign(fact, { kind: row.kind, start: row.start, end: row.end });
    if (row.axis === 'composed') fact.composed = row.start ?? row.end;
    facts.set(row.id, fact);
  }
  // The collection's books, then the corpus's, each in key order: one row a book's crops in one list.
  const list = (which: 0 | 1) => [...books].filter(([book, n]) => n[which] > 0 && facts.has(book))
    .map(([book, n]) => ({ ...facts.get(book)!, n: n[which] })).sort((a, b) => byCodePoint(a.document, b.document));
  const body = tallyDates([...list(0), ...list(1)]);
  ctx.waitUntil(caches.default.put(key, Response.json(body, { headers: { 'cache-control': 'public, max-age=3600' } })));
  return body;
}

// ---- Crop counts by script group.

const SCRIPT_GROUPS = ['kana', 'kanji', 'hangul', 'gugyeol', 'tangut', 'seal', 'other'] as const;
type ScriptGroup = typeof SCRIPT_GROUPS[number];
const GROUP_ORDER = ['all', ...SCRIPT_GROUPS] as const;
type GroupKey = typeof GROUP_ORDER[number];
type GroupState = 'pending' | 'seen' | 'checked' | 'flagged' | 'hard';
type ScopeCounts = Record<'total' | GroupState | 'withheld', number>;
const emptyScope = (): ScopeCounts => ({ total: 0, pending: 0, seen: 0, checked: 0, flagged: 0, hard: 0, withheld: 0 });
const isScriptGroup = (value: string): value is ScriptGroup => (SCRIPT_GROUPS as readonly string[]).includes(value);
const toScriptGroup = (value: string | undefined): ScriptGroup => value && isScriptGroup(value) ? value : 'other';
const toGroupState = (state: string | undefined): GroupState =>
  state === 'seen' || state === 'checked' || state === 'flagged' || state === 'hard' ? state : 'pending';

function summarizeScope(s: ScopeCounts) {
  const pending = Math.max(0, s.pending), seen = Math.max(0, s.seen);
  const checked = Math.max(0, s.checked), flagged = Math.max(0, s.flagged), hard = Math.max(0, s.hard);
  const need_fixing = flagged + hard;
  return { total: Math.max(0, s.total), reviewed: checked + need_fixing, checked, need_fixing, flagged, hard, seen, pending, withheld: Math.max(0, s.withheld) };
}

// The style group expression indexed by `crop_listing_style`, `crop_book_style` and `crop_deal_style`
// (migration 0031): 0 = cursive (0..1), 1 = unassessed (2..3), 2 = formal (4+ or NULL), matching `groupOf`.
export const STYLE_GROUP_EXPR = 'CASE WHEN style BETWEEN 0 AND 1 THEN 0 WHEN style BETWEEN 2 AND 3 THEN 1 ELSE 2 END';
const STYLE_GROUP_INDEX: Record<StyleGroup, number> = { cursive: 0, unassessed: 1, formal: 2 };
const STYLE_INDEX_GROUP: readonly StyleGroup[] = ['cursive', 'unassessed', 'formal'];
const STYLE_GROUP_INDICES = [0, 1, 2] as const;
// Concrete `crops.style` codes per style group, used when `kind = 1` ranges read `crop_char(char, kind, style, shuffle, id, ...)`.
export const STYLE_CODES_BY_GROUP: Record<number, readonly (number | null)[]> = {
  0: [0, 1],
  1: [2, 3],
  2: [4, 5, 6, 7, 8, 9, 10, null],
};
const ALL_STYLE_CODES: readonly (number | null)[] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, null];
const FINE_STYLE_SET = new Set<string>(FINE_STYLE_NAMES);
const STYLE_GROUP_OF_FINE: Record<FineStyle, StyleGroup> = {
  regular: 'formal', ming: 'formal', gothic: 'formal', clerical: 'formal', seal: 'formal',
  running: 'cursive', cursive: 'cursive', unassessed: 'unassessed',
};
const FINE_STYLES_IN_GROUP: Record<StyleGroup, readonly FineStyle[]> = {
  cursive: ['running', 'cursive'],
  unassessed: ['unassessed'],
  formal: ['regular', 'ming', 'gothic', 'clerical', 'seal'],
};
const RARE_STYLE_BOOK_LIMIT = 64;
/** Parse `/atlas` `style` query param into fine styles: single or comma-separated fine styles, legacy
 *  group aliases (`formal`, `printed`, `mixed`, `cursive`, `unassessed`), `not:<style|group>`, or `all`. */
export function fineStylesParam(q: URLSearchParams): Set<FineStyle> | null {
  const value = q.get('style');
  if (!value || value === 'all') return null;
  const terms = value.split(',').map(s => s.trim()).filter(Boolean);
  if (!terms.length) return null;
  const expand = (name: string): readonly FineStyle[] | null => {
    if (FINE_STYLE_SET.has(name)) return [name as FineStyle];
    if (Object.hasOwn(FINE_STYLE_ALIASES, name)) return FINE_STYLE_ALIASES[name];
    if (Object.hasOwn(FINE_STYLES_IN_GROUP, name)) return FINE_STYLES_IN_GROUP[name as StyleGroup];
    return null;
  };
  const positives = new Set<FineStyle>();
  const negatives = new Set<FineStyle>();
  for (const term of terms) {
    const neg = term.startsWith('not:');
    const name = neg ? term.slice(4) : term;
    const expanded = expand(name);
    if (!expanded) throw new Problem(422, 'Invalid style.');
    for (const s of expanded) (neg ? negatives : positives).add(s);
  }
  const matched = FINE_STYLE_NAMES.filter(s => !negatives.has(s) && (!positives.size || positives.has(s)));
  if (!matched.length) throw new Problem(422, 'Invalid style.');
  return matched.length === FINE_STYLE_NAMES.length ? null : new Set(matched);
}
export function fineStyleGroups(fine: Set<FineStyle> | null): Set<StyleGroup> | null {
  if (!fine) return null;
  const groups = new Set<StyleGroup>();
  for (const s of fine) groups.add(STYLE_GROUP_OF_FINE[s]);
  return groups.size === STYLE_NAMES.length ? null : groups;
}
/** Whether `fine` selects only a strict subset of at least one style group (needing a covering-index `style IN (...)` check). */
function needsExactStyleCodes(fine: Set<FineStyle> | null): boolean {
  if (!fine) return false;
  for (const g of STYLE_NAMES) {
    const members = FINE_STYLES_IN_GROUP[g];
    const hits = members.filter(s => fine.has(s)).length;
    if (hits > 0 && hits < members.length) return true;
  }
  return false;
}
/** Parse `/atlas` `style` query param: a single style/group, comma-separated styles/groups, `not:<style|group>`, or `all`. */
export function styleGroupsParam(q: URLSearchParams): Set<StyleGroup> | null {
  return fineStyleGroups(fineStylesParam(q));
}
function styleGroupOfName(style: string | null | undefined): StyleGroup {
  if (style === 'cursive' || style === 'running') return 'cursive';
  if (style === 'unassessed' || style === 'mixed' || style == null) return 'unassessed';
  return 'formal';
}
const emptyStyles = (): Record<StyleGroup, number> => ({ cursive: 0, unassessed: 0, formal: 0 });
const emptyFineStyles = (): Record<FineStyle, number> => ({
  regular: 0, ming: 0, gothic: 0, running: 0, cursive: 0, clerical: 0, seal: 0, unassessed: 0,
});
/** Parse comma-separated `group` query param (`kanji,kana`, `not:seal`, `all`). */
export function parseGroupParam(raw: string | null): { groups: string[] | null; exclude: string | null } {
  if (!raw || raw === 'all') return { groups: null, exclude: null };
  if (raw.startsWith('not:')) return { groups: null, exclude: raw.slice(4) };
  const parts = [...new Set(raw.split(',').map(s => s.trim()).filter(Boolean))];
  if (!parts.length || parts.includes('all')) return { groups: null, exclude: null };
  return { groups: parts, exclude: null };
}

async function loadBookFineStyles(env: Env, publication: { pub: string; through_gen: number }, pubKey: string): Promise<Map<number, FineStyle[]>> {
  const out = new Map<number, FineStyle[]>();
  const bookInfo = await bookCounts(env, publication).catch(() => null);
  const catalog = bookInfo?.catalog;
  if (!catalog?.length || !bookInfo) return out;
  const byKey = new Map<string, FineStyle[]>();
  for (const entry of catalog) {
    if (typeof entry.id !== 'string' || !Array.isArray(entry.styles) || !entry.styles.length) continue;
    const list = entry.styles.map((s: string) => fineStyleOfName(s));
    if (list.length) byKey.set(entry.id, list);
  }
  if (!byKey.size) return out;
  const metaMap = await bookMeta(env, bookInfo.books.keys(), pubKey);
  for (const [id, m] of metaMap) {
    const list = byKey.get(m.key);
    if (list) out.set(id, list);
  }
  return out;
}
function fineStyleForBook(bookStyles: Map<number, FineStyle[]>, bookId: number, sg: StyleGroup): FineStyle {
  if (sg === 'unassessed') return 'unassessed';
  const list = bookStyles.get(bookId);
  if (list) {
    const hit = list.find(s => STYLE_GROUP_OF_FINE[s] === sg);
    if (hit) return hit;
  }
  return sg === 'cursive' ? 'cursive' : 'regular';
}

// Collected crops (`facets.json.gz` + `tally`) and corpus glyphs (`corpus.json.gz` + `unread.json.gz` + `tally`)
// grouped by script (`all`, `kana`, `kanji`, `hangul`, `gugyeol`, `tangut`, `seal`, `other`) with review state counts.
export async function groupStats(env: Env, ctx: ExecutionContext, url: URL): Promise<Json> {
  const [pointer, stamps] = await Promise.all([currentPointer(env), catalogueStamps(env)]);
  const { pub, through_gen } = pointer;
  const version = catalogueKey(stamps);
  const key = new Request(`${url.origin}/atlas/groups/stats?s=3&v=${encodeURIComponent(`${pub}:${version}`)}`);
  const cached = await caches.default.match(key);
  if (cached) return cached.json();
  const shared = { pointer, deltas: tallyDeltas(env, pub, through_gen, version) };
  const [collected, corpus, unread, deltas, names, bookFineStyles] = await Promise.all([
    collectedCounts(env, version, undefined, shared),
    corpusCounts(env, version, shared),
    answer(env, pub, 'unread.json.gz').catch(() => null),
    shared.deltas,
    codeNames(env),
    loadBookFineStyles(env, pointer, publicationKey(stamps)),
  ]);
  const stateOf = new Map([...names].filter(([k]) => k.startsWith('state:')).map(([k, v]) => [Number(k.slice(6)), v]));
  const categoryByCode = new Map([...names].filter(([k]) => k.startsWith('category:')).map(([k, v]) => [Number(k.slice(9)), v]));
  const styleMap = styleLookup(names);
  const styled = (cells: Iterable<{ style: StyleGroup | null }>) => { for (const c of cells) if (c.style === null) return false; return true; };
  const hasStyles = styled(collected.cells) && styled(corpus.cells);
  const buckets = Object.fromEntries(GROUP_ORDER.map(g => [g, { collected: emptyScope(), corpus: emptyScope(), styles: emptyFineStyles(), styles_reviewed: emptyFineStyles(), styles_flagged: emptyFineStyles() }])) as Record<GroupKey, { collected: ScopeCounts; corpus: ScopeCounts; styles: Record<FineStyle, number>; styles_reviewed: Record<FineStyle, number>; styles_flagged: Record<FineStyle, number> }>;
  const add = (scope: 'collected' | 'corpus', group: ScriptGroup, stateCode: number, quiz: number, n: number, style: FineStyle | null = null) => {
    const state = toGroupState(stateOf.get(stateCode));
    const isReviewed = REVIEWED_STATES.has(state);
    const isFlagged = FLAGGED_STATES.has(state);
    for (const target of ['all', group] as const) {
      const s = buckets[target][scope];
      s.total += n; s[state] += n;
      if (quiz === 0) s.withheld += n;
      if (hasStyles && style) {
        buckets[target].styles[style] += n;
        if (isReviewed) buckets[target].styles_reviewed[style] += n;
        if (isFlagged) buckets[target].styles_flagged[style] += n;
      }
    }
  };
  for (const c of collected.cells) {
    const text = c.char !== -1 ? collected.chars.get(c.char)?.text : undefined;
    const catName = c.category !== null && c.category !== -1 ? categoryByCode.get(c.category) : undefined;
    add('collected', toScriptGroup(text ? categoryOf(text) : catName), c.state, c.quiz, c.n, c.style ? fineStyleForBook(bookFineStyles, c.book, c.style) : null);
  }
  for (const c of corpus.cells) {
    const text = corpus.chars.get(c.char)?.text;
    const group = toScriptGroup(text ? categoryOf(text) : undefined);
    const fine: FineStyle | null = !c.style ? null : c.style === 'unassessed' ? 'unassessed' : c.style === 'cursive' ? 'cursive' : group === 'seal' ? 'seal' : 'regular';
    add('corpus', group, c.state, c.quiz, c.n, fine);
  }
  if (unread?.categories) {
    for (const [catKey, rows] of Object.entries(unread.categories as Record<string, number[][]>)) {
      const catCode = Number(catKey), group = toScriptGroup(catCode === -1 ? undefined : categoryByCode.get(catCode));
      for (const row of rows) if (row[0] === 1) add('corpus', group, row[2], row[3], row[6], styleMap.nameOf(row[1]));
    }
  }
  for (const d of deltas) if (d.kind === 1 && d.char === -1) add('corpus', 'other', d.state, d.quiz, d.n, styleMap.nameOf(d.style === -1 ? null : d.style));
  const groups = GROUP_ORDER.map(group => {
    const collectedSummary = summarizeScope(buckets[group].collected);
    const corpusSummary = summarizeScope(buckets[group].corpus);
    return {
      group,
      total: collectedSummary.total + corpusSummary.total,
      reviewed: collectedSummary.reviewed + corpusSummary.reviewed,
      checked: collectedSummary.checked + corpusSummary.checked,
      need_fixing: collectedSummary.need_fixing + corpusSummary.need_fixing,
      flagged: collectedSummary.flagged + corpusSummary.flagged,
      hard: collectedSummary.hard + corpusSummary.hard,
      seen: collectedSummary.seen + corpusSummary.seen,
      pending: collectedSummary.pending + corpusSummary.pending,
      withheld: collectedSummary.withheld + corpusSummary.withheld,
      styles: hasStyles ? Object.fromEntries(FINE_STYLE_NAMES.map(name => [name, Math.max(0, buckets[group].styles[name])])) : null,
      styles_reviewed: hasStyles ? Object.fromEntries(FINE_STYLE_NAMES.map(name => [name, Math.max(0, buckets[group].styles_reviewed[name])])) : null,
      styles_flagged: hasStyles ? Object.fromEntries(FINE_STYLE_NAMES.map(name => [name, Math.max(0, buckets[group].styles_flagged[name])])) : null,
      collected: collectedSummary,
      corpus: corpusSummary,
    };
  });
  const body = { groups };
  ctx.waitUntil(caches.default.put(key, Response.json(body, { headers: { 'cache-control': `public, max-age=${FACETS_TTL}` } })));
  return body;
}

// ---- Crops by character and grapheme.

// Every crop and corpus glyph the site holds, by character and the grapheme it is filed under
// (`graphemeTotals.ts`): what the grapheme browser, its cards and a tile's caption count, withheld crops
// among them. `['', grapheme, …]` are the crops with no character that name it, and a row ends in 1 where
// a claim moved some of its crops. It is the same for anyone who asks in the same minute of a
// publication (`keptFor`), so the edge keeps it, and as of its write for a browser that wrote lately, kept
// under the catalogue key. The browser asks each time, and by the tag of its copy is told that it still
// stands. The tag is the rows' own, in the order of their labels, so the same counts have the same tag.
export async function graphemeCounts(env: Env, ctx: ExecutionContext, url: URL): Promise<{ text: string; tag: string }> {
  const [pointer, stamps] = await Promise.all([currentPointer(env), catalogueStamps(env)]), { pub, through_gen } = pointer, version = catalogueKey(stamps);
  const span = keptFor(env, stamps, pub);
  const key = new Request(`${url.origin}/atlas/graphemes/counts?s=2&v=${encodeURIComponent(span ?? `${pub}:${version}`)}`);
  const cached = await caches.default.match(key);
  if (cached) return { text: await cached.text(), tag: cached.headers.get('etag')! };
  const shared = { pointer, deltas: tallyDeltas(env, pub, through_gen, version) };
  // Both counts of `corpus.json.gz` are read one after the other, so the second finds the file the first kept.
  const corpusRead = async () => { const corpus = await corpusCounts(env, version, shared); return { corpus, filed: await filedCounted(env, version, shared) }; };
  const [collected, { corpus, filed }, claims] = await Promise.all([
    collectedCounts(env, version, undefined, shared),
    corpusRead(),
    filedClaimsKept(env, claimsKey(stamps)),
  ]);
  const place = (chars: Map<number, CharInfo>, char: number) => { const info = chars.get(char); return info ? { label: info.text, grapheme: info.grapheme } : null };
  const rows: Rows = new Map();
  const add = (at: Under | null, kind: number, n: number) => { if (at) addCrops(rows, at, kind, n) };
  for (const c of collected.cells) if (c.char !== -1) add(place(collected.chars, c.char), 0, c.n);
  for (const c of corpus.cells) add(place(corpus.chars, c.char), 1, c.n);
  const family = (id: number) => { const at = place(filed.chars, id); return at && { label: '', grapheme: at.grapheme } };
  for (const c of filed.cells) add(family(c.family), c.kind, c.n);
  fileClaims(rows, claims, r => r.char !== null ? place(collected.chars, r.char) ?? place(corpus.chars, r.char) : r.family !== null ? family(r.family) : null);
  const items = [...rows.values()].filter(row => crops(row) > 0).map(row => [row.label, row.grapheme, row.collected, row.corpus, ...(row.claimed ? [1] : [])]);
  items.sort((a, b) => byCodePoint(a[0] as string, b[0] as string) || byCodePoint(a[1] as string, b[1] as string));
  const text = JSON.stringify({ items }), tag = `W/"${await digest(text)}"`;
  ctx.waitUntil(caches.default.put(key, new Response(text, { headers: { 'content-type': 'application/json', etag: tag, 'cache-control': `public, max-age=${span ? KEPT_SECONDS : 3600}` } })));
  return { text, tag };
}

// ---- The homepage gallery.

// The homepage gallery is dealt from the publication's sample (`gallery/` in answers.py): the corpus
// glyphs whose shuffle falls below one sixty-fourth of its range, records copied in, so a page reads one
// or two objects. A script group deals the sample's glyphs of its category; the scripts the corpus
// holds few glyphs of have pools of their own (WHOLE_GROUPS), up to 32 glyphs of each character, so
// their seed's point falls anywhere in the shuffle range. A glyph a review has relabelled shows its
// row's values, and leaves a group it no longer belongs to.
const GALLERY_GROUPS = ['kana', 'kanji', 'hangul', 'gugyeol', 'tangut', 'seal', 'other'], WHOLE_GROUPS = ['hangul', 'gugyeol', 'tangut', 'seal'];
// A publication made before a group had a pool of its own names none for it.
const NO_POOL = { range: 2 ** 31, shards: 1, glyphs: 0, categories: {} };
export async function gallery(env: Env, ctx: ExecutionContext, q: URLSearchParams, timing = new Timing()): Promise<Json> {
  const parsedGroup = parseGroupParam(q.get('group'));
  const groups = parsedGroup.groups;
  if (groups && groups.some(g => !GALLERY_GROUPS.includes(g))) throw new Problem(400, 'Invalid group.');
  const groupSet = groups && groups.length < GALLERY_GROUPS.length ? new Set(groups) : null;
  const singleGroup = groupSet?.size === 1 ? [...groupSet][0] : null;
  const fineStyles = fineStylesParam(q);
  const styles = fineStyleGroups(fineStyles);
  const limit = integer(q, 'limit', 24, 96), seed = integer(q, 'seed', 0, 2147483647);
  // A sample is the same for anyone who asks with the same group, style, size and seed in the same minute of a
  // publication (`keptFor`), so the edge keeps it, as it keeps a browse listing.
  const [stamps, { pub }] = await Promise.all([catalogueStamps(env), currentPointer(env)]);
  const span = keptFor(env, stamps, pub);
  const keptKey = span === null ? null : new Request(`https://glyphatlas.org/layers/gallery/kept?${new URLSearchParams({ group: groupSet ? [...groupSet].sort().join(',') : '', style: fineStyles ? [...fineStyles].join(',') : '', limit: String(limit),
    seed: String(seed), v: span })}`);
  timing.step('stamps');
  const kept = keptKey ? await caches.default.match(keptKey) : undefined;
  if (kept) { timing.step('sample-hit'); return await kept.json(); }
  const name = singleGroup && WHOLE_GROUPS.includes(singleGroup) ? singleGroup : 'sample', pool = (await galleryIndex(env, pub))[name] ?? NO_POOL;
  const start = seed % pool.range, first = Math.floor(start * pool.shards / pool.range);
  const wanted = (entry: SampleEntry) => (name !== 'sample' || !groupSet || groupSet.has(entry[2])) && (!styles || !entry[4] || styles.has(entry[4]));
  // From the seed's point up through the shards and round to it again: the glyphs of the seed's own
  // shard below its point come last. A pool or group with no glyph reads no shard.
  const chosen: SampleEntry[] = [];
  const any = pool.glyphs > 0 && (name !== 'sample' || !groupSet || [...groupSet].some(g => (pool.categories[g] ?? 0) > 0)) && (!styles || !pool.styles || [...styles].some(name => (pool.styles![name] ?? 0) > 0));
  const scanLimit = fineStyles && needsExactStyleCodes(fineStyles) ? Math.min(limit * 4, 240) : limit;
  for (let i = 0; any && i <= pool.shards && chosen.length < scanLimit; i++) {
    const entries = await galleryShard(env, pub, name, (first + i) % pool.shards);
    for (const entry of entries) if (wanted(entry) && (i === 0 ? entry[1] >= start : i < pool.shards || entry[1] < start)) chosen.push(entry);
  }
  const page = chosen.slice(0, scanLimit);
  timing.step('shards');
  // A mark is the review queue's: a glyph a round showed or found hard is pending, as its record says.
  const listed = await listingItems(env, page.map(e => e[0]), { given: new Map<number, Entry>(page.map(([crop, , , record]) => [crop, record])), timing });
  const items = listed.filter(item => (!groupSet || groupSet.has(categoryOf(String(item.label ?? '')))) && (!fineStyles || fineStyles.has(fineStyleOfName(item.style))))
    .slice(0, limit)
    .map(item => item.state === 'seen' || item.state === 'hard' ? { ...item, state: 'pending' } : item);
  timing.step('items');
  const body = { status: 'ok', available: items.length, items };
  // A sample short of a glyph it chose (a crop gone since the publication) is answered but not kept.
  if (keptKey && listed.length === page.length) ctx.waitUntil(caches.default.put(keptKey, Response.json(body, { headers: { 'cache-control': `public, max-age=${KEPT_SECONDS}` } })));
  return body;
}

// ---- The catalogue.

// A Quick review round leaves movable type out unless asked: it fills whole books with near-identical glyphs.
const REVIEW_SCOPE = 'not:printed/type';
// How long a crop a reviewer skipped stays out of that reviewer's own rounds.
const SKIP_REST_MS = 3 * 24 * 60 * 60 * 1000;
// Shuffle is a 31-bit hash; a seed names the point a listing starts from.
const SHUFFLE_RANGE = 2147483648;
const start = (seed: number) => seed % SHUFFLE_RANGE;
// Browse counts every collected crop by character, book and state, and every visitor gets the same
// answer: the edge keeps one copy per catalogue version.
const FACETS_TTL = 3600;
// What a kept listing or sample stands for: a minute of a publication. The catalogue key moves with every
// review and quiz mark, too often for answers kept under it to be met again, so another visitor sees a
// review once the minute ends, as an isolate's lag already lets them. The key names the publication's
// pointer as well as its stamps: a publication moves its stamps before its answers are up. A writer,
// whose requests come with the lag at 0, is answered under the catalogue key its write moved.
export const KEPT_SECONDS = 60;
export function keptFor(env: Env, stamps: CatalogueStamps | null, pub: string, now = Date.now()): string | null {
  if (!(Number(env.CATALOGUE_LAG) > 0)) return null;
  return `${pub}:${publicationKey(stamps)}:${Math.floor(now / (KEPT_SECONDS * 1000))}`;
}
const STATE_NAMES = ['pending', 'seen', 'flagged', 'checked', 'hard', 'skipped'] as const;
type StateName = typeof STATE_NAMES[number];

// What a listing keeps: characters (null for any), a book, a category (null for any, -1 for none), an
// excluded category (null for none), style group(s) (null for any), a state code, the state codes it is kept
// to (none for any), withheld crops or not, the production ids in scope (null for any), and named crops only.
export type Filter = { chars: Set<number> | null; book: number | null; books?: Set<number> | null; rareFormalBooks?: Set<number> | null; category: number | null; categories?: number[] | null; excludeCategory?: number | null; style?: StyleGroup | null; styles?: Set<StyleGroup> | null; styleCodes?: number[] | null; state: number | null;
  states?: Set<number> | null;
  withheld: boolean; productions: Set<number> | null; named: boolean };
const filterBooks = (f: Filter): Set<number> | null => f.books !== undefined ? f.books : (f.book !== null ? new Set([f.book]) : null);
const filterCategories = (f: Filter): number[] | null => {
  if (f.categories && f.categories.length) return f.categories;
  if (f.category !== null) return [f.category];
  return null;
};
const filterStyles = (f: Filter): StyleGroup[] | null => {
  if (f.styles) return STYLE_NAMES.filter(g => f.styles!.has(g));
  if (f.style) return [f.style];
  return null;
};
const filterStyleIndices = (f: Filter): number[] | null => {
  const s = filterStyles(f);
  return s ? s.map(g => STYLE_GROUP_INDEX[g]) : null;
};
type Row = { char: number | null; book: number; production: number | null; category: number | null; style?: StyleGroup | null; styleCode?: number | null; state: number; quiz: number };
const matches = (f: Filter, r: Row) => {
  const cats = filterCategories(f);
  return (f.chars === null || (r.char !== null && f.chars.has(r.char))) && (!f.named || (r.char ?? -1) !== -1)
    && (f.books !== undefined ? (f.books === null || f.books.has(r.book)) : (f.book === null || r.book === f.book))
    && (cats === null || cats.includes(r.category ?? -1))
    && (f.excludeCategory == null || (r.category ?? -1) !== f.excludeCategory)
    && (f.styles ? (r.style == null || f.styles.has(r.style)) : (!f.style || r.style == null || r.style === f.style))
    && (!f.styleCodes || r.styleCode == null || f.styleCodes.includes(r.styleCode))
    && (f.state === null || r.state === f.state) && (!f.states || f.states.has(r.state)) && (f.withheld || r.quiz === 1)
    && (f.productions === null || f.productions.has(r.production ?? -1));
};

// A filter's conditions on the crops columns, beside the index range a listing reads.
function conditions(f: Filter, skip: { chars?: boolean; book?: boolean; category?: boolean; style?: boolean } = {}, column = (name: string) => name) {
  const where: string[] = [], values: (number | string)[] = [];
  const bs = filterBooks(f);
  if (!skip.book && bs !== null) {
    if (bs.size === 1) { where.push(`${column('book')}=?`); values.push([...bs][0]); }
    else { where.push(`${column('book')} IN (SELECT value FROM json_each(?))`); values.push(JSON.stringify([...bs])); }
  }
  const cats = !skip.category ? filterCategories(f) : null;
  if (cats !== null) {
    if (cats.length === 1) {
      if (cats[0] === -1) where.push(`${column('category')} IS NULL`);
      else { where.push(`${column('category')}=?`); values.push(cats[0]); }
    } else {
      const hasNull = cats.includes(-1);
      const nonNull = cats.filter(c => c !== -1);
      if (hasNull && nonNull.length) {
        where.push(`(${column('category')} IS NULL OR ${column('category')} IN (${nonNull.map(() => '?').join(',')}))`);
        values.push(...nonNull);
      } else if (hasNull) {
        where.push(`${column('category')} IS NULL`);
      } else {
        where.push(`${column('category')} IN (${nonNull.map(() => '?').join(',')})`);
        values.push(...nonNull);
      }
    }
  }
  if (!skip.category && f.excludeCategory != null) {
    where.push(`(${column('category')} IS NULL OR ${column('category')}!=?)`);
    values.push(f.excludeCategory);
  }
  const styleIndices = !skip.style ? filterStyleIndices(f) : null;
  if (styleIndices) {
    const col = column('style');
    const expr = col === 'style' ? STYLE_GROUP_EXPR : `CASE WHEN ${col} BETWEEN 0 AND 1 THEN 0 WHEN ${col} BETWEEN 2 AND 3 THEN 1 ELSE 2 END`;
    if (styleIndices.length === 1) { where.push(`(${expr})=?`); values.push(styleIndices[0]); }
    else { where.push(`(${expr}) IN (${styleIndices.map(() => '?').join(',')})`); values.push(...styleIndices); }
  }
  if (f.styleCodes && f.styleCodes.length) {
    const col = column('style');
    if (f.styleCodes.length === 1) { where.push(`${col}=?`); values.push(f.styleCodes[0]); }
    else { where.push(`${col} IN (${f.styleCodes.map(() => '?').join(',')})`); values.push(...f.styleCodes); }
  }
  if (f.state !== null) { where.push(`${column('state')}=?`); values.push(f.state); }
  if (f.states) { where.push(`${column('state')} IN (SELECT value FROM json_each(?))`); values.push(JSON.stringify([...f.states])); }
  if (!f.withheld) where.push(`${column('quiz')}=1`);
  if (!skip.chars && f.chars !== null) { where.push(`${column('char')} IN (SELECT value FROM json_each(?))`); values.push(JSON.stringify([...f.chars])); }
  else if (!skip.chars && f.named) where.push(`${column('char')} IS NOT NULL`);
  if (f.productions !== null) { where.push(`coalesce(${column('production')},-1) IN (SELECT value FROM json_each(?))`); values.push(JSON.stringify([...f.productions])); }
  return { sql: where.map(w => ` AND ${w}`).join(''), values };
}

// How many corpus glyphs of a book a filter keeps. The publication counts a book's glyphs, but not by
// state, character, style or withheld flag, so they are counted from the book's own index range: its first
// `BOOK_ROWS` rows are read and no more, whatever the filter, so a book larger than that is not counted
// this way (`glyphsOf`).
export const BOOK_ROWS = 40000;
export function bookGlyphsQuery(f: Filter) {
  const bs = filterBooks(f)!;
  const styleIndices = filterStyleIndices(f);
  if (styleIndices?.length === 1) {
    const rest = conditions(f, { book: true, style: true });
    if (bs.size === 1) {
      return { sql: `SELECT count(*) AS n FROM (SELECT kind,char,category,state,quiz,production,style FROM crops INDEXED BY crop_book_style WHERE book=? AND (${STYLE_GROUP_EXPR})=? AND kind<2 LIMIT ${BOOK_ROWS}) WHERE kind=1${rest.sql}`,
        values: [[...bs][0], styleIndices[0], ...rest.values] };
    }
    return { sql: `SELECT count(*) AS n FROM (SELECT kind,char,category,state,quiz,production,style FROM crops INDEXED BY crop_book_style WHERE book IN (SELECT value FROM json_each(?)) AND (${STYLE_GROUP_EXPR})=? AND kind<2 LIMIT ${BOOK_ROWS}) WHERE kind=1${rest.sql}`,
      values: [JSON.stringify([...bs]), styleIndices[0], ...rest.values] };
  }
  const rest = conditions(f, { book: true });
  if (bs.size === 1) {
    return { sql: `SELECT count(*) AS n FROM (SELECT kind,char,category,state,quiz,production,style FROM crops INDEXED BY crop_book_style WHERE book=? AND kind<2 LIMIT ${BOOK_ROWS}) WHERE kind=1${rest.sql}`,
      values: [[...bs][0], ...rest.values] };
  }
  return { sql: `SELECT count(*) AS n FROM (SELECT kind,char,category,state,quiz,production,style FROM crops INDEXED BY crop_book_style WHERE book IN (SELECT value FROM json_each(?)) AND kind<2 LIMIT ${BOOK_ROWS}) WHERE kind=1${rest.sql}`,
    values: [JSON.stringify([...bs]), ...rest.values] };
}
export function bookGlyphsStylesQuery(f: Filter) {
  const rest = conditions(f, { book: true, style: true });
  const bs = filterBooks(f)!;
  if (bs.size === 1) {
    return { sql: `SELECT style, state, count(*) AS n FROM (SELECT style,kind,char,category,state,quiz,production FROM crops INDEXED BY crop_book_style WHERE book=? AND kind<2 LIMIT ${BOOK_ROWS}) WHERE kind=1${rest.sql} GROUP BY style, state`,
      values: [[...bs][0], ...rest.values] };
  }
  return { sql: `SELECT style, state, count(*) AS n FROM (SELECT style,kind,char,category,state,quiz,production FROM crops INDEXED BY crop_book_style WHERE book IN (SELECT value FROM json_each(?)) AND kind<2 LIMIT ${BOOK_ROWS}) WHERE kind=1${rest.sql} GROUP BY style, state`,
    values: [JSON.stringify([...bs]), ...rest.values] };
}
/** The corpus glyphs of a book that a browse filter keeps: counted where the book is small enough to read,
 *  else no more than the publication counts in it and, for the characters named, in the whole corpus. */
async function glyphsOf(env: Env, f: Filter, [collected, corpus]: [number, number], version: string): Promise<number> {
  if (collected + corpus <= BOOK_ROWS) {
    const counting = bookGlyphsQuery(f);
    return (await env.ATLAS.prepare(counting.sql).bind(...counting.values).first<{ n: number }>())?.n ?? 0;
  }
  if (f.chars === null) return corpus;
  let named = 0;
  for (const c of (await corpusCounts(env, version)).cells) if (matches({ ...f, book: null, books: null, category: null }, { ...c, book: -1, category: null })) named += c.n;
  return Math.min(corpus, named);
}

// One index range of a listing, in shuffle order: one per character and priority named, else the book's,
// else one per script category. `priorities` narrows a range with no character to one priority, which
// the crops' row then gives.
export type Range = { from: string; values: (number | string)[] };
/** Which of its characters' crops a round's range holds, by the marks they carry under their character's
 *  text: those marked suspect or the rest (`marked`), those marked agreed or the rest (`agreed`); `null`
 *  leaves a mark unasked. */
export type Doubt = { marked: boolean | null; agreed: boolean | null; texts: ReadonlyMap<number, string> };
// Whether a suspect mark is held on the crop as it shows now, as `suspectOf` holds it: a pending redrawn
// box hides a form or cut doubt, and hides another mark whose box is not the redrawn box.
const markHeld = (s: string, c: string) => `NOT EXISTS (SELECT 1 FROM reviews r WHERE r.crop=${c} AND r.x IS NOT NULL AND (${s}.basis IN ('form','cut') OR ${s}.box IS NULL
  OR abs(r.x - coalesce(json_extract(${s}.box,'$.x'),1e30)) >= 1e-6 OR abs(r.y - coalesce(json_extract(${s}.box,'$.y'),1e30)) >= 1e-6
  OR abs(r.w - coalesce(json_extract(${s}.box,'$.w'),1e30)) >= 1e-6 OR abs(r.h - coalesce(json_extract(${s}.box,'$.h'),1e30)) >= 1e-6))`;
const markSql = (table: 'suspects' | 'agreed', held: boolean | null) => held === null ? ''
  : ` AND ${held ? '' : 'NOT '}EXISTS (SELECT 1 FROM ${table} s WHERE s.crop=crops.id AND s.label=?${table === 'suspects' ? ` AND ${markHeld('s', 'crops.id')}` : ''})`;
export function ranges(f: Filter, kind: 0 | 1, categories: number[], priorities: number[], tier = false, glyphs = false, doubt: Doubt | null = null): Range[] {
  const styleIndices = filterStyleIndices(f);
  if (f.chars !== null) {
    const chars = [...f.chars].sort((a, b) => a - b);
    const kinds = glyphs ? [0, 1] as const : [kind] as const;
    const corpusStyleCodes = (indices: readonly number[] | null): readonly (number | null)[] =>
      f.styleCodes?.length ? [...f.styleCodes].sort((a, b) => a - b)
        : indices ? indices.flatMap(sg => STYLE_CODES_BY_GROUP[sg] ?? [])
        : ALL_STYLE_CODES;
    if (styleIndices && !tier) {
      const rest = conditions(f, { chars: true, style: true });
      const out: Range[] = [];
      for (const char of chars) {
        const doubtTail = doubt ? markSql('suspects', doubt.marked) + markSql('agreed', doubt.agreed) : '';
        const doubtVals = doubt ? [doubt.marked, doubt.agreed].filter(held => held !== null).map(() => doubt.texts.get(char) ?? '') : [];
        for (const k of kinds) {
          if (k === 0) {
            for (const sg of styleIndices) {
              out.push({
                from: `crops INDEXED BY crop_deal_style WHERE char=? AND char IS NOT NULL AND kind=0 AND kind<2 AND (${STYLE_GROUP_EXPR})=?${rest.sql}${doubtTail}`,
                values: [char, sg, ...rest.values, ...doubtVals],
              });
            }
          } else {
            for (const code of corpusStyleCodes(styleIndices)) {
              out.push(code === null
                ? {
                    from: `crops INDEXED BY crop_char WHERE char=? AND kind=1 AND kind<2 AND style IS NULL${rest.sql}${doubtTail}`,
                    values: [char, ...rest.values, ...doubtVals],
                  }
                : {
                    from: `crops INDEXED BY crop_char WHERE char=? AND kind=1 AND kind<2 AND style=?${rest.sql}${doubtTail}`,
                    values: [char, code, ...rest.values, ...doubtVals],
                  });
            }
          }
        }
      }
      return out;
    }
    const rest = conditions(f, { chars: true });
    // Browsing a book by character deals its corpus glyphs of that character after its collected crops.
    const out: Range[] = [];
    for (const char of chars) {
      const doubtTail = doubt ? markSql('suspects', doubt.marked) + markSql('agreed', doubt.agreed) : '';
      const doubtVals = doubt ? [doubt.marked, doubt.agreed].filter(held => held !== null).map(() => doubt.texts.get(char) ?? '') : [];
      for (const k of kinds) {
        if (k === 0) {
          for (const priority of priorities) {
            out.push({
              from: `crops INDEXED BY crop_deal WHERE char=? AND char IS NOT NULL AND kind=0 AND kind<2 AND priority=?${rest.sql}${doubtTail}`,
              values: [char, priority, ...rest.values, ...doubtVals],
            });
          }
        } else {
          const restNoStyle = conditions(f, { chars: true, style: true });
          const bs = filterBooks(f);
          if (bs !== null) {
            const restNoBook = conditions(f, { chars: true, book: true });
            const bookIds = [...bs].sort((a, b) => a - b);
            for (const book of bookIds) {
              for (const priority of priorities) {
                out.push({
                  from: `crops INDEXED BY crop_char_book WHERE char=? AND char IS NOT NULL AND kind=1 AND kind<2 AND book=? AND priority=?${restNoBook.sql}${doubtTail}`,
                  values: [char, book, priority, ...restNoBook.values, ...doubtVals],
                });
              }
            }
          } else {
            for (const code of corpusStyleCodes(styleIndices)) {
              for (const priority of priorities) {
                out.push(code === null
                  ? {
                      from: `crops INDEXED BY crop_char WHERE char=? AND kind=1 AND kind<2 AND style IS NULL AND priority=?${restNoStyle.sql}${doubtTail}`,
                      values: [char, priority, ...restNoStyle.values, ...doubtVals],
                    }
                  : {
                      from: `crops INDEXED BY crop_char WHERE char=? AND kind=1 AND kind<2 AND style=? AND priority=?${restNoStyle.sql}${doubtTail}`,
                      values: [char, code, priority, ...restNoStyle.values, ...doubtVals],
                    });
              }
            }
          }
        }
      }
    }
    return out;
  }
  const only = tier ? { sql: ' AND priority=?', values: priorities } : { sql: '', values: [] };
  const bs = filterBooks(f);
  if (bs !== null) {
    const ids = [...bs].sort((a, b) => a - b);
    const rest = conditions(f, { book: true, style: Boolean(styleIndices) });
    const groups = styleIndices ?? STYLE_GROUP_INDICES;
    // One indexed `crop_book_style` range per book and style group avoids a temp B-tree sort across multi-book filters.
    return ids.flatMap(id => groups.map(group => ({
      from: `crops INDEXED BY crop_book_style WHERE book=? AND (${STYLE_GROUP_EXPR})=? AND kind<2${glyphs ? '' : ' AND kind=0'}${rest.sql}${only.sql}`,
      values: [id, group, ...rest.values, ...only.values],
    })));
  }
  const cats = filterCategories(f) ?? [...categories, -1].filter(code => code !== f.excludeCategory);
  const rest = conditions(f, { category: true, style: Boolean(styleIndices) });
  const groups = styleIndices ?? STYLE_GROUP_INDICES;
  const out: Range[] = [];
  for (const group of groups) {
    if (group === STYLE_GROUP_INDEX.formal && f.rareFormalBooks?.size) {
      const bookIds = [...f.rareFormalBooks].sort((a, b) => a - b);
      const bookRest = conditions(f, { book: true, style: Boolean(styleIndices) });
      for (const id of bookIds) {
        out.push({
          from: `crops INDEXED BY crop_book_style WHERE book=? AND (${STYLE_GROUP_EXPR})=? AND kind<2 AND kind=0${bookRest.sql}${only.sql}`,
          values: [id, group, ...bookRest.values, ...only.values],
        });
      }
      continue;
    }
    for (const code of cats) {
      out.push({
        from: `crops INDEXED BY crop_listing_style WHERE ${code === -1 ? 'category IS NULL' : 'category=?'} AND (${STYLE_GROUP_EXPR})=? AND kind=0${rest.sql}${only.sql}`,
        values: [...(code === -1 ? [] : [code]), group, ...rest.values, ...only.values],
      });
    }
  }
  return out;
}
// A range read from the seed's point up (`>=`) or below it (`<`), after the last crop a page showed.
export const sideQuery = (range: Range, side: '>=' | '<', after = false) =>
  `SELECT id,shuffle FROM ${range.from} AND shuffle${side}?${after ? ' AND (shuffle,id)>(?,?)' : ''} ORDER BY shuffle,id LIMIT ?`;
type Dealt = { id: number; shuffle: number };
// Where a listing stands: the last crop it showed and on which side of the seed's point (`a` from the
// point up, `b` below it), or how many of a list it showed.
export type Place = { side: 'a' | 'b'; shuffle: number; id: number } | { n: number } | null;

/** The next `limit` crops the ranges hold together, from the seed's point up and round past the highest,
 *  after `from`, leaving out `exclude`; `more` when some are left. Each range reads at most `limit` crops
 *  past the place (and as many again as are left out), however deep the page. */
export async function deal(env: Env, list: Range[], start: number, from: Place, limit: number, exclude: Set<number>): Promise<{ rows: Dealt[]; more: boolean }> {
  if (!list.length || limit <= 0) return { rows: [], more: false };
  const after = from && 'side' in from ? from : null;
  const read = async (side: '>=' | '<', n: number, at: Dealt | null) => (await env.ATLAS.batch<Dealt>(list.map(range =>
    env.ATLAS.prepare(sideQuery(range, side, at !== null)).bind(...range.values, start, ...(at ? [at.shuffle, at.id] : []), n))))
    .flatMap(r => r.results).sort((a, b) => a.shuffle - b.shuffle || a.id - b.id).filter(row => !exclude.has(row.id));
  const want = limit + 1 + exclude.size;
  const up = after?.side === 'b' ? [] : await read('>=', want, after);
  if (up.length > limit) return { rows: up.slice(0, limit), more: true };
  const below = await read('<', want - up.length, after?.side === 'b' ? after : null);
  const rows = [...up, ...below];
  return { rows: rows.slice(0, limit), more: rows.length > limit };
}

// A cursor names the list a listing has reached (its stage) and its place in it.
export function cursorText(stage: number, place: Place): string {
  if (place === null) return String(stage);
  return 'n' in place ? `${stage}.${place.n}` : `${stage}.${place.side}.${place.shuffle}.${publicId(place.id)}`;
}
export function cursorOf(text: string | null): { stage: number; place: Place } {
  if (text === null) return { stage: 0, place: null };
  const parts = text.split('.');
  const stage = /^\d{1,2}$/.test(parts[0]) ? Number(parts[0]) : NaN;
  if (parts.length === 1 && !isNaN(stage)) return { stage, place: null };
  if (parts.length === 2 && !isNaN(stage) && /^\d{1,6}$/.test(parts[1])) return { stage, place: { n: Number(parts[1]) } };
  const crop = parts.length === 4 ? cropOf(parts[3]) : null;
  if (!isNaN(stage) && (parts[1] === 'a' || parts[1] === 'b') && /^\d{1,10}$/.test(parts[2] ?? '') && crop !== null)
    return { stage, place: { side: parts[1], shuffle: Number(parts[2]), id: crop } };
  throw new Problem(422, 'Invalid cursor.');
}
// The lists a listing runs through in turn: crops already chosen (`ids`), or index ranges dealt in
// shuffle order. A listing ends where the index does: the counts only say how many there are.
export type Stage = { ids: number[] } | { list: Range[] };
/** One page of the stages from the cursor's place: the crops, and the cursor of the next page, null
 *  once no stage has any left. A page that fills at the end of a stage names the next one, which may
 *  hold none. */
export async function page(env: Env, stages: Stage[], start: number, cursor: string | null, limit: number, exclude: Set<number>) {
  let { stage, place } = cursorOf(cursor);
  const ids: number[] = [];
  while (ids.length < limit && stage < stages.length) {
    const at = stages[stage], room = limit - ids.length;
    if ('ids' in at) {
      const from = place && 'n' in place ? place.n : 0, taken = at.ids.slice(from, from + room);
      ids.push(...taken);
      if (from + taken.length < at.ids.length) return { ids, next: cursorText(stage, { n: from + taken.length }) };
    } else {
      const dealt = await deal(env, at.list, start, place, room, exclude);
      ids.push(...dealt.rows.map(row => row.id));
      if (dealt.more) {
        const last = dealt.rows[dealt.rows.length - 1];
        return { ids, next: cursorText(stage, { side: last.shuffle >= start ? 'a' : 'b', shuffle: last.shuffle, id: last.id }) };
      }
    }
    stage++; place = null;
  }
  return { ids, next: stage < stages.length ? cursorText(stage, null) : null };
}

// ---- A listing in an order of characters.
// Besides the deal from the seed, a browse page lists its crops character by character, each character's
// crops in shuffle order, so the crops of one character stand together: in code-point order (`code`), by
// stroke count and then code point (`strokes`, the characters with no count last), or
// grapheme by grapheme, the graphemes with the most crops first (`most`) or the fewest (`fewest`), each
// grapheme's head before its other characters; in a work, or a few, their own crops alone. The counts name the characters a filter keeps and how many
// crops each holds; a page reads the characters whose crops all fit it together, and the one it stops in,
// or continues, up to the page alone. Each character has a key the order sorts by: its code points, or its
// grapheme's rank, the head's code points and its own. A cursor holds a character's key, as
// `u.<hex>-<hex>…`, the character to start at, or `u.<hex>-<hex>….<shuffle>.<crop>`, after a crop of it: the
// order moves as characters gain their first crop or lose their last, and a character stays where it is in
// it. A grapheme ranks by the publication's counts, which stand until the next, so a review between two
// pages moves no grapheme past the cursor; a ranked cursor begins `r<tag>` in place of `u`, the tag naming
// the publication it ranks by, and once another is current the listing says the order moved. A cursor in
// stroke order begins `s`; a cursor of another order than the one asked for says the order moved too.
export const ORDERS = ['code', 'strokes', 'most', 'fewest', 'page'] as const;
export type OrderName = typeof ORDERS[number];
export const orderOf = (value: string | null): OrderName | null => (ORDERS as readonly string[]).includes(value ?? '') ? value as OrderName : null;
export type CodePlace = { from: number[] | null; after: { shuffle: number; id: number } | null; lead?: string | null };
export type PagePlace = { pageIndex: number; offset: number; isPage: boolean };
export const pageCursorText = (pageIndex: number, offset: number) => `p.${pageIndex}.${offset}`;
export function pageCursorOf(text: string | null): PagePlace {
  if (text === null) return { pageIndex: 0, offset: 0, isPage: true };
  const m = /^p\.(\d{1,6})\.(\d{1,6})$/.exec(text);
  if (m) return { pageIndex: Number(m[1]), offset: Number(m[2]), isPage: true };
  if (/^(u|s|r[0-9a-f]{8})\./.test(text) || /^\d{1,2}(\.|$)/.test(text)) {
    return { pageIndex: 0, offset: 0, isPage: false };
  }
  throw new Problem(422, 'Invalid cursor.');
}
/** A publication's tag in a ranked cursor: eight hex digits of its FNV-1a hash. */
export const publicationTag = (pub: string) => {
  let hash = 0x811c9dc5;
  for (let i = 0; i < pub.length; i++) hash = Math.imul(hash ^ pub.charCodeAt(i), 0x01000193) >>> 0;
  return hash.toString(16).padStart(8, '0');
};
/** The lead of a cursor in an order: `u` in code-point order, `s` by stroke count, `r<tag>` ranked by a publication. */
export const codeLead = (order: OrderName, pub: string) => order === 'code' ? 'u' : order === 'strokes' ? 's' : 'r' + publicationTag(pub);
const LEAD = /^(u|s|r[0-9a-f]{8})$/;
export const codeCursorText = (at: number[], after: CodePlace['after'], lead = 'u') => {
  const key = `${lead}.${at.map(point => point.toString(16)).join('-')}`;
  return after ? `${key}.${after.shuffle}.${publicId(after.id)}` : key;
};
export function codeCursorOf(text: string | null): CodePlace {
  if (text === null) return { from: null, after: null, lead: null };
  const parts = text.split('.'), lead = parts[0];
  if (LEAD.test(lead) && /^[0-9a-f]{1,6}(-[0-9a-f]{1,6}){0,63}$/.test(parts[1] ?? '')) {
    const from = parts[1].split('-').map(hex => parseInt(hex, 16));
    if (parts.length === 2) return { from, after: null, lead };
    const crop = parts.length === 4 && /^\d{1,10}$/.test(parts[2]) ? cropOf(parts[3]) : null;
    if (crop !== null) return { from, after: { shuffle: Number(parts[2]), id: crop }, lead };
  }
  throw new Problem(422, 'Invalid cursor.');
}
/** A character in an order: its crops (`n`), its key (`at`), and the heading it stands under with that
 *  heading's crops: itself in code-point and stroke order, its grapheme's head otherwise; in stroke order,
 *  its strokes too (null for none). */
export type Coded = { char: number; text: string; n: number; at: number[]; head: string; total: number; strokes?: number | null };
const comparePoints = (a: number[], b: number[]) => {
  for (let i = 0; i < Math.min(a.length, b.length); i++) if (a[i] !== b[i]) return a[i] - b[i];
  return a.length - b.length;
};
/** Where a place stands in the order: the character it names, or the first after it where that one has gone. */
export function codeIndex(order: Coded[], { from, after }: CodePlace): { at: number; after: CodePlace['after'] } {
  if (from === null) return { at: 0, after: null };
  let low = 0, high = order.length;
  while (low < high) { const mid = (low + high) >> 1; if (comparePoints(order[mid].at, from) < 0) low = mid + 1; else high = mid; }
  return { at: low, after: low < order.length && comparePoints(order[low].at, from) === 0 ? after : null };
}
// A rank fits a key's six hex digits; a character with no stroke count takes the top, after every count.
const RANK_TOP = 0xffffff;
/** The characters whose crops a filter keeps, in the order named, each with its count. `published` counts
 *  the publication's own cells at the head of `cells`, which rank the graphemes; `kept` cells are those the
 *  filter already kept, counted from the works' own index ranges. */
export function codeOrder(cells: Iterable<Row & { n: number }> & { readonly length: number }, chars: ReadonlyMap<number, CharInfo | { text: string; grapheme?: string }>, f: Filter, order: OrderName = 'code', published = cells.length, kept = false): Coded[] {
  const by = new Map<number, number>(), keeps = (c: Row) => kept || matches(f, c);
  // The reviews since the publication count as signed cells, so a character's are summed before one with none is left out.
  for (const c of cells) if (c.char !== null && chars.has(c.char) && keeps(c)) by.set(c.char, (by.get(c.char) ?? 0) + c.n);
  for (const [char, n] of by) if (n <= 0) by.delete(char);
  // Each text's code points are read once: the comparison runs some hundred thousand times on the whole collection.
  const points = (text: string) => [...text].map(c => c.codePointAt(0)!);
  if (order === 'code') {
    return [...by].map(([char, n]) => { const text = chars.get(char)!.text; return { char, text, n, at: points(text), head: text, total: n } })
      .sort((a, b) => comparePoints(a.at, b.at) || a.char - b.char);
  }
  if (order === 'strokes') {
    return [...by].map(([char, n]) => {
      const text = chars.get(char)!.text, strokes = strokesOf(text);
      return { char, text, n, at: [strokes ?? RANK_TOP, ...points(text)], head: text, total: n, strokes };
    }).sort((a, b) => comparePoints(a.at, b.at) || a.char - b.char);
  }
  // A character's grapheme is its head's key (`U+306F`), the head's own text in the counts kept before keys.
  const heads = new Map<string, string>();
  const headOf = (char: number) => {
    const info = chars.get(char)!, key = info.grapheme || info.text;
    let head = heads.get(key);
    if (head === undefined) heads.set(key, head = /^U\+[0-9A-F]{4,6}( U\+[0-9A-F]{4,6})*$/.test(key) ? graphemeText(key) : key);
    return head;
  };
  const ranked = new Map<string, number>(), totals = new Map<string, number>();
  let left = published;
  for (const c of cells) {
    if (left-- <= 0) break;
    if (c.char !== null && chars.has(c.char) && keeps(c)) ranked.set(headOf(c.char), (ranked.get(headOf(c.char)) ?? 0) + c.n);
  }
  for (const [char, n] of by) totals.set(headOf(char), (totals.get(headOf(char)) ?? 0) + n);
  return [...by].map(([char, n]) => {
    const head = headOf(char), text = chars.get(char)!.text, rank = Math.min(Math.max(ranked.get(head) ?? 0, 0), RANK_TOP);
    // After the rank, the head's code points and a 0 (no code point is 0, so a longer head sorts apart),
    // then 0 for the head itself and 1 for the other characters, in code-point order.
    return { char, text, n, at: [order === 'most' ? RANK_TOP - rank : rank, ...points(head), 0, text === head ? 0 : 1, ...points(text)], head, total: totals.get(head)! };
  }).sort((a, b) => comparePoints(a.at, b.at) || a.char - b.char);
}
// The order an isolate worked out last, by publication, order and filter, for a minute: sorting every
// character takes a tenth of a second, and a page reads on past counts that moved since. A writer, whose
// requests come with the lag at 0, has it worked out again, so a character its save gave a first crop is listed.
const codeOrders = new Map<string, { until: number; order: Coded[] }>();
export async function codeOrderKept(env: Env, key: string, work: () => Coded[] | Promise<Coded[]>, now = Date.now()): Promise<Coded[]> {
  if (!(Number(env.CATALOGUE_LAG) > 0)) return work();
  const kept = codeOrders.get(key);
  if (kept && kept.until > now) return kept.order;
  const order = await work();
  codeOrders.delete(key); codeOrders.set(key, { until: now + KEPT_SECONDS * 1000, order });
  while (codeOrders.size > 16) codeOrders.delete(codeOrders.keys().next().value!);
  return order;
}
// The characters of works whose corpus glyphs the publication counts by work alone, counted from each
// work's own index range: `BOOK_ROWS` rows at most, which the works' counts bound together beforehand.
export const workCharsQuery = (f: Filter, book: number, most = BOOK_ROWS) => {
  const rest = conditions(f, { book: true });
  return { sql: `SELECT char,count(*) AS n FROM (SELECT char FROM crops INDEXED BY crop_book_style WHERE book=? AND kind<2 AND char IS NOT NULL${rest.sql} LIMIT ${most}) GROUP BY char`, values: [book, ...rest.values] };
};
// The crops of the characters named, in no order: those of a page's characters whose crops all fit it. A
// style group narrows the index range itself, so a character's crops of other styles are not read past;
// in a work, the work does, its collected crops and corpus glyphs both, and the style is read from the index.
export const codeGroupQuery = (f: Filter) => {
  const styles = filterStyleIndices(f), rest = conditions(f, { chars: true, style: true });
  if (filterBooks(f) !== null) {
    const inWork = conditions(f, { chars: true });
    return { sql: `SELECT id,shuffle,char FROM crops INDEXED BY crop_char_book WHERE char IN (SELECT value FROM json_each(?)) AND char IS NOT NULL AND kind IN (0,1) AND kind<2${inWork.sql} LIMIT ?`, values: inWork.values };
  }
  const index = styles ? `crop_deal_style WHERE char IN (SELECT value FROM json_each(?)) AND char IS NOT NULL AND kind=0 AND kind<2 AND (${STYLE_GROUP_EXPR}) IN (${styles.map(() => '?').join(',')})`
    : 'crop_deal WHERE char IN (SELECT value FROM json_each(?)) AND char IS NOT NULL AND kind=0 AND kind<2';
  return { sql: `SELECT id,shuffle,char FROM crops INDEXED BY ${index}${rest.sql} LIMIT ?`, values: [...(styles ?? []), ...rest.values] };
};
/** A character's crops in shuffle order, read one range at a time: in a work, one range a work and kind. */
export function codeRanges(f: Filter, char: number, categories: number[], priorities: number[]): Range[] {
  const works = filterBooks(f);
  if (works === null) return ranges({ ...f, chars: new Set([char]) }, 0, categories, priorities);
  const rest = conditions(f, { chars: true, book: true });
  return [...works].sort((a, b) => a - b).flatMap(book => [0, 1].map(kind => ({
    from: `crops INDEXED BY crop_char_book WHERE char=? AND kind=? AND kind<2 AND book=?${rest.sql}`, values: [char, kind, book, ...rest.values] })));
}
// The works an order of characters lists together at most: a character reads one range a work.
export const CODE_WORKS = 8;
// The works an IDS pattern is narrowed to at most, and the crops they hold together where corpus glyphs are
// among them, which are counted by character from the works' own index ranges.
// In works that hold more, the pattern's characters are counted from their own index ranges, as long as the crops
// they have on the whole site and those ranges come to `PATTERN_READS` at most.
const PATTERN_WORKS = 64, PATTERN_ROWS = 100_000, PATTERN_READS = 200_000;
/** The characters named that a work holds, each with its crops, from one index range a character and kind. */
export const namedCharsQuery = (f: Filter, book: number) => {
  const rest = conditions(f, { chars: true, book: true });
  return { sql: `SELECT char,count(*) AS n FROM (SELECT char FROM crops INDEXED BY crop_char_book WHERE char IN (SELECT value FROM json_each(?)) AND char IS NOT NULL AND kind IN (0,1) AND kind<2 AND book=?${rest.sql} LIMIT ${PATTERN_READS}) GROUP BY char`,
    values: [JSON.stringify([...f.chars!]), book, ...rest.values] };
};
/** One page of a listing in an order of characters from `place`: the crops, the cursor of the next page,
 *  null past the last character, and the characters the page reached (`from` up to `to`). */
export async function codePage(env: Env, order: Coded[], f: Filter, categories: number[], priorities: number[], place: CodePlace, limit: number, exclude: Set<number>, lead = 'u') {
  const ids: number[] = [];
  let { at, after } = codeIndex(order, place);
  const first = at;
  // Characters up to `alone` are read one at a time: a read of several together came back fuller than their counts.
  let alone = -1;
  for (let reads = 0; ids.length < limit && at < order.length && reads < 8; reads++) {
    const room = limit - ids.length, each = room + 1 + exclude.size;
    const together: number[] = [], single: number[] = [];
    let budget = room;
    for (let i = at; i < order.length && budget > 0; i++) {
      ((i === at && after) || i <= alone || order[i].n > budget ? single : together).push(i);
      budget -= Math.min(order[i].n, budget);
    }
    const group = codeGroupQuery(f), cap = together.reduce((sum, i) => sum + order[i].n, 0) + room + exclude.size;
    const lists = single.map(i => codeRanges(f, order[i].char, categories, priorities));
    const from = (i: number) => i === at ? after : null;
    const results = await env.ATLAS.batch<Dealt & { char?: number }>([
      ...(together.length ? [env.ATLAS.prepare(group.sql).bind(JSON.stringify(together.map(i => order[i].char)), ...group.values, cap)] : []),
      ...single.flatMap((i, k) => lists[k].map(range => {
        const past = from(i);
        return env.ATLAS.prepare(sideQuery(range, '>=', past !== null)).bind(...range.values, 0, ...(past ? [past.shuffle, past.id] : []), each);
      })),
    ]);
    const ordered = (rows: Dealt[]) => rows.filter(row => !exclude.has(row.id)).sort((a, b) => a.shuffle - b.shuffle || a.id - b.id);
    // Each character's crops as read, and whether they are all of them.
    const read = new Map<number, { rows: Dealt[]; whole: boolean }>();
    const grouped = together.length ? results[0].results : [];
    const full = together.length > 0 && grouped.length >= cap;
    if (!full) {
      const index = new Map(together.map(i => [order[i].char, i]));
      const rows = new Map(together.map(i => [i, [] as Dealt[]]));
      for (const row of grouped) rows.get(index.get(row.char!)!)!.push(row);
      for (const [i, list] of rows) read.set(i, { rows: ordered(list), whole: true });
    }
    let next = together.length ? 1 : 0;
    single.forEach((i, k) => {
      const kept = ordered(results.slice(next, next + lists[k].length).flatMap(r => r.results));
      next += lists[k].length;
      read.set(i, { rows: kept.slice(0, room), whole: kept.length <= room });
    });
    // Through the characters read, in order, as far as the page has room; characters read together that
    // came back fuller than their counts are read again, one at a time.
    for (let i = at; i < order.length; i++) {
      const entry = read.get(i);
      if (!entry) { if (full && together.includes(i)) alone = Math.max(...together); break; }
      const taken = entry.rows.slice(0, limit - ids.length);
      ids.push(...taken.map(row => row.id));
      if (taken.length < entry.rows.length || !entry.whole) {
        const last = taken.at(-1);
        if (last) { at = i; after = { shuffle: last.shuffle, id: last.id }; }
        break;
      }
      at = i + 1; after = null;
      if (ids.length >= limit) break;
    }
  }
  return { ids, next: at < order.length ? codeCursorText(order[at].at, after, lead) : null, from: first, to: Math.min(after ? at + 1 : at, order.length) };
}
/** The heading of each character a page reached: its head and the head's crops, and in stroke order its strokes. */
export const codeHeads = (order: Coded[], from: number, to: number) =>
  Object.fromEntries(order.slice(from, to).map(entry => [entry.text, entry.strokes !== undefined ? [entry.head, entry.total, entry.strokes] : [entry.head, entry.total]]));

// ---- A listing in original page typesetting / reading order (`order=page`).
// For one or a few works (`books.size <= CODE_WORKS`), lists crops page by page in natural page
// sequence, and within each page in the exact crop-box order shown on `/pages/[id]` (saved
// `page_order` override, published `page.crops` order, or geometric reading order via
// `orderPageUnits`). Every D1 read uses an existing covering or primary-key index:
// - `bookPagesQuery`: `COVERING INDEX pages_book (book=?)`
// - `pageCropsRangeQuery`: `INTEGER PRIMARY KEY (rowid>=? AND rowid<?)`
// - `bookCharCropsQuery`: `COVERING INDEX crop_char_book (char=? AND kind=? AND book=?)`
// - `bookAllCropsQuery`: `COVERING INDEX crop_book_style (book=? AND style_group=?)`
// - `corpusPageCropsQuery`: `INTEGER PRIMARY KEY (rowid=?)`
export const bookPagesQuery = () => 'SELECT id,book,key,rev FROM pages WHERE book=?';
export function pageCropsRangeQuery(f: Filter) {
  const rest = conditions(f, { book: true });
  return {
    sql: `SELECT id FROM crops WHERE id>=? AND id<? AND +book=? AND kind<2${rest.sql} ORDER BY id`,
    values: rest.values,
  };
}
export function bookCharCropsQuery(f: Filter, book: number) {
  const rest = conditions(f, { chars: true, book: true });
  return {
    sql: `SELECT id FROM crops INDEXED BY crop_char_book WHERE char IN (SELECT value FROM json_each(?)) AND char IS NOT NULL AND kind IN (0,1) AND kind<2 AND book=?${rest.sql} LIMIT ${BOOK_ROWS}`,
    values: [JSON.stringify([...f.chars!].sort((a, b) => a - b)), book, ...rest.values],
  };
}
export function bookAllCropsQuery(f: Filter, book: number) {
  const styles = filterStyleIndices(f) ?? [...STYLE_GROUP_INDICES];
  const rest = conditions(f, { book: true, style: true });
  return {
    sql: `SELECT id FROM crops INDEXED BY crop_book_style WHERE book=? AND (${STYLE_GROUP_EXPR}) IN (${styles.map(() => '?').join(',')}) AND kind<2${rest.sql} LIMIT ${BOOK_ROWS}`,
    values: [book, ...styles, ...rest.values],
  };
}
export function corpusPageCropsQuery(f: Filter, book: number) {
  const rest = conditions(f, { book: true }, name => `c.${name}`);
  return {
    sql: `SELECT c.id FROM json_each(?) j CROSS JOIN crops c ON c.id=j.value WHERE +c.book=? AND c.kind<2${rest.sql}`,
    values: [book, ...rest.values],
  };
}

type PageSlot =
  | { kind: 'physical'; bookId: number; bookKey: string; pageId: number; pageKey: string; rev: number; pageNum: number | null }
  | { kind: 'corpus'; bookId: number; bookKey: string; pageKey: string; pageNum: number | null; unitIds: number[] }
  | { kind: 'chunk'; bookId: number; bookKey: string; pageId: number; pageKey: string; rev: number; pageNum: null };

const PAGE_SCAN_BATCH = 8;
const PAGE_MAX_BATCHES = 4;

/** One page of a book-scoped listing in original page typesetting / reading order (`order=page`). */
export async function pageOrderPage(
  env: Env,
  ctx: ExecutionContext,
  books: Set<number>,
  f: Filter,
  place: PagePlace,
  limit: number,
  exclude: Set<number>,
  pubKey: string,
  bookSizes: Map<number, [number, number]>,
): Promise<{ ids: number[]; next: string | null; pageIndexById: Map<number, number> }> {
  const bookIds = [...books].sort((a, b) => a - b);
  const [metaMap, pageBatches] = await Promise.all([
    bookMeta(env, bookIds, pubKey),
    env.ATLAS.batch<{ id: number; book: number; key: string; rev: number }>(
      bookIds.map(id => env.ATLAS.prepare(bookPagesQuery()).bind(id)),
    ),
  ]);
  const bookKeyOf = (id: number) => metaMap.get(id)?.key ?? String(id);
  const orderedBooks = [...bookIds].sort((a, b) => byCodePoint(bookKeyOf(a), bookKeyOf(b)) || a - b);
  const pagesByBook = new Map<number, { id: number; book: number; key: string; rev: number }[]>();
  bookIds.forEach((id, i) => pagesByBook.set(id, pageBatches[i]?.results ?? []));

  // Build the deterministic ordered list of pages across the selected work(s).
  const slots: PageSlot[] = [];
  const booksWithMixed = new Set<number>();
  for (const bookId of orderedBooks) {
    const bKey = bookKeyOf(bookId);
    const rows = pagesByBook.get(bookId) ?? [];
    const physical = rows.filter(r => !r.key.startsWith('corpus:'));
    const chunks = rows.filter(r => r.key.startsWith('corpus:'));
    if (physical.length) {
      if (chunks.length || (bookSizes.get(bookId)?.[1] ?? 0) > 0) booksWithMixed.add(bookId);
      const sorted = physical
        .map(row => ({ row, seq: pageSeq(row.key) }))
        .sort((a, b) => (a.seq ?? Number.MAX_SAFE_INTEGER) - (b.seq ?? Number.MAX_SAFE_INTEGER) || byCodePoint(a.row.key, b.row.key) || a.row.id - b.row.id);
      for (const { row, seq } of sorted) {
        slots.push({ kind: 'physical', bookId, bookKey: bKey, pageId: row.id, pageKey: row.key, rev: row.rev, pageNum: seq });
      }
    } else {
      const corpus = await corpusBookPages(env, bKey, ctx);
      if (corpus?.pages.length) {
        for (const cp of corpus.pages) {
          slots.push({
            kind: 'corpus',
            bookId,
            bookKey: bKey,
            pageKey: cp.id,
            pageNum: typeof cp.seq === 'number' ? cp.seq + 1 : pageSeq(cp.id),
            unitIds: cp.units.map(u => u[0]),
          });
        }
      } else {
        chunks.sort((a, b) => a.id - b.id);
        for (const row of chunks) {
          slots.push({ kind: 'chunk', bookId, bookKey: bKey, pageId: row.id, pageKey: row.key, rev: row.rev, pageNum: null });
        }
      }
    }
  }

  if (!slots.length || place.pageIndex >= slots.length) return { ids: [], next: null, pageIndexById: new Map() };

  // When filtering by character(s), jump directly to matching crops via covering index `crop_char_book`.
  let prematchedByPage: Map<number, number[]> | null = null;
  let prematchedSet: Set<number> | null = null;
  const populatePrematched = (rows: { id: number }[]) => {
    prematchedByPage = new Map();
    prematchedSet = new Set();
    for (const row of rows) {
      if (exclude.has(row.id)) continue;
      prematchedSet.add(row.id);
      const pid = pageOf(row.id);
      const list = prematchedByPage.get(pid);
      if (list) list.push(row.id);
      else prematchedByPage.set(pid, [row.id]);
    }
  };
  if (f.chars !== null) {
    const queries = orderedBooks.map(bookId => bookCharCropsQuery(f, bookId));
    const res = await env.ATLAS.batch<{ id: number }>(queries.map(q => env.ATLAS.prepare(q.sql).bind(...q.values)));
    populatePrematched(res.flatMap(r => r.results));
  }

  // Lazily load `mixedPages` per book only when needed for a book that has both physical pages and corpus cuts.
  const mixedCache = new Map<string, Awaited<ReturnType<typeof mixedPages>>>();
  const getMixed = async (bookKey: string) => {
    if (!mixedCache.has(bookKey)) mixedCache.set(bookKey, await mixedPages(env, bookKey, ctx));
    return mixedCache.get(bookKey)!;
  };

  // Order a single page's matched crop IDs to match `/pages/[id]` crop-box order verbatim,
  // returning each matched crop together with its 1-based crop-box index on the full page.
  const orderSlot = async (slot: PageSlot, matchedIds: number[], mixedMatchedIds: number[] = []): Promise<{ id: number; pageIndex: number }[]> => {
    const kept = matchedIds.filter(id => !exclude.has(id));
    const keptMixed = mixedMatchedIds.filter(id => !exclude.has(id));
    if (!kept.length && !keptMixed.length) return [];
    if (slot.kind === 'chunk') return kept.sort((a, b) => a - b).map((id, i) => ({ id, pageIndex: i + 1 }));
    if (slot.kind === 'corpus') {
      const savedOrder = await getPageOrder(env, slot.pageKey);
      const set = new Set(kept);
      const allUnits = slot.unitIds.map(id => ({ id: publicId(id), numericId: id, line_id: 'corpus', box: null }));
      const ordered = orderPageUnits(allUnits, { savedIds: savedOrder?.crop_ids ?? null });
      const out: { id: number; pageIndex: number }[] = [];
      for (let i = 0; i < ordered.length; i++) {
        if (set.has(ordered[i].numericId)) out.push({ id: ordered[i].numericId, pageIndex: i + 1 });
      }
      return out;
    }
    const [read, savedOrder] = await Promise.all([
      bundle(env, slot.pageId, slot.rev),
      getPageOrder(env, slot.pageKey),
    ]);
    const matchedSet = new Set([...kept, ...keptMixed]);
    const bySlot = read?.bySlot;
    const textToSlot = bySlot ? new Map([...bySlot.values()].map(entry => [entry.id, entry.slot])) : null;
    const publishedIds: number[] = [];
    const seen = new Set<number>();
    if (textToSlot && Array.isArray(read?.page?.crops)) {
      for (const textId of read.page.crops as string[]) {
        const s = textToSlot.get(textId);
        if (s === undefined) continue;
        const entry = bySlot?.get(s);
        if (entry?.retired) continue;
        const cid = cropId(slot.pageId, s);
        if (!seen.has(cid)) {
          seen.add(cid);
          publishedIds.push(cid);
        }
      }
    }
    if (bySlot) {
      for (const [s, entry] of [...bySlot.entries()].sort((a, b) => a[0] - b[0])) {
        if (entry?.retired) continue;
        const cid = cropId(slot.pageId, s);
        if (!seen.has(cid)) {
          seen.add(cid);
          publishedIds.push(cid);
        }
      }
    }
    for (const cid of kept.sort((a, b) => a - b)) {
      if (!seen.has(cid)) {
        seen.add(cid);
        publishedIds.push(cid);
      }
    }
    const units = publishedIds.map(cid => {
      const entry = bySlot?.get(cid % PAGE);
      return {
        id: publicId(cid),
        numericId: cid,
        line_id: typeof entry?.line_id === 'string' && entry.line_id ? entry.line_id : null,
        box: entry?.box ?? null,
      };
    });
    let hasMixed = false;
    if (booksWithMixed.has(slot.bookId)) {
      const mixedMap = await getMixed(slot.bookKey);
      const entries = mixedMap?.get(slot.pageKey) ?? [];
      if (entries.length) hasMixed = true;
      for (const entry of entries) {
        if (!seen.has(entry.id)) {
          seen.add(entry.id);
          units.push({
            id: publicId(entry.id),
            numericId: entry.id,
            line_id: null,
            box: entry.box ?? null,
          });
        }
      }
    }
    const ordered = orderPageUnits(units, {
      savedIds: savedOrder?.crop_ids ?? null,
      writingMode: read?.page?.writing_mode,
      mixed: hasMixed,
    });
    const out: { id: number; pageIndex: number }[] = [];
    for (let i = 0; i < ordered.length; i++) {
      if (matchedSet.has(ordered[i].numericId)) out.push({ id: ordered[i].numericId, pageIndex: i + 1 });
    }
    return out;
  };

  const rangeQuery = pageCropsRangeQuery(f);
  const totalBookCrops = orderedBooks.reduce((sum, id) => {
    const pair = bookSizes.get(id);
    return sum + (pair ? pair[0] + pair[1] : BOOK_ROWS + 1);
  }, 0);

  const ids: number[] = [];
  const pageIndexById = new Map<number, number>();
  let idx = place.pageIndex;
  let offset = place.offset;
  let batchesUsed = 0;

  while (ids.length < limit && idx < slots.length) {
    if (prematchedSet !== null) {
      const slot = slots[idx];
      let matched: number[] = [];
      let mixedMatched: number[] = [];
      if (slot.kind === 'corpus') {
        matched = slot.unitIds.filter(id => prematchedSet!.has(id));
      } else {
        matched = prematchedByPage!.get(slot.pageId) ?? [];
        if (slot.kind === 'physical' && booksWithMixed.has(slot.bookId)) {
          const mixedMap = await getMixed(slot.bookKey);
          const entries = mixedMap?.get(slot.pageKey) ?? [];
          mixedMatched = entries.map(e => e.id).filter(id => prematchedSet!.has(id));
        }
      }
      if (!matched.length && !mixedMatched.length) {
        idx++;
        offset = 0;
        continue;
      }
      const ordered = await orderSlot(slot, matched, mixedMatched);
      const taken = ordered.slice(offset, offset + (limit - ids.length));
      for (const entry of taken) {
        ids.push(entry.id);
        pageIndexById.set(entry.id, entry.pageIndex);
      }
      if (offset + taken.length < ordered.length) {
        return { ids, next: pageCursorText(idx, offset + taken.length), pageIndexById };
      }
      idx++;
      offset = 0;
      continue;
    }

    if (batchesUsed >= PAGE_MAX_BATCHES) {
      return { ids, next: idx < slots.length ? pageCursorText(idx, offset) : null, pageIndexById };
    }

    const slice = slots.slice(idx, idx + PAGE_SCAN_BATCH);
    const statements: D1PreparedStatement[] = [];
    const mixedSlices: (number[] | null)[] = [];
    for (const slot of slice) {
      if (slot.kind === 'corpus') {
        const cq = corpusPageCropsQuery(f, slot.bookId);
        statements.push(env.ATLAS.prepare(cq.sql).bind(JSON.stringify(slot.unitIds), ...cq.values));
        mixedSlices.push(null);
      } else {
        const lo = slot.pageId * PAGE;
        statements.push(env.ATLAS.prepare(rangeQuery.sql).bind(lo, lo + PAGE, slot.bookId, ...rangeQuery.values));
        if (slot.kind === 'physical' && booksWithMixed.has(slot.bookId)) {
          const mixedMap = await getMixed(slot.bookKey);
          const entries = mixedMap?.get(slot.pageKey) ?? [];
          if (entries.length) {
            const cq = corpusPageCropsQuery(f, slot.bookId);
            const entryIds = entries.map(e => e.id);
            statements.push(env.ATLAS.prepare(cq.sql).bind(JSON.stringify(entryIds), ...cq.values));
            mixedSlices.push(entryIds);
          } else {
            mixedSlices.push(null);
          }
        } else {
          mixedSlices.push(null);
        }
      }
    }
    const results = await env.ATLAS.batch<{ id: number }>(statements);
    batchesUsed++;

    let resPos = 0;
    let foundAnyInBatch = false;
    for (let s = 0; s < slice.length && ids.length < limit; s++) {
      const slot = slice[s];
      const matched = (results[resPos++]?.results ?? []).map(r => r.id);
      const mixedMatched = mixedSlices[s] ? (results[resPos++]?.results ?? []).map(r => r.id) : [];
      if (matched.length || mixedMatched.length) {
        foundAnyInBatch = true;
        const ordered = await orderSlot(slot, matched, mixedMatched);
        const taken = ordered.slice(offset, offset + (limit - ids.length));
        for (const entry of taken) {
          ids.push(entry.id);
          pageIndexById.set(entry.id, entry.pageIndex);
        }
        if (offset + taken.length < ordered.length) {
          return { ids, next: pageCursorText(idx + s, offset + taken.length), pageIndexById };
        }
      }
      offset = 0;
    }
    idx += slice.length;

    // Sparse filter fast-path: if the first batch of pages was completely empty and the book(s) fit
    // inside BOOK_ROWS, switch to a single covering-index read on `crop_book_style` to jump over empty pages.
    if (!foundAnyInBatch && idx < slots.length && totalBookCrops <= BOOK_ROWS) {
      const queries = orderedBooks.map(bookId => bookAllCropsQuery(f, bookId));
      const res = await env.ATLAS.batch<{ id: number }>(queries.map(q => env.ATLAS.prepare(q.sql).bind(...q.values)));
      populatePrematched(res.flatMap(r => r.results));
    }
  }

  // If we know the exact prematched set, check if any later page actually has matches before returning `next`.
  if (prematchedSet !== null) {
    while (idx < slots.length) {
      const slot = slots[idx];
      const hasPhysical = slot.kind !== 'corpus' && (prematchedByPage!.get(slot.pageId)?.length ?? 0) > 0;
      const hasCorpus = slot.kind === 'corpus' && slot.unitIds.some(id => prematchedSet!.has(id));
      let hasMixed = false;
      if (!hasPhysical && slot.kind === 'physical' && booksWithMixed.has(slot.bookId)) {
        const mixedMap = await getMixed(slot.bookKey);
        const entries = mixedMap?.get(slot.pageKey) ?? [];
        hasMixed = entries.some(e => prematchedSet!.has(e.id));
      }
      if (hasPhysical || hasCorpus || hasMixed) return { ids, next: pageCursorText(idx, 0), pageIndexById };
      idx++;
    }
    return { ids, next: null, pageIndexById };
  }
  return { ids, next: idx < slots.length ? pageCursorText(idx, 0) : null, pageIndexById };
}

// The members of a grapheme a round names, by the grapheme table: は's family is は, ハ and its
// hentaigana. A key that names no family is its own text alone, and so is one that names a family's
// member: its round is that member's. The head comes first, then the members by id, the small seal
// characters after every other: the interface's number keys follow the list.
export const graphemeQuery = () => 'SELECT id,text,head FROM graphemes WHERE text=?';
export const membersQuery = () => 'SELECT id,text FROM graphemes WHERE head=? ORDER BY id';
// The family of the grapheme a key's text is filed under: its head, and each character filed under it.
export const familyQuery = () => `SELECT g.id AS own,h.id AS head,h.text,m.id AS member FROM graphemes g JOIN graphemes h ON h.id=coalesce(g.head,g.id)
  LEFT JOIN graphemes m ON m.head=h.id WHERE g.text=?`;
export async function graphemeMembers(env: Env, key: string): Promise<{ ids: number[]; texts: string[] }> {
  const own = compose(graphemeText(key));
  const row = await env.ATLAS.prepare(graphemeQuery()).bind(own).first<{ id: number; text: string; head: number | null }>();
  if (!row) return { ids: [], texts: [own] };
  if (row.head !== null && row.head !== row.id) return { ids: [row.id], texts: [row.text] };
  const members = (await env.ATLAS.prepare(membersQuery()).bind(row.id).all<{ id: number; text: string }>()).results.filter(m => m.id !== row.id);
  const all = [{ id: row.id, text: row.text }, ...members.filter(m => !isSeal(m.text)), ...members.filter(m => isSeal(m.text))];
  return { ids: all.map(m => m.id), texts: all.map(m => m.text) };
}

// A reviewer's own skips that still rest: from a submission not undone, at the crop's current cut, of a
// pending crop that may be dealt. One `skip_actor` range per actor id of the reviewer's account, each
// crop by its key (CROSS JOIN keeps `skips` outside).
export const ownSkipsQuery = () => `SELECT c.id,c.kind,c.char,c.book,c.production,c.category,c.style,c.state,c.quiz FROM skips k
  CROSS JOIN crops c ON c.id=k.crop WHERE k.actor IN (SELECT id FROM actors WHERE user=?) AND k.at>? AND k.cut=c.cut
  AND c.kind<2 AND c.state=0 AND c.quiz=1 AND c.char IS NOT NULL
  AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.id=k.submission AND s.undone=1)`;
// Crops another reviewer skipped, at the crop's current cut, from a submission not undone: a round
// deals them first, since they need a second pair of eyes. `skips` keeps only the days a publication
// leaves in D1 (decision record 0005), so it is read whole, and each crop by its key.
export const othersSkipsQuery = () => `SELECT DISTINCT c.id,c.kind,c.char,c.book,c.production,c.category,c.style,c.state,c.quiz,c.shuffle FROM skips k
  CROSS JOIN crops c ON c.id=k.crop WHERE k.cut=c.cut AND c.kind<2 AND c.char IS NOT NULL
  AND k.actor NOT IN (SELECT id FROM actors WHERE user=?)
  AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.id=k.submission AND s.undone=1)`;
// Skips change only with a round or an undo, each of which moves the catalogue stamps, so an isolate
// keeps the last read for each reviewer under the publication and the stamps' key.
type RawSkipped = Omit<Row, 'style'> & { id: number; kind: number; shuffle: number; style: number | null };
type Skipped = Row & { id: number; kind: number; shuffle: number };
const othersHeld = new Map<string, Skipped[]>();
export async function othersSkips(env: Env, reviewer: string | null, version: string): Promise<Skipped[]> {
  const scope = `${(await currentPointer(env)).pub}|${version}|`, key = `${scope}${reviewer ?? ''}`, hit = othersHeld.get(key);
  if (hit) return hit;
  const rows = (await env.ATLAS.prepare(othersSkipsQuery()).bind(reviewer).all<RawSkipped>()).results
    .map(row => ({ ...row, styleCode: row.style, style: groupOf(row.style) }));
  for (const held of othersHeld.keys()) if (!held.startsWith(scope)) othersHeld.delete(held);
  othersHeld.delete(key);
  othersHeld.set(key, rows);
  while (othersHeld.size > 256) othersHeld.delete(othersHeld.keys().next().value!);
  return rows;
}

// A standing review from the character inspector, not a round's own verdict: a review event (match,
// wrong or unsure) of a submission not undone whose request names its crop (`target`); a round's names none.
export const REVIEWED_IN_INSPECTOR = `EXISTS(SELECT 1 FROM events e JOIN submissions s ON s.id=e.submission AND s.undone=0
  WHERE e.crop=c.id AND e.kind IN (0,1,2) AND json_extract(s.request,'$.target') IS NOT NULL)`;
// The Flagged view: every collected crop flagged or hard to read, from `crop_flagged`, which holds only them.
// With `ids`, only those crops, each by its key: the crops a grapheme claim files under a family.
export function flaggedQuery(f: Filter, ids?: number[]): { sql: string; values: (number | string)[] } {
  const rest = conditions(f, {}, name => `c.${name}`);
  const from = ids ? 'json_each(?) j CROSS JOIN crops c ON c.id=j.value' : 'crops c INDEXED BY crop_flagged';
  return { sql: `SELECT c.id,c.shuffle,c.char,c.book,c.production,c.category,c.state,c.quiz,${REVIEWED_IN_INSPECTOR} AS reported
    FROM ${from} WHERE c.kind=0 AND c.state IN (2,4)${rest.sql}`, values: [...(ids ? [JSON.stringify(ids)] : []), ...rest.values] };
}
// The order the Flagged view shows its few crops in, from the seed: a hash of the shuffle, then id.
const seeded = (shuffle: number, seed: number) => Number((BigInt(shuffle) * BigInt(seed + 1)) % 2147483647n);

type Category = { label: string; grapheme: string; total: number } & Record<StateName, number>;
type Book = { id: string; title: string | null; total: number } & Record<StateName, number>;
const empty = () => ({ total: 0, pending: 0, seen: 0, checked: 0, flagged: 0, hard: 0, skipped: 0 });

export const booksQuery = bookMetaQuery;
export const bookQuery = () => 'SELECT id FROM books WHERE key=?';
/** Resolve a `document` filter into matching book IDs using indexed `books.key` lookups only:
 *  exact key, `prefix:*` key-range glob, or comma-separated list (bounded at 32 tokens / 64 books). */
export async function resolveBookIds(env: Env, documentKey: string): Promise<Set<number>> {
  const MAX_BOOKS = 64;
  const tokens = [...new Set(documentKey.split(',').map(s => s.trim()).filter(Boolean))].slice(0, 32);
  const found = new Set<number>();
  for (const token of tokens) {
    if (found.size >= MAX_BOOKS) break;
    if (token.endsWith(':*') && token.length > 2) {
      const prefix = token.slice(0, -1); // includes trailing ':'
      const upper = prefix.slice(0, -1) + ';'; // ASCII ';' immediately follows ':'
      const rows = (await env.ATLAS.prepare('SELECT id FROM books WHERE key>=? AND key<? ORDER BY id LIMIT ?')
        .bind(prefix, upper, MAX_BOOKS - found.size).all<{ id: number }>()).results;
      for (const row of rows) found.add(row.id);
    } else {
      const row = await env.ATLAS.prepare(bookQuery()).bind(token).first<{ id: number }>();
      if (row) found.add(row.id);
    }
  }
  return found.size ? found : new Set([-2]);
}

export async function catalogue(env: Env, ctx: ExecutionContext, url: URL, reviewer: string | null, timing = new Timing()): Promise<Json> {
  const q = url.searchParams;
  const purpose = q.get('purpose') || 'browse', review = purpose === 'review';
  const production = q.get('production') || (review ? REVIEW_SCOPE : 'all');
  if (!validScope(production)) throw new Problem(400, 'Invalid production scope.');
  const seed = integer(q, 'seed', 0, 2147483647);
  const limit = integer(q, 'limit', 60, 96), cursor = q.get('cursor') || null;
  const since = Date.now() - SKIP_REST_MS;
  // An empty `character` names none. A round names its grapheme, and deals every character of it.
  const character = q.get('character') || null;
  const grapheme = graphemeKey(q.get('grapheme'));
  const scoped = review && grapheme !== null;
  const members = scoped ? await graphemeMembers(env, grapheme) : null;
  const stateParam = q.get('state') || 'all';
  const doubting = review && stateParam === 'pending' && q.get('suspects') === 'only';
  // The Flagged view shows every crop waiting for a person, withheld or not.
  const flaggedView = ['flagged', 'attention'].includes(stateParam);
  // A round deals only crops it may show, whatever `withheld` asks.
  const withheld = !review && (flaggedView || q.get('withheld') === 'show');
  const rawGroup = q.get('group') && q.get('group') !== 'all' ? q.get('group')! : null;
  const { groups: groupList, exclude: excludeGroup } = parseGroupParam(rawGroup);
  const groupParam = groupList && groupList.length === 1 ? groupList[0] : null;
  const fineStyles = fineStylesParam(q);
  const styles = fineStyleGroups(fineStyles);
  const documentKey = text(q.get('document'), 1024, 'document');
  const searched = q.get('q') ? literal(q.get('q')!) : null;
  // An IDS pattern (`ids=⿰衤X`) narrows a browse listing to the characters built so.
  const asked = text(q.get('ids'), 512, 'ids'), pattern = asked ? idsPattern(asked) : null;
  if (asked && !pattern) throw new Problem(422, 'Invalid IDS pattern.');
  if (pattern && (review || grapheme || !['all', 'open', 'flagged', 'attention'].includes(stateParam))) throw new Problem(422, 'An IDS pattern narrows a browse listing alone.');

  const stamps = await catalogueStamps(env), version = catalogueKey(stamps);
  timing.step('stamps');
  // A browse listing is the same for anyone who asks with the same filters, seed and cursor in the same
  // minute of a publication (`keptFor`), so the edge keeps it: the shuffles a page deals are few
  // (`shuffleSeed`), and a listing read again skips its crops' bundles and records. A round is its
  // reviewer's, and the Flagged and skipped views follow each review as it is saved, so those are not kept.
  const span = review || flaggedView || stateParam === 'skipped' ? null : keptFor(env, stamps, (await currentPointer(env)).pub);
  // A pattern's characters are listed in an order, never dealt, so its listing is kept whatever the seed.
  const listingKey = span === null ? null : new Request(`${url.origin}/atlas/listing/v2?${new URLSearchParams([...q].filter(([name]) => !pattern || name !== 'seed').sort(([a], [b]) => a < b ? -1 : a > b ? 1 : 0))}&v=${
    encodeURIComponent(span)}`);
  const kept = listingKey ? await caches.default.match(listingKey) : undefined;
  if (kept) { timing.step('listing-hit'); return await kept.json(); }
  // The productions are read beside the counts; a count naming one the isolate does not hold reads them again.
  const [{ pub, through_gen, cells, published, chars, meta }, held, known] = await Promise.all([collectedCounts(env, version, timing), codeNames(env),
    timing.beside('productions', productionKeys(env))]);
  const publication = { pub, through_gen };
  const missingProductions = [...meta.productions].some(p => !known.has(p));
  const keys = missingProductions
    ? await timing.beside('productions-again', productionKeys(env, meta.productions)) : known;
  // A publication may add a code the isolate does not hold yet: the table is read again, once.
  const missingCodes = [...meta.states].some(s => !held.has(`state:${s}`)) || [...meta.categories].some(cat => !held.has(`category:${cat}`));
  const names = missingCodes ? await timing.beside('codes-again', codeNames(env, true)) : held;
  timing.step('counts');
  const code = (field: string, key: string) => {
    for (const [k, v] of names) if (v === key && k.startsWith(field + ':')) return Number(k.slice(field.length + 1));
    return null;
  };
  const stateOf = new Map([...names].filter(([k]) => k.startsWith('state:')).map(([k, v]) => [Number(k.slice(6)), v as StateName]));
  const categoryCodes = [...names].filter(([k]) => k.startsWith('category:')).map(([k]) => Number(k.slice(9))).sort((a, b) => a - b);
  const productions = scopeIds(production, keys);

  // The characters a listing names: a round's grapheme members, a browse page's family (every character
  // filed under the grapheme), a character, a search. A member's key, the key a head had before a table filed
  // it under another among them, lists the family it is a member of; a small seal character's lists that
  // character alone. A family is as the tables stand, whatever graphemes the publication counted its
  // characters under (`familyQuery`). A name the site holds no crop of names none.
  let byText: Map<string, number> | null = null;
  let named: Set<number> | null = null, written: Set<number> | null = null;
  const narrow = (ids: Iterable<number>) => { const next = new Set(ids); named = named === null ? next : new Set([...named].filter(id => next.has(id))); };
  if (members) narrow(members.ids);
  let head = grapheme, family: Set<number> | null = null, member: number | undefined;
  if (grapheme && !scoped) {
    const own = compose(graphemeText(grapheme));
    const rows = (await env.ATLAS.prepare(familyQuery()).bind(own).all<{ own: number; head: number; text: string; member: number | null }>()).results;
    if (rows.length && rows[0].own !== rows[0].head && isSeal(own)) member = rows[0].own;
    else if (rows.length) head = codePoints(rows[0].text);
    family = new Set((member !== undefined ? [member] : rows.flatMap(row => [row.head, row.member ?? row.head])).filter(id => chars.has(id)));
    narrow(family);
  }
  for (const value of [character, searched]) if (value) {
    byText ??= new Map([...chars].map(([id, info]) => [info.text, id]));
    const id = byText.get(value) ?? (await env.ATLAS.prepare(graphemeQuery()).bind(value).first<{ id: number }>())?.id;
    const ids = id === undefined ? [] : [id];
    narrow(ids);
    written = written === null ? new Set(ids) : new Set(ids.filter(i => written!.has(i)));
  }
  const built = pattern ? await builtAs(env, ctx, url.origin, pattern, chars, version) : null;
  if (built) narrow(built.keys());
  // The crops grapheme claims file, read once a request (`countFacets` reads them too).
  let filing: Promise<FiledAt[]> | null = null;
  const claimsRead = () => filing ??= filedClaimsKept(env, claimsKey(stamps));
  // Browsing a family, a crop a grapheme claim files under it is listed with it, and a crop of its
  // characters a claim files under another family is not, as the family's gallery lists them; a small seal
  // character alone lists its crops, whatever claims file them under. A character or a search narrows
  // either as it narrows the rest. A crop with no character is counted under none, and is listed by none.
  const claims = family && member === undefined ? await claimsRead() : [];
  const away = new Set(claims.filter(r => r.kind === 0 && r.char !== null && family!.has(r.char) && r.head !== head).map(r => r.id));
  const here = claims.filter(r => r.kind === 0 && r.head === head && r.char !== null && !family!.has(r.char) && (written === null || written.has(r.char))
    && r.state !== null && r.quiz !== null).map(r => ({ ...r, char: r.char!, state: r.state!, quiz: r.quiz!, styleCode: r.style, style: groupOf(r.style) }));
  // -2 matches nothing: a book, script or state the site does not know.
  const books = documentKey ? await resolveBookIds(env, documentKey) : null;
  const book = books && books.size === 1 ? [...books][0] : null;
  const resolvedCategories = groupList
    ? groupList.map(g => g === 'other' ? -1 : (code('category', g) ?? -2))
    : null;
  const category = resolvedCategories && resolvedCategories.length === 1 ? resolvedCategories[0] : null;
  const categoriesFilter = resolvedCategories && resolvedCategories.length > 1 ? resolvedCategories : null;
  const excludeCategory = excludeGroup ? code('category', excludeGroup) : null;
  const styleMap = styleLookup(names);
  const exactStyleCodes = fineStyles && needsExactStyleCodes(fineStyles) ? styleMap.codesOf(fineStyles) : null;
  // Map book integer id -> its ordered fine styles (from `books.json.gz`'s catalog + `books` table, both cached).
  const bookFineStyles = !review || (fineStyles !== null && books === null)
    ? await loadBookFineStyles(env, publication, publicationKey(stamps))
    : new Map<number, FineStyle[]>();
  const fineStyleOfCell = (bookId: number, sg: StyleGroup): FineStyle => fineStyleForBook(bookFineStyles, bookId, sg);
  // For rare formal fine styles (`clerical`, `gothic`, `seal`) with no book/char filter, drive `crop_book_style`
  // on only the matching books for the formal slice (even when combined with `unassessed` or `cursive`) instead
  // of scanning 1.7M+ `formal` rows in `crop_listing_style`.
  let rareFormalBooks: Set<number> | null = null;
  if (!review && !flaggedView && named === null && books === null && fineStyles !== null && exactStyleCodes && bookFineStyles.size) {
    const formalPicked = FINE_STYLE_ALIASES.formal.filter(s => fineStyles.has(s));
    if (formalPicked.length > 0 && formalPicked.length < FINE_STYLE_ALIASES.formal.length) {
      const formalSet = new Set<FineStyle>(formalPicked);
      const matching: number[] = [];
      for (const [id, list] of bookFineStyles) {
        if (list.some(s => formalSet.has(s))) matching.push(id);
      }
      if (matching.length > 0 && matching.length <= RARE_STYLE_BOOK_LIMIT) rareFormalBooks = new Set(matching);
    }
  }
  const wantedState = stateParam === 'attention' || stateParam === 'all' || stateParam === 'skipped' || stateParam === 'open' ? null : code('state', stateParam) ?? -2;
  // `open` lists the crops no one has reviewed yet: pending or seen, never checked, flagged or hard to read.
  const openStates = stateParam === 'open' ? new Set(['pending', 'seen'].map(name => code('state', name)).filter((c): c is number => c !== undefined && c !== null)) : null;

  // A reviewer's own recent skips are theirs: those crops count as `skipped`, and a round leaves them out.
  const own = review && reviewer
    ? (await env.ATLAS.prepare(ownSkipsQuery()).bind(reviewer, since).all<Omit<Row, 'style'> & { id: number; kind: number; style: number | null }>()).results
      .map(row => ({ ...row, styleCode: row.style, style: groupOf(row.style) }))
    : [];
  const glyphs = review ? await corpusCounts(env, version) : null;
  // Counts by character and state, and for browsing by book as well. A round counts only the crops it
  // may deal (named, not withheld) and, naming a grapheme, only its members'; narrowed to a book, only that book's.
  const counted: Filter = { chars: members ? new Set(members.ids) : null, book: review ? book : null, books: review ? books : null, category: null,
    excludeCategory: review ? excludeCategory : null, styles: review ? styles : null, styleCodes: review ? exactStyleCodes : null, state: null, withheld, productions, named: review };
  const facetsKey = review ? null : new Request(`${url.origin}/atlas/facets?s=2&pub=${encodeURIComponent(pub)}&production=${encodeURIComponent(production)}&withheld=${
    withheld ? 'show' : 'hide'}&v=${encodeURIComponent(version)}`);
  const hit = facetsKey ? await caches.default.match(facetsKey) : undefined;
  const facets: { counts: Record<StateName, number>; categories: Category[]; documents: Book[] } = hit ? await hit.json()
    : await countFacets(env, { cells, published, chars, glyphs: review && books === null ? glyphs : null, own, counted, stateOf, review, claims: review ? [] : await claimsRead(),
      books: review ? null : (await bookCounts(env, publication)).books,
      corpusBooks: review ? null : await corpusBookStateCounts(env, version, publication),
      excludeGroup: review ? excludeGroup : null,
      pubKey: publicationKey(stamps),
      fineStyles: review ? fineStyles : null,
      fineMatch: review && fineStyles && exactStyleCodes ? (c: Facet) => !c.style || fineStyles.has(fineStyleOfCell(c.book, c.style)) : undefined });
  // When a review round is narrowed to a work that holds corpus glyphs, count its pending corpus characters too.
  if (review && books !== null && books.size <= CODE_WORKS) {
    const counts = (await bookCounts(env, publication)).books;
    const corpusOnlyBooks = [...books].filter(id => (counts.get(id)?.[1] ?? 0) > 0);
    const totalSize = corpusOnlyBooks.reduce((sum, id) => sum + (counts.get(id)?.[0] ?? 0) + (counts.get(id)?.[1] ?? 0), 0);
    if (corpusOnlyBooks.length && totalSize <= BOOK_ROWS) {
      const pendingCode = code('state', 'pending') ?? 0;
      const corpusWorkFilter: Filter = { chars: members ? new Set(members.ids) : null, book, books, category: null, excludeCategory, styles, state: pendingCode, withheld: false, productions, named: true };
      const reads = corpusOnlyBooks.map(id => workCharsQuery(corpusWorkFilter, id));
      const rows = (await env.ATLAS.batch<{ char: number; n: number }>(reads.map(r => env.ATLAS.prepare(r.sql).bind(...r.values)))).flatMap(r => r.results);
      const known = new Map([...(glyphs?.chars ?? []), ...chars]);
      const byKey = new Map(facets.categories.map(c => [`${c.label} ${c.grapheme}`, c]));
      const collectedByChar = new Map<number, number>();
      for (const c of cells) if (c.char !== -1 && matches({ ...corpusWorkFilter, state: pendingCode }, c)) collectedByChar.set(c.char, (collectedByChar.get(c.char) ?? 0) + c.n);
      for (const row of rows) {
        const info = known.get(row.char);
        if (!info) continue;
        const extra = Math.max(0, row.n - (collectedByChar.get(row.char) ?? 0));
        if (!extra) continue;
        const k = `${info.text} ${info.grapheme}`;
        const existing = byKey.get(k);
        if (existing) { existing.pending += extra; existing.total += extra; }
        else {
          const entry: Category = { label: info.text, grapheme: info.grapheme, ...empty(), pending: extra, total: extra };
          byKey.set(k, entry);
          facets.categories.push(entry);
        }
        facets.counts.pending += extra;
      }
      facets.categories.sort((a, b) => b.total - a.total || a.label.localeCompare(b.label));
    }
  }
  timing.step(hit ? 'facets-hit' : 'facets');
  if (facetsKey && !hit) ctx.waitUntil(caches.default.put(facetsKey, Response.json(facets, { headers: { 'cache-control': `public, max-age=${FACETS_TTL}` } })));

  // The listing.
  const filter: Filter = { chars: named, book, books, category, categories: categoriesFilter, excludeCategory, styles, styleCodes: exactStyleCodes, state: wantedState, states: openStates, withheld, productions, named: review };
  const rangeFilter: Filter = rareFormalBooks ? { ...filter, rareFormalBooks } : filter;
  const matchesFineCell = (f: Filter, c: Facet) => matches(f, c) && (!fineStyles || !exactStyleCodes || !c.style
    || fineStyles.has(fineStyleOfCell(c.book, c.style))
    || Boolean(bookFineStyles.get(c.book)?.some(s => fineStyles.has(s) && fineStyleGroups(new Set([s]))?.has(c.style!))));
  const listedCount = (f: Filter) => { let n = 0; for (const c of cells) if (matchesFineCell(f, c)) n += c.n; return n; };
  // A page reads past the crops it leaves out, so a round's are those of its own characters.
  const inRound = members && new Set(members.ids);
  const exclude = new Set<number>(own.filter(row => !inRound || (row.char !== null && inRound.has(row.char))).map(row => row.id));
  // `pageExclude` keeps only the reviewer's own skips and claims moved away (never `head`, which page order deals in place).
  const pageExclude = new Set<number>(exclude);
  for (const id of away) pageExclude.add(id);
  const wantsRows = limit > 0;
  // The review priorities a crop may hold (`review_priority` gives 0 to 2), and any other a count names.
  const priorities = meta.priorities;
  let stages: Stage[], total: number | null, reportedCount = 0;
  let bookCorpusStyles: { styles: Record<FineStyle, number>; reviewed: Record<FineStyle, number>; flagged: Record<FineStyle, number> } | null | undefined = undefined;
  if (flaggedView) {
    // `attention` is every crop waiting for a person, flagged or hard to read; `flagged` the flagged ones.
    // The Flagged view hides crops already looked at in the inspector on `reported=hide`, and counts them.
    const flaggedRows = async (f: Filter, ids?: number[]) => { const { sql, values } = flaggedQuery(f, ids);
      return (await env.ATLAS.prepare(sql).bind(...values).all<Row & { id: number; shuffle: number; reported: number }>()).results; };
    const waiting = here.filter(r => r.state === 2 || r.state === 4).map(r => r.id);
    const rows = [...(await flaggedRows(filter)).filter(row => !away.has(row.id)), ...(waiting.length ? await flaggedRows({ ...filter, chars: null }, waiting) : [])];
    reportedCount = rows.filter(row => row.reported).length;
    const shown = q.get('reported') === 'hide' ? rows.filter(row => !row.reported) : rows;
    // A crop already looked at in the inspector queues behind the ones nobody has reviewed yet.
    shown.sort((a, b) => a.reported - b.reported || seeded(a.shuffle, seed) - seeded(b.shuffle, seed) || a.id - b.id);
    stages = [{ ids: shown.map(row => row.id) }];
    total = shown.length;
  } else if (stateParam === 'skipped') {
    const mine = own.filter(row => row.kind === 0 && matches(filter, row)).map(row => row.id).sort((a, b) => a - b);
    stages = [{ ids: mine }];
    total = mine.length;
  } else {
    // A grapheme's round of pending crops deals its corpus glyphs after its collected crops. Corpus
    // glyphs belong to no book of the collection, so a round narrowed to one deals none. A corpus glyph
    // has no category of its own, so a round narrowed to a script deals those of the members it holds: a
    // kanji round of 春 (or one excluding seal) leaves out its small seal character.
    const inScript = scoped && (category !== null || categoriesFilter !== null || excludeGroup !== null)
      ? new Set(members!.ids.filter((_, i) => excludeGroup !== null ? categoryOf(members!.texts[i]) !== excludeGroup : groupList!.includes(categoryOf(members!.texts[i]))))
      : null;
    const corpus = scoped && !character && books === null && (wantedState === null || wantedState === 0) && !searched && inScript?.size !== 0;
    const corpusFilter: Filter = { ...filter, state: 0, category: null, categories: null, excludeCategory: null, ...(inScript ? { chars: inScript } : {}) };
    // A round deals what another reviewer skipped first, then the collected crops, then the corpus
    // glyphs, each crop once. Four seeds in five deal the collected crops by priority, each priority in
    // turn from the seed's point, and a grapheme's pending crops the classifier doubts before the rest of
    // either list; the fifth deals them all together. `suspects=only` deals the doubted alone, uncounted.
    // On every seed a grapheme's collected crops marked agreed (`agreed`: their nearest crops carry
    // their character and their form) come after its other crops and its corpus glyphs, a doubted one
    // among them with the doubted. A mark holds for the character it was given on, and a repaired box drops it.
    const only = scoped && doubting;
    const head = review && wantsRows && !only ? (await othersSkips(env, reviewer, version))
      .filter(row => !exclude.has(row.id) && (row.kind === 0 ? matches(filter, row) : corpus && matches(corpusFilter, row)))
      .sort((a, b) => (a.shuffle - start(seed) + SHUFFLE_RANGE) % SHUFFLE_RANGE - (b.shuffle - start(seed) + SHUFFLE_RANGE) % SHUFFLE_RANGE || a.id - b.id) : [];
    for (const row of head) exclude.add(row.id);
    const claimed = here.filter(row => !exclude.has(row.id) && matches({ ...filter, chars: null }, row))
      .sort((a, b) => (a.shuffle - start(seed) + SHUFFLE_RANGE) % SHUFFLE_RANGE - (b.shuffle - start(seed) + SHUFFLE_RANGE) % SHUFFLE_RANGE || a.id - b.id);
    const left = claims.filter(row => away.has(row.id) && row.state !== null && row.quiz !== null
      && matches(filter, { ...row, state: row.state, quiz: row.quiz, styleCode: row.style, style: groupOf(row.style) })).length;
    for (const id of [...away, ...claimed.map(row => row.id)]) exclude.add(id);
    const splitReview = review && seed % 5 !== 0;
    const tiered = splitReview && !styles;
    const texts = scoped && wantedState === 0 ? new Map(members!.ids.map((id, i) => [id, members!.texts[i]])) : null;
    const split = texts && (splitReview || only) ? texts : null;
    const doubted = split && { marked: true, agreed: null, texts: split }, trusted = split && { marked: false, agreed: null, texts: split };
    // The collected crops not doubted, in two parts: those not agreed, and those agreed.
    const open = texts && { marked: split ? false : null, agreed: false, texts }, settled = texts && { marked: split ? false : null, agreed: true, texts };
    // A book's or edition's corpus glyphs are browsed with its collected crops, where the publication counts any.
    let inBook: [number, number] | null = null;
    if (!review && books !== null) {
      const counts = (await bookCounts(env)).books;
      let col = 0, cor = 0, any = false;
      for (const id of books) {
        const pair = counts.get(id);
        if (pair) { col += pair[0]; cor += pair[1]; any = true; }
      }
      if (any) inBook = [col, cor];
    }
    const bookGlyphs = inBook !== null && inBook[1] > 0;
    const marked = doubted ? [{ list: ranges(rangeFilter, 0, categoryCodes, priorities, false, false, doubted) }] : [];
    const markedCorpus = doubted && corpus ? [{ list: ranges(corpusFilter, 1, categoryCodes, priorities, false, false, doubted) }] : [];
    stages = only ? [...marked, ...markedCorpus] : [{ ids: head.map(row => row.id) }, ...marked,
      ...(tiered ? priorities.map(p => ({ list: ranges(rangeFilter, 0, categoryCodes, [p], true, false, open) }))
        // A pattern's crops are never dealt so: a range of every character it finds would be thousands.
        : [{ list: pattern ? [] : ranges(rangeFilter, 0, categoryCodes, priorities, false, bookGlyphs, open) }]),
      ...markedCorpus, ...(corpus ? [{ list: ranges(corpusFilter, 1, categoryCodes, priorities, false, false, trusted) }] : []),
      ...(settled ? [{ list: ranges(rangeFilter, 0, categoryCodes, priorities, false, false, settled) }] : []),
      // Last, so a claim saved between two pages leaves every earlier stage where its cursor names it.
      ...(claimed.length ? [{ ids: claimed.map(row => row.id) }] : [])];
    const skippedOrHead = (kind: number, f: Filter) => own.filter(row => row.kind === kind && matches(f, row)).length + head.filter(row => row.kind === kind).length;
    let glyphTotal = 0;
    if (corpus) for (const c of glyphs!.cells) if (matches(corpusFilter, { ...c, book: -1, category: null })) glyphTotal += c.n;
    if (bookGlyphs) {
      if (inBook![0] + inBook![1] <= BOOK_ROWS) {
        // Counted over every state, as the style pills show them; listing the open crops alone takes the reviewed out of the total.
        const counting = bookGlyphsStylesQuery({ ...filter, style: null, styles: null, styleCodes: null, states: null });
        const styleHash = await digest(`${counting.sql}\0${JSON.stringify(counting.values)}`);
        const styleKey = new Request(`${url.origin}/_book_styles/v2/${styleHash}?v=${encodeURIComponent(deltasVersion(version))}`);
        const cachedStyles = await caches.default.match(styleKey).then(r => r ? r.json() as Promise<{ styles: Record<FineStyle, number>; reviewed: Record<FineStyle, number>; flagged: Record<FineStyle, number> }> : null).catch(() => null);
        let grouped: { styles: Record<FineStyle, number>; reviewed: Record<FineStyle, number>; flagged: Record<FineStyle, number> };
        if (cachedStyles && cachedStyles.styles && cachedStyles.reviewed && cachedStyles.flagged) {
          grouped = cachedStyles;
        } else {
          const rows = (await env.ATLAS.prepare(counting.sql).bind(...counting.values).all<{ style: number | null; state: number | null; n: number }>()).results;
          grouped = { styles: emptyFineStyles(), reviewed: emptyFineStyles(), flagged: emptyFineStyles() };
          for (const row of rows) {
            const name = styleMap.nameOf(row.style);
            grouped.styles[name] += row.n;
            const st = row.state !== null ? (stateOf.get(row.state) ?? '') : '';
            if (REVIEWED_STATES.has(st)) grouped.reviewed[name] += row.n;
            if (FLAGGED_STATES.has(st)) grouped.flagged[name] += row.n;
          }
          ctx.waitUntil(caches.default.put(styleKey, Response.json(grouped, { headers: { 'cache-control': `public, max-age=${FACETS_TTL}` } })).catch(() => {}));
        }
        bookCorpusStyles = grouped;
        glyphTotal += (fineStyles ? [...fineStyles] : [...FINE_STYLE_NAMES]).reduce<number>((sum, name) => sum + grouped.styles[name] - (openStates ? grouped.reviewed[name] : 0), 0);
      } else {
        bookCorpusStyles = null;
        glyphTotal += await glyphsOf(env, filter, inBook!, version);
      }
    }
    total = only ? null : head.length + claimed.length + listedCount(filter) - left - skippedOrHead(0, filter) + (corpus ? glyphTotal - skippedOrHead(1, corpusFilter) : bookGlyphs ? glyphTotal : 0);
  }
  // An order of characters lists a browse page's crops by character, or a few works' crops. A work of
  // collected crops alone is counted by the publication; one with corpus glyphs, which it counts by work
  // alone, from the works' own index ranges, as long as they hold `BOOK_ROWS` crops at most. A family's
  // listing, and larger works, stay dealt from the seed. A state narrows no index range, so a listing by
  // state stays dealt from the seed too.
  // The characters a pattern finds are listed one after another, in code-point order unless another is asked for,
  // or in a work's page order; dealt from the seed, a page would read a range of every one of them.
  const asOrder = orderOf(q.get('order')), ordered = pattern && (asOrder === null || (asOrder === 'page' && books === null)) ? 'code' : asOrder;
  const characterOrder = ordered === 'page' ? (pattern ? 'code' : null) : ordered;
  let inWorks: 'published' | 'counted' | 'named' | null = books === null ? 'published' : null;
  if (characterOrder && books !== null && !review && books.size <= (pattern ? PATTERN_WORKS : CODE_WORKS)) {
    const counted = (await bookCounts(env)).books, sizes = [...books].map(id => counted.get(id));
    if (sizes.every(n => n !== undefined && n[1] === 0)) inWorks = 'published';
    else if (sizes.every(n => n !== undefined) && sizes.reduce((sum, n) => sum + n![0] + n![1], 0) <= (pattern ? PATTERN_ROWS : BOOK_ROWS)) inWorks = 'counted';
    else if (built && sizes.every(n => n !== undefined)) {
      let reads = built.size * 2 * books.size;
      for (const c of cells) if (built.has(c.char)) reads += c.n;
      for (const c of (await corpusCounts(env, version)).cells) if (built.has(c.char)) reads += c.n;
      if (reads <= PATTERN_READS) inWorks = 'named';
    }
  }
  const coded = characterOrder && !review && !flaggedView && wantedState === null && stateParam !== 'skipped' && inWorks !== null && family === null
    ? await (pattern && books === null ? (_: Env, __: string, work: () => Coded[] | Promise<Coded[]>) => work() : codeOrderKept)(env, JSON.stringify([pub, characterOrder, books && [...books].sort((a, b) => a - b), filter.chars && [...filter.chars], filter.category, filter.categories, filter.excludeCategory, filter.style, filter.styles && [...filter.styles], filter.styleCodes,
      filter.state, filter.states && [...filter.states], filter.withheld, filter.productions && [...filter.productions]]), async () => {
        if (inWorks === 'published') return codeOrder(exactStyleCodes && fineStyles ? [...cells].filter(c => matchesFineCell(filter, c)) : cells, chars, filter, characterOrder, published);
        const reads = [...books!].map(book => inWorks === 'named' ? namedCharsQuery(filter, book) : workCharsQuery(filter, book, pattern ? PATTERN_ROWS : BOOK_ROWS));
        const rows = (await env.ATLAS.batch<{ char: number; n: number }>(reads.map(read => env.ATLAS.prepare(read.sql).bind(...read.values)))).flatMap(result => result.results);
        const known = new Map([...(await corpusCounts(env, version)).chars, ...chars]);
        return codeOrder(rows as unknown as (Row & { n: number })[], known, filter, characterOrder, rows.length, true);
      }) : null;
  if (pattern && !flaggedView && !coded) throw new Problem(422, 'These works hold too many crops to search by an IDS pattern.', { code: 'ids-broad' });
  if (coded) total = coded.reduce((sum, entry) => sum + entry.n, 0);
  // Page order reads every crop a pattern finds in a work at once, `BOOK_ROWS` at most; past that its characters are listed.
  const pageOrdered = ordered === 'page' && books !== null && books.size <= CODE_WORKS && !flaggedView && stateParam !== 'skipped' && (!pattern || total! <= BOOK_ROWS);
  const pageFilter = pattern && coded ? { ...filter, chars: new Set(coded.map(entry => entry.char)) } : filter;
  // A ranked listing continues only under the publication its cursor ranked by; under another it says the
  // order moved, and the reader starts it again.
  // Ranked by counts read from the works themselves, an order moves with a review that relabels one of their
  // crops, so its cursor holds those ranks as well as the publication.
  const ranks = coded && (inWorks === 'counted' || inWorks === 'named') && (ordered === 'most' || ordered === 'fewest') ? '|' + coded.map(entry => entry.at.join('.')).join(',') : '';
  const isPageCursor = cursor !== null && /^p\.\d{1,6}\.\d{1,6}$/.test(cursor);
  const place = coded && !isPageCursor ? codeCursorOf(cursor) : null, lead = coded ? codeLead(characterOrder!, pub + ranks) : 'u';
  const pagePlace = pageOrdered ? pageCursorOf(cursor) : null;
  // A cursor of an order the listing is no longer in (a work that gained corpus glyphs, or switching to/from page order) moved it too.
  const moved = pagePlace !== null ? !pagePlace.isPage
    : coded && isPageCursor ? true
    : place !== null ? place.from !== null && place.lead !== lead
    : isPageCursor || (ordered !== null && cursor !== null && /^(u|s|r[0-9a-f]{8})\./.test(cursor));
  const dealt: { ids: number[]; next: string | null; from?: number; to?: number; pageIndexById?: Map<number, number> } = !wantsRows || moved ? { ids: [], next: null }
    : pageOrdered ? await pageOrderPage(env, ctx, books!, pageFilter, pagePlace!, limit, pageExclude, publicationKey(stamps), (await bookCounts(env, publication)).books)
    : coded ? await codePage(env, coded, filter, categoryCodes, priorities, place!, limit, exclude, lead)
    : await page(env, stages, start(seed), cursor, limit, exclude);
  timing.step('page');
  const ids = dealt.ids;
  let items = wantsRows ? await listed(env, ctx, ids, new Set(own.map(row => row.id)), timing, dealt.pageIndexById) : [];
  // A page that came back short of a crop it dealt (a bundle not yet stored) is answered but not kept.
  const whole = items.length === ids.length;
  timing.step('items');
  // A corpus glyph whose image this site may not serve is not dealt; the cursor passes it all the same.
  items = items.filter(item => item.origin !== 'corpus' || item.proxyable);
  // How many withheld crops browsing left out, of a character, a book or a family where one is named;
  // with a script or a state chosen the count is not known.
  let withheldCount: number | null = null;
  if (!review && !withheld && !rawGroup && (stateParam === 'all' || stateParam === 'open')) {
    const withheldFilter: Filter = { chars: named, book, books, category: null, styles, state: null, states: openStates, withheld: true, productions, named: false };
    let hidden = 0;
    for (const c of cells) if (c.quiz !== 1 && matches(withheldFilter, c)) hidden += c.n;
    withheldCount = hidden;
  }
  // Counts by fine script style for the current browse filter (excluding style itself), when the publication carries them.
  let styleCounts: Record<FineStyle, number> | null = null;
  let styleReviewedCounts: Record<FineStyle, number> | null = null;
  let styleFlaggedCounts: Record<FineStyle, number> | null = null;
  if (!review && meta.hasStyles && bookCorpusStyles !== null) {
    const byStyle = emptyFineStyles(), byStyleReviewed = emptyFineStyles(), byStyleFlagged = emptyFineStyles();
    const unstyled: Filter = { ...filter, style: null, styles: null, styleCodes: null, state: flaggedView ? null : wantedState, states: null };
    for (const c of cells) {
      if (flaggedView && c.state !== 2 && c.state !== 4) continue;
      if (c.style && matches(unstyled, c)) {
        const fine = fineStyleOfCell(c.book, c.style);
        byStyle[fine] += c.n;
        const st = stateOf.get(c.state) ?? '';
        if (REVIEWED_STATES.has(st)) byStyleReviewed[fine] += c.n;
        if (FLAGGED_STATES.has(st)) byStyleFlagged[fine] += c.n;
      }
    }
    if (bookCorpusStyles) for (const name of FINE_STYLE_NAMES) {
      byStyle[name] += bookCorpusStyles.styles[name];
      byStyleReviewed[name] += bookCorpusStyles.reviewed[name];
      byStyleFlagged[name] += bookCorpusStyles.flagged[name];
    }
    styleCounts = Object.fromEntries(FINE_STYLE_NAMES.map(name => [name, Math.max(0, byStyle[name])])) as Record<FineStyle, number>;
    styleReviewedCounts = Object.fromEntries(FINE_STYLE_NAMES.map(name => [name, Math.max(0, byStyleReviewed[name])])) as Record<FineStyle, number>;
    styleFlaggedCounts = Object.fromEntries(FINE_STYLE_NAMES.map(name => [name, Math.max(0, byStyleFlagged[name])])) as Record<FineStyle, number>;
  }
  // Listing the open crops alone, the reviewed ones it leaves out, counted over the whole listing.
  let reviewedCount: number | null = null;
  if (openStates) {
    const all: Filter = { ...filter, states: null };
    reviewedCount = 0;
    for (const c of cells) if (REVIEWED_STATES.has(stateOf.get(c.state) ?? '') && matchesFineCell(all, c)) reviewedCount += c.n;
    if (bookCorpusStyles) for (const name of fineStyles ? [...fineStyles] : FINE_STYLE_NAMES) reviewedCount += bookCorpusStyles.reviewed[name];
  }
  // `facets` names the counts a page wants beside those by state: `categories` (by character), `documents`
  // (by work), or both when it is absent. `counts` names neither. A page that shows its rows first reads them
  // after (`limit=0`), the short list of works apart from the long one of characters.
  const facetsAsked = q.get('facets'), parts = facetsAsked === null ? null : new Set(facetsAsked.split(','));
  const withCategories = !parts || parts.has('categories'), withDocuments = !parts || parts.has('documents');
  // Dealing suspects alone, a round's characters are those with any, each counting the crops the classifier doubts.
  let categories = facets.categories;
  if (doubting && withCategories) {
    const by = new Map<string, number>();
    for (const row of await doubtedCounts(env, ctx, url.origin)) {
      const found = chars.get(row.char) ?? glyphs!.chars.get(row.char);
      if (found && (!excludeGroup || categoryOf(found.text) !== excludeGroup)
        && (productions === null || productions.has(row.production))
        && (!styles || styles.has(STYLE_INDEX_GROUP[row.sg])))
        by.set(`${found.text} ${found.grapheme}`, (by.get(`${found.text} ${found.grapheme}`) ?? 0) + row.n);
    }
    categories = facets.categories.flatMap(c => { const n = Math.min(by.get(`${c.label} ${c.grapheme}`) ?? 0, c.pending); return n ? [{ ...c, pending: n }] : [] });
  }
  const roundMembers = members ? (excludeGroup ? members.texts.filter(t => categoryOf(t) !== excludeGroup) : members.texts) : null;
  // Every character the pattern finds with its crops under the other filters, on a listing's first page; the
  // Flagged view, which adds the corpus's flagged glyphs itself, is told the characters alone.
  const matched = built && coded && cursor === null ? await matchedCounts(env, built, coded, books === null ? { ...filter, chars: named } : null, version) : null;
  const found = built && flaggedView && cursor === null ? [...new Set([...built.values()].map(info => info.text))] : null;
  // `order` names the order of characters a listing is in, and `heads` the heading each character of the page
  // stands under with its crops; a listing without is dealt from the seed.
  const body = { total, next: dealt.next, has_more: dealt.next !== null, ...(pageOrdered ? { order: 'page' } : coded ? { order: characterOrder, heads: codeHeads(coded, dealt.from ?? 0, dealt.to ?? 0) } : {}), ...(moved ? { moved: true } : {}), available: Object.values(facets.counts).reduce((a, b) => a + b, 0),
    counts: facets.counts, purpose, production, review_limit: ROUND_MAX, review_epoch: await siteValue(env, 'review_epoch') || 0,
    query: q.get('q'), ...(pattern ? { ids: pattern } : {}), ...(matched ? { matched } : {}), ...(found ? { found } : {}), ...(scoped ? { grapheme: { code_point: grapheme, char: graphemeText(grapheme), members: roundMembers! } } : head ? { head } : {}),
    categories: withCategories ? categories : [], documents: withDocuments ? facets.documents : [],
    reported_count: reportedCount, withheld_count: withheldCount, ...(openStates ? { reviewed_count: reviewedCount } : {}), style_groups: FINE_STYLE_NAMES, styles: styleCounts, styles_reviewed: styleReviewedCounts, styles_flagged: styleFlaggedCounts, items };
  if (listingKey && whole) ctx.waitUntil(caches.default.put(listingKey, Response.json(body, { headers: { 'cache-control': `public, max-age=${KEPT_SECONDS}` } })));
  return body;
}

/** The characters the site holds a crop of that a pattern finds, the collection's and the corpus's, by id. */
async function builtAs(env: Env, ctx: ExecutionContext, origin: string, pattern: string, collected: Map<number, CharInfo>, version: string): Promise<Map<number, CharInfo>> {
  const { chars } = await corpusCounts(env, version), all = new Map([...chars, ...collected]);
  const found = await idsMatches(env, ctx, origin, pattern, [...new Set([...all.values()].map(info => info.text))].sort());
  return new Map([...all].filter(([, info]) => found.has(info.text)));
}
type Matched = { char: string; grapheme: string; count: number };
/** Each character of `built` with a crop, most crops first: those `coded` lists and, over the whole site (`f`),
 *  its corpus glyphs, which a listing in an order of characters leaves to the character's own gallery. */
async function matchedCounts(env: Env, built: Map<number, CharInfo>, coded: Coded[], f: Filter | null, version: string): Promise<Matched[]> {
  const by = new Map(coded.map(entry => [entry.char, entry.n]));
  if (f) {
    // A corpus glyph has no script of its own: its character's stands for it.
    const names = f.category === null && f.excludeCategory == null ? null : new Map([...await codeNames(env)].filter(([key]) => key.startsWith('category:')).map(([key, name]) => [name, Number(key.slice(9))]));
    for (const c of (await corpusCounts(env, version)).cells) {
      const info = built.get(c.char);
      if (info && matches(f, { ...c, book: -1, category: names ? names.get(categoryOf(info.text)) ?? -1 : null })) by.set(c.char, (by.get(c.char) ?? 0) + c.n);
    }
  }
  return [...by].filter(([char, n]) => n > 0 && built.has(char)).map(([char, count]) => ({ char: built.get(char)!.text, grapheme: built.get(char)!.grapheme, count }))
    .sort((a, b) => b.count - a.count || byCodePoint(a.char, b.char));
}

// The pending crops the classifier doubts under the character they hold, counted by character, production,
// kind and style group. The marks number some tens of thousands and change with a publication's load, so
// the edge keeps one count an hour of a publication; a round reads its own crops from D1.
export const doubtedQuery = () => `SELECT c.char,coalesce(c.production,-1) AS production,c.kind,(${STYLE_GROUP_EXPR}) AS sg,count(*) AS n FROM suspects s CROSS JOIN crops c ON c.id=s.crop
  CROSS JOIN graphemes g ON g.id=c.char WHERE c.kind<2 AND c.state=0 AND c.quiz=1 AND g.text=s.label AND ${markHeld('s', 'c.id')} GROUP BY 1,2,3,4`;
type Doubted = { char: number; production: number; kind: number; sg: number; n: number };
async function doubtedCounts(env: Env, ctx: ExecutionContext, origin: string): Promise<Doubted[]> {
  const key = new Request(`${origin}/atlas/doubted?s=2&v=${encodeURIComponent((await currentPointer(env)).pub)}&h=${Math.floor(Date.now() / 3_600_000)}`);
  const hit = await caches.default.match(key);
  if (hit) return await hit.json();
  const rows = (await env.ATLAS.prepare(doubtedQuery()).all<Doubted>()).results;
  ctx.waitUntil(caches.default.put(key, Response.json(rows, { headers: { 'cache-control': 'public, max-age=3600' } })));
  return rows;
}

/** Counts by state, in the order of `STATE_NAMES`, and the place of the first row counted. */
type Tallied = { at: number; n: number[] };
/** The browse page's counts by character and by book, each in the order its rows first stand. The
 *  publication's own counts are positive, so they are added straight up; a character, book and state the
 *  reviews since change is summed apart, since one they bring to nothing is left out. */
export function browseTallies(cells: Iterable<Facet>, published: number, counted: Filter, stateOf: ReadonlyMap<number, StateName>) {
  const places = new Map<number, number>(), byChar = new Map<number, Tallied>(), byBook = new Map<number, Tallied>();
  const placeOf = (state: number) => {
    let place = places.get(state);
    if (place === undefined) places.set(state, place = STATE_NAMES.indexOf(stateOf.get(state) ?? 'pending'));
    return place;
  };
  const tally = (by: Map<number, Tallied>, id: number, at: number) => {
    let row = by.get(id);
    if (!row) by.set(id, row = { at, n: new Array(STATE_NAMES.length).fill(0) });
    else if (at < row.at) row.at = at;
    return row.n;
  };
  const keyOf = (char: number, book: number, place: number) => (char + 1) * 0x1000000 + (book + 1) * 8 + place;
  const reviewed = new Map<number, { char: number; book: number; place: number; at: number; n: number }>();
  let at = 0;
  for (const c of cells) if (at++ >= published) {
    const place = placeOf(c.state);
    reviewed.set(keyOf(c.char, c.book, place), { char: c.char, book: c.book, place, at: -1, n: 0 });
  }
  let char = NaN, charRow: number[] = [], book = NaN, bookRow: number[] = [];
  at = -1;
  for (const c of cells) {
    at++;
    if (!matches(counted, c)) continue;
    const place = placeOf(c.state), found = reviewed.size ? reviewed.get(keyOf(c.char, c.book, place)) : undefined;
    if (found) { if (found.at < 0) found.at = at; found.n += c.n; continue; }
    if (c.char !== char) charRow = tally(byChar, char = c.char, at);
    if (c.book !== book) bookRow = tally(byBook, book = c.book, at);
    charRow[place] += c.n; bookRow[place] += c.n;
  }
  for (const row of reviewed.values()) if (row.n > 0) {
    tally(byChar, row.char, row.at)[row.place] += row.n;
    tally(byBook, row.book, row.at)[row.place] += row.n;
  }
  const ordered = (by: Map<number, Tallied>) => reviewed.size ? new Map([...by].sort((a, b) => a[1].at - b[1].at)) : by;
  return { byChar: ordered(byChar), byBook: ordered(byBook) };
}

// Counts by character and state, and for browsing by book as well, with each book's key and title. A
// reviewer's own recent skips move from `pending` to `skipped`; a round adds each character's corpus
// glyphs nothing has decided, as pending, under the grapheme its family files it under. Browsing, a
// crop a grapheme claim reads as another grapheme counts with its character under that grapheme's
// family, as the family's gallery lists it (`filedClaims`); a round deals by character, and counts so.
async function countFacets(env: Env, { cells, published, chars, glyphs, own, counted, stateOf, review, claims, books, corpusBooks = null, excludeGroup = null, pubKey, fineStyles = null, fineMatch }: {
  cells: Awaited<ReturnType<typeof collectedCounts>>['cells']; published: number; chars: Awaited<ReturnType<typeof collectedCounts>>['chars'];
  glyphs: Awaited<ReturnType<typeof corpusCounts>> | null; own: (Row & { id: number; kind: number })[]; counted: Filter;
  stateOf: Map<number, StateName>; review: boolean; claims: FiledAt[];
  books: Map<number, [number, number]> | null; corpusBooks?: CorpusBookState[] | null; excludeGroup?: string | null; pubKey?: string; fineStyles?: Set<FineStyle> | null; fineMatch?: (c: Facet) => boolean }) {
  const counts = Object.fromEntries(STATE_NAMES.map(s => [s, 0])) as Record<StateName, number>;
  const categories = new Map<string, Category>(), documents = new Map<number, Book>();
  const info = (char: number) => chars.get(char) ?? glyphs?.chars.get(char) ?? null;
  // A character's counts under each grapheme its crops are filed under.
  const count = (text: string, grapheme: string, state: StateName, n: number) => {
    const at = `${text} ${grapheme}`, entry = categories.get(at) ?? { label: text, grapheme, ...empty() };
    entry.total += n; entry[state] += n; categories.set(at, entry);
  };
  const add = (char: number, state: StateName, n: number, book: number | null) => {
    counts[state] += n;
    const found = char === -1 ? null : info(char);
    if (found) count(found.text, found.grapheme, state, n);
    if (book === null) return;
    const entry = documents.get(book) ?? { id: '', title: null, ...empty() };
    entry.total += n; entry[state] += n; documents.set(book, entry);
  };
  const stateIdx: Record<StateName, number> = { pending: 0, seen: 1, flagged: 2, checked: 3, hard: 4, skipped: 5 };
  const storedKey = (char: number, book: number | null, state: StateName) => (char + 1) * 0x1000000 + ((book ?? -1) + 1) * 8 + stateIdx[state];
  const stored = new Map<number, { char: number; book: number | null; state: StateName; n: number }>();
  if (review) for (const c of cells) {
    if (!matches(counted, c) || (fineMatch && !fineMatch(c))) continue;
    const state = stateOf.get(c.state) ?? 'pending', key = storedKey(c.char, null, state);
    const found = stored.get(key);
    if (found) found.n += c.n; else stored.set(key, { char: c.char, book: null, state, n: c.n });
  } else {
    const { byChar, byBook } = browseTallies(cells, published, counted, stateOf);
    for (const [id, { n }] of byChar) {
      const found = id === -1 ? null : info(id);
      STATE_NAMES.forEach((state, i) => { if (n[i]) { counts[state] += n[i]; if (found) count(found.text, found.grapheme, state, n[i]); } });
    }
    for (const [id, { n }] of byBook) {
      const entry: Book = { id: '', title: null, ...empty() };
      STATE_NAMES.forEach((state, i) => { entry.total += n[i]; entry[state] += n[i]; });
      documents.set(id, entry);
    }
  }
  const skipped = new Map<string, number>();
  for (const row of own) if (matches(counted, row)) skipped.set(`${row.kind}:${row.char}`, (skipped.get(`${row.kind}:${row.char}`) ?? 0) + 1);
  for (const [key, n] of skipped) {
    const [kind, char] = key.split(':').map(Number);
    if (kind !== 0) continue;
    const pending = stored.get(storedKey(char, null, 'pending')), moved = Math.min(n, pending?.n ?? 0);
    if (!moved) continue;
    pending!.n -= moved;
    const skey = storedKey(char, null, 'skipped');
    const target = stored.get(skey) ?? { char, book: null, state: 'skipped' as StateName, n: 0 };
    target.n += moved; stored.set(skey, target);
  }
  for (const row of stored.values()) if (row.n > 0) add(row.char, row.state, row.n, row.book);
  if (glyphs) {
    const pending = new Map<number, number>();
    for (const c of glyphs.cells) {
      if (c.state !== 0) continue;
      if (counted.chars !== null && !counted.chars.has(c.char)) continue;
      if (counted.named && c.char === -1) continue;
      if (!counted.withheld && c.quiz !== 1) continue;
      if (counted.productions !== null && !counted.productions.has(c.production ?? -1)) continue;
      if (fineStyles && c.style != null) {
        const match = c.style === 'cursive'
          ? (fineStyles.has('cursive') || (fineStyles.size === 1 && fineStyles.has('running')))
          : c.style === 'unassessed'
            ? fineStyles.has('unassessed')
            : FINE_STYLE_ALIASES.formal.some(s => fineStyles.has(s));
        if (!match) continue;
      } else if (counted.styles ? (c.style != null && !counted.styles.has(c.style)) : (counted.style && c.style != null && c.style !== counted.style)) continue;
      if (excludeGroup) {
        const found = glyphs.chars.get(c.char);
        if (found && categoryOf(found.text) === excludeGroup) continue;
      }
      pending.set(c.char, (pending.get(c.char) ?? 0) + c.n);
    }
    for (const [char, n] of pending) {
      const moved = Math.min(skipped.get(`1:${char}`) ?? 0, n);
      if (n - moved > 0) add(char, 'pending', n - moved, null);
      if (moved) add(char, 'skipped', moved, null);
    }
  }
  for (const r of claims) {
    const found = r.kind === 0 && r.char !== null ? chars.get(r.char) : undefined, state = stateOf.get(r.state ?? -1) ?? 'pending';
    if (!found || found.grapheme === r.head || r.state === null || r.quiz === null) continue;
    if (!matches(counted, { char: r.char, book: r.book, production: r.production, category: null, state: r.state, quiz: r.quiz })) continue;
    if (!((categories.get(`${found.text} ${found.grapheme}`)?.[state] ?? 0) > 0)) continue;
    count(found.text, found.grapheme, state, -1);
    count(found.text, r.head, state, 1);
  }
  // Every book is listed: corpus glyphs add to their book's total and per-state review counts
  // when `books.json.gz` carries `corpus_states` (falling back to total-only on older publications).
  // Under a choice of material the count is not known by book, and the books of corpus glyphs are left out.
  if (counted.productions === null) {
    if (corpusBooks) {
      const byBookState = new Map<string, { book: number; state: StateName; n: number }>();
      for (const row of corpusBooks) {
        if (!counted.withheld && row.quiz !== 1) continue;
        const state = stateOf.get(row.state) ?? 'pending';
        const key = `${row.book}:${state}`;
        const prev = byBookState.get(key);
        if (prev) prev.n += row.n; else byBookState.set(key, { book: row.book, state, n: row.n });
      }
      for (const { book, state, n } of byBookState.values()) {
        if (n <= 0) continue;
        const entry = documents.get(book) ?? { id: '', title: null, ...empty() };
        entry.total += n; entry[state] += n; documents.set(book, entry);
      }
    } else if (books) {
      for (const [book, [, corpus]] of books) if (corpus > 0) {
        const entry = documents.get(book) ?? { id: '', title: null, ...empty() };
        entry.total += corpus; documents.set(book, entry);
      }
    }
  }
  for (const [at, entry] of categories) if (entry.total <= 0) categories.delete(at);
  if (documents.size) for (const [id, row] of await bookMeta(env, documents.keys(), pubKey))
    Object.assign(documents.get(id)!, { id: row.key, title: row.title });
  return { counts,
    categories: [...categories.values()].sort((a, b) => b.total - a.total || a.label.localeCompare(b.label)),
    documents: [...documents.values()].sort((a, b) => b.total - a.total || (a.title ?? '').localeCompare(b.title ?? '') || a.id.localeCompare(b.id)) };
}

// A page's items with each crop's suspect mark and shape order, and its state as the reviewer sees it:
// a crop of their own recent skips is `skipped` for them.
async function listed(env: Env, ctx: ExecutionContext, ids: number[], skipped: Set<number>, timing: Timing, pageIndexById?: Map<number, number>): Promise<Json[]> {
  if (!ids.length) return [];
  const [items, marks] = await Promise.all([listingItems(env, ids, { timing, ctx }), timing.beside('marks', marksOf(env, ids))]);
  const crops = new Map(ids.map(id => [publicId(id), id]));
  return items.map(item => {
    const id = crops.get(item.id)!, mark = marks.get(id), pageIndex = pageIndexById?.get(id);
    return { ...item, state: skipped.has(id) && item.state === 'pending' ? 'skipped' : item.state, shape_order: mark?.shape_order ?? null,
      ...(pageIndex !== undefined ? { page_index: pageIndex } : {}),
      suspect: suspectOf(mark?.suspect, item) };
  });
}
