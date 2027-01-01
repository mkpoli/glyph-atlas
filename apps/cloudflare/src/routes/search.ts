// Character search on the new storage layout: the names a query gives (`names` in ATLAS), the cards
// from the reference objects (`atlas3Reference.ts`, decision record 0007), the family each card files
// under from `graphemes.head`, and the IDS editor's substitutes from `component_variants`.
//
// A card's `data` is in the summary shard of its family head. A list reads the name list and the
// summary shards of the families the query names; the kanji of a kana reading come with their families
// in the reading's shard, and the 異体字 of a one-character query with theirs in its card's object.
import { characterObject, characterIds, componentMatches, familyCards, familySummaries, nameIndex, readingKanji as readingObject, structureSource, type NameIndex, type Structure } from '../atlas3Reference';
import { charactersOfDescription, structureCanonMatches, structureOfCharacter, structureOfDescription } from '../structureCanon';
import { normaliseParts } from '../customParts';
import { FORM_TEXT_LONGEST, compatibility, isSequence, structureKey, written } from '../representation';
import { boardFormsOf, claimedStructures, dissociatedFormsOf, foldGraphOf, formLinksOf, legacyStructuresFor, standingOf, structureOrderOf } from './claims';
import { catalogueVersion } from '../atlas3Stamps';
import { Problem } from '../busy';
import { idsCharacter, isExtJ, isSeal } from '../category';
import { componentTerm } from '../components';
import { describedCharacters } from '../idsSearch';
import { idsPattern, isOpenPattern } from '../idsPattern';
import { arithmeticFormula, isArithmetic } from '../hanArithmetic';
import { hanInputComponentMatches, hanInputRecombine, hanInputSearch, hasHanInputSyntax, isHan } from '../hanInput';
import { hira } from '../index';
import { integer, literal } from '../input';
import { modernSpellings } from '../kanaSpelling';
import { rareMatchRecords, rareMatches, rareOf, rareRecord, recordId, type RareMatch } from '../rare';
import { candidateNamed, candidateTerm, describable, irgOf, workingSet } from '../irgWorkingSet';
import { describedCard, extJCard, keepsApart } from './character';

type Json = any;
const cp = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');
const textOf = (codePoint: string) => String.fromCodePoint(...codePoint.split(' ').map(p => parseInt(p.slice(2), 16)));
// Text in code point order, as SQLite compares it.
export const byCodePoint = (a: string, b: string) => {
  const x = [...a], y = [...b];
  for (let i = 0; i < Math.min(x.length, y.length); i++) if (x[i] !== y[i]) return x[i].codePointAt(0)! - y[i].codePointAt(0)!;
  return x.length - y.length;
};

// A hit is a card by its code point(s) and the rank of what found it.
type Hit = { code: string; rank: number; variant_of?: string };

// The names a typed term gives, as typed, in hiragana and in lower case; the best rank of each card.
export const namesQuery = () => `SELECT code_point,min(rank) AS rank FROM names WHERE text IN (?,?,?) GROUP BY code_point`;
// Each character's family head, by the `graphemes` text key; a character with no head is its own family.
export const headsQuery = () => `SELECT g.text,h.text AS head FROM graphemes g LEFT JOIN graphemes h ON h.id=g.head
  WHERE g.text IN (SELECT value FROM json_each(?))`;

// The cards the names give, best rank first, then the most frequent, then by code point text: at most
// `limit`. `names` files a name under one code point; a card of several code points is named by its
// own text and by its code points in lower case, at rank 0, which the name list answers.
async function aliasHits(env: Env, index: NameIndex, term: string, limit: number): Promise<Hit[]> {
  const typed = literal(term), lower = term.toLowerCase();
  const rows = (await env.ATLAS.prepare(namesQuery()).bind(typed, hira(term), lower).all<{ code_point: number; rank: number }>()).results;
  const ranks = new Map<string, number>();
  for (const row of rows) {
    const code = 'U+' + row.code_point.toString(16).toUpperCase().padStart(4, '0');
    if (index.occurrences.has(code)) ranks.set(code, row.rank);
  }
  const spelled = /^u\+[0-9a-f]{4,6}( u\+[0-9a-f]{4,6})+$/.test(lower) ? [lower.toUpperCase()] : [];
  for (const code of [cp(typed), cp(hira(term)), cp(lower), ...spelled])
    if (code.includes(' ') && index.occurrences.has(code)) ranks.set(code, 0);
  return [...ranks].map(([code, rank]) => ({ code, rank }))
    .sort((a, b) => a.rank - b.rank || index.occurrences.get(b.code)! - index.occurrences.get(a.code)! || (a.code < b.code ? -1 : a.code > b.code ? 1 : 0))
    .slice(0, limit);
}

// The `data` of the cards of each family the codes file under, by code point: the cards held already,
// and one summary shard per family of the rest. While a reference load lands, `graphemes` can file a
// character under a family whose shard does not hold it yet, or a shard held here can be the one from
// before: such a character's card is read from its own object, which every load keeps under one key.
async function cardsOf(env: Env, codes: string[], held: Map<string, Json>, ctx?: ExecutionContext): Promise<Map<string, Json>> {
  const wanted = [...new Set(codes)].filter(code => !held.has(code));
  if (!wanted.length) return held;
  const rows = (await env.ATLAS.prepare(headsQuery()).bind(JSON.stringify(wanted.map(textOf)))
    .all<{ text: string; head: string | null }>()).results;
  const heads = new Map(rows.map(row => [cp(row.text), row.head === null ? cp(row.text) : cp(row.head)]));
  const cards = new Map([...held, ...await familySummaries(env, wanted.map(code => heads.get(code) ?? code), ctx)]);
  await Promise.all(wanted.filter(code => !cards.has(code)).map(async code => {
    const card = await characterObject(env, code, ctx);
    if (card) cards.set(code, card.data);
  }));
  return cards;
}

