import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { bundleKey, cropId, publicId } from '../atlas3';
import { d1 } from '../forms.test';
import { unknownCounts, unknownCountQuery, unknownListing, unknownPageQuery, UNKNOWN_LAYERS } from './unknown';

const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });
(globalThis as any).caches = { default: { match: async () => undefined, put: async () => {} } };

const PAGE = 24000, BOOK = 1;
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
// A disputed slot keeps no members on the current row: its standing claims hold them.
const disputed = (crop: number, predicate: string, object: string | null, value: string | null) => {
  const member = { assertion: `${predicate}-${crop}`, object, value, confidence: null, confidence_scheme: null };
  return { subject: publicId(crop), predicate, scope: '', slot: '', crop, cut: 0, status: 'disputed', object: null, value: null,
    members: '[]', supporting: json([member.assertion]),
    claims: json([{ claim: `${predicate}-${crop}-claim`, asserted_by: 'reader', at: 0, accepts: 0, rejects: 0, standing: true, members: [member] }]),
    resolver: 'ledger-r1', at: '2026-01-01T00:00:00.000Z' };
};

function setup() {
  const db = new Database(':memory:');
  databases.push(db);
  const migrations = new URL('../../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(name => name.endsWith('.sql')).sort())
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  db.exec(`INSERT INTO codes VALUES('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),('state',3,'seen'),('state',4,'hard'),
      ('style',0,'cursive'),('category',3,'kana');
    INSERT INTO books(id,key,title) VALUES(${BOOK},'hk:a','Book A');
    INSERT INTO graphemes(id,text,head) VALUES(1,'あ',1);
    INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${PAGE},'hk:a:1',${BOOK},1,20);
    INSERT INTO generation(id,gen) VALUES(0,1);
    INSERT INTO site VALUES('collection','{"crops":12}'),('review_epoch','3');
    INSERT INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES('st:x','⿰口口','ids','v1','p1','test','now');`);
  const ids = Array.from({ length: 14 }, (_, slot) => cropId(PAGE, slot));
  const insert = db.prepare('INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision,flags) VALUES(?,?,?,?,?,?,0,0,1,?,0,0,0)');
  for (const [slot, id] of ids.entries()) insert.run(id, 0, BOOK, 1, 2, 3, id);
  // Slots 7 and 9 wait for a box from the review, so their effective cut is 1.
  db.exec(`INSERT INTO reviews(crop,gen,at,state,x,y,w,h) VALUES(${ids[7]},1,0,0,1,0,1,1),(${ids[9]},1,0,0,1,0,1,1);
    UPDATE crops SET quiz=0 WHERE id=${ids[12]}; UPDATE crops SET state=1 WHERE id=${ids[13]};`);
  const objects = new Map<string, Uint8Array>([
    ['v3/pub/p/facets.json.gz', gzipSync(JSON.stringify({ pub: 'p', cells: [], chars: {} }))],
    [bundleKey(PAGE, 1), gzipSync(JSON.stringify({ key: 'hk:a:1', book: BOOK, rev: 1, page: null,
      crops: ids.map((_, slot) => ({ slot, id: `hk:a${slot}`, label: 'あ', image: `/atlas/media/a${slot}.webp`, box: { x: slot, y: 0, w: 1, h: 1 } })) }))],
  ]);
  const bucket = { get: async (key: string) => objects.has(key) ? { body: new Response(objects.get(key)).body! } : null };
  const env = { ATLAS: d1(db), MEDIA: bucket, CATALOGUE_LAG: '0' } as unknown as Env;
  const insertClaim = (_crop: number, value: ReturnType<typeof claim>) => db.prepare(`INSERT INTO current_claims
    (subject,predicate,scope,slot,crop,cut,status,object,value,members,supporting,claims,resolver,at)
    VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)`).run(value.subject, value.predicate, value.scope, value.slot, value.crop, value.cut,
      value.status, value.object, value.value, value.members, value.supporting, value.claims, value.resolver, value.at);
  // 0: grapheme unknown; 1: structure unknown; 2: structure only; 3: form unresolved; 4: complete;
  // 5: disputed grapheme; 6: structure unknown but a named form; 7: stale cut; 8: unreadable form;
  // 9: form on the effective cut; 10: structure unknown but a disputed named form; 11: complete;
  // 12: withheld form unresolved; 13: checked form unresolved.
  insertClaim(ids[0], claim(ids[0], 'has_grapheme', { stateValue: 'unresolved' }));
  insertClaim(ids[1], claim(ids[1], 'built_as', { stateValue: 'unresolved' }));
  insertClaim(ids[2], claim(ids[2], 'built_as', { object: 'st:x' }));
  insertClaim(ids[3], claim(ids[3], 'has_form', { stateValue: 'unresolved' }));
  insertClaim(ids[4], claim(ids[4], 'built_as', { object: 'st:x' }));
  insertClaim(ids[4], claim(ids[4], 'has_form', { object: 'fm:y' }));
  insertClaim(ids[5], disputed(ids[5], 'has_grapheme', null, 'unresolved'));
  insertClaim(ids[6], claim(ids[6], 'built_as', { stateValue: 'unresolved' }));
  insertClaim(ids[6], claim(ids[6], 'has_form', { object: 'fm:y' }));
  insertClaim(ids[7], claim(ids[7], 'has_form', { stateValue: 'unreadable', cut: 0 }));
  insertClaim(ids[8], claim(ids[8], 'has_form', { stateValue: 'unreadable' }));
  insertClaim(ids[9], claim(ids[9], 'has_form', { stateValue: 'unresolved', cut: 1 }));
  insertClaim(ids[10], claim(ids[10], 'built_as', { stateValue: 'unresolved' }));
  insertClaim(ids[10], disputed(ids[10], 'has_form', 'fm:y', null));
  insertClaim(ids[12], claim(ids[12], 'has_form', { stateValue: 'unresolved' }));
  insertClaim(ids[13], claim(ids[13], 'has_form', { stateValue: 'unresolved' }));
  return { db, env, ids };
}

describe('unknown-state listings', () => {
  it('counts each layer from its standing claims, including withheld and reviewed crops', async () => {
    const { env } = setup();
    expect(await unknownCounts(env)).toEqual({ grapheme: 1, structure: 1, form: 6 });
  });

  it('caches unknown counts in caches.default keyed by catalogueVersion', async () => {
    const { env } = setup();
    const edge = new Map<string, Response>();
    const prevCaches = (globalThis as any).caches;
    (globalThis as any).caches = {
      default: {
        match: async (req: Request) => edge.get(req.url)?.clone(),
        put: async (req: Request, res: Response) => { edge.set(req.url, res.clone()); },
      },
    };
    const waits: Promise<unknown>[] = [];
    const testCtx = { waitUntil: (p: Promise<unknown>) => waits.push(p) } as unknown as ExecutionContext;
    try {
      const first = await unknownCounts(env, testCtx, 'https://glyphatlas.org');
      await Promise.all(waits);
      expect(first).toEqual({ grapheme: 1, structure: 1, form: 6 });
      expect([...edge.keys()].some(u => u.startsWith('https://glyphatlas.org/_unknown_counts?v='))).toBe(true);
      // Second call serves from edge cache without running count queries.
      let countQueries = 0;
      const origPrepare = env.ATLAS.prepare.bind(env.ATLAS);
      const wrappedEnv = {
        ...env,
        ATLAS: {
          ...env.ATLAS,
          prepare: (sql: string) => {
            if (sql.includes('count(DISTINCT c.crop)')) countQueries++;
            return origPrepare(sql);
          },
        },
      } as unknown as Env;
      const second = await unknownCounts(wrappedEnv, testCtx, 'https://glyphatlas.org');
      expect(second).toEqual(first);
      expect(countQueries).toBe(0);
    } finally {
      (globalThis as any).caches = prevCaches;
    }
  });

  it('lists its crops on the effective cut with the claims attached and a cursor per page', async () => {
    const { env, ids } = setup();
    const grapheme = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=grapheme'));
    expect(grapheme).toMatchObject({ unknown: 'grapheme', total: 1, next: null, has_more: false, listed_state: 'all', withheld_count: 0 });
    expect(grapheme.items.map((item: any) => item.id)).toEqual([publicId(ids[0])]);
    expect(grapheme.items[0]).toMatchObject({ grapheme_claim: { values: [{ state: 'unresolved' }] }, form: null, structure: null });
    // A named or disputed form overrides an unknown structure, and a disputed grapheme is not standing.
    const structure = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=structure'));
    expect(structure.items.map((item: any) => item.id)).toEqual([publicId(ids[1])]);
    expect(structure.items[0].structure.values[0]).toMatchObject({ state: 'unresolved' });
    const first = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&limit=2'));
    expect(first).toMatchObject({ total: 5, available: 5, next: '2', has_more: true, listed_state: 'all', withheld_count: 1 });
    expect(first.items.map((item: any) => item.id)).toEqual([publicId(ids[2]), publicId(ids[3])]);
    expect(first.items[0].structure.values[0]).toMatchObject({ structure: 'st:x', label: '⿰口口' });
    const second = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&limit=2&cursor=2'));
    expect(second).toMatchObject({ total: 5, next: '4', has_more: true });
    expect(second.items.map((item: any) => item.id)).toEqual([publicId(ids[8]), publicId(ids[9])]);
    expect(second.items[1].form.values[0]).toMatchObject({ state: 'unresolved' });
    const last = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&limit=2&cursor=4'));
    expect(last).toMatchObject({ total: 5, next: null, has_more: false });
    expect(last.items.map((item: any) => item.id)).toEqual([publicId(ids[13])]);
  });

  it('applies the withheld and open-review filters and reports the crops they hide', async () => {
    const { env, ids } = setup();
    const withWithheld = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&withheld=show'));
    expect(withWithheld).toMatchObject({ total: 6, available: 6, withheld_count: null });
    expect(withWithheld.items.map((item: any) => item.id)).toContain(publicId(ids[12]));
    const open = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&state=open'));
    expect(open).toMatchObject({ total: 4, available: 5, reviewed_count: 1, withheld_count: 1, listed_state: 'open' });
    expect(open.items.map((item: any) => item.id)).toEqual([publicId(ids[2]), publicId(ids[3]), publicId(ids[8]), publicId(ids[9])]);
    const openWithheld = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&state=open&withheld=show'));
    expect(openWithheld).toMatchObject({ total: 5, available: 6, reviewed_count: 1, withheld_count: null });
  });

  it('refuses an unknown layer or cursor it cannot read', async () => {
    const { env } = setup();
    await expect(unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=other'))).rejects.toThrow('Invalid unknown layer.');
    await expect(unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&cursor=next'))).rejects.toThrow('Invalid cursor.');
  });

  it('scopes unknownListing and unknownCounts by document, group, style, q, and grapheme', async () => {
    const { db, env, ids } = setup();
    // Add a second book, a kanji category, a formal style crop, and a second grapheme.
    db.exec(`INSERT INTO codes VALUES('category',1,'kanji'),('style',4,'regular');
      INSERT INTO books(id,key,title) VALUES(2,'couvreur-1911:main','Couvreur');
      INSERT INTO graphemes(id,text,head) VALUES(2,'漢',2);`);
    // Move ids[2] (form layer) to book 2, kanji (1), formal style (4), char 2.
    db.exec(`UPDATE crops SET book=2, category=1, style=4, char=2 WHERE id=${ids[2]};`);
    // Move ids[1] (structure layer) to book 2 as well.
    db.exec(`UPDATE crops SET book=2 WHERE id=${ids[1]};`);

    // Document filter
    const docCounts = await unknownCounts(env, ctx, 'https://glyphatlas.org', new URL('https://glyphatlas.org/atlas/unknown/counts?document=couvreur-1911%3Amain'));
    expect(docCounts).toEqual({ grapheme: 0, structure: 1, form: 1 });
    const docList = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&document=couvreur-1911%3Amain'));
    expect(docList.total).toBe(1);
    expect(docList.items.map((item: any) => item.id)).toEqual([publicId(ids[2])]);

    // Group filter
    const kanjiCounts = await unknownCounts(env, ctx, 'https://glyphatlas.org', new URL('https://glyphatlas.org/atlas/unknown/counts?group=kanji'));
    expect(kanjiCounts).toEqual({ grapheme: 0, structure: 0, form: 1 });
    const notKanjiList = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&group=not:kanji'));
    expect(notKanjiList.items.map((item: any) => item.id)).not.toContain(publicId(ids[2]));

    // Style filter
    const formalList = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&style=formal'));
    expect(formalList.items.map((item: any) => item.id)).toEqual([publicId(ids[2])]);

    // Character search & grapheme filter
    const qList = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&q=%E6%BC%A2'));
    expect(qList.items.map((item: any) => item.id)).toEqual([publicId(ids[2])]);
    const gList = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&grapheme=U%2B6F22'));
    expect(gList.items.map((item: any) => item.id)).toEqual([publicId(ids[2])]);

    // Combined document + state=open + withheld=hide counts
    const openDocCounts = await unknownCounts(env, ctx, 'https://glyphatlas.org', new URL('https://glyphatlas.org/atlas/unknown/counts?document=hk%3Aa&state=open&withheld=hide'));
    expect(openDocCounts).toEqual({ grapheme: 1, structure: 0, form: 3 });

    // Unknown document matches nothing
    const emptyDoc = await unknownListing(env, ctx, new URL('https://x/atlas/unknown?layer=form&document=nonexistent'));
    expect(emptyDoc.total).toBe(0);
    expect(emptyDoc.items).toEqual([]);
  });

  it('keeps current_claims as the outer indexed table when filtered by book, category, style, and char', () => {
    const { db } = setup();
    const filtered = {
      withheld: false,
      open: true,
      books: new Set([1]),
      category: 3,
      styleIndices: [0],
      chars: new Set([1]),
    };
    for (const layer of UNKNOWN_LAYERS) {
      const countPlan = db.query(`EXPLAIN QUERY PLAN ${unknownCountQuery(layer, filtered)}`).all(1, 3, 0, 1) as { detail: string }[];
      const pagePlan = db.query(`EXPLAIN QUERY PLAN ${unknownPageQuery(layer, filtered)}`).all(1, 3, 0, 1, 60, 0) as { detail: string }[];
      for (const plan of [countPlan, pagePlan]) {
        const details = plan.map(r => r.detail);
        expect(details.some(d => d.includes('SCAN crops') || d.includes('SCAN k'))).toBe(false);
        expect(details.some(d => d.includes('SEARCH k USING INTEGER PRIMARY KEY'))).toBe(true);
        expect(details.some(d => d.includes('USING INDEX current_claim_state') || d.includes('USING INDEX current_claim_object'))).toBe(true);
      }
    }
  });
});
