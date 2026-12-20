// Daily tasks, streak tracking, and streak freeze protection computed in each contributor's IANA timezone.
// Reads strictly user-scoped, indexed 32-day windows from ATLAS (`submission_actor`,
// `form_decision_actor`, `assertion_actor`, `action_actor`) and primary-key `streak_freezes` from ACCOUNTS.
import { IN_LIST } from './accounts';
import { getPreferences } from './preferences';

export type DailyTask = {
  id: 'review_session' | 'form_work' | 'claim_work';
  progress: number;
  target: number;
  done: boolean;
};

export type CalendarDay = {
  date: string;
  status: 'active' | 'frozen' | 'empty';
};

export type DailyTasksPayload = {
  enabled: boolean;
  timezone: string;
  today: string;
  tasks: DailyTask[];
  active_days_30d: number;
  active_days_week: number;
  current_run: number;
  best_streak: number;
  freezes_available: number;
  freezes_max: number;
  frozen_today: boolean;
  active_today: boolean;
  auto_frozen: string[];
  days: CalendarDay[];
};

export class FreezeError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export const MAX_FREEZES = 2;
const DAY_MS = 86_400_000;
const WINDOW_DAYS = 32;
const CALENDAR_DAYS = 14;
const KEEP_FROZEN_DAYS = 40;
const REFILL_ACTIVE_DAYS = 7;

type FreezeRow = {
  available: number;
  best_streak: number;
  frozen_dates: string;
  last_refill_at: string | null;
};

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

/** Step a `YYYY-MM-DD` calendar date by `deltaDays` days (UTC noon arithmetic avoids DST drift). */
export function shiftDateKey(dateKey: string, deltaDays: number): string {
  const [y, m, d] = dateKey.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d + deltaDays, 12, 0, 0));
  return dt.toISOString().slice(0, 10);
}

/** Compute consecutive active calendar days ending on `today` (or yesterday if not yet active today).
 *  Frozen days bridge gaps without adding to the streak count. */
export function computeRun(activeDates: Set<string>, today: string, frozenDates: Set<string> = new Set()): number {
  let cursor = activeDates.has(today) || frozenDates.has(today) ? today : shiftDateKey(today, -1);
  let run = 0;
  while (activeDates.has(cursor) || frozenDates.has(cursor)) {
    if (activeDates.has(cursor)) run++;
    cursor = shiftDateKey(cursor, -1);
  }
  return run;
}

/** Auto-apply available streak freezes to bridge missed gap days immediately before `today`
 *  when doing so reconnects to an earlier active or frozen day. Never wastes freezes on an
 *  unbridgeable gap or when there is no prior activity. */
export function resolveStreakWithFreezes(
  activeDates: Set<string>,
  storedFrozen: Iterable<string>,
  available: number,
  today: string,
): {
  frozenDates: Set<string>;
  available: number;
  autoFrozen: string[];
  streak: number;
  changed: boolean;
} {
  const keepCutoff = shiftDateKey(today, -KEEP_FROZEN_DAYS);
  const frozenDates = new Set<string>();
  let pruned = false;
  for (const d of storedFrozen) {
    if (typeof d === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(d) && d >= keepCutoff && d <= today) {
      frozenDates.add(d);
    } else {
      pruned = true;
    }
  }

  let left = Math.max(0, Math.min(MAX_FREEZES, available));
  const autoFrozen: string[] = [];

  if (left > 0 && activeDates.size > 0) {
    // Check missed days immediately preceding `today` (starting at yesterday).
    const yesterday = shiftDateKey(today, -1);
    const gap: string[] = [];
    let cursor = yesterday;
    while (gap.length < left && !activeDates.has(cursor) && !frozenDates.has(cursor)) {
      gap.push(cursor);
      cursor = shiftDateKey(cursor, -1);
    }
    // Bridge only if the day right before the gap is active or already frozen.
    if (gap.length > 0 && (activeDates.has(cursor) || frozenDates.has(cursor))) {
      for (const d of gap) {
        frozenDates.add(d);
        autoFrozen.push(d);
      }
      left -= gap.length;
    }
  }

  const streak = computeRun(activeDates, today, frozenDates);
  return {
    frozenDates,
    available: left,
    autoFrozen,
    streak,
    changed: pruned || autoFrozen.length > 0,
  };
}

