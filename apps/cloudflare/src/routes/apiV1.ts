// Public read-only v1 API (`/api/v1/`): compact character hover cards and individual glyph records,
// designed for third-party embeds with strict caching and bounded miss work.
import { edgeCopy } from '../edgeCopy';
import { codeNames, cropOf, publicId } from '../atlas3';
import { FIELD, HUMAN_VERIFIED, LEGACY, MACHINE_PREDICTED, type VerificationStatus } from '../fieldLocks';
import { characterCounts, styleLookup, type FineStyle } from '../atlas3Gallery';
import { listingItems } from '../atlas3Listing';
import { publicationVersion } from '../atlas3Stamps';
import { Problem } from '../busy';
import { cropSource, idPath } from '../citation';
import { slugFromCodePoint } from '../urlSlug';
import { API_V1_CORS } from '../open';
import { addressKey } from '../reverse';
import { characterCard, finerFormCropsOf, type CharacterTools } from './character';

type Json = Record<string, any>;
type Limiter = { limit(options: { key: string }): Promise<{ success: boolean }> };
type SampleRow = { id: number; quiz: number };

export const API_V1_PREFIX = '/api/v1/';
export const API_V1_EDGE_SECONDS = 86400;
export const API_V1_BROWSER_SECONDS = 3600;
export const API_V1_NOT_FOUND_SECONDS = 600;
export const API_V1_PAUSED_RETRY = 300;
export const API_V1_LIMIT_RETRY = 60;
export const SAMPLE_LIMIT = 6;
export const STYLE_SAMPLE_SCAN = 24;
export const CORPUS_SAMPLE_SCAN = 12;
const MAX_KEY_CODE_POINTS = 32;
const SAMPLE_STYLES: readonly FineStyle[] = ['regular', 'running', 'cursive'];

const cp = (value: string) =>
  [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');

/** Whether the public v1 API is paused via the `API_PAUSED` secret (`wrangler secret put API_PAUSED`). */
export const apiPaused = (env: Env) =>
  (env as unknown as Record<string, string | undefined>).API_PAUSED === '1';

/** CORS preflight response for `/api/v1/*`. */
export const apiV1Preflight = () =>
  new Response(null, {
    status: 204,
    headers: {
      ...API_V1_CORS,
      'access-control-allow-methods': 'GET, HEAD, OPTIONS',
      'access-control-allow-headers': 'If-None-Match',
      'access-control-max-age': '86400',
    },
  });

export type Caller = { key: string; tier: 'anon' };

/** Resolve the caller identity and tier. Anonymous IP-keyed for v1; bearer API keys plug in here later. */
export function resolveCaller(request: Request): Caller {
  return { key: addressKey(request.headers.get('cf-connecting-ip')), tier: 'anon' };
}

function apiJson(value: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return Response.json(value, {
    status,
    headers: { 'cache-control': 'no-store', ...API_V1_CORS, ...headers },
  });
}

async function etagOf(body: string): Promise<string> {
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(body));
  const hex = [...new Uint8Array(digest).slice(0, 8)].map(b => b.toString(16).padStart(2, '0')).join('');
  return `"v1-${hex}"`;
}

