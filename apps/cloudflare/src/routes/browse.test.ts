import { readdirSync, readFileSync } from 'node:fs';
import { cropSlotsQuery } from '../cropPanels';
import { afterEach, beforeEach, describe, expect, it, setSystemTime } from 'bun:test';
import { bundle, bundleKey, cropId, cropOf, publicId } from '../atlas3';
import { allBooksMetaQuery, bookMeta, bookMetaQuery, charsQuery, deltasVersion, tallyDeltas, tallyDeltasQuery } from '../atlas3Answers';
import { allDatingQuery, corpusFormsQuery, datingOf, datingQuery, marksQuery, reviewedQuery } from '../atlas3Listing';
import { REVIEWED_IN_INSPECTOR, STYLE_GROUP_EXPR, bookAllCropsQuery, bookCharCropsQuery, bookDatesQuery, bookPagesQuery, booksQuery, codeCursorOf, codeGroupQuery, codeOrder, codeOrderKept, codePage, corpusPageCropsQuery, pageCropsRangeQuery, workCharsQuery, cursorOf, cursorText, dateStats, doubtedQuery, flaggedQuery, byCodePoint, gallery, graphemeCounts, groupStats, page, type Stage,
  catalogue, familyQuery, graphemeQuery, health, keptFor, membersQuery, namedCharsQuery, othersSkipsQuery, ownSkipsQuery, publishedAt, ranges, sideQuery, siteValue, type Filter, bookGlyphsQuery, bookGlyphsStylesQuery, BOOK_ROWS } from './browse';
import { Timing } from '../timing';
import worker from '../index';
import { ctx, databases, every, get, gz, setup } from './browse.fixture.test';

// The Workers cache, as far as these routes use it.
const edge = new Map<string, Response>();
beforeEach(() => {
  edge.clear();
  (globalThis as any).caches = { default: {
    match: async (request: Request) => edge.get(request.url)?.clone(),
    put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
  } };
});
afterEach(() => { setSystemTime(); for (const db of databases.splice(0)) db.close(); });

describe('site values', () => {
  it('answer the publication time, the collection status and the corpus summary', async () => {
    const { env, objects, pub } = await setup();
    const now = 2e13 + Math.random() * 1e9;
    expect(await health(env, now)).toEqual({ ok: true, published_at: publishedAt(pub) });
    expect(publishedAt('20261019T130411Z')).toBe('2026-10-19T13:04:11+00:00');
    expect(await siteValue(env, 'collection')).toEqual({ crops: 18 });
    expect(await siteValue(env, 'corpus_index')).toEqual({ sources: 2 });
    expect(await siteValue(env, 'variant_sources')).toBeNull();
    objects.delete('v3/pointer.json');
    // An isolate holds the answer for five seconds.
    expect((await health(env, now + 4000)).published_at).toBe(publishedAt(pub));
    expect(await health(env, now + 6000)).toEqual({ ok: true, published_at: null });
  });

  it('caches settled siteValue reads in the isolate for CATALOGUE_LAG seconds and bypasses when lag is 0', async () => {
    const { env, db } = await setup();
    let reads = 0;
    const basePrepare = env.ATLAS.prepare.bind(env.ATLAS);
    const countedAtlas = {
      ...env.ATLAS,
      prepare: (sql: string) => {
        if (sql === 'SELECT value FROM site WHERE key=?') reads++;
        return basePrepare(sql);
      },
    } as unknown as D1Database;
    const cachedEnv = { ...env, ATLAS: countedAtlas, CATALOGUE_LAG: '60' } as Env;
    const freshEnv = { ...env, ATLAS: countedAtlas, CATALOGUE_LAG: '0' } as Env;

    const t0 = 1_700_000_000_000;
    expect(await siteValue(cachedEnv, 'collection', t0)).toEqual({ crops: 18 });
    expect(await siteValue(cachedEnv, 'variant_sources', t0)).toBeNull();
    expect(reads).toBe(2);

    // Within 60s, both present and missing (null) values come from isolate memory (0 D1 reads).
    db.exec(`UPDATE site SET value='{"crops":99}' WHERE key='collection'; INSERT INTO site(key,value) VALUES('variant_sources','{"a":"b"}')`);
    expect(await siteValue(cachedEnv, 'collection', t0 + 30_000)).toEqual({ crops: 18 });
    expect(await siteValue(cachedEnv, 'variant_sources', t0 + 30_000)).toBeNull();
    expect(reads).toBe(2);

    // A writer (CATALOGUE_LAG=0) reads fresh from D1.
    expect(await siteValue(freshEnv, 'collection', t0 + 30_000)).toEqual({ crops: 99 });
    expect(reads).toBe(3);

    // After 60s, cachedEnv refreshes from D1.
    expect(await siteValue(cachedEnv, 'collection', t0 + 60_000)).toEqual({ crops: 99 });
    expect(await siteValue(cachedEnv, 'variant_sources', t0 + 60_000)).toEqual({ a: 'b' });
    expect(reads).toBe(5);
  });

  it('edge-caches and isolate-caches full bookMeta per publication and bypasses cache at CATALOGUE_LAG=0', async () => {
    const { env, db, pub } = await setup();
    let fullReads = 0;
    const partialReads: number[][] = [];
    const basePrepare = env.ATLAS.prepare.bind(env.ATLAS);
    const wrapAtlas = () => ({
      ...env.ATLAS,
      prepare: (sql: string) => {
        const stmt = basePrepare(sql);
        if (sql === allBooksMetaQuery()) {
          fullReads++;
          return stmt;
        }
        if (sql !== bookMetaQuery()) return stmt;
        return {
          ...stmt,
          bind: (...args: unknown[]) => {
            partialReads.push(JSON.parse(String(args[0])));
            return stmt.bind(...args);
          },
        };
      },
    }) as unknown as D1Database;
    const cachedEnv = { ...env, ATLAS: wrapAtlas(), CATALOGUE_LAG: '60' } as Env;
    const coldIsolateEnv = { ...env, ATLAS: wrapAtlas(), CATALOGUE_LAG: '60' } as Env;
    const freshEnv = { ...env, ATLAS: wrapAtlas(), CATALOGUE_LAG: '0' } as Env;

    const first = await bookMeta(cachedEnv, [1, 2], pub);
    expect([...first.keys()].sort()).toEqual([1, 2]);
    expect(fullReads).toBe(1);
    expect(partialReads).toEqual([]);

    // Repeat call in the same isolate makes 0 D1 reads, even for another ID subset.
    const second = await bookMeta(cachedEnv, [1, 2, 3], pub);
    expect([...second.keys()].sort()).toEqual([1, 2, 3]);
    expect(second.get(1)?.key).toBe(first.get(1)?.key);
    expect(fullReads).toBe(1);

    // Cold isolate (distinct D1Database handle) hits the edge cache with 0 D1 reads.
    const fromEdge = await bookMeta(coldIsolateEnv, [2, 3], pub);
    expect([...fromEdge.keys()].sort()).toEqual([2, 3]);
    expect(fullReads).toBe(1);

    // A new publication misses both caches and reads fresh titles.
    db.exec(`UPDATE books SET title='Renamed' WHERE id=1`);
    const nextPub = await bookMeta(cachedEnv, [1], `${pub}-next`);
    expect(nextPub.get(1)?.title).toBe('Renamed');
    expect(fullReads).toBe(2);

    // CATALOGUE_LAG=0 bypasses both caches and runs the targeted ID query.
    await bookMeta(freshEnv, [1], `${pub}-next`);
    expect(fullReads).toBe(2);
    expect(partialReads).toEqual([[1]]);

    // Overlapping reads for an older and newer publication keep the newer title in isolate memory.
    let releaseStale!: () => void;
    const staleGate = new Promise<void>(resolve => { releaseStale = resolve; });
    const overlapEnv = {
      ...env,
      CATALOGUE_LAG: '60',
      ATLAS: {
        ...env.ATLAS,
        prepare: (sql: string) => {
          const stmt = basePrepare(sql);
          if (sql !== allBooksMetaQuery()) return stmt;
          const call = ++fullReads;
          return {
            ...stmt,
            all: async <T,>() => {
              if (call === 3) {
                const snap = await stmt.all<T>();
                await staleGate;
                return snap;
              }
              return stmt.all<T>();
            },
          };
        },
      } as unknown as D1Database,
    } as Env;
    const staleRead = bookMeta(overlapEnv, [1], `${pub}-overlap-1`);
    db.exec(`UPDATE books SET title='Newest' WHERE id=1`);
    const newerRead = await bookMeta(overlapEnv, [1], `${pub}-overlap-2`);
    expect(newerRead.get(1)?.title).toBe('Newest');
    releaseStale();
    await staleRead;
    const afterOverlap = await bookMeta(overlapEnv, [1], `${pub}-overlap-2`);
    expect(afterOverlap.get(1)?.title).toBe('Newest');
    expect(fullReads).toBe(4);
  });

  it('edge-caches and isolate-caches full datingOf per publication and bypasses cache at CATALOGUE_LAG=0', async () => {
    const { env, db, pub } = await setup();
    let fullReads = 0;
    const partialReads: string[][] = [];
    const basePrepare = env.ATLAS.prepare.bind(env.ATLAS);
    const wrapAtlas = () => ({
      ...env.ATLAS,
      prepare: (sql: string) => {
        const stmt = basePrepare(sql);
        if (sql === allDatingQuery()) {
          fullReads++;
          return stmt;
        }
        if (sql !== datingQuery()) return stmt;
        return {
          ...stmt,
          bind: (...args: unknown[]) => {
            partialReads.push(JSON.parse(String(args[0])));
            return stmt.bind(...args);
          },
        };
      },
    }) as unknown as D1Database;
    const cachedEnv = { ...env, ATLAS: wrapAtlas(), CATALOGUE_LAG: '60' } as Env;
    const coldIsolateEnv = { ...env, ATLAS: wrapAtlas(), CATALOGUE_LAG: '60' } as Env;
    const freshEnv = { ...env, ATLAS: wrapAtlas(), CATALOGUE_LAG: '0' } as Env;

    const first = await datingOf(cachedEnv, ['hk:a'], pub);
    expect(first.get('hk:a')?.witness?.start).toBeDefined();
    expect(fullReads).toBe(1);
    expect(partialReads).toEqual([]);

    // Repeat call in the same isolate makes 0 D1 reads even if the edge entry is cleared.
    const savedEdge = new Map(edge);
    edge.clear();
    const second = await datingOf(cachedEnv, ['hk:a', 'hk:b'], pub);
    expect(second.get('hk:a')).toEqual(first.get('hk:a'));
    expect(fullReads).toBe(1);
    for (const [k, v] of savedEdge) edge.set(k, v);

    // Cold isolate hits the edge cache with 0 D1 reads.
    const fromEdge = await datingOf(coldIsolateEnv, ['hk:a'], pub);
    expect(fromEdge.get('hk:a')).toEqual(first.get('hk:a'));
    expect(fullReads).toBe(1);

    // Malformed edge payload falls back to D1 instead of throwing.
    edge.set(`https://glyphatlas.org/_book_dates/${encodeURIComponent(`${pub}-bad`)}`, Response.json([['hk:a', {}], null]));
    const recovered = await datingOf(coldIsolateEnv, ['hk:a'], `${pub}-bad`);
    expect(recovered.get('hk:a')?.witness?.start).toBeDefined();
    expect(fullReads).toBe(2);

    // New publication invalidates both caches and reads updated dates.
    db.exec(`UPDATE book_dates SET start=1700 WHERE book=1 AND axis='witness'`);
    const nextPub = await datingOf(cachedEnv, ['hk:a'], `${pub}-next`);
    expect(nextPub.get('hk:a')?.witness?.start).toBe(1700);
    expect(fullReads).toBe(3);

    // CATALOGUE_LAG=0 bypasses both caches and runs the targeted query.
    await datingOf(freshEnv, ['hk:a'], `${pub}-next`);
    expect(fullReads).toBe(3);
    expect(partialReads).toEqual([['hk:a']]);
  });

  it('edge-caches bookGlyphsStylesQuery across seeds, style tabs, and unrelated stamps', async () => {
    const { env, db } = await setup();
    let styleQueries = 0;
    const basePrepare = env.ATLAS.prepare.bind(env.ATLAS);
    const countedEnv = {
      ...env,
      ATLAS: {
        ...env.ATLAS,
        prepare: (sql: string) => {
          if (sql.includes('GROUP BY style')) styleQueries++;
          return basePrepare(sql);
        },
      },
    } as unknown as Env;

    // codh:c (book 3) has corpus glyphs (inBook[1] > 0), triggering bookGlyphsStylesQuery.
    const r1 = await get(countedEnv, '/atlas?document=codh:c&seed=1&limit=5');
    expect(r1.total).toBeGreaterThan(0);
    expect(styleQueries).toBe(1);

    // Switching style tab and seed hits the edge cache (0 extra D1 style-count queries).
    await get(countedEnv, '/atlas?document=codh:c&style=cursive&seed=2&limit=5');
    expect(styleQueries).toBe(1);

    // Ledger and undo writes do not bust deltasVersion(version).
    db.exec(`INSERT INTO ledger_submissions VALUES('ls-style','u','{}','{}','2026-12-11T00:00:00Z');
      INSERT INTO site(key,value) VALUES('undos','1') ON CONFLICT(key) DO UPDATE SET value='2';`);
    await get(countedEnv, '/atlas?document=codh:c&style=formal&seed=3&limit=5');
    expect(styleQueries).toBe(1);

    // An event write bumps deltasVersion and refreshes the style counts.
    db.exec(`INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind) VALUES(1,1,0,1,1,1,1,0)`);
    await get(countedEnv, '/atlas?document=codh:c&seed=4&limit=5');
    expect(styleQueries).toBe(2);
  });
});

describe('the listing\'s timing', () => {
  it('names each step a listing waits on', async () => {
    const { env } = await setup();
    const timing = new Timing();
    await catalogue(env, ctx, new URL('https://glyphatlas.org/atlas?seed=5&limit=2'), null, timing);
    const steps = timing.header().split(', ').map(step => step.split(';')[0]);
    // Steps that run side by side end in either order. A read again (`codes-again`, `productions-again`)
    // is named only when the isolate met a code it does not hold, which depends on what ran before.
    expect(steps.filter(step => !step.endsWith('-again')).sort()).toEqual(['bundles', 'bundles-from', 'chars', 'codes', 'counts', 'crops', 'deltas',
      'deltas-read', 'entries', 'facets', 'facets-answer', 'items', 'marks', 'page', 'pointer', 'productions', 'records', 'reviews', 'rows', 'stamps', 'total']);
    expect(timing.header()).toMatch(/bundles-from;desc="kept \d+ held \d+ edge \d+ r2 \d+"/);
  });
});

describe('a kept listing', () => {
  it('answers a browse listing asked for again from the edge, and a round and a writer afresh', async () => {
    // Within one minute, so the kept answers stand throughout.
    setSystemTime(new Date('2026-10-22T12:00:20Z'));
    const { env: writer } = await setup();
    // A visitor's isolate lags the catalogue; a writer's requests come with the lag at 0.
    const env = { ...writer, CATALOGUE_LAG: '60' } as Env;
    const steps = async (path: string, as = env) => {
      const timing = new Timing(), body = await catalogue(as, ctx, new URL(`https://glyphatlas.org${path}`), null, timing);
      return { body, steps: timing.header().split(', ').map(step => step.split(';')[0]) };
    };
    const first = await steps('/atlas?seed=5&limit=2'), again = await steps('/atlas?limit=2&seed=5');
    expect(first.steps).not.toContain('listing-hit');
    expect(again.steps).toEqual(['stamps', 'listing-hit', 'total']);
    expect(again.body).toEqual(first.body);
    expect((await steps('/atlas?seed=6&limit=2')).steps).not.toContain('listing-hit');
    // The Flagged view, asked for twice, is read twice.
    await steps('/atlas?seed=5&limit=2&state=flagged');
    expect((await steps('/atlas?seed=5&limit=2&state=flagged')).steps).not.toContain('listing-hit');
    expect((await steps('/atlas?seed=5&limit=2', writer)).steps).not.toContain('listing-hit');
  });
  it('keeps answers for a minute of a publication, whatever is reviewed in it', () => {
    const env = { CATALOGUE_LAG: '60' } as unknown as Env, minute = 60_000;
    const stamps = { gen: 3, import: 7, event: 10, submission: 4, undos: 0, ledger: null, decision: null };
    const at = (now: number, s = stamps, pub = 'p1') => keptFor(env, s, pub, now);
    expect(at(5 * minute + 1)).toBe(at(6 * minute - 1));
    expect(at(5 * minute + 1, { ...stamps, event: 11 })).toBe(at(5 * minute + 1));
    expect(at(6 * minute)).not.toBe(at(6 * minute - 1));
    expect(at(5 * minute, { ...stamps, gen: 4 })).not.toBe(at(5 * minute));
    expect(at(5 * minute, stamps, 'p2')).not.toBe(at(5 * minute));
    expect(keptFor({ CATALOGUE_LAG: '0' } as unknown as Env, stamps, 'p1')).toBeNull();
  });
});

describe('the statistics of the dates', () => {
  it('count each book once per list, by its witness year and its composed date', async () => {
    const { env } = await setup();
    const stats = await dateStats(env, ctx, new URL('https://glyphatlas.org/atlas/dates/stats'));
    // hk:a: 12 crops dated 1712, composed; hk:b: 6 undated; codh:c: 10 corpus glyphs dated 1850.
    expect(stats.total).toEqual({ crops: 28, works: 3 });
    expect(stats.dated).toEqual({ crops: 22, works: 2 });
    expect(stats.composed).toEqual({ crops: 12, works: 1 });
    expect(stats.hundreds).toEqual([[1700, 12, 1], [1800, 10, 1]]);
    expect(stats.decades).toEqual([[1710, 12, 1], [1850, 10, 1]]);
    expect(stats.kinds).toEqual([['printed', 12, 1], ['copied', 10, 1]]);
  });
});

