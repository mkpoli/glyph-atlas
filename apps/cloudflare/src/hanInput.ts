// Han Input (han.mkpo.li) static-shard search client for Glyph Atlas.
// Reads sharded gzipped tables from `https://han.mkpo.li/data/*` with Cloudflare edge caching and
// graceful fallback, bringing multi-clue intersection, input method codes, 漢字音典 readings,
// Wiktionary glosses, stroke counts, component roles, component-variant spelling expansion, ordered
// part runs, arithmetic composition, and IDS-to-character matching into `/layers/suggest`.
import { arithmeticFormula, isArithmetic } from './hanArithmetic';
import { idsCharacter } from './category';
import { crossPairs, elementsOf, leavesOf, recombinations } from './recombine';

export const HAN_INPUT_ORIGIN = 'https://han.mkpo.li';
const TIMEOUT = 3000;
const KEPT = 3600;
const EDGE_CACHE = { cacheTtlByStatus: { '200-299': KEPT, '300-599': 0 }, cacheEverything: true };

const LATIN_WITH_MARK = /\p{Script=Latin}\p{M}*/gu;
const IGNORED = /[\s\-_'’ʼ`·・*=+~]/g;
const IPA: Record<string, string> = {
  'ŋ': 'ng', 'ɲ': 'ny', 'ɐ': 'a', 'ɑ': 'a', 'ᴀ': 'a', 'ɒ': 'o', 'ɔ': 'o', 'ɛ': 'e', 'ə': 'e',
  'ɜ': 'e', 'ɤ': 'e', 'æ': 'a', 'ɪ': 'i', 'ɨ': 'i', 'ʉ': 'u', 'ʊ': 'u', 'ɯ': 'u', 'ʏ': 'y',
  'ø': 'o', 'œ': 'o', 'ɵ': 'o', 'ʰ': 'h', 'ʃ': 'sh', 'ʂ': 'sh', 'ʒ': 'zh', 'ʐ': 'r', 'ɕ': 'x',
  'ʑ': 'z', 'ɿ': 'i', 'ʅ': 'i', 'ʮ': 'y', 'ʯ': 'y', 'ɦ': 'h', 'ɡ': 'g', 'ʔ': 'q', 'ː': '',
};
const IPA_LETTERS = new RegExp(`[${Object.keys(IPA).join('')}]`, 'gu');

export function fold(text: string): string {
  return text.normalize('NFKC').toLowerCase()
    .replace(IPA_LETTERS, letter => IPA[letter] ?? letter)
    .replace(LATIN_WITH_MARK, part => part.normalize('NFD').replace(/\p{M}/gu, ''))
    .replace(/[ァ-ヶ]/g, kana => String.fromCharCode(kana.charCodeAt(0) - 0x60))
    .replace(IGNORED, '');
}

const HAN = '\\p{Script=Han}\\u{20000}-\\u{3CFFF}';
const SEAL = '\\u{3D000}-\\u{3FC3F}';
const KANA = '\\p{Script=Hiragana}\\p{Script=Katakana}\\u{1AFF0}-\\u{1B16F}';
const NUSHU = '\\p{Script=Nushu}';
const HAN_RE = new RegExp(`^[${HAN}]$`, 'u');
const IN_SCOPE_RE = new RegExp(`^[${HAN}${SEAL}${KANA}${NUSHU}]$`, 'u');
const HAN_IN_RE = new RegExp(`[${HAN}${SEAL}${NUSHU}]`, 'gu');
const IDC_RE = /[⿰-⿿㇯〾]/gu;

export const isHan = (text: string) => HAN_RE.test(text);
export const inScope = (text: string) => IN_SCOPE_RE.test(text);
export const hanIn = (text: string) => text.match(HAN_IN_RE) ?? [];

const BUCKETS = 4096;
function hash(text: string): number {
  let value = 0x811c9dc5;
  for (let i = 0; i < text.length; i++) {
    value ^= text.charCodeAt(i);
    value = Math.imul(value, 0x01000193);
  }
  return value >>> 0;
}

export const codeBucket = (folded: string) => (hash([...folded].slice(0, 2).join('')) % BUCKETS).toString(16).padStart(3, '0');
export const wordBucket = (word: string) => (hash(word) % 1024).toString(16).padStart(3, '0');
export const partBucket = (part: string) => ((part.codePointAt(0) ?? 0) >> 8).toString(16);
export const runBucket = (run: string) => (hash(run) % BUCKETS).toString(16).padStart(3, '0');

export type Role = 'phonetic' | 'semantic' | 'symbol';
const ROLE_ALIASES = new Map<string, Role>([
  ['聲旁', 'phonetic'], ['声旁', 'phonetic'], ['形旁', 'semantic'], ['符號', 'symbol'], ['符号', 'symbol'],
  ['声符', 'phonetic'], ['意符', 'semantic'], ['記号', 'symbol'],
  ['성부', 'phonetic'], ['의부', 'semantic'], ['기호', 'symbol'],
  ['phonophore', 'phonetic'], ['semantic', 'semantic'], ['symbol', 'symbol'],
]);

export type Clue =
  | { kind: 'point'; text: string; value: number }
  | { kind: 'strokes'; text: string; value: number }
  | { kind: 'role'; text: string; role: Role; part: string }
  | { kind: 'arithmetic'; text: string }
  | { kind: 'ids'; text: string }
  | { kind: 'scoped'; text: string; method: string; code: string }
  | { kind: 'part'; text: string }
  | { kind: 'text'; text: string }
  | { kind: 'code'; text: string };

export function readClue(term: string, alone: boolean): Clue {
  const roleMatch = /^([^：:]+)[：:](.*)$/u.exec(term);
  if (roleMatch) {
    const role = ROLE_ALIASES.get(roleMatch[1].toLowerCase());
    if (role) return { kind: 'role', text: term, role, part: roleMatch[2].trim() };
  }
  const point = term.match(/^[uU]\+?([0-9a-fA-F]{4,6})$/);
  if (point) return { kind: 'point', text: term, value: parseInt(point[1], 16) };
  const strokes = term.match(/^(\d{1,2})[畫画劃划]$/);
  if (strokes) return { kind: 'strokes', text: term, value: Number(strokes[1]) };
  if (idsCharacter(term)) return { kind: 'ids', text: term };
  if (isArithmetic(term)) return { kind: 'arithmetic', text: term };
  const scoped = term.match(/^([a-z][\w-]*):(.+)$/);
  if (scoped) return { kind: 'scoped', text: term, method: scoped[1], code: scoped[2] };
  if (isHan(term)) return { kind: alone ? 'text' : 'part', text: term };
  if (hanIn(term).length === [...term].length && [...term].length > 0) return { kind: 'text', text: term };
  return { kind: 'code', text: term };
}

export function readQuery(query: string): Clue[] {
  const terms = query.trim().split(/\s+/).filter(Boolean);
  return terms.map(term => readClue(term, terms.length === 1));
}

/** Whether a query uses syntax specific to han-input (multi-clue, strokes, role, scoped method, arithmetic). */
export function hasHanInputSyntax(query: string): boolean {
  const clues = readQuery(query);
  if (clues.length > 1) return true;
  if (clues.length !== 1) return false;
  const kind = clues[0].kind;
  return kind === 'strokes' || kind === 'role' || kind === 'scoped' || kind === 'arithmetic';
}

// ---- Sharded gzip reader with in-isolate caching for global tables ----

type Variants = {
  component: Record<string, { component: string; group: string }[]>;
};
type CharRow = { rank: number; strokes: number; radical: string };

let cachedVariants: Promise<Variants> | null = null;
let cachedChars: Promise<Map<string, CharRow>> | null = null;
let cachedRoles: Promise<string[][]> | null = null;

export function forgetHanInputCache() {
  cachedVariants = null;
  cachedChars = null;
  cachedRoles = null;
}

async function readGz(path: string, signal?: AbortSignal): Promise<string> {
  const response = await fetch(`${HAN_INPUT_ORIGIN}/data/${path}`, {
    signal: signal ?? AbortSignal.timeout(TIMEOUT),
    cf: EDGE_CACHE,
  } as RequestInit).catch(() => null);
  if (!response?.ok) return '';
  if ((response.headers.get('content-type') ?? '').includes('text/html')) return '';
  const bytes = new Uint8Array(await response.arrayBuffer());
  if (!bytes.length) return '';
  if (bytes[0] !== 0x1f || bytes[1] !== 0x8b) return new TextDecoder().decode(bytes);
  const stream = new Blob([bytes]).stream().pipeThrough(new DecompressionStream('gzip'));
  return new Response(stream).text();
}

function loadVariants(): Promise<Variants> {
  return (cachedVariants ??= readGz('variants.json.gz')
    .then(body => (body ? JSON.parse(body) as Variants : { component: {} }))
    .catch(() => { cachedVariants = null; return { component: {} }; }));
}

function loadChars(): Promise<Map<string, CharRow>> {
  return (cachedChars ??= readGz('chars.tsv.gz')
    .then(body => {
      const map = new Map<string, CharRow>();
      if (!body) { cachedChars = null; return map; }
      for (const line of body.split('\n')) {
        if (!line) continue;
        const [char, rank, strokes, radical] = line.split('\t');
        if (char) map.set(char, { rank: Number(rank), strokes: Number(strokes), radical: radical ?? '' });
      }
      return map;
    })
    .catch(() => { cachedChars = null; return new Map<string, CharRow>(); }));
}

function loadRoles(): Promise<string[][]> {
  return (cachedRoles ??= readGz('roles.tsv.gz')
    .then(body => {
      if (!body) { cachedRoles = null; return []; }
      return body.replace(/\n+$/, '').split('\n').map(line => line.split('\t'));
    })
    .catch(() => { cachedRoles = null; return []; }));
}

/** Generate component-spelling permutations of a run of parts (cap 32). */
export function spellings(parts: string[], variants: Variants, cap = 32): string[][] {
  let runs: string[][] = [parts];
  for (let at = 0; at < parts.length && runs.length < cap; at++) {
    const others = (variants.component[parts[at]] ?? []).map(row => row.component)
      .sort((a, b) => (a.codePointAt(0) ?? 0) - (b.codePointAt(0) ?? 0));
    if (!others.length) continue;
    const next: string[][] = [];
    for (const run of runs) {
      next.push(run);
      for (const other of others) {
        if (next.length >= cap) break;
        next.push([...run.slice(0, at), other, ...run.slice(at + 1)]);
      }
    }
    runs = next;
  }
  return runs;
}

type CodeHit = { method: string; code: string; chars: string[]; exact: boolean; literal: boolean };
async function findCodes(text: string): Promise<CodeHit[]> {
  const query = fold(text);
  if (!query) return [];
  const body = await readGz(`c/${codeBucket(query)}.gz`);
  if (!body) return [];
  const typed = text.normalize('NFC').toLowerCase();
  const seen = new Set<string>();
  const hits: CodeHit[] = [];
  for (const line of body.split('\n')) {
    if (!line.startsWith(query)) continue;
    const [folded, code, method, chars] = line.split('\t');
    if (!method || !chars) continue;
    const key = `${method}\t${code}`;
    if (seen.has(key)) continue;
    seen.add(key);
    hits.push({ method, code, chars: [...chars], exact: folded === query, literal: code.normalize('NFC').toLowerCase() === typed });
  }
  return hits;
}

async function findReadings(text: string): Promise<{ n: number; form: string; chars: string[] }[]> {
  const query = fold(text);
  if (!query) return [];
  const body = await readGz(`r/${codeBucket(query)}.gz`);
  if (!body) return [];
  const hits: { n: number; form: string; chars: string[] }[] = [];
  const prefix = `${query}\t`;
  for (const line of body.split('\n')) {
    if (!line.startsWith(prefix)) continue;
    const [, form, n, chars] = line.split('\t');
    if (chars) hits.push({ n: Number(n), form, chars: [...chars] });
  }
  return hits;
}

async function findMeaning(text: string): Promise<string[]> {
  const word = text.toLowerCase();
  if (!word) return [];
  const body = await readGz(`m/${wordBucket(word)}.gz`);
  if (!body) return [];
  const row = body.split('\n').find(line => line.startsWith(`${word}\t`));
  return row ? [...row.split('\t')[1]] : [];
}

type ShardBudget = { remaining: number };

function readShard(path: string, shardCache?: Map<string, Promise<string>>, budget?: ShardBudget): Promise<string> {
  if (shardCache) {
    const cached = shardCache.get(path);
    if (cached) return cached;
  }
  if (budget) {
    if (budget.remaining <= 0) return Promise.resolve('');
    budget.remaining -= 1;
  }
  const req = readGz(path);
  shardCache?.set(path, req);
  return req;
}

async function findPart(part: string, shardCache?: Map<string, Promise<string>>, budget?: ShardBudget): Promise<string[]> {
  const body = await readShard(`p/${partBucket(part)}.gz`, shardCache, budget);
  if (!body) return [];
  const row = body.split('\n').find(line => line.startsWith(`${part}\t`));
  return row ? [...row.split('\t')[1]] : [];
}

async function readRun(run: string, shardCache?: Map<string, Promise<string>>, budget?: ShardBudget): Promise<{ chars: string[]; whole: { char: string; operator: string }[] }> {
  const body = await readShard(`g/${runBucket(run)}.gz`, shardCache, budget);
  if (!body) return { chars: [], whole: [] };
  const row = body.split('\n').find(line => line.startsWith(`${run}\t`));
  if (!row) return { chars: [], whole: [] };
  const [, chars, whole = ''] = row.split('\t');
  const pairs = [...whole];
  const out: { char: string; operator: string }[] = [];
  for (let at = 0; at + 1 < pairs.length; at += 2) out.push({ operator: pairs[at], char: pairs[at + 1] });
  return { chars: [...chars], whole: out };
}

async function findRun(run: string): Promise<string[]> {
  return (await readRun(run)).chars;
}

async function readDescriptions(char: string, shardCache?: Map<string, Promise<string>>, budget?: ShardBudget): Promise<string[]> {
  const body = await readShard(`i/${partBucket(char)}.gz`, shardCache, budget);
  if (!body) return [];
  const out: string[] = [];
  for (const line of body.split('\n')) {
    if (!line.startsWith(char)) continue;
    const [own, notation] = line.split('\t');
    if (own === char && notation) out.push(notation);
  }
  return out;
}

async function matchParts(parts: string[], variants: Variants): Promise<string[]> {
  if (!parts.length) return [];
  if (parts.length === 1) {
    const exact = await findPart(parts[0]);
    const altParts = (variants.component[parts[0]] ?? []).map(row => row.component);
    const altLists = await Promise.all(altParts.map(part => findPart(part)));
    return [...new Set([...exact, ...altLists.flat()])];
  }
  // Try ordered part runs (2–3 parts) with IWDS component-variant spellings first.
  const runs: string[] = [];
  if (parts.length <= 3) {
    for (const sp of spellings(parts, variants)) runs.push(sp.join(''));
  } else {
    for (const len of [2, 3]) {
      for (let at = 0; at + len <= parts.length; at++) runs.push(parts.slice(at, at + len).join(''));
    }
  }
  const uniqueRuns = [...new Set(runs)];
  let chars: string[] = [];
  if (parts.length <= 3) {
    const runLists = await Promise.all(uniqueRuns.map(findRun));
    chars = [...new Set(runLists.flat())];
  } else {
    const runSets = (await Promise.all(uniqueRuns.map(findRun))).map(list => new Set(list));
    chars = runSets.length ? [...runSets[0]].filter(ch => runSets.every(set => set.has(ch))) : [];
  }
  if (!chars.length) {
    const uniqueParts = [...new Set(parts)];
    const partSets = await Promise.all(uniqueParts.map(async part => {
      const exact = await findPart(part);
      const alts = (variants.component[part] ?? []).map(row => row.component);
      const altLists = await Promise.all(alts.map(part => findPart(part)));
      return new Set([...exact, ...altLists.flat()]);
    }));
    chars = partSets.length ? [...partSets[0]].filter(ch => partSets.every(set => set.has(ch))) : [];
  }
  return chars;
}

async function evaluateClue(clue: Clue): Promise<string[]> {
  if (clue.kind === 'point') {
    return clue.value <= 0x10FFFF ? [String.fromCodePoint(clue.value)] : [];
  }
  if (clue.kind === 'strokes') {
    const rows = await loadChars();
    const out: string[] = [];
    for (const [char, row] of rows) if (row.strokes === clue.value) out.push(char);
    return out;
  }
  if (clue.kind === 'role') {
    if (clue.role === 'symbol') return [];
    const rows = await loadRoles();
    const col = clue.role === 'semantic' ? 1 : 2;
    const out: string[] = [];
    for (const row of rows) {
      if (!row[0] || !isHan(row[0])) continue;
      if (!clue.part || row[col] === clue.part) out.push(row[0]);
    }
    return [...new Set(out)];
  }
  if (clue.kind === 'arithmetic') {
    const formula = arithmeticFormula(clue.text);
    if (!formula) return [];
    const variants = await loadVariants();
    const matched = await matchParts(formula.parts, variants);
    if (!matched.length && formula.parts.length === 1 && isHan(formula.parts[0])) return [formula.parts[0]];
    return matched;
  }
  if (clue.kind === 'ids') {
    const parts = [...clue.text.replace(IDC_RE, '').replace(/[？?]/g, '')].filter(isHan);
    if (!parts.length) return [];
    const variants = await loadVariants();
    return matchParts(parts, variants);
  }
  if (clue.kind === 'scoped') {
    const hits = (await findCodes(clue.code)).filter(hit => hit.method === clue.method);
    hits.sort((a, b) => Number(b.literal) - Number(a.literal) || Number(b.exact) - Number(a.exact) || a.code.length - b.code.length);
    return [...new Set(hits.flatMap(hit => hit.chars))];
  }
  if (clue.kind === 'part') {
    const [exact, variants, hits] = await Promise.all([findPart(clue.text), loadVariants(), findCodes(clue.text)]);
    const altLists = await Promise.all((variants.component[clue.text] ?? []).map(row => findPart(row.component)));
    const exactCodeChars = hits.filter(h => h.exact).flatMap(h => h.chars);
    return [...new Set([...exact, ...altLists.flat(), ...exactCodeChars])];
  }
  if (clue.kind === 'text') {
    const chars = [...clue.text];
    const variants = await loadVariants();
    if (chars.length >= 2 && chars.length <= 8 && chars.every(isHan)) {
      const matched = await matchParts(chars, variants);
      const [hits, meaning] = await Promise.all([findCodes(clue.text), findMeaning(clue.text)]);
      return [...new Set([...matched, ...hits.flatMap(h => h.chars), ...meaning])];
    }
    const [hits, meaning] = await Promise.all([findCodes(clue.text), findMeaning(clue.text)]);
    return [...new Set([...chars.filter(inScope), ...hits.flatMap(h => h.chars), ...meaning])];
  }
  // Free text: input method codes (exact first), 漢字音典 readings (most varieties first), Wiktionary meanings.
  // Skip remote lookups for lone non-BMP / unassigned characters that cannot appear in code/reading/meaning tables.
  if ([...clue.text].length === 1 && (clue.text.codePointAt(0) ?? 0) > 0xFFFF) return [];
  const [hits, readings, meaning] = await Promise.all([findCodes(clue.text), findReadings(clue.text), findMeaning(clue.text)]);
  hits.sort((a, b) => Number(b.literal) - Number(a.literal) || Number(b.exact) - Number(a.exact) || a.code.length - b.code.length);
  const exactCodeChars = hits.filter(h => h.exact).flatMap(h => h.chars);
  const prefixCodeChars = hits.filter(h => !h.exact).flatMap(h => h.chars);
  const readingTally = new Map<string, number>();
  for (const hit of readings) for (const ch of hit.chars) readingTally.set(ch, (readingTally.get(ch) ?? 0) + 1);
  const readingChars = [...readingTally].sort((a, b) => b[1] - a[1]).map(([ch]) => ch);
  return [...new Set([...exactCodeChars, ...readingChars, ...meaning, ...prefixCodeChars])];
}

export type HanInputResult = {
  chars: string[];
  more: number;
  ids?: string;
};

/**
 * Run a han-input-parity query against `https://han.mkpo.li/data/*`.
 * Multiple space-separated clues are intersected; results are sorted by classical frequency rank.
 */
export async function hanInputSearch(query: string, limit: number): Promise<HanInputResult> {
  const clues = readQuery(query);
  if (!clues.length) return { chars: [], more: 0 };
  const [lists, rows] = await Promise.all([
    Promise.all(clues.map(evaluateClue)),
    loadChars(),
  ]);
  const rank = (char: string) => rows.get(char)?.rank ?? 1e10;
  let merged: string[];
  if (lists.length === 1) {
    merged = lists[0];
    // For single non-code clues (strokes, role, part, ids, arithmetic), sort by frequency rank.
    const kind = clues[0].kind;
    if (kind === 'strokes' || kind === 'role' || kind === 'part' || kind === 'ids' || kind === 'arithmetic' || kind === 'text') {
      merged = [...merged].sort((a, b) => rank(a) - rank(b));
    }
  } else {
    const sets = lists.map(list => new Set(list));
    const [first, ...rest] = sets;
    merged = [...first].filter(char => rest.every(set => set.has(char))).sort((a, b) => rank(a) - rank(b));
  }
  const arithmetic = clues.length === 1 && clues[0].kind === 'arithmetic' ? arithmeticFormula(clues[0].text) : null;
  return {
    chars: merged.slice(0, limit),
    more: Math.max(0, merged.length - limit),
    ...(arithmetic?.ids ? { ids: arithmetic.ids } : {}),
  };
}

/** Expand component matches for an IDS or component run via han.mkpo.li (with IWDS spellings). */
export async function hanInputComponentMatches(parts: string[], limit: number): Promise<string[]> {
  if (!parts.length) return [];
  const [variants, rows] = await Promise.all([loadVariants(), loadChars()]);
  const matched = await matchParts(parts, variants);
  const rank = (char: string) => rows.get(char)?.rank ?? 1e10;
  return matched.sort((a, b) => rank(a) - rank(b)).slice(0, limit);
}

/** Above this many elements, triples are skipped to keep subrequests bounded. */
const TRIPLE_ELEMENTS = 6;
/** Shared cap on distinct shard fetches per recombination call to stay well within Worker subrequest limits. */
const MAX_RECOMBINE_FETCHES = 36;
const MAX_RECOMBINE_RUNS = 24;
const MAX_CONTAINED_CHECKS = 24;

export type RecombineHit = { char: string; ids: string };
export type RecombinationResult = {
  elements: string[];
  recombined: RecombineHit[];
  contained: RecombineHit[];
  more: number;
};

/**
 * Component recombination (部件重組) via han.mkpo.li's edge-cached static shards:
 * splits 2–3 Han characters into their top-level IDS operands and recombines them across characters.
 * E.g. `搖木` -> elements `['搖', '木', '扌', '䍃']` -> `榣 (⿰木䍃)`, `𢪮 (⿰扌木)`, …
 */
export async function hanInputRecombine(chars: string[], shown: Set<string>, limit: number): Promise<RecombinationResult | null> {
  if (chars.length < 2 || chars.length > 3 || !chars.every(isHan) || limit <= 0) return null;
  const shardCache = new Map<string, Promise<string>>();
  const budget: ShardBudget = { remaining: MAX_RECOMBINE_FETCHES };
  const [variants, rows, notations] = await Promise.all([
    loadVariants(),
    loadChars(),
    Promise.all(chars.map(char => readDescriptions(char, shardCache, budget))),
  ]);
  const { elements, written } = elementsOf(chars, notations);
  const tuples = [
    ...recombinations(elements, written, chars, 2).flatMap(pair => spellings(pair, variants, 4)),
    ...(elements.length <= TRIPLE_ELEMENTS ? recombinations(elements, written, chars, 3) : []),
  ];
  const runs = [...new Set(tuples.map(tuple => tuple.join('')))].slice(0, MAX_RECOMBINE_RUNS);
  // A single stroke such as 乚 sits inside 几, 匕 and much else, so it counts only in a whole recombination.
  const pairs = crossPairs(elements.filter(({ text }) => !/[\u31C0-\u31EF]/u.test(text) && (rows.get(text)?.strokes ?? 2) > 1));
  const [found, holders] = await Promise.all([
    Promise.all(runs.map(run => readRun(run, shardCache, budget))),
    Promise.all([...new Set(pairs.flat())].map(async part => [part, new Set(await findPart(part, shardCache, budget))] as const))
      .then(entries => new Map(entries)),
  ]);
  const recombined = new Map<string, string>();
  runs.forEach((run, at) => {
    for (const { char, operator } of found[at].whole) {
      if (!chars.includes(char) && !shown.has(char) && !recombined.has(char)) recombined.set(char, operator + run);
    }
  });
  const rank = (char: string) => rows.get(char)?.rank ?? 1e10;
  const allRecombined = [...recombined]
    .map(([char, ids]) => ({ char, ids }))
    .sort((a, b) => rank(a.char) - rank(b.char));
  const recombinedList = allRecombined.slice(0, limit);
  let overflow = Math.max(0, allRecombined.length - recombinedList.length);

  let containedList: RecombineHit[] = [];
  if (pairs.length && (recombinedList.length < limit || overflow === 0)) {
    const candidates = new Set<string>();
    for (const [a, b] of pairs) {
      const withB = holders.get(b) ?? new Set<string>();
      for (const char of holders.get(a) ?? []) {
        if (withB.has(char) && !chars.includes(char) && !recombined.has(char) && !shown.has(char)) candidates.add(char);
      }
    }
    const rankedCandidates = [...candidates].sort((a, b) => rank(a) - rank(b)).slice(0, MAX_CONTAINED_CHECKS);
    const notationCache = new Map<string, Promise<string[]>>();
    const notationsOf = (char: string) => {
      let known = notationCache.get(char);
      if (!known) notationCache.set(char, known = readDescriptions(char, shardCache, budget));
      return known;
    };
    const allContained = (await Promise.all(rankedCandidates.map(async char => {
      const desc = await notationsOf(char);
      // Evaluate each description individually so the displayed IDS actually supports the matched pair.
      for (const notation of desc) {
        const own = leavesOf(notation);
        const near = new Set([...own, ...(await Promise.all(own.map(notationsOf))).flat().flatMap(leavesOf)]);
        if (pairs.some(([a, b]) => near.has(a) && near.has(b))) return [{ char, ids: notation }];
      }
      return [];
    }))).flat();
    const room = Math.max(0, limit - recombinedList.length);
    containedList = allContained.slice(0, room);
    overflow += Math.max(0, allContained.length - containedList.length);
  }

  return {
    elements: elements.map(element => element.text),
    recombined: recombinedList,
    contained: containedList,
    more: overflow,
  };
}
