import { bundle, pageOf, slotOf } from './atlas3';
// Real page indexes (IIIF, linked holder images, or hosted page photographs) for corpus-only books (`scripts/atlas3/corpus_pages.py`),
// stored under `v3/corpus-pages/` in R2. Corpus glyphs stay in their synthetic `corpus:*` storage chunks so their
// numeric crop IDs never change, while `/atlas/books`, `/atlas/books/:key`, and `/atlas/pages/:key`
// read these sidecar indexes and overlay live D1 crop states and boxes.

export type CorpusPackedUnit = [number, number | null, number | null, number | null, number | null, string | null, (string | null)?, Record<string, unknown>?];

export type CorpusPageEntry = {
  id: string;
  seq: number;
  page_number: number;
  width: number | null;
  height: number | null;
  service: string | null;
  photo?: string | null;
  link?: string | null;
  source_url: string | null;
  units: CorpusPackedUnit[];
  /** Boxes on this page that other volumes of the book list (`scripts/atlas3/page_volumes.py`). */
  others?: CorpusPackedUnit[];
};

export type CorpusBookBundle = {
  document: string;
  title: string | null;
  holder?: string | null;
  shelfmark?: string | null;
  production?: string | null;
  attribution?: string | null;
  licence?: string | null;
  rights_url?: string | null;
  pages: CorpusPageEntry[];
};

const EDGE_SECONDS = 300;
const MEM_TTL_MS = EDGE_SECONDS * 1000;
const MEM_MAX = 24;
const PREFIX = 'v3/corpus-pages';
const encoder = new TextEncoder();

// Bounded per-bucket decoded cache + in-flight deduplication so hot corpus books and shard maps
// do not re-gunzip and JSON.parse on every edge cache hit within a warm isolate.
const decodedCache = new WeakMap<R2Bucket, Map<string, { value: unknown; expires: number }>>();
const inFlight = new WeakMap<R2Bucket, Map<string, Promise<unknown>>>();

function memStore(bucket: R2Bucket) {
  let store = decodedCache.get(bucket);
  if (!store) { store = new Map(); decodedCache.set(bucket, store); }
  return store;
}

function memFlight(bucket: R2Bucket) {
  let store = inFlight.get(bucket);
  if (!store) { store = new Map(); inFlight.set(bucket, store); }
  return store;
}

function memGet(bucket: R2Bucket, key: string): { hit: true; value: unknown } | { hit: false } {
  const store = decodedCache.get(bucket);
  const entry = store?.get(key);
  if (!entry) return { hit: false };
  if (entry.expires <= Date.now()) { store!.delete(key); return { hit: false }; }
  // Refresh LRU order.
  store!.delete(key);
  store!.set(key, entry);
  return { hit: true, value: entry.value };
}

function memSet(bucket: R2Bucket, key: string, value: unknown, ttlMs = MEM_TTL_MS) {
  if (ttlMs <= 0) return;
  const store = memStore(bucket);
  store.delete(key);
  store.set(key, { value, expires: Date.now() + ttlMs });
  while (store.size > MEM_MAX) {
    const oldest = store.keys().next().value;
    if (oldest !== undefined) store.delete(oldest);
  }
}

function remainingEdgeTtlMs(hit: Response): number {
  const ageHeader = hit.headers.get('age');
  if (ageHeader !== null) {
    const age = Number(ageHeader);
    if (Number.isFinite(age) && age >= 0) return Math.max(0, (EDGE_SECONDS - age) * 1000);
  }
  const dateHeader = hit.headers.get('date');
  if (dateHeader) {
    const sent = Date.parse(dateHeader);
    if (Number.isFinite(sent)) return Math.max(0, EDGE_SECONDS * 1000 - Math.max(0, Date.now() - sent));
  }
  return MEM_TTL_MS;
}

