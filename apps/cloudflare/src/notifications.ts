// Zero-row-overhead in-app notifications derived from ATLAS awards and ACCOUNTS.user_preferences.seen_at.
// Historical launch awards (`retro = 1`) always collapse into a single summary item so existing
// contributors are never flooded with N separate notices.
import { userAwards } from './awards';
import { getPreferences } from './preferences';

export type NotificationItem =
  | { id: 'retro_summary'; type: 'retro_summary'; count: number; badges: string[]; at: string; unread: boolean }
  | { id: string; type: 'award'; badge: string; at: string; unread: boolean };

export type NotificationsPayload = {
  items: NotificationItem[];
  unread: number;
  seen_at: string | null;
  muted: boolean;
};

const LIMIT = 20;

export async function userNotifications(env: Env, userId: string): Promise<NotificationsPayload> {
  const prefs = await getPreferences(env, userId);
  if (!prefs.gamification_ui || !prefs.notify_awards) {
    return { items: [], unread: 0, seen_at: prefs.seen_at, muted: true };
  }

  const { items: awards, launch_at } = await userAwards(env, userId);
  const seen = prefs.seen_at;
  const isUnread = (at: string) => !seen || at > seen;

  const retro = awards.filter(a => a.retro);
  const live = awards.filter(a => !a.retro);
  const out: NotificationItem[] = [];

  for (const a of live) {
    out.push({ id: `award:${a.badge}`, type: 'award', badge: a.badge, at: a.at, unread: isUnread(a.at) });
  }

  if (retro.length > 0) {
    const at = launch_at ?? retro[0].at;
    out.push({
      id: 'retro_summary',
      type: 'retro_summary',
      count: retro.length,
      badges: retro.slice(0, 4).map(a => a.badge),
      at,
      unread: isUnread(at),
    });
  }

  out.sort((a, b) => (b.at > a.at ? 1 : b.at < a.at ? -1 : a.id < b.id ? -1 : 1));
  const bounded = out.slice(0, LIMIT);
  const unread = bounded.filter(item => item.unread).length;
  return { items: bounded, unread, seen_at: seen, muted: false };
}
