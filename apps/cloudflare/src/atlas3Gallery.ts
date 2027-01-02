// Character galleries on the new storage layout: counts from the publication's answers plus the
// reviews since, and pages of crops read from index ranges in the order they show.
import { cropOf, publicId } from './atlas3';
import { answer, currentPointer, deltasVersion } from './atlas3Answers';
import { catalogueKey, catalogueStamps, claimsStampVersion } from './atlas3Stamps';
import { yearSpec, type YearsFilter } from './dating';
import { keyHeads } from './ledger';

type Json = any;

// A count cell: crops of one kind, style, state and withheld flag (`quiz` 0), witness decade and
// visual group, in the codes of `codes`; null is unknown. Cells from the reviews since the publication
// (`fresh`) carry no visual group, so a count by one stands at the publication.
export type Cell = { kind: number; style: number | null; state: number | null; quiz: number | null; decade: number | null;
  visual_group: number | null; n: number; fresh?: true };
export const SHARDS = 256;
// A shard of the publication's counts is one of its answers: an isolate keeps the last SHARDS_HELD it
// read, apart from the other answers, and the edge keeps each one a day (`answer`).
const SHARDS_HELD = 64;
type Shard = { chars?: Record<string, Json[]>; families?: Record<string, Json[]> };
const shards = new Map<string, Shard>();
const shard = (env: Env, pub: string, index: number): Promise<Shard> => answer(env, pub, `counts/${index}.json.gz`, shards, SHARDS_HELD);
const cellOf = ([kind, style, state, quiz, decade, visual_group, n]: Json[]): Cell => ({ kind, style, state, quiz, decade, visual_group, n });
// The tally's key columns write -1 for unknown, since a WITHOUT ROWID key cannot hold NULL.
const known = (value: number) => value === -1 ? null : value;
// One primary-key range per generation since the publication and character, in that order (CROSS JOIN
// keeps it), so no request reads other characters' rows. The crops with no character are the rows of
// character -1, read by family, the next key column.
export const tallyQuery = (by: 'char' | 'family' = 'char') => `WITH RECURSIVE g(n) AS (SELECT ?+1 UNION ALL SELECT n+1 FROM g WHERE n<(SELECT gen FROM generation WHERE id=0))
  SELECT c.value AS k,t.kind,t.style,t.state,t.quiz,t.decade,sum(t.n) AS n FROM g CROSS JOIN json_each(?) c CROSS JOIN tally t
  ON t.gen=g.n AND ${by === 'char' ? 't.char=c.value' : 't.char=-1 AND t.family=c.value'}
  GROUP BY c.value,t.kind,t.style,t.state,t.quiz,t.decade`;
type TallyRow = { k: number; kind: number; style: number; state: number; quiz: number; decade: number; n: number };
type TallyEntry = { rows: TallyRow[]; seq: number };
type TallyBucket = { scope: string; map: Map<number, TallyEntry>; seq: number; until: number };
const TALLY_CACHE_MAX = 8192;
let tallySeq = 0;
// Keep only settled per-key tally deltas in isolate memory per `(env.ATLAS, by, pub, through_gen, deltasVersion)`
// for at most `CATALOGUE_LAG` seconds when `CATALOGUE_LAG > 0` (never cross-request in-flight promises).
const tallyHeld = new WeakMap<D1Database, { char?: TallyBucket; family?: TallyBucket }>();
export type CountsOptions = { scope?: string; now?: number };
async function tallyFor(env: Env, by: 'char' | 'family', pub: string, through_gen: number, wanted: number[], options?: CountsOptions): Promise<TallyRow[]> {
  const now = options?.now ?? Date.now();
  const lag = Number(env.CATALOGUE_LAG);
  const keep = Number.isFinite(lag) && lag > 0;
  const seq = keep ? ++tallySeq : 0;
  let resolvedScope = options?.scope;
  if (keep && !resolvedScope) {
    try { resolvedScope = `${pub}|${through_gen}|${deltasVersion(catalogueKey(await catalogueStamps(env, now)))}`; }
    catch { resolvedScope = undefined; }
  }
  const canCache = keep && Boolean(resolvedScope);
  const holder = canCache ? tallyHeld.get(env.ATLAS) : undefined;
  const bucket = holder?.[by];
  const valid = bucket && bucket.scope === resolvedScope && bucket.until > now ? bucket : undefined;

  // Serve from isolate memory only on a full hit: mixing cached rows with a newer D1 read on a
  // partial miss could double-count a crop moved between two keys within the `CATALOGUE_LAG` window.
  if (valid && wanted.every(k => valid.map.has(k))) {
    const out: TallyRow[] = [];
    for (const k of wanted) out.push(...valid.map.get(k)!.rows);
    return out;
  }

  const fetched = (await env.ATLAS.prepare(tallyQuery(by)).bind(through_gen, JSON.stringify(wanted)).all<TallyRow>()).results;
  if (canCache) {
    const grouped = new Map<number, TallyRow[]>();
    for (const k of wanted) grouped.set(k, []);
    for (const row of fetched) grouped.get(row.k)?.push(row);

    let store = tallyHeld.get(env.ATLAS);
    if (!store) {
      store = {};
      tallyHeld.set(env.ATLAS, store);
    }
    const latest = store[by];
    if (latest && latest.scope === resolvedScope && latest.until > now) {
      if (seq >= latest.seq) {
        for (const [k, rows] of grouped) {
          if (seq > (latest.map.get(k)?.seq ?? 0) && (latest.map.has(k) || latest.map.size < TALLY_CACHE_MAX)) {
            latest.map.set(k, { rows, seq });
          }
        }
      }
    } else if (seq > (latest?.seq ?? 0)) {
      const map = new Map<number, TallyEntry>();
      for (const [k, rows] of grouped) {
        if (map.size >= TALLY_CACHE_MAX) break;
        map.set(k, { rows, seq });
      }
      store[by] = { scope: resolvedScope!, map, seq, until: now + lag * 1000 };
    }
  }
  return fetched;
}
// Each key's cells: its shard of the answers (`chars` or `families`) and its tally rows above the
// pointer's generation.
async function counts(env: Env, keys: number[], by: 'char' | 'family', options?: CountsOptions): Promise<Map<number, Cell[]>> {
  const { pub, through_gen } = await currentPointer(env, options?.now);
  const wanted = [...new Set(keys)];
  if (!wanted.length) return new Map();
  const [read, tally] = await Promise.all([
    Promise.all([...new Set(wanted.map(key => key % SHARDS))].map(index => shard(env, pub, index))),
    tallyFor(env, by, pub, through_gen, wanted, options),
  ]);
  const answers = Object.assign({}, ...read.map(s => by === 'char' ? s.chars : s.families)) as Record<string, Json[]>;
  const out = new Map<number, Cell[]>(wanted.map(key => [key, (answers[key] ?? []).map(cellOf)]));
  for (const row of tally)
    out.get(row.k)?.push({ kind: row.kind, style: known(row.style), state: known(row.state), quiz: known(row.quiz),
      decade: known(row.decade), visual_group: null, n: row.n, fresh: true });
  return out;
}
/** Each character's cells. */
export const characterCounts = (env: Env, chars: number[], options?: CountsOptions) => counts(env, chars, 'char', options);
/** The cells of the crops with no character filed under each family (`crops.family`). */
export const filedCounts = (env: Env, families: number[], options?: CountsOptions) => counts(env, families, 'family', options);

