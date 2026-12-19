// A crop's form, word and grapheme panels on glyph-atlas-v3: its `has_form`, `writes_word` and `has_grapheme` slots in the claim
// ledger that hold on the crop's effective cut, with the names of the forms and words they hold. A crop is
// named by its integer id; a claim on an earlier cut is not live (decision record 0006).
import { keyText, PREDICATES } from './ledger';

type Json = Record<string, any>;
const spec = PREDICATES.writes_word;
// At most this many crops in one call; a listing page holds fewer.
const PAGE_MAX = 200;

// The slot of each crop on its effective cut: `crops.cut`, or the next one while a redrawn box waits in
// `reviews` for the publish that cuts it (`effectiveCut`). One `current_claim_crop` probe per crop and predicate.
export const cropSlotsQuery = (predicates = 1) => `SELECT c.crop,c.predicate,c.status,c.members,c.claims,c.supporting FROM json_each(?1) j
  JOIN crops k ON k.id=j.value LEFT JOIN reviews r ON r.crop=k.id
  JOIN current_claims c ON c.crop=k.id AND c.predicate IN (${Array.from({ length: predicates }, (_, i) => '?' + (i + 2)).join()}) AND c.cut=k.cut+(r.x IS NOT NULL)
  WHERE c.scope='' AND c.slot=''`;
export const formNamesQuery = () => `SELECT f.id,r.scheme,r.value FROM forms f JOIN representations r ON r.id=f.anchor
  WHERE f.id IN (SELECT value FROM json_each(?))`;
export const wordNamesQuery = () => 'SELECT id,reading,class FROM words WHERE id IN (SELECT value FROM json_each(?))';
export const wordMethodsQuery = () => 'SELECT id,method FROM assertions WHERE id IN (SELECT value FROM json_each(?))';

export const ALL_PANEL_PREDICATES = ['has_grapheme', 'has_form', 'built_as', 'read_as', 'bears_ruby', 'bears_left_ruby', 'writes_word'] as const;

export const parseSlotRows = (rows: Json[]): Json[] =>
  rows.map(row => ({ ...row, members: JSON.parse(row.members), claims: JSON.parse(row.claims), supporting: JSON.parse(row.supporting) }));

export async function cropSlots(env: Env, ids: number[], predicates: string[]): Promise<Json[]> {
  const wanted = [...new Set(ids)].slice(0, PAGE_MAX);
  if (!wanted.length) return [];
  const rows = (await env.ATLAS.prepare(cropSlotsQuery(predicates.length)).bind(JSON.stringify(wanted), ...predicates).all<Json>()).results;
  return parseSlotRows(rows);
}
// The values a slot holds: its current members, or, disputed, each standing claim's.
export const slotValuesHeld = (row: Json): Json[] => row.members.length ? row.members
  : row.status === 'disputed' ? row.claims.filter((c: Json) => c.standing).flatMap((c: Json) => c.members) : [];
// Who made the claims the slot holds now (each competing one's, when people disagree), so a reader can be
// offered to clear their own.
export const slotHolders = (row: Json) => [...new Set((row.claims as Json[]).filter(c => row.status === 'disputed' ? c.standing
  : c.members.some((m: Json) => row.supporting.includes(m.assertion))).map(c => c.asserted_by))];

/** Each crop's form from already-read `has_form` slots. */
export async function cropFormsFromSlots(env: Env, parsed: Json[]): Promise<Map<number, Json>> {
  const found = new Map<number, Json>();
  if (!parsed.length) return found;
  const forms = [...new Set(parsed.flatMap(row => slotValuesHeld(row).flatMap((m: Json) => m.object ? [m.object] : [])))];
  const names = new Map(forms.length ? (await env.ATLAS.prepare(formNamesQuery()).bind(JSON.stringify(forms)).all<{ id: string; scheme: string; value: string }>())
    .results.map(r => [r.id, { scheme: r.scheme, text: r.value }]) : []);
  for (const row of parsed) {
    const values = slotValuesHeld(row).map((m: Json) => m.object ? { form: m.object, ...(names.get(m.object) ?? { scheme: null, text: null }), confidence: m.confidence }
      : { state: m.value, confidence: m.confidence });
    found.set(row.crop, { status: row.status, values, supporting: row.supporting, by: slotHolders(row) });
  }
  return found;
}

/** Each crop's form: the status of its slot, the forms and states it holds now, each form's name, and the
 *  claims it rests on. A crop with no live slot is absent. */
export async function cropForms(env: Env, ids: number[]): Promise<Map<number, Json>> {
  return cropFormsFromSlots(env, await cropSlots(env, ids, ['has_form']));
}

const formOf = (confidence: number | null, scheme: string | null) => scheme === 'form'
  ? Object.entries(spec.confidence!.form).find(([, value]) => value === confidence)?.[0] ?? null : null;

