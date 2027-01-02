// The books of the published collection: what a reader finds by a word of a title or a date, and one
// book's pages in reading order. The local review service serves the fuller record, with each book's
// shelfmark, holder and credit; this site holds the title, the dates and the publication's counts, and
// names a page by the key `/atlas/pages/:key` already serves. A page's photo is read when the page is
// opened, so a list of books never reads a bundle.
import { bookCounts } from '../atlas3Answers';
import { exportBook, type ExportFormat } from '../bookExport';
import { triageBook } from '../bookTriage';
import { Problem } from '../busy';
import { corpusBookPages, corpusPageIndex, mixedCounts } from '../corpusPages';
import { integer, text } from '../input';
import { axisOf } from '../dating';
import { countManualCropsForBook } from './pageCrops';

type Json = Record<string, any>;
type BookRow = { id: number; key: string; title: string | null };
type PageRow = { id: number; key: string };
type PageCountRow = { book: number; n: number; corpus: number };
type DateRow = { book: number; axis: 'witness' | 'composed' } & Json;

/** A book as the list and the page view show it. A field the publication does not hold is null. */
export function bookItem(row: BookRow, pageCount: number, boxCount: number, dating: Json, hasPages = true): Json {
  return { id: row.key, title: row.title, shelfmark: null, genre: [], tags: [], production: null,
    style: null, styles: [],
    holder: null, attribution: null, licence: null, rights_url: null,
    dating, cover_url: null, page_count: pageCount, box_count: boxCount, has_pages: hasPages };
}

/** A page's number, from the key's last segment (`hk:book:12` is 12), or null when the key carries none. */
export function pageSeq(key: string): number | null {
  const tail = key.slice(key.lastIndexOf(':') + 1);
  return /^\d+$/.test(tail) ? Number(tail) : null;
}

// A script written without spaces: a word in it is found anywhere inside a field.
const UNSPACED = /[\p{Script=Han}\u{323B0}-\u{3347F}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\p{Script=Tangut}\u{3D000}-\u{3FC3F}]/u;
const LETTER = /[\p{L}\p{N}\p{M}]/u;

/** Whether `word` opens one of `text`'s words, with accented Latin letters counting as letters. */
function startsWord(text: string, word: string): boolean {
  for (let at = text.indexOf(word); at >= 0; at = text.indexOf(word, at + 1)) {
    if (at === 0) return true;
    const before = [...text.slice(0, at)].at(-1);
    if (before === undefined || !LETTER.test(before)) return true;
  }
  return false;
}

/** Whether a book answers to a word: a spaced-script word opens one of its words, and Han, kana,
 *  Hangul, Tangut and small seal are found anywhere inside, as the local review service matches them. */
export function bookSays(book: Json, word: string): boolean {
  const fields = [book.title, book.id,
    ...Object.values(book.dating).flatMap((date: any) => [date?.text, date?.label])];
  for (const field of fields) {
    const text = String(field ?? '').toLowerCase();
    if (!text) continue;
    if (UNSPACED.test(word) ? text.includes(word) : startsWord(text, word)) return true;
  }
  return false;
}

// A book never changes between publications, so an isolate and the edge keep the list once per
// publication: the root layout asks whether books exist on every page, and cold isolates across PoPs
// must read the edge copy rather than scanning `pages` in D1.
type Index = { pub: string; books: Json[] };
const BOOKS_EDGE_SECONDS = 86400;
const booksEdge = (pub: string) => new Request(`https://glyphatlas.org/_books/v3/${encodeURIComponent(pub)}`);
let held: { pub: string; corpus: Record<string, number>; value: Index } | null = null;