// A style group is a range of style codes, as the live `style_order` groups them: the build gave
// cursive, running, unassessed, mixed and formal the codes 0 to 4, and a code added later (printed,
// seal) counts as formal, as the live CASE's ELSE does. The publisher writes no crop without a style.
export const STYLE_GROUPS = { cursive: [0, 1], unassessed: [2, 3], formal: [4, null] } as const;
export type StyleGroup = keyof typeof STYLE_GROUPS;
export const STYLE_NAMES = Object.keys(STYLE_GROUPS) as StyleGroup[];
export const groupOf = (style: number | null): StyleGroup => style === null || style >= 4 ? 'formal' : style >= 2 ? 'unassessed' : 'cursive';

// Fine-grained script styles in display order, backed by `codes` (`field = 'style'`). Legacy group
// aliases (`formal`, `printed`, `mixed`) expand onto their constituent fine styles so old URLs keep working.
export const FINE_STYLE_NAMES = ['regular', 'ming', 'gothic', 'running', 'cursive', 'clerical', 'seal', 'unassessed'] as const;
export type FineStyle = typeof FINE_STYLE_NAMES[number];
const FINE_STYLE_SET = new Set<string>(FINE_STYLE_NAMES);
export const FINE_STYLE_ALIASES: Record<string, readonly FineStyle[]> = {
  formal: ['regular', 'ming', 'gothic', 'clerical', 'seal'],
  printed: ['ming', 'gothic'],
  mixed: ['unassessed'],
};
export function fineStyleOfName(name: string | null | undefined): FineStyle {
  if (!name) return 'unassessed';
  if (FINE_STYLE_SET.has(name)) return name as FineStyle;
  if (name === 'formal') return 'regular';
  if (name === 'printed') return 'ming';
  return 'unassessed';
}
export const REVIEWED_STATES = new Set(['checked', 'flagged', 'hard']);
export const FLAGGED_STATES = new Set(['flagged', 'hard']);
/** State codes matching a set of state names from `codeNames(env)`. */
function stateCodesOf(names: Map<string, string>, states: ReadonlySet<string>): Set<number> {
  const out = new Set<number>();
  for (const [key, val] of names) {
    if (!key.startsWith('state:') || !states.has(val)) continue;
    const code = Number(key.slice(6));
    if (Number.isInteger(code)) out.add(code);
  }
  return out;
}
/** State codes that count as reviewed (`checked`, `flagged`, `hard`) from `codeNames(env)`. */
export const reviewedStateCodes = (names: Map<string, string>) => stateCodesOf(names, REVIEWED_STATES);
/** State codes that count as needing fixing (`flagged`, `hard`) from `codeNames(env)`. */
export const flaggedStateCodes = (names: Map<string, string>) => stateCodesOf(names, FLAGGED_STATES);

