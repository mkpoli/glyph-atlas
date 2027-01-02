// Dynamic 1200x630 Open Graph PNG card routes (`/og/v1/...`), cached at the Cloudflare edge.
// Every route reads real crop/page media directly from R2 (`MEDIA`) and keeps D1 queries strictly
// indexed and bounded (`LIMIT`).
import { edgeCopy } from '../edgeCopy';
import { listingItems } from '../atlas3Listing';
import { bookCounts } from '../atlas3Answers';
import { corpusBookPages } from '../corpusPages';
import { axisOf } from '../dating';
import { type FormTools } from '../forms';
import { extractMediaKey, mediaToDataUri, renderOgPng, type OgCardSpec, type OgTile } from '../ogRenderer';
import { characterCard, chronology, corpusOccurrences, occurrences, type CharacterTools } from './character';
import { cropRoute } from './crop';
import { formsRoute } from './forms';
import { structurePage } from './structure';

type Json = Record<string, any>;

const OG_CACHE_SECONDS = 86400;
const NOT_FOUND_SECONDS = 300;
const withdrawn = (key: string) => key === 'longkan-nlk' || key.startsWith('longkan-nlk:');

const formatCount = (n: number) => n.toLocaleString('en-US');

const yearLabel = (dating: Json | null | undefined): string | null => {
  const axis = dating?.witness ?? dating?.composed ?? null;
  if (!axis) return null;
  if (axis.label) return String(axis.label);
  if (axis.text) return String(axis.text);
  if (typeof axis.start === 'number' && typeof axis.end === 'number' && axis.start !== axis.end) {
    return `${axis.start}–${axis.end}`;
  }
  if (typeof axis.start === 'number') return String(axis.start);
  return null;
};

const codePointLabel = (char: string | null | undefined): string => {
  if (!char) return '';
  const cps = [...char].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0'));
  return cps.length <= 2 ? cps.join(' ') : '';
};

const shortSource = (item: Json): string => {
  const src = typeof item.source === 'string' ? item.source : item.source?.title ?? '';
  const yr = item.year ?? item.dating?.witness?.start ?? item.dating?.composed?.start ?? null;
  if (yr && src) return `${yr} · ${src}`;
  if (yr) return String(yr);
  return src;
};

function pngResponse(png: Uint8Array, method: string): Response {
  return new Response(method === 'HEAD' ? null : png as BodyInit, {
    status: 200,
    headers: {
      'content-type': 'image/png',
      'content-length': String(png.byteLength),
      'cache-control': `public, max-age=${OG_CACHE_SECONDS}, s-maxage=${OG_CACHE_SECONDS}`,
      'x-content-type-options': 'nosniff',
    },
  });
}

function notFoundResponse(): Response {
  return new Response('Not found', {
    status: 404,
    headers: {
      'content-type': 'text/plain; charset=utf-8',
      'cache-control': `public, max-age=${NOT_FOUND_SECONDS}`,
    },
  });
}

/** Pick up to `limit` distinct crop items with proxyable images and convert them to OG tiles. */
async function itemsToTiles(
  env: Env,
  items: Json[],
  limit: number,
  maxDim: number,
  ctx?: ExecutionContext,
  tileMapper?: (item: Json, index: number, dataUri: string) => OgTile,
): Promise<OgTile[]> {
  const candidates = items.filter(item => item?.image && item.proxyable !== false).slice(0, limit);
  const uris = await Promise.all(candidates.map(item => mediaToDataUri(env, item.image, maxDim, ctx)));
  const tiles: OgTile[] = [];
  for (let i = 0; i < candidates.length; i++) {
    const uri = uris[i];
    if (!uri) continue;
    const item = candidates[i];
    if (tileMapper) {
      tiles.push(tileMapper(item, tiles.length, uri));
    } else {
      const char = item.written_character ?? item.label ?? '';
      tiles.push({
        label: char && char !== '〓' ? char : undefined,
        meta: shortSource(item) || codePointLabel(char) || undefined,
        dataUri: uri,
      });
    }
  }
  return tiles;
}

/** Sample up to 9 real crops for a book using the `crop_book_style` covering index (`LIMIT 24`). */
export const bookSampleCropsQuery = () =>
  `SELECT id, char FROM crops INDEXED BY crop_book_style
   WHERE book = ?1 AND kind < 2
     AND (CASE WHEN style BETWEEN 0 AND 1 THEN 0 WHEN style BETWEEN 2 AND 3 THEN 1 ELSE 2 END) IN (2, 1, 0)
   LIMIT 24`;

