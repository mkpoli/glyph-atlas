import { describe, expect, test } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import worker from './index';
import { join } from 'node:path';
import PAIRS from './collationPairs.json';
import {
  ADDED_SQL, CollationError, MAX_ANSWERS, MINE_PAIR_SQL, MINE_SQL, PAIR_SQL, UPSERT_SQL, WORK,
  addedPairs, mineAnswers, pairAnswers, parseAnswer, saveAnswers, tally,
} from './collation';

const [A, B] = PAIRS as string[];

function makeDb(index = true) {
  const db = new Database(':memory:');
  let sql = readFileSync(join(import.meta.dir, '../migrations-atlas/0050_collation_answers.sql'), 'utf8')
    + '\n' + readFileSync(join(import.meta.dir, '../migrations-atlas/0052_collation_answers_label_index.sql'), 'utf8');
  if (!index) sql = sql.replace(/CREATE INDEX[^;]+;/g, '');
  db.exec(sql);
  const statement = (query: string, args: unknown[] = []) => ({
    bind: (...values: unknown[]) => statement(query, values),
    all: async () => ({ results: db.query(query).all(...(args as any[])) }),
    first: async () => db.query(query).get(...(args as any[])) ?? null,
    run: async () => { db.query(query).run(...(args as any[])); return { success: true }; },
    _exec: () => /^\s*SELECT\b/i.test(query)
      ? { results: db.query(query).all(...(args as any[])) }
      : (db.query(query).run(...(args as any[])), { results: [] }),
  });
  const ATLAS = { prepare: (query: string) => statement(query), batch: async (list: any[]) => list.map(s => s._exec()) };
  return { db, env: { ATLAS } as unknown as Env };
}

