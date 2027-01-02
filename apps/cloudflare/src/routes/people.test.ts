// The people routes on ATLAS and ACCOUNTS: favourites, the history, the ranking and the admin lists,
// on one set of reviews. Answers pinned in __snapshots__ are those the old database's routes gave at
// the cutover.
import { toBrowser } from '../edgeCopy';
import { afterEach, beforeEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { d1 } from '../forms.test';
import { bundleKey, cropId, cropItems, publicId } from '../atlas3';
import { StaleCrop } from '../atlas3Crops';
import { canonical } from '../index';
import { Problem } from '../busy';
import { bookDatingQuery } from '../dating';
import { FAVOURITES_HELD, FavouriteError, favouriteCountQuery, favouriteCrops, favouriteIds, favouriteIdsQuery, favouritePageQuery,
  setFavourite } from './favourites';
import {
  claimsHistoryQuery,
  collationsHistoryQuery,
  contributorStandingQuery,
  decodeCursor,
  documentsHistoryQuery,
  encodeCursor,
  formDecisionsHistoryQuery,
  history,
  historyBookTitlesQuery,
  historyCropLabelsQuery,
  historyFormLabelsQuery,
  historyQuery,
  historyRoute,
  historyStructureLabelsQuery,
  historyWordLabelsQuery,
  manualHistoryQuery,
  rulingsHistoryQuery,
  writtenFormsHistoryQuery,
} from './history';
import { finishForgetting } from '../accounts';
import { updatePreferences } from '../preferences';
import {
  RANKING_KINDS,
  RankingError,
  parseRankingKind,
  rankingMe,
  rankingQuery,
  rankingRows,
  refreshStandings,
  standingPlaceQueries,
  standingsQuery,
} from './ranking';
import { activeActorsQuery, flagRequest, newerUsersQuery, savedUsersQuery, flagRowsQuery, flaggedCorpus, flaggedCorpusQuery, rejectNamedQuery, rejectReviewerQuery,
  reviewerActors, reviewers, submissions, submissionsQuery, summary, unclaimedQuery, userWorkQuery } from './admin';

type Json = Record<string, any>;
const edge = new Map<string, Response>();
(globalThis as any).caches = { default: {
  match: async (request: Request) => edge.get(request.url)?.clone(),
  put: async (request: Request, response: Response) => { edge.set(request.url, response.clone()); },
} };
beforeEach(() => edge.clear());
const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function migrated(dir: string) {
  const db = new Database(':memory:'); databases.push(db);
  const migrations = new URL(`../../${dir}/`, import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  return db;
}
// What the review port's migration 0009 adds and these routes read, until it lands beside 0010.
function withUndo(db: Database) {
  if (!(db.query(`SELECT 1 FROM pragma_table_info('events') WHERE name='reverses'`).get()))
    db.exec(`ALTER TABLE events ADD COLUMN reverses INTEGER; INSERT INTO codes(field,code,key) VALUES('kind',5,'undo');`);
  return db;
}
const tools = {
  text: (value: unknown, max: number, name: string, required = false) => {
    if (value == null && !required) return null;
    if (typeof value !== 'string' || value.length > max || (required && !value.trim())) throw new Problem(422, `Invalid ${name}.`);
    return value.trim();
  },
  integer: (q: URLSearchParams, key: string, fallback: number, max = 1000000) => {
    const n = Number(q.get(key) ?? fallback);
    if (!Number.isSafeInteger(n) || n < 0 || n > max) throw new Problem(422, `Invalid ${key}.`);
    return n;
  },
};
const plan = (db: Database, sql: string, values: unknown[] = []) =>
  (db.query('EXPLAIN QUERY PLAN ' + sql).all(...(values as any[])) as { detail: string }[]).map(r => r.detail);
// A full read of a table that grows with the site: never in a request.
const scans = (details: string[], tables: string[]) => details.filter(d => tables.some(t => new RegExp(`^SCAN ${t}\\b`).test(d) && !/COVERING INDEX|USING INDEX/.test(d)));

// One set of people, crops and reviews.
const minute = (m: number) => `2026-10-01T00:${String(m).padStart(2, '0')}:00.000Z`;
const ms = (m: number) => Date.parse(minute(m));
// Pages no other test file takes: bundles are held per isolate.
const P = 870001, Q = 870002;
const crops = { a: { text: 'hk:a', id: cropId(P, 0), label: 'あ', book: 1 }, b: { text: 'hk:b', id: cropId(P, 1), label: 'い', book: 1 },
  c: { text: 'hk:c', id: cropId(Q, 0), label: 'い', book: 2 } };
type CropName = keyof typeof crops;
const users = [
  { id: 'u1', name: 'Ada', email: 'ada@x', image: '/a.png', anonymous: 0, created: minute(0), role: 'admin' },
  { id: 'u2', name: 'anon-00aa11', email: 'b@anonymous.invalid', image: null, anonymous: 1, created: minute(1), role: null },
  { id: 'u3', name: 'Bea', email: 'bea@x', image: null, anonymous: 0, created: minute(2), role: null },
];
const actors = [{ key: 'u1', user: 'u1', via: 'account' }, { key: 'reviewer-0000000a', user: 'u1', via: 'legacy' },
  { key: 'u2', user: 'u2', via: 'account' }, { key: 'reviewer-0000000f', user: null, via: null }];
const graphemes = ['あ', 'い', 'ア', 'プ', '様'];
// Submissions: a round names its label, a batch its character; `seen` are the crops a round passed.
type Sub = { key: string; actor: string; m: number; target: string | null; input: Json; undone?: number; seen?: CropName[] };
const subs: Sub[] = [
  { key: 'reviewer-0000000a:r1', actor: 'reviewer-0000000a', m: 1, target: null, input: { id: 'r1', label: 'あ' }, seen: ['b'] },
  { key: 'u1:s1', actor: 'u1', m: 2, target: 'hk:b', input: { id: 's1', verdict: 'wrong', issue: 'character', character: 'い' } },
  { key: 'u2:b1', actor: 'u2', m: 3, target: '@batch', input: { id: 'b1', character: 'ア', crops: [{}] }, undone: 1 },
  { key: 'reviewer-0000000f:s2', actor: 'reviewer-0000000f', m: 4, target: 'hk:c', input: { id: 's2', verdict: 'wrong', issue: 'reading' } },
  { key: 'u1:s3', actor: 'u1', m: 5, target: 'hk:b', input: { id: 's3', verdict: 'wrong', issue: 'character', character: 'い' } },
  { key: 'u1:r2', actor: 'u1', m: 6, target: null, input: { id: 'r2', label: 'い' }, seen: ['a', 'b'] },
  { key: 'u1:r3', actor: 'u1', m: 7, target: null, input: { id: 'r3', label: 'あ' }, seen: ['a'], undone: 1 },
];
// Events, in id order: the crop, the submission, the verdict and issue, the label shown and set, the
// character named and the characters typed. `undoes` makes an undo of that event.
type Ev = { crop: CropName; sub: string; actor: string; m: number; verdict?: string; issue?: string | null; shown: string; after: string;
  named?: string | null; text?: string | null; undoes?: number };
const events: Ev[] = [
  { crop: 'a', sub: 'reviewer-0000000a:r1', actor: 'reviewer-0000000a', m: 1, verdict: 'match', shown: 'あ', after: 'あ' },
  { crop: 'b', sub: 'u1:s1', actor: 'u1', m: 2, verdict: 'wrong', issue: 'character', shown: 'あ', after: 'い', named: 'い' },
  { crop: 'a', sub: 'u2:b1', actor: 'u2', m: 3, verdict: 'wrong', issue: 'character', shown: 'あ', after: 'ア', named: 'ア' },
  { crop: 'c', sub: 'reviewer-0000000f:s2', actor: 'reviewer-0000000f', m: 4, verdict: 'wrong', issue: 'reading', shown: 'い', after: 'い', text: 'ハツ' },
  { crop: 'b', sub: 'u1:s3', actor: 'u1', m: 5, verdict: 'wrong', issue: 'character', shown: 'い', after: 'い', named: 'い' },
  { crop: 'c', sub: 'u1:r2', actor: 'u1', m: 6, verdict: 'unsure', shown: 'い', after: 'い' },
  { crop: 'a', sub: 'u2:b1', actor: 'u2', m: 8, shown: 'あ', after: 'あ', undoes: 3 },
];
const cp = (c: string) => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0');
const dating = { kind: 'copied', start: 1700, end: 1710, precision: 'decade', qualifier: null, uncertain: 0, text: '宝永', label: '1700s',
  status: 'single', calendar: 'gregorian', conversion: '{"query":"q"}', source: 'src:1' };

function newDatabases() {
  const atlas = withUndo(migrated('migrations-atlas')), accounts = migrated('migrations-accounts');
  atlas.exec('DELETE FROM roadmap_submissions');
  const user = accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,image,createdAt,updatedAt,isAnonymous,role) VALUES(?,?,?,1,?,?,?,?,?)`);
  for (const u of users) user.run(u.id, u.name, u.email, u.image, u.created, u.created, u.anonymous, u.role);
  const actorId = new Map(actors.map((a, i) => [a.key, i + 1]));
  for (const a of actors) atlas.prepare('INSERT INTO actors(id,key,user,via,at) VALUES(?,?,?,?,?)').run(actorId.get(a.key)!, a.key, a.user, a.via, a.user ? ms(0) : null);
  atlas.exec(`INSERT INTO books(id,key) VALUES(1,'book1'),(2,'book2');
    INSERT INTO pages(id,key,book,rev) VALUES(${P},'hk:p1',1,1),(${Q},'hk:p2',2,1);`);
  graphemes.forEach((g, i) => atlas.prepare('INSERT INTO graphemes(id,text) VALUES(?,?)').run(i + 1, g));
  const gid = (g: string | null | undefined) => g ? graphemes.indexOf(g) + 1 : null;
  for (const c of Object.values(crops)) atlas.prepare('INSERT INTO crops(id,kind,book,char,state,quiz,shuffle) VALUES(?,0,?,?,0,1,0)').run(c.id, c.book, gid(c.label));
  atlas.prepare(`INSERT INTO book_dates(book,axis,kind,start,end,precision,qualifier,uncertain,text,label,status,calendar,conversion,source)
    VALUES(1,'witness',?,?,?,?,?,?,?,?,?,?,?,?)`).run(dating.kind, dating.start, dating.end, dating.precision, dating.qualifier, dating.uncertain,
    dating.text, dating.label, dating.status, dating.calendar, dating.conversion, dating.source);
  const subId = new Map(subs.map((s, i) => [s.key, i + 1]));
  for (const s of subs) {
    atlas.prepare('INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES(?,?,?,?,?,?,?)')
      .run(subId.get(s.key)!, s.key, actorId.get(s.actor)!, canonical({ target: s.target, input: s.input }), '{}', ms(s.m), s.undone ?? 0);
    for (const c of s.seen ?? []) atlas.prepare('INSERT INTO seen(submission,crop,cut,at) VALUES(?,?,0,?)').run(subId.get(s.key)!, crops[c].id, ms(s.m));
  }
  const kinds: Record<string, number> = { match: 0, wrong: 1, unsure: 2 }, issues: Record<string, number> = { character: 0, reading: 6 };
  const revision = new Map<number, number>();
  events.forEach((e, i) => {
    const crop = crops[e.crop].id, rev = (revision.get(crop) ?? 0) + 1;
    revision.set(crop, rev);
    atlas.prepare(`INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,text,shown,named,reverses)
      VALUES(?,?,?,0,0,?,?,?,?,?,1,?,?,?,?,?)`).run(i + 1, crop, rev, actorId.get(e.actor)!, subId.get(e.sub)!, ms(e.m),
      e.undoes ? 5 : kinds[e.verdict!], gid(e.after), e.undoes || !e.issue ? null : issues[e.issue], e.undoes ? null : e.text ?? null,
      gid(e.shown), e.undoes ? null : gid(e.named), e.undoes ?? null);
  });
  atlas.prepare(`INSERT INTO rejections(submission,by,reason,at) VALUES(?,'u3','spam',?)`).run(subId.get('u2:b1')!, ms(9));
  // Each actor's totals, as history.py counts them from the moved history.
  atlas.exec(`INSERT INTO actor_stats SELECT a.id,(SELECT count(*) FROM events e JOIN submissions s ON s.id=e.submission
    WHERE e.actor=a.id AND s.undone=0 AND e.kind IN (0,1,2)),(SELECT count(*) FROM submissions s WHERE s.actor=a.id AND s.undone=0),
    (SELECT max(at) FROM submissions s WHERE s.actor=a.id) FROM actors a`);
  return { atlas, accounts, actorId, subId };
}

// Bundles for the crops, so listing items and retired crops read as they do in R2.
function media(entries: Record<number, Json[]>) {
  const objects = new Map<string, Uint8Array>(Object.entries(entries).map(([page, list]) =>
    [bundleKey(Number(page), 1), gzipSync(JSON.stringify({ key: `hk:p${page}`, book: 1, rev: 1, page: null, crops: list }))]));
  return { get: async (name: string) => {
    const bytes = objects.get(name);
    return bytes ? { body: new Response(bytes).body!, arrayBuffer: async () => new Uint8Array(bytes).buffer } : null;
  } };
}
function setup() {
  const fresh = newDatabases();
  const MEDIA = media({ [P]: [{ slot: 0, id: 'hk:a' }, { slot: 1, id: 'hk:b' }, { slot: 2, id: 'hk:gone', retired: true, replaced_by: crops.b.id }],
    [Q]: [{ slot: 0, id: 'hk:c' }] });
  return { ...fresh,
    env: { ATLAS: d1(fresh.atlas), ACCOUNTS: d1(fresh.accounts), MEDIA } as unknown as Env };
}

async function pages(read: (before: string | null) => Promise<{ items: Json[]; next: string | null }>) {
  const out: Json[][] = [];
  let before: string | null = null;
  do { const page = await read(before); out.push(page.items); before = page.next; } while (before);
  return out;
}

describe('the history', () => {
  const queries = [{}, { user: 'u1' }, { mine: 'true' }, { label: 'あ' }, { label: 'い', user: 'u1' }, { label: 'ん' }, { user: 'u3' },
    { user: 'nobody' }];
  for (const params of queries) it(`answers ${JSON.stringify(params)} as before, page for page`, async () => {
    const { env } = setup();
    for (const limit of ['40', '2'])
      expect(await pages(b => history(env, new URLSearchParams({ ...params, limit, ...(b ? { before: b } : {}) }), 'u1', tools))).toMatchSnapshot();
  });

  it('names reviewers, dates their books, and maps each kind of row', async () => {
    const { env } = setup();
    const { items } = await history(env, new URLSearchParams(), 'u1', tools);
    expect(items.map((i: Json) => [i.kind, i.id, i.reviewer.name, i.reviewer.mine])).toEqual([
      ['undo', '7', 'anon-00aa11', false], ['passed', 'r6', 'Ada', true], ['review', '6', 'Ada', true], ['review', '5', 'Ada', true],
      ['review', '4', null, false], ['review', '3', 'anon-00aa11', false], ['review', '2', 'Ada', true],
      ['passed', 'r1', 'Ada', true], ['review', '1', 'Ada', true]]);
    // No answer names an old reviewer id, which is all it takes to claim one.
    expect(JSON.stringify(items)).not.toContain('reviewer-');
    const byId = new Map(items.map((i: Json) => [i.id, i]));
    expect(byId.get('7')).toMatchObject({ undoes: '3', label: 'あ', verdict: null, round: null, batch: null });
    expect(byId.get('3')).toMatchObject({ batch: 'b1', round: null, character: 'ア', issue: 'character' });
    expect(byId.get('4')).toMatchObject({ issue: 'character', text: 'ハツ', dating: {} });
    expect(byId.get('5')).toMatchObject({ character: 'い', label: 'い' });
    expect(byId.get('1')).toMatchObject({ round: 'r1', target: publicId(crops.a.id) });
    expect(byId.get('1').dating.witness).toMatchObject({ start: 1700, hutime: 'q' });
    expect(byId.get('r6')).toMatchObject({ passed: 2, label: 'い', round: 'r2', target: null, dating: {} });
  });

  it('reads each page by index, never the whole journal', () => {
    const { atlas } = setup();
    for (const [actors, label, cursor] of [[null, null, null], [[1, 2], null, { at: 5, src: 0, id: 3 }], [null, { text: 'あ', shown: 1 }, null],
      [[1], { text: 'い', shown: 2 }, { at: 5, src: 1, id: 3 }]] as const) {
      const { sql, values } = historyQuery(actors as number[] | null, label, cursor);
      const details = plan(atlas, sql, [...values, 41]);
      expect(scans(details, ['events', 'submissions', 'seen', 'graphemes', 'pages', 'crops'])).toEqual([]);
      if (!actors && !label) {
        expect(details.some(d => /USING INDEX event_listed_history/.test(d))).toBe(true);
        expect(details.some(d => /USING INDEX submission_passed_history/.test(d))).toBe(true);
      }
      if (actors && !label) {
        expect(details.some(d => /SEARCH events USING INDEX event_listed_actor_history/.test(d))).toBe(true);
        expect(details.some(d => /SEARCH submissions USING INDEX submission_passed_actor/.test(d))).toBe(true);
      }
      if (label && !actors) expect(details.some(d => /event_shown/.test(d))).toBe(true);
      if (label && !actors) expect(details.some(d => /submission_label/.test(d))).toBe(true);
      // Inner bounded arms must read in index order without temp B-tree sorting; only the bounded
      // outer merge over <= limit+1 rows per arm may sort on (at, src, id).
      const innerLines = details.filter((d, i) => !(i > 0 && /^SCAN \(subquery-\d+\)/.test(details[i - 1])));
      expect(innerLines.some(d => d.includes('TEMP B-TREE'))).toBe(false);
    }
    // Prove the index guard fails when the partial indexes are absent.
    const { atlas: unindexed } = setup();
    unindexed.exec('DROP INDEX event_listed_history; DROP INDEX submission_passed_history;');
    const degraded = plan(unindexed, historyQuery(null, null, null).sql, [41]);
    expect(degraded.some(d => /USING INDEX event_listed_history/.test(d))).toBe(false);
    expect(degraded.some(d => /USING INDEX submission_passed_history/.test(d))).toBe(false);
    expect(scans(plan(atlas, bookDatingQuery(), ['[1]']), ['book_dates'])).toEqual([]);
  });

  it('edge-caches anonymous /atlas/history responses and bypasses for signed-in or fresh writers', async () => {
    const { env } = setup();
    const store = new Map<string, Response>();
    const prevCaches = (globalThis as any).caches;
    (globalThis as any).caches = {
      default: {
        match: async (req: Request) => store.get(req.url)?.clone() ?? undefined,
        put: async (req: Request, res: Response) => { store.set(req.url, res.clone()); },
      },
    };
    try {
      const cachedEnv = { ...env, CATALOGUE_LAG: '60' } as Env;
      const url = new URL('https://glyphatlas.org/atlas/history?limit=5');
      const r1 = await historyRoute(cachedEnv, url, null, tools);
      expect(r1.headers.get('cache-control')).toBe('no-store');
      expect(toBrowser(r1.clone()).headers.get('cache-control')).toBe('public, max-age=60');
      expect(store.size).toBe(1);
      const body1 = await r1.json();

      // Second anonymous hit returns the cached copy without touching D1.
      const brokenAtlas = { ...cachedEnv, ATLAS: { prepare: () => { throw new Error('D1 should not be queried on cache hit'); } } } as unknown as Env;
      const r2 = await historyRoute(brokenAtlas, url, null, tools);
      expect(await r2.json()).toEqual(body1);

      // Signed-in request bypasses the anonymous edge cache and sets viewer-specific `mine`.
      const r3 = await historyRoute(cachedEnv, url, 'u1', tools);
      expect(r3.headers.get('cache-control')).toBeNull();
      const body3 = await r3.json() as any;
      expect(body3.items.some((i: any) => i.reviewer.mine)).toBe(true);

      // Recent writer (CATALOGUE_LAG=0) bypasses the edge cache.
      const r4 = await historyRoute({ ...env, CATALOGUE_LAG: '0' } as Env, url, null, tools);
      expect(r4.headers.get('cache-control')).toBeNull();
    } finally {
      (globalThis as any).caches = prevCaches;
    }
  });

  it('marks corpus targets with origin so history opens the corpus dialog', async () => {
    const { atlas, env } = setup();
    const corpusCrop = cropId(Q, 1);
    atlas.exec(`INSERT INTO crops(id,kind,book,char,state,quiz,shuffle) VALUES(${corpusCrop},1,2,1,2,1,0);
      INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES(99,'u1:corpus-flag',1,'{"target":"codh:x","input":{"id":"c1","verdict":"wrong"}}','{}',${ms(9)},0);
      INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,shown)
        VALUES(99,${corpusCrop},1,0,0,1,99,${ms(9)},1,1,2,2,1);`);
    const { items } = await history(env, new URLSearchParams({ limit: '5' }), 'u1', tools);
    expect(items[0]).toMatchObject({ id: '99', target: publicId(corpusCrop), origin: 'corpus', verdict: 'wrong', issue: 'crop' });
    expect(items[1].origin).toBeUndefined();
  });

  it('reads a user holding more ids than one statement takes in groups, merged into one order, ties by id', async () => {
    const { atlas, env } = setup();
    const held = Array.from({ length: 7 }, (_, i) => 10 + i);
    for (const id of held) atlas.prepare(`INSERT INTO actors(id,key,user,via,at) VALUES(?,?,'u3','legacy',0)`).run(id, `reviewer-${id}`);
    atlas.prepare(`INSERT INTO submissions(id,key,actor,request,response,at) VALUES(100,'u3:x',10,'{"target":"hk:a","input":{"id":"x"}}','{}',0)`).run();
    // Ids in later groups wrote the newest rows, and two rows tie across groups.
    const minutes = [3, 10, 20, 7, 30, 20, 1];
    held.forEach((actor, i) => atlas.prepare(`INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,state,shown)
      VALUES(?,?,?,0,0,?,100,?,0,1,1)`).run(200 + i, crops.a.id, 100 + i, actor, ms(minutes[i])));
    const want = held.map((_, i) => i).sort((a, b) => minutes[b] - minutes[a] || b - a).map(i => String(200 + i));
    const read = await pages(b => history(env, new URLSearchParams({ user: 'u3', limit: '3', ...(b ? { before: b } : {}) }), null, tools));
    expect(read.map(p => p.length)).toEqual([3, 3, 1]);
    expect(read.flat().map(i => i.id)).toEqual(want);
  });

  it('keeps a cursor to its three numbers', () => {
    expect(decodeCursor(encodeCursor({ at: 5, src: 1, id: 9 }))).toEqual({ at: 5, src: 1, id: 9 });
    expect(decodeCursor(encodeCursor({ at: 5, src: 2, id: 9 }))).toEqual({ at: 5, src: 2, id: 9 });
    for (const bad of ['not-base64!!', btoa('[1,2]'), btoa('[1,3,3]'), btoa('["1",0,3]'), btoa('["soon","cf:x"]')]) expect(() => decodeCursor(bad)).toThrow('Invalid cursor.');
  });

  it('goes on from a page loaded before the cutover, from before its last row\'s time', async () => {
    const { env } = setup();
    // The old cursor: the last row's time and its event id.
    const legacy = btoa(JSON.stringify([minute(5), 'cf:e5']));
    expect(decodeCursor(legacy)).toEqual({ at: ms(5), src: 0, id: 0 });
    const { items } = await history(env, new URLSearchParams({ before: legacy }), null, tools);
    expect(items.map((i: Json) => i.id)).toEqual(['4', '3', '2', 'r1', '1']);
  });

  it('lists the undo of a review and leaves out a mark and the undo that clears it', async () => {
    const { atlas, env } = setup();
    // An undone round (#812's shape): its verdict, the seen mark it set on a crop it showed, and on undo
    // one event reversing each, all under the round's submission; a mark cleared with no event to name.
    const round = 6;
    atlas.exec(`UPDATE submissions SET undone=1 WHERE id=${round};
      INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,shown) VALUES
        (20,${crops.a.id},10,0,0,1,${round},${ms(6)},3,1,3,1),
        (21,${crops.a.id},11,0,0,1,${round},${ms(10)},5,1,0,1),
        (22,${crops.c.id},10,0,0,1,${round},${ms(10)},5,2,0,2),
        (23,${crops.b.id},10,0,0,1,${round},${ms(10)},5,2,0,2);
      UPDATE events SET reverses=20 WHERE id=21; UPDATE events SET reverses=6 WHERE id=22;`);
    const { items } = await history(env, new URLSearchParams({ user: 'u1', limit: '3' }), 'u1', tools);
    expect(items.map((i: Json) => [i.id, i.kind, i.undoes])).toEqual([['22', 'undo', '6'], ['6', 'review', null], ['5', 'review', null]]);
  });

  it('includes active manual page_crops interleaved in history, supports pagination/filters, and uses partial indexes', async () => {
    const { env, atlas } = setup();
    atlas.exec(`INSERT INTO page_crops(id,page_key,document_id,x,y,w,h,character,actor,user,active,revision,created_at,updated_at) VALUES
      ('mc:1','jiyun-song:6','jiyun-song:1',10,10,40,40,'東',1,'u1',1,0,${ms(15)},${ms(15)}),
      ('mc:2','jiyun-song:6','jiyun-song:1',60,10,40,40,'涷',1,'u1',1,0,${ms(16)},${ms(16)}),
      ('mc:gone','jiyun-song:6','jiyun-song:1',110,10,40,40,'凍',1,'u1',0,1,${ms(17)},${ms(17)})`);

    const page1 = await history(env, new URLSearchParams({ user: 'u1', limit: '2' }), 'u1', tools);
    expect(page1.items.map((i: Json) => [i.id, i.kind, i.label, i.page])).toEqual([
      ['mc:2', 'manual', '涷', 'jiyun-song:6'],
      ['mc:1', 'manual', '東', 'jiyun-song:6'],
    ]);
    expect(page1.next).toBeTruthy();

    const page2 = await history(env, new URLSearchParams({ user: 'u1', limit: '2', before: page1.next! }), 'u1', tools);
    expect(page2.items[0].kind).not.toBe('manual');

    const byLabel = await history(env, new URLSearchParams({ label: '東' }), 'u1', tools);
    expect(byLabel.items.map((i: Json) => [i.id, i.kind])).toEqual([['mc:1', 'manual']]);

    const allPlan = plan(atlas, manualHistoryQuery(null, null, null).sql, [10]).join(' | ');
    expect(allPlan).toContain('USING INDEX page_crops_recent');
    expect(allPlan).not.toContain('TEMP B-TREE');

    const actorPlan = plan(atlas, manualHistoryQuery([1], null, null).sql, [1, 10]).join(' | ');
    expect(actorPlan).toContain('USING INDEX page_crops_actor_recent');
    expect(actorPlan).not.toContain('TEMP B-TREE');
  });
});

describe('the ranking', () => {
  function ledger(db: Database) {
    // u2 claims a form, then another, which retracts the first; renames a crop by a review its claim
    // names; u1 claims one under its legacy id and u2 accepts it twice; a source's and a model's claims
    // are nobody's, and so is the one moved from a written form.
    const at = ms(1);
    db.exec(`INSERT INTO written_forms(id,submission,crop,actor,revision,pixels,label,form,request,at)
        VALUES('w1','u2:w',1,'u2',1,'p','あ','あ','{}',${at});
      INSERT INTO form_decisions(id,at,actor,kind,family,form,cluster,revision,units,note,crops)
        VALUES('d1','${minute(1)}','reviewer-0000000a','cluster','U+3042','𛀂','c','r','[]','','[]');
      INSERT INTO ledger_submissions(id,actor,request,response,at) VALUES
        ('u2:f1','u2','{"input":{"form":"x"}}','{}','${minute(1)}'),('u2:f2','u2','{"input":{"form":"y"}}','{}','${minute(1)}'),
        ('u2:f3','u2','{"input":{"form":"z","review":"rename"}}','{}','${minute(1)}'),('u1:c','u1','{}','{}','${minute(1)}');`);
    const claim = db.prepare(`INSERT INTO assertions(id,submission,subject,predicate,object,value,tier,asserted_by,asserted_at,run,legacy)
      VALUES(?,?,?,?,?,?,?,?,'${minute(1)}',?,?)`);
    claim.run('a1', 'u2:f1', 't', 'has_form', 'fm:1', null, 'observed', 'u2', null, null);
    claim.run('a1n', 'u2:f1', 'fm:1', 'represented_by', 'rp:1', null, 'observed', 'u2', null, null);
    claim.run('a2', 'u2:f2', 't', 'has_form', 'fm:2', null, 'observed', 'u2', null, null);
    claim.run('a3', 'u2:f3', 't2', 'has_form', 'fm:3', null, 'observed', 'u2', null, null);
    claim.run('a6', 'u1:c', 't4', 'has_form', null, '"unreadable"', 'observed', 'reviewer-0000000a', null, null);
    claim.run('a7', null, 'doc', 'date_written', null, '{}', 'attested', 'source:x', null, null);
    claim.run('a8', null, 't5', 'has_form', 'fm:1', null, 'derived', 'model', 'run-1', null);
    claim.run('a9', 'u2:w', 't6', 'has_form', 'fm:1', null, 'observed', 'u2', null, 'written_forms:w1');
    db.exec(`INSERT INTO assertion_actions(id,submission,assertion,action,actor,at) VALUES
      ('x1','u2:f2','a1','retract','u2','${minute(1)}'),('x2','u2:ok','a6','accept','u2','${minute(1)}'),('x3','u2:ok2','a6','accept','u2','${minute(1)}');`);
  }
  it('ranks as before, names from ACCOUNTS', async () => {
    const { atlas, env, subId } = setup();
    ledger(atlas);
    // The renaming review the claim names, standing.
    atlas.exec(`INSERT INTO submissions(id,key,actor,request,response,at) VALUES(${subId.size + 1},'u2:rename',3,'{}','{}',${ms(1)})`);
    const after = await rankingRows(env);
    expect(after).toMatchSnapshot();
    expect(after.map(r => [r.name, r.total])).toEqual([['Ada', 6], ['anon-00aa11', 3], [null, 1]]);
  });
  it('counts a form claimed by the review that names its character as that review', async () => {
    const { atlas, env, subId } = setup();
    ledger(atlas);
    const totals = async () => (await rankingRows(env)).map(r => [r.name, r.total]);
    const before = await totals();
    atlas.exec(`INSERT INTO submissions(id,key,actor,request,response,at) VALUES(${subId.size + 1},'u2:both',3,'{}','{}',${ms(1)});
      INSERT INTO ledger_submissions(id,actor,request,response,at) VALUES('u2:both','u2','{}','{}','${minute(1)}');
      INSERT INTO assertions(id,submission,subject,predicate,object,tier,asserted_by,asserted_at) VALUES('b1','u2:both','t9','has_form','fm:1','observed','u2','${minute(1)}')`);
    expect(await totals()).toEqual(before);
  });
  it('reads each table by index, the reviews from the running totals', () => {
    const { atlas } = setup();
    const details = plan(atlas, rankingQuery());
    expect(scans(details, ['events', 'submissions', 'assertions', 'assertion_actions', 'ledger_submissions', 'actors'])).toEqual([]);
    expect(details.some(d => d.includes('assertion_person'))).toBe(true);
    expect(details.some(d => /^SCAN events/.test(d))).toBe(false);
  });
  it('materializes standings with exact parity, per-kind counts, and minimal writes', async () => {
    const { atlas, env, subId } = setup();
    ledger(atlas);
    atlas.exec(`INSERT INTO submissions(id,key,actor,request,response,at) VALUES(${subId.size + 1},'u2:rename',3,'{}','{}',${ms(1)})`);
    const live = await rankingRows(env);

    const first = await refreshStandings(env, '2026-12-03T12:17:00.000Z');
    expect(first).toEqual({ upserted: 3, deleted: 0, total: 3 });
    expect(await rankingRows(env)).toEqual(live);

    // Per-kind breakdown sums to total for every contributor.
    const stored = atlas.query('SELECT key,reviews,written_forms,form_decisions,claims,rulings,total FROM standings ORDER BY total DESC, key').all() as any[];
    expect(stored).toEqual([
      { key: 'u1', reviews: 4, written_forms: 0, form_decisions: 1, claims: 1, rulings: 0, total: 6 },
      { key: 'u2', reviews: 0, written_forms: 1, form_decisions: 0, claims: 1, rulings: 1, total: 3 },
      { key: 'actor:reviewer-0000000f', reviews: 1, written_forms: 0, form_decisions: 0, claims: 0, rulings: 0, total: 1 },
    ]);

    // Second refresh with no changes writes zero rows.
    const second = await refreshStandings(env, '2026-12-03T13:17:00.000Z');
    expect(second).toEqual({ upserted: 0, deleted: 0, total: 3 });

    // Linking an unlinked actor to a user merges into the user row and deletes the stale actor key.
    atlas.exec(`UPDATE actors SET user='u2' WHERE key='reviewer-0000000f'`);
    const merged = await refreshStandings(env, '2026-12-03T14:17:00.000Z');
    expect(merged).toEqual({ upserted: 1, deleted: 1, total: 2 });
    expect((await rankingRows(env)).map(r => [r.name, r.total])).toEqual([['Ada', 6], ['anon-00aa11', 4]]);

    // Forgetting a deleted user removes their materialized standing row.
    await env.ACCOUNTS.batch([
      env.ACCOUNTS.prepare(`DELETE FROM "user" WHERE id='u1'`),
      env.ACCOUNTS.prepare(`INSERT INTO forgotten(user,at) VALUES('u1','2026-12-03T14:30:00.000Z')`),
    ]);
    await finishForgetting({ ...env, MEDIA: { list: async () => ({ objects: [], truncated: false }), delete: async () => {} } } as unknown as Env);
    expect(atlas.query("SELECT count(*) AS n FROM standings WHERE user='u1'").get()).toEqual({ n: 0 });
  });
  it('reads materialized standings by index without a temp b-tree', () => {
    const { atlas } = setup();
    for (const kind of RANKING_KINDS) {
      const top = plan(atlas, standingsQuery(kind)).join(' | ');
      expect(top).toContain(`standings_${kind === 'all' ? 'total' : kind}`);
      expect(top).not.toContain('TEMP B-TREE');
      const { ahead, tied } = standingPlaceQueries(kind);
      expect(plan(atlas, ahead, [5]).join(' | ')).not.toContain('TEMP B-TREE');
      expect(plan(atlas, tied, [5, 'u2']).join(' | ')).not.toContain('TEMP B-TREE');
    }
    const mine = plan(atlas, 'SELECT key,total FROM standings WHERE user=?', ['u2']).join(' | ');
    expect(mine).toContain('standings_user');
    expect(mine).not.toContain('TEMP B-TREE');
  });
  it('supports per-kind tabs, enforces public_ranking opt-out, and computes own place', async () => {
    const { atlas, env, subId } = setup();
    ledger(atlas);
    atlas.exec(`INSERT INTO submissions(id,key,actor,request,response,at) VALUES(${subId.size + 1},'u2:rename',3,'{}','{}',${ms(1)})`);
    await refreshStandings(env, '2026-12-04T02:17:00.000Z');

    expect(() => parseRankingKind('unknown')).toThrow(RankingError);
    expect((await rankingRows(env, 'written_forms')).map(r => [r.name, r.total])).toEqual([['anon-00aa11', 1]]);
    expect((await rankingRows(env, 'form_decisions')).map(r => [r.name, r.total])).toEqual([['Ada', 1]]);
    expect((await rankingRows(env, 'rulings')).map(r => [r.name, r.total])).toEqual([['anon-00aa11', 1]]);

    // Opting out removes Ada from public ranking while keeping her private standing intact.
    await updatePreferences(env, 'u1', { public_ranking: false });
    expect((await rankingRows(env, 'all')).map(r => [r.place, r.name, r.total])).toEqual([[1, 'anon-00aa11', 3], [2, null, 1]]);
    expect(await rankingMe(env, 'u1', 'all')).toEqual({
      kind: 'all', place: 1, total: 6,
      reviews: 4, written_forms: 0, form_decisions: 1, claims: 1, rulings: 0, documents: 0, collations: 0, streak: 0, all_total: 6,
      hidden: true,
    });
    expect(await rankingMe(env, 'u1', 'written_forms')).toMatchObject({ kind: 'written_forms', place: null, total: 0, hidden: true });
    expect(await rankingMe(env, 'u2', 'all')).toMatchObject({ kind: 'all', place: 2, total: 3, hidden: false });
  });
  it('materializes daily streaks, ranks by streak, and exposes streak badges on other ranking tabs', async () => {
    const { atlas, accounts, env } = setup();
    const at = (iso: string) => Date.parse(iso);
    // u1 active on Dec 7, 8, 9 (3-day streak); u2 active on Dec 8, 9 (2-day streak, plus Dec 6 bridged by Dec 7 freeze -> 4 days? No, Dec 6 + frozen Dec 7 + Dec 8 + Dec 9 = 3 active days).
    atlas.exec(`
      INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES
        (201,'u1:d7',1,'{}','{}',${at('2026-12-07T10:00:00.000Z')},0),
        (202,'u1:d8',1,'{}','{}',${at('2026-12-08T10:00:00.000Z')},0),
        (203,'u1:d9',1,'{}','{}',${at('2026-12-09T10:00:00.000Z')},0),
        (204,'u2:d8',3,'{}','{}',${at('2026-12-08T10:00:00.000Z')},0),
        (205,'u2:d9',3,'{}','{}',${at('2026-12-09T10:00:00.000Z')},0);
      UPDATE actor_stats SET reviews=reviews+2 WHERE actor=3;
    `);
    accounts.prepare(`INSERT INTO streak_freezes(user,available,best_streak,frozen_dates,last_refill_at,updated_at) VALUES(?,?,?,?,?,?)`)
      .run('u1', 2, 3, '[]', null, '2026-12-09T10:00:00.000Z');
    await refreshStandings(env, '2026-12-09T12:00:00.000Z');

    const streakBoard = await rankingRows(env, 'streak');
    expect(streakBoard.map(r => [r.name, r.total, r.streak])).toEqual([
      ['Ada', 3, 3],
      ['anon-00aa11', 2, 2],
    ]);

    // Other ranking tabs carry each contributor's active streak for the streak badge.
    const allBoard = await rankingRows(env, 'all');
    expect(allBoard.find(r => r.user === 'u1')?.streak).toBe(3);
    expect(allBoard.find(r => r.user === 'u2')?.streak).toBe(2);
    expect(allBoard.find(r => r.user === null)?.streak).toBeUndefined();

    expect(await rankingMe(env, 'u1', 'streak')).toMatchObject({ kind: 'streak', place: 1, total: 3, streak: 3 });
    expect(await rankingMe(env, 'u2', 'streak')).toMatchObject({ kind: 'streak', place: 2, total: 2, streak: 2 });
  });
  it('assigns standard competition places and tied flag when contributors share a score', async () => {
    const { atlas, accounts, env } = setup();
    // u1 (Ada) has 4 reviews; unlinked actor has 1 review.
    // Give u2 (anon-00aa11) and u3 (Bea) 2 reviews each (tied 2nd), and add u4 (Linus) with 1 review (tied 4th with unlinked).
    accounts.exec(`
      INSERT INTO "user"(id,name,email,emailVerified,image,createdAt,updatedAt,isAnonymous,role)
      VALUES ('u4','Linus','linus@example.com',1,NULL,'2026-01-01','2026-01-01',0,'user');
    `);
    atlas.exec(`
      INSERT INTO actors(id,key,user) VALUES (5,'u3:r','u3'), (6,'u4:r','u4');
      INSERT INTO actor_stats(actor,reviews) VALUES (3,2), (5,2), (6,1)
        ON CONFLICT(actor) DO UPDATE SET reviews=excluded.reviews;
    `);

    // Live (pre-refresh) path: 1st (4), tied 2nd (2, 2), tied 4th (1, 1).
    const liveBoard = await rankingRows(env, 'all');
    expect(liveBoard.map(r => [r.place, Boolean(r.tied), r.name, r.total])).toEqual([
      [1, false, 'Ada', 4],
      [2, true, 'anon-00aa11', 2],
      [2, true, 'Bea', 2],
      [4, true, null, 1],
      [4, true, 'Linus', 1],
    ]);
    expect(await rankingMe(env, 'u1', 'all')).toMatchObject({ place: 1, total: 4 });
    expect((await rankingMe(env, 'u1', 'all')).tied).toBeUndefined();
    expect(await rankingMe(env, 'u2', 'all')).toMatchObject({ place: 2, tied: true, total: 2 });
    expect(await rankingMe(env, 'u3', 'all')).toMatchObject({ place: 2, tied: true, total: 2 });
    expect(await rankingMe(env, 'u4', 'all')).toMatchObject({ place: 4, tied: true, total: 1 });

    // Materialized standings path should match identically.
    await refreshStandings(env, '2026-12-09T12:00:00.000Z');
    const matBoard = await rankingRows(env, 'all');
    expect(matBoard.map(r => [r.place, Boolean(r.tied), r.name, r.total])).toEqual([
      [1, false, 'Ada', 4],
      [2, true, 'anon-00aa11', 2],
      [2, true, 'Bea', 2],
      [4, true, null, 1],
      [4, true, 'Linus', 1],
    ]);
    expect((await rankingMe(env, 'u1', 'all')).tied).toBeUndefined();
    expect(await rankingMe(env, 'u2', 'all')).toMatchObject({ place: 2, tied: true, total: 2 });
    expect(await rankingMe(env, 'u3', 'all')).toMatchObject({ place: 2, tied: true, total: 2 });
    expect(await rankingMe(env, 'u4', 'all')).toMatchObject({ place: 4, tied: true, total: 1 });
  });
});

describe('favourites', () => {
  function starred(atlas: Database) {
    const rows: [string, CropName | 'gone', number][] = [['u1', 'a', 1], ['u1', 'gone', 2], ['u1', 'c', 3], ['u2', 'b', 4]];
    for (const [user, crop, m] of rows) {
      atlas.prepare('INSERT INTO favourites(user,crop,at) VALUES(?,?,?)').run(user, crop === 'gone' ? cropId(P, 2) : crops[crop].id, ms(m));
    }
  }
  it('list the same crops, newest first, a retired one as its replacement', async () => {
    const { atlas, env } = setup();
    starred(atlas);
    expect((await favouriteIds(env, 'u1')).ids).toEqual([crops.c.id, cropId(P, 2), crops.a.id].map(publicId));
    const read = [];
    for (const [offset, limit] of [[0, 60], [0, 2], [2, 2]]) {
      const after = await favouriteCrops(env, 'u1', offset, limit, cropItems);
      read.push({ ...after, items: after.items.map(i => i.source_id) });
    }
    expect(read).toEqual([{ items: ['hk:c', 'hk:b', 'hk:a'], total: 3, offset: 0, next: null }, { items: ['hk:c', 'hk:b'], total: 3, offset: 0, next: 2 },
      { items: ['hk:a'], total: 3, offset: 2, next: null }]);
    expect((await favouriteCrops(env, 'u3', 0, 60, cropItems))).toEqual({ items: [], total: 0, offset: 0, next: null });
  });
  it('star and unstar by public id, refuse an unknown crop, and send a stale text id to reload', async () => {
    const { env } = setup();
    expect(await setFavourite(env, 'u3', { crop: publicId(crops.a.id), favourite: true })).toEqual({ crop: publicId(crops.a.id), favourite: true });
    expect((await favouriteIds(env, 'u3')).ids).toEqual([publicId(crops.a.id)]);
    expect(await setFavourite(env, 'u3', { crop: publicId(crops.a.id), favourite: false })).toEqual({ crop: publicId(crops.a.id), favourite: false });
    expect((await favouriteIds(env, 'u3')).ids).toEqual([]);
    for (const crop of [publicId(cropId(P, 2)), 'nonsense!']) await expect(setFavourite(env, 'u3', { crop, favourite: true })).rejects.toBeInstanceOf(FavouriteError);
    await expect(setFavourite(env, 'u3', { crop: 'a' })).rejects.toBeInstanceOf(FavouriteError);
    await expect(setFavourite(env, 'u3', { crop: 'hk:unknown', favourite: true })).rejects.toBeInstanceOf(StaleCrop);
  });
  it(`hold at most ${FAVOURITES_HELD} crops a user`, async () => {
    const { atlas, env } = setup();
    const star = atlas.prepare('INSERT INTO favourites(user,crop,at) VALUES(?,?,?)');
    for (let i = 0; i < FAVOURITES_HELD; i++) star.run('u3', cropId(9000, i), i);
    await expect(setFavourite(env, 'u3', { crop: publicId(crops.a.id), favourite: true })).rejects.toMatchObject({ status: 429 });
  });
  it('read by the user and time index', () => {
    const { atlas } = setup();
    for (const [sql, values] of [[favouriteIdsQuery(), ['u1', 10]], [favouritePageQuery(), ['u1', 10, 0]], [favouriteCountQuery(), ['u1']]] as const) {
      const details = plan(atlas, sql, [...values]);
      expect(scans(details, ['favourites'])).toEqual([]);
      expect(details.some(d => d.includes('TEMP B-TREE'))).toBe(false);
    }
  });
});

describe('the admin lists', () => {
  for (const params of [{}, { kind: 'accounts' }, { kind: 'anonymous' }, { kind: 'admins' }, { kind: 'banned' }, { q: 'Ada' }, { kind: 'accounts', q: 'bea' },
    { kind: 'unclaimed' }, { kind: 'unclaimed', q: '0f' }]) it(`list reviewers ${JSON.stringify(params)} as before`, async () => {
    const { env } = setup();
    // Two of them saved nothing in the old site's first week: the third account and a legacy id.
    (env as any).ACCOUNTS.prepare(`UPDATE "user" SET banned=1 WHERE id='u2'`).run();
    expect(JSON.parse(JSON.stringify(await reviewers(env, new URLSearchParams(params))))).toMatchSnapshot();
  });
  it('walk the reviewers a page at a time, each once, the active first, bounded in rows read', async () => {
    const { atlas, accounts, env } = setup();
    // 120 more accounts: the even ones saved something, at times out of their order of creation.
    const user = accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt,isAnonymous) VALUES(?,?,?,1,?,?,0)`);
    for (let i = 0; i < 120; i++) {
      const id = `p${String(i).padStart(3, '0')}`, created = `2026-09-${String(1 + (i % 28)).padStart(2, '0')}T00:00:${String(i % 60).padStart(2, '0')}.000Z`;
      user.run(id, `person ${i}`, `${id}@x`, created, created);
      if (i % 2) continue;
      atlas.prepare(`INSERT INTO actors(id,key,user,via,at) VALUES(?,?,?,'account',0)`).run(100 + i, id, id);
      atlas.prepare(`INSERT INTO submissions(key,actor,request,response,at) VALUES(?,?,'{}','{}',?)`).run(`${id}:s`, 100 + i, ms(20) + ((i * 37) % 120) * 1000);
      atlas.prepare(`INSERT INTO actor_stats(actor,reviews,rounds,at) VALUES(?,0,1,?)`).run(100 + i, ms(20) + ((i * 37) % 120) * 1000);
    }
    for (const kind of ['active', 'accounts']) {
      const seen: Json[] = [];
      let offset: string | null = '0';
      do {
        const page: Json = await reviewers(env, new URLSearchParams({ kind, offset }));
        expect(page.items.length).toBeLessThanOrEqual(50);
        seen.push(...page.items);
        offset = page.next;
      } while (offset);
      const ids = seen.map(r => r.id);
      expect(new Set(ids).size).toBe(ids.length);
      const active = seen.filter(r => r.last !== null);
      // u2 is anonymous, so not among the accounts.
      expect(active.length).toBe(kind === 'active' ? 60 + 2 : 60 + 1);
      expect(active.map(r => r.last)).toEqual([...active.map(r => r.last)].sort().reverse());
      expect(seen.slice(0, active.length)).toEqual(active);
      if (kind === 'accounts') {
        const rest = seen.slice(active.length);
        expect(rest.length).toBe(60 + 1);
        expect(rest.map(r => r.createdAt)).toEqual([...rest.map(r => r.createdAt)].sort().reverse());
      } else expect(seen.length).toBe(active.length);
    }
    await expect(reviewers(env, new URLSearchParams({ offset: 'nonsense' }))).rejects.toMatchObject({ status: 422 });
  });
  for (const who of [{ user: 'u1' }, { user: 'u2' }, { actor: 'reviewer-0000000f' }, { user: 'u3' }]) it(`list ${JSON.stringify(who)}'s submissions as before`, async () => {
    const { env } = setup();
    expect(await submissions(env, new URLSearchParams(), await reviewerActors(env, who, tools))).toMatchSnapshot();
  });
  it('marks corpus targets in submission summaries with origin', async () => {
    const { atlas, env } = setup();
    const corpusCrop = cropId(Q, 2);
    atlas.exec(`INSERT INTO crops(id,kind,book,char,state,quiz,shuffle) VALUES(${corpusCrop},1,2,1,2,1,0);
      INSERT INTO submissions(id,key,actor,request,response,at,undone) VALUES(101,'u1:corpus-sub',1,'{"target":"codh:y","input":{"id":"c2","verdict":"wrong","issue":"crop"}}','{}',${ms(10)},0);
      INSERT INTO events(id,crop,revision,cut,gen,actor,submission,at,kind,label,state,issue,shown)
        VALUES(101,${corpusCrop},1,0,0,1,101,${ms(10)},1,1,2,2,1);`);
    const { items } = await submissions(env, new URLSearchParams(), await reviewerActors(env, { user: 'u1' }, tools));
    expect(items[0].targets).toEqual([{ id: publicId(corpusCrop), label: 'あ', origin: 'corpus' }]);
    expect(items[1].targets[0]).not.toHaveProperty('origin');
  });
  it('say what each kind of submission asked for', () => {
    expect(summary(canonical({ target: null, input: { label: 'あ', answers: [{ verdict: 'match' }, { verdict: 'wrong' }, { verdict: 'match' }], skipped: [{}] } })))
      .toEqual({ kind: 'round', label: 'あ', verdicts: { match: 2, wrong: 1 }, skipped: 1 });
    expect(summary(canonical({ target: '@batch', input: { character: 'い', crops: [{}, {}] } })))
      .toEqual({ kind: 'correction', label: 'い', verdicts: { wrong: 2 } });
    expect(summary(canonical({ target: '@flags', input: { finding: 'box-relabel', glyphs: [{}] } })))
      .toEqual({ kind: 'flag', label: 'box-relabel', verdicts: { wrong: 1 } });
    expect(summary(canonical({ target: 'u1', input: { verdict: 'wrong', issue: 'character', character: 'う' } })))
      .toEqual({ kind: 'crop', target: 'u1', label: 'う', verdicts: { wrong: 1 } });
  });
  it('read by index', () => {
    const { atlas } = setup();
    const checks: [string, unknown[]][] = [[activeActorsQuery(), [1e15, 0, 100]], [userWorkQuery(), ['["u1"]']], [unclaimedQuery(), [1e15, 0, '', 51]],
      [savedUsersQuery(), ['["u1"]']],
      [submissionsQuery(), ['[1,2]', 51, 0]], [rejectNamedQuery(), ['["u1:s1"]']], [rejectReviewerQuery(), ['[1]', 1e15, 0, 40]],
      [flagRowsQuery(), ['[1]']], [flaggedCorpusQuery(), []]];
    for (const [sql, values] of checks)
      expect(scans(plan(atlas, sql, values), ['events', 'submissions', 'crops', 'rejections', 'corpus_rows', 'corpus_flags'])).toEqual([]);
    expect(plan(atlas, flaggedCorpusQuery()).some(d => d.includes('crop_corpus_flagged'))).toBe(true);
    expect(scans(plan(atlas, activeActorsQuery(), [1e15, 0, 100]), ['actor_stats', 'actors'])).toEqual([]);
    const { accounts } = setup();
    expect(scans(plan(accounts, newerUsersQuery('accounts'), ['', '\uffff', '', 100]), ['user'])).toEqual([]);
  });
});

