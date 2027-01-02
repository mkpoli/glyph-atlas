// BabelStone's description operators, as `glyph_atlas.han_components` reads them: each takes its own
// number of descriptions.
import strokeNames from '../../../data/vocab/stroke-names.json';
import spellings from '../../../data/vocab/yao-spellings.json';
export const yaoSpelling = (text: string): string | undefined => Object.hasOwn(spellings, text) ? spellings[text as keyof typeof spellings] : undefined;
export const YOU_HOOKED = '#(-㇝x1㇇)';
const YOU_SPELLINGS: Record<string, string> = { '#(-㇝x1㇇)': YOU_HOOKED, '#(㇝㇇^,0x1)': YOU_HOOKED };
export const youSpelling = (text: string): string | undefined => Object.hasOwn(YOU_SPELLINGS, text) ? YOU_SPELLINGS[text] : undefined;
const SHI_SPELLINGS: Record<string, string> = {
  '&VR-793B-01;': '&VR-793B-01;',
  '&VR-793B-02;': '&VR-793B-02;',
  '&VR-793B-03;': '&VR-793B-03;',
  '&VR-8864-01;': '&VR-8864-01;',
  '&VR-8864-02;': '&VR-8864-02;',
  '&VR-8864-03;': '&VR-8864-03;',
};
export const shiSpelling = (text: string): string | undefined => Object.hasOwn(SHI_SPELLINGS, text) ? SHI_SPELLINGS[text] : undefined;
const SILK_SPELLINGS: Record<string, string> = {
  '&VR-7CF9-01;': '&VR-7CF9-01;',
  '&VR-7CF9-02;': '&VR-7CF9-02;',
  '&VR-7CF9-03;': '&VR-7CF9-03;',
};
export const silkSpelling = (text: string): string | undefined => Object.hasOwn(SILK_SPELLINGS, text) ? SILK_SPELLINGS[text] : undefined;
// The hooked 夊 and 文, and 告 with its stem on the bar, clear of 口 or joined to it.
const FORM_SPELLINGS = new Set(['&VR-5902-02;', '&VR-5902-06;', '&VR-544A-01;', '&VR-544A-02;', '&VR-544A-03;']);
export const formSpelling = (text: string): string | undefined => FORM_SPELLINGS.has(text) ? text : undefined;
export const variationSpelling = (text: string): string | undefined =>
  yaoSpelling(text) ?? youSpelling(text) ?? shiSpelling(text) ?? silkSpelling(text) ?? formSpelling(text);
const STROKE_NAMES: Record<string, string> = strokeNames;
/** The character a stroke chain names (`#(HS)` is 𠃍, `#(-丨𠃍-一z)` 口), as `glyph_atlas.custom_parts` reads
 *  it. A quarter circle (`#(Qa)`, ◝) is no component by itself, so its chain names none. */
export const strokeName = (text: string): string | undefined => {
  const name = text.startsWith('#(') ? text.slice(2, -1) : '';
  return !name.startsWith('Q') && Object.hasOwn(STROKE_NAMES, name) ? STROKE_NAMES[name] : undefined;
};
const LETTERS = Object.keys(STROKE_NAMES).filter(name => /^[A-Za-z]+$/.test(name)).sort((a, b) => b.length - a.length).join('|');
/** Whether `text` is a stroke chain the composer reads, as `glyph_atlas.custom_parts` does: strokes by
 *  their character or in letters (the longest name that fits, never a shorter one), each after `-`
 *  where it is written backwards, and before `x1` or `b` where it crosses or touches another, with `z`
 *  at the end of a closed one (`#(-◟-◞◜◝-◟-◞)`, a wave). */
const READABLE_CHAIN = new RegExp(String.raw`^#\((?:-?(?:[一丨丿乀丶乁乙乚乛亅𠃊𠃋𠃌𠃍𠃑𠄌𠄎⺄㇀-㇂㇄-㇚㇜-㇢◜-◟]|(?=(${LETTERS}))\1)(?:x[0-9]+|b)?)+z?\)$`, 'u');
export const isStrokeChain = (text: string) => READABLE_CHAIN.test(text);
// The editor and the Worker accept these spellings in the same positions.
export const TIAN_ALIAS = '&GW-u5929-g;';
export const isTianComponent = (text: string) => text === '天' || text === '天\u{E0100}' || text === TIAN_ALIAS;
const BINARY = new Set([...'⿰⿱⿴⿵⿶⿷⿸⿹⿺⿻⿼⿽㇯']), TERNARY = new Set([...'⿲⿳']), UNARY = new Set([...'⿾⿿〾']);
/** How many descriptions `c` takes, 0 for anything that is no operator. */
export const arity = (c: string) => {
  const head = c ? [...c][0] : '';
  return BINARY.has(head) ? 2 : TERNARY.has(head) ? 3 : UNARY.has(head) ? 1 : 0;
};
/** A description's units: each part no code point names, written as its identifier (`&X-00087;`),
 *  each operator with its optional bracket note (`⿿[90]`, `⿻[1:]`), and each other code point. */
export const units = (value: string) => value.match(/&[A-Za-z][A-Za-z0-9+_-]{0,45};|\{[0-9]{1,4}\}|#\([^\s()[\]{}#&;]{1,126}\)|[⿰-⿿㇯〾](?:\[[^\]]*\])?|[\s\S]/gu) ?? [];