// The kanji a kana query is a Japanese reading of (scripts/build_kanji_readings.py), after the kana it
// names: とき finds 𛄤, then 時 and 刻. A reading lists its kanji most attested first, so a list takes
// only the ones it can show, whose cards come in the reading's shard. A query in historical kana also
// reads the modern spellings it may stand for (`kanaSpelling.ts`): さふらふ finds 候 by そうろう.
const KANA_TERM = /^[\p{Script=Hiragana}\p{Script=Katakana}ー〱〲〳〴〵]+$/u;
async function readingKanji(env: Env, index: NameIndex, term: string, found: Hit[], limit: number, ctx?: ExecutionContext) {
  if (!KANA_TERM.test(term)) return { hits: [] as Hit[], unread: 0, cards: new Map<string, Json>() };
  const typed = hira(term);
  const readings = await Promise.all([typed, ...modernSpellings(typed)].map(reading => readingObject(env, reading, ctx)));
  const listed = new Set(found.map(hit => textOf(hit.code)));
  const all = [...new Set(readings.flatMap(reading => reading?.kanji ?? []))].filter(char => !listed.has(char));
  const wanted = all.slice(0, Math.max(0, limit + 1 - found.length));
  return { hits: wanted.filter(char => index.occurrences.has(cp(char))).map(char => ({ code: cp(char), rank: 5 })),
    unread: all.length - wanted.length, cards: new Map(readings.flatMap(reading => [...familyCards(reading?.families ?? {})])) };
}

// The 異体字 of a one-character query, after what the query names: a reader who types 鯡 is shown 𩹉.
// Only the characters the card's edges call variants (a widening edge, none that keeps the pair apart),
// most sources first, then by character; a character no card has is never answered with one of its variants.
async function searchVariants(env: Env, index: NameIndex, char: string, found: Hit[], limit: number, ctx?: ExecutionContext) {
  // A list already past the limit shows no variant; the edges would only move the count.
  if ([...char].length !== 1 || found.length > limit || !found.some(hit => hit.code === cp(char))) return { hits: [] as Hit[], cards: new Map<string, Json>() };
  const card = await characterObject(env, cp(char), ctx);
  const others = new Map<string, { sources: Set<string>; widens: boolean; apart: boolean }>();
  for (const [other, relation, source, , , widens] of card?.variants ?? []) {
    if (other === char) continue;
    const edge = others.get(other) ?? { sources: new Set<string>(), widens: false, apart: false };
    edge.sources.add(source);
    edge.widens ||= widens === 1;
    edge.apart ||= keepsApart(relation, source);
    others.set(other, edge);
  }
  const listed = new Set(found.map(hit => hit.code));
  const hits = [...others].filter(([other, edge]) => edge.widens && !edge.apart && index.occurrences.has(cp(other)))
    .sort((a, b) => b[1].sources.size - a[1].sources.size || byCodePoint(a[0], b[0]))
    .slice(0, limit + listed.size + 1)
    .filter(([other]) => !listed.has(cp(other)))
    .map(([other]) => ({ code: cp(other), rank: 6, variant_of: char }));
  return { hits, cards: familyCards(card?.variant_families ?? {}) };
}

// Each grapheme a list names, once, at the place of its first form there: the forms the query found in
// their order, then every other form of the grapheme. 时 lists 時 = 时 = 旹, ね lists ね, ネ and 𛂒 to 𛄧.
const familyOf = (item: Json): string => item.grapheme?.code_point ?? item.code_point;
export function byGrapheme(found: Json[], members: Map<string, Json>) {
  const groups = new Map<string, Json[]>();
  for (const item of found) groups.set(familyOf(item), [...(groups.get(familyOf(item)) ?? []), item]);
  return [...groups.values()].flatMap(group => {
    const listed = new Set(group.map(item => item.code_point));
    const rest = (group[0].grapheme?.members ?? []).filter((m: Json) => !listed.has(m.code_point) && members.has(m.code_point))
      .map((m: Json) => ({ ...members.get(m.code_point)!, rank: 8 }));
    return [...group, ...rest];
  });
}
// A list shows at most GRAPHEME_MEMBERS forms it did not find, small seal characters after every other
// so they take no place of one. A grapheme's forms file under its family, so their cards are in the
// shards the list has read.
const GRAPHEME_MEMBERS = 48;
export function unlistedForms(found: Json[], cards: Map<string, Json>) {
  const listed = new Set(found.map(item => item.code_point));
  const unlisted = [...new Set(found.flatMap(item => (item.grapheme?.members ?? []).map((m: Json) => m.code_point as string)))]
    .filter(code => !listed.has(code));
  const seals = unlisted.filter(code => isSeal(textOf(code)));
  const wanted = [...unlisted.filter(code => !isSeal(textOf(code))), ...seals].slice(0, GRAPHEME_MEMBERS);
  return new Map(wanted.filter(code => cards.has(code)).map(code => [code, cards.get(code)]));
}

