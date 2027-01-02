// Who has decided the most. Each decision that still stands counts once: every crop a round, a
// correction or a single review judged (an undone or rejected submission drops out), every archived
// written form, every form decision, every claim a person made in the ledger that they have not taken
// back, and each claim they accepted, rejected or adjudicated, once however often and whether or not an
// undo has since restored it (`planFormUndo`). A claim counts once
// however many members or rows its submission wrote. A person's claims are the ones a submission
// wrote; a source's or a model's (written by a publication, with none), one moved from the written
// forms (counted as their archived row), and the claim naming a form that a first choice writes
// beside it count as nobody's. A form claimed by the
// review that names its character counts once, as that review: the two share a submission, or, for one
// saved before they did, the claim's request names the review (`input.review`). A user counts the work of every id they hold; an
// old reviewer id nobody holds counts on its own.
//
// Reviews are each actor's running total in `actor_stats`, which every review batch and undo keeps, so
// the count survives the events D1 lets go after 90 days. The ledger, form decisions and written forms
// name their actor by its text (`actors.key`). Names come from ACCOUNTS (accounts.ts).
import { edgeCopy } from '../edgeCopy';
import { IN_LIST, people } from '../accounts';
import { topBadgesForUsers } from '../awards';
import { computeStreaksByUser } from '../dailyTasks';
import { getPreferences, hiddenFromRanking, publicBadgeUsers } from '../preferences';

type Json = Record<string, any>;
export type StandingRow = {
  key: string;
  user: string | null;
  actor: string;
  reviews: number;
  written_forms: number;
  form_decisions: number;
  claims: number;
  rulings: number;
  documents: number;
  collations: number;
  streak: number;
  total: number;
};

export const RANKING_KINDS = ['all', 'reviews', 'written_forms', 'form_decisions', 'claims', 'rulings', 'documents', 'collations', 'streak'] as const;
export type RankingKind = typeof RANKING_KINDS[number];

const KIND_COLUMN: Record<RankingKind, keyof Pick<StandingRow, 'total' | 'reviews' | 'written_forms' | 'form_decisions' | 'claims' | 'rulings' | 'documents' | 'collations' | 'streak'>> = {
  all: 'total',
  reviews: 'reviews',
  written_forms: 'written_forms',
  form_decisions: 'form_decisions',
  claims: 'claims',
  rulings: 'rulings',
  documents: 'documents',
  collations: 'collations',
  streak: 'streak',
};

export class RankingError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function parseRankingKind(raw: string | null | undefined): RankingKind {
  if (!raw || raw === 'all') return 'all';
  if ((RANKING_KINDS as readonly string[]).includes(raw)) return raw as RankingKind;
  throw new RankingError(400, `Unknown ranking kind: ${raw}`);
}

const LIMIT = 100;
const FETCH_LIMIT = LIMIT + 20;
const BATCH_SIZE = 50;
// The ranking changes slowly, so the edge keeps each response a while.
const TTL = 300;
export const STANDINGS_STAMP_KEY = 'standings_at';

/** Shared contribution contract: every decision that still stands, split by kind and merged per user. */
export const standingsSourceQuery = () => `WITH work(actor,reviews,written_forms,form_decisions,claims,rulings) AS (
    SELECT a.key,t.reviews,0,0,0,0 FROM actor_stats t JOIN actors a ON a.id=t.actor WHERE t.reviews>0
    UNION ALL SELECT actor,0,count(*),0,0,0 FROM written_forms GROUP BY actor
    UNION ALL SELECT actor,0,0,count(*),0,0 FROM form_decisions GROUP BY actor
    UNION ALL SELECT a.asserted_by,0,0,0,count(DISTINCT a.submission),0 FROM assertions a INDEXED BY assertion_person
      LEFT JOIN ledger_submissions l ON l.id=a.submission
      WHERE a.submission IS NOT NULL AND a.legacy IS NULL AND a.predicate<>'represented_by'
      AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract')
      AND NOT EXISTS (SELECT 1 FROM submissions s WHERE s.key IN (a.submission,l.actor||':'||json_extract(l.request,'$.input.review')) AND s.undone=0)
      GROUP BY a.asserted_by
    UNION ALL SELECT x.actor,0,0,0,0,count(DISTINCT coalesce((SELECT p.premise FROM assertion_premises p WHERE p.assertion=x.assertion AND p.role='restores'),x.assertion))
      FROM assertion_actions x WHERE x.action IN ('accept','reject','adjudicate') GROUP BY x.actor),
  who(key,user,actor,reviews,written_forms,form_decisions,claims,rulings) AS (
    SELECT coalesce(a.user,'actor:'||w.actor),a.user,w.actor,w.reviews,w.written_forms,w.form_decisions,w.claims,w.rulings
    FROM work w LEFT JOIN actors a ON a.key=w.actor)
  SELECT key,user,min(actor) AS actor,
    sum(reviews) AS reviews,sum(written_forms) AS written_forms,sum(form_decisions) AS form_decisions,
    sum(claims) AS claims,sum(rulings) AS rulings,0 AS documents,0 AS collations,0 AS streak,
    sum(reviews+written_forms+form_decisions+claims+rulings) AS total
  FROM who GROUP BY key HAVING total>0 ORDER BY total DESC,key`;