describe('corpus flags', () => {
  const glyph = { id: 'hl:a:1', character: '𛁈', realigned: '所', transcribed: 'シ' };
  it('take a finding and the glyphs it found in doubt', () => {
    expect(flagRequest({ finding: 'box-relabel', glyphs: [glyph, { id: 'hl:a:2', character: 'と' }] }, tools)).toEqual({ finding: 'box-relabel',
      glyphs: [glyph, { id: 'hl:a:2', character: 'と', realigned: null, transcribed: null }] });
  });
  it('refuse a request without a finding, a glyph twice, a glyph without its character, or too many glyphs', () => {
    for (const input of [{ glyphs: [glyph] }, { finding: 'x', glyphs: [] }, { finding: 'x', glyphs: [glyph, glyph] },
      { finding: 'x', glyphs: [{ id: 'hl:a:1' }] }, { finding: 'x', glyphs: Array.from({ length: 97 }, (_, i) => ({ id: `g${i}`, character: 'と' })) }])
      expect(() => flagRequest(input, tools)).toThrow();
  });
  it('list flagged corpus glyphs in the order their rows were first written, as before', async () => {
    const atlas = withUndo(migrated('migrations-atlas'));
    atlas.exec(`INSERT INTO books(id,key) VALUES(1,'b'); INSERT INTO pages(id,key,book,rev) VALUES(${P},'p',1,1);`);
    // Glyphs named in this order; some flagged since, one flagged by a review before the others.
    const named = [{ slot: 3, state: 'flagged', flag: null }, { slot: 1, state: 'checked', flag: null }, { slot: 7, state: 'flagged', flag: 'box-relabel' },
      { slot: 2, state: 'pending', flag: null }, { slot: 5, state: 'flagged', flag: 'box-relabel' }];
    const states: Record<string, number> = { pending: 0, checked: 1, flagged: 2 };
    named.forEach((g, i) => {
      const id = cropId(P, g.slot);
      atlas.prepare('INSERT INTO crops(id,kind,book,state,quiz,shuffle) VALUES(?,1,1,?,1,0)').run(id, states[g.state]);
      atlas.prepare('INSERT INTO corpus_rows(crop,seq) VALUES(?,?)').run(id, i + 1);
      if (g.flag) atlas.prepare(`INSERT INTO corpus_flags(crop,finding,realigned,transcribed,at) VALUES(?,?,'い',NULL,?)`).run(id, g.flag, ms(i));
    });
    // A flagged corpus glyph never named before, which the old site could not hold: it lists last.
    atlas.prepare('INSERT INTO crops(id,kind,book,state,quiz,shuffle) VALUES(?,1,1,2,1,0)').run(cropId(P, 0));
    const flag = (at: number) => ({ finding: 'box-relabel', realigned: 'い', transcribed: null, at: minute(at) });
    const before = [[publicId(cropId(P, 3)), null], [publicId(cropId(P, 7)), flag(2)], [publicId(cropId(P, 5)), flag(4)]];
    const env = { ATLAS: d1(atlas) } as unknown as Env;
    const items = async (_env: Env, ids: number[]) => ids.map(id => ({ id: publicId(id) }));
    const after = await flaggedCorpus(env, items);
    expect(after.items.map((i: Json) => [i.id, i.flag ?? null])).toEqual([...before, [publicId(cropId(P, 0)), null]]);
    expect(after.total).toBe(4);
    const unreadable = await flaggedCorpus(env, async (_env, ids) => ids.filter(id => id !== cropId(P, 7)).map(id => ({ id: publicId(id) })));
    expect([unreadable.items.length, unreadable.total]).toEqual([3, 3]);
  });
});

