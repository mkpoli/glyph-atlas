// The characters and descriptions an IDS pattern (`idsPattern.ts`) finds. A run of parts is held anywhere in the
// character (`idsParts.ts`). Any other pattern goes by ids-input's whole-character structural search: it is the
// arrangement of the character itself, a component is opened into its own description where the pattern goes
// deeper, and a radical's positional forms count as one. That search and the table are written by
// scripts/build_ids_search.mjs; the table is a static file, read when a pattern is asked for that the edge does
// not hold, and not kept in the isolate.
import { createStructuralSearch } from './idsStructural.generated.js';
import { Problem } from './busy';
import { babelstoneParts } from './structureCanon';
import { holding } from './idsParts';
import { arity, units } from './idsOperators';
import { digest } from './representation';

/** The table as written: the component forms as JSON on the first line, then a line a character in code point
 *  order, the character and its descriptions parted by tabs. */
export type IdsTable = string;
const SELECTORS = /[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu;
const KEPT = 86400;
/** The site the table is a static file of, for a search that has no request of its own. */
const TABLE_ORIGIN = 'https://glyphatlas.org';
/** The most characters `describedCharacters` gives. */
const DESCRIBED_MOST = 200;
/** How many texts a slice of the search holds. The Worker's 128 MB also hold the page renderer, so the trees of
 *  a slice, and what is built beside the table's one string, are kept small. */
const SLICE = 500;

/** The descriptions of a character, looked up in the table's own string through the place of its line. */
function descriptions(table: IdsTable) {
  let lines = 0;
  for (let at = table.indexOf('\n'); at >= 0; at = table.indexOf('\n', at + 1)) lines++;
  const points = new Uint32Array(lines), starts = new Uint32Array(lines);
  for (let at = table.indexOf('\n'), n = 0; at >= 0; at = table.indexOf('\n', at + 1), n++) { points[n] = table.codePointAt(at + 1)!; starts[n] = at + 1; }
  const line = (char: string) => {
    const point = char.codePointAt(0);
    if (point === undefined || char.length !== (point > 0xFFFF ? 2 : 1)) return -1;
    let low = 0, high = lines - 1;
    while (low <= high) {
      const middle = (low + high) >> 1;
      if (points[middle] === point) return middle;
      if (points[middle] < point) low = middle + 1; else high = middle - 1;
    }
    return -1;
  };
  return {
    has: (char: string) => line(char) >= 0,
    get(char: string): string[] | undefined {
      const at = line(char);
      return at < 0 ? undefined : table.slice(starts[at] + char.length + 1, at + 1 < lines ? starts[at + 1] - 1 : table.length).split('\t');
    },
  };
}

/** The parts of a description's outermost arrangement as they are written, or null where it holds a mark `units` does not part. */
function outerParts(text: string): string[] | null {
  if (/[\uFE00-\uFE0F\u{E0100}-\u{E01EF}[\]()^]/u.test(text.replace(/#\([^)]*\)/g, ''))) return null;
  const [op = '', ...rest] = units(text), parts: string[] = [];
  let part = '', wanted = 1;
  for (const unit of rest) {
    part += unit; wanted += arity(unit) - 1;
    if (!wanted) { parts.push(part); part = ''; wanted = 1; }
  }
  return part || parts.length !== arity(op) ? null : parts;
}

/** Those of `texts` the pattern finds. A text that is itself a description is matched as it is written. */
export function matchIds(table: IdsTable, pattern: string, texts: Iterable<string>): string[] {
  const known = descriptions(table);
  // Only the site's own texts are tried; what they are built from is looked up in the whole table. `others` are
  // the texts tried as something else than they are written, by what they are tried as.
  const keys: string[] = [], others = new Map<string, string[]>(), itself = new Set<string>();
  for (const text of texts) {
    const bare = text.replace(SELECTORS, ''), key = arity([...bare][0] ?? '') ? babelstoneParts(bare) : bare;
    if (!arity([...key][0] ?? '') && !known.has(key)) continue;
    if (key === text) { keys.push(text); continue; }
    const held = others.get(key);
    if (held) held.push(text); else others.set(key, [text]);
  }
  for (const key of keys) if (others.has(key)) itself.add(key);
  for (const key of others.keys()) if (!itself.has(key)) keys.push(key);
  const forms = new Map<string, string>(Object.entries(JSON.parse(table.slice(0, table.indexOf('\n'))))), query = babelstoneParts(pattern);
  const asked = (key: string) => others.has(key) && !itself.has(key) ? others.get(key)! : [key, ...others.get(key) ?? []];
  if (!arity([...query][0])) return holding(keys, units(query), known.get, forms).flatMap(asked);
  // The search keeps every description it reads as a tree, so the texts are tried a slice at a time, each
  // slice's trees let go before the next. A search that finds nothing tries the pattern's parts grouped
  // otherwise (⿲ as ⿰⿰); that is for the whole of the texts to call for, so each slice holds the pattern itself,
  // filled in, until none has found anything.
  const fill = (text: string) => units(text).map(unit => /^[⬚A-Z]$/u.test(unit) ? '一' : unit).join(''), filled = fill(query);
  // The arrangement a pattern starts with is the character's own, unless a subtraction in it stands for another.
  const first = [...query][0], likely = query.includes('㇯') ? keys
    : keys.filter(key => arity([...key][0] ?? '') ? key.startsWith(first) : known.get(key)!.some(text => text.startsWith(first)));
  const read = (key: string) => known.get(key) ?? (arity([...key][0] ?? '') ? [key] : undefined);
  const over = (keys: string[], own: string | null, query: string) => {
    const found: string[] = [];
    for (let at = 0; at < keys.length; at += SLICE) {
      const slice = keys.slice(at, at + SLICE);
      if (own !== null) slice.push(own);
      const result = createStructuralSearch({
        get: read,
        keys: () => slice,
      }, { forms }).search(query, { limit: Infinity });
      if (result.problem) throw new Problem(422, 'Invalid IDS pattern.');
      for (const hit of result.hits) if (hit.char !== own || keys.includes(hit.char)) found.push(hit.char);
    }
    return [...new Set(found)];
  };
  // Thousands of characters share their left or upper part, so each distinct part is tried once against the
  // pattern's own at its place, and a character is searched only where every part of a description passes.
  let near = likely;
  const slots = query.includes('㇯') ? null : outerParts(query);
  for (const [place, slot] of slots?.entries() ?? []) {
    if (/^[⬚A-Z]$/u.test(slot)) continue;
    const at = (part: string) => first + slots!.map((_, n) => n === place ? part : '一').join('');
    // The parts are read again to choose the characters: kept beside each, they would hold as much as the trees.
    const partsOf = (key: string) => read(key)!.filter(text => text.startsWith(first)).map(text => outerParts(text)?.[place]);
    const tried = new Set<string>();
    for (const key of near) for (const part of partsOf(key)) if (part !== undefined) tried.add(part);
    const passed = new Set(over([...tried].map(at), at(fill(slot)), first + slots!.map((_, n) => n === place ? slot : '⬚').join('')));
    near = near.filter(key => partsOf(key).some(part => part === undefined || passed.has(at(part))));
  }
  const found = over(near, filled, query);
  return (found.length ? found : over(keys, null, query)).flatMap(asked);
}

async function readTable(env: Env, origin: string): Promise<IdsTable> {
  const file = await env.ASSETS.fetch(new Request(`${origin}/data/ids-search.txt.gz`));
  if (!file.ok || !file.body) throw new Problem(503, 'The IDS search is not available.');
  return new Response(file.body.pipeThrough(new DecompressionStream('gzip'))).text();
}

/** `matchIds` over `texts`, kept at the edge by the pattern and the texts. */
export async function idsMatches(env: Env, ctx: ExecutionContext, origin: string, pattern: string, texts: string[]): Promise<Set<string>> {
  const key = new Request(`${origin}/_ids_search/${await digest(`${pattern}\0${texts.join('\0')}`)}?s=1`);
  const kept = await caches.default.match(key);
  if (kept) return new Set(await kept.json() as string[]);
  const found = matchIds(await readTable(env, origin), pattern, texts);
  ctx.waitUntil(caches.default.put(key, Response.json(found, { headers: { 'cache-control': `public, max-age=${KEPT}` } })));
  return new Set(found);
}

/** The characters of the whole table a pattern finds, commonest block first, kept at the edge by the pattern;
 *  none where the table cannot be read, since a list has its other answers. */
export async function describedCharacters(env: Env, ctx: ExecutionContext | undefined, pattern: string): Promise<string[]> {
  const key = new Request(`${TABLE_ORIGIN}/_ids_search/all/${await digest(pattern)}?s=1`);
  try {
    const kept = await caches.default.match(key);
    if (kept) return await kept.json() as string[];
    const table = await readTable(env, TABLE_ORIGIN), chars: string[] = [];
    for (let at = table.indexOf('\n'); at >= 0; at = table.indexOf('\n', at + 1)) chars.push(String.fromCodePoint(table.codePointAt(at + 1)!));
    const tier = (char: string) => char >= '\u4E00' && char <= '\u9FFF' ? 0 : char >= '\u3400' && char <= '\u4DBF' ? 1 : 2;
    const found = matchIds(table, pattern, chars).sort((a, b) => tier(a) - tier(b) || a.codePointAt(0)! - b.codePointAt(0)!).slice(0, DESCRIBED_MOST);
    ctx?.waitUntil(caches.default.put(key, Response.json(found, { headers: { 'cache-control': `public, max-age=${KEPT}` } })));
    return found;
  } catch { return []; }
}