// A compatibility ideograph in a query is the unified ideograph it stands for (說 U+F96F is 說 U+8AAA,
// docs/decisions/0013-finer-forms.md), so a search finds that character; a list names a compatibility
// ideograph only while crops are filed under it.
const unified = (term: string) => [...term].map(c => compatibility(c) ? c.normalize('NFC') : c).join('');
// Bare code points without `+` (`u5b57`) normalize to `U+5B57` so alias lookup resolves them.
const normaliseCodePoint = (term: string) => {
  const m = /^[uU]([0-9a-fA-F]{4,6})$/.exec(term);
  return m ? `U+${m[1].toUpperCase()}` : term;
};
/** The fewest parts typed that ask the description table too. */
const DEEP_PARTS = 3;
const IDS_STRIP = /[⿰-⿿㇯〾？?]/gu;
const SPELLED_CODES = /^u\+[0-9a-f]{4,6}( u\+[0-9a-f]{4,6})+$/i;

// The characters `ids` names by their descriptions or, where it names none so, those built the same once every
// component is opened and the forms of a radical count as one (⿱𥫗⿳⿱口⿰口口𠆢⿰小丶 is 𥶟, ⿳𥫗品𠇍).
async function charactersNamed(env: Env, ids: string, ctx?: ExecutionContext): Promise<string[]> {
  const named = await charactersOfDescription(ids), pattern = named.length || isOpenPattern(ids) ? null : idsPattern(ids);
  return pattern ? describedCharacters(env, ctx, pattern) : named;
}
// The characters among `codes` that `ids` describes, by a description sequence or a regional shape
// of their own (⿱山敢 is 𭗐 U+2D5D0), or whose structure the sequence names once its components and
// named parts are read canonically (⿰水骨 is 滑, whose description is ⿰氵骨), or whose description groups the
// same parts otherwise (⿳𥫗朿貝 is 𥴹, described as ⿱策貝).
async function spelledBy(env: Env, ids: string, codes: string[], ctx?: ExecutionContext): Promise<string[]> {
  const [regrouped, described, source] = await Promise.all([
    charactersNamed(env, ids, ctx).then(chars => new Set(chars.map(cp))),
    Promise.all(codes.map(code => characterIds(env, textOf(code), ctx).catch(() => null))),
    structureSource(env, ctx).catch(() => null),
  ]);
  const canonical = source && structureCanonMatches(source)
    ? await structureOfDescription(ids, source).catch(() => null)
    : null;
  return codes.filter((code, i) => {
    const found = described[i];
    return regrouped.has(code) || !!found && (found.sequences.includes(ids) || (found.shapes ?? []).some(shape => shape.text === ids)
      || (canonical !== null && found.structure?.id === canonical.id));
  });
}

// `items` with the characters a sequence spells moved to the front at rank 0 and marked `spelled`, so a
// picker offers no new grapheme for the sequence; nothing is left out.
function leadSpelled(items: Json[], spelled: string[]): Json[] {
  const leading = new Set(spelled);
  return [...items.filter(item => leading.has(item.code_point)).map(item => ({ ...item, rank: 0, spelled: true })),
    ...items.filter(item => !leading.has(item.code_point))];
}

// A character's card for filing under, at rank 0: its own, or the bare character when the reference has no
// card for it, so a record is never left a grapheme of its own for want of one.
async function headCard(env: Env, char: string, ctx?: ExecutionContext): Promise<Json> {
  const code = cp(char);
  const card = (await cardsOf(env, [code], new Map(), ctx).catch(() => new Map<string, Json>())).get(code);
  return { ...(card ?? { code_point: code, char, name: null, occurrence_count: 0, grapheme: { code_point: code, char, character_count: 1 } }), rank: 0 };
}

// The cards the Compendium records that are an encoded character, or a written form of one, file under it,
// at rank 0: the character a record is a written form of (嵌), then the record's own form in its grapheme,
// the character it is encoded as (𭗐) or its description otherwise, carrying the record's code. A record
// encoded with no such relation is that character, coded. Each character leads once.
async function filedRecords(env: Env, ids: string, described: Json, records: RareMatch[], ctx?: ExecutionContext) {
  const filed = records.filter(record => record.encoded || record.formOf);
  const cards = new Map(await Promise.all([...new Set(filed.flatMap(record => [record.formOf, record.encoded]).filter((c): c is string => !!c))]
    .map(async char => [char, await headCard(env, char, ctx)] as const)));
  const items: Json[] = [];
  const add = (item: Json, key: string) => { if (!items.some(found => `${found.grapheme?.code_point}|${found.code_point}` === key)) items.push(item); };
  for (const record of filed) {
    const own = record.encoded ? cards.get(record.encoded)! : described;
    const form = { ...own, rare: { code: record.code }, rank: 0, spelled: true };
    if (!record.formOf) { add(form, `${own.grapheme?.code_point}|${own.code_point}`); continue; }
    const head = cards.get(record.formOf)!, grapheme = head.grapheme ?? { code_point: head.code_point, char: head.char };
    add(head, `${grapheme.code_point}|${head.code_point}`);
    add({ ...form, grapheme }, `${grapheme.code_point}|${own.code_point}`);
  }
  return { codes: new Set(filed.map(record => record.code)), items };
}

