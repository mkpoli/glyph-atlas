// Similar crops: the neighbour lists `atlas similar neighbours` computes are published to R2 by
// scripts/publish_similar.sh as gzipped shards, `similar/<revision>/<shard>.json.gz`, where a crop's
// shard is the first `shard_digits` hex digits of the SHA-256 of its id. `similar/current.json`
// names the revision the site reads. New lists use public crop ids. Older lists use source ids,
// resolved through the frozen alias map and checked against each crop's bundle entry. A neighbour
// the site no longer holds is left out.
import { bundle, cropOf, pageOf, publicId, slotOf } from './atlas3';
import { aliasCrops } from './atlas3Aliases';

type Json = Record<string, any>;
export type Neighbour = [string, number];
type Entry = { similar?: Neighbour[]; filed_differently?: Neighbour[] };
type Pointer = { revision: string; shard_digits: number; id_format?: 'public' };
/** Listing items for crops by integer id, in the order asked; a crop that has none is left out. */
export type Items = (env: Env, ids: number[]) => Promise<Json[]>;

// The pointer changes only when a new revision is published; the edge and each isolate reread it after this long.
const POINTER_SECONDS = 300, SHARD_EDGE_SECONDS = 86400, SHARDS_HELD = 32;
const POINTER_EDGE = new Request('https://glyphatlas.org/_similar/current.json');
let pointer: (Pointer & { until: number }) | null = null;
const shards = new Map<string, Record<string, Entry>>();

async function current(env: Env, ctx?: ExecutionContext): Promise<Pointer | null> {
  const clock = Date.now();
  if (pointer && clock < pointer.until) return pointer;
  const hit = typeof caches !== 'undefined' ? await caches.default.match(POINTER_EDGE).catch(() => undefined) : undefined;
  let value: Pointer | null = hit ? await hit.json<Pointer>().catch(() => null) : null;
  let until = clock + POINTER_SECONDS * 1000;
  if (hit && value) {
    const cachedAt = Number(hit.headers.get('x-cached-at'));
    if (Number.isFinite(cachedAt)) until = Math.min(until, cachedAt + POINTER_SECONDS * 1000);
    else {
      const age = Number(hit.headers.get('age'));
      if (Number.isFinite(age) && age > 0) until = Math.min(until, clock + Math.max(0, POINTER_SECONDS * 1000 - age * 1000));
    }
  }
  if (!value) {
    const object = await env.MEDIA.get('similar/current.json');
    if (!object) return null;
    value = await object.json<Pointer>();
    if (typeof caches !== 'undefined') {
      const put = caches.default.put(POINTER_EDGE, Response.json(value, {
        headers: { 'cache-control': `public, max-age=${POINTER_SECONDS}`, 'x-cached-at': String(clock) },
      })).catch(() => {});
      if (ctx) ctx.waitUntil(put); else await put;
    }
  }
  pointer = { ...value, until };
  return pointer;
}

export function resetPointer() {
  pointer = null;
  shards.clear();
  if (typeof caches !== 'undefined' && typeof (caches.default as any).delete === 'function') {
    void (caches.default as any).delete(POINTER_EDGE).catch(() => {});
  }
}

async function readShard(env: Env, key: string, ctx?: ExecutionContext): Promise<Record<string, Entry> | null> {
  if (shards.has(key)) {
    const hit = shards.get(key)!;
    shards.delete(key);
    shards.set(key, hit);
    return hit;
  }
  const edge = new Request(`https://glyphatlas.org/_similar/${key}`);
  let bytes = typeof caches !== 'undefined'
    ? await caches.default.match(edge).then(hit => hit?.arrayBuffer() ?? null).catch(() => null)
    : null;
  if (!bytes) {
    const object = await env.MEDIA.get(key);
    if (!object) return null;
    bytes = await new Response(object.body).arrayBuffer();
    if (typeof caches !== 'undefined') {
      const put = caches.default.put(edge, new Response(bytes, {
        headers: { 'cache-control': `public, max-age=${SHARD_EDGE_SECONDS}, immutable` },
      })).catch(() => {});
      if (ctx) ctx.waitUntil(put); else await put;
    }
  }
  const shard = JSON.parse(await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).text()) as Record<string, Entry>;
  shards.delete(key);
  shards.set(key, shard);
  while (shards.size > SHARDS_HELD) shards.delete(shards.keys().next().value!);
  return shard;
}

