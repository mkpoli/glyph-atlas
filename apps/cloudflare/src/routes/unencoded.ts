import { cropItems, publicId } from '../atlas3';
import { Problem } from '../busy';
import { idsCharacter } from '../category';
import { candidatesOf, workingSet, type CandidateIndex } from '../irgWorkingSet';
import { charactersOfDescription, encodedOfDescription, structureCanonTables } from '../structureCanon';

const DESCRIBED_START = '\u2FF0';
const DESCRIBED_END = '\u3000';
const SUBTRACT_START = '\u31EF';
const SUBTRACT_END = '\u31F0';
const UNENCODED_CHUNK = 64;
const UNENCODED_MAX_CHUNKS = 5;
// A kind of evidence leaves few rows of a chunk, and sorts them out before the costlier checks.
const EVIDENCE_CHUNK = 256;
const UNENCODED_MAX_LIMIT = 48;
const MAX_CURSOR_LEN = 512;

// Complete CJK Radicals Supplement (U+2E80..U+2EFF) -> standard IDS component ideographs.
// Used when checking whether a stored IDS string is already encoded in Unicode and when matching
// against IRG Working Set 2024 descriptions, since some imported corpora emit radical code points.
const RADICAL_EQUIV: Record<string, string> = {
  '⺁': '厂', '⺂': '乛', '⺃': '乚', '⺄': '乙', '⺅': '亻', '⺆': '冂', '⺇': '几', '⺈': '𠂊',
  '⺉': '刂', '⺊': '卜', '⺋': '㔾', '⺌': '小', '⺍': '小', '⺎': '兀', '⺏': '尣', '⺐': '尢', '⺑': '尣',
  '⺒': '巳', '⺓': '幺', '⺔': '彑', '⺕': '彐', '⺖': '忄', '⺗': '㣺', '⺘': '扌', '⺙': '攵',
  '⺛': '旡', '⺜': '日', '⺝': '月', '⺞': '歺', '⺟': '母', '⺠': '民', '⺡': '氵', '⺢': '氺',
  '⺣': '灬', '⺤': '爫', '⺥': '爪', '⺦': '丬', '⺧': '牛', '⺨': '犭', '⺩': '王', '⺪': '𤴔',
  '⺫': '罒', '⺬': '礻', '⺭': '礻', '⺮': '竹', '⺯': '糹', '⺰': '纟', '⺱': '罓', '⺲': '罒',
  '⺳': '网', '⺴': '网', '⺵': '𦉪', '⺶': '羊', '⺷': '羊', '⺸': '羋', '⺹': '耂', '⺺': '肀',
  '⺻': '聿', '⺼': '月', '⺽': '臼', '⺾': '艹', '⺿': '艹', '⻀': '艹', '⻁': '虍', '⻂': '衤',
  '⻃': '覀', '⻄': '西', '⻅': '见', '⻆': '角', '⻇': '角', '⻈': '讠', '⻉': '贝', '⻊': '𧾷',
  '⻋': '车', '⻌': '辶', '⻍': '辶', '⻎': '辶', '⻏': '阝', '⻐': '钅', '⻑': '長', '⻒': '镸',
  '⻓': '长', '⻔': '门', '⻕': '𨸏', '⻖': '阝', '⻗': '雨', '⻘': '青', '⻙': '韦', '⻚': '页',
  '⻛': '风', '⻜': '飞', '⻝': '食', '⻞': '𩙿', '⻟': '飠', '⻠': '饣', '⻡': '𩠐', '⻢': '马',
  '⻣': '骨', '⻤': '鬼', '⻥': '鱼', '⻦': '鸟', '⻧': '卤', '⻨': '麦', '⻩': '黄', '⻪': '黾',
  '⻫': '斉', '⻬': '齊', '⻭': '歯', '⻮': '齿', '⻯': '竜', '⻰': '龙', '⻱': '龜', '⻲': '亀',
  '⻳': '龟',
};

/** Normalize CJK Radicals Supplement (U+2E80–U+2EFF) and Kangxi Radicals (U+2F00–U+2FDF)
 *  to their standard CJK Unified Ideograph components. */
export function normalizeIdsRadicals(ids: string, fleshAs: '月' | '肉' = '月'): string {
  return [...ids].map(ch => {
    if (ch === '⺼') return fleshAs;
    const mapped = RADICAL_EQUIV[ch];
    if (mapped) return mapped;
    if (ch >= '\u2F00' && ch <= '\u2FDF') return ch.normalize('NFKC');
    return ch;
  }).join('');
}

const isSingleEncodedChar = (value: unknown): value is string => {
  if (typeof value !== 'string') return false;
  return [...value].length === 1 && !/[\p{Co}\u2FF0-\u2FFF\u31EF]/u.test(value);
};