async function hydrateGrouped(env: Env, index: NameIndex, codes: string[], rank: number, ctx?: ExecutionContext): Promise<Json[]> {
  const unique = [...new Set(codes)];
  const held = unique.filter(code => index.occurrences.has(code));
  const cards = await cardsOf(env, held, new Map(), ctx);
  const grouped = new Map<string, Json[]>();
  for (const code of unique) {
    let base = cards.get(code);
    if (!base) {
      const char = textOf(code);
      if ([...char].length === 1 && isExtJ(char)) base = extJCard(char).data;
    }
    if (!base) continue;
    const item = { ...base, rank };
    const key = familyOf(item);
    grouped.set(key, [...(grouped.get(key) ?? []), item]);
  }
  return [...grouped.values()].flat();
}

export async function suggest(env: Env, q: URLSearchParams, ctx?: ExecutionContext) {
  const asked = (q.get('q') || '').slice(0, FORM_TEXT_LONGEST).trim(), typed = normaliseCodePoint(unified(asked));
  if (!typed) return { items: [], total: 0, status: 'idle' };
  const limit = integer(q, 'limit', 8, 48);
  // A Rare Character Compendium code (R+1929) is the character its record describes.
  const record = recordId(asked);
  const described = record === null ? null : await rareRecord(record);
  if (described) {
    const item = { ...describedCard(described.ids).data, ...irgOf(await workingSet(), described.ids), rare: { code: described.code }, rank: 0 };
    return { query: asked, items: [item], total: 1, more: 0, status: 'ok', corpus: { ready: true } };
  }
  // An IRG Working Set 2024 serial (WS2024-00003) or source reference (GZ-3932501) is the candidate it
  // names, and a candidate unified into an encoded character is that character.
  const candidates = candidateTerm(asked) ? await workingSet() : null;
  const candidate = candidates ? candidateNamed(candidates, asked) : null;
  const term = candidate?.unified_to?.startsWith('U+') ? textOf(candidate.unified_to) : typed;
  if (candidate && candidate.status !== 'unified' && describable(candidate)) {
    const item = { ...describedCard(candidate.description!).data, ...irgOf(candidates, candidate.description!, candidate), rank: 0 };
    return { query: asked, items: [item], total: 1, more: 0, status: 'ok', corpus: { ready: true } };
  }
  const index = await nameIndex(env, ctx) ?? { occurrences: new Map<string, number>(), named: () => [] };
  const single = literal(term);

  // Arithmetic composition (`氵+青`, `日*月`, `[木+目]`, Korean History DB & CBETA) resolves to
  // matching encoded characters (via native component index + han-input) and the derived IDS card.
  if (isArithmetic(term)) {
    const formula = arithmeticFormula(term);
    if (formula) {
      const wanted = formula.parts.length >= 2 ? componentTerm(formula.parts.join('')) : null;
      const [local, remote] = await Promise.all([
        wanted ? componentMatches(env, wanted, limit, ctx) : Promise.resolve({ codes: [] as string[], more: false }),
        hanInputSearch(term, limit + 1),
      ]);
      const mergedCodes = [...new Set([...local.codes, ...remote.chars.map(cp)])].slice(0, limit);
      const [hydrated, spelled] = await Promise.all([hydrateGrouped(env, index, mergedCodes, 7, ctx),
        formula.ids ? spelledBy(env, formula.ids, mergedCodes, ctx) : Promise.resolve([] as string[])]);
      const items = leadSpelled(hydrated, spelled);
      if (formula.ids && idsCharacter(formula.ids) && !items.some(it => it.char === formula.ids)) {
        const [set, rareCodes] = await Promise.all([workingSet(), rareMatches(formula.ids)]);
        items.push({ ...describedCard(formula.ids).data, ...irgOf(set, formula.ids), ...rareOf(rareCodes), rank: items.length ? 8 : 0 });
      }
      const more = local.more || remote.more > 0 ? Math.max(1, remote.more) : 0;
      return { query: asked, match_kind: 'components', items, total: items.length, more, status: 'ok', corpus: { ready: true } };
    }
  }

  const found = await aliasHits(env, index, term, limit + 1);
  if (!found.length && /^[a-z0-9 -]+$/i.test(term)) found.push(...index.named(term, limit + 1).map(code => ({ code, rank: 5 })));
  // A description sequence no name gives is the character it describes, followed by any encoded
  // characters built from its components (local index + han-input).
  if (!found.length && idsCharacter(single)) {
    const parts = [...single.replace(IDS_STRIP, '')];
    const wanted = parts.length >= 2 ? componentTerm(parts.join('')) : null;
    const [set, records, named, local, remote] = await Promise.all([
      workingSet(),
      rareMatchRecords(single),
      charactersNamed(env, single, ctx),
      wanted ? componentMatches(env, wanted, limit, ctx) : Promise.resolve({ codes: [] as string[], more: false }),
      parts.length >= 2 ? hanInputComponentMatches(parts, limit) : Promise.resolve([] as string[]),
    ]);
    // An encoded character the sequence describes (⿱山敢 is 𭗐) leads, then the sequence's own card.
    const built = [...new Set([...named.map(cp), ...local.codes, ...remote.map(cp)])];
    const spelled = await spelledBy(env, single, built.slice(0, limit), ctx), leading = new Set(spelled);
    // A Compendium record that is an encoded character, or a written form of one, is no grapheme of its own.
    const card = { ...describedCard(single).data, ...irgOf(set, single) };
    const filed = await filedRecords(env, single, card, records, ctx);
    const unfiled = records.filter(record => !filed.codes.has(record.code)).map(record => record.code);
    const taken = new Set(filed.items.map(item => item.code_point));
    // The described card stays while a record no character files stands behind it, or none files one.
    const described = !filed.items.length || unfiled.length ? [{ ...card, ...rareOf(unfiled), rank: 0 }] : [];
    const matchedCodes = [...spelled, ...built.filter(code => !leading.has(code))].filter(code => !taken.has(code))
      .slice(0, Math.max(0, limit - described.length - filed.items.length));
    const matched = leadSpelled(matchedCodes.length ? await hydrateGrouped(env, index, matchedCodes, 7, ctx) : [], spelled);
    const at = matched.findIndex(found => found.rank !== 0);
    const items = [...filed.items, ...(at < 0 ? [...matched, ...described] : [...matched.slice(0, at), ...described, ...matched.slice(at)])];
    return { query: asked, items, total: items.length, more: local.more ? 1 : 0, status: 'ok', corpus: { ready: true } };
  }
  // A CJK Extension J ideograph (Unicode 17.0) not yet in the reference table has its own card.
  if (!found.length && [...single].length === 1 && isExtJ(single)) {
    const item = { ...extJCard(single).data, rank: 0 };
    return { query: asked, items: [item], total: 1, more: 0, status: 'ok', corpus: { ready: true } };
  }
  // A term no name gives that is two or more ideographs asks for the characters built from them,
  // augmented with han-input's component-variant spelling expansion and component recombination (部件重組)
  // when native matches leave room (e.g. `搖木` -> `榣 ⿰木䍃`, `𢪮 ⿰扌木`).
  const wanted = found.length ? null : componentTerm(single);
  if (wanted) {
    const rawChars = [...single.normalize('NFKC').replace(/\s+/g, '')];
    const { codes, more } = await componentMatches(env, wanted, limit, ctx);
    let merged = codes;
    if (codes.length < limit) {
      const extra = await hanInputComponentMatches(rawChars, limit);
      merged = [...new Set([...codes, ...extra.map(cp)])].slice(0, limit);
    }
    // The component index stops at common parts; the description table opens every one (竹口口口人小丶 is 𥶟).
    const pattern = merged.length < limit && [...single].length >= DEEP_PARTS ? idsPattern(single) : null;
    if (pattern) merged = [...new Set([...merged, ...(await describedCharacters(env, ctx, pattern)).map(cp)])].slice(0, limit);
    const items = await hydrateGrouped(env, index, merged, 7, ctx);

    let recombination: { elements: string[]; exact_count: number; within_count: number } | undefined;
    let recombMore = 0;
    if (merged.length < limit && rawChars.length >= 2 && rawChars.length <= 3 && rawChars.every(isHan)) {
      const shown = new Set(merged.map(textOf));
      const recomb = await hanInputRecombine(rawChars, shown, limit - merged.length).catch(() => null);
      if (recomb && (recomb.recombined.length || recomb.contained.length)) {
        recombMore = recomb.more;
        const recombEntries = [
          ...recomb.recombined.map(hit => ({ ...hit, tier: 'exact' as const })),
          ...recomb.contained.map(hit => ({ ...hit, tier: 'within' as const })),
        ];
        const recombCodes = recombEntries.map(hit => cp(hit.char));
        const held = recombCodes.filter(code => index.occurrences.has(code));
        const cards = held.length ? await cardsOf(env, held, new Map(), ctx) : new Map<string, Json>();
        const existing = new Set(items.map(item => item.code_point));
        let exactCount = 0;
        let withinCount = 0;
        for (const hit of recombEntries) {
          const code = cp(hit.char);
          if (existing.has(code)) continue;
          existing.add(code);
          const base = cards.get(code) ?? (isExtJ(hit.char)
            ? extJCard(hit.char).data
            : { code_point: code, char: hit.char, name: null, occurrence_count: 0, grapheme: { code_point: code, char: hit.char, character_count: 1 } });
          // Keep rank 7 for both exact and within tiers so grapheme-mode rows are not filtered out as rank-8 auto-members.
          items.push({ ...base, rank: 7, recombined: hit.tier, recombined_ids: hit.ids });
          if (hit.tier === 'exact') exactCount++;
          else withinCount++;
        }
        if (exactCount || withinCount) {
          recombination = { elements: recomb.elements, exact_count: exactCount, within_count: withinCount };
        }
      }
    }
    return { query: asked, match_kind: 'components', items, total: items.length, more: more || recombMore > 0 ? Math.max(1, recombMore) : 0, ...(recombination ? { recombination } : {}), status: 'ok', corpus: { ready: true } };
  }
  const rarePromise = idsCharacter(single) ? rareMatches(single) : null;
  const kanji = await readingKanji(env, index, term, found, limit, ctx);
  found.push(...kanji.hits);
  const variants = await searchVariants(env, index, literal(term), found, limit, ctx);
  found.push(...variants.hits);

  // Fall back to han-input parity search for multi-clue queries, stroke counts (`12畫`),
  // component roles (`聲旁:青`, `形旁:氵`), scoped/unscoped input method codes (`cangjie5:jnd`,
  // `jnd`, `30407`, `ユタヘヘミ`), multilingual readings (`chữ`, `tsɿ`, `luong`), and Wiktionary glosses (`river`).
  if (!found.length && !SPELLED_CODES.test(term)) {
    const remote = await hanInputSearch(term, limit + 1);
    if (remote.chars.length) {
      const items = (await hydrateGrouped(env, index, remote.chars.slice(0, limit).map(cp), 6, ctx))
        .filter((item: Json) => !compatibility(item.char) || (index.occurrences.get(item.code_point) ?? 0) > 0);
      if (items.length) {
        return { query: asked, match_kind: 'han_input', items, total: items.length + remote.more, more: remote.more, status: 'ok', corpus: { ready: true } };
      }
    }
  }

  const hitsShown = found.slice(0, limit);
  const [cards, rareCodes] = await Promise.all([
    cardsOf(env, hitsShown.map(hit => hit.code), new Map([...kanji.cards, ...variants.cards]), ctx),
    rarePromise ?? Promise.resolve([]),
  ]);
  const rare = rareOf(rareCodes);
  const shown = hitsShown.filter(hit => cards.has(hit.code)).map(hit => ({ ...cards.get(hit.code), rank: hit.rank,
    ...(hit.variant_of === undefined ? {} : { variant_of: hit.variant_of }) }));
  const total = found.length + kanji.unread;
  const items = byGrapheme(shown, unlistedForms(shown, cards))
    .filter((item: Json) => !compatibility(item.char) || (index.occurrences.get(item.code_point) ?? 0) > 0)
    .map((item: Json) => rare.rare && item.char === single ? { ...item, ...rare } : item);
  return { query: asked, items, total, more: Math.max(0, total - limit), status: 'ok', corpus: { ready: true } };
}

