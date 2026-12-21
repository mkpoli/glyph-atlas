// Crops whose grapheme, structure or form the claim ledger marks as unknown. Each layer holds the
// crops of its own standing claim: `has_grapheme = unresolved`, `built_as = unresolved`, and a form
// not recorded (a named structure alone, or a form state `unresolved` / `unreadable`). The lists are
// read in crop id order, a page at a time, with each crop's claims attached for the Explore view.
import { publicId } from '../atlas3';
import { STYLE_NAMES } from '../atlas3Gallery';
import { listingItems } from '../atlas3Listing';
import { catalogueVersion } from '../atlas3Stamps';
import { cropFormsFromSlots, cropGraphemesFromSlots, cropSlots, cropStructuresFromSlots } from '../cropPanels';
import { Problem } from '../busy';
import { integer } from '../input';
import { ROUND_MAX } from '../rounds';
import { siteValue } from './browse';

type Json = any;
export type UnknownLayer = 'grapheme' | 'structure' | 'form';
export const UNKNOWN_LAYERS: UnknownLayer[] = ['grapheme', 'structure', 'form'];
export const isUnknownLayer = (value: string | null | undefined): value is UnknownLayer =>
  value === 'grapheme' || value === 'structure' || value === 'form';

const FILING = "('asserted','accepted','adjudicated')";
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
type QueryFilter = { withheld: boolean; open: boolean };
const FROM = (layer: UnknownLayer, filter: QueryFilter) => `FROM current_claims c
  JOIN crops k ON k.id=c.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE c.scope='' AND c.slot='' AND c.status IN ${FILING}
    AND c.cut=k.cut+(r.x IS NOT NULL) AND k.kind<2
    ${filter.withheld ? '' : 'AND k.quiz=1'}
    ${filter.open ? 'AND k.state IN (0,3)' : ''}
    AND (${CONDITION[layer]})`;

export const unknownCountQuery = (layer: UnknownLayer, filter: QueryFilter = { withheld: true, open: false }) =>
  `SELECT count(DISTINCT c.crop) AS n ${FROM(layer, filter)}`;
export const unknownPageQuery = (layer: UnknownLayer, filter: QueryFilter) =>
  `SELECT DISTINCT c.crop AS id ${FROM(layer, filter)} ORDER BY id LIMIT ? OFFSET ?`;

const UNKNOWN_COUNTS_TTL = 300;

/** How many crops each unknown layer holds, edge-cached by catalogue version. */
export async function unknownCounts(env: Env, ctx?: ExecutionContext, origin?: string): Promise<Record<UnknownLayer, number>> {
  const cache = ctx && origin && typeof caches !== 'undefined' ? caches.default : null;
  const key = cache ? new Request(`${origin}/_unknown_counts?v=${encodeURIComponent(await catalogueVersion(env))}`) : null;
  if (cache && key) {
    const cached = await cache.match(key).then(r => r ? r.json() as Promise<Record<UnknownLayer, number>> : null).catch(() => null);
    if (cached) return cached;
  }
  const [grapheme, structure, form] = await Promise.all(UNKNOWN_LAYERS.map(layer =>
    env.ATLAS.prepare(unknownCountQuery(layer)).first<{ n: number }>()));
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
  const open = q.get('state') === 'open', withheld = q.get('withheld') === 'show', filter = { open, withheld };
  const count = async (filters: QueryFilter) => (await env.ATLAS.prepare(unknownCountQuery(layer, filters)).first<{ n: number }>())?.n ?? 0;
  const total = await count(filter);
  const available = open ? await count({ ...filter, open: false }) : total;
  const reviewed = open ? available - total : null;
  const withheldCount = withheld ? null : await count({ ...filter, withheld: true }) - total;
  const rows = (await env.ATLAS.prepare(unknownPageQuery(layer, filter)).bind(limit + 1, offset).all<{ id: number }>()).results.map(row => row.id);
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
    style_groups: STYLE_NAMES, styles: null, styles_reviewed: null, styles_flagged: null,
    items, listed_state: open ? 'open' : 'all', unknown: layer };
}
