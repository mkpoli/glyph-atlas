// A structure (構形) page's data: the forms sharing that canonical structure (and its folded
// layouts) and the crops built as that structure — from direct `built_as` claims, `has_form` claims
// on forms filed under the structure (`has_structure`), and when scoped to a grapheme, crops of
// that grapheme's characters whose standing structure matches.
import { listingItems } from '../atlas3Listing';
import { Problem } from '../busy';
import { canonicalJibo, jiboOf, kanaForJibo } from '../kanaJibo';
import { graphemeForms, type CharacterTools } from './character';
import { boardFormsOf } from './claims';
import { STRUCTURE_CHARS, structuresOf } from './search';

const CROP_LIMIT = 500;
const cp = (value: string) => [...value].map(c => 'U+' + c.codePointAt(0)!.toString(16).toUpperCase().padStart(4, '0')).join(' ');

export const structureRowQuery = () => 'SELECT id,label FROM structures WHERE id=?';

export const structureBuiltCropsQuery = () => `SELECT c.crop FROM json_each(?) j
  JOIN current_claims c ON c.predicate='built_as' AND c.object=j.value
  JOIN crops k ON k.id=c.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE c.scope='' AND c.slot=''
    AND c.status IN ('asserted','accepted','adjudicated')
    AND c.cut=k.cut+(r.x IS NOT NULL)
  LIMIT ${CROP_LIMIT}`;

export const structureFormCropsQuery = () => `SELECT f.crop FROM json_each(?) j
  JOIN current_claims s ON s.predicate='has_structure' AND s.object=j.value
    AND s.scope='' AND s.slot='' AND s.status IN ('asserted','accepted','adjudicated')
  JOIN current_claims f ON f.predicate='has_form' AND f.object=s.subject
    AND f.scope='' AND f.slot='' AND f.status IN ('asserted','accepted','adjudicated')
  JOIN crops k ON k.id=f.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE f.cut=k.cut+(r.x IS NOT NULL)
  LIMIT ${CROP_LIMIT}`;

export const structureGraphemeIdsQuery = () => `SELECT g.id,g.text FROM json_each(?) j
  JOIN graphemes g ON g.text=j.value`;

export const structureCharCropsQuery = () => `SELECT k.id FROM json_each(?) j
  JOIN crops k ON k.char=j.value
  WHERE k.kind<2
  LIMIT ${CROP_LIMIT}`;

export const cropStructureClaimsQuery = () => `SELECT c.crop,c.object FROM json_each(?) j
  JOIN current_claims c ON c.crop=j.value AND c.predicate='built_as'
  JOIN crops k ON k.id=c.crop
  LEFT JOIN reviews r ON r.crop=k.id
  WHERE c.scope='' AND c.slot=''
    AND c.status IN ('asserted','accepted','adjudicated')
    AND c.cut=k.cut+(r.x IS NOT NULL)`;

type Folded = { id: string; label: string; chars: string[] };
type StructureGroup = { id: string; label: string; chars: string[]; folded?: Folded[] };

async function resolveFromGrapheme(
  env: Env,
  ctx: ExecutionContext,
  url: URL,
  id: string,
  graphemeCode: string,
  tools: CharacterTools,
): Promise<{
  label: string;
  grapheme: { char: string; code_point: string };
  parent: { id: string; label: string } | null;
  folded: Folded[];
  chars: string[];
  structureIds: string[];
} | null> {
  let found: Awaited<ReturnType<typeof graphemeForms>>;
  try {
    found = await graphemeForms(env, ctx, url, graphemeCode, tools);
  } catch (error) {
    if (error instanceof Problem && error.status === 404) return null;
    throw error;
  }
  const candidates = [...new Set([
    ...found.members.map(m => m.char),
    ...found.variants.map(v => v.char),
    ...found.forms.map(f => f.char),
    ...await boardFormsOf(env, found.head).catch(() => []),
  ])];
  if (!candidates.length) return null;
  const groups = new Map<string, StructureGroup>();
  for (let from = 0; from < candidates.length; from += STRUCTURE_CHARS) {
    const chunk = candidates.slice(from, from + STRUCTURE_CHARS).join('');
    if (!chunk) continue;
    const answer = await structuresOf(env, ctx, url.origin, chunk, '');
    for (const group of answer.items ?? []) {
      const held = groups.get(group.id) ?? { id: group.id, label: group.label, chars: [], folded: [] };
      for (const ch of group.chars) if (!held.chars.includes(ch)) held.chars.push(ch);
      for (const part of group.folded ?? []) {
        let kept = held.folded!.find(one => one.id === part.id);
        if (!kept) held.folded!.push(kept = { id: part.id, label: part.label, chars: [] });
        for (const ch of part.chars) if (!kept.chars.includes(ch)) kept.chars.push(ch);
      }
      groups.set(group.id, held);
    }
  }
  const grapheme = { char: found.head, code_point: cp(found.head) };
  const direct = groups.get(id);
  if (direct) {
    const folded = direct.folded ?? [];
    return {
      label: direct.label,
      grapheme,
      parent: null,
      folded,
      chars: direct.chars,
      structureIds: [direct.id, ...folded.map(part => part.id)].slice(0, 16),
    };
  }
  for (const group of groups.values()) {
    const part = (group.folded ?? []).find(one => one.id === id);
    if (part) {
      return {
        label: part.label,
        grapheme,
        parent: { id: group.id, label: group.label },
        folded: [],
        chars: part.chars,
        structureIds: [part.id],
      };
    }
  }
  return null;
}