/** Separate query for credited Roadmap documents so the compound SELECT stays within D1's 5-term limit. */
export const documentCountsQuery = () =>
  `SELECT submitted_by AS user, count(*) AS documents FROM roadmap_submissions WHERE submitted_by IS NOT NULL AND status<>'rejected' GROUP BY submitted_by`;

/** Separate query for active collation answers (excluding cleared and skipped rows), read by covering index. */
export const collationCountsQuery = () =>
  `SELECT user_id AS user, count(*) AS collations FROM collation_answers WHERE label IS NOT NULL AND label<>'skip' GROUP BY user_id`;

function mergeStandingsExtras(
  rows: StandingRow[],
  docRows: { user: string; documents: number }[],
  collationRows: { user: string; collations: number }[],
  streaks: Map<string, number>,
): StandingRow[] {
  const byKey = new Map(rows.map(r => [r.key, { ...r, documents: r.documents ?? 0, collations: r.collations ?? 0, streak: (r.user ? streaks.get(r.user) ?? 0 : 0) }]));
  for (const d of docRows) {
    if (!d.user || d.documents <= 0) continue;
    const prev = byKey.get(d.user);
    if (prev) {
      prev.documents += d.documents;
      prev.total += d.documents;
    } else {
      byKey.set(d.user, {
        key: d.user, user: d.user, actor: d.user,
        reviews: 0, written_forms: 0, form_decisions: 0, claims: 0, rulings: 0,
        documents: d.documents, collations: 0, streak: streaks.get(d.user) ?? 0, total: d.documents,
      });
    }
  }
  for (const c of collationRows) {
    if (!c.user || c.collations <= 0) continue;
    const prev = byKey.get(c.user);
    if (prev) {
      prev.collations += c.collations;
      prev.total += c.collations;
    } else {
      byKey.set(c.user, {
        key: c.user, user: c.user, actor: c.user,
        reviews: 0, written_forms: 0, form_decisions: 0, claims: 0, rulings: 0,
        documents: 0, collations: c.collations, streak: streaks.get(c.user) ?? 0, total: c.collations,
      });
    }
  }
  return [...byKey.values()].sort((a, b) => (b.total - a.total) || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0));
}

/** Top-N live query over the contribution contract (used before the first standings refresh and in parity tests). */
export const rankingQuery = () => `${standingsSourceQuery()} LIMIT ${LIMIT}`;

/** Indexed top-N read from materialized `standings` for a given kind. */
export const standingsQuery = (kind: RankingKind = 'all', limit = LIMIT) => {
  const col = KIND_COLUMN[kind];
  const filter = kind === 'all' ? '' : ` WHERE ${col}>0`;
  return `SELECT key,user,actor,reviews,written_forms,form_decisions,claims,rulings,documents,collations,streak,total FROM standings${filter} ORDER BY ${col} DESC,key LIMIT ${limit}`;
};

/** Indexed rank-position queries for one contributor on `standings`. */
export const standingPlaceQueries = (kind: RankingKind = 'all') => {
  const col = KIND_COLUMN[kind];
  const filter = kind === 'all' ? '' : `${col}>0 AND `;
  return {
    ahead: `SELECT count(*) AS n FROM standings WHERE ${col}>?`,
    tied: `SELECT EXISTS(SELECT 1 FROM standings WHERE ${filter}${col}=? AND key<>?) AS n`,
  };
};

