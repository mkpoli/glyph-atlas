import { describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { d1 } from './forms.test';
import { IDENTITIES } from './identities';
import {
  canonicalizeManifestUrl,
  discoverManifestInHtml,
  extractNajdaVolumeIds,
  extractNdlBranchVolumeIds,
  fetchIiifManifest,
  IiifError,
  parseIiifManifest,
  resolveKnownManifestUrl,
  validatePublicHttpsUrl,
} from './iiifManifest';
import {
  createRoadmapOverride,
  createRoadmapSubmission,
  deleteRoadmapSubmission,
  isModernCopyrightedPublication,
  isRoadmapBot,
  linkRoadmapCredit,
  listRoadmapCreditAccounts,
  listRoadmapSubmissions,
  listUserRoadmapSubmissions,
  previewRoadmapSubmission,
  RoadmapSubmissionError,
  updateRoadmapSubmission,
} from './roadmapSubmissions';

function migrated(dir: string) {
  const db = new Database(':memory:');
  const migrations = new URL(`../${dir}/`, import.meta.url);
  for (const file of readdirSync(migrations).filter(f => f.endsWith('.sql')).sort()) {
    db.exec(readFileSync(new URL(file, migrations), 'utf8'));
  }
  return db;
}

function setup() {
  const atlas = migrated('migrations-atlas');
  const accounts = migrated('migrations-accounts');
  const at = '2026-12-05T00:00:00.000Z';
  accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
    .run('u1', 'Ada', 'ada@example.test', at, at);
  return { atlas, accounts, env: { ATLAS: d1(atlas), ACCOUNTS: d1(accounts) } as unknown as Env };
}

describe('IIIF manifest resolution, SSRF guard, and parsing', () => {
  it('omits the withdrawn backfill when loading the full roadmap', async () => {
    const { env } = setup();
    const sources = (await listRoadmapSubmissions(env, 200)).map(item => item.source_key);
    expect(sources).toContain('longkan-goryeo');
    expect(sources).not.toContain('longkan-nlk');
  });

  it('lists every submission, however old', async () => {
    const { atlas, env } = setup();
    const before = (await listRoadmapSubmissions(env)).length;
    const insert = atlas.prepare(`INSERT INTO roadmap_submissions
      (id,manifest_url,canonical_url,title,submitted_by,stage,status,created_at,updated_at) VALUES(?,?,?,?,?,'dictionaries','planned',?,?)`);
    const at = '2001-01-01T00:00:00.000Z';
    for (let i = 0; i < 1100; i++) insert.run(`old-${i}`, `https://example.org/${i}`, `https://example.org/${i}`, `書${i}`, `user-${i}`, at, at);
    expect(await listRoadmapSubmissions(env)).toHaveLength(before + 1100);
    expect(await listRoadmapSubmissions(env, 20)).toHaveLength(20);
  });

  it('rejects resubmission of the withdrawn shelfmark before fetching a scan', async () => {
    const { env } = setup();
    for (const id of ['CNTS-00047969657', 'CNTS%2D00047969657']) {
      await expect(previewRoadmapSubmission(env, `https://commons.wikimedia.org/wiki/File:${id}_2_book.pdf`,
        (async () => { throw new Error('unexpected fetch'); }) as typeof fetch)).rejects.toMatchObject({ status: 409 });
    }
  });

  it('resolves known library landing pages to their IIIF manifest URLs', () => {
    expect(resolveKnownManifestUrl('https://kokusho.nijl.ac.jp/biblio/300080902/1?ln=ja')).toEqual({
      manifestUrl: 'https://kokusho.nijl.ac.jp/biblio/300080902/manifest',
      sourceUrl: 'https://kokusho.nijl.ac.jp/biblio/300080902/1?ln=ja',
    });
    expect(resolveKnownManifestUrl('https://dl.ndl.go.jp/pid/2592019')).toEqual({
      manifestUrl: 'https://dl.ndl.go.jp/api/iiif/2592019/manifest.json',
      sourceUrl: 'https://dl.ndl.go.jp/pid/2592019',
    });
    expect(resolveKnownManifestUrl('https://archive.org/details/02076727.cn')).toEqual({
      manifestUrl: 'https://iiif.archive.org/iiif/02076727.cn/manifest.json',
      sourceUrl: 'https://archive.org/details/02076727.cn',
    });
    expect(resolveKnownManifestUrl('https://gallica.bnf.fr/ark:/12148/btv1b8300638b')).toEqual({
      manifestUrl: 'https://gallica.bnf.fr/iiif/ark:/12148/btv1b8300638b/manifest.json',
      sourceUrl: 'https://gallica.bnf.fr/ark:/12148/btv1b8300638b',
    });
    expect(resolveKnownManifestUrl('https://rmda.kulib.kyoto-u.ac.jp/item/rb00008716')).toEqual({
      manifestUrl: 'https://rmda.kulib.kyoto-u.ac.jp/iiif/metadata_manifest/rb00008716/manifest.json',
      sourceUrl: 'https://rmda.kulib.kyoto-u.ac.jp/item/rb00008716',
    });
    expect(resolveKnownManifestUrl('https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN334366863X&PHYSID=PHYS_0010')).toEqual({
      manifestUrl: 'https://content.staatsbibliothek-berlin.de/dc/334366863X/manifest',
      sourceUrl: 'https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN334366863X',
    });
    expect(resolveKnownManifestUrl('https://ostasien.digitale-sammlungen.de/view/bsb00067064?locale=zh_TW&page=1')).toEqual({
      manifestUrl: 'https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00067064/manifest',
      sourceUrl: 'https://ostasien.digitale-sammlungen.de/view/bsb00067064?locale=zh_TW&page=1',
    });
  });

  it('rejects non-HTTPS, localhost, private IP, and credential URLs', () => {
    for (const bad of [
      'http://dl.ndl.go.jp/api/iiif/1/manifest.json',
      'https://localhost/manifest.json',
      'https://127.0.0.1/manifest.json',
      'https://10.0.0.5/manifest.json',
      'https://192.168.1.1/manifest.json',
      'https://user:pass@example.org/manifest.json',
    ]) {
      expect(() => validatePublicHttpsUrl(bad)).toThrow(IiifError);
    }
    expect(canonicalizeManifestUrl('HTTPS://Example.ORG/iiif/1/manifest.json/#frag'))
      .toBe('https://example.org/iiif/1/manifest.json');
  });

  it('parses IIIF v2 and v3 manifests and discovers manifest links in HTML', () => {
    const v2 = parseIiifManifest({
      '@type': 'sc:Manifest',
      label: [{ '@language': 'ja', '@value': '解観左券' }, { '@language': 'en', '@value': 'Kaikan Saken' }],
      attribution: '国文学研究資料館',
      license: 'https://creativecommons.org/publicdomain/mark/1.0/',
      sequences: [{ canvases: [{ '@id': 'c1' }, { '@id': 'c2' }, { '@id': 'c3' }] }],
    }, 'https://kokusho.nijl.ac.jp/biblio/300080902/manifest', 'https://kokusho.nijl.ac.jp/biblio/300080902');
    expect(v2).toMatchObject({
      title: '解観左券',
      holder: '国文学研究資料館',
      rights: 'https://creativecommons.org/publicdomain/mark/1.0/',
      page_count: 3,
      iiif_version: 2,
    });

    const v3 = parseIiifManifest({
      type: 'Manifest',
      label: { zh: ['大廣益會玉篇'], en: ['Daguangyi Hui Yupian'] },
      provider: [{ label: { ja: ['東京大学東洋文化研究所'] } }],
      rights: 'http://creativecommons.org/publicdomain/zero/1.0/',
      items: [{ id: 'p1' }, { id: 'p2' }],
    }, 'https://example.org/iiif/yupian/manifest.json');
    expect(v3).toMatchObject({
      title: '大廣益會玉篇',
      holder: '東京大学東洋文化研究所',
      page_count: 2,
      iiif_version: 3,
    });

    const found = discoverManifestInHtml(
      '<html><head><link rel="alternate" type="application/ld+json" href="/iiif/123/manifest.json"></head></html>',
      'https://library.example.org/item/123',
    );
    expect(found).toBe('https://library.example.org/iiif/123/manifest.json');
  });
});

describe('roadmap IIIF submissions API', () => {
  it('stores ordered volume manifests, updates them, and rejects duplicate or unsafe volumes', async () => {
    const { env, atlas } = setup();
    atlas.exec('PRAGMA foreign_keys = ON');
    const urls = [1, 2, 3].map(n => `https://example.org/vol-${n}/manifest.json`);
    const fakeFetch = (async () => Response.json({
      '@type': 'sc:Manifest', label: 'Multi-volume work', sequences: [{ canvases: [{ '@id': 'c1' }] }],
    })) as typeof fetch;
    const item = await createRoadmapSubmission(env, 'u1', {
      url: urls[0], volume_manifests: [urls[0], urls[1], `${urls[1]}/#duplicate`, urls[2]], note: 'Original note',
    }, fakeFetch);
    expect(item.volume_manifests).toEqual(urls);
    expect((await listRoadmapSubmissions(env)).find(r => r.id === item.id)?.volume_manifests).toEqual(urls);
    expect((await listUserRoadmapSubmissions(env, 'u1'))[0].volume_manifests).toEqual(urls);
    expect((await previewRoadmapSubmission(env, urls[2], fakeFetch)).duplicate?.kind).toBe('submission');
    await expect(createRoadmapSubmission(env, 'u1', {
      url: 'https://example.org/other/manifest.json', volume_manifests: [urls[2]],
    }, fakeFetch)).rejects.toThrow(RoadmapSubmissionError);
    for (const volume_manifests of ['invalid', null, [42], Array(51).fill(urls[1]), ['http://example.org/manifest'], ['https://localhost/manifest']]) {
      await expect(updateRoadmapSubmission(env, item.id, { volume_manifests })).rejects.toThrow();
    }
    const updated = await updateRoadmapSubmission(env, item.id, { volume_manifests: [urls[2]] });
    expect(updated.volume_manifests).toEqual([urls[0], urls[2]]);
    expect(updated.note).toBe('Original note');
    expect((await previewRoadmapSubmission(env, urls[1], fakeFetch)).duplicate).toBeNull();
    expect((await updateRoadmapSubmission(env, item.id, { volume_manifests: [] })).volume_manifests).toEqual([urls[0]]);
    await deleteRoadmapSubmission(env, item.id);
    expect(atlas.query('SELECT * FROM roadmap_submission_manifests WHERE submission_id=?').all(item.id)).toEqual([]);
  });

  it('previews, creates with account credit, lists newest first, and blocks duplicates', async () => {
    const { atlas, env } = setup();
    const fakeFetch = (async (input: string | URL | Request) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      if (url === 'https://kokusho.nijl.ac.jp/biblio/999999/manifest') {
        return new Response(JSON.stringify({
          '@type': 'sc:Manifest',
          label: '解観左券（測試）',
          attribution: '国文学研究資料館',
          license: 'https://creativecommons.org/publicdomain/mark/1.0/',
          sequences: [{ canvases: [{ '@id': 'c1' }, { '@id': 'c2' }] }],
        }), { status: 200, headers: { 'content-type': 'application/ld+json' } });
      }
      if (url === 'https://dl.ndl.go.jp/api/iiif/2592019/manifest.json') {
        return new Response(JSON.stringify({
          '@type': 'sc:Manifest',
          label: '大廣益會玉篇',
          attribution: '国立国会図書館',
          sequences: [{ canvases: [{ '@id': 'c1' }] }],
        }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      return new Response('Not found', { status: 404 });
    }) as typeof fetch;

    const beforeCount = (await listRoadmapSubmissions(env)).length;
    expect(beforeCount).toBeGreaterThanOrEqual(5);

    const preview = await previewRoadmapSubmission(env, 'https://kokusho.nijl.ac.jp/biblio/999999', fakeFetch);
    expect(preview.title).toBe('解観左券（測試）');
    expect(preview.page_count).toBe(2);
    expect(preview.duplicate).toBeNull();

    const created = await createRoadmapSubmission(env, 'u1', {
      url: 'https://kokusho.nijl.ac.jp/biblio/999999',
      edition: '江戸刊本',
      stage: 'dictionaries',
      note: 'Requested from Matrix chat',
    }, fakeFetch);
    expect(created.title).toBe('解観左券（測試）');
    expect(created.edition).toBe('江戸刊本');
    expect(created.credit).toEqual({ user: 'u1', name: 'Ada', image: null, anonymous: false });

    const listed = await listRoadmapSubmissions(env);
    expect(listed.length).toBeGreaterThanOrEqual(beforeCount);
    expect(listed[0].id).toBe(created.id);

    // Link a backfilled credit row to u1 and verify listUserRoadmapSubmissions returns both.
    const linked = await linkRoadmapCredit(env, 'backfill-1603', 'u1');
    expect(linked.credit.user).toBe('u1');
    expect(linked.credit.name).toBe('Ada');
    const mine = await listUserRoadmapSubmissions(env, 'u1');
    expect(mine.map(i => i.id)).toContain(created.id);
    expect(mine.map(i => i.id)).toContain('backfill-1603');

    // Duplicate submission is rejected with 409.
    await expect(createRoadmapSubmission(env, 'u1', {
      url: 'https://kokusho.nijl.ac.jp/biblio/999999/manifest',
    }, fakeFetch)).rejects.toThrow(RoadmapSubmissionError);

    // Duplicate against published books table is also detected.
    atlas.exec(`INSERT INTO books(id,key) VALUES(1,'ndl:2592019')`);
    const bookDup = await previewRoadmapSubmission(env, 'https://dl.ndl.go.jp/pid/2592019', fakeFetch);
    expect(bookDup.duplicate).toEqual({ kind: 'book', key: 'ndl:2592019' });
  });

  it('authenticates ROADMAP_BOT_TOKEN in constant time and handles bot credit_name matching', async () => {
    const { accounts, env } = setup();
    const botEnv = { ...env, ROADMAP_BOT_TOKEN: 'secret-fish-token' } as Env & { ROADMAP_BOT_TOKEN?: string };
    expect(isRoadmapBot(new Request('https://glyphatlas.org/api/roadmap/submissions', {
      headers: { authorization: 'Bearer secret-fish-token' },
    }), botEnv)).toBe(true);
    expect(isRoadmapBot(new Request('https://glyphatlas.org/api/roadmap/submissions', {
      headers: { authorization: 'Bearer wrong-token' },
    }), botEnv)).toBe(false);
    expect(isRoadmapBot(new Request('https://glyphatlas.org/api/roadmap/submissions'), botEnv)).toBe(false);
    expect(isRoadmapBot(new Request('https://glyphatlas.org/api/roadmap/submissions', {
      headers: { authorization: 'Bearer secret-fish-token' },
    }), env)).toBe(false);

    const fakeFetch = (async (input: string | URL | Request) => {
      const url = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      return new Response(JSON.stringify({
        '@type': 'sc:Manifest',
        label: url.includes('111') ? 'Matched Doc' : url.includes('222') ? 'Chat Only Doc' : 'Ambiguous Doc',
        attribution: '国文学研究資料館',
        sequences: [{ canvases: [{ '@id': 'c1' }] }],
      }), { status: 200, headers: { 'content-type': 'application/json' } });
    }) as typeof fetch;

    // Exact unique non-anonymous display name ("Ada") links submitted_by to u1.
    const matched = await createRoadmapSubmission(env, null, {
      url: 'https://kokusho.nijl.ac.jp/biblio/111/manifest',
      credit_name: 'Ada',
    }, fakeFetch);
    expect(matched.credit).toEqual({ user: 'u1', name: 'Ada', image: null, anonymous: false });

    // Known static alias (玄晖allen) links directly to its Glyph Atlas account ID.
    const linkedAlias = await createRoadmapSubmission(env, null, {
      url: 'https://kokusho.nijl.ac.jp/biblio/222/manifest',
      credit_name: '玄晖allen',
    }, fakeFetch);
    expect(linkedAlias.credit.user).toBe('8116c221-a74a-439d-9e02-b043c9c83ca6');

    // Unmatched chat contributor stores credit_name with submitted_by = null.
    const chatOnly = await createRoadmapSubmission(env, null, {
      url: 'https://kokusho.nijl.ac.jp/biblio/223/manifest',
      credit_name: 'UnmatchedGuest',
    }, fakeFetch);
    expect(chatOnly.credit).toEqual({ user: null, name: 'UnmatchedGuest', image: null, anonymous: false });

    // Ambiguous duplicate display name leaves submitted_by = null instead of guessing.
    const at = '2026-12-05T00:00:00.000Z';
    accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
      .run('u2', 'Ada', 'ada2@example.test', at, at);
    const ambiguous = await createRoadmapSubmission(env, null, {
      url: 'https://kokusho.nijl.ac.jp/biblio/333/manifest',
      credit_name: 'Ada',
    }, fakeFetch);
    expect(ambiguous.credit).toEqual({ user: null, name: 'Ada', image: null, anonymous: false });
  });

  it('resolves every catalogued alias to one display name', async () => {
    const { accounts, env } = setup();
    const at = '2026-12-05T00:00:00.000Z';
    const id = '77817473-3b96-4101-acd7-c40263b902bb';
    accounts.prepare(`INSERT INTO "user"(id,name,email,emailVerified,createdAt,updatedAt) VALUES(?,?,?,1,?,?)`)
      .run(id, '♪ まくぽり ☆彡', 'mk@example.test', at, at);
    const credits = await listRoadmapCreditAccounts(env);
    for (const { names, canonical } of IDENTITIES) {
      for (const name of names) expect(credits[name]).toEqual(credits[canonical]);
    }
    expect(credits['你家胡妹']).toEqual({ user: id, name: '♪ まくぽり ☆彡', image: null });
    expect(credits['NGWU YOH']).toEqual({ user: null, name: 'Misura', image: null });
  });

  it('uses indexes for listing, user credit reads, and duplicate checks without temp b-trees', () => {
    const { atlas } = setup();
    const listPlan = (atlas.query(
      `EXPLAIN QUERY PLAN SELECT id,manifest_url,canonical_url,source_url,title,edition,holder,rights,page_count,
       stage,status,note,submitted_by,credit_name,source_key,created_at
       FROM roadmap_submissions WHERE status<>'rejected' ORDER BY created_at DESC, id LIMIT 100`,
    ).all() as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(listPlan).toContain('roadmap_submissions_created');
    expect(listPlan).not.toContain('USE TEMP B-TREE');

    const userPlan = (atlas.query(
      `EXPLAIN QUERY PLAN SELECT id,manifest_url,canonical_url,source_url,title,edition,holder,rights,page_count,
       stage,status,note,submitted_by,credit_name,source_key,created_at
       FROM roadmap_submissions WHERE submitted_by=? AND status<>'rejected' ORDER BY created_at DESC LIMIT 50`,
    ).all('u1') as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(userPlan).toContain('roadmap_submissions_user');
    expect(userPlan).not.toContain('USE TEMP B-TREE');

    const dupPlan = (atlas.query(
      'EXPLAIN QUERY PLAN SELECT id,title,status,manifest_url FROM roadmap_submissions WHERE canonical_url=?',
    ).all('https://example.org/m') as { detail: string }[]).map(r => r.detail).join(' | ');
    expect(dupPlan).toContain('canonical_url');
  });

  it('accepts QQ group file URLs, Matrix mxc:// URIs, and direct PDF URLs without IIIF fetching', async () => {
    const { env } = setup();
    let fetchCalls = 0;
    const forbiddenFetch = (async () => {
      fetchCalls += 1;
      throw new Error('should not fetch direct file payloads');
    }) as typeof fetch;

    const qqUrl = 'https://njc-download.ftn.qq.com/ftn_handler/30d7e89f115546f41be78a6b7f58414f';
    const qqItem = await createRoadmapSubmission(env, null, {
      url: qqUrl,
      title: '同文備攷八卷（明嘉靖刻本）',
      credit_name: '千千结',
      stage: 'dictionaries',
    }, forbiddenFetch);
    expect(qqItem.title).toBe('同文備攷八卷（明嘉靖刻本）');
    expect(qqItem.holder).toBe('QQ Group File');
    expect(qqItem.manifest_url).toBe(qqUrl);

    const mxcUri = 'mxc://glyphatlas.org/abc123XYZ';
    const mxcItem = await createRoadmapSubmission(env, null, {
      url: mxcUri,
      title: '六書正譌（十竹齋刻本）',
      credit_name: '千千结',
    }, forbiddenFetch);
    expect(mxcItem.manifest_url).toBe(mxcUri);
    expect(mxcItem.holder).toBe('Matrix');
    expect(mxcItem.source_url).toBeNull();

    // Taiwan National Palace Museum rare-books viewer URLs have no IIIF manifest; accept and canonicalize without page fragments.
    const npmUrl = 'https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf#68F';
    const npmItem = await createRoadmapSubmission(env, null, {
      url: npmUrl,
      title: '改併五音類聚四聲篇海',
      edition: '明成化內府刊本（故善012362-012371）',
      credit_name: 'allen',
      stage: 'dictionaries',
    }, forbiddenFetch);
    expect(npmItem.manifest_url).toBe('https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf');
    expect(npmItem.source_url).toBe('https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf');
    expect(npmItem.holder).toBe('國立故宮博物院');

    // A different page fragment on the same NPM viewer record deduplicates against the existing submission.
    const npmDup = await previewRoadmapSubmission(
      env,
      'https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf#12A',
      forbiddenFetch,
    );
    expect(npmDup.duplicate?.kind).toBe('submission');
    expect(npmDup.duplicate?.id).toBe(npmItem.id);

    const pdfUrl = 'https://upload.wikimedia.org/wikipedia/commons/a/ab/%E5%90%8C%E6%96%87%E5%82%99%E6%94%B7.pdf';
    const pdfPreview = await previewRoadmapSubmission(env, pdfUrl, forbiddenFetch);
    expect(pdfPreview.title).toBe('同文備攷');
    expect(pdfPreview.holder).toBeNull();
    expect(pdfPreview.duplicate).toBeNull();
    expect(fetchCalls).toBe(0);

    await expect(createRoadmapSubmission(env, null, {
      url: pdfUrl,
      title: '刻太古遺蹤海篇集韻大全',
      holder: 'https://commons.wikimedia.org/wiki/File:WUL-ho04_02056.pdf',
    }, forbiddenFetch)).rejects.toMatchObject({ status: 400 });

    await expect(createRoadmapSubmission(env, null, {
      url: pdfUrl,
      title: '刻太古遺蹤海篇集韻大全',
      holder: 'commons.wikimedia.org',
    }, forbiddenFetch)).rejects.toMatchObject({ status: 400 });

    await expect(createRoadmapSubmission(env, null, {
      url: 'https://file.mkpo.li/2586aae0-5215-40dd-97e2-9c5a9d43b4cd',
      title: '龍龕手鏡',
    }, forbiddenFetch)).rejects.toMatchObject({ status: 400 });
  });

  it('resolves NAJDA /img/, /api/iiif/, and multi-volume /file/ pages with total page counts', async () => {
    expect(resolveKnownManifestUrl('https://www.digital.archives.go.jp/img/4344982')).toEqual({
      manifestUrl: 'https://www.digital.archives.go.jp/api/iiif/4344982/manifest.json',
      sourceUrl: 'https://www.digital.archives.go.jp/img/4344982',
    });
    expect(resolveKnownManifestUrl('https://www.digital.archives.go.jp/file/1271653')).toEqual({
      manifestUrl: 'https://www.digital.archives.go.jp/file/1271653',
      sourceUrl: 'https://www.digital.archives.go.jp/file/1271653',
    });

    const html = `
      <!doctype html><html><head><title>倭玉篇</title></head><body>
        <a href="https://www.digital.archives.go.jp/img/1271653" class="cmn-link">閲覧</a>
        <a href="https://www.digital.archives.go.jp/img/4344982" class="result-image-link">閲覧</a>
        <a href="https://www.digital.archives.go.jp/img/4344983" class="result-image-link">閲覧</a>
        <a href="https://www.digital.archives.go.jp/img/4344984" class="result-image-link">閲覧</a>
      </body></html>
    `;
    expect(extractNajdaVolumeIds(html, '1271653')).toEqual(['4344982', '4344983', '4344984']);

    const makeVol = (label: string, n: number) => JSON.stringify({
      '@type': 'sc:Manifest',
      label,
      attribution: 'National Archives of JAPAN',
      license: 'https://www.digital.archives.go.jp/secondary-use',
      sequences: [{ canvases: Array.from({ length: n }, (_, i) => ({ '@id': `c${i}` })) }],
    });
    const fakeFetch = (async (input: string | URL | Request) => {
      const u = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      if (u === 'https://www.digital.archives.go.jp/file/1271653') {
        return new Response(html, { status: 200, headers: { 'content-type': 'text/html; charset=utf-8' } });
      }
      if (u.endsWith('/4344982/manifest.json')) return new Response(makeVol('倭玉篇１', 90), { status: 200, headers: { 'content-type': 'application/json' } });
      if (u.endsWith('/4344983/manifest.json')) return new Response(makeVol('倭玉篇２', 85), { status: 200, headers: { 'content-type': 'application/json' } });
      if (u.endsWith('/4344984/manifest.json')) return new Response(makeVol('倭玉篇３', 79), { status: 200, headers: { 'content-type': 'application/json' } });
      if (u === 'https://www.digital.archives.go.jp/file/999999') {
        return new Response('<html><head><title>單冊本</title></head><body><a href="/img/999999">閲覧</a></body></html>', {
          status: 200,
          headers: { 'content-type': 'text/html' },
        });
      }
      if (u.endsWith('/999999/manifest.json')) return new Response(makeVol('單冊本', 42), { status: 200, headers: { 'content-type': 'application/json' } });
      return new Response('Not found', { status: 404 });
    }) as typeof fetch;

    const multi = await fetchIiifManifest('https://www.digital.archives.go.jp/file/1271653', fakeFetch);
    expect(multi.title).toBe('倭玉篇');
    expect(multi.page_count).toBe(254);
    expect(multi.source_url).toBe('https://www.digital.archives.go.jp/file/1271653');
    expect(multi.volume_manifests).toEqual([
      'https://www.digital.archives.go.jp/api/iiif/4344982/manifest.json',
      'https://www.digital.archives.go.jp/api/iiif/4344983/manifest.json',
      'https://www.digital.archives.go.jp/api/iiif/4344984/manifest.json',
    ]);

    const { env } = setup();
    const saved = await createRoadmapSubmission(env, null, {
      url: 'https://www.digital.archives.go.jp/file/1271653',
      credit_name: '玄晖allen',
      stage: 'dictionaries',
    }, fakeFetch);
    expect(saved.page_count).toBe(254);
    expect(saved.volume_manifests).toEqual(multi.volume_manifests);
    expect(saved.note).toBeNull();

    const single = await fetchIiifManifest('https://www.digital.archives.go.jp/file/999999', fakeFetch);
    expect(single.title).toBe('單冊本');
    expect(single.page_count).toBe(42);
    expect(single.volume_manifests).toBeUndefined();
  });

  it('blocks sibling volumes 2544304–2544310 of NDL WA7-110 once 2544303 is recorded and rejects the stray duplicate via migration (#2233)', async () => {
    const { atlas, env } = setup();
    const makeNdlManifest = (pid: string, vol: number, pages: number) => JSON.stringify({
      '@type': 'sc:Manifest',
      label: `増廣龍龕手鑑 8卷. [${vol}]`,
      attribution: '国立国会図書館',
      sequences: [{ canvases: Array.from({ length: pages }, (_, i) => ({ '@id': `c${pid}-${i}` })) }],
    });
    const fakeFetch = (async (input: string | URL | Request) => {
      const u = typeof input === 'string' ? input : input instanceof URL ? input.href : input.url;
      const m = u.match(/\/api\/iiif\/(254430[3-9]|2544310)\/manifest\.json$/);
      if (m) {
        const pid = m[1];
        const vol = Number(pid) - 2544302;
        return new Response(makeNdlManifest(pid, vol, 80 + vol), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        });
      }
      return new Response('Not found', { status: 404 });
    }) as typeof fetch;

    const primary = await createRoadmapSubmission(env, null, {
      url: 'https://dl.ndl.go.jp/pid/2544303',
      title: '龍龕手鏡',
      edition: '増廣龍龕手鑑八卷（元和年間古活字印本，八冊，27.8×20.1cm，WA7-110）',
      stage: 'dictionaries',
      credit_name: '玄晖allen',
    }, fakeFetch);

    for (const pid of ['2544304', '2544307', '2544310']) {
      const preview = await previewRoadmapSubmission(env, `https://dl.ndl.go.jp/pid/${pid}`, fakeFetch);
      expect(preview.duplicate).toEqual({
        kind: 'submission',
        id: primary.id,
        title: '龍龕手鏡',
        status: 'planned',
        manifest_url: 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
      });
      await expect(createRoadmapSubmission(env, null, {
        url: `https://dl.ndl.go.jp/api/iiif/${pid}/manifest.json`,
        title: '龍龕手鏡',
      }, fakeFetch)).rejects.toMatchObject({ status: 409 });
    }

    // Verify migration 0042 rejects the stray 2544310 row when present in an existing database.
    const now = '2026-12-12T13:19:54.463Z';
    atlas.prepare(
      `INSERT INTO roadmap_submissions
         (id,manifest_url,canonical_url,source_url,title,edition,holder,stage,status,created_at,updated_at)
       VALUES (?,?,?,?,?,?,?,'dictionaries','planned',?,?)`,
    ).run(
      '04c67341-ada7-4b9b-9a33-da51c9333ae3',
      'https://dl.ndl.go.jp/api/iiif/2544310/manifest.json',
      'https://dl.ndl.go.jp/api/iiif/2544310/manifest.json',
      'https://dl.ndl.go.jp/pid/2544310',
      '龍龕手鏡',
      '増廣龍龕手鑑八卷（元和年間古活字印本，八冊，WA7-110）',
      '国立国会図書館',
      now,
      now,
    );
    atlas.exec(readFileSync(new URL('../migrations-atlas/0042_dedup_longkan_wa7_110.sql', import.meta.url), 'utf8'));
    const listed = await listRoadmapSubmissions(env, 200);
    expect(listed.some(item => item.id === '04c67341-ada7-4b9b-9a33-da51c9333ae3')).toBe(false);
    expect(listed.some(item => item.id === primary.id)).toBe(true);
  });

  it('updates edition, holder, note, and stage on an existing roadmap submission', async () => {
    const { env } = setup();
    const fakeFetch = (async () => new Response(JSON.stringify({
      '@context': 'http://iiif.io/api/presentation/2/context.json',
      '@type': 'sc:Manifest',
      label: '鐫玉堂釐正竜頭字林備攷韻海全書',
      attribution: '国立公文書館（内閣文庫）',
      sequences: [{ canvases: [{ '@id': 'c1' }] }],
    }), { status: 200, headers: { 'content-type': 'application/json' } })) as typeof fetch;

    const created = await createRoadmapSubmission(env, null, {
      url: 'https://kokusho.nijl.ac.jp/biblio/900001/manifest',
      title: '鐫玉堂釐正竜頭字林備攷韻海全書',
      edition: '明刊本',
      holder: '国立公文書館（内閣文庫）',
      credit_name: '千千结',
    }, fakeFetch);
    const dated = await createRoadmapSubmission(env, null, {
      url: 'https://kokusho.nijl.ac.jp/biblio/900002/manifest', edition: '慶長刊本', year: 1604,
    }, fakeFetch);
    expect(dated.year).toBe('1604');

    const updated = await updateRoadmapSubmission(env, created.id, {
      edition: '明刊本（8冊16卷首1卷，請求番号 278-0210，昌平坂学問所旧蔵）',
      holder: '国立公文書館（内閣文庫）',
      note: '李廷機撰',
    });
    expect(updated.id).toBe(created.id);
    expect(updated.edition).toBe('明刊本（8冊16卷首1卷，請求番号 278-0210，昌平坂学問所旧蔵）');
    expect(updated.note).toBe('李廷機撰');
    expect(updated.title).toBe('鐫玉堂釐正竜頭字林備攷韻海全書');

    expect(created.year).toBeNull();
    expect((await updateRoadmapSubmission(env, created.id, { year: '1573/1620?' })).year).toBe('1573/1620?');
    expect((await listRoadmapSubmissions(env, 200)).find(item => item.id === created.id)?.year).toBe('1573/1620?');
    expect((await updateRoadmapSubmission(env, created.id, { year: null })).year).toBeNull();
    for (const year of ['萬曆', '1620/1573', '1501-1502']) {
      await expect(updateRoadmapSubmission(env, created.id, { year })).rejects.toMatchObject({ status: 400 });
    }

    await expect(updateRoadmapSubmission(env, created.id, {})).rejects.toMatchObject({ status: 400 });
    await expect(updateRoadmapSubmission(env, created.id, { holder: 'https://example.org' })).rejects.toMatchObject({ status: 400 });
    await expect(updateRoadmapSubmission(env, 'missing-id', { edition: '明刊本' })).rejects.toMatchObject({ status: 404 });
  });

  it('resolves NDL 全号まとめ parent PIDs via /api/item/kn/branch when parent manifest returns 404', async () => {
    const branchPayload = {
      totalHits: 2,
      searchHits: [
        { content: { pid: 'info:ndljp/pid/14902906', itemId: '14902906', type: 'leaf' } },
        { content: { pid: 'info:ndljp/pid/14902907', itemId: '14902907', type: 'leaf' } },
      ],
    };
    expect(extractNdlBranchVolumeIds(branchPayload)).toEqual(['14902906', '14902907']);

    const fakeFetch = (async (input: RequestInfo | URL) => {
      const u = String(input);
      if (u === 'https://dl.ndl.go.jp/api/iiif/14902593/manifest.json') {
        return new Response('{"itemId":"info:ndljp/pid/14902593","checkResult":"NG"}', { status: 404 });
      }
      if (u === 'https://dl.ndl.go.jp/api/item/kn/branch?pid=info:ndljp/pid/14902593&pageNum=0&size=100') {
        return new Response(JSON.stringify(branchPayload), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (u === 'https://dl.ndl.go.jp/api/iiif/14902906/manifest.json') {
        return new Response(JSON.stringify({
          '@context': 'http://iiif.io/api/presentation/2/context.json',
          '@type': 'sc:Manifest',
          label: '新刻黄石齋先生彙輯辯疑正韻海篇犀照15卷首1卷. [1]',
          attribution: '国立国会図書館',
          sequences: [{ canvases: Array.from({ length: 225 }, (_, i) => ({ '@id': `c1-${i}` })) }],
        }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      if (u === 'https://dl.ndl.go.jp/api/iiif/14902907/manifest.json') {
        return new Response(JSON.stringify({
          '@context': 'http://iiif.io/api/presentation/2/context.json',
          '@type': 'sc:Manifest',
          label: '新刻黄石齋先生彙輯辯疑正韻海篇犀照15卷首1卷. [2]',
          attribution: '国立国会図書館',
          sequences: [{ canvases: Array.from({ length: 248 }, (_, i) => ({ '@id': `c2-${i}` })) }],
        }), { status: 200, headers: { 'content-type': 'application/json' } });
      }
      return new Response('not found', { status: 404 });
    }) as typeof fetch;

    const parsed = await fetchIiifManifest('https://dl.ndl.go.jp/pid/14902593', fakeFetch);
    expect(parsed.title).toBe('新刻黄石齋先生彙輯辯疑正韻海篇犀照15卷首1卷');
    expect(parsed.source_url).toBe('https://dl.ndl.go.jp/pid/14902593');
    expect(parsed.manifest_url).toBe('https://dl.ndl.go.jp/api/iiif/14902906/manifest.json');
    expect(parsed.page_count).toBe(473);
    expect(parsed.volume_manifests).toEqual([
      'https://dl.ndl.go.jp/api/iiif/14902906/manifest.json',
      'https://dl.ndl.go.jp/api/iiif/14902907/manifest.json',
    ]);
  });

  it('rejects modern copyrighted publications on Roadmap submissions and overrides while allowing historical facsimiles and open corpora', async () => {
    expect(isModernCopyrightedPublication(['字海', '上海辭書出版社 2025年版（ISBN 978-7-5326-6420-7）'], 'dictionaries')).toBe(true);
    expect(isModernCopyrightedPublication(['某現代辭典', '2024年上海辞书出版社'], 'dictionaries')).toBe(true);
    expect(isModernCopyrightedPublication(['某現代全書', '上海辞书出版社 2024年'], 'dictionaries')).toBe(true);
    expect(isModernCopyrightedPublication(['字海', 'ISBN 978-7-5326-6420-7'], 'corpora')).toBe(true);
    expect(isModernCopyrightedPublication(['某現代書', '© 2025 All Rights Reserved'], 'miscellanies')).toBe(true);
    // Historical facsimiles and open-licensed corpora remain allowed.
    expect(isModernCopyrightedPublication(['大廣益會玉篇', '元延祐二年圓沙書院刻本（國家圖書館出版社2010年中華再造善本影印）'], 'dictionaries')).toBe(false);
    expect(isModernCopyrightedPublication(['Nom OCR Dataset', '© 2024 Albert Errickson, CC BY 4.0'], 'corpora')).toBe(false);
    expect(isModernCopyrightedPublication(['Nom OCR Dataset', '© 2024 Albert Errickson, CC BY 4.0'])).toBe(false);

    const { env } = setup();
    const forbiddenFetch = (() => { throw new Error('should not fetch'); }) as unknown as typeof fetch;
    await expect(createRoadmapSubmission(env, null, {
      url: 'https://upload.wikimedia.org/wikipedia/commons/a/ab/Zihai.pdf',
      title: '字海',
      edition: '2025年上海辭書出版社（ISBN 978-7-5326-6420-7）',
      stage: 'dictionaries',
    }, forbiddenFetch)).rejects.toMatchObject({ status: 400 });

    await expect(createRoadmapOverride(env, {
      target_type: 'work',
      work_title: '字海（ISBN 978-7-5326-6420-7）',
      op: 'add_work',
      patch: { stage: 'dictionaries' },
    }, 'mkpoli')).rejects.toMatchObject({ status: 400 });

    await expect(createRoadmapOverride(env, {
      target_type: 'edition',
      work_title: '字海',
      op: 'add_edition',
      patch: { edition: '2025年上海辭書出版社精裝本' },
    }, 'mkpoli')).rejects.toMatchObject({ status: 400 });
  });

  it('stores compatibility ideographs as unified ones and keeps addresses as written (#3390)', async () => {
    const { atlas, env } = setup();
    for (const file of ['0085_roadmap_overrides.sql', '0086_roadmap_overrides_add_ops.sql']) {
      atlas.exec(readFileSync(new URL(`../migrations/${file}`, import.meta.url), 'utf8'));
    }
    const LEI = '\uF9D0', SUPPLEMENT = '\u{2F804}';
    const fakeFetch = (async () => new Response(JSON.stringify({
      '@context': 'http://iiif.io/api/presentation/2/context.json',
      '@type': 'sc:Manifest',
      label: `新增${LEI}合`,
      attribution: `奎章閣${LEI}`,
      sequences: [{ canvases: [{ '@id': 'c1' }] }],
    }), { status: 200, headers: { 'content-type': 'application/json' } })) as typeof fetch;
    const created = await createRoadmapSubmission(env, null, {
      url: 'https://kokusho.nijl.ac.jp/biblio/900003/manifest', edition: `${SUPPLEMENT}﨑本`,
    }, fakeFetch);
    expect([created.title, created.holder, created.edition]).toEqual(['新增類合', '奎章閣類', '你﨑本']);
    expect((await updateRoadmapSubmission(env, created.id, { note: `${LEI}合` })).note).toBe('類合');

    const href = `https://example.org/${LEI}合`;
    expect((await updateRoadmapSubmission(env, created.id, { note: `${LEI}合二冊：${href}，${LEI}` })).note).toBe(`類合二冊：${href}，類`);
    for (const address of [`www.example.com/${LEI}`, `example.org:8080/${LEI}?q=${LEI}`, `mxc://example.org/${LEI}`, `https://example.org/a,${LEI}`, `192.0.2.7/${LEI}`]) {
      expect((await updateRoadmapSubmission(env, created.id, { note: `${LEI}合：${address}：${LEI}` })).note).toBe(`類合：${address}：類`);
    }
    for (const end of ['！', '？', '（', '《']) {
      expect((await updateRoadmapSubmission(env, created.id, { note: `${href}${end}${LEI}` })).note).toBe(`${href}${end}類`);
    }
    expect((await updateRoadmapSubmission(env, created.id, { note: 'a'.repeat(500_000) })).note).toHaveLength(1000);
    expect((await updateRoadmapSubmission(env, created.id, { note: 'a'.repeat(999) + SUPPLEMENT })).note).toBe('a'.repeat(999) + '你');
    const added = await createRoadmapOverride(env, {
      target_type: 'edition', work_title: `新增${LEI}合`, op: 'add_edition', patch: { edition: `${LEI}合本`, brief: `版心題${LEI}合`, href },
    }, 'fish');
    expect(added.work_title).toBe('新增類合');
    expect(added.patch).toMatchObject({ edition: '類合本', brief: '版心題類合', href });
  });

  it('stores an edition year in overrides and rejects a malformed one', async () => {
    const { atlas, env } = setup();
    for (const file of ['0085_roadmap_overrides.sql', '0086_roadmap_overrides_add_ops.sql']) {
      atlas.exec(readFileSync(new URL(`../migrations/${file}`, import.meta.url), 'utf8'));
    }
    const edition = { target_type: 'edition', work_title: '康熙字典' };
    const added = await createRoadmapOverride(env, { ...edition, op: 'add_edition', patch: { edition: '清刻本', year: '1850' } }, 'fish');
    expect(added.patch.year).toBe('1850');
    const cleared = await createRoadmapOverride(env, { ...edition, edition_match: '清刻本', op: 'patch', patch: { year: '' } }, 'fish');
    expect(cleared.patch).toEqual({ year: '' });
    await expect(createRoadmapOverride(env, { ...edition, edition_match: '清刻本', op: 'patch', patch: { year: '道光' } }, 'fish'))
      .rejects.toMatchObject({ status: 400 });
  });

  it('stores other titles of a work without repeats, blanks or its own title', async () => {
    const { atlas, env } = setup();
    for (const file of ['0085_roadmap_overrides.sql', '0086_roadmap_overrides_add_ops.sql']) {
      atlas.exec(readFileSync(new URL(`../migrations/${file}`, import.meta.url), 'utf8'));
    }
    const work = { target_type: 'work', work_title: '甲書' };
    const added = await createRoadmapOverride(env, { ...work, op: 'add_work', patch: { stage: 'dictionaries', aliases: [' 甲書別題 ', '甲書', '', '甲書別題'] } }, 'fish');
    expect(added.patch.aliases).toEqual(['甲書別題']);
    const renamed = await createRoadmapOverride(env, { ...work, patch: { title: '甲書全編', aliases: ['甲書', '甲書全編'] } }, 'fish');
    expect(renamed.patch).toEqual({ title: '甲書全編', aliases: ['甲書'] });
    expect((await createRoadmapOverride(env, { ...work, patch: { aliases: [] } }, 'fish')).patch).toEqual({ aliases: [] });
    for (const aliases of ['甲書別題', [1], Array(21).fill('題'), ['題'.repeat(301)]]) {
      await expect(createRoadmapOverride(env, { ...work, patch: { aliases } }, 'fish')).rejects.toMatchObject({ status: 400 });
    }
  });

  it('stores the part of a book an edition is limited to and rejects malformed image ranges', async () => {
    const { atlas, env } = setup();
    for (const file of ['0085_roadmap_overrides.sql', '0086_roadmap_overrides_add_ops.sql']) {
      atlas.exec(readFileSync(new URL(`../migrations/${file}`, import.meta.url), 'utf8'));
    }
    const edition = { target_type: 'edition', work_title: '甲書' };
    const added = await createRoadmapOverride(env, { ...edition, op: 'add_edition', patch: { edition: '明刻本', part: ' 隸書序 ', pages: '3 – 8, 12' } }, 'fish');
    expect(added.patch).toMatchObject({ part: '隸書序', pages: '3-8,12' });
    const whole = await createRoadmapOverride(env, { ...edition, op: 'add_edition', patch: { edition: '清刻本' } }, 'fish');
    expect(whole.patch).not.toHaveProperty('part');
    expect(whole.patch).not.toHaveProperty('pages');
    const cleared = await createRoadmapOverride(env, { ...edition, edition_match: '明刻本', op: 'patch', patch: { part: '', pages: '' } }, 'fish');
    expect(cleared.patch).toEqual({ part: '', pages: '' });
    await expect(createRoadmapOverride(env, { ...edition, edition_match: '明刻本', op: 'patch', patch: { part: {} } }, 'fish')).rejects.toMatchObject({ status: 400 });
    for (const pages of [[3, 8], '8-3', '0-2', '3-8,5', '序', '3-', '3,,4']) {
      await expect(createRoadmapOverride(env, { ...edition, edition_match: '明刻本', op: 'patch', patch: { pages } }, 'fish'), String(pages))
        .rejects.toMatchObject({ status: 400 });
    }
  });
});