async function resolveJibo(
  env: Env,
  ctx: ExecutionContext,
  url: URL,
  id: string,
  graphemeCode: string | null,
  tools: CharacterTools,
): Promise<{
  label: string;
  grapheme: { char: string; code_point: string } | null;
  parent: null;
  folded: Folded[];
  chars: string[];
  structureIds: string[];
} | null> {
  const kanji = canonicalJibo(id.slice(5).trim());
  if (!kanji) return null;
  if (graphemeCode) {
    let found: Awaited<ReturnType<typeof graphemeForms>> | null = null;
    try {
      found = await graphemeForms(env, ctx, url, graphemeCode, tools);
    } catch (error) {
      if (!(error instanceof Problem && error.status === 404)) throw error;
    }
    if (found) {
      const chars = found.members.map(m => m.char).filter(ch => jiboOf(ch) === kanji);
      if (chars.length) {
        return {
          label: kanji,
          grapheme: { char: found.head, code_point: cp(found.head) },
          parent: null,
          folded: [],
          chars,
          structureIds: [id],
        };
      }
    }
  }
  const chars = kanaForJibo(kanji);
  if (!chars.length) return null;
  return {
    label: kanji,
    grapheme: null,
    parent: null,
    folded: [],
    chars,
    structureIds: [id],
  };
}

export async function structurePage(
  env: Env,
  ctx: ExecutionContext,
  url: URL,
  id: string,
  graphemeCode: string | null,
  tools: CharacterTools,
) {
  if (!id || id.length > 128) throw new Problem(422, 'Invalid structure id.');
  const isJibo = id.startsWith('jibo:');
  const [row, resolved] = isJibo
    ? [null, await resolveJibo(env, ctx, url, id, graphemeCode, tools)]
    : await Promise.all([
        env.ATLAS.prepare(structureRowQuery()).bind(id).first<{ id: string; label: string }>(),
        graphemeCode ? resolveFromGrapheme(env, ctx, url, id, graphemeCode, tools) : Promise.resolve(null),
      ]);
  const label = resolved?.label ?? row?.label ?? null;
  if (!label) throw new Problem(404, 'No such structure.');

  const structureIds = resolved?.structureIds ?? [id];
  const idsJson = JSON.stringify(structureIds);
  const [builtRows, formRows] = await Promise.all([
    env.ATLAS.prepare(structureBuiltCropsQuery()).bind(idsJson).all<{ crop: number }>(),
    env.ATLAS.prepare(structureFormCropsQuery()).bind(idsJson).all<{ crop: number }>(),
  ]);

  const cropIds = new Set<number>();
  for (const r of builtRows.results) cropIds.add(r.crop);
  for (const r of formRows.results) cropIds.add(r.crop);

  const singleChars = (resolved?.chars ?? []).filter(ch => [...ch].length === 1).slice(0, STRUCTURE_CHARS);
  if (singleChars.length && cropIds.size < CROP_LIMIT) {
    const gRows = await env.ATLAS.prepare(structureGraphemeIdsQuery()).bind(JSON.stringify(singleChars)).all<{ id: number; text: string }>();
    if (gRows.results.length) {
      const charCrops = await env.ATLAS.prepare(structureCharCropsQuery())
        .bind(JSON.stringify(gRows.results.map(r => r.id)))
        .all<{ id: number }>();
      const candidates = charCrops.results.map(r => r.id).filter(cid => !cropIds.has(cid)).slice(0, CROP_LIMIT);
      if (candidates.length) {
        const claims = await env.ATLAS.prepare(cropStructureClaimsQuery())
          .bind(JSON.stringify(candidates))
          .all<{ crop: number; object: string }>();
        const allowed = new Set(structureIds);
        const claimed = new Map<number, Set<string>>();
        for (const c of claims.results) {
          let set = claimed.get(c.crop);
          if (!set) claimed.set(c.crop, set = new Set());
          set.add(c.object);
        }
        for (const cid of candidates) {
          const own = claimed.get(cid);
          if (own && ![...own].some(st => allowed.has(st))) continue;
          cropIds.add(cid);
          if (cropIds.size >= CROP_LIMIT) break;
        }
      }
    }
  }

  const ordered = [...cropIds].slice(0, CROP_LIMIT);
  const items = ordered.length ? await listingItems(env, ordered, { ctx }) : [];
  const forms = (resolved?.chars ?? []).map(char => ({
    char,
    code_point: [...char].length === 1 ? cp(char) : null,
  }));

  return {
    id,
    label,
    grapheme: resolved?.grapheme ?? null,
    parent: resolved?.parent ?? null,
    folded: resolved?.folded ?? [],
    forms,
    count: items.length,
    items,
  };
}
