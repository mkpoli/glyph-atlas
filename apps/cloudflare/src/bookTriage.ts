// Per-book pending crop triage feed: serves one book's unreviewed collected crops sorted by
// character frequency (`label`), held suspect score (`suspect`), or page reading order (`reading`),
// together with character-family candidates for inline relabelling.
import { bundle, cropId, PAGE, pageOf, publicId } from './atlas3';
import { listingItems, marksOf, suspectOf } from './atlas3Listing';
import { Problem } from './busy';
import { integer } from './input';
import { orderPageUnits, pageSeq } from './pageOrder';
import { getPageOrder } from './routes/pageCrops';

type Json = Record<string, any>;
export type TriageSort = 'label' | 'suspect' | 'reading';
export type TriageGraphemeFilter = '' | 'has' | 'none';

type BookRow = { id: number; key: string; title: string | null };
type PageRow = { id: number; key: string; rev: number };
type TriageCropRow = {
  id: number;
  char: number | null;
  label: string | null;
  head: number | null;
  sp: number | null;
  slabel: string | null;
  sbox: string | null;
  sbasis: string | null;
  rx: number | null;
};

export const TRIAGE_MAX_CROPS = 50_000;
export const TRIAGE_DEFAULT_LIMIT = 120;
export const TRIAGE_MAX_LIMIT = 200;

/** Pending collected crops of one book with their grapheme, suspect score, and pending-redraw check.
 *  Driven by `crop_book` with primary-key lookups only, capped at `TRIAGE_MAX_CROPS + 1` so oversized
 *  books never trigger unbounded D1 reads or temp B-trees. */
export const bookTriageCropsQuery = (g: TriageGraphemeFilter = '') => `SELECT c.id,c.char,g.text AS label,g.head AS head,
  s.p AS sp,s.label AS slabel,s.box AS sbox,s.basis AS sbasis,r.x AS rx
  FROM crops c
  LEFT JOIN graphemes g ON g.id=c.char
  LEFT JOIN suspects s ON s.crop=c.id
  LEFT JOIN reviews r ON r.crop=c.id
  WHERE c.book=? AND c.kind<2 AND c.kind=0 AND c.state=0${g === 'has' ? ' AND c.char IS NOT NULL' : g === 'none' ? ' AND c.char IS NULL' : ''}
  LIMIT ${TRIAGE_MAX_CROPS + 1}`;

/** Character-family candidates for the grapheme heads appearing on one triage page (bounded by `limit`). */
export const triageFamiliesQuery = () => `SELECT head,text FROM graphemes
  WHERE head IN (SELECT value FROM json_each(?))`;

export function parseTriageSort(raw: string | null): TriageSort {
  if (!raw || raw === 'label') return 'label';
  if (raw === 'suspect' || raw === 'reading') return 'suspect' === raw ? 'suspect' : 'reading';
  throw new Problem(422, 'Unsupported triage sort. Use label, suspect or reading.');
}

export function parseTriageGrapheme(raw: string | null): TriageGraphemeFilter {
  if (!raw) return '';
  if (raw === 'has' || raw === 'none') return raw;
  throw new Problem(422, 'Unsupported grapheme filter. Use has or none.');
}

function heldScore(row: TriageCropRow): number | null {
  if (row.sp === null || row.label === null || row.slabel !== row.label) return null;
  if (row.rx !== null && (row.sbasis === 'form' || row.sbasis === 'cut' || row.sbox === null)) return null;
  return row.sp;
}

const json = (value: unknown, status = 200) => Response.json(value, {
  status,
  headers: {
    'cache-control': 'no-store',
    'x-content-type-options': 'nosniff',
    'x-robots-tag': 'noindex',
  },
});