/** Return the encoded Unicode character if `ids` (raw or radical-normalized) already corresponds
 *  to an encoded CJK character in the bundled canonical IDS tables, or null when genuinely unencoded. */
export async function encodedUnicodeOf(ids: string): Promise<string | null> {
  const tables = await structureCanonTables();
  const candidates = new Set<string>([ids, normalizeIdsRadicals(ids, '月')]);
  if (ids.includes('⺼')) candidates.add(normalizeIdsRadicals(ids, '肉'));

  for (const seq of candidates) {
    const direct = tables.named[seq] ?? tables.supplemental[seq];
    if (isSingleEncodedChar(direct)) return direct;
  }
  for (const seq of candidates) {
    const enc = await encodedOfDescription(seq);
    if (isSingleEncodedChar(enc)) return enc;
    const chars = await charactersOfDescription(seq);
    const single = chars.find(isSingleEncodedChar);
    if (single) return single;
  }
  return null;
}

const cp = (text: string) => [...text].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');
const integer = (q: URLSearchParams, name: string, fallback: number, max: number) => {
  const raw = q.get(name);
  if (raw === null || raw === '') return fallback;
  if (!/^\d+$/.test(raw)) throw new Problem(422, `Invalid ${name}.`);
  const value = Number(raw);
  if (!Number.isSafeInteger(value) || value < 1 || value > max) throw new Problem(422, `Invalid ${name}.`);
  return value;
};

export type SightingsFilter = 'all' | '1' | '2plus';
export type ReviewedFilter = 'all' | 'checked' | 'unchecked';

/** Where a form is attested: a document sent to the IRG, a record of the Rare Character Compendium, or a book. */
export type Evidence = 'proposal' | 'rare' | 'book';
export type EvidenceFilter = 'all' | Evidence;
const EVIDENCE_VALUES = new Set<EvidenceFilter>(['all', 'proposal', 'rare', 'book']);

/** The kind of evidence a book's key stands for. */
export const evidenceOf = (bookKey: string): Evidence =>
  /^irg-/.test(bookKey) ? 'proposal' : /^rare-compendium\b/.test(bookKey) ? 'rare' : 'book';

const SIGHTINGS_VALUES = new Set<SightingsFilter>(['all', '1', '2plus']);
const REVIEWED_VALUES = new Set<ReviewedFilter>(['all', 'checked', 'unchecked']);

const isIdcLead = (text: string) =>
  (text >= DESCRIBED_START && text < DESCRIBED_END) || (text >= SUBTRACT_START && text < SUBTRACT_END);

/** Tightest exclusive upper bound in UTF-16/Unicode code-point order for an IDS prefix scan,
 *  clamped to the enclosing IDC block end (`\u3000` or `\u31F0`). */
export function nextPrefix(prefix: string): string {
  const cap = prefix >= SUBTRACT_START && prefix < SUBTRACT_END ? SUBTRACT_END : DESCRIBED_END;
  const points = [...prefix];
  for (let i = points.length - 1; i >= 0; i--) {
    const code = points[i].codePointAt(0)!;
    if (code < 0x10FFFF) {
      const next = points.slice(0, i).join('') + String.fromCodePoint(code + 1);
      return next < cap ? next : cap;
    }
  }
  return cap;
}

/** Range scan over `graphemes(text)` unique index (`sqlite_autoindex_graphemes_1`) with PK join on `head`. */
export const unencodedGraphemesQuery = (after: boolean) => `SELECT g.id,g.text,h.text AS head
  FROM graphemes g LEFT JOIN graphemes h ON h.id=g.head
  WHERE g.text${after ? '>' : '>='}? AND g.text<?
  ORDER BY g.text ASC LIMIT ?`;

/** Single covering-index aggregation over `crop_char` (`char, kind, style, shuffle, id, quiz, state WHERE kind < 2`)
 *  returning total sightings, human-reviewed count, and deterministic representative crop id per grapheme. */
export const unencodedCountsQuery = () => `SELECT char,
  COUNT(*) AS total_count,
  SUM(CASE WHEN state=1 THEN 1 ELSE 0 END) AS checked_count,
  MIN(CASE WHEN state=1 THEN id END) AS checked_sample_id,
  MIN(id) AS sample_id
  FROM crops
  WHERE char IN (SELECT value FROM json_each(?)) AND kind<2 AND quiz=1
  GROUP BY char`;

/** The books each grapheme was sighted in, with a sample crop from each, over the covering index `crop_char_book`. */
export const unencodedBooksQuery = () => `SELECT c.char,b.key,
  MIN(CASE WHEN c.state=1 THEN c.id END) AS checked_sample_id,
  MIN(c.id) AS sample_id
  FROM crops c JOIN books b ON b.id=c.book
  WHERE c.char IN (SELECT value FROM json_each(?)) AND c.kind<2 AND c.quiz=1
  GROUP BY c.char,c.book`;

