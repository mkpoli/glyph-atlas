// Similar crops: neighbour lists are published to R2 as gzipped shards.
// - `bin-v1` (current): gzipped binary shards (`GAS1` header, sorted u64 crop ids, u32 offsets,
//   variable-length u64+i16 neighbour records) split into a rarely rewritten `base` prefix and an
//   optional small `delta` prefix for recently added/changed crops. Shards stay as raw ArrayBuffers
//   in a byte-budgeted isolate LRU and are binary-searched in place without parsing JSON.
// - Legacy JSON shards (`similar/<revision>/<shard>.json.gz`): retained while `current.json` moves.
import { bundle, cropOf, pageOf, publicId, slotOf } from './atlas3';
import { aliasCrops } from './atlas3Aliases';

type Json = Record<string, any>;
export type Neighbour = [string, number];
type Entry = { similar?: Neighbour[]; filed_differently?: Neighbour[] };
type BinLayer = { revision: string; shard_digits: number };
type BinPointer = { format: 'bin-v1'; base: BinLayer; delta?: BinLayer | null };
type LegacyPointer = { format?: undefined; revision: string; shard_digits: number; id_format?: 'public' };
type Pointer = BinPointer | LegacyPointer;
/** Listing items for crops by integer id, in the order asked; a crop that has none is left out. */
export type Items = (env: Env, ids: number[]) => Promise<Json[]>;

// The pointer changes only when a new revision is published; the edge and each isolate reread it after this long.
const POINTER_SECONDS = 300, SHARD_EDGE_SECONDS = 86400, SHARDS_HELD = 32;
// Byte budget for raw decompressed `bin-v1` shard buffers held in isolate memory (well under 128 MB limit).
export const BIN_CACHE_BYTES = 16 * 1024 * 1024;
const BIN_MAGIC = 0x31534147; // "GAS1" little-endian
const POINTER_EDGE = new Request('https://glyphatlas.org/_similar/current.json');
let pointer: (Pointer & { until: number }) | null = null;
const shards = new Map<string, Record<string, Entry>>();
const binShards = new Map<string, ArrayBuffer>();
let binCacheBytes = 0;
const inflightBin = new Map<string, Promise<ArrayBuffer | null>>();

function isBinPointer(p: Pointer): p is BinPointer {
  return p.format === 'bin-v1';
}

function revisionOf(p: Pointer): string {
  if (!isBinPointer(p)) return p.revision;
  return p.delta ? `${p.base.revision}+${p.delta.revision}` : p.base.revision;
}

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
  binShards.clear();
  binCacheBytes = 0;
  inflightBin.clear();
  if (typeof caches !== 'undefined' && typeof (caches.default as any).delete === 'function') {
    void (caches.default as any).delete(POINTER_EDGE).catch(() => {});
  }
}

async function fetchGzipped(env: Env, key: string, ctx?: ExecutionContext): Promise<ArrayBuffer | null> {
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
  return bytes;
}

async function readShard(env: Env, key: string, ctx?: ExecutionContext): Promise<Record<string, Entry> | null> {
  if (shards.has(key)) {
    const hit = shards.get(key)!;
    shards.delete(key);
    shards.set(key, hit);
    return hit;
  }
  const bytes = await fetchGzipped(env, key, ctx);
  if (!bytes) return null;
  const shard = JSON.parse(await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).text()) as Record<string, Entry>;
  shards.delete(key);
  shards.set(key, shard);
  while (shards.size > SHARDS_HELD) shards.delete(shards.keys().next().value!);
  return shard;
}

async function readBinShard(env: Env, key: string, ctx?: ExecutionContext, budget = BIN_CACHE_BYTES): Promise<ArrayBuffer | null> {
  if (binShards.has(key)) {
    const hit = binShards.get(key)!;
    binShards.delete(key);
    binShards.set(key, hit);
    return hit;
  }
  const existing = inflightBin.get(key);
  if (existing) return existing;
  const task = (async () => {
    const gz = await fetchGzipped(env, key, ctx);
    if (!gz) return null;
    const raw = await new Response(new Response(gz).body!.pipeThrough(new DecompressionStream('gzip'))).arrayBuffer();
    if (raw.byteLength <= budget) {
      if (binShards.has(key)) {
        binCacheBytes -= binShards.get(key)!.byteLength;
        binShards.delete(key);
      }
      while (binShards.size > 0 && binCacheBytes + raw.byteLength > budget) {
        const oldest = binShards.keys().next().value!;
        binCacheBytes -= binShards.get(oldest)!.byteLength;
        binShards.delete(oldest);
      }
      binShards.set(key, raw);
      binCacheBytes += raw.byteLength;
    }
    return raw;
  })();
  inflightBin.set(key, task);
  try {
    return await task;
  } finally {
    inflightBin.delete(key);
  }
}

