// Per-user gamification, ranking visibility, notification, and timezone preferences in ACCOUNTS.
// A user with no row receives DEFAULT_PREFERENCES; deleting the user cascades the row.
import { IN_LIST, MAX_IDS } from './accounts';

export type UserPreferences = {
  gamification_ui: boolean;
  public_ranking: boolean;
  public_badges: boolean;
  notify_awards: boolean;
  notify_work: boolean;
  notify_toasts: boolean;
  email_digest: boolean;
  timezone: string;
  seen_at: string | null;
};

type PreferenceRow = {
  gamification_ui: number;
  public_ranking: number;
  public_badges: number;
  notify_awards: number;
  notify_work: number;
  notify_toasts: number;
  email_digest: number;
  timezone: string;
  seen_at: string | null;
};

export const DEFAULT_PREFERENCES: UserPreferences = {
  gamification_ui: true,
  public_ranking: true,
  public_badges: false,
  notify_awards: true,
  notify_work: true,
  notify_toasts: false,
  email_digest: false,
  timezone: 'UTC',
  seen_at: null,
};

const BOOL_FIELDS = [
  'gamification_ui',
  'public_ranking',
  'public_badges',
  'notify_awards',
  'notify_work',
  'notify_toasts',
  'email_digest',
] as const;

export class PreferencesError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

export function isValidTimezone(tz: unknown): tz is string {
  if (typeof tz !== 'string' || tz.length === 0 || tz.length > 64) return false;
  try {
    new Intl.DateTimeFormat('en-US', { timeZone: tz });
    return true;
  } catch {
    return false;
  }
}

function fromRow(row: PreferenceRow | null): UserPreferences {
  if (!row) return { ...DEFAULT_PREFERENCES };
  return {
    gamification_ui: Boolean(row.gamification_ui),
    public_ranking: Boolean(row.public_ranking),
    public_badges: Boolean(row.public_badges),
    notify_awards: Boolean(row.notify_awards),
    notify_work: Boolean(row.notify_work),
    notify_toasts: Boolean(row.notify_toasts),
    email_digest: Boolean(row.email_digest),
    timezone: row.timezone || 'UTC',
    seen_at: row.seen_at ?? null,
  };
}

export async function getPreferences(env: Env, userId: string): Promise<UserPreferences> {
  const row = await env.ACCOUNTS.prepare(
    `SELECT gamification_ui,public_ranking,public_badges,notify_awards,notify_work,notify_toasts,email_digest,timezone,seen_at
     FROM user_preferences WHERE user=?`,
  ).bind(userId).first<PreferenceRow>();
  return fromRow(row ?? null);
}

export async function updatePreferences(
  env: Env,
  userId: string,
  input: Record<string, unknown>,
  now = new Date().toISOString(),
): Promise<UserPreferences> {
  const current = await getPreferences(env, userId);
  const next: UserPreferences = { ...current };
  for (const field of BOOL_FIELDS) {
    if (Object.hasOwn(input, field)) {
      if (typeof input[field] !== 'boolean') throw new PreferencesError(400, `${field} must be a boolean.`);
      next[field] = input[field] as boolean;
    }
  }
  if (Object.hasOwn(input, 'timezone')) {
    if (!isValidTimezone(input.timezone)) throw new PreferencesError(400, 'Invalid IANA timezone.');
    next.timezone = input.timezone;
  }
  await env.ACCOUNTS.prepare(
    `INSERT INTO user_preferences(user,gamification_ui,public_ranking,public_badges,notify_awards,notify_work,notify_toasts,email_digest,timezone,seen_at,updated_at)
     VALUES(?,?,?,?,?,?,?,?,?,?,?)
     ON CONFLICT(user) DO UPDATE SET
       gamification_ui=excluded.gamification_ui,
       public_ranking=excluded.public_ranking,
       public_badges=excluded.public_badges,
       notify_awards=excluded.notify_awards,
       notify_work=excluded.notify_work,
       notify_toasts=excluded.notify_toasts,
       email_digest=excluded.email_digest,
       timezone=excluded.timezone,
       updated_at=excluded.updated_at`,
  ).bind(
    userId,
    next.gamification_ui ? 1 : 0,
    next.public_ranking ? 1 : 0,
    next.public_badges ? 1 : 0,
    next.notify_awards ? 1 : 0,
    next.notify_work ? 1 : 0,
    next.notify_toasts ? 1 : 0,
    next.email_digest ? 1 : 0,
    next.timezone,
    next.seen_at,
    now,
  ).run();
  return next;
}

/** Advance a signed-in user's notification read cursor (`seen_at`) in ACCOUNTS. */
export async function markNotificationsSeen(env: Env, userId: string, now = new Date().toISOString()): Promise<string> {
  await env.ACCOUNTS.prepare(
    `INSERT INTO user_preferences(user,seen_at,updated_at) VALUES(?,?,?)
     ON CONFLICT(user) DO UPDATE SET seen_at=excluded.seen_at,updated_at=excluded.updated_at`,
  ).bind(userId, now, now).run();
  return now;
}

/** Users among `ids` who opted out of appearing on the public ranking. */
export async function hiddenFromRanking(env: Env, ids: Iterable<string | null | undefined>): Promise<Set<string>> {
  const unique = [...new Set([...ids].filter((id): id is string => Boolean(id)))];
  if (unique.length > MAX_IDS) throw new RangeError(`${unique.length} ids in one lookup; at most ${MAX_IDS}.`);
  const hidden = new Set<string>();
  if (!unique.length) return hidden;
  const parts: string[][] = [];
  for (let i = 0; i < unique.length; i += IN_LIST) parts.push(unique.slice(i, i + IN_LIST));
  const results = await env.ACCOUNTS.batch<{ user: string }>(
    parts.map(part => env.ACCOUNTS.prepare(
      `SELECT user FROM user_preferences WHERE public_ranking=0 AND user IN (${Array(part.length).fill('?').join(',')})`,
    ).bind(...part)),
  );
  for (const { results: rows } of results) for (const row of rows) hidden.add(row.user);
  return hidden;
}

/** Users among `ids` who opted in to displaying their badges publicly (`public_badges = 1`). */
export async function publicBadgeUsers(env: Env, ids: Iterable<string | null | undefined>): Promise<Set<string>> {
  const unique = [...new Set([...ids].filter((id): id is string => Boolean(id)))];
  if (unique.length > MAX_IDS) throw new RangeError(`${unique.length} ids in one lookup; at most ${MAX_IDS}.`);
  const allowed = new Set<string>();
  if (!unique.length) return allowed;
  const parts: string[][] = [];
  for (let i = 0; i < unique.length; i += IN_LIST) parts.push(unique.slice(i, i + IN_LIST));
  const results = await env.ACCOUNTS.batch<{ user: string }>(
    parts.map(part => env.ACCOUNTS.prepare(
      `SELECT user FROM user_preferences WHERE public_badges=1 AND user IN (${Array(part.length).fill('?').join(',')})`,
    ).bind(...part)),
  );
  for (const { results: rows } of results) for (const row of rows) allowed.add(row.user);
  return allowed;
}
