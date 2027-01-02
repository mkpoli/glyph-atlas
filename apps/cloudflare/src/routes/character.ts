// Character pages on the new storage layout: the card and its 異体字 from the character's reference
// object (`atlas3Reference.ts`), the galleries of its crops and corpus glyphs from index ranges
// (`atlas3Gallery.ts`), their counts from the publication's answers, and its decades and time axis.
//
// A crop joins the family of its character (`graphemes.head`); a crop with no character joins the
// family its source names (`crops.family`, migration 0012), which every crop keeps. A family's gallery reads one range
// per member character and one per member's filed crops, merged in the order they show.
import { codeNames, cropOf, publicId } from '../atlas3';
import { FINE_STYLE_ALIASES, FINE_STYLE_NAMES, characterClaims, characterCounts, claimsAt, composedBooks, cursor, cursorOf, familyClaims, filedCell, filedClaimsKept, filedCounts, flaggedStateCodes, galleryPage, phasesOf,
  rangeCountQuery, readAsQuery, reviewedStateCodes, sourceWhere, styleLookup, type Cell, type Filed, type FiledAt, type FineStyle, type GalleryQuery, type Phase, type Source, type StyleLookup } from '../atlas3Gallery';
import { listingItems, pendingPreviewsFor } from '../atlas3Listing';
import { cardList, characterIds, characterObject, type CharacterObject } from '../atlas3Reference';
import { currentPointer } from '../atlas3Answers';
import { catalogueStamps, catalogueVersion, characterKey, claimsKey, isFreshEnv, publicationKey } from '../atlas3Stamps';
import { siteValue } from './browse';
import { answerDue } from '../atlas3Media';
import { Problem } from '../busy';
import { idsCharacter, isExtJ, isHan, isSeal } from '../category';
import { CITE_TTL, CITE_TYPES, FORMATS, bibtex, characterEntry, csl, hayagriva, type Day, type Format } from '../citation';
import { normaliseParts } from '../customParts';
import { matchesYear, yearOptions, yearSpec, type YearOptions } from '../dating';
import { WIDENED_CAP, addCrops, fileClaims, soleForms, type Rows } from '../graphemeTotals';
import { figureForms, partsOf } from '../partFigures';
import { compatibility, drawnForm, drawnFormsOf } from '../representation';
import { WRITERS, WRITER_SOURCES } from '../writtenWithData';
import { GRAPHEME_IDS_VARIANTS } from '../graphemeIdsVariantsData';
import { encodedOfDescription } from '../structureCanon';
import { graphemeKey, keyHeads, keyText } from '../ledger';
import { irgOf, workingSet } from '../irgWorkingSet';

type Json = any;
export type CharacterTools = { literal: (value: string) => string; jamoSyllable: (value: string) => boolean };

const cp = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');
function integer(q: URLSearchParams, key: string, fallback: number, max = 1000000) {
  const n = Number(q.get(key) ?? fallback);
  if (!Number.isSafeInteger(n) || n < 0 || n > max) throw new Problem(422, `Invalid ${key}.`);
  return n;
}
const fail = (status: number, message: string): never => { throw new Problem(status, message) };
// Answers that change only with the catalogue are kept at the edge an hour; publication-only
// answers (which never change between publications) are kept a full day.
const KEPT = 3600, PUB_KEPT = 86400;
async function edge<T>(ctx: ExecutionContext, key: Request, build: () => Promise<T>, kept = () => KEPT): Promise<T> {
  const cached = await caches.default.match(key);
  if (cached) return await cached.json() as T;
  const body = await build(), seconds = Math.floor(kept());
  if (seconds > 0) ctx.waitUntil(caches.default.put(key, Response.json(body, { headers: { 'cache-control': `public, max-age=${seconds}` } })));
  return body;
}
// Cards.

export function jamoCard(value: string) {
  const code_point = cp(value), url = '/layers/characters/' + code_point;
  const self = { code_point, char: value, name: null, script: 'hangul' };
  const grapheme = { ...self, label: value, members: [{ code_point, char: value }], character_count: 1, relation: 'self',
    evidence: [], url: '/layers/graphemes/' + code_point, is_self: true, occurrence_count: 0 };
  const data = { ...self, age: null, block: 'Hangul Jamo', readings: [], reading: null, jibo: [], ligature: null, occurrence_count: 0,
    url, grapheme, default_scope: 'character', kind: 'hangul',
    candidates: { status: 'ok', known: false, glyphs: 0, lines: 0, pages: 0, total: 0, sources: [],
      counts_kind: 'source_transcription_classes', requires_family_scope: false, source_glyphs: 0, family_glyphs: 0, imported: 0 } };
  const detail = { ...data, alias: null, category: 'Lo', confusables: [], characters: [data], derived: [], expansions: [],
    visual_analysis: { status: 'not_analyzed', family: code_point, model_revision: null, sample_count: 0, assigned_count: 0,
      unassigned_count: 0, groups: [] } };
  return { data, detail };
}

/** The card of a CJK Unified Ideographs Extension J character (Unicode 17.0) not yet in the
 *  published reference table: it is its own grapheme, in the shape the table's cards have. */
export function extJCard(value: string) {
  const code_point = cp(value), url = '/layers/characters/' + code_point;
  const point = value.codePointAt(0)!.toString(16).toUpperCase();
  const self = { code_point, char: value, name: `CJK UNIFIED IDEOGRAPH-${point}`, script: 'han' };
  const grapheme = { ...self, label: value, members: [{ code_point, char: value }], character_count: 1, relation: 'self',
    evidence: [], url: '/layers/graphemes/' + code_point, is_self: true, occurrence_count: 0 };
  const data = { ...self, age: '17.0', block: 'CJK Unified Ideographs Extension J', readings: [], reading: null, jibo: [], ligature: null, occurrence_count: 0,
    url, grapheme, default_scope: 'character', kind: 'han',
    candidates: { status: 'ok', known: false, glyphs: 0, lines: 0, pages: 0, total: 0, sources: [],
      counts_kind: 'source_transcription_classes', requires_family_scope: false, source_glyphs: 0, family_glyphs: 0, imported: 0 } };
  const detail = { ...data, alias: null, category: 'Lo', confusables: [], characters: [data], derived: [], expansions: [],
    visual_analysis: { status: 'not_analyzed', family: code_point, model_revision: null, sample_count: 0, assigned_count: 0,
      unassigned_count: 0, groups: [] } };
  return { data, detail };
}

/** The card of a character Unicode lacks, written as an ideographic description sequence: it has no
 * entry in the character table and is its own grapheme, in the shape the table's cards have. */
export function describedCard(value: string) {
  const code_point = cp(value), url = '/layers/characters/' + code_point;
  const self = { code_point, char: value, name: null, script: 'han' };
  const grapheme = { ...self, label: value, members: [{ code_point, char: value }], character_count: 1, relation: 'self',
    evidence: [], url: '/layers/graphemes/' + code_point, is_self: true, occurrence_count: 0 };
  const data = { ...self, age: null, block: null, readings: [], reading: null, jibo: [], ligature: null, occurrence_count: 0,
    url, grapheme, default_scope: 'character', kind: 'han',
    candidates: { status: 'ok', known: false, glyphs: 0, lines: 0, pages: 0, total: 0, sources: [],
      counts_kind: 'source_transcription_classes', requires_family_scope: false, source_glyphs: 0, family_glyphs: 0, imported: 0 } };
  const detail = { ...data, alias: null, category: null, confusables: [], characters: [data], derived: [], expansions: [],
    visual_analysis: { status: 'not_analyzed', family: code_point, model_revision: null, sample_count: 0, assigned_count: 0,
      unassigned_count: 0, groups: [] } };
  return { data, detail };
}

/** A grapheme with its drawn forms (docs/decisions/0014-drawn-forms.md) after its characters and before
 *  its small seal characters: each is a member the reference object does not hold, since only the site's
 *  table names it. */
function withDrawn(grapheme: Json): Json {
  if (!grapheme?.members) return grapheme;
  const listed = new Set(grapheme.members.map((m: Json) => m.char));
  const drawn = drawnFormsOf(grapheme.char).filter(char => !listed.has(char));
  if (!drawn.length) return grapheme;
  const members = [...grapheme.members.filter((m: Json) => !isSeal(m.char)),
    ...drawn.map(char => ({ code_point: cp(char), char, script: drawnForm(char)!.script, drawn: true })), ...grapheme.members.filter((m: Json) => isSeal(m.char))];
  return { ...grapheme, members, character_count: members.length };
}
const drawnIn = (card: Json) => card?.grapheme ? { ...card, grapheme: withDrawn(card.grapheme) } : card;
/** The card of a drawn form, from the card of the grapheme it writes: it has no entry in the character
 *  table, and is filed under that grapheme. `id` is its row of `graphemes`, null before a crop is filed
 *  under it. */
export function drawnCard(value: string, head: CharacterObject, id: number | null): Card {
  const code_point = cp(value), url = '/layers/characters/' + code_point, script = drawnForm(value)!.script;
  const self = { code_point, char: value, name: null, script };
  const grapheme = { ...withDrawn(head.detail.grapheme ?? head.data.grapheme), is_self: false };
  const data = { ...self, age: null, block: null, readings: [], reading: null, jibo: [], ligature: null, occurrence_count: 0,
    url, grapheme, default_scope: 'character', kind: head.data.kind, drawn: true,
    candidates: { status: 'ok', known: false, glyphs: 0, lines: 0, pages: 0, total: 0, sources: [],
      counts_kind: 'source_transcription_classes', requires_family_scope: false, source_glyphs: 0, family_glyphs: 0, imported: 0 } };
  const detail = { ...data, alias: null, category: 'Co', confusables: [], characters: [data], derived: [], expansions: [],
    visual_analysis: { status: 'not_analyzed', family: grapheme.code_point, model_revision: null, sample_count: 0, assigned_count: 0,
      unassigned_count: 0, groups: [] } };
  // Its own edges are none; the ids are its family's, with its own.
  const object: CharacterObject = { ...head, data, detail, variants: [], variant_families: {}, derived: [], substitutions: [], writes: [], writers: [],
    ids: { ...head.ids, ...(id === null ? {} : { [value]: id }) } };
  return { data, detail, object };
}

/** A described card with the IRG Working Set 2024 candidates of its description, if any. */
const withCandidates = (card: { data: Json; detail: Json }, irg: { irg?: unknown }) =>
  irg.irg ? { data: { ...card.data, ...irg }, detail: { ...card.detail, ...irg } } : card;
export type Card = { data: Json; detail: Json; object: CharacterObject | null };
/** The card of a character the table does not hold (a description sequence, an old Hangul syllable), with
 *  its row of `graphemes`, which its gallery reads; none before a crop is written with it. */
function ownCard(text: string, card: { data: Json; detail: Json }, id: number | null): Card {
  return { ...card, object: id === null ? null : { grapheme: id, ...card, variants: [], variant_families: {}, derived: [], substitutions: [], writes: [], writers: [], ids: { [text]: id } } };
}
// A visual group's code and each sample's crop, as the reference object holds them, by the names a page
// reads: the group's key, and each sample's public id with the address of its image.
export const groupKeysQuery = () => `SELECT code,key FROM codes WHERE field='visual_group' AND code IN (SELECT value FROM json_each(?))`;
async function namedGroups(env: Env, detail: Json): Promise<Json> {
  const groups: Json[] = detail?.visual_analysis?.groups ?? [];
  if (!groups.length) return detail;
  const codes = groups.map(g => g.code).filter(code => code != null);
  const keys = new Map(codes.length ? (await env.ATLAS.prepare(groupKeysQuery()).bind(JSON.stringify(codes)).all<{ code: number; key: string }>())
    .results.map(r => [r.code, r.key]) : []);
  const sample = (imaged: boolean) => ({ crop, ...rest }: Json) => {
    const id = publicId(crop);
    return { id, ...(imaged ? { image: `/layers/visual-groups/samples/${id}/image` } : {}), ...rest };
  };
  const named = groups.map(({ code, ...group }) => ({ ...(code == null ? {} : { id: keys.get(code) ?? String(code) }), ...group,
    ...(group.representatives ? { representatives: group.representatives.map(sample(true)) } : {}),
    ...(group.anchors ? { anchors: group.anchors.map(sample(false)) } : {}) }));
  return { ...detail, visual_analysis: { ...detail.visual_analysis, groups: named } };
}
async function withGroupPendingPreviews(env: Env, detail: Json, ctx?: ExecutionContext): Promise<Json> {
  const groups: Json[] = detail?.visual_analysis?.groups ?? [];
  if (!groups.length) return detail;
  const repIds = groups.flatMap(g => (g.representatives ?? []).map((r: Json) => typeof r.id === 'string' ? cropOf(r.id) : null))
    .filter((id: number | null): id is number => id !== null);
  if (!repIds.length) return detail;
  const pending = await pendingPreviewsFor(env, repIds, ctx);
  if (!pending.size) return detail;
  const enriched = groups.map(group => group.representatives
    ? { ...group, representatives: group.representatives.map((r: Json) => {
        const crop = typeof r.id === 'string' ? cropOf(r.id) : null;
        return crop !== null && pending.has(crop) ? { ...r, ...pending.get(crop) } : r;
      }) }
    : group);
  return { ...detail, visual_analysis: { ...detail.visual_analysis, groups: enriched } };
}
/** A character's card, by code point or the character itself; 404 when no card has it and it is
 *  neither a description sequence nor an old Hangul syllable. One reference object. */
export async function characterCard(env: Env, value: string, tools: CharacterTools, ctx?: ExecutionContext): Promise<Card> {
  const text = tools.literal(value);
  const object = text ? await characterObject(env, cp(text), ctx) : null;
  if (object && idsCharacter(text)) {
    const card = withCandidates({ data: drawnIn(object.data), detail: drawnIn(await namedGroups(env, object.detail)) }, irgOf(await workingSet(), text));
    return { ...card, object };
  }
  if (object) return { data: drawnIn(object.data), detail: drawnIn(await namedGroups(env, object.detail)), object };
  const row = async () => (await env.ATLAS.prepare('SELECT id FROM graphemes WHERE text=?').bind(text).first<{ id: number }>())?.id ?? null;
  if (idsCharacter(text)) return ownCard(text, withCandidates(describedCard(text), irgOf(await workingSet(), text)), await row());
  if ([...text].length === 1 && isExtJ(text)) return ownCard(text, extJCard(text), await row());
  const drawn = drawnForm(text), head = drawn ? await characterObject(env, cp(drawn.for), ctx) : null;
  if (head) return drawnCard(text, head, await row());
  if (tools.jamoSyllable(text)) return ownCard(text, jamoCard(text), await row());
  throw new Problem(404, 'Character not found.');
}
const gid = (card: Card, char: string): number | null => card.object && Object.hasOwn(card.object.ids, char) ? card.object.ids[char] : null;

