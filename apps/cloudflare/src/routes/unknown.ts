// Crops whose grapheme, structure or form the claim ledger marks as unknown. Each layer holds the
// crops of its own standing claim: `has_grapheme = unresolved`, `built_as = unresolved`, and a form
// not recorded (a named structure alone, or a form state `unresolved` / `unreadable`). The lists are
// read in crop id order, a page at a time, with each crop's claims attached for the Explore view.
import { codeNames, publicId } from '../atlas3';
import { FINE_STYLE_NAMES, styleLookup, type StyleGroup } from '../atlas3Gallery';
import { listingItems } from '../atlas3Listing';
import { catalogueVersion } from '../atlas3Stamps';
import { isSeal } from '../category';
import { cropFormsFromSlots, cropGraphemesFromSlots, cropSlots, cropStructuresFromSlots } from '../cropPanels';
import { Problem } from '../busy';
import { compose, graphemeKey, graphemeText, integer, literal, text } from '../input';
import { ROUND_MAX } from '../rounds';
import { familyQuery, fineStyleGroups, fineStylesParam, graphemeQuery, parseGroupParam, resolveBookIds, siteValue } from './browse';

type Json = any;
export type UnknownLayer = 'grapheme' | 'structure' | 'form';
export const UNKNOWN_LAYERS: UnknownLayer[] = ['grapheme', 'structure', 'form'];
export const isUnknownLayer = (value: string | null | undefined): value is UnknownLayer =>
  value === 'grapheme' || value === 'structure' || value === 'form';

const FILING = "('asserted','accepted','adjudicated')";
const STYLE_GROUP_INDEX: Record<StyleGroup, number> = { cursive: 0, unassessed: 1, formal: 2 };
const K_STYLE_GROUP_EXPR = 'CASE WHEN k.style BETWEEN 0 AND 1 THEN 0 WHEN k.style BETWEEN 2 AND 3 THEN 1 ELSE 2 END';
const valueOf = (column: string) => `json_extract(${column}.value,'$')`;
// A crop has a named form while any non-rejected `has_form` slot names one, including a disputed one.
// A disputed slot keeps its members in its standing claims, as `slotValuesHeld` reads them.
const NAMED_FORM = `EXISTS (SELECT 1 FROM current_claims f
  WHERE f.crop=c.crop AND f.predicate='has_form' AND f.scope='' AND f.slot='' AND f.cut=c.cut
    AND (
      (f.status IN ('asserted','accepted','adjudicated') AND EXISTS (
        SELECT 1 FROM json_each(f.members) m WHERE json_extract(m.value,'$.object') IS NOT NULL))
      OR (f.status='disputed' AND EXISTS (
        SELECT 1 FROM json_each(f.claims) cl, json_each(cl.value,'$.members') m
        WHERE json_extract(cl.value,'$.standing')=1 AND json_extract(m.value,'$.object') IS NOT NULL))
    ))`;
const CONDITION: Record<UnknownLayer, string> = {
  grapheme: `c.predicate='has_grapheme' AND c.object IS NULL AND ${valueOf('c')}='unresolved'`,
  structure: `c.predicate='built_as' AND c.object IS NULL AND ${valueOf('c')}='unresolved' AND NOT ${NAMED_FORM}`,
  form: `((c.predicate='built_as' AND c.object IS NOT NULL AND NOT ${NAMED_FORM})
    OR (c.predicate='has_form' AND c.object IS NULL AND ${valueOf('c')} IN ('unresolved','unreadable')))`,
};
export type QueryFilter = {
  withheld: boolean;
  open: boolean;
  books?: Set<number> | null;
  category?: number | null;
  categories?: number[] | null;
  excludeCategory?: number | null;
  styleIndices?: number[] | null;
  styleCodes?: number[] | null;
  chars?: Set<number> | null;
};

export function extraWhere(filter: QueryFilter): { sql: string; values: (number | string)[] } {
  const clauses: string[] = [], values: (number | string)[] = [];
  if (filter.books) {
    if (filter.books.size === 1) { clauses.push('k.book=?'); values.push([...filter.books][0]); }
    else { clauses.push('k.book IN (SELECT value FROM json_each(?))'); values.push(JSON.stringify([...filter.books])); }
  }
  if (filter.categories?.length) {
    const hasNull = filter.categories.includes(-1);
    const nonNull = filter.categories.filter(c => c !== -1);
    if (hasNull && nonNull.length) {
      clauses.push(`(k.category IS NULL OR k.category IN (${nonNull.map(() => '?').join(',')}))`);
      values.push(...nonNull);
    } else if (hasNull) {
      clauses.push('k.category IS NULL');
    } else {
      clauses.push(`k.category IN (${nonNull.map(() => '?').join(',')})`);
      values.push(...nonNull);
    }
  } else if (filter.category != null) {
    if (filter.category === -1) clauses.push('k.category IS NULL');
    else { clauses.push('k.category=?'); values.push(filter.category); }
  }
  if (filter.excludeCategory != null) { clauses.push('(k.category IS NULL OR k.category!=?)'); values.push(filter.excludeCategory); }
  if (filter.styleCodes?.length) {
    if (filter.styleCodes.length === 1) { clauses.push('k.style=?'); values.push(filter.styleCodes[0]); }
    else { clauses.push(`k.style IN (${filter.styleCodes.map(() => '?').join(',')})`); values.push(...filter.styleCodes); }
  } else if (filter.styleIndices?.length) {
    if (filter.styleIndices.length === 1) { clauses.push(`(${K_STYLE_GROUP_EXPR})=?`); values.push(filter.styleIndices[0]); }
    else { clauses.push(`(${K_STYLE_GROUP_EXPR}) IN (${filter.styleIndices.map(() => '?').join(',')})`); values.push(...filter.styleIndices); }
  }
  if (filter.chars != null) {
    if (filter.chars.size === 0) clauses.push('0');
    else if (filter.chars.size === 1) { clauses.push('k.char=?'); values.push([...filter.chars][0]); }
    else { clauses.push('k.char IN (SELECT value FROM json_each(?))'); values.push(JSON.stringify([...filter.chars])); }
  }
  return { sql: clauses.length ? ' AND ' + clauses.join(' AND ') : '', values };
}

