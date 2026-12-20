import { describe, expect, test } from 'bun:test'
import { cachedFigureSansDrawing, glyphwikiName, glyphwikiPageUrl, glyphwikiSvgUrl, regionalBlockHex, regionalKey, resolveFigureSansDrawing } from './figures.js'

describe('IVD regional font index helpers', () => {
  test('computes shard block hex and lookup keys for BMP and SIP code points', () => {
    expect(regionalBlockHex(0x6240)).toBe('18')
    expect(regionalKey(0x6240, 3)).toBe('6240:3')
    expect(regionalBlockHex(0x2000B)).toBe('80')
    expect(regionalKey(0x2000B, 0)).toBe('2000B:0')
  })
})

describe('GlyphWiki IVD helpers', () => {
  test('formats BMP and SIP IVD sequences into GlyphWiki names and URLs', () => {
    const bmp = '所\u{E0102}'
    expect(glyphwikiName(bmp)).toBe('u6240-ue0102')
    expect(glyphwikiSvgUrl(bmp)).toBe('https://glyphwiki.org/glyph/u6240-ue0102.svg')
    expect(glyphwikiPageUrl(bmp)).toBe('https://glyphwiki.org/wiki/u6240-ue0102')

    const sip = '\u{20000}\u{E0100}'
    expect(glyphwikiName(sip)).toBe('u20000-ue0100')
    expect(glyphwikiSvgUrl(sip)).toBe('https://glyphwiki.org/glyph/u20000-ue0100.svg')
  })

  test('returns empty strings for non-IVS inputs', () => {
    expect(glyphwikiName('所')).toBe('')
    expect(glyphwikiName('⿰戶斤')).toBe('')
    expect(glyphwikiSvgUrl('所')).toBe('')
    expect(glyphwikiPageUrl('')).toBe('')
  })
})

describe('resolveFigureSansDrawing', () => {
  test('rejects empty, non-IDS, and unknown-component descriptions without invoking composer', async () => {
    expect(cachedFigureSansDrawing('')).toBeNull()
    expect(cachedFigureSansDrawing('所')).toBeNull()
    expect(cachedFigureSansDrawing('⿰戶？')).toBeNull()
    expect(await resolveFigureSansDrawing('')).toBeNull()
    expect(await resolveFigureSansDrawing('所')).toBeNull()
    expect(await resolveFigureSansDrawing('⿰戶？')).toBeNull()
  })
})
