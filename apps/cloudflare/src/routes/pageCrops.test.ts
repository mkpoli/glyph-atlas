import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { listPageCrops, pageCropsRoute } from './pageCrops';
import type { Env } from '../env';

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
});
