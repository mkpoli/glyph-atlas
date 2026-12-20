// Records of the Rare Character Compendium (珍字集覽, rare.glyphatlas.org), which catalogues characters
// Unicode lacks. A record's public code is its id in hexadecimal, at least four digits: R+1929 is record
// 6441. Records are read from the Compendium's public endpoints (`/api/records?q=` by code, `/api/match?ids=`
// by description sequence); nothing of them is stored here.
import { idsCharacter } from './category';
import { compose } from './compose';

export const RARE_ORIGIN = 'https://rare.glyphatlas.org';
// A slow or absent Compendium leaves the search to its other answers.
const TIMEOUT = 3000;
// Records change seldom; their answers are kept at the edge an hour.
const KEPT = 3600;
const EDGE_CACHE = { cacheTtlByStatus: { '200-299': KEPT, '300-599': 0 }, cacheEverything: true };

const hex = (id: number) => id.toString(16).toUpperCase().padStart(4, '0');
export const recordCode = (id: number) => 'R+' + hex(id);

/** The record id a typed code names (`R+1929`, `r+1929`, `R 1929` as a bare `+` arrives in an address),
 *  or null for anything else. Codes have four to eight hexadecimal digits, as the Compendium writes them. */
export function recordId(text: string): number | null {
  const typed = text.normalize('NFKC').trim();
  const found = /^r[+ ]([0-9a-f]{4,8})$/i.exec(typed);
  if (!found) return null;
  const id = parseInt(found[1], 16);
  return id > 0 && hex(id) === found[1].toUpperCase() ? id : null;
}

export type RareRecord = { id: number; code: string; ids: string };
export type RareField = { code: string; codes?: string[] };

/** The record a code names, with its description sequence, or null when the Compendium has no such
 *  record, its description is not one Glyph Atlas can name a form with, or the Compendium does not answer. */
export async function rareRecord(id: number, signal: AbortSignal = AbortSignal.timeout(TIMEOUT)): Promise<RareRecord | null> {
  const code = recordCode(id);
  const response = await fetch(`${RARE_ORIGIN}/api/records?q=${encodeURIComponent(code)}`,
    { signal, headers: { accept: 'application/json' }, cf: EDGE_CACHE } as RequestInit).catch(() => null);
  if (!response?.ok) return null;
  const rows = await response.json().catch(() => null) as { id?: unknown; ids?: unknown }[] | null;
  const row = Array.isArray(rows) ? rows.find(r => r?.id === id) : undefined;
  const ids = typeof row?.ids === 'string' ? compose(row.ids).trim() : '';
  return ids && idsCharacter(ids) ? { id, code, ids } : null;
}

// The relationships that make a record a written form of the encoded character it names: a variant, a
// simplification or a miswriting of it. A homograph, or a likeness of sound, meaning or shape, does not.
const FORM_OF = new Set(['variant', 'simplified', 'erroneous']);

/** A record matching a description: its code, the character it is encoded as (a record `unifiable` with
 *  a character is that character), and the character it is a written form of, if it says so. */
export type RareMatch = { code: string; encoded?: string; formOf?: string };

// One character of Unicode's own: no private use (the atlas's drawn forms live there) and no description character.
const single = (value: unknown) => {
  const text = typeof value === 'string' ? value.normalize('NFC') : '';
  return [...text].length === 1 && !/[\p{Co}\u2FF0-\u2FFF\u31EF]/u.test(text) ? text : undefined;
};

/** The Compendium records matching a description sequence, in the Compendium's order (up to `/api/match`'s
 *  server cap), or none when the text is not a valid description sequence or the Compendium does not answer. */
export async function rareMatchRecords(ids: string, signal: AbortSignal = AbortSignal.timeout(TIMEOUT)): Promise<RareMatch[]> {
  const query = compose(ids.trim());
  if (!query || !idsCharacter(query)) return [];
  const response = await fetch(`${RARE_ORIGIN}/api/match?ids=${encodeURIComponent(query)}`,
    { signal, headers: { accept: 'application/json' }, cf: EDGE_CACHE } as RequestInit).catch(() => null);
  if (!response?.ok) return [];
  type Row = { id?: unknown; encoded?: unknown; relations?: { character?: unknown; relationship?: unknown }[] };
  const rows = await response.json().catch(() => null) as Row[] | null;
  if (!Array.isArray(rows)) return [];
  const found = new Map<string, RareMatch>();
  for (const row of rows) {
    if (typeof row?.id !== 'number' || !Number.isSafeInteger(row.id) || row.id <= 0) continue;
    const code = recordCode(row.id);
    if (found.has(code)) continue;
    const relations = Array.isArray(row.relations) ? row.relations : [];
    const named = (kinds: (kind: unknown) => boolean) => relations.map(r => kinds(r?.relationship) ? single(r?.character) : undefined).find(Boolean);
    // A record unifiable with a character is that character, and files nowhere else.
    const unified = single(row.encoded) ? undefined : named(kind => kind === 'unifiable');
    const encoded = single(row.encoded) ?? unified;
    const formOf = unified ? undefined : named(kind => FORM_OF.has(String(kind)));
    found.set(code, { code, ...(encoded ? { encoded } : {}), ...(formOf && formOf !== encoded ? { formOf } : {}) });
  }
  return [...found.values()];
}

/** The Compendium record codes matching a description sequence. */
export async function rareMatches(ids: string, signal?: AbortSignal): Promise<string[]> {
  return (await rareMatchRecords(ids, signal)).map(record => record.code);
}

/** The `rare` field of a search candidate: the primary record code, plus `codes` when homographs share the IDS. */
export function rareOf(codes: string[]): { rare?: RareField } {
  if (!codes.length) return {};
  return { rare: codes.length > 1 ? { code: codes[0], codes } : { code: codes[0] } };
}
