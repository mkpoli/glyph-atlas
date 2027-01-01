import { expect, test } from 'bun:test'
import { formBases } from './idsNested.js'
import { parse } from './ids.js'

const KNOWN = { 煽: '⿰火扇', 扇: '⿸戸羽', 羽: '⿰习习', 戸: '⿱一尸' }
const describe = char => KNOWN[char] ? parse(KNOWN[char], { open: true }).tree : null
const baseOf = part => typeof part === 'string' ? part : ''

test('a form can be added to the part and to each component inside it, but its strokes', () => {
  expect(formBases('煽', describe, baseOf)).toEqual(['煽', '火', '扇', '戸', '尸', '羽', '习'])
  expect(formBases(parse('⿱扇一', { open: true }).tree, describe, baseOf)).toEqual(['扇', '戸', '尸', '羽', '习'])
  expect(formBases('一', describe, baseOf)).toEqual(['一'])
})