// A family's characters by its head, by `grapheme_head`, the head among them; at most FAMILY_MAX.
const FAMILY_MAX = 128;
const FAMILY_CACHE_MAX = 4096;
let familySeq = 0;
type MemberRow = { id: number; text: string };
type FamilyEntry = { rows: MemberRow[]; seq: number };
// Keep only settled family member rows per `(env.ATLAS, claimsKey)` for at most `CATALOGUE_LAG` seconds
// when `CATALOGUE_LAG > 0` (never cross-request in-flight promises, which belong to their request in workerd).
// Using `claimsKey` covers publications, reference imports, form decisions, and reviews that add a drawn head (`claims_rev`).
const familyHeld = new WeakMap<D1Database, { scope: string; map: Map<number, FamilyEntry>; seq: number; until: number }>();
export const membersQuery = () => `SELECT id,text FROM graphemes WHERE head=? LIMIT ${FAMILY_MAX}`;
export async function familyMembers(env: Env, head: number, options?: { scope?: string; now?: number }): Promise<MemberRow[]> {
  const now = options?.now ?? Date.now();
  const lag = Number(env.CATALOGUE_LAG);
  const keep = Number.isFinite(lag) && lag > 0;
  let resolvedScope = options?.scope;
  if (keep && !resolvedScope) {
    try { resolvedScope = claimsKey(await catalogueStamps(env, now)); } catch { resolvedScope = undefined; }
  }
  const canCache = keep && Boolean(resolvedScope);
  const seq = canCache ? ++familySeq : 0;
  const cached = canCache ? familyHeld.get(env.ATLAS) : undefined;
  if (cached && cached.scope === resolvedScope && cached.until > now) {
    const hit = cached.map.get(head);
    if (hit) return hit.rows;
  }
  const rows = (await env.ATLAS.prepare(membersQuery()).bind(head).all<MemberRow>()).results;
  if (canCache) {
    const latest = familyHeld.get(env.ATLAS);
    if (latest && latest.scope === resolvedScope && latest.until > now) {
      if (seq >= latest.seq && seq > (latest.map.get(head)?.seq ?? 0) && (latest.map.has(head) || latest.map.size < FAMILY_CACHE_MAX)) {
        latest.map.set(head, { rows, seq });
      }
    } else if (seq > (latest?.seq ?? 0)) {
      familyHeld.set(env.ATLAS, { scope: resolvedScope!, map: new Map([[head, { rows, seq }]]), seq, until: now + lag * 1000 });
    }
  }
  return rows;
}
async function familyOf(env: Env, card: Card): Promise<{ head: number | null; members: number[]; texts: Map<number, string> }> {
  const char = card.data.char, top = card.data.grapheme?.char ?? char, own = gid(card, char), head = gid(card, top) ?? own;
  if (head === null) return { head: null, members: [], texts: new Map() };
  const rows = await familyMembers(env, head);
  const texts = new Map([...(own === null ? [] : [[own, char] as const]), [head, gid(card, top) === null ? char : top] as const, ...rows.map(r => [r.id, r.text] as const)]);
  return { head, members: [...new Set([head, ...texts.keys()])], texts };
}

// 異体字.

// Each row of a card's variants lists at most this many, the most attested first; a gallery widens to
// exactly the first row. The Python layer's VARIANTS_SHOWN.
const VARIANTS_SHOWN = 32;
// The tier of predictions, as its own source id: the citation comes from the export's metadata.
const DERIVED_IDS = 'derived-ids';
// The forms made by writing a part as a registered figure, as a source id of their own.
const PART_FIGURES = 'part-figures';
const PART_FIGURES_CITATION = 'Registered figures of a part (derived, not attested): variation sequences of the Unicode Ideographic Variation Database that Noto Sans CJK JP draws, put in a character\'s BabelStone IDS; Unicode License v3, BabelStone IDS PD';
// The rule the answers of `variantsOf` are kept under: raised when they change for the same catalogue.
const VARIANTS_SHAPE = 3;
// A pair any source calls simplified is kept apart even where another lists it as a plain variant
// (refs.KEPT_APART): cjkvi pairs 干 with 乾 and 幹, which four sources give as simplifications.
const KEPT_APART = new Set(['simplified']);
// Strings by code point, as Python compares them; `<` compares UTF-16 units and puts 𠀀 before 﨑.
export const byCodePoint = (a: string, b: string) => {
  const x = [...a], y = [...b];
  for (let i = 0; i < Math.min(x.length, y.length); i++) if (x[i] !== y[i]) return x[i].codePointAt(0)! - y[i].codePointAt(0)!;
  return x.length - y.length;
};
type Edge = { other: string; relation: string; source: string; detail: string; written: number; widens: number };
const edgesOf = (object: CharacterObject | null): Edge[] => (object?.variants ?? [])
  .map(([other, relation, source, detail, written, widens]) => ({ other, relation, source, detail, written, widens }));
/** The characters a gallery widened to its variants deals with `char`: the card's first row, in the
 *  card's order (most sources, then code point), at most VARIANTS_SHOWN. */
export function writtenVariants(object: CharacterObject | null, char: string): string[] {
  const by = new Map<string, Edge[]>();
  for (const edge of edgesOf(object)) if (edge.other !== char) by.set(edge.other, [...(by.get(edge.other) ?? []), edge]);
  const widening = [...by].filter(([, edges]) => edges.some(e => e.widens) && !edges.some(e => KEPT_APART.has(e.relation)))
    .map(([other, edges]) => ({ other, sources: new Set(edges.map(e => e.source)).size }))
    .sort((a, b) => b.sources - a.sources || byCodePoint(a.other, b.other)).slice(0, VARIANTS_SHOWN);
  return [char, ...widening.map(v => v.other)];
}
// A substitution of a component, with its count of contexts; a part written as a registered figure has none.
type Substitution = { was: string; became: string; count?: number; pairs: { a: string; b: string; sources: string[] }[] };
// A substitution's own spelling, as refs._substitution writes it: the side of fewer code points
// first, then the smaller by code point.
export function substitutionKey(left: string, right: string): [string, string] {
  const l = [...left].map(c => c.codePointAt(0)!), r = [...right].map(c => c.codePointAt(0)!);
  if (l.length !== r.length) return l.length < r.length ? [left, right] : [right, left];
  for (let i = 0; i < l.length; i++) if (l[i] !== r[i]) return l[i] < r[i] ? [left, right] : [right, left];
  return [left, right];
}
// The derived group of one character as the export ranked it, each route's substitutions backed by the
// pairs the object holds for them. A form of one character is encoded, a sequence is not, and any
// custom part in a sequence or substitution is spelt as its `&X-NNNNN;` identifier. A route whose
// substitution has no pairs is dropped, and a form left with none is dropped.
function derivedOf(object: CharacterObject) {
  const evidence = new Map(object.substitutions.map(([a, b, count, pairs]) => [`${a}\u0000${b}`, { count, pairs }]));
  const made = (was: string, became: string): Substitution | null => {
    const found = evidence.get(substitutionKey(was, became).join('\u0000'));
    return found ? { was: normaliseParts(was), became: normaliseParts(became), count: found.count, pairs: found.pairs } : null;
  };
  const listed = new Map<string, { char: string; code_point: string | null; encoded: boolean; routes: Substitution[][]; sources: Set<string> }>();
  for (const [other, routes] of object.derived) {
    const kept = routes.map(route => route.map(([was, became]) => made(was, became))).filter((route): route is Substitution[] => route.every(Boolean));
    if (!kept.length) continue;
    const encoded = [...other].length === 1;
    const char = encoded ? other : normaliseParts(other);
    const sources = kept.flatMap(route => route.flatMap(sub => sub.pairs.flatMap(pair => pair.sources)));
    const known = listed.get(char);
    if (known) {
      for (const route of kept) known.routes.push(route);
      for (const source of sources) known.sources.add(source);
    } else {
      listed.set(char, { char, code_point: encoded ? cp(char) : null, encoded, routes: kept, sources: new Set(sources) });
    }
  }
  return [...listed.values()].map(entry => ({ ...entry, sources: [...entry.sources].sort() }));
}
// The derived forms that write a part of the character as a registered figure, the largest parts first.
// A character described in several ways takes the forms of each. The card stands without them when its
// descriptions cannot be read.
async function figuresOf(env: Env, ctx: ExecutionContext, char: string) {
  if ([...char].length !== 1) return [];
  try { return await readFigures(env, ctx, char) }
  catch (error) { console.log(JSON.stringify({ event: 'part_figures_unread', message: String(error) })); return [] }
}
async function readFigures(env: Env, ctx: ExecutionContext, char: string) {
  const sequences = (await characterIds(env, char, ctx))?.sequences ?? [];
  const parts = [...new Set(sequences.flatMap(partsOf))];
  const described = new Map(await Promise.all(parts.map(async part => [part, (await characterIds(env, part, ctx))?.sequences[0]] as const)));
  return figureForms(sequences, part => described.get(part))
    .map(form => ({ char: form.char, code_point: null, encoded: false, routes: [form.route.map(made => ({ ...made, pairs: [] }))], sources: [PART_FIGURES] }));
}
const sum = (cells: Cell[] | undefined, kind: number) => (cells ?? []).filter(c => c.kind === kind).reduce((n, c) => n + c.n, 0);
/** The forms a family's crops carry that no character card holds: shapes Unicode lacks, written as an
 *  IDS, and registered figures, written as a variation sequence (突󠄃), each with the family's crops and
 *  corpus glyphs claimed to have it on their effective cut (migration 0020). `?1` are the family's
 *  members; a grapheme claim files a crop elsewhere (`?2`) or here from another family (`?3`). */
export const carriedFormsQuery = () => `SELECT c.form,r.scheme,r.value,sum(k.kind=0) AS count,sum(k.kind=1) AS corpus_count
  FROM (SELECT form,crop,cut FROM carried_forms WHERE grapheme IN (SELECT value FROM json_each(?1)) AND crop NOT IN (SELECT value FROM json_each(?2))
    UNION ALL SELECT form,crop,cut FROM carried_forms WHERE crop IN (SELECT value FROM json_each(?3))) c
  CROSS JOIN crops k ON k.id=c.crop LEFT JOIN reviews v ON v.crop=k.id JOIN forms f ON f.id=c.form JOIN representations r ON r.id=f.anchor
  WHERE k.kind<2 AND c.cut=k.cut+(v.x IS NOT NULL) GROUP BY c.form`;
async function carriedForms(env: Env, card: Card, rows: Json[], claimed: Claimed) {
  const head = card.data.grapheme?.char ?? card.data.char;
  const curated = Object.hasOwn(GRAPHEME_IDS_VARIANTS, head) ? GRAPHEME_IDS_VARIANTS[head] : [];
  const { members } = await familyOf(env, card);
  const carried = members.length
    ? await (async () => {
      const { away, here } = claimsAt(await claimed(), cp(head), members);
      return (await env.ATLAS.prepare(carriedFormsQuery()).bind(JSON.stringify(members), JSON.stringify(away.map(r => r.id)), JSON.stringify(here.map(r => r.id)))
        .all<{ form: string; scheme: string; value: string; count: number; corpus_count: number }>()).results;
    })()
    : [];
  // A form already on the card as a member or a static variant is not listed twice, and an IDS form
  // that unambiguously spells an encoded character already on the card collapses into it.
  const known = new Set([...(card.detail.grapheme?.members ?? []).map((m: Json) => m.char), ...rows.map(r => r.char)]);
  const resolved = await Promise.all(carried.map(async row => ({
    row,
    encoded: row.scheme === 'ids' ? await encodedOfDescription(row.value) : null,
  })));
  const listed: { char: string; code_point: null; form: string | null; scheme: string; count: number; corpus_count: number }[] = resolved
    .filter(({ row, encoded }) => !known.has(row.value) && !(encoded !== null && known.has(encoded)))
    .map(({ row: { value, ...row } }) => ({ char: value, code_point: null, form: row.form, scheme: row.scheme, count: row.count, corpus_count: row.corpus_count }))
    .sort((a, b) => (b.count + b.corpus_count) - (a.count + a.corpus_count) || (a.char < b.char ? -1 : a.char > b.char ? 1 : 0));
  const seen = new Set([...known, ...listed.map(row => row.char)]);
  for (const ids of curated) {
    if (!seen.has(ids)) {
      seen.add(ids);
      listed.push({ char: ids, code_point: null, form: null, scheme: 'ids', count: 0, corpus_count: 0 });
    }
  }
  return listed;
}
/** The characters `char` shares an edge with, most attested first and at most VARIANTS_SHOWN of each kind, with
 *  every edge kept, and how many there are in all. */
function relatedTo(object: CharacterObject | null, char: string) {
  const byChar = new Map<string, { char: string; code_point: string; widens: boolean; written: boolean; relations: Json[]; edges: Edge[] }>();
  for (const e of edgesOf(object)) {
    if (e.other === char) continue;
    const entry = byChar.get(e.other) ?? { char: e.other, code_point: cp(e.other), widens: false, written: false, relations: [], edges: [] };
    entry.edges.push(e);
    entry.relations.push({ relation: e.relation, source: e.source, detail: e.detail });
    byChar.set(e.other, entry);
  }
  const attested = (entry: { relations: Json[] }) => new Set(entry.relations.map(r => r.source)).size;
  const ordered = [...byChar.values()].map(({ edges: pair, ...entry }) => ({ ...entry,
    widens: pair.some(e => e.widens) && !pair.some(e => KEPT_APART.has(e.relation)), written: pair.some(e => e.written) }))
    .sort((a, b) => attested(b) - attested(a) || (a.char.codePointAt(0)! - b.char.codePointAt(0)!));
  return { shown: [...ordered.filter(e => e.widens).slice(0, VARIANTS_SHOWN), ...ordered.filter(e => !e.widens).slice(0, VARIANTS_SHOWN)], related: [...byChar.keys()] };
}
/** The characters `char` shares an edge with, as the card lists them: `items` a gallery widens to (a
 *  pair with a widening edge and none that keeps it apart), `related` the rest, each most attested first
 *  (sources, then code point), every edge kept; `written` marks a pair one of whose edges says one may
 *  be written for the other. `writes` are the graphemes besides its own a reduced form of several
 *  characters writes (后: 後), `writers` the forms of that kind that write its family head's grapheme,
 *  each `shared` when it writes something else too; `own` is false for a form with no character of its
 *  own. Each row counts the character's crops here and in the corpus. */
