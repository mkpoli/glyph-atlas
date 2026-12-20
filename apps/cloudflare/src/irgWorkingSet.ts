// Candidates of IRG Working Set 2024, the ideographs the IRG is reviewing after Working Set 2021 became
// CJK Unified Ideographs Extension J. They have no code points: a candidate is its serial (WS2024-00003),
// its submitters' source references (GZ-3932501) and its description sequence. The IRG lists the set's
// block as TBD and the Unicode roadmap leaves 33480..3CFFF unassigned after Extension J, so a candidate
// under review is labelled Extension K (planned), the next extension letter; the label is editorial until
// the block is named (https://www.unicode.org/irg/, retrieved 2026-12-13; IRG N2946, M67.05).
// The table is the chart the Rare Character Compendium reads from the IRG Online Review Tool
// (https://hc.jsecs.org/irg/ws2024/app/chart.php) and publishes as `/irg-ws2024.tsv`.
import { idsCharacter } from './category';
import { compose } from './compose';
import { normaliseParts } from './customParts';
import { RARE_ORIGIN } from './rare';

export const WORKING_SET_TABLE = `${RARE_ORIGIN}/irg-ws2024.tsv`;
// The table changes with each IRG version, a few times a year.
const KEPT = 3600;
const TIMEOUT = 3000;

export type CandidateStatus = 'active' | 'pending' | 'unified' | 'withdrawn' | 'unknown';
/** A candidate as a card carries it. `ids` is the chart's text, which may give alternatives after `;` or name
 *  parts by the Online Review Tool's own entities; `description` is the first alternative Glyph Atlas can name
 *  a form with, or null. `planned` names the extension it is headed for while under review. */
export type Candidate = {
  set: 'WS2024'; serial: string; code: string; ids: string; description: string | null; sources: string[]; status: CandidateStatus;
  unified_to: string | null; planned: 'ext_k' | null; url: string;
};
export type CandidateIndex = { bySerial: Map<string, Candidate>; bySource: Map<string, Candidate>; byIds: Map<string, Candidate[]> };

const STATUSES = new Set<CandidateStatus>(['active', 'pending', 'unified', 'withdrawn']);
// A unification target: an encoded scalar value or another candidate.
const target = (text: string) => {
  const found = /^U\+([0-9A-F]{4,6})$/.exec(text);
  if (!found) return /^WS2024-\d{5}$/.test(text) ? text : null;
  const point = parseInt(found[1], 16);
  return point <= 0x10FFFF && (point < 0xD800 || point > 0xDFFF) ? text : null;
};
// The descriptions of a chart text, each alternative spelled as Glyph Atlas spells its parts.
const descriptions = (ids: string) => ids.split(';').map(part => normaliseParts(part.trim())).filter(idsCharacter);
export const ortUrl = (serial: string) => `https://hc.jsecs.org/irg/ws2024/app/index.php?id=${serial}`;

/** The candidates of the published table: `serial ids radical strokes sources status unifiedTo`, `#` comments. */
export function parseWorkingSet(text: string): Candidate[] {
  const out: Candidate[] = [];
  for (const line of text.split('\n')) {
    if (!line || line.startsWith('#')) continue;
    const [serial, rawIds, , , sources = '', rawStatus = '', rawUnified = ''] = line.replace(/\r$/, '').split('\t');
    const ids = compose(rawIds ?? '').trim();
    if (!/^\d{5}$/.test(serial ?? '') || Number(serial) < 1 || !ids) continue;
    const given = rawStatus.trim().toLowerCase() as CandidateStatus;
    const status: CandidateStatus = STATUSES.has(given) ? given : 'unknown';
    const unified_to = target(rawUnified.trim().toUpperCase());
    out.push({ set: 'WS2024', serial, code: `WS2024-${serial}`, ids, description: descriptions(ids)[0] ?? null,
      sources: sources.split(' ').filter(Boolean), status,
      unified_to: status === 'unified' ? unified_to : null, planned: status === 'active' || status === 'pending' ? 'ext_k' : null,
      url: ortUrl(serial) });
  }
  return out;
}