async function build(env: Env, pub: string, counts: Map<number, [number, number]>, ctx?: ExecutionContext): Promise<Index> {
  const edge = booksEdge(pub);
  const cached = typeof caches !== 'undefined'
    ? await caches.default.match(edge).then(hit => hit ? hit.json() as Promise<Json[]> : null).catch(() => null)
    : null;
  if (Array.isArray(cached)) return { pub, books: cached };
  const [[rows, pages, dates], corpusPages] = await Promise.all([
    env.ATLAS.batch([
      env.ATLAS.prepare('SELECT id,key,title FROM books'),
      env.ATLAS.prepare("SELECT book,count(*) AS n,sum(substr(key,1,7)='corpus:') AS corpus FROM pages GROUP BY book"),
      env.ATLAS.prepare(`SELECT book,axis,kind,start,end,precision,qualifier,uncertain,text,label,status,calendar,conversion,source
        FROM book_dates`),
    ]),
    corpusPageIndex(env, ctx),
  ]);
  const pageCounts = new Map((pages.results as PageCountRow[]).map(row => [row.book, row]));
  const dating = new Map<number, Json>();
  for (const row of dates.results as DateRow[]) dating.set(row.book, { ...dating.get(row.book), [row.axis]: axisOf(row) });
  // Include every published book (both page-browsable books and corpus-only books); `page_count`
  // counts real scanned pages (falling back to the corpus-pages R2 index for corpus-only books).
  const books = (rows.results as BookRow[]).flatMap(row => {
    const pages = pageCounts.get(row.id);
    const found = counts.get(row.id);
    const boxCount = found ? found[0] + found[1] : 0;
    if (!pages && boxCount <= 0) return [];
    const corpusCount = Object.hasOwn(corpusPages, row.key) && typeof corpusPages[row.key] === 'number' ? corpusPages[row.key] : 0;
    const realPages = (pages ? pages.n - pages.corpus : 0) || corpusCount;
    return [bookItem(row, realPages, boxCount, dating.get(row.id) ?? {}, realPages > 0)];
  });
  books.sort((a, b) => {
    const x = String(a.title ?? a.id).toLowerCase(), y = String(b.title ?? b.id).toLowerCase();
    return x < y ? -1 : x > y ? 1 : a.id < b.id ? -1 : a.id > b.id ? 1 : 0;
  });
  if (typeof caches !== 'undefined') {
    const put = caches.default.put(edge, Response.json(books, {
      headers: { 'cache-control': `public, max-age=${BOOKS_EDGE_SECONDS}, immutable` },
    })).catch(() => {});
    if (ctx) ctx.waitUntil(put);
    else await put;
  }
  return { pub, books };
}

function withCorpusPages(catalog: Json[], corpusPages: Record<string, number>): Json[] {
  return catalog.map(item => {
    if (item.page_count > 0) return item;
    const corpusCount = Object.hasOwn(corpusPages, item.id) && typeof corpusPages[item.id] === 'number' ? corpusPages[item.id] : 0;
    return corpusCount > 0 ? { ...item, page_count: corpusCount, has_pages: true } : item;
  });
}

// #2235: keep the scans and cuts intact while the volume attribution is disputed.
const withdrawn = (key: string) => key === 'longkan-nlk' || key.startsWith('longkan-nlk:');

async function index(env: Env, ctx?: ExecutionContext): Promise<Index> {
  const { pub, books, catalog } = await bookCounts(env);
  // The corpus index is sent apart from publications, so the page counts follow it between two of them.
  const corpus = await corpusPageIndex(env, ctx);
  if (held?.pub === pub && held.corpus === corpus) return held.value;
  const listed = catalog ?? (await build(env, pub, books, ctx)).books;
  const built = { pub, books: withCorpusPages(listed, corpus).filter(book => !withdrawn(book.id)) };
  held = { pub, corpus, value: built };
  return built;
}

function list(books: Json[], params: URLSearchParams): Json {
  const query = text(params.get('q'), 200, 'query') ?? '';
  const limit = integer(params, 'limit', 48, 5000);
  if (limit < 1) throw new Problem(422, 'Invalid limit.');
  const offset = integer(params, 'offset', 0, 1_000_000);
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const found = words.length ? books.filter(book => words.every(word => bookSays(book, word))) : books;
  return { query: query || null, total: found.length, limit, offset, books: found.slice(offset, offset + limit) };
}

