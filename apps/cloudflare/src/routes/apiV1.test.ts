import { beforeEach, describe, expect, it } from 'bun:test';
import { Database } from 'bun:sqlite';
import { readdirSync, readFileSync } from 'node:fs';
import { gzipSync } from 'node:zlib';
import { bundleKey, cropId, publicId } from '../atlas3';
import { SHARDS } from '../atlas3Gallery';
import { d1 } from '../forms.test';
import worker from '../index';
import { limited } from '../rateLimit';
import { collectionSampleQuery, corpusSampleQuery, styleSampleQuery } from './apiV1';
import { publish } from './browse.fixture.test';

const edge = new Map<string, Response>();
(globalThis as any).caches = {
  default: {
    match: async (request: Request) => edge.get(request.url)?.clone(),
    put: async (request: Request, response: Response) => {
      edge.set(request.url, response.clone());
    },
    delete: async (request: Request) => edge.delete(request.url),
  },
};

function createFixture() {
  const sqlite = new Database(':memory:');
  const dir = new URL('../../migrations-atlas/', import.meta.url);
  for (const name of readdirSync(dir).filter(f => f.endsWith('.sql')).sort()) {
    sqlite.exec(readFileSync(new URL(name, dir), 'utf8'));
  }

  // Codes: styles 0=cursive, 1=running, 4=regular, 2=unassessed; state 1=confirmed; category 1=book; production 1=printed.
  sqlite.exec(`
    INSERT INTO codes(field, code, key) VALUES
      ('style', 0, 'cursive'),
      ('style', 1, 'running'),
      ('style', 2, 'unassessed'),
      ('style', 4, 'regular'),
      ('state', 1, 'confirmed'),
      ('category', 1, 'book'),
      ('production', 1, 'printed');
    INSERT INTO productions(id, key) VALUES (1, 'printed');
    INSERT INTO books(id, key) VALUES (1, 'book-a');
    INSERT INTO pages(id, key, book, rev) VALUES (9001, 'book-a:1', 1, 1);
    INSERT INTO graphemes(id, text, head) VALUES (900, '漢', 900);
    INSERT INTO imports(stamp, at) VALUES ('test', 1700000000);
  `);

  const crops = [
    { slot: 0, style: 0, shuffle: 10 },
    { slot: 1, style: 0, shuffle: 20 },
    { slot: 2, style: 0, shuffle: 30 },
    { slot: 3, style: 1, shuffle: 40 },
    { slot: 4, style: 4, shuffle: 50 },
    { slot: 5, style: 4, shuffle: 60 },
  ];
  for (const c of crops) {
    sqlite
      .prepare(
        `INSERT INTO crops(id, kind, book, char, family, style, state, quiz, category, production, year, shuffle, revision, cut, flags)
         VALUES (?, 0, 1, 900, 900, ?, 1, 1, 1, 1, 1750, ?, 1, 1, 0)`,
      )
      .run(cropId(9001, c.slot), c.style, c.shuffle);
  }

  const objects = new Map<string, Uint8Array>();
  const charCard = {
    grapheme: 900,
    data: {
      code_point: 'U+6F22',
      char: '漢',
      name: 'CJK UNIFIED IDEOGRAPH-6F22',
      script: 'han',
      readings: ['カン'],
      occurrence_count: 6,
      grapheme: {
        code_point: 'U+6F22',
        char: '漢',
        members: [{ code_point: 'U+6F22', char: '漢' }],
      },
      candidates: { glyphs: 0 },
    },
    detail: { visual_analysis: { status: 'not_analyzed', groups: [] } },
    variants: [],
    variant_families: {},
    derived: [],
    substitutions: [],
    writes: [],
    writers: [],
    ids: { 漢: 900 },
  };
  objects.set('v3/reference/char/U+6F22.json.gz', gzipSync(JSON.stringify(charCard)));
  objects.set(
    bundleKey(9001, 1),
    gzipSync(
      JSON.stringify({
        key: 'book-a:1',
        book: 1,
        rev: 1,
        page: { width: 1000, height: 1500 },
        crops: crops.map(c => ({
          slot: c.slot,
          id: `book-a:1:${c.slot}`,
          label: '漢',
          image: `/atlas/media/${String(c.slot).padStart(64, 'a')}.webp`,
          width: 64,
          height: 72,
          source: 'Test Book A',
          holder: 'Test Library',
          licence: 'CC-BY-4.0',
          attribution: 'Test Library (2026)',
          rights_url: 'https://example.org/rights',
          page_number: 1,
        })),
      }),
    ),
  );

  // Publish pointer and counts shard for grapheme 900.
  publish(sqlite, objects, 'pub-test', 0);
  objects.set(
    `v3/pub/pub-test/counts/${900 % SHARDS}.json.gz`,
    gzipSync(
      JSON.stringify({
        pub: 'pub-test',
        chars: {
          '900': [
            [0, 0, 1, 1, 1750, null, 3],
            [0, 1, 1, 1, 1750, null, 1],
            [0, 4, 1, 1, 1750, null, 2],
          ],
        },
        families: {},
      }),
    ),
  );

  let r2Reads = 0;
  const media = {
    get: async (key: string) => {
      r2Reads++;
      const bytes = objects.get(key);
      if (!bytes) return null;
      const copy = new Uint8Array(bytes);
      return {
        size: copy.byteLength,
        httpEtag: `"${key}"`,
        arrayBuffer: async () => copy.buffer,
        json: async () => JSON.parse(new TextDecoder().decode(copy)),
        body: new Response(copy).body,
      };
    },
  };

  let anonCalls = 0;
  let buildCalls = 0;
  let allowAnon = true;
  let allowBuilds = true;
  const db = d1(sqlite);
  let d1Reads = 0;
  const sqlLog: string[] = [];
  const trackedDb = {
    ...db,
    async batch(statements: unknown[]) {
      d1Reads += statements.length;
      return await (db as any).batch(statements);
    },
    prepare(sql: string) {
      sqlLog.push(sql);
      const stmt = db.prepare(sql);
      return {
        ...stmt,
        bind(...args: unknown[]) {
          const bound = stmt.bind(...args);
          return {
            ...bound,
            first: async (...a: unknown[]) => {
              d1Reads++;
              return await (bound as any).first(...a);
            },
            all: async (...a: unknown[]) => {
              d1Reads++;
              return await (bound as any).all(...a);
            },
          };
        },
        first: async (...a: unknown[]) => {
          d1Reads++;
          return await (stmt as any).first(...a);
        },
        all: async (...a: unknown[]) => {
          d1Reads++;
          return await (stmt as any).all(...a);
        },
      };
    },
  };

  const env = {
    ATLAS: trackedDb,
    MEDIA: media,
    CATALOGUE_LAG: '60',
    API_ANON: {
      limit: async () => {
        anonCalls++;
        return { success: allowAnon };
      },
    },
    API_BUILDS: {
      limit: async () => {
        buildCalls++;
        return { success: allowBuilds };
      },
    },
  } as unknown as Env;

  const ctx = { waitUntil: () => {}, passThroughOnException: () => {} } as unknown as ExecutionContext;
  return {
    sqlite,
    objects,
    env,
    ctx,
    sqlLog,
    counts: () => ({ r2Reads, d1Reads, anonCalls, buildCalls }),
    resetCounts: () => {
      r2Reads = 0;
      d1Reads = 0;
      anonCalls = 0;
      buildCalls = 0;
      sqlLog.length = 0;
    },
    setAllowAnon: (v: boolean) => {
      allowAnon = v;
    },
    setAllowBuilds: (v: boolean) => {
      allowBuilds = v;
    },
  };
}