function standingChanged(prev: StandingRow | undefined, next: StandingRow): boolean {
  if (!prev) return true;
  return prev.user !== next.user || prev.actor !== next.actor
    || prev.reviews !== next.reviews || prev.written_forms !== next.written_forms
    || prev.form_decisions !== next.form_decisions || prev.claims !== next.claims
    || prev.rulings !== next.rulings || (prev.documents ?? 0) !== next.documents
    || (prev.collations ?? 0) !== next.collations
    || (prev.streak ?? 0) !== next.streak || prev.total !== next.total;
}

/**
 * Recompute materialized `standings` from the contribution contract and write only changed or removed rows.
 * Called by the hourly cron (`src/entry.js`).
 */
export async function refreshStandings(env: Env, now = new Date().toISOString()): Promise<{ upserted: number; deleted: number; total: number }> {
  const nowMs = Date.parse(now);
  const [[computedResult, docResult, collationResult, existingResult], streaks] = await Promise.all([
    env.ATLAS.batch([
      env.ATLAS.prepare(standingsSourceQuery()),
      env.ATLAS.prepare(documentCountsQuery()),
      env.ATLAS.prepare(collationCountsQuery()),
      env.ATLAS.prepare('SELECT key,user,actor,reviews,written_forms,form_decisions,claims,rulings,documents,collations,streak,total FROM standings'),
    ]),
    computeStreaksByUser(env, Number.isNaN(nowMs) ? Date.now() : nowMs),
  ]);
  const computed = mergeStandingsExtras(
    computedResult.results as StandingRow[],
    docResult.results as { user: string; documents: number }[],
    collationResult.results as { user: string; collations: number }[],
    streaks,
  );
  const existing = new Map((existingResult.results as StandingRow[]).map(row => [row.key, row]));
  const computedKeys = new Set(computed.map(row => row.key));

  const toUpsert = computed.filter(row => standingChanged(existing.get(row.key), row));
  const toDelete = [...existing.keys()].filter(key => !computedKeys.has(key));

  const upsertSql = `INSERT INTO standings(key,user,actor,reviews,written_forms,form_decisions,claims,rulings,documents,collations,streak,total,updated_at)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(key) DO UPDATE SET user=excluded.user,actor=excluded.actor,
      reviews=excluded.reviews,written_forms=excluded.written_forms,form_decisions=excluded.form_decisions,
      claims=excluded.claims,rulings=excluded.rulings,documents=excluded.documents,collations=excluded.collations,streak=excluded.streak,
      total=excluded.total,updated_at=excluded.updated_at`;
  for (let i = 0; i < toUpsert.length; i += BATCH_SIZE) {
    const chunk = toUpsert.slice(i, i + BATCH_SIZE);
    await env.ATLAS.batch(chunk.map(row =>
      env.ATLAS.prepare(upsertSql).bind(
        row.key, row.user ?? null, row.actor,
        row.reviews, row.written_forms, row.form_decisions, row.claims, row.rulings, row.documents, row.collations, row.streak, row.total, now,
      )));
  }

  for (let i = 0; i < toDelete.length; i += IN_LIST) {
    const chunk = toDelete.slice(i, i + IN_LIST);
    const marks = Array(chunk.length).fill('?').join(',');
    await env.ATLAS.prepare(`DELETE FROM standings WHERE key IN (${marks})`).bind(...chunk).run();
  }

  await env.ATLAS.prepare(`INSERT INTO site(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value`)
    .bind(STANDINGS_STAMP_KEY, now).run();

  return { upserted: toUpsert.length, deleted: toDelete.length, total: computed.length };
}

/** A ranked row as the page shows it: a signed-in user by name, an anonymous user by its generated name,
 *  and an id nobody holds by nothing, since an old reviewer id is all it takes to claim one. */
