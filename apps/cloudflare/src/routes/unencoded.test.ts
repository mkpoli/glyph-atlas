import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { d1 } from '../forms.test';
import { bundleKey, cropId, publicId } from '../atlas3';
import { candidateIndex, parseWorkingSet } from '../irgWorkingSet';
import {
  encodedUnicodeOf,
  nextPrefix,
  normalizeIdsRadicals,
  evidenceOf,
  unencodedBooksQuery,
  unencodedCountsQuery,
  unencodedForms,
  unencodedGraphemesQuery,
} from './unencoded';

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
      (2, '⿰⺘⿱翟又', 1),
      (3, '⿱艹𠂉', NULL),
      (4, '⿰⺩叻', NULL),
      (5, '⿰', NULL),
      (6, '⿰⺅胃', NULL),
      (7, '⿰⺖為', NULL),
      (8, '⿰⺖若', NULL),
      (9, '⿰⺼乚', NULL);
  `);
  const insertCrop = db.prepare(
    'INSERT INTO crops(id, kind, book, char, style, state, quiz, year, shuffle) VALUES (?, ?, ?, ?, 0, ?, ?, 1800, 1)',
  );
  // ⿰⺘⿱翟又 (id 2, head 脫): 2 checked + 1 pending + 1 withheld + 1 candidate => total=3, checked=2
  insertCrop.run(cropId(1, 0), 0, 1, 2, 0, 1); // pending (lowest id)
  insertCrop.run(cropId(1, 1), 0, 1, 2, 1, 1); // checked (preferred sample)
  insertCrop.run(cropId(1, 2), 1, 2, 2, 1, 1); // checked corpus
  insertCrop.run(cropId(1, 3), 0, 1, 2, 1, 0); // withheld (quiz=0)
  insertCrop.run(cropId(1, 4), 2, 1, 2, 1, 1); // candidate (kind=2)
  // ⿰⺩叻 (id 4): 1 unchecked singleton => total=1, checked=0
  insertCrop.run(cropId(1, 5), 0, 1, 4, 0, 1);
  // ⿰⺅胃 (id 6): already encoded as 𲐸 (U+32438) — MUST be filtered out!
  insertCrop.run(cropId(2, 0), 0, 2, 6, 1, 1);
  // ⿰⺖為 (id 7): already encoded as 𢠿 (U+2283F) — MUST be filtered out!
  insertCrop.run(cropId(2, 1), 0, 2, 7, 1, 1);
  // ⿰⺖若 (id 8): already encoded as 𢜪 (U+2272A) — MUST be filtered out!
  insertCrop.run(cropId(2, 2), 0, 2, 8, 1, 1);
  // ⿰⺼乚 (id 9): already encoded as 𰭾 (U+30B7E) — MUST be filtered out!
  insertCrop.run(cropId(2, 3), 0, 2, 9, 1, 1);
  // ⿱艹𠂉 (id 3): 2 unchecked sightings => total=2, checked=0 (check if genuinely unencoded)
  insertCrop.run(cropId(2, 4), 0, 2, 3, 0, 1);
  insertCrop.run(cropId(2, 5), 0, 2, 3, 0, 1);
  // ⿰ (id 5): malformed IDS — must be skipped
  insertCrop.run(cropId(2, 6), 0, 2, 5, 1, 1);
  // 脫 (id 1): encoded char — must never appear
  insertCrop.run(cropId(2, 7), 0, 2, 1, 1, 1);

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
        { slot: 4, id: 'hk:book2:p1:4', image: '/atlas/media/b2c4.webp', book_title: 'Book Two', line_id: 'L2' },
      ],
    }],
  ]);

  const wsIndex = candidateIndex(parseWorkingSet(
    '01234\t⿰扌⿱翟又\t64\t16\tGZ-3932501 SAT-12345\tactive\t\n',
  ));

  const env = { ATLAS: d1(db), MEDIA: mediaBucket(bundles) } as unknown as Env;
  return { db, env, wsIndex };
}

describe('/api/unencoded', () => {
  it('filters out already-encoded Unicode IDS forms (including CJK Radicals Supplement) and attaches IRG WS2024 refs', async () => {
    const { env, wsIndex } = setup();
    expect(normalizeIdsRadicals('⿰⺅胃')).toBe('⿰亻胃');
    expect(await encodedUnicodeOf('⿰⺅胃')).toBe('𲐸');
    expect(await encodedUnicodeOf('⿰⺖為')).toBe('𢠿');
    expect(await encodedUnicodeOf('⿰⺖若')).toBe('𢜪');
    expect(await encodedUnicodeOf('⿰⺼乚')).toBe('𰭾');
    expect(await encodedUnicodeOf('⿱⺌大')).toBe('尖');
    expect(await encodedUnicodeOf('⿰⻫刂')).toBe('剤');
    expect(await encodedUnicodeOf('⿰⿱一厼邑')).toBeNull();
    expect(await encodedUnicodeOf('⿰⺘⿱翟又')).toBeNull();

    const res = await unencodedForms(env, new URLSearchParams(), undefined, { wsIndex });
    expect(res.next).toBeNull();
    expect(res.items.map(i => ({ ids: i.ids, norm: i.normalized_ids, total: i.total_count, checked: i.checked_count, grapheme: i.grapheme }))).toEqual([
      { ids: '⿰⺘⿱翟又', norm: '⿰扌⿱翟又', total: 3, checked: 2, grapheme: '脫' },
      { ids: '⿰⺩叻', norm: '⿰王叻', total: 1, checked: 0, grapheme: null },
      { ids: '⿱艹𠂉', norm: '⿱艹𠂉', total: 2, checked: 0, grapheme: null },
    ]);
    // IRG WS2024 match resolved via radical-normalized IDS
    expect(res.items[0].irg).toEqual([
      {
        code: 'WS2024-01234',
        url: 'https://hc.jsecs.org/irg/ws2024/app/index.php?id=01234',
        sources: ['GZ-3932501', 'SAT-12345'],
        status: 'active',
      },
    ]);
    // Prefers checked sample crop slot 1 over pending slot 0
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
    const { env, wsIndex } = setup();
    const singletons = await unencodedForms(env, new URLSearchParams({ sightings: '1' }), undefined, { wsIndex });
    expect(singletons.items.map(i => i.ids)).toEqual(['⿰⺩叻']);

    const multi = await unencodedForms(env, new URLSearchParams({ sightings: '2plus' }), undefined, { wsIndex });
    expect(multi.items.map(i => i.ids)).toEqual(['⿰⺘⿱翟又', '⿱艹𠂉']);

    const checkedOnly = await unencodedForms(env, new URLSearchParams({ reviewed: 'checked' }), undefined, { wsIndex });
    expect(checkedOnly.items.map(i => i.ids)).toEqual(['⿰⺘⿱翟又']);

    const topBottom = await unencodedForms(env, new URLSearchParams({ prefix: '⿱' }), undefined, { wsIndex });
    expect(topBottom.items.map(i => i.ids)).toEqual(['⿱艹𠂉']);
  });

  it('filters by kind of evidence and shows a crop of that kind', async () => {
    const { db, env, wsIndex } = setup();
    expect(['irg-ws2024:evidence', 'irg-ws-archive', 'rare-compendium:sightings', 'hdic-krm:1'].map(evidenceOf)).toEqual(['proposal', 'proposal', 'rare', 'book']);
    db.exec("INSERT INTO books(id, key) VALUES (3, 'irg-ws2024:evidence'), (4, 'rare-compendium:sightings')");
    const insert = db.prepare('INSERT INTO crops(id, kind, book, char, style, state, quiz, year, shuffle) VALUES (?, 0, ?, ?, 0, 0, 1, NULL, 1)');
    insert.run(cropId(3, 0), 3, 2);
    insert.run(cropId(4, 0), 4, 4);
    const of = async (evidence: string) => (await unencodedForms(env, new URLSearchParams({ evidence }), undefined, { wsIndex })).items;
    expect((await of('proposal')).map(i => [i.ids, i.total_count, i.sample?.id])).toEqual([['⿰⺘⿱翟又', 4, publicId(cropId(3, 0))]]);
    expect((await of('rare')).map(i => i.ids)).toEqual(['⿰⺩叻']);
    expect((await of('book')).map(i => i.ids)).toEqual(['⿰⺘⿱翟又', '⿰⺩叻', '⿱艹𠂉']);
    await expect(of('web')).rejects.toMatchObject({ status: 422 });
    const plan = db.query('EXPLAIN QUERY PLAN ' + unencodedBooksQuery()).all('[2]') as { detail: string }[];
    expect(plan.some(step => step.detail.includes('COVERING INDEX crop_char_book'))).toBe(true);
  });

  it('supports keyset pagination, U+31EF (㇯) forms, and long IDS cursors (>128 UTF-16 units)', async () => {
    const { db, env, wsIndex } = setup();
    const longIds = '⿰'.repeat(15) + '&X-00087;'.repeat(16);
    db.prepare('INSERT INTO graphemes(id, text, head) VALUES (10, ?, NULL), (11, ?, NULL)').run(longIds, '㇯木一');
    db.prepare('INSERT INTO crops(id, kind, book, char, style, state, quiz, year, shuffle) VALUES (?, 0, 1, ?, 0, 1, 1, 1800, 1)')
      .run(cropId(1, 6), 10);
    db.prepare('INSERT INTO crops(id, kind, book, char, style, state, quiz, year, shuffle) VALUES (?, 0, 1, ?, 0, 1, 1, 1800, 1)')
      .run(cropId(1, 7), 11);

    const seen: string[] = [];
    let after: string | null = null;
    for (let i = 0; i < 15; i++) {
      const q = new URLSearchParams({ limit: '1' });
      if (after) q.set('after', after);
      const page = await unencodedForms(env, q, undefined, { wsIndex });
      seen.push(...page.items.map(item => item.ids));
      after = page.next;
      if (!after) break;
    }
    expect(seen).toContain(longIds);
    expect(seen).toContain('㇯木一');
    expect(seen).not.toContain('⿰⺅胃');
  });

  it('rejects invalid parameters with 422', async () => {
    const { env, wsIndex } = setup();
    await expect(unencodedForms(env, new URLSearchParams({ sightings: '3' }), undefined, { wsIndex })).rejects.toMatchObject({ status: 422 });
    await expect(unencodedForms(env, new URLSearchParams({ reviewed: 'maybe' }), undefined, { wsIndex })).rejects.toMatchObject({ status: 422 });
    await expect(unencodedForms(env, new URLSearchParams({ limit: '99' }), undefined, { wsIndex })).rejects.toMatchObject({ status: 422 });
    await expect(unencodedForms(env, new URLSearchParams({ prefix: '脫' }), undefined, { wsIndex })).rejects.toMatchObject({ status: 422 });
    await expect(unencodedForms(env, new URLSearchParams({ after: '脫' }), undefined, { wsIndex })).rejects.toMatchObject({ status: 422 });
    expect(nextPrefix('⿰')).toBe('⿱');
    expect(nextPrefix('⿿')).toBe('\u3000');
    expect(nextPrefix('㇯')).toBe('\u31F0');
  });

  it('uses index range scans on graphemes(text) and covering index crop_char with zero TEMP B-TREE or table scans', () => {
    const { db } = setup();
    const graphemePlan = db.query(`EXPLAIN QUERY PLAN ${unencodedGraphemesQuery(false)}`)
      .all('\u2FF0', '\u3000', 64)
      .map((row: any) => String(row.detail))
      .join('\n');
    expect(graphemePlan).toContain('SEARCH g USING INDEX sqlite_autoindex_graphemes_1');
    expect(graphemePlan).not.toContain('SCAN g');
    expect(graphemePlan).not.toContain('TEMP B-TREE');

    const countPlan = db.query(`EXPLAIN QUERY PLAN ${unencodedCountsQuery()}`)
      .all(JSON.stringify([2, 3, 4]))
      .map((row: any) => String(row.detail))
      .join('\n');
    expect(countPlan).toContain('COVERING INDEX crop_char');
    expect(countPlan).not.toContain('SCAN crops');
    expect(countPlan).not.toContain('TEMP B-TREE');

    const { db: db2 } = setup();
    db2.exec('DROP INDEX crop_char');
    const degradedPlan = db2.query(`EXPLAIN QUERY PLAN ${unencodedCountsQuery()}`)
      .all(JSON.stringify([2, 3, 4]))
      .map((row: any) => String(row.detail))
      .join('\n');
    expect(degradedPlan).not.toMatch(/COVERING INDEX crop_char\b/);
  });
});
