// The stroke count of each ideograph, from Unihan's kTotalStrokes (`scripts/build_han_strokes.py`):
// runs of consecutive code points, one letter a code point, the letter's code less `offset` the count.
import table from '../../../data/vocab/han-strokes.json';

const runs = table.runs as unknown as [number, string][];
const offset = table.offset;

/** The strokes Unihan counts for one code point, or null where it gives none. */
export function strokesOfPoint(point: number): number | null {
  let low = 0, high = runs.length - 1;
  while (low <= high) {
    const mid = (low + high) >> 1, [start, text] = runs[mid];
    if (point < start) high = mid - 1;
    else if (point >= start + text.length) low = mid + 1;
    else { const n = text.charCodeAt(point - start) - offset; return n > 0 ? n : null; }
  }
  return null;
}

// Variation selectors choose a glyph of the character before them and add no stroke.
const selector = (point: number) => (point >= 0xfe00 && point <= 0xfe0f) || (point >= 0xe0100 && point <= 0xe01ef);

/** The strokes of a character's text: the sum over its ideographs, or null where one has no count. */
export function strokesOf(text: string): number | null {
  let sum = 0, any = false;
  for (const char of text) {
    const point = char.codePointAt(0)!;
    if (selector(point)) continue;
    const n = strokesOfPoint(point);
    if (n === null) return null;
    sum += n; any = true;
  }
  return any ? sum : null;
}
