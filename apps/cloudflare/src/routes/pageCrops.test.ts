import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { d1 } from '../forms.test';
import { applyPageOrder, getPageOrder, listBookPageOrders, listPageCrops, pageCropsRoute } from './pageCrops';
import { setStyles } from './review';
import { publicId } from '../atlas3';

function fakeD1(db: Database) {
  const prep = (sql: string, params: any[] = []) => ({
    bind: (...next: any[]) => prep(sql, next),
    first: async () => db.query(sql).get(...params) ?? null,
    all: async () => ({ results: db.query(sql).all(...params) }),
    run: async () => { db.query(sql).run(...params); return { success: true }; },
  });
  return {
    prepare: (sql: string) => prep(sql),
    batch: async (stmts: any[]) => Promise.all(stmts.map(s => s.run())),
  };
}

function setupEnv() {
  const db = new Database(':memory:');
  const migDir = join(import.meta.dir, '../../migrations-atlas');
  db.exec(`
    CREATE TABLE actors(id INTEGER PRIMARY KEY, key TEXT NOT NULL UNIQUE, user TEXT, via TEXT, at INTEGER);
    CREATE TABLE actor_stats(actor INTEGER PRIMARY KEY, reviews INTEGER, rounds INTEGER, at INTEGER);
  `);
  db.exec(readFileSync(join(migDir, '0034_page_crops.sql'), 'utf8'));
  db.exec(readFileSync(join(migDir, '0037_page_order.sql'), 'utf8'));
  const env = { ATLAS: fakeD1(db) } as unknown as Env;
  return { db, env };
}