describe('collation answers', () => {
  test('parseAnswer takes known pairs and labels and bounds the time', () => {
    expect(parseAnswer({ pair: A, label: 'none', at: 5 }, 10)).toEqual({ pair: A, label: 'none', style: false, wrong: null, at: 5 });
    expect(parseAnswer({ pair: A, label: null, style: true, wrong: 'z', at: 99 }, 10)).toEqual({ pair: A, label: null, style: true, wrong: 'z', at: 10 });
    expect(parseAnswer({ pair: A, label: 'err' }, 10).at).toBe(10);
    for (const bad of [{ pair: 'c0000-00-00|z0000-00-00', label: 'none' }, { pair: A, label: 'nonsense' }, { pair: A, wrong: 'x' },
      { pair: A, style: 'yes' }, null]) expect(() => parseAnswer(bad, 10)).toThrow(CollationError);
  });

  test('keeps the latest answer per user and pair, and counts each label', async () => {
    const { env } = makeDb();
    expect(await saveAnswers(env, 'u1', { answers: [{ pair: A, label: 'none', at: 100 }] }, 1000))
      .toEqual({ saved: 1, tally: { labels: { none: 1 }, style: 0, wrong: { c: 0, z: 0 }, total: 1 } });
    await saveAnswers(env, 'u2', { answers: [{ pair: A, label: 'err', wrong: 'c', style: true, at: 200 }, { pair: B, label: 'diff', at: 200 }] }, 1000);
    // A later answer replaces the earlier one; one sent late is ignored.
    await saveAnswers(env, 'u1', { answers: [{ pair: A, label: 'err', at: 300 }] }, 1000);
    await saveAnswers(env, 'u1', { answers: [{ pair: A, label: 'crop', at: 150 }] }, 1000);
    const read = await pairAnswers(env, A, 'u1');
    expect(read.tally).toEqual({ labels: { err: 2 }, style: 1, wrong: { c: 1, z: 0 }, total: 2 });
    expect(read.mine).toEqual({ pair: A, label: 'err', style: false, wrong: null, at: 300 });
    expect((await pairAnswers(env, A, null)).mine).toBeNull();
    // Clearing an answer keeps a row with no label, which no count includes.
    await saveAnswers(env, 'u1', { answers: [{ pair: A, label: null, at: 400 }] }, 1000);
    expect((await pairAnswers(env, A, null)).tally.total).toBe(1);
    expect((await mineAnswers(env, 'u2')).answers.map(a => a.pair).sort()).toEqual([A, B].sort());
  });

  test('refuses empty, oversized and unknown requests', async () => {
    const { env } = makeDb();
    await expect(saveAnswers(env, 'u', { answers: [] })).rejects.toThrow(CollationError);
    await expect(saveAnswers(env, 'u', {})).rejects.toThrow(CollationError);
    await expect(saveAnswers(env, 'u', { answers: Array.from({ length: MAX_ANSWERS + 1 }, () => ({ pair: A, label: 'none' })) })).rejects.toThrow(CollationError);
    await expect(pairAnswers(env, 'nope', null)).rejects.toThrow(CollationError);
  });

  test('tally ignores rows without a label', () => {
    expect(tally([{ label: null, style: 1, wrong: 'z' }])).toEqual({ labels: {}, style: 1, wrong: { c: 0, z: 1 }, total: 0 });
  });

  test('addedPairs lists distinct pairs currently labelled added', async () => {
    const { env } = makeDb();
    await saveAnswers(env, 'u1', { answers: [{ pair: A, label: 'added', at: 100 }, { pair: B, label: 'added', at: 100 }] }, 1000);
    await saveAnswers(env, 'u2', { answers: [{ pair: A, label: 'added', at: 200 }] }, 1000);
    expect((await addedPairs(env)).pairs.sort()).toEqual([A, B].sort());
    // Changing away from `added` or clearing removes a pair once no user marks it `added`.
    await saveAnswers(env, 'u1', { answers: [{ pair: B, label: 'repl', at: 300 }] }, 1000);
    expect((await addedPairs(env)).pairs).toEqual([A]);
    await saveAnswers(env, 'u1', { answers: [{ pair: A, label: null, at: 400 }] }, 1000);
    expect((await addedPairs(env)).pairs).toEqual([A]);
    await saveAnswers(env, 'u2', { answers: [{ pair: A, label: null, at: 500 }] }, 1000);
    expect((await addedPairs(env)).pairs).toEqual([]);
  });

  test('supports arbitrary edition pairs isolated by work key', async () => {
    const { env } = makeDb();
    const gy = 'guangyun-naj|guangyun-photographs';
    await saveAnswers(env, 'u1', { work: gy, answers: [{ pair: 'a12b|c34d', label: 'diff', at: 100 }, { pair: '|z99x', label: 'added', at: 100 }] }, 1000);
    await saveAnswers(env, 'u1', { answers: [{ pair: A, label: 'added', at: 100 }] }, 1000);
    expect((await pairAnswers(env, 'a12b|c34d', 'u1', gy)).mine?.label).toBe('diff');
    expect((await mineAnswers(env, 'u1', gy)).answers.map(a => a.pair).sort()).toEqual(['a12b|c34d', '|z99x']);
    expect((await addedPairs(env, gy)).pairs).toEqual(['|z99x']);
    expect((await addedPairs(env)).pairs).toEqual([A]);
    await expect(saveAnswers(env, 'u1', { work: 'same|same', answers: [{ pair: 'a1|b2', label: 'none' }] })).rejects.toThrow(CollationError);
    await expect(saveAnswers(env, 'u1', { work: gy, answers: [{ pair: '|', label: 'none' }] })).rejects.toThrow(CollationError);
    await expect(pairAnswers(env, 'a1|b2', null, '../bad')).rejects.toThrow(CollationError);
  });

  test('every query reads by an index, with no temporary B-tree', () => {
    const plan = (db: Database, sql: string, ...args: unknown[]) =>
      (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...(args as any[])) as { detail: string }[]).map(r => r.detail).join(' | ');
    const { db } = makeDb();
    for (const [sql, args] of [[PAIR_SQL, [WORK, A]], [MINE_PAIR_SQL, [WORK, A, 'u']], [MINE_SQL, ['u', WORK, 10]], [ADDED_SQL, [WORK, 'added', 10]]] as const) {
      const detail = plan(db, sql, ...args);
      expect(detail).toMatch(/SEARCH collation_answers USING (PRIMARY KEY|INDEX idx_collation_answers_user|COVERING INDEX)/);
      expect(detail).not.toContain('TEMP B-TREE');
      expect(detail).not.toMatch(/SCAN collation_answers(?! USING)/);
    }
    // A user's answers are read by the user index; without it they would be read out of every answer
    // to the work, which is what the test would see.
    expect(plan(db, MINE_SQL, 'u', WORK, 10)).toContain('idx_collation_answers_user');
    expect(plan(makeDb(false).db, MINE_SQL, 'u', WORK, 10)).toMatch(/SCAN collation_answers/);
    expect(plan(db, ADDED_SQL, WORK, 'added', 10)).toContain('COVERING INDEX idx_collation_answers_work_label');
    expect(plan(makeDb(false).db, ADDED_SQL, WORK, 'added', 10)).toContain('PRIMARY KEY (work=?)');
    expect(plan(db, 'DELETE FROM collation_answers WHERE user_id=?', 'u')).toContain('idx_collation_answers_user');
    expect(UPSERT_SQL).toContain('WHERE excluded.updated_at > collation_answers.updated_at');
  });
});