async function buildBookSpec(env: Env, key: string, lang: string | undefined, ctx: ExecutionContext): Promise<OgCardSpec | null> {
  if (!key || withdrawn(key)) return null;
  const book = await env.ATLAS.prepare('SELECT id,key,title FROM books WHERE key=?').bind(key).first<{ id: number; key: string; title: string | null }>();
  if (!book) return null;

  const [[sampleRows, dateRows], catalogData] = await Promise.all([
    env.ATLAS.batch([
      env.ATLAS.prepare(bookSampleCropsQuery()).bind(book.id),
      env.ATLAS.prepare('SELECT axis,kind,start,end,precision,qualifier,uncertain,text,label,status,calendar,conversion,source FROM book_dates WHERE book=?').bind(book.id),
    ]),
    bookCounts(env).catch(() => null),
  ]);

  const dating: Json = {};
  for (const row of dateRows.results as Json[]) dating[row.axis] = axisOf(row);

  // Prefer distinct characters among the sampled rows so the 3x3 specimen grid shows variety.
  const rows = sampleRows.results as { id: number; char: number | null }[];
  const pickedIds: number[] = [];
  const seenChars = new Set<number>();
  const overflow: number[] = [];
  for (const r of rows) {
    if (pickedIds.length >= 9) break;
    if (r.char !== null && !seenChars.has(r.char)) {
      seenChars.add(r.char);
      pickedIds.push(r.id);
    } else {
      overflow.push(r.id);
    }
  }
  for (const id of overflow) {
    if (pickedIds.length >= 9) break;
    pickedIds.push(id);
  }

  let tiles: OgTile[] = [];
  if (pickedIds.length) {
    const hydrated = await listingItems(env, pickedIds, { ctx });
    tiles = await itemsToTiles(env, hydrated, 9, 180, ctx, (item, _idx, dataUri) => {
      const char = item.written_character ?? item.label ?? '';
      const validChar = char && char !== '〓' ? char : '';
      return {
        label: validChar || undefined,
        meta: codePointLabel(validChar) || item.id || undefined,
        dataUri,
      };
    });
  }

  // Fallback for books without crop rows: show the first scanned page from corpus pages.
  if (!tiles.length) {
    const corpus = await corpusBookPages(env, book.key, ctx).catch(() => null);
    const firstPage = corpus?.pages?.[0];
    if (firstPage?.photo) {
      const uri = await mediaToDataUri(env, firstPage.photo, 480, ctx);
      if (uri) tiles = [{ meta: firstPage.id, dataUri: uri }];
    }
  }

  const catalogEntry = catalogData?.catalog?.find(item => item.id === book.key) ?? null;
  const countPair = catalogData?.books?.get(book.id);
  const pageCount = catalogEntry?.page_count ?? null;
  const cropCount = catalogEntry?.box_count ?? (countPair ? countPair[0] + countPair[1] : null);
  const dateText = yearLabel(dating);

  const badges: string[] = [];
  if (dateText) badges.push(dateText);
  if (typeof pageCount === 'number' && pageCount > 0) badges.push(`${formatCount(pageCount)} pages`);
  if (typeof cropCount === 'number' && cropCount > 0) badges.push(`${formatCount(cropCount)} crops`);

  return {
    lang,
    eyebrow: `glyphatlas.org/books/${book.key}`,
    title: book.title || book.key,
    subtitle: [dateText, typeof cropCount === 'number' && cropCount > 0 ? `${formatCount(cropCount)} character crops` : null]
      .filter(Boolean).join(' · ') || 'Historical manuscript & book specimens',
    badges,
    layout: tiles.length > 1 ? 'grid-3x3' : 'hero-single',
    tiles,
  };
}