const req = (path: string, init?: RequestInit) =>
  new Request(`https://glyphatlas.org${path}`, {
    headers: { 'cf-connecting-ip': '203.0.113.10', ...(init?.headers ?? {}) },
    ...init,
  });

beforeEach(() => edge.clear());

describe('public v1 API', () => {
  it('returns a balanced hover card with per-sample source and CORS headers', async () => {
    const f = createFixture();
    const res = await worker.fetch(req('/api/v1/characters/U+6F22'), f.env, f.ctx);
    expect(res.status).toBe(200);
    expect(res.headers.get('access-control-allow-origin')).toBe('*');
    expect(res.headers.get('access-control-expose-headers')).toBe('ETag, Retry-After');
    expect(res.headers.get('cross-origin-resource-policy')).toBe('cross-origin');
    expect(res.headers.get('cache-control')).toContain('s-maxage=86400');
    expect(res.headers.get('etag')).toMatch(/^"v1-[0-9a-f]{16}"$/);

    const body = (await res.json()) as any;
    expect(body.schema_version).toBe(1);
    expect(body.char).toBe('漢');
    expect(body.code_point).toBe('U+6F22');
    expect(body.count).toBe(6);
    expect(body.corpus_count).toBe(0);
    expect(body.url).toBe('https://glyphatlas.org/form/%E6%BC%A2');
    expect(body.samples.length).toBe(6);
    // Balanced mix: includes regular and running, not six cursive crops.
    const styles = body.samples.map((s: any) => s.style);
    expect(styles).toContain('regular');
    expect(styles).toContain('running');
    expect(styles).toContain('cursive');
    for (const s of body.samples) {
      expect(s.image).toMatch(/^https:\/\/glyphatlas\.org\/atlas\/media\/[a-f0-9]{64}\.webp$/);
      expect(s.size).toEqual([64, 72]);
      expect(s.source).toMatchObject({
        title: 'Test Book A',
        holder: 'Test Library',
        licence: 'CC-BY-4.0',
        attribution: 'Test Library (2026)',
        rights: 'https://example.org/rights',
      });
    }
  });

  it('serves cache hits with zero card/DB reads and ignores arbitrary query strings', async () => {
    const f = createFixture();
    const first = await worker.fetch(req('/api/v1/characters/漢'), f.env, f.ctx);
    expect(first.status).toBe(200);
    const etag = first.headers.get('etag')!;
    f.resetCounts();

    // Equivalent code point + arbitrary query string must hit the exact same cache key.
    const second = await worker.fetch(req('/api/v1/characters/U+6F22?utm_source=test&x=1'), f.env, f.ctx);
    expect(second.status).toBe(200);
    expect(f.counts().r2Reads).toBe(0);
    expect(f.counts().d1Reads).toBe(0);
    expect(f.counts().buildCalls).toBe(0);
    expect(f.counts().anonCalls).toBe(1);

    // Conditional GET returns 304; HEAD returns 200 with empty body.
    const notMod = await worker.fetch(req('/api/v1/characters/U+6F22', { headers: { 'if-none-match': etag } }), f.env, f.ctx);
    expect(notMod.status).toBe(304);
    const head = await worker.fetch(req('/api/v1/characters/U+6F22', { method: 'HEAD' }), f.env, f.ctx);
    expect(head.status).toBe(200);
    expect(await head.text()).toBe('');
  });

  it('changes ETag when underlying glyph data changes after cache eviction', async () => {
    const f = createFixture();
    const id = publicId(cropId(9001, 4));

    const first = await worker.fetch(req(`/api/v1/glyphs/${id}`), f.env, f.ctx);
    expect(first.status).toBe(200);
    const etag1 = first.headers.get('etag')!;
    expect(((await first.json()) as any).withheld).toBe(false);

    // Mutate withheld state and evict edge cache without bumping publication.
    f.sqlite.prepare('UPDATE crops SET quiz = 0 WHERE id = ?').run(cropId(9001, 4));
    edge.clear();

    const revalidated = await worker.fetch(
      req(`/api/v1/glyphs/${id}`, { headers: { 'if-none-match': etag1 } }),
      f.env,
      f.ctx,
    );
    expect(revalidated.status).toBe(200);
    const etag2 = revalidated.headers.get('etag')!;
    expect(etag2).not.toBe(etag1);
    expect(((await revalidated.json()) as any).withheld).toBe(true);
  });

  it('applies corpus form decisions in /api/v1/glyphs/:id and reports consistent corpus_count', async () => {
    const f = createFixture();
    const corpusCrop = cropId(9003, 0);
    f.sqlite.exec(`
      INSERT INTO pages(id, key, book, rev) VALUES (9003, 'book-a:3', 1, 1);
      INSERT INTO graphemes(id, text, head) VALUES (902, '川', 902);
      INSERT INTO crops(id, kind, book, char, family, style, state, quiz, category, production, year, shuffle, revision, cut, flags)
        VALUES (${corpusCrop}, 1, 1, 902, 902, 4, 1, 1, 1, 1, 1750, 70, 1, 1, 0);
      INSERT INTO form_glyphs(crop, family, cluster, decision, carried, form, issue, character, written_family)
        VALUES (${corpusCrop}, 'U+5DDD', NULL, 'd1', NULL, '水', NULL, '水', NULL);
    `);
    for (let slot = 1; slot <= 6; slot++) {
      f.sqlite
        .prepare(
          `INSERT INTO crops(id, kind, book, char, family, style, state, quiz, category, production, year, shuffle, revision, cut, flags)
           VALUES (?, 0, 1, 902, 902, 4, 1, 1, 1, 1, 1750, ?, 1, 1, 0)`,
        )
        .run(cropId(9003, slot), slot * 10);
    }
    f.objects.set(
      'v3/reference/char/U+5DDD.json.gz',
      gzipSync(
        JSON.stringify({
          grapheme: 902,
          data: {
            code_point: 'U+5DDD',
            char: '川',
            name: 'CJK UNIFIED IDEOGRAPH-5DDD',
            script: 'han',
            readings: ['セン'],
            occurrence_count: 6,
            grapheme: { code_point: 'U+5DDD', char: '川', members: [{ code_point: 'U+5DDD', char: '川' }] },
            candidates: { glyphs: 0 },
          },
          detail: { visual_analysis: { status: 'not_analyzed', groups: [] } },
          variants: [],
          variant_families: {},
          derived: [],
          substitutions: [],
          writes: [],
          writers: [],
          ids: { 川: 902 },
        }),
      ),
    );
    f.objects.set(
      bundleKey(9003, 1),
      gzipSync(
        JSON.stringify({
          key: 'book-a:3',
          book: 1,
          rev: 1,
          page: { width: 1000, height: 1500 },
          crops: [0, 1, 2, 3, 4, 5, 6].map(slot => ({
            slot,
            id: `book-a:3:${slot}`,
            label: '川',
            image: `/atlas/media/${String(slot).padStart(64, 'b')}.webp`,
            width: 64,
            height: 72,
            source: 'Test Book A',
            holder: 'Test Library',
            licence: 'CC-BY-4.0',
            attribution: 'Test Library (2026)',
            rights_url: 'https://example.org/rights',
            page_number: 3,
          })),
        }),
      ),
    );
    f.objects.set(
      `v3/pub/pub-test/counts/${902 % SHARDS}.json.gz`,
      gzipSync(
        JSON.stringify({
          pub: 'pub-test',
          chars: {
            '902': [
              [0, 4, 1, 1, 1750, null, 6],
              [1, 4, 1, 1, 1750, null, 1],
            ],
          },
          families: {},
        }),
      ),
    );

    // Direct glyph lookup reflects the corpus form decision ('水', not stale bundle '川').
    const glyphRes = await worker.fetch(req(`/api/v1/glyphs/${publicId(corpusCrop)}`), f.env, f.ctx);
    expect(glyphRes.status).toBe(200);
    const glyphBody = (await glyphRes.json()) as any;
    expect(glyphBody.origin).toBe('corpus');
    expect(glyphBody.label).toBe('水');

    // Even when 6 local samples already fill the hover card, corpus_count is live (1, not 0).
    const charRes = await worker.fetch(req('/api/v1/characters/U+5DDD'), f.env, f.ctx);
    expect(charRes.status).toBe(200);
    const charBody = (await charRes.json()) as any;
    expect(charBody.samples.length).toBe(6);
    expect(charBody.corpus_count).toBe(1);
  });

  it('bounds D1 reads via covering index crop_char and skips withheld-only style scans', async () => {
    const f = createFixture();

    // Verify EXPLAIN QUERY PLAN for all three sample queries uses COVERING INDEX crop_char with no TEMP B-TREE.
    for (const [sql, params] of [
      [styleSampleQuery([4]), [900, 4, 24]],
      [styleSampleQuery([4, 5]), [900, 4, 5, 24]],
      [collectionSampleQuery(), [900, 24]],
      [corpusSampleQuery(), [900, 12]],
    ] as const) {
      const plan = f.sqlite.prepare(`EXPLAIN QUERY PLAN ${sql}`).all(...params) as { detail: string }[];
      const text = plan.map(r => r.detail).join(' | ');
      expect(text).toContain('COVERING INDEX crop_char');
      expect(text).not.toContain('TEMP B-TREE');
    }

    // Withheld-only character executes zero crops sample queries and returns 0 samples.
    f.sqlite.exec(`INSERT INTO graphemes(id, text, head) VALUES (903, '山', 903);`);
    f.objects.set(
      'v3/reference/char/U+5C71.json.gz',
      gzipSync(
        JSON.stringify({
          grapheme: 903,
          data: {
            code_point: 'U+5C71',
            char: '山',
            name: 'CJK UNIFIED IDEOGRAPH-5C71',
            script: 'han',
            readings: ['サン'],
            occurrence_count: 5000,
            grapheme: { code_point: 'U+5C71', char: '山', members: [{ code_point: 'U+5C71', char: '山' }] },
            candidates: { glyphs: 0 },
          },
          detail: { visual_analysis: { status: 'not_analyzed', groups: [] } },
          variants: [],
          variant_families: {},
          derived: [],
          substitutions: [],
          writes: [],
          writers: [],
          ids: { 山: 903 },
        }),
      ),
    );
    f.objects.set(
      `v3/pub/pub-test/counts/${903 % SHARDS}.json.gz`,
      gzipSync(
        JSON.stringify({
          pub: 'pub-test',
          chars: {
            '903': [[0, 4, 1, 0, 1750, null, 5000]],
          },
          families: {},
        }),
      ),
    );
    f.resetCounts();
    const res = await worker.fetch(req('/api/v1/characters/U+5C71'), f.env, f.ctx);
    expect(res.status).toBe(200);
    const body = (await res.json()) as any;
    expect(body.count).toBe(5000);
    expect(body.samples).toEqual([]);
    expect(f.sqlLog.some(s => s.includes('INDEXED BY crop_char'))).toBe(false);
  });

  it('caches 404s for missing characters and rejects invalid keys before storage', async () => {
    const f = createFixture();
    const bad = await worker.fetch(req('/api/v1/characters/%E0%A4%A'), f.env, f.ctx);
    expect(bad.status).toBe(400);
    expect(f.counts().r2Reads).toBe(0);
    expect(f.counts().d1Reads).toBe(0);
    expect(f.counts().buildCalls).toBe(0);

    // HEAD error responses return empty body.
    const badHead = await worker.fetch(req('/api/v1/characters/%E0%A4%A', { method: 'HEAD' }), f.env, f.ctx);
    expect(badHead.status).toBe(400);
    expect(await badHead.text()).toBe('');

    const miss1 = await worker.fetch(req('/api/v1/characters/U+9FFF'), f.env, f.ctx);
    expect(miss1.status).toBe(404);
    expect(miss1.headers.get('access-control-allow-origin')).toBe('*');
    expect(miss1.headers.get('cache-control')).toContain('max-age=600');
    f.resetCounts();

    const miss2 = await worker.fetch(req('/api/v1/characters/U+9FFF?buster=2'), f.env, f.ctx);
    expect(miss2.status).toBe(404);
    expect(f.counts().r2Reads).toBe(0);
    expect(f.counts().d1Reads).toBe(0);
    expect(f.counts().buildCalls).toBe(0);
  });

  it('serves /api/v1/glyphs/:id, caches hits and 404s, omits candidate crops, and rejects invalid IDs', async () => {
    const f = createFixture();
    const id = publicId(cropId(9001, 4));
    const res = await worker.fetch(req(`/api/v1/glyphs/${id}`), f.env, f.ctx);
    expect(res.status).toBe(200);
    const body = (await res.json()) as any;
    expect(body).toMatchObject({
      schema_version: 1,
      id,
      label: '漢',
      style: 'regular',
      state: 'confirmed',
      year: 1750,
      size: [64, 72],
      url: `https://glyphatlas.org/crop/${id}`,
    });
    expect(body.source.licence).toBe('CC-BY-4.0');

    f.resetCounts();
    const cached = await worker.fetch(req(`/api/v1/glyphs/${id}?foo=bar`), f.env, f.ctx);
    expect(cached.status).toBe(200);
    expect(f.counts().r2Reads).toBe(0);
    expect(f.counts().d1Reads).toBe(0);

    const invalid = await worker.fetch(req('/api/v1/glyphs/not-a-valid-id!'), f.env, f.ctx);
    expect(invalid.status).toBe(400);
    const invalidHead = await worker.fetch(req('/api/v1/glyphs/not-a-valid-id!', { method: 'HEAD' }), f.env, f.ctx);
    expect(invalidHead.status).toBe(400);
    expect(await invalidHead.text()).toBe('');

    // Candidate crops (kind=2) are not exposed.
    const candidateId = cropId(9001, 9);
    f.sqlite
      .prepare(
        `INSERT INTO crops(id, kind, book, char, family, style, state, quiz, category, production, year, shuffle, revision, cut, flags)
         VALUES (?, 2, 1, 900, 900, 4, 1, 1, 1, 1, 1750, 90, 1, 1, 0)`,
      )
      .run(candidateId);
    const candRes = await worker.fetch(req(`/api/v1/glyphs/${publicId(candidateId)}`), f.env, f.ctx);
    expect(candRes.status).toBe(404);

    const missingId = publicId(cropId(9002, 0));
    const miss1 = await worker.fetch(req(`/api/v1/glyphs/${missingId}`), f.env, f.ctx);
    expect(miss1.status).toBe(404);
    f.resetCounts();
    const miss2 = await worker.fetch(req(`/api/v1/glyphs/${missingId}`), f.env, f.ctx);
    expect(miss2.status).toBe(404);
    expect(f.counts().d1Reads).toBe(0);
    expect(f.counts().r2Reads).toBe(0);
  });

  it('handles OPTIONS preflight, 405 methods, API_PAUSED kill switch, outer errors, and rate limits', async () => {
    const f = createFixture();

    const preflight = await worker.fetch(
      req('/api/v1/characters/U+6F22', {
        method: 'OPTIONS',
        headers: { 'access-control-request-headers': 'If-None-Match' },
      }),
      f.env,
      f.ctx,
    );
    expect(preflight.status).toBe(204);
    expect(preflight.headers.get('access-control-allow-origin')).toBe('*');
    expect(preflight.headers.get('access-control-allow-methods')).toContain('GET');
    expect(preflight.headers.get('access-control-allow-headers')).toContain('If-None-Match');
    expect(preflight.headers.get('access-control-expose-headers')).toBe('ETag, Retry-After');

    const post = await worker.fetch(req('/api/v1/characters/U+6F22', { method: 'POST' }), f.env, f.ctx);
    expect(post.status).toBe(405);
    expect(post.headers.get('access-control-allow-origin')).toBe('*');

    const paused = await worker.fetch(
      req('/api/v1/characters/U+6F22'),
      { ...f.env, API_PAUSED: '1' } as unknown as Env,
      f.ctx,
    );
    expect(paused.status).toBe(503);
    expect(paused.headers.get('retry-after')).toBe('300');
    expect(paused.headers.get('access-control-allow-origin')).toBe('*');
    expect(paused.headers.get('access-control-expose-headers')).toBe('ETag, Retry-After');

    const pausedHead = await worker.fetch(
      req('/api/v1/characters/U+6F22', { method: 'HEAD' }),
      { ...f.env, API_PAUSED: '1' } as unknown as Env,
      f.ctx,
    );
    expect(pausedHead.status).toBe(503);
    expect(await pausedHead.text()).toBe('');

    // Warm the cache first, then exhaust API_BUILDS: cached hit still succeeds, miss returns 429.
    const warm = await worker.fetch(req('/api/v1/characters/U+6F22'), f.env, f.ctx);
    expect(warm.status).toBe(200);
    f.setAllowBuilds(false);
    const cachedUnderLoad = await worker.fetch(req('/api/v1/characters/U+6F22'), f.env, f.ctx);
    expect(cachedUnderLoad.status).toBe(200);
    const missUnderLoad = await worker.fetch(req('/api/v1/characters/U+9FFF'), f.env, f.ctx);
    expect(missUnderLoad.status).toBe(429);
    expect(missUnderLoad.headers.get('access-control-allow-origin')).toBe('*');
    expect(missUnderLoad.headers.get('access-control-expose-headers')).toBe('ETag, Retry-After');
    expect(missUnderLoad.headers.get('retry-after')).toBe('60');

    // Exhaust API_ANON: even cached hits return 429 with CORS and Retry-After.
    f.setAllowAnon(false);
    const anonLimited = await worker.fetch(req('/api/v1/characters/U+6F22'), f.env, f.ctx);
    expect(anonLimited.status).toBe(429);
    expect(anonLimited.headers.get('access-control-allow-origin')).toBe('*');
    expect(anonLimited.headers.get('access-control-expose-headers')).toBe('ETag, Retry-After');
    expect(anonLimited.headers.get('retry-after')).toBe('60');

    // Site-wide request limiter 429 on /api/v1/* preserves API CORS headers and strips HEAD body.
    const strikes = new Map<string, any>();
    const siteEnv = {
      ...f.env,
      REQUESTS: { limit: async () => ({ success: false }) },
    } as unknown as Env;
    const siteStore = {
      read: async (k: string) => strikes.get(k) ?? null,
      write: async (k: string, v: any) => { strikes.set(k, v); },
    };
    const siteLimited = await limited(req('/api/v1/characters/U+6F22', { method: 'HEAD' }), siteEnv, siteStore);
    expect(siteLimited?.status).toBe(429);
    expect(siteLimited?.headers.get('access-control-allow-origin')).toBe('*');
    expect(siteLimited?.headers.get('access-control-expose-headers')).toBe('ETag, Retry-After');
    expect(siteLimited?.headers.get('retry-after')).toBeTruthy();
    expect(await siteLimited?.text()).toBe('');

    // Outer 500 error on /api/v1/* preserves API CORS headers and strips HEAD body.
    edge.clear();
    const brokenEnv = {
      ...f.env,
      CATALOGUE_LAG: '0',
      ATLAS: { prepare: () => { throw new Error('boom'); } },
    } as unknown as Env;
    f.setAllowAnon(true);
    const outerErr = await worker.fetch(req('/api/v1/characters/U+6F22', { method: 'HEAD' }), brokenEnv, f.ctx);
    expect(outerErr.status).toBe(500);
    expect(outerErr.headers.get('access-control-allow-origin')).toBe('*');
    expect(outerErr.headers.get('access-control-expose-headers')).toBe('ETag, Retry-After');
    expect(await outerErr.text()).toBe('');
  });

  it('skips pending box dimensions on redraws and filters stale-character corpus samples', async () => {
    const f = createFixture();
    // Crop with no published image_size + a pending redrawn box in `reviews` returns size: null,
    // while one with `image_size` keeps the published image dimensions.
    const pendingNoImg = cropId(9004, 0);
    const pendingWithImg = cropId(9004, 1);
    const relabelledCorpus = cropId(9004, 2);
    f.sqlite.exec(`
      INSERT INTO pages(id, key, book, rev) VALUES (9004, 'book-a:4', 1, 1);
      INSERT INTO graphemes(id, text, head) VALUES (904, '木', 904), (905, '林', 905);
      INSERT INTO crops(id, kind, book, char, family, style, state, quiz, category, production, year, shuffle, revision, cut, flags)
        VALUES
          (${pendingNoImg}, 0, 1, 904, 904, 4, 1, 1, 1, 1, 1750, 10, 1, 1, 0),
          (${pendingWithImg}, 0, 1, 904, 904, 4, 1, 1, 1, 1, 1750, 20, 1, 1, 0),
          (${relabelledCorpus}, 1, 1, 904, 904, 4, 1, 1, 1, 1, 1750, 30, 1, 1, 0);
      INSERT INTO reviews(crop, gen, at, char, state, style, quiz, mark, x, y, w, h)
        VALUES
          (${pendingNoImg}, 1, 1700000100, 904, 1, 4, 1, NULL, 1, 2, 120, 130),
          (${pendingWithImg}, 1, 1700000100, 904, 1, 4, 1, NULL, 1, 2, 120, 130);
      INSERT INTO form_glyphs(crop, family, cluster, decision, carried, form, issue, character, written_family)
        VALUES (${relabelledCorpus}, 'U+6728', NULL, 'd2', NULL, '林', NULL, '林', NULL);
    `);
    f.objects.set(
      'v3/reference/char/U+6728.json.gz',
      gzipSync(
        JSON.stringify({
          grapheme: 904,
          data: {
            code_point: 'U+6728',
            char: '木',
            name: 'CJK UNIFIED IDEOGRAPH-6728',
            script: 'han',
            readings: ['モク'],
            occurrence_count: 2,
            grapheme: { code_point: 'U+6728', char: '木', members: [{ code_point: 'U+6728', char: '木' }] },
            candidates: { glyphs: 1 },
          },
          detail: { visual_analysis: { status: 'not_analyzed', groups: [] } },
          variants: [],
          variant_families: {},
          derived: [],
          substitutions: [],
          writes: [],
          writers: [],
          ids: { 木: 904 },
        }),
      ),
    );
    f.objects.set(
      bundleKey(9004, 1),
      gzipSync(
        JSON.stringify({
          key: 'book-a:4',
          book: 1,
          rev: 1,
          page: { width: 1000, height: 1500 },
          crops: [
            {
              slot: 0,
              id: 'book-a:4:0',
              label: '木',
              image: `/atlas/media/${'c'.padStart(64, 'c')}.webp`,
              source: 'Test Book A',
            },
            {
              slot: 1,
              id: 'book-a:4:1',
              label: '木',
              image: `/atlas/media/${'d'.padStart(64, 'd')}.webp`,
              image_size: [48, 56],
              source: 'Test Book A',
            },
            {
              slot: 2,
              id: 'book-a:4:2',
              label: '木',
              image: `/atlas/media/${'e'.padStart(64, 'e')}.webp`,
              image_size: [50, 52],
              source: 'Test Book A',
            },
          ],
        }),
      ),
    );
    f.objects.set(
      `v3/pub/pub-test/counts/${904 % SHARDS}.json.gz`,
      gzipSync(
        JSON.stringify({
          pub: 'pub-test',
          chars: {
            '904': [
              [0, 4, 1, 1, 1750, null, 2],
              [1, 4, 1, 1, 1750, null, 1],
            ],
          },
          families: {},
        }),
      ),
    );

    const g0 = (await (await worker.fetch(req(`/api/v1/glyphs/${publicId(pendingNoImg)}`), f.env, f.ctx)).json()) as any;
    expect(g0.size).toBeNull();
    const g1 = (await (await worker.fetch(req(`/api/v1/glyphs/${publicId(pendingWithImg)}`), f.env, f.ctx)).json()) as any;
    expect(g1.size).toEqual([48, 56]);

    // Character samples for 木 exclude the corpus glyph relabelled to 林 via form_glyphs.
    const charRes = await worker.fetch(req('/api/v1/characters/U+6728'), f.env, f.ctx);
    expect(charRes.status).toBe(200);
    const charBody = (await charRes.json()) as any;
    expect(charBody.samples.map((s: any) => s.id)).toEqual([publicId(pendingNoImg), publicId(pendingWithImg)]);
  });

  it('includes field_provenance on GET /api/v1/glyphs/{id} without exposing actor or submission IDs', async () => {
    const f = createFixture();
    const id = cropId(9001, 0);
    f.sqlite.exec(`
      INSERT INTO model_versions(id, stage, version, artifact_sha256, created_at)
        VALUES (1, 'cutter', 'glyph-cutter-v2.1', '', 1000), (2, 'style', 'glyph-style-v3', '', 1000);
      INSERT INTO pipeline_runs(id, model_version, recipe_hash, code_commit, started_at)
        VALUES (10, 1, '', '', 1000), (20, 2, '', '', 1000);
      UPDATE crops SET bbox_run=10, style_run=20 WHERE id=${id};
      INSERT INTO crop_field_locks(crop, field, cut, revision, verified_value, actor, submission, at)
        VALUES (${id}, 1, 1, 1, '"漢"', 'secret-actor-id', 'secret-sub-id', 2000);
    `);

    const res = await worker.fetch(req(`/api/v1/glyphs/${publicId(id)}`), f.env, f.ctx);
    expect(res.status).toBe(200);
    const body = (await res.json()) as any;
    expect(body.field_provenance).toEqual({
      bbox: { status: 'machine_predicted', version: 'glyph-cutter-v2.1' },
      grapheme: { status: 'human_verified', version: 'legacy' },
      form: { status: 'machine_predicted', version: 'legacy' },
      style: { status: 'machine_predicted', version: 'glyph-style-v3' },
    });
    const raw = JSON.stringify(body);
    expect(raw).not.toContain('secret-actor-id');
    expect(raw).not.toContain('secret-sub-id');
  });
});
