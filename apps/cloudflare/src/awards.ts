// Contributor awards, exclusive achievements, points, and scholar levels in ATLAS.
// Definitions live in versioned application code; earned badges stay through ordinary later
// revisions (never auto-revoked on undo/retraction). First-run grants are marked `retro = 1`
// so existing contributors benefit immediately with honest launch-date attribution.
import { IN_LIST } from './accounts';
import type { StandingRow } from './routes/ranking';

export type BadgeCategory =
  | 'total'
  | 'reviews'
  | 'written_forms'
  | 'form_decisions'
  | 'claims'
  | 'rulings'
  | 'documents'
  | 'exclusive'
  | 'rhythm'
  | 'special';

export type BadgeDefinition = {
  id: string;
  category: BadgeCategory;
  threshold: number;
  rank: number; // Higher = more prestigious when selecting a user's default top public badge.
  bonusPoints: number;
};

export const BADGES: readonly BadgeDefinition[] = [
  // Overall contribution milestones
  { id: 'decisions_1', category: 'total', threshold: 1, rank: 10, bonusPoints: 25 },
  { id: 'decisions_10', category: 'total', threshold: 10, rank: 20, bonusPoints: 25 },
  { id: 'decisions_50', category: 'total', threshold: 50, rank: 30, bonusPoints: 25 },
  { id: 'decisions_250', category: 'total', threshold: 250, rank: 40, bonusPoints: 25 },
  { id: 'decisions_1000', category: 'total', threshold: 1000, rank: 50, bonusPoints: 25 },
  { id: 'decisions_5000', category: 'total', threshold: 5000, rank: 60, bonusPoints: 50 },
  // Review milestones
  { id: 'reviews_10', category: 'reviews', threshold: 10, rank: 15, bonusPoints: 25 },
  { id: 'reviews_100', category: 'reviews', threshold: 100, rank: 35, bonusPoints: 25 },
  { id: 'reviews_1000', category: 'reviews', threshold: 1000, rank: 55, bonusPoints: 50 },
  // Written form milestones
  { id: 'forms_1', category: 'written_forms', threshold: 1, rank: 12, bonusPoints: 25 },
  { id: 'forms_10', category: 'written_forms', threshold: 10, rank: 26, bonusPoints: 25 },
  { id: 'forms_50', category: 'written_forms', threshold: 50, rank: 44, bonusPoints: 50 },
  // Form decision milestones
  { id: 'form_decisions_1', category: 'form_decisions', threshold: 1, rank: 13, bonusPoints: 25 },
  { id: 'form_decisions_25', category: 'form_decisions', threshold: 25, rank: 32, bonusPoints: 25 },
  { id: 'form_decisions_100', category: 'form_decisions', threshold: 100, rank: 46, bonusPoints: 50 },
  // Ledger claim milestones
  { id: 'claims_1', category: 'claims', threshold: 1, rank: 14, bonusPoints: 25 },
  { id: 'claims_25', category: 'claims', threshold: 25, rank: 33, bonusPoints: 25 },
  { id: 'claims_100', category: 'claims', threshold: 100, rank: 47, bonusPoints: 50 },
  // Ledger ruling milestones
  { id: 'rulings_1', category: 'rulings', threshold: 1, rank: 16, bonusPoints: 25 },
  { id: 'rulings_25', category: 'rulings', threshold: 25, rank: 36, bonusPoints: 25 },
  { id: 'rulings_100', category: 'rulings', threshold: 100, rank: 48, bonusPoints: 50 },
  // Document curation milestones (IIIF Roadmap contributions)
  { id: 'documents_1', category: 'documents', threshold: 1, rank: 18, bonusPoints: 30 },
  { id: 'documents_5', category: 'documents', threshold: 5, rank: 40, bonusPoints: 50 },
  { id: 'documents_15', category: 'documents', threshold: 15, rank: 60, bonusPoints: 75 },
  // Exclusive standing & breadth achievements (專屬成就)
  { id: 'podium_gold', category: 'exclusive', threshold: 1, rank: 80, bonusPoints: 100 },
  { id: 'podium_top3', category: 'exclusive', threshold: 3, rank: 70, bonusPoints: 75 },
  { id: 'podium_top10', category: 'exclusive', threshold: 10, rank: 58, bonusPoints: 50 },
  { id: 'polymath', category: 'exclusive', threshold: 5, rank: 68, bonusPoints: 75 },
  { id: 'well_rounded', category: 'exclusive', threshold: 3, rank: 42, bonusPoints: 50 },
  { id: 'badge_collector_5', category: 'exclusive', threshold: 5, rank: 38, bonusPoints: 50 },
  { id: 'badge_collector_15', category: 'exclusive', threshold: 15, rank: 64, bonusPoints: 75 },
  // Rhythm & scribe-habit achievements
  { id: 'night_owl', category: 'rhythm', threshold: 1, rank: 28, bonusPoints: 25 },
  { id: 'early_bird', category: 'rhythm', threshold: 1, rank: 28, bonusPoints: 25 },
  { id: 'weekend_scholar', category: 'rhythm', threshold: 2, rank: 34, bonusPoints: 25 },
  { id: 'steady_week', category: 'rhythm', threshold: 7, rank: 49, bonusPoints: 50 },
  { id: 'monthly_devotee', category: 'rhythm', threshold: 15, rank: 62, bonusPoints: 75 },
  // Historical launch recognition
  { id: 'founding_contributor', category: 'special', threshold: 1, rank: 52, bonusPoints: 50 },
] as const;

