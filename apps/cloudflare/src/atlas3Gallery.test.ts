import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { d1 } from './forms.test';
import { bundleKey, cropId, publicId } from './atlas3';
import { currentPointer } from './atlas3Answers';
import { FILED_PAGE, SHARDS, characterClaims, characterClaimsQuery, characterCounts, claimsVersion, cursorOf, familyClaims, filedCell, filedClaimsKept, filedClaimsQuery, filedCounts, galleryPage, rangeQuery, readAsQuery, stylesQuery, tallyQuery,
  type GalleryQuery } from './atlas3Gallery';

const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function bucket(objects: Map<string, Uint8Array>) {
  return { get: async (key: string) => objects.has(key) ? { body: new Response(objects.get(key)).body! } : null };
}

let pages = 5000;
// Ten crops of 所 on one page: styles 0 and 2, every third one withheld, the last two without a year.
function setup() {
  const db = new Database(':memory:'); databases.push(db);
  const migrations = new URL('../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  const page = ++pages, ids = Array.from({ length: 10 }, (_, slot) => cropId(page, slot));
  db.exec(`INSERT INTO books(id,key) VALUES(1,'hk:book'); INSERT INTO graphemes(id,text) VALUES(7,'所');
    INSERT INTO codes VALUES('state',0,'pending'),('state',1,'checked'),('style',0,'cursive'),('style',2,'unassessed');
    INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${page},'hk:book:1',1,1,10);`);
  ids.forEach((id, i) => db.query(`INSERT INTO crops(id,kind,book,char,style,state,quiz,year,shuffle) VALUES(?,0,1,7,?,?,?,?,?)`)
    .run(id, i < 5 ? 0 : 2, i % 2, i % 3 === 0 ? 0 : 1, i < 8 ? 1700 + i * 10 : null, 1000 - i * 7));
  const answers = { pub: 'P1', cell: ['kind', 'style', 'state', 'quiz', 'decade', 'visual_group', 'n'],
    chars: { 7: [[0, 0, 0, 1, 1700, null, 3], [0, 2, 1, 1, 1750, 4, 2]] } };
  const objects = new Map<string, Uint8Array>([
    ['v3/pointer.json', gzipSync(JSON.stringify({ pub: 'P1', through_gen: 3 }))],
    [`v3/pub/P1/counts/${7 % SHARDS}.json.gz`, gzipSync(JSON.stringify(answers))],
    [`v3/pub/P1/counts/${9 % SHARDS}.json.gz`, gzipSync(JSON.stringify({ ...answers, chars: {} }))],
    [bundleKey(page, 1), gzipSync(JSON.stringify({ key: 'hk:book:1', book: 1, rev: 1, page: null,
      crops: ids.map((_, slot) => ({ slot, id: `hk:${slot}`, label: '所', image: `/atlas/media/${slot}.webp` })) }))]]);
  const env = { ATLAS: d1(db), MEDIA: bucket(objects) } as unknown as Env;
  return { db, env, ids, objects };
}

describe('new-layout character galleries', () => {
  const page = (env: Env, q: Partial<GalleryQuery>) => galleryPage(env, { kind: 0, segments: [[{ by: 'char', key: 7 }]], limit: 20, ...q });
  const slots = (found: { ids: number[] }) => found.ids.map(id => id % 2 ** 24);
  it('page through one index range by style, shuffle and id, leaving withheld crops out', async () => {
    const { env, ids } = setup();
    const seen: number[] = [];
    let after: string | null = null;
    do {
      const found = await page(env, { limit: 3, after });
      seen.push(...slots(found));
      after = found.next;
    } while (after);
    // Shown: slots 1, 2, 4 (cursive) then 5, 7, 8 (unassessed), each style by shuffle, which falls with the slot.
    expect(seen).toEqual([4, 2, 1, 8, 7, 5]);
    expect((await page(env, { withheld: true })).ids).toHaveLength(ids.length);
  });

  it('filter by style group and state, and order by witness year with the undated last', async () => {
    const { env } = setup();
    expect(slots(await page(env, { group: 'unassessed', state: 1 }))).toEqual([7, 5]);
    expect((await page(env, { group: 'formal' })).ids).toEqual([]);
    expect(slots(await page(env, { order: 'year' }))).toEqual([1, 2, 4, 5, 7, 8]);
    expect(slots(await page(env, { order: 'year', years: { from: 1720, to: 1750 } }))).toEqual([2, 4, 5]);
    // A year range in style order is sorted from the range of `crop_year`.
    expect(slots(await page(env, { years: { from: 1720, to: 1750 } }))).toEqual([4, 2, 5]);
    expect(slots(await page(env, { years: 'undated', withheld: true }))).toEqual([9, 8]);
    // Page by page across the dated and undated ranges.
    const seen: number[] = [];
    let after: string | null = null;
    do {
      const found = await page(env, { limit: 2, order: 'year', withheld: true, after });
      seen.push(...slots(found));
      after = found.next;
    } while (after);
    expect(seen).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 9, 8]);
  });

  it('merge the ranges of several sources, and list segments one after another', async () => {
    const { env } = setup();
    // Two segments of the same character list it twice, each in full before the next.
    const twice = await page(env, { segments: [[{ by: 'char', key: 7 }], [{ by: 'char', key: 7 }]], limit: 4 });
    expect(slots(twice)).toEqual([4, 2, 1, 8]);
    expect(slots(await page(env, { segments: [[{ by: 'char', key: 7 }], [{ by: 'char', key: 7 }]], limit: 4, after: twice.next }))).toEqual([7, 5, 4, 2]);
    expect(await page(env, { segments: [] })).toEqual({ ids: [], next: null });
  });

  it('refuse a cursor it did not write', async () => {
    const { env, ids } = setup();
    expect(() => cursorOf('x')).toThrow('Invalid cursor.');
    expect(() => cursorOf(`0Snull.98.${publicId(ids[1])}`)).toThrow('Invalid cursor.');
    expect(() => rangeQuery({ kind: 0, segments: [], limit: 1 }, 'S', { by: 'char', key: 7 }, null, 0)).toThrow('Invalid limit.');
    await expect(page(env, { after: `3S0.993.${publicId(ids[1])}` })).rejects.toThrow('Invalid cursor.');
    expect(slots(await page(env, { limit: 3, after: `0S0.993.${publicId(ids[1])}` }))).toEqual([8, 7, 5]);
  });

  it('shuffle each style from the seed\'s point round, over every page size, each crop once', async () => {
    const { db, env } = setup();
    const at = new Map((db.query('SELECT id,style,shuffle FROM crops').all() as { id: number; style: number; shuffle: number }[]).map(r => [r.id, r]));
    const plain = (await page(env, {})).ids;
    const orders = new Set<string>();
    for (const seed of [...at.values()].flatMap(r => [r.shuffle, r.shuffle + 1]).filter(Boolean)) {
      const side = (id: number) => at.get(id)!.shuffle >= seed ? 0 : 1;
      const wanted = [...plain].sort((a, b) => at.get(a)!.style - at.get(b)!.style || side(a) - side(b) || at.get(a)!.shuffle - at.get(b)!.shuffle || a - b);
      orders.add(wanted.join());
      for (const limit of [1, 2, 3, 20]) {
        const seen: number[] = [];
        let after: string | null = null;
        // Only the first page is asked with the seed.
        do {
          const found: { ids: number[]; next: string | null } = await page(env, { limit, after, ...(after ? {} : { seed }) });
          seen.push(...found.ids);
          after = found.next;
        } while (after);
        expect(seen).toEqual(wanted);
      }
    }
    expect(orders.size).toBeGreaterThan(1);
    // A listing by year keeps its order.
    expect(await page(env, { order: 'year', seed: 5 })).toEqual(await page(env, { order: 'year' }));
  });

  it('shuffle a year range in one sorted read, over every page size', async () => {
    const { db, env } = setup();
    const at = new Map((db.query('SELECT id,style,shuffle FROM crops').all() as { id: number; style: number; shuffle: number }[]).map(r => [r.id, r]));
    const years = { from: 1700, to: 1799 }, plain = (await page(env, { years })).ids;
    expect(plain.length).toBeGreaterThan(2);
    for (const seed of plain.map(id => at.get(id)!.shuffle).filter(Boolean)) {
      const side = (id: number) => at.get(id)!.shuffle >= seed ? 0 : 1;
      const wanted = [...plain].sort((a, b) => at.get(a)!.style - at.get(b)!.style || side(a) - side(b) || at.get(a)!.shuffle - at.get(b)!.shuffle || a - b);
      for (const limit of [1, 2, 20]) {
        const seen: number[] = [];
        let after: string | null = null;
        do {
          const found: { ids: number[]; next: string | null } = await page(env, { limit, after, years, ...(after ? {} : { seed }) });
          seen.push(...found.ids);
          after = found.next;
        } while (after);
        expect(seen).toEqual(wanted);
      }
    }
    let statements = 0;
    const counting = { ...env, ATLAS: { prepare: (sql: string) => env.ATLAS.prepare(sql), batch: (list: D1PreparedStatement[]) => { statements += list.length; return env.ATLAS.batch(list) } } } as unknown as Env;
    await page(counting, { years, seed: 5 });
    expect(statements).toBe(1);
  });

  it('read a shuffled family from the characters that hold a style alone, and find a style given since the counts', async () => {
    const { db, env, ids } = setup();
    let statements = 0;
    const counting = { ...env, ATLAS: { prepare: (sql: string) => env.ATLAS.prepare(sql), batch: (list: D1PreparedStatement[]) => { statements += list.length; return env.ATLAS.batch(list) } } } as unknown as Env;
    db.exec(`UPDATE crops SET style=6 WHERE id=${ids[4]}`);
    const members = Array.from({ length: 128 }, (_, i) => 1000 + i);
    const found = await galleryPage(counting, { kind: 0, limit: 60, seed: 5, segments: [[{ by: 'char', key: 7 }, ...members.flatMap(key => [{ by: 'char' as const, key }, { by: 'family' as const, key }])]] });
    expect(found.ids).toContain(ids[4]);
    expect([...found.ids].sort()).toEqual([...(await page(env, {})).ids].sort());
    // Two for the styles held, then at most one for each style and side the one character holds.
    expect(statements).toBeLessThanOrEqual(2 + 2 * 3);
    // Characters whose crops are all dated add nothing to a list of the undated.
    db.exec(`UPDATE crops SET year=1700 WHERE char=7`);
    statements = 0;
    expect((await galleryPage(counting, { kind: 0, limit: 60, seed: 5, years: 'undated', segments: [[{ by: 'char', key: 7 }]] })).ids).toEqual([]);
    expect(statements).toBe(1);
  });

  it('keep a style group when shuffled', async () => {
    const { env } = setup();
    for (const group of ['cursive', 'unassessed', 'formal'] as const)
      expect([...(await page(env, { group, seed: 5 })).ids].sort()).toEqual([...(await page(env, { group })).ids].sort());
  });

  it('read a shuffled page by seeking to the seed\'s point', () => {
    const { db } = setup();
    const after: [number, number, number] = [2, 9, cropId(1, 1)];
    for (const [q, phase, index] of [[{}, 'S', 'crop_char'], [{ kind: 1 }, 'S', 'crop_char'], [{ withheld: true, years: 'undated' }, 'U', 'crop_undated']] as const)
      for (const side of ['>=', '<'] as const) for (const from of [null, after]) {
        const { sql, values } = rangeQuery({ kind: 0, segments: [], limit: 3, ...q } as GalleryQuery, phase, { by: 'char', key: 7 }, from, 4, { style: 2, from: 5, side })!;
        const plan = (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...values) as { detail: string }[]).map(r => r.detail).join(' | ');
        expect(plan).toContain(`COVERING INDEX ${index} (char=? AND kind=? AND style=? AND `);
        expect(plan).toMatch(from ? /shuffle.*>/ : side === '<' ? /shuffle<\?/ : /shuffle>\?/);
        expect(plan).not.toContain('TEMP B-TREE');
      }
    for (const [by, index] of [['char', 'crop_char'], ['family', 'crop_family']] as const) for (const kind of [0, 1] as const) {
      const plan = (db.query(`EXPLAIN QUERY PLAN ${stylesQuery(by, kind)}`).all('[7]', 5, 5) as { detail: string }[]).map(r => r.detail).join(' | ');
      expect(plan.match(new RegExp(`COVERING INDEX ${index} \\(${by}=\\? AND kind=\\? AND style`, 'g'))).toHaveLength(3);
      expect(plan).not.toMatch(/SCAN crops|TEMP B-TREE/);
    }
    for (const [kind, index] of [[0, 'crop_undated'], [1, 'crop_undated_corpus']] as const) {
      const plan = (db.query(`EXPLAIN QUERY PLAN ${stylesQuery('char', kind, true)}`).all('[7]', 5, 5) as { detail: string }[]).map(r => r.detail).join(' | ');
      expect(plan.match(new RegExp(`COVERING INDEX ${index} \\(char=\\? AND kind=\\? AND style`, 'g'))).toHaveLength(3);
    }
  });

  it('read every gallery query from a covering index', () => {
    const { db } = setup();
    const after: [number, number, number] = [2, 1, cropId(1, 1)];
    for (const [q, phase, index] of [[{}, 'S', 'crop_char'], [{ group: 'unassessed', state: 1 }, 'S', 'crop_char'], [{ group: 'formal' }, 'S', 'crop_char'],
      [{ styles: [1] }, 'S', 'crop_char'], [{ styles: [0, 4] }, 'S', 'crop_char'], [{ styles: [1, 4], years: { from: 1700, to: 1800 } }, 'Y', 'crop_year'],
      [{ styles: [0, 4], withheld: true }, 'U', 'crop_undated'],
      [{ years: { from: 1700, to: 1800 } }, 'Y', 'crop_year'], [{ withheld: true }, 'U', 'crop_undated']] as const) {
      for (const from of [null, after]) {
        const { sql, values } = rangeQuery({ kind: 0, segments: [], limit: 3, ...q } as GalleryQuery, phase, { by: 'char', key: 7 }, from, 4)!;
        const plan = (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...values) as { detail: string }[]).map(r => r.detail).join(' | ');
        expect(plan).toContain(`COVERING INDEX ${index}`);
        expect(plan).not.toContain('TEMP B-TREE');
      }
    }
    const tally = (db.query(`EXPLAIN QUERY PLAN ${tallyQuery()}`).all(3, '[7]') as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(tally).toContain('USING PRIMARY KEY (gen=? AND char=?)');
    const filed = (db.query(`EXPLAIN QUERY PLAN ${tallyQuery('family')}`).all(3, '[9]') as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(filed).toContain('USING PRIMARY KEY (gen=? AND char=? AND family=?)');
    // A family that leaves out its crops filed elsewhere still reads its index alone.
    const { sql, values } = rangeQuery({ kind: 0, segments: [], limit: 3 }, 'S', { by: 'char', key: 7, except: [cropId(1, 1)] }, after, 4)!;
    expect((db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...values) as { detail: string }[]).map(r => r.detail).join(' | ')).toContain('COVERING INDEX crop_char');
  });
});