describe('contribution history kinds', () => {
  it('lists claims, form_decisions, rulings, written_forms, and documents with user filter and cursor pagination', async () => {
    const { atlas, env } = setup();
    atlas.exec(`
      INSERT INTO assertions(id,submission,subject,crop,predicate,scope,slot,object,value,tier,asserted_by,asserted_at) VALUES
        ('a1','s1','crop:1',${crops.a.id},'character','','','あ',NULL,'observed','u1','${minute(10)}'),
        ('a2','s2','grapheme:い',NULL,'variant','','','伊',NULL,'attested','reviewer-0000000a','${minute(12)}'),
        ('a3','s3','crop:2',${crops.b.id},'character','','','い',NULL,'observed','u2','${minute(11)}'),
        ('a4','s4','crop:3',${crops.c.id},'character','','','う',NULL,'observed','u1','${minute(13)}'),
        ('a5','s5','crop:1',${crops.a.id},'represented_by','','','f1',NULL,'observed','u1','${minute(14)}');
      INSERT INTO assertion_actions(id,submission,assertion,action,actor,at,reason) VALUES
        ('x1','sx1','a4','retract','u1','${minute(15)}',''),
        ('x2','sx2','a1','accept','u1','${minute(16)}','looks right'),
        ('x3','sx3','a3','reject','u2','${minute(17)}','wrong');
      INSERT INTO form_decisions(seq,id,at,actor,kind,family,form,cluster,revision,units,crops,note,character) VALUES
        (1,'fd1','${minute(20)}','u1','merge','あ','f1',NULL,'r1','[]','[]','merged','あ'),
        (2,'fd2','${minute(21)}','u2','split','い',NULL,NULL,'r2','[]','[]','','い');
      INSERT INTO written_forms(id,submission,crop,actor,revision,pixels,label,form,request,at) VALUES
        ('wf1','swf1',${crops.a.id},'u1',1,'{}','あ','f1','{}','${minute(25)}'),
        ('wf2','swf2',${crops.b.id},'u2',1,'{}','い',NULL,'{}','${minute(26)}');
      INSERT INTO roadmap_submissions(id,manifest_url,canonical_url,title,edition,holder,status,submitted_by,source_key,created_at,updated_at) VALUES
        ('d1','https://e/1','https://e/1','說文解字','宋本','NLC','completed','u1','shuowen','${minute(30)}','${minute(30)}'),
        ('d2','https://e/2','https://e/2','玉篇','明本','NDL','planned','u2',NULL,'${minute(31)}','${minute(31)}'),
        ('d3','https://e/3','https://e/3','Rejected Doc',NULL,NULL,'rejected','u1',NULL,'${minute(32)}','${minute(32)}');
    `);

    // Claims: excludes retracted (a4) and represented_by (a5); merges u1 + legacy reviewer-0000000a.
    const c1 = await history(env, new URLSearchParams({ kind: 'claims', user: 'u1', limit: '1' }), 'u1', tools);
    expect(c1.items.map((i: Json) => [i.id, i.kind, i.label, i.reviewer.name, i.reviewer.mine])).toEqual([['a2', 'claim', '伊', 'Ada', true]]);
    expect(c1.next).toBeTruthy();
    const c2 = await history(env, new URLSearchParams({ kind: 'claims', user: 'u1', limit: '5', before: c1.next! }), 'u1', tools);
    expect(c2.items.map((i: Json) => [i.id, i.target])).toEqual([['a1', publicId(crops.a.id)]]);
    expect(c2.next).toBeNull();

    // Form decisions
    const fd = await history(env, new URLSearchParams({ kind: 'form_decisions', user: 'u1' }), 'u1', tools);
    expect(fd.items.map((i: Json) => [i.id, i.kind, i.decision, i.family, i.form])).toEqual([['fd1', 'form_decision', 'merge', 'あ', 'f1']]);

    // Rulings (excludes retract x1)
    const ru = await history(env, new URLSearchParams({ kind: 'rulings' }), 'u1', tools);
    expect(ru.items.map((i: Json) => [i.id, i.action, i.reason])).toEqual([['x3', 'reject', 'wrong'], ['x2', 'accept', 'looks right']]);

    // Written forms
    const wf = await history(env, new URLSearchParams({ kind: 'written_forms', user: 'u1' }), 'u1', tools);
    expect(wf.items.map((i: Json) => [i.id, i.target, i.label])).toEqual([['wf1', publicId(crops.a.id), 'あ']]);

    // Documents (excludes rejected d3)
    const docs = await history(env, new URLSearchParams({ kind: 'documents', user: 'u1' }), 'u1', tools);
    expect(docs.items.map((i: Json) => [i.id, i.title, i.source_key])).toEqual([['d1', '說文解字', 'shuowen']]);

    await expect(history(env, new URLSearchParams({ kind: 'bogus' }), 'u1', tools)).rejects.toMatchObject({ status: 400 });
    await expect(history(env, new URLSearchParams({ kind: 'claims', before: 'bad' }), 'u1', tools)).rejects.toMatchObject({ status: 422 });
  });

  it('resolves internal IDs in claims, rulings, and form_decisions into readable labels', async () => {
    const { atlas, env } = setup();
    atlas.exec(`
      INSERT INTO representations(id,scheme,value) VALUES
        ('rp:1','unicode','旣'),
        ('rp:2','ids','⿰女老');
      INSERT INTO forms(id,anchor,created_by,created_at) VALUES
        ('fm:known','rp:1','u1','${minute(1)}'),
        ('fm:ids','rp:2','u1','${minute(1)}');
      INSERT INTO structures(id,label,scheme,policy,version,created_by,created_at) VALUES
        ('st:1','⿰女老','ids','default',1,'u1','${minute(1)}');
      INSERT INTO words(id,language,reading,class) VALUES
        ('ja/にしん/名詞','ja','にしん','名詞');
      INSERT INTO assertions(id,submission,subject,crop,predicate,scope,slot,object,value,tier,asserted_by,asserted_at) VALUES
        ('c1','s1','hl-gap:1',${crops.a.id},'has_grapheme','','','U+753A',NULL,'observed','u1','${minute(40)}'),
        ('c2','s2','ar:1',${crops.a.id},'has_form','','','fm:known',NULL,'observed','u1','${minute(41)}'),
        ('c3','s3','ar:2',${crops.b.id},'has_form','','','fm:missing',NULL,'observed','u1','${minute(42)}'),
        ('c4','s4','fm:ids',NULL,'has_structure','','','st:1',NULL,'observed','u1','${minute(43)}'),
        ('c5','s5','hl-gap:2',${crops.a.id},'bears_ruby','','',NULL,'{"at":0,"ruby":["𛁠い"],"run":["鯛"]}','observed','u1','${minute(44)}'),
        ('c6','s6','hl-gap:3',${crops.a.id},'writes_word','','','ja/にしん/名詞',NULL,'observed','u1','${minute(45)}'),
        ('c7','s7','hl-gap:4',${crops.b.id},'writes_word','','','ja/missing/名詞',NULL,'observed','u1','${minute(45)}');
      INSERT INTO assertion_actions(id,submission,assertion,action,actor,at,reason) VALUES
        ('r1','sr1','c2','accept','u1','${minute(46)}','');
      INSERT INTO form_decisions(seq,id,at,actor,kind,family,form,cluster,revision,units,crops,note,character) VALUES
        (10,'fd10','${minute(47)}','u1','cluster','U+306B','𛂋',NULL,'r1','[]','[]','',NULL);
    `);

    const claims = await history(env, new URLSearchParams({ kind: 'claims', limit: '10' }), 'u1', tools);
    const byId = new Map(claims.items.map((i: Json) => [i.id, i]));
    expect(byId.get('c1')).toMatchObject({ label: '町', subject_label: 'あ', object_label: '町' });
    expect(byId.get('c2')).toMatchObject({ label: 'あ', subject_label: 'あ', object_label: '旣' });
    expect(byId.get('c3')).toMatchObject({ label: 'い', subject_label: 'い', object_label: null });
    expect(byId.get('c4')).toMatchObject({ label: '⿰女老', subject_label: '⿰女老', object_label: '⿰女老' });
    expect(byId.get('c5')).toMatchObject({ label: 'あ', subject_label: 'あ', object_label: null });
    expect(byId.get('c6')).toMatchObject({ label: 'あ', subject_label: 'あ', object_label: 'にしん' });
    expect(byId.get('c7')).toMatchObject({ label: 'い', subject_label: 'い', object_label: null });

    const rulings = await history(env, new URLSearchParams({ kind: 'rulings', limit: '10' }), 'u1', tools);
    expect(rulings.items[0]).toMatchObject({ id: 'r1', label: 'あ', subject_label: 'あ', object_label: '旣' });

    const fd = await history(env, new URLSearchParams({ kind: 'form_decisions', limit: '10' }), 'u1', tools);
    expect(fd.items[0]).toMatchObject({ id: 'fd10', family: 'U+306B', label: 'に', form: '𛂋' });
  });

  it('serves every contribution history kind by index without temp B-tree', () => {
    const { atlas } = setup();
    const tables = ['assertions', 'assertion_actions', 'form_decisions', 'written_forms', 'roadmap_submissions', 'collation_answers',
      'crops', 'graphemes', 'forms', 'representations', 'structures', 'words'];
    const queries = [
      claimsHistoryQuery(null, null),
      claimsHistoryQuery('u1', { at: minute(20), id: 'a9' }),
      formDecisionsHistoryQuery(null, null),
      formDecisionsHistoryQuery('u1', { at: minute(20), id: 9 }),
      rulingsHistoryQuery(null, null),
      rulingsHistoryQuery('u1', { at: minute(20), id: 'x9' }),
      writtenFormsHistoryQuery(null, null),
      writtenFormsHistoryQuery('u1', { at: minute(20), id: 'wf9' }),
      documentsHistoryQuery(null, null),
      documentsHistoryQuery('u1', { at: minute(20), id: 'd9' }),
      collationsHistoryQuery(null, null),
      collationsHistoryQuery('u1', { at: String(ms(20)), id: 'pianhai\ta|b\tu1' }),
    ];
    for (const q of queries) {
      const details = plan(atlas, q.sql, [...q.values, 21]);
      expect(scans(details, tables)).toEqual([]);
      expect(details.some(d => d.includes('USE TEMP B-TREE FOR ORDER BY'))).toBe(false);
    }
    for (const [sql, param] of [
      [historyCropLabelsQuery(), '[1]'],
      [historyFormLabelsQuery(), '["fm:1"]'],
      [historyStructureLabelsQuery(), '["st:1"]'],
      [historyWordLabelsQuery(), '["ja/w/名詞"]'],
      [historyBookTitlesQuery(), '["b1"]'],
    ] as const) {
      const details = plan(atlas, sql, [param]);
      expect(scans(details, [...tables, 'books'])).toEqual([]);
      expect(details.some(d => d.includes('USE TEMP B-TREE FOR ORDER BY'))).toBe(false);
    }

    // Prove the guard: dropping the index causes a full scan / temp B-tree.
    const { atlas: fresh } = setup();
    fresh.exec('DROP INDEX assertion_claim_recent');
    const degraded = plan(fresh, claimsHistoryQuery(null, null).sql, [21]);
    expect(scans(degraded, ['assertions']).length > 0 || degraded.some(d => d.includes('USE TEMP B-TREE FOR ORDER BY'))).toBe(true);
  });

  it('returns contributor standing summary on ?summary=1 and respects public_ranking opt-out', async () => {
    const { atlas, env } = setup();
    await refreshStandings(env, minute(40));

    const summaryPlan = plan(atlas, contributorStandingQuery(), ['u1']);
    expect(scans(summaryPlan, ['standings'])).toEqual([]);
    expect(summaryPlan.some(d => d.includes('USE TEMP B-TREE FOR ORDER BY'))).toBe(false);

    const res = await history(env, new URLSearchParams({ user: 'u1', summary: '1' }), 'u3', tools);
    expect(res.contributor).toMatchObject({
      user: 'u1',
      name: 'Ada',
      image: '/a.png',
      mine: false,
      place: 1,
      counts: { reviews: 4, written_forms: 0, form_decisions: 0, claims: 0, rulings: 0, documents: 0 },
    });

    // Opting out of public_ranking hides `place` from other viewers while keeping it for `me`.
    await updatePreferences(env, 'u1', { public_ranking: false });
    const otherView = await history(env, new URLSearchParams({ kind: 'claims', user: 'u1', summary: '1' }), 'u3', tools);
    expect(otherView.contributor.place).toBeNull();
    expect(otherView.contributor.counts.reviews).toBe(4);

    const selfView = await history(env, new URLSearchParams({ kind: 'claims', user: 'u1', summary: '1' }), 'u1', tools);
    expect(selfView.contributor.place).toBe(1);
    expect(selfView.contributor.mine).toBe(true);

    // Tied contributors share the same place and carry `tied: true` in their summary.
    atlas.exec(`
      INSERT INTO actors(id,key,user) VALUES (5,'u3:r','u3');
      INSERT INTO actor_stats(actor,reviews) VALUES (5,4);
    `);
    await refreshStandings(env, minute(41));
    const tiedView = await history(env, new URLSearchParams({ user: 'u3', summary: '1' }), 'u3', tools);
    expect(tiedView.contributor).toMatchObject({ user: 'u3', place: 1, tied: true });
  });

  it('attributes, paginates, and scores active collation answers while ignoring skipped and cleared rows', async () => {
    const { atlas, env } = setup();
    atlas.exec(`
      INSERT INTO collation_answers(work,pair,user_id,label,style,wrong,created_at,updated_at) VALUES
        ('pianhai','p1|q1','u1','diff',1,NULL,${ms(10)},${ms(10)}),
        ('guangyun-a|guangyun-b','a1|b1','u1','added',0,'z',${ms(12)},${ms(12)}),
        ('pianhai','p2|q2','u1','skip',0,NULL,${ms(13)},${ms(13)}),
        ('pianhai','p3|q3','u1',NULL,0,NULL,${ms(14)},${ms(14)}),
        ('guangyun-a|guangyun-b','a2|b2','u3','repl',0,NULL,${ms(11)},${ms(11)});
    `);
    await refreshStandings(env, minute(45));

    // Scoring & ranking: u1 has 2 active collations (+4 reviews = 6 total); u3 has 1 collation (no reviews = 1 total).
    expect((await rankingRows(env, 'collations')).map(r => [r.name, r.total, r.collations])).toEqual([
      ['Ada', 2, 2],
      ['Bea', 1, 1],
    ]);
    expect(await rankingMe(env, 'u3', 'collations')).toMatchObject({ kind: 'collations', place: 2, total: 1, collations: 1, all_total: 1 });
    expect(await rankingMe(env, 'u1', 'all')).toMatchObject({ total: 6, reviews: 4, collations: 2, all_total: 6 });

    // History & attribution: newest first, skip and NULL excluded, cursor pagination works cleanly.
    const page1 = await history(env, new URLSearchParams({ kind: 'collations', limit: '2' }), 'u1', tools);
    expect(page1.items.map((x: any) => [x.work, x.pair, x.collation_label, x.reviewer.name, x.reviewer.mine])).toEqual([
      ['guangyun-a|guangyun-b', 'a1|b1', 'added', 'Ada', true],
      ['guangyun-a|guangyun-b', 'a2|b2', 'repl', 'Bea', false],
    ]);
    expect(page1.next).toBeTruthy();

    const page2 = await history(env, new URLSearchParams({ kind: 'collations', limit: '2', before: page1.next! }), 'u1', tools);
    expect(page2.items.map((x: any) => [x.work, x.pair, x.collation_label, x.style, x.reviewer.name])).toEqual([
      ['pianhai', 'p1|q1', 'diff', true, 'Ada'],
    ]);
    expect(page2.next).toBeNull();

    // Per-user filter + contributor summary includes collations count.
    const mineOnly = await history(env, new URLSearchParams({ kind: 'collations', user: 'u1', summary: '1' }), 'u1', tools);
    expect(mineOnly.items).toHaveLength(2);
    expect(mineOnly.contributor.counts.collations).toBe(2);
  });
});
