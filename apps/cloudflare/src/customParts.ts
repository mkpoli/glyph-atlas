// Parts no code point names, as `glyph_atlas.custom_parts` reads them: BabelStone's numbered parts
// (`{88}`, the top of 合), CHISE's entities (`&CDP-8BD0;`) and zi.tools' stroke chains (`#(-𠃌㇉)`),
// each written with the identifier ids-input gives the shape (`&X-00087;`), and a form holding one in
// its one spelling.
import { CUSTOM_PARTS, CUSTOM_PART_DRAWN, CUSTOM_PART_FOLDS, CUSTOM_PART_NAMES, CUSTOM_PART_RETIRED, CUSTOM_PART_SPELLING } from './customPartsData';
import { IDS_COMPONENT_FOLDS } from './idsFoldsData';
import { arity, isStrokeChain, strokeName, variationSpelling } from './idsOperators';
import { UCV_PART_NAMES } from './ucvPartsData';

const IN_USE = new Set(CUSTOM_PARTS);
const UCV_PARTS = new Set(Object.keys(UCV_PART_NAMES));
/** One part no code point names, in ids-input's grammar (src/core/custom.js): a number of up to four
 *  digits, an entity, a stroke chain. */
export const CUSTOM_PART = /\{[0-9]{1,4}\}|&[A-Za-z][A-Za-z0-9+_-]{0,45};|#\([^\s()[\]{}#&;]{1,126}\)/gu;
const IDENTIFIER = /^&(X-[0-9]{5});$/;
// A drawing in BabelStone Han PUA's private-use characters, which only that font draws.
const PRIVATE = /[-]/u;

/** The identifier a part's name, or an identifier itself, stands for (`{88}` and `&X-00087;` are
 *  `X-00087`); one merged into another answers that one, and an unknown or withdrawn one null. */
export function customPart(name: string): string | null {
  if (Object.hasOwn(CUSTOM_PART_NAMES, name)) return CUSTOM_PART_NAMES[name];
  if (UCV_PARTS.has(name)) return UCV_PART_NAMES[name];
  const key = IDENTIFIER.exec(name)?.[1];
  if (!key) return null;
  if (Object.hasOwn(CUSTOM_PART_RETIRED, key)) return CUSTOM_PART_RETIRED[key] || null;
  return IN_USE.has(key) ? key : null;
}

/** Whether `name` is a GlyphWiki reference an IRG UCV form names as a part. */
export const isUcvPart = (name: string) => UCV_PARTS.has(name);

/** `text` with every custom part token (`{n}`, `&CDP-…;`, `#(…)`) written as its `&X-NNNNN;`
 *  identifier (or its spelling when known only as a description), and a stroke chain that names a
 *  character as that character, without folding encoded subtrees. */
export const normaliseParts = (text: string) => text.replace(CUSTOM_PART, name => {
  const design = variationSpelling(name);
  if (design) return design;
  const key = customPart(name);
  return key ? (Object.hasOwn(CUSTOM_PART_SPELLING, key) ? CUSTOM_PART_SPELLING[key] : `&${key};`) : strokeName(name) ?? name;
});

/** `text` in its one spelling: every part no code point names written as its identifier, or a part
 *  ids-input knows only as a description of encoded characters as that description, and then every
 *  part of the text that draws one named part as that part (`⿱{88}龴` and `⿱⿵𠆢一龴` are
 *  `⿱&X-00087;龴`). One the table does not know, such as a stroke chain of one's own, stays as it
 *  was typed. */
export const spelt = (text: string) => folded(normaliseParts(text));

/** `text` with every part of it that draws one named part or curated lossless component written as
 *  that part; the whole text is never replaced, and a text that is no one description is left as it is. */
function folded(text: string): string {
  const parts = text.match(/&[A-Za-z][A-Za-z0-9+_-]{0,45};|#\([^\s()[\]{}#&;]{1,126}\)|[\s\S][\uFE00-\uFE0F\u{E0100}-\u{E01EF}]?/gu) ?? [];
  let at = 0;
  const read = (top: boolean): string | null => {
    const unit = parts[at++];
    if (unit === undefined) return null;
    const n = arity(unit);
    if (!n) return unit;
    let node = unit;
    for (let i = 0; i < n; i++) { const part = read(false); if (part === null) return null; node += part }
    if (top) return node;
    if (Object.hasOwn(IDS_COMPONENT_FOLDS, node)) return IDS_COMPONENT_FOLDS[node];
    return Object.hasOwn(CUSTOM_PART_FOLDS, node) ? `&${CUSTOM_PART_FOLDS[node]};` : node;
  };
  const out = read(true);
  return out !== null && at === parts.length ? out : text;
}

/** The parts of `text` no code point names that the table does not know, without the stroke chains the
 *  composer reads, which name themselves. */
export const unknownParts = (text: string) => [...text.matchAll(CUSTOM_PART)].map(found => found[0]).filter(name => !variationSpelling(name) && customPart(name) === null && !isStrokeChain(name));

/** `text` with each such part written as the first of its drawings that comes out in encoded characters only,
 *  or null where none does (BabelStone Han PUA's private-use glyph is none, nor is a drawing holding ？, the tables'
 *  mark for a part they cannot write); a drawing may name such a part. */
export function drawnWith(text: string, depth = 0): string | null {
  if (depth > 8) return null;
  let missing = false;
  const out = text.replace(CUSTOM_PART, name => {
    const key = customPart(name), draws = key && Object.hasOwn(CUSTOM_PART_DRAWN, key) ? CUSTOM_PART_DRAWN[key] : [];
    for (const draw of draws) {
      const written = PRIVATE.test(draw) || draw.includes('？') ? null : drawnWith(draw, depth + 1);
      if (written !== null) return written;
    }
    missing = true;
    return name;
  });
  return missing ? null : out;
}
