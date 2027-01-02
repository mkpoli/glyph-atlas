import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { cachedIdsMessages, idsLocale, loadIdsMessages } from '../src/lib/idsLocale.js'

describe('idsLocale', () => {
  test('maps every Glyph Atlas locale tag to its ids-input message catalogue', () => {
    expect(idsLocale('en')).toBe('en')
    expect(idsLocale('zh-Hant')).toBe('zh-Hant')
    expect(idsLocale('lzh')).toBe('zh-Hant')
    expect(idsLocale('zh-Hans')).toBe('zh-Hans')
    expect(idsLocale('ja')).toBe('ja')
    expect(idsLocale('ja-x-classical')).toBe('ja')
    expect(idsLocale('ko')).toBe('ko')
    expect(idsLocale('ko-Kore')).toBe('ko')
    expect(idsLocale('vi')).toBe('vi')
    expect(idsLocale('vi-Hani')).toBe('vi')
    expect(idsLocale('')).toBe('en')
    expect(idsLocale(undefined)).toBe('en')
    expect(idsLocale('fr')).toBe('en')
  })

  test('loads localized ids-input catalogues with full picker and palette keys', async () => {
    const zhHant = await loadIdsMessages('zh-Hant')
    expect(cachedIdsMessages('lzh')).toBe(zhHant)
    for (const key of [
      'ids.pick.find',
      'ids.pick.parts',
      'ids.pick.from',
      'ids.pick.templates',
      'parts.tab.components',
      'parts.tab.gongche',
      'parts.tab.tangut',
      'parts.tab.jurchen',
      'parts.tab.seal',
      'parts.tab.shuishu',
      'parts.tab.bopomofo',
      'parts.tab.marks',
      'parts.tab.alphabet',
      'parts.tab.hangul',
      'parts.tab.recent',
    ]) {
      expect(typeof zhHant[key]).toBe('string')
      expect(zhHant[key].length).toBeGreaterThan(0)
    }
    const ja = await loadIdsMessages('ja-x-classical')
    expect(ja['ids.pick.parts']).toBeTruthy()
    expect(ja['ids.pick.templates']).toBeTruthy()
  })
})

describe('IdsComposer and IdsParts reuse ids-input/svelte', () => {
  test('IdsComposer mounts ids-input/svelte IdsPicker and bridges take/put', () => {
    const src = readFileSync(new URL('../src/components/IdsComposer.svelte', import.meta.url), 'utf8')
    expect(src).toContain("from 'ids-input/svelte'")
    expect(src).toContain('<IdsPicker')
    expect(src).toContain('put(node, at = undefined)')
    expect(src).not.toContain("import IdsFrom from './IdsFrom.svelte'")
  })

  test('IdsParts wraps ids-input/svelte IdsParts with Glyph Atlas theme tokens', () => {
    const src = readFileSync(new URL('../src/components/IdsParts.svelte', import.meta.url), 'utf8')
    expect(src).toContain("from 'ids-input/svelte'")
    expect(src).toContain('<LibraryIdsParts')
    expect(src).toContain('--ids-accent: var(--accent)')
  })

  test('idsAdapter wires icon (inline currentColor Drawing) instead of fixed-ink img drawing', () => {
    const src = readFileSync(new URL('../src/lib/idsAdapter.js', import.meta.url), 'utf8')
    expect(src).toContain('icon: sequence => drawPartIcon(sequence)')
    expect(src).not.toContain('paintDrawing')
  })
})