export async function shardOf(id: string, digits: number): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(id)));
  return [...digest].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, digits);
}

// A crop's page revision, a primary-key read; the crop's text id is its entry's `id` in that bundle.
export const pageRevQuery = () => 'SELECT rev FROM pages WHERE id=?';

/** The text id a crop had at the cutover, which its neighbour lists are keyed by, or null. */
export async function textIdOf(env: Env, crop: number): Promise<string | null> {
  const row = await env.ATLAS.prepare(pageRevQuery()).bind(pageOf(crop)).first<{ rev: number }>();
  if (!row) return null;
  const entry = (await bundle(env, pageOf(crop), row.rev))?.bySlot.get(slotOf(crop));
  return typeof entry?.id === 'string' ? entry.id : null;
}

/** Neighbour lists use public crop ids, or the original source id for an older publication. */
export async function similarCrops(env: Env, crop: number | null, limit: number, items: Items, ctx?: ExecutionContext): Promise<Json> {
  const empty = { revision: null, similar: [], filed_differently: [] };
  const at = await current(env, ctx);
  if (!at) return empty;
  const id = crop === null ? null : at.id_format === 'public' ? publicId(crop) : await textIdOf(env, crop);
  if (id === null) return { ...empty, revision: at.revision };
  const shard = await readShard(env, `similar/${at.revision}/${await shardOf(id, at.shard_digits)}.json.gz`, ctx);
  if (!shard) return { ...empty, revision: at.revision };
  const entry: Entry = shard[id] ?? {};
  const known = new Map<string, Json | null>();
  const similar = await resolveNeighbours(env, entry.similar ?? [], limit, items, known, undefined, ctx);
  return { revision: at.revision, similar,
    filed_differently: await resolveNeighbours(env, entry.filed_differently ?? [], limit, items, known, undefined, ctx) };
}

/** Resolve public crop ids directly and legacy source ids through the frozen alias map.
 * A legacy id must still be the crop's source id; redirect aliases do not add duplicate results. */
export async function itemsById(env: Env, names: string[], items: Items, ctx?: ExecutionContext): Promise<Map<string, Json>> {
  const unique = [...new Set(names)], crops = new Map<string, number>(), legacy: string[] = [];
  for (const name of unique) {
    const crop = cropOf(name);
    if (crop === null) legacy.push(name); else crops.set(name, crop);
  }
  for (const [name, crop] of await aliasCrops(env, legacy, ctx)) crops.set(name, crop);
  const ids = [...new Set(crops.values())];
  const records = new Map((ids.length ? await items(env, ids) : []).map(item => [cropOf(item.id), item]));
  const found = new Map<string, Json>();
  for (const [name, crop] of crops) {
    const item = records.get(crop);
    if (item && (cropOf(name) !== null || name === item.source_id)) found.set(name, item);
  }
  return found;
}

/**
 * The first `limit` crops of a neighbour list that the site holds, with their scores. The list is
 * resolved in order, `limit` ids at a time: a corpus glyph costs a record read, so the crops past what
 * is shown are never looked up. `known` carries the lookups between the lists of one answer; `keep`
 * leaves out a crop the caller does not want, such as one relabelled since the list was made.
 */
export async function resolveNeighbours(env: Env, list: Neighbour[], limit: number, items: Items,
  known: Map<string, Json | null>, keep: (item: Json) => boolean = () => true, ctx?: ExecutionContext): Promise<Json[]> {
  const shown: Json[] = [];
  for (let start = 0; start < list.length && shown.length < limit; start += limit) {
    const batch = list.slice(start, start + limit);
    const wanted = batch.map(([n]) => n).filter(n => !known.has(n));
    const found = wanted.length ? await itemsById(env, wanted, items, ctx) : new Map();
    for (const n of wanted) known.set(n, found.get(n) ?? null);
    for (const [n, score] of batch) {
      const item = known.get(n);
      if (item && keep(item) && shown.length < limit) shown.push({ ...item, score });
    }
  }
  return shown;
}
