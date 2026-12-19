import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { finishForgetting } from './accounts';
import { computePoints, grantAwards, levelProgress, topBadgesForUsers, userAwards, userAwardsQuery } from './awards';
import { updatePreferences } from './preferences';
import { rankingMe, rankingRows, refreshStandings } from './routes/ranking';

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
  atlas.exec('DELETE FROM roadmap_submissions');
  const accounts = migrated('migrations-accounts');
  const at = '2026-12-04T00:00:00.000Z';
  accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
    .run('u1', 'Ada', 'ada@example.test', at, at);
  accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
    .run('u2', 'Bea', 'bea@example.test', at, at);

  atlas.exec(`
    INSERT INTO site(key,value) VALUES('standings_at','${at}');
    INSERT INTO standings(key,user,actor,reviews,written_forms,form_decisions,claims,rulings,total,updated_at) VALUES
      ('u1','u1','u1',120,2,0,1,0,123,'${at}'),
      ('u2','u2','u2',5,0,0,0,0,5,'${at}'),
      ('actor:old',NULL,'old',50,0,0,0,0,50,'${at}');
  `);
  const env = {
    ATLAS: d1(atlas),
    ACCOUNTS: d1(accounts),
    MEDIA: { list: async () => ({ objects: [], truncated: false }), delete: async () => {} },
  } as unknown as Env;
  return { atlas, accounts, env };
}

