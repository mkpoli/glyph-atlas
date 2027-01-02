import { expect, test } from 'bun:test'
import { formBases, matchBigForm, replaceNested, withCombinedForm } from './idsNested.js'
import { parse, write } from './ids.js'

const KNOWN = { 煽: '⿰火扇', 扇: '⿸戸羽', 羽: '⿰习习', 戸: '⿱一尸', 戻: '⿸戸大', 戾: '⿸戶犬', '戻󠄁': '⿸戶大' }
const describe = char => KNOWN[char] ? parse(KNOWN[char], { open: true }).tree : null
const baseOf = part => typeof part === 'string' ? part : ''

test('a form can be added to the part and to each component inside it, but its strokes', () => {
  expect(formBases('煽', describe, baseOf)).toEqual(['煽', '火', '扇', '戸', '尸', '羽', '习'])
  expect(formBases(parse('⿱扇一', { open: true }).tree, describe, baseOf)).toEqual(['扇', '戸', '尸', '羽', '习'])
  expect(formBases('一', describe, baseOf)).toEqual(['一'])
})

test('matchBigForm syncs small-form combinations back to a matching big form or null', () => {
  const bigForms = [
    { id: '戻', text: '戻' },
    { id: '戻󠄁', text: '戻󠄁' },
    { id: '戾', text: '戾' },
  ]
  // Selecting 戸 → 戶 on 戻 yields ⿸戶大, matching 戻󠄁
  const toHu = replaceNested('戻', [0], '戶', describe)
  expect(write(toHu)).toBe('⿸戶大')
  expect(matchBigForm(toHu, bigForms, describe)?.id).toBe('戻󠄁')

  // Selecting 大 → 犬 on 戻 yields ⿸戸犬, matching no existing big form
  const toQuan = replaceNested('戻', [1], '犬', describe)
  expect(write(toQuan)).toBe('⿸戸犬')
  expect(matchBigForm(toQuan, bigForms, describe)).toBeNull()

  // Then selecting 戸 → 戶 on ⿸戸犬 yields ⿸戶犬, matching 戾
  const toLi = replaceNested(toQuan, [0], '戶', describe)
  expect(write(toLi)).toBe('⿸戶犬')
  expect(matchBigForm(toLi, bigForms, describe)?.id).toBe('戾')

  // Deep edits round-trip: changing and restoring 戸 inside 煽 (⿰火扇, 扇=⿸戸羽) matches 煽 again
  const shanForms = [{ id: '煽', text: '煽' }]
  const editedDeep = replaceNested('煽', [1, 0], '戶', describe)
  expect(write(editedDeep)).toBe('⿰火⿸戶羽')
  expect(matchBigForm(editedDeep, shanForms, describe)).toBeNull()
  const restoredDeep = replaceNested(editedDeep, [1, 0], '戸', describe)
  expect(write(restoredDeep)).toBe('⿰火⿸戸羽')
  expect(matchBigForm(restoredDeep, shanForms, describe)?.id).toBe('煽')
})

test('withCombinedForm adds a synthesized option on the big form without duplicating existing forms', () => {
  const own = { id: 'forms', label: '戻', own: true, forms: [{ id: '戻', text: '戻' }, { id: '戾', text: '戾' }] }
  const next = withCombinedForm(own, '⿸戸犬')
  expect(next.forms.map(f => ({ id: f.id, combined: Boolean(f.combined) }))).toEqual([
    { id: '戻', combined: false },
    { id: '戾', combined: false },
    { id: '⿸戸犬', combined: true },
  ])
  expect(withCombinedForm(next, '⿸戸犬')).toBe(next)
  expect(withCombinedForm(null, '⿸戸犬')).toBeNull()
})