export type StyleLookup = {
  nameOf: (code: number | null) => FineStyle;
  codesOf: (selected: Iterable<FineStyle>) => number[];
};
const DEFAULT_STYLE_CODES: ReadonlyArray<[number, string]> = [
  [0, 'cursive'], [1, 'running'], [2, 'unassessed'], [3, 'mixed'], [4, 'formal'], [5, 'printed'],
];
/** Map between D1 `crops.style` integer codes and `FineStyle` names using `codeNames(env)`. */
export function styleLookup(names: Map<string, string>): StyleLookup {
  const byCode = new Map<number, FineStyle>(DEFAULT_STYLE_CODES.map(([code, val]) => [code, fineStyleOfName(val)]));
  for (const [key, val] of names) {
    if (!key.startsWith('style:')) continue;
    const code = Number(key.slice(6));
    if (Number.isInteger(code)) byCode.set(code, fineStyleOfName(val));
  }
  const byFine = new Map<FineStyle, number[]>(FINE_STYLE_NAMES.map(s => [s, []]));
  for (const [code, fine] of byCode) byFine.get(fine)!.push(code);
  for (const list of byFine.values()) list.sort((a, b) => a - b);
  return {
    nameOf: (code: number | null) => code === null ? 'unassessed' : (byCode.get(code) ?? 'unassessed'),
    codesOf: (selected: Iterable<FineStyle>) => {
      const out = new Set<number>();
      for (const s of selected) for (const c of byFine.get(s) ?? []) out.add(c);
      return [...out].sort((a, b) => a - b);
    },
  };
}

// Where a gallery's crops are read: the crops of a character (`crop_char` and its kin), the crops with
// no character filed under a family (`crop_family` and its kin), or the crops a grapheme claim files
// under a family from outside it, by id. A family's char and family sources leave out (`except`) the
// crops a claim files under another grapheme. The ids are bound as one JSON list.
export type Source = { by: 'char' | 'family'; key: number; except?: number[] } | { by: 'claimed'; key: number; ids: number[] };
/** A source's conditions in `kind` and their values. A char or family source's are its index's. */
export function sourceWhere(source: Source, kind: 0 | 1): { where: string[]; values: (number | string)[] } {
  if (source.by === 'claimed') return { where: ['id IN (SELECT value FROM json_each(?))', `kind=${kind}`], values: [JSON.stringify(source.ids)] };
  const where = source.by === 'char' ? ['char=?', `kind=${kind}`] : ['family=?', `kind=${kind}`, 'family IS NOT NULL', 'char IS NULL'];
  const values: (number | string)[] = [source.key];
  if (source.except?.length) { where.push('id NOT IN (SELECT value FROM json_each(?))'); values.push(JSON.stringify(source.except)); }
  return { where, values };
}

// The statuses of a grapheme slot that file its crop.
export const FILING = ['asserted', 'accepted', 'adjudicated'];
// The claims in force are read a page of this many at a time, and at most this many in all: some twice
// what the collection holds. Past it the claims beyond are not applied, which the log says.
export const FILED_PAGE = 10_000, FILED_MAX = 60_000;
// The crops a grapheme claim files, on each crop's effective cut (the next one while a redrawn box waits
// in `reviews`, as the inspector reads the slot), with what their counts are kept by: one range of
// `current_claim_object` (every crop read as some grapheme), in its order from the claim after the bound
// object and subject, and each crop and review by its key.
export const filedClaimsQuery = () => `SELECT c.subject,k.id,c.object AS grapheme,k.char,k.family,k.kind,k.book,k.production,k.category,k.shuffle,k.style,k.state,k.quiz,k.visual_group,
  coalesce((k.year-CASE WHEN k.year<0 THEN 9 ELSE 0 END)/10*10,-1) AS decade
  FROM current_claims c CROSS JOIN crops k ON k.id=c.crop LEFT JOIN reviews r ON r.crop=k.id
  WHERE k.kind<2 AND c.predicate='has_grapheme' AND c.object IS NOT NULL AND c.scope='' AND c.slot='' AND c.status IN (${FILING.map(s => `'${s}'`).join(',')})
    AND (c.object,c.subject)>(?1,?2) AND c.cut=k.cut+(r.x IS NOT NULL) ORDER BY c.object,c.subject LIMIT ${FILED_PAGE}`;
export type Filed = { id: number; grapheme: string; char: number | null; family: number | null; kind: number; book: number; production: number | null; category: number | null; shuffle: number; style: number | null;
  state: number | null; quiz: number | null; visual_group: number | null; decade: number };
export type FiledAt = Filed & { head: string };
/** For a family headed by `grapheme` (its key) with these members: the crops of its members a claim
 *  files elsewhere (`away`), and the crops from outside it a claim files here (`here`). A claim files
 *  its crop under the family its grapheme heads now, or is filed under since a publication moved it. */