// What the form picker's IDS editor starts from (0068, 0080): a character's descriptions and regional
// shapes from its IDS shard, and the substitutes of each component they name, the `component_variants`
// rows naming it as `a` (by key) or as `b` (by `component_variant_b`), at most STRUCTURE_PARTS components a request.
// A pair whose two ends are both named is one row.
export const substitutesQuery = (n: number) => `SELECT a,b,count FROM component_variants WHERE a IN (${Array(n).fill('?').join(',')})
  UNION SELECT a,b,count FROM component_variants WHERE b IN (${Array(n).fill('?').join(',')})`;
// A description holds at most 64 code points; the components of every sequence of one character fit here.
const STRUCTURE_PARTS = 48;
// How many substitutes a component lists, most contexts first (refs.SUBSTITUTES_SHOWN).
const SUBSTITUTES_SHOWN = 24;
const IDS_OPERATOR = /[⿰-⿿㇯〾]/u;
// Answers that change only with the catalogue are kept at the edge an hour.
const KEPT = 3600;
// The shape of an answer: raised when it gains a field, so answers kept from before are not served.
const IDS_SHAPE = 2;
type Substitute = { char: string; count: number };
export async function idsOf(env: Env, ctx: ExecutionContext, origin: string, char: string) {
  if (!char || [...char].length !== 1) throw new Problem(422, 'Name one character.');
  const key = new Request(`${origin}/layers/ids?c=${encodeURIComponent(char)}&v=${encodeURIComponent(`${IDS_SHAPE}:${await catalogueVersion(env)}`)}`);
  const cached = await caches.default.match(key);
  if (cached) return await cached.json();
  const described = await characterIds(env, char, ctx);
  const rawSequences: string[] = described?.sequences ?? [];
  // A shape another character encodes again names it in `chars` (臭's ⿱自大 is 𦤀).
  const shapes: { text: string; regions: string; chars?: string[] }[] = described?.shapes ?? [];
  const rawParts = [...new Set(rawSequences.flatMap(text => (text.match(/\{\d+\}|&X-\d{5};|./gsu) ?? []).filter(c => !IDS_OPERATOR.test(c))))].slice(0, STRUCTURE_PARTS);
  const rows = rawParts.length ? (await env.ATLAS.prepare(substitutesQuery(rawParts.length)).bind(...rawParts, ...rawParts)
    .all<{ a: string; b: string; count: number }>()).results : [];
  const substitutes: Record<string, Substitute[]> = {};
  for (const rawPart of rawParts) {
    const partKey = normaliseParts(rawPart);
    const byChar = new Map<string, number>();
    for (const r of rows) {
      if (r.a !== rawPart && r.b !== rawPart) continue;
      const other = normaliseParts(r.a === rawPart ? r.b : r.a);
      if (other !== partKey) byChar.set(other, Math.max(byChar.get(other) ?? 0, r.count));
    }
    const found = [...byChar].map(([char, count]) => ({ char, count }))
      .sort((x, y) => y.count - x.count || byCodePoint(x.char, y.char))
      .slice(0, SUBSTITUTES_SHOWN);
    if (found.length) substitutes[partKey] = found;
  }
  const found = {
    char,
    sequences: rawSequences.map(normaliseParts),
    shapes: shapes.map(shape => ({ ...shape, text: normaliseParts(shape.text) })),
    structure: described?.structure ? { ...described.structure, label: normaliseParts(described.structure.label) } : null,
    ucv: (described?.ucv ?? []).map(form => ({ ...form, text: normaliseParts(form.text) })),
    grid: described?.grid ? { ...described.grid, cells: described.grid.cells.map(cell => ({ ...cell, forms: cell.forms.map(form => ({ ...form, text: normaliseParts(form.text) })) })) } : null,
    substitutes,
  };
  ctx.waitUntil(caches.default.put(key, Response.json(found, { headers: { 'cache-control': `public, max-age=${KEPT}` } })));
  return found;
}

