import { describe, expect, test } from 'bun:test';
import { Database } from 'bun:sqlite';
import fs from 'node:fs';
import path from 'node:path';
import {
  applyOverrideDirectlyToCatalog,
  createRoadmapEdition,
  createRoadmapWork,
  deleteRoadmapEdition,
  deleteRoadmapWork,
  listRoadmapCatalog,
  MAX_ROADMAP_EDITIONS,
  MAX_ROADMAP_WORKS,
  mergeRoadmapWorks,
  syncSubmissionCreateToCatalog,
  syncSubmissionDeleteToCatalog,
  syncSubmissionUpdateToCatalog,
  updateRoadmapEdition,
  updateRoadmapWork,
} from './roadmapCatalog';
import type { RoadmapSubmissionItem } from './roadmapSubmissions';

const MIGRATION_SQL = fs.readFileSync(
  path.join(import.meta.dir, '../migrations-atlas/0064_roadmap_catalog.sql'),
  'utf8',
);

function makeD1(db: Database) {
  const prep = (sql: string) => ({
    _sql: sql,
    _args: [] as unknown[],
    bind(...args: unknown[]) {
      return { ...this, _args: args };
    },
    async first<T>() {
      return (db.query(this._sql).get(...(this._args as never[])) as T) ?? null;
    },
    async all<T>() {
      return { results: db.query(this._sql).all(...(this._args as never[])) as T[] };
    },
    async run() {
      db.query(this._sql).run(...(this._args as never[]));
      return { success: true };
    },
  });
  return {
    prepare: prep,
    async batch(stmts: ReturnType<typeof prep>[]) {
      const tx = db.transaction(() => stmts.map(s => {
        if (/^\s*SELECT\b/i.test(s._sql)) {
          return { results: db.query(s._sql).all(...(s._args as never[])), success: true };
        }
        db.query(s._sql).run(...(s._args as never[]));
        return { results: [], success: true };
      }));
      return tx();
    },
  };
}

function makeEnv() {
  const atlas = new Database(':memory:');
  atlas.exec('PRAGMA foreign_keys = ON');
  atlas.exec(MIGRATION_SQL);
  const accounts = new Database(':memory:');
  accounts.exec(`CREATE TABLE "user" (id TEXT PRIMARY KEY, name TEXT, image TEXT, isAnonymous INTEGER DEFAULT 0)`);
  accounts.exec(`INSERT INTO "user" VALUES ('u1', 'Test User', 'https://example.com/u1.png', 0)`);
  return {
    atlas,
    env: { ATLAS: makeD1(atlas), ACCOUNTS: makeD1(accounts) } as unknown as Env,
  };
}

