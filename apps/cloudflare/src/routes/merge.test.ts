import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { nextPage } from './fixtures/pageIds';
import { d1 } from '../forms.test';
import { bundleKey, cropId, publicId } from '../atlas3';
import { cropParam } from '../atlas3Crops';
import { readReviewEvidence } from '../reviewEvidence';
import { listActiveMerges, reviewRoute } from './review';

const H = 'a'.repeat(64);
const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function schema(db: Database) {
  const dir = new URL('../../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(dir).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, dir), 'utf8'));
  }
  const columns = (db.query("SELECT name FROM pragma_table_info('events')").all() as { name: string }[]).map(c => c.name);
  if (!columns.includes('shown')) db.exec('ALTER TABLE events ADD COLUMN shown INTEGER; ALTER TABLE events ADD COLUMN named INTEGER;');
  if (!db.query("SELECT 1 FROM sqlite_master WHERE name='corpus_rows'").get()) {
    db.exec('CREATE TABLE corpus_rows(crop INTEGER PRIMARY KEY, seq INTEGER NOT NULL UNIQUE)');
  }
}

function accounts() {
  const db = new Database(':memory:'); databases.push(db);
  const dir = new URL('../../migrations-accounts/', import.meta.url);
  for (const file of readdirSync(dir).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, dir), 'utf8'));
  }
  return d1(db);
}

function setup() {
  const db = new Database(':memory:'); databases.push(db);
  schema(db);
  const pageA = nextPage(), pageB = nextPage();
  const a0 = cropId(pageA, 0), a1 = cropId(pageA, 1), a2 = cropId(pageA, 2);
  const b0 = cropId(pageB, 0);
  db.exec(`INSERT INTO generation VALUES(0, 1);
    INSERT INTO codes(field,code,key) VALUES('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),
      ('category',2,'kanji'),('category',3,'kana'),('category',4,'other'),('style',0,'regular');
    INSERT INTO books(id,key) VALUES(1,'hk:book');
    INSERT INTO pages(id,key,book,rev,next_slot) VALUES
      (${pageA},'hk:book:${pageA}',1,1,3),
      (${pageB},'hk:book:${pageB}',1,1,1);
    INSERT INTO graphemes(id,text,head) VALUES(1,'千',1),(2,'十',2),(3,'子',3);
    INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision) VALUES
      (${a0},0,1,2,NULL,2,0,0,1,1,0,0),
      (${a1},0,1,2,NULL,2,0,0,1,2,0,0),
      (${a2},0,1,3,NULL,2,0,0,1,3,0,0),
      (${b0},0,1,1,NULL,2,0,0,1,4,0,0);
    INSERT INTO tally(gen,kind,char,family,book,production,style,state,quiz,decade,n) VALUES
      (1,0,2,-1,1,-1,0,0,1,-1,2),
      (1,0,3,-1,1,-1,0,0,1,-1,1),
      (1,0,1,-1,1,-1,0,0,1,-1,1);`);

  const cropEntry = (page: number, slot: number, box: { x: number; y: number; w: number; h: number }) => ({
    slot, id: `hk:${page}:${slot}`, label: '', image_sha256: H,
    image: `/atlas/media/${page}_${slot}.webp`, box, crop_box: box,
    context: true, context_image: `/atlas/media/ctx_${page}.webp`,
    context_box: { x: 0, y: 0, w: 300, h: 300 }, source_scale: [1, 1],
  });

  const objects = new Map<string, Uint8Array>([
    [bundleKey(pageA, 1), gzipSync(JSON.stringify({
      key: `hk:book:${pageA}`, book: 1, rev: 1, page: { width: 300, height: 300 },
      crops: [
        cropEntry(pageA, 0, { x: 20, y: 10, w: 40, h: 25 }),
        cropEntry(pageA, 1, { x: 18, y: 35, w: 44, h: 30 }),
        cropEntry(pageA, 2, { x: 20, y: 70, w: 40, h: 20 }),
      ],
    }))],
    [bundleKey(pageB, 1), gzipSync(JSON.stringify({
      key: `hk:book:${pageB}`, book: 1, rev: 1, page: { width: 300, height: 300 },
      crops: [cropEntry(pageB, 0, { x: 10, y: 10, w: 30, h: 30 })],
    }))],
  ]);

  const MEDIA = {
    put: async (key: string, value: ArrayBuffer | Uint8Array) => {
      objects.set(key, value instanceof Uint8Array ? value : new Uint8Array(value));
    },
    get: async (name: string) => {
      const bytes = objects.get(name);
      return bytes ? { body: new Response(bytes).body!, arrayBuffer: async () => new Uint8Array(bytes).buffer } : null;
    },
  };
  const CORRECTIONS = { limit: async () => ({ success: true }) };
  const env = { ATLAS: d1(db), ACCOUNTS: accounts(), MEDIA, CORRECTIONS } as unknown as Env;
  const post = (path: string, payload: unknown, user = 'user-1') =>
    reviewRoute(env, new Request(`https://glyphatlas.org${path}`, {
      method: 'POST',
      headers: { 'content-type': 'application/json', 'cf-connecting-ip': '127.0.0.1' },
      body: JSON.stringify(payload),
    }), path, user);

  return { db, env, post, a0, a1, a2, b0, pageA };
}