/** Each crop's word slot from already-read `writes_word` slots. */
export async function cropWordsFromSlots(env: Env, parsed: Json[]): Promise<Map<number, Json>> {
  const found = new Map<number, Json>();
  if (!parsed.length) return found;
  const words = [...new Set(parsed.flatMap(row => slotValuesHeld(row).flatMap(m => m.object ? [m.object] : [])))];
  // The claims a slot rests on: its supporting ones, or, disputed, each standing claim.
  const backing = (row: Json): string[] => row.status === 'disputed'
    ? row.claims.filter((c: Json) => c.standing).flatMap((c: Json) => c.members.map((m: Json) => m.assertion)) : row.supporting;
  const supporting = [...new Set(parsed.flatMap(backing))];
  const names = new Map(words.length ? (await env.ATLAS.prepare(wordNamesQuery()).bind(JSON.stringify(words)).all<{ id: string; reading: string; class: string }>())
    .results.map(r => [r.id, { reading: r.reading, class: r.class }]) : []);
  const methods = new Map(supporting.length ? (await env.ATLAS.prepare(wordMethodsQuery()).bind(JSON.stringify(supporting)).all<{ id: string; method: string }>())
    .results.map(r => [r.id, r.method]) : []);
  for (const row of parsed) {
    const values = slotValuesHeld(row).map(m => ({ ...(m.object ? { word: m.object, ...(names.get(m.object) ?? { reading: null, class: null }) } : { gloss: m.value.gloss }),
      form: formOf(m.confidence, m.scheme) }));
    const held = new Set(backing(row).map(id => methods.get(id)));
    found.set(row.crop, { status: row.status, values, methods: spec.methods!.filter(method => held.has(method)), supporting: row.supporting, by: slotHolders(row) });
  }
  return found;
}

/** Each crop's word slot, including competing readings when disputed. A crop with no live slot is absent. */
export async function cropWords(env: Env, ids: number[]): Promise<Map<number, Json>> {
  return cropWordsFromSlots(env, await cropSlots(env, ids, ['writes_word']));
}

export const structureLabelsQuery = () => 'SELECT id,label FROM structures WHERE id IN (SELECT value FROM json_each(?))';
/** Each crop's structure from already-read `built_as` slots. */
export async function cropStructuresFromSlots(env: Env, parsed: Json[]): Promise<Map<number, Json>> {
  const found = new Map<number, Json>();
  if (!parsed.length) return found;
  const named = [...new Set(parsed.flatMap(row => slotValuesHeld(row).flatMap((m: Json) => m.object ? [m.object as string] : [])))];
  const labels = new Map(named.length
    ? (await env.ATLAS.prepare(structureLabelsQuery()).bind(JSON.stringify(named)).all<{ id: string; label: string }>()).results.map(r => [r.id, r.label])
    : []);
  for (const row of parsed) {
    const held = (row.claims as Json[]).filter(c => row.status === 'disputed' ? c.standing : c.members.some((m: Json) => row.supporting.includes(m.assertion)));
    const members = slotValuesHeld(row);
    const keys = [...new Set(members.flatMap((m: Json) => m.object ? [m.object as string] : []))];
    const states = [...new Set(members.flatMap((m: Json) => !m.object && typeof m.value === 'string' ? [m.value as string] : []))];
    const holders = (key: string) => [...new Set(held.filter(c => c.members.some((m: Json) => m.object === key)).map(c => c.asserted_by))];
    const stateHolders = (state: string) => [...new Set(held.filter(c => c.members.some((m: Json) => !m.object && m.value === state)).map(c => c.asserted_by))];
    const values = [
      ...keys.map(key => ({ structure: key, label: labels.get(key) ?? '', by: holders(key) })),
      ...states.map(state => ({ state, by: stateHolders(state) })),
    ];
    if (values.length) found.set(row.crop, { status: row.status, values, by: slotHolders(row) });
  }
  return found;
}

/** Each crop's structure (`built_as`): the status of its slot, the structures or states it names (each
 *  standing one while disputed) with its label and who holds each. A crop with no live slot is absent. */
export async function cropStructures(env: Env, ids: number[]): Promise<Map<number, Json>> {
  return cropStructuresFromSlots(env, await cropSlots(env, ids, ['built_as']));
}

/** Each crop's grapheme from already-read `has_grapheme` slots. */
export function cropGraphemesFromSlots(parsed: Json[]): Map<number, Json> {
  const found = new Map<number, Json>();
  for (const row of parsed) {
    const held = (row.claims as Json[]).filter(c => row.status === 'disputed' ? c.standing : c.members.some((m: Json) => row.supporting.includes(m.assertion)));
    const members = slotValuesHeld(row);
    const keys = [...new Set(members.flatMap((m: Json) => m.object ? [m.object as string] : []))];
    const states = [...new Set(members.flatMap((m: Json) => !m.object && typeof m.value === 'string' ? [m.value as string] : []))];
    const holders = (key: string) => [...new Set(held.filter(c => c.members.some((m: Json) => m.object === key)).map(c => c.asserted_by))];
    const stateHolders = (state: string) => [...new Set(held.filter(c => c.members.some((m: Json) => !m.object && m.value === state)).map(c => c.asserted_by))];
    const values = [
      ...keys.map(key => ({ grapheme: key, char: keyText(key), by: holders(key) })),
      ...states.map(state => ({ state, by: stateHolders(state) })),
    ];
    found.set(row.crop, { status: row.status, values, by: slotHolders(row) });
  }
  return found;
}

/** Each crop's grapheme (`has_grapheme`): the status of its slot, the graphemes it names (each standing
 *  one while disputed) with who holds each, and who holds any. A crop with no live slot is absent. */
export async function cropGraphemes(env: Env, ids: number[]): Promise<Map<number, Json>> {
  return cropGraphemesFromSlots(await cropSlots(env, ids, ['has_grapheme']));
}
