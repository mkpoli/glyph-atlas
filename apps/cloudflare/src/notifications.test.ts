import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { publicId } from './atlas3';
import { grantAwards } from './awards';
import { userNotifications, workNotificationsQuery } from './notifications';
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
  accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
    .run('u2', 'Bea', 'bea@example.test', at, at);
  atlas.exec(`
    INSERT INTO site(key,value) VALUES('standings_at','${at}');
    INSERT INTO actors(id,key,user,via,at) VALUES(1,'u1','u1','account',1),(2,'u1-old','u1','legacy',1),(3,'u2','u2','account',1);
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

  it('delivers work notifications for others rulings on user claims, excludes self-actions, and toggles independently', async () => {
    const { atlas, env } = setup();
    await grantAwards(env, '2026-12-04T12:17:00.000Z');
    atlas.exec(`
      INSERT INTO assertions(id,submission,crop,subject,predicate,object,tier,asserted_by,asserted_at)
        VALUES('a1','sub1',42,'c:42','has_form','fm:1','observed','u1','2026-12-04T12:00:00.000Z');
      INSERT INTO assertion_actions(id,submission,assertion,action,actor,at) VALUES
        ('x-self','s1','a1','accept','u1-old','2026-12-04T12:10:00.000Z'),
        ('x-bea','s2','a1','accept','u2','2026-12-04T12:20:00.000Z');
    `);

    const both = await userNotifications(env, 'u1');
    expect(both.items.map(i => i.id)).toEqual(['work:x-bea', 'retro_summary']);
    expect(both.items[0]).toEqual({
      id: 'work:x-bea',
      type: 'work',
      action: 'accept',
      predicate: 'has_form',
      crop: publicId(42),
      by_name: 'Bea',
      by_anonymous: false,
      at: '2026-12-04T12:20:00.000Z',
      unread: true,
    });

    // Turning off awards & gamification_ui still delivers work notices when notify_work is true.
    await updatePreferences(env, 'u1', { notify_awards: false, gamification_ui: false });
    const workOnly = await userNotifications(env, 'u1');
    expect(workOnly.muted).toBe(false);
    expect(workOnly.items.map(i => i.id)).toEqual(['work:x-bea']);

    // Turning off notify_work too mutes everything.
    await updatePreferences(env, 'u1', { notify_work: false });
    expect(await userNotifications(env, 'u1')).toMatchObject({ items: [], unread: 0, muted: true });
  });

  it('reads work notifications via assertion_actor and action_assertion indexes', () => {
    const { atlas } = setup();
    const plan = (atlas.query(`EXPLAIN QUERY PLAN ${workNotificationsQuery(1)}`).all('u1', 'u1', 20) as { detail: string }[])
      .map(r => r.detail).join(' | ');
    expect(plan).toContain('assertion_actor');
    expect(plan).toContain('action_assertion');
  });
});