// CROSS JOIN keeps `current_claims` as the outer table (via `current_claim_state` / `current_claim_object`)
// and looks up `crops` by primary key, so adding book/category/char filters never triggers a `crops` scan.
const FROM = (layer: UnknownLayer, filter: QueryFilter) => {
  const extra = extraWhere(filter);
  return {
    sql: `FROM current_claims c
  CROSS JOIN crops k ON k.id=c.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE c.scope='' AND c.slot='' AND c.status IN ${FILING}
    AND c.cut=k.cut+(r.x IS NOT NULL) AND k.kind<2
    ${filter.withheld ? '' : 'AND k.quiz=1'}
    ${filter.open ? 'AND k.state IN (0,3)' : ''}
    AND (${CONDITION[layer]})${extra.sql}`,
    values: extra.values,
  };
};

export const unknownCountQuery = (layer: UnknownLayer, filter: QueryFilter = { withheld: true, open: false }) =>
  `SELECT count(DISTINCT c.crop) AS n ${FROM(layer, filter).sql}`;
export const unknownPageQuery = (layer: UnknownLayer, filter: QueryFilter) =>
  `SELECT DISTINCT c.crop AS id ${FROM(layer, filter).sql} ORDER BY id LIMIT ? OFFSET ?`;

export async function resolveScopeFilter(env: Env, q: URLSearchParams, defaultWithheld: boolean): Promise<QueryFilter> {
  const open = q.get('state') === 'open';
  const withheldParam = q.get('withheld');
  const withheld = defaultWithheld ? withheldParam !== 'hide' : withheldParam === 'show';
  const documentKey = text(q.get('document'), 1024, 'document');
  const books = documentKey ? await resolveBookIds(env, documentKey) : null;
  const rawGroup = q.get('group') && q.get('group') !== 'all' ? q.get('group')! : null;
  const { groups: groupList, exclude: excludeGroup } = parseGroupParam(rawGroup);
  const fineStyles = fineStylesParam(q);
  const styles = fineStyleGroups(fineStyles);
  let category: number | null = null, categories: number[] | null = null, excludeCategory: number | null = null;
  let styleCodes: number[] | null = null;
  if (groupList || excludeGroup || fineStyles) {
    const names = await codeNames(env);
    const code = (key: string) => {
      for (const [k, v] of names) if (v === key && k.startsWith('category:')) return Number(k.slice(9));
      return null;
    };
    if (groupList) {
      const resolved = groupList.map(g => g === 'other' ? -1 : (code(g) ?? -2));
      if (resolved.length === 1) category = resolved[0];
      else categories = resolved;
    }
    if (excludeGroup) excludeCategory = code(excludeGroup);
    if (fineStyles) styleCodes = styleLookup(names).codesOf(fineStyles);
  }
  const styleIndices = styles ? [...styles].map(g => STYLE_GROUP_INDEX[g]) : null;
  const grapheme = graphemeKey(q.get('grapheme'));
  const searched = q.get('q') ? literal(q.get('q')!) : null;
  let chars: Set<number> | null = null;
  const narrow = (ids: Iterable<number>) => {
    const next = new Set(ids);
    chars = chars === null ? next : new Set([...chars].filter(id => next.has(id)));
  };
  if (grapheme) {
    const own = compose(graphemeText(grapheme));
    const rows = (await env.ATLAS.prepare(familyQuery()).bind(own).all<{ own: number; head: number; text: string; member: number | null }>()).results;
    if (rows.length && rows[0].own !== rows[0].head && isSeal(own)) narrow([rows[0].own]);
    else narrow(rows.flatMap(row => [row.head, row.member ?? row.head]));
  }
  if (searched) {
    const row = await env.ATLAS.prepare(graphemeQuery()).bind(searched).first<{ id: number }>();
    narrow(row ? [row.id] : []);
  }
  return { open, withheld, books, category, categories, excludeCategory, styleIndices, styleCodes, chars };
}

const UNKNOWN_COUNTS_TTL = 300;
const COUNT_FILTER_KEYS = ['document', 'group', 'style', 'q', 'grapheme', 'state', 'withheld'] as const;