describe('collation routes', () => {
  const ORIGIN = 'https://collation.glyphatlas.org';
  const ctx = { waitUntil() {}, passThroughOnException() {} } as unknown as ExecutionContext;
  const migrated = (dir: string) => {
    const db = new Database(':memory:');
    const folder = new URL(`../${dir}/`, import.meta.url);
    for (const file of readdirSync(folder).filter(f => f.endsWith('.sql')).sort()) db.exec(readFileSync(new URL(file, folder), 'utf8'));
    return db;
  };
  const d1 = (db: Database) => {
    const statement = (sql: string, args: any[] = []): any => ({
      bind: (...values: any[]) => statement(sql, values),
      all: async () => ({ results: db.query(sql).all(...args), success: true, meta: {} }),
      run: async () => { const r = db.query(sql).run(...args); return { results: [], success: true, meta: { changes: r.changes, last_row_id: Number(r.lastInsertRowid) } }; },
      first: async (column?: string) => { const row = db.query(sql).get(...args) as any; return column ? row?.[column] ?? null : row; },
      raw: async () => db.query(sql).values(...args),
    });
    return { prepare: (sql: string) => statement(sql), batch: async (list: any[]) => Promise.all(list.map(s => s.all())), exec: async (sql: string) => db.exec(sql) };
  };
  const accounts = migrated('migrations-accounts'), atlas = migrated('migrations-atlas');
  const env = { ACCOUNTS: d1(accounts), ATLAS: d1(atlas), BETTER_AUTH_SECRET: 'collation-test-secret-collation-test-01', MAIL_FROM: 'sign-in@example.org',
    CATALOGUE_LAG: '60', CLAIMS: { limit: async () => ({ success: true }) } } as unknown as Env;
  const jar = new Map<string, string>();
  const send = async (path: string, method = 'GET', body?: unknown) => {
    const response = await worker.fetch(new Request(ORIGIN + path, { method, body: body === undefined ? undefined : JSON.stringify(body), headers: {
      origin: ORIGIN, 'content-type': 'application/json', 'cf-connecting-ip': '192.0.2.20', cookie: [...jar].map(([k, v]) => `${k}=${v}`).join('; ') } }), env, ctx);
    for (const cookie of response.headers.getSetCookie()) { const [k, v] = cookie.split(';')[0].split(/=(.*)/); jar.set(k, v); }
    return response;
  };

  test('anyone reads a pair; only an account records an answer', async () => {
    const read = await send(`/api/collation/pair?pair=${encodeURIComponent(A)}`);
    expect(read.status).toBe(200);
    expect(await read.json()).toEqual({ pair: A, tally: { labels: {}, style: 0, wrong: { c: 0, z: 0 }, total: 0 }, mine: null });
    expect((await send('/api/collation/pair?pair=nope')).status).toBe(400);
    expect((await send('/api/collation/answers', 'POST', { answers: [{ pair: A, label: 'none' }] })).status).toBe(401);
    expect((await send('/api/auth/sign-in/anonymous', 'POST', {})).status).toBe(200);
    expect((await send('/api/collation/answers', 'POST', { answers: [{ pair: A, label: 'none' }] })).status).toBe(401);
    expect(await (await send('/api/collation/mine')).json()).toEqual({ answers: [] });
    const addedRes = await send('/api/collation/added');
    expect(addedRes.status).toBe(200);
    expect(addedRes.headers.get('cache-control')).toBe('public, max-age=60');
    expect(await addedRes.json()).toEqual({ pairs: [] });
    expect(atlas.query('SELECT COUNT(*) AS n FROM collation_answers').get()).toEqual({ n: 0 });
  });
});
