import { describe, expect, it } from 'bun:test'
import { NO_FORMS, barKey, foldGroups, graphemeChips, isAttestedForm, isAttestedGroup, listedOf, measureRowFit } from '../src/lib/graphemeBar.js'
import { chipsOf, groupForms } from '../src/lib/formOffers.js'

// 図's family, cut: 圖 has two regional shapes and a figure, 图 a loan, 啚 is a variant of 圖 outside it, and
// 圗 and 𠚎 are given one shape, which is neither's.
const FIGURE = '圖\u{E0101}', SEAL = '\u{3D1A0}'
const found = {
  head: '図',
  members: [{ char: '図', code_point: 'U+56F3', shapes: [{ text: '⿴囗⿱⺀㐅', regions: 'J', base: '図' }, { text: '⿴囗⿱⺀乂', regions: 'GT', base: '図' }] },
    { char: '圖', code_point: 'U+5716', shapes: [{ text: '⿴囗啚', regions: 'GTJKPV', base: '圖' }, { text: '⿴囗⿱口㐭', regions: 'H', base: '圖' }] },
    { char: '圗', code_point: 'U+5717', shapes: [{ text: '⿱口回', regions: 'G', base: null }] },
    { char: '𠚎', code_point: 'U+2068E', shapes: [{ text: '⿱口回', regions: 'T', base: null }] },
    { char: SEAL, code_point: 'U+3D1A0', script: 'seal', shapes: [] }, { char: '图', code_point: 'U+56FE', shapes: [] }],
  variants: [{ char: '囶', code_point: 'U+56F6', via: ['图'] }, { char: '啚', code_point: 'U+555A', via: ['圖'] }],
  related: [{ char: '度', code_point: 'U+5EA6', via: ['圖'] }, { char: '徒', code_point: 'U+5F92', via: ['图'] }],
  derived: [{ char: '⿴囗⿱二乂', code_point: null, encoded: false, route: [['⺀', '二']], via: ['図'] }, { char: '⿴囗冬', code_point: null, encoded: false, route: [], via: ['图'] }],
  forms: [{ char: '⿴囗斗' }, { char: '圗\u{E0100}' }, { char: '啚\u{E0100}' }],
}
const figures = new Map([['圖', [{ char: '圖\u{E0100}', mj: 'MJ000001', default: true, ids: '⿴囗啚' }, { char: FIGURE, mj: 'MJ000002', default: false, ids: null }]]])
const bar = focal => graphemeChips(found, figures, focal)
const of = list => list.map(chip => chip.char)