export function rankingRow(row: Json, place: number, tied = false): Json {
  const named = Boolean(row.user) && !row.anonymous;
  return { place, ...(tied ? { tied: true } : {}), total: row.total, user: row.user ?? null, anonymous: !named,
    name: row.user ? row.name : null, image: named ? row.image : null,
    ...(row.reviews > 0 ? { reviews: row.reviews } : {}),
    ...(row.written_forms > 0 ? { written_forms: row.written_forms } : {}),
    ...(row.form_decisions > 0 ? { form_decisions: row.form_decisions } : {}),
    ...(row.claims > 0 ? { claims: row.claims } : {}),
    ...(row.rulings > 0 ? { rulings: row.rulings } : {}),
    ...(row.documents > 0 ? { documents: row.documents } : {}),
    ...(row.collations > 0 ? { collations: row.collations } : {}),
    ...(row.badge ? { badge: row.badge } : {}),
    ...(row.streak > 0 ? { streak: row.streak } : {}) };
}

/** The ranked rows with each user's name, picture and whether it is anonymous; users who opted out of
 *  the public ranking are omitted, and a user ACCOUNTS no longer holds has no name. */
export async function rankingRows(env: Env, kind: RankingKind = 'all'): Promise<Json[]> {
  const col = KIND_COLUMN[kind];
  const stamp = await env.ATLAS.prepare('SELECT value FROM site WHERE key=?').bind(STANDINGS_STAMP_KEY).first<{ value: string }>();
  let rows: StandingRow[];
  if (stamp) {
    rows = (await env.ATLAS.prepare(standingsQuery(kind, FETCH_LIMIT)).all<StandingRow>()).results;
  } else {
    const [[liveRes, docRes, collationRes], streaks] = await Promise.all([
      env.ATLAS.batch([
        env.ATLAS.prepare(standingsSourceQuery()),
        env.ATLAS.prepare(documentCountsQuery()),
        env.ATLAS.prepare(collationCountsQuery()),
      ]),
      computeStreaksByUser(env),
    ]);
    const live = mergeStandingsExtras(
      liveRes.results as StandingRow[],
      docRes.results as { user: string; documents: number }[],
      collationRes.results as { user: string; collations: number }[],
      streaks,
    );
    rows = live
      .filter(row => row[col] > 0)
      .sort((a, b) => (b[col] - a[col]) || (a.key < b.key ? -1 : a.key > b.key ? 1 : 0))
      .slice(0, FETCH_LIMIT);
  }
  const hidden = await hiddenFromRanking(env, rows.map(row => row.user));
  const allVisible = rows.filter(row => !row.user || !hidden.has(row.user));
  const visible = allVisible.slice(0, LIMIT);
  const scoreCounts = new Map<number, number>();
  for (const row of allVisible) scoreCounts.set(row[col], (scoreCounts.get(row[col]) ?? 0) + 1);
  const visibleUsers = visible.map(row => row.user);
  const [named, badgeAllowed] = await Promise.all([
    people(env, visibleUsers),
    publicBadgeUsers(env, visibleUsers),
  ]);
  const badges = badgeAllowed.size ? await topBadgesForUsers(env, badgeAllowed.keys(), badgeAllowed) : new Map<string, string>();
  let place = 0;
  let prevScore: number | null = null;
  return visible.map((row, i) => {
    const score = row[col];
    if (score !== prevScore) {
      place = i + 1;
      prevScore = score;
    }
    const tied = (scoreCounts.get(score) ?? 0) > 1;
    const person = row.user ? named.get(row.user) : undefined;
    const badge = row.user ? badges.get(row.user) ?? null : null;
    return rankingRow({ ...row, total: score, name: person?.name ?? null, image: person?.image ?? null, anonymous: person?.anonymous ? 1 : 0, badge }, place, tied);
  });
}

