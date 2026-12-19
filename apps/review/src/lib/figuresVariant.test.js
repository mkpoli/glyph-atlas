import { describe, expect, test } from 'bun:test'
import { compatibilityOf, figureInfo, glyphwikiName, isVariantSequence } from './figures.js'

describe('standardized variation sequences', () => {
  test('name their compatibility ideograph', () => {
    expect(compatibilityOf('既\uFE00')).toBe('\uFA42')
    expect(compatibilityOf('艹\uFE01')).toBe('\uFA5E')
    expect(compatibilityOf('勺\uFE01')).toBe('\u{2F828}')
    expect(compatibilityOf('勺\uFE02')).toBeNull()
    expect(compatibilityOf('交\u{E0104}')).toBeNull()
    expect(compatibilityOf('既')).toBeNull()
  })
  test('are variation sequences with GlyphWiki names', () => {
    expect(isVariantSequence('既\uFE00')).toBe(true)
    expect(isVariantSequence('交\u{E0104}')).toBe(true)
    expect(isVariantSequence('交')).toBe(false)
    expect(glyphwikiName('既\uFE00')).toBe('u65e2-ufe00')
  })
  test('report the compatibility ideograph without reading any font', async () => {
    const info = await figureInfo('既\uFE00')
    expect(info.compatibility).toBe('\uFA42')
    expect(info.glyphwikiSvg).toBe('https://glyphwiki.org/glyph/u65e2-ufe00.svg')
  })
})
