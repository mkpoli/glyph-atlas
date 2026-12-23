// Composable three-layer orthographic filter (`/atlas/filter`) over grapheme (`g`), structure (`st`),
// and form (`fm`), each accepting `has`, `none`, or `unknown`, composed with collection scope filters
// (`document`, `group`, `style`, `q`, `grapheme`, `state`, `withheld`).
//
// Query-cost strategy:
// - When any sparse claim-backed state is requested (`g=unknown`, `st=has`, `st=unknown`, `fm=unknown`),
//   drive from `current_claims` (`current_claim_state` / `current_claim_object`) + `CROSS JOIN crops k`
//   by primary key, filtering remaining layers with indexed `current_claim_crop(crop, predicate)` lookups.
// - Otherwise drive from the existing covering/range indexes (`crop_deal_style`, `crop_book_style`,
//   `crop_flagged`, `crop_listing_style`) in `(shuffle, id)` keyset order, with each range's inner
//   candidate scan hard-bounded (`TOTAL_SCAN_BUDGET`) so no combination can ever scan the full table.
import { codeNames, publicId } from '../atlas3';
import { STYLE_NAMES } from '../atlas3Gallery';
import { listingItems } from '../atlas3Listing';
import { cropFormsFromSlots, cropGraphemesFromSlots, cropSlots, cropStructuresFromSlots } from '../cropPanels';
import { Problem } from '../busy';
import { integer } from '../input';
import { ROUND_MAX } from '../rounds';
import { STYLE_GROUP_EXPR, siteValue } from './browse';
import { extraWhere, resolveScopeFilter, type QueryFilter } from './unknown';

type Json = any;
export type LayerState = 'has' | 'none' | 'unknown';
export const LAYER_STATES: LayerState[] = ['has', 'none', 'unknown'];
export const isLayerState = (value: string | null | undefined): value is LayerState =>
  value === 'has' || value === 'none' || value === 'unknown';

export type LayerFilter = {
  g: LayerState | null;
  st: LayerState | null;
  fm: LayerState | null;
};

const FILING = "('asserted','accepted','adjudicated')";
const COUNT_CAP = 1000;
const TOTAL_SCAN_BUDGET = 6000;
const STYLE_GROUP_INDICES = [0, 1, 2] as const;
const effCut = 'k.cut+(r.x IS NOT NULL)';

const HAS_GRAPHEME_CLAIM = `EXISTS (SELECT 1 FROM current_claims c
  WHERE c.crop=k.id AND c.predicate='has_grapheme' AND c.scope='' AND c.slot=''
    AND c.status IN ${FILING} AND c.cut=${effCut} AND c.object IS NOT NULL)`;
const UNKNOWN_GRAPHEME_CLAIM = `EXISTS (SELECT 1 FROM current_claims c
  WHERE c.crop=k.id AND c.predicate='has_grapheme' AND c.scope='' AND c.slot=''
    AND c.status IN ${FILING} AND c.cut=${effCut} AND c.object IS NULL AND json_extract(c.value,'$')='unresolved')`;
const NAMED_STRUCTURE_CLAIM = `EXISTS (SELECT 1 FROM current_claims c
  WHERE c.crop=k.id AND c.predicate='built_as' AND c.scope='' AND c.slot=''
    AND c.status IN ${FILING} AND c.cut=${effCut} AND c.object IS NOT NULL)`;
const UNKNOWN_STRUCTURE_CLAIM = `EXISTS (SELECT 1 FROM current_claims c
  WHERE c.crop=k.id AND c.predicate='built_as' AND c.scope='' AND c.slot=''
    AND c.status IN ${FILING} AND c.cut=${effCut} AND c.object IS NULL AND json_extract(c.value,'$')='unresolved')`;
const NAMED_FORM_CLAIM = `EXISTS (SELECT 1 FROM current_claims f
  WHERE f.crop=k.id AND f.predicate='has_form' AND f.scope='' AND f.slot='' AND f.cut=${effCut}
    AND (
      (f.status IN ${FILING} AND EXISTS (
        SELECT 1 FROM json_each(f.members) m WHERE json_extract(m.value,'$.object') IS NOT NULL))
      OR (f.status='disputed' AND EXISTS (
        SELECT 1 FROM json_each(f.claims) cl, json_each(cl.value,'$.members') m
        WHERE json_extract(cl.value,'$.standing')=1 AND json_extract(m.value,'$.object') IS NOT NULL))
    ))`;