async function buildPageSpec(env: Env, url: URL, pageId: string, lang: string | undefined, ctx: ExecutionContext): Promise<OgCardSpec | null> {
  const res = await cropRoute(env, ctx, new URL('/atlas/pages/' + encodeURIComponent(pageId), url.origin));
  if (!res || !res.ok) return null;
  const record = await res.json<Json>();
  const uri = record?.image_url ? await mediaToDataUri(env, record.image_url, 500, ctx) : null;
  const pageNum = typeof record.seq === 'number' ? `Page ${record.seq + 1}` : null;
  const unitList = Array.isArray(record.units) ? record.units : (Array.isArray(record.boxes) ? record.boxes : []);
  const units = unitList.length;
  const badges = [pageNum, units > 0 ? `${formatCount(units)} crops` : null].filter(Boolean) as string[];
  return {
    lang,
    eyebrow: `glyphatlas.org/pages/${pageId}`,
    title: record.document_title || pageId,
    subtitle: [pageNum, record.holder ?? null].filter(Boolean).join(' · ') || undefined,
    badges,
    layout: 'hero-single',
    tiles: uri ? [{ meta: [pageNum, units > 0 ? `${formatCount(units)} cuts` : null].filter(Boolean).join(' · '), dataUri: uri }] : [],
  };
}

async function buildCharacterSpec(
  env: Env,
  code: string,
  scope: 'character' | 'grapheme',
  lang: string | undefined,
  tools: CharacterTools,
  ctx: ExecutionContext,
): Promise<OgCardSpec | null> {
  const card = await characterCard(env, code, tools, ctx);
  const occ = await occurrences(env, card, new URLSearchParams({ scope, limit: '12' }), ctx);
  const items: Json[] = [...(occ.items ?? [])];
  if (items.length < 9) {
    const corp = await corpusOccurrences(env, card, new URLSearchParams({ scope, limit: String(12 - items.length) }), ctx).catch(() => null);
    if (corp?.items?.length) items.push(...corp.items);
  }
  const tiles = await itemsToTiles(env, items, 9, 180, ctx);
  const char = card.data.char || code;
  const cp = card.data.code_point || codePointLabel(char);
  const total = (occ.total ?? 0) + (card.data.corpus_count ?? 0);
  const badges: string[] = [];
  if (cp) badges.push(cp);
  if (total > 0) badges.push(`${formatCount(total)} crops`);
  badges.push(scope === 'grapheme' ? 'Grapheme' : 'Character');

  return {
    lang,
    eyebrow: `glyphatlas.org/${scope}/${cp || char}`,
    title: cp && char !== cp ? `${char} (${cp})` : char,
    subtitle: scope === 'grapheme'
      ? `Historical forms and crops of ${char} across manuscripts and printed books`
      : `Attested crops of ${char} across historical manuscripts and printed books`,
    badges,
    layout: 'grid-3x3',
    tiles,
  };
}

async function buildChronologySpec(
  env: Env,
  url: URL,
  code: string,
  lang: string | undefined,
  tools: CharacterTools,
  ctx: ExecutionContext,
): Promise<OgCardSpec | null> {
  const card = await characterCard(env, code, tools, ctx);
  const axisUrl = new URL('/layers/chronology', url.origin);
  axisUrl.searchParams.set('code_point', card.data.code_point || code);
  axisUrl.searchParams.set('limit', '40');
  const data = await chronology(env, ctx, axisUrl, tools);
  const buckets: Json[] = (Array.isArray(data?.buckets) ? data.buckets : [])
    .map((b: Json) => ({
      ...b,
      _hosted: (Array.isArray(b.items) ? b.items : []).find((it: Json) => it?.proxyable !== false && extractMediaKey(it?.image) !== null),
    }))
    .filter((b: Json) => Boolean(b._hosted));

  // Pick up to 4 buckets spread evenly across time.
  const chosen: { decade: number; item: Json }[] = [];
  if (buckets.length <= 4) {
    for (const b of buckets) chosen.push({ decade: b.decade, item: b._hosted });
  } else {
    const idxs = [0, Math.floor(buckets.length / 3), Math.floor((2 * buckets.length) / 3), buckets.length - 1];
    const used = new Set<number>();
    for (const idx of idxs) {
      if (used.has(idx)) continue;
      used.add(idx);
      chosen.push({ decade: buckets[idx].decade, item: buckets[idx]._hosted });
    }
  }

  const tiles = await itemsToTiles(
    env,
    chosen.map(c => ({ ...c.item, _decade: c.decade })),
    4,
    220,
    ctx,
    (item, idx, dataUri) => ({
      label: `${item._decade}s`,
      meta: shortSource(item) || card.data.code_point || undefined,
      dataUri,
      featured: idx === Math.min(2, chosen.length - 1),
    }),
  );

  const char = card.data.char || code;
  const cp = card.data.code_point || codePointLabel(char);
  const span = buckets.length >= 2 ? `${buckets[0].decade}–${buckets.at(-1)!.decade + 9}` : (buckets.length === 1 ? `${buckets[0].decade}s` : null);
  const datedCount = buckets.reduce((sum, b) => sum + (typeof b.count === 'number' ? b.count : (b.items?.length ?? 0)), 0);
  const badges = [cp, span, datedCount > 0 ? `${formatCount(datedCount)} dated` : null].filter(Boolean) as string[];

  return {
    lang,
    eyebrow: `glyphatlas.org/chronology/${cp || char}`,
    title: `${char} · Chronology`,
    subtitle: `Dated crops of ${char} placed along a historical time axis`,
    badges,
    layout: 'timeline-4',
    tiles,
  };
}