/** One signed-in user's own standing and 1-based place for `kind`, even if outside the top 100 or hidden publicly. */
export async function rankingMe(env: Env, userId: string, kind: RankingKind = 'all'): Promise<Json> {
  const col = KIND_COLUMN[kind];
  const [stamp, prefs] = await Promise.all([
    env.ATLAS.prepare('SELECT value FROM site WHERE key=?').bind(STANDINGS_STAMP_KEY).first<{ value: string }>(),
    getPreferences(env, userId),
  ]);
  const hidden = !prefs.public_ranking;

  if (stamp) {
    const row = await env.ATLAS.prepare(
      'SELECT key,user,actor,reviews,written_forms,form_decisions,claims,rulings,documents,collations,streak,total FROM standings WHERE user=?',
    ).bind(userId).first<StandingRow>();
    if (!row || row[col] <= 0) {
      return {
        kind, place: null, total: 0,
        reviews: row?.reviews ?? 0, written_forms: row?.written_forms ?? 0,
        form_decisions: row?.form_decisions ?? 0, claims: row?.claims ?? 0,
        rulings: row?.rulings ?? 0, documents: row?.documents ?? 0, collations: row?.collations ?? 0, streak: row?.streak ?? 0, all_total: row?.total ?? 0, hidden,
      };
    }
    const queries = standingPlaceQueries(kind);
    const [ahead, tiedResult] = await env.ATLAS.batch<{ n: number }>([
      env.ATLAS.prepare(queries.ahead).bind(row[col]),
      env.ATLAS.prepare(queries.tied).bind(row[col], row.key),
    ]);
    const place = (ahead.results[0]?.n ?? 0) + 1;
    const tied = Boolean(tiedResult.results[0]?.n);
    return {
      kind, place, ...(tied ? { tied: true } : {}), total: row[col],
      reviews: row.reviews, written_forms: row.written_forms,
      form_decisions: row.form_decisions, claims: row.claims,
      rulings: row.rulings, documents: row.documents, collations: row.collations ?? 0, streak: row.streak ?? 0, all_total: row.total, hidden,
    };
  }

  const [[liveRes, docRes, collationRes], streaks] = await Promise.all([
    env.ATLAS.batch([
      env.ATLAS.prepare(standingsSourceQuery()),
      env.ATLAS.prepare(documentCountsQuery()),
      env.ATLAS.prepare(collationCountsQuery()),
    ]),
    computeStreaksByUser(env),
  ]);
  const live = mergeStandingsExtras(
    liveRes.results as StandingRow[],
    docRes.results as { user: string; documents: number }[],
    collationRes.results as { user: string; collations: number }[],
    streaks,
  );
  const mine = live.find(row => row.user === userId);
  if (!mine || mine[col] <= 0) {
    return {
      kind, place: null, total: 0,
      reviews: mine?.reviews ?? 0, written_forms: mine?.written_forms ?? 0,
      form_decisions: mine?.form_decisions ?? 0, claims: mine?.claims ?? 0,
      rulings: mine?.rulings ?? 0, documents: mine?.documents ?? 0, collations: mine?.collations ?? 0, streak: mine?.streak ?? 0, all_total: mine?.total ?? 0, hidden,
    };
  }
  const ranked = live.filter(row => row[col] > 0);
  const place = ranked.filter(row => row[col] > mine[col]).length + 1;
  const tied = ranked.some(row => row[col] === mine[col] && row.key !== mine.key);
  return {
    kind, place, ...(tied ? { tied: true } : {}), total: mine[col],
    reviews: mine.reviews, written_forms: mine.written_forms,
    form_decisions: mine.form_decisions, claims: mine.claims,
    rulings: mine.rulings, documents: mine.documents, collations: mine.collations ?? 0, streak: mine.streak ?? 0, all_total: mine.total, hidden,
  };
}

/** Purge cached public ranking responses across all kinds (e.g. when a user toggles public_ranking). */
export async function purgeRankingCache(origin: string): Promise<void> {
  const keys = [
    new Request(`${origin}/api/ranking`),
    ...RANKING_KINDS.map(kind => new Request(`${origin}/api/ranking?kind=${kind}`)),
  ];
  await Promise.all(keys.map(key => caches.default.delete(key).catch(() => false)));
}

export async function ranking(env: Env, url: URL, ctx: ExecutionContext): Promise<Response> {
  const kind = parseRankingKind(url.searchParams.get('kind'));
  const key = new Request(`${url.origin}/api/ranking?kind=${kind}`);
  const cached = await caches.default.match(key);
  if (cached) return cached;
  const response = Response.json({ kind, items: await rankingRows(env, kind), at: new Date().toISOString() },
    { headers: { 'cache-control': `public, max-age=${TTL}` } });
  ctx.waitUntil(caches.default.put(key, edgeCopy(response)));
  return response;
}