export function candidateIndex(candidates: Candidate[]): CandidateIndex {
  const bySerial = new Map<string, Candidate>(), bySource = new Map<string, Candidate>(), byIds = new Map<string, Candidate[]>();
  for (const c of candidates) {
    bySerial.set(c.serial, c);
    for (const source of c.sources) if (!bySource.has(source)) bySource.set(source, c);
    for (const ids of new Set(descriptions(c.ids))) byIds.set(ids, [...(byIds.get(ids) ?? []), c]);
  }
  return { bySerial, bySource, byIds };
}

/** Whether a typed term can name a candidate: a WS2024 serial, or a source reference such as GZ-3932501. */
export function candidateTerm(term: string) {
  const typed = term.normalize('NFKC').trim();
  return /^WS\s*2024[-\s]?\d{1,5}$/i.test(typed) || /^[A-Z][A-Z0-9_]*-[0-9A-Z]*\d[0-9A-Z]*$/i.test(typed);
}

/** The candidate a typed serial or source reference names, after every unification into another candidate;
 *  the last one reached when the chain loops or breaks off. */
export function candidateNamed(index: CandidateIndex, term: string): Candidate | null {
  const typed = term.normalize('NFKC').trim().toUpperCase();
  const serial = /^WS\s*2024[-\s]?(\d{1,5})$/.exec(typed)?.[1];
  let found = serial ? index.bySerial.get(serial.padStart(5, '0')) : index.bySource.get(typed);
  const seen = new Set<string>();
  while (found?.unified_to?.startsWith('WS2024-') && !seen.has(found.serial)) {
    seen.add(found.serial);
    const into = index.bySerial.get(found.unified_to.slice(7));
    if (!into) break;
    found = into;
  }
  return found ?? null;
}

/** The candidates under review with this description; none when the table is not read. */
export const candidatesOf = (index: CandidateIndex | null, ids: string) =>
  (index?.byIds.get(normaliseParts(compose(ids))) ?? []).filter(c => c.status !== 'unified');

// The table this isolate has read, kept KEPT seconds. Only a settled table is kept, never a promise, which
// belongs to the request that made it. After a failed read the table is not asked for again for RETRY
// seconds, and the last one read, if any, serves meanwhile.
let held: { index: CandidateIndex; until: number } | null = null;
let quietUntil = 0;
const RETRY = 60;
export const forgetWorkingSet = () => { held = null; quietUntil = 0; };

/** The candidate index, or null when the table cannot be read within the timeout. */
export async function workingSet(now = Date.now(), signal: AbortSignal = AbortSignal.timeout(TIMEOUT)): Promise<CandidateIndex | null> {
  if (held && held.until > now) return held.index;
  if (quietUntil > now) return held?.index ?? null;
  const response = await fetch(WORKING_SET_TABLE,
    { signal, cf: { cacheTtlByStatus: { '200-299': KEPT, '300-599': 0 }, cacheEverything: true } } as RequestInit).catch(() => null);
  const text = response?.ok ? await response.text().catch(() => null) : null;
  const candidates = text ? parseWorkingSet(text) : [];
  if (!candidates.length) { quietUntil = now + RETRY * 1000; return held?.index ?? null; }
  const index = candidateIndex(candidates);
  held = { index, until: now + KEPT * 1000 };
  return index;
}

/** The `irg` field of a described card: the candidates with its description, `first` leading. */
export function irgOf(index: CandidateIndex | null, ids: string, first?: Candidate): { irg?: Candidate[] } {
  const list = candidatesOf(index, ids);
  const ordered = first ? [first, ...list.filter(c => c.serial !== first.serial)] : list;
  return ordered.length ? { irg: ordered } : {};
}

/** Whether a candidate's description can be a card here. */
export const describable = (c: Candidate) => c.description !== null;