export const BADGE_BY_ID = new Map(BADGES.map(b => [b.id, b]));
export const AWARDS_LAUNCH_KEY = 'awards_launch_at';
const BATCH_SIZE = 50;
const THIRTY_DAYS_MS = 30 * 86_400_000;

export type AwardItem = {
  badge: string;
  category: BadgeCategory;
  threshold: number;
  at: string;
  retro: boolean;
};

export type LevelProgress = {
  level: number;
  points: number;
  current_level_points: number;
  next_level_points: number;
  progress: number; // 0..1
};

/** Weighted contribution points rewarding higher-effort philological work + earned badges. */
export function computePoints(
  standing: Partial<Pick<StandingRow, 'reviews' | 'written_forms' | 'form_decisions' | 'claims' | 'rulings' | 'documents'>> | null | undefined,
  badgeIds: Iterable<string> = [],
): number {
  let pts = 0;
  if (standing) {
    pts += (standing.reviews ?? 0) * 1;
    pts += (standing.claims ?? 0) * 3;
    pts += (standing.form_decisions ?? 0) * 4;
    pts += (standing.written_forms ?? 0) * 5;
    pts += (standing.rulings ?? 0) * 5;
    pts += (standing.documents ?? 0) * 25;
  }
  for (const id of badgeIds) {
    const def = BADGE_BY_ID.get(id);
    if (def) pts += def.bonusPoints;
  }
  return pts;
}

/** Smooth quadratic scholar level curve: Lv 1 = 0, Lv 2 = 20, Lv 3 = 60, Lv 4 = 120, ... */
export function levelThreshold(level: number): number {
  if (level <= 1) return 0;
  return 10 * (level - 1) * level;
}

export function levelProgress(points: number): LevelProgress {
  const safe = Math.max(0, Math.floor(points));
  // Solve 10 * (L - 1) * L <= safe
  let level = Math.max(1, Math.floor((1 + Math.sqrt(1 + (4 * safe) / 10)) / 2));
  while (levelThreshold(level + 1) <= safe) level++;
  while (level > 1 && levelThreshold(level) > safe) level--;
  const current = levelThreshold(level);
  const next = levelThreshold(level + 1);
  const span = Math.max(1, next - current);
  return {
    level,
    points: safe,
    current_level_points: current,
    next_level_points: next,
    progress: Math.min(1, Math.max(0, (safe - current) / span)),
  };
}

/** Badges a contributor's standing + rank place qualify for. `isLaunch` also grants `founding_contributor`. */
export function eligibleBadges(row: StandingRow, isLaunch: boolean, place: number | null = null): string[] {
  const earned: string[] = [];
  const activeKinds = [row.reviews, row.written_forms, row.form_decisions, row.claims, row.rulings, row.documents].filter(n => n > 0).length;

  for (const badge of BADGES) {
    if (badge.category === 'special') {
      if (badge.id === 'founding_contributor' && isLaunch && row.total >= 1) earned.push(badge.id);
      continue;
    }
    if (badge.category === 'exclusive') {
      if (badge.id === 'podium_gold' && place === 1) earned.push(badge.id);
      else if (badge.id === 'podium_top3' && place !== null && place <= 3) earned.push(badge.id);
      else if (badge.id === 'podium_top10' && place !== null && place <= 10) earned.push(badge.id);
      else if (badge.id === 'polymath' && activeKinds >= 5) earned.push(badge.id);
      else if (badge.id === 'well_rounded' && activeKinds >= 3) earned.push(badge.id);
      continue;
    }
    if (badge.category === 'rhythm') continue;
    const count = badge.category === 'total' ? row.total : row[badge.category];
    if (count >= badge.threshold) earned.push(badge.id);
  }
  return earned;
}

