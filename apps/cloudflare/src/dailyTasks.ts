// Daily tasks and active-day rhythm computed in each contributor's IANA timezone.
// Reads strictly user-scoped, indexed 32-day windows from ATLAS (`submission_actor`,
// `form_decision_actor`, `assertion_actor`, `action_actor`) with zero extra write amplification.
import { IN_LIST } from './accounts';
import { getPreferences } from './preferences';

export type DailyTask = {
  id: 'review_session' | 'form_work' | 'claim_work';
  progress: number;
  target: number;
  done: boolean;
};

export type DailyTasksPayload = {
  enabled: boolean;
  timezone: string;
  today: string;
  tasks: DailyTask[];
  active_days_30d: number;
  active_days_week: number;
  current_run: number;
};

const DAY_MS = 86_400_000;
const WINDOW_DAYS = 32;

/** Format a Unix ms timestamp or ISO string into `YYYY-MM-DD` in the given IANA timezone. */
export function localDateKey(at: number | string, timeZone: string): string {
  const date = typeof at === 'number' ? new Date(at) : new Date(at);
  if (Number.isNaN(date.getTime())) return '';
  try {
    return new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(date);
  } catch {
    return date.toISOString().slice(0, 10);
  }
}

/** Step a `YYYY-MM-DD` calendar date back by `days` days (UTC noon arithmetic avoids DST drift). */
export function shiftDateKey(dateKey: string, deltaDays: number): string {
  const [y, m, d] = dateKey.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays, 12, 0, 0));
  return dt.toISOString().slice(0, 10);
}

/** Compute consecutive active calendar days ending on `today` (or yesterday if not yet active today). */
export function computeRun(activeDates: Set<string>, today: string): number {
  let cursor = activeDates.has(today) ? today : shiftDateKey(today, -1);
  let run = 0;
  while (activeDates.has(cursor)) {
    run++;
    cursor = shiftDateKey(cursor, -1);
  }
  return run;
}

const marks = (n: number) => Array(n).fill('?').join(',');

export async function userDailyTasks(env: Env, userId: string, nowMs = Date.now()): Promise<DailyTasksPayload> {
  const prefs = await getPreferences(env, userId);
  const tz = prefs.timezone || 'UTC';
  const today = localDateKey(nowMs, tz);
  if (!prefs.gamification_ui) {
    return { enabled: false, timezone: tz, today, tasks: [], active_days_30d: 0, active_days_week: 0, current_run: 0 };
  }

  const actorRows = (await env.ATLAS.prepare('SELECT id,key FROM actors WHERE user=? LIMIT ?')
    .bind(userId, IN_LIST).all<{ id: number; key: string }>()).results;

  if (!actorRows.length) {
    return {
      enabled: true,
      timezone: tz,
      today,
      tasks: [
        { id: 'review_session', progress: 0, target: 1, done: false },
        { id: 'form_work', progress: 0, target: 1, done: false },
        { id: 'claim_work', progress: 0, target: 1, done: false },
      ],
      active_days_30d: 0,
      active_days_week: 0,
      current_run: 0,
    };
  }

  const actorIds = actorRows.map(r => r.id);
  const actorKeys = actorRows.map(r => r.key);
  const sinceMs = nowMs - WINDOW_DAYS * DAY_MS;
  const sinceIso = new Date(sinceMs).toISOString();

  const [subRes, formRes, claimRes, actionRes] = await env.ATLAS.batch([
    env.ATLAS.prepare(
      `SELECT at FROM submissions WHERE actor IN (${marks(actorIds.length)}) AND at>=? AND undone=0`,
    ).bind(...actorIds, sinceMs),
    env.ATLAS.prepare(
      `SELECT at FROM form_decisions WHERE actor IN (${marks(actorKeys.length)}) AND at>=?`,
    ).bind(...actorKeys, sinceIso),
    env.ATLAS.prepare(
      `SELECT predicate,asserted_at AS at FROM assertions
       WHERE asserted_by IN (${marks(actorKeys.length)}) AND asserted_at>=?
         AND submission IS NOT NULL AND legacy IS NULL AND predicate<>'represented_by'
         AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=assertions.id AND x.action='retract')`,
    ).bind(...actorKeys, sinceIso),
    env.ATLAS.prepare(
      `SELECT at FROM assertion_actions
       WHERE action IN ('accept','reject','adjudicate') AND actor IN (${marks(actorKeys.length)}) AND at>=?`,
    ).bind(...actorKeys, sinceIso),
  ]);

  const activeDates = new Set<string>();
  let todayReviews = 0;
  let todayForms = 0;
  let todayClaims = 0;

  for (const row of subRes.results as { at: number }[]) {
    const day = localDateKey(row.at, tz);
    if (!day) continue;
    activeDates.add(day);
    if (day === today) todayReviews++;
  }
  for (const row of formRes.results as { at: string }[]) {
    const day = localDateKey(row.at, tz);
    if (!day) continue;
    activeDates.add(day);
    if (day === today) todayForms++;
  }
  for (const row of claimRes.results as { predicate: string; at: string }[]) {
    const day = localDateKey(row.at, tz);
    if (!day) continue;
    activeDates.add(day);
    if (day === today) {
      if (row.predicate === 'has_form' || row.predicate === 'has_structure') todayForms++;
      todayClaims++;
    }
  }
  for (const row of actionRes.results as { at: string }[]) {
    const day = localDateKey(row.at, tz);
    if (!day) continue;
    activeDates.add(day);
    if (day === today) todayClaims++;
  }

  const cutoff30 = shiftDateKey(today, -29);
  const cutoff7 = shiftDateKey(today, -6);
  let active30 = 0;
  let active7 = 0;
  for (const day of activeDates) {
    if (day <= today && day >= cutoff30) active30++;
    if (day <= today && day >= cutoff7) active7++;
  }

  return {
    enabled: true,
    timezone: tz,
    today,
    tasks: [
      { id: 'review_session', progress: Math.min(todayReviews, 1), target: 1, done: todayReviews >= 1 },
      { id: 'form_work', progress: Math.min(todayForms, 1), target: 1, done: todayForms >= 1 },
      { id: 'claim_work', progress: Math.min(todayClaims, 1), target: 1, done: todayClaims >= 1 },
    ],
    active_days_30d: active30,
    active_days_week: active7,
    current_run: computeRun(activeDates, today),
  };
}