async function variantsOf(env: Env, ctx: ExecutionContext, origin: string, card: Card, version: string, claimed: Claimed, includeDerived = true) {
  const char = card.detail.char, object = card.object;
  return edge(ctx, new Request(`${origin}/layers/variants?c=${encodeURIComponent(char)}&v=${encodeURIComponent(`${VARIANTS_SHAPE}:${TOTALS_SHAPE}:${version}`)}${includeDerived ? '' : '&d=0'}`), async () => {
    const { shown, related } = relatedTo(object, char), byChar = new Set(related);
    const derived = includeDerived && object ? [...await figuresOf(env, ctx, char), ...derivedOf(object)] : [];
    const chars = [...shown.map(entry => entry.char), ...derived.filter(entry => entry.encoded).map(entry => entry.char)];
    const ids = new Map(chars.flatMap(c => { const id = card.object && Object.hasOwn(card.object.ids, c) ? card.object.ids[c] : null; return id === null ? [] : [[c, id] as const] }));
    // Characters of another script the site's table gives as writing this grapheme (事: ヿ), and for
    // such a character the grapheme it also writes (data/vocab/written-with.yaml). The reference object
    // names neither, so their rows of `graphemes` are looked up.
    const head = card.detail.grapheme?.char ?? char;
    const lent = WRITERS.filter(w => w.grapheme === head && w.char !== char && !byChar.has(w.char));
    const lends = WRITERS.filter(w => w.char === char && !(object?.writes ?? []).some(([c]) => c === w.grapheme));
    const named = new Map<string, number>(lent.length || lends.length ? (await env.ATLAS.prepare(graphemeIdsQuery())
      .bind(JSON.stringify([...lent.map(w => w.char), ...lends.map(w => w.grapheme)])).all<{ id: number; text: string }>()).results.map(r => [r.text, r.id]) : []);
    for (const w of lent) if (named.has(w.char)) ids.set(w.char, named.get(w.char)!);
    const idOf = (c: string) => gid(card, c) ?? named.get(c) ?? null;
    // The 字種 row's numbers: a grapheme a form writes is a family of its own, counted as one.
    const written = [...(object?.writes ?? []).map(([c]) => c), ...lends.map(w => w.grapheme)];
    const writeIds = new Map(written.flatMap(c => { const id = idOf(c); return id === null ? [] : [[id, c] as const] }));
    // A head may name itself as its family (`familyOf` takes the same care): count each row once.
    const writeFamilies = new Map<number, Map<number, string>>([...writeIds].map(([id, c]) => [id, new Map([[id, c]])]));
    if (writeIds.size) for (const row of (await env.ATLAS.prepare(writeFamiliesQuery()).bind(JSON.stringify([...writeIds.keys()])).all<{ id: number; text: string; head: number }>()).results)
      writeFamilies.get(row.head)?.set(row.id, row.text);
    const members = [...writeFamilies.values()].flatMap(family => [...family.keys()]);
    const [counts, filed, claims, { finerByChar }, readHere] = await Promise.all([
      characterCounts(env, [...ids.values(), ...members]),
      filedCounts(env, members),
      members.length ? claimed() : [],
      finerCountsByChar(env, ids),
      chars.length || lent.length || written.length ? readAs(env, card) : new Map<string, ReadAs>(),
    ]);
    const count = (c: string, kind: number) => {
      if (!ids.has(c)) return 0;
      const finer = finerByChar.get(c);
      return Math.max(0, sum(counts.get(ids.get(c)!), kind) - (kind === 0 ? finer?.count ?? 0 : finer?.corpus_count ?? 0));
    };
    const readOf = (c: string, total: number) => readHere.has(c) ? { read_here: { ...readHere.get(c)!, total } } : {};
    const cited: Record<string, string> = (await siteValue(env, 'variant_sources', Date.now(), version)) || {};
    const rows = [...shown, ...lent.map(w => ({ char: w.char, code_point: cp(w.char), widens: false, written: true, relations: w.relations }))]
      .map(entry => ({ ...entry, sources: [...new Set(entry.relations.map(r => r.source))].sort(),
        count: count(entry.char, 0), corpus_count: count(entry.char, 1),
        ...readOf(entry.char, count(entry.char, 0) + count(entry.char, 1)) }));
    const forms = await carriedForms(env, card, rows, claimed);
    // A derived form a crop of the family carries is one of its 字体, and is predicted no more.
    const carried = new Set(forms.map(form => form.char));
    const predicted = derived.filter(entry => !carried.has(entry.char))
      .map(entry => ({ ...entry, count: count(entry.char, 0), corpus_count: count(entry.char, 1) }));
    const used = new Set(rows.flatMap(row => row.sources));
    // The grapheme a character of another script also writes is cited on its own card too.
    for (const w of lends) for (const relation of w.relations) used.add(relation.source);
    for (const entry of predicted) for (const source of entry.sources) used.add(source);
    if (predicted.some(entry => !entry.sources.includes(PART_FIGURES))) used.add(DERIVED_IDS);
    const writes = written.map(c => { const id = idOf(c);
      return { char: c, code_point: cp(c), ...(id === null ? { count: 0, corpus_count: 0 } : familyTotal(familyRows(cp(c), writeFamilies.get(id)!, counts, filed, claims), cp(c))),
        // Of the form's own crops, where the numbers above are of the whole grapheme it writes.
        ...readOf(c, id === null ? 0 : sum(counts.get(id), 0) + sum(counts.get(id), 1)) } });
    // A character of another script has its own grapheme too, so it is a shared form.
    const writers = [...(object?.writers ?? []).map(([c, shared]) => ({ char: c, code_point: cp(c), shared: !!shared })),
      ...lent.map(w => ({ char: w.char, code_point: cp(w.char), shared: true }))];
    const own = !(object?.writes ?? []).some(([, mine]) => mine === 0);
    return { items: rows.filter(row => row.widens), related: rows.filter(row => !row.widens), derived: predicted, forms,
      total: byChar.size + lent.length, writes, writers, own,
      sources: Object.fromEntries([...used].sort().map(source => [source, cited[source] ?? (source === PART_FIGURES ? PART_FIGURES_CITATION : WRITER_SOURCES[source]) ?? source])) };
  });
}

// A family lists at most this many members' shapes and variants, each a reference object and a shard of the IDS.
const FORMS_MEMBERS = 64;
// Raised when graphemeForms answers differently for the same data, so no older answer is served.
const GRAPHEME_FORMS_SHAPE = 2;
/** The forms a crop of a grapheme (字種) with no character of its own may be: every member with its regional
 *  shapes, the characters the sources attest as variants of any member, those related otherwise and those
 *  derived, each with the members it is one of (`via`), and the forms the grapheme's crops carry. A regional
 *  shape names the member choosing it assigns (`base`), and none where another member is described by it too.
 *  What the reference data gives is kept as long as the objects it was read from, and what the crops carry
 *  by the catalogue version. */
export async function graphemeForms(env: Env, ctx: ExecutionContext, url: URL, value: string, tools: CharacterTools) {
  const named = await characterCard(env, value, tools, ctx), top = named.data.grapheme?.char ?? named.data.char;
  const card = top === named.data.char ? named : await characterCard(env, cp(top), tools, ctx), head = card.data.char;
  const stamps = await catalogueStamps(env), version = characterKey(stamps);
  let due = 0;
  const known = await edge(ctx, new Request(`${url.origin}/layers/grapheme-forms?c=${encodeURIComponent(head)}&v=${GRAPHEME_FORMS_SHAPE}`), async () => {
    const members: Json[] = (card.detail.grapheme?.members ?? [{ char: head, code_point: cp(head) }]).filter((m: Json) => !compatibility(m.char)).slice(0, FORMS_MEMBERS);
    const family = new Set<string>(members.map(m => m.char));
    const shards: (object | null)[] = [card.object];
    const read = await Promise.all(members.map(async m => {
      const [object, ids] = await Promise.all([characterObject(env, cp(m.char), ctx), [...m.char].length === 1 && isHan(m.char) ? characterIds(env, m.char, ctx, shards) : null]);
      return { object, shapes: ids?.shapes ?? [], described: new Set([...ids?.sequences ?? [], ...(ids?.shapes ?? []).map(shape => shape.text)]) };
    }));
    due = answerDue([...shards, ...read.map(each => each.object)]);
    // A member of one shape has no regional shapes, and its descriptions alone say it is written so.
    const shared = (shape: Json, i: number) => members.some((m, j) => j !== i && (read[j].described.has(shape.text) || shape.chars?.includes(m.char)));
    type Via = { char: string; via: string[] };
    const variants = new Map<string, Via>(), related = new Map<string, Via>(), derived = new Map<string, Via & { encoded: boolean; route: [string, string][] }>();
    const join = <T extends Via>(list: Map<string, T>, entry: T) => { const found = list.get(entry.char); if (found) found.via.push(...entry.via); else list.set(entry.char, entry) };
    const outside = (char: string) => !family.has(char) && !compatibility(char);
    const lent = WRITERS.filter(w => w.grapheme === head).map(w => w.char);
    members.forEach(({ char }, i) => {
      const { object } = read[i], writers = new Set([...(object?.writers ?? []).map(([c]) => c), ...lent]);
      const writes = new Set([...(object?.writes ?? []).map(([c]) => c), ...WRITERS.filter(w => w.char === char).map(w => w.grapheme)]);
      const rows = [...relatedTo(object, char).shown, ...lent.map(c => ({ char: c, widens: false, written: true }))].filter(row => row.char !== char && outside(row.char));
      const variant = (row: { char: string; widens: boolean; written: boolean }) => (row.widens || row.written || writers.has(row.char)) && !writes.has(row.char);
      for (const row of [...rows.filter(variant)].sort((a, b) => Number(writers.has(b.char)) - Number(writers.has(a.char)))) join(variants, { char: row.char, via: [char] });
      for (const row of rows) if (!variant(row)) join(related, { char: row.char, via: [char] });
      for (const row of object ? derivedOf(object) : []) if (outside(row.char)) join(derived, { char: row.char, via: [char], encoded: row.encoded,
        route: row.routes[0].map(step => [step.was, step.became] as [string, string]) });
    });
    const list = (found: Map<string, Via>, not: Map<string, Via>[]) => [...found.values()].filter(row => !not.some(other => other.has(row.char)))
      .map(row => ({ ...row, via: [...new Set(row.via)], code_point: [...row.char].length === 1 ? cp(row.char) : null }));
    return { head, members: members.map((m, i) => ({ char: m.char, code_point: m.code_point ?? cp(m.char), script: m.script ?? '',
        shapes: read[i].shapes.map(shape => ({ ...shape, base: shared(shape, i) ? null : m.char })) })),
      variants: list(variants, []), related: list(related, [variants]), derived: list(derived, [variants, related]) };
  }, () => (due - Date.now()) / 1000);
  const forms = await edge(ctx, new Request(`${url.origin}/layers/grapheme-forms/carried?c=${encodeURIComponent(head)}&v=${encodeURIComponent(`${GRAPHEME_FORMS_SHAPE}:${TOTALS_SHAPE}:${version}`)}`),
    () => carriedForms(env, card, known.variants, claimsKept(env, claimsKey(stamps))));
  return { ...known, forms };
}

/** Finer forms (`ids`/`ivs`) carried by crops of each member character, grouped by `(grapheme, form)`
 *  along `carried_form_grapheme`. Used to exclude finer-form crops from their encoded character's form
 *  count while the grapheme total keeps every crop of the family. */
export const memberCarriedFormsQuery = () => `SELECT c.grapheme,r.scheme,r.value,sum(k.kind=0) AS count,sum(k.kind=1) AS corpus_count
  FROM carried_forms c CROSS JOIN crops k ON k.id=c.crop LEFT JOIN reviews v ON v.crop=k.id
  JOIN forms f ON f.id=c.form JOIN representations r ON r.id=f.anchor
  WHERE c.grapheme IN (SELECT value FROM json_each(?1)) AND k.kind<2 AND k.char=c.grapheme AND c.cut=k.cut+(v.x IS NOT NULL)
  GROUP BY c.grapheme,c.form`;
/** Crops of one encoded character that currently carry a finer form (`ids`/`ivs`), along
 *  `carried_form_grapheme`. Used by `galleryOf` in `character` scope so an encoded form's gallery
 *  excludes crops belonging to a finer form (matching its exclusive form count). */
export const finerFormCropsQuery = () => `SELECT k.id,k.char,k.family,k.kind,k.book,k.production,k.category,k.shuffle,k.style,k.state,k.quiz,k.visual_group,
  coalesce((k.year-CASE WHEN k.year<0 THEN 9 ELSE 0 END)/10*10,-1) AS decade,r.scheme,r.value
  FROM carried_forms c CROSS JOIN crops k ON k.id=c.crop LEFT JOIN reviews v ON v.crop=k.id
  JOIN forms f ON f.id=c.form JOIN representations r ON r.id=f.anchor
  WHERE c.grapheme=?1 AND k.kind<2 AND k.char=?1 AND c.cut=k.cut+(v.x IS NOT NULL)`;
export async function finerFormCropsOf(env: Env, charId: number, char: string): Promise<Filed[]> {
  const rows = (await env.ATLAS.prepare(finerFormCropsQuery()).bind(charId)
    .all<Omit<Filed, 'grapheme'> & { scheme: string; value: string }>()).results;
  if (!rows.length) return [];
  const encodedByValue = new Map<string, string | null>();
  for (const row of rows) {
    if (row.scheme === 'ids' && !encodedByValue.has(row.value)) {
      encodedByValue.set(row.value, await encodedOfDescription(row.value));
    }
  }
  const grapheme = cp(char);
  return rows
    .filter(row => !(row.scheme === 'ids' && encodedByValue.get(row.value) === char))
    .map(({ scheme: _scheme, value: _value, ...rest }) => ({ ...rest, grapheme }));
}
/** Finer-form (`ids`/`ivs`) crop counts per encoded character, excluding IDS forms that canonicalize
 *  back to the character itself. */
export async function finerCountsByChar(env: Env, ids: Map<string, number>): Promise<{
  finerByChar: Map<string, { count: number; corpus_count: number }>;
  hasFiner: boolean;
}> {
  const finerByChar = new Map<string, { count: number; corpus_count: number }>();
  if (!ids.size) return { finerByChar, hasFiner: false };
  const charById = new Map([...ids.entries()].map(([char, id]) => [id, char]));
  const memberCarried = (await env.ATLAS.prepare(memberCarriedFormsQuery()).bind(JSON.stringify([...ids.values()]))
    .all<{ grapheme: number; scheme: string; value: string; count: number; corpus_count: number }>()).results;
  let hasFiner = false;
  for (const row of memberCarried) {
    const char = charById.get(row.grapheme);
    if (!char) continue;
    if (row.scheme === 'ids' && await encodedOfDescription(row.value) === char) continue;
    if (row.count > 0 || row.corpus_count > 0) hasFiner = true;
    const cur = finerByChar.get(char) ?? { count: 0, corpus_count: 0 };
    cur.count += row.count;
    cur.corpus_count += row.corpus_count;
    finerByChar.set(char, cur);
  }
  return { finerByChar, hasFiner };
}
/** A family's own forms (the card's `grapheme.members`), by character, each with the crops filed under
 *  it here and the corpus glyphs recorded for it (excluding crops that carry a distinct finer IDS/IVS
 *  form), and the family's totals: the 字体 row states each form's own images, the 字種 row the
 *  grapheme's (`graphemeTotals.ts`), of the members its gallery reads. `sole` is the form whose page
 *  shows the gallery the grapheme's does, if one holds every crop of it. A member the card's object
 *  names has an id already; the rest are looked up in `graphemes`. */
