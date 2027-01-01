// Runs of characters on glyph-atlas-v3 (decision record 0005): Explore's grid of the most frequent
// pairs and trigrams (`/atlas/ngrams/:n`), one run's occurrences (`/atlas/runs`) and the runs near it
// (`/atlas/runs/related`), and the open listing of a book's characters (`/atlas/documents/:doc/characters`).
// Runs, their counts and how their crops are written live in glyph-atlas-v3-runs (ATLAS_RUNS,
// migrations 0001 and 0002); the counts a publication makes are R2 answers under `v3/runs/`
// (scripts/atlas3/run_answers.py); their crops, books and dates are in glyph-atlas-v3 (ATLAS) and the page
// bundles. A book is named by its key at the URL boundary and by its integer id in both databases. Which
// runs a crop is in moves at a publication; how its crops are written follows reviews (`run_written`).
import { bundle, cropItems, cropRowsQuery, pageOf, publicId, slotOf, type CropRow, type Entry } from '../atlas3';
import { catalogueKey, catalogueStamps, catalogueVersion, publicationKey } from '../atlas3Stamps';
import { bookMeta, bookMetaQuery, currentPointer } from '../atlas3Answers';
import { FILING } from '../atlas3Gallery';
import { Problem } from '../busy';
import { bookDating } from '../dating';
import { formed, type UnitForm } from '../forms';
import { honkokuPage } from '../honkoku';
import { MARKS, RELABELLED, WRITTEN, isCropEditable, isPublicHttpsService, pagePhotoContextFor, pendingPreviewFromBundle, relabelledRecord, underHeads, writtenRecord } from '../cropRecords';
import { corpusPageByKey } from '../corpusPages';
import { integer, text } from '../input';
import { keyHeads, keyText } from '../ledger';
import { foldKunoji, odorijiVariants } from '../odoriji';
import { written as splitWritten } from '../representation';
import { readRecords, recordKey } from '../records';
import { shadowRuns } from '../runPack';
import { Timing } from '../timing';

type Json = any;
const json = (value: unknown, status = 200, headers: HeadersInit = {}) => Response.json(value, {
  status, headers: { 'cache-control': 'no-store', 'x-content-type-options': 'nosniff', ...headers },
});
// How long the edge keeps a count or a run's page under one catalogue version.
const FACETS_TTL = 3600;
const codePoints = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');
// SQLite orders text by its bytes, which is code point order; JavaScript's `<` is UTF-16 order.
function byCodePoint(a: string, b: string): number {
  const x = [...a], y = [...b];
  for (let i = 0; i < Math.min(x.length, y.length); i++) {
    const d = x[i].codePointAt(0)! - y[i].codePointAt(0)!;
    if (d) return d;
  }
  return x.length - y.length;
}

// A book by its key: one unique-key probe. A key no book has names nothing (-1), so every read of it
// is empty.
export const bookIdQuery = () => 'SELECT id FROM books WHERE key=?';
async function bookId(env: Env, key: string | null): Promise<number | null> {
  if (key === null) return null;
  return (await env.ATLAS.prepare(bookIdQuery()).bind(key).first<{ id: number }>())?.id ?? -1;
}

// ---- Explore's grid.

// The pair and trigram frequencies Explore's grid shows: runs of crops and of corpus glyphs that follow
// each other on a line, counted by their graphemes (ん𛁅 and ん𛁈 together as んし), most frequent first,
// with how many written forms each gathers. The site's and each book's are the publication's answers
// (`v3/runs/grid-<n>`, `v3/runs/books/<book>-<n>`), so the edge keeps one copy per publication, length
// and book. A run is shown down the page where most of its occurrences are written that way.
const NGRAMS_MAX = 480, NGRAM_SIZES = new Set(['2', '3']);
export function ngramSize(value: string) {
  if (!NGRAM_SIZES.has(value)) throw new Problem(404, 'Runs of two or three characters are counted.');
  return Number(value);
}
const RUN_ANSWERS_HELD = 32, RUN_ANSWER_EDGE_SECONDS = 86400;
const runAnswerMemo = new WeakMap<object, Map<string, Json>>();
const runAnswerEdge = (pub: string, name: string) =>
  new Request(`https://glyphatlas.org/_run_answers/${encodeURIComponent(pub)}/${encodeURIComponent(name)}`);
/** A runs answer of the publication, or null where it has none. Cached per publication in isolate LRU and edge cache. */
export async function runAnswer(env: Env, name: string, pub?: string, ctx?: ExecutionContext): Promise<Json | null> {
  const memoKey = pub ? `${pub}:${name}` : null;
  let memo = env.MEDIA ? runAnswerMemo.get(env.MEDIA) : undefined;
  if (memoKey && memo?.has(memoKey)) {
    const hit = memo.get(memoKey)!;
    memo.delete(memoKey);
    memo.set(memoKey, hit);
    return hit;
  }
  const edge = pub && typeof caches !== 'undefined' ? caches.default : null;
  const edgeKey = edge && pub ? runAnswerEdge(pub, name) : null;
  if (edge && edgeKey) {
    const cached = await edge.match(edgeKey).then(r => r ? r.json() as Promise<Json> : null).catch(() => null);
    if (cached !== null) {
      if (memoKey && env.MEDIA) {
        if (!memo) runAnswerMemo.set(env.MEDIA, memo = new Map());
        memo.delete(memoKey);
        memo.set(memoKey, cached);
        while (memo.size > RUN_ANSWERS_HELD) memo.delete(memo.keys().next().value!);
      }
      return cached;
    }
  }
  const object = await env.MEDIA.get(`v3/runs/${name}.json.gz`);
  if (!object) return null;
  const value = await new Response(object.body.pipeThrough(new DecompressionStream('gzip'))).json();
  if (memoKey && env.MEDIA) {
    if (!memo) runAnswerMemo.set(env.MEDIA, memo = new Map());
    memo.delete(memoKey);
    memo.set(memoKey, value);
    while (memo.size > RUN_ANSWERS_HELD) memo.delete(memo.keys().next().value!);
  }
  if (edge && edgeKey && ctx) {
    ctx.waitUntil(edge.put(edgeKey, Response.json(value, {
      headers: { 'cache-control': `public, max-age=${RUN_ANSWER_EDGE_SECONDS}, immutable` },
    })).catch(() => {}));
  }
  return value;
}
const publication = async (env: Env) => publicationKey(await catalogueStamps(env));
async function ngrams(env: Env, ctx: ExecutionContext, url: URL, size: number) {
  const document = text(url.searchParams.get('document'), 256, 'document');
  const pub = await publication(env);
  const key = new Request(`${url.origin}/atlas/ngrams/${size}?document=${encodeURIComponent(document ?? '')}&v=${encodeURIComponent(pub)}`);
  const cached = await caches.default.match(key);
  if (cached) return await cached.json() as Json;
  const book = await bookId(env, document);
  const rows = (book === null ? await runAnswer(env, `grid-${size}`, pub, ctx) : await runAnswer(env, `books/${book}-${size}`, pub, ctx)) as (string | number)[][] | null;
  const body = { items: (rows ?? []).map(([text, n, down, forms]) => ({ text, n, vertical: 2 * (down as number) >= (n as number), forms: book === null ? forms : null })),
    limit: NGRAMS_MAX };
  ctx.waitUntil(caches.default.put(key, Response.json(body, { headers: { 'cache-control': `public, max-age=${FACETS_TTL}` } })));
  return body;
}
/** The forms shard of runs of `size` that begin with `graphemes`' first code point: for each graphemes,
 *  how many written forms its runs gather and the most frequent. */
