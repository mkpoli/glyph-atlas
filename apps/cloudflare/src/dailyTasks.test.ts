import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { computeRun, localDateKey, userDailyTasks } from './dailyTasks';
import { updatePreferences } from './preferences';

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
  atlas.exec(`INSERT INTO actors(id,key,user,via,at) VALUES(1,'u1','u1','account',1)`);
  return { atlas, accounts, env: { ATLAS: d1(atlas), ACCOUNTS: d1(accounts) } as unknown as Env };
}

describe('daily tasks and active days with per-user timezone', () => {
  it('buckets contributions into the user IANA timezone and ignores undone submissions', async () => {
    const { atlas, env } = setup();
    // 2026-12-04 16:00 UTC = 2026-12-05 01:00 Asia/Tokyo (+9)
    const nowMs = Date.parse('2026-12-04T16:30:00.000Z');
    const tokyoTodayMs = Date.parse('2026-12-04T16:00:00.000Z');
    const tokyoYesterdayMs = Date.parse('2026-12-04T14:00:00.000Z'); // 23:00 JST on Dec 4

    expect(localDateKey(tokyoTodayMs, 'Asia/Tokyo')).toBe('2026-12-05');
    expect(localDateKey(tokyoYesterdayMs, 'Asia/Tokyo')).toBe('2026-12-04');
    expect(localDateKey(tokyoTodayMs, 'UTC')).toBe('2026-12-04');

    atlas.exec(`
      INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES
        (1,'s1',1,'{}','{}',${tokyoTodayMs},0),
        (2,'s2',1,'{}','{}',${tokyoTodayMs},1),
        (3,'s3',1,'{}','{}',${tokyoYesterdayMs},0);
      INSERT INTO form_decisions(id,at,actor,kind,family,form,cluster,revision,units,note,crops)
        VALUES('d1','2026-12-04T16:10:00.000Z','u1','cluster','U+660E','明','c','r','[]','','[]');
    `);

    await updatePreferences(env, 'u1', { timezone: 'Asia/Tokyo' });
    const jst = await userDailyTasks(env, 'u1', nowMs);
    expect(jst.timezone).toBe('Asia/Tokyo');
    expect(jst.today).toBe('2026-12-05');
    expect(jst.tasks).toEqual([
      { id: 'review_session', progress: 1, target: 1, done: true },
      { id: 'form_work', progress: 1, target: 1, done: true },
      { id: 'claim_work', progress: 0, target: 1, done: false },
    ]);
    // Both Dec 4 and Dec 5 (JST) were active -> 2 active days, run = 2.
    expect(jst.active_days_30d).toBe(2);
    expect(jst.active_days_week).toBe(2);
    expect(jst.current_run).toBe(2);

    // Same timestamps in UTC fall on a single calendar day (2026-12-04).
    await updatePreferences(env, 'u1', { timezone: 'UTC' });
    const utc = await userDailyTasks(env, 'u1', nowMs);
    expect(utc.today).toBe('2026-12-04');
    expect(utc.active_days_30d).toBe(1);
    expect(utc.current_run).toBe(1);
  });

  it('respects gamification_ui opt-out and computes runs cleanly', async () => {
    const { env } = setup();
    await updatePreferences(env, 'u1', { gamification_ui: false });
    const off = await userDailyTasks(env, 'u1', Date.parse('2026-12-04T12:00:00.000Z'));
    expect(off.enabled).toBe(false);
    expect(off.tasks).toEqual([]);

    expect(computeRun(new Set(['2026-12-03', '2026-12-02']), '2026-12-04')).toBe(2);
    expect(computeRun(new Set(['2026-12-01']), '2026-12-04')).toBe(0);
  });

  it('uses existing actor/time indexes without full table scans', () => {
    const { atlas } = setup();
    const subPlan = (atlas.query('EXPLAIN QUERY PLAN SELECT at FROM submissions WHERE actor IN (?) AND at>=? AND undone=0').all(1, 0) as { detail: string }[])
      .map(r => r.detail).join(' | ');
    expect(subPlan).toContain('submission_actor');
    const asPlan = (atlas.query("EXPLAIN QUERY PLAN SELECT predicate,asserted_at FROM assertions WHERE asserted_by IN (?) AND asserted_at>=?").all('u1', '2026-11-01') as { detail: string }[])
      .map(r => r.detail).join(' | ');
    expect(asPlan).toContain('assertion_actor');
  });
});