export function buildCalendarDays(
  activeDates: Set<string>,
  frozenDates: Set<string>,
  today: string,
  count = CALENDAR_DAYS,
): CalendarDay[] {
  const days: CalendarDay[] = [];
  for (let offset = -(count - 1); offset <= 0; offset++) {
    const date = shiftDateKey(today, offset);
    const status = activeDates.has(date) ? 'active' : frozenDates.has(date) ? 'frozen' : 'empty';
    days.push({ date, status });
  }
  return days;
}

const marks = (n: number) => Array(n).fill('?').join(',');

function parseFrozenDates(raw: string | null | undefined): string[] {
  if (!raw) return [];
  try {
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x): x is string => typeof x === 'string') : [];
  } catch {
    return [];
  }
}

async function readFreezeRow(env: Env, userId: string): Promise<FreezeRow | null> {
  return await env.ACCOUNTS.prepare(
    'SELECT available,best_streak,frozen_dates,last_refill_at FROM streak_freezes WHERE user=?',
  ).bind(userId).first<FreezeRow>();
}

async function writeFreezeRow(
  env: Env,
  userId: string,
  available: number,
  bestStreak: number,
  frozenDates: Set<string>,
  lastRefillAt: string | null,
  nowMs: number,
): Promise<void> {
  const sorted = [...frozenDates].sort();
  await env.ACCOUNTS.prepare(
    `INSERT INTO streak_freezes (user,available,best_streak,frozen_dates,last_refill_at,updated_at)
     VALUES (?,?,?,?,?,?)
     ON CONFLICT(user) DO UPDATE SET
       available=excluded.available,
       best_streak=excluded.best_streak,
       frozen_dates=excluded.frozen_dates,
       last_refill_at=excluded.last_refill_at,
       updated_at=excluded.updated_at`,
  ).bind(userId, available, bestStreak, JSON.stringify(sorted), lastRefillAt, new Date(nowMs).toISOString()).run();
}