const UNKNOWN_FORM_CLAIM = `EXISTS (SELECT 1 FROM current_claims c
  WHERE c.crop=k.id AND c.predicate='has_form' AND c.scope='' AND c.slot=''
    AND c.status IN ${FILING} AND c.cut=${effCut} AND c.object IS NULL
    AND json_extract(c.value,'$') IN ('unresolved','unreadable'))`;

// A crop has a form when it carries a named `has_form` claim or an assigned character (`k.char IS NOT NULL`,
// regardless of review state) without a structure/unknown-form override. Unassigned crops (`k.family IS NOT NULL
// AND k.char IS NULL`) have a grapheme (`g=has`) and no form (`fm=none`).
const HAS_FORM_EXPR = `(${NAMED_FORM_CLAIM} OR (k.char IS NOT NULL AND NOT ${NAMED_STRUCTURE_CLAIM} AND NOT ${UNKNOWN_STRUCTURE_CLAIM} AND NOT ${UNKNOWN_FORM_CLAIM}))`;

function layerCondition(layers: LayerFilter): string {
  const parts: string[] = [];
  if (layers.g === 'has') parts.push(`((k.char IS NOT NULL OR k.family IS NOT NULL OR ${HAS_GRAPHEME_CLAIM}) AND NOT ${UNKNOWN_GRAPHEME_CLAIM})`);
  else if (layers.g === 'none') parts.push(`(k.char IS NULL AND k.family IS NULL AND NOT ${HAS_GRAPHEME_CLAIM})`);
  else if (layers.g === 'unknown') parts.push(UNKNOWN_GRAPHEME_CLAIM);

  if (layers.st === 'has') parts.push(NAMED_STRUCTURE_CLAIM);
  else if (layers.st === 'none') parts.push(`(NOT ${NAMED_STRUCTURE_CLAIM} AND NOT ${UNKNOWN_STRUCTURE_CLAIM})`);
  else if (layers.st === 'unknown') parts.push(`(${UNKNOWN_STRUCTURE_CLAIM} AND NOT ${NAMED_FORM_CLAIM})`);

  if (layers.fm === 'has') parts.push(HAS_FORM_EXPR);
  else if (layers.fm === 'none') parts.push(`(NOT ${HAS_FORM_EXPR})`);
  else if (layers.fm === 'unknown') parts.push(`((${NAMED_STRUCTURE_CLAIM} AND NOT ${NAMED_FORM_CLAIM}) OR ${UNKNOWN_FORM_CLAIM})`);

  return parts.length ? parts.join(' AND ') : '1';
}

type ClaimDriver = { where: string };
function claimDriver(layers: LayerFilter): ClaimDriver | null {
  if (layers.g === 'unknown') return { where: `c0.predicate='has_grapheme' AND c0.object IS NULL AND json_extract(c0.value,'$')='unresolved'` };
  if (layers.st === 'unknown') return { where: `c0.predicate='built_as' AND c0.object IS NULL AND json_extract(c0.value,'$')='unresolved'` };
  if (layers.st === 'has') return { where: `c0.predicate='built_as' AND c0.object IS NOT NULL` };
  if (layers.fm === 'unknown') return { where: `((c0.predicate='built_as' AND c0.object IS NOT NULL) OR (c0.predicate='has_form' AND c0.object IS NULL AND json_extract(c0.value,'$') IN ('unresolved','unreadable')))` };
  return null;
}

export type LayerCursor =
  | { kind: 'id'; id: number }
  | { kind: 'shuffle'; shuffle: number; id: number };

export function parseCursor(raw: string | null): LayerCursor | null {
  if (raw === null || raw === '') return null;
  if (/^\d{1,15}$/.test(raw)) return { kind: 'id', id: Number(raw) };
  const m = /^s\.(-?\d{1,20})\.(\d{1,15})$/.exec(raw);
  if (m) return { kind: 'shuffle', shuffle: Number(m[1]), id: Number(m[2]) };
  throw new Problem(422, 'Invalid cursor.');
}

