// Component recombination: split 2–3 Han characters into their top-level IDS operands and recombine
// them across characters in any arrangement. E.g. 搖木 splits into 搖, 木, 扌, 䍃 and recombines to
// find 榣 (⿰木䍃) and 𢪮 (⿰扌木).

/** Arrangements whose operands stand apart, so each operand is a part a reader can name. Overlaid
 * (⿻) and transformed (⿾⿿〾) shapes stay whole. */
const SPLIT = new Set('⿰⿱⿲⿳⿴⿵⿶⿷⿸⿹⿺⿼⿽㇯');
const ARITY: Record<string, number> = { '⿲': 3, '⿳': 3, '⿾': 1, '⿿': 1, '〾': 1 };
const OPERATORS = new Set('⿰⿱⿲⿳⿴⿵⿶⿷⿸⿹⿺⿻⿼⿽⿾⿿〾㇯');
const TOKEN = /\{\d+\}|&[^;]+;|[⿰-⿿㇯〾](?:\[[^\]]*\])?|./gsu;

export type RecombineElement = { text: string; from: number };

/** The operands of a description that puts them side by side or one around another, in written order. */
export function operandsOf(notation: string): string[] {
  const tokens = notation.match(TOKEN) ?? [];
  const operator = tokens[0];
  if (!operator || !SPLIT.has(operator)) return [];
  const operands: string[] = [];
  let at = 1;
  const read = () => {
    const start = at;
    let need = 1;
    while (need > 0 && at < tokens.length) {
      const token = tokens[at++];
      const head = token[0];
      need += OPERATORS.has(head) ? (ARITY[head] ?? 2) - 1 : -1;
    }
    return tokens.slice(start, at).join('');
  };
  for (let n = 0; n < (ARITY[operator] ?? 2); n++) operands.push(read());
  if (at !== tokens.length) return [];
  return operands;
}

/** The parts a description names at any nesting, each once. */
export const leavesOf = (notation: string): string[] =>
  [...new Set((notation.match(TOKEN) ?? []).filter(token => !OPERATORS.has(token[0])))];

/** An operand written out as a description of its own has no character to search by. */
const single = (operand: string) => [...operand].length === 1 && !OPERATORS.has(operand);

/**
 * Each character of the query, then the parts its descriptions split it into, marked with the
 * character they came from.
 */
export function elementsOf(chars: string[], notations: string[][]): { elements: RecombineElement[]; written: Set<string> } {
  const elements: RecombineElement[] = [];
  const seen = new Set<string>();
  const written = new Set<string>();
  const add = (text: string, from: number) => {
    if (seen.has(text)) return;
    seen.add(text);
    elements.push({ text, from });
  };
  chars.forEach((char, from) => add(char, from));
  chars.forEach((char, from) => {
    for (const notation of notations[from] ?? []) {
      const operands = operandsOf(notation);
      for (const operand of operands) if (single(operand) && operand !== char) add(operand, from);
      for (let at = 0; at + 1 < operands.length; at++) written.add(operands[at] + operands[at + 1]);
      written.add(operands.join(''));
    }
  });
  for (let at = 0; at + 1 < chars.length; at++) written.add(chars[at] + chars[at + 1]);
  written.add(chars.join(''));
  return { elements, written };
}

/**
 * Every ordered pair of elements that mixes characters, or puts one character's parts in an order
 * none of its descriptions uses, and every ordered triple that mixes characters. A character is not
 * combined with its own parts.
 */
export function recombinations(elements: RecombineElement[], written: Set<string>, chars: string[], size: 2 | 3 = 2): string[][] {
  const out: string[][] = [];
  const extend = (picked: RecombineElement[]) => {
    if (picked.length === size) {
      if (written.has(picked.map(element => element.text).join(''))) return;
      if (size > 2 && new Set(picked.map(element => element.from)).size < 2) return;
      out.push(picked.map(element => element.text));
      return;
    }
    for (const next of elements) {
      if (picked.includes(next)) continue;
      if (picked.some(element => element.from === next.from && (chars.includes(element.text) || chars.includes(next.text)))) continue;
      extend([...picked, next]);
    }
  };
  extend([]);
  return out;
}

/** The unordered pairs of elements from different characters, for finding characters that hold both within two levels. */
export function crossPairs(elements: RecombineElement[]): [string, string][] {
  const out: [string, string][] = [];
  elements.forEach((a, at) => {
    for (const b of elements.slice(at + 1)) if (a.from !== b.from) out.push([a.text, b.text]);
  });
  return out;
}
