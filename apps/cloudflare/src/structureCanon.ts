// Derives a written description's 構形 in the Worker, as `glyph_atlas.structures` derives it in the
// local review service. The tables are built by scripts/build_structure_canon.py from the same
// BabelStone descriptions, component forms and UCV list, and are decoded the first time a
// description absent from the reference shards is asked for.
import { arity } from './idsOperators';
import { formProblem, isSequence } from './representation';
import { STRUCTURE_CANON_BASE64, STRUCTURE_CANON_META } from './structureCanonData';
import { structureId } from './structureId';
import { normaliseParts } from './customParts';
import { CUSTOM_PART_NAMES } from './customPartsData';

type Tree = string | { op: string; parts: Tree[] };
export type StructureSource = { scheme: string; version: string; policy: string };
export type DerivedStructure = { id: string; label: string };

type CanonData = {
  scheme: string; version: string; policy: string;
  folds: [string, string | null, string][];
  ucv: [string, string][];
  writings: [string, string | null, string[]][];
  named: Record<string, string>;
  mapped: Record<string, string>;
  nonPrimary?: string[];
  primaryOnly?: Record<string, string>;
  multiChars?: string;
  supplemental?: Record<string, string>;
};

type Compiled = {
  folds: Map<string, string>;
  ucv: Map<string, Tree>;
  writings: Map<string, string[]>;
  named: Record<string, string>;
  mapped: Record<string, string>;
  primary: Map<string, string>;
  /** The primary description of each character `primary` names. */
  spelling: Map<string, string>;
  multiChars: Set<string>;
  supplemental: Record<string, string>;
};

