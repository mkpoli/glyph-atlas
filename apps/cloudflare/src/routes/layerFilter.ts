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
import { FINE_STYLE_NAMES } from '../atlas3Gallery';
import { listingItems } from '../atlas3Listing';
import { cropFormsFromSlots, cropGraphemesFromSlots, cropSlots, cropStructuresFromSlots } from '../cropPanels';
import { Problem } from '../busy';
import { integer } from '../input';
import { ROUND_MAX } from '../rounds';
import { strokesOf } from '../strokes';
import { BOOK_ROWS, STYLE_CODES_BY_GROUP, STYLE_GROUP_EXPR, siteValue } from './browse';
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

// `INDEXED BY current_claim_crop`: with `object IS NOT NULL` the planner otherwise takes `current_claim_object`
// and reads every claim of the predicate for each crop tested.
const HAS_GRAPHEME_CLAIM = `EXISTS (SELECT 1 FROM current_claims c INDEXED BY current_claim_crop
  WHERE c.crop=k.id AND c.predicate='has_grapheme' AND c.scope='' AND c.slot=''
    AND c.status IN ${FILING} AND c.cut=${effCut} AND c.object IS NOT NULL)`;
const UNKNOWN_GRAPHEME_CLAIM = `EXISTS (SELECT 1 FROM current_claims c
  WHERE c.crop=k.id AND c.predicate='has_grapheme' AND c.scope='' AND c.slot=''
    AND c.status IN ${FILING} AND c.cut=${effCut} AND c.object IS NULL AND json_extract(c.value,'$')='unresolved')`;
