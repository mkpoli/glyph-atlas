import assert from 'node:assert/strict'
import { parse, write } from '../src/lib/ids.js'
import { variationFamiliesOfPart } from '../src/lib/idsVariations.js'
import { foldParts, nestedComponents, nestedFamilies, replaceNested } from '../src/lib/idsNested.js'

const table = { 煽: ['⿰火扇'], 扇: ['⿸戸⿰习习', '⿸户羽'], 羽: ['⿰习习'], 奴: ['⿰女又'], 編: ['⿰糸扁'], 糸: ['⿱幺小'] }
const read = text => parse(text, { open: true }).tree
const describe = char => table[char] ? foldParts(read(table[char][0]), table[char].map(read), c => table[c] ?? []) : null

assert.equal(write(describe('扇')), '⿸戸羽')
const inside = nestedComponents('煽', describe)
const hu = inside.find(item => item.part === '戸')
assert.deepEqual(hu.trail, ['煽', '扇'])
assert.equal(write(replaceNested('煽', hu.path, '戶', describe)), '⿰火⿸戶羽')
assert.equal(write(foldParts(read('⿰火⿸戸⿰习习'), [read('⿰火⿸户羽')], c => table[c] ?? [])), '⿰火⿸戸羽')

const kinds = text => nestedFamilies(read(text), describe, part => variationFamiliesOfPart(part)).flatMap(item => item.families.map(family => family.occurrence?.kind))
assert.ok(kinds('⿰又奴').includes('you'), 'the 又 of 奴 is offered beside another 又')
assert.deepEqual(kinds('編').filter(kind => ['yao', 'silk', 'xiao'].includes(kind)), [], '編 lists its 幺 and 小 once')
console.log('PASS ids-nested')