export const formsShard = (size: number, graphemes: string) => `forms/${size}-${graphemes.codePointAt(0)!.toString(16)}`;

// ---- One run's occurrences.

// The page around a run, from one of its crops' context renders: the box holding every crop, with a
// margin of a fifth of the largest, clipped to the render. A render shows the page a few characters
// around its own crop, so it nearly always holds the whole run; the smallest that does is the sharpest.
// Null when a crop has no box or no render holds them all: the run's crops are then laid out apart.
type Rect = { x: number; y: number; w: number; h: number };
// A context render cut by its page's IIIF image service (`source.image_service`, a CODH page) is in that
// service's pixels, so the service can cut a run's region alone: a card then loads its run rather than the
// whole render, a tenth or less of it. The cut is asked for by width, as the published renders are, and no
// larger than CUT_WIDTH × CUT_HEIGHT or the region itself, as a service need not enlarge.
const CUT_WIDTH = 660, CUT_HEIGHT = 600;
export function runCut(service: string | null | undefined, render: string, region: Rect): string | null {
  if (!service || !/^https?:\/\//i.test(service) || !render.startsWith(service + '/')) return null;
  const scale = Math.min(1, CUT_WIDTH / region.w, CUT_HEIGHT / region.h);
  return `${service}/${region.x},${region.y},${region.w},${region.h}/${Math.max(1, Math.round(region.w * scale))},/0/default.jpg`;
}
const linkedPage = (c: Json) => c.context_basis === 'page_photo' && /^https:\/\//i.test(String(c.context_image));
export function runPage(crops: Json[], page?: Json | null): { image: string; box: Rect; region: Rect; cut: string | null } | null {
  const boxes = crops.map(c => c.crop_box as Rect | null);
  if (boxes.some(b => !b)) return null;
  const left = Math.min(...boxes.map(b => b!.x)), top = Math.min(...boxes.map(b => b!.y));
  const right = Math.max(...boxes.map(b => b!.x + b!.w)), bottom = Math.max(...boxes.map(b => b!.y + b!.h));
  const holds = (r: Rect) => r.x <= left && r.y <= top && r.x + r.w >= right && r.y + r.h >= bottom;
  const margin = Math.max(...boxes.flatMap(b => [b!.w, b!.h])) / 5;
  const regionIn = (box: Rect): Rect => {
    const x = Math.max(box.x, left - margin), y = Math.max(box.y, top - margin);
    // Whole pixels, so the region cut, the region drawn and the view onto it are one rectangle.
    const rx = Math.floor(x), ry = Math.floor(y);
    return { x: rx, y: ry, w: Math.ceil(Math.min(box.x + box.w, right + margin)) - rx, h: Math.ceil(Math.min(box.y + box.h, bottom + margin)) - ry };
  };
  // A holder's linked page image (`link_pages`) is the whole page at full size, megabytes a card: such a
  // run's crops are laid out apart.
  const render = crops.filter(c => c.context_image && c.context_box && holds(c.context_box) && !linkedPage(c))
    .sort((a, b) => a.context_box.w * a.context_box.h - b.context_box.w * b.context_box.h)[0];
  if (render) {
    const box = render.context_box as Rect, region = regionIn(box);
    return { image: render.context_image, box, region, cut: runCut(render.source?.image_service, render.context_image, region) };
  }
  if (!page || crops.some(c => c.context === false || c.proxyable === false)) return null;
  const pageW = Number(page.width), pageH = Number(page.height);
  if (!(pageW > 0) || !(pageH > 0)) return null;
  // Prefer a small IIIF region cut when the page has a public HTTPS IIIF service and 1:1 source coordinates.
  const srcService = crops[0]?.source?.image_service;
  const service = isPublicHttpsService(srcService) ? srcService : isPublicHttpsService(page.service) ? page.service : null;
  const unitScale = crops.every(c => {
    const s = c.source_scale ?? [1, 1];
    return Array.isArray(s) && s[0] === 1 && s[1] === 1;
  });
  if (service && unitScale) {
    const box: Rect = { x: 0, y: 0, w: pageW, h: pageH };
    if (holds(box)) {
      const region = regionIn(box);
      const base = service.replace(/\/+$/, '');
      const side = Math.min(3000, Math.max(pageW, pageH));
      const fullImage = `${base}/full/${pageW >= pageH ? `${side},` : `,${side}`}/0/default.jpg`;
      const cut = runCut(base, `${base}/`, region);
      if (cut) return { image: fullImage, box, region, cut };
    }
  }
  // Otherwise fall back to the page bundle's hosted `page.photo` clipped to the run's region.
  const probe = crops[0] ? { ...crops[0], context_image: null, context_box: null } : null;
  const photoCtx = probe ? pagePhotoContextFor(probe, page) : null;
  if (photoCtx && holds(photoCtx.context_box)) {
    const box = photoCtx.context_box, region = regionIn(box);
    return { image: photoCtx.context_image, box, region, cut: null };
  }
  return null;
}

// One run's occurrences: every place its characters follow each other on a line, as their crops in
// reading order, each with its box on the page, whether their line is written down the page, and the page
// around them (`runPage`); the run as a whole is written the way most of its occurrences are. The text is
// split into graphemes, one crop each, as a label holds one, and each is folded to its grapheme family's
// head (`runGraphemes`), so a run is found by its graphemes whichever form each crop is written in; the
// crops shown are as written. A run of two or three is one row of `runs`. A longer one starts from one
// of its trigrams, the rarest (`runProbeQuery`), and reaches the rest of its crops a pair at a time:
// publication writes a pair only where two crops follow each other and stand near, so a chain of pairs
// holds the runs a longer row would. The first row is read along the primary key (or `run_book` for a
// book), so occurrences come in that order: how its first crop's letterforms were made (shaped by hand
// first), then that crop's shuffle and id. Every other row is found by its crop: rightwards through
// `run_first`, leftwards through `run_second`, whose condition (`size = 2`) the query repeats as written;
// the other tests are kept off those indexes (`+`). The publisher removes a run with a crop it retires,
// so every crop a row names is live; one the crop index or its bundle no longer holds leaves its
// occurrence off the page. Counting stops past RUN_COUNT_MAX, which is as deep as a run pages, and the
// first page alone counts. A page holds up to RUN_PAGE_CROPS crops, so a longer run comes in fewer
// occurrences at a time. RUN_MAX keeps a run inside one context render: a render reaches five character
// sizes along a column, so its middle crop's holds about eleven, and `runPage` finds the run in it. A run
// of two or three narrows to one of the written forms its graphemes gather (`form`), which its first page
// lists (a forms shard, or `bookFormsQuery`).
// How a run's letterforms were made, as `runs.hand` numbers its first crop: shaped by hand (handwritten,
// inscribed, cut or drawn for the page, or written in a running or cursive hand), not known, and set from
// type. A run's page lists them in this order and narrows to one (`hand`).
export const HAND_ORDER: Record<string, number> = { hand: 0, unknown: 1, type: 2 };
const HAND_NAMES = Object.keys(HAND_ORDER);
function handGroups(q: URLSearchParams): number[] | null {
  const value = q.get('hand');
  if (!value || value === 'all') return null;
  const picked = new Set<number>();
  for (const raw of value.split(',')) {
    const term = raw.trim();
    if (!term) continue;
    if (term === 'all') return null;
    if (!Object.hasOwn(HAND_ORDER, term)) throw new Problem(422, 'Invalid group.');
    picked.add(HAND_ORDER[term]);
  }
  if (!picked.size || picked.size === HAND_NAMES.length) return null;
  return [...picked].sort((a, b) => a - b);
}
const RUN_FORMS_MAX = 24, RUN_MAX = 8, RUN_PAGE_CROPS = 192, RUN_COUNT_MAX = 2000, RUN_PROBE_MAX = 5000, RUN_WORKS_MAX = 60, RUN_NEAR_MAX = 12;
const RUN_COLUMNS = ['first', 'second', 'third'];
const segments = new Intl.Segmenter('ja', { granularity: 'grapheme' });
const IDS_OPERATOR = /[⿰-⿿㇯〾]/u;
/** The characters of a run, one crop each, keeping each IDS description together as one unit. */
/** The characters of a run as typed, each half of a くの字点 as the whole mark (つれ〴〵 is つれ〲). */
export const runCharacters = (value: string) => foldKunoji(IDS_OPERATOR.test(value) ? splitWritten(value) : [...segments.segment(value)].map(s => s.segment));
/** How a run of `size` crops is read when its row `a` starts at crop `anchor`: the joins after it, the
 *  crop each member is (`members`), and the first crop of each pair they bind a text to, in the order
 *  they are bound. */
export function runFrom(size: number, anchor: number, book = false) {
  const span = Math.min(size, 3), crops: string[] = [], joins: string[] = [], links: number[] = [];
  for (let i = 0; i < span; i++) crops[anchor + i] = `a.${RUN_COLUMNS[i]}`;
  for (let i = anchor + span - 1; i < size - 1; i++) {
    joins.push(`CROSS JOIN runs r${i} ON r${i}.first=${crops[i]} AND +r${i}.size=2 AND +r${i}.graphemes=?`);
    crops[i + 1] = `r${i}.second`; links.push(i);
  }
  for (let i = anchor - 1; i >= 0; i--) {
    joins.push(`CROSS JOIN runs l${i} ON l${i}.second=${crops[i + 1]} AND l${i}.size=2 AND +l${i}.graphemes=?`);
    crops[i] = `l${i}.first`; links.push(i);
  }
  // A book's rows are its range of `run_book`, named, since the primary key also serves the other terms.
  return { from: [`FROM runs a${book ? ' INDEXED BY run_book' : ''}`, ...joins].join(' '), members: crops, links };
}
// A crop as written in a run: its `run_written` row, else the head its runs' graphemes name, bound.
const writtenAs = (crop: string) => `coalesce((SELECT char FROM run_written WHERE crop=${crop}),?)`;
// A written form (`form`) narrows a run of two or three to the rows written so, each crop tested on each
// row the run's graphemes key reads, by the crop's key.
const runWhere = (book: boolean, hand: boolean | number = false, form = 0) => `${book ? "a.book=? AND a.graphemes<>'' AND " : ''}a.size=? AND a.graphemes=?`
  + Array.from({ length: form }, (_, i) => ` AND ${writtenAs(`a.${RUN_COLUMNS[i]}`)}=?`).join('')
  + (hand === false || hand === 0 ? '' : hand === true || hand === 1 ? ' AND a.hand=?' : ` AND a.hand IN (${Array.from({ length: hand }, () => '?').join(',')})`);
// A group of how the letterforms were made (`hand`) and a book narrow the run; `sort=source` lists a
// run by book instead, in the order of the books' ids.
export function runOccurrencesQuery(size: number, anchor: number, book: boolean, hand: boolean | number = false, sort: 'hand' | 'source' = 'hand', form = false) {
  const { from, members } = runFrom(size, anchor, book);
  return `SELECT ${members.map((crop, i) => `${crop} AS m${i}`).join(',')},a.book AS book
    ${from} WHERE ${runWhere(book, hand, form ? size : 0)}
    ORDER BY ${sort === 'source' && !book ? 'a.book,a.first' : 'a.hand,a.shuffle,a.first'} LIMIT ? OFFSET ?`;
}
// A run is counted a group at a time, each count stopping past RUN_COUNT_MAX: the whole run is their sum,
// which passes RUN_COUNT_MAX exactly when the run does.
export function runCountQuery(size: number, anchor: number, book: boolean, form = false) {
  return `SELECT count(*) AS n FROM (SELECT 1 ${runFrom(size, anchor, book).from}
    WHERE ${runWhere(book, true, form ? size : 0)} LIMIT ${RUN_COUNT_MAX + 1})`;
}
/** The books a run is in, with their occurrences, counted among the first RUN_COUNT_MAX. */
export function runWorksQuery(size: number, anchor: number, form = false) {
  return `SELECT b AS book, count(*) AS n FROM (SELECT a.book AS b ${runFrom(size, anchor).from}
    WHERE ${runWhere(false, false, form ? size : 0)} LIMIT ${RUN_COUNT_MAX + 1}) GROUP BY b`;
}
// A query is folded as a run's graphemes are: each character to its grapheme family's head (`graphemes`,
// by its unique text); one the site does not know stands for itself.
export const runGraphemesQuery = () => `SELECT g.text AS character,coalesce(h.text,g.text) AS head FROM graphemes g
  LEFT JOIN graphemes h ON h.id=g.head WHERE g.text IN (SELECT value FROM json_each(?))`;
async function runGraphemes(env: Env, parts: string[]): Promise<string[]> {
  const heads = new Map((await env.ATLAS.prepare(runGraphemesQuery()).bind(JSON.stringify(parts)).all<{ character: string; head: string }>())
    .results.map(row => [row.character, row.head]));
  return parts.map(part => heads.get(part) ?? part);
}
// The written forms a run of two or three gathers, each with its count, most frequent first: the site's
// from the publication's forms shard (`formsShard`), a book's grouped from a capped read of the book's
// runs of those graphemes, as its books are (`runWorksQuery`), each crop as it is written now.
export const bookFormsQuery = (size: number) => `SELECT text, count(*) AS n FROM (SELECT
  ${Array.from({ length: size }, (_, i) => writtenAs(RUN_COLUMNS[i])).join('||')} AS text
  FROM runs INDEXED BY run_book WHERE size=? AND graphemes=? AND graphemes<>'' AND book=? LIMIT ${RUN_COUNT_MAX + 1})
  GROUP BY text ORDER BY n DESC,text LIMIT ${RUN_FORMS_MAX}`;
/** How many rows of a trigram there are, counting no further than RUN_PROBE_MAX. */
export function runProbeQuery(book: boolean) {
  return `SELECT count(*) AS n FROM (SELECT 1 FROM runs${book ? ' INDEXED BY run_book' : ''} WHERE ${book ? "book=? AND graphemes<>'' AND " : ''}size=3 AND graphemes=? LIMIT ${RUN_PROBE_MAX})`;
}

// The books a page and its works name: key and title, one primary-key probe each.
export const booksQuery = bookMetaQuery;
// A corpus glyph's forms tool decision: its `form_glyphs` row (its own, or a cluster decision of an earlier
// clustering it carries) when it has one, else its cluster's (`crops.cluster`); a cluster issue 'mixed'
// gives its glyphs no issue. One primary-key probe per glyph and per cluster.
export const corpusFormsQuery = () => `SELECT c.id,coalesce(g.cluster,c.cluster) IS NOT NULL AS clustered,g.decision IS NOT g.carried AS glyph_set,coalesce(k.key,'') AS cluster,
  k.form AS cluster_form,iif(g.crop IS NULL,k.form,g.form) AS form,
  iif(g.crop IS NULL,iif(k.issue='mixed',NULL,k.issue),g.issue) AS issue,iif(g.crop IS NULL,k.character,g.character) AS issue_character,
  iif(g.crop IS NULL,k.written_family,g.written_family) AS written_family
  FROM json_each(?) j JOIN crops c ON c.id=j.value AND c.kind=1 LEFT JOIN form_glyphs g ON g.crop=c.id
  LEFT JOIN form_clusters k ON k.id=coalesce(g.cluster,c.cluster) WHERE c.cluster IS NOT NULL OR g.crop IS NOT NULL`;
// A round's mark (`seen`, `hard`) keeps a crop in the review queue: its listing shows it pending, at the
// revision before the marks that follow its last other event, as the old site never counted marks.
const shownState = (state: string | null) => state === 'seen' || state === 'hard' ? 'pending' : state;
// A flagged crop's issue is its last event's; `reading` is the name before the rename, `character`.
const ISSUE = (crop: string) => `(SELECT i.key FROM events e LEFT JOIN codes i ON i.field='issue' AND i.code=coalesce(e.kept_issue,e.issue)
    WHERE e.crop=${crop} ORDER BY e.revision DESC LIMIT 1)`;
const issueName = (issue: string | null) => issue === 'reading' ? 'character' : issue;
// What reviews say of the flagged and marked crops of a page: one `events` (crop, revision) range each.
export const reviewedQuery = () => `SELECT j.value AS crop,${MARKS('c')} AS marks,r.x,r.y,r.w,r.h,
  g.text AS char,h.text AS head,${WRITTEN('c.id')} AS written,${RELABELLED('c')} AS relabelled,
  CASE WHEN s.key='flagged' THEN ${ISSUE('j.value')} END AS issue
  FROM json_each(?) j JOIN crops c ON c.id=j.value JOIN codes s ON s.field='state' AND s.code=c.state
  LEFT JOIN reviews r ON r.crop=c.id LEFT JOIN graphemes g ON g.id=c.char LEFT JOIN graphemes h ON h.id=g.head`;
type Reviewed = { crop: number; marks: number; issue: string | null; x: number | null; y: number | null; w: number | null; h: number | null;
  char: string | null; head: string | null; written: number; relabelled: number };

/** Each crop as a run's page shows it, by id: its listing item, its box on the page, and its record's
 *  place on the page (`runPage`). A crop with no listing item is absent. */
async function runCrops(env: Env, ids: number[], ctx?: ExecutionContext): Promise<Map<number, { item: Json; whole: Json; page: Json | null }>> {
  const found = new Map<number, { item: Json; whole: Json; page: Json | null }>();
  if (!ids.length) return found;
  // The crops' rows, forms and reviews are read by id at once; the rows name the bundles to read.
  const bound = JSON.stringify(ids);
  const [rows, decided, reviewed] = await Promise.all([
    env.ATLAS.prepare(cropRowsQuery()).bind(bound).all<CropRow>().then(r => r.results),
    env.ATLAS.prepare(corpusFormsQuery()).bind(bound).all<Omit<UnitForm, 'id'> & { id: number }>().then(r => r.results),
    env.ATLAS.prepare(reviewedQuery()).bind(bound).all<Reviewed>().then(r => r.results)]);
  const pages = new Map(rows.map(row => [pageOf(row.id), row.rev]));
  const bundles = new Map(await Promise.all([...pages].map(async ([id, rev]) => [id, await bundle(env, id, rev)] as const)));
  const entries = new Map(ids.flatMap(id => {
    const entry = bundles.get(pageOf(id))?.bySlot.get(slotOf(id));
    return entry ? [[id, entry] as const] : [];
  }));
  const pointer = (entry: Entry) => ({ object: entry.record_place[0], offset: entry.record_place[1], size: entry.record_place[2] });
  const records = await readRecords(env, [...entries.values()].filter(entry => entry.record_place).map(pointer), ctx);
  // Each crop's whole record, in place of its bundle entry, so the listing reads nothing again.
  const given = new Map<number, Entry>();
  for (const [id, entry] of entries) {
    if (!entry.record_place) { given.set(id, entry); continue; }
    const record = records.get(recordKey(pointer(entry)));
    if (record) given.set(id, { ...record, slot: entry.slot, id: entry.id, ...(entry.retired ? { retired: true } : {}) });
  }
  const listed = [...given.keys()];
  const items = await cropItems(env, listed, { given, known: rows.filter(row => given.has(row.id)) });
  const forms = new Map(decided.map(row => [row.id, { ...row, id: publicId(row.id) } as UnitForm]));
  const crop = new Map(listed.map(id => [publicId(id), id]));
  const since = new Map(reviewed.map(row => [row.crop, row]));
  const reviewOf = (item: Json) => since.get(crop.get(item.id)!);
  const shownRecords = items.map(item => item.origin === 'corpus' ? formed(relabelledRecord(item, reviewOf(item)), forms.get(crop.get(item.id)!) ?? null, { codePoints }) : item);
  const filed = await underHeads(env, items.map((item, i) => ({ record: shownRecords[i], char: reviewOf(item)?.char ?? null, head: reviewOf(item)?.head ?? null })));
  const corpusPageKeys = [...new Set(
    [...given.entries()]
      .filter(([id, w]) => !bundles.get(pageOf(id))?.page && typeof w.source?.page_id === 'string' && w.source.page_id)
      .map(([, w]) => w.source.page_id as string),
  )];
  const corpusPages = corpusPageKeys.length
    ? new Map(await Promise.all(corpusPageKeys.map(async key => {
        try { return [key, (await corpusPageByKey(env, key, ctx))?.page ?? null] as const; }
        catch { return [key, null] as const; }
      })))
    : null;
  for (const [i, item] of items.entries()) {
    const id = crop.get(item.id)!, whole = given.get(id)!, review = since.get(id);
    const shown = review?.written && review.char ? writtenRecord(shownRecords[i], review.char, review.head) : filed[i];
    const page = bundles.get(pageOf(id))?.page ?? (typeof whole.source?.page_id === 'string' ? corpusPages?.get(whole.source.page_id) ?? null : null);
    found.set(id, { whole, page, item: { ...shown, state: shownState(shown.state), revision: shown.revision - (review?.marks ?? 0),
      // A corpus glyph's record names the page of its source; its row names the page the layout files it on.
      page_id: whole.page_id ?? shown.page_id,
      ...(review && review.x !== null ? {
        box: { x: review.x, y: review.y, w: review.w, h: review.h },
        box_pending: true,
        ...pendingPreviewFromBundle(whole, bundles.get(pageOf(id))?.page ?? null, { x: review.x, y: review.y!, w: review.w!, h: review.h! }),
      } : {}),
      ...(item.state === 'flagged' ? { issue: issueName(review?.issue ?? null) } : {}),
      crop_editable: isCropEditable(whole) } });
  }
  return found;
}

async function runOccurrences(env: Env, ctx: ExecutionContext, url: URL, timing: Timing) {
  const q = url.searchParams;
  const value = text(q.get('text'), 96, 'text', true)!;
  const parts = runCharacters(value);
  if (parts.length < 2 || parts.length > RUN_MAX) throw new Problem(422, `A run is two to ${RUN_MAX} characters.`);
  const document = text(q.get('document'), 256, 'document');
  const most = Math.floor(RUN_PAGE_CROPS / parts.length);
  const offset = integer(q, 'offset', 0), groups = handGroups(q);
  const sort = q.get('sort') === 'source' ? 'source' : q.get('sort') && q.get('sort') !== 'hand' ? null : 'hand';
  if (!sort) throw new Problem(422, 'Invalid sort.');
  // A written form of the run: as many characters, and a run of two or three, whose rows hold its text.
  const form = text(q.get('form'), 96, 'form');
  if (form && (parts.length > 3 || runCharacters(form).length !== parts.length)) throw new Problem(422, 'Invalid form.');
  // A page ends where the count does.
  if (offset >= RUN_COUNT_MAX) throw new Problem(404, 'A run does not page this far.');
  const limit = Math.min(integer(q, 'limit', Math.min(48, most), most), RUN_COUNT_MAX - offset);
  const stamps = await catalogueStamps(env), version = catalogueKey(stamps);
  timing.step('version');
  const key = new Request(`${url.origin}/atlas/runs?${new URLSearchParams({ text: value, document: document ?? '', form: form ?? '', hand: groups ? groups.join(',') : '', sort, limit: String(limit), offset: String(offset), v: version })}`);
  const cached = await caches.default.match(key);
  timing.step(cached ? 'cache-hit' : 'cache-miss');
  if (cached) return await cached.json() as Json;
  const size = parts.length;
  const [folded, book] = await Promise.all([runGraphemes(env, parts), bookId(env, document)]);
  const scope = book === null ? [] : [book];
  timing.step('graphemes');
  const span = (from: number, length: number) => folded.slice(from, from + length).join('');
  const db = env.ATLAS_RUNS;
  let anchor = 0;
  if (size > 3) {
    const probes = await db.batch(Array.from({ length: size - 2 }, (_, i) =>
      db.prepare(runProbeQuery(book !== null)).bind(...scope, span(i, 3)))) as D1Result<{ n: number }>[];
    const counts = probes.map(probe => probe.results[0].n);
    anchor = counts.indexOf(Math.min(...counts));
    timing.step('probe');
  }
  const { links } = runFrom(size, anchor);
  // Each crop of a written form is bound after the head its run's graphemes name there.
  const written = form ? runCharacters(form).flatMap((c, i) => [folded[i], c]) : [];
  const bound = [...links.map(i => span(i, 2)), ...scope, Math.min(size, 3), span(anchor, Math.min(size, 3)), ...written];
  const styled = (n: number) => [...bound, n];
  const occurrences = db.prepare(runOccurrencesQuery(size, anchor, book !== null, groups ? groups.length : 0, sort, Boolean(form))).bind(...(groups === null ? bound : [...bound, ...groups]), limit, offset);
  // The first page also counts each group, which counts the run as a whole or in the group chosen, names
  // its books, and lists the written forms a run of two or three gathers, whichever form is chosen.
  const first = offset ? [] : [
    ...HAND_NAMES.map(name => db.prepare(runCountQuery(size, anchor, book !== null, Boolean(form))).bind(...styled(HAND_ORDER[name]))),
    db.prepare(runWorksQuery(size, anchor, Boolean(form))).bind(...links.map(i => span(i, 2)), Math.min(size, 3), span(anchor, Math.min(size, 3)), ...written),
    ...(size <= 3 && book !== null ? [db.prepare(bookFormsQuery(size)).bind(...folded, size, span(0, size), book)] : []),
  ];
  const pub = publicationKey(stamps);
  const [[page, ...rest], shard] = await Promise.all([db.batch([occurrences, ...first]) as Promise<D1Result<any>[]>,
    !offset && size <= 3 && book === null ? runAnswer(env, formsShard(size, span(0, size)), pub, ctx) : null]);
  timing.step('rows');
  const found = page.results as ({ book: number } & Record<`m${number}`, number>)[];
  shadowRuns(env, ctx, 'occurrences', async pack => {
    const expected = found.map(row => [row.book, ...Array.from({ length: size }, (_, i) => row[`m${i}`])]);
    const actual = await pack.occurrences({ parts: folded, book, hands: groups, form: form ? runCharacters(form) : null,
      source: sort === 'source', offset, limit });
    return JSON.stringify(actual) === JSON.stringify(expected);
  });
  const hands = rest.slice(0, HAND_NAMES.length).map(result => result.results[0] as { n: number });
  const works = rest[HAND_NAMES.length]?.results as { book: number; n: number }[] | undefined;
  const forms = !offset && size <= 3 ? book === null
    ? ((shard?.[span(0, size)]?.[1] ?? []) as [string, number][]).map(([text, n]) => ({ text, n }))
    : rest[HAND_NAMES.length + 1].results as { text: string; n: number }[] : null;
  // The crops of one run stand on one page, so they share their book's dates.
  const crops = [...new Set(found.flatMap(row => Array.from({ length: size }, (_, i) => row[`m${i}`])))];
  const named = [...new Set([...found.map(row => row.book), ...(works ?? []).map(row => row.book)])];
  const [dating, records, books] = await Promise.all([timing.beside('dating', bookDating(env, found.map(row => row.book))),
    timing.beside('records', runCrops(env, crops, ctx)),
    timing.beside('works', bookMeta(env, named, publicationKey(stamps)))]);
  timing.step('reads');
  const items = found.flatMap(row => {
    const members = Array.from({ length: size }, (_, i) => records.get(row[`m${i}`]));
    if (!members.every(Boolean)) return [];
    const dated = dating.get(row.book), document = books.get(row.book)?.key ?? null;
    // An occurrence transcribed on みんなで翻刻 links to its page there, as a crop's inspector does: the
    // first of its crops that names one.
    const honkoku = members.map(c => honkokuPage(c!.item, document ?? c!.item.source?.document_id ?? null)).find(Boolean) ?? null;
    return [{ crops: members.map(c => ({ ...c!.item, crop_box: c!.whole.crop_box ?? null, dating: dated ?? {} })),
      vertical: true, page: runPage(members.map(c => c!.whole), members[0]!.page), honkoku_url: honkoku }];
  });
  const chosen = groups === null ? hands : groups.map(g => hands[g]);
  const counted = hands.length ? { n: chosen.reduce((sum, h) => sum + h.n, 0) } : undefined;
  const listedWorks = works && works.map(row => ({ id: books.get(row.book)?.key ?? null, title: books.get(row.book)?.title ?? null, count: row.n }))
    .filter((work): work is { id: string; title: string | null; count: number } => work.id !== null)
    .sort((a, b) => b.count - a.count || byCodePoint(a.id, b.id)).slice(0, RUN_WORKS_MAX);
  const body = { text: value, size, document, form, hand: groups === null ? 'all' : groups.map(g => HAND_NAMES[g]).join(','), sort, next_offset: offset + found.length, items,
    ...(counted && { total: Math.min(counted.n, RUN_COUNT_MAX), more: counted.n > RUN_COUNT_MAX, vertical: true,
      hands: Object.fromEntries(HAND_NAMES.map((name, i) => [name, Math.min(hands[i].n, RUN_COUNT_MAX)])), hand_groups: HAND_NAMES, works: listedWorks, forms }) };
  ctx.waitUntil(caches.default.put(key, Response.json(body, { headers: { 'cache-control': `public, max-age=${FACETS_TTL}` } })));
  return body;
}

// ---- The runs near one.

// The runs near one, to move between them: the shorter runs a trigram or four holds, the trigrams a pair
// begins, and the runs of the same length that begin with the same characters (a pair's first, a
// trigram's first two), most frequent first. The run is folded to its graphemes as its occurrences are
// (`runGraphemes`), and a prefix is one key range of the site's counts (`run_stats`), a row per grapheme
// sequence rather than one per occurrence, with the forms each gathers from the publication's forms
// shard, which all of one length share since they begin alike. The answer is kept at the edge per
// publication like the counts.
export const runRangeQuery = () => `SELECT graphemes AS text,n,2*down>=n AS vertical FROM run_stats
  WHERE size=? AND graphemes>=? AND graphemes<? AND graphemes<>? AND graphemes<>'' ORDER BY n DESC,graphemes LIMIT ${RUN_NEAR_MAX}`;
export const runHasQuery = () => 'SELECT graphemes AS text FROM run_stats WHERE size=? AND graphemes=?';
// Exact key lookups for iteration-mark (踊り字) equivalents and pre-checking 3-grams of longer ones.
export const runStatsInQuery = () => 'SELECT graphemes AS text,n,2*down>=n AS vertical FROM run_stats WHERE size=? AND graphemes IN (SELECT value FROM json_each(?))';
// Cap anchor rows BEFORE joining so a frequent trigram with zero matching extensions never scans past RUN_COUNT_MAX + 1 rows.
export function runLongCountQuery(size: number, anchor: number) {
  const { from } = runFrom(size, anchor);
  const bounded = from.replace(/^FROM runs a\b/, `FROM (SELECT first,second,third FROM runs WHERE size=3 AND graphemes=? LIMIT ${RUN_COUNT_MAX + 1}) a`);
  return `SELECT count(*) AS n FROM (SELECT 1 ${bounded} LIMIT ${RUN_COUNT_MAX + 1})`;
}
const RUN_LONG_ITERATION_MAX = 4;
async function runRelated(env: Env, ctx: ExecutionContext, url: URL) {
  const value = text(url.searchParams.get('text'), 96, 'text', true)!;
  const parts = runCharacters(value);
  if (parts.length < 2 || parts.length > RUN_MAX) throw new Problem(422, `A run is two to ${RUN_MAX} characters.`);
  const pub = await publication(env);
  const key = new Request(`${url.origin}/atlas/runs/related?${new URLSearchParams({ text: value, v: pub })}`);
  const cached = await caches.default.match(key);
  if (cached) return await cached.json() as Json;
  const db = env.ATLAS_RUNS;
  const size = parts.length, folded = await runGraphemes(env, parts), join = (from: number, to: number) => folded.slice(from, to).join('');
  const beyond = (prefix: string) => prefix + '\u{10FFFF}';
  const near = (length: number, prefix: string, except = '') => db.prepare(runRangeQuery()).bind(length, prefix, beyond(prefix), except);
  const whole = join(0, size);
  const lead = size === 2 ? join(0, 1) : join(0, 2);
  const inside = size === 3 || size === 4 ? [join(0, size - 1), join(1, size)] : [];
  const variants = odorijiVariants(folded, { maxLength: RUN_MAX }).map(v => ({ text: v, chars: runCharacters(v) }));
  const short2 = variants.filter(v => v.chars.length === 2).map(v => v.text);
  const short3 = variants.filter(v => v.chars.length === 3).map(v => v.text);
  const longVars = variants.filter(v => v.chars.length >= 4 && v.chars.length <= RUN_MAX);
  const longTris = [...new Set(longVars.flatMap(v => Array.from({ length: v.chars.length - 2 }, (_, i) => v.chars.slice(i, i + 3).join(''))))];
  const empty = db.prepare('SELECT 1 WHERE 0');
  const batch = await db.batch([
    size === 2 ? near(3, whole) : empty,
    size === 2 || size === 3 ? near(size, lead, whole) : empty,
    short2.length ? db.prepare(runStatsInQuery()).bind(2, JSON.stringify(short2)) : empty,
    short3.length ? db.prepare(runStatsInQuery()).bind(3, JSON.stringify(short3)) : empty,
    longTris.length ? db.prepare(runStatsInQuery()).bind(3, JSON.stringify(longTris)) : empty,
    ...inside.map(part => db.prepare(runHasQuery()).bind(size - 1, part)),
  ]) as D1Result<any>[];
  const [longer, siblings, iter2, iter3, triStats, ...held] = batch;
  // Longer iteration-mark equivalents (e.g. つれ〲 → つれづれ) are counted only when every constituent
  // 3-gram exists in `run_stats`, anchored on its rarest 3-gram (with anchor reads bounded to RUN_COUNT_MAX + 1).
  const triCount = new Map((triStats.results as { text: string; n: number }[]).map(row => [row.text, row.n]));
  const longCandidates = longVars.flatMap(v => {
    const tris = Array.from({ length: v.chars.length - 2 }, (_, i) => v.chars.slice(i, i + 3).join(''));
    if (!tris.every(tri => triCount.has(tri))) return [];
    const counts = tris.map(tri => triCount.get(tri)!);
    const anchor = counts.indexOf(Math.min(...counts));
    return [{ ...v, anchor }];
  }).slice(0, RUN_LONG_ITERATION_MAX);
  const longCounts = longCandidates.length
    ? await db.batch(longCandidates.map(c => {
      const { links } = runFrom(c.chars.length, c.anchor);
      const span = (from: number, len: number) => c.chars.slice(from, from + len).join('');
      return db.prepare(runLongCountQuery(c.chars.length, c.anchor)).bind(span(c.anchor, 3), ...links.map(i => span(i, 2)));
    })) as D1Result<{ n: number }>[]
    : [];
  shadowRuns(env, ctx, 'related', async pack => {
    const near = async (n: number, prefix: string, except = '') => (await pack.counts(prefix, n))
      .filter(r => r.text !== except).sort((a, b) => b.n - a.n || byCodePoint(a.text, b.text)).slice(0, RUN_NEAR_MAX);
    const same = (rows: Json[], expected: Json[]) => rows.length === expected.length &&
      rows.every((r, i) => r.text === expected[i].text && r.n === expected[i].n && r.vertical === expected[i].vertical);
    if (size === 2 && !same(await near(3, whole), longer.results)) return false;
    if (size <= 3 && !same(await near(size, lead, whole), siblings.results)) return false;
    for (const [i, key] of inside.entries()) {
      const exists = (await pack.counts(key, size - 1)).some(r => r.text === key);
      if (exists !== Boolean(held[i].results.length)) return false;
    }
    for (const [n, terms, result] of [[2, short2, iter2], [3, short3, iter3]] as const) {
      for (const key of terms) {
        const row = (await pack.counts(key, n)).find(r => r.text === key);
        if (row?.n !== result.results.find((r: Json) => r.text === key)?.n) return false;
      }
    }
    for (const key of longTris) {
      if ((await pack.counts(key, 3)).find(r => r.text === key)?.n !== triCount.get(key)) return false;
    }
    for (const [i, candidate] of longCandidates.entries()) {
      const cap = RUN_COUNT_MAX + 1;
      const matches = await pack.occurrences({ parts: candidate.chars, book: null, hands: null, form: null,
        source: false, offset: 0, limit: cap }, { anchor: candidate.anchor, cap });
      if (matches.length !== longCounts[i].results[0].n) return false;
    }
    return true;
  });
  // Deduplicate R2 form-shard reads across longer, siblings, and short iteration-mark hits.
  const shards = new Map<string, Promise<Json | null>>();
  const readShard = (name: string) => {
    let pending = shards.get(name);
    if (!pending) shards.set(name, pending = runAnswer(env, name, pub, ctx));
    return pending;
  };
  const iter2Rows = iter2.results as { text: string; n: number; vertical: number }[];
  const iter3Rows = iter3.results as { text: string; n: number; vertical: number }[];
  const [longerForms, siblingForms, iter2Shards, iter3Shards] = await Promise.all([
    size === 2 ? readShard(formsShard(3, whole)) : null,
    size === 2 || size === 3 ? readShard(formsShard(size, lead)) : null,
    Promise.all(iter2Rows.map(row => readShard(formsShard(2, row.text)))),
    Promise.all(iter3Rows.map(row => readShard(formsShard(3, row.text)))),
  ]);
  const shown = (rows: Json[], shard: Json | null) => rows.map(row => ({ ...row, vertical: Boolean(row.vertical), forms: shard?.[row.text]?.[0] ?? 0 }));
  const iteration = [
    ...iter2Rows.map((row, i) => ({ text: row.text, n: row.n, vertical: Boolean(row.vertical), forms: iter2Shards[i]?.[row.text]?.[0] ?? 0 })),
    ...iter3Rows.map((row, i) => ({ text: row.text, n: row.n, vertical: Boolean(row.vertical), forms: iter3Shards[i]?.[row.text]?.[0] ?? 0 })),
    ...longCandidates.flatMap((c, i) => {
      const n = longCounts[i]?.results?.[0]?.n ?? 0;
      return n > 0 ? [{ text: c.text, n: Math.min(n, RUN_COUNT_MAX), ...(n > RUN_COUNT_MAX ? { more: true } : {}), vertical: true, forms: 0 }] : [];
    }),
  ].sort((a, b) => b.n - a.n || byCodePoint(a.text, b.text)).slice(0, RUN_NEAR_MAX);
  const body = { text: value, size, lead, iteration, inside: held.flatMap(result => result.results.map((row: Json) => row.text as string)),
    longer: size === 2 ? shown(longer.results, longerForms) : [], siblings: size === 2 || size === 3 ? shown(siblings.results, siblingForms) : [], limit: RUN_NEAR_MAX };
  ctx.waitUntil(caches.default.put(key, Response.json(body, { headers: { 'cache-control': `public, max-age=${FACETS_TTL}` } })));
  return body;
}

// ---- A book's characters, for other sites.

// A book's characters in source order (`book_characters`, migration 0005), each with what the site
// shows of it. Whether the site shows an occurrence with its review state is derived as it is read: a
// collected crop always, a corpus glyph once a round showed, skipped or reviewed it (`seen_crop`, the
// `skips` key, `events` (crop, revision)). A shown crop gives its current character, state, revision and issue: a
// round's mark shows as pending, at the revision before the marks that follow its last other event, and
// a flagged crop's issue is its last event's (`reading`, the name before the rename, as `character`).
// One page costs a key range of `book_characters`, one `crops` row per occurrence and those probes.
const CHARACTERS_PAGE = 1000;
export const bookCharactersQuery = () => `SELECT c.ord,c.crop,c.unit,c.data,g.text AS character,s.key AS state,k.revision-${MARKS('k')} AS revision,
  CASE WHEN s.key='flagged' THEN ${ISSUE('c.crop')} END AS issue,
  (k.kind=0 OR (k.kind=1 AND (EXISTS (SELECT 1 FROM seen WHERE crop=c.crop) OR EXISTS (SELECT 1 FROM skips WHERE crop=c.crop)
    OR EXISTS (SELECT 1 FROM events WHERE crop=c.crop)))) AS shown
  FROM book_characters c LEFT JOIN crops k ON k.id=c.crop LEFT JOIN codes s ON s.field='state' AND s.code=k.state
  LEFT JOIN graphemes g ON g.id=k.char WHERE c.book=?1 AND c.ord>=?2 ORDER BY c.ord LIMIT ?3`;
type CharacterRow = { ord: number; crop: number | null; unit: string | null; data: string; character: string | null; state: string | null; revision: number | null;
  issue: string | null; shown: number | null };
// Other sites read this listing from the browser, so it is served to any origin, errors included. The
// edge copy is keyed by the catalogue version, so any review makes a new key; browsers revalidate every
// time.
const OPEN = { 'access-control-allow-origin': '*' };
// A publication is named by the second it was made (`20261019T130411Z`); `published_at` writes it as an
// ISO 8601 time.
const publishedAt = (pub: string) => pub.replace(/^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$/, '$1-$2-$3T$4:$5:$6+00:00');
async function documentCharacters(env: Env, url: URL, document: string, ctx: ExecutionContext) {
  const key = new Request(`${url.origin}${url.pathname}?v=${encodeURIComponent(await catalogueVersion(env))}`);
  const served = (body: BodyInit | null) => new Response(body, { headers: { 'content-type': 'application/json',
    'cache-control': 'no-cache', 'x-content-type-options': 'nosniff', ...OPEN } });
  const cached = await caches.default.match(key);
  if (cached) return served(cached.body);
  const book = await bookId(env, document);
  const rows: CharacterRow[] = [];
  for (let from = 0; ; ) {
    const page = (await env.ATLAS.prepare(bookCharactersQuery()).bind(book, from, CHARACTERS_PAGE).all<CharacterRow>()).results;
    rows.push(...page);
    if (page.length < CHARACTERS_PAGE) break;
    from = page[page.length - 1].ord + 1;
  }
  if (!rows.length) throw new Problem(404, 'No characters are published for this document.');
  const characters = rows.map(r => {
    // An occurrence of a unit the site never had is named by its text id.
    const d = JSON.parse(r.data), unit = r.crop === null ? r.unit : publicId(r.crop);
    if (!r.shown) return { ...d, unit, atlas: false };
    const label = r.character ?? d.label, state = shownState(r.state);
    // A label a reviewer changed or confirmed on the site is the review's, not its first source's.
    const source = label !== d.label || state === 'checked' ? 'review' : d.source;
    return { ...d, unit, atlas: true, label, source, state, revision: r.revision, issue: issueName(r.issue) };
  });
  const pointer = await currentPointer(env).catch(() => null);
  const body = JSON.stringify({ document, published_at: pointer ? publishedAt(pointer.pub) : null, characters });
  ctx.waitUntil(caches.default.put(key, new Response(body, { headers: { 'content-type': 'application/json', 'cache-control': 'public, max-age=60' } })));
  return served(body);
}

// ---- A review's write.

/** The write a review makes when it changes a crop's written character: the crop's `run_written` row,
 *  one row in glyph-atlas-v3-runs, so its runs show it as written at once. A character that is its
 *  runs' head is written too and reads the same; the next publication drops the row. An unchanged row
 *  is not written. */
export const writtenStatement = (env: Env, crop: number, char: string) => env.ATLAS_RUNS.prepare(
  'INSERT INTO run_written(crop,char) VALUES(?,?) ON CONFLICT(crop) DO UPDATE SET char=excluded.char WHERE char<>excluded.char').bind(crop, char);

// ---- A grapheme claim's write.

// Crops as their runs fold them: the head of the family of the grapheme a holding claim reads one as,
// on its effective cut (`filedClaimsQuery`), else of its character's family, else its own family; and
// the character it is written with. One primary-key read and one `current_claim_crop` probe a crop.
export const runHeadsQuery = () => `SELECT k.id,g.text AS char,coalesce(h.text,g.text,f.text) AS head,
  (SELECT c.object FROM current_claims c INDEXED BY current_claim_crop LEFT JOIN reviews r ON r.crop=k.id WHERE c.crop=k.id AND c.predicate='has_grapheme'
    AND c.scope='' AND c.slot='' AND c.object IS NOT NULL AND c.status IN (${FILING.map(s => `'${s}'`).join(',')})
    AND c.cut=k.cut+(r.x IS NOT NULL)) AS claimed
  FROM json_each(?) j JOIN crops k ON k.id=j.value LEFT JOIN graphemes g ON g.id=k.char LEFT JOIN graphemes h ON h.id=g.head
  LEFT JOIN graphemes f ON f.id=k.family`;
// Every run a crop is in: those it starts (`run_first`), the pairs it ends (`run_second`), and the
// trigrams it is second or third in, which start where a pair ending at it, or the pair before that
// one, starts. A trigram's crops are each a pair, as publication writes them.
export const cropRunsQuery = () => `SELECT r.* FROM runs r WHERE r.first=?1
  UNION ALL SELECT r.* FROM runs r INDEXED BY run_second WHERE r.second=?1 AND r.size=2
  UNION ALL SELECT t.* FROM runs p INDEXED BY run_second CROSS JOIN runs t ON t.first=p.first WHERE p.second=?1 AND p.size=2 AND +t.size=3 AND +t.second=?1
  UNION ALL SELECT t.* FROM runs p INDEXED BY run_second CROSS JOIN runs q INDEXED BY run_second ON q.second=p.first AND q.size=2 CROSS JOIN runs t ON t.first=q.first
    WHERE p.second=?1 AND p.size=2 AND +t.size=3 AND +t.third=?1`;
/** The statements that move one run to another key and its counts with it: the run moves only from
 *  the key it was read under, and each count follows only a move that happened (`changes()` names the
 *  rows the statement before changed), so a move another write made first is neither undone nor
 *  counted twice. The first statement's change count tells whether this one moved the run. */
export const runMoveStatements = (db: D1Database, run: { size: number; graphemes: string; hand: number; shuffle: number; first: number }, graphemes: string) => [
  db.prepare('UPDATE OR IGNORE runs SET graphemes=? WHERE size=? AND graphemes=? AND hand=? AND shuffle=? AND first=?')
    .bind(graphemes, run.size, run.graphemes, run.hand, run.shuffle, run.first),
  db.prepare(`INSERT INTO run_stats(size,graphemes,n,down) SELECT ?,?,1,1 WHERE changes()=1
    ON CONFLICT(size,graphemes) DO UPDATE SET n=n+1,down=down+1`).bind(run.size, graphemes),
  db.prepare('UPDATE run_stats SET n=n-1,down=down-1 WHERE size=? AND graphemes=? AND changes()=1').bind(run.size, run.graphemes),
  db.prepare('DELETE FROM run_stats WHERE size=? AND graphemes=? AND n<=0').bind(run.size, run.graphemes)];
type RunRow = { size: number; graphemes: string; hand: number; shuffle: number; first: number; second: number; third: number | null; book: number };
type RunHead = { id: number; char: string | null; head: string | null; claimed: string | null };
/** File a crop's runs under the grapheme it is read as now, after a write moved its grapheme claim:
 *  the crop folds to the head of the grapheme a holding claim reads it as, else of its own family, and
 *  each other crop of a run that a claim reads keeps that claim's; the rest keep what their runs hold.
 *  Each run whose graphemes change moves to its new key with its counts, and is named with the crop in
 *  `run_moves`, from which the publisher takes it and files it again from the claims as they then
 *  stand. The crop's `run_written` row names its character while that is not the head its runs fold
 *  it to. A run moved by another write meanwhile is read and filed again. The site's and books' grids
 *  and forms are the publication's answers, and count the move from the next one. */
export async function refileRuns(env: Env, crop: number): Promise<void> {
  for (let attempt = 0; attempt < 3; attempt++) {
    const rows = (await env.ATLAS_RUNS.prepare(cropRunsQuery()).bind(crop).all<RunRow>()).results;
    if (!rows.length) return;
    const members = (run: RunRow) => [run.first, run.second, run.third].slice(0, run.size) as number[];
    const found = (await env.ATLAS.prepare(runHeadsQuery()).bind(JSON.stringify([...new Set(rows.flatMap(members))])).all<RunHead>()).results;
    const claimed = await keyHeads(env, found.flatMap(r => r.claimed ? [r.claimed] : []), { fresh: true });
    const heads = new Map(found.flatMap(r => r.claimed ? [[r.id, keyText(claimed.get(r.claimed)!)] as const] : r.id === crop && r.head !== null ? [[r.id, r.head] as const] : []));
    const own = found.find(r => r.id === crop);
    if (!own) return;
    const moved = rows.flatMap(run => {
      const parts = runCharacters(run.graphemes);
      if (parts.length !== run.size) return [];
      const graphemes = members(run).map((id, i) => heads.get(id) ?? parts[i]).join('');
      return graphemes === run.graphemes ? [] : [{ run, graphemes }];
    });
    if (!moved.length) return;
    const db = env.ATLAS_RUNS;
    const statements = moved.flatMap(({ run, graphemes }) => runMoveStatements(db, run, graphemes));
    statements.push(...moved.map(({ run }) => db.prepare('INSERT OR IGNORE INTO run_moves(first,size,crop) VALUES(?,?,?)').bind(run.first, run.size, crop)));
    const head = heads.get(crop);
    if (own.char !== null && head !== undefined && own.char !== head) statements.push(writtenStatement(env, crop, own.char));
    else if (own.char !== null) statements.push(db.prepare('DELETE FROM run_written WHERE crop=?').bind(crop));
    const results = await db.batch(statements);
    // A run another write moved between the read and the batch is left as that write left it: read again.
    if (moved.every((_, i) => results[i * 4].meta.changes === 1)) return;
  }
}

/** The routes of this module, or null for a path it does not serve. */
export async function runsRoute(env: Env, ctx: ExecutionContext, url: URL): Promise<Response | null> {
  const path = url.pathname;
  const counted = path.match(/^\/atlas\/ngrams\/(\d+)$/);
  if (counted) return json(await ngrams(env, ctx, url, ngramSize(counted[1])));
  if (path === '/atlas/runs/related') return json(await runRelated(env, ctx, url));
  if (path === '/atlas/runs') {
    const timing = new Timing(), body = await runOccurrences(env, ctx, url, timing);
    return json(body, 200, { 'server-timing': timing.header() });
  }
  const document = path.match(/^\/atlas\/documents\/([^/]+)\/characters$/);
  if (document) {
    let id: string;
    try { id = decodeURIComponent(document[1]) } catch { throw new Problem(404, 'No characters are published for this document.') }
    return await documentCharacters(env, url, id, ctx);
  }
  return null;
}
