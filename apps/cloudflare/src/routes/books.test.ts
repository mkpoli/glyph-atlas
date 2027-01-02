import { toBrowser } from '../edgeCopy';
import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { bundleKey, cropId, publicId } from '../atlas3';
import { mixedCountsQuery } from '../corpusPages';
import { currentPointer } from '../atlas3Answers';
import { bookExportCropsQuery, compareNatural, exportVersion, extractPageNumber } from '../bookExport';
import { bookTriageCropsQuery, triageFamiliesQuery, TRIAGE_MAX_CROPS } from '../bookTriage';
import { booksRoute, bookSays } from './books';

// The answer's pointer is held for a minute, and each setup publishes a pointer of its own.
(globalThis as any).caches = { default: { match: async () => undefined, put: async () => {} } };

function d1(db: Database) {
  const statement = (sql: string, args: unknown[] = []) => ({
    sql, args,
    bind: (...values: unknown[]) => statement(sql, values),
    first: async () => db.query(sql).get(...(args as any[])) ?? null,
    all: async () => ({ results: db.query(sql).all(...(args as any[])) }),
    run: async () => ({ meta: { changes: db.query(sql).run(...(args as any[])).changes } }),
  });
  return {
    prepare: (sql: string) => statement(sql),
    batch: async (list: ReturnType<typeof statement>[]) => list.map(s => /^\s*SELECT/i.test(s.sql)
      ? { results: db.query(s.sql).all(...(s.args as any[])), meta: { changes: 0 } }
      : { results: [], meta: { changes: db.query(s.sql).run(...(s.args as any[])).changes } }),
  };
}

