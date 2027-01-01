import { describe, expect, it } from 'bun:test'
import { lookAlikeLabels, needsFormHint, preselectForm, similarForms } from '../src/lib/lookAlikes.js'
import { arrange } from '../src/lib/suggestionOrder.js'

const crop = (id, label, score, extra = {}) => ({ id, label, score, ...extra })

describe("a crop's look-alikes", () => {
  it('rank characters by the scores their crops share', () => {
    const result = {
      similar: [crop('a', '鮓', 0.96), crop('b', '鯛', 0.95), crop('c', '鯛', 0.94), crop('d', 'ノ', 0.92)],
      filed_differently: [crop('b', '鯛', 0.95), crop('e', '鯡', 0.92), crop('f', '鯡', 0.92)],
    }
    expect(lookAlikeLabels(result, '鋤')).toEqual(['鯛', '鯡', '鮓', 'ノ'])
  })
  it("leave out the crop's own character, unassigned crops and joined labels", () => {
    const result = { similar: [crop('a', '鋤', 0.99), crop('b', '申候', 0.98),
      crop('c', 'Unassigned', 0.97, { identity_status: 'unassigned' }), crop('d', 'が', 0.9)] }
    expect(lookAlikeLabels(result, '鋤')).toEqual(['が'])
  })
  it('are none for a crop without lists', () => {
    expect(lookAlikeLabels(null, '鋤')).toEqual([])
    expect(lookAlikeLabels({ revision: null, similar: [], filed_differently: [] }, '鋤')).toEqual([])
  })
})

describe('suggestion buttons', () => {
  it('stay where they are when a later answer arrives', () => {
    const first = arrange([], [], [], ['鯛', 'ノ'])
    expect(first.shown).toEqual(['鯛', 'ノ'])
    const later = arrange(first.order, ['鮓', '鰤', '翺'], [], ['鯛', 'ノ'])
    expect(later.shown).toEqual(['鯛', 'ノ', '鮓', '鰤', '翺'])
  })
  it('show the first six recognised texts, every printed mark and every look-alike', () => {
    const texts = ['一', '二', '三', '四', '五', '六', '七', '※']
    expect(arrange([], texts, ['※'], ['鯛']).shown).toEqual(['一', '二', '三', '四', '五', '六', '※', '鯛'])
  })
  it('drop a text no answer holds any more', () => {
    expect(arrange(['鯛', '鮓'], ['鮓'], [], []).shown).toEqual(['鮓'])
  })
})