describe('crops a grapheme claim files', () => {
  // Slot 1 of 所 read as 後 (on its cut), slot 2 read as 後 on a cut since replaced, slot 4 read as 所.
  function claimed() {
    const found = setup(), { db, ids } = found;
    db.exec(`INSERT INTO graphemes(id,text) VALUES(8,'後'); UPDATE crops SET cut=1 WHERE id=${ids[2]};`);
    const claim = db.prepare(`INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,value,members,supporting,claims,resolver,at)
      VALUES(?,'has_grapheme','','',?,0,?,?,NULL,'[]','[]','[]','r','t')`);
    claim.run('hk:1', ids[1], 'asserted', 'U+5F8C'); claim.run('hk:2', ids[2], 'accepted', 'U+5F8C'); claim.run('hk:4', ids[4], 'asserted', 'U+6240');
    claim.run('hk:5', ids[5], 'disputed', 'U+5F8C');
    return found;
  }
  const slotsOf = (ids: number[]) => ids.map(id => id % 2 ** 24);
  it('leave the family of their character for the one their claim names, on the cut it holds on', async () => {
    const { env, ids } = claimed();
    const so = await familyClaims(env, 'U+6240', [7]), after = await familyClaims(env, 'U+5F8C', [8]);
    expect(slotsOf(so.away.map(r => r.id))).toEqual([1]);
    expect(so.here).toEqual([]);
    expect(slotsOf(after.here.map(r => r.id))).toEqual([1]);
    expect(filedCell(after.here[0], 1)).toEqual({ kind: 0, style: 0, state: 1, quiz: 1, decade: 1710, visual_group: null, n: 1 });
    const family = (g: { except?: number[]; ids?: number[] }) => galleryPage(env, { kind: 0, limit: 20, withheld: true,
      segments: [[{ by: 'char', key: 7, except: g.except }, ...(g.ids ? [{ by: 'claimed' as const, key: 8, ids: g.ids }] : [])]] });
    expect(slotsOf((await family({ except: so.away.map(r => r.id) })).ids)).not.toContain(1);
    expect(slotsOf((await galleryPage(env, { kind: 0, limit: 20, withheld: true, segments: [[{ by: 'claimed', key: 8, ids: after.here.map(r => r.id) }]] })).ids)).toEqual([1]);
    // In year order too, a claimed crop takes its place among the family's own.
    const dated = await galleryPage(env, { kind: 0, limit: 20, withheld: true, order: 'year', segments: [[{ by: 'char', key: 7, except: [ids[3]] }, { by: 'claimed', key: 8, ids: [ids[3]] }]] });
    expect(slotsOf(dated.ids)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 9, 8]);
  });
  it('are read from the claims\' own index', () => {
    const { db } = claimed();
    const plan = (db.query(`EXPLAIN QUERY PLAN ${filedClaimsQuery()}`).all() as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(plan).toContain('current_claim_object (predicate=? AND (object,subject)>(?,?))');
    expect(plan).not.toContain('TEMP B-TREE');
    expect(plan).toContain('INTEGER PRIMARY KEY');
  });

  it('are read page after page, past any number of claims named before them', async () => {
    const { db, env, ids } = claimed();
    // Claims on other characters, named before any of 所's, more than one page holds.
    db.exec(`WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i+1 FROM n WHERE i<=${FILED_PAGE})
      INSERT INTO crops(id,kind,book,char,style,state,quiz,shuffle) SELECT 900000000+i,0,1,8,0,1,1,i FROM n;
      INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at)
      SELECT 'many'||id,'has_grapheme','','',id,0,'asserted','U+3042','[]','[]','[]','r','t' FROM crops WHERE id>900000000 AND id<900100000;`);
    expect((await familyClaims(env, 'U+6240', [7])).away.map(r => r.id)).toEqual([ids[1]]);
    expect((await familyClaims(env, 'U+3042', [9])).here.length).toBe(FILED_PAGE + 1);
    expect((await characterClaims(env, 7)).map(r => [r.id, r.head]).sort()).toEqual([[ids[1], 'U+5F8C'], [ids[4], 'U+6240']].sort());
  });
  it('are read for one character, and for one grapheme, without a scan', () => {
    const { db } = claimed();
    const plan = (sql: string, value: string | number) => (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(value) as { detail: string }[]).map(r => r.detail);
    const own = plan(characterClaimsQuery(), 7), named = plan(readAsQuery(), '["U+5F8C"]');
    expect(own.join(' | ')).toContain('SEARCH k USING INDEX crop_char (char=?');
    expect(own.join(' | ')).toContain('SEARCH c USING INDEX current_claim_crop (crop=? AND predicate=?)');
    expect(own.join(' | ')).not.toContain('TEMP B-TREE');
    expect(named.join(' | ')).toContain('SEARCH c USING INDEX current_claim_object (predicate=? AND object=?)');
    // The bound keys and the capped claims are the only things read through.
    for (const step of [...own, ...named]) expect(step).not.toMatch(/^SCAN (?!j |c$)/);
  });

  it('read back from the edge as they were read', async () => {
    const before = (globalThis as any).caches, edge = new Map<string, Response>(), { env } = claimed();
    (globalThis as any).caches = { default: { match: async (key: Request) => edge.get(key.url)?.clone(), put: async (key: Request, answer: Response) => { edge.set(key.url, answer) } } };
    try {
      const read = await filedClaimsKept(env, 'round trip');
      expect([read.length, edge.size]).toEqual([2, 1]);
      const closed = { ...env, ATLAS: { prepare: () => { throw new Error('read again') } } } as unknown as Env;
      expect(await filedClaimsKept(closed, 'round trip')).toEqual(read);
    } finally { (globalThis as any).caches = before; }
  });
  it('narrows catalogueVersion to claim-affecting stamps and caches settled rows in the isolate with TTL', async () => {
    expect(claimsVersion('1:2:3:4:5:6:7:0')).toBe('1:2:3:6:7');
    expect(claimsVersion('1:2:3:99:88:6:7:9')).toBe('1:2:3:6:7');
    expect(claimsVersion('1:2:3:4:5:6:8:0')).toBe('1:2:3:6:8');
    expect(claimsVersion('custom-key')).toBe('custom-key');

    const { env } = claimed();
    let d1Reads = 0;
    const basePrepare = env.ATLAS.prepare.bind(env.ATLAS);
    const countedAtlas = {
      ...env.ATLAS,
      prepare: (sql: string) => {
        if (sql.includes("predicate='has_grapheme'")) d1Reads++;
        return basePrepare(sql);
      },
    } as unknown as D1Database;
    const cachedEnv = { ...env, ATLAS: countedAtlas, CATALOGUE_LAG: '60' } as Env;

    const t0 = 1_700_000_000_000;
    const a = await filedClaimsKept(cachedEnv, '1:2:3:10:0:6:7:0', t0);
    expect(d1Reads).toBe(1);
    expect(a.length).toBeGreaterThan(0);

    // Subsequent call with only submission/undos/damage changed hits isolate memory (0 D1 reads).
    const b = await filedClaimsKept(cachedEnv, '1:2:3:99:5:6:7:12', t0 + 1000);
    expect(d1Reads).toBe(1);
    expect(b).toBe(a);

    // Bumping event, ledger, or decision invalidates the isolate cache and re-reads D1.
    await filedClaimsKept(cachedEnv, '1:2:4:99:5:6:7:12', t0 + 2000);
    expect(d1Reads).toBe(2);
    await filedClaimsKept(cachedEnv, '1:2:4:99:5:7:7:12', t0 + 3000);
    expect(d1Reads).toBe(3);
    await filedClaimsKept(cachedEnv, '1:2:4:99:5:7:8:12', t0 + 4000);
    expect(d1Reads).toBe(4);

    // Past the 1h isolate TTL, the cache refreshes.
    await filedClaimsKept(cachedEnv, '1:2:4:99:5:7:8:12', t0 + 4000 + 3600_001);
    expect(d1Reads).toBe(5);

    // A transient D1 failure is not cached: the next call retries cleanly.
    let failOnce = true;
    const flakyAtlas = {
      ...env.ATLAS,
      prepare: (sql: string) => {
        if (failOnce && sql.includes("predicate='has_grapheme'")) {
          failOnce = false;
          return { bind: () => ({ all: async () => { throw new Error('transient D1 error'); } }) };
        }
        return basePrepare(sql);
      },
    } as unknown as D1Database;
    const flakyEnv = { ...env, ATLAS: flakyAtlas, CATALOGUE_LAG: '60' } as Env;
    await expect(filedClaimsKept(flakyEnv, '1:2:3:0:0:6:0:0', t0)).rejects.toThrow('transient D1 error');
    const recovered = await filedClaimsKept(flakyEnv, '1:2:3:0:0:6:0:0', t0 + 100);
    expect(recovered.length).toBeGreaterThan(0);
  });
});

