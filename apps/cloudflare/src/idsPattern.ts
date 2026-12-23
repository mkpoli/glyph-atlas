// An IDS pattern: a description some of whose parts are left open, read alike by the browser and the
// Worker. ⬚ is any part, and so are ？ and an operand the text ends before (⿰衤); a letter A–Z is any
// part too, the same one wherever the letter stands again (⿰XX is 林, 朋 and the like).
import { arity, units } from './idsOperators';

export const OPEN_SLOT = '⬚';
/** The longest pattern, in units: the longest description. */
export const PATTERN_LONGEST = 64;
const OPEN = new Set(['⬚', '＋', '□', '？', '?', '＿', '_', '*', '＊']);
const LETTER = /^[A-Za-zＡ-Ｚａ-ｚ]$/u;
const PART = /^(?:[\p{Script=Han}\u{2E80}-\u{2FDF}\u{31C0}-\u{31E5}\p{Script=Hiragana}\p{Script=Katakana}\p{Script=Hangul}\p{Script=Tangut}\p{Co}\u{20000}-\u{3FFFD}]|&[^;]+;|\{\d{1,4}\})$/u;
const SELECTOR = /[\uFE00-\uFE0F\u{E0100}-\u{E01EF}]/gu;

const read = (text: string): string[] => units(text.replace(/\s/gu, '').replace(SELECTOR, ''))
  .map(unit => OPEN.has(unit) ? OPEN_SLOT : LETTER.test(unit) ? unit.normalize('NFKC').toUpperCase() : unit);

/** `text` as a whole pattern, its open parts written ⬚, or null where it is none: it does not start with an
 *  operator, names something that is no part, or holds more than its operators take. */
export function idsPattern(text: string): string | null {
  const parts = read(text);
  if (!parts.length || !arity(parts[0])) return null;
  let wanted = 1;
  for (const part of parts) {
    if (!wanted) return null;
    const n = arity(part);
    if (!n && part !== OPEN_SLOT && !/^[A-Z]$/.test(part) && !PART.test(part)) return null;
    wanted += n - 1;
  }
  const whole = parts.join('') + OPEN_SLOT.repeat(wanted);
  return units(whole).length > PATTERN_LONGEST ? null : whole;
}

/** Whether `text` is a pattern with a part left open, which no one character's description is. */
export const isOpenPattern = (text: string): boolean => /[A-Z⬚]/u.test(idsPattern(text)?.replace(/&[^;]+;/g, '') ?? '');

/** Whether a pattern asks for anything besides its arrangement: a part it names, or a letter used twice. */
export function narrows(pattern: string): boolean {
  const parts = units(pattern).filter(part => !arity(part) && part !== OPEN_SLOT);
  return parts.some(part => !/^[A-Z]$/.test(part)) || new Set(parts).size < parts.length;
}