export async function familyClaims(env: Env, grapheme: string, members: number[]): Promise<{ away: Filed[]; here: Filed[] }> {
  return claimsAt(await filedClaimsKept(env, await claimsStampVersion(env)), grapheme, members);
}
export function claimsAt<T extends FiledAt>(rows: T[], grapheme: string, members: number[]): { away: T[]; here: T[] } {
  const own = new Set(members);
  const inFamily = (r: Filed) => r.char !== null ? own.has(r.char) : r.family !== null && own.has(r.family);
  return { away: rows.filter(r => r.head !== grapheme && inFamily(r)), here: rows.filter(r => r.head === grapheme && !inFamily(r)) };
}
/** Narrow an 8-part `catalogueKey` (`gen:import:event:submission:undos:ledger:decision:damage`) to the stamps
 *  that can change `filedClaims` (`gen:import:event:ledger:decision`), leaving other keys untouched. */
export function claimsVersion(version: string): string {
  const parts = version.split(':');
  return parts.length === 8 ? `${parts[0]}:${parts[1]}:${parts[2]}:${parts[5]}:${parts[6]}` : version;
}
const CLAIMS_TTL_MS = 3600_000;
// At the edge each claim is the list of its values in this order, which is under half the size of named ones.
const FILED_FIELDS = ['id', 'grapheme', 'head', 'char', 'family', 'kind', 'book', 'production', 'category', 'shuffle', 'style', 'state', 'quiz', 'visual_group', 'decade'] as const satisfies readonly (keyof FiledAt)[];
const packed = (rows: FiledAt[]) => rows.map(row => FILED_FIELDS.map(field => row[field]));
// Each list gives way to its claim in place, so the two are never both held for every claim.
function unpacked(rows: unknown[][]): FiledAt[] {
  const out = rows as unknown[];
  for (let at = 0; at < rows.length; at++) out[at] = Object.fromEntries(FILED_FIELDS.map((field, i) => [field, rows[at][i]]));
  return out as FiledAt[];
}
let claimsSeq = 0;
// Keep only settled values (never in-flight promises, which belong to their request in workerd).
const claimsMemory = new WeakMap<D1Database, { key: string; rows: FiledAt[]; seq: number; until: number }>();
/** The crops grapheme claims file (`filedClaims`) as of a catalogue version, narrowed to the stamps
 *  that can change them (`claimsVersion`): kept in the isolate when `CATALOGUE_LAG > 0` (up to an
 *  hour, matching the edge TTL) and backed by the edge cache. */
export async function filedClaimsKept(env: Env, version: string, now = Date.now()): Promise<FiledAt[]> {
  const key = claimsVersion(version);
  const keepInIsolate = Number(env.CATALOGUE_LAG) > 0;
  if (keepInIsolate) {
    const mem = claimsMemory.get(env.ATLAS);
    if (mem && mem.key === key && mem.until > now) return mem.rows;
  }

  const seq = ++claimsSeq;
  const edge = new Request(`https://glyphatlas.org/_claims/all/${encodeURIComponent(key)}`);
  const remember = (rows: FiledAt[]) => {
    if (keepInIsolate && seq > (claimsMemory.get(env.ATLAS)?.seq ?? 0)) {
      claimsMemory.set(env.ATLAS, { key, rows, seq, until: now + CLAIMS_TTL_MS });
    }
  };
  const kept = await caches.default.match(edge).then(hit => hit ? hit.json() as Promise<unknown[][]> : null).then(rows => rows && unpacked(rows)).catch(() => null);
  if (kept) {
    remember(kept);
    return kept;
  }
  const rows = await filedClaims(env);
  remember(rows);
  await caches.default.put(edge, Response.json(packed(rows), { headers: { 'cache-control': 'public, max-age=3600' } })).catch(() => {});
  return rows;
}
/** Every crop a grapheme claim files, with the key of the head of the family it files it under now. */
export async function filedClaims(env: Env): Promise<FiledAt[]> {
  const rows: Filed[] = [], seen = new Set<number>();
  for (let after: [string, string] = ['', ''], read = 0; ;) {
    const page = (await env.ATLAS.prepare(filedClaimsQuery()).bind(...after).all<Filed & { subject: string }>()).results;
    // A claim rewritten between two pages can be met under both its graphemes; the first holds.
    for (const { subject: _, ...row } of page) if (!seen.has(row.id)) { seen.add(row.id); rows.push(row) }
    if (page.length < FILED_PAGE) break;
    if ((read += page.length) >= FILED_MAX) { console.warn(JSON.stringify({ event: 'grapheme_claims_capped', read })); break }
    const last = page[page.length - 1];
    after = [last.grapheme, last.subject];
  }
  const heads = await keyHeads(env, rows.map(r => r.grapheme));
  return rows.map(r => ({ ...r, head: heads.get(r.grapheme)! }));
}
// At most this many claimed crops are read for one character, and this many claims are counted for one
// grapheme: far more than either holds. A character past it says so in the log.
export const ATTRIBUTED_MAX = 10_000, READ_AS_MAX = 50_000;
/** The crops of one character that a grapheme claim files, on each crop's effective cut: the character's
 *  range of `crop_char`, and each crop's claim by `current_claim_crop`. It reads the character's own crops
 *  alone, however many claims the collection holds. */
