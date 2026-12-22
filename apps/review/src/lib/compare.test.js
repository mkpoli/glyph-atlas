import { describe, expect, mock, test } from 'bun:test'

mock.module('./i18n.svelte.js', () => ({ t: key => key }))

const {
  COMPARE_PRESETS,
  compareAddress,
  compareOptions,
  compareRelation,
  mergedCrops,
  styleBreakdown,
  suggestCounterparts,
  totalCropCount,
} = await import('./compare.js')

describe('compareAddress & compareOptions', () => {
  test('omits empty params for bare /compare', () => {
    expect(compareAddress()).toBe('/compare')
    expect(compareAddress('', '', { scope: '', style: '', order: '' })).toBe('/compare')
  })

  test('round-trips two characters and shared filters', () => {
    const url = compareAddress('U+4EEE', 'U+5047', { scope: 'grapheme', style: 'cursive', order: 'year' })
    expect(url).toBe('/compare?a=%E4%BB%AE&b=%E5%81%87&scope=grapheme&style=cursive&order=year')
    const parsed = compareOptions(new URLSearchParams(url.split('?')[1]))
    expect(parsed).toEqual({
      a: 'U+4EEE',
      b: 'U+5047',
      scope: 'grapheme',
      style: 'cursive',
      order: 'year',
    })
  })

  test('accepts legacy U+XXXX slugs and ignores invalid options', () => {
    const parsed = compareOptions(new URLSearchParams('a=U%2B4EEE&b=U%2B5047&scope=bogus&order=random'))
    expect(parsed).toEqual({
      a: 'U+4EEE',
      b: 'U+5047',
      scope: '',
      style: '',
      order: '',
    })
  })
})

describe('compareRelation', () => {
  test('identifies same form, same grapheme, variant, jibo, derived, and distinct', () => {
    const kari = { char: '仮', code_point: 'U+4EEE', grapheme: { char: '仮', code_point: 'U+4EEE' } }
    const kariTrad = { char: '假', code_point: 'U+5047', grapheme: { char: '仮', code_point: 'U+4EEE' } }
    const other = { char: '山', code_point: 'U+5C71', grapheme: { char: '山', code_point: 'U+5C71' } }
    const variantOfOther = { char: '仙', code_point: 'U+4ED9', variants: { items: [{ code_point: 'U+5C71' }] } }
    const aKana = { char: 'あ', code_point: 'U+3042', jibo: [{ char: '安', code_point: 'U+5B89' }] }
    const anHan = { char: '安', code_point: 'U+5B89' }

    expect(compareRelation(kari, null)).toBeNull()
    expect(compareRelation(kari, kari)).toBe('same-form')
    expect(compareRelation(kari, kariTrad)).toBe('same-grapheme')
    expect(compareRelation(variantOfOther, other)).toBe('variant')
    expect(compareRelation(aKana, anHan)).toBe('jibo')
    expect(compareRelation(kari, other)).toBe('distinct')
  })
})

describe('suggestCounterparts', () => {
  test('orders grapheme members by count then variants and jibo without duplicates', () => {
    const card = {
      char: '仮',
      code_point: 'U+4EEE',
      grapheme: {
        char: '仮',
        code_point: 'U+4EEE',
        members: [
          { char: '仮', code_point: 'U+4EEE', count: 50 },
          { char: '叚', code_point: 'U+53DA', count: 3 },
          { char: '假', code_point: 'U+5047', count: 25 },
        ],
      },
      variants: { items: [{ char: '假', code_point: 'U+5047' }, { char: '暇', code_point: 'U+6687' }] },
      jibo: [{ char: '安', code_point: 'U+5B89' }],
    }
    expect(suggestCounterparts(card)).toEqual([
      { char: '假', code_point: 'U+5047', reason: 'grapheme' },
      { char: '叚', code_point: 'U+53DA', reason: 'grapheme' },
      { char: '暇', code_point: 'U+6687', reason: 'variant' },
      { char: '安', code_point: 'U+5B89', reason: 'jibo' },
    ])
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
    expect(breakdown.entries.find(e => e.style === 'cursive')?.count).toBe(4)
    expect(breakdown.entries.find(e => e.style === 'seal')?.count).toBe(3)
    expect(COMPARE_PRESETS.length).toBeGreaterThan(0)
  })
})
