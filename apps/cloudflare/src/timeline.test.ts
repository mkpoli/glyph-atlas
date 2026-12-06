import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { siteTimelineStats } from './timeline';

function migrated(dir: string) {
  const db = new Database(':memory:');
  const migrations = new URL(`../${dir}/`, import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  return db;
}

describe('site timeline stats', () => {
  it('aggregates live collection counts, standings, proposals, and cumulative user growth', async () => {
    const atlas = migrated('migrations-atlas');
    const accounts = migrated('migrations-accounts');

    atlas.prepare(`INSERT INTO site(key,value) VALUES('collection',?)`).run(JSON.stringify({
      published: { crops: 2450000, pages: 12000, books: 1800, graphemes: 68000, dictionaries: 42 },
    }));
    atlas.prepare(
      `INSERT INTO standings(key,user,actor,reviews,written_forms,form_decisions,claims,rulings,documents,total,updated_at)
       VALUES('u1','u1','u1',100,2,3,4,5,1,115,'2026-12-06T00:00:00.000Z')`,
    ).run();

    accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
      .run('u1', 'Ada', 'ada@example.test', '2026-10-01T10:00:00.000Z', '2026-10-01T10:00:00.000Z');
    accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
      .run('a1', 'anon-123456', 'a1@anon.invalid', '2026-10-01T11:00:00.000Z', '2026-10-01T11:00:00.000Z');
    accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
      .run('u2', 'Ben', 'ben@example.test', '2026-10-25T10:00:00.000Z', '2026-10-25T10:00:00.000Z');

    const env = { ATLAS: d1(atlas), ACCOUNTS: d1(accounts) } as unknown as Env;
    const stats = await siteTimelineStats(env, '2026-12-06T05:00:00.000Z');

    expect(stats.totals.crops).toBe(2450000);
    expect(stats.totals.books).toBe(1800);
    expect(stats.totals.contributors).toBe(1);
    expect(stats.totals.decisions).toBe(115);
    expect(stats.totals.users_named).toBe(2);
    expect(stats.totals.users_total).toBe(3);
    expect(stats.totals.roadmap_proposals).toBeGreaterThanOrEqual(5);
    expect(stats.user_growth).toEqual([
      { day: '2026-10-01', named: 1, total: 2, cum_named: 1, cum_total: 2 },
      { day: '2026-10-25', named: 1, total: 1, cum_named: 2, cum_total: 3 },
    ]);
  });
});
