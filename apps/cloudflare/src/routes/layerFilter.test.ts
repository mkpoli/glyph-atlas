import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { bundleKey, codeNames, cropId, publicId } from '../atlas3';
import { d1 } from '../forms.test';
import { cropRangePageQuery, cropRanges, layerFilterListing, layerFilterPageQuery, pageOrderRangeQuery, pageRuns, unassignedFamilyQuery, type LayerFilter } from './layerFilter';

const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

const PAGE = 25000, BOOK = 1;
const ctx = { waitUntil: () => {} } as unknown as ExecutionContext;
const json = (value: unknown) => JSON.stringify(value);
const claim = (crop: number, predicate: string, { status = 'asserted', object = null, value = null, stateValue = null, cut = 0 }: Record<string, any> = {}) => ({
  subject: publicId(crop), predicate, scope: '', slot: '', crop, cut, status, object,
  value: stateValue === null ? value : json(stateValue),
  members: json([{ assertion: `${predicate}-${crop}`, object, value: stateValue, confidence: null, confidence_scheme: null }]),
  supporting: json([`${predicate}-${crop}`]),
  claims: json([{ claim: `${predicate}-${crop}-claim`, asserted_by: 'reader', at: 0, accepts: 0, rejects: 0, standing: true,
    members: [{ assertion: `${predicate}-${crop}`, object, value: stateValue, confidence: null, confidence_scheme: null }] }]),
  resolver: 'ledger-r1', at: '2026-01-01T00:00:00.000Z',
});