let publishes = 0;
async function setup(extraObjects?: [string, Uint8Array][]) {
  const db = new Database(':memory:');
  const migrations = new URL('../../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort())
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  db.exec(`INSERT INTO books(id,key,title) VALUES(1,'hk:a','Book A'),(2,'codh:c','Corpus C'),(3,'hl:z','別書'),(4,'hk:empty','Empty'),(5,'longkan-nlk:3','Withdrawn');
    INSERT INTO pages(id,key,book,rev) VALUES(100,'hk:a:0',1,1),(101,'hk:a:10',1,1),(102,'corpus:codh:c:0',2,1),(103,'hl:z:0',3,1),(104,'longkan-nlk:3:1',5,1);
    INSERT INTO book_dates(book,axis,kind,start,end,precision,text,label,status,calendar,source) VALUES
      (1,'witness','printed',1712,1712,'year','正徳二年','1712','single','japanese','colophon'),
      (1,'composed','composed',1600,1650,'range','慶長','1600-1650','single','japanese','preface'),
      (3,'witness','copied',1850,NULL,'year','嘉永','1850','single','japanese','note');`);
  const add = (page: number, slot: number, book: number) => db.query(
    'INSERT INTO crops(id,kind,book,state,quiz,shuffle) VALUES(?,0,?,0,1,?)')
    .run(cropId(page, slot), book, cropId(page, slot));
  for (let slot = 0; slot < 3; slot++) add(100, slot, 1);
  add(101, 0, 1); add(102, 0, 2); add(103, 0, 3);
  const pub = `test${++publishes}`;
  const objects = new Map<string, Uint8Array>([
    [`v3/pub/${pub}/books.json.gz`, gzipSync(JSON.stringify({ pub, books: { 1: [4, 0], 2: [2, 0], 3: [1, 0] } }))],
    ['v3/pointer.json', gzipSync(JSON.stringify({ pub, through_gen: 0 }))],
    ...(extraObjects ?? []),
  ]);
  const bucket = { get: async (key: string) => {
    const bytes = objects.get(key);
    return bytes ? { body: new Response(bytes).body } : null;
  } };
  const env = { ATLAS: d1(db), MEDIA: bucket } as unknown as Env;
  await currentPointer(env, 1e13 + publishes * 120_000);
  return env;
}

const get = async (env: Env, path: string) => {
  const response = await booksRoute(env, new URL(`https://glyphatlas.org${path}`));
  return { status: response!.status, body: await response!.json() as any };
};

describe('the public books', () => {
  it('lists all published books by title and marks whether each has openable pages', async () => {
    const { status, body } = await get(await setup(), '/atlas/books');
    expect(status).toBe(200);
    expect(body.total).toBe(3);
    expect(body.books.map((book: any) => book.id)).toEqual(['hk:a', 'codh:c', 'hl:z']);
    expect(body.books[0]).toMatchObject({ title: 'Book A', page_count: 2, box_count: 4, cover_url: null, has_pages: true });
    expect(body.books[1]).toMatchObject({ title: 'Corpus C', page_count: 0, box_count: 2, has_pages: false });
    expect(body.books[2]).toMatchObject({ title: '別書', page_count: 1, box_count: 1, has_pages: true });
    expect(body.books[0].dating.witness).toMatchObject({ kind: 'printed', start: 1712, label: '1712' });
    expect(body.books[0].dating.composed).toMatchObject({ kind: 'composed', start: 1600, end: 1650 });
  });

  it('matches an accented Latin word only at its start', () => {
    const book = { id: 'cafe', title: 'Café', dating: {} };
    expect(bookSays(book, 'caf')).toBe(true);
    expect(bookSays(book, 'fé')).toBe(false);
  });

  it('finds a book by a Latin word start, a Han word inside it, or a date', async () => {
    const env = await setup();
    expect((await get(env, '/atlas/books?q=book')).body.books.map((book: any) => book.id)).toEqual(['hk:a']);
    expect((await get(env, '/atlas/books?q=別')).body.books.map((book: any) => book.id)).toEqual(['hl:z']);
    expect((await get(env, '/atlas/books?q=1712')).body.books.map((book: any) => book.id)).toEqual(['hk:a']);
    expect((await get(env, '/atlas/books?q=no-such-book')).body.total).toBe(0);
  });

  it('lists one book\'s pages in number order with their box counts', async () => {
    const { status, body } = await get(await setup(), '/atlas/books/hk%3Aa');
    expect(status).toBe(200);
    expect(body).toMatchObject({ id: 'hk:a', title: 'Book A', page_count: 2, box_count: 4 });
    expect(body.pages).toEqual([
      { id: 'hk:a:0', seq: 0, units: 3, width: null, height: null, thumb_url: null },
      { id: 'hk:a:10', seq: 10, units: 1, width: null, height: null, thumb_url: null },
    ]);
  });

  it('withholds the disputed edition from lists, detail and export without deleting pages', async () => {
    const env = await setup();
    expect((await get(env, '/atlas/books?q=longkan-nlk')).body.total).toBe(0);
    for (const suffix of ['', '/export']) {
      await expect(get(env, `/atlas/books/longkan-nlk%3A3${suffix}`)).rejects.toMatchObject({ status: 404 });
    }
    expect(await env.ATLAS.prepare('SELECT id FROM pages WHERE book=5').first()).toMatchObject({ id: 104 });
  });

  it('answers a book it does not hold with 404', async () => {
    await expect(booksRoute(await setup(), new URL('https://glyphatlas.org/atlas/books/hk%3Anone')))
      .rejects.toMatchObject({ status: 404 });
  });

  it('refuses a list without a positive limit', async () => {
    await expect(booksRoute(await setup(), new URL('https://glyphatlas.org/atlas/books?limit=0')))
      .rejects.toMatchObject({ status: 422 });
  });

  it('allows fetching the full catalogue with a large limit up to 5000', async () => {
    const { status, body } = await get(await setup(), '/atlas/books?limit=5000');
    expect(status).toBe(200);
    expect(body.limit).toBe(5000);
    expect(body.books).toHaveLength(3);
  });

  it('keeps the book index at the edge per publication and skips D1 on an edge hit', async () => {
    const before = (globalThis as any).caches, edge = new Map<string, Response>();
    (globalThis as any).caches = { default: {
      match: async (request: Request) => edge.get(request.url)?.clone(),
      put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
    } };
    try {
      const env = await setup();
      const pub = `test${publishes}`;
      const waited: Promise<unknown>[] = [];
      const ctx = { waitUntil: (work: Promise<unknown>) => { waited.push(work); } } as unknown as ExecutionContext;
      const first = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books?limit=1'), ctx);
      expect(first!.status).toBe(200);
      await Promise.all(waited);
      expect(edge.has(`https://glyphatlas.org/_books/v3/${pub}`)).toBe(true);
      // A fresh publication with its edge entry pre-populated never touches D1.
      const env2 = await setup();
      const pub2 = `test${publishes}`;
      let d1Calls = 0;
      const counted = { ...env2, ATLAS: { ...env2.ATLAS, batch: async (...args: any[]) => { d1Calls++; return (env2.ATLAS as any).batch(...args); } } } as unknown as Env;
      edge.set(`https://glyphatlas.org/_books/v3/${pub2}`, Response.json([{ id: 'hk:edge', title: 'Edge Book', dating: {}, page_count: 1, box_count: 2, has_pages: true }]));
      const second = await booksRoute(counted, new URL('https://glyphatlas.org/atlas/books?limit=1'), ctx);
      expect((await second!.json() as any).books.map((b: any) => b.id)).toEqual(['hk:edge']);
      expect(d1Calls).toBe(0);
    } finally { (globalThis as any).caches = before; }
  });

  it('reads book page counts from covering index crop_book_style', () => {
    const db = new Database(':memory:');
    const migrations = new URL('../../migrations-atlas/', import.meta.url);
    for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort())
      db.exec(readFileSync(new URL(file, migrations), 'utf8'));
    const plan = (db.query('EXPLAIN QUERY PLAN SELECT id/16777216 AS page,count(*) AS n FROM crops INDEXED BY crop_book_style WHERE book=? AND kind<2 GROUP BY page')
      .all(1) as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(plan).toContain('USING COVERING INDEX crop_book_style');
    expect(plan).not.toMatch(/SCAN crops(?! USING)/);
    db.close();
  });

  it('returns box_count and has_pages=false on detail for a corpus-only book', async () => {
    const { status, body } = await get(await setup(), '/atlas/books/codh%3Ac');
    expect(status).toBe(200);
    expect(body).toMatchObject({ id: 'codh:c', page_count: 0, box_count: 1, has_pages: false, pages: [] });
  });

  it('counts a mixed book’s corpus cuts on their scans exactly once', async () => {
    const id = cropId(1040, 0);
    const place = ['packs/test', 1, 2];
    const item = { id, cut: 0, rev: 1, place };
    const chunk = (rev: number, location: (string | number)[]) => gzipSync(JSON.stringify({
      key: 'corpus:hk:a:0', rev, book: 1, page: null, crops: [{ slot: 0, id: 'old', record_place: location }],
    }));
    const env = await setup([
      ['v3/mixed-pages/hk:a.json.gz', gzipSync(JSON.stringify({
        document: 'hk:a', pages: { 'hk:a:10': [item, item, { ...item, id: cropId(100, 0) }] },
      }))],
      [bundleKey(1040, 2), chunk(2, place)],
      [bundleKey(1040, 3), chunk(3, ['packs/replacement', 1, 2])],
    ]);
    await env.ATLAS.prepare("INSERT INTO pages(id,key,book,rev) VALUES(1040,'corpus:hk:a:0',1,1)").run();
    await env.ATLAS.prepare('INSERT INTO crops(id,kind,book,state,quiz,shuffle) VALUES(?,1,1,0,1,91)').bind(id).run();
    const { body } = await get(env, '/atlas/books/hk:a');
    expect(body.pages.map((page: any) => page.units)).toEqual([3, 2]);
    expect(body.box_count).toBe(5);
    await env.ATLAS.prepare('UPDATE pages SET rev=4 WHERE id=1040').run();
    const missing = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk:a'));
    expect(missing!.headers.get('cache-control')).toBe('no-store');
    // A sibling changed in revision 2. Only revision 3 replaced this record.
    await env.ATLAS.prepare('UPDATE pages SET rev=2 WHERE id=1040').run();
    expect((await get(env, '/atlas/books/hk:a')).body.pages[1].units).toBe(2);
    await env.ATLAS.prepare('UPDATE pages SET rev=3 WHERE id=1040').run();
    expect((await get(env, '/atlas/books/hk:a')).body.pages[1].units).toBe(1);
    const plan = (await env.ATLAS.prepare('EXPLAIN QUERY PLAN ' + mixedCountsQuery()).bind(JSON.stringify([id]), 1)
      .all<{ detail: string }>()).results.map(r => r.detail).join(' ');
    expect(plan).toContain('SEARCH c USING INTEGER PRIMARY KEY');
    expect(plan).toContain('SEARCH pg USING INTEGER PRIMARY KEY');
    expect(plan).not.toContain('TEMP B-TREE');
  });

  it('serves real IIIF pages for corpus-only books when v3/corpus-pages exists in R2', async () => {
    const env = await setup([
      ['v3/corpus-pages/index.json.gz', gzipSync(JSON.stringify({ 'codh:c': 2 }))],
      ['v3/corpus-pages/books/codh:c.json.gz', gzipSync(JSON.stringify({
        document: 'codh:c',
        title: 'Corpus Book',
        holder: 'CODH',
        shelfmark: 'S-1',
        licence: 'CC-BY-SA',
        pages: [
          { id: 'codh:c:p1', seq: 0, page_number: 1, width: 2000, height: 3000, service: 'https://codh.example/iiif/p1', source_url: null, units: [[102 * 2 ** 24, 10, 20, 30, 40, 'l1']] },
          { id: 'codh:c:p2', seq: 1, page_number: 2, width: 2000, height: 3000, service: 'https://codh.example/iiif/p2', source_url: null, units: [] },
        ],
      }))],
    ]);
    const listed = await get(env, '/atlas/books?limit=50');
    const codh = listed.body.books.find((b: any) => b.id === 'codh:c');
    expect(codh).toMatchObject({ id: 'codh:c', page_count: 2, has_pages: true });
    const detail = await get(env, '/atlas/books/codh%3Ac');
    expect(detail.status).toBe(200);
    expect(detail.body).toMatchObject({
      id: 'codh:c', page_count: 2, has_pages: true, holder: 'CODH', shelfmark: 'S-1', licence: 'CC-BY-SA',
      pages: [
        { id: 'codh:c:p1', seq: 0, units: 1, width: 2000, height: 3000, thumb_url: null },
        { id: 'codh:c:p2', seq: 1, units: 0, width: 2000, height: 3000, thumb_url: null },
      ],
    });
  });

  it('includes active manual page_crops in book box_count and per-page unit counts (regular and corpus books)', async () => {
    const env = await setup([
      ['v3/corpus-pages/index.json.gz', gzipSync(JSON.stringify({ 'codh:c': 2 }))],
      ['v3/corpus-pages/books/codh:c.json.gz', gzipSync(JSON.stringify({
        document: 'codh:c',
        title: 'Corpus Book',
        pages: [
          { id: 'codh:c:p1', seq: 0, page_number: 1, width: 2000, height: 3000, service: 'https://codh.example/iiif/p1', source_url: null, units: [[102 * 2 ** 24, 10, 20, 30, 40, 'l1']] },
          { id: 'codh:c:p2', seq: 1, page_number: 2, width: 2000, height: 3000, service: 'https://codh.example/iiif/p2', source_url: null, units: [] },
        ],
      }))],
    ]);
    await env.ATLAS.prepare(
      `INSERT INTO page_crops(id,page_key,document_id,x,y,w,h,character,actor,user,active,revision,created_at,updated_at)
       VALUES
         ('mc:1','hk:a:0','hk:a',10,10,40,40,'甲',1,'u1',1,0,1000,1000),
         ('mc:2','hk:a:0','hk:a',60,10,40,40,'乙',1,'u1',1,0,1001,1001),
         ('mc:3','hk:a:10','hk:a',10,10,40,40,'丙',1,'u1',0,1,1002,1002),
         ('mc:4','codh:c:p2','codh:c',10,10,40,40,'丁',1,'u1',1,0,1003,1003)`,
    ).run();

    const detailA = await get(env, '/atlas/books/hk%3Aa');
    expect(detailA.body.box_count).toBe(6); // 4 published + 2 active manual (retired mc:3 excluded)
    expect(detailA.body.pages).toEqual([
      { id: 'hk:a:0', seq: 0, units: 5, width: null, height: null, thumb_url: null },
      { id: 'hk:a:10', seq: 10, units: 1, width: null, height: null, thumb_url: null },
    ]);

    const detailC = await get(env, '/atlas/books/codh%3Ac');
    expect(detailC.body.box_count).toBe(2); // 1 crop row + 1 active manual
    expect(detailC.body.pages).toEqual([
      { id: 'codh:c:p1', seq: 0, units: 1, width: 2000, height: 3000, thumb_url: null },
      { id: 'codh:c:p2', seq: 1, units: 1, width: 2000, height: 3000, thumb_url: null },
    ]);
  });

  it('uses covering index page_crops_document for per-book and all-books manual crop counts', () => {
    const db = new Database(':memory:');
    const migrations = new URL('../../migrations-atlas/', import.meta.url);
    for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort())
      db.exec(readFileSync(new URL(file, migrations), 'utf8'));
    const perBookPlan = (db.query(
      'EXPLAIN QUERY PLAN SELECT page_key, count(*) AS n FROM page_crops WHERE document_id=? AND active=1 AND document_id IS NOT NULL GROUP BY page_key',
    ).all('hk:a') as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(perBookPlan).toContain('USING COVERING INDEX page_crops_document');
    expect(perBookPlan).not.toContain('TEMP B-TREE');

    const allBooksPlan = (db.query(
      'EXPLAIN QUERY PLAN SELECT document_id, count(*) AS n FROM page_crops WHERE active=1 AND document_id IS NOT NULL GROUP BY document_id',
    ).all() as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(allBooksPlan).toContain('USING COVERING INDEX page_crops_document');
    expect(allBooksPlan).not.toContain('TEMP B-TREE');
    db.close();
  });

  it('serves the precomputed catalog from books.json.gz without querying D1', async () => {
    const pub = `catalog${++publishes}`;
    const catalog = [
      { id: 'hk:a', title: 'Book A', shelfmark: null, genre: [], production: null, holder: null, attribution: null,
        licence: null, rights_url: null, dating: {}, cover_url: null, page_count: 2, box_count: 4, has_pages: true },
      { id: 'codh:c', title: 'Corpus C', shelfmark: null, genre: [], production: null, holder: null, attribution: null,
        licence: null, rights_url: null, dating: {}, cover_url: null, page_count: 0, box_count: 2, has_pages: false },
    ];
    const objects = new Map<string, Uint8Array>([
      [`v3/pub/${pub}/books.json.gz`, gzipSync(JSON.stringify({ pub, books: { 1: [4, 0], 2: [0, 2] }, catalog }))],
      ['v3/pointer.json', gzipSync(JSON.stringify({ pub, through_gen: 0 }))],
      ['v3/corpus-pages/index.json.gz', gzipSync(JSON.stringify({ 'codh:c': 2 }))],
    ]);
    let d1Calls = 0;
    const env = {
      ATLAS: {
        prepare: () => { d1Calls++; throw new Error('unexpected D1 prepare'); },
        batch: async () => { d1Calls++; throw new Error('unexpected D1 batch'); },
      },
      MEDIA: { get: async (key: string) => { const bytes = objects.get(key); return bytes ? { body: new Response(bytes).body } : null; } },
    } as unknown as Env;
    await currentPointer(env, 1e13 + publishes * 120_000);
    const { status, body } = await get(env, '/atlas/books');
    expect(status).toBe(200);
    expect(body.total).toBe(2);
    expect(body.books.map((b: any) => b.id)).toEqual(['hk:a', 'codh:c']);
    expect(body.books[1]).toMatchObject({ id: 'codh:c', page_count: 2, has_pages: true });
    expect(d1Calls).toBe(0);
  });
});

describe('per-book index export', () => {
  function setupExport() {
    const db = new Database(':memory:');
    const migrations = new URL('../../migrations-atlas/', import.meta.url);
    for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort())
      db.exec(readFileSync(new URL(file, migrations), 'utf8'));
    db.exec(`
      INSERT INTO books(id,key,title) VALUES
        (1,'codh-tensho:TE00039','說文解字'),
        (2,'guangyun-chongxiu:1','廣韻卷一');
      INSERT INTO pages(id,key,book,rev) VALUES
        (200,'codh-tensho:TE00039:p0020',1,1),
        (201,'codh-tensho:TE00039:p0002',1,1),
        (202,'corpus:gy-chongxiu:guangyun-chongxiu:1:0',2,1);
      INSERT INTO graphemes(id,text,head) VALUES (1,'說',1),(2,'説',1),(3,'東',3);
      INSERT INTO codes(field,code,key) VALUES ('state',0,'pending'),('state',1,'confirmed');
      INSERT INTO generation(id,gen) VALUES (0,1);
      INSERT INTO crops(id,kind,book,char,state,quiz,shuffle) VALUES
        (${cropId(200, 0)},0,1,2,1,1,1),
        (${cropId(201, 0)},0,1,NULL,0,1,2),
        (${cropId(202, 0)},1,2,3,1,1,3),
        (${cropId(202, 1)},1,2,NULL,0,1,4);
      INSERT INTO reviews(crop,gen,at,char,state,x,y,w,h) VALUES
        (${cropId(200, 0)},1,1000,2,1,11,22,33,44);
    `);

    const packRecord1 = JSON.stringify({
      id: 'gy-chongxiu:w101a0101:0',
      label: '東',
      char: '東',
      licence: 'PD',
      attribution: '大宋重修廣韻五卷',
      source: { page_id: 'guangyun-chongxiu:12', line_id: 'gy-chongxiu:w101a0101' },
      box: { x: 100, y: 200, w: 50, h: 60 },
      image: '/atlas/media/aaa.webp',
      context_image: '/atlas/media/1111111111111111111111111111111111111111111111111111111111111111.webp',
    });
    const packRecord2 = JSON.stringify({
      id: 'gy-chongxiu:w101a0102:0',
      label: '',
      source: { page_id: 'guangyun-chongxiu:5', line_id: 'gy-chongxiu:w101a0102' },
      box: { x: 10, y: 20, w: 30, h: 40 },
      image: '/atlas/media/bbb.webp',
    });
    const enc = new TextEncoder();
    const b1 = enc.encode(packRecord1);
    const b2 = enc.encode(packRecord2);
    const pack = new Uint8Array(b1.length + b2.length);
    pack.set(b1, 0);
    pack.set(b2, b1.length);

    const objects = new Map<string, Uint8Array>([
      ['v3/pages/200-1.json.gz', gzipSync(JSON.stringify({
        key: 'codh-tensho:TE00039:p0020', book: 1, rev: 1,
        page: {
          id: 'codh-tensho:TE00039:p0020', page_number: 20, width: 2400, height: 2000,
          photo: '/atlas/media/2222222222222222222222222222222222222222222222222222222222222222.webp',
          licence: 'PD', attribution: '京都大学人文科学研究所',
        },
        crops: [{ slot: 0, id: 'te:20:0', label: 'old', line_id: 'l20', box: { x: 1, y: 2, w: 3, h: 4 }, image: '/atlas/media/p20.webp' }],
      }))],
      ['v3/pages/201-1.json.gz', gzipSync(JSON.stringify({
        key: 'codh-tensho:TE00039:p0002', book: 1, rev: 1,
        page: {
          id: 'codh-tensho:TE00039:p0002', page_number: 2, width: 4000, height: 3000,
          service: 'https://example.org/iiif/p2',
        },
        crops: [{ slot: 0, id: 'te:2:0', line_id: 'l2', box: { x: 5, y: 6, w: 7, h: 8 }, image: '/atlas/media/p2.webp' }],
      }))],
      ['v3/pages/202-1.json.gz', gzipSync(JSON.stringify({
        key: 'corpus:gy-chongxiu:guangyun-chongxiu:1:0', book: 2, rev: 1,
        page: null,
        crops: [
          { slot: 0, id: 'gy:0', record_place: ['packs/gy.bin', 0, b1.length] },
          { slot: 1, id: 'gy:1', record_place: ['packs/gy.bin', b1.length, b2.length] },
        ],
      }))],
      ['packs/gy.bin', pack],
    ]);

    const bucket = {
      get: async (key: string, opts?: { range?: { offset: number; length: number } }) => {
        const bytes = objects.get(key);
        if (!bytes) return null;
        const slice = opts?.range ? bytes.subarray(opts.range.offset, opts.range.offset + opts.range.length) : bytes;
        return {
          body: new Response(slice).body,
          arrayBuffer: async () => new Uint8Array(slice).buffer,
        };
      },
    };
    return { db, env: { ATLAS: d1(db), MEDIA: bucket } as unknown as Env };
  }

  it('extracts page numbers from numeric and p-prefixed page keys', () => {
    expect(extractPageNumber('guangyun-chongxiu:12')).toBe(12);
    expect(extractPageNumber('codh-tensho:TE00039:p0016')).toBe(16);
    expect(extractPageNumber('hk:book:0')).toBe(0);
    expect(extractPageNumber('')).toBeNull();
  });

  it('exports a paged book as TSV and JSON in page order with live review overrides and unlabelled crops', async () => {
    const { env } = setupExport();
    const jsonRes = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/codh-tensho%3ATE00039/export?format=json'));
    expect(jsonRes!.status).toBe(200);
    expect(jsonRes!.headers.get('content-disposition')).toBe('attachment; filename="codh-tensho_TE00039-index.json"');
    expect(jsonRes!.headers.get('access-control-allow-origin')).toBe('*');
    const body = await jsonRes!.json() as any;
    expect(body.book).toMatchObject({
      id: 'codh-tensho:TE00039', title: '說文解字', licence: 'PD', attribution: '京都大学人文科学研究所', page_count: 2, box_count: 2,
    });
    // Page 2 sorts before page 20; unlabelled crop is kept (寧濫毋缺); page 20 takes live redrawn box (11,22,33,44) and grapheme head '說'.
    expect(body.items).toEqual([
      {
        id: publicId(cropId(201, 0)), char: '', head: '', code_point: '',
        page_id: 'codh-tensho:TE00039:p0002', page_number: 2, line_id: 'l2',
        box: { x: 5, y: 6, w: 7, h: 8 }, state: 'pending', image: '/atlas/media/p2.webp',
        page_image: 'https://example.org/iiif/p2/full/3000,/0/default.jpg', page_width: 4000, page_height: 3000, context_image: '',
      },
      {
        id: publicId(cropId(200, 0)), char: '説', head: '說', code_point: 'U+8AAC',
        page_id: 'codh-tensho:TE00039:p0020', page_number: 20, line_id: 'l20',
        box: { x: 11, y: 22, w: 33, h: 44 }, state: 'confirmed', image: '/atlas/media/p20.webp',
        page_image: '/atlas/media/2222222222222222222222222222222222222222222222222222222222222222.webp',
        page_width: 2400, page_height: 2000, context_image: '',
      },
    ]);

    const tsvRes = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/codh-tensho%3ATE00039/export'));
    expect(tsvRes!.status).toBe(200);
    expect(tsvRes!.headers.get('content-type')).toContain('text/tab-separated-values');
    expect(tsvRes!.headers.get('content-disposition')).toBe('attachment; filename="codh-tensho_TE00039-index.tsv"');
    const lines = (await tsvRes!.text()).replace(/\n$/, '').split('\n');
    expect(lines[0]).toBe('id\tchar\thead\tcode_point\tbook\tpage_id\tpage_number\tline_id\tx\ty\tw\th\tstate\timage\tpage_image\tpage_width\tpage_height\tcontext_image');
    expect(lines).toHaveLength(3);
    expect(lines[2]).toContain('\t説\t說\tU+8AAC\tcodh-tensho:TE00039\tcodh-tensho:TE00039:p0020\t20\tl20\t11\t22\t33\t44\tconfirmed\t/atlas/media/p20.webp\t/atlas/media/2222222222222222222222222222222222222222222222222222222222222222.webp\t2400\t2000\t');
  });

  it('exports a corpus-only dictionary book by resolving coalesced pack records in page order without per-record cache lookups', async () => {
    const before = (globalThis as any).caches;
    const matchedUrls: string[] = [];
    (globalThis as any).caches = {
      default: {
        match: async (req: Request) => { matchedUrls.push(req.url); return undefined; },
        put: async () => {},
      },
    };
    try {
      const { env } = setupExport();
      const res = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/guangyun-chongxiu%3A1/export?format=json'));
      expect(res!.status).toBe(200);
      const body = await res!.json() as any;
      expect(body.book).toMatchObject({ id: 'guangyun-chongxiu:1', title: '廣韻卷一', page_count: 2, box_count: 2 });
      expect(body.items.map((item: any) => ({ char: item.char, page_id: item.page_id, page_number: item.page_number, box: item.box }))).toEqual([
        { char: '', page_id: 'guangyun-chongxiu:5', page_number: 5, box: { x: 10, y: 20, w: 30, h: 40 } },
        { char: '東', page_id: 'guangyun-chongxiu:12', page_number: 12, box: { x: 100, y: 200, w: 50, h: 60 } },
      ]);
      expect(matchedUrls.some(u => u.includes('/_records/'))).toBe(false);
    } finally {
      (globalThis as any).caches = before;
    }
  });

  it('rejects unsupported export formats with 422 and missing books with 404', async () => {
    const { env } = setupExport();
    await expect(booksRoute(env, new URL('https://glyphatlas.org/atlas/books/guangyun-chongxiu%3A1/export?format=xml')))
      .rejects.toMatchObject({ status: 422 });
    await expect(booksRoute(env, new URL('https://glyphatlas.org/atlas/books/no-such-book/export')))
      .rejects.toMatchObject({ status: 404 });
  });

  it('uses the crop_book index without table scan or temp B-tree', () => {
    const { db } = setupExport();
    const plan = db.query(`EXPLAIN QUERY PLAN ${bookExportCropsQuery()}`).all(1) as { detail: string }[];
    const text = plan.map(row => row.detail).join('\n');
    expect(text).toMatch(/USING (?:COVERING )?INDEX crop_book/);
    expect(text).not.toContain('SCAN c');
    expect(text).not.toContain('USE TEMP B-TREE');
    // Prove the test guards the book indexes: dropping them on a fresh DB must fall back to a table scan.
    const fresh = setupExport().db;
    fresh.exec('DROP INDEX IF EXISTS crop_book; DROP INDEX IF EXISTS crop_book_style;');
    const withoutIndex = (fresh.query(`EXPLAIN QUERY PLAN ${bookExportCropsQuery()}`).all(1) as { detail: string }[])
      .map(row => row.detail).join('\n');
    expect(withoutIndex).toContain('SCAN c');
  });

  it('uses covering index pages_book for book-scoped page lookups and counts', () => {
    const { db } = setupExport();
    const explain = (sql: string, ...args: unknown[]) =>
      (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...(args as any[])) as { detail: string }[])
        .map(row => row.detail).join('\n');

    const exportPlan = explain('SELECT id,key,rev FROM pages WHERE book=?', 1);
    expect(exportPlan).toContain('USING COVERING INDEX pages_book');
    expect(exportPlan).not.toContain('SCAN pages');

    const bookPlan = explain("SELECT id,key FROM pages WHERE book=? AND substr(key,1,7)<>'corpus:'", 1);
    expect(bookPlan).toContain('USING COVERING INDEX pages_book');
    expect(bookPlan).not.toContain('SCAN pages');

    const countPlan = explain("SELECT book,count(*) AS n,sum(substr(key,1,7)='corpus:') AS corpus FROM pages GROUP BY book");
    expect(countPlan).toContain('USING COVERING INDEX pages_book');
    expect(countPlan).not.toContain('USE TEMP B-TREE');
  });

  it('compares line_id naturally and applies saved page_order overrides in book export', async () => {
    expect(compareNatural('c2', 'c10')).toBeLessThan(0);
    expect(compareNatural('L2', 'L10')).toBeLessThan(0);
    expect(compareNatural('p1:c2', 'p1:c10')).toBeLessThan(0);

    const { db, env } = setupExport();
    // Add a second crop on page 200 (slot 1) and override the page's reading order so slot 1 precedes slot 0.
    db.exec(`UPDATE pages SET rev=2 WHERE id=200; INSERT INTO crops(id,kind,book,char,state,quiz,shuffle) VALUES(${cropId(200, 1)},0,1,2,1,1,5);`);
    const p200 = (env as any).MEDIA;
    const origGet = p200.get;
    const updatedBundle = gzipSync(JSON.stringify({
      key: 'codh-tensho:TE00039:p0020', book: 1, rev: 2,
      page: {
        id: 'codh-tensho:TE00039:p0020', page_number: 20, width: 2400, height: 2000,
        crops: ['te:20:0', 'te:20:1'],
      },
      crops: [
        { slot: 0, id: 'te:20:0', label: '甲', line_id: 'c1', box: { x: 100, y: 10, w: 30, h: 30 }, image: '/atlas/media/p20a.webp' },
        { slot: 1, id: 'te:20:1', label: '乙', line_id: 'c2', box: { x: 50, y: 10, w: 30, h: 30 }, image: '/atlas/media/p20b.webp' },
      ],
    }));
    p200.get = async (key: string, opts?: any) => key === 'v3/pages/200-2.json.gz'
      ? { body: new Response(updatedBundle).body, arrayBuffer: async () => new Uint8Array(updatedBundle).buffer }
      : origGet(key, opts);

    db.exec(`INSERT INTO page_order(page_key,document_id,crop_ids,actor,user,revision,updated_at)
      VALUES('codh-tensho:TE00039:p0020','codh-tensho:TE00039','${JSON.stringify([publicId(cropId(200, 1)), publicId(cropId(200, 0))])}',1,'u1',1,1700000000000)`);

    const res = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/codh-tensho%3ATE00039/export?format=json'));
    const body = await res!.json() as any;
    const page20 = body.items.filter((it: any) => it.page_number === 20);
    expect(page20.map((it: any) => it.id)).toEqual([publicId(cropId(200, 1)), publicId(cropId(200, 0))]);
    expect(page20.map((it: any) => it.line_id)).toEqual(['c2', 'c1']);
  });

  it('narrows book export edge cache key to gen:import:event:decision and caches across submission/undo/ledger writes', async () => {
    expect(exportVersion('1:2:3:4:5:6:7:0')).toBe('1:2:3:7');
    expect(exportVersion('1:2:3:99:88:77:7:9')).toBe('1:2:3:7');
    expect(exportVersion('1:2:3:4:5:6:8:0')).toBe('1:2:3:8');
    expect(exportVersion('custom-key')).toBe('custom-key');

    const { db, env } = setupExport();
    const edgeStore = new Map<string, Response>();
    const prevCaches = (globalThis as any).caches;
    let d1Batches = 0;
    const baseBatch = env.ATLAS.batch.bind(env.ATLAS);
    const countedEnv = {
      ...env,
      ATLAS: {
        ...env.ATLAS,
        batch: async (list: any[]) => { d1Batches++; return baseBatch(list); },
      },
    } as unknown as Env;
    (globalThis as any).caches = {
      default: {
        match: async (req: Request) => edgeStore.get(req.url)?.clone(),
        put: async (req: Request, res: Response) => { edgeStore.set(req.url, res.clone()); },
      },
    };
    try {
      const url = new URL('https://glyphatlas.org/atlas/books/codh-tensho%3ATE00039/export?format=json');
      const r1 = await booksRoute(countedEnv, url);
      expect(r1?.status).toBe(200);
      // The site's adapter may not keep it under its bare address; the browser still gets its hour.
      expect(r1?.headers.get('cache-control')).toBe('no-store');
      expect(toBrowser(r1!).headers.get('cache-control')).toBe('public, max-age=3600');
      expect(d1Batches).toBe(1);

      // Ledger, submission, and undo writes must NOT bust the book export edge cache.
      db.exec(`INSERT INTO ledger_submissions VALUES('ls1','u','{}','{}','2026-12-10T00:00:00Z');
        INSERT INTO site(key,value) VALUES('undos','1') ON CONFLICT(key) DO UPDATE SET value='2';`);
      const r2 = await booksRoute(countedEnv, url);
      expect(r2?.status).toBe(200);
      expect(d1Batches).toBe(1);

      // A form decision DOES invalidate the book export edge cache.
      db.exec(`INSERT INTO form_decisions(id,at,actor,kind,family,revision,units,crops,note) VALUES('fd1','2026-12-10T00:00:00Z','u','k','f','r','[]','[]','')`);
      const r3 = await booksRoute(countedEnv, url);
      expect(r3?.status).toBe(200);
      expect(d1Batches).toBe(2);
    } finally {
      (globalThis as any).caches = prevCaches;
    }
  });
});