async function familyUsage(env: Env, ctx: ExecutionContext, origin: string, card: Card, version: string, claimed: Claimed) {
  const members: { char: string; code_point: string }[] = card.detail.grapheme?.members ?? [];
  if (!members.length) return null;
  return edge(ctx, new Request(`${origin}/layers/family?c=${encodeURIComponent(card.detail.char)}&v=${encodeURIComponent(`${TOTALS_SHAPE}:${version}`)}`), async () => {
    const known = card.object?.ids ?? {};
    const ids = new Map<string, number>(members.flatMap(({ char }) => Object.hasOwn(known, char) ? [[char, known[char]] as const] : []));
    const missing = members.map(({ char }) => char).filter(char => !ids.has(char));
    const [rest, family, claims] = await Promise.all([
      missing.length ? env.ATLAS.prepare(graphemeIdsQuery()).bind(JSON.stringify(missing)).all<{ id: number; text: string }>().then(r => r.results) : [],
      familyOf(env, card), claimed()]);
    for (const row of rest) ids.set(row.text, row.id);
    const [counts, filed, { finerByChar, hasFiner }] = await Promise.all([
      characterCounts(env, [...ids.values(), ...family.members]),
      filedCounts(env, family.members),
      finerCountsByChar(env, ids),
    ]);
    const count = (char: string, kind: number) => ids.has(char) ? sum(counts.get(ids.get(char)!), kind) : 0;
    const forms = Object.fromEntries(members.map(({ char }) => {
      const finer = finerByChar.get(char);
      return [char, {
        count: Math.max(0, count(char, 0) - (finer?.count ?? 0)),
        corpus_count: Math.max(0, count(char, 1) - (finer?.corpus_count ?? 0)),
      }];
    }));
    const key = cp(card.data.grapheme?.char ?? card.data.char);
    const rows = familyRows(key, family.texts, counts, filed, claims), total = familyTotal(rows, key);
    const held = hasFiner ? undefined : soleForms(rows.values()).get(key);
    const sole = held ? cp(held) : !total.count && !total.corpus_count && members.length === 1 ? members[0].code_point : null;
    return { forms, total, sole };
  });
}
// The shape of the totals an edge copy holds; a change of what they count raises it.
const TOTALS_SHAPE = 6;
// The crops grapheme claims file, read once a request.
type Claimed = () => Promise<FiledAt[]>;
function claimsKept(env: Env, version: string): Claimed {
  let read: Promise<FiledAt[]> | null = null;
  return () => read ??= filedClaimsKept(env, version);
}
/** The rows of a grapheme's family: its characters' crops, those filed under it with no character, and
 *  the claims that file crops into it and away, as its gallery lists them. */
function familyRows(key: string, texts: Map<number, string>, counts: Map<number, Cell[]>, filed: Map<number, Cell[]>, claims: FiledAt[]): Rows {
  const rows: Rows = new Map(), { away, here } = claimsAt(claims, key, [...texts.keys()]);
  for (const [id, label] of texts) for (const kind of [0, 1]) {
    addCrops(rows, { label, grapheme: key }, kind, sum(counts.get(id), kind));
    addCrops(rows, { label: '', grapheme: key }, kind, sum(filed.get(id), kind));
  }
  fileClaims(rows, away, r => ({ label: r.char === null ? '' : texts.get(r.char)!, grapheme: key }));
  fileClaims(rows, here, () => null);
  return rows;
}
function familyTotal(rows: Rows, key: string) {
  const total = { count: 0, corpus_count: 0 };
  for (const row of rows.values()) if (row.grapheme === key) { total.count += row.collected; total.corpus_count += row.corpus }
  return total;
}

// Words.

// The spellings of every word a character is cited as writing (decision record 0004): the words by the
// `spelling` index, then each word's rows by the key. The limit bounds a character that writes many words.
export const wordSpellingsQuery = () => `SELECT s.word,w.reading,w.class,s.spelling,s.source,s.locator,s.tier,s.documents,s.occurrences
  FROM word_spellings s JOIN words w ON w.id=s.word
  WHERE s.word IN (SELECT word FROM word_spellings WHERE spelling=?) LIMIT 500`;
type WordRow = { word: string; reading: string; class: string; spelling: string; source: string; locator: string; tier: string; documents: number | null; occurrences: number | null };
type WordSpelling = { spelling: string; code_point: string | null; current: boolean; sources: { source: string; tier: string; ruby: string | null; documents: number | null; occurrences: number | null }[] };
// The 振り仮名 a row counts, from its locator (`ruby-spellings.tsv なと 抔`).
const rubyOf = (locator: string) => locator.startsWith('ruby-spellings.tsv ') ? locator.split(' ')[1] : null;
const WORDS_SHAPE = 2;
/** The words `char` is cited as writing, by id, each with every spelling cited for it: most sources
 *  first, then most documents in all, then by code point; `sources` cites each source used. */
async function wordsOf(env: Env, ctx: ExecutionContext, origin: string, char: string, version: string) {
  return edge(ctx, new Request(`${origin}/layers/words?c=${encodeURIComponent(char)}&v=${encodeURIComponent(`${WORDS_SHAPE}:${version}`)}`), async () => {
    const rows = (await env.ATLAS.prepare(wordSpellingsQuery()).bind(char).all<WordRow>()).results;
    const words = new Map<string, { id: string; reading: string; class: string; spellings: Map<string, WordSpelling> }>();
    for (const row of rows) {
      const word = words.get(row.word) ?? { id: row.word, reading: row.reading, class: row.class, spellings: new Map() };
      const entry = word.spellings.get(row.spelling) ?? { spelling: row.spelling, code_point: [...row.spelling].length === 1 ? cp(row.spelling) : null,
        current: row.spelling === char, sources: [] };
      entry.sources.push({ source: row.source, tier: row.tier, ruby: rubyOf(row.locator), documents: row.documents, occurrences: row.occurrences });
      word.spellings.set(row.spelling, entry);
      words.set(row.word, word);
    }
    const cited = (entry: WordSpelling) => new Set(entry.sources.map(s => s.source)).size;
    const documents = (entry: WordSpelling) => entry.sources.reduce((n, s) => n + (s.documents ?? 0), 0);
    const items = [...words.values()].sort((a, b) => byCodePoint(a.id, b.id)).map(word => ({ id: word.id, reading: word.reading, class: word.class,
      spellings: [...word.spellings.values()].sort((a, b) => cited(b) - cited(a) || documents(b) - documents(a) || byCodePoint(a.spelling, b.spelling)) }));
    const all: Record<string, string> = (await siteValue(env, 'word_sources', Date.now(), version)) || {};
    const used = [...new Set(rows.map(row => row.source))].sort();
    return { items, sources: Object.fromEntries(used.map(source => [source, all[source] ?? source])) };
  }, () => PUB_KEPT);
}

// Galleries.

const FINE_STYLE_SET = new Set<string>(FINE_STYLE_NAMES);
/** Parse `?style=` into canonical fine styles (single or comma-separated, plus legacy aliases like `formal`), or `null` for all. */
export function parseStyleFilter(q: URLSearchParams): FineStyle[] | null {
  const value = q.get('style');
  if (!value || value === 'all') return null;
  const terms = value.split(',').map(s => s.trim()).filter(Boolean);
  if (!terms.length) return null;
  const picked = new Set<FineStyle>();
  for (const term of terms) {
    if (FINE_STYLE_SET.has(term)) picked.add(term as FineStyle);
    else if (Object.hasOwn(FINE_STYLE_ALIASES, term)) for (const s of FINE_STYLE_ALIASES[term]) picked.add(s);
    else throw new Problem(422, 'Invalid style.');
  }
  const ordered = FINE_STYLE_NAMES.filter(s => picked.has(s));
  return ordered.length === FINE_STYLE_NAMES.length ? null : ordered;
}
// A gallery pages by cursor (`after`, the `next` of the page before). A page addressed by offset comes
// from a tab opened before the change and is answered with a prompt to reload it.
export const STALE_PAGE = 'This page is from before an update. Reload it.';
function paging(q: URLSearchParams) {
  if ((q.get('offset') ?? '0') !== '0' && q.get('offset') !== '') throw new Problem(409, STALE_PAGE, { code: 'reload' });
  return q.get('after') || null;
}
// A review state by name, through `codes`; a name no code has matches no crop.
async function stateCode(env: Env, name: string | null): Promise<number | null> {
  if (!name || name === 'all') return null;
  const row = await env.ATLAS.prepare(`SELECT code FROM codes WHERE field='state' AND key=?`).bind(name).first<{ code: number }>();
  return row?.code ?? -1;
}
// The books dated on the composed axis, by `book_date_axis`, with the year a time axis places them at
// (a date with only an end at that end). `book_dates` is read-only between publications/imports
// (`publicationKey`), so cached reads hold the map in Cloudflare's edge cache (24h) and isolate memory.
let composedSeq = 0;
const composedHeld = new WeakMap<D1Database, { pub: string; map: Map<number, number>; seq: number }>();
export const composedQuery = () => `SELECT book,coalesce(start,end) AS year FROM book_dates WHERE axis='composed' AND coalesce(start,end) IS NOT NULL`;
export async function composedYears(env: Env, pubKey?: string): Promise<Map<number, number>> {
  const lag = Number(env.CATALOGUE_LAG);
  const keep = Number.isFinite(lag) && lag > 0;
  const seq = keep ? ++composedSeq : 0;
  let resolvedPub = pubKey;
  if (keep && !resolvedPub) {
    try { resolvedPub = publicationKey(await catalogueStamps(env)); } catch { resolvedPub = undefined; }
  }
  const canCache = keep && Boolean(resolvedPub);
  if (!canCache) {
    return new Map((await env.ATLAS.prepare(composedQuery()).all<{ book: number; year: number }>()).results.map(r => [r.book, r.year]));
  }
  const mem = composedHeld.get(env.ATLAS);
  if (mem && mem.pub === resolvedPub) return mem.map;

  const remember = (map: Map<number, number>) => {
    if (seq > (composedHeld.get(env.ATLAS)?.seq ?? 0)) {
      composedHeld.set(env.ATLAS, { pub: resolvedPub!, map, seq });
    }
    return map;
  };
  const edgeCache = typeof caches !== 'undefined' ? caches.default : null;
  const edgeReq = new Request(`https://glyphatlas.org/_composed_years/${encodeURIComponent(resolvedPub!)}`);
  const kept = edgeCache
    ? await edgeCache.match(edgeReq).then(hit => hit ? hit.json() as Promise<unknown> : null).catch(() => null)
    : null;
  if (Array.isArray(kept) && kept.every(e => Array.isArray(e) && e.length === 2 && Number.isSafeInteger(e[0]) && Number.isSafeInteger(e[1]))) {
    const map = new Map(kept as [number, number][]);
    if (map.size === kept.length) return remember(map);
  }

  const rows = (await env.ATLAS.prepare(composedQuery()).all<{ book: number; year: number }>()).results;
  const map = remember(new Map(rows.map(r => [r.book, r.year])));
  if (edgeCache) {
    await edgeCache.put(edgeReq, Response.json([...map.entries()], { headers: { 'cache-control': 'public, max-age=86400' } })).catch(() => {});
  }
  return map;
}
// Counts by fine style from cells, the withheld, reviewed and needing-fixing apart.
type StyleCounts = Record<FineStyle, number>;
type StyleTally = { styles: StyleCounts; withheld: StyleCounts; reviewed: StyleCounts; withheldReviewed: StyleCounts; flagged: StyleCounts; withheldFlagged: StyleCounts };
type StateSets = { reviewed: Set<number>; flagged: Set<number> };
const stateSets = (names: Map<string, string>): StateSets => ({ reviewed: reviewedStateCodes(names), flagged: flaggedStateCodes(names) });
const none = (): StyleCounts => Object.fromEntries(FINE_STYLE_NAMES.map(s => [s, 0])) as StyleCounts;
const emptyTally = (): StyleTally => ({ styles: none(), withheld: none(), reviewed: none(), withheldReviewed: none(), flagged: none(), withheldFlagged: none() });
function counted(cells: Cell[], keep: (cell: Cell) => boolean, lookup: StyleLookup, states: StateSets): StyleTally {
  const out = emptyTally();
  for (const cell of cells) if (keep(cell)) {
    const name = lookup.nameOf(cell.style);
    (cell.quiz === 0 ? out.withheld : out.styles)[name] += cell.n;
    if (cell.state !== null && states.reviewed.has(cell.state)) (cell.quiz === 0 ? out.withheldReviewed : out.reviewed)[name] += cell.n;
    if (cell.state !== null && states.flagged.has(cell.state)) (cell.quiz === 0 ? out.withheldFlagged : out.flagged)[name] += cell.n;
  }
  return out;
}
const total = (by: StyleCounts, selected: readonly FineStyle[] | null) =>
  (selected ?? FINE_STYLE_NAMES).reduce((sum, s) => sum + by[s], 0);
const plus = (a: StyleCounts, b: StyleCounts, sign = 1): StyleCounts =>
  Object.fromEntries(FINE_STYLE_NAMES.map(s => [s, a[s] + sign * b[s]])) as StyleCounts;
// A gallery's ranges answer RangeError for a cursor they did not write.
async function paged<T>(read: () => Promise<T>): Promise<T> {
  try { return await read() } catch (error) { if (error instanceof RangeError) throw new Problem(422, error.message); throw error }
}

type Scope = 'character' | 'grapheme' | 'variants';
type Gallery = { sources: Source[][]; chars: number[]; filed: number[]; away: Filed[]; here: Filed[] };
const NONE: Gallery = { sources: [], chars: [], filed: [], away: [], here: [] };
// Where a gallery's crops are: the character's range; a family's member ranges and its members' filed
// crops, less the crops a grapheme claim files under another family and with those it files under this
// one; or the character and its variants, one after another in code point order. `filedOnly` keeps
// only the crops with no character.
// A request reads its family's claims once, however many of its galleries ask.
const familyClaimsRead = new WeakMap<Card, ReturnType<typeof familyClaims>>();
function claimsOf(env: Env, card: Card, members: number[]) {
  if (!familyClaimsRead.has(card)) familyClaimsRead.set(card, familyClaims(env, cp(card.data.grapheme?.char ?? card.data.char), members));
  return familyClaimsRead.get(card)!;
}
type ReadAs = { count: number; corpus_count: number };
// How many of each character's crops a claim files under the card's grapheme, by character, leaving out
// those that stand under a finer form as the character's own gallery does.
async function readAs(env: Env, card: Card): Promise<Map<string, ReadAs>> {
  const { texts } = await familyOf(env, card), head = cp(card.data.grapheme?.char ?? card.data.char);
  const keys = [...new Set([head, ...[...texts.values()].map(cp)])];
  const rows = (await env.ATLAS.prepare(readAsQuery()).bind(JSON.stringify(keys)).all<{ char: string; kind: number; scheme: string | null; value: string | null; n: number }>()).results;
  const out = new Map<string, ReadAs>();
  for (const row of rows) {
    if (row.scheme !== null && !(row.scheme === 'ids' && await encodedOfDescription(row.value!) === row.char)) continue;
    const found = out.get(row.char) ?? out.set(row.char, { count: 0, corpus_count: 0 }).get(row.char)!;
    found[row.kind === 0 ? 'count' : 'corpus_count'] += row.n;
  }
  return out;
}
/** The crops of a character no grapheme claim files, as `grapheme=` names them. */
export const UNASSIGNED = 'unassigned';
// The grapheme a character's gallery is narrowed to, by the key of the head it is filed under now, or the
// crops no claim files. One character's crops can be read as several graphemes (寸 as 寸 and as 時).
async function attributionOf(env: Env, q: URLSearchParams, scope: Scope): Promise<string | null> {
  const asked = q.get('grapheme');
  if (!asked) return null;
  if (scope !== 'character') throw new Problem(422, 'Only the gallery of one character is narrowed to a grapheme.');
  if (asked === UNASSIGNED) return asked;
  if (!graphemeKey(asked)) throw new Problem(422, 'Invalid grapheme.');
  return (await keyHeads(env, [asked])).get(asked)!;
}
// What a kept answer narrowed to a grapheme is named by: the grapheme, and the claims it was read from.
const attributionKey = async (env: Env, attribution: string | null) => attribution ? `&g=${encodeURIComponent(`${attribution}:${claimsKey(await catalogueStamps(env))}`)}` : '';
type Attribution = { grapheme: string | null; char: string | null; count: number; corpus_count: number; keys?: string[] };
/** The crops of a character by the grapheme each is claimed to be read as, the most first and those with no
 *  claim last, the withheld among them; empty when no claim names one. A claim is the only evidence counted. */
