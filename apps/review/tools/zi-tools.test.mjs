import { describe, expect, test } from 'bun:test'
import { DRAWN } from '../../cloudflare/src/drawnFormsData.ts'
import { ziToolsTarget, ziToolsUrl } from '../src/lib/ziTools.js'

describe('ziToolsUrl', () => {
  test('links single characters across CJK, kana, Hangul, alphabets, digits, and symbols', () => {
    expect(ziToolsUrl('懸')).toBe('https://zi.tools/zi/%E6%87%B8')
    expect(ziToolsUrl('𪜈')).toBe('https://zi.tools/zi/%F0%AA%9C%88')
    expect(ziToolsUrl('あ')).toBe('https://zi.tools/zi/%E3%81%82')
    expect(ziToolsUrl('한')).toBe('https://zi.tools/zi/%ED%95%9C')
    expect(ziToolsUrl('A')).toBe('https://zi.tools/zi/A')
    expect(ziToolsUrl('α')).toBe('https://zi.tools/zi/%CE%B1')
    expect(ziToolsUrl('※')).toBe('https://zi.tools/zi/%E2%80%BB')
    expect(ziToolsUrl('々')).toBe('https://zi.tools/zi/%E3%80%85')
  })

  test('links multi-codepoint sequences such as IVS and combining marks', () => {
    expect(ziToolsUrl('字\u{E0101}')).toBe('https://zi.tools/zi/%E5%AD%97%F3%A0%84%81')
    expect(ziToolsUrl('か\u3099')).toBe('https://zi.tools/zi/%E3%81%8B%E3%82%99')
  })

  test('routes IDS descriptions to the IDS search endpoint', () => {
    expect(ziToolsUrl('⿱縣心')).toBe('https://zi.tools/?secondary=ids&seq=%E2%BF%B1%E7%B8%A3%E5%BF%83')
    expect(ziToolsUrl('⿰人縣')).toBe('https://zi.tools/?secondary=ids&seq=%E2%BF%B0%E4%BA%BA%E7%B8%A3')
    expect(ziToolsUrl('⿰木？')).toBe('https://zi.tools/?secondary=ids&seq=%E2%BF%B0%E6%9C%A8%EF%BC%9F')
  })

  test('leaves variation selectors out of a description', () => {
    expect(ziToolsUrl('⿰火⿱羽\u{E0100}隹')).toBe(ziToolsUrl('⿰火⿱羽隹'))
    expect(ziToolsUrl('⿰木\uFE00心')).toBe(ziToolsUrl('⿰木心'))
  })

  test('skips empty values and site-internal drawn PUA forms', () => {
    expect(ziToolsTarget('')).toBe('')
    expect(ziToolsTarget('   ')).toBe('')
    expect(ziToolsUrl(null)).toBe('')
    const [sampleDrawn] = Object.keys(DRAWN)
    if (sampleDrawn) expect(ziToolsUrl(sampleDrawn)).toBe('')
  })
})