// At most this many characters and descriptions are grouped in one answer: a family's forms and its
// written variants.
export const STRUCTURE_CHARS = 48;
type Group = { id: string; label: string; chars: string[]; claimed?: Record<string, string[]>;
  folded?: { id: string; label: string; by: string[]; chars: string[]; parent?: string }[] };
/** The 構形 of each character or description named, as groups of those that share one (峰 and 峯 are two
 *  groups, 說 and 説 one, and ⿰月兊 joins 脫), in the order named. A name stands under the structure
 *  readers filed its form under, the one most of them name, and `claimed` names who says so; with no
 *  claim it stands under the one its description gives, a regional shape of one of the characters `of`
 *  under the one that character's descriptions give it. A structure a reader folded into another stands under that one:
 *  `folded` lists each such structure of the group with who folded it and the names built as it. So
 *  does a structure that is another layout of one (⿰辵禺 of ⿺辶禺), with nobody in `by`, unless
 *  a reader folded that one under it. A
 *  name with no structure is in no group. `filed` lists, for a name readers filed under several
 *  structures, the others with who says so and, for one that is folded, where it stands (`head`). What the descriptions give is kept at the edge by the
 *  catalogue version; the claims and folds are read each time, and an answer that could not read
 *  them gives the descriptions' alone. */
