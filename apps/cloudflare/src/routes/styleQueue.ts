// Active-learning style review queue (`GET /atlas/style-queue`). Reads immutable, rank-ordered
// gzipped queue chunks from R2 (`v3/styles/<build>/<run>/queue-XXXX.json.gz`, edge-cached),
// validates a bounded adaptive slice of candidate IDs against live `crops` + `reviews` by primary
// key (`json_each`), and returns serialized crop cards with model prediction metadata.
// Zero D1 queue tables, zero D1 migrations, ~1 D1 write per run activation (`site.style_queue_run`).
import { publicId } from '../atlas3';
import { listingItems } from '../atlas3Listing';
import { Problem } from '../busy';
import { integer } from '../input';

type Json = any;

export const STYLE_QUEUE_LIMIT_DEFAULT = 48;
export const STYLE_QUEUE_LIMIT_MAX = 48;
export const STYLE_QUEUE_SCAN_MAX = 192;

const ALLOWED_PARAMS = new Set(['limit', 'cursor']);
const CHUNKS_HELD = 16;
const CHUNK_EDGE_SECONDS = 86400;
const chunkCache = new Map<string, QueueEntry[]>();

// Compact tuple stored in each immutable R2 queue chunk:
// [rank, crop, cut, revision, input_style, reason, predicted, predicted_alt, confidence, margin]
export type QueueEntry = [
  number,
  number,
  number,
  number,
  number | null,
  string,
  string | null,
  string | null,
  number | null,
  number | null,
];

export type StyleQueuePointer = {
  run: string;
  build: string;
  manifest: string;
  prefix: string;
  chunk_size: number;
  chunks: number;
  queued: number;
};

type LiveCropRow = {
  crop: number;
  live_cut: number | null;
  live_revision: number | null;
  live_style: number | null;
  has_review_box: number | null;
};

export function parseStyleQueueCursor(raw: string | null): number {
  if (raw === null || raw === '') return 0;
  if (!/^\d{1,9}$/.test(raw)) throw new Problem(422, 'Invalid cursor.');
  const n = Number(raw);
  if (!Number.isSafeInteger(n) || n < 0) throw new Problem(422, 'Invalid cursor.');
  return n;
}

export const queueChunkKey = (prefix: string, index: number) =>
  `${prefix}queue-${String(index).padStart(4, '0')}.json.gz`;

/** PK lookup validating candidate IDs against live `crops` and `reviews` (`json_each` + PK seeks). */
export const styleQueueValidateQuery = () => `SELECT
  j.value AS crop, c.cut AS live_cut, c.revision AS live_revision, c.style AS live_style, (r.x IS NOT NULL) AS has_review_box
  FROM json_each(?) j
  LEFT JOIN crops c ON c.id = j.value
  LEFT JOIN reviews r ON r.crop = j.value`;

async function readChunk(env: Env, key: string, ctx?: ExecutionContext): Promise<QueueEntry[] | null> {
  if (chunkCache.has(key)) {
    const hit = chunkCache.get(key)!;
    chunkCache.delete(key);
    chunkCache.set(key, hit);
    return hit;
  }
  const edgeReq = new Request(`https://glyphatlas.org/_style_queue/${key}`);
  const edge = (globalThis as any).caches?.default;
  let bytes: ArrayBuffer | null = null;
  if (edge) {
    const cached = await edge.match(edgeReq);
    if (cached) bytes = await cached.arrayBuffer();
  }
  if (!bytes) {
    const obj = await env.MEDIA.get(key);
    if (!obj) return null;
    bytes = await new Response(obj.body).arrayBuffer();
    if (edge) {
      const put = edge.put(edgeReq, new Response(bytes, { headers: { 'cache-control': `public, max-age=${CHUNK_EDGE_SECONDS}, immutable` } }));
      if (ctx) ctx.waitUntil(put); else await put;
    }
  }
  const decompressed = await new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).text();
  const parsed = JSON.parse(decompressed) as QueueEntry[];
  chunkCache.set(key, parsed);
  if (chunkCache.size > CHUNKS_HELD) chunkCache.delete(chunkCache.keys().next().value!);
  return parsed;
}

