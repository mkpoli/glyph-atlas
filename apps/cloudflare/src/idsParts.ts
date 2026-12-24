// The characters that hold every part of a run (木口), wherever each stands: a component is opened into its own
// descriptions at any depth, a part asked for twice is to be held twice, and a radical's positional forms count as
// one. As in ids-input's parts search, a character does not hold itself, nor a component another of itself, and what
// ㇯ takes away is not held.
import { arity, units } from './idsOperators';

/** How many of each part asked for are held together, no more than are asked for. */
type Held = readonly number[];
const DEEPEST = 12;
/** What stands in a description and is no part of it: how two parts overlap ([1:-1]), and variation selectors. */
const NOTES = /\[[^\]]*\]|[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu;

/** Those of `keys`, each a character or a description, that hold `parts`. `read` gives a character's descriptions. */
export function holding(keys: Iterable<string>, parts: string[], read: (char: string) => string[] | undefined, forms: Map<string, string>): string[] {
  const fold = (part: string) => forms.get(part) ?? part;
  const wanted = [...new Set(parts.map(fold))], needs = wanted.map(part => parts.filter(other => fold(other) === part).length);
  const none: Held = needs.map(() => 0), nothing: Held[] = [none];
  const enough = (held: Held) => needs.every((need, n) => held[n] >= need);
  // Descriptions of one character that name different parts are kept apart: no one of them holds them all.
  const best = (all: Held[]) => all.filter((a, i) => !all.some((b, j) => i !== j && b.every((n, k) => n >= a[k]) && (j < i || b.some((n, k) => n > a[k]))));
  const add = (a: Held[], b: Held[]): Held[] => a === nothing ? b : b === nothing ? a
    : best(a.flatMap(x => b.map(y => x.map((n, k) => Math.min(needs[k], n + y[k])))));
  /** `all` with part `n` held `count` times. */
  const set = (all: Held[], n: number, count: number): Held[] => {
    const next = best(all.map(held => held.map((was, k) => k === n ? count : was)));
    return next.length === 1 && next[0].every(n => !n) ? nothing : next;
  };
  const kept = new Map<string, Held[]>(), path = new Set<string>();
  // Whether a character already being read was met again: what stands above it is then not read whole, and not kept.
  let cut = false;

  function inDescription(text: string): Held[] {
    const list = units(text.replace(NOTES, ''));
    let at = 0;
    const next = (counted: boolean): Held[] => {
      const unit = list[at++];
      if (unit === undefined) return nothing;
      const taken = arity(unit);
      if (!taken) return counted ? inPart(unit) : nothing;
      let held = nothing;
      for (let n = 0; n < taken; n++) held = add(held, next(counted && unit !== '㇯'));
      return held;
    };
    return next(true);
  }
  function inPart(part: string): Held[] {
    const held = inCharacter(part), n = wanted.indexOf(fold(part));
    return n < 0 ? held : set(held, n, 1);
  }
  function inCharacter(char: string): Held[] {
    const known = kept.get(char);
    if (known) return known;
    if (path.has(char) || path.size > DEEPEST) { cut = true; return nothing; }
    const before = cut;
    cut = false;
    path.add(char);
    const all = (read(char) ?? []).map(inDescription).filter(held => held !== nothing).flat();
    path.delete(char);
    let held = all.length ? best(all) : nothing;
    const own = wanted.indexOf(fold(char));
    if (own >= 0) held = set(held, own, 0);
    if (!cut || !path.size) kept.set(char, held);
    cut = before || (cut && path.size > 0);
    return held;
  }

  return [...keys].filter(key => (arity([...key][0] ?? '') ? inDescription(key) : inCharacter(key)).some(enough));
}