export type CropRange = {
  index: 'crop_deal_style' | 'crop_book_style' | 'crop_flagged' | 'crop_listing_style';
  where: string;
  values: (number | string)[];
};

function outerScopeWhere(filter: QueryFilter, handled: { book?: boolean; category?: boolean; style?: boolean; char?: boolean }): { sql: string; values: (number | string)[] } {
  const clauses: string[] = [], values: (number | string)[] = [];
  if (!handled.book && filter.books) {
    if (filter.books.size === 1) { clauses.push('k.book=?'); values.push([...filter.books][0]); }
    else { clauses.push('k.book IN (SELECT value FROM json_each(?))'); values.push(JSON.stringify([...filter.books])); }
  }
  if (!handled.category && filter.category != null) { clauses.push('k.category=?'); values.push(filter.category); }
  if (!handled.category && filter.excludeCategory != null) { clauses.push('(k.category IS NULL OR k.category!=?)'); values.push(filter.excludeCategory); }
  if (!handled.style && filter.styleIndices?.length) {
    const expr = `CASE WHEN k.style BETWEEN 0 AND 1 THEN 0 WHEN k.style BETWEEN 2 AND 3 THEN 1 ELSE 2 END`;
    if (filter.styleIndices.length === 1) { clauses.push(`(${expr})=?`); values.push(filter.styleIndices[0]); }
    else { clauses.push(`(${expr}) IN (${filter.styleIndices.map(() => '?').join(',')})`); values.push(...filter.styleIndices); }
  }
  if (!handled.char && filter.chars != null) {
    if (filter.chars.size === 0) clauses.push('0');
    else if (filter.chars.size === 1) { clauses.push('k.char=?'); values.push([...filter.chars][0]); }
    else { clauses.push('k.char IN (SELECT value FROM json_each(?))'); values.push(JSON.stringify([...filter.chars])); }
  }
  return { sql: clauses.length ? ' AND ' + clauses.join(' AND ') : '', values };
}

/** Indexed `(shuffle, id)` ranges for crop-driven layer queries, matching `browse.ts` index coverage. */
export function cropRanges(
  layers: LayerFilter,
  filter: QueryFilter,
  stateMode: 'all' | 'open' | 'attention',
  categories: number[],
): { ranges: CropRange[]; outerExtra: { sql: string; values: (number | string)[] } } {
  const groups = filter.styleIndices?.length ? filter.styleIndices : [...STYLE_GROUP_INDICES];
  if (filter.chars != null) {
    if (filter.chars.size === 0 || layers.g === 'none') return { ranges: [], outerExtra: { sql: '', values: [] } };
    const chars = [...filter.chars].sort((a, b) => a - b);
    const ranges: CropRange[] = [];
    for (const char of chars) {
      for (const kind of [0, 1]) {
        for (const sg of groups) {
          ranges.push({
            index: 'crop_deal_style',
            where: `char=? AND kind=? AND kind<2 AND (${STYLE_GROUP_EXPR})=?`,
            values: [char, kind, sg],
          });
        }
      }
    }
    return { ranges, outerExtra: outerScopeWhere(filter, { char: true, style: true }) };
  }
  if (filter.books) {
    const books = [...filter.books].sort((a, b) => a - b);
    const ranges: CropRange[] = [];
    for (const book of books) {
      for (const sg of groups) {
        ranges.push({
          index: 'crop_book_style',
          where: `book=? AND (${STYLE_GROUP_EXPR})=? AND kind<2`,
          values: [book, sg],
        });
      }
    }
    return { ranges, outerExtra: outerScopeWhere(filter, { book: true, style: true }) };
  }
  if (stateMode === 'attention') {
    return {
      ranges: [{ index: 'crop_flagged', where: 'kind=0 AND state IN (2,4)', values: [] }],
      outerExtra: outerScopeWhere(filter, {}),
    };
  }
  const cats = filter.category != null
    ? [filter.category]
    : [...categories, -1].filter(code => code !== filter.excludeCategory);
  const ranges: CropRange[] = [];
  for (const cat of cats) {
    for (const sg of groups) {
      ranges.push({
        index: 'crop_listing_style',
        where: `${cat === -1 ? 'category IS NULL' : 'category=?'} AND (${STYLE_GROUP_EXPR})=? AND kind=0`,
        values: cat === -1 ? [sg] : [cat, sg],
      });
    }
  }
  return { ranges, outerExtra: outerScopeWhere(filter, { category: true, style: true }) };
}