describe('book triage', () => {
  it('uses indexed plans without temp B-trees for triage crops and family lookups', () => {
    const db = new Database(':memory:');
    const migrations = new URL('../../migrations-atlas/', import.meta.url);
    for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort())
      db.exec(readFileSync(new URL(file, migrations), 'utf8'));

    for (const g of ['', 'has', 'none'] as const) {
      const cropsPlan = (db.query(`EXPLAIN QUERY PLAN ${bookTriageCropsQuery(g)}`).all(1) as { detail: string }[])
        .map(r => r.detail).join(' | ');
      expect(cropsPlan).toMatch(/SEARCH c USING (?:COVERING )?INDEX crop_book/);
      expect(cropsPlan).not.toContain('TEMP B-TREE');
      expect(cropsPlan).not.toMatch(/SCAN c\b(?! USING)/);
    }

    const famPlan = (db.query(`EXPLAIN QUERY PLAN ${triageFamiliesQuery()}`).all('[1,2]') as { detail: string }[])
      .map(r => r.detail).join(' | ');
    expect(famPlan).toContain('USING INDEX grapheme_head');
    expect(famPlan).not.toContain('TEMP B-TREE');
    db.close();
  });

  it('sorts pending crops by label frequency, held suspect score, and reading order with families', async () => {
    const db = new Database(':memory:');
    const migrations = new URL('../../migrations-atlas/', import.meta.url);
    for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort())
      db.exec(readFileSync(new URL(file, migrations), 'utf8'));
    db.exec(`INSERT INTO books(id,key,title) VALUES(1,'hk:triage','Triage Book');
      INSERT INTO pages(id,key,book,rev) VALUES(300,'hk:triage:2',1,1),(301,'hk:triage:10',1,1);
      INSERT INTO graphemes(id,text,head) VALUES(1,'王',1),(2,'玉',1),(3,'一',3);
      INSERT INTO codes(field,code,key) VALUES('state',0,'pending'),('state',1,'checked');`);
    const c1 = cropId(300, 0), c2 = cropId(300, 1), c3 = cropId(301, 0), c4 = cropId(301, 1);
    db.exec(`INSERT INTO crops(id,kind,book,char,state,quiz,shuffle) VALUES
      (${c1},0,1,3,0,1,${c1}),
      (${c2},0,1,1,0,1,${c2}),
      (${c3},0,1,1,0,1,${c3}),
      (${c4},0,1,1,1,1,${c4});`);
    db.exec(`INSERT INTO suspects(crop,p,reads_as,label,box,basis) VALUES
      (${c1},0.92,NULL,'一','{"x":0,"y":0,"w":1,"h":1}','cut'),
      (${c2},0.65,NULL,'王','{"x":0,"y":0,"w":1,"h":1}','cut'),
      (${c3},0.99,NULL,'王','{"x":0,"y":0,"w":1,"h":1}','cut');
      INSERT INTO reviews(crop,gen,at,char,state,x,y,w,h) VALUES(${c3},1,0,1,0,2,2,3,3);`);

    const makeBundle = (pageKey: string, slots: [number, string][]) => gzipSync(JSON.stringify({
      key: pageKey, book: 1, rev: 1,
      page: { id: pageKey, book: 'hk:triage', title: 'Triage Book', width: 1000, height: 1500 },
      crops: slots.map(([slot, ch]) => ({
        slot, id: `${pageKey}:${slot}`, character: ch, label: ch, image: `/atlas/media/${'a'.repeat(64)}.webp`,
        box: { x: 0, y: 0, w: 1, h: 1 },
      })),
    }));
    const objects = new Map<string, Uint8Array>([
      [bundleKey(300, 1), makeBundle('hk:triage:2', [[0, '一'], [1, '王']])],
      [bundleKey(301, 1), makeBundle('hk:triage:10', [[0, '王'], [1, '王']])],
    ]);
    const env = {
      ATLAS: d1(db),
      MEDIA: { get: async (key: string) => { const bytes = objects.get(key); return bytes ? { body: new Response(bytes).body } : null; } },
    } as unknown as Env;

    // Label sort: 王 (2 pending) before 一 (1 pending); checked c4 excluded.
    const byLabel = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Atriage/triage?sort=label'));
    expect(byLabel?.status).toBe(200);
    expect(byLabel?.headers.get('cache-control')).toBe('no-store');
    expect(byLabel?.headers.get('x-robots-tag')).toBe('noindex');
    const labelBody = await byLabel!.json() as any;
    expect(labelBody.total).toBe(3);
    expect(labelBody.suspect_count).toBe(2); // c3 has a pending redrawn box so its cut doubt is hidden
    expect(labelBody.items.map((i: any) => i.id)).toEqual([publicId(c2), publicId(c3), publicId(c1)]);
    expect(labelBody.families['王']).toEqual(['王', '玉']);
    expect(labelBody.families['一']).toBeUndefined();

    // Suspect sort: c1 (0.92) > c2 (0.65) > c3 (hidden pending redraw).
    const bySuspect = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Atriage/triage?sort=suspect'));
    const suspectBody = await bySuspect!.json() as any;
    expect(suspectBody.items.map((i: any) => i.id)).toEqual([publicId(c1), publicId(c2), publicId(c3)]);
    expect(suspectBody.items[0].suspect).toEqual({ p: 0.92, reads_as: null, basis: 'cut' });
    expect(suspectBody.items[1].suspect).toEqual({ p: 0.65, reads_as: null, basis: 'cut' });
    expect(suspectBody.items[2].suspect).toBeNull();

    // Reading sort: p.2 (c1, c2) before p.10 (c3).
    const byReading = await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Atriage/triage?sort=reading'));
    const readingBody = await byReading!.json() as any;
    expect(readingBody.items.map((i: any) => i.id)).toEqual([publicId(c1), publicId(c2), publicId(c3)]);
    expect(readingBody.items.map((i: any) => i.page_number)).toEqual([2, 2, 10]);

    // Validation & bounds
    await expect(booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Atriage/triage?sort=bad'))).rejects.toMatchObject({ status: 422 });
    await expect(booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Atriage/triage?g=unknown'))).rejects.toMatchObject({ status: 422 });
    await expect(booksRoute(env, new URL(`https://glyphatlas.org/atlas/books/hk%3Atriage/triage?offset=${TRIAGE_MAX_CROPS + 1}`))).rejects.toMatchObject({ status: 404 });
    db.close();
  });

  it('filters pending triage crops by OCR grapheme recognition (g=has / g=none) and reports counts', async () => {
    const db = new Database(':memory:');
    const migrations = new URL('../../migrations-atlas/', import.meta.url);
    for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort())
      db.exec(readFileSync(new URL(file, migrations), 'utf8'));
    db.exec(`INSERT INTO books(id,key,title) VALUES(1,'hk:ocr','OCR Book');
      INSERT INTO pages(id,key,book,rev) VALUES(400,'hk:ocr:1',1,1);
      INSERT INTO graphemes(id,text,head) VALUES(1,'殺',1);
      INSERT INTO codes(field,code,key) VALUES('state',0,'pending'),('state',1,'checked');`);
    const c1 = cropId(400, 0), c2 = cropId(400, 1), c3 = cropId(400, 2), c4 = cropId(400, 3);
    db.exec(`INSERT INTO crops(id,kind,book,char,state,quiz,shuffle) VALUES
      (${c1},0,1,1,0,1,${c1}),
      (${c2},0,1,NULL,0,1,${c2}),
      (${c3},0,1,NULL,0,1,${c3}),
      (${c4},0,1,NULL,1,1,${c4});`);
    const b = gzipSync(JSON.stringify({
      key: 'hk:ocr:1', book: 1, rev: 1,
      page: { id: 'hk:ocr:1', book: 'hk:ocr', title: 'OCR Book', width: 1000, height: 1500 },
      crops: [
        { slot: 0, id: 'hk:ocr:1:0', character: '殺', label: '殺', image: `/atlas/media/${'a'.repeat(64)}.webp`, box: { x: 0, y: 0, w: 1, h: 1 } },
        { slot: 1, id: 'hk:ocr:1:1', character: null, label: null, image: `/atlas/media/${'b'.repeat(64)}.webp`, box: { x: 0, y: 2, w: 1, h: 1 } },
        { slot: 2, id: 'hk:ocr:1:2', character: null, label: null, image: `/atlas/media/${'c'.repeat(64)}.webp`, box: { x: 0, y: 4, w: 1, h: 1 } },
        { slot: 3, id: 'hk:ocr:1:3', character: null, label: null, image: `/atlas/media/${'d'.repeat(64)}.webp`, box: { x: 0, y: 6, w: 1, h: 1 } },
      ],
    }));
    const env = {
      ATLAS: d1(db),
      MEDIA: { get: async (key: string) => (key === bundleKey(400, 1) ? { body: new Response(b).body } : null) },
    } as unknown as Env;

    const allRes = await (await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Aocr/triage')))!.json() as any;
    expect(allRes.g).toBeNull();
    expect(allRes.total).toBe(3);
    expect(allRes.recognised_count).toBe(1);
    expect(allRes.unrecognised_count).toBe(2);

    const hasRes = await (await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Aocr/triage?g=has')))!.json() as any;
    expect(hasRes.g).toBe('has');
    expect(hasRes.total).toBe(1);
    expect(hasRes.recognised_count).toBe(1);
    expect(hasRes.unrecognised_count).toBe(2);
    expect(hasRes.items.map((i: any) => i.id)).toEqual([publicId(c1)]);

    const noneRes = await (await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Aocr/triage?g=none')))!.json() as any;
    expect(noneRes.g).toBe('none');
    expect(noneRes.total).toBe(2);
    expect(noneRes.recognised_count).toBe(1);
    expect(noneRes.unrecognised_count).toBe(2);
    expect(noneRes.items.map((i: any) => i.id)).toEqual([publicId(c2), publicId(c3)]);

    db.close();
  });

  it('re-queries with SQL grapheme predicate when a book exceeds TRIAGE_MAX_CROPS', async () => {
    const db = new Database(':memory:');
    const migrations = new URL('../../migrations-atlas/', import.meta.url);
    for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort())
      db.exec(readFileSync(new URL(file, migrations), 'utf8'));
    db.exec(`INSERT INTO books(id,key,title) VALUES(1,'hk:huge','Huge Book');
      INSERT INTO pages(id,key,book,rev) VALUES(500,'hk:huge:1',1,1);
      INSERT INTO codes(field,code,key) VALUES('state',0,'pending');`);
    const unrecognisedId = cropId(500, 0);
    db.exec(`INSERT INTO crops(id,kind,book,char,state,quiz,shuffle) VALUES(${unrecognisedId},0,1,NULL,0,1,${unrecognisedId});`);
    const firstBatchRows = Array.from({ length: TRIAGE_MAX_CROPS + 1 }, (_, i) => ({
      id: i < TRIAGE_MAX_CROPS ? cropId(501 + Math.floor(i / 100), i % 100) : unrecognisedId,
      char: i < TRIAGE_MAX_CROPS ? 1 : null,
      label: i < TRIAGE_MAX_CROPS ? '一' : null,
      head: i < TRIAGE_MAX_CROPS ? 1 : null,
      sp: null, slabel: null, sbox: null, sbasis: null, rx: null,
    }));
    const b = gzipSync(JSON.stringify({
      key: 'hk:huge:1', book: 1, rev: 1,
      page: { id: 'hk:huge:1', book: 'hk:huge', title: 'Huge Book', width: 1000, height: 1500 },
      crops: [{ slot: 0, id: 'hk:huge:1:tail', character: null, label: null, image: `/atlas/media/${'e'.repeat(64)}.webp`, box: { x: 0, y: 0, w: 1, h: 1 } }],
    }));
    const base = d1(db);
    let batchCalls = 0;
    const env = {
      ATLAS: {
        prepare: base.prepare,
        batch: async (list: any[]) => {
          if (batchCalls++ === 0) {
            return [{ results: [{ id: 500, key: 'hk:huge:1', rev: 1 }], meta: { changes: 0 } }, { results: firstBatchRows, meta: { changes: 0 } }];
          }
          return base.batch(list);
        },
      },
      MEDIA: { get: async (key: string) => (key === bundleKey(500, 1) ? { body: new Response(b).body } : null) },
    } as unknown as Env;

    const res = await (await booksRoute(env, new URL('https://glyphatlas.org/atlas/books/hk%3Ahuge/triage?g=none')))!.json() as any;
    expect(res.truncated).toBe(true);
    expect(res.total).toBe(1);
    expect(res.unrecognised_count).toBe(1);
    expect(res.items.map((i: any) => i.id)).toEqual([publicId(unrecognisedId)]);
    db.close();
  });
});