describe('the bar of a whole grapheme', () => {
  it('holds every member with its figures and shapes, then the variants and what its crops carry', () => {
    const chips = of(bar(['図']).chips)
    expect(chips.slice(0, 5)).toEqual(['図', '⿴囗⿱⺀乂', '圖', FIGURE, '⿴囗⿱口㐭'])
    expect(chips.slice(-6)).toEqual([SEAL, '囶', '啚', '⿴囗斗', '圗\u{E0100}', '啚\u{E0100}'])
    // The figure and the shape the site's face draws a member as stand for the member.
    expect(of(bar(['図']).alike)).toEqual(expect.arrayContaining(['圖\u{E0100}', '⿴囗⿱⺀㐅', '⿴囗啚']))
  })
  it('puts the characters its source names it by first, then the head, and their variants', () => {
    const { chips, focal } = bar(['圖', 'Unassigned'])
    expect(focal).toEqual(['圖', '図'])
    expect(of(chips).slice(0, 5)).toEqual(['圖', FIGURE, '⿴囗⿱口㐭', '図', '⿴囗⿱⺀乂'])
    expect(of(chips).indexOf('啚')).toBeLessThan(of(chips).indexOf('囶'))
  })
  it('names the member each chip assigns, and none where two share it or it is outside', () => {
    const { bases } = bar(['図'])
    expect(['図', '圖', FIGURE, '⿴囗⿱口㐭', '⿴囗⿱⺀乂', '圗\u{E0100}', SEAL].map(char => bases.get(char))).toEqual(['図', '圖', '圖', '圖', '図', '圗', SEAL])
    // Named by the form left out too, which the reader may draw.
    expect(bases.get('⿴囗啚')).toBe('圖')
    expect(['⿱口回', '啚', '啚\u{E0100}', '囶', '⿴囗斗'].map(char => bases.get(char))).toEqual([null, null, null, null, null])
  })
  it('leaves the loans, the related and the derived of its named members to the picker', () => {
    const { chips, related, derived } = bar(['図', '圖'])
    expect([of(related), of(derived)]).toEqual([['度'], ['⿴囗⿱二乂']])
    expect(of(chips)).not.toContain('度')
    expect(derived[0].routes).toEqual([[{ was: '⺀', became: '二' }]])
    expect(bar(['図', '圖']).shaped).toEqual(['図', '圖'])
  })
  it('deduplicates carried and derived IDS forms already covered by an offered IVS figure', () => {
    const qiFound = {
      head: '器',
      members: [{ char: '器', code_point: 'U+5668', shapes: [{ text: '⿳吅犬吅', regions: 'GHTKPV', base: '器' }, { text: '⿳吅大吅', regions: 'J', chars: ['𠾖'], base: '器' }] }],
      variants: [{ char: '⿳𫩏大𫩏', via: ['器'] }],
      related: [],
      derived: [{ char: '⿳𫩏大𫩏', code_point: null, encoded: false, route: [['吅', '𫩏']], via: ['器'] }, { char: '⿳吅𡗜吅', code_point: null, encoded: false, route: [], via: ['器'] }],
      forms: [{ char: '⿳𫩏大𫩏' }, { char: '⿳吅犬吅' }, { char: '⿳吅大𫩏' }, { char: '⿳吅太𫩏' }],
    }
    const qiFigures = new Map([['器', [
      { char: '器\u{E0102}', mj: 'MJ008683', default: true, ids: '⿳吅大吅' },
      { char: '器\u{E0103}', mj: 'MJ030252', default: false, ids: '⿳吅犬吅' },
      { char: '器\u{E0104}', mj: 'MJ057164', default: false, ids: '⿳𫩏大𫩏' },
      { char: '器\u{E0105}', mj: 'MJ058033', default: false, ids: '⿳𫩏犬𫩏' },
    ]]])
    const result = graphemeChips(qiFound, qiFigures, ['器'])
    const chars = of(result.chips)
    expect(chars).toContain('器\u{E0104}')
    expect(chars).not.toContain('⿳𫩏大𫩏')
    expect(chars).not.toContain('⿳吅犬吅')
    expect(chars).toContain('⿳吅大𫩏')
    expect(chars).toContain('⿳吅太𫩏')
    expect(of(result.derived)).toEqual(['⿳吅𡗜吅'])
    expect(result.chips.find(c => c.char === '器\u{E0104}')?.ids).toBe('⿳𫩏大𫩏')
  })
})

describe('what a bar lists before it is read', () => {
  const chars = ({ ready, listed }) => [ready, (listed.chips ?? listed.members).map(form => form.char)]
  const bar = (key, chips) => ({ ...NO_FORMS, key, chips: chips.map(char => ({ char })) })
  const assigned = barKey('a', '図', false, ['図', '図']), whole = barKey('a', '図', true, ['図', '図'])
  it('is the character a crop has, and nothing for one with none', () => {
    const nothing = { key: null, ...NO_FORMS }
    expect([chars(listedOf(nothing, assigned, '図', false)), chars(listedOf(nothing, whole, '図', true))]).toEqual([[true, ['図']], [false, []]])
  })
  it('is never the bar of a crop of the other kind', () => {
    expect(chars(listedOf(bar(assigned, ['図', '圖']), whole, '図', true))).toEqual([false, []])
    expect(chars(listedOf(bar(whole, ['圖', '図']), assigned, '図', false))).toEqual([true, ['図']])
    expect(chars(listedOf(bar(whole, ['圖', '図']), whole, '図', true))).toEqual([true, ['圖', '図']])
  })
  it('is never another crop’s where it has no character, or that of another name its source gives', () => {
    for (const next of [barKey('b', '図', true, ['図', '図']), barKey('a', '図', true, ['圖', '図']), barKey('a', '所', true, ['図', '図'])])
      expect(chars(listedOf(bar(whole, ['圖', '図']), next, '図', true))).toEqual([false, []])
    // A character's bar is the same from crop to crop.
    expect(barKey('b', '図', false, ['圖', '図'])).toBe(assigned)
  })
})