export function cropRangePageQuery(
  range: CropRange,
  layers: LayerFilter,
  filter: QueryFilter,
  stateMode: 'all' | 'open' | 'attention',
  outerExtra: { sql: string; values: (number | string)[] },
  cursor: { shuffle: number; id: number } | null,
  scanBudget: number,
  limit: number,
): { sql: string; values: (number | string)[] } {
  const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
  const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
  // Covering-index prefilters (`quiz`, `char` are indexed in `crop_deal_style`, `crop_book_style`,
  // and `crop_listing_style`) skip non-matching rows without touching `crops`, `reviews`, or `current_claims`.
  // - `fm=has`: fast-paths `char IS NOT NULL`, while explicit `has_form` claims on unlabelled crops are merged via `explicitFormClaimsQuery`.
  // - `g=none` or `fm=none`: fast-paths `char IS NULL`, while claim-overridden `char IS NOT NULL` crops are merged via `graphemeNoFormClaimsQuery`.
  const indexFilters: string[] = [];
  if (range.index !== 'crop_flagged') {
    if (!filter.withheld && stateMode !== 'attention') indexFilters.push('quiz=1');
    if (layers.g === 'none' || layers.fm === 'none') indexFilters.push('char IS NULL');
    if (layers.fm === 'has') indexFilters.push('char IS NOT NULL');
  }
  const innerExtraSql = indexFilters.length ? ' AND ' + indexFilters.join(' AND ') : '';
  const cursorSql = cursor ? ' AND (shuffle,id)>(?,?)' : '';
  const cursorValues = cursor ? [cursor.shuffle, cursor.id] : [];
  const layerSql = layerCondition(layers);
  const sql = `SELECT k.id AS id, k.shuffle AS shuffle FROM (
  SELECT id, shuffle, cut, char, family, state, quiz, category, book, style
  FROM crops INDEXED BY ${range.index}
  WHERE ${range.where}${innerExtraSql}${cursorSql}
  ORDER BY shuffle, id
  LIMIT ?
) k
LEFT JOIN reviews r ON r.crop=k.id
WHERE 1 ${withheldClause} ${stateClause}${outerExtra.sql}
  AND (${layerSql})
LIMIT ?`;
  return { sql, values: [...range.values, ...cursorValues, scanBudget, ...outerExtra.values, limit] };
}

/** Unassigned crops (`family IS NOT NULL AND char IS NULL`) read via the dedicated partial index `crop_family`. */
export function unassignedFamilyQuery(
  layers: LayerFilter,
  filter: QueryFilter,
  stateMode: 'all' | 'open' | 'attention',
  cursor: { shuffle: number; id: number } | null,
  scanBudget: number,
  limit: number,
): { sql: string; values: (number | string)[] } {
  const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
  const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
  const innerClauses: string[] = ['family IS NOT NULL', 'char IS NULL', 'kind<2'];
  const innerValues: (number | string)[] = [];
  if (!filter.withheld && stateMode !== 'attention') innerClauses.push('quiz=1');
  if (filter.books) {
    if (filter.books.size === 1) { innerClauses.push('book=?'); innerValues.push([...filter.books][0]); }
    else { innerClauses.push('book IN (SELECT value FROM json_each(?))'); innerValues.push(JSON.stringify([...filter.books])); }
  }
  if (cursor) {
    innerClauses.push('(shuffle,id)>(?,?)');
    innerValues.push(cursor.shuffle, cursor.id);
  }
  const outerExtra = outerScopeWhere(filter, { book: true });
  const layerSql = layerCondition(layers);
  const sql = `SELECT k.id AS id, k.shuffle AS shuffle FROM (
  SELECT id, shuffle, cut, char, family, state, quiz, category, book, style
  FROM crops INDEXED BY crop_family
  WHERE ${innerClauses.join(' AND ')}
  LIMIT ?
) k
LEFT JOIN reviews r ON r.crop=k.id
WHERE 1 ${withheldClause} ${stateClause}${outerExtra.sql}
  AND (${layerSql})
LIMIT ?`;
  return { sql, values: [...innerValues, scanBudget, ...outerExtra.values, limit] };
}