export const characterClaimsQuery = () => `SELECT k.id,c.object AS grapheme,k.char,k.family,k.kind,k.book,k.production,k.category,k.shuffle,k.style,k.state,k.quiz,k.visual_group,
  coalesce((k.year-CASE WHEN k.year<0 THEN 9 ELSE 0 END)/10*10,-1) AS decade
  FROM crops k INDEXED BY crop_char CROSS JOIN current_claims c INDEXED BY current_claim_crop ON c.crop=k.id LEFT JOIN reviews r ON r.crop=k.id
  WHERE k.char=? AND k.kind<2 AND c.crop IS NOT NULL AND c.predicate='has_grapheme' AND c.object IS NOT NULL AND c.scope='' AND c.slot='' AND c.status IN (${FILING.map(s => `'${s}'`).join(',')})
    AND c.cut=k.cut+(r.x IS NOT NULL) LIMIT ${ATTRIBUTED_MAX}`;
/** The crops of one character that a grapheme claim files, with the key of the head of the family each is
 *  filed under now; kept at the edge until a stamp that can change them moves (`claimsKey`). */
export async function characterClaims(env: Env, char: number): Promise<FiledAt[]> {
  const version = await claimsStampVersion(env);
  const edge = new Request(`https://glyphatlas.org/_claims/char/${char}/${encodeURIComponent(version)}`);
  const kept = await caches.default.match(edge).then(hit => hit ? hit.json() as Promise<FiledAt[]> : null).catch(() => null);
  if (kept) return kept;
  const found = (await env.ATLAS.prepare(characterClaimsQuery()).bind(char).all<Filed>()).results;
  if (found.length === ATTRIBUTED_MAX) console.warn(JSON.stringify({ event: 'character_claims_capped', char }));
  const heads = await keyHeads(env, found.map(r => r.grapheme));
  const rows = found.map(r => ({ ...r, head: heads.get(r.grapheme)! }));
  await caches.default.put(edge, Response.json(rows, { headers: { 'cache-control': 'public, max-age=3600' } })).catch(() => {});
  return rows;
}
/** How many crops of each character the claims naming any of `keys` file, by kind and by the finer form a
 *  crop carries: one range of `current_claim_object` a key, and each crop by its key. */
export const readAsQuery = () => `SELECT g.text AS char,k.kind,p.scheme,p.value,count(*) AS n
  FROM (SELECT c.crop,c.cut FROM json_each(?) j CROSS JOIN current_claims c INDEXED BY current_claim_object
      ON c.predicate='has_grapheme' AND c.object=j.value AND c.object IS NOT NULL
    WHERE c.crop IS NOT NULL AND c.scope='' AND c.slot='' AND c.status IN (${FILING.map(s => `'${s}'`).join(',')}) LIMIT ${READ_AS_MAX}) c
  CROSS JOIN crops k ON k.id=c.crop LEFT JOIN reviews r ON r.crop=k.id JOIN graphemes g ON g.id=k.char
  LEFT JOIN carried_forms f ON f.crop=k.id AND f.cut=c.cut LEFT JOIN forms o ON o.id=f.form LEFT JOIN representations p ON p.id=o.anchor
  WHERE k.kind<2 AND c.cut=k.cut+(r.x IS NOT NULL) GROUP BY k.char,k.kind,p.scheme,p.value`;
/** A filed crop's count cell, `sign` 1 where a claim adds it and -1 where it takes it away. */
export const filedCell = (r: Filed, sign: number): Cell => ({ kind: r.kind, style: r.style, state: r.state, quiz: r.quiz,
  decade: r.decade === -1 ? null : r.decade, visual_group: r.visual_group, n: sign });
export type Years = YearsFilter;
export type GalleryQuery = {
  kind: 0 | 1;
  // Listed one after another; the sources of one segment are merged in the gallery's order.
  segments: Source[][];
  group?: StyleGroup | null;
  /** Exact `crops.style` integer codes to match (`style IN (...)`). Takes precedence over `group`. */
  styles?: number[] | null;
  state?: number | null;
  // Withheld crops (`quiz` 0) are left out unless asked for.
  withheld?: boolean;
  order?: 'style' | 'year'; years?: Years; axis?: 'witness' | 'composed';
  // Each book with a date on the composed axis, and its year, for `axis` composed.
  composed?: Map<number, number>;
  after?: string | null; limit: number;
  // A shuffled listing in style order: each style's crops from the seed's point of their shuffle up, then
  // round from the lowest. A listing by year is not shuffled, and 0 is no seed. A cursor carries the seed
  // its page was dealt from, which its next page takes.
  seed?: number;
};
// A shuffled range: one side of the seed's point in one style, or, where the range is sorted anyway
// (R, K), every style of it at once.
type Turn = { style: number; from: number; side: '>=' | '<' } | { from: number };
// The ranges a gallery reads, each with the key it is ordered by after its source: S by style; on the
// witness axis Y by year, U the crops of no year by style, R a year range by style; on the composed
// axis C by the year of the crop's book, K a range of those years by style, N the crops of the other
// books by style. Every range then orders by shuffle and id.
export type Phase = 'S' | 'Y' | 'U' | 'R' | 'C' | 'K' | 'N';
export function phasesOf(q: GalleryQuery): Phase[] {
  const year = q.order === 'year', composed = q.axis === 'composed';
  const spec = yearSpec(q.years);
  if (spec) {
    const datedPhase: Phase = composed ? (year ? 'C' : 'K') : (year ? 'Y' : 'R');
    const undatedPhase: Phase = composed ? 'N' : 'U';
    if (spec.ranges.length && spec.undated) return [datedPhase, undatedPhase];
    return spec.undated ? [undatedPhase] : [datedPhase];
  }
  if (year) return composed ? ['C', 'N'] : ['Y', 'U'];
  return ['S'];
}
// The books a composed range reads: those dated in the years asked for, or all.
export function composedBooks(q: GalleryQuery): [number, number][] {
  const ranges = yearSpec(q.years)?.ranges ?? [];
  return [...(q.composed ?? new Map())].filter(([, y]) => !ranges.length || ranges.some(r => y >= r.from && y <= r.to)).sort((a, b) => a[0] - b[0]);
}
const caseYear = (books: [number, number][]) => books.length ? `CASE book ${books.map(([b, y]) => `WHEN ${b} THEN ${y}`).join(' ')} END` : 'NULL';

