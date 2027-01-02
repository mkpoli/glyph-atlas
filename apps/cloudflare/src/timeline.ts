// Live site history & growth metrics for the /timeline page.
// Reads compact precomputed/small tables (site.collection, standings aggregates, imports,
// submissions by day, roadmap_submissions count, and ACCOUNTS user signups) and edge-caches for 1 hour.
import { edgeCopy } from './edgeCopy';

export type GrowthPoint = {
  day: string;
  count: number;
  cum: number;
};

export type UserGrowthPoint = {
  day: string;
  named: number;
  total: number;
  cum_named: number;
  cum_total: number;
};

export type CorpusBreakdown = {
  key: string;
  crops: number;
  pages: number;
  books: number;
};

export type SiteTimelineStats = {
  at: string;
  totals: {
    crops: number;
    pages: number;
    books: number;
    graphemes: number;
    dictionaries: number;
    publications: number;
    users_named: number;
    users_total: number;
    contributors: number;
    decisions: number;
    roadmap_proposals: number;
  };
  publications_growth: GrowthPoint[];
  reviews_growth: GrowthPoint[];
  top_corpora: CorpusBreakdown[];
  user_growth: UserGrowthPoint[];
};

const TTL = 3600;

function toCumulative(rows: { day: string; n: number }[]): GrowthPoint[] {
  let cum = 0;
  const out: GrowthPoint[] = [];
  for (const r of rows) {
    if (!r.day) continue;
    const count = Number.isFinite(Number(r.n)) ? Number(r.n) : 0;
    cum += count;
    out.push({ day: r.day, count, cum });
  }
  return out;
}

export async function siteTimelineStats(env: Env, now = new Date().toISOString()): Promise<SiteTimelineStats> {
  const [atlasBatch, userRes] = await Promise.all([
    env.ATLAS.batch([
      env.ATLAS.prepare("SELECT value FROM site WHERE key='collection'"),
      env.ATLAS.prepare(
        `SELECT count(*) AS contributors,
                coalesce(sum(total),0) AS decisions
         FROM standings`,
      ),
      env.ATLAS.prepare(
        `SELECT count(*) AS n FROM roadmap_submissions WHERE status<>'rejected'`,
      ),
      env.ATLAS.prepare(
        `SELECT substr(datetime(at,'unixepoch'),1,10) AS day, count(*) AS n
         FROM imports
         WHERE stamp LIKE 'pub:%'
         GROUP BY day
         ORDER BY day`,
      ),
      env.ATLAS.prepare(
        `SELECT substr(datetime(at/1000,'unixepoch'),1,10) AS day, count(*) AS n
         FROM submissions
         WHERE undone=0 AND at>0
         GROUP BY day
         ORDER BY day`,
      ),
    ]),
    env.ACCOUNTS.prepare(
      `SELECT substr(createdAt,1,10) AS day,
              count(*) AS total,
              sum(CASE WHEN name NOT LIKE 'anon-%' THEN 1 ELSE 0 END) AS named
       FROM "user"
       WHERE createdAt IS NOT NULL
       GROUP BY day
       ORDER BY day`,
    ).all<{ day: string; total: number; named: number }>(),
  ]);

  let published: Record<string, unknown> = {};
  const collectionRaw = (atlasBatch[0].results[0] as { value?: string } | undefined)?.value;
  if (collectionRaw) {
    try {
      const parsed = JSON.parse(collectionRaw);
      if (parsed?.published && typeof parsed.published === 'object') published = parsed.published;
    } catch { /* Ignore malformed cache entry. */ }
  }

  const safeNum = (v: unknown): number => {
    const n = Number(v ?? 0);
    return Number.isFinite(n) ? n : 0;
  };
  const countSources = (p: Record<string, unknown>): number => {
    if (p.by_prefix && typeof p.by_prefix === 'object') return Object.keys(p.by_prefix).length;
    const d = p.dictionaries;
    if (typeof d === 'number' && Number.isFinite(d)) return d;
    if (Array.isArray(d)) return d.length;
    if (d && typeof d === 'object') return Object.keys(d).length;
    return 0;
  };

  const top_corpora: CorpusBreakdown[] = [];
  if (published.by_prefix && typeof published.by_prefix === 'object') {
    for (const [key, val] of Object.entries(published.by_prefix as Record<string, any>)) {
      if (!val || typeof val !== 'object') continue;
      const crops = safeNum(val.crops);
      if (crops <= 0) continue;
      top_corpora.push({
        key,
        crops,
        pages: safeNum(val.pages),
        books: safeNum(val.books),
      });
    }
    top_corpora.sort((a, b) => b.crops - a.crops);
  }

  const standingRow = (atlasBatch[1].results[0] as { contributors?: number; decisions?: number } | undefined) ?? {};
  const proposalRow = (atlasBatch[2].results[0] as { n?: number } | undefined) ?? {};
  const publications_growth = toCumulative(atlasBatch[3].results as { day: string; n: number }[]);
  const reviews_growth = toCumulative(atlasBatch[4].results as { day: string; n: number }[]);

  let cumNamed = 0;
  let cumTotal = 0;
  const user_growth: UserGrowthPoint[] = [];
  for (const row of userRes.results) {
    if (!row.day) continue;
    const named = safeNum(row.named);
    const total = safeNum(row.total);
    cumNamed += named;
    cumTotal += total;
    user_growth.push({
      day: row.day,
      named,
      total,
      cum_named: cumNamed,
      cum_total: cumTotal,
    });
  }

  return {
    at: now,
    totals: {
      crops: safeNum(published.crops),
      pages: safeNum(published.pages),
      books: safeNum(published.books),
      graphemes: safeNum(published.graphemes),
      dictionaries: countSources(published),
      publications: publications_growth.length ? publications_growth[publications_growth.length - 1].cum : 0,
      users_named: cumNamed,
      users_total: cumTotal,
      contributors: safeNum(standingRow.contributors),
      decisions: safeNum(standingRow.decisions),
      roadmap_proposals: safeNum(proposalRow.n),
    },
    publications_growth,
    reviews_growth,
    top_corpora: top_corpora.slice(0, 12),
    user_growth,
  };
}

export async function timelineRoute(env: Env, url: URL, ctx: ExecutionContext): Promise<Response> {
  const key = new Request(`${url.origin}/api/timeline`);
  const cached = await caches.default.match(key);
  if (cached) return cached;
  const body = await siteTimelineStats(env);
  const response = Response.json(body, {
    headers: { 'cache-control': `public, max-age=${TTL}`, 'x-content-type-options': 'nosniff' },
  });
  ctx.waitUntil(caches.default.put(key, edgeCopy(response)));
  return response;
}
