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
import { IN_LIST, people } from '../accounts';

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
  total: number;
};

const LIMIT = 100;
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
    sum(claims) AS claims,sum(rulings) AS rulings,
    sum(reviews+written_forms+form_decisions+claims+rulings) AS total
  FROM who GROUP BY key HAVING total>0 ORDER BY total DESC,key`;

/** Top-N live query over the contribution contract (used before the first standings refresh and in parity tests). */
export const rankingQuery = () => `${standingsSourceQuery()} LIMIT ${LIMIT}`;

/** Indexed top-N read from materialized `standings`. */
export const standingsQuery = () =>
  `SELECT key,user,actor,reviews,written_forms,form_decisions,claims,rulings,total FROM standings ORDER BY total DESC,key LIMIT ${LIMIT}`;

function standingChanged(prev: StandingRow | undefined, next: StandingRow): boolean {
  if (!prev) return true;
  return prev.user !== next.user || prev.actor !== next.actor
    || prev.reviews !== next.reviews || prev.written_forms !== next.written_forms
    || prev.form_decisions !== next.form_decisions || prev.claims !== next.claims
    || prev.rulings !== next.rulings || prev.total !== next.total;
}

/**
 * Recompute materialized `standings` from the contribution contract and write only changed or removed rows.
 * Called by the hourly cron (`src/entry.js`).
 */
export async function refreshStandings(env: Env, now = new Date().toISOString()): Promise<{ upserted: number; deleted: number; total: number }> {
  const [computedResult, existingResult] = await Promise.all([
    env.ATLAS.prepare(standingsSourceQuery()).all<StandingRow>(),
    env.ATLAS.prepare('SELECT key,user,actor,reviews,written_forms,form_decisions,claims,rulings,total FROM standings').all<StandingRow>(),
  ]);
  const computed = computedResult.results;
  const existing = new Map(existingResult.results.map(row => [row.key, row]));
  const computedKeys = new Set(computed.map(row => row.key));

  const toUpsert = computed.filter(row => standingChanged(existing.get(row.key), row));
  const toDelete = [...existing.keys()].filter(key => !computedKeys.has(key));

  const upsertSql = `INSERT INTO standings(key,user,actor,reviews,written_forms,form_decisions,claims,rulings,total,updated_at)
    VALUES(?,?,?,?,?,?,?,?,?,?)
    ON CONFLICT(key) DO UPDATE SET user=excluded.user,actor=excluded.actor,
      reviews=excluded.reviews,written_forms=excluded.written_forms,form_decisions=excluded.form_decisions,
      claims=excluded.claims,rulings=excluded.rulings,total=excluded.total,updated_at=excluded.updated_at`;
  for (let i = 0; i < toUpsert.length; i += BATCH_SIZE) {
    const chunk = toUpsert.slice(i, i + BATCH_SIZE);
    await env.ATLAS.batch(chunk.map(row =>
      env.ATLAS.prepare(upsertSql).bind(
        row.key, row.user ?? null, row.actor,
        row.reviews, row.written_forms, row.form_decisions, row.claims, row.rulings, row.total, now,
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
export function rankingRow(row: Json, place: number): Json {
  const named = Boolean(row.user) && !row.anonymous;
  return { place, total: row.total, user: row.user ?? null, anonymous: !named,
    name: row.user ? row.name : null, image: named ? row.image : null };
}

/** The ranked rows with each user's name, picture and whether it is anonymous; a user ACCOUNTS no longer
 *  holds has none. Reads materialized `standings` once populated, falling back to `rankingQuery()` before first refresh. */
export async function rankingRows(env: Env): Promise<Json[]> {
  const stamp = await env.ATLAS.prepare('SELECT value FROM site WHERE key=?').bind(STANDINGS_STAMP_KEY).first<{ value: string }>();
  const rows = (await env.ATLAS.prepare(stamp ? standingsQuery() : rankingQuery()).all<Json>()).results;
  const named = await people(env, rows.map(row => row.user));
  return rows.map((row, i) => {
    const person = row.user ? named.get(row.user) : undefined;
    return rankingRow({ ...row, name: person?.name ?? null, image: person?.image ?? null, anonymous: person?.anonymous ? 1 : 0 }, i + 1);
  });
}

export async function ranking(env: Env, url: URL, ctx: ExecutionContext): Promise<Response> {
  const key = new Request(`${url.origin}/api/ranking`);
  const cached = await caches.default.match(key);
  if (cached) return cached;
  const response = Response.json({ items: await rankingRows(env), at: new Date().toISOString() },
    { headers: { 'cache-control': `public, max-age=${TTL}` } });
  ctx.waitUntil(caches.default.put(key, response.clone()));
  return response;
}
