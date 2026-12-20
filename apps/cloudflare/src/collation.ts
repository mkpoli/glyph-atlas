// Answers to the collation on /stemma: readers compare the headwords of two printings of 《篇海》 one
// pair at a time and say how they differ. Each signed-in user keeps one answer per pair, the latest
// they gave; the page shows how many people gave each label. The pairs are fixed by
// `scripts/build_pianhai_collation.py`, which writes the ids this module takes answers for.
import PAIRS from './collationPairs.json';

export const WORK = 'pianhai';
/** The labels a pair may get (`collation.js` in the review app), and `skip` for one put off. */
export const LABELS = ['err', 'wrongchar', 'repl', 'diff', 'ucv', 'stroke', 'carve', 'none', 'pair', 'crop', 'added', 'unpaired', 'skip'] as const;
/** Answers one request may carry. Each is one statement of a batch. */
export const MAX_ANSWERS = 50;
/** Answers `mineAnswers` reads; above the number of pairs, so a user's own are always all read. */
export const MAX_MINE = 12000;
/** Distinct pairs `addedPairs` reads; above the number of pairs, so every marked addition is included. */
export const MAX_ADDED = 12000;

const PAIR_SET = new Set<string>(PAIRS as string[]);
const LABEL_SET = new Set<string>(LABELS);
const EDITION_WORK_RE = /^([a-z0-9-]{2,48})\|([a-z0-9-]{2,48})$/;
const CROP_PAIR_RE = /^[0-9a-hjkmnp-tv-z]{0,12}\|[0-9a-hjkmnp-tv-z]{0,12}$/;

export class CollationError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export type Answer = { pair: string; label: string | null; style: boolean; wrong: 'c' | 'z' | null; at: number };
export type Tally = { labels: Record<string, number>; style: number; wrong: { c: number; z: number }; total: number };
type Row = { label: string | null; style: number; wrong: string | null };

// One pair's answers, read by the primary key's (work, pair) prefix: as many rows as people answered it.
export const PAIR_SQL = 'SELECT label, style, wrong FROM collation_answers WHERE work = ?1 AND pair = ?2';
export const MINE_PAIR_SQL = 'SELECT label, style, wrong, updated_at FROM collation_answers WHERE work = ?1 AND pair = ?2 AND user_id = ?3';
// A user's answers, by `idx_collation_answers_user(user_id, work)`. `INDEXED BY` keeps the planner
// off the primary key's `work` prefix while using both index columns.
export const MINE_SQL = 'SELECT pair, label, style, wrong, updated_at FROM collation_answers INDEXED BY idx_collation_answers_user WHERE user_id = ?1 AND work = ?2 LIMIT ?3';
// Distinct pairs given a label (e.g. `added`), read by covering index `idx_collation_answers_work_label`.
export const ADDED_SQL = 'SELECT DISTINCT pair FROM collation_answers WHERE work = ?1 AND label = ?2 AND label IS NOT NULL LIMIT ?3';
// An answer replaces only an older one, so a save that arrives late never undoes a newer answer, and
// one sent again writes nothing. A cleared answer stays as a row with no label for the same reason.
export const UPSERT_SQL = `INSERT INTO collation_answers (work, pair, user_id, label, style, wrong, created_at, updated_at)
  VALUES (?1, ?2, ?3, ?4, ?5, ?6, ?7, ?7)
  ON CONFLICT (work, pair, user_id) DO UPDATE SET label = excluded.label, style = excluded.style,
    wrong = excluded.wrong, updated_at = excluded.updated_at
  WHERE excluded.updated_at > collation_answers.updated_at`;

export function isWork(value: unknown): value is string {
  if (typeof value !== 'string') return false;
  if (value === WORK) return true;
  const match = EDITION_WORK_RE.exec(value);
  return Boolean(match && match[1] !== match[2]);
}

export function isPair(value: unknown, work: string = WORK): value is string {
  if (typeof value !== 'string') return false;
  if (work === WORK) return PAIR_SET.has(value);
  return isWork(work) && value !== '|' && CROP_PAIR_RE.test(value);
}

/** An answer as a request writes it; `now` bounds its time, which the browser gives. */
export function parseAnswer(raw: unknown, now: number, work: string = WORK): Answer {
  const input = (raw && typeof raw === 'object' ? raw : {}) as Record<string, unknown>;
  if (!isPair(input.pair, work)) throw new CollationError(400, 'Unknown pair.');
  const label = input.label ?? null;
  if (label !== null && (typeof label !== 'string' || !LABEL_SET.has(label))) throw new CollationError(400, 'Unknown label.');
  const wrong = input.wrong ?? null;
  if (wrong !== null && wrong !== 'c' && wrong !== 'z') throw new CollationError(400, 'A wrong side is c or z.');
  if (input.style !== undefined && typeof input.style !== 'boolean') throw new CollationError(400, 'style is true or false.');
  const at = typeof input.at === 'number' && Number.isSafeInteger(input.at) && input.at > 0 ? Math.min(input.at, now) : now;
  return { pair: input.pair, label: label as string | null, style: input.style === true, wrong, at };
}

