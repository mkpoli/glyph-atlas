import { cropItems, publicId } from '../atlas3';
import { Problem } from '../busy';
import { idsCharacter } from '../category';

const DESCRIBED_START = '\u2FF0';
const DESCRIBED_END = '\u3000';
const SUBTRACT_START = '\u31EF';
const SUBTRACT_END = '\u31F0';
const UNENCODED_CHUNK = 64;
const UNENCODED_MAX_CHUNKS = 4;
const UNENCODED_MAX_LIMIT = 48;
const MAX_CURSOR_LEN = 512;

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

export type UnencodedItem = {
  ids: string;
  code_point: string;
  grapheme: string | null;
  total_count: number;
  checked_count: number;
  sample: UnencodedSample | null;
};

export type UnencodedResponse = {
  sightings: SightingsFilter;
  reviewed: ReviewedFilter;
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

/** Bounded, keyset-paginated overview of unencoded IDS forms in `graphemes` (`GET /api/unencoded`).
 *  Covers both U+2FF0–U+2FFF and U+31EF (`㇯`) IDC blocks via indexed range scans on `graphemes(text)`
 *  and covering-index counts on `crop_char`. */
export async function unencodedForms(env: Env, q: URLSearchParams, ctx?: ExecutionContext): Promise<UnencodedResponse> {
  const sightings = (q.get('sightings') || 'all') as SightingsFilter;
  if (!SIGHTINGS_VALUES.has(sightings)) throw new Problem(422, 'Invalid sightings filter.');
  const reviewed = (q.get('reviewed') || 'all') as ReviewedFilter;
  if (!REVIEWED_VALUES.has(reviewed)) throw new Problem(422, 'Invalid reviewed filter.');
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
    grapheme: string | null;
    total_count: number;
    checked_count: number;
    sample_id: number;
  }[] = [];
  let next: string | null = null;

  for (let chunk = 0; chunk < UNENCODED_MAX_CHUNKS && matched.length < limit && rangeIdx < ranges.length; chunk++) {
    const [lo, hi] = ranges[rangeIdx];
    const rows = (await env.ATLAS.prepare(unencodedGraphemesQuery(cursor !== null))
      .bind(cursor ?? lo, hi, UNENCODED_CHUNK)
      .all<{ id: number; text: string; head: string | null }>()).results;

    if (!rows.length) {
      rangeIdx++;
      cursor = null;
      next = null;
      continue;
    }

    const valid = rows.filter(row => idsCharacter(row.text));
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
      const sampleId = stats.checked_sample_id ?? stats.sample_id;
      if (sampleId === null) continue;

      matched.push({
        ids: row.text,
        grapheme: row.head && row.head !== row.text ? row.head : null,
        total_count: stats.total_count,
        checked_count: stats.checked_count,
        sample_id: sampleId,
      });
      if (matched.length >= limit) {
        const hasMoreInRange = i + 1 < rows.length || rows.length === UNENCODED_CHUNK;
        next = hasMoreInRange || rangeIdx + 1 < ranges.length ? row.text : null;
        filled = true;
        break;
      }
    }
    if (filled) break;

    if (rows.length < UNENCODED_CHUNK) {
      // Exhausted current range; advance to next IDC block if any.
      rangeIdx++;
      cursor = null;
      next = rangeIdx < ranges.length ? rows[rows.length - 1].text : null;
    } else {
      cursor = rows[rows.length - 1].text;
      next = cursor;
    }
  }

  const sampleIds = matched.map(m => m.sample_id);
  const sampleMap = new Map<string, UnencodedSample>();
  if (sampleIds.length && env.MEDIA) {
    const records = await cropItems(env, sampleIds, { ctx });
    for (const rec of records) {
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
  }

  const items: UnencodedItem[] = matched.map(m => {
    const pid = publicId(m.sample_id);
    return {
      ids: m.ids,
      code_point: cp(m.ids),
      grapheme: m.grapheme,
      total_count: m.total_count,
      checked_count: m.checked_count,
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

  return { sightings, reviewed, prefix: rawPrefix, items, next };
}