/** 4-bit hex shard matching `fnv1a_shard()` in `scripts/atlas3/corpus_pages.py`. */
export function corpusPageShard(pageKey: string): string {
  let h = 0x811c9dc5;
  for (const b of encoder.encode(pageKey)) {
    h ^= b;
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return (h & 0xf).toString(16);
}

export const corpusIndexKey = () => `${PREFIX}/index.json.gz`;
export const corpusMapKey = (shard: string) => `${PREFIX}/map/${shard}.json.gz`;
export const corpusBookKey = (bookKey: string) => `${PREFIX}/books/${bookKey}.json.gz`;

async function readGzipJson<T>(env: Env, r2Key: string, ctx?: ExecutionContext, cacheMiss = false): Promise<T | null> {
  const bucket = env.MEDIA;
  const cached = bucket && typeof bucket === 'object' ? memGet(bucket, r2Key) : { hit: false as const };
  if (cached.hit) return cached.value as T | null;

  const flight = bucket && typeof bucket === 'object' ? memFlight(bucket) : null;
  const pending = flight?.get(r2Key);
  if (pending) return (await pending) as T | null;

  const work = (async (): Promise<T | null> => {
    const edge = new Request(`https://glyphatlas.org/_corpus_pages/${encodeURIComponent(r2Key)}`);
    let bytes: ArrayBuffer | null = null;
    let ttlMs = MEM_TTL_MS;
    if (typeof caches !== 'undefined') {
      const hit = await caches.default.match(edge).catch(() => undefined);
      if (hit) {
        ttlMs = remainingEdgeTtlMs(hit);
        bytes = await hit.arrayBuffer().catch(() => null);
      }
    }
    if (bytes?.byteLength === 0) {
      if (bucket && typeof bucket === 'object') memSet(bucket, r2Key, null, ttlMs);
      return null;
    }
    const fetched = !bytes;
    if (!bytes) {
      const object = await env.MEDIA.get(r2Key);
      if (!object && !cacheMiss) return null;
      bytes = object ? await new Response(object.body).arrayBuffer() : new ArrayBuffer(0);
    }
    const value = bytes.byteLength
      ? await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).json() as T
      : null;
    if (bucket && typeof bucket === 'object' && (value !== null || cacheMiss)) memSet(bucket, r2Key, value, ttlMs);
    if (fetched && typeof caches !== 'undefined') {
      const put = caches.default.put(edge, new Response(bytes, {
        headers: { 'cache-control': `public, max-age=${EDGE_SECONDS}` },
      })).catch(() => {});
      if (ctx) ctx.waitUntil(put);
      else await put;
    }
    return value;
  })();

  if (flight) flight.set(r2Key, work);
  try {
    return await work;
  } finally {
    if (flight?.get(r2Key) === work) flight.delete(r2Key);
  }
}

const NO_PAGES: Record<string, number> = {};
export async function corpusPageIndex(env: Env, ctx?: ExecutionContext): Promise<Record<string, number>> {
  return (await readGzipJson<Record<string, number>>(env, corpusIndexKey(), ctx)) ?? NO_PAGES;
}

export async function corpusBookPages(env: Env, bookKey: string, ctx?: ExecutionContext): Promise<CorpusBookBundle | null> {
  if (!bookKey || bookKey.includes('/')) return null;
  return await readGzipJson<CorpusBookBundle>(env, corpusBookKey(bookKey), ctx);
}

export async function corpusPageByKey(
  env: Env,
  pageKey: string,
  ctx?: ExecutionContext,
): Promise<{ book: CorpusBookBundle; page: CorpusPageEntry; previous: string | null; next: string | null } | null> {
  if (!pageKey || pageKey.startsWith('corpus:')) return null;
  const map = await readGzipJson<Record<string, string>>(env, corpusMapKey(corpusPageShard(pageKey)), ctx);
  const bookKey = map && Object.hasOwn(map, pageKey) && typeof map[pageKey] === 'string' ? map[pageKey] : null;
  if (!bookKey) return null;
  const book = await corpusBookPages(env, bookKey, ctx);
  if (!book) return null;
  const idx = book.pages.findIndex(p => p.id === pageKey);
  if (idx < 0) return null;
  const { others, ...page } = book.pages[idx];
  return {
    book,
    page: others?.length ? { ...page, units: [...page.units, ...others] } : page,
    previous: idx > 0 ? book.pages[idx - 1].id : null,
    next: idx + 1 < book.pages.length ? book.pages[idx + 1].id : null,
  };
}