describe('a bar of many forms', () => {
  // 60 forms under 20 構形, three each; the named one is the 15th.
  const list = Array.from({ length: 60 }, (_, i) => ({ char: String.fromCodePoint(0x4E00 + i) }))
  const structureOf = new Map(list.map(({ char }, i) => [char, { id: 'st' + Math.floor(i / 3), label: 'L' + Math.floor(i / 3) }]))
  const groups = groupForms(list, { structureOf })
  it('folds whole 構形 away from the end, never one that is named or chosen', () => {
    const { shown, hidden } = foldGroups(groups, { keep: new Set([list[44].char]) })
    expect([chipsOf(shown).length, chipsOf(hidden).length]).toEqual([39, 21])
    expect(shown.map(group => group.id)).toEqual([...Array.from({ length: 12 }, (_, i) => 'st' + i), 'st14'])
    expect(hidden.map(group => group.id)).toEqual(['st12', 'st13', 'st15', 'st16', 'st17', 'st18', 'st19'])
  })
  it('folds away no 構形 chosen or held alone', () => {
    const { shown } = foldGroups(groups, { structures: new Set(['st18']) })
    expect(shown.map(group => group.id)).toEqual([...Array.from({ length: 12 }, (_, i) => 'st' + i), 'st18'])
  })
  it('folds nothing up to forty', () => {
    expect(foldGroups(groupForms(list.slice(0, 40), { structureOf })).hidden).toEqual([])
  })
})

describe('the bar of a crop given another character', () => {
  it('lists that character until its grapheme is read', () => {
    const { ready, listed } = listedOf({ key: 'other' }, 'key', '転', true, '転')
    expect([ready, listed.chips.map(chip => [chip.char, chip.base]), listed.bases.get('転')]).toEqual([false, [['転', '転']], '転'])
    expect(listedOf({ key: 'other' }, 'key', '転', true).listed.members).toEqual([])
  })
})

