// What stands for a grapheme (字種) where the site names one: its 旧字体, its head, its most frequent
// attested member shapes (supplemented up to 3 display characters), and its 简体字, each once
// (圖図图, 國国圀, 殺𢁛杀, は𛂞𛂦); else its head. The label is for showing alone: the grapheme's key,
// address, place in a list and search are its head's. The tables are scripts/build_grapheme_labels.py's.
import LABELS from './graphemeLabels.json';
import SIMPLIFIED from './graphemeLabelSimplified.json';

const SIMPLIFIED_SET = new Set(SIMPLIFIED);

/** Split a grapheme label into display units, keeping any ideographic variation selector with its base. */
export function labelClusters(text: string): string[] {
  const out: string[] = [];
  for (const c of text) {
    const cp = c.codePointAt(0)!;
    if (out.length && cp >= 0xE0100 && cp <= 0xE01EF) out[out.length - 1] += c;
    else out.push(c);
  }
  return out;
}

/** The label of the grapheme headed by `char`; a character that heads no such grapheme is its own. */
export const graphemeLabel = (char: string): string => Object.hasOwn(LABELS, char) ? (LABELS as Record<string, string>)[char] : char;

const isPrivateUse = (cluster: string): boolean => {
  const cp = cluster.codePointAt(0);
  return cp !== undefined && ((cp >= 0xE000 && cp <= 0xF8FF) || cp >= 0xF0000);
};

/** Portable grapheme label for external citations and page titles, omitting site-specific PUA drawn forms. */
export const portableGraphemeLabel = (char: string): string =>
  labelClusters(graphemeLabel(char)).filter(cluster => !isPrivateUse(cluster)).join('') || char;

const HEAD_BY_FORM = new Map<string, string>();
for (const [head, label] of Object.entries(LABELS as Record<string, string>)) {
  for (const form of labelClusters(label)) HEAD_BY_FORM.set(form, head);
}
/** The grapheme head of `char` where the label table knows it (總 → 総, 总 → 総), else `char`. */
export const knownGraphemeHead = (char: string): string => HEAD_BY_FORM.get(char) ?? char;
/** The label as it is set: the 简体字 that ends it apart, for a glyph drawn the Chinese way, from the
 *  旧字体, the head, and any supplemented member shapes drawn the Japanese way as every character of the site is. */
export function labelParts(char: string): { text: string; simplified: string } {
  if (!Object.hasOwn(LABELS, char)) return { text: char, simplified: '' };
  const chars = labelClusters(graphemeLabel(char));
  const last = chars.at(-1)!;
  const simplified = chars.length > 1 && last !== char && SIMPLIFIED_SET.has(last) ? chars.pop()! : '';
  return { text: chars.join(''), simplified };
}
/** How many characters the label is, by which a place of fixed size draws them: 1, 2 or 3. */
export const labelSize = (char: string): number => labelClusters(graphemeLabel(char)).length;
