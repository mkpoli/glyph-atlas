import { describe, expect, mock, test } from 'bun:test'

mock.module('./i18n.svelte.js', () => ({ t: key => key }))

const {
  COMPARE_PRESETS,
  compareAddress,
  compareOptions,
  compareRelation,
  formatTargetParam,
  mergedCrops,
  parseTargetParam,
  styleBreakdown,
  suggestCounterparts,
  totalCropCount,
} = await import('./compare.js')

describe('target serialization & compareAddress/compareOptions', () => {
  test('omits empty params for bare /compare', () => {
    expect(compareAddress()).toBe('/compare')
    expect(compareAddress(null, null, { style: '', order: '' })).toBe('/compare')
  })

  test('round-trips form, grapheme, structure, and described targets', () => {
    const targets = [
      { kind: 'form', codePoint: 'U+4EEE' },
      { kind: 'grapheme', codePoint: 'U+5047' },
      { kind: 'structure', id: 'st:abc123', grapheme: 'U+4EEE' },
      { kind: 'structure', id: 'st:only' },
      { kind: 'described', id: 'fm:xyz', grapheme: 'U+4EEE' },
    ]
    for (const target of targets) {
      expect(parseTargetParam(formatTargetParam(target))).toEqual(target)
    }
  })

  test('round-trips cross-layer URL and supports legacy scope=grapheme', () => {
    const url = compareAddress(
      { kind: 'grapheme', codePoint: 'U+4EEE' },
      { kind: 'structure', id: 'st:123', grapheme: 'U+4EEE' },
      { style: 'cursive', order: 'year' },
    )
    const parsed = compareOptions(new URLSearchParams(url.split('?')[1]))
    expect(parsed).toEqual({
      a: { kind: 'grapheme', codePoint: 'U+4EEE' },
      b: { kind: 'structure', id: 'st:123', grapheme: 'U+4EEE' },
      style: 'cursive',
      order: 'year',
    })

    const legacy = compareOptions(new URLSearchParams('a=U%2B4EEE&b=U%2B5047&scope=grapheme'))
    expect(legacy).toEqual({
      a: { kind: 'grapheme', codePoint: 'U+4EEE' },
      b: { kind: 'grapheme', codePoint: 'U+5047' },
      style: '',
      order: '',
    })
  })
})

describe('compareRelation', () => {
  test('identifies same target, same grapheme, same structure, variant, jibo, and distinct across layers', () => {
    const kariCard = { char: '仮', code_point: 'U+4EEE', grapheme: { char: '仮', code_point: 'U+4EEE' } }
    const kariTradCard = { char: '假', code_point: 'U+5047', grapheme: { char: '仮', code_point: 'U+4EEE' } }
    const otherCard = { char: '山', code_point: 'U+5C71', grapheme: { char: '山', code_point: 'U+5C71' } }
    const aKanaCard = { char: 'あ', code_point: 'U+3042', jibo: [{ char: '安', code_point: 'U+5B89' }] }
    const anHanCard = { char: '安', code_point: 'U+5B89' }

    const sFormA = { target: { kind: 'form', codePoint: 'U+4EEE' }, card: kariCard }
    const sFormB = { target: { kind: 'form', codePoint: 'U+5047' }, card: kariTradCard }
    const sGraphemeA = { target: { kind: 'grapheme', codePoint: 'U+4EEE' }, card: kariCard }
    const sStruct1 = { target: { kind: 'structure', id: 'st:1', grapheme: 'U+4EEE' }, card: kariCard }
    const sStruct2 = { target: { kind: 'structure', id: 'st:2', grapheme: 'U+4EEE' }, card: kariCard }
    const sOther = { target: { kind: 'form', codePoint: 'U+5C71' }, card: otherCard }
    const sKana = { target: { kind: 'form', codePoint: 'U+3042' }, card: aKanaCard }
    const sHan = { target: { kind: 'form', codePoint: 'U+5B89' }, card: anHanCard }

    expect(compareRelation(sFormA, null)).toBeNull()
    expect(compareRelation(sFormA, sFormA)).toBe('same-target')
    expect(compareRelation(sFormA, sFormB)).toBe('same-grapheme')
    expect(compareRelation(sGraphemeA, sFormB)).toBe('same-grapheme')
    expect(compareRelation(sStruct1, sStruct2)).toBe('same-grapheme')
    expect(compareRelation(sStruct1, sFormA)).toBe('same-grapheme')
    expect(compareRelation(sKana, sHan)).toBe('jibo')
    expect(compareRelation(sFormA, sOther)).toBe('distinct')
  })
})

describe('suggestCounterparts', () => {
  test('suggests structures, grapheme members, whole grapheme, and variants without duplicates', () => {
    const side = {
      target: { kind: 'form', codePoint: 'U+4EEE' },
      structures: [{ id: 'st:1', label: '⿰亻反' }],
      card: {
        char: '仮',
        code_point: 'U+4EEE',
        grapheme: {
          char: '仮',
          code_point: 'U+4EEE',
          members: [
            { char: '仮', code_point: 'U+4EEE', count: 50 },
            { char: '假', code_point: 'U+5047', count: 25 },
          ],
        },
        variants: { items: [{ char: '暇', code_point: 'U+6687' }] },
      },
    }
    const suggestions = suggestCounterparts(side)
    expect(suggestions[0]).toEqual({
      target: { kind: 'structure', id: 'st:1', grapheme: 'U+4EEE' },
      label: '⿰亻反',
      meta: 'structure',
    })
    expect(suggestions[1]).toEqual({
      target: { kind: 'form', codePoint: 'U+5047' },
      label: '假',
      meta: 'U+5047',
    })
    expect(suggestions[2]).toEqual({
      target: { kind: 'grapheme', codePoint: 'U+4EEE' },
      label: '仮',
      meta: 'grapheme',
    })
    expect(suggestions[3]).toEqual({
      target: { kind: 'form', codePoint: 'U+6687' },
      label: '暇',
      meta: 'U+6687',
    })
  })
})

describe('mergedCrops, totalCropCount & styleBreakdown', () => {
  test('deduplicates crops and computes style proportions', () => {
    const gallery = {
      local: [{ id: 'c1' }, { id: 'c2' }],
      corpus: [{ id: 'c2' }, { id: 'c3' }],
      total: 10,
      corpusTotal: 5,
      localStyles: { regular: 6, cursive: 4 },
      corpusStyles: { regular: 2, seal: 3 },
    }
    expect(mergedCrops(gallery).map(c => c.id)).toEqual(['c1', 'c2', 'c3'])
    expect(totalCropCount(gallery)).toBe(15)
    const breakdown = styleBreakdown(gallery)
    expect(breakdown.total).toBe(15)
    expect(breakdown.entries.find(e => e.style === 'regular')?.count).toBe(8)
    expect(COMPARE_PRESETS.length).toBeGreaterThan(0)
  })
})
