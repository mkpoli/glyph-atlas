// The characters and descriptions an IDS pattern (`idsPattern.ts`) finds, by ids-input's whole-character
// structural search: the pattern is the arrangement of the character itself, a component is opened into its own
// description where the pattern goes deeper, and a radical's positional forms count as one. The search and its
// table are written by scripts/build_ids_search.mjs; the table is a static file, read when a pattern is
// asked for that the edge does not hold, and not kept in the isolate.
import { createStructuralSearch } from './idsStructural.generated.js';
import { Problem } from './busy';
import { babelstoneParts } from './structureCanon';
import { arity } from './idsOperators';
import { digest } from './representation';

export type IdsTable = { forms: Record<string, string>; ids: string };
const SELECTORS = /[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu;
const KEPT = 86400;
/** How many texts a slice of the search holds. */
const SLICE = 10000;

/** Those of `texts` the pattern finds. A text that is itself a description is matched as it is written. */
export function matchIds(table: IdsTable, pattern: string, texts: Iterable<string>): string[] {
  const known = new Map<string, string>();
  for (const line of table.ids.split('\n')) {
    const tab = line.indexOf('\t');
    known.set(line.slice(0, tab), line.slice(tab + 1));
  }
  // Only the site's own texts are tried; what they are built from is looked up in the whole table.
  const named = new Map<string, string[]>();
  for (const text of texts) {
    const bare = text.replace(SELECTORS, ''), key = arity([...bare][0] ?? '') ? babelstoneParts(bare) : bare;
    if (!arity([...key][0] ?? '') && !known.has(key)) continue;
    const held = named.get(key);
    if (held) held.push(text); else named.set(key, [text]);
  }
  const forms = new Map(Object.entries(table.forms)), query = babelstoneParts(pattern), keys = [...named.keys()];
  // The search keeps every description it reads as a tree, so the texts are tried a slice at a time, each
  // slice's trees let go before the next. A search that finds nothing tries the pattern's parts grouped
  // otherwise (⿲ as ⿰⿰); that is for the whole of the texts to call for, so each slice holds the pattern itself,
  // filled in, until none has found anything.
  const filled = query.replace(/[⬚A-Z]/gu, '一');
  // The arrangement a pattern starts with is the character's own, unless a subtraction in it stands for another.
  const first = [...query][0], likely = query.includes('㇯') ? keys
    : keys.filter(key => arity([...key][0] ?? '') ? key.startsWith(first) : known.get(key)!.split('\t').some(text => text.startsWith(first)));
  const over = (keys: string[], own: string | null) => {
    const found: string[] = [];
    for (let at = 0; at < keys.length; at += SLICE) {
      const slice = keys.slice(at, at + SLICE);
      if (own !== null) slice.push(own);
      const result = createStructuralSearch({
        get: key => known.get(key)?.split('\t') ?? (arity([...key][0] ?? '') ? [key] : undefined),
        keys: () => slice,
      }, { forms }).search(query, { limit: Infinity });
      if (result.problem) throw new Problem(422, 'Invalid IDS pattern.');
      for (const hit of result.hits) if (hit.char !== own || named.has(hit.char)) found.push(hit.char);
    }
    return [...new Set(found)];
  };
  const found = over(likely, filled);
  return (found.length ? found : over(keys, null)).flatMap(key => named.get(key) ?? []);
}

async function readTable(env: Env, origin: string): Promise<IdsTable> {
  const file = await env.ASSETS.fetch(new Request(`${origin}/data/ids-search.json.gz`));
  if (!file.ok || !file.body) throw new Problem(503, 'The IDS search is not available.');
  return new Response(file.body.pipeThrough(new DecompressionStream('gzip'))).json();
}

/** `matchIds` over the texts a publication counts, kept at the edge by pattern and texts. */
export async function idsMatches(env: Env, ctx: ExecutionContext, origin: string, pattern: string, texts: string[], pub: string): Promise<Set<string>> {
  const key = new Request(`${origin}/_ids_search/${await digest(`${pattern}\0${pub}\0${texts.length}`)}?s=1`);
  const kept = await caches.default.match(key);
  if (kept) return new Set(await kept.json() as string[]);
  const found = matchIds(await readTable(env, origin), pattern, texts);
  ctx.waitUntil(caches.default.put(key, Response.json(found, { headers: { 'cache-control': `public, max-age=${KEPT}` } })));
  return new Set(found);
}