export function tally(rows: Row[]): Tally {
  const out: Tally = { labels: {}, style: 0, wrong: { c: 0, z: 0 }, total: 0 };
  for (const row of rows) {
    if (row.label) { out.labels[row.label] = (out.labels[row.label] ?? 0) + 1; out.total += 1; }
    if (row.style) out.style += 1;
    if (row.wrong === 'c' || row.wrong === 'z') out.wrong[row.wrong] += 1;
  }
  return out;
}

const answerOf = (pair: string, row: Row & { updated_at: number }): Answer =>
  ({ pair, label: row.label, style: Boolean(row.style), wrong: row.wrong === 'c' || row.wrong === 'z' ? row.wrong : null, at: Number(row.updated_at) });

/** How people answered one pair, and the user's own answer when someone is signed in. */
export async function pairAnswers(env: Env, pair: unknown, userId: string | null, work: unknown = WORK): Promise<{ pair: string; tally: Tally; mine: Answer | null }> {
  const targetWork = work == null || work === '' ? WORK : work;
  if (!isWork(targetWork)) throw new CollationError(400, 'Unknown work.');
  if (!isPair(pair, targetWork)) throw new CollationError(400, 'Unknown pair.');
  const all = env.ATLAS.prepare(PAIR_SQL).bind(targetWork, pair);
  if (!userId) return { pair, tally: tally((await all.all<Row>()).results ?? []), mine: null };
  const [rows, own] = await env.ATLAS.batch([all, env.ATLAS.prepare(MINE_PAIR_SQL).bind(targetWork, pair, userId)]);
  const mine = (own.results?.[0] as (Row & { updated_at: number }) | undefined) ?? null;
  return { pair, tally: tally((rows.results ?? []) as Row[]), mine: mine ? answerOf(pair, mine) : null };
}

/** Every answer the user gave for a collation work. */
export async function mineAnswers(env: Env, userId: string, work: unknown = WORK): Promise<{ answers: Answer[] }> {
  const targetWork = work == null || work === '' ? WORK : work;
  if (!isWork(targetWork)) throw new CollationError(400, 'Unknown work.');
  const rows = (await env.ATLAS.prepare(MINE_SQL).bind(userId, targetWork, MAX_MINE).all<Row & { pair: string; updated_at: number }>()).results ?? [];
  return { answers: rows.map(row => answerOf(row.pair, row)) };
}

/** Distinct pairs reviewers have marked as `added`, extending the initial concordance list dynamically. */
export async function addedPairs(env: Env, work: unknown = WORK): Promise<{ pairs: string[] }> {
  const targetWork = work == null || work === '' ? WORK : work;
  if (!isWork(targetWork)) throw new CollationError(400, 'Unknown work.');
  const rows = (await env.ATLAS.prepare(ADDED_SQL).bind(targetWork, 'added', MAX_ADDED).all<{ pair: string }>()).results ?? [];
  return { pairs: rows.map(row => row.pair) };
}

/** Record a user's answers, `{ work?, answers: [...] }`; a request with one answer hears how its pair stands now. */
export async function saveAnswers(env: Env, userId: string, input: Record<string, unknown>, now = Date.now()): Promise<{ saved: number; tally?: Tally }> {
  const targetWork = input?.work == null || input.work === '' ? WORK : input.work;
  if (!isWork(targetWork)) throw new CollationError(400, 'Unknown work.');
  const list = input?.answers;
  if (!Array.isArray(list) || !list.length) throw new CollationError(400, 'Provide answers.');
  if (list.length > MAX_ANSWERS) throw new CollationError(400, `Send at most ${MAX_ANSWERS} answers at once.`);
  const answers = list.map(raw => parseAnswer(raw, now, targetWork));
  const writes = answers.map(a => env.ATLAS.prepare(UPSERT_SQL).bind(targetWork, a.pair, userId, a.label, a.style ? 1 : 0, a.wrong, a.at));
  if (answers.length > 1) {
    await env.ATLAS.batch(writes);
    return { saved: answers.length };
  }
  const results = await env.ATLAS.batch([...writes, env.ATLAS.prepare(PAIR_SQL).bind(targetWork, answers[0].pair)]);
  return { saved: 1, tally: tally((results[1].results ?? []) as Row[]) };
}