/** The statement for one range of one source, from the cursor `after` (lead, shuffle, id) on. Each
 *  partial-index condition is repeated as written, or SQLite reads the table; `kind` is written as a
 *  literal for the same reason, and the index is named. A range ordered by something its index does not
 *  hold (R, C, K) sorts the source's crops in that range. */
export function rangeQuery(q: GalleryQuery, phase: Phase, source: Source, after: [number, number, number] | null, limit: number, turn?: Turn) {
  if (!Number.isSafeInteger(limit) || limit < 1) throw new RangeError('Invalid limit.');
  const books = composedBooks(q), list = books.map(([b]) => b).join(',');
  // A composed range with no book in it holds nothing.
  if ((phase === 'C' || phase === 'K') && !books.length) return null;
  const kind = q.kind === 1 ? 1 : 0, char = source.by === 'char', { where, values } = sourceWhere(source, kind);
  const ranges = yearSpec(q.years)?.ranges ?? [];
  let lead = 'style', index = char ? 'crop_char' : 'crop_family';
  if (phase === 'S') { if (char) where.push('kind<2'); }
  else if (phase === 'Y' || phase === 'R') {
    where.push(...(char ? ['kind<2'] : []), 'year IS NOT NULL');
    if (ranges.length === 1) { where.push('year>=?', 'year<=?'); values.push(ranges[0].from, ranges[0].to); }
    else if (ranges.length > 1) {
      where.push('year>=?', 'year<=?');
      values.push(ranges[0].from, ranges[ranges.length - 1].to);
      where.push(`(${ranges.map(() => '(year>=? AND year<=?)').join(' OR ')})`);
      for (const r of ranges) values.push(r.from, r.to);
    }
    index = char ? 'crop_year' : 'crop_family_year';
    if (phase === 'Y') lead = 'year';
  } else if (phase === 'U') {
    if (char) { where.push(`kind=${kind} AND year IS NULL`); index = kind === 0 ? 'crop_undated' : 'crop_undated_corpus'; }
    else where.push('year IS NULL');
  } else if (phase === 'C' || phase === 'K') {
    where.push(...(char ? ['kind<2'] : []), `book IN (${list})`);
    index = char ? 'crop_char_book' : 'crop_family_book';
    if (phase === 'C') lead = caseYear(books);
  } else {
    where.push(...(char ? ['kind<2'] : []));
    if (q.composed?.size) where.push(`+book NOT IN (${[...q.composed.keys()].sort((a, b) => a - b).join(',')})`);
  }
  const side = turn && 'side' in turn ? turn : null;
  if (side) { where.push('style=?'); values.push(side.style); }
  else if (q.styles != null) {
    if (!q.styles.length) return null;
    if (q.styles.length === 1) { where.push('style=?'); values.push(q.styles[0]); }
    else { where.push(`style IN (${q.styles.map(() => '?').join(',')})`); values.push(...q.styles); }
  } else if (q.group) {
    const [low, high] = STYLE_GROUPS[q.group];
    where.push('style>=?'); values.push(low);
    if (high !== null) { where.push('style<=?'); values.push(high); }
  }
  if (q.state != null) { where.push('state=?'); values.push(q.state); }
  if (!q.withheld) where.push('quiz=1');
  if (side) {
    // A cursor's place is on its own side of the point, so past the point it is the only lower bound.
    if (side.side === '<' || !after) { where.push(`shuffle${side.side}?`); values.push(side.from); }
    if (after) { where.push('(shuffle,id)>(?,?)'); values.push(after[1], after[2]); }
  } else if (turn) {
    if (after) { where.push(`(${lead},shuffle<?,shuffle,id)>(?,?,?,?)`); values.push(turn.from, after[0], after[1] < turn.from ? 1 : 0, after[1], after[2]); }
    values.push(turn.from);
  } else if (after) { where.push(`(${lead},shuffle,id)>(?,?,?)`); values.push(...after); }
  return { sql: `SELECT id,${lead} AS lead,shuffle FROM crops${source.by === 'claimed' ? '' : ` INDEXED BY ${index}`} WHERE ${where.join(' AND ')}`
    + ` ORDER BY ${lead},${turn && !side ? 'shuffle<?,' : ''}shuffle,id LIMIT ?`, values: [...values, limit] };
}