function localParts(ms: number, timeZone: string): { day: string; hour: number; weekday: string } | null {
  try {
    const parts = new Intl.DateTimeFormat('en-US', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      hour: '2-digit',
      hour12: false,
      weekday: 'short',
    }).formatToParts(new Date(ms));
    const map = Object.fromEntries(parts.map(p => [p.type, p.value]));
    return {
      day: `${map.year}-${map.month}-${map.day}`,
      hour: Number(map.hour) % 24,
      weekday: map.weekday,
    };
  } catch {
    return null;
  }
}

/**
 * Grant any newly qualified badges from materialized `standings` + recent 30-day activity rhythm.
 * Uses `INSERT OR IGNORE` so earned badges stay permanently and repeated runs are no-ops.
 * On the first-ever run (`site.awards_launch_at` unset), marks granted awards `retro = 1`.
 */
export async function grantAwards(env: Env, now = new Date().toISOString()): Promise<{ granted: number; retro: boolean }> {
  const nowMs = Date.parse(now);
  const sinceMs = (Number.isNaN(nowMs) ? Date.now() : nowMs) - THIRTY_DAYS_MS;
  const sinceIso = new Date(sinceMs).toISOString();

  const [launchRow, standingsRes, existingRes, recentSubsRes, recentFormsRes, recentClaimsRes, recentRulingsRes, recentCropsRes, recentDocsRes] = await Promise.all([
    env.ATLAS.prepare('SELECT value FROM site WHERE key=?').bind(AWARDS_LAUNCH_KEY).first<{ value: string }>(),
    env.ATLAS.prepare(
      'SELECT key,user,actor,reviews,written_forms,form_decisions,claims,rulings,documents,total FROM standings ORDER BY total DESC,key',
    ).all<StandingRow>(),
    env.ATLAS.prepare('SELECT user,badge FROM awards').all<{ user: string; badge: string }>(),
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
  ]);

  const recentEvents: Array<{ user: string; at: number }> = [
    ...recentSubsRes.results,
    ...recentCropsRes.results,
  ];
  for (const row of [...recentFormsRes.results, ...recentClaimsRes.results, ...recentRulingsRes.results, ...recentDocsRes.results]) {
    const ms = Date.parse(row.at);
    if (!Number.isNaN(ms)) recentEvents.push({ user: row.user, at: ms });
  }

  const isLaunch = !launchRow;
  const heldByUser = new Map<string, Set<string>>();
  for (const r of existingRes.results) {
    let set = heldByUser.get(r.user);
    if (!set) { set = new Set(); heldByUser.set(r.user, set); }
    set.add(r.badge);
  }

  // Load saved timezones for users who had recent activity (bounded batches of 100).
  const tzByUser = new Map<string, string>();
  const recentUsers = [...new Set(recentEvents.map(r => r.user))];
  if (recentUsers.length && env.ACCOUNTS) {
    for (let i = 0; i < recentUsers.length; i += IN_LIST) {
      const part = recentUsers.slice(i, i + IN_LIST);
      const res = await env.ACCOUNTS.prepare(
        `SELECT user,timezone FROM user_preferences WHERE user IN (${Array(part.length).fill('?').join(',')})`,
      ).bind(...part).all<{ user: string; timezone: string }>();
      for (const row of res.results) tzByUser.set(row.user, row.timezone || 'UTC');
    }
  }

  // Aggregate rhythm / scribe-habit signals per user across all contribution kinds.
  const rhythmByUser = new Map<string, { days: Set<string>; night: boolean; early: boolean; sat: boolean; sun: boolean }>();
  for (const row of recentEvents) {
    const tz = tzByUser.get(row.user) ?? 'UTC';
    const parts = localParts(row.at, tz);
    if (!parts) continue;
    let info = rhythmByUser.get(row.user);
    if (!info) { info = { days: new Set(), night: false, early: false, sat: false, sun: false }; rhythmByUser.set(row.user, info); }
    info.days.add(parts.day);
    if (parts.hour >= 0 && parts.hour < 5) info.night = true;
    if (parts.hour >= 5 && parts.hour < 8) info.early = true;
    if (parts.weekday === 'Sat') info.sat = true;
    if (parts.weekday === 'Sun') info.sun = true;
  }

  const toInsert: Array<{ user: string; badge: string }> = [];
  const grant = (user: string, badge: string) => {
    let set = heldByUser.get(user);
    if (!set) { set = new Set(); heldByUser.set(user, set); }
    if (!set.has(badge)) {
      set.add(badge);
      toInsert.push({ user, badge });
    }
  };

  standingsRes.results.forEach((row, index) => {
    if (!row.user) return;
    const place = index + 1;
    for (const badge of eligibleBadges(row, isLaunch, place)) grant(row.user, badge);
    const rhythm = rhythmByUser.get(row.user);
    if (rhythm) {
      if (rhythm.night) grant(row.user, 'night_owl');
      if (rhythm.early) grant(row.user, 'early_bird');
      if (rhythm.sat && rhythm.sun) grant(row.user, 'weekend_scholar');
      if (rhythm.days.size >= 7) grant(row.user, 'steady_week');
      if (rhythm.days.size >= 15) grant(row.user, 'monthly_devotee');
    }
    // Meta collector badges evaluated after all others in the same pass.
    const count = heldByUser.get(row.user)?.size ?? 0;
    if (count >= 5) grant(row.user, 'badge_collector_5');
    if (count >= 15) grant(row.user, 'badge_collector_15');
  });

  const sql = 'INSERT OR IGNORE INTO awards(user,badge,at,retro) VALUES(?,?,?,?)';
  const retroFlag = isLaunch ? 1 : 0;
  for (let i = 0; i < toInsert.length; i += BATCH_SIZE) {
    const chunk = toInsert.slice(i, i + BATCH_SIZE);
    await env.ATLAS.batch(chunk.map(item => env.ATLAS.prepare(sql).bind(item.user, item.badge, now, retroFlag)));
  }

  if (isLaunch) {
    await env.ATLAS.prepare('INSERT OR IGNORE INTO site(key,value) VALUES(?,?)').bind(AWARDS_LAUNCH_KEY, now).run();
  }

  return { granted: toInsert.length, retro: isLaunch };
}

