// Active-learning style review queue (`GET /atlas/style-queue`). Reads a bounded slice of the
// sparse D1 `style_queue` table in offline-computed rank order via `style_queue_rank`, validates
// each candidate against live `crops` (`cut`, `revision`, `style`), and returns serialized crop
// cards with model prediction metadata. Full probability vectors stay in R2.
import { publicId } from '../atlas3';
import { listingItems } from '../atlas3Listing';
import { Problem } from '../busy';
import { integer } from '../input';

type Json = any;

export const STYLE_QUEUE_LIMIT_DEFAULT = 48;
export const STYLE_QUEUE_LIMIT_MAX = 48;
export const STYLE_QUEUE_SCAN_MAX = 192;

const ALLOWED_PARAMS = new Set(['limit', 'cursor', 'run']);

type QueueCandidate = {
  crop: number;
  cut: number;
  revision: number;
  input_style: number | null;
  rank: number;
  reason: string;
  predicted: string | null;
  predicted_alt: string | null;
  confidence: number | null;
  margin: number | null;
  live_cut: number | null;
  live_revision: number | null;
  live_style: number | null;
  has_review_box: number | null;
};

type RunRow = {
  id: string;
  build: string;
  manifest: string;
  status: string;
  created_at: number;
};

export function parseStyleQueueCursor(raw: string | null): { rank: number; crop: number } | null {
  if (raw === null || raw === '') return null;
  const match = /^(\d{1,9}):(\d{1,16})$/.exec(raw);
  if (!match) throw new Problem(422, 'Invalid cursor.');
  const rank = Number(match[1]), crop = Number(match[2]);
  if (!Number.isSafeInteger(rank) || !Number.isSafeInteger(crop)) throw new Problem(422, 'Invalid cursor.');
  return { rank, crop };
}

export const formatStyleQueueCursor = (rank: number, crop: number) => `${rank}:${crop}`;

/** Keyset scan over `style_queue` using `style_queue_rank(run, rank, crop)` with PK joins to `crops`/`reviews`. */
export const styleQueuePageQuery = (after: boolean) => `SELECT
  q.crop, q.cut, q.revision, q.input_style, q.rank, q.reason, q.predicted, q.predicted_alt, q.confidence, q.margin,
  c.cut AS live_cut, c.revision AS live_revision, c.style AS live_style, (r.x IS NOT NULL) AS has_review_box
  FROM style_queue q INDEXED BY style_queue_rank
  LEFT JOIN crops c ON c.id = q.crop
  LEFT JOIN reviews r ON r.crop = q.crop
  WHERE q.run = ?1${after ? ' AND (q.rank > ?2 OR (q.rank = ?2 AND q.crop > ?3))' : ''}
  ORDER BY q.rank, q.crop
  LIMIT ${after ? '?4' : '?2'}`;

/** Serve one page of active-learning style review candidates. */
export async function styleQueueListing(env: Env, ctx: ExecutionContext, url: URL): Promise<Json> {
  const q = url.searchParams;
  for (const key of q.keys()) {
    if (!ALLOWED_PARAMS.has(key)) throw new Problem(422, `Unsupported filter: ${key}.`);
  }
  const limit = integer(q, 'limit', STYLE_QUEUE_LIMIT_DEFAULT, STYLE_QUEUE_LIMIT_MAX);
  const cursor = parseStyleQueueCursor(q.get('cursor'));
  const requestedRun = q.get('run')?.trim() || null;

  const activeRunId = requestedRun
    ?? (await env.ATLAS.prepare("SELECT value FROM site WHERE key='style_queue_run'").first<{ value: string }>())?.value
    ?? null;
  if (!activeRunId) {
    return { run: null, build: null, manifest: null, items: [], next: null, has_more: false, examined: 0, skipped_stale: 0 };
  }

  const [runRow, buildRow] = await Promise.all([
    env.ATLAS.prepare('SELECT id, build, manifest, status, created_at FROM style_runs WHERE id = ?').bind(activeRunId).first<RunRow>(),
    env.ATLAS.prepare("SELECT key FROM codes WHERE field='build' LIMIT 1").first<{ key: string }>(),
  ]);
  if (!runRow || runRow.status !== 'ready') {
    return { run: null, build: null, manifest: null, items: [], next: null, has_more: false, examined: 0, skipped_stale: 0 };
  }
  if (buildRow && runRow.build !== buildRow.key) {
    return { run: runRow.id, build: runRow.build, manifest: runRow.manifest, stale_build: true, items: [], next: null, has_more: false, examined: 0, skipped_stale: 0 };
  }

  const scanLimit = Math.min(STYLE_QUEUE_SCAN_MAX, Math.max(limit * 4, limit + 1));
  const stmt = cursor
    ? env.ATLAS.prepare(styleQueuePageQuery(true)).bind(runRow.id, cursor.rank, cursor.crop, scanLimit + 1)
    : env.ATLAS.prepare(styleQueuePageQuery(false)).bind(runRow.id, scanLimit + 1);
  const fetched = (await stmt.all<QueueCandidate>()).results;
  const moreInScan = fetched.length > scanLimit;
  const window = fetched.slice(0, scanLimit);

  const valid: QueueCandidate[] = [];
  let examined = 0;
  let skippedStale = 0;
  let lastExamined: QueueCandidate | null = null;
  let stoppedEarly = false;

  for (const row of window) {
    examined++;
    lastExamined = row;
    const effectiveCut = row.live_cut === null ? null : row.live_cut + (row.has_review_box ? 1 : 0);
    const liveValid = row.live_cut !== null
      && effectiveCut === row.cut
      && row.live_revision === row.revision
      && row.live_style === row.input_style;
    if (!liveValid) {
      skippedStale++;
      continue;
    }
    valid.push(row);
    if (valid.length >= limit) {
      stoppedEarly = examined < window.length;
      break;
    }
  }

  const ids = valid.map(row => row.crop);
  const byCrop = new Map(valid.map(row => [publicId(row.crop), row]));
  const base = ids.length ? await listingItems(env, ids, { ctx }) : [];
  const items = base.map(item => {
    const meta = byCrop.get(item.id);
    return {
      ...item,
      style_prediction: meta
        ? {
            run: runRow.id,
            rank: meta.rank,
            reason: meta.reason,
            predicted: meta.predicted,
            predicted_alt: meta.predicted_alt,
            confidence: meta.confidence,
            margin: meta.margin,
          }
        : null,
    };
  });

  const hasMore = stoppedEarly || moreInScan;
  const next = hasMore && lastExamined ? formatStyleQueueCursor(lastExamined.rank, lastExamined.crop) : null;
  return {
    run: runRow.id,
    build: runRow.build,
    manifest: runRow.manifest,
    items,
    next,
    has_more: hasMore,
    examined,
    skipped_stale: skippedStale,
  };
}
