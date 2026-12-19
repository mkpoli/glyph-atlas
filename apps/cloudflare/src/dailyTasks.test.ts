import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { computeRun, FreezeError, freezeToday, localDateKey, resolveStreakWithFreezes, userDailyTasks } from './dailyTasks';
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

  it('auto-applies streak freezes across bridgeable gaps without wasting them on unbridgeable gaps', async () => {
    // 1-day gap bridged by 1 freeze; frozen day preserves count without incrementing it.
    const bridged = resolveStreakWithFreezes(new Set(['2026-12-02', '2026-12-03']), [], 2, '2026-12-05');
    expect(bridged.autoFrozen).toEqual(['2026-12-04']);
    expect(bridged.available).toBe(1);
    expect(bridged.streak).toBe(2);

    // 3-day gap with only 2 freezes: unbridgeable -> do not waste freezes.
    const unbridgeable = resolveStreakWithFreezes(new Set(['2026-12-01']), [], 2, '2026-12-05');
    expect(unbridgeable.autoFrozen).toEqual([]);
    expect(unbridgeable.available).toBe(2);
    expect(unbridgeable.streak).toBe(0);

    // End-to-end with D1 persistence, best_streak, 14-day calendar, and manual freezeToday.
    const { atlas, env } = setup();
    const dec3 = Date.parse('2026-12-03T10:00:00.000Z');
    const dec2 = Date.parse('2026-12-02T10:00:00.000Z');
    atlas.exec(`
      INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES
        (1,'s1',1,'{}','{}',${dec2},0),
        (2,'s2',1,'{}','{}',${dec3},0);
    `);

    const dec5Now = Date.parse('2026-12-05T10:00:00.000Z');
    const res = await userDailyTasks(env, 'u1', dec5Now);
    expect(res.auto_frozen).toEqual(['2026-12-04']);
    expect(res.freezes_available).toBe(1);
    expect(res.current_run).toBe(2);
    expect(res.best_streak).toBe(2);
    expect(res.days.length).toBe(14);
    expect(res.days.find(d => d.date === '2026-12-04')?.status).toBe('frozen');
    expect(res.days.find(d => d.date === '2026-12-03')?.status).toBe('active');
    expect(res.days.find(d => d.date === '2026-12-05')?.status).toBe('empty');

    // Manual freezeToday consumes the remaining freeze and marks today as frozen.
    const frozen = await freezeToday(env, 'u1', dec5Now);
    expect(frozen.frozen_today).toBe(true);
    expect(frozen.freezes_available).toBe(0);
    expect(frozen.days.find(d => d.date === '2026-12-05')?.status).toBe('frozen');

    // Idempotent if already frozen today.
    const again = await freezeToday(env, 'u1', dec5Now);
    expect(again.frozen_today).toBe(true);
    expect(again.freezes_available).toBe(0);

    // Next day with 0 freezes left cannot freeze manually.
    const dec6Now = Date.parse('2026-12-06T10:00:00.000Z');
    await expect(freezeToday(env, 'u1', dec6Now)).rejects.toThrow(FreezeError);
  });

  it('refills a streak freeze after 7 active days and cascades on user delete', async () => {
    const { atlas, accounts, env } = setup();
    const days = ['2026-11-26', '2026-11-27', '2026-11-28', '2026-11-29', '2026-11-30', '2026-12-01', '2026-12-02', '2026-12-03'];
    days.forEach((d, i) => {
      atlas.exec(`INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES(${i + 1},'s${i + 1}',1,'{}','{}',${Date.parse(`${d}T10:00:00.000Z`)},0)`);
    });
    // Start with 0 freezes and missed Dec 4 -> refill grants +1 on Dec 5? Wait: refill happens after gap check,
    // so set available=1 -> auto-freezes Dec 4 (drops to 0), then refills +1 because active30 >= 7!
    accounts.prepare(`INSERT INTO streak_freezes(user,available,best_streak,frozen_dates,last_refill_at,updated_at) VALUES(?,?,?,?,?,?)`)
      .run('u1', 1, 5, '[]', null, '2026-12-03T00:00:00.000Z');

    const res = await userDailyTasks(env, 'u1', Date.parse('2026-12-05T10:00:00.000Z'));
    expect(res.auto_frozen).toEqual(['2026-12-04']);
    expect(res.current_run).toBe(8);
    expect(res.best_streak).toBe(8);
    expect(res.freezes_available).toBe(1); // 1 - 1 (auto-freeze) + 1 (refill) = 1

    const freezePlan = (accounts.query('EXPLAIN QUERY PLAN SELECT available,best_streak,frozen_dates,last_refill_at FROM streak_freezes WHERE user=?').all('u1') as { detail: string }[])
      .map(r => r.detail).join(' | ');
    expect(freezePlan).toContain('PRIMARY KEY');

    accounts.exec(`PRAGMA foreign_keys = ON; DELETE FROM "user" WHERE id='u1';`);
    const left = accounts.query('SELECT COUNT(*) AS n FROM streak_freezes WHERE user=?').get('u1') as { n: number };
    expect(left.n).toBe(0);
  });

  it('counts manual page crops and roadmap submissions toward active days even without an actors row', async () => {
    const { atlas, accounts, env } = setup();
    const at = '2026-12-01T00:00:00.000Z';
    accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
      .run('u2', 'Bea', 'bea@example.test', at, at);
    atlas.exec(`
      INSERT INTO roadmap_submissions(id,manifest_url,canonical_url,title,stage,status,submitted_by,created_at,updated_at)
        VALUES('d-1','https://example.org/d1','https://example.org/d1','集韻','dictionaries','planned','u2','2026-12-04T10:00:00.000Z','2026-12-04T10:00:00.000Z');
      INSERT INTO page_crops(id,page_key,document_id,x,y,w,h,character,actor,user,active,revision,created_at,updated_at)
        VALUES('mc:2','p:1',NULL,1,1,10,10,'一',99,'u2',1,0,${Date.parse('2026-12-05T10:00:00.000Z')},${Date.parse('2026-12-05T10:00:00.000Z')});
    `);
    const res = await userDailyTasks(env, 'u2', Date.parse('2026-12-05T12:00:00.000Z'));
    expect(res.active_today).toBe(true);
    expect(res.active_days_30d).toBe(2);
    expect(res.current_run).toBe(2);
    expect(res.tasks.find(t => t.id === 'review_session')?.done).toBe(true);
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