export async function triageBook(env: Env, url: URL, key: string): Promise<Response> {
  const sort = parseTriageSort(url.searchParams.get('sort'));
  const g = parseTriageGrapheme(url.searchParams.get('g'));
  const limit = integer(url.searchParams, 'limit', TRIAGE_DEFAULT_LIMIT, TRIAGE_MAX_LIMIT);
  if (limit < 1) throw new Problem(422, 'Invalid limit.');
  const rawOffset = url.searchParams.get('offset');
  const offset = rawOffset === null || rawOffset === '' ? 0 : Number(rawOffset);
  if (!Number.isSafeInteger(offset) || offset < 0) throw new Problem(422, 'Invalid offset.');
  if (offset > TRIAGE_MAX_CROPS) throw new Problem(404, 'Offset out of range.');

  const book = await env.ATLAS.prepare('SELECT id,key,title FROM books WHERE key=?').bind(key).first<BookRow>();
  if (!book) throw new Problem(404, `No book ${key}.`);

  const [pagesResult, cropsResult] = await env.ATLAS.batch([
    env.ATLAS.prepare("SELECT id,key,rev FROM pages WHERE book=? AND substr(key,1,7)<>'corpus:'").bind(book.id),
    env.ATLAS.prepare(bookTriageCropsQuery()).bind(book.id),
  ]);

  const scans = pagesResult.results as PageRow[];
  const orderedPages = scans
    .map(row => ({ row, seq: pageSeq(row.key) }))
    .sort((a, b) => (a.seq ?? Number.MAX_SAFE_INTEGER) - (b.seq ?? Number.MAX_SAFE_INTEGER) || a.row.id - b.row.id);
  const pageRank = new Map<number, number>();
  const pageNum = new Map<number, number>();
  orderedPages.forEach(({ row, seq }, idx) => {
    pageRank.set(row.id, idx);
    pageNum.set(row.id, seq ?? idx + 1);
  });

  const all = cropsResult.results as TriageCropRow[];
  let truncated = all.length > TRIAGE_MAX_CROPS;
  const rows = truncated ? all.slice(0, TRIAGE_MAX_CROPS) : all;

  let recognisedCount = 0;
  let unrecognisedCount = 0;
  for (const row of rows) {
    if (row.char !== null) recognisedCount++;
    else unrecognisedCount++;
  }

  let targetRows = g === 'has'
    ? rows.filter(row => row.char !== null)
    : g === 'none'
      ? rows.filter(row => row.char === null)
      : rows;

  // Oversized books (>TRIAGE_MAX_CROPS pending) can hide matching crops past the initial cap;
  // re-query with the bounded SQL predicate so filtering never falsely reports zero matches.
  if (truncated && g) {
    const filteredResult = await env.ATLAS.prepare(bookTriageCropsQuery(g)).bind(book.id).all<TriageCropRow>();
    const filteredAll = filteredResult.results as TriageCropRow[];
    const filteredTruncated = filteredAll.length > TRIAGE_MAX_CROPS;
    targetRows = filteredTruncated ? filteredAll.slice(0, TRIAGE_MAX_CROPS) : filteredAll;
    if (g === 'has') recognisedCount = Math.max(recognisedCount, targetRows.length);
    else unrecognisedCount = Math.max(unrecognisedCount, targetRows.length);
    truncated = truncated || filteredTruncated;
  }

  const decorated = targetRows.map(row => {
    const pid = pageOf(row.id);
    return {
      row,
      score: heldScore(row),
      rank: pageRank.get(pid) ?? Number.MAX_SAFE_INTEGER,
      pageNo: pageNum.get(pid) ?? null,
    };
  });

  let suspectCount = 0;
  for (const item of decorated) if (item.score !== null) suspectCount++;

  if (sort === 'label') {
    const freq = new Map<string, number>();
    for (const { row } of decorated) {
      if (row.label) freq.set(row.label, (freq.get(row.label) ?? 0) + 1);
    }
    decorated.sort((a, b) => {
      const al = a.row.label, bl = b.row.label;
      if (al === null && bl !== null) return 1;
      if (al !== null && bl === null) return -1;
      if (al !== null && bl !== null && al !== bl) {
        const diff = (freq.get(bl) ?? 0) - (freq.get(al) ?? 0);
        if (diff !== 0) return diff;
        return al < bl ? -1 : 1;
      }
      return a.rank - b.rank || a.row.id - b.row.id;
    });
  } else if (sort === 'suspect') {
    decorated.sort((a, b) => {
      const aHas = a.score !== null ? 1 : 0, bHas = b.score !== null ? 1 : 0;
      if (aHas !== bHas) return bHas - aHas;
      if (a.score !== null && b.score !== null && a.score !== b.score) return b.score - a.score;
      return a.rank - b.rank || a.row.id - b.row.id;
    });
  } else {
    decorated.sort((a, b) => a.rank - b.rank || a.row.id - b.row.id);
  }

  const total = decorated.length;
  let slice: typeof decorated;
  if (sort === 'reading') {
    const byPage = new Map<number, typeof decorated>();
    for (const item of decorated) {
      const pid = pageOf(item.row.id);
      const list = byPage.get(pid);
      if (list) list.push(item);
      else byPage.set(pid, [item]);
    }
    const pageRowById = new Map(orderedPages.map(({ row }) => [row.id, row]));
    const pageOrderIds = [...byPage.keys()].sort((a, b) => (pageRank.get(a) ?? Number.MAX_SAFE_INTEGER) - (pageRank.get(b) ?? Number.MAX_SAFE_INTEGER) || a - b);
    slice = [];
    let cursor = 0;
    for (const pid of pageOrderIds) {
      const group = byPage.get(pid)!;
      const end = cursor + group.length;
      if (end <= offset) { cursor = end; continue; }
      if (cursor >= offset + limit) break;
      const pRow = pageRowById.get(pid);
      let orderedGroup = group;
      if (pRow) {
        const [read, savedOrder] = await Promise.all([
          bundle(env, pRow.id, pRow.rev),
          getPageOrder(env, pRow.key),
        ]);
        const bySlot = read?.bySlot;
        const textToSlot = bySlot ? new Map([...bySlot.values()].map(e => [e.id, e.slot])) : null;
        const byId = new Map(group.map(item => [item.row.id, item]));
        const published: typeof decorated = [];
        const seen = new Set<number>();
        if (textToSlot && Array.isArray(read?.page?.crops)) {
          for (const textId of read.page.crops as string[]) {
            const s = textToSlot.get(textId);
            if (s === undefined) continue;
            const cid = cropId(pRow.id, s);
            const found = byId.get(cid);
            if (found && !seen.has(cid)) { seen.add(cid); published.push(found); }
          }
        }
        for (const item of group) {
          if (!seen.has(item.row.id)) { seen.add(item.row.id); published.push(item); }
        }
        const units = published.map(item => {
          const entry = bySlot?.get(item.row.id % PAGE);
          return {
            id: publicId(item.row.id),
            line_id: typeof entry?.line_id === 'string' && entry.line_id ? entry.line_id : null,
            box: entry?.box ?? null,
            item,
          };
        });
        orderedGroup = orderPageUnits(units, {
          savedIds: savedOrder?.crop_ids ?? null,
          writingMode: read?.page?.writing_mode,
        }).map(u => u.item);
      }
      const startInGroup = Math.max(0, offset - cursor);
      const take = Math.min(orderedGroup.length - startInGroup, (offset + limit) - (cursor + startInGroup));
      slice.push(...orderedGroup.slice(startInGroup, startInGroup + take));
      cursor = end;
    }
  } else {
    slice = decorated.slice(offset, offset + limit);
  }
  const sliceIds = slice.map(d => d.row.id);
  const pageNoById = new Map<number, number | null>(slice.map(d => [d.row.id, d.pageNo]));
  const headByLabel = new Map<string, number>();
  for (const { row } of slice) {
    if (row.label && row.head !== null && !headByLabel.has(row.label)) {
      headByLabel.set(row.label, row.head);
    }
  }

  const heads = [...new Set(headByLabel.values())];
  const [items, marks, familyResult] = await Promise.all([
    sliceIds.length ? listingItems(env, sliceIds) : Promise.resolve([]),
    sliceIds.length ? marksOf(env, sliceIds) : Promise.resolve(new Map()),
    heads.length
      ? env.ATLAS.prepare(triageFamiliesQuery()).bind(JSON.stringify(heads)).all<{ head: number; text: string }>()
      : Promise.resolve({ results: [] as { head: number; text: string }[] }),
  ]);

  const byHead = new Map<number, string[]>();
  for (const row of familyResult.results) {
    let list = byHead.get(row.head);
    if (!list) { list = []; byHead.set(row.head, list); }
    list.push(row.text);
  }
  const families: Record<string, string[]> = {};
  for (const [label, head] of headByLabel) {
    const members = byHead.get(head);
    if (members && members.length > 1) families[label] = members;
  }

  const enriched: Json[] = items.map((item, idx) => {
    const cid = sliceIds[idx];
    const pageNo = pageNoById.get(cid);
    const suspect = suspectOf(marks.get(cid)?.suspect, item);
    return {
      ...item,
      suspect,
      ...(pageNo != null && item.page_number == null ? { page_number: pageNo } : {}),
    };
  });

  const nextOffset = offset + limit < total ? offset + limit : null;
  return json({
    book: { id: book.key, title: book.title },
    sort,
    g: g || null,
    total,
    truncated,
    suspect_count: suspectCount,
    recognised_count: recognisedCount,
    unrecognised_count: unrecognisedCount,
    offset,
    limit,
    next_offset: nextOffset,
    items: enriched,
    families,
  });
}