describe('roadmapCatalog', () => {
  test('returns dynamic: false when table is empty', async () => {
    const { env } = makeEnv();
    const res = await listRoadmapCatalog(env);
    expect(res.dynamic).toBe(false);
    expect(res.stages).toEqual([]);
  });

  test('uniform CRUD for works and editions (create, patch, merge, delete)', async () => {
    const { env } = makeEnv();
    const w1 = await createRoadmapWork(env, {
      stage: 'classics',
      title: '春秋左傳',
      by: '杜預集解',
      volumes: '30卷',
    });
    expect(w1.id).toMatch(/^w:/);

    const e1 = await createRoadmapEdition(env, {
      work_id: w1.id,
      edition: '宋刻本',
      year: '960/1279',
      holder: '中國國家圖書館',
      href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011115&type=ziyuan',
      status: 'planned',
    });
    expect(e1.id).toMatch(/^e:/);

    const patchedEd = await updateRoadmapEdition(env, e1.id, {
      edition: '宋刻本（三十卷）',
      year: '1196',
      status: 'underway',
    });
    expect(patchedEd.edition).toBe('宋刻本（三十卷）');
    expect(patchedEd.year).toBe('1196');
    expect(patchedEd.status).toBe('underway');

    const patchedWork = await updateRoadmapWork(env, w1.id, { desc: '附陸德明釋文' });
    expect(patchedWork.desc).toBe('附陸德明釋文');
    expect(patchedWork.editions).toHaveLength(1);

    // Merge a second work into w1
    const w2 = await createRoadmapWork(env, { stage: 'classics', title: '春秋經傳集解' });
    const e2 = await createRoadmapEdition(env, { work_id: w2.id, edition: '元刻本' });
    await mergeRoadmapWorks(env, w2.id, w1.id);

    const catalog = await listRoadmapCatalog(env);
    expect(catalog.dynamic).toBe(true);
    const classics = catalog.stages.find(s => s.key === 'classics')!;
    expect(classics.works).toHaveLength(1);
    expect(classics.works[0].aliases).toContain('春秋經傳集解');
    expect(classics.works[0].editions.map(e => e.id)).toEqual([e1.id, e2.id]);

    // Delete single edition, then work
    await deleteRoadmapEdition(env, e2.id);
    const afterDel = await listRoadmapCatalog(env);
    expect(afterDel.stages.find(s => s.key === 'classics')!.works[0].editions).toHaveLength(1);

    await deleteRoadmapWork(env, w1.id);
    const afterWorkDel = await listRoadmapCatalog(env);
    expect(afterWorkDel.dynamic).toBe(false);
  });

  test('syncs IIIF submission create/update/delete and legacy override bridge directly', async () => {
    const { env } = makeEnv();
    await createRoadmapWork(env, { stage: 'dictionaries', title: '說文解字' });

    const sub: RoadmapSubmissionItem = {
      id: 'sub-1',
      manifest_url: 'https://example.org/manifest.json',
      volume_manifests: ['https://example.org/manifest.json'],
      canonical_url: 'https://example.org/manifest.json',
      source_url: 'https://example.org/item/1',
      title: '玉篇',
      edition: '宋刻本',
      year: '1008',
      holder: '國家圖書館',
      rights: 'PD',
      page_count: 120,
      stage: 'dictionaries',
      status: 'planned',
      note: 'Good scan',
      source_key: null,
      created_at: '2026-12-30T00:00:00.000Z',
      credit: { user: 'u1', name: 'Test User', image: null, anonymous: false },
    };

    await syncSubmissionCreateToCatalog(env, sub);
    let catalog = await listRoadmapCatalog(env);
    const yupian = catalog.stages.find(s => s.key === 'dictionaries')!.works.find(w => w.title === '玉篇')!;
    expect(yupian.editions).toHaveLength(1);
    expect(yupian.editions[0].submissionId).toBe('sub-1');
    expect(yupian.editions[0].credit).toBe('Test User');

    await syncSubmissionUpdateToCatalog(env, { ...sub, edition: '元刻本', year: '1315' });
    catalog = await listRoadmapCatalog(env);
    expect(catalog.stages.find(s => s.key === 'dictionaries')!.works.find(w => w.title === '玉篇')!.editions[0].year).toBe('1315');

    // Legacy override bridge edits the catalog directly
    const applied = await applyOverrideDirectlyToCatalog(env, {
      target_type: 'edition',
      work_title: '玉篇',
      edition_match: '元刻本',
      op: 'patch',
      patch: { holder: '中國國家圖書館' },
    });
    expect(applied).toBe(true);
    catalog = await listRoadmapCatalog(env);
    expect(catalog.stages.find(s => s.key === 'dictionaries')!.works.find(w => w.title === '玉篇')!.editions[0].holder).toBe('中國國家圖書館');

    await syncSubmissionDeleteToCatalog(env, 'sub-1');
    catalog = await listRoadmapCatalog(env);
    expect(catalog.stages.find(s => s.key === 'dictionaries')!.works.find(w => w.title === '玉篇')!.editions).toHaveLength(0);
  });

  test('EXPLAIN QUERY PLAN: all catalog queries use indexes with zero TEMP B-TREE', () => {
    const { atlas } = makeEnv();
    const explain = (sql: string, ...args: unknown[]) =>
      (atlas.query(`EXPLAIN QUERY PLAN ${sql}`).all(...(args as never[])) as { detail: string }[])
        .map(r => r.detail)
        .join(' | ');

    const worksList = explain(
      `SELECT id,stage,sort_order,title FROM roadmap_works ORDER BY stage, sort_order, id LIMIT ?`,
      MAX_ROADMAP_WORKS,
    );
    expect(worksList).toContain('USING INDEX idx_roadmap_works_stage');
    expect(worksList).not.toContain('TEMP B-TREE');

    const editionsList = explain(
      `SELECT id,work_id,sort_order,edition FROM roadmap_editions ORDER BY work_id, sort_order, id LIMIT ?`,
      MAX_ROADMAP_EDITIONS,
    );
    expect(editionsList).toContain('USING INDEX idx_roadmap_editions_work');
    expect(editionsList).not.toContain('TEMP B-TREE');

    const workByTitle = explain(`SELECT id FROM roadmap_works WHERE title=? LIMIT 1`, '玉篇');
    expect(workByTitle).toMatch(/USING (?:COVERING )?INDEX idx_roadmap_works_title/);

    const edBySub = explain(`SELECT id FROM roadmap_editions WHERE submission_id=? LIMIT 1`, 'sub-1');
    expect(edBySub).toMatch(/USING (?:COVERING )?INDEX idx_roadmap_editions_submission/);

    const edByWork = explain(`SELECT id FROM roadmap_editions WHERE work_id=? ORDER BY sort_order, id`, 'w:1');
    expect(edByWork).toMatch(/USING (?:COVERING )?INDEX idx_roadmap_editions_work/);
    expect(edByWork).not.toContain('TEMP B-TREE');
  });

  test('guards against unsafe URLs, modern ISBN works, single-target legacy delete, and partial submission patches', async () => {
    const { env } = makeEnv();
    await expect(createRoadmapWork(env, { title: '現代工具書 ISBN 978-7-101-00001-0' })).rejects.toThrow(/Modern copyrighted/);
    const w = await createRoadmapWork(env, { stage: 'dictionaries', title: '字鑑' });
    await expect(createRoadmapEdition(env, { work_id: w.id, edition: 'Bad', links: [null] })).rejects.toThrow();
    await expect(createRoadmapEdition(env, { work_id: w.id, edition: 'Bad', volume_manifests: ['javascript:alert(1)'] })).rejects.toThrow();

    // Whole-book edition vs part-scoped edition with identical label: legacy delete hits whole-book only
    const whole = await createRoadmapEdition(env, { work_id: w.id, edition: '明刻本' });
    const part = await createRoadmapEdition(env, { work_id: w.id, edition: '明刻本', part: '序' });
    await applyOverrideDirectlyToCatalog(env, {
      target_type: 'edition', work_title: '字鑑', edition_match: '明刻本', op: 'delete', patch: {},
    });
    const afterDel = (await listRoadmapCatalog(env)).stages.find(s => s.key === 'dictionaries')!.works[0].editions;
    expect(afterDel.map(e => e.id)).toEqual([part.id]);

    // Matrix mxc:// submission sync + partial submission patch does not clobber catalog year
    const mxcSub: RoadmapSubmissionItem = {
      id: 'sub-mxc',
      manifest_url: 'mxc://matrix.glyphatlas.org/abc123',
      volume_manifests: [],
      canonical_url: 'mxc://matrix.glyphatlas.org/abc123',
      source_url: 'mxc://matrix.glyphatlas.org/abc123',
      title: '字鑑',
      edition: '清刻本',
      year: '1700',
      holder: '國圖',
      rights: null,
      page_count: null,
      stage: 'dictionaries',
      status: 'planned',
      note: 'initial',
      source_key: null,
      created_at: '2026-12-30T00:00:00.000Z',
      credit: { user: null, name: 'allen', image: null, anonymous: false },
    };
    await syncSubmissionCreateToCatalog(env, mxcSub);
    const createdEd = (await listRoadmapCatalog(env)).stages.find(s => s.key === 'dictionaries')!.works[0].editions.find(e => e.submissionId === 'sub-mxc')!;
    expect(createdEd.submittedAt).toBe('2026-12-30T00:00:00.000Z');
    await updateRoadmapEdition(env, createdEd.id, { year: '1710' });
    await syncSubmissionUpdateToCatalog(env, { ...mxcSub, note: 'updated note' }, { note: 'updated note' });
    const afterPatch = (await listRoadmapCatalog(env)).stages.find(s => s.key === 'dictionaries')!.works[0].editions.find(e => e.id === createdEd.id)!;
    expect(afterPatch.year).toBe('1710');
    expect(afterPatch.note).toBe('updated note');
  });
});
