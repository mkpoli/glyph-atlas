import assert from 'node:assert/strict'
import {
  TYPESET_DEFAULT_DIRECTION,
  charToCodePoint,
  createHistory,
  fillMissingSelections,
  parsePassage,
  parseTypesetParams,
  pickRandomCrop,
  poolCacheKey,
  pushHistory,
  randomizeAll,
  randomizeSlot,
  redoHistory,
  typesetAddress,
  undoHistory,
} from '../src/lib/typeset.js'

// Code point formatting (BMP and astral CJK Extension B)
assert.equal(charToCodePoint('永'), 'U+6C38')
assert.equal(charToCodePoint('𠀀'), 'U+20000')
assert.equal(charToCodePoint(''), '')

// Passage parsing: lines, punctuation, spaces, surrogate pairs, uniqueChars
const parsed = parsePassage('春眠不覺曉，\n處處 𠀀。')
assert.equal(parsed.truncated, false)
assert.equal(parsed.lines.length, 2)
assert.equal(parsed.slots.length, 8)
assert.deepEqual(
  parsed.slots.map(s => s.char),
  ['春', '眠', '不', '覺', '曉', '處', '處', '𠀀'],
)
assert.equal(parsed.lines[0][5].kind, 'punct')
assert.equal(parsed.lines[1][2].kind, 'space')
assert.equal(parsed.lines[1][3].codePoint, 'U+20000')
assert.equal(parsed.uniqueChars.length, 7)

// Max char truncation
const over = parsePassage('天地玄黃宇宙', 4)
assert.equal(over.truncated, true)
assert.equal(over.slots.length, 4)

// pickRandomCrop avoids current ID when alternatives exist
const pool3 = [{ id: 'a' }, { id: 'b' }, { id: 'c' }]
for (let i = 0; i < 20; i++) {
  const picked = pickRandomCrop(pool3, 'a', () => (i % 2) * 0.49)
  assert.notEqual(picked.id, 'a')
}
assert.equal(pickRandomCrop([{ id: 'only' }], 'only').id, 'only')
assert.equal(pickRandomCrop([], 'a'), null)

// randomizeAll changes every multi-option slot and avoids consecutive duplicate crops for repeated chars
const rep = parsePassage('處處')
const pools = new Map([['U+8655', [{ id: 'c1' }, { id: 'c2' }, { id: 'c3' }]]])
const first = randomizeAll(rep.slots, pools, [], () => 0)
assert.equal(first[0].id, 'c1')
assert.notEqual(first[1].id, first[0].id)
const second = randomizeAll(rep.slots, pools, first, () => 0)
assert.notEqual(second[0].id, first[0].id)

// randomizeSlot changes only the target slot
const single = randomizeSlot(0, rep.slots, pools, first, () => 0)
assert.notEqual(single[0].id, first[0].id)
assert.equal(single[1].id, first[1].id)

// fillMissingSelections preserves existing valid choices and fills newly loaded slots
const partialPools = new Map([['U+8655', [{ id: 'c1' }, { id: 'c2' }]]])
const filled = fillMissingSelections(rep.slots, partialPools, [first[0], null], () => 0)
assert.equal(filled[0].id, first[0].id)
assert.equal(filled[1].id, 'c2')

// Undo / Redo history
let hist = createHistory()
const s0 = [{ id: 'a1' }]
const s1 = [{ id: 'a2' }]
const s2 = [{ id: 'a3' }]
hist = pushHistory(hist, s0)
hist = pushHistory(hist, s1)
let res = undoHistory(hist, s2)
assert.equal(res.changed, true)
assert.deepEqual(res.state, s1)
hist = res.history
res = undoHistory(hist, s1)
assert.equal(res.changed, true)
assert.deepEqual(res.state, s0)
hist = res.history
res = undoHistory(hist, s0)
assert.equal(res.changed, false)
res = redoHistory(hist, s0)
assert.equal(res.changed, true)
assert.deepEqual(res.state, s1)

// URL address & params (default vertical omitted from query string)
assert.equal(TYPESET_DEFAULT_DIRECTION, 'vertical')
assert.equal(typesetAddress({ text: '春曉', direction: 'vertical' }), '/typeset?text=%E6%98%A5%E6%9B%89')
assert.equal(typesetAddress({ text: '春曉', direction: 'horizontal', expand: 'grapheme' }), '/typeset?text=%E6%98%A5%E6%9B%89&dir=horizontal&expand=grapheme')
const parsedParams = parseTypesetParams(new URLSearchParams('text=春曉&dir=horizontal&expand=grapheme'))
assert.deepEqual(parsedParams, { text: '春曉', direction: 'horizontal', style: '', expand: 'grapheme' })
const defaultParams = parseTypesetParams(new URLSearchParams(''))
assert.equal(defaultParams.direction, 'vertical')
assert.equal(poolCacheKey('U+6C38', { style: '', expand: 'none' }), 'U+6C38||none')

console.log('typeset.test.mjs: all assertions passed')