describe('new-layout counts', () => {
  it('add the reviews since the publication to its answer', async () => {
    const { db, env } = setup();
    db.exec(`INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) VALUES(3,0,7,-1,1,-1,0,0,1,1700,5),(4,0,7,-1,1,-1,0,0,1,1700,-1),
      (4,0,7,-1,1,-1,0,1,1,-1,1),(4,1,-1,9,1,-1,2,0,1,-1,2)`);
    const cells = (await characterCounts(env, [7, 9])).get(7)!;
    expect(cells.filter(c => !c.fresh).map(c => c.n)).toEqual([3, 2]);
    // Only generation 4 counts: generation 3 is in the answer already.
    expect(cells.filter(c => c.fresh).map(c => [c.state, c.decade, c.n])).toEqual([[0, 1700, -1], [1, null, 1]]);
    expect(cells.reduce((sum, c) => sum + c.n, 0)).toBe(5);
    expect((await characterCounts(env, [9])).get(9)).toEqual([]);
    expect((await filedCounts(env, [7])).get(7)).toEqual([]);
    // The crops with no character are read by family from the rows of character -1.
    expect((await filedCounts(env, [9])).get(9)!.map(c => [c.kind, c.n, c.fresh])).toEqual([[1, 2, true]]);
  });

  it('read a counts shard from the edge where it is kept, and keep one read from R2 there', async () => {
    const before = (globalThis as any).caches, edge = new Map<string, Response>();
    (globalThis as any).caches = { default: {
      match: async (request: Request) => edge.get(request.url)?.clone(),
      put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
    } };
    try {
      const { env, objects } = setup(), reads: string[] = [], bucket = env.MEDIA;
      (env as any).MEDIA = { get: (key: string) => { reads.push(key); return bucket.get(key); } };
      const cells = (n: number) => gzipSync(JSON.stringify({ chars: { [n]: [[0, 0, 0, 1, 1700, null, n]] } }));
      const kept = (n: number) => `https://glyphatlas.org/_answers/v3/pub/P1/counts/${n % SHARDS}.json.gz`;
      // Characters whose shards no other test reads, so the isolate holds neither.
      edge.set(kept(300), new Response(cells(300)));
      expect((await characterCounts(env, [300])).get(300)!.map(c => c.n)).toEqual([300]);
      expect(reads.filter(key => key.includes('/counts/'))).toEqual([]);
      objects.set(`v3/pub/P1/counts/${301 % SHARDS}.json.gz`, cells(301));
      expect((await characterCounts(env, [301])).get(301)!.map(c => c.n)).toEqual([301]);
      expect((await characterCounts(env, [301])).get(301)!.map(c => c.n)).toEqual([301]);
      expect(reads.filter(key => key.includes('/counts/'))).toEqual([`v3/pub/P1/counts/${301 % SHARDS}.json.gz`]);
      expect(edge.has(kept(301))).toBe(true);
    } finally { (globalThis as any).caches = before; }
  });

  it('read the pointer again after a minute', async () => {
    const { env, objects } = setup();
    expect((await currentPointer(env, 4e12)).pub).toBe('P1');
    objects.set('v3/pointer.json', gzipSync(JSON.stringify({ pub: 'P2', through_gen: 4 })));
    expect((await currentPointer(env, 4e12 + 30_000)).pub).toBe('P1');
    expect((await currentPointer(env, 4e12 + 61_000)).pub).toBe('P2');
  });

  it('caches per-key tally deltas in isolate memory per scope up to CATALOGUE_LAG, handles reversed completion, and bypasses at lag 0', async () => {
    const { db, env } = setup();
    db.exec(`INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) VALUES
      (4,0,7,-1,1,-1,0,1,1,-1,2),(4,1,-1,9,1,-1,2,0,1,-1,3)`);
    const charQueries: number[][] = [];
    const familyQueries: number[][] = [];
    const basePrepare = env.ATLAS.prepare.bind(env.ATLAS);
    const countedAtlas = {
      ...env.ATLAS,
      prepare: (sql: string) => {
        const stmt = basePrepare(sql);
        if (sql !== tallyQuery('char') && sql !== tallyQuery('family')) return stmt;
        const target = sql === tallyQuery('char') ? charQueries : familyQueries;
        return {
          ...stmt,
          bind: (...args: unknown[]) => {
            target.push(JSON.parse(String(args[1])));
            return stmt.bind(...args);
          },
        };
      },
    } as unknown as D1Database;
    const cachedEnv = { ...env, ATLAS: countedAtlas, CATALOGUE_LAG: '60' } as Env;
    const freshEnv = { ...env, ATLAS: countedAtlas, CATALOGUE_LAG: '0' } as Env;
    const t0 = 5e12;

    const firstChar = await characterCounts(cachedEnv, [7], { scope: 'P1|3|4:0:0:0', now: t0 });
    expect(firstChar.get(7)!.filter(c => c.fresh).map(c => c.n)).toEqual([2]);
    expect(charQueries).toEqual([[7]]);

    // Family bucket is separate and does not evict char bucket.
    const firstFamily = await filedCounts(cachedEnv, [9], { scope: 'P1|3|4:0:0:0', now: t0 + 1_000 });
    expect(firstFamily.get(9)!.map(c => c.n)).toEqual([3]);
    expect(familyQueries).toEqual([[9]]);

    // Repeat call for [7] hits isolate memory with 0 D1 reads; partial miss [7, 9] fetches both together
    // so a crop moved between 7 and 9 within CATALOGUE_LAG cannot be double-counted.
    await characterCounts(cachedEnv, [7], { scope: 'P1|3|4:0:0:0', now: t0 + 1_500 });
    expect(charQueries).toEqual([[7]]);
    await characterCounts(cachedEnv, [7, 9], { scope: 'P1|3|4:0:0:0', now: t0 + 2_000 });
    expect(charQueries).toEqual([[7], [7, 9]]);
    await characterCounts(cachedEnv, [7, 9], { scope: 'P1|3|4:0:0:0', now: t0 + 2_500 });
    expect(charQueries).toEqual([[7], [7, 9]]);
    await filedCounts(cachedEnv, [9], { scope: 'P1|3|4:0:0:0', now: t0 + 3_000 });
    expect(familyQueries).toEqual([[9]]);

    // Expiry after CATALOGUE_LAG re-reads D1.
    await characterCounts(cachedEnv, [7], { scope: 'P1|3|4:0:0:0', now: t0 + 61_000 });
    expect(charQueries).toEqual([[7], [7, 9], [7]]);

    // Scope change invalidates immediately.
    await characterCounts(cachedEnv, [7], { scope: 'P1|3|4:0:1:0', now: t0 + 62_000 });
    expect(charQueries).toEqual([[7], [7, 9], [7], [7]]);

    // Default production stamp path (without explicit scope) caches and re-reads after lag + tally change.
    const defaultStart = t0 + 200_000;
    const beforeDefault = charQueries.length;
    await characterCounts(cachedEnv, [7], { now: defaultStart });
    await characterCounts(cachedEnv, [7], { now: defaultStart + 5_000 });
    expect(charQueries.length).toBe(beforeDefault + 1);
    db.exec(`INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) VALUES(4,0,7,-1,1,-1,0,1,1,1700,4)`);
    const refreshed = await characterCounts(cachedEnv, [7], { now: defaultStart + 61_000 });
    expect(refreshed.get(7)!.filter(c => c.fresh).reduce((s, c) => s + c.n, 0)).toBe(6);
    expect(charQueries.length).toBe(beforeDefault + 2);

    // CATALOGUE_LAG=0 bypasses the isolate cache.
    const beforeFresh = charQueries.length;
    await characterCounts(freshEnv, [7], { scope: 'P1|3|4:0:1:0', now: t0 + 62_000 });
    expect(charQueries.length).toBe(beforeFresh + 1);

    // Reversed completion across TTL rollover does not overwrite newer rows with stale ones.
    let releaseStale!: (value: { results: any[] }) => void;
    const staleWait = new Promise<{ results: any[] }>(resolve => { releaseStale = resolve; });
    let overlapCalls = 0;
    const overlapEnv = {
      ...env,
      CATALOGUE_LAG: '60',
      ATLAS: {
        ...env.ATLAS,
        prepare: () => ({
          bind: () => ({
            all: () => ++overlapCalls === 1
              ? staleWait
              : Promise.resolve({ results: [{ k: 7, kind: 0, style: 0, state: 1, quiz: 1, decade: -1, n: 9 }] }),
          }),
        }),
      } as unknown as D1Database,
    } as Env;
    const slow = characterCounts(overlapEnv, [7], { scope: 'P1|3|4:0:2:0', now: t0 });
    const newer = await characterCounts(overlapEnv, [7], { scope: 'P1|3|4:0:2:0', now: t0 + 61_000 });
    expect(newer.get(7)!.filter(c => c.fresh).map(c => c.n)).toEqual([9]);
    releaseStale({ results: [{ k: 7, kind: 0, style: 0, state: 1, quiz: 1, decade: -1, n: 1 }] });
    await slow;
    const afterOverlap = await characterCounts(overlapEnv, [7], { scope: 'P1|3|4:0:2:0', now: t0 + 62_000 });
    expect(afterOverlap.get(7)!.filter(c => c.fresh).map(c => c.n)).toEqual([9]);
    expect(overlapCalls).toBe(2);
  });
});