export type UnencodedSample = {
  id: string;
  image: string | null;
  document: string;
  title: string | null;
  page_id: string;
  line_id: string | null;
  state: string | null;
  year: number | null;
  tone: unknown;
  box: unknown;
};

export type UnencodedIrgRef = {
  code: string;
  url: string;
  sources: string[];
  status: string;
};

export type UnencodedItem = {
  ids: string;
  normalized_ids: string;
  code_point: string;
  grapheme: string | null;
  total_count: number;
  checked_count: number;
  irg: UnencodedIrgRef[];
  sample: UnencodedSample | null;
};

export type UnencodedResponse = {
  sightings: SightingsFilter;
  reviewed: ReviewedFilter;
  evidence: EvidenceFilter;
  prefix: string;
  items: UnencodedItem[];
  next: string | null;
};

type CountRow = {
  char: number;
  total_count: number;
  checked_count: number;
  checked_sample_id: number | null;
  sample_id: number | null;
};

function irgRefsFor(ws: CandidateIndex | null, ids: string, normalizedIds: string): UnencodedIrgRef[] {
  if (!ws) return [];
  const seen = new Set<string>();
  const out: UnencodedIrgRef[] = [];
  for (const seq of new Set([ids, normalizedIds])) {
    for (const c of candidatesOf(ws, seq)) {
      if (seen.has(c.code)) continue;
      seen.add(c.code);
      out.push({ code: c.code, url: c.url, sources: c.sources.slice(0, 4), status: c.status });
    }
  }
  return out;
}

/** Bounded, keyset-paginated overview of genuinely unencoded IDS forms in `graphemes` (`GET /api/unencoded`).
 *  Filters out IDS descriptions that resolve to already-encoded Unicode characters (including radical-supplement
 *  spellings), covers both U+2FF0–U+2FFF and U+31EF (`㇯`) IDC blocks via indexed range scans on `graphemes(text)`
 *  and covering-index counts on `crop_char`, and attaches IRG Working Set 2024 memberships when present. */