export const userAwardsQuery = () => 'SELECT badge,at,retro FROM awards WHERE user=? ORDER BY at DESC,badge';

/** All awards held by one user, plus weighted points & scholar level progress. */
export async function userAwards(env: Env, userId: string): Promise<{
  items: AwardItem[];
  launch_at: string | null;
  level: LevelProgress;
}> {
  const [rows, launch, standing] = await Promise.all([
    env.ATLAS.prepare(userAwardsQuery()).bind(userId).all<{ badge: string; at: string; retro: number }>(),
    env.ATLAS.prepare('SELECT value FROM site WHERE key=?').bind(AWARDS_LAUNCH_KEY).first<{ value: string }>(),
    env.ATLAS.prepare(
      'SELECT reviews,written_forms,form_decisions,claims,rulings,documents FROM standings WHERE user=?',
    ).bind(userId).first<Pick<StandingRow, 'reviews' | 'written_forms' | 'form_decisions' | 'claims' | 'rulings' | 'documents'>>(),
  ]);
  const items: AwardItem[] = [];
  for (const row of rows.results) {
    const def = BADGE_BY_ID.get(row.badge);
    if (!def) continue;
    items.push({ badge: def.id, category: def.category, threshold: def.threshold, at: row.at, retro: Boolean(row.retro) });
  }
  items.sort((a, b) => (BADGE_BY_ID.get(b.badge)!.rank - BADGE_BY_ID.get(a.badge)!.rank) || (b.at > a.at ? 1 : -1));
  const points = computePoints(standing, items.map(i => i.badge));
  return { items, launch_at: launch?.value ?? null, level: levelProgress(points) };
}

/**
 * Display badge per user for a bounded set of user IDs (used on public ranking for opted-in users).
 * Prefers the user's chosen `featured_badge` if they actually hold it; otherwise picks their highest-ranked badge.
 */
export async function topBadgesForUsers(
  env: Env,
  userIds: Iterable<string>,
  featured: Map<string, string | null> = new Map(),
): Promise<Map<string, string>> {
  const unique = [...new Set([...userIds].filter(Boolean))];
  const out = new Map<string, string>();
  const held = new Map<string, Set<string>>();
  if (!unique.length) return out;
  const parts: string[][] = [];
  for (let i = 0; i < unique.length; i += IN_LIST) parts.push(unique.slice(i, i + IN_LIST));
  const results = await env.ATLAS.batch<{ user: string; badge: string }>(
    parts.map(part => env.ATLAS.prepare(
      `SELECT user,badge FROM awards WHERE user IN (${Array(part.length).fill('?').join(',')})`,
    ).bind(...part)),
  );
  for (const { results: rows } of results) {
    for (const row of rows) {
      const def = BADGE_BY_ID.get(row.badge);
      if (!def) continue;
      let set = held.get(row.user);
      if (!set) { set = new Set(); held.set(row.user, set); }
      set.add(row.badge);
      const prev = out.get(row.user);
      if (!prev || def.rank > (BADGE_BY_ID.get(prev)?.rank ?? -1)) out.set(row.user, row.badge);
    }
  }
  for (const [user, pick] of featured) {
    if (pick && held.get(user)?.has(pick)) out.set(user, pick);
  }
  return out;
}