async function buildCropSpec(env: Env, url: URL, cropId: string, lang: string | undefined, ctx: ExecutionContext): Promise<OgCardSpec | null> {
  const res = await cropRoute(env, ctx, new URL('/atlas/crops/' + encodeURIComponent(cropId), url.origin));
  if (!res || !res.ok) return null;
  const record = await res.json<Json>();
  const uri = record?.image && record.proxyable !== false
    ? await mediaToDataUri(env, record.image, 440, ctx)
    : null;
  const char = record.identity_status === 'unassigned' ? null : (record.written_character ?? record.label) || null;
  const source = typeof record.source === 'string' ? record.source : record.source?.title ?? null;
  const holder = record.holder ?? (typeof record.source === 'object' ? record.source?.holder : null) ?? null;
  const licence = record.licence && record.licence !== 'unknown' ? record.licence : null;
  const dateText = yearLabel(record.dating);

  const title = char ? (source ? `${char} · ${source}` : char) : (source || `Crop ${cropId}`);
  const badges = [
    char ? codePointLabel(char) : null,
    dateText,
    licence,
  ].filter(Boolean) as string[];

  return {
    lang,
    eyebrow: `glyphatlas.org/crop/${record.id ?? cropId}`,
    title,
    subtitle: [holder, source && char ? source : null].filter(Boolean).join(' · ') || undefined,
    badges,
    layout: 'hero-single',
    tiles: uri ? [{ meta: [char, dateText, record.id ?? cropId].filter(Boolean).join(' · '), dataUri: uri }] : [],
  };
}

async function buildStructureSpec(
  env: Env,
  url: URL,
  id: string,
  lang: string | undefined,
  tools: CharacterTools,
  ctx: ExecutionContext,
): Promise<OgCardSpec | null> {
  const grapheme = url.searchParams.get('grapheme');
  const found = await structurePage(env, ctx, url, id, grapheme, tools);
  const tiles = await itemsToTiles(env, found.items ?? [], 9, 180, ctx);
  const badges = [
    found.grapheme?.code_point ?? null,
    typeof found.count === 'number' ? `${formatCount(found.count)} crops` : null,
    'Structure',
  ].filter(Boolean) as string[];
  return {
    lang,
    eyebrow: `glyphatlas.org/structure/${id}`,
    title: found.label || id,
    subtitle: `Crops sharing the structure ${found.label || id}`,
    badges,
    layout: 'grid-3x3',
    tiles,
  };
}

async function buildFormsFamilySpec(
  env: Env,
  url: URL,
  family: string,
  lang: string | undefined,
  formTools: FormTools,
  ctx: ExecutionContext,
): Promise<OgCardSpec | null> {
  const targetPath = '/atlas/forms/' + encodeURIComponent(family);
  const result = await formsRoute(env, new Request(new URL(targetPath, url.origin)), targetPath, new URLSearchParams(), formTools, ctx, null);
  if (!result) return null;
  const data: Json | null = result instanceof Response ? (result.ok ? await result.json<Json>() : null) : result;
  if (!data) return null;

  // Gather representative crops across clusters (up to 9).
  const items: Json[] = [];
  for (const cluster of data.clusters ?? []) {
    for (const member of (cluster.members ?? cluster.items ?? []).slice(0, 2)) {
      if (member?.image) items.push(member);
      if (items.length >= 9) break;
    }
    if (items.length >= 9) break;
  }
  const tiles = await itemsToTiles(env, items, 9, 180, ctx);
  const char = data.char || family;
  const cp = data.code_point || family;
  const badges = [
    cp,
    typeof data.clusters?.length === 'number' ? `${data.clusters.length} forms` : null,
    typeof data.count === 'number' ? `${formatCount(data.count)} crops` : null,
  ].filter(Boolean) as string[];

  return {
    lang,
    eyebrow: `glyphatlas.org/forms/${cp}`,
    title: `${char} · Forms`,
    subtitle: `Variant form clusters of ${char} (${cp})`,
    badges,
    layout: 'grid-3x3',
    tiles,
  };
}