describe('the statistics by script group', () => {
  it('count collected crops and corpus glyphs together by script and review state, updating with tally deltas', async () => {
    const { env, db, objects, a, c, crop, pub } = await setup();
    objects.set(`v3/pub/${pub}/unread.json.gz`, gz({ pub, categories: { '-1': [[1, 0, 0, 1, null, null, 1]] } }));
    const initial = await groupStats(env, ctx, new URL('https://glyphatlas.org/atlas/groups/stats'));
    const byGroup = (res: any) => Object.fromEntries(res.groups.map((g: any) => [g.group, g]));
    const first = byGroup(initial);
    // Collected (18): 10 kana (1 checked, 1 flagged, 1 hard, 1 seen, 6 pending; 2 withheld), 7 kanji (1 checked, 1 flagged, 5 pending; 1 withheld), 1 other (pending).
    // Corpus (10): 7 kana (1 checked, 6 pending), 1 kanji (pending), 1 hangul (pending), 1 unread (other, pending).
    expect(first.all).toMatchObject({ total: 28, reviewed: 6, checked: 3, need_fixing: 3, flagged: 2, hard: 1, seen: 1, pending: 21, withheld: 3 });
    expect(first.all.collected).toMatchObject({ total: 18, reviewed: 5, checked: 2, need_fixing: 3, flagged: 2, hard: 1, seen: 1, pending: 12, withheld: 3 });
    expect(first.all.corpus).toMatchObject({ total: 10, reviewed: 1, checked: 1, need_fixing: 0, pending: 9, withheld: 0 });
    expect(first.kana).toMatchObject({ total: 17, reviewed: 4, checked: 2, need_fixing: 2, flagged: 1, hard: 1, seen: 1, pending: 12, withheld: 2 });
    expect(first.kanji).toMatchObject({ total: 8, reviewed: 2, checked: 1, need_fixing: 1, flagged: 1, hard: 0, pending: 6, withheld: 1 });
    expect(first.hangul).toMatchObject({ total: 1, reviewed: 0, checked: 0, need_fixing: 0, pending: 1 });
    expect(first.gugyeol).toMatchObject({ total: 0, reviewed: 0, checked: 0, need_fixing: 0, pending: 0 });
    expect(first.tangut).toMatchObject({ total: 0, reviewed: 0, checked: 0, need_fixing: 0, pending: 0 });
    expect(first.other).toMatchObject({ total: 2, reviewed: 0, checked: 0, need_fixing: 0, pending: 2 });

    // A review that relabels a kanji crop to Gugyeol (not in codes) and names the unread corpus glyph as Tangut updates counts at once.
    db.exec(`INSERT INTO graphemes(id,text,head) VALUES(7,'',NULL),(8,'𗀀',NULL);
      INSERT INTO tally VALUES(1,0,4,-1,1,2,0,0,1,-1,-1),(1,0,7,-1,1,2,0,1,1,-1,1);
      INSERT INTO tally VALUES(1,1,-1,-1,3,2,0,0,1,-1,-1),(1,1,8,-1,3,2,0,1,1,-1,1);
      INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind) VALUES(${crop(a, 5)},1,0,1,1,1,1,0);`);
    const updated = byGroup(await groupStats(env, ctx, new URL('https://glyphatlas.org/atlas/groups/stats')));
    expect(updated.gugyeol).toMatchObject({ total: 1, reviewed: 1, checked: 1, need_fixing: 0, pending: 0 });
    expect(updated.tangut).toMatchObject({ total: 1, reviewed: 1, checked: 1, need_fixing: 0, pending: 0 });
    expect(updated.kanji).toMatchObject({ total: 7, reviewed: 2, checked: 1, need_fixing: 1, pending: 5 });
    expect(updated.other).toMatchObject({ total: 1, reviewed: 0, pending: 1 });
    expect(updated.all).toMatchObject({ total: 28, reviewed: 8, checked: 5, need_fixing: 3, pending: 19 });
    // Cached under the catalogue version; an identical read returns the same result from the Workers cache.
    expect((await groupStats(env, ctx, new URL('https://glyphatlas.org/atlas/groups/stats'))).groups).toEqual(Object.values(updated));
    void c;
  });
});

const counted = async (env: Env): Promise<any[]> => JSON.parse((await graphemeCounts(env, ctx, new URL('https://glyphatlas.org/atlas/graphemes/counts'))).text).items
  .sort((a: any, b: any) => byCodePoint(a[0], b[0]) || byCodePoint(a[1], b[1]));
describe('crops by character and grapheme', () => {
  it('count every crop of each, withheld ones and those with no character among them', async () => {
    // Two corpus glyphs and a withheld crop of は's family name it with no character.
    const { env } = await setup((db, c) => db.exec(`INSERT INTO crops(id,kind,book,char,family,production,style,state,quiz,shuffle,cut,revision,flags)
      VALUES(${cropId(c, 20)},1,3,NULL,1,2,0,0,1,5,0,0,0),(${cropId(c, 21)},1,3,NULL,3,2,0,0,1,6,0,0,0),(${cropId(c, 22)},0,3,NULL,2,2,0,0,0,7,0,0,0)`));
    expect(await counted(env)).toEqual([['', 'U+306F', 1, 2], ['は', 'U+306F', 6, 4], ['ハ', 'U+306F', 3, 0], ['処', 'U+51E6', 1, 0], ['所', 'U+6240', 6, 1],
      ['한', 'U+D55C', 0, 1], ['𛂞', 'U+306F', 1, 3]]);
  });
  it('follow the reviews since the publication, also those that name a crop', async () => {
    const { env, db } = await setup((db, c) => db.exec(`INSERT INTO crops(id,kind,book,char,family,production,style,state,quiz,shuffle,cut,revision,flags)
      VALUES(${cropId(c, 20)},1,3,NULL,1,2,0,0,1,5,0,0,0)`));
    db.exec(`INSERT INTO tally(gen,kind,char,family,book,production,state,style,quiz,decade,n) VALUES(1,1,-1,1,3,2,0,0,1,-1,-1),(1,1,2,1,3,2,1,0,1,-1,1);
      INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind) VALUES(1,1,0,1,1,1,1,0);`);
    const rows = (await counted(env)).filter((row: any) => row[1] === 'U+306F');
    expect(rows).toEqual([['は', 'U+306F', 6, 4], ['ハ', 'U+306F', 3, 1], ['𛂞', 'U+306F', 1, 3]]);
  });
  it('count no crop with no character where the publication counts none, but for one a claim files', async () => {
    const { env, db, objects, pub } = await setup((db, c) => db.exec(`INSERT INTO crops(id,kind,book,char,family,production,style,state,quiz,shuffle,cut,revision,flags)
      VALUES(${cropId(c, 20)},1,3,NULL,1,2,0,0,1,5,0,0,0),(${cropId(c, 21)},1,3,NULL,3,2,0,0,1,6,0,0,0)`));
    const corpus = JSON.parse(new TextDecoder().decode(Bun.gunzipSync(objects.get(`v3/pub/${pub}/corpus.json.gz`)!)));
    expect(corpus.filed).toEqual([[1, 1, 1], [3, 1, 1]]);
    delete corpus.filed;
    objects.set(`v3/pub/${pub}/corpus.json.gz`, gz(corpus));
    db.exec(`INSERT INTO tally(gen,kind,char,family,book,production,state,style,quiz,decade,n) VALUES(1,1,-1,1,3,2,0,0,1,-1,-1),(1,1,2,1,3,2,1,0,1,-1,1);
      INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) VALUES('x','has_grapheme','','',(SELECT max(id) FROM crops WHERE kind=1),0,'asserted','U+51E6','[]','[]','[]','r','t');
      INSERT INTO ledger_submissions VALUES('s','u','{}','{}','t');`);
    const rows = await counted(env);
    // The one a claim files under 処 is that grapheme's, whose gallery lists it.
    expect(rows.filter(row => !row[0])).toEqual([['', 'U+51E6', 0, 1, 1]]);
    expect(rows.every(row => row[2] >= 0 && row[3] >= 0)).toBe(true);
    expect(rows.find(row => row[0] === 'ハ')).toEqual(['ハ', 'U+306F', 3, 1]);
  });
  it('state no negative count', async () => {
    const { env, db } = await setup();
    db.exec(`INSERT INTO tally(gen,kind,char,family,book,production,state,style,quiz,decade,n) VALUES(1,0,5,-1,1,2,0,0,1,-1,-1),(1,1,-1,1,3,2,0,0,1,-1,-1);
      INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at)
        SELECT 'x','has_grapheme','','',id,0,'asserted','U+51E6','[]','[]','[]','r','t' FROM crops WHERE kind=0 AND char IS NULL LIMIT 1;`);
    const rows = await counted(env);
    expect(rows.every(row => row[2] >= 0 && row[3] >= 0 && row[2] + row[3] > 0)).toBe(true);
    expect(rows.find(row => row[0] === '한')).toEqual(['한', 'U+D55C', 0, 1]);
  });
  it('are asked for each time, and answered as unchanged while the counts are the same', async () => {
    const { env, db } = await setup();
    const ask = (headers = {}) => worker.fetch(new Request('https://glyphatlas.org/atlas/graphemes/counts', { headers }), env, { waitUntil: () => {}, passThroughOnException() {} } as unknown as ExecutionContext);
    const first = await ask(), tag = first.headers.get('etag')!, rows = await first.text();
    expect([first.status, first.headers.get('cache-control'), tag.startsWith('W/"')]).toEqual([200, 'private, no-cache', true]);
    // Another minute, or a save that moved none of them, leaves the copy standing; one that did does not.
    edge.clear();
    for (const _ of [0, 1]) {
      const again = await ask({ 'if-none-match': tag });
      expect([again.status, await again.text(), again.headers.get('etag')]).toEqual([304, '', tag]);
      db.exec(`INSERT OR IGNORE INTO ledger_submissions VALUES('tag','u','{}','{}','t')`);
    }
    db.exec(`INSERT INTO tally(gen,kind,char,family,book,production,state,style,quiz,decade,n) VALUES(1,1,5,-1,3,2,0,0,1,-1,1); INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind) VALUES(4343,1,1,0,1,1,1,1,0)`);
    const moved = await ask({ 'if-none-match': tag });
    expect([moved.status, moved.headers.get('etag') === tag, (await moved.text()) === rows]).toEqual([200, false, false]);
  });
  it('are kept a minute of a publication, and answered afresh to a browser that wrote', async () => {
    const { env: writer, db } = await setup(), env = { ...writer, CATALOGUE_LAG: '60' } as Env;
    const of = async (as: Env) => (await counted(as)).find(row => row[0] === '한')[3];
    expect([await of(env), await of(writer)]).toEqual([1, 1]);
    db.exec(`INSERT INTO tally(gen,kind,char,family,book,production,state,style,quiz,decade,n) VALUES(1,1,5,-1,3,2,0,0,1,-1,1); INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind) VALUES(4242,1,1,0,1,1,1,1,0);`);
    expect([await of(env), await of(writer)]).toEqual([1, 2]);
    expect([...edge.keys()].filter(url => url.includes('/graphemes/counts')).length).toBe(3);
  });
});

describe('the homepage gallery', () => {
  function sampled(objects: Map<string, Uint8Array>, c: number, records: Uint8Array[], pub: string, shards = 4) {
    const range = 2 ** 25, entries = records.map((r, slot) => [cropId(c, slot), Math.floor(slot * range / records.length) + 7,
      slot === 7 ? 'hangul' : slot === 9 ? 'other' : slot === 8 ? 'kanji' : 'kana', JSON.parse(new TextDecoder().decode(r))]);
    for (let k = 0; k < shards; k++) objects.set(`v3/pub/${pub}/gallery/sample/${k}.json.gz`,
      gz({ pub, entries: entries.filter(e => Math.floor((e[1] as number) * shards / range) === k) }));
    objects.set(`v3/pub/${pub}/gallery/hangul/0.json.gz`, gz({ pub, entries: entries.filter(e => e[2] === 'hangul') }));
    objects.set(`v3/pub/${pub}/gallery/gugyeol/0.json.gz`, gz({ pub, entries: [] }));
    objects.set(`v3/pub/${pub}/gallery/index.json.gz`, gz({ pub, pools: {
      sample: { range, shards, glyphs: 10, categories: { hangul: 1, kana: 7, kanji: 1, other: 1 } },
      hangul: { range: 2 ** 31, shards: 1, glyphs: 1, categories: { hangul: 1 } }, gugyeol: { range: 2 ** 31, shards: 1, glyphs: 0, categories: {} },
      tangut: { range: 2 ** 31, shards: 1, glyphs: 0, categories: {} } } }));
    return entries;
  }
  it('deal from the seed’s point, wrapping round, with each glyph’s row and dating', async () => {
    const { env, db, objects, c, records, pub } = await setup();
    const entries = sampled(objects, c, records, pub);
    const page = await gallery(env, ctx, new URLSearchParams({ seed: String(entries[6][1] as number), limit: '5' }));
    expect(page.items.map((i: any) => i.source_id)).toEqual(['codh:6', 'codh:7', 'codh:8', 'codh:9', 'codh:0']);
    expect(page.available).toBe(5);
    const first = page.items[0];
    expect(first.id).toBe(publicId(cropId(c, 6)));
    expect(first.state).toBe('checked');
    expect(first.dating.witness.start).toBe(1850);
    expect(first.text).toBeUndefined();
    // The glyph no one has read keeps its record's label, none.
    expect(page.items[3].label).toBe('');
    // A glyph a round showed is pending, as its record says.
    db.exec(`UPDATE crops SET state=3 WHERE id=${cropId(c, 7)}`);
    expect((await gallery(env, ctx, new URLSearchParams({ seed: String(entries[7][1] as number), limit: '1' }))).items[0].state).toBe('pending');
  });
  it('answer a sample asked for again from the edge', async () => {
    // Within one minute, so the kept answers stand throughout.
    setSystemTime(new Date('2026-10-22T12:00:20Z'));
    const { env: writer, objects, c, records, pub } = await setup();
    const env = { ...writer, CATALOGUE_LAG: '60' } as Env;
    const entries = sampled(objects, c, records, pub);
    const ask = async () => {
      const timing = new Timing(), body = await gallery(env, ctx, new URLSearchParams({ seed: String(entries[6][1] as number), limit: '5' }), timing);
      return { body, steps: timing.header().split(', ').map(step => step.split(';')[0]) };
    };
    const first = await ask(), again = await ask();
    expect(first.steps).not.toContain('sample-hit');
    expect(again.steps).toEqual(['stamps', 'sample-hit', 'total']);
    expect(again.body).toEqual(first.body);
  });
  it('deal a script group from its own glyphs, and leave out one a review moved to another script', async () => {
    const { env, db, objects, c, records, pub } = await setup();
    sampled(objects, c, records, pub);
    expect((await gallery(env, ctx, new URLSearchParams({ group: 'hangul' }))).items.map((i: any) => i.source_id)).toEqual(['codh:7']);
    expect((await gallery(env, ctx, new URLSearchParams({ group: 'gugyeol' }))).items).toEqual([]);
    // The publication's index names no pool for small seal.
    expect((await gallery(env, ctx, new URLSearchParams({ group: 'seal' }))).items).toEqual([]);
    expect((await gallery(env, ctx, new URLSearchParams({ group: 'kanji', limit: '3' }))).items.map((i: any) => i.source_id)).toEqual(['codh:8']);
    db.exec(`UPDATE crops SET char=1 WHERE id=${cropId(c, 8)}`);
    expect((await gallery(env, ctx, new URLSearchParams({ group: 'kanji' }))).items).toEqual([]);
    await expect(gallery(env, ctx, new URLSearchParams({ group: 'latin' }))).rejects.toThrow('Invalid group.');
  });
});

