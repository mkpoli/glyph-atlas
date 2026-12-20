import assert from 'node:assert/strict'
import { isUnassigned, writtenLabel, visualGroup, matchesVisualGroup, scriptInfo, scriptParts } from '../src/lib/identity.js'
const unresolved = { char: '仮', label: '仮', source_label: '仮', written_character: null,
  identity_status: 'unassigned', identity_basis: 'normalized_transcription', visual_group: { id: 'shape:3', label: 'Group 3' } }
assert.equal(writtenLabel(unresolved), 'Unassigned')
assert.equal(visualGroup(unresolved).label, 'Group 3')
assert.equal(visualGroup({ ...unresolved, visual_group: { ...unresolved.visual_group, written_character: '假' } }).label, 'Group 3')
assert.equal(matchesVisualGroup(unresolved, 'unassigned'), true)
assert.equal(matchesVisualGroup(unresolved, 'shape:3'), true)
assert.equal(matchesVisualGroup(unresolved, 'shape:4'), false)
const assigned = { ...unresolved, written_character: '假', identity_status: 'assigned', identity_basis: 'human_review' }
assert.equal(isUnassigned(assigned), false)
assert.equal(writtenLabel(assigned), '假')
assert.equal(matchesVisualGroup(assigned, 'unassigned'), false)
for (const [text, key] of [['ム', 'katakana'], ['厶', 'kanji'], ['あ', 'hiragana'], ['𛀂', 'hiragana'], ['𪜈', 'katakana'], ['𛄧', 'katakana'], ['𛄣', 'hiragana'], ['↔', 'symbol'], ['が', 'hiragana'], ['假ム', 'mixed'], ['ー', 'katakana'], ['カー', 'katakana'], ['한', 'hangul'], ['\uF67E', 'gugyeol'], ['\u{3D000}', 'seal'], ['ゝ', 'hiragana'], ['々', 'kanji'], ['〱', 'kana'], ['〃', 'kanji'], ['人々', 'kanji'], ['かゝ', 'hiragana'], ['か〱', 'hiragana'], ['カ〱', 'katakana'], ['かヾ', 'hiragana'], ['人〱', 'kanji'], ['A〃', 'latin'], ['〳〵', 'kana'], ['A', 'latin'], ['é', 'latin']]) {
  assert.equal(scriptInfo(text).key, key, text)
}
assert.deepEqual(scriptInfo('𪜈', 'katakana'), { key: 'katakana', label: 'Katakana' })
assert.equal(scriptInfo('𛀂', 'hentaigana').key, 'hiragana')
assert.deepEqual(scriptInfo('ー', 'symbol'), { key: 'katakana', label: 'Katakana' })
assert.equal(encodeURIComponent('𪜈'), '%F0%AA%9C%88')
assert.deepEqual(scriptParts('假ムが※').map(part => [part.text, part.key]),
  [['假', 'kanji'], ['ム', 'katakana'], ['が', 'hiragana'], ['※', 'symbol']])
assert.equal(scriptParts('𪜈', 'katakana').length, 1)
// A hentaigana and the voicing mark after it are one unit in the hentaigana's colour, stated or not;
// ハ with the mark stays katakana.
for (const stated of ['', 'hentaigana']) assert.deepEqual(scriptParts('𛂞\u3099', stated).map(part => [part.text, part.key]), [['𛂞\u3099', 'hiragana']])
assert.deepEqual(scriptParts('𛂞\u309Aハ\u3099').map(part => [part.text, part.key]), [['𛂞\u309A', 'hiragana'], ['ハ\u3099', 'katakana']])
// A well-formed description sequence names one Han character: it is kanji, and one part however
// deeply nested; an operator with no description after it is a symbol, and the text after it keeps its own parts.
assert.equal(scriptInfo('⿰亻哥').key, 'kanji')
assert.equal(scriptInfo('⿰亻？').key, 'kanji')
assert.equal(scriptInfo('⿰').key, 'symbol')
assert.deepEqual(scriptParts('⿰亻⿱亠女').map(part => [part.text, part.key]), [['⿰亻⿱亠女', 'kanji']])
assert.deepEqual(scriptParts('⿰亻哥ム').map(part => [part.text, part.key]), [['⿰亻哥', 'kanji'], ['ム', 'katakana']])
assert.deepEqual(scriptParts('⿰ はな').map(part => [part.text, part.key]),
  [['⿰', 'symbol'], [' ', 'unknown'], ['は', 'hiragana'], ['な', 'hiragana']])
assert.deepEqual(scriptParts('⿲木木').map(part => part.text), ['⿲', '木', '木'])
// A mark after the last component belongs to that component's grapheme, which the sequence would split;
// a sequence longer than a form may be is no description. No character is lost either way.
assert.equal(scriptParts('⿰木木\u3099').map(part => part.text).join(''), '⿰木木\u3099')
assert.equal(scriptParts('⿰木木\u3099').length, 3)
assert.equal(scriptParts('⿰木木\uFE00\uFE01').map(part => part.text).join(''), '⿰木木\uFE00\uFE01')
assert.deepEqual(scriptParts('⿾'.repeat(64) + '木').map(part => part.text), ['⿾', '⿾'.repeat(63) + '木'])
assert.deepEqual(scriptParts('⿰木木\uFE00').map(part => part.text), ['⿰木木\uFE00'])
console.log('Identity display and script distinctions passed.')
