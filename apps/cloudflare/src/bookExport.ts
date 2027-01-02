// Per-book headword/page/box index export (TSV and JSON) for downstream dictionary indexing
// (such as image MDX builders) and philological reuse. Supports both page-browsable books
// (kind = 0, reading page bundles) and corpus-only books (kind = 1, reading coalesced pack records),
// overlaid with live D1 labels, states, and redrawn boxes.
import { edgeCopy, unstored } from './edgeCopy';
import { bundle, pageOf, publicId, slotOf } from './atlas3';
import { catalogueVersion } from './atlas3Stamps';
import { Problem } from './busy';
import { codePoints, recordState } from './cropRecords';
import { axisOf } from './dating';
import { OPEN } from './open';
import { recordKey, recordRanges, type RecordPointer } from './records';
import { listBookPageOrders } from './routes/pageCrops';

type Json = Record<string, any>;
export type ExportFormat = 'tsv' | 'json';

type BookRow = { id: number; key: string; title: string | null };
type PageRow = { id: number; key: string; rev: number };
type DateRow = { book: number; axis: 'witness' | 'composed' } & Json;
type ExportCropRow = {
  id: number;
  kind: number;
  char: string | null;
  head: string | null;
  state: string | null;
  x: number | null;
  y: number | null;
  w: number | null;
  h: number | null;
};

export type ExportBox = { x: number; y: number; w: number; h: number };
export type ExportItem = {
  id: string;
  char: string;
  head: string;
  code_point: string;
  page_id: string;
  page_number: number | null;
  line_id: string;
  box: ExportBox | null;
  state: string;
  image: string;
  page_image: string;
  page_width: number | null;
  page_height: number | null;
  context_image: string;
  /** Internal reading-order rank on the page (manual override or published page order). */
  _order: number | null;
  /** Internal sort key (crop slot on its page/chunk). */
  _slot: number;
  /** Internal numeric crop id tie-breaker. */
  _id: number;
};

const EXPORT_SHAPE = 3;
const EXPORT_EDGE_SECONDS = 3600;
const BUNDLE_CONCURRENCY = 6;
const PAGE_IMAGE_MAX = 3000;
export const EXPORT_MAX_CROPS = 50_000;
export const EXPORT_MAX_BUNDLES = 700;
export const EXPORT_MAX_RANGES = 200;

const HOSTED_MEDIA_RE = /^\/atlas\/media\/[a-f0-9]{64}\.webp$/;
const hostedMedia = (value: unknown): string =>
  typeof value === 'string' && HOSTED_MEDIA_RE.test(value) ? value : '';