describe('pageCropsRoute', () => {
  it('creates, updates, retires manual page crops and tracks actor_stats contributions', async () => {
    const { db, env } = setupEnv();
    const pageKey = 'guangyun-naj:10';

    const createReq = new Request(`https://glyphatlas.org/atlas/pages/${encodeURIComponent(pageKey)}/units`, {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({
        box: { x: 100, y: 200, w: 84, h: 79 },
        character: '鯼',
        document_id: 'guangyun-naj:1',
        idempotency_key: 'idem-1',
      }),
    });
    const createdRes = await pageCropsRoute(env, createReq, `/atlas/pages/${encodeURIComponent(pageKey)}/units`, 'user-1');
    expect(createdRes?.status).toBe(201);
    const created = await createdRes!.json() as any;
    expect(created.item).toMatchObject({
      box: { x: 100, y: 200, w: 84, h: 79 },
      character: '鯼',
      manual: true,
      revision: 0,
    });
    expect(created.item.id.startsWith('mc:')).toBe(true);

    // Contribution system (`actor_stats.reviews`) incremented by 1.
    expect(db.query('SELECT reviews FROM actor_stats').get()).toEqual({ reviews: 1 });

    // Idempotent retry returns the same item without double-counting contributions.
    const retryRes = await pageCropsRoute(
      env,
      new Request(createReq.url, { method: 'POST', body: JSON.stringify({ box: { x: 100, y: 200, w: 84, h: 79 }, idempotency_key: 'idem-1' }) }),
      `/atlas/pages/${encodeURIComponent(pageKey)}/units`,
      'user-1',
    );
    expect(retryRes?.status).toBe(200);
    expect((await retryRes!.json() as any).item.id).toBe(created.item.id);
    expect(db.query('SELECT reviews FROM actor_stats').get()).toEqual({ reviews: 1 });

    // Listed on the page.
    const listed = await listPageCrops(env, pageKey);
    expect(listed).toHaveLength(1);
    expect(listed[0].character).toBe('鯼');

    // Update box + character.
    const updatePath = `/atlas/pages/${encodeURIComponent(pageKey)}/units/${encodeURIComponent(created.item.id)}`;
    const updateRes = await pageCropsRoute(
      env,
      new Request(`https://glyphatlas.org${updatePath}`, {
        method: 'POST',
        body: JSON.stringify({ box: { x: 110, y: 205, w: 88, h: 80 }, character: '緃' }),
      }),
      updatePath,
      'user-1',
    );
    expect(updateRes?.status).toBe(200);
    expect((await updateRes!.json() as any).item).toMatchObject({
      box: { x: 110, y: 205, w: 88, h: 80 },
      character: '緃',
      revision: 1,
    });

    // Retire removes it from the page and decrements actor_stats.reviews.
    const retireRes = await pageCropsRoute(
      env,
      new Request(`https://glyphatlas.org${updatePath}`, {
        method: 'POST',
        body: JSON.stringify({ active: false }),
      }),
      updatePath,
      'user-1',
    );
    expect(retireRes?.status).toBe(200);
    expect(await listPageCrops(env, pageKey)).toHaveLength(0);
    expect(db.query('SELECT reviews FROM actor_stats').get()).toEqual({ reviews: 0 });
  });

  it('supports IDS labels and blank (null) labels on manual page crops', async () => {
    const { env } = setupEnv();
    const pageKey = 'zhengzitong-naj:187';
    const basePath = `/atlas/pages/${encodeURIComponent(pageKey)}/units`;

    // Create with an IDS description
    const idsRes = await pageCropsRoute(
      env,
      new Request(`https://glyphatlas.org${basePath}`, {
        method: 'POST',
        body: JSON.stringify({ box: { x: 367, y: 609, w: 87, h: 78 }, character: '⿰亻反' }),
      }),
      basePath,
      'user-ids',
    );
    expect(idsRes?.status).toBe(201);
    const created = await idsRes!.json() as any;
    expect(created.item).toMatchObject({ character: '⿰亻反', state: 'checked' });

    // Clear label back to blank (null) -> unreviewed
    const updatePath = `${basePath}/${encodeURIComponent(created.item.id)}`;
    const clearRes = await pageCropsRoute(
      env,
      new Request(`https://glyphatlas.org${updatePath}`, {
        method: 'POST',
        body: JSON.stringify({ character: '' }),
      }),
      updatePath,
      'user-ids',
    );
    expect(clearRes?.status).toBe(200);
    expect((await clearRes!.json() as any).item).toMatchObject({ character: null, state: 'unreviewed' });
  });

  it('saves, updates, and resets manual reading order while preserving unlisted crops', async () => {
    const { db, env } = setupEnv();
    const pageKey = 'yupian:27';
    const orderPath = `/atlas/pages/${encodeURIComponent(pageKey)}/order`;

    expect(await getPageOrder(env, pageKey)).toBeNull();

    // Save initial custom reading order.
    const saveRes = await pageCropsRoute(
      env,
      new Request(`https://glyphatlas.org${orderPath}`, {
        method: 'POST',
        body: JSON.stringify({ crop_ids: ['c3', 'c1', 'c2'], document_id: 'yupian' }),
      }),
      orderPath,
      'user-1',
    );
    expect(saveRes?.status).toBe(200);
    expect(await saveRes!.json()).toEqual({ custom: true, crop_ids: ['c3', 'c1', 'c2'], revision: 1 });
    expect(db.query('SELECT reviews FROM actor_stats').get()).toEqual({ reviews: 1 });

    const loaded = await getPageOrder(env, pageKey);
    expect(loaded).toEqual({ crop_ids: ['c3', 'c1', 'c2'], revision: 1 });

    // applyPageOrder orders listed crops and appends any unlisted crops without dropping them.
    const units = [{ id: 'c1' }, { id: 'c2' }, { id: 'c3' }, { id: 'mc:new' }];
    expect(applyPageOrder(units, loaded!.crop_ids).map(u => u.id)).toEqual(['c3', 'c1', 'c2', 'mc:new']);

    // listBookPageOrders returns the saved page order for book export.
    const bookOrders = await listBookPageOrders(env, 'yupian');
    expect(bookOrders.orders.get(pageKey)).toEqual(['c3', 'c1', 'c2']);
    expect(bookOrders.maxUpdatedAt).toBeGreaterThan(0);

    // Update increments revision.
    const updateRes = await pageCropsRoute(
      env,
      new Request(`https://glyphatlas.org${orderPath}`, {
        method: 'POST',
        body: JSON.stringify({ crop_ids: ['c2', 'c3', 'c1'], document_id: 'yupian' }),
      }),
      orderPath,
      'user-1',
    );
    expect(updateRes?.status).toBe(200);
    expect(await updateRes!.json()).toEqual({ custom: true, crop_ids: ['c2', 'c3', 'c1'], revision: 2 });

    // Duplicate IDs are rejected.
    await expect(
      pageCropsRoute(
        env,
        new Request(`https://glyphatlas.org${orderPath}`, {
          method: 'POST',
          body: JSON.stringify({ crop_ids: ['c1', 'c1'] }),
        }),
        orderPath,
        'user-1',
      ),
    ).rejects.toThrow(/Duplicate crop ID/);

    // Reset clears the override.
    const resetRes = await pageCropsRoute(
      env,
      new Request(`https://glyphatlas.org${orderPath}`, {
        method: 'POST',
        body: JSON.stringify({ reset: true }),
      }),
      orderPath,
      'user-1',
    );
    expect(resetRes?.status).toBe(200);
    expect(await resetRes!.json()).toEqual({ custom: false, crop_ids: [], revision: 0 });
    expect(await getPageOrder(env, pageKey)).toBeNull();
  });

  it('tracks script style assignments in actor_stats and decrements when the same user clears to unassessed', async () => {
    const db = new Database(':memory:');
    const migDir = join(import.meta.dir, '../../migrations-atlas');
    for (const file of readdirSync(migDir).filter(f => f.endsWith('.sql')).sort()) {
      db.exec(readFileSync(join(migDir, file), 'utf8'));
    }
    const env = { ATLAS: d1(db) } as unknown as Env;
    const cropId = (1 << 24) | 1;
    db.exec(`
      INSERT INTO generation(id,gen) VALUES(0,1);
      INSERT INTO books(id,key) VALUES(1,'book1');
      INSERT INTO pages(id,key,book,rev) VALUES(1,'p:1',1,1);
      INSERT INTO codes(field,code,key) VALUES('style',1,'regular'),('style',2,'running');
      INSERT INTO crops(id,kind,book,state,quiz,shuffle,revision) VALUES(${cropId},0,1,0,1,0,0);
    `);
    const pid = publicId(cropId);
    const styled = await setStyles(env, { id: '11111111-1111-4111-8111-111111111111', style: 'regular', crops: [{ id: pid, revision: 0 }] }, 'user-1');
    expect(styled.crops).toHaveLength(1);
    expect(db.query('SELECT reviews FROM actor_stats').get()).toEqual({ reviews: 1 });

    // Idempotent retry does not double-count.
    await setStyles(env, { id: '11111111-1111-4111-8111-111111111111', style: 'regular', crops: [{ id: pid, revision: 0 }] }, 'user-1');
    expect(db.query('SELECT reviews FROM actor_stats').get()).toEqual({ reviews: 1 });

    // Clearing own style to unassessed decrements back to 0.
    const cleared = await setStyles(env, { id: '22222222-2222-4222-8222-222222222222', style: 'unassessed', crops: [{ id: pid, revision: 1 }] }, 'user-1');
    expect(cleared.crops).toHaveLength(1);
    expect(db.query('SELECT reviews FROM actor_stats').get()).toEqual({ reviews: 0 });
  });
});