export async function structuresOf(env: Env, ctx: ExecutionContext, origin: string, chars: string, of = '', grapheme = '', derivedOnly = false) {
  const baseNamed = [...new Set(written(chars))].slice(0, STRUCTURE_CHARS);
  if (!baseNamed.length) throw new Problem(422, 'Name a character.');
  const shaped = [...new Set(written(of))].filter(char => [...char].length === 1).slice(0, STRUCTURE_CHARS);
  if (derivedOnly) {
    const found = await derivedStructures(env, ctx, origin, baseNamed, shaped);
    const entries = baseNamed.flatMap(name => found[name] ? [{ name, ...found[name] }] : []);
    const legacy = await legacyStructuresFor(env, entries).catch(() => new Map<string, { id: string; label: string }>());
    const groups = new Map<string, Group>();
    for (const name of baseNamed) {
      const structure = legacy.get(name) ?? found[name];
      if (!structure) continue;
      const group = groups.get(structure.id) ?? { id: structure.id, label: normaliseParts(structure.label), chars: [] };
      group.chars.push(name);
      groups.set(structure.id, group);
    }
    return { items: [...groups.values()] };
  }
  const orderKey = grapheme.trim() || shaped[0] || '';
  const unread = <T>(empty: T) => (error: unknown) => { console.log(JSON.stringify({ event: 'structure_claims_unread', message: String(error) })); return empty };
  const added = orderKey ? await boardFormsOf(env, orderKey).catch(() => [] as string[]) : [];
  const named = [...new Set([...baseNamed, ...added.slice(0, 64)])];
  const [derived, claimed, order, links, dissociated] = await Promise.all([derivedStructures(env, ctx, origin, named, shaped),
    claimedStructures(env, named).catch(unread(new Map() as Awaited<ReturnType<typeof claimedStructures>>)),
    orderKey ? structureOrderOf(env, orderKey).catch(() => [] as string[]) : Promise.resolve([] as string[]),
    formLinksOf(env, named).catch(() => [] as Awaited<ReturnType<typeof formLinksOf>>),
    dissociatedFormsOf(env, named).catch(() => new Set<string>())]);
  const built = new Map(named.flatMap(char => { const structure = claimed.get(char)?.[0] ?? (dissociated.has(char) ? undefined : derived[char]); return structure ? [[char, structure] as const] : [] }));
  const others = named.flatMap(char => (claimed.get(char) ?? []).slice(1));
  const standing = await standingOf([...built.values(), ...others], () => structureSource(env, ctx),
    ids => foldGraphOf(env, ids).catch(unread(new Map() as Awaited<ReturnType<typeof foldGraphOf>>)));
  const groups = new Map<string, Group>();
  const filed: Record<string, { id: string; label: string; by: string[]; head?: string }[]> = {};
  for (const [char, structure] of built) {
    const fold = standing(structure), head = fold?.head ?? structure;
    const group = groups.get(head.id) ?? { id: head.id, label: normaliseParts(head.label), chars: [] };
    group.chars.push(char);
    const [claim, ...rest] = claimed.get(char) ?? [];
    if (claim) group.claimed = { ...group.claimed, [char]: claim.by };
    if (rest.length) filed[char] = rest.map(other => { const under = standing(other); return under ? { ...other, label: normaliseParts(other.label), head: under.head.id } : { ...other, label: normaliseParts(other.label) } });
    if (fold) {
      group.folded ??= [];
      for (let i = fold.ancestors.length - 1; i >= 0; i -= 1) {
        const anc = fold.ancestors[i]!;
        if (!group.folded.some(one => one.id === anc.id)) {
          group.folded.push({ id: anc.id, label: normaliseParts(anc.label), by: anc.by, chars: [],
            ...(anc.parent !== head.id ? { parent: anc.parent } : {}) });
        }
      }
      let part = group.folded.find(one => one.id === structure.id);
      if (!part) {
        part = { id: structure.id, label: normaliseParts(structure.label), by: fold.by, chars: [],
          ...(fold.parent.id !== head.id ? { parent: fold.parent.id } : {}) };
        group.folded.push(part);
      }
      part.chars.push(char);
    }
    groups.set(head.id, group);
  }
  let items = [...groups.values()];
  if (order.length) {
    const rank = new Map(order.map((id, i) => [id, i]));
    items = items
      .map((item, idx) => ({ item, idx, pos: rank.get(item.id) ?? Infinity }))
      .sort((a, b) => a.pos - b.pos || a.idx - b.idx)
      .map(({ item }) => item);
  }
  return { items, ...(Object.keys(filed).length ? { filed } : {}), ...(order.length ? { order } : {}), ...(links.length ? { links } : {}), ...(added.length ? { added } : {}) };
}
// Raised when derivedStructures answers differently for the same catalogue, so no older answer is served.
const DERIVED_SHAPE = 5;
// The structure each name's description gives, by name; a name with none is left out. A name that is
// a regional shape of one of the characters `of` has that character's structure.
async function derivedStructures(env: Env, ctx: ExecutionContext, origin: string, named: string[], of: string[]): Promise<Record<string, { id: string; label: string }>> {
  const key = new Request(`${origin}/layers/structures/derived?c=${encodeURIComponent(named.join(''))}&of=${encodeURIComponent(of.join(''))}&v=${encodeURIComponent(`${DERIVED_SHAPE}:${await catalogueVersion(env)}`)}`);
  const cached = await caches.default.match(key);
  if (cached) return await cached.json();
  const read = (name: string) => characterIds(env, structureKey(name), ctx);
  const [wholes, described] = await Promise.all([Promise.all(of.map(read)), Promise.all(named.map(read))]);
  // A shape two of them share is neither's.
  const shapes = new Map<string, Structure | null>();
  for (const whole of wholes) for (const { text } of whole?.shapes ?? []) shapes.set(text, shapes.has(text) ? null : whole!.structure);
  // A description or supplemental encoded character the reference shards do not hold yet has its
  // structure derived from its IDS or supplemental table, as the local review service derives it.
  const missing = named.filter((char, i) => !shapes.get(char) && !described[i]?.structure);
  const source = missing.length ? await structureSource(env, ctx) : null;
  if (source && !structureCanonMatches(source)) console.log(JSON.stringify({ event: 'structure_canon_mismatch', source }));
  const derived = new Map(await Promise.all(missing.map(async char => {
    if (!source) return [char, null] as const;
    const key = structureKey(char);
    const structure = isSequence(key) ? await structureOfDescription(key, source) : await structureOfCharacter(key, source);
    return [char, structure] as const;
  })));
  const found = Object.fromEntries(named.flatMap((char, i) => {
    const structure = shapes.get(char) ?? described[i]?.structure ?? derived.get(char);
    return structure ? [[char, structure]] : [];
  }));
  ctx.waitUntil(caches.default.put(key, Response.json(found, { headers: { 'cache-control': `public, max-age=${KEPT}` } })));
  return found;
}

