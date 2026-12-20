import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { d1 } from './forms.test';
import { bundleKey, cropId, publicId } from './atlas3';
import { body, canonical, literal, text } from './input';
import { FIELD, HUMAN_VERIFIED, MACHINE_PREDICTED } from './fieldLocks';
import { foundCrop } from './cropRecords';
import { reject } from './routes/admin';
import { setForm, setGrapheme, type ClaimTools } from './routes/claims';
import { formsRoute } from './routes/forms';
import { formatPageCrop } from './routes/pageCrops';
import { reviewRoute } from './routes/review';
import { nextPage } from './routes/fixtures/pageIds';

const H = 'a'.repeat(64);
const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function setup() {
  const db = new Database(':memory:');
  databases.push(db);
  const dir = new URL('../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(dir).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, dir), 'utf8'));
  }
  const page = nextPage();
  const ids = [0, 1, 2].map(slot => cropId(page, slot));
  db.exec(`INSERT INTO generation VALUES(0,3);
    INSERT INTO codes(field,code,key) VALUES
      ('state',0,'pending'),('state',1,'checked'),('state',2,'flagged'),
      ('category',2,'kanji'),('category',3,'kana'),('category',4,'other'),
      ('style',0,'cursive'),('style',1,'regular');
    INSERT INTO books(id,key) VALUES(1,'hk:book');
    INSERT INTO pages(id,key,book,rev,next_slot) VALUES(${page},'hk:book:${page}',1,1,3);
    INSERT INTO graphemes(id,text,head) VALUES(1,'は',1),(2,'あ',2),(3,'い',3);`);
  ids.forEach((id, slot) => db.exec(`INSERT INTO crops(id,kind,book,char,production,category,style,state,quiz,shuffle,cut,revision)
    VALUES(${id},0,1,1,NULL,3,0,0,1,${slot},0,0)`));

  const crops = [0, 1, 2].map(slot => ({
    slot, id: `hk:${page}:${slot}`, label: 'は', image_sha256: H, image: `/atlas/media/${slot}.webp`,
    box: { x: 10 * slot, y: 0, w: 10, h: 10 }, context: true, context_image: '/atlas/media/ctx.webp',
    context_box: { x: 0, y: 0, w: 200, h: 200 }, crop_box: { x: 10 * slot, y: 0, w: 10, h: 10 },
    source_scale: [1, 1],
  }));
  const objects = new Map<string, Uint8Array>([
    [bundleKey(page, 1), gzipSync(JSON.stringify({ page: { id: `hk:book:${page}`, width: 200, height: 200 }, crops }))],
  ]);
  const media = {
    get: async (key: string) => {
      const bytes = objects.get(key);
      return bytes ? { body: new Response(bytes).body } : null;
    },
    put: async (key: string, value: ArrayBuffer | Uint8Array | string) => {
      const bytes = typeof value === 'string' ? new TextEncoder().encode(value)
        : value instanceof Uint8Array ? value : new Uint8Array(value);
      objects.set(key, bytes);
    },
  };
  const limit = { limit: async () => ({ success: true }) };
  const accountsDb = new Database(':memory:');
  databases.push(accountsDb);
  const accDir = new URL('../migrations-accounts/', import.meta.url);
  for (const file of readdirSync(accDir).filter(f => f.endsWith('.sql')).sort()) {
    accountsDb.exec(readFileSync(new URL(file, accDir), 'utf8'));
  }
  const env = {
    ATLAS: d1(db),
    ACCOUNTS: d1(accountsDb),
    MEDIA: media,
    CORRECTIONS: limit,
    CLAIMS: limit,
  } as unknown as Env;
  const ctx = { waitUntil: (p: Promise<unknown>) => { void p; } } as unknown as ExecutionContext;
  const locks = (crop: number) => db.query('SELECT field,cut,verified_value,actor FROM crop_field_locks WHERE crop=? ORDER BY field').all(crop) as
    { field: number; cut: number; verified_value: string | null; actor: string }[];
  return { db, env, ctx, ids, objects, locks };
}

const uuid = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;
const post = (env: Env, path: string, payload: unknown, user = 'u1') =>
  reviewRoute(env, new Request('https://x' + path, {
    method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload),
  }), path, user);