const SLOTS: Record<string, string[]> = {
  '⿰': ['left', 'right'], '⿱': ['top', 'bottom'],
  '⿲': ['left', 'middle', 'right'], '⿳': ['top', 'middle', 'bottom'],
};
const SELECTORS = /[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu;
const UNSTRUCTURED = /[〾㇯]/u;
const TOKEN = /\{\d+\}|&X-\d{5};|#\([^)]+\)|./gsu;
const PASSES = 8, SPELLINGS = 64;
const key = (char: string, position: string | null) => `${char}\0${position ?? ''}`;

let loading: Promise<Compiled> | null = null;
let babelParts: Map<string, string> | null = null;

// The BabelStone number of each custom part identifier that has one: &X-00018; is {18}. A stroke chain
// that names a part or a character is read as what it names.
export function babelstoneParts(written: string): string {
  const sequence = written.replace(/#\([^)]+\)/g, normaliseParts);
  if (!sequence.includes('&X-')) return sequence;
  babelParts ??= new Map(Object.entries(CUSTOM_PART_NAMES)
    .filter(([name]) => /^\{\d+\}$/.test(name))
    .map(([name, key]) => [key, name]));
  return sequence.replace(/&X-\d{5};/g, token => babelParts!.get(token.slice(1, -1)) ?? token);
}

function decode(bytes: Uint8Array): Promise<string> {
  return new Response(new Response(bytes).body!.pipeThrough(new DecompressionStream('gzip'))).text();
}

async function compiled(): Promise<Compiled> {
  if (!loading) {
    loading = (async () => {
      const binary = atob(STRUCTURE_CANON_BASE64.replace(/\s+/g, ''));
      const bytes = Uint8Array.from(binary, char => char.charCodeAt(0));
      const data = JSON.parse(await decode(bytes)) as CanonData;
      const nonPrimary = new Set(data.nonPrimary ?? []);
      const primary = new Map<string, string>();
      for (const [desc, char] of Object.entries(data.named)) if (!nonPrimary.has(desc)) primary.set(desc, char);
      for (const [desc, char] of Object.entries(data.primaryOnly ?? {})) primary.set(desc, char);
      return {
        folds: new Map(data.folds.map(([form, position, char]) => [key(form, position), char])),
        ucv: new Map(data.ucv.map(([shape, head]) => [shape, parseTree(head)])),
        writings: new Map(data.writings.map(([char, position, forms]) => [key(char, position), forms])),
        named: data.named,
        mapped: data.mapped,
        primary,
        spelling: new Map([...primary].map(([desc, char]) => [char, desc])),
        multiChars: new Set([...(data.multiChars ?? '')]),
        supplemental: data.supplemental ?? {},
      };
    })().catch(error => {
      loading = null;
      throw error;
    });
  }
  return loading;
}

function parseTree(sequence: string): Tree {
  const tokens = sequence.replace(SELECTORS, '').replace(/(?<!#)\([^)]*\)$/u, '').match(TOKEN) ?? [];
  let at = 0;
  const read = (): Tree => {
    const token = tokens[at++];
    if (token === undefined) throw new Error('a description ends early');
    const n = arity(token);
    if (!n) return token;
    return { op: token, parts: Array.from({ length: n }, read) };
  };
  const tree = read();
  if (at !== tokens.length) throw new Error('trailing parts in a description');
  return tree;
}

const text = (tree: Tree): string => typeof tree === 'string' ? tree : tree.op + tree.parts.map(text).join('');

function foldedText(tree: Tree, unified: Map<string, string>): string {
  if (typeof tree === 'string') return unified.get(tree) ?? tree;
  return tree.op + tree.parts.map(part => foldedText(part, unified)).join('');
}

function flatten(operator: string, parts: Tree[]): Tree {
  const three = operator === '⿱' ? '⿳' : operator === '⿰' ? '⿲' : null;
  if (!three || parts.length !== 2) return { op: operator, parts };
  const [first, second] = parts;
  if (typeof second !== 'string' && second.op === operator) return { op: three, parts: [first, ...second.parts] };
  if (typeof first !== 'string' && first.op === operator) return { op: three, parts: [...first.parts, second] };
  return { op: operator, parts };
}

function whole(tree: Tree, data: Compiled, unified: Map<string, string>): Tree {
  if (typeof tree === 'string') return tree;
  const parts = tree.parts.map(part => {
    if (typeof part === 'string') return part;
    const shaped = whole(part, data, unified);
    if (typeof shaped === 'string') return shaped;
    const folded = foldedText(shaped, unified);
    return Object.hasOwn(data.named, folded) ? data.named[folded]! : shaped;
  });
  return flatten(tree.op, parts);
}

function radical(component: string, position: string | null, data: Compiled): string {
  const seen = new Set<string>();
  while (!seen.has(component)) {
    seen.add(component);
    const written = data.folds.get(key(component, position)) ?? data.folds.get(key(component, null));
    if (written === undefined) break;
    component = written;
  }
  return component;
}

function plain(tree: Tree, data: Compiled, unified: Map<string, string>): Tree {
  const rooted = whole(tree, data, unified);
  const leaves = (node: Tree, position: string | null): Tree => {
    if (typeof node === 'string') return radical(node, position, data);
    const slots = SLOTS[node.op] ?? [];
    return { op: node.op, parts: node.parts.map((part, index) => leaves(part, slots[index] ?? null)) };
  };
  return leaves(rooted, null);
}

function spelled(tree: Tree, data: Compiled, unified: Map<string, string>, top = true): Tree {
  if (typeof tree === 'string') return tree;
  const parts = tree.parts.map(part => spelled(part, data, unified, false));
  if (top) return { op: tree.op, parts };
  const slots = SLOTS[tree.op] ?? [];
  const choices = parts.map((part, index) => {
    if (typeof part !== 'string') return [part];
    const position = slots[index] ?? null;
    const forms = [
      ...data.writings.get(key(part, position)) ?? [],
      ...data.writings.get(key(part, null)) ?? [],
    ];
    return [part, ...forms];
  });
  const selected = new Array<number>(choices.length).fill(0);
  let first = true, tested = 0;
  for (;;) {
    if (!first) {
      if (tested >= SPELLINGS - 1) break;
      tested += 1;
      const candidate: Tree = { op: tree.op, parts: choices.map((list, index) => list[selected[index]!]!) };
      const folded = foldedText(candidate, unified);
      if (Object.hasOwn(data.named, folded)) return data.named[folded]!;
    }
    first = false;
    let index = choices.length - 1;
    while (index >= 0) {
      if (selected[index]! + 1 < choices[index]!.length) { selected[index]! += 1; break; }
      selected[index] = 0;
      index -= 1;
    }
    if (index < 0) break;
  }
  return { op: tree.op, parts };
}

function components(tree: Tree, data: Compiled): Tree {
  const current: Tree = typeof tree === 'string' ? tree : { op: tree.op, parts: tree.parts.map(part => components(part, data)) };
  const mapped = data.ucv.get(text(current));
  return mapped ?? current;
}

function canonical(tree: Tree, data: Compiled): Tree {
  const unified = new Map<string, string>();
  for (const [entry, char] of data.folds) if (entry.endsWith('\0')) unified.set(entry.slice(0, -1), char);
  let current = tree;
  for (let pass = 0; pass < PASSES; pass += 1) {
    const next = components(plain(spelled(current, data, unified), data, unified), data);
    if (text(next) === text(current)) return next;
    current = next;
  }
  throw new Error('the reading of a description does not settle');
}

/** The structure a written description names, or null when it names none or the loaded tables
 *  were derived under another scheme, source version or policy than `source`. */
export async function structureOfDescription(sequence: string, source: StructureSource): Promise<DerivedStructure | null> {
  const normalized = sequence.normalize('NFC');
  if (!isSequence(normalized) || formProblem(normalized) !== null || UNSTRUCTURED.test(normalized)) return null;
  if (!structureCanonMatches(source)) return null;
  let data: Compiled;
  try { data = await compiled(); } catch { return null; }
  try {
    const label = text(canonical(parseTree(babelstoneParts(normalized)), data));
    const mapped = data.mapped[label];
    if (mapped) return { id: await structureId(mapped, source.scheme, source.policy), label: mapped };
    return { id: await structureId(label, source.scheme, source.policy), label };
  } catch {
    return null;
  }
}

/** The structure of a supplemental encoded character (e.g. Extension J from yi-bai/ids or a
 *  Small Seal character resolved via seal-ids.tsv) not yet present in the R2 IDS reference shards,
 *  or null when unknown or the bundled tables do not match `source`. */
export async function structureOfCharacter(char: string, source: StructureSource): Promise<DerivedStructure | null> {
  const normalized = char.normalize('NFC');
  if (!normalized || isSequence(normalized) || !structureCanonMatches(source)) return null;
  let data: Compiled;
  try { data = await compiled(); } catch { return null; }
  const label = data.supplemental[normalized];
  if (!label) return null;
  return { id: await structureId(label, source.scheme, source.policy), label };
}

// The two- and three-part operators of one axis: ⿳ABC, ⿱⿱ABC and ⿱A⿱BC lay the same parts out alike.
const AXES: Record<string, [string, string]> = { '⿰': ['⿰', '⿲'], '⿲': ['⿰', '⿲'], '⿱': ['⿱', '⿳'], '⿳': ['⿱', '⿳'] };
const ROW_PARTS = 8, ROW_OPENINGS = 32, ROW_SPELLINGS = 24;
type Opened = { parts: Tree[]; char: string | null };

/** The characters whose primary description has the parts of `tree`, grouped otherwise along one axis: 𥴹 for
 *  ⿳𥫗朿貝, described as ⿱策貝. A character written in `tree` stays that character, whatever else has its parts.
 *  Matches `glyph_atlas.structures._regrouped`. */
function regrouped(tree: Tree, data: Compiled, known = new Map<string, string[]>()): string[] {
  if (typeof tree === 'string') return [];
  // Each part is worked out once, however many groupings ask for it.
  const written = text(tree), held = known.get(written);
  if (held) return held;
  const found = regroupedAnew(tree, data, known);
  known.set(written, found);
  return found;
}
function regroupedAnew(tree: Exclude<Tree, string>, data: Compiled, known: Map<string, string[]>): string[] {
  const spellings = (part: Tree): string[] => typeof part === 'string' ? [part]
    : [...new Set([...regrouped(part, data, known), text(part)])].slice(0, ROW_SPELLINGS);
  const named = (texts: string[]) => [...new Set(texts.map(spelled => data.primary.get(spelled)).filter((char): char is string => char !== undefined))];
  const axis = AXES[tree.op];
  if (!axis) return named(tree.parts.reduce<string[]>(
    (heads, part) => heads.flatMap(head => spellings(part).map(tail => head + tail)).slice(0, ROW_SPELLINGS), [tree.op]));

  const row = (part: Tree): Tree[] => typeof part === 'string' || !axis.includes(part.op) ? [part] : part.parts.flatMap(row);
  let openings: Opened[][] = [[]];
  for (const part of row(tree)) {
    const ways: Opened[] = [{ parts: [part], char: null }];
    const described = typeof part === 'string' ? data.spelling.get(part) : undefined;
    const opened = described === undefined ? null : parseTree(described);
    if (opened !== null && typeof opened !== 'string' && axis.includes(opened.op)) ways.push({ parts: row(opened), char: part as string });
    openings = openings.flatMap(opening => ways.map(way => [...opening, way])).slice(0, ROW_OPENINGS);
  }

  const chart = (opening: Opened[]): string[] => {
    const cells = new Map<string, string[]>(), cell = (start: number, end: number) => cells.get(`${start},${end}`) ?? [];
    let size = 0;
    for (const { parts, char } of opening) {
      parts.forEach((part, n) => cells.set(`${size + n},${size + n + 1}`, spellings(part)));
      if (char !== null) cells.set(`${size},${size + parts.length}`, [char]);
      size += parts.length;
    }
    for (let length = 2; length <= size; length += 1) for (let start = 0; start + length <= size; start += 1) {
      const end = start + length;
      if (cells.has(`${start},${end}`)) continue;
      const texts: string[] = [];
      for (let cut = start + 1; cut < end; cut += 1) {
        for (const a of cell(start, cut)) {
          for (const b of cell(cut, end)) texts.push(axis[0] + a + b);
          for (let next = cut + 1; next < end; next += 1) for (const b of cell(cut, next)) for (const c of cell(next, end)) texts.push(axis[1] + a + b + c);
        }
      }
      if (length === size) return named(texts);
      cells.set(`${start},${end}`, [...new Set([...named(texts), ...texts])].slice(0, ROW_SPELLINGS));
    }
    return [];
  };
  return [...new Set(openings.filter(opening => opening.reduce((n, { parts }) => n + parts.length, 0) <= ROW_PARTS).flatMap(chart))];
}

/** The encoded characters a description names by their primary descriptions, its parts grouped as they are
 *  written or otherwise along one axis. For search: a regional shape names its character here too. */
export async function charactersOfDescription(sequence: string): Promise<string[]> {
  const normalized = sequence.normalize('NFC');
  if (!isSequence(normalized) || normalized.search(SELECTORS) >= 0 || formProblem(normalized) !== null || UNSTRUCTURED.test(normalized)) return [];
  try {
    const data = await compiled(), raw = babelstoneParts(normalized), exact = data.primary.get(raw);
    return exact === undefined ? regrouped(parseTree(raw), data) : [exact];
  } catch { return []; }
}

/** The encoded character `sequence` spells using only unambiguous primary component descriptions
 *  (no UCV or regional folding), its parts grouped as written or otherwise along one axis, or null when it names no single encoded character, carries a
 *  variation selector, or is itself one of a multi-shape character's regional shapes.
 *  Matches `glyph_atlas.structures.encoded_for_ids`. */
export async function encodedOfDescription(sequence: string): Promise<string | null> {
  const normalized = sequence.normalize('NFC');
  if (!isSequence(normalized) || normalized.search(SELECTORS) >= 0 || formProblem(normalized) !== null || UNSTRUCTURED.test(normalized)) return null;
  let data: Compiled;
  try { data = await compiled(); } catch { return null; }
  const raw = babelstoneParts(normalized);
  try {
    const fold = (node: Tree): Tree => {
      if (typeof node === 'string') return node;
      const parts = node.parts.map(fold);
      const spelled = text({ op: node.op, parts });
      return data.primary.get(spelled) ?? { op: node.op, parts };
    };
    const tree = parseTree(raw), result = fold(tree);
    if (typeof result !== 'string') {
      const [char, ...others] = regrouped(tree, data);
      return char !== undefined && !others.length && !data.multiChars.has(char) ? char : null;
    }
    if ([...result].length !== 1) return null;
    if (data.multiChars.has(result) && data.primary.get(raw) === result) return null;
    return result;
  } catch {
    return null;
  }
}

/** Whether the bundled tables were read under the scheme, source version and policy `source` names. */
export const structureCanonMatches = (source: StructureSource): boolean =>
  STRUCTURE_CANON_META.scheme === source.scheme && STRUCTURE_CANON_META.version === source.version
  && STRUCTURE_CANON_META.policy === source.policy;

/** The parsed canonical tables, for the derivation's parity tests. */
export async function structureCanonTables(): Promise<Compiled> {
  return await compiled();
}