// At most this many words are offered.
const CHOICES_MAX = 20;
// Spellings find their words by the spelling index, readings by a range of the word key; a reading
// typed beside the crop's characters narrows the words they spell to it.
const SPELLED = 'id IN (SELECT word FROM word_spellings WHERE spelling IN (SELECT value FROM json_each(?)))';
export const wordChoicesQuery = (by: 'spelling' | 'reading' | 'both') => `SELECT id,reading,class FROM words WHERE ${
  by === 'reading' ? 'id>=? AND id<?' : by === 'both' ? SPELLED + ' AND id>=? AND id<?' : SPELLED} ORDER BY id LIMIT ${CHOICES_MAX}`;
export const choiceSpellingsQuery = () => `SELECT DISTINCT word,spelling FROM word_spellings
  WHERE word IN (SELECT value FROM json_each(?)) ORDER BY word,spelling`;

// The key range of the word ids that begin with `prefix`.
function range(prefix: string): [string, string] {
  const points = [...prefix].map(c => c.codePointAt(0)!);
  while (points.at(-1) === 0x10ffff) points.pop();
  const next = points.pop()! + 1;
  return [prefix, String.fromCodePoint(...points, next >= 0xd800 && next <= 0xdfff ? 0xe000 : next)];
}

/** Words spelled by the crop's characters first, followed by words whose reading begins with `q`. */
export async function wordChoices(env: Env, q: string, chars: string[]) {
  const wanted = JSON.stringify([...new Set(chars)].slice(0, 4));
  const reading = q.trim().replace(/[ァ-ヶ]/g, c => String.fromCharCode(c.charCodeAt(0) - 0x60));
  const ids = reading ? range('ja/' + reading) : null;
  const all = (sql: string, ...values: unknown[]) => env.ATLAS.prepare(sql).bind(...values).all<Json>().then(r => r.results);
  const spelled = chars.length ? await (ids ? all(wordChoicesQuery('both'), wanted, ...ids) : all(wordChoicesQuery('spelling'), wanted)) : [];
  const read = ids && spelled.length < CHOICES_MAX ? await all(wordChoicesQuery('reading'), ...ids) : [];
  const choices = [...new Map([...spelled, ...read].map(row => [row.id, row])).values()].slice(0, CHOICES_MAX);
  const spellings = choices.length ? await all(choiceSpellingsQuery(), JSON.stringify(choices.map(row => row.id))) : [];
  return choices.map(row => ({ ...row, spellings: spellings.filter(s => s.word === row.id).map(s => s.spelling) }));
}