describe('attested structure filtering and row capping (#3172)', () => {
  const forms = [
    { char: '一', count: 8474, corpus_count: 14316 },
    { char: '弌', count: 6, corpus_count: 14 },
    { char: '𠤪', count: 0, corpus_count: 2 },
    { char: '𫜢', count: 0, corpus_count: 0 },
    { char: '𭍶', count: 0, corpus_count: 0 },
    { char: '壹', count: 47, corpus_count: 62 },
    { char: '𭟮', count: 0, corpus_count: 0 },
    { char: '佌', count: 23, corpus_count: 30 },
    { char: '⼀', count: 0, corpus_count: 0 },
    { char: '〡', count: 0, corpus_count: 0 },
  ]
  const structureOf = new Map([
    ['一', { id: 'st:yi', label: '一' }],
    ['弌', { id: 'st:yi2', label: '⿹弋一' }],
    ['𠤪', { id: 'st:g3', label: '⿱⿰𪟩圣𣅍' }],
    ['𫜢', { id: 'st:shu', label: '⿺鼠一' }],
    ['𭍶', { id: 'st:g5', label: '⿱⿰𠤕圣回' }],
    ['壹', { id: 'st:yi3', label: '⿳士冖豆' }],
    ['𭟮', { id: 'st:ge', label: '⿹戈一' }],
    ['佌', { id: 'st:ci', label: '⿰人此' }],
  ])
  const groups = groupForms(forms, { structureOf })

  it('distinguishes attested forms from zero-count forms and treats missing counts as attested', () => {
    expect(isAttestedForm({ char: '一', count: 1, corpus_count: 0 })).toBe(true)
    expect(isAttestedForm({ char: '𠤪', count: 0, corpus_count: 2 })).toBe(true)
    expect(isAttestedForm({ char: '𫜢', count: 0, corpus_count: 0 })).toBe(false)
    expect(isAttestedForm({ char: '圖\u{E0101}', mj: 'MJ000002' })).toBe(true)
    expect(isAttestedGroup(groups.find(g => g.id === 'st:yi'))).toBe(true)
    expect(isAttestedGroup(groups.find(g => g.id === 'st:shu'))).toBe(false)
  })

  it('hides unattested structures by default while always keeping selected form or structure', () => {
    const { shown, hidden } = foldGroups(groups, { attestedOnly: true, keep: new Set(['一']) })
    expect(shown.map(g => g.id)).toEqual(['st:yi', 'st:yi2', 'st:g3', 'st:yi3', 'st:ci'])
    expect(hidden.map(g => g.id)).toEqual(['st:shu', 'st:g5', 'st:ge', ''])
    expect(chipsOf(hidden).length).toBe(5)

    // Keeping an unattested selected form keeps its structure visible.
    const withSelected = foldGroups(groups, { attestedOnly: true, keep: new Set(['一', '𫜢']) })
    expect(withSelected.shown.map(g => g.id)).toContain('st:shu')
    expect(withSelected.hidden.map(g => g.id)).not.toContain('st:shu')

    // Keeping an unattested selected structure keeps it visible.
    const withStructure = foldGroups(groups, { attestedOnly: true, structures: new Set(['st:ge']) })
    expect(withStructure.shown.map(g => g.id)).toContain('st:ge')
  })

  it('caps visible groups by maxGroups while preserving kept groups', () => {
    const { shown, hidden } = foldGroups(groups, { attestedOnly: true, keep: new Set(['佌']), maxGroups: 3 })
    expect(shown.map(g => g.id)).toEqual(['st:yi', 'st:yi2', 'st:ci'])
    expect(hidden.map(g => g.id)).toEqual(['st:g3', 'st:shu', 'st:g5', 'st:yi3', 'st:ge', ''])
  })

  it('measures wrapped visual rows and computes the group cap to fit within 3 rows', () => {
    const row = (r, indices) => indices.map(groupIndex => ({ top: r * 70, bottom: r * 70 + 50, groupIndex }))
    // Fits in 3 rows -> no cap needed.
    expect(measureRowFit([...row(0, [0, 1]), ...row(1, [2, 3]), ...row(2, [4, null])], 3)).toEqual({ rows: 3, fitGroups: null })
    // Overflows onto row 4 -> cap to groups fitting in rows 1-3.
    expect(measureRowFit([...row(0, [0, 1]), ...row(1, [2, 3, 4]), ...row(2, [5, 6, 7]), ...row(3, [8, 9, null])], 3)).toEqual({ rows: 4, fitGroups: 8 })
    // Group 5 starts on row 3 and spills onto row 4 -> drop group 5 whole.
    expect(measureRowFit([...row(0, [0, 1]), ...row(1, [2, 3]), ...row(2, [4, 5]), ...row(3, [5, null])], 3)).toEqual({ rows: 4, fitGroups: 5 })
    // All groups fit on rows 1-3, but trailing Unknown/Copy wraps onto row 4 -> drop 1 group.
    expect(measureRowFit([...row(0, [0, 1]), ...row(1, [2, 3, 4]), ...row(2, [5, 6, 7]), ...row(3, [null, null])], 3)).toEqual({ rows: 4, fitGroups: 7 })
  })
})