// A cursor names the segment and range of the last crop shown, then its lead key, shuffle and public id,
// and the seed of a shuffled listing.
type Row = { id: number; lead: number; shuffle: number };
export const cursor = (segment: number, phase: Phase, row: Row, seed = 0) => `${segment}${phase}${row.lead}.${row.shuffle}.${publicId(row.id)}${seed ? `~${seed}` : ''}`;
export function cursorOf(text: string): { segment: number; phase: Phase; after: [number, number, number]; seed: number } {
  const found = /^(\d{1,3})([SYURCKN])(-?\d{1,10})\.(\d{1,10})\.([0-9a-z]{1,11})(?:~(\d{1,10}))?$/.exec(text);
  const crop = found ? cropOf(found[5]) : null;
  if (!found || crop === null) throw new RangeError('Invalid cursor.');
  return { segment: Number(found[1]), phase: found[2] as Phase, after: [Number(found[3]), Number(found[4]), crop], seed: Number(found[6] ?? 0) };
}
const before = (seed = 0) => (a: Row, b: Row) => a.lead - b.lead || Number(a.shuffle < seed) - Number(b.shuffle < seed) || a.shuffle - b.shuffle || a.id - b.id;

/** One page of a gallery: the crops' ids in order, and the cursor of the next page or null. The range
 *  the cursor names is read first; only when it runs out are the ranges after it read, in one batch. */
export async function galleryPage(env: Env, q: GalleryQuery): Promise<{ ids: number[]; next: string | null }> {
  const phases = phasesOf(q), want = q.limit + 1;
  if (!q.segments.length) {
    if (q.after) throw new RangeError('Invalid cursor.');
    return { ids: [], next: null };
  }
  const start: Start = q.after ? cursorOf(q.after) : { segment: 0, phase: phases[0], after: null, seed: q.seed ?? 0 };
  if (start.segment >= q.segments.length || !phases.includes(start.phase)) throw new RangeError('Invalid cursor.');
  // In style order a gallery has one phase.
  const seed = q.order === 'year' ? 0 : start.seed;
  if (seed && start.phase !== 'R' && start.phase !== 'K') return shuffledPage(env, q, start);
  const positions: [number, Phase][] = [];
  for (let s = start.segment; s < q.segments.length; s++)
    for (const phase of phases.slice(s === start.segment ? phases.indexOf(start.phase) : 0)) positions.push([s, phase]);
  const read = async (list: [number, Phase][], first: boolean) => {
    const statements = list.flatMap(([s, phase], i) => q.segments[s].flatMap(source => {
      const range = rangeQuery(q, phase, source, first && i === 0 ? start.after : null, want, seed ? { from: seed } : undefined);
      return range ? [{ at: i, statement: env.ATLAS.prepare(range.sql).bind(...range.values) }] : [];
    }));
    if (!statements.length) return list.map(() => [] as Row[]);
    const results = await env.ATLAS.batch(statements.map(s => s.statement)) as D1Result<Row>[];
    const byPosition = list.map(() => [] as Row[]);
    results.forEach((result, k) => byPosition[statements[k].at].push(...result.results));
    return byPosition.map(rows => rows.sort(before(seed)).slice(0, want));
  };
  const rows: (Row & { at: [number, Phase] })[] = [];
  const take = (list: [number, Phase][], found: Row[][]) => {
    for (let i = 0; i < list.length && rows.length < want; i++)
      for (const row of found[i].slice(0, want - rows.length)) rows.push({ ...row, at: list[i] });
  };
  take(positions.slice(0, 1), await read(positions.slice(0, 1), true));
  if (rows.length < want && positions.length > 1) take(positions.slice(1), await read(positions.slice(1), false));
  const page = rows.slice(0, q.limit), last = page[page.length - 1];
  return { ids: page.map(row => row.id), next: rows.length > q.limit ? cursor(last.at[0], last.at[1], last, seed) : null };
}

type Start = { segment: number; phase: Phase; after: [number, number, number] | null; seed: number };
// The styles each character (or each family, of its crops with no character) holds in one kind, with
// whether any of a style's crops are on each side of a point of their shuffle: a seek of the index a style.
// `undated` asks of a character's crops of no year alone, from their own index.
export const stylesQuery = (by: 'char' | 'family', kind: 0 | 1, undated = false) => {
  const from = by === 'char' && undated ? `crops INDEXED BY ${kind === 0 ? 'crop_undated' : 'crop_undated_corpus'} WHERE char=s.key AND kind=${kind} AND year IS NULL`
    : by === 'char' ? `crops INDEXED BY crop_char WHERE char=s.key AND kind=${kind} AND kind<2`
    : `crops INDEXED BY crop_family WHERE family=s.key AND kind=${kind} AND family IS NOT NULL AND char IS NULL`;
  return `WITH RECURSIVE s(key,style) AS (SELECT value,-1 FROM json_each(?)
    UNION ALL SELECT s.key,(SELECT min(style) FROM ${from} AND style>s.style) FROM s WHERE s.style IS NOT NULL)
    SELECT key,style,EXISTS(SELECT 1 FROM ${from} AND style=s.style AND shuffle>=?) AS up,EXISTS(SELECT 1 FROM ${from} AND style=s.style AND shuffle<?) AS below
    FROM s WHERE style>=0`;
};
export const claimedStylesQuery = (kind: 0 | 1) => `SELECT style,max(shuffle>=?) AS up,max(shuffle<?) AS below FROM crops
  WHERE id IN (SELECT value FROM json_each(?)) AND kind=${kind} GROUP BY style`;