describe('the browse page', () => {
  it('count every collected crop by character, book and state', async () => {
    const { env } = await setup();
    const body = await get(env, '/atlas?limit=0');
    // Withheld crops are left out: 15 of the 18.
    expect(body.counts).toEqual({ pending: 10, seen: 1, flagged: 1, checked: 2, hard: 1, skipped: 0 });
    expect(body.available).toBe(15);
    expect(body.categories.slice(0, 3).map((c: any) => [c.label, c.grapheme, c.total])).toEqual([['は', 'U+306F', 5], ['所', 'U+6240', 5], ['ハ', 'U+306F', 2]]);
    expect(body.categories.slice(3).map((c: any) => [c.label, c.grapheme, c.total]).sort()).toEqual([['処', 'U+51E6', 1], ['𛂞', 'U+306F', 1]]);
    expect(body.categories[0]).toEqual({ label: 'は', grapheme: 'U+306F', total: 5, pending: 4, seen: 0, checked: 1, flagged: 0, hard: 0, skipped: 0 });
    // Every book is listed with per-state review counts, including corpus-glyph books.
    expect(body.documents.map((d: any) => [d.id, d.title, d.total, d.pending, d.checked])).toEqual([
      ['hk:a', 'Book A', 10, 6, 1],
      ['codh:c', 'Corpus C', 10, 9, 1],
      ['hk:b', 'Book B', 5, 4, 1],
    ]);
    expect(body.withheld_count).toBe(3);
    expect(body.review_epoch).toBe(3);
    // Asked for its rows alone, a page keeps the counts by state and leaves out those by character and work.
    const light = await get(env, '/atlas?seed=5&limit=2&facets=counts');
    expect([light.counts, light.categories, light.documents, light.items.length]).toEqual([body.counts, [], [], 2]);
    // Each part can be read alone: the works without the characters, and the characters without the works.
    const works = await get(env, '/atlas?limit=0&facets=documents'), chars = await get(env, '/atlas?limit=0&facets=categories');
    expect([works.counts, works.categories, works.documents]).toEqual([body.counts, [], body.documents]);
    expect([chars.categories, chars.documents]).toEqual([body.categories, []]);
    const shown = await get(env, '/atlas?limit=0&withheld=show');
    expect(shown.documents.map((d: any) => d.total)).toEqual([12, 10, 6]);
    expect(shown.withheld_count).toBeNull();
  });

  it('count a crop a grapheme claim reads as another grapheme under that grapheme, as its gallery lists it', async () => {
    const { db, env, a, c, crop } = await setup();
    // A pending 所 of book A and the corpus glyph 所 of movable type, each read as 処.
    const claim = db.prepare(`INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at)
      VALUES(?,'has_grapheme','','',?,0,'asserted','U+51E6','[]','[]','[]','r','2026-10-23')`);
    claim.run('hk:a5', crop(a, 5)); claim.run('codh:8', crop(c, 8));
    const body = await get(env, '/atlas?limit=0');
    const of = (label: string) => body.categories.filter((x: any) => x.label === label).map((x: any) => [x.grapheme, x.total, x.pending]).sort();
    expect(of('所')).toEqual([['U+51E6', 1, 1], ['U+6240', 4, 2]]);
    expect(body.counts).toEqual({ pending: 10, seen: 1, flagged: 1, checked: 2, hard: 1, skipped: 0 });
    // 所 keeps five of its six crops and no glyph; the claimed two are 処's, in rows marked as moved.
    expect((await counted(env)).filter((row: any) => ['U+51E6', 'U+6240'].includes(row[1]))).toEqual([['処', 'U+51E6', 1, 0], ['所', 'U+51E6', 1, 1, 1], ['所', 'U+6240', 5, 0, 1]]);
    // Each family's listing agrees with its count: 処 lists the claimed 所, and 所 leaves it out.
    const ids = (body: any) => body.items.map((item: any) => item.id).sort();
    const sho = await get(env, '/atlas?grapheme=U%2B51E6&limit=60'), so = await get(env, '/atlas?grapheme=U%2B6240&limit=60');
    expect([sho.total, sho.items.length]).toEqual([2, 2]);
    expect(ids(sho)).toContain(publicId(crop(a, 5)));
    expect([so.total, so.items.length]).toEqual([4, 4]);
    expect(ids(so)).not.toContain(publicId(crop(a, 5)));
    const flagged = await get(env, '/atlas?grapheme=U%2B6240&state=attention&limit=60');
    expect(flagged.items.map((item: any) => item.id)).toEqual([publicId(crop(a, 6))]);
    // A crop with no character is counted under no character, and listed under no family.
    claim.run('hk:a8', crop(a, 8));
    const unnamed = await get(env, '/atlas?grapheme=U%2B51E6&limit=60&v=2');
    expect(ids(unnamed)).not.toContain(publicId(crop(a, 8)));
    // A character narrows the claimed crops as it narrows the rest.
    const narrowed = await get(env, '/atlas?grapheme=U%2B51E6&character=%E6%89%80&limit=60');
    expect([narrowed.total, narrowed.items.map((item: any) => item.id)]).toEqual([1, [publicId(crop(a, 5))]]);
    // A round deals by character, and counts so.
    const round = await get(env, '/atlas?purpose=review&limit=0', 'me');
    expect(round.categories.filter((x: any) => x.label === '所').map((x: any) => x.grapheme)).toEqual(['U+6240']);
  });

  it('lists a grapheme under its key and under its members’, naming it', async () => {
    const { env } = await setup(db => db.exec(`INSERT INTO graphemes(id,text,head) VALUES(7,'𛂟',1)`));
    const of = async (key: string) => { const body = await get(env, `/atlas?grapheme=${key}&seed=3&limit=40`); return [body.head, body.total, body.items.map((i: any) => i.id)] };
    const whole = await of('U%2B306F');
    expect(whole[0]).toBe('U+306F');
    // ハ's key, and that of a member the collection holds no crop of.
    expect(await of('U%2B30CF')).toEqual(whole);
    expect(await of('U%2B1B09F')).toEqual(whole);
    expect(await of('U%2B9999')).toEqual(['U+9999', 0, []]);
    // A book's listing under it too, and one narrowed to a character of it.
    const ids = async (key: string, more: string) => (await get(env, `/atlas?grapheme=${key}&seed=3&limit=40&${more}`)).items.map((i: any) => i.id);
    for (const more of ['document=hk:a', 'character=ハ']) expect(await ids('U%2B30CF', more)).toEqual(await ids('U%2B306F', more));
    expect((await ids('U%2B30CF', 'document=hk:a')).length).toBeGreaterThan(0);
  });

  it('lists a family as a load left it, before the publication that counts it so', async () => {
    const { env, db } = await setup();
    const of = async (key: string, more = '') => { const body = await get(env, `/atlas?grapheme=${key}&seed=3&limit=40${more}`);
      return [body.head, body.total, body.items.map((i: any) => i.id).sort(), [...new Set(body.items.map((i: any) => i.label))].sort()] as const; };
    const [ha, sho] = [await of('U%2B306F'), await of('U%2B6240')];
    const katakana = (await get(env, '/atlas?character=ハ&seed=3&limit=40')).items.map((i: any) => i.id);
    expect(katakana.length).toBeGreaterThan(0);
    // The load files ハ under 所; the counts file it under は until they are published again.
    db.exec(`UPDATE graphemes SET head=(SELECT id FROM graphemes WHERE text='所') WHERE text='ハ'; INSERT INTO imports(stamp, at) VALUES('reference-5-x.rows', 1)`);
    const now = await of('U%2B6240');
    expect(now).toEqual(['U+6240', sho[1] + katakana.length, [...sho[2], ...katakana].sort(), [...sho[3], 'ハ'].sort()]);
    expect(await of('U%2B30CF')).toEqual(now);
    expect(await of('U%2B306F')).toEqual(['U+306F', ha[1] - katakana.length, ha[2].filter((id: string) => !katakana.includes(id)), ha[3].filter((label: any) => label !== 'ハ')]);
    expect((await every(env, '/atlas?seed=7&grapheme=U%2B6240', 2)).seen.sort()).toEqual(now[2]);
    // The grapheme browser's counts are the publication's.
    expect((await get(env, '/atlas?limit=0')).categories.find((c: any) => c.label === 'ハ').grapheme).toBe('U+306F');
  });

  it('refuses a key that names no text, in a listing and in a round', async () => {
    const { env } = await setup();
    for (const key of ['invalid', 'U%2B110000', '%E3%81%82']) for (const purpose of ['browse', 'review'])
      await expect(get(env, `/atlas?purpose=${purpose}&grapheme=${key}`)).rejects.toThrow('Invalid grapheme.');
  });

  it('goes on under the key of a member where a page of its own listing left off', async () => {
    const { env } = await setup();
    const { seen } = await every(env, '/atlas?seed=7&grapheme=U%2B306F', 3);
    expect((await every(env, '/atlas?seed=7&grapheme=U%2B30CF', 3)).seen).toEqual(seen);
  });

  it('lists a small seal character alone under its key, whatever claims file its crops under', async () => {
    // ハ's id takes the character, which keeps its crops.
    const SEAL = '\u{3FA6A}', { env, db } = await setup(db => db.exec(`UPDATE graphemes SET text='${SEAL}' WHERE text='ハ'`));
    const of = async (key: string) => (await get(env, `/atlas?grapheme=${key}&seed=3&limit=40`));
    const whole = await of('U%2B306F'), member = await of('U%2B3FA6A');
    expect([member.head, [...new Set(member.items.map((i: any) => i.label))]]).toEqual(['U+3FA6A', [SEAL]]);
    expect([member.total, member.items.length]).toEqual([whole.items.filter((i: any) => i.label === SEAL).length, member.total]);
    // A crop claimed for 所 leaves は's listing, and is of the character still.
    const id = member.items.find((i: any) => i.origin !== 'corpus').id;
    db.prepare(`INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at)
      VALUES(?,'has_grapheme','','',?,0,'asserted','U+6240','[]','[]','[]','r','2026-11-24')`).run(id, cropOf(id));
    db.exec(`INSERT INTO ledger_submissions VALUES('s','u','{}','{}','t')`);
    const ids = async (key: string) => (await of(key)).items.map((i: any) => i.id);
    expect([(await ids('U%2B306F')).includes(id), (await ids('U%2B3FA6A')).includes(id)]).toEqual([false, true]);
  });

  it('page through every crop once from the seed’s point, the cursor ending where the index does', async () => {
    const { env } = await setup();
    for (const seed of [0, 1234567, 2147483647]) {
      const { seen, body } = await every(env, `/atlas?seed=${seed}`, 4);
      expect(seen.length).toBe(15);
      expect(new Set(seen).size).toBe(15);
      expect(body.total).toBe(15);
    }
    const { seen } = await every(env, '/atlas?seed=99&withheld=show', 5);
    expect(seen.length).toBe(18);
  });

  it('list the crops still to review alone, a work’s reviewed corpus glyphs left out of its total and counted apart', async () => {
    // One corpus glyph of the work is checked (state 3).
    const { env } = await setup(db => db.exec(`UPDATE crops SET state=3 WHERE id=(SELECT min(id) FROM crops WHERE kind=1 AND book=3)`));
    for (const path of ['/atlas?seed=5&document=codh:c', '/atlas?order=code&document=codh:c', '/atlas?seed=5&document=hk:b,codh:c']) {
      const open = await get(env, `${path}&state=open&limit=96`), whole = await get(env, `${path}&state=all&limit=96`);
      const reviewed = whole.items.filter((item: any) => ['checked', 'flagged', 'hard'].includes(item.state)).length;
      expect(reviewed).toBeGreaterThan(0);
      expect([path, open.items.length, open.reviewed_count, open.total]).toEqual([path, whole.items.length - reviewed, reviewed, whole.total - reviewed]);
    }
  });

  it('page through the crops character by character in code-point order, whatever the page size', async () => {
    const { env, db } = await setup();
    const labels = async (path: string, limit: number) => {
      const { seen, body } = await every(env, path, limit);
      const all = (await get(env, `${path}&limit=96`)).items;
      expect(all.map((item: any) => item.id)).toEqual(seen);
      return { labels: all.map((item: any) => item.label), total: body.total };
    };
    // は U+306F, ハ U+30CF, 処 U+51E6, 所 U+6240, 𛂞 U+1B09E; the crop with no character has no place.
    const whole = ['は', 'は', 'は', 'は', 'は', 'ハ', 'ハ', '処', '所', '所', '所', '所', '所', '𛂞'];
    for (const limit of [1, 2, 3, 4, 6, 7, 13, 60]) expect(await labels('/atlas?order=code&seed=1', limit)).toEqual({ labels: whole, total: 14 });
    // The seed does not move it, and a script keeps its own characters.
    expect((await labels('/atlas?order=code&seed=2', 3)).labels).toEqual(whole);
    expect(await labels('/atlas?order=code&group=kanji', 2)).toEqual({ labels: ['処', '所', '所', '所', '所', '所'], total: 6 });
    expect((await labels('/atlas?order=code&withheld=show', 4)).labels).toEqual([...whole.slice(0, 5), 'は', ...whole.slice(5, 7), 'ハ', ...whole.slice(7, 8), ...whole.slice(8, 13), '所', '𛂞']);
    // The open crops alone, in the same order, with the reviewed ones the listing leaves out counted.
    const states = async (path: string) => (await get(env, `${path}&limit=96`)).items.map((item: any) => item.state);
    for (const path of ['/atlas?order=code&state=open', '/atlas?seed=5&state=open', '/atlas?order=code&document=codh:c&state=open', '/atlas?order=code&document=hk:b,codh:c&state=open']) {
      const all = await states(path.replace('state=open', 'state=all')), shown = await states(path);
      expect(shown.every((state: string) => state === 'pending' || state === 'seen')).toBe(true);
      expect(shown.length).toBe(all.filter((state: string) => state === 'pending' || state === 'seen').length);
      // The total leaves out the reviewed crops, as the listing does.
      const open = await get(env, `${path}&limit=1`), whole = await get(env, `${path.replace('state=open', 'state=all')}&limit=1`);
      expect([path, open.total]).toEqual([path, whole.total - open.reviewed_count]);
      expect([path, (await get(env, `${path}&limit=1`)).reviewed_count]).toEqual([path, all.filter((state: string) => ['checked', 'flagged', 'hard'].includes(state)).length]);
    }
    const styled = '/atlas?order=code&document=codh:c&style=formal';
    expect((await get(env, `${styled}&state=open&limit=1`)).reviewed_count).toBe((await states(`${styled}&state=all`)).filter((state: string) => ['checked', 'flagged', 'hard'].includes(state)).length);
    expect((await labels('/atlas?order=code&state=open', 2)).labels.length).toBe((await states('/atlas?order=code&state=open')).length);
    // The listing says it is in code-point order; a state is still dealt from the seed.
    expect((await get(env, '/atlas?order=code&limit=2')).order).toBe('code');
    for (const path of ['/atlas?order=code&state=pending&seed=5&limit=60', '/atlas?seed=5&limit=2'])
      expect((await get(env, path)).order).toBeUndefined();
    // A work with corpus glyphs lists them too, counted from its own index range, alone or with another work.
    const byPoint = (x: string, y: string) => x.codePointAt(0)! - y.codePointAt(0)!;
    for (const work of ['codh:c', 'hk:b,codh:c']) {
      // The same crops as dealt from the seed, and the same total but for the crops with no character.
      const seed = await get(env, `/atlas?seed=5&document=${work}&limit=60`), dealt = seed.items.filter((item: any) => item.label).map((item: any) => item.label);
      const total = seed.total - seed.items.filter((item: any) => !item.label).length;
      for (const limit of [1, 3, 60]) expect(await labels(`/atlas?order=code&document=${work}`, limit)).toEqual({ labels: [...dealt].sort(byPoint), total });
      expect((await get(env, `/atlas?order=code&document=${work}&limit=60`)).order).toBe('code');
    }
    expect((await labels('/atlas?order=code&document=codh:c&style=formal', 2)).labels)
      .toEqual((await get(env, '/atlas?seed=5&document=codh:c&style=formal&limit=60')).items.filter((item: any) => item.label).map((item: any) => item.label).sort(byPoint));
    // A work, or a few, lists its own crops in the order, those of each character from every work together.
    const inWork = (await get(env, '/atlas?seed=5&document=hk:b&limit=60')).items.map((item: any) => item.label).sort();
    for (const limit of [1, 2, 60]) {
      const listed = await labels('/atlas?order=code&document=hk:b', limit);
      expect(listed).toEqual({ labels: [...inWork].sort((x: string, y: string) => x.codePointAt(0)! - y.codePointAt(0)!), total: inWork.length });
      expect(await labels('/atlas?order=code&document=hk:a,hk:b', limit)).toEqual(await labels('/atlas?order=code&document=hk:*', limit));
      expect(await labels('/atlas?order=code&document=hk:*', limit)).toEqual(await labels('/atlas?order=code', limit));
    }
    // A cursor of an order a work is no longer listed in says the order moved.
    expect(await get(env, '/atlas?order=code&state=pending&limit=5&cursor=u.306f')).toMatchObject({ moved: true, items: [] });
    expect(await get(env, '/atlas?order=code&state=pending&limit=5&cursor=r0000abcd.306f.1.' + publicId(1))).toMatchObject({ moved: true });
    expect((await labels('/atlas?order=most&document=hk:b', 2)).labels).toEqual((await labels('/atlas?order=most&document=hk:b', 60)).labels);
    // Ranked by a work's own counts, a cursor says the order moved once a relabel changes them.
    const ranked = await get(env, '/atlas?order=most&document=codh:c&limit=1');
    expect(ranked.order).toBe('most');
    expect(await get(env, `/atlas?order=most&document=codh:c&limit=1&cursor=${ranked.next}`)).not.toHaveProperty('moved');
    // Corpus C's four crops of one character become crops of a character it had one of.
    db.run('UPDATE crops SET char=(SELECT max(char) FROM crops WHERE book=3 AND kind=1) WHERE book=3 AND kind=1 AND char=(SELECT min(char) FROM crops WHERE book=3 AND kind=1)');
    expect(await get(env, `/atlas?order=most&document=codh:c&limit=1&cursor=${ranked.next}`)).toMatchObject({ moved: true, items: [] });
    expect((await labels('/atlas?order=code&document=hk:b&group=kanji', 2)).labels.every((label: string) => /\p{Script=Han}/u.test(label))).toBe(true);
    await expect(get(env, '/atlas?order=code&cursor=3.a.1.x')).rejects.toThrow('Invalid cursor.');
  });

  it('page through the crops by stroke count, whatever the page size', async () => {
    const { env } = await setup();
    const labels = async (path: string, limit: number) => {
      const { seen, body } = await every(env, path, limit);
      const all = (await get(env, `${path}&limit=96`)).items;
      expect(all.map((item: any) => item.id)).toEqual(seen);
      return { labels: all.map((item: any) => item.label), total: body.total };
    };
    // 処 has 5 strokes and 所 8; kana have no count and follow in code-point order.
    const strokes = ['処', '所', '所', '所', '所', '所', 'は', 'は', 'は', 'は', 'は', 'ハ', 'ハ', '𛂞'];
    for (const limit of [1, 2, 4, 7, 60]) expect(await labels('/atlas?order=strokes&seed=1', limit)).toEqual({ labels: strokes, total: 14 });
    const page = await get(env, '/atlas?order=strokes&limit=7');
    expect(page.order).toBe('strokes');
    expect(page.heads).toEqual({ 処: ['処', 1, 5], 所: ['所', 5, 8], は: ['は', 5, null] });
    expect((await labels('/atlas?order=strokes&group=kanji', 2)).labels).toEqual(strokes.slice(0, 6));
    // A cursor in stroke order keeps its place across publications; one of another order says the order moved.
    expect(page.next).toMatch(/^s\./);
    expect((await get(env, `/atlas?order=strokes&limit=7&cursor=${page.next}`)).moved).toBeUndefined();
    expect((await get(env, '/atlas?order=strokes&limit=7&cursor=u.306f')).moved).toBe(true);
    expect((await get(env, `/atlas?order=code&limit=7&cursor=${page.next}`)).moved).toBe(true);
  });

  it('page through the crops grapheme by grapheme, the most crops first or the fewest, whatever the page size', async () => {
    const { env } = await setup();
    const labels = async (path: string, limit: number) => {
      const { seen, body } = await every(env, path, limit);
      const all = (await get(env, `${path}&limit=96`)).items;
      expect(all.map((item: any) => item.id)).toEqual(seen);
      return { labels: all.map((item: any) => item.label), total: body.total };
    };
    // は's family (は, ハ, 𛂞) holds 8 crops, 所 5 and 処 1; a family's head comes before its other characters.
    const most = ['は', 'は', 'は', 'は', 'は', 'ハ', 'ハ', '𛂞', '所', '所', '所', '所', '所', '処'];
    const fewest = ['処', '所', '所', '所', '所', '所', 'は', 'は', 'は', 'は', 'は', 'ハ', 'ハ', '𛂞'];
    for (const limit of [1, 2, 4, 7, 60]) {
      expect(await labels('/atlas?order=most&seed=1', limit)).toEqual({ labels: most, total: 14 });
      expect(await labels('/atlas?order=fewest&seed=1', limit)).toEqual({ labels: fewest, total: 14 });
    }
    // Each character of a page names the heading it stands under and that heading's crops.
    const page = await get(env, '/atlas?order=most&limit=7');
    expect(page.order).toBe('most');
    expect(page.heads).toEqual({ は: ['は', 8], ハ: ['は', 8] });
    expect((await get(env, '/atlas?order=code&limit=7')).heads).toEqual({ は: ['は', 5], ハ: ['ハ', 2] });
    expect((await get(env, '/atlas?order=sideways&limit=7')).order).toBeUndefined();
    // A ranked cursor names the publication it ranks by; under another, or from another order, the order moved.
    expect(page.next).toMatch(/^r[0-9a-f]{8}\./);
    const stale = page.next.replace(/^r[0-9a-f]{8}/, 'r00000000');
    expect(await get(env, `/atlas?order=most&limit=7&cursor=${stale}`)).toMatchObject({ moved: true, items: [], next: null });
    const coded = (await get(env, '/atlas?order=code&limit=3')).next;
    expect((await get(env, `/atlas?order=most&limit=3&cursor=${coded}`)).moved).toBe(true);
    expect((await get(env, `/atlas?order=code&limit=3&cursor=${page.next}`)).moved).toBe(true);
    expect((await get(env, `/atlas?order=most&limit=7&cursor=${page.next}`)).moved).toBeUndefined();
  });

  it('read a character larger than the page up to the page, and those that fit it together', async () => {
    const { env } = await setup();
    const statements: string[] = [];
    const counted = { ...env, ATLAS: { ...env.ATLAS, prepare: (sql: string) => { statements.push(sql); return env.ATLAS.prepare(sql); }, batch: env.ATLAS.batch.bind(env.ATLAS) } } as unknown as Env;
    await get(counted, '/atlas?order=code&limit=9');
    const reads = statements.filter(sql => sql.includes('crop_deal'));
    // は and ハ fit the page whole and are read together; 処 too; 所 is read up to the page by priority.
    expect(reads.filter(sql => sql.includes('char IN')).length).toBe(1);
    expect(reads.filter(sql => sql.includes('char=?')).length).toBeGreaterThan(0);
  });

  it('narrow by character, family, book, script and state, each counted', async () => {
    const { env, a, b, crop } = await setup();
    const ids = async (path: string) => (await every(env, path, 3)).seen.sort();
    const pub = (...list: number[]) => list.map(publicId).sort();
    expect(await ids('/atlas?seed=5&character=は')).toEqual(pub(crop(a, 0), crop(a, 1), crop(a, 2), crop(b, 0), crop(b, 4)));
    expect(await ids('/atlas?seed=5&q=U%2B306F')).toEqual(pub(crop(a, 0), crop(a, 1), crop(a, 2), crop(b, 0), crop(b, 4)));
    expect((await ids('/atlas?seed=5&grapheme=U%2B306F')).length).toBe(8);
    expect(await ids('/atlas?seed=5&document=hk:b')).toEqual(pub(crop(b, 0), crop(b, 1), crop(b, 2), crop(b, 4), crop(b, 5)));
    expect(await ids('/atlas?seed=5&document=hk:a,hk:b')).toEqual(await ids('/atlas?seed=5&document=hk:*'));
    expect((await get(env, '/atlas?seed=5&document=hk:*&limit=20')).total).toBe(15);
    expect(await ids('/atlas?seed=5&group=kanji')).toEqual(pub(crop(a, 5), crop(a, 6), crop(a, 11), crop(b, 1), crop(b, 2), crop(b, 5)));
    expect(await ids('/atlas?seed=5&state=checked')).toEqual(pub(crop(a, 2), crop(b, 1)));
    expect(await ids('/atlas?seed=5&production=printed/type')).toEqual(pub(crop(a, 3), crop(a, 4), crop(b, 4), crop(b, 5)));
    expect(await ids('/atlas?seed=5&character=は&document=hk:a')).toEqual(pub(crop(a, 0), crop(a, 1), crop(a, 2)));
    const narrowed = await get(env, '/atlas?seed=5&group=kanji&limit=2');
    expect(narrowed.total).toBe(6);
    expect(narrowed.withheld_count).toBeNull();
    expect((await get(env, '/atlas?character=は&limit=1')).withheld_count).toBe(1);
    // A book of corpus glyphs is browsed like any other: its glyphs, less the one this site may not serve.
    const sumFine = (s: Record<string, number>) => Object.values(s).reduce((a, b) => a + b, 0);
    const glyphs = await get(env, '/atlas?seed=5&document=codh:c&limit=20');
    expect([glyphs.total, glyphs.items.length, new Set(glyphs.items.map((item: any) => item.origin))]).toEqual([10, 9, new Set(['corpus'])]);
    expect(sumFine(glyphs.styles)).toBe(10);
    const mixed = await get(env, '/atlas?seed=5&document=hk:b,codh:c&limit=50');
    expect(mixed.total).toBe(15);
    expect(sumFine(mixed.styles)).toBe(15);
    const mixedFormal = await get(env, '/atlas?seed=5&document=hk:b,codh:c&style=formal&limit=50');
    expect(mixedFormal.total).toBe((mixed.styles.regular ?? 0) + (mixed.styles.ming ?? 0) + (mixed.styles.gothic ?? 0) + (mixed.styles.clerical ?? 0) + (mixed.styles.seal ?? 0));
    expect(mixedFormal.styles).toEqual(mixed.styles);
    const named = await get(env, '/atlas?seed=5&document=codh:c&character=は&limit=20');
    expect([named.total, named.items.length, new Set(named.items.map((item: any) => item.label))]).toEqual([4, 3, new Set(['は'])]);
    const family = await get(env, '/atlas?seed=5&document=codh:c&grapheme=U%2B306F&limit=20');
    expect([family.total, family.items.length]).toEqual([7, 6]);
    // Under a choice of material the books of corpus glyphs are not listed, their counts being by book alone.
    expect((await get(env, '/atlas?limit=0&production=printed/type')).documents.map((d: any) => d.id)).not.toContain('codh:c');
    expect((await get(env, '/atlas?seed=5&document=codh:c&state=checked&limit=20')).total).toBe(1);
    // A round narrowed to a book deals its collected crops alone.
    for (const seed of [5, 6]) expect((await get(env, `/atlas?purpose=review&seed=${seed}&document=codh:c&limit=5`)).items).toEqual([]);
    expect((await get(env, '/atlas?document=nowhere&limit=5')).items).toEqual([]);
    expect((await get(env, '/atlas?character=X&limit=5')).total).toBe(0);
    // Edition prefix glob (`hk:*`) and comma-separated multi-document selectors filter across multiple books.
    const hkPrefix = await get(env, '/atlas?seed=5&document=hk:*&limit=50');
    expect(hkPrefix.total).toBe(15);
    expect(new Set(hkPrefix.items.map((item: any) => item.document))).toEqual(new Set(['hk:a', 'hk:b']));
    const combined = await get(env, '/atlas?seed=5&document=hk:b,codh:c&limit=50');
    expect(combined.total).toBe(15);
    expect(new Set(combined.items.map((item: any) => item.document))).toEqual(new Set(['hk:b', 'codh:c']));
  });

  it('narrow by script style group across listings, books, graphemes, flagged view, group stats and homepage gallery', async () => {
    const { env, db, objects, a, b, c, crop, pub } = await setup((db, cPage) => {
      const pageOf = (key: string) => (db.query('SELECT id FROM pages WHERE key=?').get(key) as { id: number }).id;
      const aPage = pageOf('hk:a:1'), bPage = pageOf('hk:b:1');
      db.exec(`INSERT INTO codes VALUES('style',1,'running'),('style',2,'unassessed'),('style',6,'seal'),('style',7,'regular'),('style',8,'clerical');`);
      // Mix styles across collected crops (books a, b) and corpus glyphs (book c):
      // a0, a1 stay cursive (0); a2 running (1); a3, a4 unassessed (2); a5 regular (7); a6 clerical (8); a9 (HARD) seal (6); b0..b5 unassessed (2).
      db.exec(`UPDATE crops SET style=1 WHERE id IN (${cropId(aPage, 2)}, ${cropId(cPage, 0)});
        UPDATE crops SET style=2 WHERE id IN (${cropId(aPage, 3)}, ${cropId(aPage, 4)}, ${cropId(bPage, 0)}, ${cropId(bPage, 1)}, ${cropId(bPage, 2)}, ${cropId(bPage, 3)}, ${cropId(bPage, 4)}, ${cropId(bPage, 5)}, ${cropId(cPage, 4)}, ${cropId(cPage, 5)});
        UPDATE crops SET style=7 WHERE id IN (${cropId(aPage, 5)}, ${cropId(cPage, 6)}, ${cropId(cPage, 7)});
        UPDATE crops SET style=8 WHERE id=${cropId(aPage, 6)};
        UPDATE crops SET style=6 WHERE id=${cropId(aPage, 9)};`);
    });
    const sumFine = (s: Record<string, number>) => Object.values(s).reduce((x, y) => x + y, 0);
    // Unnarrowed listing reports fine style counts for all non-withheld collected crops (15 total).
    const all = await get(env, '/atlas?seed=5&limit=50');
    expect(all.style_groups).toEqual(['regular', 'ming', 'gothic', 'running', 'cursive', 'clerical', 'seal', 'unassessed']);
    expect(sumFine(all.styles)).toBe(all.total);

    // Filtering by fine styles (`clerical`, `seal`, `clerical,seal`, `regular`, `running`, `cursive`, `unassessed`) deals exact matching crops.
    const clericalOnly = await get(env, '/atlas?seed=5&style=clerical&limit=20');
    expect(clericalOnly.items.map((i: any) => i.id)).toEqual([publicId(crop(a, 6))]);
    const clericalAndSeal = await get(env, '/atlas?seed=5&style=clerical,seal&limit=20');
    expect(clericalAndSeal.items.map((i: any) => i.id).sort()).toEqual([publicId(crop(a, 6)), publicId(crop(a, 9))].sort());
    const runningOnly = await get(env, '/atlas?seed=5&style=running&limit=20');
    expect(runningOnly.items.map((i: any) => i.id)).toEqual([publicId(crop(a, 2))]);
    const cursiveOnly = await get(env, '/atlas?seed=5&style=cursive&limit=20');
    expect(cursiveOnly.items.map((i: any) => i.id)).not.toContain(publicId(crop(a, 2)));

    // Legacy alias `formal` still matches regular + clerical + seal + ming + gothic.
    const formalAll = await every(env, '/atlas?seed=5&style=formal', 3);
    expect(formalAll.seen.sort()).toEqual([publicId(crop(a, 5)), publicId(crop(a, 6)), publicId(crop(a, 9))].sort());

    // Multi-select script group (`group=kanji,kana`) combines both categories.
    const kanjiOnly = await get(env, '/atlas?seed=5&group=kanji&limit=50');
    const kanaOnly = await get(env, '/atlas?seed=5&group=kana&limit=50');
    const kanjiAndKana = await get(env, '/atlas?seed=5&group=kanji,kana&limit=50');
    expect(kanjiAndKana.total).toBe(kanjiOnly.total + kanaOnly.total);
    expect(kanjiAndKana.items.map((i: any) => i.id).sort()).toEqual([...kanjiOnly.items, ...kanaOnly.items].map((i: any) => i.id).sort());

    // Combined with script group and work filter.
    const formalKanji = await get(env, '/atlas?seed=5&group=kanji&style=formal&limit=20');
    expect(formalKanji.items.map((i: any) => i.id).sort()).toEqual([publicId(crop(a, 5)), publicId(crop(a, 6))].sort());
    const formalCorpusBook = await get(env, '/atlas?seed=5&document=codh:c&style=formal&limit=20');
    expect(formalCorpusBook.items.map((i: any) => i.id).sort()).toEqual([publicId(crop(c, 6)), publicId(crop(c, 7))].sort());

    // Combined with grapheme and flagged view.
    const formalFlagged = await get(env, '/atlas?seed=5&state=attention&style=formal&limit=20');
    expect(formalFlagged.items.map((i: any) => i.id).sort()).toEqual([publicId(crop(a, 6)), publicId(crop(a, 9))].sort());

    // Invalid style is rejected with 422.
    await expect(get(env, '/atlas?style=bogus')).rejects.toMatchObject({ status: 422 });

    // EXPLAIN QUERY PLAN: fine-style and multi-category queries stay on covering indexes with zero SCAN / TEMP B-TREE.
    for (const q of [
      ranges({ chars: null, book: null, books: null, category: null, categories: new Set([1, 2]), style: 'formal', styleCodes: [8], state: null, withheld: false, productions: null, named: false }, 0, [0, 1, 2], [0]),
      ranges({ chars: null, book: a, books: new Set([a]), category: null, style: 'formal', styleCodes: [8], state: null, withheld: false, productions: null, named: false }, 0, [0, 1, 2], [0]),
      ranges({ chars: null, book: null, books: null, rareFormalBooks: new Set([a]), category: null, styles: new Set(['formal', 'unassessed']), styleCodes: [2, 8], state: null, withheld: false, productions: null, named: false }, 0, [0, 1, 2], [0]),
    ]) {
      for (const r of q) {
        const plan = (db.query(`EXPLAIN QUERY PLAN SELECT id,shuffle FROM ${r.from} ORDER BY shuffle,id LIMIT 10`).all(...r.values) as { detail: string }[]).map(row => row.detail).join(' | ');
        expect(plan).toContain('USING COVERING INDEX');
        expect(plan).not.toContain('SCAN crops');
        expect(plan).not.toContain('USE TEMP B-TREE FOR ORDER BY');
      }
    }

    // Group stats include per-group fine style counts combining collected crops and corpus glyphs.
    const stats = await groupStats(env, ctx, new URL('https://glyphatlas.org/atlas/groups/stats'));
    const allGroup = stats.groups.find((g: any) => g.group === 'all');
    expect(sumFine(allGroup.styles)).toBe(allGroup.total);

    // Homepage gallery filters by style using shard style group and live D1 style.
    const entries = [
      [crop(c, 0), 10, 'kana', { id: 'codh:0', label: 'は', proxyable: true, image: '/c0.webp' }, 'cursive'],
      [crop(c, 4), 20, 'kana', { id: 'codh:4', label: '𛂞', proxyable: true, image: '/c4.webp' }, 'unassessed'],
      [crop(c, 6), 30, 'kana', { id: 'codh:6', role: 'gloss', label: '𛂞', proxyable: true, image: '/c6.webp' }, 'formal'],
    ];
    objects.set(`v3/pub/${pub}/gallery/index.json.gz`, gz({ pub, pools: { sample: { range: 100, shards: 1, glyphs: 3, categories: { kana: 3 }, styles: { cursive: 1, unassessed: 1, formal: 1 } } } }));
    objects.set(`v3/pub/${pub}/gallery/sample/0.json.gz`, gz({ pub, entries }));
    const formalSample = await gallery(env, ctx, new URLSearchParams('limit=24&seed=0&style=formal'));
    expect(formalSample.items.map((i: any) => i.id)).toEqual([publicId(crop(c, 6))]);
    expect(formalSample.items[0].role).toBe('gloss');
    const runningSample = await gallery(env, ctx, new URLSearchParams('limit=24&seed=0&style=running'));
    expect(runningSample.items.map((i: any) => i.id)).toEqual([publicId(crop(c, 0))]);
    // Several fine styles together, as Explore's style chips pick them.
    const twoSample = await gallery(env, ctx, new URLSearchParams('limit=24&seed=0&style=running,formal'));
    expect(twoSample.items.map((i: any) => i.id).sort()).toEqual([publicId(crop(c, 0)), publicId(crop(c, 6))].sort());
    await expect(gallery(env, ctx, new URLSearchParams('style=bogus'))).rejects.toMatchObject({ status: 422 });
  });

  it('show each crop with its form, dating, suspect mark and shape order', async () => {
    const { env, db, a, crop } = await setup();
    db.exec(`INSERT INTO suspects(crop,p,reads_as,label,box) VALUES(${crop(a, 0)},0.9,'ほ','は','{"x":0,"y":0,"w":1,"h":1}'),(${crop(a, 1)},0.8,'ほ','あ',NULL);
      INSERT INTO shapes VALUES(${crop(a, 0)},4);
      INSERT INTO representations(id,scheme,value) VALUES('r:1','unicode','𛂞');
      INSERT INTO forms(id,anchor,created_by,created_at) VALUES('f:1','r:1','u1','');
      INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) VALUES
        ('x','has_form','','',${crop(a, 0)},0,'single','f:1','[{"object":"f:1","confidence":null,"assertion":"c1"}]','["c1"]',
         '[{"asserted_by":"u1","standing":true,"members":[{"assertion":"c1"}]}]','r',''),
        ('y','has_form','','',${crop(a, 1)},1,'single','f:2','[{"object":"f:2","confidence":null,"assertion":"c2"}]','["c2"]','[]','r','');`);
    const items = (await get(env, '/atlas?character=は&limit=10')).items;
    const first = items.find((i: any) => i.id === publicId(crop(a, 0))), second = items.find((i: any) => i.id === publicId(crop(a, 1)));
    expect(first.suspect).toEqual({ p: 0.9, reads_as: 'ほ' });
    expect(first.shape_order).toBe(4);
    expect(first.form).toEqual({ status: 'single', values: [{ form: 'f:1', scheme: 'unicode', text: '𛂞', confidence: null }], supporting: ['c1'], by: ['u1'] });
    expect(first.dating.witness.label).toBe('1712');
    expect(first.dating.composed.label).toBe('1600-1650');
    // A mark on another label, and a claim on an earlier cut, no longer hold.
    expect(second.suspect).toBeNull();
    expect(second.form).toBeNull();
    expect(first.document).toBe('hk:a');
    expect(first.page_id).toBe('hk:a:1');
    // A redraw exposes the next cut immediately; only claims made on that cut remain visible.
    db.exec(`INSERT INTO reviews(crop,gen,at,state,x,y,w,h) VALUES(${crop(a, 0)},1,0,0,2,2,3,3);
      UPDATE current_claims SET cut=1 WHERE crop=${crop(a, 0)}`);
    const redrawn = (await get(env, '/atlas?character=は&limit=10')).items.find((i: any) => i.id === publicId(crop(a, 0)));
    expect(redrawn.form).toEqual(first.form);
  });

  it('hold a suspect mark against the crop as it shows now, relabelled or redrawn, as the old site did', async () => {
    const { env, db, a, crop } = await setup();
    // The old site's rule (index.ts before the cutover), held against the crop's record as it stood.
    const oldSuspectOf = (mark: any, item: any) => {
      if (!mark || mark.label !== item.label) return null;
      const x = mark.box, y = item.box ?? null;
      const same = x === null || y === null ? x === y : ['x', 'y', 'w', 'h'].every(k => Math.abs(Number(x[k]) - Number(y[k])) < 1e-6);
      return same ? { p: mark.p, reads_as: mark.reads_as } : null;
    };
    const cut = (slot: number) => ({ x: slot, y: 0, w: 1, h: 1 });
    const marks = [[0, 'は', cut(0)], [1, 'は', cut(1)], [2, 'は', { x: 9, y: 9, w: 3, h: 3 }], [3, 'ハ', cut(3)]] as const;
    for (const [slot, label, box] of marks) db.query('INSERT INTO suspects(crop,p,reads_as,label,box) VALUES(?,0.7,?,?,?)').run(crop(a, slot), 'ほ', label, JSON.stringify(box));
    // a0 relabelled 処; a1 redrawn elsewhere; a2 redrawn onto the box the classifier was shown; a3 as cut.
    db.exec(`UPDATE crops SET char=6, revision=1 WHERE id=${crop(a, 0)};
      INSERT INTO reviews(crop,gen,at,char,state,x,y,w,h) VALUES(${crop(a, 1)},1,0,1,0,5,5,2,2),(${crop(a, 2)},1,0,1,1,9,9,3,3);`);
    const items = (await get(env, '/atlas?document=hk:a&withheld=show&limit=20')).items;
    const shown = (slot: number) => items.find((i: any) => i.id === publicId(crop(a, slot)));
    const was = { 0: { label: '処', box: cut(0) }, 1: { label: 'は', box: { x: 5, y: 5, w: 2, h: 2 } },
      2: { label: 'は', box: { x: 9, y: 9, w: 3, h: 3 } }, 3: { label: 'ハ', box: cut(3) } } as Record<number, any>;
    for (const [slot, label, box] of marks) expect(shown(slot).suspect).toEqual(oldSuspectOf({ p: 0.7, reads_as: 'ほ', label, box }, was[slot]));
    expect([0, 1, 2, 3].map(slot => shown(slot).suspect === null)).toEqual([true, true, false, false]);
    expect(shown(1)).toMatchObject({ box: { x: 5, y: 5, w: 2, h: 2 }, box_pending: true });
    expect(shown(3).box_pending).toBeUndefined();
    expect(shown(3).context_image).toBeUndefined();
    expect(shown(3).page_image).toBeUndefined();
  });

  it('holds a cut doubt on the box it was given for, and hides it while a redrawn box waits', async () => {
    const { env, db, a, crop } = await setup();
    const box = { x: 0, y: 0, w: 1, h: 1 };
    db.query("INSERT INTO suspects(crop,p,reads_as,label,box,basis) VALUES(?,0.8,NULL,'は',?,'cut')")
      .run(crop(a, 0), JSON.stringify(box));
    const held = (await get(env, '/atlas?character=は&limit=10')).items.find((i: any) => i.id === publicId(crop(a, 0)));
    expect(held.suspect).toEqual({ p: 0.8, reads_as: null, basis: 'cut' });
    const round = async () => (await get(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&suspects=only&production=all&limit=20')).items;
    expect((await round()).some((i: any) => i.id === publicId(crop(a, 0)))).toBe(true);
    db.exec(`INSERT INTO reviews(crop,gen,at,char,state,x,y,w,h) VALUES(${crop(a, 0)},1,0,1,0,2,2,3,3)`);
    const redrawn = (await get(env, '/atlas?character=は&limit=10')).items.find((i: any) => i.id === publicId(crop(a, 0)));
    expect(redrawn.suspect).toBeNull();
    expect(redrawn.box_pending).toBe(true);
    // A redrawn box leaves the suspect-only round and its count while the mark cannot show.
    expect((await round()).some((i: any) => i.id === publicId(crop(a, 0)))).toBe(false);
    edge.clear(); // the edge keeps the hour's doubted count; a publication is what clears it
    const summary = await get(env, '/atlas?purpose=review&limit=0&state=pending&suspects=only&production=all');
    expect(summary.categories.reduce((n: number, c: any) => n + c.pending, 0)).toBe(0);
    // A cut again drops the mark at the table, as a form doubt is dropped.
    db.exec(`DELETE FROM reviews; UPDATE crops SET cut=1 WHERE id=${crop(a, 0)}`);
    expect(db.query("SELECT count(*) AS n FROM suspects WHERE crop=?").get(crop(a, 0))).toEqual({ n: 0 });
  });

  it('includes source preview bounds on listing items with pending redrawn boxes only', async () => {
    const { env, db, objects, a, crop } = await setup();
    const pendingId = crop(a, 1);
    const untouchedId = crop(a, 2);
    // Replace page a's bundle with context_image/context_box and a hosted page.photo so both in-context
    // and out-of-context redraws can be tested on the browse listing.
    const raw = await env.MEDIA.get(`v3/pages/${a}-1.json.gz`);
    const body = await new Response(new Response(await raw!.arrayBuffer()).body!.pipeThrough(new DecompressionStream('gzip'))).json() as any;
    const hostedPhoto = `/atlas/media/${'a'.repeat(64)}.webp`;
    body.page = { ...(body.page ?? {}), width: 1000, height: 1000, photo: hostedPhoto };
    for (const entry of body.crops) {
      entry.crop_box = { x: 100, y: 100, w: 50, h: 50 };
      entry.context_image = '/atlas/media/ctx-a.webp';
      entry.context_box = { x: 50, y: 50, w: 200, h: 200 };
    }
    objects.set(`v3/pages/${a}-2.json.gz`, gz(body));
    db.exec(`UPDATE pages SET rev=2 WHERE id=${a}`);

    // Pending redraw inside context_box -> uses context_image/context_box.
    db.exec(`INSERT INTO reviews(crop,gen,at,char,state,x,y,w,h) VALUES(${pendingId},1,0,1,0,80,80,40,40)`);
    let items = (await get(env, '/atlas?document=hk:a&withheld=show&limit=20')).items;
    let pending = items.find((i: any) => i.id === publicId(pendingId));
    let untouched = items.find((i: any) => i.id === publicId(untouchedId));
    expect(pending).toMatchObject({
      box: { x: 80, y: 80, w: 40, h: 40 },
      box_pending: true,
      context_image: '/atlas/media/ctx-a.webp',
      context_box: { x: 50, y: 50, w: 200, h: 200 },
      crop_box: { x: 100, y: 100, w: 50, h: 50 },
    });
    expect(pending.page_image).toBeUndefined();
    expect(untouched.crop_box).toBeUndefined();
    expect(untouched.box_pending).toBeUndefined();
    expect(untouched.context_image).toBeUndefined();
    expect(untouched.page_image).toBeUndefined();

    // Pending redraw outside context_box -> falls back to hosted page_image/page_box.
    db.exec(`UPDATE reviews SET x=400,y=400,w=60,h=70 WHERE crop=${pendingId}`);
    items = (await get(env, '/atlas?document=hk:a&withheld=show&limit=20')).items;
    pending = items.find((i: any) => i.id === publicId(pendingId));
    expect(pending).toMatchObject({
      box: { x: 400, y: 400, w: 60, h: 70 },
      box_pending: true,
      page_image: hostedPhoto,
      page_box: { x: 0, y: 0, w: 1000, h: 1000 },
    });
    expect(pending.context_image).toBeUndefined();

    // No picture holds the redraw: the published image's box is still told.
    delete body.page.photo;
    for (const entry of body.crops) { delete entry.context_image; delete entry.context_box; delete entry.image_sha256; }
    objects.set(`v3/pages/${a}-3.json.gz`, gz(body));
    db.exec(`UPDATE pages SET rev=3 WHERE id=${a}`);
    items = (await get(env, '/atlas?document=hk:a&withheld=show&limit=20')).items;
    pending = items.find((i: any) => i.id === publicId(pendingId));
    expect(pending).toMatchObject({ box_pending: true, crop_box: { x: 100, y: 100, w: 50, h: 50 } });
    expect(pending.page_image).toBeUndefined();
  });

  it('hold a doubt from a crop\'s neighbours while it keeps its label and its cut', async () => {
    const { env, db, a, crop } = await setup();
    for (const slot of [0, 1, 2, 3]) db.query("INSERT INTO suspects(crop,p,reads_as,label,box,basis) VALUES(?,0,'𛂞',?,NULL,'form')").run(crop(a, slot), slot === 3 ? 'ハ' : 'は');
    // a0 relabelled 処; a1 as cut, with the box its record gives; a2 redrawn by a reviewer; a3 cut again.
    db.exec(`UPDATE crops SET char=6, revision=1 WHERE id=${crop(a, 0)}; UPDATE crops SET cut=cut+1 WHERE id=${crop(a, 3)};
      INSERT INTO reviews(crop,gen,at,char,state,x,y,w,h) VALUES(${crop(a, 2)},1,0,1,0,5,5,2,2);`);
    const items = (await get(env, '/atlas?document=hk:a&withheld=show&limit=20')).items;
    const shown = (slot: number) => items.find((i: any) => i.id === publicId(crop(a, slot)));
    expect(shown(1).box).not.toBeNull();
    expect([0, 1, 2, 3].map(slot => shown(slot).suspect)).toEqual([null, { p: 0, reads_as: '𛂞', basis: 'form' }, null, null]);
    expect(db.query('SELECT crop FROM suspects ORDER BY crop').all().map((r: any) => r.crop)).toEqual([crop(a, 0), crop(a, 1), crop(a, 2)]);
    // A round of doubted crops alone deals the crop its neighbours doubt.
    const round = (await get(env, '/atlas?purpose=review&state=pending&grapheme=U%2B306F&suspects=only&seed=1&limit=20')).items;
    expect(round.map((i: any) => i.id)).toContain(publicId(crop(a, 1)));
  });

  it('show a flagged crop with the issue its last review gave it', async () => {
    const { env, db, a, b, crop } = await setup();
    // a6 flagged for its crop, then for its reading (an older name of the character issue); b3 merged.
    db.exec(`INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind,issue) VALUES(${crop(a, 6)},1,0,1,2,3,0,1,2),
      (${crop(a, 6)},2,0,1,2,3,0,1,6),(${crop(b, 3)},1,0,1,2,3,0,1,1),(${crop(a, 2)},1,0,1,2,3,0,0,NULL)`);
    const items = (await get(env, '/atlas?state=attention&limit=10')).items;
    const issue = (id: number) => items.find((i: any) => i.id === publicId(id)).issue;
    expect([issue(crop(a, 6)), issue(crop(b, 3)), issue(crop(a, 9))]).toEqual(['character', 'merged', null]);
    expect((await get(env, '/atlas?character=は&state=checked&limit=10')).items[0].issue).toBeNull();
    db.exec(`UPDATE events SET issue=NULL,kept_issue=3 WHERE crop=${crop(b, 3)}`);
    const kept = (await get(env, '/atlas?state=attention&limit=10')).items.find((i: any) => i.id === publicId(crop(b, 3)));
    expect(kept.issue).toBe('blank');
  });

  it('count a review at once, before the next publication', async () => {
    const { env, db, a, crop } = await setup();
    db.exec(`UPDATE crops SET state=1, revision=1 WHERE id=${crop(a, 0)};
      INSERT INTO tally VALUES(1,0,1,-1,1,2,0,0,1,-1,-1),(1,0,1,-1,1,2,0,1,1,-1,1);
      UPDATE crops SET char=6, revision=1 WHERE id=${crop(a, 8)};
      INSERT INTO tally VALUES(1,0,-1,-1,1,2,0,0,1,-1,-1),(1,0,6,-1,1,2,0,0,1,-1,1);`);
    const body = await get(env, '/atlas?limit=0');
    expect(body.counts.checked).toBe(3);
    expect(body.categories.find((c: any) => c.label === 'は')).toMatchObject({ total: 5, pending: 3, checked: 2 });
    expect(body.categories.find((c: any) => c.label === '処').total).toBe(2);
    expect((await get(env, '/atlas?character=処&limit=10')).total).toBe(2);
  });

  it('folds live corpus-glyph review deltas into per-book review counts before the next publication', async () => {
    const { env, db } = await setup();
    // Move all 9 pending corpus glyphs of Corpus C (book=3, kind=1) to checked via tally deltas.
    db.exec(`INSERT INTO tally VALUES(1,1,1,-1,3,2,0,0,1,-1,-9),(1,1,1,-1,3,2,0,1,1,-1,9)`);
    const body = await get(env, '/atlas?limit=0');
    const corpusBook = body.documents.find((d: any) => d.id === 'codh:c');
    expect(corpusBook).toMatchObject({ id: 'codh:c', total: 10, pending: 0, checked: 10, seen: 0, flagged: 0, hard: 0, skipped: 0 });
  });

  it('falls back to total-only for corpus books when books.json.gz predates corpus_states', async () => {
    const { env, objects, pub } = await setup();
    objects.set(`v3/pub/${pub}/books.json.gz`, gz({ pub, books: { 1: [12, 0], 2: [6, 0], 3: [0, 10] } }));
    const body = await get(env, '/atlas?limit=0');
    const corpusBook = body.documents.find((d: any) => d.id === 'codh:c');
    expect(corpusBook).toMatchObject({ id: 'codh:c', total: 10, pending: 0, checked: 0 });
  });
});

describe('the reviews since the publication', () => {
  it('are read from D1 once for a key, and from the edge by an isolate that does not hold it', async () => {
    const { env, db, pub } = await setup();
    let reads = 0;
    const counted = { ...env, ATLAS: { ...env.ATLAS, prepare: (sql: string) => { if (sql === tallyDeltasQuery()) reads++; return env.ATLAS.prepare(sql); } } } as Env;
    db.exec('INSERT INTO tally VALUES(1,0,1,-1,1,2,0,1,1,-1,1)');
    const first = await tallyDeltas(counted, pub, 0, 'k1');
    expect(first.map(d => [d.char, d.state, d.n])).toEqual([[1, 1, 1]]);
    expect(await tallyDeltas(counted, pub, 0, 'k1')).toBe(first);
    expect(reads).toBe(1);
    // A save moves the stamps, and its key is read afresh.
    db.exec('INSERT INTO tally VALUES(1,0,6,-1,1,2,0,0,1,-1,1)');
    expect((await tallyDeltas(counted, pub, 0, 'k2')).map(d => d.char)).toEqual([1, 6]);
    expect(reads).toBe(2);
    // The isolate holds the last key alone; the first comes back from the edge as it was read.
    expect(await tallyDeltas(counted, pub, 0, 'k1')).toEqual(first);
    expect(reads).toBe(2);
    expect([...edge.keys()].filter(url => url.includes('/_deltas/'))).toEqual(['k1', 'k2'].map(k => `https://glyphatlas.org/_deltas/${encodeURIComponent(`${pub}|0|${k}`)}?s=3`));
  });

  it('narrows tallyDeltas keys to gen:import:event:decision and shares one D1 read per request in graphemeCounts and groupStats', async () => {
    expect(deltasVersion('1:2:3:4:5:6:7:0')).toBe('1:2:3:7');
    expect(deltasVersion('1:2:3:99:88:77:7:9')).toBe('1:2:3:7');
    expect(deltasVersion('1:2:3:4:5:6:8:0')).toBe('1:2:3:8');
    expect(deltasVersion('k1')).toBe('k1');

    const { env, pub } = await setup();
    let reads = 0;
    const counted = { ...env, ATLAS: { ...env.ATLAS, prepare: (sql: string) => { if (sql === tallyDeltasQuery()) reads++; return env.ATLAS.prepare(sql); } } } as Env;
    const first = await tallyDeltas(counted, pub, 0, '1:2:3:10:0:6:7:0');
    expect(reads).toBe(1);
    // Changing only submission, undos, ledger, or damage keeps the same isolate/edge entry.
    expect(await tallyDeltas(counted, pub, 0, '1:2:3:99:5:42:7:12')).toBe(first);
    expect(reads).toBe(1);
    // Changing event or decision invalidates.
    await tallyDeltas(counted, pub, 0, '1:2:4:99:5:42:7:12');
    expect(reads).toBe(2);
    await tallyDeltas(counted, pub, 0, '1:2:4:99:5:42:8:12');
    expect(reads).toBe(3);

    // Cold graphemeCounts and groupStats each execute tallyDeltasQuery once (not 3x in parallel).
    const cold1 = await setup();
    let gReads = 0;
    const gEnv = { ...cold1.env, ATLAS: { ...cold1.env.ATLAS, prepare: (sql: string) => { if (sql === tallyDeltasQuery()) gReads++; return cold1.env.ATLAS.prepare(sql); } } } as Env;
    await graphemeCounts(gEnv, ctx, new URL('https://glyphatlas.org/atlas/graphemes/counts'));
    expect(gReads).toBe(1);

    const cold2 = await setup();
    let sReads = 0;
    const sEnv = { ...cold2.env, ATLAS: { ...cold2.env.ATLAS, prepare: (sql: string) => { if (sql === tallyDeltasQuery()) sReads++; return cold2.env.ATLAS.prepare(sql); } } } as Env;
    await groupStats(sEnv, ctx, new URL('https://glyphatlas.org/atlas/groups/stats'));
    expect(sReads).toBe(1);
  });
});

describe('the Flagged view', () => {
  it('list every crop flagged or hard to read, withheld too, those already looked at in the inspector last', async () => {
    const { env, db, a, b, crop } = await setup();
    // An inspector review of a1-6 counts; one from an undone submission, or from a round, does not.
    db.exec(`INSERT INTO events(crop,revision,cut,gen,actor,submission,at,kind) VALUES(${crop(a, 6)},1,0,1,2,3,0,1),
      (${crop(a, 9)},1,0,1,2,4,0,1),(${crop(b, 3)},1,0,1,2,2,0,1)`);
    const body = await get(env, '/atlas?state=attention&limit=10&seed=3');
    expect(body.items.map((i: any) => i.id).sort()).toEqual([crop(a, 6), crop(a, 9), crop(b, 3)].map(publicId).sort());
    expect(body.items[2].id).toBe(publicId(crop(a, 6)));
    expect(body.total).toBe(3);
    expect(body.reported_count).toBe(1);
    const hidden = await get(env, '/atlas?state=attention&reported=hide&limit=10');
    expect(hidden.total).toBe(2);
    expect(hidden.reported_count).toBe(1);
    expect((await get(env, '/atlas?state=flagged&limit=10')).items.map((i: any) => i.id).sort()).toEqual([crop(a, 6), crop(b, 3)].map(publicId).sort());
    expect((await get(env, '/atlas?state=attention&character=所&limit=10')).items.map((i: any) => i.id)).toEqual([publicId(crop(a, 6))]);
  });
});

describe('review rounds', () => {
  it('count what a round may deal: named, not withheld, in its material, with the corpus glyphs nothing has decided', async () => {
    const { env } = await setup();
    const body = await get(env, '/atlas?purpose=review&limit=0&state=pending', 'u1');
    expect(body.production).toBe('not:printed/type');
    // は: 3 pending (a0, a1, b0) + 4 corpus; 所: a5 + b2 pending, a6 flagged, b1 checked; ハ and b4, b5 are movable type.
    const of = (label: string) => body.categories.find((c: any) => c.label === label);
    expect(of('は')).toMatchObject({ grapheme: 'U+306F', pending: 7, checked: 1, total: 8 });
    expect(of('所')).toMatchObject({ pending: 2, flagged: 1, checked: 1 });
    expect(of('𛂞')).toMatchObject({ pending: 2, hard: 1 });
    expect(of('한')).toMatchObject({ pending: 1 });
    expect(of('ハ')).toBeUndefined();
    expect(body.documents).toEqual([]);
    expect(body.items).toEqual([]);
  });

  it('deal a grapheme’s collected crops, then its corpus glyphs, leaving out the reviewer’s own skips', async () => {
    const { env, db, a, b, c, crop } = await setup();
    const at = Date.now();
    db.exec(`INSERT INTO skips(crop,actor,cut,at,submission) VALUES(${crop(a, 0)},1,0,${at},1),(${crop(b, 0)},2,0,${at},2),(${crop(a, 1)},1,0,${at - 4 * 86400000},1)`);
    const round = await every(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&seed=11', 3, 'u1');
    const body = round.body;
    expect(body.grapheme).toEqual({ code_point: 'U+306F', char: 'は', members: ['は', 'ハ', '𛂞'] });
    // Another reviewer's skip first; then a1 (its skip has rested); then the corpus glyphs but the one
    // whose image may not be served.
    expect(round.seen[0]).toBe(publicId(crop(b, 0)));
    expect(round.seen.slice(1, 2)).toEqual([publicId(crop(a, 1))]);
    expect(round.seen.slice(2).sort()).toEqual([0, 1, 3, 4, 5].map(s => publicId(crop(c, s))).sort());
    expect(body.total).toBe(2 + 6);
    const counts = await get(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&limit=0', 'u1');
    expect(counts.categories.find((x: any) => x.label === 'は')).toMatchObject({ pending: 6, skipped: 1 });
    // Without a reviewer, nothing is skipped.
    expect((await every(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&seed=11', 4)).seen.length).toBe(8);
  });

  it('deal a kanji’s small seal glyphs with the rest, and a script’s round that script’s alone', async () => {
    // 所's small seal character, filed under 所, with a member that came to the table after it.
    const SEAL = '\u{3FA6A}', MEMBER = '𫠦';
    const { env } = await setup((db, page) => {
      db.exec(`UPDATE graphemes SET head=4 WHERE id=4; INSERT INTO graphemes(id,text,head) VALUES(7,'${SEAL}',4),(8,'${MEMBER}',4);`);
      const glyph = db.prepare('INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision,flags) VALUES(?,1,3,?,4,NULL,0,0,1,?,0,0,0)');
      glyph.run(cropId(page, 10), 7, 500); glyph.run(cropId(page, 11), 4, 600);
    });
    const whole = await get(env, '/atlas?purpose=review&grapheme=U%2B6240&state=pending&seed=11&limit=0');
    // The number keys follow the members, so the small seal character comes last whatever its id.
    expect(whole.grapheme.members).toEqual(['所', MEMBER, SEAL]);
    for (const production of ['handwritten', 'handwritten&group=all'])
      expect((await get(env, `/atlas?purpose=review&grapheme=U%2B6240&state=pending&seed=11&limit=0&production=${production}`)).total).toBe(1 + 2);
    // One collected 所 and its corpus glyph in the kanji round, the seal glyph in the small seal round.
    expect((await get(env, '/atlas?purpose=review&grapheme=U%2B6240&state=pending&seed=11&limit=0&production=handwritten&group=kanji')).total).toBe(1 + 1);
    expect((await get(env, '/atlas?purpose=review&grapheme=U%2B6240&state=pending&seed=11&limit=0&production=handwritten&group=seal')).total).toBe(1);
    expect((await get(env, '/atlas?purpose=review&grapheme=U%2B6240&state=pending&seed=11&limit=0&production=handwritten&group=kana')).total).toBe(0);
    // Excluding seal drops the small seal member from the round, its members list, and pending category counts.
    const noSeal = await get(env, '/atlas?purpose=review&grapheme=U%2B6240&state=pending&seed=11&limit=0&production=handwritten&group=not:seal');
    expect([noSeal.grapheme.members, noSeal.total]).toEqual([['所', MEMBER], 1 + 1]);
    const noSealCounts = await get(env, '/atlas?purpose=review&limit=0&state=pending&production=handwritten&group=not:seal');
    expect(noSealCounts.categories.find((x: any) => x.label === SEAL)).toBeUndefined();
    expect(noSealCounts.categories.find((x: any) => x.label === '所')).toMatchObject({ grapheme: 'U+6240', pending: 2 });
    // Asked for by its small seal character, a round is that character's.
    const asked = await get(env, `/atlas?purpose=review&grapheme=U%2B3FA6A&state=pending&seed=11&limit=0&production=handwritten`);
    expect([asked.grapheme, asked.total]).toEqual([{ code_point: 'U+3FA6A', char: SEAL, members: [SEAL] }, 1]);
    // Each character counts under the grapheme, so the interface's rounds hold both.
    const counts = await get(env, '/atlas?purpose=review&limit=0&state=pending&production=handwritten');
    expect(counts.categories.find((x: any) => x.label === SEAL)).toMatchObject({ grapheme: 'U+6240', pending: 1 });
  });

  it('excludes and combines script style groups in review rounds and category counts', async () => {
    const { env } = await setup();
    const all = await every(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&seed=11&production=all', 10);
    const cursive = await every(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&seed=11&production=all&style=cursive', 10);
    const noCursive = await every(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&seed=11&production=all&style=not:cursive', 10);
    const explicit = await every(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&seed=11&production=all&style=formal,unassessed', 10);
    expect(noCursive.seen).toEqual(explicit.seen);
    expect(noCursive.seen.length + cursive.seen.length).toBe(all.seen.length);
    expect(noCursive.seen.every((id: string) => !cursive.seen.includes(id))).toBe(true);
    const countsAll = await get(env, '/atlas?purpose=review&limit=0&state=pending&production=all');
    const countsNoCursive = await get(env, '/atlas?purpose=review&limit=0&state=pending&production=all&style=not:cursive');
    const countsCursive = await get(env, '/atlas?purpose=review&limit=0&state=pending&production=all&style=cursive');
    expect(countsNoCursive.counts.pending + countsCursive.counts.pending).toBe(countsAll.counts.pending);
    await expect(get(env, '/atlas?purpose=review&limit=0&style=not:cursive,not:running,not:unassessed,not:formal')).rejects.toMatchObject({ status: 422 });
  });

  it('deal a member’s crops alone under its key, on every page, whatever a claim files them under', async () => {
    const { env, db } = await setup();
    const key = 'U%2B1B09E', dealt = async (round: string) => every(env, `/atlas?purpose=review&grapheme=${round}&state=pending&seed=11`, 1);
    const member = await dealt(key), family = await dealt('U%2B306F');
    expect(member.body.grapheme).toEqual({ code_point: 'U+1B09E', char: '𛂞', members: ['𛂞'] });
    expect(member.seen.length).toBeGreaterThan(1);
    expect(member.seen.every((id: string) => family.seen.includes(id))).toBe(true);
    expect(family.seen.length).toBeGreaterThan(member.seen.length);
    // A round goes by what its crops are written as: one claimed for 所 stays, and 所's round does not gain it.
    const there = (await dealt('U%2B6240')).seen;
    for (const id of member.seen) db.prepare(`INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at)
      VALUES(?,'has_grapheme','','',?,0,'asserted','U+6240','[]','[]','[]','r','2026-11-24')`).run(id, cropOf(id));
    expect([(await dealt(key)).seen, (await dealt('U%2B6240')).seen]).toEqual([member.seen, there]);
  });

  it('never deal a crop no one has read, which browsing shows', async () => {
    const { env, a, crop } = await setup();
    const unread = publicId(crop(a, 8));
    expect((await every(env, '/atlas?seed=3', 6)).seen).toContain(unread);
    const round = await every(env, '/atlas?purpose=review&production=all&seed=3', 6);
    expect(round.seen).not.toContain(unread);
    expect(round.seen.length).toBe(14);
  });

  it('deal a round’s reference crops of one state, a member’s its own, and refuse a deep page', async () => {
    const { env, a, crop } = await setup();
    expect((await get(env, '/atlas?purpose=review&grapheme=U%2B306F&state=checked&limit=10')).items.map((i: any) => i.id)).toEqual([publicId(crop(a, 2))]);
    const member = await get(env, '/atlas?purpose=review&grapheme=U%2B30CF&state=checked&limit=10');
    expect([member.grapheme, member.items]).toEqual([{ code_point: 'U+30CF', char: 'ハ', members: ['ハ'] }, []]);
    for (const bad of ['x', '1.c.5.1', '0.a.5', '99999', '0.a.5.0'])
      await expect(get(env, `/atlas?purpose=review&grapheme=U%2B306F&cursor=${bad}`)).rejects.toThrow('Invalid cursor.');
    // A grapheme the table lacks is its own text.
    expect((await get(env, '/atlas?purpose=review&grapheme=U%2B3042&limit=10')).grapheme.members).toEqual(['あ']);
  });
});

describe('rounds by priority', () => {
  it('deal on four seeds in five each priority in turn, on the fifth all together', async () => {
    const { env, db, a, b, c, crop } = await setup();
    db.exec(`UPDATE crops SET priority=2 WHERE id=${crop(a, 0)}; UPDATE crops SET priority=0 WHERE id=${crop(a, 1)}`);
    for (const seed of [11, 12, 13, 14]) {
      const { seen } = await every(env, `/atlas?purpose=review&grapheme=U%2B306F&state=pending&seed=${seed}`, 2);
      expect(seen.slice(0, 3)).toEqual([publicId(crop(a, 1)), publicId(crop(b, 0)), publicId(crop(a, 0))]);
      expect(seen.slice(3).sort()).toEqual([0, 1, 3, 4, 5].map(s => publicId(crop(c, s))).sort());
    }
    // The fifth seed deals the collected crops in shuffle order from its point, whatever their priority.
    const rotated = (seed: number) => [crop(a, 0), crop(a, 1), crop(b, 0)]
      .map(id => [id, (db.query('SELECT shuffle FROM crops WHERE id=?').get(id) as { shuffle: number }).shuffle] as const)
      .sort((x, y) => (x[1] - seed + 2 ** 31) % 2 ** 31 - (y[1] - seed + 2 ** 31) % 2 ** 31).map(([id]) => publicId(id));
    for (const seed of [10, 2 ** 30 + 1]) expect((await every(env, `/atlas?purpose=review&grapheme=U%2B306F&state=pending&seed=${seed}`, 2)).seen.slice(0, 3))
      .toEqual(rotated(seed));
  });
});

describe('rounds of doubted crops', () => {
  // は: a1 and b0 doubted, a0 marked under a label it no longer holds, the corpus glyph c1 doubted.
  const marked = async () => {
    const found = await setup(), { db, a, b, c, crop } = found;
    const text = (id: number) => (db.query('SELECT g.text FROM crops k JOIN graphemes g ON g.id=k.char WHERE k.id=?').get(id) as { text: string }).text;
    for (const id of [crop(a, 1), crop(b, 0), crop(c, 1)]) db.query('INSERT INTO suspects(crop,p,reads_as,label,box) VALUES(?,0.01,NULL,?,NULL)').run(id, text(id));
    db.query('INSERT INTO suspects(crop,p,reads_as,label,box) VALUES(?,0.01,NULL,?,NULL)').run(crop(a, 0), '別');
    // A doubted crop nobody may be dealt: one flagged, one withheld.
    for (const id of [crop(a, 6), crop(a, 10)]) db.query('INSERT INTO suspects(crop,p,reads_as,label,box) VALUES(?,0.01,NULL,?,NULL)').run(id, text(id));
    return found;
  };
  const path = '/atlas?purpose=review&grapheme=U%2B306F&state=pending';
  it('deal them before the rest of the collected crops and of the corpus glyphs, each crop once', async () => {
    const { env, a, b, c, crop } = await marked();
    for (const seed of [11, 12, 13, 14]) for (const limit of [1, 2, 20]) {
      const { seen } = await every(env, `${path}&seed=${seed}`, limit);
      expect(seen.slice(0, 2).sort()).toEqual([crop(a, 1), crop(b, 0)].map(publicId).sort());
      expect(seen.slice(2, 4)).toEqual([crop(a, 0), crop(c, 1)].map(publicId));
      expect(new Set(seen).size).toBe(seen.length);
      expect(seen.length).toBe(8);
    }
    // The fifth seed deals the collected crops together, doubted or not.
    const together = await every(env, `${path}&seed=10`, 3);
    expect(new Set(together.seen).size).toBe(8);
    // The marks change no count: one of the nine is a corpus glyph whose image may not be shown.
    expect((await every(env, `${path}&seed=11`, 20)).body.total).toBe(9);
  });
  it('deal the agreed crops last on every seed, a doubted one still first, and count them all', async () => {
    const { env, db, a, b, crop } = await marked();
    const text = (id: number) => (db.query('SELECT g.text FROM crops k JOIN graphemes g ON g.id=k.char WHERE k.id=?').get(id) as { text: string }).text;
    // a0 and the doubted a1 are agreed; b0 is agreed under a label it no longer holds.
    for (const id of [crop(a, 0), crop(a, 1)]) db.query('INSERT INTO agreed VALUES(?,?)').run(id, text(id));
    db.query('INSERT INTO agreed VALUES(?,?)').run(crop(b, 0), '別');
    // A crop whose box is repaired loses its mark.
    db.query('INSERT INTO agreed VALUES(?,?)').run(crop(a, 6), text(crop(a, 6)));
    db.query('UPDATE crops SET cut=cut+1 WHERE id=?').run(crop(a, 6));
    expect(db.query('SELECT count(*) AS n FROM agreed WHERE crop=?').get(crop(a, 6))).toEqual({ n: 0 });
    for (const seed of [10, 11, 12]) for (const limit of [1, 3, 20]) {
      const { seen, body } = await every(env, `${path}&seed=${seed}`, limit);
      expect(seen.length).toBe(8);
      expect(new Set(seen).size).toBe(8);
      expect(body.total).toBe(9);
      // The fifth seed deals the doubted with the rest, so its agreed a1 comes last beside a0.
      if (seed === 10) expect(seen.slice(-2).sort()).toEqual([crop(a, 0), crop(a, 1)].map(publicId).sort());
      else {
        expect(seen.at(-1)).toBe(publicId(crop(a, 0)));
        expect(seen.slice(0, 2).sort()).toEqual([crop(a, 1), crop(b, 0)].map(publicId).sort());
      }
    }
  });
  it('deal them alone when asked, uncounted, under the marks their characters hold', async () => {
    const { env, a, b, c, crop } = await marked();
    for (const seed of [10, 11]) {
      const { seen, body } = await every(env, `${path}&seed=${seed}&suspects=only`, 1);
      expect(seen.slice(0, 2).sort()).toEqual([crop(a, 1), crop(b, 0)].map(publicId).sort());
      expect(seen.slice(2)).toEqual([publicId(crop(c, 1))]);
      expect(body.total).toBeNull();
    }
    const summary = await get(env, '/atlas?purpose=review&limit=0&state=pending&suspects=only&production=all');
    expect(summary.categories.map((x: any) => [x.label, x.pending])).toEqual([['は', 3]]);
    // A material narrows them, and other states are not narrowed.
    expect((await get(env, '/atlas?purpose=review&limit=0&state=pending&suspects=only&production=handwritten')).categories.map((x: any) => x.pending)).toEqual([1]);
    const states = async (more: string) => (await get(env, `/atlas?purpose=review&grapheme=U%2B306F&state=checked&limit=5&seed=1${more}`)).items.map((x: any) => x.id);
    expect(await states('&suspects=only')).toEqual(await states(''));
    // Browsing is not narrowed by the marks.
    expect((await get(env, '/atlas?suspects=only&limit=1')).total).toBeGreaterThan(3);
  });
});

describe('a listing ends where the index does', () => {
  it('when D1 holds more crops than the answer counts, or fewer', async () => {
    const { env, db, a, b, c, crop } = await setup();
    // A withheld crop the publication counted as withheld is shown since, and another is gone.
    db.exec(`UPDATE crops SET quiz=1 WHERE id=${crop(a, 7)}; DELETE FROM crops WHERE id=${crop(b, 5)}`);
    const { seen, body } = await every(env, '/atlas?seed=77', 4);
    expect(seen).toContain(publicId(crop(a, 7)));
    expect(seen).not.toContain(publicId(crop(b, 5)));
    expect(seen.length).toBe(15);
    expect(body.total).toBe(15);
    const round = await every(env, '/atlas?purpose=review&grapheme=U%2B6240&state=pending&production=all&seed=3', 1);
    expect(round.seen.sort()).toEqual([crop(a, 5), crop(a, 7), crop(b, 2), crop(c, 8)].map(publicId).sort());
  });

  it('in code-point order, when the counts are fewer than the crops or more', async () => {
    const { env, db } = await setup();
    const browse: Filter = { chars: null, book: null, category: null, state: null, withheld: false, productions: null, named: false };
    const of = (char: number) => (db.query(`SELECT id FROM crops WHERE char=? AND kind=0 AND quiz=1 ORDER BY shuffle,id`).all(char) as { id: number }[]).map(row => row.id);
    const points = (char: number) => [...(db.query('SELECT text FROM graphemes WHERE id=?').get(char) as { text: string }).text].map(c => c.codePointAt(0)!);
    const whole = [...of(1), ...of(2), ...of(6), ...of(4), ...of(3)];
    // Counted too few, a read of several characters together comes back fuller than the room it was given;
    // counted too many, a page reads on past them.
    for (const counts of [[1, 1, 1, 1, 1], [9, 9, 9, 9, 9], [1, 7, 1, 2, 1]]) {
      const order = [1, 2, 6, 4, 3].map((char, i) => ({ char, n: counts[i], at: points(char) }));
      for (const limit of [1, 2, 3, 5, 8, 20]) {
        const seen: number[] = [];
        let place = codeCursorOf(null), pages = 0;
        for (;;) {
          const dealt = await codePage(env, order, browse, [], [1], place, limit, new Set());
          expect(dealt.ids.length).toBeLessThanOrEqual(limit);
          seen.push(...dealt.ids);
          if (dealt.next === null) break;
          place = codeCursorOf(dealt.next);
          if (++pages > 40) throw new Error('the listing does not end');
        }
        expect(seen).toEqual(whole);
      }
    }
    // The order moves between two pages: a character before the cursor gains its first crop, or the
    // one a page stopped in loses its last. The cursor names a character, so neither repeats nor skips the rest.
    const order = [1, 2, 6, 4, 3].map(char => ({ char, n: of(char).length, at: points(char) }));
    const first = await codePage(env, order, browse, [], [1], codeCursorOf(null), 6, new Set());
    expect(first.ids).toEqual(whole.slice(0, 6));
    const gained = [{ char: 99, n: 1, at: [0x3042] }, ...order];
    expect((await codePage(env, gained, browse, [], [1], codeCursorOf(first.next), 60, new Set())).ids).toEqual(whole.slice(6));
    const middle = await codePage(env, order, browse, [], [1], codeCursorOf(null), 3, new Set());
    expect(middle.ids).toEqual(whole.slice(0, 3));
    const lost = order.filter(entry => entry.char !== 1);
    expect((await codePage(env, lost, browse, [], [1], codeCursorOf(middle.next), 60, new Set())).ids).toEqual(whole.slice(5));
  });

  it('count a character by its cells and the signed reviews since, and work the order out again for a writer', async () => {
    const cell = (char: number, n: number, state = 0) => ({ char, book: 1, production: 1, category: 2, style: null, state, quiz: 1, n });
    const browse: Filter = { chars: null, book: null, category: null, state: null, withheld: false, productions: null, named: false };
    const chars = new Map([[1, { text: '所' }], [2, { text: '処' }], [3, { text: '𠀀' }]]);
    // 所 had one pending crop, reviewed since; 処's only crop was relabelled away.
    const order = codeOrder([cell(1, 1), cell(1, -1), cell(1, 1, 1), cell(2, 1), cell(2, -1), cell(3, 2)], chars, browse);
    expect(order.map(({ char, n }) => [char, n])).toEqual([[1, 1], [3, 2]]);
    // The publication ranks the graphemes: 𠀀's two crops before 所's one, though reviews since gave 所 three
    // more; the counts and the heading's crops are as they stand.
    const pub = [cell(1, 1), cell(3, 2)], since = [cell(1, 3, 1)];
    const ranked = codeOrder([...pub, ...since], new Map([[1, { text: '所', grapheme: 'U+6240' }], [3, { text: '𠀀', grapheme: 'U+20000' }]]), browse, 'most', pub.length);
    expect(ranked.map(({ text, n, head, total }) => [text, n, head, total])).toEqual([['𠀀', 2, '𠀀', 2], ['所', 4, '所', 4]]);
    let worked = 0;
    const work = () => (worked++, order);
    for (const lag of ['60', '60', '0', '0']) await codeOrderKept({ CATALOGUE_LAG: lag } as unknown as Env, 'kx', work, 1e12);
    expect(worked).toBe(3);
  });

  it('count a work\'s characters from its own index range', async () => {
    const { db } = await setup();
    for (const style of [null, 'cursive'] as const) {
      const sql = workCharsQuery({ chars: null, book: 3, category: null, style, state: null, withheld: false, productions: null, named: false }, 3);
      const plan = (db.query(`EXPLAIN QUERY PLAN ${sql.sql}`).all(...sql.values) as { detail: string }[]).map(row => row.detail).join(' ');
      expect(plan).toContain('USING COVERING INDEX crop_book_style (book=?');
      expect(plan).not.toMatch(/SCAN crops(?! USING)/);
    }
  });

  it('read the characters of a style together within that style', async () => {
    const { db } = await setup();
    const sql = codeGroupQuery({ chars: null, book: null, category: null, style: 'cursive', state: null, withheld: false, productions: null, named: false });
    const plan = (db.query(`EXPLAIN QUERY PLAN ${sql.sql}`).all(JSON.stringify([1, 4]), ...sql.values, 10) as { detail: string }[]).map(row => row.detail).join(' ');
    expect(plan).toContain('INDEX crop_deal_style (char=? AND kind=? AND <expr>=?)');
  });
});

describe('what an isolate holds', () => {
  function counted(env: Env) {
    const sql: string[] = [];
    const atlas = (env as any).ATLAS;
    return { sql, env: { ...env, ATLAS: { prepare: (q: string) => (sql.push(q), atlas.prepare(q)), batch: atlas.batch } } as unknown as Env };
  }
  it('reads others’ skips only for a page of crops, and the tally once while the catalogue stands', async () => {
    const { env: base } = await setup();
    const { sql, env } = counted(base);
    await get(env, '/atlas?purpose=review&limit=0&state=pending', 'u1');
    expect(sql.filter(q => q.includes('k.actor NOT IN'))).toEqual([]);
    for (let i = 0; i < 2; i++) await get(env, '/atlas?purpose=review&grapheme=U%2B306F&state=pending&limit=4', 'u1');
    expect(sql.filter(q => q.includes('k.actor NOT IN')).length).toBe(1);
    expect(sql.filter(q => q.includes('FROM tally')).length).toBe(1);
  });

  it('serves a page bundle the edge holds without reading R2, and keeps each one it reads', async () => {
    const { env, objects, a } = await setup();
    const key = bundleKey(a, 1), bytes = objects.get(key)!;
    // A bundle read from R2 is put at the edge.
    expect((await bundle(env, a, 1))!.bySlot.size).toBe(12);
    expect(await (globalThis as any).caches.default.match(new Request(`https://glyphatlas.org/_bundles/${key}`))).toBeTruthy();
    // A page whose bundle only the edge holds.
    const other = a + 100000;
    await (globalThis as any).caches.default.put(new Request(`https://glyphatlas.org/_bundles/${bundleKey(other, 1)}`), new Response(bytes));
    expect((await bundle(env, other, 1))!.bySlot.size).toBe(12);
    expect(objects.has(bundleKey(other, 1))).toBe(false);
  });
});

describe('the queries', () => {
  it('read every listing range from its index, in its order', async () => {
    const { db, env } = await setup();
    void env;
    const plan = (sql: string, values: unknown[]) => (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...(values as any[])) as { detail: string }[]).map(r => r.detail).join(' | ');
    const base: Filter = { chars: null, book: null, category: null, state: null, withheld: false, productions: new Set([2, 4]), named: false };
    for (const [filter, kind, index, tier] of [[base, 0, 'crop_listing_style', false], [{ ...base, category: 2 }, 0, 'crop_listing_style', false],
      [{ ...base, state: 1, named: true }, 0, 'crop_listing_style', false], [{ ...base, chars: new Set([1, 2]) }, 0, 'crop_deal', false],
      [{ ...base, chars: new Set([1]), state: 0, named: true }, 1, 'crop_char', true], [{ ...base, book: 1 }, 0, 'crop_book_style', false],
      [{ ...base, book: 3 }, 0, 'crop_book_style', false],
      [{ ...base, books: new Set([1, 2]) }, 0, 'crop_book_style', false],
      [{ ...base, books: new Set([1, 2]), style: 'formal' }, 0, 'crop_book_style', false],
      [{ ...base, style: 'cursive' }, 0, 'crop_listing_style', false],
      [{ ...base, category: 2, style: 'formal' }, 0, 'crop_listing_style', false],
      [{ ...base, book: 1, style: 'unassessed' }, 0, 'crop_book_style', false],
      [{ ...base, book: 3, style: 'formal' }, 0, 'crop_book_style', false],
      [{ ...base, chars: new Set([1, 2]), style: 'cursive' }, 0, 'crop_deal_style', false],
      [{ ...base, chars: new Set([1, 2]), styles: new Set(['unassessed', 'formal']) }, 0, 'crop_deal_style', false],
      [{ ...base, styles: new Set(['unassessed', 'formal']) }, 0, 'crop_listing_style', false],
      [{ ...base, book: 3, styles: new Set(['unassessed', 'formal']) }, 0, 'crop_book_style', false]] as [Filter, 0 | 1, string, boolean][]) {
      const texts = new Map([[1, 'は']]);
      for (const range of [...ranges(filter, kind, [2, 3, 5], tier ? [0] : [0, 1, 2], tier, filter.book === 3),
        ...(filter.chars ? ([[true, null], [false, null], [false, false], [false, true], [null, false], [null, true]] as const)
          .flatMap(([marked, agreed]) => ranges(filter, kind, [2, 3, 5], [0, 1, 2], tier, false, { marked, agreed, texts })) : [])]) for (const [side, after] of [['>=', false], ['<', true], ['>=', true]] as const) {
        const detail = plan(sideQuery(range, side, after), [...range.values, 0, ...(after ? [5, 9] : []), 10]);
        if (index === 'crop_char') expect(detail).toMatch(/USING (?:COVERING )?INDEX crop_char/);
        else expect(detail).toContain(`USING COVERING INDEX ${index}`);
        expect(detail).not.toContain('TEMP B-TREE');
        expect(detail).not.toMatch(/SCAN crops(?! USING)/);
      }
    }
    const counting = bookGlyphsQuery({ ...base, book: 3, state: 1 });
    expect(plan(counting.sql, counting.values)).toContain('USING COVERING INDEX crop_book_style');
    expect(plan(counting.sql, counting.values)).not.toMatch(/SCAN crops(?! USING)/);
    // The count reads no more than the cap of the book's rows, whatever the filter keeps.
    expect(counting.sql).toContain(`LIMIT ${BOOK_ROWS}) WHERE kind=1`);
    const countingStyled = bookGlyphsQuery({ ...base, book: 3, state: 1, style: 'formal' });
    expect(plan(countingStyled.sql, countingStyled.values)).toContain('USING COVERING INDEX crop_book_style');
    expect(plan(countingStyled.sql, countingStyled.values)).not.toMatch(/SCAN crops(?! USING)/);
    expect(countingStyled.sql).toContain(`LIMIT ${BOOK_ROWS}) WHERE kind=1`);
    for (const q of [
      bookGlyphsQuery({ ...base, books: new Set([1, 3]), style: 'formal' }),
      bookGlyphsQuery({ ...base, book: 3, state: 1, styles: new Set(['unassessed', 'formal']) }),
      bookGlyphsStylesQuery({ ...base, book: 3 }),
      bookGlyphsStylesQuery({ ...base, books: new Set([1, 3]) }),
    ]) {
      expect(plan(q.sql, q.values)).toContain('USING COVERING INDEX crop_book_style');
      expect(plan(q.sql, q.values)).not.toMatch(/SCAN crops(?! USING)/);
      expect(q.sql).toContain(`LIMIT ${BOOK_ROWS}) WHERE kind=1`);
    }
    const flagged = flaggedQuery({ ...base, withheld: true, chars: new Set([4]) });
    expect(plan(flagged.sql, flagged.values)).toContain('crop_flagged');
    expect(plan(flagged.sql, flagged.values)).toContain('sqlite_autoindex_events_1');
    const flaggedStyled = flaggedQuery({ ...base, withheld: true, style: 'cursive' });
    expect(plan(flaggedStyled.sql, flaggedStyled.values)).toContain('crop_flagged');
    expect(plan(flaggedStyled.sql, flaggedStyled.values)).not.toMatch(/SCAN crops(?! USING)/);
    for (const [sql, values, wanted] of [
      [ownSkipsQuery(), ['u1', 0], 'SEARCH k USING INDEX skip_actor'], [othersSkipsQuery(), ['u1'], 'SEARCH c USING INTEGER PRIMARY KEY'],
      [tallyDeltasQuery(), [3], 'USING PRIMARY KEY (gen>?)'],
      [charsQuery(), ['[1]'], 'SEARCH g USING INTEGER PRIMARY KEY'], [bookDatesQuery(), ['[1]'], 'SEARCH d USING PRIMARY KEY (book=?)'],
      [booksQuery(), ['[1]'], 'SEARCH books USING INTEGER PRIMARY KEY'], [graphemeQuery(), ['は'], 'USING INDEX sqlite_autoindex_graphemes_1'],
      [membersQuery(), [1], 'grapheme_head'], [familyQuery(), ['は'], 'grapheme_head'], [familyQuery(), ['は'], 'USING INDEX sqlite_autoindex_graphemes_1'], [datingQuery(), ['["hk:a"]'], 'SEARCH d USING PRIMARY KEY (book=?)'],
      [cropSlotsQuery(), ['[1]', 'has_form'], 'current_claim_crop'], [corpusFormsQuery(), ['[1]'], 'SEARCH g USING INTEGER PRIMARY KEY'],
      [doubtedQuery(), [], 'SEARCH c USING INTEGER PRIMARY KEY'],
      [marksQuery(), ['[1]'], 'SEARCH s USING INTEGER PRIMARY KEY'], [reviewedQuery(), ['[1]'], 'SEARCH e USING INDEX sqlite_autoindex_events_1 (crop=?)'],
      [reviewedQuery(), ['[1]'], 'SEARCH r USING INTEGER PRIMARY KEY']] as [string, unknown[], string][]) {
      const detail = plan(sql, values);
      expect(detail).toContain(wanted);
      expect(detail).not.toMatch(/SCAN (c|crops|g|graphemes|d|book_dates|books)\b(?! USING)/);
    }
    // `skips` keeps 90 days of rounds' skips and is read whole for others' skips; every other table by key.
    expect(plan(othersSkipsQuery(), ['u1'])).toMatch(/SCAN k/);
    expect(REVIEWED_IN_INSPECTOR).toContain('e.crop=c.id');
  });

  it('plans kind=0 deal queries cleanly against pre-0066 WHERE kind < 2 indexes for zero-downtime rollout', async () => {
    const { db } = await setup();
    db.exec('DROP INDEX IF EXISTS crop_deal');
    db.exec('CREATE INDEX crop_deal ON crops(char, kind, priority, shuffle, id, quiz, state, production) WHERE kind < 2 AND char IS NOT NULL');
    db.exec('DROP INDEX IF EXISTS crop_deal_style');
    db.exec(`CREATE INDEX crop_deal_style ON crops(char, kind, ${STYLE_GROUP_EXPR}, shuffle, id, quiz, state, production, book, category, style) WHERE kind < 2 AND char IS NOT NULL`);
    const plan = (sql: string, values: unknown[]) => (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...(values as any[])) as { detail: string }[]).map(r => r.detail).join(' | ');
    const base: Filter = { chars: null, book: null, category: null, state: null, withheld: false, productions: new Set([2, 4]), named: false };
    for (const [filter, idx] of [
      [{ ...base, chars: new Set([1]) }, 'crop_deal'],
      [{ ...base, chars: new Set([1]), style: 'cursive' }, 'crop_deal_style'],
    ] as [Filter, string][]) {
      for (const range of ranges(filter, 0, [2, 3, 5], [0, 1, 2])) {
        const detail = plan(sideQuery(range, '>=', false), [...range.values, 0, 10]);
        expect(detail).toContain(`USING COVERING INDEX ${idx}`);
        expect(detail).not.toContain('TEMP B-TREE');
      }
    }
  });

  it('deal several ranges as one, from the seed’s point round past the highest, each page after the last', async () => {
    const { env } = await setup();
    const filter: Filter = { chars: null, book: null, category: null, state: null, withheld: true, productions: null, named: false };
    const stages: Stage[] = [{ list: ranges(filter, 0, [2, 3, 5], [0, 1, 2]) }];
    const whole: number[] = [];
    let cursor: string | null = null;
    do { const got = await page(env, stages, 2 ** 30, cursor, 4, new Set()); whole.push(...got.ids); cursor = got.next; } while (cursor);
    expect(new Set(whole).size).toBe(18);
    expect((await page(env, stages, 2 ** 30, null, 18, new Set())).ids).toEqual(whole);
    // A page that fills at the end of the last stage still names a next one; it holds none.
    const all = await page(env, stages, 2 ** 30, null, 18, new Set());
    expect(all.next === null || (await page(env, stages, 2 ** 30, all.next, 5, new Set())).ids.length === 0).toBe(true);
    expect(cursorOf(cursorText(3, { side: 'b', shuffle: 7, id: whole[0] }))).toEqual({ stage: 3, place: { side: 'b', shuffle: 7, id: whole[0] } });
  });

  it('pins STYLE_GROUP_EXPR to 0031_browse_style.sql and requires cost estimates on future large-table CREATE INDEX migrations', () => {
    const atlasDir = new URL('../../migrations-atlas/', import.meta.url);
    const browseStyleSql = readFileSync(new URL('0031_browse_style.sql', atlasDir), 'utf8');
    const exprMatches = browseStyleSql.match(new RegExp(STYLE_GROUP_EXPR.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'g')) ?? [];
    expect(exprMatches).toHaveLength(3);

    const needsCost = (sql: string) => /CREATE\s+(?:UNIQUE\s+)?INDEX\b[\s\S]*?\bON\s+(?:["`[]?(?:crops|runs)["`\]]?)(?![\w$])/i.test(sql);
    const hasCost = (sql: string) => /--\s*cost:\s*[^\n]*\d[\d.,kKmM]*[^\n]*\$\d/i.test(sql);

    expect(needsCost('CREATE INDEX x ON "crops"(shuffle);')).toBe(true);
    expect(needsCost('CREATE INDEX x ON [runs](first);')).toBe(true);
    expect(needsCost('CREATE INDEX x ON books(key);')).toBe(false);
    expect(hasCost('-- cost:')).toBe(false);
    expect(hasCost('-- cost: ~681k rows ($0.68)')).toBe(true);

    for (const dirName of ['migrations-atlas', 'migrations-atlas-runs'] as const) {
      const dir = new URL(`../../${dirName}/`, import.meta.url);
      for (const file of readdirSync(dir).filter(f => /^\d{4}_.*\.sql$/.test(f)).sort()) {
        const num = Number(file.slice(0, 4));
        if (dirName === 'migrations-atlas' && num <= 31) continue;
        if (dirName === 'migrations-atlas-runs' && num <= 1) continue;
        const sql = readFileSync(new URL(file, dir), 'utf8');
        if (needsCost(sql)) {
          expect(hasCost(sql), `${dirName}/${file} creates an index on crops/runs without a -- cost: row/dollar estimate`).toBe(true);
        }
      }
    }
  });

  it('reads every order=page query from an existing covering or primary-key index with zero temp B-tree, and fails if pages_book is dropped', async () => {
    const { db } = await setup();
    const plan = (sql: string, values: unknown[] = []) => {
      const stmt = db.prepare(`EXPLAIN QUERY PLAN ${sql}`);
      try { return (stmt.all(...(values as any[])) as { detail: string }[]).map(r => r.detail).join(' | '); }
      finally { stmt.finalize(); }
    };
    const base: Filter = { chars: null, book: 1, books: new Set([1]), category: null, state: null, withheld: false, productions: null, named: false };

    const pagesPlan = plan(bookPagesQuery(), [1]);
    expect(pagesPlan).toContain('USING COVERING INDEX pages_book');
    expect(pagesPlan).not.toContain('TEMP B-TREE');

    const range = pageCropsRangeQuery(base);
    const rangePlan = plan(range.sql, [1 * 2 ** 24, 2 * 2 ** 24, 1, ...range.values]);
    expect(rangePlan).toContain('USING INTEGER PRIMARY KEY');
    expect(rangePlan).not.toContain('TEMP B-TREE');
    expect(rangePlan).not.toMatch(/SCAN crops(?! USING)/);

    const charQ = bookCharCropsQuery({ ...base, chars: new Set([1, 2]) }, 1);
    const charPlan = plan(charQ.sql, charQ.values);
    expect(charPlan).toContain('USING COVERING INDEX crop_char_book');
    expect(charPlan).not.toContain('TEMP B-TREE');
    expect(charPlan).not.toMatch(/SCAN crops(?! USING)/);

    const allQ = bookAllCropsQuery({ ...base, style: 'formal' }, 1);
    const allPlan = plan(allQ.sql, allQ.values);
    expect(allPlan).toContain('USING COVERING INDEX crop_book_style');
    expect(allPlan).not.toContain('TEMP B-TREE');
    expect(allPlan).not.toMatch(/SCAN crops(?! USING)/);

    const corpusQ = corpusPageCropsQuery(base, 3);
    const corpusPlan = plan(corpusQ.sql, [JSON.stringify([1, 2]), ...corpusQ.values]);
    expect(corpusPlan).toContain('SEARCH c USING INTEGER PRIMARY KEY');
    expect(corpusPlan).not.toContain('TEMP B-TREE');

    // Prove the guard fails if `pages_book` is missing.
    db.exec('DROP INDEX pages_book');
    const withoutIndex = plan(bookPagesQuery(), [1]);
    expect(withoutIndex).not.toContain('USING COVERING INDEX pages_book');
    expect(withoutIndex).toMatch(/SCAN pages/);
  });

});

describe('page typesetting / reading order (order=page)', () => {
  it('lists a book in published page.crops order across pages and page sizes, and falls back without a book', async () => {
    const { env, a, crop } = await setup();
    // Without a book filter, order=page falls back to random/seed deal without advertising order=page.
    expect((await get(env, '/atlas?order=page&limit=5')).order).toBeUndefined();

    // With a book filter, order=page returns crops in exact page order regardless of limit or seed.
    const whole = await every(env, '/atlas?order=page&document=hk:a&seed=1', 60);
    expect(whole.body.order).toBe('page');
    expect(whole.seen.length).toBeGreaterThan(0);
    // Different seed produces the exact same deterministic page order.
    const otherSeed = await every(env, '/atlas?order=page&document=hk:a&seed=999', 60);
    expect(otherSeed.seen).toEqual(whole.seen);
    // Paginating with small limits reproduces the exact same sequence with zero drops or duplicates.
    for (const limit of [1, 2, 3, 5]) {
      const paged = await every(env, '/atlas?order=page&document=hk:a&seed=7', limit);
      expect(paged.seen).toEqual(whole.seen);
      expect(new Set(paged.seen).size).toBe(whole.seen.length);
    }
    // Switching cursor across orders signals moved: true.
    const first = await get(env, '/atlas?order=page&document=hk:a&limit=2');
    expect(first.next).toMatch(/^p\.\d+\.\d+$/);
    expect((await get(env, `/atlas?order=code&document=hk:a&limit=2&cursor=${first.next}`)).moved).toBe(true);
    const coded = await get(env, '/atlas?order=code&document=hk:a&limit=2');
    expect((await get(env, `/atlas?order=page&document=hk:a&limit=2&cursor=${coded.next}`)).moved).toBe(true);
    // Fixture page `hk:a:1` has unlined boxes at x=slot (0..11): in vertical-rl (right-to-left),
    // higher x precedes lower x (slot 1 precedes slot 0).
    expect(whole.seen.indexOf(publicId(crop(a, 1)))).toBeLessThan(whole.seen.indexOf(publicId(crop(a, 0))));
  });

  it('respects saved page_order overrides and geometric reading order on unlined pages', async () => {
    const { env, db, objects, a, crop } = await setup();
    const c0 = publicId(crop(a, 0));
    const c1 = publicId(crop(a, 1));
    const c2 = publicId(crop(a, 2));
    // Apply a complete custom page_order override for page `hk:a:1` putting [c2, c1, c0] first.
    const allSlots = [2, 1, 0, 3, 4, 5, 6, 8, 9, 11].map(s => publicId(crop(a, s)));
    db.exec(`CREATE TABLE IF NOT EXISTS page_order (
      page_key TEXT PRIMARY KEY, document_id TEXT, crop_ids TEXT NOT NULL,
      actor INTEGER NOT NULL, user TEXT, revision INTEGER NOT NULL DEFAULT 0, updated_at INTEGER NOT NULL
    )`);
    db.prepare(`INSERT INTO page_order(page_key,document_id,crop_ids,actor,user,revision,updated_at) VALUES(?,?,?,?,?,?,?)`)
      .run('hk:a:1', 'hk:a', JSON.stringify(allSlots), 1, 'u1', 1, Date.now());

    const overridden = await every(env, '/atlas?order=page&document=hk:a', 2);
    expect(overridden.seen.slice(0, 3)).toEqual([c2, c1, c0]);

    // Remove the override and make page `hk:a:1` unlined with explicit boxes in vertical-rl order:
    // right column (x=200) top-to-bottom should precede left column (x=50) top-to-bottom.
    db.exec(`DELETE FROM page_order`);
    const key = bundleKey(a, 1);
    const raw = await new Response(new Response(objects.get(key)!).body!.pipeThrough(new DecompressionStream('gzip'))).json() as any;
    raw.page = { writing_mode: 'vertical-rl' };
    for (const entry of raw.crops) {
      delete entry.line_id;
      if (entry.slot === 0) entry.box = { x: 50, y: 20, w: 40, h: 40 };  // left col, top
      else if (entry.slot === 1) entry.box = { x: 200, y: 80, w: 40, h: 40 }; // right col, bottom
      else if (entry.slot === 2) entry.box = { x: 200, y: 20, w: 40, h: 40 }; // right col, top
      else entry.box = { x: 10, y: 200 + entry.slot * 50, w: 40, h: 40 };
    }
    // Bump page rev to bypass isolate bundle cache.
    db.exec(`UPDATE pages SET rev=2 WHERE id=${a}`);
    objects.set(bundleKey(a, 2), gz({ ...raw, rev: 2 }));

    const geo = await every(env, '/atlas?order=page&document=hk:a', 3);
    expect(geo.seen.slice(0, 3)).toEqual([c2, c1, c0]);
  });

  it('supports purpose=review with document filter and order=page, scoping facets to that book', async () => {
    const { env, a, crop } = await setup();
    const summaryAll = await get(env, '/atlas?purpose=review&limit=0&state=pending&production=all');
    const summaryBook = await get(env, '/atlas?purpose=review&document=hk:a&limit=0&state=pending&production=all');
    expect(summaryBook.counts.pending).toBeGreaterThan(0);
    expect(summaryBook.counts.pending).toBeLessThan(summaryAll.counts.pending);

    // Pending U+306F members on hk:a:1 are slots 3 (ハ, x=3), 1 (は, x=1), 0 (は, x=0) in vertical-rl order.
    const round = await every(env, '/atlas?purpose=review&document=hk:a&grapheme=U%2B306F&state=pending&order=page&production=all', 1);
    expect(round.body.order).toBe('page');
    expect(round.seen).toEqual([publicId(crop(a, 3)), publicId(crop(a, 1)), publicId(crop(a, 0))]);
    // Full-page 1-based crop-box indices are returned on each item (slots 11..0 => slot 3 is #9, slot 1 is #11, slot 0 is #12).
    const full = await get(env, '/atlas?purpose=review&document=hk:a&grapheme=U%2B306F&state=pending&order=page&production=all&limit=10');
    expect(full.items.map((i: any) => i.page_index)).toEqual([9, 11, 12]);
  });
});

describe('a listing narrowed by an IDS pattern', () => {
  const file = readFileSync(new URL('../../../review/static/data/ids-search.txt.gz', import.meta.url));
  const patterned = async (more?: Parameters<typeof setup>[0]) => {
    const held = await setup(more);
    return { ...held, env: { ...held.env, ASSETS: { fetch: async () => new Response(file) } } as unknown as Env };
  };
  const ids = (pattern: string) => encodeURIComponent(pattern);

  it('lists the crops of the characters built so, and counts each with its corpus glyphs', async () => {
    const { env } = await patterned();
    const body = await get(env, `/atlas?ids=${ids('⿰X斤')}&limit=60`);
    expect(new Set(body.items.map((item: any) => item.label))).toEqual(new Set(['所']));
    expect(body).toMatchObject({ ids: '⿰X斤', order: 'code', total: body.items.length });
    expect(body.matched).toEqual([{ char: '所', grapheme: 'U+6240', count: body.total + 1 }]);
    const { seen } = await every(env, `/atlas?ids=${ids('⿰X斤')}`, 2);
    expect(seen).toEqual(body.items.map((item: any) => item.id));
  });
  it('lists the crops of the characters that hold the parts named, wherever they stand', async () => {
    const { env } = await patterned();
    const body = await get(env, `/atlas?ids=${ids('斤')}&limit=60`);
    expect(body.ids).toBe('斤');
    expect(body.matched).toEqual((await get(env, `/atlas?ids=${ids('⿰X斤')}&limit=60`)).matched);
    expect((await get(env, `/atlas?ids=${ids('斤斤')}&limit=60`)).matched).toEqual([]);
  });
  it('narrows within a work, a script and a state', async () => {
    const { env } = await patterned();
    const whole = await get(env, `/atlas?document=hk:a&q=所&limit=60`);
    for (const order of ['', '&order=page', '&order=code']) {
      const body = await get(env, `/atlas?document=hk:a&ids=${ids('⿰⬚斤')}${order}&limit=60`);
      expect(body.items.map((item: any) => item.id).sort()).toEqual(whole.items.map((item: any) => item.id).sort());
      expect(body.matched).toEqual([{ char: '所', grapheme: 'U+6240', count: whole.total }]);
    }
    expect((await get(env, `/atlas?ids=${ids('⿰⬚斤')}&group=kana&limit=60`))).toMatchObject({ total: 0, matched: [] });
    expect((await get(env, `/atlas?ids=${ids('⿰⬚斤')}&state=attention&limit=60`)).total).toBe(1);
  });
  it('is kept for everyone who asks for the pattern, whatever seed a page sends', async () => {
    setSystemTime(new Date('2026-10-22T12:00:20Z'));
    const { env: writer } = await patterned(), env = { ...writer, CATALOGUE_LAG: '60' } as Env;
    const ask = async (path: string) => {
      const timing = new Timing(), body = await catalogue(env, ctx, new URL(`https://glyphatlas.org/atlas?ids=${ids('⿰X斤')}&limit=60${path}`), null, timing);
      return { body, kept: timing.header().includes('listing-hit') };
    };
    const first = await ask('&seed=5'), again = await ask('&seed=6');
    expect([first.kept, again.kept]).toEqual([false, true]);
    expect(again.body).toEqual(first.body);
    expect((await ask('&seed=6&document=hk:a')).kept).toBe(false);
  });
  it('finds nothing for a pattern no character has, and refuses what is no pattern', async () => {
    const { env } = await patterned();
    expect(await get(env, `/atlas?ids=${ids('⿰衤X')}&limit=60`)).toMatchObject({ total: 0, items: [], matched: [] });
    for (const path of ['ids=衤X', `ids=${ids('⿰衤刀刀')}`, `ids=${ids('⿰衤X')}&purpose=review`])
      await expect(get(env, `/atlas?${path}`)).rejects.toMatchObject({ status: 422 });
  });
  it('reads no more for a pattern that finds more characters', async () => {
    const texts = [...'伊任伍休伐佐佑体佛作佳使侍供依侯便係促俄俊俗保信修俱俳俵倉個倍倒候借倣値倫倹偉偏停健側偵偶'];
    const { env } = await patterned(db => {
      const page = Math.floor((db.query('SELECT min(id) AS id FROM crops WHERE kind=0').get() as { id: number }).id / cropId(1, 0));
      texts.forEach((text, i) => {
        const { id } = db.query('INSERT INTO graphemes(id,text) SELECT max(id)+1,? FROM graphemes RETURNING id').get(text) as { id: number };
        db.prepare('INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision,flags) VALUES(?,0,1,?,2,1,0,0,1,?,0,0,0)').run(cropId(page, 100 + i), id, i);
      });
    });
    const reads: number[] = [], batch = env.ATLAS.batch.bind(env.ATLAS);
    env.ATLAS.batch = (async (statements: D1PreparedStatement[]) => { reads.push(statements.length); return batch(statements); }) as typeof env.ATLAS.batch;
    for (const path of ['', '&order=page', '&order=code&document=hk:a', '&order=page&document=hk:a']) await get(env, `/atlas?ids=${ids('⿰⬚⬚')}${path}&limit=60`);
    expect((await get(env, `/atlas?ids=${ids('⿰亻X')}&limit=0`)).matched.length).toBeGreaterThan(40);
    expect(Math.max(...reads)).toBeLessThan(texts.length);
  });
  it('lists a work in page order with the counts of its characters', async () => {
    const { env } = await patterned();
    const body = await get(env, `/atlas?document=hk:a&ids=${ids('⿰⬚斤')}&order=page&limit=60`);
    expect(body.order).toBe('page');
    expect(body.matched.reduce((sum: number, item: any) => sum + item.count, 0)).toBe(body.total);
  });
  it('refuses a grapheme beside a pattern', async () => {
    const { env } = await patterned();
    await expect(get(env, `/atlas?ids=${ids('⿰⬚斤')}&grapheme=U%2B6240`)).rejects.toMatchObject({ status: 422 });
  });
  // `n` more corpus glyphs of a character in the work codh:c.
  const crowded = (text: string, n: number) => patterned(db => db.prepare(`WITH RECURSIVE i(n) AS (SELECT 1 UNION ALL SELECT n+1 FROM i WHERE n<?)
    INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision,flags)
    SELECT ?+n,1,3,(SELECT id FROM graphemes WHERE text=?),2,NULL,0,0,1,n,0,0,0 FROM i`).run(n, cropId(4_000_000, 0), text));
  it('counts a work too large to read whole by the characters found alone', async () => {
    const small = await get((await patterned()).env, `/atlas?document=codh:c&ids=${ids('⿰⬚斤')}&order=code&limit=60`);
    const { env, db } = await crowded('は', 100_001), sql: string[] = [], prepare = env.ATLAS.prepare.bind(env.ATLAS);
    env.ATLAS.prepare = (text: string) => { sql.push(text); return prepare(text); };
    const large = await get(env, `/atlas?document=codh:c&ids=${ids('⿰⬚斤')}&order=code&limit=60`);
    expect(small.matched.length).toBe(1);
    expect(large.matched).toEqual(small.matched);
    expect(large.total).toBe(small.total);
    const { sql: named, values } = namedCharsQuery({ chars: new Set([4]), book: 3, category: null, state: null, withheld: false, productions: null, named: false }, 3);
    expect(sql).toContain(named);
    expect(JSON.stringify(db.query(`EXPLAIN QUERY PLAN ${named}`).all(...values))).toContain('crop_char_book (char=? AND kind=? AND book=?');
  });
  it('refuses a pattern whose characters are too many to count in such a work', async () => {
    const { env } = await crowded('所', 200_001);
    await expect(get(env, `/atlas?document=codh:c&ids=${ids('⿰⬚斤')}&order=code&limit=60`)).rejects.toMatchObject({ status: 422, extra: { code: 'ids-broad' } });
  });
  it('names the characters found to the Flagged view, which filters the corpus’s flagged glyphs by them', async () => {
    const { env } = await patterned();
    const body = await get(env, `/atlas?ids=${ids('⿰⬚斤')}&state=attention&limit=60`);
    expect(body.found).toEqual(['所']);
    expect(body.matched).toBeUndefined();
  });
});