function etagMatches(header: string | null, tag: string | null): boolean {
  if (!header || !tag) return false;
  if (header.trim() === '*') return true;
  const bare = tag.replace(/^W\//, '');
  return header.split(',').some(part => part.trim().replace(/^W\//, '') === bare);
}

function respond(request: Request, response: Response): Response {
  const etag = response.headers.get('etag');
  if (response.status === 200 && etagMatches(request.headers.get('if-none-match'), etag)) {
    const headers = new Headers(response.headers);
    headers.delete('content-length');
    return new Response(null, { status: 304, headers });
  }
  if (request.method === 'HEAD') {
    return new Response(null, { status: response.status, headers: response.headers });
  }
  return response;
}

function sizeTuple(value: unknown): [number, number] | null {
  if (Array.isArray(value) && value.length === 2
    && Number.isFinite(value[0]) && Number.isFinite(value[1])
    && value[0] > 0 && value[1] > 0) {
    return [value[0], value[1]];
  }
  return null;
}

function cropSize(item: Json): [number, number] | null {
  const published = sizeTuple(item.image_size) ?? sizeTuple(item.size);
  if (published) return published;
  if (item.box_pending) return null;
  const box = item.crop_box ?? item.box;
  if (box && typeof box === 'object' && Number.isFinite(box.w) && Number.isFinite(box.h) && box.w > 0 && box.h > 0) {
    return [box.w, box.h];
  }
  if (Number.isFinite(item.width) && Number.isFinite(item.height) && item.width > 0 && item.height > 0) {
    return [item.width, item.height];
  }
  if (Number.isFinite(item.w) && Number.isFinite(item.h) && item.w > 0 && item.h > 0) {
    return [item.w, item.h];
  }
  return null;
}

function projectSample(item: Json, origin: string) {
  return {
    id: String(item.id),
    image: item.image ? new URL(String(item.image), origin).href : null,
    size: cropSize(item),
    style: item.style ?? null,
    state: item.state ?? null,
    year: item.year ?? null,
    origin: item.origin === 'corpus' ? 'corpus' : 'local',
    url: `${origin}/crop/${idPath(String(item.id))}`,
    source: cropSource(item),
  };
}

function decodeSegment(raw: string): string | null {
  try {
    return decodeURIComponent(raw);
  } catch {
    return null;
  }
}

async function checkLimit(limiter: Limiter | undefined, key: string): Promise<boolean> {
  if (!limiter) return true;
  const { success } = await limiter.limit({ key });
  return success;
}

function defaultCache(): Cache | null {
  return typeof caches !== 'undefined' ? (caches as unknown as { default?: Cache }).default ?? null : null;
}

/** Bounded covering-index query on `crop_char` for one or more style codes. Filters `quiz=1` in JS so
 *  withheld-heavy ranges never scan past the row limit. */
export function styleSampleQuery(styleCodes: readonly number[]): string {
  if (styleCodes.length === 1) {
    return 'SELECT id,quiz FROM crops INDEXED BY crop_char WHERE char=? AND kind=0 AND kind<2 AND style=? ORDER BY shuffle,id LIMIT ?';
  }
  return `SELECT id,quiz FROM crops INDEXED BY crop_char WHERE char=? AND kind=0 AND kind<2 AND style IN (${styleCodes.map(() => '?').join(',')}) ORDER BY style,shuffle,id LIMIT ?`;
}

/** Bounded covering-index query on `crop_char` across all styles of a character's collection crops. */
export const collectionSampleQuery = () =>
  'SELECT id,quiz FROM crops INDEXED BY crop_char WHERE char=? AND kind=0 AND kind<2 ORDER BY style,shuffle,id LIMIT ?';

/** Bounded covering-index query on `crop_char` for a character's corpus glyphs. */
export const corpusSampleQuery = () =>
  'SELECT id FROM crops INDEXED BY crop_char WHERE char=? AND kind=1 AND kind<2 ORDER BY style,shuffle,id LIMIT ?';

async function selectCharacterSamples(
  env: Env,
  charId: number | null,
  expectedChar: string,
  ctx?: ExecutionContext,
): Promise<{ collectionCount: number; corpusCount: number; items: Json[] }> {
  if (charId === null) return { collectionCount: 0, corpusCount: 0, items: [] };

  const [counts, lookup, finer] = await Promise.all([
    characterCounts(env, [charId]),
    codeNames(env).then(styleLookup),
    finerFormCropsOf(env, charId, expectedChar),
  ]);
  const cells = counts.get(charId) ?? [];
  const excluded = new Set(finer.map(row => row.id));

  let collectionCount = 0;
  let eligibleTotal = 0;
  let corpusCount = 0;
  const eligibleByStyle = new Map<FineStyle, number>();
  for (const cell of cells) {
    if (cell.kind === 0) {
      collectionCount += cell.n;
      if (cell.quiz !== 0) {
        eligibleTotal += cell.n;
        const fine = lookup.nameOf(cell.style);
        eligibleByStyle.set(fine, (eligibleByStyle.get(fine) ?? 0) + cell.n);
      }
    } else if (cell.kind === 1) {
      corpusCount += cell.n;
    }
  }
  for (const row of finer) {
    if (row.kind === 0) {
      collectionCount = Math.max(0, collectionCount - 1);
      if (row.quiz !== 0) {
        eligibleTotal = Math.max(0, eligibleTotal - 1);
        const fine = lookup.nameOf(row.style);
        eligibleByStyle.set(fine, Math.max(0, (eligibleByStyle.get(fine) ?? 0) - 1));
      }
    } else if (row.kind === 1) {
      corpusCount = Math.max(0, corpusCount - 1);
    }
  }

  const pickedIds: number[] = [];
  const seen = new Set<number>();
  const take = (rows: readonly { id: number; quiz?: number }[], limit: number, requireEligible: boolean) => {
    let added = 0;
    for (const row of rows) {
      if (pickedIds.length >= SAMPLE_LIMIT || added >= limit) break;
      if (requireEligible && row.quiz === 0) continue;
      if (excluded.has(row.id) || seen.has(row.id)) continue;
      seen.add(row.id);
      pickedIds.push(row.id);
      added++;
    }
  };

  // Query only preferred styles that have non-withheld collection crops, in one D1 batch.
  const styleStatements: D1PreparedStatement[] = [];
  for (const style of SAMPLE_STYLES) {
    if ((eligibleByStyle.get(style) ?? 0) <= 0) continue;
    const codes = lookup.codesOf([style]);
    if (!codes.length) continue;
    styleStatements.push(
      env.ATLAS.prepare(styleSampleQuery(codes)).bind(charId, ...codes, STYLE_SAMPLE_SCAN),
    );
  }
  if (styleStatements.length) {
    const results = (await env.ATLAS.batch(styleStatements)) as D1Result<SampleRow>[];
    for (const res of results) take(res.results ?? [], 2, true);
  }

  // Top up from remaining collection styles if fewer than SAMPLE_LIMIT eligible samples were found.
  if (pickedIds.length < SAMPLE_LIMIT && eligibleTotal > pickedIds.length) {
    const extra = await env.ATLAS.prepare(collectionSampleQuery())
      .bind(charId, STYLE_SAMPLE_SCAN)
      .all<SampleRow>();
    take(extra.results ?? [], SAMPLE_LIMIT - pickedIds.length, true);
  }

  // Top up from corpus glyphs if still below SAMPLE_LIMIT.
  if (pickedIds.length < SAMPLE_LIMIT && corpusCount > 0) {
    const corpus = await env.ATLAS.prepare(corpusSampleQuery())
      .bind(charId, CORPUS_SAMPLE_SCAN)
      .all<{ id: number }>();
    take(corpus.results ?? [], SAMPLE_LIMIT - pickedIds.length, false);
  }

  const hydrated = pickedIds.length ? await listingItems(env, pickedIds, { ctx }) : [];
  const items = hydrated.filter(item => {
    if (item.withheld && item.origin !== 'corpus') return false;
    const effective = item.written_character ?? item.char ?? item.label;
    return effective === expectedChar;
  });
  return { collectionCount, corpusCount, items };
}

async function handleCharacter(
  env: Env,
  request: Request,
  url: URL,
  raw: string,
  tools: CharacterTools,
  ctx?: ExecutionContext,
): Promise<Response> {
  const decoded = decodeSegment(raw);
  if (!decoded) return respond(request, apiJson({ detail: 'Invalid character key.', code: 'invalid_key' }, 400));
  let text: string;
  try {
    text = tools.literal(decoded);
  } catch (error) {
    if (error instanceof Problem) return respond(request, apiJson({ detail: error.message, code: 'invalid_key' }, 400));
    throw error;
  }
  const points = [...text];
  if (!points.length || points.length > MAX_KEY_CODE_POINTS || /[\p{Cc}\p{Cs}]/u.test(text)) {
    return respond(request, apiJson({ detail: 'Invalid character key.', code: 'invalid_key' }, 400));
  }

  const canonicalCodePoint = cp(text);
  const pub = await publicationVersion(env);
  const cache = defaultCache();
  const cacheKey = new Request(
    `${url.origin}/_api/v1/characters/${encodeURIComponent(canonicalCodePoint)}?pub=${encodeURIComponent(pub)}`,
  );
  const cached = cache ? await cache.match(cacheKey) : undefined;
  if (cached) return respond(request, cached);

  const builds = (env as unknown as { API_BUILDS?: Limiter }).API_BUILDS;
  if (!(await checkLimit(builds, 'global'))) {
    return respond(
      request,
      apiJson(
        { detail: 'The public API is busy building uncached entries. Try again shortly.', code: 'rate_limited' },
        429,
        { 'retry-after': String(API_V1_LIMIT_RETRY) },
      ),
    );
  }

  let card;
  try {
    card = await characterCard(env, text, tools, ctx);
  } catch (error) {
    if (error instanceof Problem && error.status === 404) {
      const missing = apiJson(
        { detail: 'Character not found.', code: 'not_found' },
        404,
        { 'cache-control': `public, max-age=${API_V1_NOT_FOUND_SECONDS}` },
      );
      if (cache && ctx) ctx.waitUntil(cache.put(cacheKey, edgeCopy(missing)));
      else if (cache) await cache.put(cacheKey, edgeCopy(missing));
      return respond(request, missing);
    }
    throw error;
  }

  const data = card.data;
  const charId = card.object && Object.hasOwn(card.object.ids, data.char) ? card.object.ids[data.char] : null;
  const { collectionCount, corpusCount, items } = await selectCharacterSamples(env, charId, String(data.char), ctx);
  const samples = items.map(item => projectSample(item, url.origin));

  const codePoint = String(data.code_point ?? canonicalCodePoint);
  const payload = {
    schema_version: 1,
    publication: pub,
    char: data.char,
    code_point: codePoint,
    name: data.name ?? null,
    script: data.script ?? null,
    readings: Array.isArray(data.readings) ? data.readings : [],
    grapheme: data.grapheme
      ? {
          char: data.grapheme.char,
          code_point: data.grapheme.code_point,
          members: Array.isArray(data.grapheme.members)
            ? data.grapheme.members.map((m: Json) => ({ char: m.char, code_point: m.code_point }))
            : [],
        }
      : null,
    count: collectionCount,
    corpus_count: corpusCount,
    url: `${url.origin}/form/${slugFromCodePoint(codePoint)}`,
    samples,
  };

  const body = JSON.stringify(payload);
  const etag = await etagOf(body);
  const response = new Response(body, {
    status: 200,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      'cache-control': `public, max-age=${API_V1_BROWSER_SECONDS}, s-maxage=${API_V1_EDGE_SECONDS}`,
      etag,
      ...API_V1_CORS,
    },
  });
  if (cache && ctx) ctx.waitUntil(cache.put(cacheKey, edgeCopy(response)));
  else if (cache) await cache.put(cacheKey, edgeCopy(response));
  return respond(request, response);
}

type FieldProvenanceEntry = { status: VerificationStatus; version: string };
type FieldProvenance = {
  bbox: FieldProvenanceEntry;
  grapheme: FieldProvenanceEntry;
  form: FieldProvenanceEntry;
  style: FieldProvenanceEntry;
};

async function fieldProvenanceOf(env: Env, id: number): Promise<FieldProvenance> {
  const defaultEntry = (): FieldProvenanceEntry => ({ status: MACHINE_PREDICTED, version: LEGACY });
  const out: FieldProvenance = {
    bbox: defaultEntry(), grapheme: defaultEntry(), form: defaultEntry(), style: defaultEntry(),
  };
  try {
    const [runs, locks] = await env.ATLAS.batch([
      env.ATLAS.prepare(`SELECT vb.version AS bbox_version, vg.version AS grapheme_version,
          vf.version AS form_version, vs.version AS style_version
        FROM crops c
        LEFT JOIN pipeline_runs rb ON rb.id=c.bbox_run
        LEFT JOIN model_versions vb ON vb.id=rb.model_version
        LEFT JOIN pipeline_runs rg ON rg.id=c.grapheme_run
        LEFT JOIN model_versions vg ON vg.id=rg.model_version
        LEFT JOIN pipeline_runs rf ON rf.id=c.form_run
        LEFT JOIN model_versions vf ON vf.id=rf.model_version
        LEFT JOIN pipeline_runs rs ON rs.id=c.style_run
        LEFT JOIN model_versions vs ON vs.id=rs.model_version
        WHERE c.id=?`).bind(id),
      env.ATLAS.prepare('SELECT field FROM crop_field_locks WHERE crop=?').bind(id),
    ]);
    const row = (runs.results as {
      bbox_version: string | null; grapheme_version: string | null;
      form_version: string | null; style_version: string | null;
    }[])[0];
    if (row) {
      out.bbox.version = row.bbox_version || LEGACY;
      out.grapheme.version = row.grapheme_version || LEGACY;
      out.form.version = row.form_version || LEGACY;
      out.style.version = row.style_version || LEGACY;
    }
    for (const lock of locks.results as { field: number }[]) {
      if (lock.field === FIELD.bbox) out.bbox.status = HUMAN_VERIFIED;
      else if (lock.field === FIELD.grapheme) out.grapheme.status = HUMAN_VERIFIED;
      else if (lock.field === FIELD.form) out.form.status = HUMAN_VERIFIED;
      else if (lock.field === FIELD.style) out.style.status = HUMAN_VERIFIED;
    }
  } catch (error) {
    if (!/no such (table|column)/i.test(String(error))) throw error;
  }
  return out;
}

async function handleGlyph(
  env: Env,
  request: Request,
  url: URL,
  raw: string,
  ctx?: ExecutionContext,
): Promise<Response> {
  const decoded = decodeSegment(raw);
  const id = decoded ? cropOf(decoded) : null;
  if (id === null) return respond(request, apiJson({ detail: 'Invalid glyph ID.', code: 'invalid_id' }, 400));

  const canonicalId = publicId(id);
  const pub = await publicationVersion(env);
  const cache = defaultCache();
  const cacheKey = new Request(
    `${url.origin}/_api/v1/glyphs/${canonicalId}?pub=${encodeURIComponent(pub)}`,
  );
  const cached = cache ? await cache.match(cacheKey) : undefined;
  if (cached) return respond(request, cached);

  const builds = (env as unknown as { API_BUILDS?: Limiter }).API_BUILDS;
  if (!(await checkLimit(builds, 'global'))) {
    return respond(
      request,
      apiJson(
        { detail: 'The public API is busy building uncached entries. Try again shortly.', code: 'rate_limited' },
        429,
        { 'retry-after': String(API_V1_LIMIT_RETRY) },
      ),
    );
  }

  const [item] = await listingItems(env, [id], { ctx });
  if (!item) {
    const missing = apiJson(
      { detail: 'Glyph not found.', code: 'not_found' },
      404,
      { 'cache-control': `public, max-age=${API_V1_NOT_FOUND_SECONDS}` },
    );
    if (cache && ctx) ctx.waitUntil(cache.put(cacheKey, edgeCopy(missing)));
    else if (cache) await cache.put(cacheKey, edgeCopy(missing));
    return respond(request, missing);
  }

  const field_provenance = await fieldProvenanceOf(env, id);

  const payload = {
    schema_version: 1,
    publication: pub,
    id: String(item.id),
    label: item.label ? String(item.label) : null,
    origin: item.origin === 'corpus' ? 'corpus' : 'local',
    style: item.style ?? null,
    state: item.state ?? null,
    year: item.year ?? null,
    withheld: Boolean(item.withheld),
    image: item.image ? new URL(String(item.image), url.origin).href : null,
    size: cropSize(item),
    url: `${url.origin}/crop/${idPath(String(item.id))}`,
    source: cropSource(item),
    field_provenance,
  };

  const body = JSON.stringify(payload);
  const etag = await etagOf(body);
  const response = new Response(body, {
    status: 200,
    headers: {
      'content-type': 'application/json; charset=utf-8',
      'cache-control': `public, max-age=${API_V1_BROWSER_SECONDS}, s-maxage=${API_V1_EDGE_SECONDS}`,
      etag,
      ...API_V1_CORS,
    },
  });
  if (cache && ctx) ctx.waitUntil(cache.put(cacheKey, edgeCopy(response)));
  else if (cache) await cache.put(cacheKey, edgeCopy(response));
  return respond(request, response);
}

/** Handle `/api/v1/*` requests, or return null for any other path. */
export async function apiV1Route(
  env: Env,
  request: Request,
  url: URL,
  tools: CharacterTools,
  ctx?: ExecutionContext,
): Promise<Response | null> {
  const path = url.pathname;
  if (!path.startsWith(API_V1_PREFIX)) return null;
  if (request.method === 'OPTIONS') return apiV1Preflight();
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return apiJson({ detail: 'Method not allowed.', code: 'method_not_allowed' }, 405, { allow: 'GET, HEAD, OPTIONS' });
  }
  if (apiPaused(env)) {
    return respond(
      request,
      apiJson(
        { error: 'paused', detail: 'The public API is temporarily paused. Try again later.' },
        503,
        { 'retry-after': String(API_V1_PAUSED_RETRY) },
      ),
    );
  }

  const caller = resolveCaller(request);
  const anon = (env as unknown as { API_ANON?: Limiter }).API_ANON;
  if (!(await checkLimit(anon, caller.key))) {
    return respond(
      request,
      apiJson(
        { detail: 'Too many API requests from this address. Try again in a minute.', code: 'rate_limited' },
        429,
        { 'retry-after': String(API_V1_LIMIT_RETRY) },
      ),
    );
  }

  const character = path.match(/^\/api\/v1\/characters\/([^/]+)$/);
  if (character) return await handleCharacter(env, request, url, character[1], tools, ctx);
  const glyph = path.match(/^\/api\/v1\/glyphs\/([^/]+)$/);
  if (glyph) return await handleGlyph(env, request, url, glyph[1], ctx);
  return respond(request, apiJson({ detail: 'Unknown endpoint.', code: 'not_found' }, 404));
}
