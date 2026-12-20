// NFC composes a voiced kana, but it also maps each CJK compatibility ideograph to its unified twin,
// and the shape the compatibility ideograph stands for goes with it: in a description 艹 U+FA5E is
// the grass head split into 十十 (MJ030293), as 䕃 U+4543 U+E0103 (MJ004167) is written, and 艹 U+8279
// the joined one. `compose` applies NFC to the rest of a text and keeps those as written.
const COMPATIBILITY = /[豈-﫿\u{2F800}-\u{2FA1F}]/u;

/** `value` in NFC with its CJK compatibility ideographs kept as written. */
export function compose(value: string): string {
  let out = '', run = '';
  for (const c of value) { if (COMPATIBILITY.test(c)) { out += run.normalize('NFC') + c; run = '' } else run += c }
  return out + run.normalize('NFC');
}