/** Serve one page of active-learning style review candidates from immutable R2 queue chunks. */
export async function styleQueueListing(env: Env, ctx: ExecutionContext, url: URL): Promise<Json> {
  const q = url.searchParams;
  for (const key of q.keys()) {
    if (!ALLOWED_PARAMS.has(key)) throw new Problem(422, `Unsupported filter: ${key}.`);
  }
  const limit = integer(q, 'limit', STYLE_QUEUE_LIMIT_DEFAULT, STYLE_QUEUE_LIMIT_MAX);
  let offset = parseStyleQueueCursor(q.get('cursor'));

  const [siteRow, buildRow] = await Promise.all([
    env.ATLAS.prepare("SELECT value FROM site WHERE key='style_queue_run'").first<{ value: string }>(),
    env.ATLAS.prepare("SELECT key FROM codes WHERE field='build' LIMIT 1").first<{ key: string }>(),
  ]);
  if (!siteRow?.value) {
    return { run: null, build: null, manifest: null, items: [], next: null, has_more: false, examined: 0, skipped_stale: 0 };
  }

  let pointer: StyleQueuePointer;
  try {
    pointer = JSON.parse(siteRow.value) as StyleQueuePointer;
  } catch {
    return { run: null, build: null, manifest: null, items: [], next: null, has_more: false, examined: 0, skipped_stale: 0 };
  }
  if (!pointer?.run || !pointer?.prefix || !pointer?.chunk_size || !pointer?.queued) {
    return { run: null, build: null, manifest: null, items: [], next: null, has_more: false, examined: 0, skipped_stale: 0 };
  }
  if (buildRow && pointer.build !== buildRow.key) {
    return { run: pointer.run, build: pointer.build, manifest: pointer.manifest, stale_build: true, items: [], next: null, has_more: false, examined: 0, skipped_stale: 0 };
  }
  if (offset >= pointer.queued) {
    return { run: pointer.run, build: pointer.build, manifest: pointer.manifest, items: [], next: null, has_more: false, examined: 0, skipped_stale: 0 };
  }

  const valid: QueueEntry[] = [];
  let examined = 0;
  let skippedStale = 0;

  while (valid.length < limit && examined < STYLE_QUEUE_SCAN_MAX && offset < pointer.queued) {
    const remainingBudget = STYLE_QUEUE_SCAN_MAX - examined;
    const needed = limit - valid.length;
    const want = Math.min(remainingBudget, needed + Math.min(16, needed), pointer.queued - offset);

    // Gather `want` entries across 1–2 immutable R2 chunks.
    const batch: QueueEntry[] = [];
    while (batch.length < want && offset < pointer.queued) {
      const chunkIndex = Math.floor(offset / pointer.chunk_size);
      const inChunk = offset % pointer.chunk_size;
      const chunk = await readChunk(env, queueChunkKey(pointer.prefix, chunkIndex), ctx);
      if (!chunk || inChunk >= chunk.length) {
        offset = pointer.queued;
        break;
      }
      const take = Math.min(want - batch.length, chunk.length - inChunk);
      for (let i = 0; i < take; i++) batch.push(chunk[inChunk + i]);
      offset += take;
    }
    if (!batch.length) break;

    const cropIds = batch.map(entry => entry[1]);
    const liveRows = (await env.ATLAS.prepare(styleQueueValidateQuery()).bind(JSON.stringify(cropIds)).all<LiveCropRow>()).results;
    const liveByCrop = new Map(liveRows.map(r => [r.crop, r]));

    for (let i = 0; i < batch.length; i++) {
      const entry = batch[i];
      examined++;
      const [, crop, cut, revision, inputStyle] = entry;
      const live = liveByCrop.get(crop);
      const effectiveCut = !live || live.live_cut === null ? null : live.live_cut + (live.has_review_box ? 1 : 0);
      const liveValid = live != null
        && live.live_cut !== null
        && effectiveCut === cut
        && live.live_revision === revision
        && live.live_style === inputStyle;
      if (!liveValid) {
        skippedStale++;
        continue;
      }
      valid.push(entry);
      if (valid.length >= limit) {
        // Rewind offset to just after the last examined entry so unexamined tail entries are not skipped.
        offset -= batch.length - (i + 1);
        break;
      }
    }
  }

  const ids = valid.map(entry => entry[1]);
  const byCrop = new Map(valid.map(entry => [publicId(entry[1]), entry]));
  const base = ids.length ? await listingItems(env, ids, { ctx }) : [];
  const items = base.map(item => {
    const meta = byCrop.get(item.id);
    return {
      ...item,
      style_prediction: meta
        ? {
            run: pointer.run,
            rank: meta[0],
            reason: meta[5],
            predicted: meta[6],
            predicted_alt: meta[7],
            confidence: meta[8],
            margin: meta[9],
          }
        : null,
    };
  });

  const hasMore = offset < pointer.queued;
  return {
    run: pointer.run,
    build: pointer.build,
    manifest: pointer.manifest,
    items,
    next: hasMore ? String(offset) : null,
    has_more: hasMore,
    examined,
    skipped_stale: skippedStale,
  };
}