export async function userDailyTasks(env: Env, userId: string, nowMs = Date.now()): Promise<DailyTasksPayload> {
  const prefs = await getPreferences(env, userId);
  const tz = prefs.timezone || 'UTC';
  const today = localDateKey(nowMs, tz);
  if (!prefs.gamification_ui) {
    return {
      enabled: false,
      timezone: tz,
      today,
      tasks: [],
      active_days_30d: 0,
      active_days_week: 0,
      current_run: 0,
      best_streak: 0,
      freezes_available: 0,
      freezes_max: MAX_FREEZES,
      frozen_today: false,
      active_today: false,
      auto_frozen: [],
      days: [],
    };
  }

  const [actorRes, freezeRow] = await Promise.all([
    env.ATLAS.prepare('SELECT id,key FROM actors WHERE user=? LIMIT ?').bind(userId, IN_LIST).all<{ id: number; key: string }>(),
    readFreezeRow(env, userId),
  ]);
  const actorRows = actorRes.results;
  const storedAvailable = freezeRow ? freezeRow.available : MAX_FREEZES;
  const storedBest = freezeRow ? freezeRow.best_streak : 0;
  const storedFrozen = parseFrozenDates(freezeRow?.frozen_dates);
  let lastRefillAt = freezeRow?.last_refill_at ?? null;

  const activeDates = new Set<string>();
  let todayReviews = 0;
  let todayForms = 0;
  let todayClaims = 0;

  const sinceMs = nowMs - WINDOW_DAYS * DAY_MS;
  const sinceIso = new Date(sinceMs).toISOString();

  const [pageCropRes, docRes, collationRes] = await env.ATLAS.batch([
    env.ATLAS.prepare(
      'SELECT created_at AS at FROM page_crops WHERE user=? AND active=1 AND created_at>=?',
    ).bind(userId, sinceMs),
    env.ATLAS.prepare(
      `SELECT created_at AS at FROM roadmap_submissions WHERE submitted_by=? AND status<>'rejected' AND created_at>=?`,
    ).bind(userId, sinceIso),
    env.ATLAS.prepare(
      `SELECT updated_at AS at FROM collation_answers WHERE user_id=? AND label IS NOT NULL AND label<>'skip' AND updated_at>=?`,
    ).bind(userId, sinceMs),
  ]);
  for (const row of pageCropRes.results as { at: number }[]) {
    const day = localDateKey(row.at, tz);
    if (!day) continue;
    activeDates.add(day);
    if (day === today) todayReviews++;
  }
  for (const row of docRes.results as { at: string }[]) {
    const day = localDateKey(row.at, tz);
    if (!day) continue;
    activeDates.add(day);
  }
  for (const row of collationRes.results as { at: number }[]) {
    const day = localDateKey(row.at, tz);
    if (!day) continue;
    activeDates.add(day);
    if (day === today) todayReviews++;
  }

  if (actorRows.length) {
    const actorIds = actorRows.map(r => r.id);
    const actorKeys = actorRows.map(r => r.key);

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
  }

  const cutoff30 = shiftDateKey(today, -29);
  const cutoff7 = shiftDateKey(today, -6);
  let active30 = 0;
  let active7 = 0;
  for (const day of activeDates) {
    if (day <= today && day >= cutoff30) active30++;
    if (day <= today && day >= cutoff7) active7++;
  }

  const resolved = resolveStreakWithFreezes(activeDates, storedFrozen, storedAvailable, today);
  let available = resolved.available;
  let needsSave = resolved.changed;

  // Weekly freeze refill: earn +1 freeze (up to MAX_FREEZES) when active at least 7 days in the last 30d.
  const refillCutoff = shiftDateKey(today, -7);
  if (available < MAX_FREEZES && active30 >= REFILL_ACTIVE_DAYS && (!lastRefillAt || lastRefillAt <= refillCutoff)) {
    available = Math.min(MAX_FREEZES, available + 1);
    lastRefillAt = today;
    needsSave = true;
  }

  const bestStreak = Math.max(storedBest, resolved.streak);
  if (bestStreak > storedBest) needsSave = true;

  if (needsSave) {
    await writeFreezeRow(env, userId, available, bestStreak, resolved.frozenDates, lastRefillAt, nowMs);
  }

  const activeToday = activeDates.has(today);
  const frozenToday = !activeToday && resolved.frozenDates.has(today);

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
    current_run: resolved.streak,
    best_streak: bestStreak,
    freezes_available: available,
    freezes_max: MAX_FREEZES,
    frozen_today: frozenToday,
    active_today: activeToday,
    auto_frozen: resolved.autoFrozen,
    days: buildCalendarDays(activeDates, resolved.frozenDates, today),
  };
}

/** Proactively apply a streak freeze to `today` in the contributor's timezone. */
export async function freezeToday(env: Env, userId: string, nowMs = Date.now()): Promise<DailyTasksPayload> {
  const current = await userDailyTasks(env, userId, nowMs);
  if (!current.enabled) throw new FreezeError(400, 'Daily tasks are hidden in preferences.');
  if (current.active_today) throw new FreezeError(400, 'You are already active today.');
  if (current.frozen_today) return current;
  if (current.freezes_available <= 0) throw new FreezeError(400, 'No streak freezes available.');

  const row = await readFreezeRow(env, userId);
  const frozenSet = new Set(parseFrozenDates(row?.frozen_dates));
  frozenSet.add(current.today);
  const nextAvailable = Math.max(0, current.freezes_available - 1);
  await writeFreezeRow(env, userId, nextAvailable, current.best_streak, frozenSet, row?.last_refill_at ?? null, nowMs);

  return await userDailyTasks(env, userId, nowMs);
}

const STREAK_SCAN_DAYS = 90;

/**
 * Compute current consecutive active day streaks across all contribution kinds for every user
 * with activity in the last 90 days, respecting each user's saved IANA timezone and streak freezes.
 * Called by the hourly standings refresh (`routes/ranking.ts`).
 */
