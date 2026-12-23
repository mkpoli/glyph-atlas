import assert from 'node:assert/strict'
import { parse, write } from '../src/lib/ids.js'
import { foldParts, nestedComponents, replaceNested } from '../src/lib/idsNested.js'

const table = { 煽: ['⿰火扇'], 扇: ['⿸戸⿰习习', '⿸户羽'], 羽: ['⿰习习'] }
const read = text => parse(text, { open: true }).tree
const describe = char => table[char] ? foldParts(read(table[char][0]), table[char].map(read), c => table[c] ?? []) : null

assert.equal(write(describe('扇')), '⿸戸羽')
const inside = nestedComponents('煽', describe)
const hu = inside.find(item => item.part === '戸')
assert.deepEqual(hu.trail, ['煽', '扇'])
assert.equal(write(replaceNested('煽', hu.path, '戶', describe)), '⿰火⿸戶羽')
console.log('PASS ids-nested')
