import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { d1 } from '../forms.test';
import { bundleKey, cropId, publicId } from '../atlas3';
import { nextPrefix, unencodedCountsQuery, unencodedForms, unencodedGraphemesQuery } from './unencoded';

const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function mediaBucket(bundles: Map<string, unknown>) {
  return {
    async get(key: string) {
      const value = bundles.get(key);
      if (!value) return null;
      const body = gzipSync(Buffer.from(JSON.stringify(value)));
      return { body };
    },
  };
}

function setup() {
  const db = new Database(':memory:');
  databases.push(db);
  const migrations = new URL('../../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  db.exec(`
    INSERT INTO books(id, key) VALUES (1, 'hk:book1'), (2, 'hk:book2');
    INSERT INTO pages(id, key, book, rev) VALUES (1, 'hk:book1:p1', 1, 1), (2, 'hk:book2:p1', 2, 1);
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
  // ⿰月兊 (id 2, head 脫): 2 checked + 1 pending + 1 withheld + 1 candidate => total=3, checked=2
  insertCrop.run(cropId(1, 0), 0, 1, 2, 0, 1); // pending (lowest id)
  insertCrop.run(cropId(1, 1), 0, 1, 2, 1, 1); // checked (preferred sample)
  insertCrop.run(cropId(1, 2), 1, 2, 2, 1, 1); // checked corpus
  insertCrop.run(cropId(1, 3), 0, 1, 2, 1, 0); // withheld (quiz=0)
  insertCrop.run(cropId(1, 4), 2, 1, 2, 1, 1); // candidate (kind=2)
  // ⿰木火 (id 4): 1 unchecked singleton => total=1, checked=0
  insertCrop.run(cropId(1, 5), 0, 1, 4, 0, 1);
  // ⿰水金 (id 6): 1 checked singleton => total=1, checked=1
  insertCrop.run(cropId(2, 0), 0, 2, 6, 1, 1);
  // ⿱艹𠂉 (id 3): 2 unchecked sightings => total=2, checked=0
  insertCrop.run(cropId(2, 1), 0, 2, 3, 0, 1);
  insertCrop.run(cropId(2, 2), 0, 2, 3, 0, 1);
  // ⿰ (id 5): malformed IDS — must be skipped
  insertCrop.run(cropId(2, 3), 0, 2, 5, 1, 1);
  // 脫 (id 1): encoded char — must never appear
  insertCrop.run(cropId(2, 4), 0, 2, 1, 1, 1);

  const bundles = new Map<string, unknown>([
    [bundleKey(1, 1), {
      key: 'hk:book1:p1', book: 1, rev: 1, page: null,
      crops: [
        { slot: 0, id: 'hk:book1:p1:0', image: '/atlas/media/c0.webp', book_title: 'Book One', line_id: 'L1' },
        { slot: 1, id: 'hk:book1:p1:1', image: '/atlas/media/c1.webp', book_title: 'Book One', line_id: 'L2' },
        { slot: 5, id: 'hk:book1:p1:5', image: '/atlas/media/c5.webp', book_title: 'Book One', line_id: 'L6' },
      ],
    }],
    [bundleKey(2, 1), {
      key: 'hk:book2:p1', book: 2, rev: 1, page: null,
      crops: [
        { slot: 0, id: 'hk:book2:p1:0', image: '/atlas/media/b2c0.webp', book_title: 'Book Two', line_id: 'L1' },
        { slot: 1, id: 'hk:book2:p1:1', image: '/atlas/media/b2c1.webp', book_title: 'Book Two', line_id: 'L2' },
      ],
    }],
  ]);

  const env = { ATLAS: d1(db), MEDIA: mediaBucket(bundles) } as unknown as Env;
  return { db, env };
}

describe('/api/unencoded', () => {
  it('lists all valid unencoded IDS forms with counts and prefers reviewed sample crops', async () => {
    const { env } = setup();
    const res = await unencodedForms(env, new URLSearchParams());
    expect(res.sightings).toBe('all');
    expect(res.reviewed).toBe('all');
    expect(res.next).toBeNull();
    expect(res.items.map(i => ({ ids: i.ids, total: i.total_count, checked: i.checked_count, grapheme: i.grapheme }))).toEqual([
      { ids: '⿰月兊', total: 3, checked: 2, grapheme: '脫' },
      { ids: '⿰木火', total: 1, checked: 0, grapheme: null },
      { ids: '⿰水金', total: 1, checked: 1, grapheme: null },
      { ids: '⿱艹𠂉', total: 2, checked: 0, grapheme: null },
    ]);
    // ⿰月兊 prefers checked crop slot 1 over pending slot 0
    expect(res.items[0].sample).toMatchObject({
      id: publicId(cropId(1, 1)),
      image: '/atlas/media/c1.webp',
      document: 'hk:book1',
      title: 'Book One',
      page_id: 'hk:book1:p1',
      line_id: 'L2',
    });
  });

  it('filters by sightings=1 vs 2plus, reviewed=checked vs unchecked, and IDS prefix', async () => {
    const { env } = setup();
    const singletons = await unencodedForms(env, new URLSearchParams({ sightings: '1' }));
    expect(singletons.items.map(i => i.ids)).toEqual(['⿰木火', '⿰水金']);

    const multi = await unencodedForms(env, new URLSearchParams({ sightings: '2plus' }));
    expect(multi.items.map(i => i.ids)).toEqual(['⿰月兊', '⿱艹𠂉']);

    const uncheckedSingle = await unencodedForms(env, new URLSearchParams({ sightings: '1', reviewed: 'unchecked' }));
    expect(uncheckedSingle.items.map(i => i.ids)).toEqual(['⿰木火']);

    const checkedOnly = await unencodedForms(env, new URLSearchParams({ reviewed: 'checked' }));
    expect(checkedOnly.items.map(i => i.ids)).toEqual(['⿰月兊', '⿰水金']);

    const topBottom = await unencodedForms(env, new URLSearchParams({ prefix: '⿱' }));
    expect(topBottom.items.map(i => i.ids)).toEqual(['⿱艹𠂉']);
  });

  it('supports keyset pagination via limit and after', async () => {
    const { env } = setup();
    const seen: string[] = [];
    let after: string | null = null;
    for (let i = 0; i < 10; i++) {
      const q = new URLSearchParams({ limit: '2' });
      if (after) q.set('after', after);
      const page = await unencodedForms(env, q);
      seen.push(...page.items.map(item => item.ids));
      after = page.next;
      if (!after) break;
    }
    expect(seen).toEqual(['⿰月兊', '⿰木火', '⿰水金', '⿱艹𠂉']);
  });

  it('rejects invalid parameters with 422', async () => {
    const { env } = setup();
    await expect(unencodedForms(env, new URLSearchParams({ sightings: '3' }))).rejects.toMatchObject({ status: 422 });
    await expect(unencodedForms(env, new URLSearchParams({ reviewed: 'maybe' }))).rejects.toMatchObject({ status: 422 });
    await expect(unencodedForms(env, new URLSearchParams({ limit: '99' }))).rejects.toMatchObject({ status: 422 });
    await expect(unencodedForms(env, new URLSearchParams({ prefix: '脫' }))).rejects.toMatchObject({ status: 422 });
    await expect(unencodedForms(env, new URLSearchParams({ after: '脫' }))).rejects.toMatchObject({ status: 422 });
    expect(nextPrefix('⿰')).toBe('⿱');
    expect(nextPrefix('⿿')).toBe('\u3000');
    expect(nextPrefix('㇯')).toBe('\u31F0');
  });

  it('includes U+31EF (㇯) subtraction IDS forms and accepts long IDS cursors (>128 UTF-16 units)', async () => {
    const { db, env } = setup();
    const longIds = '⿰'.repeat(15) + '&X-00087;'.repeat(16);
    db.prepare('INSERT INTO graphemes(id, text, head) VALUES (7, ?, NULL), (8, ?, NULL)').run(longIds, '㇯木一');
    db.prepare('INSERT INTO crops(id, kind, book, char, style, state, quiz, year, shuffle) VALUES (?, 0, 1, ?, 0, 1, 1, 1800, 1)')
      .run(cropId(1, 6), 7);
    db.prepare('INSERT INTO crops(id, kind, book, char, style, state, quiz, year, shuffle) VALUES (?, 0, 1, ?, 0, 1, 1, 1800, 1)')
      .run(cropId(1, 7), 8);

    const subtractOnly = await unencodedForms(env, new URLSearchParams({ prefix: '㇯' }));
    expect(subtractOnly.items.map(i => i.ids)).toEqual(['㇯木一']);

    const seen: string[] = [];
    let after: string | null = null;
    for (let i = 0; i < 15; i++) {
      const q = new URLSearchParams({ limit: '1' });
      if (after) q.set('after', after);
      const page = await unencodedForms(env, q);
      seen.push(...page.items.map(item => item.ids));
      after = page.next;
      if (!after) break;
    }
    expect(seen).toContain(longIds);
    expect(seen).toContain('㇯木一');
  });

  it('uses index range scans on graphemes(text) and covering index crop_char with zero TEMP B-TREE or table scans', () => {
    const { db } = setup();
    const graphemePlan = db.query(`EXPLAIN QUERY PLAN ${unencodedGraphemesQuery(false)}`)
      .all('\u2FF0', '\u3000', 200)
      .map((row: any) => String(row.detail))
      .join('\n');
    expect(graphemePlan).toContain('SEARCH g USING INDEX sqlite_autoindex_graphemes_1');
    expect(graphemePlan).not.toContain('SCAN g');
    expect(graphemePlan).not.toContain('TEMP B-TREE');

    const countPlan = db.query(`EXPLAIN QUERY PLAN ${unencodedCountsQuery()}`)
      .all(JSON.stringify([2, 3, 4, 6]))
      .map((row: any) => String(row.detail))
      .join('\n');
    expect(countPlan).toContain('COVERING INDEX crop_char');
    expect(countPlan).not.toContain('SCAN crops');
    expect(countPlan).not.toContain('TEMP B-TREE');

    // Proof that this cost test catches index loss: dropping crop_char degrades the plan.
    const { db: db2 } = setup();
    db2.exec('DROP INDEX crop_char');
    const degradedPlan = db2.query(`EXPLAIN QUERY PLAN ${unencodedCountsQuery()}`)
      .all(JSON.stringify([2, 3, 4, 6]))
      .map((row: any) => String(row.detail))
      .join('\n');
    expect(degradedPlan).not.toContain('COVERING INDEX crop_char');
  });
});