async function attributionsOf(env: Env, card: Card): Promise<Attribution[]> {
  const own = gid(card, card.data.char);
  if (own === null) return [];
  const [{ away, here }, counts] = await Promise.all([characterSource(env, card, own), characterCounts(env, [own])]);
  if (!here.length) return [];
  const by = new Map<string, Attribution>();
  const left: Attribution = { grapheme: null, char: null, count: sum(counts.get(own), 0), corpus_count: sum(counts.get(own), 1) };
  for (const row of [...away, ...here]) left[row.kind === 0 ? 'count' : 'corpus_count']--;
  for (const row of here) {
    const group = by.get(row.head) ?? by.set(row.head, { grapheme: row.head, char: keyText(row.head), count: 0, corpus_count: 0 }).get(row.head)!;
    group[row.kind === 0 ? 'count' : 'corpus_count']++;
    // The other keys of the family its claims name, by which a reader of one crop's claim finds its group.
    if (row.grapheme !== row.head && !group.keys?.includes(row.grapheme)) (group.keys ??= []).push(row.grapheme);
  }
  const size = (a: Attribution) => a.count + a.corpus_count;
  return [...[...by.values()].sort((a, b) => size(b) - size(a) || (a.grapheme! < b.grapheme! ? -1 : 1)), ...(size(left) > 0 ? [left] : [])];
}
// A character's crops that stand under a finer form (`away`), and those of the rest a grapheme claim files
// (`here`). A request reads them once, however many of its galleries ask.
const characterSourceRead = new WeakMap<Card, Promise<{ away: Filed[]; here: FiledAt[] }>>();
function characterSource(env: Env, card: Card, own: number) {
  if (!characterSourceRead.has(card)) characterSourceRead.set(card, (async () => {
    const [away, claims] = await Promise.all([finerFormCropsOf(env, own, card.data.char), characterClaims(env, own)]);
    const finer = new Set(away.map(r => r.id));
    return { away, here: claims.filter(r => !finer.has(r.id)) };
  })());
  return characterSourceRead.get(card)!;
}
async function galleryOf(env: Env, card: Card, scope: Scope, filedOnly = false, attribution: string | null = null): Promise<Gallery> {
  if (scope === 'variants') {
    if (filedOnly) return NONE;
    const chars = writtenVariants(card.object, card.data.char).sort(byCodePoint).flatMap(c => { const id = gid(card, c); return id === null ? [] : [id] });
    return { ...NONE, sources: chars.map(key => [{ by: 'char', key }]), chars };
  }
  if (scope === 'grapheme') {
    const { head, members } = await familyOf(env, card), chars = filedOnly ? [] : members;
    if (head === null) return NONE;
    const claims = await claimsOf(env, card, members);
    const here = claims.here.filter(r => !filedOnly || r.char === null), except = claims.away.map(r => r.id);
    const sources: Source[] = [...chars.map(key => ({ by: 'char' as const, key, except })), ...members.map(key => ({ by: 'family' as const, key, except })),
      ...(here.length ? [{ by: 'claimed' as const, key: head, ids: here.map(r => r.id) }] : [])];
    return { sources: sources.length ? [sources] : [], chars, filed: members, away: claims.away.filter(r => !filedOnly || r.char === null), here };
  }
  const own = gid(card, card.data.char);
  if (own === null || filedOnly) return NONE;
  if (attribution) {
    const { away, here } = await characterSource(env, card, own);
    if (attribution !== UNASSIGNED) {
      const named = here.filter(r => r.head === attribution);
      return named.length ? { ...NONE, sources: [[{ by: 'claimed', key: own, ids: named.map(r => r.id) }]], here: named } : NONE;
    }
    const left = [...away, ...here];
    return { ...NONE, sources: [[{ by: 'char', key: own, except: left.map(r => r.id) }]], chars: [own], away: left };
  }
  const finer = await finerFormCropsOf(env, own, card.data.char);
  const except = finer.map(r => r.id);
  return { ...NONE, sources: [[{ by: 'char', key: own, ...(except.length ? { except } : {}) }]], chars: [own], away: finer };
}
async function cellsOf(env: Env, g: Gallery, kind: 0 | 1): Promise<Cell[]> {
  return (await allCells(env, g)).filter(cell => cell.kind === kind);
}
async function allCells(env: Env, g: Gallery): Promise<Cell[]> {
  const [chars, filed] = await Promise.all([characterCounts(env, g.chars), g.filed.length ? filedCounts(env, g.filed) : new Map<number, Cell[]>()]);
  return [...[...chars.values()].flat(), ...[...filed.values()].flat(), ...g.away.map(r => filedCell(r, -1)), ...g.here.map(r => filedCell(r, 1))];
}
/** Counts by fine style of the crops of a dated gallery, the withheld and reviewed apart: from the cells where they can answer (no year range, or the crops of no year on the witness
 *  axis), else counted over the range's own index. */
async function datedCounts(env: Env, g: Gallery, q: GalleryQuery, cells: Cell[], lookup: StyleLookup, states: StateSets): Promise<StyleTally> {
  const fromCells = (more: (cell: Cell) => boolean = () => true) => counted(cells, cell => (q.state == null || cell.state === q.state) && more(cell), lookup, states);
  const spec = yearSpec(q.years);
  if (!spec) return fromCells();
  if (!spec.ranges.length && spec.undated && q.axis !== 'composed') return fromCells(cell => cell.decade === null);
  const phase: Phase = q.axis === 'composed' ? 'K' : 'R';
  const countRange = async (ranged: GalleryQuery): Promise<StyleTally> => {
    const statements = g.sources.flat().flatMap(source => {
      const range = rangeCountQuery(ranged, phase, source);
      return range ? [env.ATLAS.prepare(range.sql).bind(...range.values)] : [];
    });
    const found = emptyTally();
    if (statements.length) for (const result of await env.ATLAS.batch(statements) as D1Result<{ style: number; quiz: number; state: number | null; n: number }>[])
      for (const row of result.results) {
        const name = lookup.nameOf(row.style);
        (row.quiz === 0 ? found.withheld : found.styles)[name] += row.n;
        if (row.state !== null && states.reviewed.has(row.state)) (row.quiz === 0 ? found.withheldReviewed : found.reviewed)[name] += row.n;
        if (row.state !== null && states.flagged.has(row.state)) (row.quiz === 0 ? found.withheldFlagged : found.flagged)[name] += row.n;
      }
    return found;
  };
  const combine = (a: StyleTally, b: StyleTally, sign = 1): StyleTally => ({
    styles: plus(a.styles, b.styles, sign),
    withheld: plus(a.withheld, b.withheld, sign),
    reviewed: plus(a.reviewed, b.reviewed, sign),
    withheldReviewed: plus(a.withheldReviewed, b.withheldReviewed, sign),
    flagged: plus(a.flagged, b.flagged, sign),
    withheldFlagged: plus(a.withheldFlagged, b.withheldFlagged, sign),
  });
  if (!spec.ranges.length && spec.undated) {
    // The crops of no composed date are those outside every dated book.
    return combine(fromCells(), await countRange({ ...q, years: null }), -1);
  }
  const ranged = await countRange(q);
  if (!spec.undated) return ranged;
  const undated = q.axis !== 'composed'
    ? fromCells(cell => cell.decade === null)
    : combine(fromCells(), await countRange({ ...q, years: null }), -1);
  return combine(ranged, undated, 1);
}
const datedFields = (dated: YearOptions | null) => dated ? { order: dated.order, axis: dated.axis, years: dated.years } : {};
function galleryQuery(kind: 0 | 1, g: Gallery, dated: YearOptions | null, composed: Map<number, number> | undefined,
  rest: { styles: number[] | null; state?: number | null; withheld: boolean; after: string | null; limit: number; seed: number }): GalleryQuery {
  return { kind, segments: g.sources, order: dated?.order ?? 'style', years: dated?.years ?? null, axis: dated?.axis ?? 'witness', composed, ...rest };
}

/** The collection's crops of a character, its family or its variants (`/layers/occurrences`), shuffled within
 *  each style by `seed`. */
export async function occurrences(env: Env, card: Card, q: URLSearchParams, ctx?: ExecutionContext) {
  const { data } = card, limit = integer(q, 'limit', 24, 200), after = paging(q), seed = integer(q, 'seed', 0, 2147483647), selected = parseStyleFilter(q);
  if (q.get('visual_group')) throw new Problem(422, 'Filter the corpus gallery by visual group.');
  const [state, names] = await Promise.all([stateCode(env, q.get('state')), codeNames(env)]);
  const lookup = styleLookup(names), states = stateSets(names);
  const withheld = q.get('withheld') === 'show';
  const widened = q.get('scope') === 'variants' || q.get('expand') === 'variants';
  const scope: Scope = widened ? 'variants' : q.get('scope') === 'grapheme' || q.get('expand') === 'grapheme' ? 'grapheme' : 'character';
  const dated = widened ? null : yearOptions(q, fail), attribution = await attributionOf(env, q, scope);
  const [g, attributions] = await Promise.all([galleryOf(env, card, scope, false, attribution), scope === 'character' && !after ? attributionsOf(env, card) : null]);
  const styleCodes = selected ? lookup.codesOf(selected) : null;
  const query = galleryQuery(0, g, dated, dated?.axis === 'composed' ? await composedYears(env) : undefined, { styles: styleCodes, state, withheld, after, limit, seed });
  const [cells, page] = await Promise.all([cellsOf(env, g, 0), paged(() => galleryPage(env, query))]);
  const items = await listingItems(env, page.ids, { ctx });
  const head = { ...data.candidates, query: data.code_point, code_point: data.code_point };
  const c = counted(cells, cell => state === null || cell.state === state, lookup, states);
  if (widened) {
    const all = total(withheld ? plus(c.styles, c.withheld) : c.styles, selected), n = Math.min(all, WIDENED_CAP);
    return { ...head, total: n, capped: all > WIDENED_CAP, available: items.length, items,
      counts: { total: n, exact: n, exact_total: n }, style_groups: FINE_STYLE_NAMES, scope: 'variants', withheld: null, status: 'ok', next: page.next };
  }
  // The counts by fine style are of every crop the gallery can list, withheld ones among them; its total
  // is of those it lists, and `withheld` of those it leaves out.
  const held = dated ? await datedCounts(env, g, query, cells, lookup, states) : c, styles = plus(held.styles, held.withheld), styles_reviewed = plus(held.reviewed, held.withheldReviewed), styles_flagged = plus(held.flagged, held.withheldFlagged), n = total(withheld ? styles : held.styles, selected);
  return { ...head, total: n, available: items.length, items, counts: { total: n, exact: n, exact_total: n }, styles, styles_reviewed, styles_flagged,
    style_groups: FINE_STYLE_NAMES, scope: q.get('scope') || 'character', status: 'ok',
    withheld: withheld ? null : total(held.withheld, selected), ...(attribution ? { grapheme: attribution } : {}), ...(attributions ? { attributions } : {}), ...datedFields(dated), next: page.next };
}

// A visual group's crops, read whole from `crop_visual`: a few hundred at most.
const VISUAL_MAX = 5000;
export const visualQuery = () => `SELECT id,char,family,style,state,shuffle,year,book FROM crops
  WHERE visual_group=? AND kind=1 AND visual_group IS NOT NULL LIMIT ${VISUAL_MAX}`;
type VisualRow = { id: number; char: number | null; family: number | null; style: number; state: number | null; shuffle: number; year: number | null; book: number };
// One page of a visual group's crops within a gallery, in the gallery's order and under its cursors,
// with the counts by fine style of those it lists.
async function visualPage(env: Env, g: Gallery, q: GalleryQuery, code: number, lookup: StyleLookup, states: StateSets) {
  const rows = (await env.ATLAS.prepare(visualQuery()).bind(code).all<VisualRow>()).results;
  const chars = new Set(g.chars), filed = new Set(g.filed), away = new Set(g.away.map(r => r.id)), here = new Set(g.here.map(r => r.id)), phases = phasesOf(q);
  const ranges = yearSpec(q.years)?.ranges ?? [], books = new Map(composedBooks(q));
  const placed = rows.filter(r => here.has(r.id) || !away.has(r.id) && (r.char !== null ? chars.has(r.char) : r.family !== null && filed.has(r.family))).flatMap(r => {
    const y = q.axis === 'composed' ? (q.composed?.get(r.book) ?? null) : r.year;
    const inRange = q.axis === 'composed' ? books.has(r.book) : y !== null && (!ranges.length || ranges.some(rg => y >= rg.from && y <= rg.to));
    const phase = phases.find(p => p === 'S' || (p === 'U' || p === 'N' ? y === null : inRange));
    return phase ? [{ ...r, phase, rank: phases.indexOf(phase), lead: phase === 'Y' || phase === 'C' ? y! : r.style }] : [];
  });
  const styles = none(), styles_reviewed = none(), styles_flagged = none();
  for (const r of placed) {
    const name = lookup.nameOf(r.style);
    styles[name]++;
    if (r.state !== null && states.reviewed.has(r.state)) styles_reviewed[name]++;
    if (r.state !== null && states.flagged.has(r.state)) styles_flagged[name]++;
  }
  const wantedCodes = q.styles ? new Set(q.styles) : null;
  const at = q.after ? await paged(async () => cursorOf(q.after!)) : null, seed = q.order === 'year' ? 0 : at ? at.seed : q.seed ?? 0;
  // Which side of the seed's point a crop is on: a shuffled style starts from the point, then goes round.
  const side = (shuffle: number) => shuffle >= seed ? 0 : 1;
  const shown = placed.filter(r => !wantedCodes || wantedCodes.has(r.style))
    .sort((a, b) => a.rank - b.rank || a.lead - b.lead || side(a.shuffle) - side(b.shuffle) || a.shuffle - b.shuffle || a.id - b.id);
  const name = (r: typeof shown[number]) => cursor(0, r.phase, r, seed);
  // A page starts after the cursor's place in the order, whether or not that crop is still listed.
  let start = 0;
  if (at) {
    const { segment, phase, after: [lead, shuffle, id] } = at;
    if (segment !== 0 || !phases.includes(phase)) throw new Problem(422, 'Invalid cursor.');
    const key = [phases.indexOf(phase), lead, side(shuffle), shuffle, id];
    start = shown.findIndex(r => { const k = [r.rank, r.lead, side(r.shuffle), r.shuffle, r.id]; for (let i = 0; i < 5; i++) if (k[i] !== key[i]) return k[i] > key[i]; return false });
    if (start < 0) start = shown.length;
  }
  const page = shown.slice(start, start + q.limit);
  return { ids: page.map(r => r.id), next: start + q.limit < shown.length ? name(page[page.length - 1]) : null, styles, styles_reviewed, styles_flagged };
}

