import { edgeCopy } from './edgeCopy';
import { StorageUnavailable } from './busy';

// Images on the new storage layout: `/atlas/media/<key>.webp` from the image key map in R2
// (scripts/atlas3/media_map.py), with no D1 read.

// A shard maps the rest of each key, after its first three hex digits, to [object index, offset, size]
// and a content type when it is not WebP. Shards only grow, so a held copy may lack an image published
// since it was read: a key it lacks may send one read straight to R2 before the answer is 404.
type Shard = { objects: string[]; keys: Record<string, [number, number, number, string?]> };
export type Place = { object: string; offset: number; size: number; type: string };
const SHARD_SECONDS = 300, MEDIA_SHARD_SECONDS = 86400, SHARDS_HELD = 32, RECHECK_SECONDS = 30, NOT_FOUND_SECONDS = 300;
// Reads straight to R2 for keys a held shard lacks: REREADS a second per isolate, REREAD_BURST at once.
const REREADS = 2, REREAD_BURST = 4;
// The same for image shards. A page of newly published crops asks for about a hundred images, nearly
// every one in a shard of its own.
const MEDIA_REREADS = 20, MEDIA_REREAD_BURST = 200;
// A mapped image whose pack is not in R2: the publication stopped between pack and map.
export class MediaIncomplete extends Error {}
export const shardKey = (key: string) => `v3/media/${key.slice(0, 3)}.json.gz`;

// The edge copy is keyed by a URL on this site that no route answers, and says when it expires.
const edgeKey = (name: string) => new Request(`https://glyphatlas.org/_shards/${name}`);
const EXPIRES = 'x-shard-expires';
// `expires` is SHARD_SECONDS after the copy was read from R2.
type Read<T> = { shard: T | null; expires: number };

// When each shard read is due to be read from R2 again.
const due = new WeakMap<object, number>();
/** When an answer read from `shards` is due, in milliseconds: the earliest of theirs, and at most SHARD_SECONDS
 *  from now, as one that found nothing is. */
export const answerDue = (shards: (object | null)[], now = Date.now()) =>
  Math.min(now + SHARD_SECONDS * 1000, ...shards.map(shard => shard && due.get(shard) || Infinity));

async function decoded<T>(bytes: ArrayBuffer): Promise<T> {
  const value = await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).json();
  if (!value || typeof value !== 'object' || Array.isArray(value)) throw new TypeError('A shard is not a JSON object.');
  return value as T;
}

const dated = <T>(shard: T, expires: number): T => { due.set(shard as object, expires); return shard };
const settle = (put: Promise<unknown>, ctx?: ExecutionContext) => ctx ? (ctx.waitUntil(put), undefined) : put;

// A shard from the edge copy, or from R2 when there is none, it has expired or it does not decode, or
// when `direct`. A copy read from R2 is decoded before it replaces the edge copy.
async function readShard<T>(env: Env, name: string, now: number, direct: boolean, ctx?: ExecutionContext, ttl = SHARD_SECONDS): Promise<Read<T>> {
  const cacheKey = edgeKey(name);
  if (!direct) {
    const cached = await caches.default.match(cacheKey);
    const expires = Number(cached?.headers.get(EXPIRES));
    if (cached && expires > now) {
      try { return { shard: dated(await decoded<T>(await cached.arrayBuffer()), expires), expires }; }
      catch { await settle(caches.default.delete(cacheKey), ctx); }
    }
  }
  let bytes: ArrayBuffer | null;
  try { bytes = await (await env.MEDIA.get(name))?.arrayBuffer() ?? null; }
  catch (error) { throw new StorageUnavailable(`${name} could not be read`, { cause: error }); }
  const expires = now + ttl * 1000;
  if (!bytes) return { shard: null, expires };
  let shard: T;
  try { shard = await decoded<T>(bytes); }
  catch (error) { throw new StorageUnavailable(`${name} does not decode`, { cause: error }); }
  await settle(caches.default.put(cacheKey, new Response(bytes, { headers: {
    'cache-control': `public, max-age=${ttl}`, [EXPIRES]: String(expires) } })), ctx);
  return { shard: dated(shard, expires), expires };
}

// A token bucket of reads straight to R2: whether one more fits at `now`.
export function rereadBudget(rate = REREADS, burst = REREAD_BURST) {
  let tokens = burst, at = -Infinity;
  return (now: number) => {
    tokens = Math.min(burst, tokens + Math.max(0, now - at) * rate / 1000);
    at = now;
    if (tokens < 1) return false;
    tokens -= 1;
    return true;
  };
}
const rereads = rereadBudget();

