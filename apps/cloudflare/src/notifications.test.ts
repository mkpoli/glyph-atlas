import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { grantAwards } from './awards';
import { userNotifications } from './notifications';
import { markNotificationsSeen, updatePreferences } from './preferences';

function migrated(dir: string) {
  const db = new Database(':memory:');
  const migrations = new URL(`../${dir}/`, import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  return db;
}

function setup() {
  const atlas = migrated('migrations-atlas');
  const accounts = migrated('migrations-accounts');
  const at = '2026-12-04T00:00:00.000Z';
  accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
    .run('u1', 'Ada', 'ada@example.test', at, at);
  atlas.exec(`
    INSERT INTO site(key,value) VALUES('standings_at','${at}');
    INSERT INTO standings(key,user,actor,reviews,written_forms,form_decisions,claims,rulings,total,updated_at)
      VALUES('u1','u1','u1',120,2,0,1,0,123,'${at}');
  `);
  return { atlas, accounts, env: { ATLAS: d1(atlas), ACCOUNTS: d1(accounts) } as unknown as Env };
}

describe('in-app notifications', () => {
  it('collapses retroactive launch awards into one summary and tracks seen_at cursor', async () => {
    const { atlas, env } = setup();
    await grantAwards(env, '2026-12-04T12:17:00.000Z');

    const initial = await userNotifications(env, 'u1');
    expect(initial.muted).toBe(false);
    expect(initial.items).toHaveLength(1);
    expect(initial.items[0]).toMatchObject({
      id: 'retro_summary',
      type: 'retro_summary',
      unread: true,
      at: '2026-12-04T12:17:00.000Z',
    });
    expect(initial.unread).toBe(1);

    // Mark seen -> unread drops to 0.
    await markNotificationsSeen(env, 'u1', '2026-12-04T12:30:00.000Z');
    const afterSeen = await userNotifications(env, 'u1');
    expect(afterSeen.unread).toBe(0);
    expect(afterSeen.items[0].unread).toBe(false);

    // Crossing a new post-launch milestone creates one new unread award notice.
    atlas.exec(`UPDATE standings SET reviews=250, total=253 WHERE key='u1'`);
    await grantAwards(env, '2026-12-04T13:17:00.000Z');
    const next = await userNotifications(env, 'u1');
    expect(next.unread).toBe(1);
    expect(next.items[0]).toMatchObject({
      id: 'award:decisions_250',
      type: 'award',
      badge: 'decisions_250',
      unread: true,
    });
  });

  it('honours notify_awards and gamification_ui opt-outs server-side', async () => {
    const { env } = setup();
    await grantAwards(env, '2026-12-04T12:17:00.000Z');

    await updatePreferences(env, 'u1', { notify_awards: false });
    expect(await userNotifications(env, 'u1')).toMatchObject({ items: [], unread: 0, muted: true });

    await updatePreferences(env, 'u1', { notify_awards: true, gamification_ui: false });
    expect(await userNotifications(env, 'u1')).toMatchObject({ items: [], unread: 0, muted: true });
  });
});