const NAMED_STRUCTURE_CLAIM = `EXISTS (SELECT 1 FROM current_claims c INDEXED BY current_claim_crop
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

export type LayerOrder = 'random' | 'page' | 'code' | 'strokes' | 'most' | 'fewest';
const CHARACTER_ORDERS = new Set<LayerOrder>(['code', 'strokes', 'most', 'fewest']);

export function parseLayerOrder(raw: string | null, hasBooks: boolean): LayerOrder {
  if (!raw || raw === 'random') return 'random';
  if (raw === 'page') return hasBooks ? 'page' : 'random';
  if (raw === 'code' || raw === 'strokes' || raw === 'most' || raw === 'fewest') return raw;
  return 'random';
}

export type LayerCursor =
  | { kind: 'id'; id: number }
  | { kind: 'page'; id: number }
  | { kind: 'shuffle'; shuffle: number; id: number }
  | { kind: 'offset'; offset: number }
  | { kind: 'code'; text: string; id: number };

export function parseCursor(raw: string | null): LayerCursor | null {
  if (raw === null || raw === '') return null;
  if (/^\d{1,15}$/.test(raw)) return { kind: 'id', id: Number(raw) };
  const pm = /^p\.(\d{1,15})$/.exec(raw);
  if (pm) return { kind: 'page', id: Number(pm[1]) };
  const sm = /^s\.(-?\d{1,20})\.(\d{1,15})$/.exec(raw);
  if (sm) return { kind: 'shuffle', shuffle: Number(sm[1]), id: Number(sm[2]) };
  const om = /^o\.(\d{1,8})$/.exec(raw);
  if (om) return { kind: 'offset', offset: Number(om[1]) };
  const cm = /^c\.([0-9a-f-]+)\.(\d{1,15})$/.exec(raw);
  if (cm) {
    const pts = cm[1].split('-').map(h => parseInt(h, 16));
    if (pts.every(p => Number.isInteger(p) && p >= 0 && p <= 0x10ffff)) {
      return { kind: 'code', text: String.fromCodePoint(...pts), id: Number(cm[2]) };
    }
  }
  throw new Problem(422, 'Invalid cursor.');
}

function comparePoints(a: string, b: string): number {
  const pa = [...a].map(c => c.codePointAt(0)!);
  const pb = [...b].map(c => c.codePointAt(0)!);
  const len = Math.min(pa.length, pb.length);
  for (let i = 0; i < len; i++) if (pa[i] !== pb[i]) return pa[i] - pb[i];
  return pa.length - pb.length;
}

const encodeCodeCursor = (text: string, id: number) =>
  `c.${[...text].map(c => c.codePointAt(0)!.toString(16)).join('-')}.${id}`;

const PAGE_SHIFT = 16777216; // 2^24: `cropId(page, slot) = page * 2^24 + slot`

const PAGE_WALK = 2048; // book pages one `order=page` request looks through before it answers with a cursor

/** Pages in id order, joined into runs of consecutive ids of one book: each run is one primary-key range. */
export function pageRuns(pages: { id: number; book: number }[]): { book: number; from: number; to: number }[] {
  const runs: { book: number; from: number; to: number }[] = [];
  for (const { id, book } of pages) {
    const last = runs[runs.length - 1];
    if (last && last.book === book && last.to + 1 === id) last.to = id;
    else runs.push({ book, from: id, to: id });
  }
  return runs;
}

/** Book-page PK range query (`id >= page*2^24 AND id < (page+1)*2^24`) for `order=page` in `/atlas/filter`.
 * `NOT INDEXED` leaves the primary key only: with `char IS NULL` (`g=none`) the planner otherwise reads every
 * crop without a character on the site, once per page. */
export function pageOrderRangeQuery(
  layers: LayerFilter,
  filter: QueryFilter,
  stateMode: 'all' | 'open' | 'attention',
  book: number,
  pageStart: number,
  pageEnd: number,
  afterId: number,
  limit: number,
): { sql: string; values: (number | string)[] } {
  const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
  const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
  const outerExtra = outerScopeWhere(filter, { book: true });
  const layerSql = layerCondition(layers);
  const lo = Math.max(pageStart, afterId + 1);
  const sql = `SELECT k.id AS id FROM crops k NOT INDEXED
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE k.id>=? AND k.id<? AND +k.book=? AND k.kind<2 ${withheldClause} ${stateClause}${outerExtra.sql}
    AND (${layerSql})
  ORDER BY k.id LIMIT ?`;
  return { sql, values: [lo, pageEnd, book, ...outerExtra.values, limit] };
}

export type CropRange = {
  index: 'crop_deal_style' | 'crop_char' | 'crop_book_style' | 'crop_flagged' | 'crop_listing_style';
  where: string;
  values: (number | string)[];
};

function outerScopeWhere(filter: QueryFilter, handled: { book?: boolean; category?: boolean; style?: boolean; char?: boolean }): { sql: string; values: (number | string)[] } {
  const clauses: string[] = [], values: (number | string)[] = [];
  if (!handled.book && filter.books) {
    if (filter.books.size === 1) { clauses.push('k.book=?'); values.push([...filter.books][0]); }
    else { clauses.push('k.book IN (SELECT value FROM json_each(?))'); values.push(JSON.stringify([...filter.books])); }
  }
  if (!handled.category && filter.categories?.length) {
    const hasNull = filter.categories.includes(-1);
    const nonNull = filter.categories.filter(c => c !== -1);
    if (hasNull && nonNull.length) { clauses.push(`(k.category IS NULL OR k.category IN (${nonNull.map(() => '?').join(',')}))`); values.push(...nonNull); }
    else if (hasNull) clauses.push('k.category IS NULL');
    else { clauses.push(`k.category IN (${nonNull.map(() => '?').join(',')})`); values.push(...nonNull); }
  } else if (!handled.category && filter.category != null) {
    if (filter.category === -1) clauses.push('k.category IS NULL');
    else { clauses.push('k.category=?'); values.push(filter.category); }
  }
  if (!handled.category && filter.excludeCategory != null) { clauses.push('(k.category IS NULL OR k.category!=?)'); values.push(filter.excludeCategory); }
  if (filter.styleCodes?.length) {
    if (filter.styleCodes.length === 1) { clauses.push('k.style=?'); values.push(filter.styleCodes[0]); }
    else { clauses.push(`k.style IN (${filter.styleCodes.map(() => '?').join(',')})`); values.push(...filter.styleCodes); }
  } else if (!handled.style && filter.styleIndices?.length) {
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
      for (const sg of groups) {
        ranges.push({
          index: 'crop_deal_style',
          where: `char=? AND char IS NOT NULL AND kind=0 AND kind<2 AND (${STYLE_GROUP_EXPR})=?`,
          values: [char, sg],
        });
      }
      const corpusCodes = filter.styleCodes?.length
        ? [...filter.styleCodes].sort((a, b) => a - b)
        : groups.flatMap(sg => STYLE_CODES_BY_GROUP[sg] ?? []);
      for (const code of corpusCodes) {
        ranges.push(code === null
          ? { index: 'crop_char', where: 'char=? AND kind=1 AND kind<2 AND style IS NULL', values: [char] }
          : { index: 'crop_char', where: 'char=? AND kind=1 AND kind<2 AND style=?', values: [char, code] });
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
  const cats = filter.categories?.length
    ? filter.categories
    : filter.category != null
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
    if (stateMode === 'open') indexFilters.push('state IN (0,3)');
    else if (stateMode === 'attention') indexFilters.push('state IN (2,4)');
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
  if (stateMode === 'open') innerClauses.push('state IN (0,3)');
  else if (stateMode === 'attention') innerClauses.push('state IN (2,4)');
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

/** Sort a bounded list of `(id, gid)` candidates in character order (`code`, `strokes`, `most`, `fewest`) and build `heads`. */
async function orderByCharacter(
  env: Env,
  rows: { id: number; gid: number | null }[],
  order: 'code' | 'strokes' | 'most' | 'fewest',
  offset: number,
  limit: number,
): Promise<{ ids: number[]; more: boolean; nextCursor: string | null; total: number; heads: Record<string, [string, number, number | null]> }> {
  const gids = [...new Set(rows.map(r => r.gid).filter((g): g is number => g != null))];
  const texts = new Map<number, string>();
  if (gids.length) {
    const gr = (await env.ATLAS.prepare('SELECT id, text FROM graphemes WHERE id IN (SELECT value FROM json_each(?))')
      .bind(JSON.stringify(gids)).all<{ id: number; text: string }>()).results;
    for (const g of gr) texts.set(g.id, g.text);
  }
  const counts = new Map<string, number>();
  for (const r of rows) {
    const txt = r.gid != null ? texts.get(r.gid) ?? '' : '';
    counts.set(txt, (counts.get(txt) ?? 0) + 1);
  }
  const strokesCache = new Map<string, number | null>();
  const getStrokes = (txt: string) => {
    if (!strokesCache.has(txt)) strokesCache.set(txt, txt ? strokesOf(txt) : null);
    return strokesCache.get(txt)!;
  };
  const ranked = rows.map(r => {
    const txt = r.gid != null ? texts.get(r.gid) ?? '' : '';
    return { id: r.id, text: txt, count: counts.get(txt) ?? 0, strokes: getStrokes(txt) };
  });
  ranked.sort((a, b) => {
    if (!a.text && b.text) return 1;
    if (a.text && !b.text) return -1;
    if (a.text && b.text) {
      if (order === 'strokes') {
        const sa = a.strokes ?? 999999, sb = b.strokes ?? 999999;
        if (sa !== sb) return sa - sb;
      } else if (order === 'most') {
        if (a.count !== b.count) return b.count - a.count;
      } else if (order === 'fewest') {
        if (a.count !== b.count) return a.count - b.count;
      }
      const cmp = comparePoints(a.text, b.text);
      if (cmp !== 0) return cmp;
    }
    return a.id - b.id;
  });
  const slice = ranked.slice(offset, offset + limit + 1);
  const more = slice.length > limit;
  const page = slice.slice(0, limit);
  const heads: Record<string, [string, number, number | null]> = {};
  for (const r of page) {
    if (r.text && !(r.text in heads)) heads[r.text] = [r.text, r.count, r.strokes];
  }
  return {
    ids: page.map(r => r.id),
    more,
    nextCursor: more ? `o.${offset + page.length}` : null,
    total: ranked.length,
    heads,
  };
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
  const order = parseLayerOrder(q.get('order'), Boolean(filter.books?.size));
  const rawSeed = q.get('seed');
  const seed = rawSeed && /^\d{1,12}$/.test(rawSeed) ? Number(rawSeed) : null;
  const driver = claimDriver(layers);

  let total = 0;
  let capped = false;
  let more = false;
  let ids: number[] = [];
  let nextCursor: string | null = null;
  let heads: Record<string, [string, number, number | null]> | undefined;

  const isCharOrder = CHARACTER_ORDERS.has(order);

  if (driver) {
    const countQ = layerFilterCountQuery(layers, filter, stateMode);
    const rawCount = (await env.ATLAS.prepare(countQ.sql).bind(...countQ.values).first<{ n: number }>())?.n ?? 0;
    capped = rawCount > COUNT_CAP;
    total = capped ? COUNT_CAP : rawCount;

    if (isCharOrder) {
      const offset = cursor?.kind === 'offset' ? cursor.offset : 0;
      const pageQ = layerFilterPageQuery(layers, filter, stateMode, 0);
      const candIds = (await env.ATLAS.prepare(pageQ.sql).bind(...pageQ.values, COUNT_CAP).all<{ id: number }>()).results.map(r => r.id);
      const gidRows = candIds.length
        ? (await env.ATLAS.prepare('SELECT k.id, coalesce(k.char, k.family) AS gid FROM json_each(?) j JOIN crops k ON k.id=j.value')
          .bind(JSON.stringify(candIds)).all<{ id: number; gid: number | null }>()).results
        : [];
      const ordered = await orderByCharacter(env, gidRows, order as 'code' | 'strokes' | 'most' | 'fewest', offset, limit);
      ids = ordered.ids;
      more = ordered.more;
      nextCursor = ordered.nextCursor;
      heads = ordered.heads;
    } else {
      const afterId = cursor?.kind === 'id' || cursor?.kind === 'page' ? cursor.id : 0;
      const pageQ = layerFilterPageQuery(layers, filter, stateMode, afterId);
      const rows = (await env.ATLAS.prepare(pageQ.sql).bind(...pageQ.values, limit + 1).all<{ id: number }>()).results.map(row => row.id);
      more = rows.length > limit;
      ids = rows.slice(0, limit);
      nextCursor = more && ids.length ? (order === 'page' ? `p.${ids[ids.length - 1]}` : String(ids[ids.length - 1])) : null;
    }
  } else if (order === 'page' && filter.books?.size) {
    const afterId = cursor?.kind === 'page' || cursor?.kind === 'id' ? cursor.id : 0;
    if (layers.g === 'has' && layers.fm === 'none') {
      const uq = unassignedFamilyQuery(layers, filter, stateMode, null, TOTAL_SCAN_BUDGET, TOTAL_SCAN_BUDGET);
      const cq = graphemeNoFormClaimsQuery(layers, filter, stateMode, null, TOTAL_SCAN_BUDGET);
      const results = await env.ATLAS.batch<{ id: number; shuffle: number }>([
        env.ATLAS.prepare(uq.sql).bind(...uq.values),
        env.ATLAS.prepare(cq.sql).bind(...cq.values),
      ]);
      const seen = new Set<number>();
      const merged: number[] = [];
      for (const r of results) for (const row of r.results) if (row.id > afterId && !seen.has(row.id)) { seen.add(row.id); merged.push(row.id); }
      merged.sort((a, b) => a - b);
      more = merged.length > limit;
      ids = merged.slice(0, limit);
      nextCursor = more && ids.length ? `p.${ids[ids.length - 1]}` : null;
      total = more ? limit : merged.length;
      capped = more;
    } else {
      const books = [...filter.books].sort((a, b) => a - b);
      let fromPage = afterId > 0 ? Math.floor(afterId / PAGE_SHIFT) : 0;
      let left = PAGE_WALK, window = 64, ended = false;
      const collected: number[] = [];
      while (!ended && left > 0 && collected.length <= limit) {
        const take = Math.min(window, left);
        const pages = (await env.ATLAS.prepare(
          books.length === 1
            ? 'SELECT id, book FROM pages WHERE book=? AND id>=? ORDER BY id LIMIT ?'
            : 'SELECT id, book FROM pages WHERE book IN (SELECT value FROM json_each(?)) AND id>=? ORDER BY id LIMIT ?',
        ).bind(books.length === 1 ? books[0] : JSON.stringify(books), fromPage, take).all<{ id: number; book: number }>()).results;
        ended = pages.length < take;
        left -= take;
        window = PAGE_WALK;
        if (!pages.length) break;
        fromPage = pages[pages.length - 1].id + 1;
        const runs = pageRuns(pages);
        for (let i = 0; i < runs.length && collected.length <= limit; i += 16) {
          const need = limit + 1 - collected.length;
          const res = await env.ATLAS.batch<{ id: number }>(runs.slice(i, i + 16).map(run => {
            const pq = pageOrderRangeQuery(layers, filter, stateMode, run.book, run.from * PAGE_SHIFT, (run.to + 1) * PAGE_SHIFT, afterId, need);
            return env.ATLAS.prepare(pq.sql).bind(...pq.values);
          }));
          for (const r of res) for (const row of r.results) collected.push(row.id);
        }
      }
      ids = collected.slice(0, limit);
      // A walk that stops at its page bound goes on after the last page it read, however few crops it found.
      more = collected.length > limit || !ended;
      nextCursor = collected.length > limit ? (ids.length ? `p.${ids[ids.length - 1]}` : null) : more ? `p.${fromPage * PAGE_SHIFT - 1}` : null;
      total = ids.length;
      capped = more;
    }
  } else if (isCharOrder) {
    const charOrder = order as 'code' | 'strokes' | 'most' | 'fewest';
    if (charOrder === 'code' && !filter.books?.size && !filter.chars?.size && layers.g !== 'none' && !(layers.g === 'has' && layers.fm === 'none')) {
      // Unscoped Unicode code-point order: walk `graphemes(text)` UNIQUE index directly, then probe `crop_deal_style`.
      const codeCursor = cursor?.kind === 'code' ? cursor : null;
      const startText = codeCursor ? codeCursor.text : '';
      const gRows = (await env.ATLAS.prepare('SELECT id, text FROM graphemes WHERE text>=? ORDER BY text LIMIT 40')
        .bind(startText).all<{ id: number; text: string }>()).results;
      const groups = filter.styleIndices?.length ? filter.styleIndices : [...STYLE_GROUP_INDICES];
      const outerExtra = outerScopeWhere(filter, { char: true, style: true });
      const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
      const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
      const layerSql = layerCondition(layers);
      const stmts = gRows.flatMap(g => groups.map(sg => env.ATLAS.prepare(
        `SELECT k.id AS id, ? AS text FROM (
          SELECT id, shuffle, cut, char, family, state, quiz, category, book, style
          FROM crops INDEXED BY crop_deal_style
          WHERE char=? AND char IS NOT NULL AND kind=0 AND kind<2 AND (${STYLE_GROUP_EXPR})=?${!filter.withheld && stateMode !== 'attention' ? ' AND quiz=1' : ''}${stateMode === 'open' ? ' AND state IN (0,3)' : stateMode === 'attention' ? ' AND state IN (2,4)' : ''}
          ORDER BY shuffle, id LIMIT ?
        ) k
        LEFT JOIN reviews r ON r.crop=k.id
        WHERE 1 ${withheldClause} ${stateClause}${outerExtra.sql} AND (${layerSql})
        LIMIT ?`,
      ).bind(g.text, g.id, sg, Math.max(20, Math.ceil((limit + 1) / groups.length)), ...outerExtra.values, limit + 1)));
      const res = stmts.length ? await env.ATLAS.batch<{ id: number; text: string }>(stmts) : [];
      const seen = new Set<number>();
      const merged: { id: number; text: string }[] = [];
      for (const r of res) {
        for (const row of r.results) {
          if (seen.has(row.id)) continue;
          if (codeCursor && (comparePoints(row.text, codeCursor.text) < 0 || (row.text === codeCursor.text && row.id <= codeCursor.id))) continue;
          seen.add(row.id);
          merged.push(row);
        }
      }
      merged.sort((a, b) => comparePoints(a.text, b.text) || a.id - b.id);
      more = merged.length > limit || gRows.length === 40;
      const page = merged.slice(0, limit);
      ids = page.map(r => r.id);
      heads = {};
      for (const r of page) {
        if (!(r.text in heads)) heads[r.text] = [r.text, null as any, strokesOf(r.text)];
      }
      nextCursor = more && page.length ? encodeCodeCursor(page[page.length - 1].text, page[page.length - 1].id)
        : more && gRows.length ? encodeCodeCursor(gRows[gRows.length - 1].text, Number.MAX_SAFE_INTEGER) : null;
      total = more ? limit : merged.length;
      capped = more;
    } else if (filter.books?.size && layers.g !== 'none' && !(layers.g === 'has' && layers.fm === 'none')) {
      // Book-scoped character order (`code`, `strokes`, `most`, `fewest`): count chars in `crop_book_style`, sort, then fetch top chars via `crop_char_book`.
      const offset = cursor?.kind === 'offset' ? cursor.offset : 0;
      const books = [...filter.books].sort((a, b) => a - b);
      const bookCond = books.length === 1 ? 'book=?' : 'book IN (SELECT value FROM json_each(?))';
      const bookVal = books.length === 1 ? books[0] : JSON.stringify(books);
      const charCounts = (await env.ATLAS.prepare(
        `SELECT char, count(*) AS n FROM (
          SELECT char, quiz, state, category FROM crops INDEXED BY crop_book_style
          WHERE ${bookCond} AND kind<2 LIMIT ${BOOK_ROWS}
        ) WHERE char IS NOT NULL${!filter.withheld && stateMode !== 'attention' ? ' AND quiz=1' : ''}${stateMode === 'open' ? ' AND state IN (0,3)' : stateMode === 'attention' ? ' AND state IN (2,4)' : ''} GROUP BY char`,
      ).bind(bookVal).all<{ char: number; n: number }>()).results;
      const gids = charCounts.map(c => c.char);
      const texts = new Map<number, string>();
      if (gids.length) {
        const gr = (await env.ATLAS.prepare('SELECT id, text FROM graphemes WHERE id IN (SELECT value FROM json_each(?))')
          .bind(JSON.stringify(gids)).all<{ id: number; text: string }>()).results;
        for (const g of gr) texts.set(g.id, g.text);
      }
      const sortedChars = charCounts
        .map(c => ({ char: c.char, n: c.n, text: texts.get(c.char) ?? '', strokes: texts.has(c.char) ? strokesOf(texts.get(c.char)!) : null }))
        .filter(c => c.text)
        .sort((a, b) => {
          if (charOrder === 'strokes') {
            const sa = a.strokes ?? 999999, sb = b.strokes ?? 999999;
            if (sa !== sb) return sa - sb;
          } else if (charOrder === 'most') {
            if (a.n !== b.n) return b.n - a.n;
          } else if (charOrder === 'fewest') {
            if (a.n !== b.n) return a.n - b.n;
          }
          return comparePoints(a.text, b.text) || a.char - b.char;
        });
      // Select enough characters to cover `[offset, offset + limit + 1]`.
      const pickedChars: typeof sortedChars = [];
      let skipped = 0, budget = 0;
      for (const c of sortedChars) {
        if (skipped + c.n <= offset) { skipped += c.n; continue; }
        pickedChars.push(c);
        budget += c.n;
        if (pickedChars.length >= 40 || skipped + budget >= offset + limit + 120) break;
      }
      const outerExtra = outerScopeWhere(filter, { book: true, char: true });
      const stateClause = stateMode === 'attention' ? 'AND k.state IN (2,4)' : stateMode === 'open' ? 'AND k.state IN (0,3)' : '';
      const withheldClause = filter.withheld || stateMode === 'attention' ? '' : 'AND k.quiz=1';
      const layerSql = layerCondition(layers);
      const stmts = pickedChars.flatMap(c => books.map(book => env.ATLAS.prepare(
        `SELECT k.id AS id, ? AS char FROM (
          SELECT id, shuffle, cut, char, family, state, quiz, category, book, style
          FROM crops INDEXED BY crop_char_book
          WHERE char=? AND kind<2 AND book=?${!filter.withheld && stateMode !== 'attention' ? ' AND quiz=1' : ''}${stateMode === 'open' ? ' AND state IN (0,3)' : stateMode === 'attention' ? ' AND state IN (2,4)' : ''}
          LIMIT 200
        ) k
        LEFT JOIN reviews r ON r.crop=k.id
        WHERE 1 ${withheldClause} ${stateClause}${outerExtra.sql} AND (${layerSql})`,
      ).bind(c.char, c.char, book, ...outerExtra.values)));
      const res = stmts.length ? await env.ATLAS.batch<{ id: number; char: number }>(stmts) : [];
      const rankOf = new Map(pickedChars.map((c, idx) => [c.char, idx]));
      const infoOf = new Map(pickedChars.map(c => [c.char, c]));
      const seen = new Set<number>();
      const merged: { id: number; char: number }[] = [];
      for (const r of res) for (const row of r.results) if (!seen.has(row.id)) { seen.add(row.id); merged.push(row); }
      merged.sort((a, b) => (rankOf.get(a.char) ?? 0) - (rankOf.get(b.char) ?? 0) || a.id - b.id);
      const localOffset = Math.max(0, offset - skipped);
      const slice = merged.slice(localOffset, localOffset + limit + 1);
      more = slice.length > limit || pickedChars.length < sortedChars.length;
      const page = slice.slice(0, limit);
      ids = page.map(r => r.id);
      heads = {};
      for (const r of page) {
        const info = infoOf.get(r.char);
        if (info && !(info.text in heads)) heads[info.text] = [info.text, info.n, info.strokes];
      }
      nextCursor = more ? `o.${offset + page.length}` : null;
      total = sortedChars.reduce((acc, c) => acc + c.n, 0);
      capped = total >= BOOK_ROWS;
    } else {
      // Unassigned (`g=has&fm=none`), unlabelled (`g=none`), or unscoped `strokes`/`most`/`fewest`: sort bounded candidates in JS.
      const offset = cursor?.kind === 'offset' ? cursor.offset : 0;
      const stmts: ReturnType<Env['ATLAS']['prepare']>[] = [];
      if (layers.g === 'has' && layers.fm === 'none') {
        const uq = unassignedFamilyQuery(layers, filter, stateMode, null, TOTAL_SCAN_BUDGET, TOTAL_SCAN_BUDGET);
        const cq = graphemeNoFormClaimsQuery(layers, filter, stateMode, null, TOTAL_SCAN_BUDGET);
        stmts.push(env.ATLAS.prepare(uq.sql).bind(...uq.values), env.ATLAS.prepare(cq.sql).bind(...cq.values));
      } else {
        let categories: number[] = [];
        if (!filter.chars && !filter.books && filter.category == null && stateMode !== 'attention') {
          let names = await codeNames(env);
          const readCats = (m: Map<string, string>) => [...m.keys()].filter(k => k.startsWith('category:')).map(k => Number(k.slice(9))).filter(Number.isFinite).sort((a, b) => a - b);
          categories = readCats(names);
          if (!categories.length) categories = readCats(await codeNames(env, true));
        }
        const { ranges, outerExtra } = cropRanges(layers, filter, stateMode, categories);
        const scanBudget = ranges.length ? Math.max(100, Math.min(2000, Math.floor(TOTAL_SCAN_BUDGET / ranges.length))) : 0;
        for (const range of ranges) {
          const rq = cropRangePageQuery(range, layers, filter, stateMode, outerExtra, null, scanBudget, scanBudget);
          stmts.push(env.ATLAS.prepare(rq.sql).bind(...rq.values));
        }
        if (layers.fm === 'has') {
          const eq = explicitFormClaimsQuery(layers, filter, stateMode, null, TOTAL_SCAN_BUDGET);
          stmts.push(env.ATLAS.prepare(eq.sql).bind(...eq.values));
        }
      }
      const res = stmts.length ? await env.ATLAS.batch<{ id: number }>(stmts) : [];
      const candIds = [...new Set(res.flatMap(r => r.results.map(x => x.id)))].slice(0, TOTAL_SCAN_BUDGET);
      const gidRows = candIds.length
        ? (await env.ATLAS.prepare('SELECT k.id, coalesce(k.char, k.family) AS gid FROM json_each(?) j JOIN crops k ON k.id=j.value')
          .bind(JSON.stringify(candIds)).all<{ id: number; gid: number | null }>()).results
        : [];
      const ordered = await orderByCharacter(env, gidRows, charOrder, offset, limit);
      ids = ordered.ids;
      more = ordered.more;
      nextCursor = ordered.nextCursor;
      total = ordered.total;
      capped = candIds.length >= TOTAL_SCAN_BUDGET;
      heads = ordered.heads;
    }
  } else {
    const shuffleCursor = cursor?.kind === 'shuffle'
      ? { shuffle: cursor.shuffle, id: cursor.id }
      : seed != null ? { shuffle: seed, id: 0 } : null;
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
    const runShuffleBatch = async (cur: { shuffle: number; id: number } | null) => {
      const stmts: ReturnType<Env['ATLAS']['prepare']>[] = [];
      if (layers.g === 'has' && layers.fm === 'none') {
        const uq = unassignedFamilyQuery(layers, filter, stateMode, cur, TOTAL_SCAN_BUDGET, limit + 1);
        stmts.push(env.ATLAS.prepare(uq.sql).bind(...uq.values));
        const cq = graphemeNoFormClaimsQuery(layers, filter, stateMode, cur, limit + 1);
        stmts.push(env.ATLAS.prepare(cq.sql).bind(...cq.values));
      } else {
        const { ranges, outerExtra } = cropRanges(layers, filter, stateMode, categories);
        if (ranges.length) {
          const scanBudget = Math.max(100, Math.min(2000, Math.floor(TOTAL_SCAN_BUDGET / ranges.length)));
          for (const range of ranges) {
            const rq = cropRangePageQuery(range, layers, filter, stateMode, outerExtra, cur, scanBudget, limit + 1);
            stmts.push(env.ATLAS.prepare(rq.sql).bind(...rq.values));
          }
        }
        if (layers.fm === 'has') {
          const eq = explicitFormClaimsQuery(layers, filter, stateMode, cur, limit + 1);
          stmts.push(env.ATLAS.prepare(eq.sql).bind(...eq.values));
        } else if (layers.fm === 'none' && layers.g !== 'none') {
          const cq = graphemeNoFormClaimsQuery(layers, filter, stateMode, cur, limit + 1);
          stmts.push(env.ATLAS.prepare(cq.sql).bind(...cq.values));
        }
      }
      if (!stmts.length) return [];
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
      return merged;
    };

    let merged = await runShuffleBatch(shuffleCursor);
    // If starting from a random `seed` yielded fewer than a full page, wrap around from the start.
    if (!cursor && seed != null && merged.length <= limit) {
      const seen = new Set(merged.map(r => r.id));
      const wrapped = await runShuffleBatch(null);
      for (const row of wrapped) if (!seen.has(row.id)) { seen.add(row.id); merged.push(row); }
    }
    more = merged.length > limit;
    const page = merged.slice(0, limit);
    ids = page.map(r => r.id);
    nextCursor = more && page.length ? `s.${page[page.length - 1].shuffle}.${page[page.length - 1].id}` : null;
    total = more ? limit : merged.length;
    capped = more;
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
    style_groups: FINE_STYLE_NAMES, styles: null, styles_reviewed: null, styles_flagged: null,
    items, listed_state: stateMode, layers,
    ...(order !== 'random' ? { order } : {}),
    ...(heads ? { heads } : {}),
  };
}