export async function computeStreaksByUser(env: Env, nowMs = Date.now()): Promise<Map<string, number>> {
  const sinceMs = nowMs - STREAK_SCAN_DAYS * DAY_MS;
  const sinceIso = new Date(sinceMs).toISOString();

  const [subsRes, formsRes, claimsRes, rulingsRes, cropsRes, docsRes, collationsRes] = await Promise.all([
    env.ATLAS.prepare(
      'SELECT a.user, s.at FROM submissions s JOIN actors a ON a.id=s.actor WHERE s.at>=? AND s.undone=0 AND a.user IS NOT NULL',
    ).bind(sinceMs).all<{ user: string; at: number }>(),
    env.ATLAS.prepare(
      'SELECT a.user, f.at FROM form_decisions f JOIN actors a ON a.key=f.actor WHERE f.at>=? AND a.user IS NOT NULL',
    ).bind(sinceIso).all<{ user: string; at: string }>(),
    env.ATLAS.prepare(
      `SELECT a.user, x.asserted_at AS at FROM assertions x JOIN actors a ON a.key=x.asserted_by
       WHERE x.asserted_at>=? AND x.submission IS NOT NULL AND x.legacy IS NULL AND x.predicate<>'represented_by'
         AND a.user IS NOT NULL
         AND NOT EXISTS (SELECT 1 FROM assertion_actions r WHERE r.assertion=x.id AND r.action='retract')`,
    ).bind(sinceIso).all<{ user: string; at: string }>(),
    env.ATLAS.prepare(
      `SELECT a.user, x.at FROM assertion_actions x JOIN actors a ON a.key=x.actor
       WHERE x.at>=? AND x.action IN ('accept','reject','adjudicate') AND a.user IS NOT NULL`,
    ).bind(sinceIso).all<{ user: string; at: string }>(),
    env.ATLAS.prepare(
      'SELECT user, created_at AS at FROM page_crops WHERE created_at>=? AND active=1 AND user IS NOT NULL',
    ).bind(sinceMs).all<{ user: string; at: number }>(),
    env.ATLAS.prepare(
      `SELECT submitted_by AS user, created_at AS at FROM roadmap_submissions
       WHERE created_at>=? AND submitted_by IS NOT NULL AND status<>'rejected'`,
    ).bind(sinceIso).all<{ user: string; at: string }>(),
    env.ATLAS.prepare(
      `SELECT user_id AS user, updated_at AS at FROM collation_answers
       WHERE updated_at>=? AND label IS NOT NULL AND label<>'skip'`,
    ).bind(sinceMs).all<{ user: string; at: number }>(),
  ]);

  const timesByUser = new Map<string, number[]>();
  const push = (user: string, ms: number) => {
    if (!user || Number.isNaN(ms)) return;
    let list = timesByUser.get(user);
    if (!list) { list = []; timesByUser.set(user, list); }
    list.push(ms);
  };
  for (const r of [...subsRes.results, ...cropsRes.results, ...collationsRes.results]) push(r.user, r.at);
  for (const r of [...formsRes.results, ...claimsRes.results, ...rulingsRes.results, ...docsRes.results]) {
    push(r.user, Date.parse(r.at));
  }

  const out = new Map<string, number>();
  const users = [...timesByUser.keys()];
  if (!users.length) return out;

  const tzByUser = new Map<string, string>();
  const frozenByUser = new Map<string, Set<string>>();
  if (env.ACCOUNTS) {
    for (let i = 0; i < users.length; i += IN_LIST) {
      const part = users.slice(i, i + IN_LIST);
      const placeholders = marks(part.length);
      const [prefRes, freezeRes] = await Promise.all([
        env.ACCOUNTS.prepare(`SELECT user,timezone FROM user_preferences WHERE user IN (${placeholders})`)
          .bind(...part).all<{ user: string; timezone: string }>(),
        env.ACCOUNTS.prepare(`SELECT user,frozen_dates FROM streak_freezes WHERE user IN (${placeholders})`)
          .bind(...part).all<{ user: string; frozen_dates: string }>(),
      ]);
      for (const row of prefRes.results) tzByUser.set(row.user, row.timezone || 'UTC');
      for (const row of freezeRes.results) frozenByUser.set(row.user, new Set(parseFrozenDates(row.frozen_dates)));
    }
  }

  for (const [user, timestamps] of timesByUser) {
    const tz = tzByUser.get(user) ?? 'UTC';
    const today = localDateKey(nowMs, tz);
    if (!today) continue;
    const activeDates = new Set<string>();
    for (const ms of timestamps) {
      const day = localDateKey(ms, tz);
      if (day) activeDates.add(day);
    }
    const run = computeRun(activeDates, today, frozenByUser.get(user) ?? new Set());
    if (run > 0) out.set(user, run);
  }
  return out;
}
