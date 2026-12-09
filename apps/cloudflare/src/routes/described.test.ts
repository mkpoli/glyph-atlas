import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from '../forms.test';
import { cropId } from '../atlas3';
import { describedCheckedCountsQuery, describedGraphemesQuery, describedIds } from './character';

const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function setup() {
  const db = new Database(':memory:');
  databases.push(db);
  const migrations = new URL('../../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  db.exec(`
    INSERT INTO books(id, key) VALUES (1, 'hk:book1'), (2, 'hk:book2');
    INSERT INTO graphemes(id, text, head) VALUES
      (1, '脫', NULL),
      (2, '⿰月兊', 1),
      (3, '⿱艹𠂉', NULL),
      (4, '⿰木火', NULL),
      (5, '⿰', NULL),
      (6, '⿰水金', NULL);
  `);
  const insertCrop = db.prepare(
    'INSERT INTO crops(id, kind, book, char, style, state, quiz, year, shuffle) VALUES (?, ?, ?, ?, 0, ?, ?, 1800, 1)',
  );
  // ⿰月兊 (id 2, head 脫): 3 checked non-withheld (2 local in book 1, 1 corpus in book 2) + 1 pending + 1 withheld + 1 candidate (kind 2)
  insertCrop.run(cropId(1, 0), 0, 1, 2, 1, 1);
  insertCrop.run(cropId(1, 1), 0, 1, 2, 1, 1);
  insertCrop.run(cropId(1, 2), 1, 2, 2, 1, 1);
  insertCrop.run(cropId(1, 3), 0, 1, 2, 0, 1); // pending
  insertCrop.run(cropId(1, 4), 0, 1, 2, 1, 0); // withheld
  insertCrop.run(cropId(1, 5), 2, 1, 2, 1, 1); // candidate (kind 2)
  // ⿱艹𠂉 (id 3, standalone): 2 checked non-withheld in the same book
  insertCrop.run(cropId(2, 0), 0, 1, 3, 1, 1);
  insertCrop.run(cropId(2, 1), 0, 1, 3, 1, 1);
  // ⿰木火 (id 4): only 1 checked non-withheld (below default min_checked=2)
  insertCrop.run(cropId(3, 0), 0, 1, 4, 1, 1);
  // ⿰ (id 5): malformed IDS with 2 crops — must be skipped by idsCharacter()
  insertCrop.run(cropId(4, 0), 0, 1, 5, 1, 1);
  insertCrop.run(cropId(4, 1), 0, 1, 5, 1, 1);
  // ⿰水金 (id 6): 2 checked non-withheld
  insertCrop.run(cropId(5, 0), 0, 1, 6, 1, 1);
  insertCrop.run(cropId(5, 1), 0, 2, 6, 1, 1);
  // Encoded character 脫 (id 1): 3 checked — must never appear in /layers/described
  insertCrop.run(cropId(6, 0), 0, 1, 1, 1, 1);
  insertCrop.run(cropId(6, 1), 0, 1, 1, 1, 1);
  insertCrop.run(cropId(6, 2), 0, 1, 1, 1, 1);

  const env = { ATLAS: d1(db) } as unknown as Env;
  return { db, env };
}

describe('/layers/described', () => {
  it('lists valid IDS descriptions with at least min_checked reviewed non-withheld crops', async () => {
    const { env } = setup();
    const res = await describedIds(env, new URLSearchParams());
    expect(res.min_checked).toBe(2);
    expect(res.next).toBeNull();
    expect(res.items).toEqual([
      { ids: '⿰月兊', code_point: 'U+2FF0 U+6708 U+514A', checked_count: 3, grapheme: '脫' },
      { ids: '⿰水金', code_point: 'U+2FF0 U+6C34 U+91D1', checked_count: 2, grapheme: null },
      { ids: '⿱艹𠂉', code_point: 'U+2FF1 U+8279 U+20089', checked_count: 2, grapheme: null },
    ]);
  });

  it('respects min_checked=1 and keyset pagination via limit and after', async () => {
    const { env } = setup();
    const collected: string[] = [];
    let after: string | null = null;
    for (let i = 0; i < 10; i++) {
      const q = new URLSearchParams({ min_checked: '1', limit: '2' });
      if (after) q.set('after', after);
      const page = await describedIds(env, q);
      collected.push(...page.items.map(item => item.ids));
      after = page.next;
      if (!after) break;
    }
    expect(collected).toEqual(['⿰月兊', '⿰木火', '⿰水金', '⿱艹𠂉']);
  });

  it('rejects invalid min_checked, limit, and after parameters', async () => {
    const { env } = setup();
    await expect(describedIds(env, new URLSearchParams({ min_checked: '0' }))).rejects.toMatchObject({ status: 422 });
    await expect(describedIds(env, new URLSearchParams({ limit: '0' }))).rejects.toMatchObject({ status: 422 });
    await expect(describedIds(env, new URLSearchParams({ after: '脫' }))).rejects.toMatchObject({ status: 422 });
  });

  it('uses index range scans on graphemes(text) and covering index crop_char with no full table scans', () => {
    const { db } = setup();
    const graphemePlan = db.query(`EXPLAIN QUERY PLAN ${describedGraphemesQuery(false)}`)
      .all('\u2FF0', '\u3000', 200)
      .map((row: any) => String(row.detail))
      .join('\n');
    expect(graphemePlan).toContain('SEARCH g USING INDEX sqlite_autoindex_graphemes_1');
    expect(graphemePlan).not.toContain('SCAN g');

    const countPlan = db.query(`EXPLAIN QUERY PLAN ${describedCheckedCountsQuery()}`)
      .all(JSON.stringify([2, 3]))
      .map((row: any) => String(row.detail))
      .join('\n');
    expect(countPlan).toContain('COVERING INDEX crop_char');
    expect(countPlan).not.toContain('SCAN crops');
  });
});