describe('similarity form hints', () => {
  it('apply to unassigned crops with a grapheme, unformed crops, and unconfirmed canonical-lemma crops', () => {
    expect(needsFormHint({ id: 'c1', identity_status: 'unassigned', grapheme: 'U+56F3' })).toBe(true)
    expect(needsFormHint({ id: 'c2', written_character: '図', grapheme: 'U+56F3', form: null })).toBe(true)
    expect(needsFormHint({ id: 'c3', written_character: '図', form: null }, '図')).toBe(true)
    expect(needsFormHint({ id: 'c4', written_character: '后', grapheme: 'U+5F8C' }, '後', { unformed: true })).toBe(true)
    expect(needsFormHint({ id: 'c5', written_character: '圖', grapheme: 'U+56F3', form: { status: 'disputed', values: [] } })).toBe(true)
  })
  it('stay off crops without a grapheme, with a non-canonical form, or with an explicit form or structure claim', () => {
    expect(needsFormHint({ id: 'c1', identity_status: 'unassigned' })).toBe(false)
    expect(needsFormHint({ id: 'c2', written_character: '圖', grapheme: 'U+56F3', form: null })).toBe(false)
    expect(needsFormHint({ id: 'c3', written_character: '図', grapheme: 'U+56F3', form: { status: 'asserted', values: [{ text: '図' }] } })).toBe(false)
    expect(needsFormHint({ id: 'c4', written_character: '図', grapheme: 'U+56F3', structure: { values: [{ structure: 's1' }] } })).toBe(false)
  })
  it('rank offered forms of the grapheme by summed neighbour scores, preferring claimed forms and folding alike forms', () => {
    const result = {
      similar: [
        crop('n1', '圖', 0.96),
        crop('n2', '図', 0.95, { form: { status: 'asserted', values: [{ text: '圖' }] } }),
        crop('n3', '図', 0.94, { form: { status: 'asserted', values: [{ text: '圖\u{E0100}' }] } }),
        crop('n4', '国', 0.99), // outside the grapheme
        crop('n5', 'Unassigned', 0.98, { identity_status: 'unassigned' }),
        crop('n6', '图', 0.9),
      ],
      filed_differently: [
        crop('n1', '圖', 0.96), // duplicate id, counted once
        crop('n7', '啚', 0.88),
        crop('n8', '図', 0.87, { state: 'checked' }),
      ],
    }
    const offered = ['図', '圖', '图', '啚']
    const alike = [{ char: '圖\u{E0100}', base: '圖', mj: 'MJ000001' }]
    expect(similarForms(result, offered, { alike, head: '図' }).map(({ char, count, total, topScore }) => ({ char, count, total, topScore }))).toEqual([
      { char: '圖', count: 3, total: 6, topScore: 0.96 },
      { char: '图', count: 1, total: 6, topScore: 0.9 },
      { char: '啚', count: 1, total: 6, topScore: 0.88 },
    ])
  })
  it('count pending non-unassigned canonical-head neighbours while still filtering weak singletons and low scores', () => {
    const result = {
      similar: [
        crop('n1', '図', 0.90, { state: 'pending' }),
        crop('n2', '図', 0.88, { state: 'pending' }),
        crop('n3', '圖', 0.81), // single neighbour below 0.85 -> filtered out
        crop('n4', '啚', 0.80),
        crop('n5', '啚', 0.79), // 2 neighbours >= 0.78 -> kept
        crop('n6', '图', 0.70), // below 0.78 floor -> skipped
        crop('n7', '図', 0.96, { identity_status: 'unassigned' }), // unassigned -> skipped
      ],
      filed_differently: [],
    }
    expect(similarForms(result, ['図', '圖', '啚', '图']).map(({ char, count, total }) => ({ char, count, total }))).toEqual([
      { char: '図', count: 2, total: 5 },
      { char: '啚', count: 2, total: 5 },
    ])
  })
  it('match specific IVD figures and descriptions when offered on the bar', () => {
    const result = {
      similar: [
        crop('n1', '所', 0.95, { form: { status: 'accepted', values: [{ text: '所\u{E0102}' }] } }),
        crop('n2', '所', 0.94, { form: { status: 'asserted', values: [{ text: '所\u{E0102}' }] } }),
        crop('n3', '所', 0.91, { state: 'checked', form: { status: 'disputed', values: [{ text: '所\u{E0103}' }] } }),
      ],
      filed_differently: [],
    }
    expect(similarForms(result, ['所', '所\u{E0102}', '所\u{E0103}'], { head: '所' }).map(item => item.char)).toEqual(['所\u{E0102}', '所'])
  })
  it('return empty when there are no neighbours or no matching offered forms', () => {
    expect(similarForms(null, ['図', '圖'])).toEqual([])
    expect(similarForms({ revision: null, similar: [], filed_differently: [] }, ['図', '圖'])).toEqual([])
    expect(similarForms({ similar: [crop('n1', '国', 0.95)] }, ['図', '圖'])).toEqual([])
  })
  it('preselect the top form on high-confidence majority or >= 0.85 clear lead, including hiragana/hentaigana', () => {
    expect(preselectForm([{ char: '𛀂', count: 3, total: 5, topScore: 0.82, sumScore: 2.42 }, { char: 'あ', count: 2, total: 5, topScore: 0.81, sumScore: 1.61 }])).toBe('𛀂')
    expect(preselectForm([{ char: 'は', count: 1, total: 1, topScore: 0.89, sumScore: 0.89 }])).toBe('は')
    expect(preselectForm([{ char: '𛂞', count: 2, total: 4, topScore: 0.86, sumScore: 1.71 }, { char: 'は', count: 1, total: 4, topScore: 0.84, sumScore: 0.84 }])).toBe('𛂞')
    // Ties and weak non-majorities do not preselect
    expect(preselectForm([{ char: '𛀂', count: 1, total: 2, topScore: 0.87, sumScore: 0.87 }, { char: 'あ', count: 1, total: 2, topScore: 0.86, sumScore: 0.86 }])).toBeNull()
    expect(preselectForm([{ char: '𛀂', count: 2, total: 5, topScore: 0.82, sumScore: 1.63 }, { char: 'あ', count: 2, total: 5, topScore: 0.80, sumScore: 1.60 }])).toBeNull()
    expect(preselectForm([])).toBeNull()
  })
})

it('a neighbour redrawn onto something else offers neither its character nor its form', () => {
  const cut = { x: 0, y: 0, w: 100, h: 100 }
  const near = box => ({ similar: [{ id: 'n', label: '圖', score: 0.96, crop_box: cut, box, box_pending: true }] })
  const moved = near({ x: 300, y: 0, w: 100, h: 100 }), nudged = near({ x: 4, y: 0, w: 100, h: 100 })
  expect([lookAlikeLabels(moved, '口'), similarForms(moved, ['圖', '図'])]).toEqual([[], []])
  expect(lookAlikeLabels(nudged, '口')).toEqual(['圖'])
  expect(similarForms(nudged, ['圖', '図']).map(form => form.char)).toEqual(['圖'])
})
