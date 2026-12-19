import { afterEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { d1 } from '../forms.test';
import { cropId, publicId } from '../atlas3';
import {
  cropStructureClaimsQuery,
  structureBuiltCropsQuery,
  structureCharCropsQuery,
  structureFormCropsQuery,
  structureGraphemeIdsQuery,
  structurePage,
  structureRowQuery,
} from './structure';

const databases: Database[] = [];
afterEach(() => { for (const db of databases.splice(0)) db.close(); });

function migrated() {
  const db = new Database(':memory:');
  databases.push(db);
  const migrations = new URL('../../migrations-atlas/', import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  return db;
}

const characterTools = {
  literal: (value: string) => value,
  jamoSyllable: () => false,
};

const ctx = { waitUntil: () => {} } as unknown as ExecutionContext;

describe('structure route', () => {
  it('serves every SQL query from an index without table scans or temp B-trees', () => {
    const db = migrated();
    const cases: [string, unknown[]][] = [
      [structureRowQuery(), ['st:a']],
      [structureBuiltCropsQuery(), [JSON.stringify(['st:a'])]],
      [structureFormCropsQuery(), [JSON.stringify(['st:a'])]],
      [structureGraphemeIdsQuery(), [JSON.stringify(['峰'])]],
      [structureCharCropsQuery(), [JSON.stringify([1])]],
      [cropStructureClaimsQuery(), [JSON.stringify([1])]],
    ];
    for (const [sql, args] of cases) {
      const plan = (db.query(`EXPLAIN QUERY PLAN ${sql}`).all(...(args as any[])) as { detail: string }[]).map(r => r.detail);
      const bad = plan.filter(line => (/^SCAN /.test(line) && !line.includes('USING INDEX') && !line.includes('VIRTUAL TABLE')) || line.includes('USE TEMP B-TREE'));
      expect(bad).toEqual([]);
    }
  });

  it('filters crops to only those matching the requested structure (built_as and has_structure -> has_form)', async () => {
    const db = migrated();
    const bookId = 1, pageId = 10, gId = 100;
    const c1 = cropId(pageId, 0), c2 = cropId(pageId, 1), c3 = cropId(pageId, 2);
    db.run("INSERT INTO books(id,key) VALUES(?,'doc-1')", [bookId]);
    db.run("INSERT INTO pages(id,key,book,rev,next_slot) VALUES(?,'doc-1:p1',?,0,3)", [pageId, bookId]);
    db.run("INSERT INTO graphemes(id,text,head) VALUES(?,'峰',?)", [gId, gId]);
    for (const [id, slot] of [[c1, 0], [c2, 1], [c3, 2]]) {
      db.run('INSERT INTO crops(id,kind,book,char,state,quiz,shuffle,cut) VALUES(?,0,?,?,0,1,?,0)', [id, bookId, gId, slot]);
    }
    db.run("INSERT INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES('st:beside','⿰山夆','babelstone-ids','v1','structure-v1','u1','2026-01-01T00:00:00Z')");
    db.run("INSERT INTO structures(id,label,scheme,version,policy,created_by,created_at) VALUES('st:above','⿱山夆','babelstone-ids','v1','structure-v1','u1','2026-01-01T00:00:00Z')");
    // c1 has direct built_as = st:beside
    const claim = (subject: string, predicate: string, crop: number | null, object: string) =>
      db.run("INSERT INTO current_claims(subject,predicate,scope,slot,crop,cut,status,object,members,supporting,claims,resolver,at) VALUES(?,?,'','',?,0,'asserted',?,'[]','[]','[]','v1','2026-01-01T00:00:00Z')",
        [subject, predicate, crop, object]);
    claim(`crop:${c1}`, 'built_as', c1, 'st:beside');
    // c2 has has_form = f:1, and f:1 has has_structure = st:beside
    claim('f:1', 'has_structure', null, 'st:beside');
    claim(`crop:${c2}`, 'has_form', c2, 'f:1');
    // c3 has direct built_as = st:above (different structure — must be excluded!)
    claim(`crop:${c3}`, 'built_as', c3, 'st:above');

    const bundle = gzipSync(JSON.stringify({
      key: 'doc-1:p1',
      book: 'doc-1',
      rev: 0,
      crops: [
        { slot: 0, label: '峰', image: 'img0' },
        { slot: 1, label: '峰', image: 'img1' },
        { slot: 2, label: '峯', image: 'img2' },
      ],
    }));
    const env = {
      ATLAS: d1(db),
      MEDIA: {
        get: async (key: string) => key === `v3/pages/${pageId}-0.json.gz`
          ? { body: new ReadableStream({ start(c) { c.enqueue(bundle); c.close(); } }) }
          : null,
      },
    } as unknown as Env;

    const beside = await structurePage(env, ctx, new URL('https://atlas.test/layers/structures/st%3Abeside'), 'st:beside', null, characterTools);
    expect(beside.id).toBe('st:beside');
    expect(beside.label).toBe('⿰山夆');
    expect(beside.count).toBe(2);
    expect(beside.items.map((item: any) => item.id).sort()).toEqual([publicId(c1), publicId(c2)].sort());

    const above = await structurePage(env, ctx, new URL('https://atlas.test/layers/structures/st%3Aabove'), 'st:above', null, characterTools);
    expect(above.count).toBe(1);
    expect(above.items.map((item: any) => item.id)).toEqual([publicId(c3)]);

    await expect(structurePage(env, ctx, new URL('https://atlas.test/layers/structures/st%3Anone'), 'st:none', null, characterTools))
      .rejects.toThrow('No such structure.');
  });

  it('resolves jibo:<kanji> structures for kana forms sharing a 字母', async () => {
    const db = migrated();
    const bookId = 1, pageId = 11, gO = 101, gH = 102, gOther = 103;
    const c1 = cropId(pageId, 0), c2 = cropId(pageId, 1), c3 = cropId(pageId, 2);
    db.run("INSERT INTO books(id,key,title) VALUES(?,'doc-1','Test Book')", [bookId]);
    db.run("INSERT INTO pages(id,key,book,rev,next_slot) VALUES(?,'doc-1:p1',?,0,3)", [pageId, bookId]);
    db.run("INSERT INTO graphemes(id,text,head) VALUES(?,'お',?),(?,'𛀔',?),(?,'𛀖',?)", [gO, gO, gH, gO, gOther, gO]);
    db.run('INSERT INTO crops(id,kind,book,char,state,quiz,shuffle,cut) VALUES(?,0,?,?,0,1,0,0),(?,0,?,?,0,1,1,0),(?,0,?,?,0,1,2,0)',
      [c1, bookId, gO, c2, bookId, gH, c3, bookId, gOther]);

    const bundle = gzipSync(JSON.stringify({
      key: 'doc-1:p1',
      book: 'doc-1',
      rev: 0,
      crops: [
        { slot: 0, label: 'お', image: 'img0' },
        { slot: 1, label: '𛀔', image: 'img1' },
        { slot: 2, label: '𛀖', image: 'img2' },
      ],
    }));
    const env = {
      ATLAS: d1(db),
      MEDIA: {
        get: async (key: string) => key === `v3/pages/${pageId}-0.json.gz`
          ? { body: new ReadableStream({ start(c) { c.enqueue(bundle); c.close(); } }) }
          : null,
      },
    } as unknown as Env;

    const yu = await structurePage(env, ctx, new URL('https://atlas.test/layers/structures/jibo%3A%E6%96%BC'), 'jibo:於', null, characterTools);
    expect(yu.id).toBe('jibo:於');
    expect(yu.label).toBe('於');
    expect(yu.forms.map(f => f.char)).toEqual(['お', 'オ', '𛀔', '𛀕']);
    expect(yu.count).toBe(2);
    expect(yu.items.map((item: any) => item.id).sort()).toEqual([publicId(c1), publicId(c2)].sort());

    await expect(structurePage(env, ctx, new URL('https://atlas.test/layers/structures/jibo%3A%E6%87%B8'), 'jibo:懸', null, characterTools))
      .rejects.toThrow('No such structure.');
  });
});