export async function unencodedForms(
  env: Env,
  q: URLSearchParams,
  ctx?: ExecutionContext,
  opts?: { wsIndex?: CandidateIndex | null },
): Promise<UnencodedResponse> {
  const sightings = (q.get('sightings') || 'all') as SightingsFilter;
  if (!SIGHTINGS_VALUES.has(sightings)) throw new Problem(422, 'Invalid sightings filter.');
  const reviewed = (q.get('reviewed') || 'all') as ReviewedFilter;
  if (!REVIEWED_VALUES.has(reviewed)) throw new Problem(422, 'Invalid reviewed filter.');
  const evidence = (q.get('evidence') || 'all') as EvidenceFilter;
  if (!EVIDENCE_VALUES.has(evidence)) throw new Problem(422, 'Invalid evidence filter.');
  const chunkSize = evidence === 'all' ? UNENCODED_CHUNK : EVIDENCE_CHUNK;
  const limit = integer(q, 'limit', 24, UNENCODED_MAX_LIMIT);

  const rawPrefix = (q.get('prefix') ?? '').trim();
  if (rawPrefix.length > 64 || (rawPrefix && !isIdcLead(rawPrefix))) {
    throw new Problem(422, 'Invalid prefix.');
  }

  // Ordered B-tree ranges covering all valid IDS lead operators.
  const ranges: [string, string][] = rawPrefix
    ? [[rawPrefix, nextPrefix(rawPrefix)]]
    : [[DESCRIBED_START, DESCRIBED_END], [SUBTRACT_START, SUBTRACT_END]];

  const rawAfter = q.get('after');
  let startRange = 0;
  if (rawAfter !== null) {
    if (rawAfter.length > MAX_CURSOR_LEN || !rawAfter) throw new Problem(422, 'Invalid after.');
    startRange = ranges.findIndex(([lo, hi]) => rawAfter >= lo && rawAfter < hi);
    if (startRange < 0) throw new Problem(422, 'Invalid after.');
  }

  let rangeIdx = startRange;
  let cursor: string | null = rawAfter;
  const matched: {
    ids: string;
    normalized_ids: string;
    grapheme: string | null;
    total_count: number;
    checked_count: number;
    sample_id: number;
  }[] = [];
  let next: string | null = null;

  for (let chunk = 0; chunk < UNENCODED_MAX_CHUNKS && matched.length < limit && rangeIdx < ranges.length; chunk++) {
    const [lo, hi] = ranges[rangeIdx];
    const rows = (await env.ATLAS.prepare(unencodedGraphemesQuery(cursor !== null))
      .bind(cursor ?? lo, hi, chunkSize)
      .all<{ id: number; text: string; head: string | null }>()).results;

    if (!rows.length) {
      rangeIdx++;
      cursor = null;
      next = null;
      continue;
    }

    const described = rows.filter(row => idsCharacter(row.text));
    // The sample of a form is a crop of the kind asked for, a checked one first.
    const attested = new Map<number, { checked: number | null; any: number }>();
    if (evidence !== 'all' && described.length) {
      const books = (await env.ATLAS.prepare(unencodedBooksQuery())
        .bind(JSON.stringify(described.map(row => row.id)))
        .all<{ char: number; key: string; checked_sample_id: number | null; sample_id: number }>()).results;
      for (const book of books) {
        if (evidenceOf(book.key) !== evidence) continue;
        const held = attested.get(book.char);
        attested.set(book.char, {
          checked: held?.checked ?? book.checked_sample_id,
          any: Math.min(held?.any ?? book.sample_id, book.sample_id),
        });
      }
    }

    const valid: typeof rows = [];
    for (const row of described) {
      if (evidence !== 'all' && !attested.has(row.id)) continue;
      // Filter out already-encoded Unicode IDS BEFORE aggregating crop sightings in D1.
      if (await encodedUnicodeOf(row.text)) continue;
      valid.push(row);
    }
    const counts = new Map<number, CountRow>();
    if (valid.length) {
      const counted = (await env.ATLAS.prepare(unencodedCountsQuery())
        .bind(JSON.stringify(valid.map(row => row.id)))
        .all<CountRow>()).results;
      for (const row of counted) counts.set(row.char, row);
    }

    let filled = false;
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      const stats = counts.get(row.id);
      if (!stats || stats.total_count < 1) continue;
      if (sightings === '1' && stats.total_count !== 1) continue;
      if (sightings === '2plus' && stats.total_count < 2) continue;
      if (reviewed === 'checked' && stats.checked_count < 1) continue;
      if (reviewed === 'unchecked' && stats.checked_count > 0) continue;
      const sample = attested.get(row.id);
      const sampleId = sample ? sample.checked ?? sample.any : stats.checked_sample_id ?? stats.sample_id;
      if (sampleId === null) continue;

      matched.push({
        ids: row.text,
        normalized_ids: normalizeIdsRadicals(row.text, '月'),
        grapheme: row.head && row.head !== row.text ? row.head : null,
        total_count: stats.total_count,
        checked_count: stats.checked_count,
        sample_id: sampleId,
      });
      if (matched.length >= limit) {
        const hasMoreInRange = i + 1 < rows.length || rows.length === chunkSize;
        next = hasMoreInRange || rangeIdx + 1 < ranges.length ? row.text : null;
        filled = true;
        break;
      }
    }
    if (filled) break;

    if (rows.length < chunkSize) {
      rangeIdx++;
      cursor = null;
      next = rangeIdx < ranges.length ? rows[rows.length - 1].text : null;
    } else {
      cursor = rows[rows.length - 1].text;
      next = cursor;
    }
  }

  const sampleIds = matched.map(m => m.sample_id);
  const [sampleRecords, wsIndex] = await Promise.all([
    sampleIds.length && env.MEDIA ? cropItems(env, sampleIds, { ctx }) : Promise.resolve([]),
    opts && 'wsIndex' in opts ? Promise.resolve(opts.wsIndex ?? null) : workingSet().catch(() => null),
  ]);

  const sampleMap = new Map<string, UnencodedSample>();
  for (const rec of sampleRecords) {
    sampleMap.set(rec.id, {
      id: rec.id,
      image: typeof rec.image === 'string' && rec.image ? rec.image : null,
      document: typeof rec.document === 'string' ? rec.document : '',
      title: typeof rec.book_title === 'string' && rec.book_title
        ? rec.book_title
        : typeof rec.title === 'string' && rec.title
          ? rec.title
          : null,
      page_id: typeof rec.page_id === 'string' ? rec.page_id : '',
      line_id: typeof rec.line_id === 'string' && rec.line_id ? rec.line_id : null,
      state: typeof rec.state === 'string' ? rec.state : null,
      year: typeof rec.year === 'number' ? rec.year : null,
      tone: rec.tone ?? null,
      box: rec.box ?? null,
    });
  }

  const items: UnencodedItem[] = matched.map(m => {
    const pid = publicId(m.sample_id);
    return {
      ids: m.ids,
      normalized_ids: m.normalized_ids,
      code_point: cp(m.ids),
      grapheme: m.grapheme,
      total_count: m.total_count,
      checked_count: m.checked_count,
      irg: irgRefsFor(wsIndex, m.ids, m.normalized_ids),
      sample: sampleMap.get(pid) ?? {
        id: pid,
        image: null,
        document: '',
        title: null,
        page_id: '',
        line_id: null,
        state: null,
        year: null,
        tone: null,
        box: null,
      },
    };
  });

  return { sightings, reviewed, evidence, prefix: rawPrefix, items, next };
}