/** The corpus glyphs of a character, its family or its variants (`/layers/candidates`), shuffled within
 *  each style by `seed`. */
export async function corpusOccurrences(env: Env, card: Card, q: URLSearchParams, ctx?: ExecutionContext) {
  const { data, detail } = card, limit = integer(q, 'limit', 24, 200), after = paging(q), seed = integer(q, 'seed', 0, 2147483647), selected = parseStyleFilter(q);
  const scope: Scope = q.get('scope') === 'grapheme' ? 'grapheme' : q.get('scope') === 'variants' ? 'variants' : 'character';
  const widened = scope === 'variants', dated = widened ? null : yearOptions(q, fail), visual = q.get('visual_group');
  const attribution = await attributionOf(env, q, scope);
  const [g, family, names] = await Promise.all([galleryOf(env, card, scope, visual === 'unassigned', attribution), galleryOf(env, card, 'grapheme'), codeNames(env)]);
  const lookup = styleLookup(names), states = stateSets(names);
  const styleCodes = selected ? lookup.codesOf(selected) : null;
  const query = galleryQuery(1, g, dated, dated?.axis === 'composed' ? await composedYears(env) : undefined, { styles: styleCodes, withheld: true, after, limit, seed });
  let page: { ids: number[]; next: string | null }, styles: StyleCounts, styles_reviewed: StyleCounts, styles_flagged: StyleCounts;
  if (visual && visual !== 'unassigned') {
    const code = await env.ATLAS.prepare(`SELECT code FROM codes WHERE field='visual_group' AND key=?`).bind(visual).first<{ code: number }>();
    ({ styles, styles_reviewed, styles_flagged, ...page } = code ? await visualPage(env, g, query, code.code, lookup, states) : { ids: [], next: null, styles: none(), styles_reviewed: none(), styles_flagged: none() });
  } else {
    const [cells, found] = await Promise.all([cellsOf(env, g, 1), paged(() => galleryPage(env, query))]);
    page = found;
    const c = dated ? await datedCounts(env, g, query, cells, lookup, states) : counted(cells, () => true, lookup, states);
    styles = plus(c.styles, c.withheld);
    styles_reviewed = plus(c.reviewed, c.withheldReviewed);
    styles_flagged = plus(c.flagged, c.withheldFlagged);
  }
  const [items, members, filed] = await Promise.all([listingItems(env, page.ids, { ctx }), characterCounts(env, family.chars), filedCounts(env, family.filed)]);
  const glyphs = (cells: Cell[]) => cells.filter(c => c.kind === 1).reduce((n, c) => n + c.n, 0);
  // The family's glyphs with no character, and with them those a grapheme claim files in or out.
  const claimed = (char: boolean) => [...family.away.filter(r => (r.char !== null) === char).map(r => filedCell(r, -1)),
    ...family.here.filter(r => (r.char !== null) === char).map(r => filedCell(r, 1))];
  const n = total(styles, selected), unassigned = glyphs([...[...filed.values()].flat(), ...claimed(false)]);
  return { ...data.candidates, code_point: data.code_point, total: widened ? Math.min(n, WIDENED_CAP) : n, capped: widened && n > WIDENED_CAP,
    available: items.length, items, ...(widened ? {} : { styles, styles_reviewed, styles_flagged, style_groups: FINE_STYLE_NAMES }), scope, status: 'ok', visual_analysis: detail.visual_analysis,
    family_total: glyphs([...[...members.values()].flat(), ...claimed(true)]) + unassigned, unassigned_count: unassigned, ...(attribution ? { grapheme: attribution } : {}), ...datedFields(dated), next: page.next };
}

// Decades and the time axis.

// The time axis and the books of a gallery are kept at the edge by the publication and the hour: a review
// moves a crop to another decade, book or character there within the hour. The decades of the copies'
// dates stand beside the card, so they are kept by what the card is, and always add up to it.
async function axisVersion(env: Env, now = Date.now()) {
  const stamps = await catalogueStamps(env, now);
  if (isFreshEnv(env)) return `w:${characterKey(stamps)}`;
  return `${publicationKey(stamps)}:${Math.floor(now / 3_600_000)}`;
}
const decadeOf = (year: number) => year - (((year % 10) + 10) % 10);
const byDecade = (a: number | null, b: number | null) => a === b ? 0 : a === null ? -1 : b === null ? 1 : a - b;
// One source's crops in the dated books of the composed axis, counted per book along `crop_char_book`
// or `crop_family_book`.
export function composedCountQuery(source: Source, kind: 0 | 1, books: number[]) {
  const { where, values } = sourceWhere(source, kind);
  const index = source.by === 'claimed' ? '' : ` INDEXED BY ${source.by === 'char' ? 'crop_char_book' : 'crop_family_book'}`;
  return { sql: `SELECT book,count(*) AS n FROM crops${index} WHERE ${[...where, ...(source.by === 'char' ? ['kind<2'] : [])].join(' AND ')}`
    + ` AND book IN (${books.join(',')}) GROUP BY book`, values };
}
/** A character's crops (or its family's) counted per decade of its book's date, the collection's and the
 *  corpus's apart, withheld ones among them, with the undated as decade null, sorted as SQLite sorts them (null first). On the
 *  witness axis the decades are the publication's counts and the reviews since; on the composed axis
 *  the crops in the dated books are counted per book and the rest are undated. */
export async function decades(env: Env, ctx: ExecutionContext, url: URL, tools: CharacterTools) {
  const q = url.searchParams, card = await characterCard(env, q.get('code_point') || '', tools, ctx), { data } = card;
  const axis = q.get('axis') === 'composed' ? 'composed' : 'witness', grapheme = q.get('scope') === 'grapheme';
  const version = axis === 'composed' ? await axisVersion(env) : `${(await currentPointer(env)).pub}:${characterKey(await catalogueStamps(env))}`;
  const attribution = await attributionOf(env, q, grapheme ? 'grapheme' : 'character');
  const key = new Request(`${url.origin}/layers/decades?t=${TOTALS_SHAPE}&v=${encodeURIComponent(version)}&c=${encodeURIComponent(data.code_point)}&s=${grapheme}&a=${axis}${await attributionKey(env, attribution)}`);
  return edge(ctx, key, async () => {
    const g = await galleryOf(env, card, grapheme ? 'grapheme' : 'character', false, attribution);
    const years = axis === 'composed' ? await composedYears(env) : new Map<number, number>(), books = [...years.keys()].sort((a, b) => a - b);
    const lists = await Promise.all(([0, 1] as const).map(async kind => {
      const cells = await cellsOf(env, g, kind);
      const by = new Map<number | null, number>(), add = (decade: number | null, n: number) => { if (n) by.set(decade, (by.get(decade) ?? 0) + n) };
      if (axis === 'witness') { for (const cell of cells) add(cell.decade, cell.n) }
      else {
        const statements = books.length ? g.sources.flat().map(source => {
          const { sql, values } = composedCountQuery(source, kind, books);
          return env.ATLAS.prepare(sql).bind(...values);
        }) : [];
        let dated = 0;
        for (const result of statements.length ? await env.ATLAS.batch(statements) as D1Result<{ book: number; n: number }>[] : [])
          for (const row of result.results) { add(decadeOf(years.get(row.book)!), row.n); dated += row.n }
        add(null, cells.reduce((n, c) => n + c.n, 0) - dated);
      }
      return [...by].sort((a, b) => byDecade(a[0], b[0])).map(([decade, n]) => [decade, n]);
    }));
    return { code_point: data.code_point, axis, scope: grapheme ? 'grapheme' : 'character', local: lists[0], corpus: lists[1] };
  });
}

// A gallery grouped by book: the books a character's crops (or its family's) come from, the most crops
// first, each with its first crops, the collection's and then the corpus's. Two records of one copy, a
// corpus's and the collection's, are one book, and the crops whose book no record names come last. The
// records and their counts are kept at the edge as the decades are; the crops are read from the database.
type BookCell = [kind: number, style: FineStyle, quiz: number, n: number, reviewed: number, flagged: number];
type BookRecord = { id: number; key: string; title: string | null; year: number | null; cells: BookCell[] };
const GALLERY_BOOKS = 60, BOOK_CROPS = 120;
/** The key of the crops whose book no record names. */
export const UNRECORDED = 'unrecorded';
// The くずし字データセット of the 東京大学史料編纂所 is published as one record and names no crop's document.
const DATASETS = new Set(['hi:kuzushiji-2023']);
// Records of one copy under unrelated keys, by the record they are kept with: the CODH corpus's of the
// same 国文学研究資料館 書誌ID, and the two みんなで翻刻 entries of NDL 2539136.
const COPIES: Record<string, string> = {
  'hl:48ADDF6AFC3EC1002E472AA1137F87AE': 'codh:100241706', 'hl:B7B8D4E48A5270A5A9660A5790907EFA': 'codh:100249476', 'hl:0C3E70E736947328B7062BED6947A189': 'codh:100249376',
  'hl:0E1D76C249C4E0E52A3D34F9E68389BB': 'codh:100249537', 'hl:1793909603875BE815ED30CF80427250': 'codh:200022050', 'hl:32399C08071CC4F9BEACC53997F08325': 'codh:100249371',
  'hl:7970d9964e0cfeafe30321827a62beae': 'hl:6E29B9B929C04E82EA49008079FA75D8',
};
/** The copy a record is of: みんなで翻刻's entry under either of its prefixes, HNG's text in either of its
 *  sets, the record `COPIES` keeps it with, and any other record's own key. */
export function copyOf({ key, title }: { key: string; title: string | null }): string {
  if (title === null || DATASETS.has(key)) return UNRECORDED;
  if (COPIES[key]) return copyOf({ key: COPIES[key], title });
  const honkoku = /^h[lk]:([0-9a-f]{32})$/i.exec(key), hng = /^hng(?:-kiridashi)?:(.+)$/.exec(key);
  return honkoku ? `honkoku:${honkoku[1].toLowerCase()}` : hng ? `hng:${hng[1]}` : key;
}
const bookIndex = (source: Source) => source.by === 'claimed' ? '' : ` INDEXED BY ${source.by === 'char' ? 'crop_char_book' : 'crop_family_book'}`;
/** One source's crops counted by book, style, withheld flag and review state, with one crop of each to name the book by. */
export function bookCellsQuery(source: Source, kind: 0 | 1) {
  const { where, values } = sourceWhere(source, kind);
  return { sql: `SELECT book,style,quiz,state,count(*) AS n,min(id) AS sample FROM crops${bookIndex(source)} WHERE ${[...where, ...(source.by === 'char' ? ['kind<2'] : [])].join(' AND ')}`
    + ' GROUP BY book,style,quiz,state', values };
}
// The books of these crops, and the year the year filter places them by.
export const booksOfQuery = () => `SELECT b.id,b.key,b.title,k.year FROM json_each(?) j CROSS JOIN crops k ON k.id=j.value JOIN books b ON b.id=k.book`;
/** One source's first crops in each of some books, by shuffle and id from `after` on: the rows of the
 *  books' own ranges of the index, at most `limit` a book, and each crop by its key. */
export function bookCropsQuery(source: Source, kind: 0 | 1, books: number[], filter: { styles: number[] | null; withheld: boolean }, after: [number, number] | null, limit: number) {
  const found = sourceWhere(source, kind), where = [...found.where, ...(source.by === 'char' ? ['kind<2'] : []), 'book=j.value'], values = [...found.values];
  if (filter.styles != null) {
    if (!filter.styles.length) where.push('1=0');
    else if (filter.styles.length === 1) { where.push('style=?'); values.push(filter.styles[0]); }
    else { where.push(`style IN (${filter.styles.map(() => '?').join(',')})`); values.push(...filter.styles); }
  }
  if (!filter.withheld) where.push('quiz=1');
  if (after) { where.push('(shuffle,id)>(?,?)'); values.push(...after) }
  return { sql: `SELECT k.id,k.book,k.shuffle FROM json_each(?) j CROSS JOIN crops k ON k.id IN (SELECT id FROM crops${bookIndex(source)}`
    + ` WHERE ${where.join(' AND ')} ORDER BY shuffle,id LIMIT ?)`, values: [JSON.stringify(books), ...values, limit] };
}
async function bookRecords(env: Env, ctx: ExecutionContext, origin: string, g: Gallery, code_point: string, scope: Scope, attribution: string | null, lookup: StyleLookup, states: StateSets): Promise<BookRecord[]> {
  const key = new Request(`${origin}/layers/books?b=4&t=${TOTALS_SHAPE}&v=${encodeURIComponent(await axisVersion(env))}&c=${encodeURIComponent(code_point)}&s=${scope}${await attributionKey(env, attribution)}`);
  return edge(ctx, key, async () => {
    const reads = g.sources.flat().flatMap(source => ([0, 1] as const).map(kind => ({ kind, ...bookCellsQuery(source, kind) })));
    if (!reads.length) return [];
    const results = await env.ATLAS.batch(reads.map(({ sql, values }) => env.ATLAS.prepare(sql).bind(...values))) as D1Result<{ book: number; style: number | null; quiz: number; state: number | null; n: number; sample: number }>[];
    const by = new Map<number, { sample: number; cells: Map<string, BookCell> }>();
    results.forEach((result, i) => {
      for (const row of result.results) {
        const book = by.get(row.book) ?? by.set(row.book, { sample: row.sample, cells: new Map() }).get(row.book)!;
        const fine = lookup.nameOf(row.style), at = `${reads[i].kind} ${fine} ${row.quiz}`, cell = book.cells.get(at);
        const rev = row.state !== null && states.reviewed.has(row.state) ? row.n : 0;
        const flg = row.state !== null && states.flagged.has(row.state) ? row.n : 0;
        if (cell) { cell[3] += row.n; cell[4] += rev; cell[5] += flg; }
        else book.cells.set(at, [reads[i].kind, fine, row.quiz, row.n, rev, flg]);
      }
    });
    const named = await env.ATLAS.prepare(booksOfQuery()).bind(JSON.stringify([...by.values()].map(book => book.sample)))
      .all<{ id: number; key: string; title: string | null; year: number | null }>();
    return named.results.map(row => ({ ...row, cells: [...by.get(row.id)!.cells.values()] }));
  });
}
type BookSort = 'count' | 'fewest' | 'year' | 'year_desc';
const BOOK_SORTS = new Set<BookSort>(['count', 'fewest', 'year', 'year_desc']);
type BookKey = { id: number; recorded: boolean; year: number | null; n: number };
function compareBooks(a: BookKey, b: BookKey, sort: BookSort): number {
  const rec = Number(b.recorded) - Number(a.recorded);
  if (rec) return rec;
  if (sort === 'fewest') return a.n - b.n || a.id - b.id;
  if (sort === 'year' || sort === 'year_desc') {
    const dated = Number(b.year !== null) - Number(a.year !== null);
    if (dated) return dated;
    if (a.year !== null && b.year !== null && a.year !== b.year) return sort === 'year' ? a.year - b.year : b.year - a.year;
  }
  return b.n - a.n || a.id - b.id;
}
function bookCursor(last: BookKey, sort: BookSort): string {
  return sort === 'year' || sort === 'year_desc' ? `${last.year === null ? 'u' : last.year}.${last.n}.${last.id}` : `${last.n}.${last.id}`;
}
function parseBookCursor(after: string, sort: BookSort): BookKey {
  if (sort === 'year' || sort === 'year_desc') {
    const at = /^(u|-?\d{1,5})\.(\d{1,10})\.(\d{1,10})$/.exec(after);
    if (!at) throw new Problem(422, 'Invalid cursor.');
    return { recorded: true, year: at[1] === 'u' ? null : Number(at[1]), n: Number(at[2]), id: Number(at[3]) };
  }
  const at = /^(\d{1,10})\.(\d{1,10})$/.exec(after);
  if (!at) throw new Problem(422, 'Invalid cursor.');
  return { recorded: true, year: null, n: Number(at[1]), id: Number(at[2]) };
}
function matchesDocumentToken(key: string, token: string): boolean {
  return token.endsWith(':*') && token.length > 2 ? key.startsWith(token.slice(0, -1)) : key === token;
}
function parseDocumentTokens(document: string): string[] {
  return [...new Set(document.split(',').map(s => s.trim()).filter(Boolean))].slice(0, 32);
}
function matchesDocumentFilter(book: { key: string; records: { key: string }[] }, tokens: string[]): boolean {
  return tokens.some(token => matchesDocumentToken(book.key, token) || book.records.some(record => matchesDocumentToken(record.key, token)));
}
/** `/layers/books`: a page of the books a gallery's crops come from, as many as hold `limit` crops, each
 *  with its first `per` and the cursor of its next ones; with `document`, the books matching that key,
 *  `prefix:*` glob, or comma-separated list (and with a single book's `after`, its crops from `after` on);
 *  with `attributions=1`, one work's page also counts the graphemes the form's crops are read as;
 *  with `list=1`, the compact list of matching books and counts without fetching crops. */