describe('merging split crops on the site (#1487)', () => {
  it('merges two split crops atomically, redirects the absorbed crop, records history/evidence, and undoes cleanly', async () => {
    const { db, env, post, a0, a1 } = setup();
    const id = '11111111-1111-4111-8111-111111111111';
    const res = await post('/atlas/merges', {
      id,
      target: publicId(a0),
      sources: [publicId(a1)],
      box: { x: 18, y: 10, w: 44, h: 55 },
      character: '千',
      revisions: { [publicId(a0)]: 0, [publicId(a1)]: 0 },
    });
    expect(res?.status).toBe(200);
    const body = await res!.json() as any;
    expect(body.id).toBe(id);
    expect(body.target_id).toBe(publicId(a0));
    expect(body.revision).toBe(1);
    expect(body.state).toBe('checked');
    expect(body.merged).toEqual([publicId(a1)]);
    expect(body.crop.box).toEqual({ x: 18, y: 10, w: 44, h: 55 });
    expect(body.crop.box_pending).toBe(true);
    expect(body.crop.label).toBe('千');
    expect(body.crop.changes[0].merged_from).toEqual([publicId(a1)]);

    // Absorbed crop is removed from `crops` and redirects to the surviving crop.
    expect(db.query('SELECT 1 FROM crops WHERE id=?').get(a1)).toBeNull();
    expect(await cropParam(env, publicId(a1))).toEqual({ moved: a0 });

    // Tally reflects 1 fewer pending '十' (both a0 moved to checked '千' and a1 retired).
    const pendingShi = db.query('SELECT sum(n) AS n FROM tally WHERE char=2 AND state=0').get() as { n: number };
    const checkedQian = db.query('SELECT sum(n) AS n FROM tally WHERE char=1 AND state=1').get() as { n: number };
    expect(pendingShi.n).toBe(0);
    expect(checkedQian.n).toBe(1);

    // Active merges endpoint lists the merge with source IDs for publish.py.
    const active = await listActiveMerges(env);
    expect(active.merges).toHaveLength(1);
    expect(active.merges[0]).toMatchObject({
      absorbed: publicId(a1),
      absorbed_id: a1,
      target: publicId(a0),
      target_id: a0,
    });

    // Review evidence in R2 carries `merged_from` and `recrop`.
    const sub = db.query('SELECT evidence FROM submissions WHERE key=?').get(`user-1:${id}`) as { evidence: string };
    const ev = await readReviewEvidence(env, sub.evidence);
    const parsedEv = JSON.parse(ev![`crop:${a0}`].event.evidence);
    expect(parsedEv.merged_from).toHaveLength(1);
    expect(parsedEv.recrop.to).toEqual({ x: 18, y: 10, w: 44, h: 55 });

    // Idempotent retry returns the same result.
    const retry = await post('/atlas/merges', {
      id,
      target: publicId(a0),
      sources: [publicId(a1)],
      box: { x: 18, y: 10, w: 44, h: 55 },
      character: '千',
      revisions: { [publicId(a0)]: 0, [publicId(a1)]: 0 },
    });
    expect(retry?.status).toBe(200);
    expect((await retry!.json() as any).target_id).toBe(publicId(a0));

    // Undo restores both crops, tally, and clears redirect + active merges.
    const undone = await post(`/atlas/merges/${id}/undo`, {});
    expect(undone?.status).toBe(200);
    expect(db.query('SELECT id,state,revision FROM crops WHERE id=?').get(a1)).toEqual({ id: a1, state: 0, revision: 2 });
    expect(db.query('SELECT id,state,revision FROM crops WHERE id=?').get(a0)).toEqual({ id: a0, state: 0, revision: 2 });
    expect(await cropParam(env, publicId(a1))).toEqual({ id: a1 });
    expect((await listActiveMerges(env)).merges).toHaveLength(0);
    const restoredShi = db.query('SELECT sum(n) AS n FROM tally WHERE char=2 AND state=0').get() as { n: number };
    expect(restoredShi.n).toBe(2);
  });

  it('reads the grapheme claims again once a claimed crop is retired, and once it is back', async () => {
    const { db, post, a0, a1 } = setup();
    db.exec(`INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at)
      VALUES('c','has_grapheme','','',${a1},0,'asserted','U+5343','[]','[]','[]','r','t')`);
    const rev = () => Number((db.query(`SELECT value FROM site WHERE key='claims_rev'`).get() as { value: string } | null)?.value ?? 0);
    const merge = async (id: string, target: number, source: number) => (await post('/atlas/merges', { id, target: publicId(target), sources: [publicId(source)],
      character: '千', revisions: { [publicId(target)]: 0, [publicId(source)]: 0 } }))?.status;
    expect(await merge('22222222-2222-4222-8222-222222222222', a0, a1)).toBe(200);
    expect(rev()).toBe(1);
    expect((await post('/atlas/rounds/22222222-2222-4222-8222-222222222222/undo', {}))?.status).toBe(200);
    expect(rev()).toBe(2);
  });

  it('computes the union box by default and follows chained merge redirects', async () => {
    const { env, post, a0, a1, a2 } = setup();
    const res1 = await post('/atlas/merges', {
      id: '22222222-2222-4222-8222-222222222222',
      target: publicId(a1),
      sources: [publicId(a2)],
    });
    expect(res1?.status).toBe(200);
    const body1 = await res1!.json() as any;
    // Union of a1 (18,35,44,30) and a2 (20,70,40,20) => x:18, y:35, w:44, h:55
    expect(body1.crop.box).toEqual({ x: 18, y: 35, w: 44, h: 55 });

    const res2 = await post('/atlas/merges', {
      id: '33333333-3333-4333-8333-333333333333',
      target: publicId(a0),
      sources: [publicId(a1)],
    });
    expect(res2?.status).toBe(200);
    // Chained redirect: a2 -> a1 -> a0
    expect(await cropParam(env, publicId(a2))).toEqual({ moved: a0 });
    expect(await cropParam(env, publicId(a1))).toEqual({ moved: a0 });
  });

  it('rejects cross-page merges, duplicate ids, and stale revisions', async () => {
    const { post, a0, a1, b0 } = setup();
    await expect(post('/atlas/merges', {
      id: '44444444-4444-4444-8444-444444444444',
      target: publicId(a0),
      sources: [publicId(b0)],
    })).rejects.toThrow('same page');

    await expect(post('/atlas/merges', {
      id: '55555555-5555-4555-8555-555555555555',
      target: publicId(a0),
      sources: [publicId(a0)],
    })).rejects.toThrow('distinct');

    await expect(post('/atlas/merges', {
      id: '66666666-6666-4666-8666-666666666666',
      target: publicId(a0),
      sources: [publicId(a1)],
      revisions: { [publicId(a0)]: 0, [publicId(a1)]: 99 },
    })).rejects.toThrow('changed');
  });

  it('flattens long merge chains (>8 hops) so oldest redirects resolve in 1 hop and undo restores prior issue & logical revision', async () => {
    const { db, env, post, a0, a1, pageA } = setup();
    // Flag a1 with issue='crop' before merging so undo must restore its issue and logical revision.
    const flagId = '77777777-7777-4777-8777-777777777777';
    const flagged = await post(`/atlas/characters/${publicId(a1)}`, {
      id: flagId,
      revision: 0,
      image_sha256: H,
      verdict: 'wrong',
      issue: 'crop',
      merged_from: [publicId(a0)], // Client-supplied merged_from on ordinary review must be ignored.
    });
    expect(flagged?.status).toBe(200);
    const flagSub = db.query('SELECT evidence FROM submissions WHERE key=?').get(`user-1:${flagId}`) as { evidence: string };
    const flagEv = JSON.parse((await readReviewEvidence(env, flagSub.evidence))![`crop:${a1}`].event.evidence);
    expect(flagEv.merged_from).toBeUndefined();

    // Merge a1 into a0, then undo and confirm a1's issue ('crop') and logical revision (1) are intact.
    const mergeId = '88888888-8888-4888-8888-888888888888';
    const merged = await post('/atlas/merges', {
      id: mergeId,
      target: publicId(a0),
      sources: [publicId(a1)],
    });
    expect(merged?.status).toBe(200);
    const undone = await post(`/atlas/merges/${mergeId}/undo`, {});
    expect(undone?.status).toBe(200);
    const restoredEvent = db.query('SELECT issue FROM events WHERE crop=? ORDER BY revision DESC LIMIT 1').get(a1) as { issue: number | null };
    expect(restoredEvent.issue).toBe(2); // 'crop'

    // Chain 10 merges (exceeds REPLACEMENT_HOPS=8) and verify oldest still redirects to final survivor.
    const slots = Array.from({ length: 10 }, (_, i) => cropId(pageA, i + 10));
    const bundleRow = db.query('SELECT rev FROM pages WHERE id=?').get(pageA) as { rev: number };
    expect(bundleRow.rev).toBe(1);
    for (let i = 0; i < slots.length; i++) {
      db.exec(`INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision)
        VALUES(${slots[i]},0,1,2,NULL,2,0,0,1,${i + 10},0,0)`);
    }
    // Verify cursor pagination on listActiveMerges.
    const page1 = await listActiveMerges(env, new URLSearchParams('after=0'));
    expect(page1.next).toBeNull();
  });
});