/** How many crops each unknown layer holds, edge-cached by catalogue version (and active filters when scoped). */
export async function unknownCounts(env: Env, ctx?: ExecutionContext, origin?: string, url?: URL): Promise<Record<UnknownLayer, number>> {
  const q = url?.searchParams ?? new URLSearchParams();
  const filterParams = new URLSearchParams(
    COUNT_FILTER_KEYS.map(k => [k, q.get(k) ?? ''] as const).filter(([, v]) => v !== ''),
  );
  const cache = ctx && origin && typeof caches !== 'undefined' ? caches.default : null;
  const version = cache ? await catalogueVersion(env) : '';
  const suffix = filterParams.size ? `${filterParams.toString()}&v=${encodeURIComponent(version)}` : `v=${encodeURIComponent(version)}`;
  const key = cache ? new Request(`${origin}/_unknown_counts?${suffix}`) : null;
  if (cache && key) {
    const cached = await cache.match(key).then(r => r ? r.json() as Promise<Record<UnknownLayer, number>> : null).catch(() => null);
    if (cached) return cached;
  }
  const filter = filterParams.size ? await resolveScopeFilter(env, q, true) : { withheld: true, open: false };
  const [grapheme, structure, form] = await Promise.all(UNKNOWN_LAYERS.map(layer => {
    const from = FROM(layer, filter);
    return env.ATLAS.prepare(`SELECT count(DISTINCT c.crop) AS n ${from.sql}`).bind(...from.values).first<{ n: number }>();
  }));
  const counts = { grapheme: grapheme?.n ?? 0, structure: structure?.n ?? 0, form: form?.n ?? 0 };
  if (cache && key) {
    ctx!.waitUntil(cache.put(key, Response.json(counts, {
      headers: { 'cache-control': `public, max-age=${UNKNOWN_COUNTS_TTL}` },
    })).catch(() => {}));
  }
  return counts;
}

/** A page of crops in one unknown layer, shaped as a catalogue listing for the Explore view. */
export async function unknownListing(env: Env, ctx: ExecutionContext, url: URL): Promise<Json> {
  const q = url.searchParams, value = q.get('layer');
  if (!isUnknownLayer(value)) throw new Problem(422, 'Invalid unknown layer.');
  const layer = value, limit = integer(q, 'limit', 60, 96), cursor = q.get('cursor');
  let offset = 0;
  if (cursor !== null && cursor !== '') {
    if (!/^\d{1,9}$/.test(cursor)) throw new Problem(422, 'Invalid cursor.');
    offset = Number(cursor);
  }
  const filter = await resolveScopeFilter(env, q, false);
  const { open, withheld } = filter;
  const count = async (filters: QueryFilter) => {
    const from = FROM(layer, filters);
    return (await env.ATLAS.prepare(`SELECT count(DISTINCT c.crop) AS n ${from.sql}`).bind(...from.values).first<{ n: number }>())?.n ?? 0;
  };
  const total = await count(filter);
  const available = open ? await count({ ...filter, open: false }) : total;
  const reviewed = open ? available - total : null;
  const withheldCount = withheld ? null : await count({ ...filter, withheld: true }) - total;
  const pageFrom = FROM(layer, filter);
  const rows = (await env.ATLAS.prepare(`SELECT DISTINCT c.crop AS id ${pageFrom.sql} ORDER BY id LIMIT ? OFFSET ?`)
    .bind(...pageFrom.values, limit + 1, offset).all<{ id: number }>()).results.map(row => row.id);
  const more = rows.length > limit, ids = rows.slice(0, limit);
  const base = ids.length ? await listingItems(env, ids, { ctx }) : [];
  const slots = ids.length ? await cropSlots(env, ids, ['has_grapheme', 'has_form', 'built_as']) : [];
  const graphemes = cropGraphemesFromSlots(slots.filter(row => row.predicate === 'has_grapheme'));
  const forms = await cropFormsFromSlots(env, slots.filter(row => row.predicate === 'has_form'));
  const structures = await cropStructuresFromSlots(env, slots.filter(row => row.predicate === 'built_as'));
  const byId = new Map(ids.map(id => [publicId(id), id]));
  const items = base.map(item => {
    const id = byId.get(item.id);
    return { ...item, grapheme_claim: id === undefined ? null : graphemes.get(id) ?? null,
      form: id === undefined ? null : forms.get(id) ?? null, structure: id === undefined ? null : structures.get(id) ?? null,
      shape_order: null, suspect: null };
  });
  return { total, next: more ? String(offset + limit) : null, has_more: more, available,
    counts: {}, purpose: 'browse', production: 'all', review_limit: ROUND_MAX,
    review_epoch: await siteValue(env, 'review_epoch') || 0, query: null, categories: [], documents: [],
    reported_count: 0, withheld_count: withheldCount, ...(reviewed === null ? {} : { reviewed_count: reviewed }),
    style_groups: FINE_STYLE_NAMES, styles: null, styles_reviewed: null, styles_flagged: null,
    items, listed_state: open ? 'open' : 'all', unknown: layer };
}