const claimTools: ClaimTools = {
  fail: (status, message) => { throw Object.assign(new Error(message), { status }); },
  body,
  text,
  canonical,
  literal,
  integer: (_q, _k, fallback) => fallback,
};

describe('Step 2 human review API field locks', () => {
  it('locks grapheme and bbox on review, exposes field_status, and supports explicit release with audit', async () => {
    const { db, env, ids, locks } = setup();
    const id = ids[0], pub = publicId(id);

    // Match locks grapheme only
    const r1 = await post(env, `/atlas/characters/${pub}`, {
      id: uuid(1), revision: 0, image_sha256: H, verdict: 'match',
    }, 'u1');
    expect(r1!.status).toBe(200);
    expect(locks(id)).toEqual([{ field: FIELD.grapheme, cut: 0, verified_value: '"は"', actor: 'u1' }]);

    const found1 = await foundCrop(env, id);
    expect(found1!.record.field_status).toEqual({
      bbox: MACHINE_PREDICTED, grapheme: HUMAN_VERIFIED, form: MACHINE_PREDICTED, style: MACHINE_PREDICTED,
    });

    // Redraw locks bbox at cut + 1 and updates grapheme lock
    const r2 = await post(env, `/atlas/characters/${pub}`, {
      id: uuid(2), revision: 1, image_sha256: H, verdict: 'match', box: { x: 2, y: 3, w: 12, h: 14 },
    }, 'u2');
    expect(r2!.status).toBe(200);
    expect(locks(id)).toEqual([
      { field: FIELD.bbox, cut: 1, verified_value: '{"h":14,"w":12,"x":2,"y":3}', actor: 'u2' },
      { field: FIELD.grapheme, cut: 1, verified_value: '"は"', actor: 'u2' },
    ]);

    // Stale revision cannot release a newer verification lock
    await expect(post(env, `/atlas/characters/${pub}/locks/release`, { field: 'bbox', revision: 1 }, 'u1'))
      .rejects.toMatchObject({ status: 409 });

    // Explicit release clears bbox lock and writes audit row
    const rel = await post(env, `/atlas/characters/${pub}/locks/release`, { field: 'bbox', revision: 2, reason: 'recheck' }, 'u2');
    expect(rel!.status).toBe(200);
    const bodyOut = await rel!.json() as { field_status: Record<string, string>; field_provenance: Record<string, { status: string; version: string }> };
    expect(bodyOut.field_status).toEqual({
      bbox: MACHINE_PREDICTED, grapheme: HUMAN_VERIFIED, form: MACHINE_PREDICTED, style: MACHINE_PREDICTED,
    });
    expect(bodyOut.field_provenance.grapheme).toEqual({ status: HUMAN_VERIFIED, version: 'legacy' });
    const audit = db.query('SELECT field,action,old_cut,old_value,actor,reason FROM field_lock_audit WHERE crop=?').get(id);
    expect(audit).toEqual({
      field: FIELD.bbox, action: 'release', old_cut: 1,
      old_value: '{"h":14,"w":12,"x":2,"y":3}', actor: 'u2', reason: 'recheck',
    });
  });

  it('replays surviving verification on undo and admin rejection instead of blindly deleting locks', async () => {
    const { env, ids, locks } = setup();
    const id = ids[0], pub = publicId(id);

    // Human 1 confirms 'は' and redraws box B1
    expect((await post(env, `/atlas/characters/${pub}`, {
      id: uuid(10), revision: 0, image_sha256: H, verdict: 'match', box: { x: 1, y: 1, w: 10, h: 10 },
    }, 'u1'))!.status).toBe(200);

    // Human 2 corrects to 'あ' and redraws box B2
    expect((await post(env, `/atlas/characters/${pub}`, {
      id: uuid(11), revision: 1, image_sha256: H, verdict: 'wrong', issue: 'character', character: 'あ',
      box: { x: 4, y: 5, w: 12, h: 12 },
    }, 'u2'))!.status).toBe(200);
    expect(locks(id)).toEqual([
      { field: FIELD.bbox, cut: 1, verified_value: '{"h":12,"w":12,"x":4,"y":5}', actor: 'u2' },
      { field: FIELD.grapheme, cut: 1, verified_value: '"あ"', actor: 'u2' },
    ]);

    // Human 2 undoes -> replays Human 1's surviving bbox B1 and grapheme 'は'
    expect((await post(env, `/atlas/rounds/${uuid(11)}/undo`, {}, 'u2'))!.status).toBe(200);
    expect(locks(id)).toEqual([
      { field: FIELD.bbox, cut: 1, verified_value: '{"h":10,"w":10,"x":1,"y":1}', actor: 'u1' },
      { field: FIELD.grapheme, cut: 1, verified_value: '"は"', actor: 'u1' },
    ]);

    // Admin rejection of a reviewer's stack replays surviving verification, then clears when all are rejected
    const id2 = ids[1], pub2 = publicId(id2);
    expect((await post(env, `/atlas/characters/${pub2}`, {
      id: uuid(12), revision: 0, image_sha256: H, verdict: 'match',
    }, 'u3'))!.status).toBe(200);
    expect((await post(env, `/atlas/characters/${pub2}`, {
      id: uuid(13), revision: 1, image_sha256: H, verdict: 'wrong', issue: 'character', character: 'あ',
    }, 'u3'))!.status).toBe(200);
    expect(locks(id2)).toEqual([{ field: FIELD.grapheme, cut: 0, verified_value: '"あ"', actor: 'u3' }]);

    const rej1 = await reject(env, 'admin', { submissions: [`u3:${uuid(13)}`], reason: 'bad edit' }, { text });
    expect(rej1.rejected).toBe(1);
    expect(locks(id2)).toEqual([{ field: FIELD.grapheme, cut: 0, verified_value: '"は"', actor: 'u3' }]);

    const rejAll = await reject(env, 'admin', { actor: 'u3', reason: 'revert all' }, { text });
    expect(rejAll.rejected).toBe(1);
    expect(locks(id2)).toEqual([]);
  });

  it('locks and releases style independently without disturbing grapheme locks', async () => {
    const { env, ids, locks } = setup();
    const id = ids[0], pub = publicId(id);

    expect((await post(env, `/atlas/characters/${pub}`, {
      id: uuid(20), revision: 0, image_sha256: H, verdict: 'match',
    }, 'u1'))!.status).toBe(200);

    expect((await post(env, `/atlas/characters/${pub}/style`, {
      id: uuid(21), revision: 1, style: 'regular',
    }, 'u2'))!.status).toBe(200);
    expect(locks(id)).toEqual([
      { field: FIELD.grapheme, cut: 0, verified_value: '"は"', actor: 'u1' },
      { field: FIELD.style, cut: 0, verified_value: '"regular"', actor: 'u2' },
    ]);

    expect((await post(env, `/atlas/characters/${pub}/style`, {
      id: uuid(22), revision: 2, style: 'unassessed',
    }, 'u2'))!.status).toBe(200);
    expect(locks(id)).toEqual([
      { field: FIELD.grapheme, cut: 0, verified_value: '"は"', actor: 'u1' },
    ]);
  });

  it('locks and reconciles form and grapheme claims across multiple reviewers', async () => {
    const { env, ctx, ids, locks } = setup();
    const id = ids[0], pub = publicId(id);
    const ver = `${pub}@${H}@0,0,10,10`;

    await setForm(env, { id: uuid(30), form: 'は', crop_version: ver }, pub, 'u1', claimTools, ctx);
    expect(locks(id)).toEqual([{ field: FIELD.form, cut: 0, verified_value: '"は"', actor: 'u1' }]);

    // Second reviewer also claims 'は'; clearing u1's claim keeps u2's standing lock
    await setForm(env, { id: uuid(31), form: 'は', crop_version: ver }, pub, 'u2', claimTools, ctx);
    await setForm(env, { id: uuid(32), form: null, crop_version: ver }, pub, 'u1', claimTools, ctx);
    expect(locks(id)).toEqual([{ field: FIELD.form, cut: 0, verified_value: '"は"', actor: 'u2' }]);

    // Clearing u2's claim leaves no standing form claim -> form lock released
    await setForm(env, { id: uuid(33), form: null, crop_version: ver }, pub, 'u2', claimTools, ctx);
    expect(locks(id)).toEqual([]);

    // Grapheme claim locks and clears cleanly
    await setGrapheme(env, { id: uuid(34), grapheme: 'U+3042', crop_version: ver }, pub, 'u1', claimTools, ctx);
    expect(locks(id)).toEqual([{ field: FIELD.grapheme, cut: 0, verified_value: '"あ"', actor: 'u1' }]);
    await setGrapheme(env, { id: uuid(35), grapheme: null, crop_version: ver }, pub, 'u1', claimTools, ctx);
    expect(locks(id)).toEqual([]);
  });

  it('locks cluster and glyph form decisions and reconciles inherit back to cluster or empty', async () => {
    const { db, env, ctx, ids, objects, locks } = setup();
    const [c0, c1] = ids;
    db.exec(`INSERT INTO form_state(id,loading,lists) VALUES(0,0,'v1');
      INSERT INTO form_families(code_point,char,label,count,cluster_count,assigned,rejected,revision,list,forms)
        VALUES('U+306F','は','は',2,1,0,0,'rev1','fam1','[{"char":"は","code_point":"U+306F","script":"hiragana"},{"char":"𛂞","code_point":"U+1B09E","script":"hiragana"}]');
      INSERT INTO form_clusters(id,key,family,label,count,coherence,shape_position,size_position,list)
        VALUES(1,'cl:1','U+306F','は',2,0.9,0,0,'list1');
      UPDATE crops SET cluster=1 WHERE id IN (${c0},${c1});`);
    objects.set('v3/forms/list1.json.gz', gzipSync(JSON.stringify({
      members: [[c0, 0, 1, null, '0000000', null, null], [c1, 1, 0.9, null, '0000000', null, null]],
    })));
    const formTools = {
      fail: (status: number, message: string) => { throw Object.assign(new Error(message), { status }); },
      body, text,
      codePoints: (s: string) => [...s].map(ch => 'U+' + ch.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' '),
    };
    const decide = (payload: unknown, actor = 'u1') =>
      formsRoute(env, new Request('https://x/atlas/forms/decisions', {
        method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(payload),
      }), '/atlas/forms/decisions', new URLSearchParams(), formTools as any, ctx, actor);

    // Glyph decision on c0 locks c0's form and style
    await decide({ kind: 'glyph', units: [publicId(c0)], form: '𛂞', style: 'regular' }, 'u1');
    expect(locks(c0)).toEqual([
      { field: FIELD.form, cut: 0, verified_value: '"𛂞"', actor: 'u1' },
      { field: FIELD.style, cut: 0, verified_value: '"regular"', actor: 'u1' },
    ]);
    expect(locks(c1)).toEqual([]);

    // Cluster decision locks c1, leaving c0's own glyph decision lock intact
    await decide({ kind: 'cluster', cluster: 'cl:1', form: 'は' }, 'u2');
    expect(locks(c0)).toEqual([
      { field: FIELD.form, cut: 0, verified_value: '"𛂞"', actor: 'u1' },
      { field: FIELD.style, cut: 0, verified_value: '"regular"', actor: 'u1' },
    ]);
    expect(locks(c1)).toEqual([
      { field: FIELD.form, cut: 0, verified_value: '"は"', actor: 'u2' },
    ]);

    // Inherit on c0 reconciles c0 to the cluster's human decision ('は' by u2) and clears its glyph style lock
    await decide({ kind: 'inherit', units: [publicId(c0)] }, 'u1');
    expect(locks(c0)).toEqual([
      { field: FIELD.form, cut: 0, verified_value: '"は"', actor: 'u2' },
    ]);
  });

  it('reports field_status on manual page crops', () => {
    const base = {
      id: 'mc:1', page_key: 'p1', document_id: 'd1', x: 1, y: 2, w: 10, h: 12,
      actor: 1, user: 'u1', active: 1, revision: 0, created_at: 1, updated_at: 1,
    };
    expect(formatPageCrop({ ...base, character: '一' }).field_status).toEqual({
      bbox: HUMAN_VERIFIED, grapheme: HUMAN_VERIFIED, form: MACHINE_PREDICTED, style: MACHINE_PREDICTED,
    });
    expect(formatPageCrop({ ...base, character: null }).field_status).toEqual({
      bbox: HUMAN_VERIFIED, grapheme: MACHINE_PREDICTED, form: MACHINE_PREDICTED, style: MACHINE_PREDICTED,
    });
  });
});
