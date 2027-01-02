import { afterAll, expect, test } from 'bun:test';
import { Database } from 'bun:sqlite';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { RunPack, shadowRuns } from './runPack';

const root = mkdtempSync(join(tmpdir(), 'runs-'));
afterAll(() => rmSync(root, { recursive: true, force: true }));
const script = fileURLToPath(new URL('../../../tests/test_atlas3_run_pack.py', import.meta.url));
const { shadow } = JSON.parse(execFileSync('python3', [script, root], { encoding: 'utf8' }));
const name = shadow.split(':')[0] + '.bin';
const file = readFileSync(join(root, name));
const ids = Array.from({ length: 12 }, (_, i) => (30000 + Math.min(i, 2) + Number(i === 11)) * 2 ** 24 + 40 - i);
const calls: number[] = [];
const media = { async get(key: string, { range: { offset, length } }: any) {
  expect(key).toBe('v3/runs/v1/' + name);
  calls.push(length);
  return { body: new Response(file.subarray(offset, offset + length)).body! };
} } as unknown as R2Bucket;
const query = { parts: ['大', '学'], book: null, hands: null, form: null, source: false, offset: 0, limit: 2 };

test('the Python pack serves exact IDs, variant forms and prefix counts by range', async () => {
  const pack = await RunPack.open(media, shadow);
  expect(await pack.occurrences({ ...query, form: [...'大學'] })).toEqual([[17, ...ids.slice(0, 2)]]);
  expect(calls).toHaveLength(2);
  expect(await pack.occurrences({ ...query, form: [...'大学'] })).toEqual([]);
  expect(await pack.occurrences({ ...query, book: 18 })).toEqual([]);
  expect(await pack.occurrences({ ...query, hands: [2] })).toEqual([]);
  expect(await pack.occurrences({ ...query, offset: 1 })).toEqual([]);
  expect(await pack.occurrences({ ...query, parts: [...'大学衍義甲乙丙丁'] })).toEqual([[17, ...ids.slice(0, 8)]]);
  expect(await pack.counts('大', 2)).toEqual([{ text: '大学', n: 1, vertical: 1 }]);
  expect(await pack.counts('大学', 3)).toEqual([{ text: '大学衍', n: 1, vertical: 1 }]);
  expect(await pack.hits(['庚', '辛'])).toEqual([]);
  expect(Math.max(...calls)).toBeLessThan(file.length);
});

test('line context crosses storage boundaries and includes unlabelled neighbours', async () => {
  const pack = await RunPack.open(media, shadow);
  for (const i of [0, 5, 11]) {
    expect(await pack.line(ids[i], 11)).toEqual(ids.map((id, j) => ({ id, d: j - i })));
  }
  expect(await pack.line(18, 7)).toEqual([{ id: 18, d: 0 }]);
});

test('disabled or missing shadow data cannot fail the D1 response', async () => {
  const waits: Promise<unknown>[] = [];
  const ctx = { waitUntil(p: Promise<unknown>) { waits.push(p); } } as ExecutionContext;
  const env = { MEDIA: { get: async () => null } } as unknown as Env;
  shadowRuns(env, ctx, 'disabled', async () => true);
  expect(waits.length).toBe(0);
  shadowRuns({ ...env, RUN_PACK_SHADOW: shadow }, ctx, 'missing', async () => true);
  await Promise.all(waits);
  expect(waits.length).toBe(1);
});

test('outbox is opt-in, sparse and rolls back with review and claim mutations', () => {
  const db = new Database(':memory:');
  db.exec(`CREATE TABLE site(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE reviews(crop INTEGER PRIMARY KEY, char,base_char,x);
    CREATE TABLE crops(id INTEGER PRIMARY KEY, char, bumps);
    CREATE TABLE events(id INTEGER PRIMARY KEY, crop, kind, reverses);
    CREATE TABLE graphemes(id INTEGER PRIMARY KEY, head);
    CREATE TABLE current_claims(crop,predicate,object,status,cut,scope,slot);`);
  db.exec(readFileSync(new URL('../migrations-atlas/0065_run_review_outbox.sql', import.meta.url), 'utf8'));
  db.exec(`INSERT INTO reviews VALUES(1,2,1,NULL);
    INSERT INTO site VALUES('run_pack_outbox','1');
    INSERT INTO reviews VALUES(2,2,2,NULL);
    UPDATE reviews SET char=char;
    BEGIN; UPDATE reviews SET char=3; ROLLBACK;
    UPDATE reviews SET char=3 WHERE crop=1;
    INSERT INTO current_claims VALUES(4,'other',NULL,NULL,NULL,'','');
    INSERT INTO current_claims VALUES(5,'has_grapheme',NULL,NULL,NULL,'','');
    DELETE FROM current_claims;`);
  expect(db.query('SELECT crop FROM run_review_outbox ORDER BY seq').values()).toEqual([[1], [5], [5]]);
  db.exec('DELETE FROM run_review_outbox WHERE seq<=2');
  expect(db.query('SELECT seq FROM run_review_outbox').values()).toEqual([[3]]);
  db.exec(`INSERT INTO crops VALUES(7,2,0);
    UPDATE crops SET char=3,bumps=bumps+1;
    INSERT INTO graphemes VALUES(11,12);
    UPDATE graphemes SET head=13;
    INSERT INTO events VALUES(42,7,10,NULL),(43,7,5,42);`);
  expect(db.query('SELECT crop,grapheme FROM run_review_outbox WHERE seq>3 ORDER BY seq').values())
    .toEqual([[7, null], [null, 11], [7, null], [7, null]]);
  db.close();
});
