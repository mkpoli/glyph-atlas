// Composable three-layer orthographic filter (`/atlas/filter`) over grapheme (`g`), structure (`st`),
// and form (`fm`), each accepting `has`, `none`, or `unknown`, composed with collection scope filters
// (`document`, `group`, `style`, `q`, `grapheme`, `state`, `withheld`).
//
// Query-cost strategy:
// - When any sparse claim-backed state is requested (`g=unknown`, `st=has`, `st=unknown`, `fm=unknown`),
//   drive from `current_claims` (`current_claim_state` / `current_claim_object`) + `CROSS JOIN crops k`
//   by primary key, filtering remaining layers with indexed `current_claim_crop(crop, predicate)` lookups.
// - Otherwise drive from `crops` via keyset pagination (`k.id > ? ORDER BY k.id LIMIT ?`) using existing
//   primary-key / `crop_book` / `crop_char` indexes, with a capped count subquery (`LIMIT 1001`) so
//   broad filters like `g=has` never scan the full crops table.
import { publicId } from '../atlas3';
import { STYLE_NAMES } from '../atlas3Gallery';
import { listingItems } from '../atlas3Listing';
import { cropFormsFromSlots, cropGraphemesFromSlots, cropSlots, cropStructuresFromSlots } from '../cropPanels';
import { Problem } from '../busy';
import { integer } from '../input';
import { ROUND_MAX } from '../rounds';
import { siteValue } from './browse';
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

const HAS_FORM_EXPR = `(${NAMED_FORM_CLAIM} OR (k.char IS NOT NULL AND k.state=1 AND NOT ${NAMED_STRUCTURE_CLAIM} AND NOT ${UNKNOWN_STRUCTURE_CLAIM} AND NOT ${UNKNOWN_FORM_CLAIM}))`;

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

export function parseCursor(raw: string | null): number {
  if (raw === null || raw === '') return 0;
  if (/^\d{1,15}$/.test(raw)) return Number(raw);
  throw new Problem(422, 'Invalid cursor.');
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

  // Crop-driven keyset query: walk `crops` directly by its INTEGER PRIMARY KEY (`k.id > ? ORDER BY k.id LIMIT ?`),
  // so SQLite never picks an unordered secondary index + temp B-tree sort, while each row checks claims via `current_claim_crop`.
  const sql = `SELECT k.id AS id FROM crops k NOT INDEXED
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE k.id>? AND k.kind<2 ${withheldClause} ${stateClause}
    AND (${layerSql})${extra.sql}
  ORDER BY k.id LIMIT ?`;
  return { sql, values: [afterId, ...extra.values], drivenByClaims: false };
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

  const sql = `SELECT count(*) AS n FROM (
  SELECT 1 FROM crops k
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE k.kind<2 ${withheldClause} ${stateClause}
    AND (${layerSql})${extra.sql}
  LIMIT ${COUNT_CAP + 1}
)`;
  return { sql, values: [...extra.values] };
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
  const countQ = layerFilterCountQuery(layers, filter, stateMode);
  const rawCount = (await env.ATLAS.prepare(countQ.sql).bind(...countQ.values).first<{ n: number }>())?.n ?? 0;
  const capped = rawCount > COUNT_CAP;
  const total = capped ? COUNT_CAP : rawCount;

  const pageQ = layerFilterPageQuery(layers, filter, stateMode, cursor);
  const rows = (await env.ATLAS.prepare(pageQ.sql).bind(...pageQ.values, limit + 1).all<{ id: number }>()).results.map(row => row.id);
  const more = rows.length > limit;
  const ids = rows.slice(0, limit);
  const nextCursor = more && ids.length ? String(ids[ids.length - 1]) : null;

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