/** Claim-backed crops without a form (`has_grapheme` without `has_form`, or `built_as`/`has_form` overriding `char`). */
export function graphemeNoFormClaimsQuery(
  layers: LayerFilter,
  filter: QueryFilter,
  stateMode: 'all' | 'open' | 'attention',
  cursor: { shuffle: number; id: number } | null,
  limit: number,
): { sql: string; values: (number | string)[] } {
  const extra = extraWhere(filter);
  const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
  const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
  const cursorSql = cursor ? ' AND (k.shuffle,k.id)>(?,?)' : '';
  const cursorValues = cursor ? [cursor.shuffle, cursor.id] : [];
  const layerSql = layerCondition(layers);
  const sql = `SELECT DISTINCT k.id AS id, k.shuffle AS shuffle FROM current_claims c0
  CROSS JOIN crops k ON k.id=c0.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE c0.scope='' AND c0.slot='' AND c0.predicate IN ('has_grapheme','built_as','has_form')
    AND c0.status IN ${FILING}
    AND c0.cut=${effCut}
    AND k.kind<2 ${withheldClause} ${stateClause}${cursorSql}
    AND (${layerSql})${extra.sql}
  ORDER BY k.shuffle, k.id LIMIT ?`;
  return { sql, values: [...cursorValues, ...extra.values, limit] };
}

/** Explicit `has_form` claims merged with `fm=has` crop-driven scans so unreviewed/unlabelled form-claimed crops are never missed. */
export function explicitFormClaimsQuery(
  layers: LayerFilter,
  filter: QueryFilter,
  stateMode: 'all' | 'open' | 'attention',
  cursor: { shuffle: number; id: number } | null,
  limit: number,
): { sql: string; values: (number | string)[] } {
  const extra = extraWhere(filter);
  const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
  const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
  const cursorSql = cursor ? ' AND (k.shuffle,k.id)>(?,?)' : '';
  const cursorValues = cursor ? [cursor.shuffle, cursor.id] : [];
  const layerSql = layerCondition(layers);
  const sql = `SELECT DISTINCT k.id AS id, k.shuffle AS shuffle FROM current_claims c0
  CROSS JOIN crops k ON k.id=c0.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE c0.scope='' AND c0.slot='' AND c0.predicate='has_form'
    AND c0.status IN ('asserted','accepted','adjudicated','disputed')
    AND c0.cut=${effCut}
    AND k.kind<2 ${withheldClause} ${stateClause}${cursorSql}
    AND (${layerSql})${extra.sql}
  ORDER BY k.shuffle, k.id LIMIT ?`;
  return { sql, values: [...cursorValues, ...extra.values, limit] };
}

export function layerFilterPageQuery(
  layers: LayerFilter,
  filter: QueryFilter,
  stateMode: 'all' | 'open' | 'attention',
  afterId: number,
): { sql: string; values: (number | string)[]; drivenByClaims: boolean } {
  const extra = extraWhere(filter);
  const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
  const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
  const layerSql = layerCondition(layers);
  const driver = claimDriver(layers);

  if (driver) {
    const sql = `SELECT DISTINCT c0.crop AS id FROM current_claims c0
  CROSS JOIN crops k ON k.id=c0.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE c0.scope='' AND c0.slot='' AND c0.status IN ${FILING}
    AND c0.cut=${effCut} AND (${driver.where})
    AND k.kind<2 ${withheldClause} ${stateClause}
    AND k.id>?
    AND (${layerSql})${extra.sql}
  ORDER BY id LIMIT ?`;
    return { sql, values: [afterId, ...extra.values], drivenByClaims: true };
  }

  // Fallback helper for tests inspecting claim vs crop mode; production uses `cropRangePageQuery`.
  const { ranges, outerExtra } = cropRanges(layers, filter, stateMode, [-1]);
  const first = ranges[0] ?? { index: 'crop_listing_style' as const, where: 'category IS NULL AND (CASE WHEN style BETWEEN 0 AND 1 THEN 0 WHEN style BETWEEN 2 AND 3 THEN 1 ELSE 2 END)=? AND kind=0', values: [0] };
  const q = cropRangePageQuery(first, layers, filter, stateMode, outerExtra, null, TOTAL_SCAN_BUDGET, 61);
  return { sql: q.sql, values: q.values, drivenByClaims: false };
}