/** Binary-search a decompressed `GAS1` shard buffer for `crop` and decode only its neighbour lists. */
export function lookupBinShard(buffer: ArrayBuffer, crop: number): Entry | null {
  if (buffer.byteLength < 12) return null;
  const view = new DataView(buffer);
  if (view.getUint32(0, true) !== BIN_MAGIC) return null;
  const count = view.getUint32(4, true);
  if (count === 0) return null;
  const idsOffset = 12;
  const offsetsOffset = idsOffset + count * 8;
  const payloadOffset = offsetsOffset + (count + 1) * 4;
  if (payloadOffset > buffer.byteLength) return null;

  const target = BigInt(crop);
  let lo = 0, hi = count - 1, found = -1;
  while (lo <= hi) {
    const mid = (lo + hi) >>> 1;
    const value = view.getBigUint64(idsOffset + mid * 8, true);
    if (value === target) { found = mid; break; }
    if (value < target) lo = mid + 1; else hi = mid - 1;
  }
  if (found < 0) return null;

  const start = payloadOffset + view.getUint32(offsetsOffset + found * 4, true);
  const end = payloadOffset + view.getUint32(offsetsOffset + (found + 1) * 4, true);
  if (start + 2 > end || end > buffer.byteLength) return null;
  const nSim = view.getUint8(start);
  const nDiff = view.getUint8(start + 1);
  let pos = start + 2;
  if (pos + (nSim + nDiff) * 10 > end) return null;

  const readList = (n: number): Neighbour[] => {
    const out: Neighbour[] = [];
    for (let i = 0; i < n; i++) {
      const id = Number(view.getBigUint64(pos, true));
      const score = view.getInt16(pos + 8, true) / 1000;
      pos += 10;
      out.push([publicId(id), score]);
    }
    return out;
  };
  return { similar: readList(nSim), filed_differently: readList(nDiff) };
}

export async function shardOf(id: string, digits: number): Promise<string> {
  const digest = new Uint8Array(await crypto.subtle.digest('SHA-256', new TextEncoder().encode(id)));
  return [...digest].map(b => b.toString(16).padStart(2, '0')).join('').slice(0, digits);
}

// A crop's page revision, a primary-key read; the crop's text id is its entry's `id` in that bundle.
export const pageRevQuery = () => 'SELECT rev FROM pages WHERE id=?';
export const cropLabelQuery = () => 'SELECT g.text AS label FROM crops c LEFT JOIN graphemes g ON g.id=c.char WHERE c.id=?';

/** The text id a crop had at the cutover, which its neighbour lists are keyed by, or null. */
export async function textIdOf(env: Env, crop: number): Promise<string | null> {
  const row = await env.ATLAS.prepare(pageRevQuery()).bind(pageOf(crop)).first<{ rev: number }>();
  if (!row) return null;
  const entry = (await bundle(env, pageOf(crop), row.rev))?.bySlot.get(slotOf(crop));
  return typeof entry?.id === 'string' ? entry.id : null;
}

async function currentLabelOf(env: Env, crop: number): Promise<string | null> {
  const row = await env.ATLAS.prepare(cropLabelQuery()).bind(crop).first<{ label: string | null }>();
  return row?.label ?? null;
}

/** Neighbour lists use `bin-v1` base+delta shards, or legacy JSON shards during transition. */
export async function similarCrops(env: Env, crop: number | null, limit: number, items: Items, ctx?: ExecutionContext): Promise<Json> {
  const empty = { revision: null, similar: [], filed_differently: [] };
  const at = await current(env, ctx);
  if (!at) return empty;
  const revision = revisionOf(at);
  if (crop === null) return { ...empty, revision };

  let entry: Entry | null = null;
  if (isBinPointer(at)) {
    const pub = publicId(crop);
    if (at.delta) {
      const deltaBuf = await readBinShard(env, `similar/${at.delta.revision}/${await shardOf(pub, at.delta.shard_digits)}.bin.gz`, ctx);
      if (deltaBuf) entry = lookupBinShard(deltaBuf, crop);
    }
    if (!entry) {
      const baseBuf = await readBinShard(env, `similar/${at.base.revision}/${await shardOf(pub, at.base.shard_digits)}.bin.gz`, ctx);
      if (baseBuf) entry = lookupBinShard(baseBuf, crop);
    }
  } else {
    const id = at.id_format === 'public' ? publicId(crop) : await textIdOf(env, crop);
    if (id !== null) {
      const shard = await readShard(env, `similar/${at.revision}/${await shardOf(id, at.shard_digits)}.json.gz`, ctx);
      entry = shard?.[id] ?? null;
    }
  }
  if (!entry) return { ...empty, revision };

  const known = new Map<string, Json | null>();
  const ownLabel = entry.filed_differently?.length ? await currentLabelOf(env, crop) : null;
  const similar = await resolveNeighbours(env, entry.similar ?? [], limit, items, known, undefined, ctx);
  const keepDifferent = ownLabel ? (item: Json) => item.label !== ownLabel : () => true;
  return { revision, similar,
    filed_differently: await resolveNeighbours(env, entry.filed_differently ?? [], limit, items, known, keepDifferent, ctx) };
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
