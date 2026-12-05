// Zero-row-overhead in-app notifications derived from ATLAS awards, claim rulings on the user's
// own assertions (`notify_work`), and ACCOUNTS.user_preferences.seen_at.
// Historical launch awards (`retro = 1`) always collapse into a single summary item.
import { IN_LIST, people } from './accounts';
import { publicId } from './atlas3';
import { userAwards } from './awards';
import { getPreferences } from './preferences';

export type NotificationItem =
  | { id: 'retro_summary'; type: 'retro_summary'; count: number; badges: string[]; at: string; unread: boolean }
  | { id: string; type: 'award'; badge: string; at: string; unread: boolean }
  | {
      id: string;
      type: 'work';
      action: 'accept' | 'reject' | 'adjudicate';
      predicate: string;
      crop: string | null;
      by_name: string | null;
      by_anonymous: boolean;
      at: string;
      unread: boolean;
    };

export type NotificationsPayload = {
  items: NotificationItem[];
  unread: number;
  seen_at: string | null;
  muted: boolean;
};

type WorkActionRow = {
  id: string;
  action: 'accept' | 'reject' | 'adjudicate';
  at: string;
  by_actor: string;
  predicate: string;
  crop: number | null;
};

const LIMIT = 20;

export const workNotificationsQuery = (actorCount: number) => {
  const marks = Array(actorCount).fill('?').join(',');
  return `SELECT x.id,x.action,x.at,x.actor AS by_actor,a.predicate,a.crop
    FROM assertions a INDEXED BY assertion_actor
    JOIN assertion_actions x ON x.assertion=a.id
    WHERE a.asserted_by IN (${marks})
      AND a.submission IS NOT NULL AND a.legacy IS NULL AND a.predicate<>'represented_by'
      AND x.action IN ('accept','reject','adjudicate')
      AND x.actor NOT IN (${marks})
    ORDER BY x.at DESC,x.id DESC
    LIMIT ?`;
};

async function fetchWorkNotices(env: Env, userId: string, isUnread: (at: string) => boolean): Promise<NotificationItem[]> {
  const actorRows = (await env.ATLAS.prepare('SELECT key FROM actors WHERE user=? LIMIT ?')
    .bind(userId, Math.floor(IN_LIST / 2)).all<{ key: string }>()).results;
  const keys = actorRows.map(r => r.key);
  if (!keys.length) return [];

  const rows = (await env.ATLAS.prepare(workNotificationsQuery(keys.length))
    .bind(...keys, ...keys, LIMIT).all<WorkActionRow>()).results;
  if (!rows.length) return [];

  const byKeys = [...new Set(rows.map(r => r.by_actor).filter(Boolean))];
  const actorOwners = byKeys.length
    ? (await env.ATLAS.prepare(`SELECT key,user FROM actors WHERE key IN (${Array(byKeys.length).fill('?').join(',')})`)
        .bind(...byKeys).all<{ key: string; user: string | null }>()).results
    : [];
  const named = await people(env, actorOwners.map(r => r.user));
  const byActorPerson = new Map(actorOwners.map(r => {
    const p = r.user ? named.get(r.user) : undefined;
    return [r.key, p ? { name: p.name, anonymous: p.anonymous } : { name: null, anonymous: true }];
  }));

  return rows.map(row => {
    const who = byActorPerson.get(row.by_actor);
    return {
      id: `work:${row.id}`,
      type: 'work',
      action: row.action,
      predicate: row.predicate,
      crop: row.crop !== null ? publicId(row.crop) : null,
      by_name: who && !who.anonymous ? who.name : null,
      by_anonymous: !who || who.anonymous,
      at: row.at,
      unread: isUnread(row.at),
    };
  });
}

export async function userNotifications(env: Env, userId: string): Promise<NotificationsPayload> {
  const prefs = await getPreferences(env, userId);
  const wantAwards = prefs.gamification_ui && prefs.notify_awards;
  const wantWork = prefs.notify_work;

  if (!wantAwards && !wantWork) {
    return { items: [], unread: 0, seen_at: prefs.seen_at, muted: true };
  }

  const seen = prefs.seen_at;
  const isUnread = (at: string) => !seen || at > seen;
  const out: NotificationItem[] = [];

  const [awardData, workItems] = await Promise.all([
    wantAwards ? userAwards(env, userId) : Promise.resolve(null),
    wantWork ? fetchWorkNotices(env, userId, isUnread) : Promise.resolve([]),
  ]);

  if (awardData) {
    const retro = awardData.items.filter(a => a.retro);
    const live = awardData.items.filter(a => !a.retro);
    for (const a of live) {
      out.push({ id: `award:${a.badge}`, type: 'award', badge: a.badge, at: a.at, unread: isUnread(a.at) });
    }
    if (retro.length > 0) {
      const at = awardData.launch_at ?? retro[0].at;
      out.push({
        id: 'retro_summary',
        type: 'retro_summary',
        count: retro.length,
        badges: retro.slice(0, 4).map(a => a.badge),
        at,
        unread: isUnread(at),
      });
    }
  }

  out.push(...workItems);
  out.sort((a, b) => (b.at > a.at ? 1 : b.at < a.at ? -1 : a.id < b.id ? -1 : 1));
  const bounded = out.slice(0, LIMIT);
  const unread = bounded.filter(item => item.unread).length;
  return { items: bounded, unread, seen_at: seen, muted: false };
}