async function buildFormSpec(
  env: Env,
  url: URL,
  id: string,
  lang: string | undefined,
  formTools: FormTools,
  ctx: ExecutionContext,
): Promise<OgCardSpec | null> {
  const targetPath = '/atlas/forms/glyphs/' + encodeURIComponent(id);
  const result = await formsRoute(env, new Request(new URL(targetPath, url.origin)), targetPath, new URLSearchParams(), formTools, ctx, null);
  if (!result) return null;
  const data: Json | null = result instanceof Response ? (result.ok ? await result.json<Json>() : null) : result;
  if (!data) return null;

  const tiles = await itemsToTiles(env, data.items ?? [], 9, 180, ctx);
  const label = data.form || data.label || id;
  const badges = [
    data.grapheme ?? null,
    typeof data.count === 'number' ? `${formatCount(data.count)} crops` : null,
    'Form',
  ].filter(Boolean) as string[];

  return {
    lang,
    eyebrow: `glyphatlas.org/form/${id}`,
    title: `${label} · Form`,
    subtitle: `Attested crops of form ${label}`,
    badges,
    layout: 'grid-3x3',
    tiles,
  };
}

/** Handle `/og/v1/{kind}/{key}.png` (GET/HEAD), returning null for unrelated paths. */
export async function ogRoute(
  env: Env,
  request: Request,
  url: URL,
  tools: CharacterTools,
  formTools: FormTools,
  ctx: ExecutionContext,
): Promise<Response | null> {
  const match = /^\/og\/v1\/(book|page|character|grapheme|chronology|crop|structure|forms|form)\/(.+)\.png$/.exec(url.pathname);
  if (!match) return null;
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return new Response('Method not allowed', { status: 405 });
  }

  const kind = match[1];
  let key: string;
  try { key = decodeURIComponent(match[2]); } catch { return notFoundResponse(); }
  if (!key) return notFoundResponse();
  const lang = url.searchParams.get('lang') ?? undefined;

  const cacheKey = new Request(url.toString(), { method: 'GET' });
  const hasCache = typeof caches !== 'undefined';
  if (hasCache) {
    const hit = await caches.default.match(cacheKey).catch(() => null);
    if (hit) {
      return request.method === 'HEAD'
        ? new Response(null, { status: hit.status, headers: hit.headers })
        : hit;
    }
  }

  let spec: OgCardSpec | null = null;
  try {
    if (kind === 'book') spec = await buildBookSpec(env, key, lang, ctx);
    else if (kind === 'page') spec = await buildPageSpec(env, url, key, lang, ctx);
    else if (kind === 'character') spec = await buildCharacterSpec(env, key, 'character', lang, tools, ctx);
    else if (kind === 'grapheme') spec = await buildCharacterSpec(env, key, 'grapheme', lang, tools, ctx);
    else if (kind === 'chronology') spec = await buildChronologySpec(env, url, key, lang, tools, ctx);
    else if (kind === 'crop') spec = await buildCropSpec(env, url, key, lang, ctx);
    else if (kind === 'structure') spec = await buildStructureSpec(env, url, key, lang, tools, ctx);
    else if (kind === 'forms') spec = await buildFormsFamilySpec(env, url, key, lang, formTools, ctx);
    else if (kind === 'form') spec = await buildFormSpec(env, url, key, lang, formTools, ctx);
  } catch (err: any) {
    if (err?.status === 404) return notFoundResponse();
    throw err;
  }

  if (!spec) {
    const missing = notFoundResponse();
    if (hasCache) ctx.waitUntil(caches.default.put(cacheKey, edgeCopy(missing)).catch(() => {}));
    return missing;
  }

  const png = await renderOgPng(spec);
  const full = pngResponse(png, 'GET');
  if (hasCache) ctx.waitUntil(caches.default.put(cacheKey, edgeCopy(full)).catch(() => {}));
  return request.method === 'HEAD' ? pngResponse(png, 'HEAD') : full;
}
