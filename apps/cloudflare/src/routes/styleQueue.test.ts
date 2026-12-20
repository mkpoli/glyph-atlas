import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { bundleKey, cropId, publicId } from '../atlas3';
import { d1 } from '../forms.test';
import { setStyles } from './review';
import { styleQueueListing, styleQueuePageQuery } from './styleQueue';

const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });
(globalThis as any).caches = { default: { match: async () => undefined, put: async () => {} } };

const PAGE = 24000, BOOK = 1;
const ctx = { waitUntil: () => {} } as unknown as ExecutionContext;

function setup() {
  const db = new Database(':memory:');
  databases.push(db);
  const migrations = new URL('../../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(name => name.endsWith('.sql')).sort())
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  db.exec(`INSERT OR IGNORE INTO codes VALUES
      ('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),('state',3,'seen'),('state',4,'hard'),
      ('style',0,'cursive'),('style',1,'running'),('style',2,'unassessed'),('style',4,'formal'),('style',7,'regular'),('style',9,'ming'),
      ('category',3,'kana'),('build',0,'build-1');
    INSERT INTO books(id,key,title) VALUES(${BOOK},'hk:a','Book A');
    INSERT INTO graphemes(id,text,head) VALUES(1,'あ',1);
    INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${PAGE},'hk:a:1',${BOOK},1,20);
    INSERT INTO generation(id,gen) VALUES(0,1);
    INSERT INTO site VALUES('collection','{"crops":6}'),('review_epoch','3'),('style_queue_run','style-run-1');
    INSERT INTO style_runs VALUES('style-run-1','build-1','v3/styles/build-1/style-run-1/manifest.json','ready',1700000000000);`);

  const ids = Array.from({ length: 6 }, (_, slot) => cropId(PAGE, slot));
  const insertCrop = db.prepare('INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision,flags) VALUES(?,?,?,?,?,?,2,0,1,?,0,0,0)');
  for (const [slot, id] of ids.entries()) insertCrop.run(id, 0, BOOK, 1, 2, 3, id);

  // Slot 2 has a stale revision in the queue; slot 3 has a recut review box (effective cut 1 vs queued cut 0);
  // slot 4 had its style changed since the queue was built.
  db.exec(`UPDATE crops SET revision=2 WHERE id=${ids[2]};
    INSERT INTO reviews(crop,gen,at,state,x,y,w,h) VALUES(${ids[3]},1,0,0,1,0,1,1);
    UPDATE crops SET style=7 WHERE id=${ids[4]};`);

  const insertQueue = db.prepare(`INSERT INTO style_queue
    (run,rank,crop,cut,revision,input_style,reason,predicted,predicted_alt,confidence,margin)
    VALUES('style-run-1',?,?,0,0,2,'unassessed','regular','ming',0.62,0.24)`);
  for (const [idx, id] of ids.entries()) insertQueue.run(idx + 1, id);

  const objects = new Map<string, Uint8Array>([
    ['v3/pub/p/facets.json.gz', gzipSync(JSON.stringify({ pub: 'p', cells: [], chars: {} }))],
    [bundleKey(PAGE, 1), gzipSync(JSON.stringify({
      key: 'hk:a:1', book: BOOK, rev: 1, page: null,
      crops: ids.map((_, slot) => ({ slot, id: `hk:a${slot}`, label: 'あ', image: `/atlas/media/a${slot}.webp`, box: { x: slot, y: 0, w: 1, h: 1 } })),
    }))],
  ]);
  const bucket = { get: async (key: string) => objects.has(key) ? { body: new Response(objects.get(key)).body! } : null };
  const env = { ATLAS: d1(db), MEDIA: bucket, CATALOGUE_LAG: '0' } as unknown as Env;
  return { db, env, ids };
}

describe('style active-learning queue', () => {
  it('uses the single clustered PRIMARY KEY(run, rank, crop) with zero secondary indexes and no temp B-tree', () => {
    const { db } = setup();
    const explain = (sql: string, params: unknown[]) => {
      const stmt = db.prepare(`EXPLAIN QUERY PLAN ${sql}`);
      try {
        return (stmt.all(...(params as any[])) as { detail: string }[]).map(row => row.detail).join(' | ');
      } finally {
        stmt.finalize();
      }
    };

    // Confirm zero secondary indexes on style_queue.
    const secondary = db.query("SELECT name FROM sqlite_master WHERE type='index' AND tbl_name='style_queue' AND sql IS NOT NULL").all();
    expect(secondary).toEqual([]);

    const firstPlan = explain(styleQueuePageQuery(false), ['style-run-1', 48]);
    expect(firstPlan).toContain('USING PRIMARY KEY');
    expect(firstPlan).not.toContain('TEMP B-TREE');
    expect(firstPlan).not.toMatch(/SCAN style_queue(?! USING)/);

    const nextPlan = explain(styleQueuePageQuery(true), ['style-run-1', 10, 12345, 48]);
    expect(nextPlan).toContain('USING PRIMARY KEY');
    expect(nextPlan).not.toContain('TEMP B-TREE');
    expect(nextPlan).not.toMatch(/SCAN style_queue(?! USING)/);

    // Proof that ordering by a non-PK order without an index triggers TEMP B-TREE.
    const unsortedPlan = explain(styleQueuePageQuery(false).replace('ORDER BY q.rank, q.crop', 'ORDER BY q.crop, q.rank'), ['style-run-1', 48]);
    expect(unsortedPlan).toContain('TEMP B-TREE');
  });

  it('serves live-valid candidates in rank order, skips stale rows, and advances the cursor', async () => {
    const { env, ids } = setup();
    const page1 = await styleQueueListing(env, ctx, new URL('https://x/atlas/style-queue?limit=2'));
    expect(page1.run).toBe('style-run-1');
    expect(page1.items.map((item: any) => item.id)).toEqual([publicId(ids[0]), publicId(ids[1])]);
    expect(page1.items[0].style_prediction).toMatchObject({
      run: 'style-run-1', rank: 1, reason: 'unassessed', predicted: 'regular', predicted_alt: 'ming',
    });
    expect(page1.has_more).toBe(true);
    expect(page1.next).toBe(`2:${ids[1]}`);

    const page2 = await styleQueueListing(env, ctx, new URL(`https://x/atlas/style-queue?limit=2&cursor=${encodeURIComponent(page1.next)}`));
    // Slots 2, 3, 4 are stale (revision, cut, style), leaving slot 5.
    expect(page2.items.map((item: any) => item.id)).toEqual([publicId(ids[5])]);
    expect(page2.skipped_stale).toBe(3);
    expect(page2.has_more).toBe(false);
    expect(page2.next).toBeNull();
  });

  it('rejects unsupported query filters and malformed cursors', async () => {
    const { env } = setup();
    await expect(styleQueueListing(env, ctx, new URL('https://x/atlas/style-queue?style=formal'))).rejects.toThrow('Unsupported filter: style.');
    await expect(styleQueueListing(env, ctx, new URL('https://x/atlas/style-queue?cursor=bad'))).rejects.toThrow('Invalid cursor.');
  });

  it('suppresses accepted crops automatically after /atlas/styles increments revision (zero extra queue delete writes)', async () => {
    const { env, ids } = setup();
    const res = await setStyles(env, {
      id: '11111111-1111-4111-8111-111111111111',
      style: 'regular',
      crops: [{ id: publicId(ids[0]), revision: 0 }],
    }, 'reviewer-1');
    expect(res.crops).toHaveLength(1);
    expect(res.refused).toHaveLength(0);

    const nextView = await styleQueueListing(env, ctx, new URL('https://x/atlas/style-queue?limit=2'));
    expect(nextView.items.map((item: any) => item.id)).toEqual([publicId(ids[1]), publicId(ids[5])]);
    expect(nextView.skipped_stale).toBe(4);
  });
});
