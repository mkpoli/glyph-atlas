// Real page indexes (IIIF or hosted page photographs) for corpus-only books (`scripts/atlas3/corpus_pages.py`),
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
  source_url: string | null;
  units: CorpusPackedUnit[];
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
const PREFIX = 'v3/corpus-pages';
const encoder = new TextEncoder();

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

async function readGzipJson<T>(env: Env, r2Key: string, ctx?: ExecutionContext): Promise<T | null> {
  const edge = new Request(`https://glyphatlas.org/_corpus_pages/${encodeURIComponent(r2Key)}`);
  let bytes: ArrayBuffer | null = null;
  if (typeof caches !== 'undefined') {
    bytes = await caches.default.match(edge).then(hit => hit?.arrayBuffer() ?? null).catch(() => null);
  }
  if (!bytes) {
    const object = await env.MEDIA.get(r2Key);
    if (!object) return null;
    bytes = await new Response(object.body).arrayBuffer();
    if (typeof caches !== 'undefined') {
      const put = caches.default.put(edge, new Response(bytes, {
        headers: { 'cache-control': `public, max-age=${EDGE_SECONDS}` },
      })).catch(() => {});
      if (ctx) ctx.waitUntil(put);
      else await put;
    }
  }
  return await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).json() as T;
}

export async function corpusPageIndex(env: Env, ctx?: ExecutionContext): Promise<Record<string, number>> {
  return (await readGzipJson<Record<string, number>>(env, corpusIndexKey(), ctx)) ?? {};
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
  return {
    book,
    page: book.pages[idx],
    previous: idx > 0 ? book.pages[idx - 1].id : null,
    next: idx + 1 < book.pages.length ? book.pages[idx + 1].id : null,
  };
}