// A reader of gzipped JSON shards in R2 MEDIA that answers what `find` takes from one, or null. The
// isolate keeps the last `size` shards this reader read until their edge copy expires, at most SHARD_SECONDS.
// Only values already read are kept: a pending read belongs to its request, and workerd drops it if that
// request ends first. When `find` finds nothing in a copy read from R2 at least RECHECK_SECONDS ago, the
// shard is read once more straight from R2 if `budget` allows; its copy replaces both held ones, and when
// it fails the caller gets StorageUnavailable while the previous copy stays held. When `budget` refuses
// the read, the answer is null, or StorageUnavailable if `certain`: null then means R2 lacks the key too.
export function heldShards<T>(size = SHARDS_HELD, budget = rereads, ttl = SHARD_SECONDS, certain = false) {
  const held = new Map<string, Read<T>>();
  const keep = (name: string, entry: Read<T>) => {
    held.delete(name);
    held.set(name, entry);
    while (held.size > size) held.delete(held.keys().next().value!);
  };
  return async <R>(env: Env, name: string, find: (shard: T) => R | undefined, ctx?: ExecutionContext,
    now = Date.now()): Promise<R | null> => {
    let read = held.get(name);
    if (read && now < read.expires) keep(name, read);
    else {
      read = await readShard<T>(env, name, now, false, ctx, ttl);
      const current = held.get(name);
      if (!current || current.expires <= read.expires) keep(name, read);
    }
    const found = read.shard ? find(read.shard) : undefined;
    if (found !== undefined) return found;
    const age = now - (read.expires - ttl * 1000);
    if (age < RECHECK_SECONDS * 1000) return null;
    if (!budget(now)) {
      if (certain) throw new StorageUnavailable(`${name} is over its reread budget`);
      return null;
    }
    const fresh = await readShard<T>(env, name, now, true, ctx, ttl);
    const current = held.get(name);
    if (!current || current.expires <= fresh.expires) keep(name, fresh);
    return (fresh.shard ? find(fresh.shard) : undefined) ?? null;
  };
}

// A reader of whole gzipped JSON objects in R2 MEDIA, held as `heldShards` holds them: a missing object
// may send one read straight to R2 before the answer is null.
export function heldObjects<T>(size = SHARDS_HELD, budget = rereads) {
  const read = heldShards<T>(size, budget);
  return (env: Env, name: string, ctx?: ExecutionContext, now = Date.now()) => read(env, name, object => object, ctx, now);
}
// Media shards only append new keys and reread on misses, so the edge keeps them a full day. A 404 is
// cached, so one is given only for a key that a recent read of its shard lacks.
const mediaShard = heldShards<Shard>(SHARDS_HELD, rereadBudget(MEDIA_REREADS, MEDIA_REREAD_BURST), MEDIA_SHARD_SECONDS, true);

// The images taken off the site, as scripts/atlas3/withdrawn_list.py writes them: one object for each first
// hex digit of the key, holding the next eight digits of each key as a sorted number. A listed image is
// looked up in the map R2 holds now, never in a copy, so one that only shares those digits, or that came
// back, is still served.
type Withdrawn = { keys: number[] };
const WITHDRAWN_SECONDS = 300, WITHDRAWN_RETRY_SECONDS = 30;
export const withdrawnKey = (key: string) => `v3/withdrawn/${key[0]}.json.gz`;
const withdrawnHeld = new Map<string, Read<Withdrawn>>();

/** Whether an image is on the list of withdrawn ones, as it stood at most WITHDRAWN_SECONDS ago. When the list
 *  cannot be read, the last copy held decides, or without one the image counts as not withdrawn; both warn. */
export async function isWithdrawn(env: Env, key: string, ctx?: ExecutionContext, now = Date.now()): Promise<boolean> {
  const name = withdrawnKey(key);
  let read = withdrawnHeld.get(name);
  if (!read || now >= read.expires) {
    // Another request may have read the list meanwhile; the copy that lasts longer stays.
    const latest = () => { const held = withdrawnHeld.get(name); return held && now < held.expires ? held : null; };
    try {
      const fresh = await readShard<Withdrawn>(env, name, now, false, ctx, WITHDRAWN_SECONDS);
      if (!Array.isArray(fresh.shard?.keys)) throw new TypeError(fresh.shard ? 'it holds no keys' : 'it is missing');
      const held = latest();
      read = held?.shard && held.expires >= fresh.expires ? held : fresh;
    } catch (error) {
      read = latest() ?? { shard: read?.shard ?? null, expires: now + WITHDRAWN_RETRY_SECONDS * 1000 };
      if (withdrawnHeld.get(name) !== read)
        console.warn(`The list of withdrawn images ${name} could not be read; images are served by the last copy of it, or without.`, String(error));
    }
    withdrawnHeld.set(name, read);
  }
  const keys = read.shard?.keys;
  if (!keys) return false;
  const wanted = parseInt(key.slice(1, 9), 16);
  let low = 0, high = keys.length;
  while (low < high) {
    const middle = (low + high) >>> 1;
    if (keys[middle] < wanted) low = middle + 1; else high = middle;
  }
  return keys[low] === wanted;
}