// A collected scan can also contain corpus glyphs stored in other bundles. Its
// index carries only their published image facts (scripts/atlas3/mixed_pages.py).
// Cache absence too, so walking a regular volume costs one miss per edge TTL.
type MixedCut = { image?: string; place: [string, number, number]; id: number; rev: number; cut: number; box: Record<string, number> };
type MixedBook = { document: string; pages: Record<string, MixedCut[]> };
export async function mixedPages(env: Env, book: string, ctx?: ExecutionContext): Promise<Map<string, MixedCut[]> | null> {
  if (!book || book.includes('/')) return new Map();
  try {
    const data = await readGzipJson<MixedBook>(env, `v3/mixed-pages/${book}.json.gz`, ctx, true);
    if (!data) return new Map();
    if (data.document !== book || !data.pages || typeof data.pages !== 'object' ||
        Array.isArray(data.pages) || !Object.values(data.pages).every(items =>
      Array.isArray(items) && items.every(item => Number.isSafeInteger(item?.id) &&
        Number.isInteger(item.cut) && Number.isInteger(item.rev)))) {
      throw new Error('Invalid mixed book index');
    }
    return new Map(Object.entries(data.pages));
  } catch (error) {
    console.warn('Could not read the corpus cuts on collected scans', book, error);
    return null;
  }
}

// One lookup per indexed ID. A corpus record can move packs without changing
// its cut, so compare the storage bundle revision as well.
export const mixedCountsQuery = () => `SELECT c.id, c.cut, pg.rev FROM json_each(?1) j
  JOIN crops c ON c.id=j.value AND c.kind=1 AND c.book=?2
  JOIN pages pg ON pg.id=c.id>>24`;

// A new revision for an unrelated slot leaves this crop's immutable record intact.
export async function currentMixedCuts<T extends { cut: number; rev: number }>(
  env: Env, entries: MixedCut[], live: Map<number, T>,
) {
  const hasPlace = (entry: MixedCut) => Array.isArray(entry.place) && entry.place.length === 3;
  const changes = new Map<number, number>();
  for (const entry of entries) {
    const row = live.get(entry.id);
    if (row && row.cut === entry.cut && row.rev !== entry.rev && hasPlace(entry)) {
      changes.set(pageOf(entry.id), row.rev);
    }
  }
  const chunks = new Map(await Promise.all([...changes].map(async ([page, rev]) =>
    [page, await bundle(env, page, rev).catch(error => {
      console.warn('Could not check archived records', page, rev, error);
      return null;
    })] as const)));
  const cuts = entries.flatMap(entry => {
    const row = live.get(entry.id);
    if (!row || row.cut !== entry.cut) return [];
    if (row.rev !== entry.rev) {
      const stored = chunks.get(pageOf(entry.id))?.bySlot.get(slotOf(entry.id));
      if (!stored?.record_place || stored.retired || !hasPlace(entry) ||
          !entry.place.every((part, i) => stored.record_place[i] === part)) return [];
    }
    live.delete(entry.id);
    return [{ row, entry }];
  });
  return { cuts, complete: ![...chunks.values()].includes(null) };
}

export async function mixedCounts(env: Env, document: string, book: number, ctx?: ExecutionContext) {
  const pages = await mixedPages(env, document, ctx);
  const counts = new Map<string, number>();
  if (!pages?.size) return { counts, complete: pages !== null };
  const ids = [...new Set([...pages.values()].flatMap(entries => entries.map(item => item.id)))];
  const live = new Map<number, { cut: number; rev: number }>();
  const statements = [];
  for (let offset = 0; offset < ids.length; offset += 1000) {
    statements.push(env.ATLAS.prepare(mixedCountsQuery()).bind(JSON.stringify(ids.slice(offset, offset + 1000)), book));
  }
  if (!statements.length) return { counts, complete: true };
  for (const group of await env.ATLAS.batch<{ id: number; cut: number; rev: number }>(statements)) {
    for (const row of group.results) live.set(row.id, row);
  }
  const byPage = new Map([...pages].flatMap(([key, entries]) => entries.map(entry => [entry, key] as const)));
  const { cuts, complete } = await currentMixedCuts(env, [...byPage.keys()], live);
  for (const { entry } of cuts) {
    const key = byPage.get(entry)!;
    counts.set(key, (counts.get(key) ?? 0) + 1);
  }
  return { counts, complete };
}