describe('retroactive awards and badges', () => {
  it('grants retroactive badges at launch, keeps earned badges permanently, and grants new ones later', async () => {
    const { atlas, env } = setup();
    const launch = await grantAwards(env, '2026-12-04T12:17:00.000Z');
    expect(launch.retro).toBe(true);
    expect(launch.granted).toBeGreaterThan(0);

    const u1 = await userAwards(env, 'u1');
    expect(u1.launch_at).toBe('2026-12-04T12:17:00.000Z');
    const u1Ids = u1.items.map(i => i.badge);
    expect(u1Ids).toContain('founding_contributor');
    expect(u1Ids).toContain('decisions_50');
    expect(u1Ids).toContain('reviews_100');
    expect(u1Ids).toContain('forms_1');
    expect(u1Ids).toContain('claims_1');
    expect(u1.items.every(i => i.retro)).toBe(true);

    // Repeating with no changes writes nothing.
    expect(await grantAwards(env, '2026-12-04T13:17:00.000Z')).toEqual({ granted: 0, retro: false });

    // Lowering u1's standing later does NOT revoke already-earned badges.
    atlas.exec(`UPDATE standings SET reviews=1, total=1 WHERE key='u1'`);
    expect(await grantAwards(env, '2026-12-04T14:17:00.000Z')).toEqual({ granted: 0, retro: false });
    expect((await userAwards(env, 'u1')).items.map(i => i.badge)).toEqual(u1Ids);

    // u2 crosses a new threshold post-launch -> granted decisions_10, reviews_10, and badge_collector_5 with retro = false.
    atlas.exec(`UPDATE standings SET reviews=12, total=12 WHERE key='u2'`);
    expect(await grantAwards(env, '2026-12-04T15:17:00.000Z')).toEqual({ granted: 3, retro: false });
    const u2 = await userAwards(env, 'u2');
    const dec10 = u2.items.find(i => i.badge === 'decisions_10');
    expect(dec10).toMatchObject({ badge: 'decisions_10', retro: false, at: '2026-12-04T15:17:00.000Z' });
  });

  it('shows top badge on public ranking only when public_badges is opted in and cleans up on deletion', async () => {
    const { atlas, accounts, env } = setup();
    await grantAwards(env, '2026-12-04T12:17:00.000Z');

    // Default public_badges = false -> omitted from ranking rows.
    const before = await rankingRows(env, 'all');
    expect(before.find(r => r.user === 'u1')?.badge).toBeUndefined();

    // Opt in -> highest-ranked badge (podium_gold for #1) appears on u1's ranking row.
    await updatePreferences(env, 'u1', { public_badges: true });
    const after = await rankingRows(env, 'all');
    expect(after.find(r => r.user === 'u1')?.badge).toBe('podium_gold');
    expect(after.find(r => r.user === 'u2')?.badge).toBeUndefined();
    expect((await topBadgesForUsers(env, ['u1'])).get('u1')).toBe('podium_gold');

    // Choosing a featured_badge showcases that earned badge instead; an unowned badge is ignored.
    await updatePreferences(env, 'u1', { featured_badge: 'founding_contributor' });
    expect((await rankingRows(env, 'all')).find(r => r.user === 'u1')?.badge).toBe('founding_contributor');
    await updatePreferences(env, 'u1', { featured_badge: 'decisions_5000' });
    expect((await rankingRows(env, 'all')).find(r => r.user === 'u1')?.badge).toBe('podium_gold');

    // Deleting u1 removes their awards via finishForgetting.
    accounts.exec(`DELETE FROM "user" WHERE id='u1'; INSERT INTO forgotten(user,at) VALUES('u1','2026-12-04T16:00:00.000Z')`);
    await finishForgetting(env);
    expect(atlas.query("SELECT count(*) AS n FROM awards WHERE user='u1'").get()).toEqual({ n: 0 });
  });

  it('computes weighted points, scholar levels, and grants exclusive/rhythm badges', async () => {
    const { atlas, env } = setup();
    atlas.exec(`
      INSERT INTO actors(id,key,user,via,at) VALUES(1,'u1','u1','account',1);
      UPDATE standings SET reviews=120, written_forms=2, form_decisions=1, claims=1, rulings=1, total=125 WHERE key='u1';
      INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES
        (1,'n1',1,'{}','{}',${Date.parse('2026-12-04T17:30:00.000Z')},0),
        (2,'e1',1,'{}','{}',${Date.parse('2026-12-04T21:15:00.000Z')},0),
        (3,'w1',1,'{}','{}',${Date.parse('2026-12-05T18:00:00.000Z')},0);
    `);
    // 17:30 UTC = 02:30 JST (Sat, night_owl + Sat); 21:15 UTC = 06:15 JST (Sat, early_bird); 2026-12-05 18:00 UTC = Sun 03:00 JST (Sun)
    await updatePreferences(env, 'u1', { timezone: 'Asia/Tokyo' });
    await grantAwards(env, '2026-12-06T00:00:00.000Z');

    const res = await userAwards(env, 'u1');
    const ids = res.items.map(i => i.badge);
    expect(ids).toContain('podium_gold');
    expect(ids).toContain('polymath');
    expect(ids).toContain('well_rounded');
    expect(ids).toContain('night_owl');
    expect(ids).toContain('early_bird');
    expect(ids).toContain('weekend_scholar');
    expect(ids).toContain('badge_collector_5');
    expect(res.level.points).toBe(computePoints({ reviews: 120, written_forms: 2, form_decisions: 1, claims: 1, rulings: 1 }, ids));
    expect(res.level.level).toBeGreaterThan(5);
    expect(levelProgress(0)).toEqual({ level: 1, points: 0, current_level_points: 0, next_level_points: 20, progress: 0 });
  });

  it('counts credited roadmap documents in standings, ranking, points, and document awards', async () => {
    const { atlas, env } = setup();
    const now = '2026-12-05T03:00:00.000Z';
    atlas.prepare(
      `INSERT INTO roadmap_submissions(id,manifest_url,canonical_url,title,stage,status,submitted_by,created_at,updated_at)
       VALUES(?,?,?,?,?,?,?,?,?)`,
    ).run('doc-1', 'https://example.org/m1', 'https://example.org/m1', '解観左券', 'dictionaries', 'planned', 'u1', now, now);

    await refreshStandings(env, now);
    await grantAwards(env, now);

    const me = await rankingMe(env, 'u1', 'documents');
    expect(me.place).toBe(1);
    expect(me.documents).toBe(1);
    expect(me.all_total).toBe(1);

    const docBoard = await rankingRows(env, 'documents');
    expect(docBoard.length).toBe(1);
    expect(docBoard[0].user).toBe('u1');
    expect(docBoard[0].total).toBe(1);

    const awards = await userAwards(env, 'u1');
    const ids = awards.items.map(i => i.badge);
    expect(ids).toContain('documents_1');
    expect(awards.level.points).toBe(computePoints({ documents: 1 }, ids));
  });

  it('counts documents in breadth awards, non-submission activity in rhythm awards, and backfills historical style and roadmap counts', async () => {
    const { atlas, env } = setup();
    const now = '2026-12-06T09:00:00.000Z';
    // Give u2 three kinds including documents (reviews + claims + documents) -> qualifies for well_rounded.
    atlas.exec(`
      UPDATE standings SET reviews=5, written_forms=0, form_decisions=0, claims=1, rulings=0, documents=1, total=7 WHERE key='u2';
      INSERT INTO actors(id,key,user,via,at) VALUES(2,'u2','u2','account',1);
      INSERT INTO page_crops(id,page_key,document_id,x,y,w,h,character,actor,user,active,revision,created_at,updated_at)
        VALUES('mc:1','p:1',NULL,1,1,10,10,'一',2,'u2',1,0,${Date.parse('2026-12-05T02:00:00.000Z')},${Date.parse('2026-12-05T02:00:00.000Z')});
      INSERT INTO roadmap_submissions(id,manifest_url,canonical_url,title,stage,status,submitted_by,created_at,updated_at)
        VALUES('doc-rhythm','https://example.org/r','https://example.org/r','韻書','dictionaries','planned','u2','2026-12-06T06:00:00.000Z','2026-12-06T06:00:00.000Z');
    `);
    await grantAwards(env, now);
    const ids = (await userAwards(env, 'u2')).items.map(i => i.badge);
    expect(ids).toContain('well_rounded');
    expect(ids).toContain('night_owl');
    expect(ids).toContain('early_bird');
    expect(ids).toContain('weekend_scholar');

    // Backfill migration 0035 sums pre-existing STYLE_KIND (kind=9) events into actor_stats.
    atlas.exec(`
      INSERT INTO books(id,key) VALUES(1,'b');
      INSERT INTO pages(id,key,book,rev) VALUES(1,'p',1,1);
      INSERT INTO crops(id,kind,book,state,quiz,shuffle) VALUES(1,0,1,0,1,0),(2,0,1,0,1,0);
      INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,style) VALUES
        (10,1,1,0,0,2,1,1000,9,1),
        (11,2,1,0,0,2,1,2000,9,2),
        (12,2,2,0,0,2,1,3000,9,NULL);
    `);
    const styleSql = readFileSync(new URL('../migrations-atlas/0035_backfill_style_counts.sql', import.meta.url), 'utf8');
    atlas.exec(styleSql);
    expect(atlas.query('SELECT reviews,at FROM actor_stats WHERE actor=2').get()).toEqual({ reviews: 1, at: 3000 });

    // Backfill migration 0036 populates static Roadmap document credits for linked accounts.
    const roadmapSql = readFileSync(new URL('../migrations-atlas/0036_backfill_static_roadmap_credits.sql', import.meta.url), 'utf8');
    atlas.exec(roadmapSql);
    const linkedDocs = atlas.query("SELECT count(*) AS n FROM roadmap_submissions WHERE submitted_by IS NOT NULL AND status<>'rejected'").get() as { n: number };
    expect(linkedDocs.n).toBeGreaterThan(150);
  });

  it('reads user awards by index without a temp b-tree', () => {
    const { atlas } = setup();
    const plan = (atlas.query(`EXPLAIN QUERY PLAN ${userAwardsQuery()}`).all('u1') as { detail: string }[])
      .map(r => r.detail).join(' | ');
    expect(plan).toContain('awards_user_at');
    expect(plan).not.toContain('TEMP B-TREE');
  });
});
