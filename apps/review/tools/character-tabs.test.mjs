import assert from 'node:assert/strict'
import {
  MAX_CHARACTER_TABS,
  addCharacterTab,
  normalizeTab,
  removeCharacterTab,
} from '../src/lib/characterTabs.js'

const yong = { codePoint: 'U+6C38', char: '永', of: 'grapheme' }
const he = { codePoint: 'U+548C', char: '和', of: 'grapheme' }
const jiu = { codePoint: 'U+4E5D', char: '九', of: 'character' }

assert.deepEqual(normalizeTab({ code_point: 'U+6C38', char: '永', of: 'grapheme' }), yong)
assert.equal(normalizeTab({ char: '永' }), null)

// Adding a 2nd character seeds the current character first and appends the new one
const r1 = addCharacterTab([], yong, he)
assert.equal(r1.added, true)
assert.deepEqual(r1.tabs, [yong, he])
assert.deepEqual(r1.active, he)

// Re-adding an existing character deduplicates and activates it
const r2 = addCharacterTab(r1.tabs, he, yong)
assert.equal(r2.added, false)
assert.deepEqual(r2.tabs, [yong, he])
assert.deepEqual(r2.active, yong)

// Adding a 3rd character appends it
const r3 = addCharacterTab(r2.tabs, yong, jiu)
assert.equal(r3.added, true)
assert.deepEqual(r3.tabs, [yong, he, jiu])

// Closing an inactive tab keeps the active tab selected
const c1 = removeCharacterTab(r3.tabs, he.codePoint, jiu.codePoint)
assert.deepEqual(c1.tabs, [yong, jiu])
assert.deepEqual(c1.nextActive, jiu)

// Closing the active last tab falls back to the previous tab
const c2 = removeCharacterTab(c1.tabs, jiu.codePoint, jiu.codePoint)
assert.deepEqual(c2.tabs, [yong])
assert.deepEqual(c2.nextActive, yong)

// Enforces MAX_CHARACTER_TABS cap
let capped = []
for (let i = 0; i < MAX_CHARACTER_TABS + 3; i++) {
  const cp = `U+${(0x4E00 + i).toString(16).toUpperCase()}`
  const ch = String.fromCodePoint(0x4E00 + i)
  capped = addCharacterTab(capped, yong, { codePoint: cp, char: ch, of: 'grapheme' }).tabs
}
assert.equal(capped.length, MAX_CHARACTER_TABS)

console.log('character-tabs.test.mjs: all assertions passed')