async function detail(env: Env, key: string, ctx?: ExecutionContext): Promise<Response> {
  const book = await env.ATLAS.prepare('SELECT id,key,title FROM books WHERE key=?').bind(key).first<BookRow>();
  if (!book) throw new Problem(404, `No book ${key}.`);
  const [[pages, counts, dates], manualByPage] = await Promise.all([
    env.ATLAS.batch([
      env.ATLAS.prepare("SELECT id,key FROM pages WHERE book=? AND substr(key,1,7)<>'corpus:'").bind(book.id),
      env.ATLAS.prepare('SELECT id/16777216 AS page,count(*) AS n FROM crops INDEXED BY crop_book_style WHERE book=? AND kind<2 GROUP BY page').bind(book.id),
      env.ATLAS.prepare(`SELECT axis,kind,start,end,precision,qualifier,uncertain,text,label,status,calendar,conversion,source
        FROM book_dates WHERE book=?`).bind(book.id),
    ]),
    countManualCropsForBook(env, book.key),
  ]);
  const units = new Map((counts.results as { page: number; n: number }[]).map(row => [row.page, row.n]));
  let manualTotal = 0;
  for (const n of manualByPage.values()) manualTotal += n;
  const dating: Json = {};
  for (const row of dates.results as DateRow[]) dating[row.axis] = axisOf(row);
  const scans = pages.results as PageRow[];
  const physical = new Set(scans.map(row => row.id));
  const extra = scans.length && [...units.keys()].some(pid => !physical.has(pid)) ? await mixedCounts(env, key, book.id, ctx) : undefined;
  const ordered = scans.map(row => ({ row, seq: pageSeq(row.key) }))
    .sort((a, b) => (a.seq ?? Number.MAX_SAFE_INTEGER) - (b.seq ?? Number.MAX_SAFE_INTEGER) || a.row.id - b.row.id)
    .map(({ row, seq }, position) => ({ id: row.key, seq: seq ?? position,
      units: (units.get(row.id) ?? 0) + (extra?.counts.get(row.key) ?? 0) + (manualByPage.get(row.key) ?? 0),
      width: null, height: null, thumb_url: null }));
  const boxCount = (counts.results as { page: number; n: number }[]).reduce((sum, row) => sum + row.n, 0) + manualTotal;
  if (!ordered.length) {
    const corpus = await corpusBookPages(env, book.key, ctx);
    if (corpus?.pages.length) {
      const corpusPages = corpus.pages.map((p, position) => ({
        id: p.id, seq: p.seq ?? position, units: p.units.length + (manualByPage.get(p.id) ?? 0),
        width: p.width ?? null, height: p.height ?? null, thumb_url: null,
      }));
      return json({
        ...bookItem(book, corpusPages.length, boxCount, dating, true),
        holder: corpus.holder ?? null,
        shelfmark: corpus.shelfmark ?? null,
        production: corpus.production ?? null,
        attribution: corpus.attribution ?? null,
        licence: corpus.licence ?? null,
        rights_url: corpus.rights_url ?? null,
        pages: corpusPages,
      });
    }
  }
  const response = json({ ...bookItem(book, ordered.length, boxCount, dating, ordered.length > 0), pages: ordered });
  if (extra && !extra.complete) response.headers.set('cache-control', 'no-store');
  return response;
}

const json = (value: unknown, status = 200) => Response.json(value, { status,
  headers: { 'cache-control': 'public, max-age=60', 'x-content-type-options': 'nosniff' } });

function parseExportFormat(raw: string | null): ExportFormat {
  if (!raw || raw === 'tsv') return 'tsv';
  if (raw === 'json') return 'json';
  throw new Problem(422, 'Unsupported export format. Use tsv or json.');
}

/** `/atlas/books`, `/atlas/books/{key}`, `/atlas/books/{key}/export`, and `/atlas/books/{key}/triage`, or null for another path. */
export async function booksRoute(env: Env, url: URL, ctx?: ExecutionContext): Promise<Response | null> {
  if (url.pathname === '/atlas/books' || url.pathname === '/atlas/books/') {
    const { books } = await index(env, ctx);
    return json(list(books, url.searchParams));
  }
  if (!url.pathname.startsWith('/atlas/books/')) return null;
  const rest = url.pathname.slice('/atlas/books/'.length);
  if (rest.endsWith('/export')) {
    let key: string;
    try { key = decodeURIComponent(rest.slice(0, -'/export'.length)); } catch { throw new Problem(404, 'No such book.'); }
    if (!key || key.includes('/') || withdrawn(key)) throw new Problem(404, 'No such book.');
    return exportBook(env, url, key, parseExportFormat(url.searchParams.get('format')), ctx);
  }
  if (rest.endsWith('/triage')) {
    let key: string;
    try { key = decodeURIComponent(rest.slice(0, -'/triage'.length)); } catch { throw new Problem(404, 'No such book.'); }
    if (!key || key.includes('/') || withdrawn(key)) throw new Problem(404, 'No such book.');
    return triageBook(env, url, key);
  }
  let key: string;
  try { key = decodeURIComponent(rest); } catch { throw new Problem(404, 'No such book.'); }
  if (!key || key.includes('/') || withdrawn(key)) throw new Problem(404, 'No such book.');
  return detail(env, key, ctx);
}