const positiveInt = (value: unknown): number | null => {
  const n = Number(value);
  return Number.isSafeInteger(n) && n > 0 ? n : null;
};
function pageImageUrl(page: Json | null | undefined): string {
  if (!page) return '';
  const hosted = hostedMedia(page.photo);
  if (hosted) return hosted;
  if (typeof page.service === 'string' && page.service) {
    const w = positiveInt(page.width), h = positiveInt(page.height);
    if (!w || !h) return `${page.service}/full/!${PAGE_IMAGE_MAX},${PAGE_IMAGE_MAX}/0/default.jpg`;
    const side = Math.min(PAGE_IMAGE_MAX, Math.max(w, h));
    return `${page.service}/full/${w >= h ? `${side},` : `,${side}`}/0/default.jpg`;
  }
  return '';
}
function contextImageUrl(value: unknown): string {
  if (typeof value !== 'string' || !value) return '';
  if (HOSTED_MEDIA_RE.test(value) || /^https?:\/\//i.test(value)) return value;
  return '';
}

/** All live crops of one book with their current grapheme, head, state, and redrawn box.
 *  Driven by `crop_book` / `crop_book_style` with primary-key lookups only, capped at
 *  `EXPORT_MAX_CROPS + 1` so oversized books never trigger unbounded D1 reads or allocations. */
export const bookExportCropsQuery = () => `SELECT c.id,c.kind,g.text AS char,h.text AS head,s.key AS state,
  r.x,r.y,r.w,r.h
  FROM crops c
  LEFT JOIN graphemes g ON g.id=c.char
  LEFT JOIN graphemes h ON h.id=g.head
  LEFT JOIN codes s ON s.field='state' AND s.code=c.state
  LEFT JOIN reviews r ON r.crop=c.id
  WHERE c.book=? AND c.kind<2
  LIMIT ${EXPORT_MAX_CROPS + 1}`;

/** Narrow an 8-part `catalogueKey` (`gen:import:event:submission:undos:ledger:decision:damage`) to the stamps
 *  that can change `exportBook` (`gen:import:event:decision`), dropping `submission`, `undos`, `damage` and
 *  `ledger` (exports do not read `current_claims`). */
export function exportVersion(version: string): string {
  const parts = version.split(':');
  return parts.length === 8 ? `${parts[0]}:${parts[1]}:${parts[2]}:${parts[6]}` : version;
}

const exportEdge = (origin: string, key: string, format: ExportFormat, version: string) =>
  new Request(`${origin}/_book_export/v${EXPORT_SHAPE}/${encodeURIComponent(key)}?format=${format}&v=${encodeURIComponent(version)}`);

/** Parse an integer page number from a page key's trailing segment (`:12`, `:p0016`, etc.), or null. */
export function extractPageNumber(pageId: string): number | null {
  if (!pageId) return null;
  const tail = pageId.slice(pageId.lastIndexOf(':') + 1);
  const match = /^p?(\d+)$/i.exec(tail);
  if (!match) return null;
  const value = Number(match[1]);
  return Number.isSafeInteger(value) ? value : null;
}

function validBox(box: any): ExportBox | null {
  if (!box || typeof box !== 'object') return null;
  const x = Number(box.x), y = Number(box.y), w = Number(box.w), h = Number(box.h);
  return Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(w) && Number.isFinite(h)
    ? { x, y, w, h } : null;
}

function liveBox(row: ExportCropRow, fallback: any): ExportBox | null {
  if (row.x !== null && row.y !== null && row.w !== null && row.h !== null) {
    return { x: row.x, y: row.y, w: row.w, h: row.h };
  }
  return validBox(fallback);
}

const tsvCell = (value: string | number | null | undefined): string =>
  value === null || value === undefined ? '' : String(value).replace(/[\t\r\n]+/g, ' ');

const safeFilename = (bookKey: string, format: ExportFormat): string => {
  const stem = bookKey.replace(/[^a-zA-Z0-9._-]+/g, '_').replace(/^_+|_+$/g, '') || 'book';
  return `${stem}-index.${format}`;
};

export function formatExportTsv(bookKey: string, items: Omit<ExportItem, '_order' | '_slot' | '_id'>[]): string {
  const lines = [
    'id\tchar\thead\tcode_point\tbook\tpage_id\tpage_number\tline_id\tx\ty\tw\th\tstate\timage\tpage_image\tpage_width\tpage_height\tcontext_image',
  ];
  for (const item of items) {
    lines.push([
      tsvCell(item.id),
      tsvCell(item.char),
      tsvCell(item.head),
      tsvCell(item.code_point),
      tsvCell(bookKey),
      tsvCell(item.page_id),
      tsvCell(item.page_number),
      tsvCell(item.line_id),
      tsvCell(item.box?.x),
      tsvCell(item.box?.y),
      tsvCell(item.box?.w),
      tsvCell(item.box?.h),
      tsvCell(item.state),
      tsvCell(item.image),
      tsvCell(item.page_image),
      tsvCell(item.page_width),
      tsvCell(item.page_height),
      tsvCell(item.context_image),
    ].join('\t'));
  }
  return lines.join('\n') + '\n';
}

/** Natural numeric-aware comparator for `line_id` so `c2` sorts before `c10` and `L2` before `L10`. */
export function compareNatural(a: string, b: string): number {
  if (a === b) return 0;
  let ia = 0, ib = 0;
  while (ia < a.length && ib < b.length) {
    const ca = a.charCodeAt(ia), cb = b.charCodeAt(ib);
    const da = ca >= 48 && ca <= 57, db = cb >= 48 && cb <= 57;
    if (da && db) {
      let ja = ia, jb = ib;
      while (ja < a.length && a.charCodeAt(ja) >= 48 && a.charCodeAt(ja) <= 57) ja++;
      while (jb < b.length && b.charCodeAt(jb) >= 48 && b.charCodeAt(jb) <= 57) jb++;
      const na = Number(a.slice(ia, ja)), nb = Number(b.slice(ib, jb));
      if (na !== nb) return na - nb;
      if (ja - ia !== jb - ib) return (ja - ia) - (jb - ib);
      ia = ja; ib = jb;
      continue;
    }
    if (ca !== cb) return ca - cb;
    ia++; ib++;
  }
  return a.length - b.length;
}

function compareItems(a: ExportItem, b: ExportItem): number {
  const pa = a.page_number ?? Number.MAX_SAFE_INTEGER;
  const pb = b.page_number ?? Number.MAX_SAFE_INTEGER;
  if (pa !== pb) return pa - pb;
  if (a.page_id !== b.page_id) return a.page_id < b.page_id ? -1 : 1;
  const oa = a._order ?? Number.MAX_SAFE_INTEGER;
  const ob = b._order ?? Number.MAX_SAFE_INTEGER;
  if (oa !== ob) return oa - ob;
  const lineCmp = compareNatural(a.line_id, b.line_id);
  if (lineCmp !== 0) return lineCmp;
  if (a._slot !== b._slot) return a._slot - b._slot;
  return a._id - b._id;
}

function pointerOf(raw: unknown): RecordPointer | null {
  if (!Array.isArray(raw) || raw.length < 3) return null;
  const [object, offset, size] = raw;
  if (typeof object !== 'string' || typeof offset !== 'number' || typeof size !== 'number') return null;
  if (!Number.isSafeInteger(offset) || !Number.isSafeInteger(size) || offset < 0 || size <= 0) return null;
  return { object, offset, size };
}

function responseHeaders(bookKey: string, format: ExportFormat): Record<string, string> {
  return {
    ...OPEN,
    'content-type': format === 'tsv'
      ? 'text/tab-separated-values; charset=utf-8'
      : 'application/json; charset=utf-8',
    'content-disposition': `attachment; filename="${safeFilename(bookKey, format)}"`,
    'cache-control': `public, max-age=${EXPORT_EDGE_SECONDS}`,
    'x-content-type-options': 'nosniff',
  };
}

/** Optional prebuilt gzipped export in R2 for mega-books that exceed live Worker assembly limits. */
async function prebuiltExport(env: Env, key: string, format: ExportFormat): Promise<Response | null> {
  const object = await env.MEDIA.get(`v3/book-exports/${encodeURIComponent(key)}.${format}.gz`);
  if (!object?.body) return null;
  const body = object.body.pipeThrough(new DecompressionStream('gzip'));
  return new Response(body, { status: 200, headers: responseHeaders(key, format) });
}

export async function exportBook(
  env: Env,
  url: URL,
  key: string,
  format: ExportFormat,
  ctx?: ExecutionContext,
): Promise<Response> {
  const book = await env.ATLAS.prepare('SELECT id,key,title FROM books WHERE key=?').bind(key).first<BookRow>();
  if (!book) throw new Problem(404, `No book ${key}.`);

  const [version, pageOrderData] = await Promise.all([
    catalogueVersion(env),
    listBookPageOrders(env, book.key),
  ]);
  const pageOrders = pageOrderData.orders;
  const edge = exportEdge(url.origin, key, format, `${exportVersion(version)}:o${pageOrders.size}:${pageOrderData.maxUpdatedAt}`);
  if (typeof caches !== 'undefined') {
    const hit = await caches.default.match(edge).catch(() => null);
    if (hit) return hit;
  }

  const [pagesRes, datesRes, cropsRes] = await env.ATLAS.batch([
    env.ATLAS.prepare('SELECT id,key,rev FROM pages WHERE book=?').bind(book.id),
    env.ATLAS.prepare(`SELECT axis,kind,start,end,precision,qualifier,uncertain,text,label,status,calendar,conversion,source
      FROM book_dates WHERE book=?`).bind(book.id),
    env.ATLAS.prepare(bookExportCropsQuery()).bind(book.id),
  ]);

  const pages = pagesRes.results as PageRow[];
  const cropRows = cropsRes.results as ExportCropRow[];

  if (cropRows.length > EXPORT_MAX_CROPS) {
    const prebuilt = await prebuiltExport(env, key, format);
    if (prebuilt) return prebuilt;
    throw new Problem(413, 'This book is too large for live export; download it from /atlas/datasets instead.');
  }

  const byPage = new Map<number, ExportCropRow[]>();
  for (const row of cropRows) {
    const pid = pageOf(row.id);
    const list = byPage.get(pid);
    if (list) list.push(row);
    else byPage.set(pid, [row]);
  }
  const activePages = pages.filter(p => byPage.has(p.id));

  if (activePages.length > EXPORT_MAX_BUNDLES) {
    const prebuilt = await prebuiltExport(env, key, format);
    if (prebuilt) return prebuilt;
    throw new Problem(413, 'This book is too large for live export; download it from /atlas/datasets instead.');
  }

  const items: ExportItem[] = [];
  const pendingRecords: { row: ExportCropRow; slot: number; pointer: RecordPointer }[] = [];
  let bookLicence: string | null = null;
  let bookAttribution: string | null = null;

  for (let i = 0; i < activePages.length; i += BUNDLE_CONCURRENCY) {
    const slice = activePages.slice(i, i + BUNDLE_CONCURRENCY);
    const loaded = await Promise.all(slice.map(async page => ({
      page,
      data: await bundle(env, page.id, page.rev),
    })));

    for (const { page, data } of loaded) {
      const rowsOnPage = byPage.get(page.id) ?? [];
      const isCorpusChunk = page.key.startsWith('corpus:');
      const bundlePageNum = typeof data?.page?.page_number === 'number' && Number.isFinite(data.page.page_number)
        ? data.page.page_number : null;
      const pageImg = isCorpusChunk ? '' : pageImageUrl(data?.page);
      const pageW = isCorpusChunk ? null : positiveInt(data?.page?.width);
      const pageH = isCorpusChunk ? null : positiveInt(data?.page?.height);
      if (!bookLicence && typeof data?.page?.licence === 'string' && data.page.licence) bookLicence = data.page.licence;
      if (!bookAttribution && typeof data?.page?.attribution === 'string' && data.page.attribution) bookAttribution = data.page.attribution;

      const manualOrder = isCorpusChunk ? null : (pageOrders.get(page.key) ?? null);
      const manualRank = manualOrder ? new Map(manualOrder.map((id, idx) => [id, idx])) : null;
      const publishedRank = !isCorpusChunk && !manualRank && Array.isArray(data?.page?.crops)
        ? new Map((data.page.crops as string[]).map((textId, idx) => [textId, idx]))
        : null;

      for (const row of rowsOnPage) {
        const slot = slotOf(row.id);
        const entry = data?.bySlot.get(slot);
        if (isCorpusChunk) {
          const ptr = pointerOf(entry?.record_place);
          if (ptr) {
            pendingRecords.push({ row, slot, pointer: ptr });
            continue;
          }
        }
        const char = row.char ?? (typeof entry?.label === 'string' ? entry.label : '');
        const head = row.head ?? char;
        const pageId = isCorpusChunk ? '' : page.key;
        const pid = publicId(row.id);
        const orderRank = manualRank
          ? (manualRank.get(pid) ?? null)
          : (publishedRank && typeof entry?.id === 'string' ? (publishedRank.get(entry.id) ?? null) : null);
        if (!bookLicence && typeof entry?.licence === 'string' && entry.licence) bookLicence = entry.licence;
        if (!bookAttribution && typeof entry?.attribution === 'string' && entry.attribution) bookAttribution = entry.attribution;
        items.push({
          id: pid,
          char,
          head,
          code_point: char ? codePoints(char) : '',
          page_id: pageId,
          page_number: isCorpusChunk ? null : (bundlePageNum ?? extractPageNumber(pageId)),
          line_id: typeof entry?.line_id === 'string' ? entry.line_id : '',
          box: liveBox(row, entry?.box),
          state: recordState(row.state),
          image: typeof entry?.image === 'string' ? entry.image : '',
          page_image: pageImg,
          page_width: pageW,
          page_height: pageH,
          context_image: contextImageUrl(entry?.context_image),
          _order: orderRank,
          _slot: slot,
          _id: row.id,
        });
      }
    }
  }

  // Resolve corpus-only pack records via coalesced R2 ranges directly (zero per-record edge cache
  // subrequests; the assembled book export itself is cached as a single edge response).
  if (pendingRecords.length) {
    const uniquePointers = new Map<string, RecordPointer>();
    const pendingByKey = new Map<string, { row: ExportCropRow; slot: number }[]>();
    for (const item of pendingRecords) {
      const pkey = recordKey(item.pointer);
      if (!uniquePointers.has(pkey)) uniquePointers.set(pkey, item.pointer);
      const list = pendingByKey.get(pkey);
      if (list) list.push({ row: item.row, slot: item.slot });
      else pendingByKey.set(pkey, [{ row: item.row, slot: item.slot }]);
    }
    const ranges = recordRanges([...uniquePointers.values()]);
    if (ranges.length > EXPORT_MAX_RANGES) {
      const prebuilt = await prebuiltExport(env, key, format);
      if (prebuilt) return prebuilt;
      throw new Problem(413, 'This book is too large for live export; download it from /atlas/datasets instead.');
    }
    const decoder = new TextDecoder();
    const resolvedKeys = new Set<string>();
    const corpusRankMaps = new Map<string, Map<string, number>>();
    const pushCorpusItem = (row: ExportCropRow, slot: number, rec: Json | null) => {
      const char = row.char
        ?? (typeof rec?.written_character === 'string' && rec.written_character ? rec.written_character : null)
        ?? (typeof rec?.char === 'string' && rec.char ? rec.char : null)
        ?? (typeof rec?.label === 'string' ? rec.label : '');
      const head = row.head ?? char;
      const pageId = typeof rec?.source?.page_id === 'string' ? rec.source.page_id : '';
      const lineId = typeof rec?.source?.line_id === 'string'
        ? rec.source.line_id
        : (typeof rec?.line_id === 'string' ? rec.line_id : '');
      if (!bookLicence && typeof rec?.licence === 'string' && rec.licence) bookLicence = rec.licence;
      if (!bookAttribution && typeof rec?.attribution === 'string' && rec.attribution) bookAttribution = rec.attribution;
      const service = typeof rec?.source?.image_service === 'string' && rec.source.image_service ? rec.source.image_service : '';
      const pid = publicId(row.id);
      const corpusPageOrder = pageId ? pageOrders.get(pageId) : undefined;
      let orderRank: number | null = null;
      if (corpusPageOrder) {
        let rankMap = corpusRankMaps.get(pageId);
        if (!rankMap) {
          rankMap = new Map(corpusPageOrder.map((id, idx) => [id, idx]));
          corpusRankMaps.set(pageId, rankMap);
        }
        orderRank = rankMap.get(pid) ?? null;
      }
      items.push({
        id: pid,
        char,
        head,
        code_point: char ? codePoints(char) : '',
        page_id: pageId,
        page_number: extractPageNumber(pageId),
        line_id: lineId,
        box: liveBox(row, rec?.box ?? rec?.crop_box),
        state: recordState(row.state),
        image: typeof rec?.image === 'string' ? rec.image : '',
        page_image: service ? `${service}/full/!${PAGE_IMAGE_MAX},${PAGE_IMAGE_MAX}/0/default.jpg` : '',
        page_width: null,
        page_height: null,
        context_image: contextImageUrl(rec?.context_image),
        _order: orderRank,
        _slot: slot,
        _id: row.id,
      });
    };
    for (let start = 0; start < ranges.length; start += BUNDLE_CONCURRENCY) {
      await Promise.all(ranges.slice(start, start + BUNDLE_CONCURRENCY).map(async range => {
        const object = await env.MEDIA.get(range.object, { range: { offset: range.offset, length: range.end - range.offset } });
        if (!object) return;
        const bytes = new Uint8Array(await object.arrayBuffer());
        for (const p of range.members) {
          const pkey = recordKey(p);
          let rec: Json | null = null;
          try { rec = JSON.parse(decoder.decode(bytes.subarray(p.offset - range.offset, p.offset - range.offset + p.size))); }
          catch { rec = null; }
          resolvedKeys.add(pkey);
          for (const { row, slot } of pendingByKey.get(pkey) ?? []) pushCorpusItem(row, slot, rec);
        }
      }));
    }
    // Keep any crops whose pack range was missing or over RECORD_MAX (寧濫毋缺).
    for (const [pkey, group] of pendingByKey) {
      if (resolvedKeys.has(pkey)) continue;
      for (const { row, slot } of group) pushCorpusItem(row, slot, null);
    }
  }

  items.sort(compareItems);
  const cleanItems = items.map(({ _order: _, _slot: __, _id: ___, ...rest }) => rest);

  const dating: Json = {};
  for (const row of datesRes.results as DateRow[]) dating[row.axis] = axisOf(row);
  const distinctPages = new Set(cleanItems.map(item => item.page_id).filter(Boolean)).size;

  const body = format === 'tsv'
    ? formatExportTsv(book.key, cleanItems)
    : JSON.stringify({
      schema_version: 1,
      book: {
        id: book.key,
        title: book.title,
        dating,
        licence: bookLicence,
        attribution: bookAttribution,
        page_count: distinctPages,
        box_count: cleanItems.length,
      },
      origin: url.origin,
      items: cleanItems,
    });

  const response = new Response(body, { status: 200, headers: responseHeaders(book.key, format) });
  if (typeof caches !== 'undefined') {
    const put = caches.default.put(edge, edgeCopy(response)).catch(() => {});
    if (ctx) ctx.waitUntil(put);
    else await put;
  }
  // Kept under the export's version alone, never under its bare address.
  return unstored(response, response.headers.get('cache-control') ?? 'no-cache');
}
