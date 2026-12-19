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
  it('aggregates live collection counts, publications, reviews, top corpora, and user growth', async () => {
    const atlas = migrated('migrations-atlas');
    const accounts = migrated('migrations-accounts');

    atlas.prepare(`INSERT INTO site(key,value) VALUES('collection',?)`).run(JSON.stringify({
      published: {
        crops: 2939743,
        pages: 16414,
        books: 2634,
        graphemes: 132597,
        by_prefix: {
          codh: { books: 44, pages: 4266, crops: 1086287 },
          hl: { books: 1485, pages: 4978, crops: 524462 },
          'guangyun-chongxiu': { books: 5, pages: 89, crops: 22390 },
        },
      },
    }));
    atlas.prepare(
      `INSERT INTO standings(key,user,actor,reviews,written_forms,form_decisions,claims,rulings,documents,total,updated_at)
       VALUES('u1','u1','u1',100,2,3,4,5,1,115,'2026-12-06T00:00:00.000Z')`,
    ).run();
    atlas.exec(`
      INSERT INTO actors(id,key,user,via,at) VALUES(1,'u1','u1','account',1);
      INSERT INTO imports(stamp,at) VALUES
        ('pub:20261019T130000Z', ${Math.floor(Date.parse('2026-10-19T13:00:00Z') / 1000)}),
        ('pub:20261205T130000Z', ${Math.floor(Date.parse('2026-12-05T13:00:00Z') / 1000)}),
        ('other-stamp', ${Math.floor(Date.parse('2026-12-05T14:00:00Z') / 1000)});
      INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES
        (1,'s1',1,'{}','{}',${Date.parse('2026-11-01T10:00:00Z')},0),
        (2,'s2',1,'{}','{}',${Date.parse('2026-12-04T10:00:00Z')},0),
        (3,'s3',1,'{}','{}',${Date.parse('2026-12-04T11:00:00Z')},1);
    `);

    accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
      .run('u1', 'Ada', 'ada@example.test', '2026-10-01T10:00:00.000Z', '2026-10-01T10:00:00.000Z');
    accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
      .run('u2', 'Ben', 'ben@example.test', '2026-10-25T10:00:00.000Z', '2026-10-25T10:00:00.000Z');

    const env = { ATLAS: d1(atlas), ACCOUNTS: d1(accounts) } as unknown as Env;
    const stats = await siteTimelineStats(env, '2026-12-06T05:00:00.000Z');

    expect(stats.totals.crops).toBe(2939743);
    expect(stats.totals.dictionaries).toBe(3);
    expect(stats.totals.publications).toBe(2);
    expect(stats.publications_growth).toEqual([
      { day: '2026-10-19', count: 1, cum: 1 },
      { day: '2026-12-05', count: 1, cum: 2 },
    ]);
    expect(stats.reviews_growth).toEqual([
      { day: '2026-11-01', count: 1, cum: 1 },
      { day: '2026-12-04', count: 1, cum: 2 },
    ]);
    expect(stats.top_corpora[0]).toEqual({ key: 'codh', crops: 1086287, pages: 4266, books: 44 });
    expect(stats.top_corpora.length).toBe(3);
  });
});