export async function mediaPlace(env: Env, key: string, ctx?: ExecutionContext, now = Date.now(), withdrawn?: boolean): Promise<Place | null> {
  if (!/^[a-f0-9]{64}$/.test(key)) return null;
  const rest = key.slice(3);
  const find = (shard: Shard) => {
    if (!Object.hasOwn(shard.keys ?? {}, rest)) return undefined;
    const [index, offset, size, type] = shard.keys[rest];
    return { object: shard.objects[index], offset, size, type: type ?? 'image/webp' };
  };
  if (withdrawn ?? await isWithdrawn(env, key, ctx, now)) {
    const { shard } = await readShard<Shard>(env, shardKey(key), now, true, ctx, MEDIA_SHARD_SECONDS);
    return (shard && find(shard)) ?? null;
  }
  return await mediaShard(env, shardKey(key), find, ctx, now);
}

function etagMatches(header: string | null, key: string): boolean {
  if (!header) return false;
  if (header.trim() === '*') return true;
  // RFC 9110 weak comparison: scan quoted entity-tags so commas inside quotes stay intact.
  for (const match of header.matchAll(/(?:^|,)\s*(?:W\/)?"([^"]*)"(?=\s*(?:,|$))/g)) {
    if (match[1] === key) return true;
  }
  return false;
}

// Cloudflare keeps an image for a year; a browser asks again after a day, and hears 304 while it is there.
const EDGE_IMAGE = 'public, max-age=31536000', BROWSER_IMAGE = 'public, max-age=86400';
// A stored image says how long Cloudflare has held it, which a browser would take off its day.
const forBrowser = (stored: Response, cacheControl: string) => {
  const response = new Response(stored.body, stored);
  response.headers.set('cache-control', cacheControl);
  response.headers.delete('age');
  response.headers.delete('date');
  return response;
};

// The image as the live route answers it, with its key as the ETag. Null when the key is malformed; a
// valid key absent from the map is negative-cached as 404. Whether the image was withdrawn is asked before
// any copy is. The answer for a listed one is kept apart for five minutes, so a copy stored before the
// withdrawal, or from an old map since, is never served.
export async function mediaResponse(env: Env, request: Request, key: string, ctx: ExecutionContext): Promise<Response | null> {
  if (!/^[a-f0-9]{64}$/.test(key)) return null;
  const withdrawn = await isWithdrawn(env, key, ctx);
  const cacheKey = new Request(`${new URL(request.url).origin}/atlas/media/${key}.webp${withdrawn ? '?listed' : ''}`);
  const lasting = withdrawn ? `public, max-age=${WITHDRAWN_SECONDS}` : BROWSER_IMAGE;
  const unchanged = () => new Response(null, { status: 304, headers: { 'cache-control': lasting, 'etag': `"${key}"` } });
  const ifNoneMatch = request.headers.get('if-none-match');
  const cached = await caches.default.match(cacheKey);
  if (cached) {
    if (cached.status !== 200) return cached;
    return etagMatches(ifNoneMatch, key) ? unchanged() : forBrowser(cached, lasting);
  }
  const place = await mediaPlace(env, key, ctx, undefined, withdrawn);
  if (!place) {
    const missing = Response.json({ detail: 'Image not found.' }, {
      status: 404,
      headers: { 'cache-control': `public, max-age=${NOT_FOUND_SECONDS}` },
    });
    ctx.waitUntil(caches.default.put(cacheKey, edgeCopy(missing)));
    return missing;
  }
  if (etagMatches(ifNoneMatch, key)) return unchanged();
  let object: R2ObjectBody | null;
  try { object = await env.MEDIA.get(place.object, { range: { offset: place.offset, length: place.size } }); }
  catch (error) { throw new StorageUnavailable(`${place.object} could not be read`, { cause: error }); }
  if (!object) throw new MediaIncomplete(`${place.object} is missing`);
  const response = new Response(object.body, { headers: { 'content-type': place.type, 'content-length': String(place.size),
    'cache-control': withdrawn ? lasting : EDGE_IMAGE, 'etag': `"${key}"`, 'x-content-type-options': 'nosniff' } });
  ctx.waitUntil(caches.default.put(cacheKey, response.clone()));
  return forBrowser(response, lasting);
}