function setup() {
  const db = new Database(':memory:');
  databases.push(db);
  const migrations = new URL('../../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(name => name.endsWith('.sql')).sort())
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  db.exec(`INSERT OR REPLACE INTO codes VALUES('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),('state',3,'seen'),('state',4,'hard'),
      ('style',0,'cursive'),('style',4,'regular'),('category',1,'kanji'),('category',3,'kana');
    INSERT INTO books(id,key,title) VALUES(${BOOK},'hk:a','Book A'),(2,'couvreur-1911:main','Couvreur');
    INSERT INTO graphemes(id,text,head) VALUES(1,'あ',1),(2,'漢',2);
    INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${PAGE},'hk:a:1',${BOOK},1,20);
    INSERT INTO generation(id,gen) VALUES(0,1);
    INSERT INTO site VALUES('collection','{"crops":8}'),('review_epoch','3');
    INSERT INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES('st:x','⿰口口','ids','v1','p1','test','now');`);

  const ids = Array.from({ length: 10 }, (_, slot) => cropId(PAGE, slot));
  const insert = db.prepare('INSERT INTO crops(id,kind,book,char,family,production,category,style,state,quiz,shuffle,cut,revision,flags) VALUES(?,?,?,?,?,?,?,0,?,1,?,0,0,0)');
  // 0: char=1, pending (state=0), no claims -> g=has, st=none, fm=has (assigned regardless of review status)
  insert.run(ids[0], 0, BOOK, 1, null, 2, 3, 0, ids[0]);
  // 1: char=1, checked (state=1), no claims -> g=has, st=none, fm=has
  insert.run(ids[1], 0, BOOK, 1, null, 2, 3, 1, ids[1]);
  // 2: char=NULL, family=NULL, pending -> g=none, st=none, fm=none (unlabelled)
  insert.run(ids[2], 0, BOOK, null, null, 2, 3, 0, ids[2]);
  // 3: char=NULL, has_grapheme unresolved -> g=unknown (and g=none since char/family null & no named claim), st=none, fm=none
  insert.run(ids[3], 0, BOOK, null, null, 2, 3, 2, ids[3]);
  // 4: char=2, book=2, built_as=st:x (structure only, no form) -> g=has, st=has, fm=none & fm=unknown
  insert.run(ids[4], 0, 2, 2, null, 2, 1, 0, ids[4]);
  // 5: char=2, book=2, built_as=st:x + has_form=fm:y -> g=has, st=has, fm=has
  insert.run(ids[5], 0, 2, 2, null, 2, 1, 1, ids[5]);
  // 6: char=1, built_as unresolved -> g=has, st=unknown, fm=none
  insert.run(ids[6], 0, BOOK, 1, null, 2, 3, 0, ids[6]);
  // 7: char=NULL, has_grapheme=U+6F22 (named claim) + has_form=fm:y -> g=has, st=none, fm=has
  insert.run(ids[7], 0, BOOK, null, null, 2, 1, 0, ids[7]);
  // 8: char=NULL, family=1, pending -> unassigned (g=has, st=none, fm=none)
  insert.run(ids[8], 0, BOOK, null, 1, 2, 3, 0, ids[8]);
  // 9: char=NULL, family=2, book=2, checked (state=1) -> unassigned even if reviewed (g=has, st=none, fm=none)
  insert.run(ids[9], 0, 2, null, 2, 2, 1, 1, ids[9]);

  const insertClaim = (v: ReturnType<typeof claim>) => db.prepare(`INSERT INTO current_claims
    (subject,predicate,scope,slot,crop,cut,status,object,value,members,supporting,claims,resolver,at)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)`).run(v.subject, v.predicate, v.scope, v.slot, v.crop, v.cut,
      v.status, v.object, v.value, v.members, v.supporting, v.claims, v.resolver, v.at);

  insertClaim(claim(ids[3], 'has_grapheme', { stateValue: 'unresolved' }));
  insertClaim(claim(ids[4], 'built_as', { object: 'st:x' }));
  insertClaim(claim(ids[5], 'built_as', { object: 'st:x' }));
  insertClaim(claim(ids[5], 'has_form', { object: 'fm:y' }));
  insertClaim(claim(ids[6], 'built_as', { stateValue: 'unresolved' }));
  insertClaim(claim(ids[7], 'has_grapheme', { object: 'U+6F22' }));
  insertClaim(claim(ids[7], 'has_form', { object: 'fm:y' }));

  const objects = new Map<string, Uint8Array>([
    ['v3/pub/p/facets.json.gz', gzipSync(JSON.stringify({ pub: 'p', cells: [], chars: {} }))],
    [bundleKey(PAGE, 1), gzipSync(JSON.stringify({ key: 'hk:a:1', book: BOOK, rev: 1, page: null,
      crops: ids.map((_, slot) => ({ slot, id: `hk:a${slot}`, label: 'あ', image: `/atlas/media/a${slot}.webp`, box: { x: slot, y: 0, w: 1, h: 1 } })) }))],
  ]);
  const bucket = { get: async (key: string) => objects.has(key) ? { body: new Response(objects.get(key)).body! } : null };
  const env = { ATLAS: d1(db), MEDIA: bucket, CATALOGUE_LAG: '0' } as unknown as Env;
  return { db, env, ids, objects };
}

describe('composable layer filter (/atlas/filter)', () => {
  it('filters by grapheme, structure, and form states individually and in combination', async () => {
    const { env, ids } = setup();
    await codeNames(env, true);
    const listIds = async (qs: string) => (await layerFilterListing(env, ctx, new URL(`https://x/atlas/filter?${qs}`))).items.map((i: any) => i.id);

    // With grapheme (all except ids[2] unlabelled and ids[3] unknown grapheme)
    expect(await listIds('g=has')).toEqual([ids[0], ids[1], ids[4], ids[5], ids[6], ids[7], ids[8], ids[9]].map(publicId));
    // Without grapheme (ids[2] unlabelled + ids[3] unresolved)
    expect(await listIds('g=none')).toEqual([ids[2], ids[3]].map(publicId));
    // Unknown grapheme
    expect(await listIds('g=unknown')).toEqual([ids[3]].map(publicId));

    // Grapheme yes, no form: unassigned items (ids[8] pending, ids[9] reviewed) + structure-only/unknown (ids[4], ids[6])
    expect(await listIds('g=has&fm=none')).toEqual([ids[4], ids[6], ids[8], ids[9]].map(publicId));
    // Grapheme yes, form yes: assigned items regardless of review status (ids[0] pending, ids[1] checked, ids[5] named form, ids[7] claimed grapheme + named form)
    expect(await listIds('g=has&fm=has')).toEqual([ids[0], ids[1], ids[5], ids[7]].map(publicId));
    // Structure yes, no form (structure only: ids[4])
    expect(await listIds('st=has&fm=none')).toEqual([ids[4]].map(publicId));
    // Structure yes, form yes (ids[5])
    expect(await listIds('st=has&fm=has')).toEqual([ids[5]].map(publicId));
    // Structure unknown (ids[6])
    expect(await listIds('st=unknown')).toEqual([ids[6]].map(publicId));
    // Form unknown (ids[4] structure-only)
    expect(await listIds('fm=unknown')).toEqual([ids[4]].map(publicId));
  });

  it('composes with document filter and keyset cursor pagination', async () => {
    const { env, ids } = setup();
    await codeNames(env, true);
    const doc = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&document=couvreur-1911%3Amain'));
    expect(doc.total).toBe(3);
    expect(doc.items.map((i: any) => i.id)).toEqual([publicId(ids[4]), publicId(ids[5]), publicId(ids[9])]);

    const docUnassigned = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&fm=none&document=couvreur-1911%3Amain'));
    expect(docUnassigned.items.map((i: any) => i.id)).toEqual([publicId(ids[4]), publicId(ids[9])]);

    const p1 = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&limit=2'));
    expect(p1.has_more).toBe(true);
    expect(p1.items.map((i: any) => i.id)).toEqual([publicId(ids[0]), publicId(ids[1])]);
    const p2 = await layerFilterListing(env, ctx, new URL(`https://x/atlas/filter?g=has&limit=2&cursor=${p1.next}`));
    expect(p2.items.map((i: any) => i.id)).toEqual([publicId(ids[4]), publicId(ids[5])]);
  });

  it('validates parameters', async () => {
    const { env } = setup();
    await expect(layerFilterListing(env, ctx, new URL('https://x/atlas/filter'))).rejects.toThrow('At least one layer filter');
    await expect(layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=bogus'))).rejects.toThrow('Invalid g filter.');
    await expect(layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&cursor=abc'))).rejects.toThrow('Invalid cursor.');
  });

  it('uses indexed plans without full crops scans or TEMP B-TREE FOR ORDER BY across all claim-driven and crop-driven shapes', () => {
    const { db } = setup();
    const claimShapes: LayerFilter[] = [
      { g: 'unknown', st: null, fm: null },
      { g: null, st: 'has', fm: 'none' },
      { g: null, st: 'unknown', fm: null },
      { g: null, st: null, fm: 'unknown' },
    ];
    for (const layers of claimShapes) {
      for (const books of [null, new Set([1]), new Set([1, 2])]) {
        const q = layerFilterPageQuery(layers, { withheld: false, open: false, books }, 'all', 0);
        expect(q.drivenByClaims).toBe(true);
        const plan = db.query(`EXPLAIN QUERY PLAN ${q.sql}`).all(...q.values, 61) as { detail: string }[];
        const details = plan.map(r => r.detail);
        expect(details.some(d => d.includes('USING INDEX current_claim_state') || d.includes('USING INDEX current_claim_object'))).toBe(true);
        expect(details.some(d => d.includes('SEARCH k USING INTEGER PRIMARY KEY'))).toBe(true);
      }
    }

    const cropShapes: LayerFilter[] = [
      { g: 'has', st: null, fm: null },
      { g: 'has', st: null, fm: 'none' },
      { g: 'has', st: null, fm: 'has' },
      { g: 'none', st: null, fm: null },
    ];
    const scopes: Array<{ filter: any; state: 'all' | 'open' | 'attention'; expectedIndex: string }> = [
      { filter: { withheld: false, open: false, chars: new Set([1]) }, state: 'all', expectedIndex: 'crop_deal_style' },
      { filter: { withheld: false, open: false, books: new Set([2]) }, state: 'all', expectedIndex: 'crop_book_style' },
      { filter: { withheld: false, open: false }, state: 'attention', expectedIndex: 'crop_flagged' },
      { filter: { withheld: false, open: false }, state: 'all', expectedIndex: 'crop_listing_style' },
    ];
    for (const layers of cropShapes) {
      for (const scope of scopes) {
        const { ranges, outerExtra } = cropRanges(layers, scope.filter, scope.state, [1, 3]);
        if (scope.filter.chars && layers.g === 'none') {
          expect(ranges).toEqual([]);
          continue;
        }
        expect(ranges.length).toBeGreaterThan(0);
        for (const range of ranges) {
          const allowed = scope.expectedIndex === 'crop_deal_style' ? ['crop_deal_style', 'crop_char'] : [scope.expectedIndex];
          expect(allowed).toContain(range.index);
          for (const cursor of [null, { shuffle: 100, id: 1 }]) {
            const rq = cropRangePageQuery(range, layers, scope.filter, scope.state, outerExtra, cursor, 1000, 61);
            const plan = db.query(`EXPLAIN QUERY PLAN ${rq.sql}`).all(...rq.values) as { detail: string }[];
            const details = plan.map(r => r.detail);
            expect(details.some(d => d.includes(`USING INDEX ${range.index}`) || d.includes(`USING COVERING INDEX ${range.index}`))).toBe(true);
            expect(details.some(d => /\bSCAN crops\b/.test(d) && !d.includes('USING INDEX') && !d.includes('USING COVERING INDEX'))).toBe(false);
            expect(details.some(d => d.includes('USE TEMP B-TREE FOR ORDER BY'))).toBe(false);
          }
        }
      }
    }
    // Verify unassignedFamilyQuery uses the partial `crop_family` index without full scan or temp B-tree.
    for (const books of [null, new Set([2])]) {
      const uq = unassignedFamilyQuery({ g: 'has', st: null, fm: 'none' }, { withheld: false, open: false, books }, 'all', null, 1000, 61);
      const plan = db.query(`EXPLAIN QUERY PLAN ${uq.sql}`).all(...uq.values) as { detail: string }[];
      const details = plan.map(r => r.detail);
      expect(details.some(d => d.includes('USING INDEX crop_family') || d.includes('USING COVERING INDEX crop_family'))).toBe(true);
      expect(details.some(d => /\bSCAN crops\b/.test(d) && !d.includes('USING INDEX') && !d.includes('USING COVERING INDEX'))).toBe(false);
      expect(details.some(d => d.includes('USE TEMP B-TREE FOR ORDER BY'))).toBe(false);
    }

    // Verify pageOrderRangeQuery uses INTEGER PRIMARY KEY range scan with zero temp B-tree.
    // Every layer and state combination does, and each named-claim test is keyed by the crop.
    for (const g of [null, 'has', 'none'] as const) for (const st of [null, 'none'] as const) for (const fm of [null, 'has', 'none'] as const)
      for (const state of ['all', 'open', 'attention'] as const) {
        const pq = pageOrderRangeQuery({ g, st, fm }, { withheld: false, open: false, books: new Set([2]) }, state, 2, PAGE * 16777216, (PAGE + 1) * 16777216, 0, 61);
        const details = (db.query(`EXPLAIN QUERY PLAN ${pq.sql}`).all(...pq.values) as { detail: string }[]).map(r => r.detail);
        expect(details.some(d => d.startsWith('SEARCH k USING INTEGER PRIMARY KEY'))).toBe(true);
        expect(details.some(d => d.includes('USE TEMP B-TREE FOR ORDER BY'))).toBe(false);
        expect(details.filter(d => d.includes('current_claim_object'))).toEqual([]);
      }
  });

  it('lists a sparse book in page order to its last page, a page of crops at a time', async () => {
    const { db, env, objects } = setup();
    // 300 pages in book 2, broken by a page of another book; an unlabelled crop on every hundredth page.
    const first = PAGE + 10, wanted: number[] = [];
    const addPage = db.prepare('INSERT INTO pages(id,key,book,rev,next_slot) VALUES(?,?,?,1,20)');
    const addCrop = db.prepare('INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision,flags) VALUES(?,0,?,?,2,3,0,0,1,?,0,0,0)');
    for (let n = 0; n < 300; n++) {
      const book = n === 150 ? BOOK : 2, id = cropId(first + n, 0);
      addPage.run(first + n, `couvreur:${n}`, book);
      const unlabelled = n % 100 === 99;
      addCrop.run(id, book, unlabelled ? null : 1, -id);
      if (!unlabelled) continue;
      wanted.push(id);
      objects.set(bundleKey(first + n, 1), gzipSync(JSON.stringify({ key: `couvreur:${n}`, book, rev: 1, page: null,
        crops: [{ slot: 0, id: `c${n}`, label: null, image: `/atlas/media/c${n}.webp`, box: { x: 0, y: 0, w: 1, h: 1 } }] })));
    }
    const read = async (limit: number) => {
      const found: number[] = [];
      let cursor: string | null = null;
      for (let turn = 0; turn < 10; turn++) {
        const listed: any = await layerFilterListing(env, ctx, new URL(`https://x/atlas/filter?g=none&document=couvreur-1911%3Amain&order=page&limit=${limit}${cursor ? `&cursor=${cursor}` : ''}`));
        found.push(...listed.items.map((i: any) => i.id));
        cursor = listed.next;
        if (!cursor) return found;
      }
      throw new Error('no end');
    };
    expect(await read(60)).toEqual(wanted.map(publicId));
    expect(await read(2)).toEqual(wanted.map(publicId));
    expect(await read(1)).toEqual(wanted.map(publicId));
    expect(await read(0)).toEqual([]);
  });

  it('joins consecutive pages of a book into one range', () => {
    expect(pageRuns([{ id: 1, book: 2 }, { id: 2, book: 2 }, { id: 3, book: 1 }, { id: 4, book: 2 }, { id: 6, book: 2 }])).toEqual([
      { book: 2, from: 1, to: 2 }, { book: 1, from: 3, to: 3 }, { book: 2, from: 4, to: 4 }, { book: 2, from: 6, to: 6 }]);
    expect(pageRuns([])).toEqual([]);
  });

  it('supports order=page, order=code, order=most, order=fewest, and seed in layerFilterListing', async () => {
    const { db, env, ids } = setup();
    // Register page for book 2 so `order=page` discovers its pages.
    db.exec(`INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${PAGE + 1},'couvreur:1',2,1,20);`);
    await codeNames(env, true);

    // Book page order on unassigned (`g=has&fm=none`)
    const pageUnassigned = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&fm=none&document=couvreur-1911%3Amain&order=page'));
    expect(pageUnassigned.order).toBe('page');
    expect(pageUnassigned.items.map((i: any) => i.id)).toEqual([publicId(ids[4]), publicId(ids[9])]);

    // Unicode code-point order unscoped (`あ` U+3042 before `漢` U+6F22)
    const byCode = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&fm=has&order=code'));
    expect(byCode.order).toBe('code');
    expect(byCode.items.map((i: any) => i.id)).toEqual([publicId(ids[0]), publicId(ids[1]), publicId(ids[5])]);
    expect(Object.keys(byCode.heads)).toEqual(['あ', '漢']);

    // Unicode code-point order on unassigned (`family=1` 'あ' before `family=2` '漢')
    const unassignedByCode = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&fm=none&order=code'));
    expect(unassignedByCode.order).toBe('code');
    expect(unassignedByCode.items.map((i: any) => i.id)).toEqual([publicId(ids[6]), publicId(ids[8]), publicId(ids[4]), publicId(ids[9])]);

    // Book-scoped code order
    const bookByCode = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&fm=has&document=couvreur-1911%3Amain&order=code'));
    expect(bookByCode.order).toBe('code');
    expect(bookByCode.items.map((i: any) => i.id)).toEqual([publicId(ids[5])]);

    // Frequency orders (`most` vs `fewest`) on unassigned
    const byMost = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&fm=none&order=most'));
    expect(byMost.order).toBe('most');
    expect(byMost.items.length).toBe(4);

    // Random order with seed wraps around cleanly
    const seeded = await layerFilterListing(env, ctx, new URL(`https://x/atlas/filter?g=has&fm=has&seed=${ids[5]}`));
    expect(seeded.items.length).toBe(4);

    // `state=open` (Reviewed toggle OFF) excludes reviewed (`state=1`) crops while keeping unreviewed (`state=0`) ones
    const openAssigned = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&fm=has&state=open'));
    expect(openAssigned.items.map((i: any) => i.id)).toEqual([publicId(ids[0]), publicId(ids[7])]);
    const openUnassigned = await layerFilterListing(env, ctx, new URL('https://x/atlas/filter?g=has&fm=none&state=open'));
    expect(openUnassigned.items.map((i: any) => i.id)).toEqual([publicId(ids[4]), publicId(ids[6]), publicId(ids[8])]);
  });
});