export async function bookGallery(env: Env, ctx: ExecutionContext, url: URL, tools: CharacterTools) {
  const q = url.searchParams, card = await characterCard(env, q.get('code_point') || '', tools, ctx), { data } = card;
  const scope: Scope = q.get('scope') === 'grapheme' ? 'grapheme' : 'character', selected = parseStyleFilter(q), withheld = q.get('withheld') === 'show';
  const selectedSet = selected ? new Set(selected) : null;
  const rawSort = q.get('sort') || 'count';
  if (!BOOK_SORTS.has(rawSort as BookSort)) throw new Problem(422, 'Unknown sort.');
  const sort = rawSort as BookSort;
  const listOnly = q.get('list') === '1';
  const per = Math.max(1, integer(q, 'per', 60, BOOK_CROPS)), limit = Math.max(1, integer(q, 'limit', BOOK_CROPS, BOOK_CROPS)), dated = yearOptions(q, fail), years = dated?.years ?? null, document = q.get('document'), after = q.get('after');
  if (dated?.axis === 'composed') throw new Problem(422, 'A gallery by book is narrowed by the dates of the copies.');
  const documentTokens = document !== null ? parseDocumentTokens(document) : null;
  const attribution = await attributionOf(env, q, scope);
  const [g, names] = await Promise.all([galleryOf(env, card, scope, false, attribution), codeNames(env)]);
  const lookup = styleLookup(names), states = stateSets(names);
  const styleCodes = selected ? lookup.codesOf(selected) : null;
  const datedRecords = (await bookRecords(env, ctx, url.origin, g, data.code_point, scope, attribution, lookup, states)).filter(record => matchesYear(record.year, years));
  // Group dated records by copy before document filtering so a document key matching any record of a copy selects the whole copy.
  const allCopies = new Map<string, typeof datedRecords>();
  for (const record of datedRecords) allCopies.set(copyOf(record), [...allCopies.get(copyOf(record)) ?? [], record]);
  const styles = { local: none(), corpus: none() }, styles_reviewed = { local: none(), corpus: none() }, styles_flagged = { local: none(), corpus: none() }, held = { local: none() };
  const found = [...allCopies].flatMap(([copy, copyRecords]) => {
    const recorded = copy !== UNRECORDED;
    const sized = copyRecords.map(record => {
      const count = { local: 0, corpus: 0 };
      for (const [kind, of, quiz, n] of record.cells) {
        const list = kind === 1 ? 'corpus' : 'local', back = kind === 0 && quiz === 0;
        if ((!selectedSet || selectedSet.has(of)) && (withheld || !back)) count[list] += n;
      }
      return { ...record, count, n: count.local + count.corpus };
    }).sort((a, b) => b.n - a.n || a.id - b.id);
    const key = recorded ? sized[0].key : UNRECORDED;
    if (documentTokens !== null && !matchesDocumentFilter({ key, records: sized }, documentTokens)) return [];
    for (const record of sized) {
      for (const [kind, of, quiz, n, rev = 0, flg = 0] of record.cells) {
        const list = kind === 1 ? 'corpus' : 'local', back = kind === 0 && quiz === 0;
        styles[list][of] += n;
        styles_reviewed[list][of] += rev;
        styles_flagged[list][of] += flg;
        if (back) held.local[of] += n;
      }
    }
    const of = sized.filter(record => record.n > 0);
    if (!of.length) return [];
    const count = { local: of.reduce((n, r) => n + r.count.local, 0), corpus: of.reduce((n, r) => n + r.count.corpus, 0) };
    const yearsOf = of.map(r => r.year).filter((y): y is number => y !== null);
    const year = recorded && yearsOf.length ? Math.min(...yearsOf) : null;
    return [{ id: of[0].id, recorded, key: recorded ? of[0].key : UNRECORDED, title: recorded ? of[0].title : null, year, records: of, count, n: count.local + count.corpus,
      page: recorded ? of.find(r => r.count.local)?.key ?? null : null }];
  }).sort((a, b) => compareBooks(a, b, sort));

  if (listOnly) {
    return {
      code_point: data.code_point,
      scope,
      total: found.length,
      books: found.map(book => ({
        id: book.key,
        title: book.title,
        records: book.records.map(record => record.key),
        count: book.n,
        local: book.count.local,
        corpus: book.count.corpus,
        year: book.year,
      })),
    };
  }

  // A single book's own pages go by list, shuffle and id; a page of books (or a multi-book filter) by its active sort order and id.
  const singleBook = document !== null && !document.includes(',') && !document.endsWith(':*') && found.length <= 1;
  let books = found, from: [0 | 1, number, number] | null = null;
  if (singleBook) {
    if (after) {
      const at = /^([01])\.(\d{1,10})\.([0-9a-z]{1,11})$/.exec(after), crop = at ? cropOf(at[3]) : null;
      if (!at || crop === null) throw new Problem(422, 'Invalid cursor.');
      from = [Number(at[1]) as 0 | 1, Number(at[2]), crop];
    }
  } else if (after) {
    const cursor = parseBookCursor(after, sort);
    books = found.filter(book => compareBooks(book, cursor, sort) > 0);
  }
  // What is listed, and withheld from it, are the records' as its books are, the hour's. The counts by style
  // are the card's on the first page, where no years or document narrow them.
  const listed = { local: total(withheld ? styles.local : plus(styles.local, held.local, -1), selected), corpus: total(styles.corpus, selected) }, back = total(held.local, selected);
  if (!years && document === null && !after) {
    const cells = await allCells(env, g);
    for (const kind of [0, 1] as const) {
      const c = counted(cells, cell => cell.kind === kind, lookup, states);
      styles[kind ? 'corpus' : 'local'] = plus(c.styles, c.withheld);
      styles_reviewed[kind ? 'corpus' : 'local'] = plus(c.reviewed, c.withheldReviewed);
      styles_flagged[kind ? 'corpus' : 'local'] = plus(c.flagged, c.withheldFlagged);
    }
  }
  const page: typeof found = [], rest = books.length;
  for (let crops = 0; page.length < Math.min(rest, GALLERY_BOOKS) && crops < limit; crops += Math.min(per, page[page.length - 1].n)) page.push(books[page.length]);

  type Row = { id: number; book: number; shuffle: number; kind: 0 | 1 };
  const reads = ([0, 1] as const).flatMap(kind => {
    const ids = page.flatMap(book => book.records.filter(record => kind ? record.count.corpus : record.count.local).map(record => record.id));
    if (!ids.length || (from && from[0] > kind)) return [];
    // Of the crops a claim files here, only those of these books are looked up.
    const filed = new Set(ids), here = g.here.filter(r => r.kind === kind && filed.has(r.book)).map(r => r.id);
    return g.sources.flat().map(source => source.by === 'claimed' ? { ...source, ids: here } : source).filter(source => source.by !== 'claimed' || source.ids.length)
      .map(source => ({ kind, ...bookCropsQuery(source, kind, ids, { styles: styleCodes, withheld: kind === 1 || withheld }, from && from[0] === kind ? [from[1], from[2]] : null, per + 1) }));
  });
  const rows = new Map<typeof found[number], Row[]>(page.map(book => [book, []])), bookOf = new Map(page.flatMap(book => book.records.map(record => [record.id, book])));
  if (reads.length) (await env.ATLAS.batch(reads.map(({ sql, values }) => env.ATLAS.prepare(sql).bind(...values))) as D1Result<Row>[])
    .forEach((result, i) => { for (const row of result.results) rows.get(bookOf.get(row.book)!)!.push({ ...row, kind: reads[i].kind }) });
  for (const list of rows.values()) list.sort((a, b) => a.kind - b.kind || a.shuffle - b.shuffle || a.id - b.id);
  const shown = [...rows.values()].flatMap(list => list.slice(0, per));
  const items = new Map((await listingItems(env, shown.map(row => row.id), { ctx })).map(item => [item.id, item]));
  const last = page[page.length - 1];
  const attributions = scope === 'character' && !after && (document === null || q.get('attributions') === '1') ? await attributionsOf(env, card) : null;
  return { code_point: data.code_point, scope, ...(attribution ? { grapheme: attribution } : {}), ...(attributions ? { attributions } : {}), per, total: found.length, styles, styles_reviewed, styles_flagged, listed, style_groups: FINE_STYLE_NAMES, withheld: withheld ? null : back,
    groups: page.map(book => {
      const list = rows.get(book)!, end = list[per - 1];
      return { document: book.key, records: book.records.map(record => record.key), title: book.title, page: book.page, count: book.count, items: list.slice(0, per).flatMap(row => { const item = items.get(publicId(row.id)); return item ? [{ ...item, origin: row.kind ? 'corpus' : 'collection' }] : [] }),
        next: list.length > per ? `${end.kind}.${end.shuffle}.${publicId(end.id)}` : null };
    }).filter(group => from !== null || group.items.length > 0),
    next: !singleBook && page.length < rest ? bookCursor(last, sort) : null };
}

// A character's or grapheme's crops along its time axis (編年): each decade's crops counted, and a few of
// them drawn by their shuffle so each decade shows a fair sample; the undated as decade null. A crop is
// placed by its book's date on `axis`, and the crops may be narrowed to a style group, a kind of
// production (`handwritten`, `printed`, `inscribed` and what is under it) or some of the grapheme's
// characters (a script's). Each source's crops are read once along their index (`crop_year` and
// `crop_undated`, or `crop_char_book`, and the family's) and ranked in the database, so a request reads
// the crops it counts and answers the few it shows; a production on the witness axis, or a crop outside
// the composed axis's books, reads its crop's row as well. The edge keeps the answer an hour.
const CHRONOLOGY_MAX = 240;
export type ChronologyFilter = { styles: FineStyle[] | null; productions: string[] | null; chars: string[] };
function chronologyFilter(q: URLSearchParams): ChronologyFilter {
  const rawProduction = q.get('production');
  let productions: string[] | null = null;
  if (rawProduction && rawProduction !== 'all') {
    const parts = [...new Set(rawProduction.split(',').map(s => s.trim()).filter(Boolean))];
    if (parts.length > 16) throw new Problem(422, 'Too many productions.');
    for (const part of parts) {
      if (!/^[a-z_]+(\/[a-z_]+)*$/.test(part)) throw new Problem(422, 'Unknown production.');
    }
    if (parts.length) productions = parts;
  }
  const chars = (q.get('chars') ?? '').split(',').filter(Boolean);
  if (chars.length > FAMILY_MAX || chars.some(c => [...c].length > 4)) throw new Problem(422, `Name at most ${FAMILY_MAX} characters.`);
  return { styles: parseStyleFilter(q), productions, chars };
}
// A production and every node under it: `printed` takes `printed/woodblock`, compared as text. The
// table holds a few dozen rows.
export const productionsQuery = () => `SELECT id FROM productions WHERE key=? OR substr(key,1,?)=?`;
// Characters by text, through `graphemes`' unique key.
export const graphemeIdsQuery = () => `SELECT id,text FROM graphemes WHERE text IN (SELECT value FROM json_each(?))`;
// A grapheme's family by its head, through `grapheme_head`: the characters a grapheme a form writes holds.
export const writeFamiliesQuery = () => `SELECT id,text,head FROM graphemes WHERE head IN (SELECT value FROM json_each(?))`;
type Ranked = { id: number; decade: number | null; shuffle: number; bucket: number };
const DECADE = (year: string) => `CASE WHEN ${year} IS NULL THEN NULL ELSE (${year} - (((${year} % 10) + 10) % 10)) END`;
/** The statements that read one source's crops for the time axis, the dated and the undated, on either
 *  axis: each decade's first `per` crops by shuffle and id, each with its decade and how many crops the
 *  decade holds. Each ranks the source's crops it reads along its index, so the database sorts them. */