export function layerFilterCountQuery(
  layers: LayerFilter,
  filter: QueryFilter,
  stateMode: 'all' | 'open' | 'attention',
): { sql: string; values: (number | string)[] } {
  const extra = extraWhere(filter);
  const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
  const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
  const layerSql = layerCondition(layers);
  const driver = claimDriver(layers);

  if (driver) {
    const sql = `SELECT count(*) AS n FROM (
  SELECT DISTINCT c0.crop AS id FROM current_claims c0
  CROSS JOIN crops k ON k.id=c0.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE c0.scope='' AND c0.slot='' AND c0.status IN ${FILING}
    AND c0.cut=${effCut} AND (${driver.where})
    AND k.kind<2 ${withheldClause} ${stateClause}
    AND (${layerSql})${extra.sql}
  LIMIT ${COUNT_CAP + 1}
)`;
    return { sql, values: [...extra.values] };
  }

  return { sql: 'SELECT 0 AS n', values: [] };
}

function parseLayerParam(q: URLSearchParams, name: string): LayerState | null {
  const raw = q.get(name);
  if (!raw) return null;
  if (!isLayerState(raw)) throw new Problem(422, `Invalid ${name} filter.`);
  return raw;
}

/** A page of crops matching composable grapheme/structure/form layer filters, shaped as a catalogue listing. */
export async function layerFilterListing(env: Env, ctx: ExecutionContext, url: URL): Promise<Json> {
  const q = url.searchParams;
  const layers: LayerFilter = {
    g: parseLayerParam(q, 'g'),
    st: parseLayerParam(q, 'st'),
    fm: parseLayerParam(q, 'fm'),
  };
  if (!layers.g && !layers.st && !layers.fm) throw new Problem(422, 'At least one layer filter (g, st, fm) is required.');
  const limit = integer(q, 'limit', 60, 96);
  const cursor = parseCursor(q.get('cursor'));
  const rawState = q.get('state') || 'all';
  const stateMode: 'all' | 'open' | 'attention' =
    rawState === 'attention' || rawState === 'flagged' ? 'attention'
    : rawState === 'open' ? 'open'
    : 'all';
  const filter = await resolveScopeFilter(env, q, false);
  const driver = claimDriver(layers);

  let total = 0;
  let capped = false;
  let more = false;
  let ids: number[] = [];
  let nextCursor: string | null = null;

  if (driver) {
    const afterId = cursor?.kind === 'id' ? cursor.id : 0;
    const countQ = layerFilterCountQuery(layers, filter, stateMode);
    const rawCount = (await env.ATLAS.prepare(countQ.sql).bind(...countQ.values).first<{ n: number }>())?.n ?? 0;
    capped = rawCount > COUNT_CAP;
    total = capped ? COUNT_CAP : rawCount;

    const pageQ = layerFilterPageQuery(layers, filter, stateMode, afterId);
    const rows = (await env.ATLAS.prepare(pageQ.sql).bind(...pageQ.values, limit + 1).all<{ id: number }>()).results.map(row => row.id);
    more = rows.length > limit;
    ids = rows.slice(0, limit);
    nextCursor = more && ids.length ? String(ids[ids.length - 1]) : null;
  } else {
    const shuffleCursor = cursor?.kind === 'shuffle' ? { shuffle: cursor.shuffle, id: cursor.id } : null;
    let categories: number[] = [];
    if (!filter.chars && !filter.books && filter.category == null && stateMode !== 'attention') {
      let names = await codeNames(env);
      const readCategories = (m: Map<string, string>) => [...m.keys()]
        .filter(k => k.startsWith('category:'))
        .map(k => Number(k.slice(9)))
        .filter(Number.isFinite)
        .sort((a, b) => a - b);
      categories = readCategories(names);
      if (!categories.length) {
        names = await codeNames(env, true);
        categories = readCategories(names);
      }
    }
    const stmts: ReturnType<Env['ATLAS']['prepare']>[] = [];
    if (layers.g === 'has' && layers.fm === 'none') {
      // Unassigned crops (`family IS NOT NULL AND char IS NULL`) via partial index `crop_family`
      // plus claim-backed `has_grapheme` / structure-overridden crops via `current_claims`.
      const uq = unassignedFamilyQuery(layers, filter, stateMode, shuffleCursor, TOTAL_SCAN_BUDGET, limit + 1);
      stmts.push(env.ATLAS.prepare(uq.sql).bind(...uq.values));
      const cq = graphemeNoFormClaimsQuery(layers, filter, stateMode, shuffleCursor, limit + 1);
      stmts.push(env.ATLAS.prepare(cq.sql).bind(...cq.values));
    } else {
      const { ranges, outerExtra } = cropRanges(layers, filter, stateMode, categories);
      if (ranges.length) {
        const scanBudget = Math.max(100, Math.min(2000, Math.floor(TOTAL_SCAN_BUDGET / ranges.length)));
        for (const range of ranges) {
          const rq = cropRangePageQuery(range, layers, filter, stateMode, outerExtra, shuffleCursor, scanBudget, limit + 1);
          stmts.push(env.ATLAS.prepare(rq.sql).bind(...rq.values));
        }
      }
      if (layers.fm === 'has') {
        const eq = explicitFormClaimsQuery(layers, filter, stateMode, shuffleCursor, limit + 1);
        stmts.push(env.ATLAS.prepare(eq.sql).bind(...eq.values));
      } else if (layers.fm === 'none' && layers.g !== 'none') {
        const cq = graphemeNoFormClaimsQuery(layers, filter, stateMode, shuffleCursor, limit + 1);
        stmts.push(env.ATLAS.prepare(cq.sql).bind(...cq.values));
      }
    }
    if (stmts.length) {
      const results = await env.ATLAS.batch<{ id: number; shuffle: number }>(stmts);
      const seen = new Set<number>();
      const merged: { id: number; shuffle: number }[] = [];
      for (const r of results) {
        for (const row of r.results) {
          if (!seen.has(row.id)) {
            seen.add(row.id);
            merged.push(row);
          }
        }
      }
      merged.sort((a, b) => a.shuffle - b.shuffle || a.id - b.id);
      more = merged.length > limit;
      const page = merged.slice(0, limit);
      ids = page.map(r => r.id);
      nextCursor = more && page.length ? `s.${page[page.length - 1].shuffle}.${page[page.length - 1].id}` : null;
      total = more ? limit : merged.length;
      capped = more;
    }
  }

  const base = ids.length ? await listingItems(env, ids, { ctx }) : [];
  const slots = ids.length ? await cropSlots(env, ids, ['has_grapheme', 'has_form', 'built_as']) : [];
  const graphemes = cropGraphemesFromSlots(slots.filter(row => row.predicate === 'has_grapheme'));
  const forms = await cropFormsFromSlots(env, slots.filter(row => row.predicate === 'has_form'));
  const structures = await cropStructuresFromSlots(env, slots.filter(row => row.predicate === 'built_as'));
  const byId = new Map(ids.map(id => [publicId(id), id]));
  const items = base.map(item => {
    const id = byId.get(item.id);
    return {
      ...item,
      grapheme_claim: id === undefined ? null : graphemes.get(id) ?? null,
      form: id === undefined ? null : forms.get(id) ?? null,
      structure: id === undefined ? null : structures.get(id) ?? null,
      shape_order: null,
      suspect: null,
    };
  });
  return {
    total, total_capped: capped, next: nextCursor, has_more: more, available: total,
    counts: {}, purpose: 'browse', production: 'all', review_limit: ROUND_MAX,
    review_epoch: await siteValue(env, 'review_epoch') || 0, query: null, categories: [], documents: [],
    reported_count: 0, withheld_count: null,
    style_groups: STYLE_NAMES, styles: null, styles_reviewed: null, styles_flagged: null,
    items, listed_state: stateMode, layers,
  };
}
