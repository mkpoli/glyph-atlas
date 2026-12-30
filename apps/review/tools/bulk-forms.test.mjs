import { describe, expect, it, mock } from 'bun:test'

// 曾 and 器 as cards and their form bars cut to what the bulk bar reads. 曽 is the head of 曾's
// grapheme, whose two non-default registered figures 曾󠄂 and 曾󠄃 and one regional shape no code point
// of the card names; 器 has one figure its card does not carry.
const cards = {
  '曾': { char: '曾', code_point: 'U+66FE', grapheme: { char: '曽', code_point: 'U+66FD', members: [
    { char: '曽', code_point: 'U+66FD', count: 184 }, { char: '曾', code_point: 'U+66FE', count: 348 },
  ] }, variants: { items: [{ char: '𭦌', code_point: 'U+2D98C', count: 2 }] } },
  '葛': { char: '葛', code_point: 'U+845B', grapheme: { char: '葛', code_point: 'U+845B', members: [
    { char: '葛', code_point: 'U+845B', count: 3 },
  ] }, variants: { items: [] } },
  '器': { char: '器', code_point: 'U+5668', grapheme: { char: '器', code_point: 'U+5668', members: [
    { char: '器', code_point: 'U+5668', count: 7 },
  ] }, variants: { items: [] } },
}
const bars = {
  曾: [{ char: '曾', code_point: 'U+66FE', script: '' }, { char: '曾\u{E0102}', code_point: 'U+66FE U+E0102', script: '' },
    { char: '曾\u{E0103}', code_point: 'U+66FE U+E0103', script: '' }, { char: '⿱丷𭥴', code_point: null, script: '', regions: 'GHT' }],
  器: [{ char: '器', code_point: 'U+5668', script: '' }, { char: '器\u{E0103}', code_point: 'U+5668 U+E0103', script: '', mj: 'MJ030252' }],
}
let bar = async (head, focal) => ({ chips: bars[focal[0]] ?? [], shaped: focal[0] === '曾' ? ['曾'] : [] })
let headOf = async () => ({ char: '曽', code_point: 'U+66FD' })
let structures = null
mock.module('../src/lib/client.js', () => ({ afterWrite: () => {} }))
mock.module('../src/lib/cropForms.js', () => ({ cardBarForms: async card => {
  try {
    const found = await bar(card.grapheme?.char ?? card.char, [card.char])
    return { chips: found.chips ?? [], shaped: found.shaped ?? [], owners: found.shaped ?? [], retry: false }
  } catch { return { chips: [], shaped: [], owners: [], retry: true } }
} }))
mock.module('../src/lib/cropGraphemes.js', () => ({ graphemeOf: item => headOf(item) }))
mock.module('../src/lib/structures.js', () => ({ cardStructures: async (char, names, grapheme, of) => {
  structures = { char, names, grapheme, of }
  return { items: [], twins: [] }
} }))
let gallerys = 0
mock.module('../src/lib/gallery.js', () => ({ galleryCard: async point => { gallerys += 1; const card = cards[Object.values(cards).find(card => card.code_point === point)?.char]; if (!card) { const error = new Error('missing'); error.status = 404; throw error } return card } }))
const { cardForms, sharedForms } = await import('../src/lib/bulkForms.js')
const chars = list => list.map(target => target.char)

describe('the forms the bulk bar offers', () => {
  it('adds the IVD figures and regional shapes the form bar offers beside the card targets', async () => {
    const found = await cardForms(cards.曾)
    expect(chars(found.targets)).toEqual(['曽', '曾', '𭦌', '曾\u{E0102}', '曾\u{E0103}', '⿱丷𭥴'])
    expect(found.targets.find(target => target.char === '曾')).toMatchObject({ count: 348, corpus_count: 0 })
    expect(found.targets.find(target => target.char === '曾\u{E0102}')).toMatchObject({ code_point: 'U+66FE U+E0102', count: 0, corpus_count: 0 })
    expect(found.structures).toEqual({ items: [], twins: [] })
    expect(structures.names).toContain('曾\u{E0102}')
    expect(structures.grapheme).toBe('曽')
    expect(structures.of).toBe('曾')
  })
  it('keeps the card targets where the grapheme bar cannot be read, and asks again next time', async () => {
    bar = async () => { throw new Error('unavailable') }
    const found = await cardForms(cards.葛)
    expect(chars(found.targets)).toEqual(['葛'])
    expect(found.retry).toBe(true)
    bar = async () => ({ chips: [{ char: '葛', code_point: 'U+845B', script: '' }, { char: '葛\u{E0102}', code_point: 'U+845B U+E0102', script: '' }] })
    const retried = await cardForms(cards.葛)
    expect(chars(retried.targets)).toEqual(['葛', '葛\u{E0102}'])
    expect(retried.retry).toBe(false)
  })
  it('reads a selection\'s shared grapheme through the same forms', async () => {
    headOf = async () => ({ char: '器', code_point: 'U+5668' })
    let reads = 0
    bar = async (head, focal) => { reads += 1; return { chips: bars[focal[0]] ?? [], shaped: [] } }
    gallerys = 0
    const found = await sharedForms(['器'])
    expect(chars(found.targets)).toEqual(['器', '器\u{E0103}'])
    await sharedForms(['器'])
    await cardForms(cards.器)
    expect(reads).toBe(1)
    expect(gallerys).toBe(1)
  })
  it('is none for no card or for crops of more than one grapheme', async () => {
    expect(await cardForms(null)).toBe(null)
    headOf = async item => item.char === '曾' ? { char: '曽', code_point: 'U+66FD' } : { char: '葛', code_point: 'U+845B' }
    expect(await sharedForms(['曾', '葛'])).toBe(null)
    headOf = async () => ({ char: '缺', code_point: 'U+7F3A' })
    expect(await sharedForms(['缺'])).toBe(null)
  })
})

describe('withLastChoice', () => {
  it('offers the character of the last save again, once, after the others', async () => {
    const { withLastChoice } = await import('../src/lib/bulkForms.js')
    const choices = [{ char: '曾', code_point: 'U+66FE' }]
    expect(withLastChoice(choices, '')).toBe(choices)
    expect(withLastChoice(choices, '曾')).toBe(choices)
    expect(withLastChoice(choices, '勤')).toEqual([...choices, { char: '勤', code_point: 'U+52E4' }])
    expect(withLastChoice([], '⿰日欠')).toEqual([{ char: '⿰日欠' }])
  })
})
