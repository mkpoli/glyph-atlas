// Contributor awards and badges in ATLAS.
// Definitions live in versioned application code; earned badges stay through ordinary later
// revisions (never auto-revoked on undo/retraction). First-run grants are marked `retro = 1`
// so existing contributors benefit immediately with honest launch-date attribution.
import { IN_LIST } from './accounts';
import type { StandingRow } from './routes/ranking';

export type BadgeCategory = 'total' | 'reviews' | 'written_forms' | 'form_decisions' | 'claims' | 'rulings' | 'special';

export type BadgeDefinition = {
  id: string;
  category: BadgeCategory;
  threshold: number;
  rank: number; // Higher = more prestigious when selecting a user's top public badge.
};

export const BADGES: readonly BadgeDefinition[] = [
  // Overall contribution milestones
  { id: 'decisions_1', category: 'total', threshold: 1, rank: 10 },
  { id: 'decisions_10', category: 'total', threshold: 10, rank: 20 },
  { id: 'decisions_50', category: 'total', threshold: 50, rank: 30 },
  { id: 'decisions_250', category: 'total', threshold: 250, rank: 40 },
  { id: 'decisions_1000', category: 'total', threshold: 1000, rank: 50 },
  { id: 'decisions_5000', category: 'total', threshold: 5000, rank: 60 },
  // Review milestones
  { id: 'reviews_10', category: 'reviews', threshold: 10, rank: 15 },
  { id: 'reviews_100', category: 'reviews', threshold: 100, rank: 35 },
  { id: 'reviews_1000', category: 'reviews', threshold: 1000, rank: 55 },
  // Written form milestones
  { id: 'forms_1', category: 'written_forms', threshold: 1, rank: 12 },
  { id: 'forms_10', category: 'written_forms', threshold: 10, rank: 26 },
  { id: 'forms_50', category: 'written_forms', threshold: 50, rank: 44 },
  // Form decision milestones
  { id: 'form_decisions_1', category: 'form_decisions', threshold: 1, rank: 13 },
  { id: 'form_decisions_25', category: 'form_decisions', threshold: 25, rank: 32 },
  { id: 'form_decisions_100', category: 'form_decisions', threshold: 100, rank: 46 },
  // Ledger claim milestones
  { id: 'claims_1', category: 'claims', threshold: 1, rank: 14 },
  { id: 'claims_25', category: 'claims', threshold: 25, rank: 33 },
  { id: 'claims_100', category: 'claims', threshold: 100, rank: 47 },
  // Ledger ruling milestones
  { id: 'rulings_1', category: 'rulings', threshold: 1, rank: 16 },
  { id: 'rulings_25', category: 'rulings', threshold: 25, rank: 36 },
  { id: 'rulings_100', category: 'rulings', threshold: 100, rank: 48 },
  // Historical launch recognition
  { id: 'founding_contributor', category: 'special', threshold: 1, rank: 45 },
] as const;

export const BADGE_BY_ID = new Map(BADGES.map(b => [b.id, b]));
export const AWARDS_LAUNCH_KEY = 'awards_launch_at';
const BATCH_SIZE = 50;

export type AwardItem = {
  badge: string;
  category: BadgeCategory;
  threshold: number;
  at: string;
  retro: boolean;
};

/** Badges a contributor's standing qualifies for. `isLaunch` also grants `founding_contributor`. */
export function eligibleBadges(row: StandingRow, isLaunch: boolean): string[] {
  const earned: string[] = [];
  for (const badge of BADGES) {
    if (badge.category === 'special') {
      if (badge.id === 'founding_contributor' && isLaunch && row.total >= 1) earned.push(badge.id);
      continue;
    }
    const count = badge.category === 'total' ? row.total : row[badge.category];
    if (count >= badge.threshold) earned.push(badge.id);
  }
  return earned;
}

/**
 * Grant any newly qualified badges from materialized `standings`.
 * Uses `INSERT OR IGNORE` so earned badges stay permanently and repeated runs are no-ops.
 * On the first-ever run (`site.awards_launch_at` unset), marks granted awards `retro = 1`.
 */
export async function grantAwards(env: Env, now = new Date().toISOString()): Promise<{ granted: number; retro: boolean }> {
  const [launchRow, standingsRes, existingRes] = await Promise.all([
    env.ATLAS.prepare('SELECT value FROM site WHERE key=?').bind(AWARDS_LAUNCH_KEY).first<{ value: string }>(),
    env.ATLAS.prepare(
      'SELECT key,user,actor,reviews,written_forms,form_decisions,claims,rulings,total FROM standings WHERE user IS NOT NULL',
    ).all<StandingRow>(),
    env.ATLAS.prepare('SELECT user,badge FROM awards').all<{ user: string; badge: string }>(),
  ]);

  const isLaunch = !launchRow;
  const held = new Set(existingRes.results.map(r => `${r.user}\0${r.badge}`));
  const toInsert: Array<{ user: string; badge: string }> = [];

  for (const row of standingsRes.results) {
    if (!row.user) continue;
    for (const badge of eligibleBadges(row, isLaunch)) {
      if (!held.has(`${row.user}\0${badge}`)) {
        toInsert.push({ user: row.user, badge });
        held.add(`${row.user}\0${badge}`);
      }
    }
  }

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

/** All awards held by one user, newest first (then by badge rank). */
export async function userAwards(env: Env, userId: string): Promise<{ items: AwardItem[]; launch_at: string | null }> {
  const [rows, launch] = await Promise.all([
    env.ATLAS.prepare(userAwardsQuery()).bind(userId).all<{ badge: string; at: string; retro: number }>(),
    env.ATLAS.prepare('SELECT value FROM site WHERE key=?').bind(AWARDS_LAUNCH_KEY).first<{ value: string }>(),
  ]);
  const items: AwardItem[] = [];
  for (const row of rows.results) {
    const def = BADGE_BY_ID.get(row.badge);
    if (!def) continue;
    items.push({ badge: def.id, category: def.category, threshold: def.threshold, at: row.at, retro: Boolean(row.retro) });
  }
  items.sort((a, b) => (BADGE_BY_ID.get(b.badge)!.rank - BADGE_BY_ID.get(a.badge)!.rank) || (b.at > a.at ? 1 : -1));
  return { items, launch_at: launch?.value ?? null };
}

/** Highest-ranked badge per user for a bounded set of user IDs (used on public ranking for opted-in users). */
export async function topBadgesForUsers(env: Env, userIds: Iterable<string>): Promise<Map<string, string>> {
  const unique = [...new Set([...userIds].filter(Boolean))];
  const out = new Map<string, string>();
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
      const prev = out.get(row.user);
      if (!prev || def.rank > (BADGE_BY_ID.get(prev)?.rank ?? -1)) out.set(row.user, row.badge);
    }
  }
  return out;
}