export function chronologyQueries(source: Source, kind: 0 | 1, axis: 'witness' | 'composed',
  filter: { styles: number[] | null; productions: number[] | null; withheld: boolean }, composed: [number, number][], per: number) {
  const char = source.by === 'char', claimed = source.by === 'claimed', found = sourceWhere(source, kind);
  const by = [...found.where, ...(char ? ['kind<2'] : [])].join(' AND '), extra: string[] = [], values = [...found.values];
  if (filter.styles != null) {
    if (!filter.styles.length) extra.push('1=0');
    else if (filter.styles.length === 1) { extra.push('style=?'); values.push(filter.styles[0]); }
    else { extra.push(`style IN (${filter.styles.map(() => '?').join(',')})`); values.push(...filter.styles); }
  }
  if (filter.productions) extra.push(`production IN (${filter.productions.join(',') || 'NULL'})`);
  if (!filter.withheld) extra.push('quiz=1');
  const tail = extra.map(c => ' AND ' + c).join('');
  const read = (from: string, decade: string) => ({ sql: `SELECT id,decade,shuffle,bucket FROM (SELECT id,${decade} AS decade,shuffle,
    row_number() OVER (PARTITION BY ${decade} ORDER BY shuffle,id) AS r,count(*) OVER (PARTITION BY ${decade}) AS bucket FROM crops ${from}${tail}) WHERE r<=?`,
    values: [...values, per] });
  if (axis === 'witness') return [
    read(`${claimed ? '' : `INDEXED BY ${char ? 'crop_year' : 'crop_family_year'} `}WHERE ${by} AND year IS NOT NULL`, DECADE('year')),
    read(char ? `INDEXED BY ${kind === 0 ? 'crop_undated' : 'crop_undated_corpus'} WHERE ${by} AND kind=${kind} AND year IS NULL` : `WHERE ${by} AND year IS NULL`, 'NULL'),
  ];
  const books = composed.map(([b]) => b).join(',');
  if (!composed.length) return [read(`WHERE ${by}`, 'NULL')];
  return [
    read(`${claimed ? '' : `INDEXED BY ${char ? 'crop_char_book' : 'crop_family_book'} `}WHERE ${by} AND book IN (${books})`,
      `CASE book ${composed.map(([b, y]) => `WHEN ${b} THEN ${decadeOf(y)}`).join(' ')} END`),
    read(`WHERE ${by} AND +book NOT IN (${books})`, 'NULL'),
  ];
}
const productionKeys = new Map<string, number[]>();
async function productionIds(env: Env, key: string): Promise<number[]> {
  const hit = productionKeys.get(key);
  if (hit) return hit;
  const ids = (await env.ATLAS.prepare(productionsQuery()).bind(key, key.length + 1, key + '/').all<{ id: number }>()).results.map(row => row.id);
  productionKeys.set(key, ids);
  return ids;
}
export async function chronology(env: Env, ctx: ExecutionContext, url: URL, tools: CharacterTools) {
  const q = url.searchParams, card = await characterCard(env, q.get('code_point') || '', tools, ctx), { data } = card;
  const axis = q.get('axis') === 'composed' ? 'composed' : 'witness', grapheme = q.get('scope') === 'grapheme';
  const per = Math.max(1, integer(q, 'per', 6, 12)), filter = chronologyFilter(q), withheld = q.get('withheld') === 'show';
  const version = await axisVersion(env);
  const key = new Request(`${url.origin}/layers/chronology?t=${TOTALS_SHAPE}&v=${encodeURIComponent(version)}&c=${encodeURIComponent(data.code_point)}&s=${grapheme}&a=${axis}&p=${per}`
    + `&f=${encodeURIComponent(JSON.stringify(filter))}&w=${withheld}`);
  return edge(ctx, key, async () => {
    const [productions, composed, g, wanted, lookup] = await Promise.all([
      filter.productions ? Promise.all(filter.productions.map(key => productionIds(env, key))).then(lists => [...new Set(lists.flat())]) : null,
      axis === 'composed' ? composedYears(env).then(years => [...years].sort((a, b) => a[0] - b[0])) : [],
      galleryOf(env, card, grapheme ? 'grapheme' : 'character'),
      // Some of the family's characters: their ranges only, and no crop of no character.
      filter.chars.length ? env.ATLAS.prepare(graphemeIdsQuery()).bind(JSON.stringify(filter.chars)).all<{ id: number }>()
        .then(r => new Set(r.results.map(row => row.id))) : null,
      codeNames(env).then(styleLookup),
    ]);
    const styleCodes = filter.styles ? lookup.codesOf(filter.styles) : null;
    const sources = g.sources.flat().filter(s => !wanted || (s.by === 'char' && wanted.has(s.key)));
    const lists = await Promise.all(([0, 1] as const).map(async kind => {
      const statements = sources.flatMap(source => chronologyQueries(source, kind, axis, { styles: styleCodes, productions, withheld: kind === 1 || withheld }, composed, per))
        .map(({ sql, values }) => env.ATLAS.prepare(sql).bind(...values));
      const results = statements.length ? (await env.ATLAS.batch(statements) as D1Result<Ranked>[]).map(r => r.results) : [];
      // Each decade's crops ranked by shuffle and id across the sources, counted over every source, the
      // decades as SQLite sorts them (null first).
      const by = new Map<number | null, { ranked: Ranked[]; bucket: number }>();
      for (const rows of results) {
        const counted = new Set<number | null>();
        for (const row of rows) {
          const d = by.get(row.decade) ?? by.set(row.decade, { ranked: [], bucket: 0 }).get(row.decade)!;
          d.ranked.push(row);
          if (!counted.has(row.decade)) { counted.add(row.decade); d.bucket += row.bucket }
        }
      }
      return [...by].sort((a, b) => byDecade(a[0], b[0])).map(([decade, d]) => ({ decade, ranked: d.ranked.sort((x, y) => x.shuffle - y.shuffle || x.id - y.id), bucket: d.bucket }));
    }));
    // At most CHRONOLOGY_MAX crops of each list are drawn: across many decades each shows fewer, and
    // past the cap the first decades keep theirs.
    const fewer = (found: { decade: number | null; ranked: Ranked[] }[]) => {
      const take = (k: number) => found.flatMap(d => d.ranked.slice(0, k).map((row, i) => ({ ...row, r: i + 1 })));
      let k = per;
      while (k > 1 && take(k).length > CHRONOLOGY_MAX) k--;
      return take(k).slice(0, CHRONOLOGY_MAX);
    };
    type Bucket = { decade: number | null; local: number; corpus: number; items: Json[] };
    const buckets = new Map<number | null, Bucket>();
    const bucketOf = (decade: number | null) => buckets.get(decade) ?? buckets.set(decade, { decade, local: 0, corpus: 0, items: [] }).get(decade)!;
    for (const d of lists[0]) bucketOf(d.decade).local = d.bucket;
    for (const d of lists[1]) bucketOf(d.decade).corpus = d.bucket;
    // A decade shows the collection's crops first; the corpus fills what is left of its `per`.
    const own = fewer(lists[0]), shown = new Map<number | null, number>();
    for (const row of own) shown.set(row.decade, (shown.get(row.decade) ?? 0) + 1);
    const glyphs = fewer(lists[1]).filter(row => row.r <= per - (shown.get(row.decade) ?? 0));
    const [local, corpus] = await Promise.all([listingItems(env, own.map(r => r.id), { ctx }), listingItems(env, glyphs.map(r => r.id), { ctx })]);
    const decadeOfCrop = new Map([...own, ...glyphs].map(r => [r.id, r.decade]));
    for (const item of local) bucketOf(decadeOfCrop.get(cropOf(item.id)!) ?? null).items.push({ ...item, origin: 'collection' });
    for (const item of corpus) bucketOf(decadeOfCrop.get(cropOf(item.id)!) ?? null).items.push({ ...item, origin: 'corpus' });
    const all = [...buckets.values()];
    for (const bucket of all) bucket.items = bucket.items.slice(0, per);
    return { code_point: data.code_point, char: data.char, axis, scope: grapheme ? 'grapheme' : 'character', per,
      buckets: all.filter(b => b.decade !== null).sort((a, b) => a.decade! - b.decade!), undated: buckets.get(null) ?? { decade: null, local: 0, corpus: 0, items: [] } };
  });
}

// Lists, the character page, citations.

/** A page of the card lists (`/layers/graphemes`, `/layers/ligatures`): the families of several
 *  characters, or the ligatures, by code point. `total` is the page's length, as it always was. */
export async function cards(env: Env, list: 'graphemes' | 'ligatures', q: URLSearchParams, ctx: ExecutionContext) {
  const { items } = await cardList(env, list, integer(q, 'offset', 0), integer(q, 'limit', 200, 500), ctx);
  return { items, total: items.length };
}

/** The character page (`/layers/characters/:cp`): the card's detail, its 異体字 and words. Its crops
 *  are `/layers/occurrences`, which pages them. */
export async function characterPage(env: Env, ctx: ExecutionContext, url: URL, value: string, tools: CharacterTools) {
  const card = await characterCard(env, value, tools, ctx), { detail } = card;
  const stamps = await catalogueStamps(env), version = characterKey(stamps), pubVersion = publicationKey(stamps), claimed = claimsKept(env, claimsKey(stamps));
  // Counts are the publication's and the reviews since: a card built after its generation moved and before
  // its pointer did is the last one's.
  const counted = `${(await currentPointer(env)).pub}:${version}`;
  const includeDerived = url.searchParams.get('derived') !== '0';
  const [variants, words, usage, enrichedDetail] = await Promise.all([variantsOf(env, ctx, url.origin, card, counted, claimed, includeDerived),
    wordsOf(env, ctx, url.origin, detail.char, pubVersion), familyUsage(env, ctx, url.origin, card, counted, claimed),
    withGroupPendingPreviews(env, detail, ctx)]);
  // A card with no `members` keeps none: an empty list would read as a family with no forms.
  const listed = enrichedDetail.grapheme?.members;
  const members = listed && usage ? listed.map((member: Json) => ({ ...member, ...(usage.forms[member.char] ?? {}) })) : listed;
  return { ...enrichedDetail, ...(listed && usage ? { grapheme: { ...enrichedDetail.grapheme, members, ...usage.total, sole: usage.sole } } : {}), variants, words, query: enrichedDetail.code_point };
}

const CITABLE_CHARACTER = /^U\+[0-9A-Fa-f]{4,6}(-U\+[0-9A-Fa-f]{4,6})*$/;
/** A citation of a grapheme or a form (`/atlas/cite/grapheme|form/:cp`), as CSL-JSON, BibTeX or
 *  Hayagriva (`?format=`). It is read again once the catalogue version moves, and on each new day (in
 *  UTC), the date it was accessed. */
export async function citeCharacter(env: Env, ctx: ExecutionContext, url: URL, kind: 'grapheme' | 'form', raw: string, tools: CharacterTools,
  open: Record<string, string>): Promise<Response> {
  let id: string;
  try { id = decodeURIComponent(raw) } catch { throw new Problem(404, 'Nothing is published at this address.') }
  const token = url.searchParams.get('v'), format = (url.searchParams.get('format') ?? 'csl') as Format;
  if (id.length > 512 || (token !== null && !/^[0-9a-z]{6}$/.test(token)) || !FORMATS.includes(format)) throw new Problem(422, 'Invalid citation address.');
  if (!CITABLE_CHARACTER.test(id)) throw new Problem(404, 'Character not found.');
  const now = new Date(), day: Day = [now.getUTCFullYear(), now.getUTCMonth() + 1, now.getUTCDate()];
  const key = new Request(`${url.origin}/atlas/cite/${kind}/${encodeURIComponent(id)}?v=${token ?? ''}&f=${format}&d=${day.join('-')}&c=${encodeURIComponent(await catalogueVersion(env))}`);
  const cached = await caches.default.match(key);
  if (cached) return new Response(cached.body, { headers: { ...Object.fromEntries(cached.headers), 'cache-control': 'no-cache' } });
  const entry = characterEntry(kind, (await characterCard(env, id.split('-').join(' '), tools, ctx)).detail);
  const body = format === 'bibtex' ? bibtex(entry, url.origin, day) + '\n' : format === 'hayagriva' ? hayagriva(entry, url.origin, day)
    : JSON.stringify([csl(entry, url.origin, day)], null, 2);
  // The edge keeps a copy for the day it is dated; a browser asks again, so a citation is never dated a day late.
  const headers = { 'content-type': CITE_TYPES[format], 'x-content-type-options': 'nosniff', ...open };
  ctx.waitUntil(caches.default.put(key, new Response(body, { headers: { ...headers, 'cache-control': `public, max-age=${CITE_TTL}` } })));
  return new Response(body, { headers: { ...headers, 'cache-control': 'no-cache' } });
}

const DESCRIBED_START = '\u2FF0';
const DESCRIBED_END = '\u3000';
const DESCRIBED_CHUNK = 200;
const DESCRIBED_MAX_CHUNKS = 5;

export const describedGraphemesQuery = (after: boolean) => `SELECT g.id,g.text,h.text AS head
  FROM graphemes g LEFT JOIN graphemes h ON h.id=g.head
  WHERE g.text${after ? '>' : '>='}? AND g.text<?
  ORDER BY g.text ASC LIMIT ?`;

export const describedCheckedCountsQuery = () => `SELECT char,count(*) AS n FROM crops
  WHERE char IN (SELECT value FROM json_each(?)) AND kind<2 AND state=1 AND quiz=1
  GROUP BY char`;

export type DescribedItem = { ids: string; code_point: string; checked_count: number; grapheme: string | null };

/** Unencoded IDS descriptions in `graphemes` with at least `min_checked` reviewed, non-withheld crops
 *  (`/layers/described?min_checked=2&limit=50&after=`), paged by IDS text over the `graphemes(text)`
 *  index and counted from the covering `crop_char` index. */
export async function describedIds(env: Env, q: URLSearchParams): Promise<{ min_checked: number; items: DescribedItem[]; next: string | null }> {
  const minChecked = integer(q, 'min_checked', 2, 100);
  if (minChecked < 1) throw new Problem(422, 'Invalid min_checked.');
  const limit = integer(q, 'limit', 50, 100);
  if (limit < 1) throw new Problem(422, 'Invalid limit.');
  const rawAfter = q.get('after');
  if (rawAfter !== null && (rawAfter.length > 128 || rawAfter < DESCRIBED_START || rawAfter >= DESCRIBED_END)) {
    throw new Problem(422, 'Invalid after.');
  }

  let cursor: string | null = rawAfter;
  const items: DescribedItem[] = [];
  let next: string | null = null;

  for (let chunk = 0; chunk < DESCRIBED_MAX_CHUNKS && items.length < limit; chunk++) {
    const rows = (await env.ATLAS.prepare(describedGraphemesQuery(cursor !== null))
      .bind(cursor ?? DESCRIBED_START, DESCRIBED_END, DESCRIBED_CHUNK)
      .all<{ id: number; text: string; head: string | null }>()).results;
    if (!rows.length) { next = null; break; }

    const valid = rows.filter(row => idsCharacter(row.text));
    const counts = new Map<number, number>();
    if (valid.length) {
      const counted = (await env.ATLAS.prepare(describedCheckedCountsQuery())
        .bind(JSON.stringify(valid.map(row => row.id)))
        .all<{ char: number; n: number }>()).results;
      for (const row of counted) counts.set(row.char, row.n);
    }

    let filled = false;
    for (let i = 0; i < rows.length; i++) {
      const row = rows[i];
      const n = counts.get(row.id) ?? 0;
      if (n >= minChecked) {
        items.push({
          ids: row.text,
          code_point: cp(row.text),
          checked_count: n,
          grapheme: row.head && row.head !== row.text ? row.head : null,
        });
        if (items.length >= limit) {
          const hasMore = i + 1 < rows.length || rows.length === DESCRIBED_CHUNK;
          next = hasMore ? row.text : null;
          filled = true;
          break;
        }
      }
    }
    if (filled) break;

    if (rows.length < DESCRIBED_CHUNK) {
      next = null;
      break;
    }
    cursor = rows[rows.length - 1].text;
    next = cursor;
  }

  return { min_checked: minChecked, items, next };
}