type Held = { style: number; up: number; below: number };
// The styles and sides each source of a gallery holds crops on, by source.
async function heldBy(env: Env, sources: Source[], kind: 0 | 1, phase: Phase, seed: number): Promise<Map<Source, Held[]>> {
  const held = new Map<Source, Held[]>(sources.map(source => [source, []]));
  const reads: { statement: D1PreparedStatement; of: (row: Held & { key: number }) => Source[] }[] = [];
  for (const by of ['char', 'family'] as const) {
    const mine = sources.filter(source => source.by === by);
    if (mine.length) reads.push({ statement: env.ATLAS.prepare(stylesQuery(by, kind, phase === 'U')).bind(JSON.stringify([...new Set(mine.map(source => source.key))]), seed, seed),
      of: row => mine.filter(source => source.key === row.key) });
  }
  for (const source of sources) if (source.by === 'claimed')
    reads.push({ statement: env.ATLAS.prepare(claimedStylesQuery(kind)).bind(seed, seed, JSON.stringify(source.ids)), of: () => [source] });
  if (reads.length) (await env.ATLAS.batch(reads.map(read => read.statement)) as D1Result<Held & { key: number }>[])
    .forEach((result, k) => { for (const row of result.results) for (const source of reads[k].of(row)) held.get(source)!.push(row) });
  return held;
}
// About as many statements as one batch of a shuffled page holds.
const TURN_BATCH = 48;
/** One page of a gallery shuffled within each style. Each style and side of the seed's point is a range of
 *  its own, read in turn from the sources that hold crops there until the page is full: a range reads at
 *  most a page of its index, however many crops the style holds. */
async function shuffledPage(env: Env, q: GalleryQuery, start: Start): Promise<{ ids: number[]; next: string | null }> {
  const want = q.limit + 1, { phase, seed, after } = start;
  const held = await heldBy(env, q.segments.slice(start.segment).flat(), q.kind, phase, seed);
  type Position = { segment: number; turn: Turn; after: [number, number, number] | null; sources: Source[] };
  const positions: Position[] = [];
  for (let segment = start.segment; segment < q.segments.length; segment++) {
    const sources = q.segments[segment], at = segment === start.segment ? after : null;
    const styles = [...new Set(sources.flatMap(source => held.get(source)!.map(h => h.style)))]
      .filter(style => q.styles ? q.styles.includes(style) : !q.group || groupOf(style) === q.group).sort((a, b) => a - b);
    for (const style of styles) for (const side of ['>=', '<'] as const) {
      const reached = at && at[0] === style ? (at[1] >= seed ? '>=' : '<') : null;
      if (at && (style < at[0] || (reached === '<' && side === '>='))) continue;
      const holding = sources.filter(source => held.get(source)!.some(h => h.style === style && (side === '>=' ? h.up : h.below)));
      if (holding.length) positions.push({ segment, turn: { style, from: seed, side }, after: side === reached ? at : null, sources: holding });
    }
  }
  const rows: (Row & { segment: number })[] = [];
  for (let next = 0, most = 1; next < positions.length && rows.length < want; most = TURN_BATCH) {
    const at: Position[] = [], statements: { position: number; statement: D1PreparedStatement }[] = [];
    while (next < positions.length && (!at.length || statements.length + positions[next].sources.length <= most)) {
      const position = positions[next++], index = at.push(position) - 1;
      for (const source of position.sources) {
        const range = rangeQuery(q, phase, source, position.after, want, position.turn)!;
        statements.push({ position: index, statement: env.ATLAS.prepare(range.sql).bind(...range.values) });
      }
    }
    const found = at.map(() => [] as Row[]);
    (await env.ATLAS.batch(statements.map(s => s.statement)) as D1Result<Row>[]).forEach((result, k) => found[statements[k].position].push(...result.results));
    found.forEach((read, k) => { for (const row of read.sort(before()).slice(0, Math.max(0, want - rows.length))) rows.push({ ...row, segment: at[k].segment }); });
  }
  const page = rows.slice(0, q.limit), last = page[page.length - 1];
  return { ids: page.map(row => row.id), next: rows.length > q.limit ? cursor(last.segment, phase, last, seed) : null };
}

/** How many crops each style group holds in a year range, the withheld and review state apart, which the counts cannot
 *  answer, on either axis: one count per source, over the index the range is read from. */
export function rangeCountQuery(q: GalleryQuery, phase: 'R' | 'K', source: Source) {
  const range = rangeQuery({ ...q, group: null, styles: null, withheld: true }, phase, source, null, 1);
  if (!range) return null;
  const from = range.sql.slice(range.sql.indexOf(' FROM '), range.sql.lastIndexOf(' ORDER BY '));
  return { sql: `SELECT style,quiz,state,count(*) AS n${from} GROUP BY style,quiz,state`, values: range.values.slice(0, -1) };
}
