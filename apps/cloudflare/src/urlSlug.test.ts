import { describe, expect, it } from 'bun:test';
import { canonicalRedirectPath, decodeGlyphSlug, glyphSlug, glyphSlugRaw, isIvsText, slugFromCodePoint } from './urlSlug';

describe('urlSlug', () => {
  it('encodes literal NFC text and keeps variation selectors, PUA, compatibility, and lone ASCII as U+XXXX', () => {
    expect(glyphSlugRaw('假')).toBe('假');
    expect(glyphSlug('假')).toBe('%E5%81%87');
    expect(glyphSlugRaw('か\u309A')).toBe('か\u309A');
    expect(glyphSlugRaw('說\u{E0102}')).toBe('說U+E0102');
    expect(glyphSlug('說\u{E0102}')).toBe('%E8%AA%AAU+E0102');
    expect(glyphSlugRaw('⿰月兊')).toBe('⿰月兊');
    expect(glyphSlugRaw('\u{F0000}')).toBe('U+F0000');
    expect(glyphSlug('\u{F0000}')).toBe('U+F0000');
    expect(glyphSlugRaw('\uF96F')).toBe('U+F96F');
    expect(glyphSlugRaw('A')).toBe('U+0041');
    expect(glyphSlugRaw('\u309A')).toBe('U+309A');
    expect(slugFromCodePoint('U+5047')).toBe('%E5%81%87');
    expect(slugFromCodePoint('U+304B U+309A')).toBe('%E3%81%8B%E3%82%9A');
  });

  it('decodes text, inline U+XXXX, and legacy U+XXXX slugs while rejecting opaque IDs and out-of-range points', () => {
    expect(decodeGlyphSlug('假')).toMatchObject({ text: '假', codePoint: 'U+5047', raw: '假', wasLegacyCodePoint: false });
    expect(decodeGlyphSlug('%E5%81%87')).toMatchObject({ text: '假', codePoint: 'U+5047', isCanonical: true });
    expect(decodeGlyphSlug('U+5047')).toMatchObject({ text: '假', codePoint: 'U+5047', wasLegacyCodePoint: true });
    expect(decodeGlyphSlug('U+304B-U+309A')).toMatchObject({ text: 'か\u309A', codePoint: 'U+304B U+309A', wasLegacyCodePoint: true });
    expect(decodeGlyphSlug('說U+E0102')).toMatchObject({ text: '說\u{E0102}', raw: '說U+E0102', isCanonical: true });
    expect(decodeGlyphSlug('U+F0000')).toMatchObject({ text: '\u{F0000}', raw: 'U+F0000', wasLegacyCodePoint: false, isCanonical: true });
    expect(decodeGlyphSlug('U+F96F')).toMatchObject({ text: '\uF96F', raw: 'U+F96F', wasLegacyCodePoint: false, isCanonical: true });
    expect(decodeGlyphSlug('fm:cb6bc120279b26df0f57e22e98c43fae')).toBeNull();
    expect(decodeGlyphSlug('st:abc')).toBeNull();
    expect(decodeGlyphSlug('U+110000')).toBeNull();
    expect(decodeGlyphSlug('U+D800')).toBeNull();
    expect(decodeGlyphSlug('字U+DFFF')).toBeNull();
    expect(canonicalRedirectPath('/form/U+D800')).toBeNull();
    expect(isIvsText('說\u{E0102}')).toBe(true);
    expect(isIvsText('說')).toBe(false);
  });

  it('computes 301 redirects for legacy /character and U+ paths without redirect loops', () => {
    expect(canonicalRedirectPath('/character/U+5047')).toBe('/form/%E5%81%87');
    expect(canonicalRedirectPath('/character/U+F96F')).toBe('/form/U+F96F');
    expect(canonicalRedirectPath('/grapheme/U+5047')).toBe('/grapheme/%E5%81%87');
    expect(canonicalRedirectPath('/grapheme/%E5%81%87')).toBeNull();
    expect(canonicalRedirectPath('/form/U+5047')).toBe('/form/%E5%81%87');
    expect(canonicalRedirectPath('/form/%E5%81%87')).toBeNull();
    expect(canonicalRedirectPath('/form/U+F0000')).toBeNull();
    expect(canonicalRedirectPath('/form/U%2BF0000')).toBe('/form/U+F0000');
    expect(canonicalRedirectPath('/form/%E8%AA%AA%F3%A0%84%82')).toBe('/form/%E8%AA%AAU+E0102');
    expect(canonicalRedirectPath('/form/%E8%AA%AAU+E0102')).toBeNull();
    expect(canonicalRedirectPath('/chronology/U+5047')).toBe('/chronology/%E5%81%87');
    expect(canonicalRedirectPath('/review/U+5047')).toBe('/review/%E5%81%87');
    expect(canonicalRedirectPath('/forms/U+5047')).toBe('/forms/%E5%81%87');
    expect(canonicalRedirectPath('/form/fm%3Aabc')).toBeNull();
  });
});
