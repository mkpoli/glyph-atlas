import { describe, expect, it } from 'bun:test'
import { ALIASES, CODES, KEYS, dropAction, promote, isComponent, isDescription, isLetter, isSequence, namingOperator, OPERATORS, clear, leaves, neighbor, nextEmpty, parse, partAt, paths, rangeToken, reorderSiblings, siblings, swapOp, swapParts, swappable, tokenize, unalias, unwrap, wrap, write } from '../src/lib/ids.js'

const tree = text => parse(text, { open: true }).tree

describe('a draft read as the editor reads it', () => {
  it('reads ⬚ and the parts still missing at the end as empty slots', () => {
    expect(tree('⿰亻')).toEqual({ op: '⿰', parts: ['亻', null] })
    expect(tree('⿰⬚木')).toEqual({ op: '⿰', parts: [null, '木'] })
    expect(tree('⿰＋木')).toEqual({ op: '⿰', parts: [null, '木'] })
    expect(tree('')).toBeNull()
    expect(tree('木')).toBe('木')
  })
  it('still names what is wrong', () => {
    expect(parse('⿰亻木林', { open: true }).problem).toBe('extra')
    expect(parse('⿰亻!', { open: true }).problem).toBe('component')
  })
  it('holds letters and digits in a draft, which the preview draws', () => {
    expect(tree('⿸广⿰KO')).toEqual({ op: '⿸', parts: ['广', { op: '⿰', parts: ['K', 'O'] }] })
    for (const char of ['a', '0', 'Ω', 'Ж', 'あ', '가', 'ㄱ', 'Ｋ']) {
      expect(isLetter(char)).toBe(true)
      expect(tree(`⿰木${char}`).parts[1]).toBe(char)
    }
    for (const char of ['!', '\u3164', 'ꙮ']) expect(isLetter(char)).toBe(false)
  })
  it('leaves a saved description as strict as before', () => {
    expect(parse('⿸广⿰KO').problem).toBe('component')
    expect(isComponent('K')).toBe(false)
    expect(parse('⿰亻').problem).toBe('missing')
    expect(parse('木').problem).toBe('character')
    expect(parse('⿰？木').tree).toEqual({ op: '⿰', parts: ['？', '木'] })
  })
  it('returns false from isSequence and isDescription for non-string values such as structure-claim objects', () => {
    for (const value of [null, undefined, 0, {}, { structure: null, state: 'unresolved', label: null, target: { state: 'unresolved' } }]) {
      expect(isSequence(value)).toBe(false)
      expect(isDescription(value)).toBe(false)
    }
    expect(isSequence('⿰亻木')).toBe(true)
    expect(isDescription('⿰亻木')).toBe(true)
  })
  it('keeps ？, the part no character names, apart from an empty slot', () => {
    expect(tree('⿰？木')).toEqual({ op: '⿰', parts: ['？', '木'] })
    expect(parse('⿰？木').problem).toBeUndefined()
  })
  it('writes an empty slot as ⬚, which no saved description takes', () => {
    for (const text of ['⿰⿱匕失⿱コ疋', '⿲亻⬚木', '⿲亻？木', '⿾疋', '⿻⬚⬚']) expect(write(tree(text))).toBe(text)
    expect(write(null)).toBe('⬚')
    expect(parse('⿰⬚木').problem).toBe('component')
    expect(parse('⿰＋木').problem).toBe('component')
    expect(write(tree('⿰＋木'))).toBe('⿰⬚木')
  })
})

describe('ASCII operator names', () => {
  it('name each operator but 〾 once', () => {
    const named = Object.values(ALIASES)
    expect(new Set(named).size).toBe(named.length)
    expect(OPERATORS.map(([op]) => op).filter(op => !named.includes(op))).toEqual(['〾'])
  })
  it('are written as their operators, read from the left', () => {
    expect(unalias('LR亻UD匕失')).toBe('⿰亻⿱匕失')
    expect(unalias('LLR')).toBe('⿲R')
    expect(unalias('RDOCXXMIROSU')).toBe('⿸⿴⿻⿾⿿㇯')
  })
  it('are read in lower case when the whole run is names', () => {
    expect(unalias('lr亻ud匕失')).toBe('⿰亻⿱匕失')
    expect(unalias('Rd广')).toBe('⿸广')
    expect(unalias('lrx')).toBe('lrx')
  })
  it('know a name still being typed', () => {
    expect(namingOperator('⿰木L')).toBe(true)
    expect(namingOperator('⿰木l')).toBe(true)
    expect(namingOperator('⿰木a')).toBe(false)
    expect(namingOperator('⿰木')).toBe(false)
  })
})

describe('the editor verbs', () => {
  const t = tree('⿰亻⿱七木')
  it('split a slot: the part first, then empty slots', () => {
    expect(write(wrap('⿲', '木'))).toBe('⿲木⬚⬚')
    expect(wrap('⿾', '疋')).toEqual({ op: '⿾', parts: ['疋'] })
  })
  it('swap an operator and keep its parts', () => {
    expect(write(swapOp(t, [1], '⿻').tree)).toBe('⿰亻⿻七木')
    expect(write(swapOp(t, [], '⿲').tree)).toBe('⿲亻⿱七木⬚')
    expect(write(swapOp(tree('⿲亻木⬚'), [], '⿰').tree)).toBe('⿰亻木')
  })
  it('flatten a nested same-axis binary chain when swapping to a ternary operator', () => {
    expect(write(swapOp(tree('⿱⿱木人口'), [], '⿳').tree)).toBe('⿳木人口')
    expect(write(swapOp(tree('⿱木⿱人口'), [], '⿳').tree)).toBe('⿳木人口')
    expect(write(swapOp(tree('⿰⿰亻木口'), [], '⿲').tree)).toBe('⿲亻木口')
    expect(write(swapOp(tree('⿰亻⿰木口'), [], '⿲').tree)).toBe('⿲亻木口')
    expect(write(swapOp(tree('⿱⿱木人口'), [], '⿲').tree)).toBe('⿲木人口')
    expect(write(swapOp(tree('⿰亻⿱⿱木人口'), [1], '⿳').tree)).toBe('⿰亻⿳木人口')
    expect(write(swapOp(tree('⿱⿱木人⬚'), [], '⿳').tree)).toBe('⿳木人⬚')
    expect(write(swapOp(tree('⿱⿱木人⿱口日'), [], '⿳').tree)).toBe('⿳⿱木人⿱口日⬚')
  })
  it('refuse a swap that would drop a filled part unless drop is enabled', () => {
    expect(swapOp(tree('⿲亻木口'), [], '⿰')).toEqual({ problem: 'drop' })
    expect(swapOp(t, [1], '⿾')).toEqual({ problem: 'drop' })
    expect(write(swapOp(tree('⿲亻木口'), [], '⿰', { drop: true }).tree)).toBe('⿰亻木')
    expect(write(swapOp(tree('⿲亻⬚口'), [], '⿰', { drop: true }).tree)).toBe('⿰亻口')
  })
  it('reorder siblings and swap parts across branches', () => {
    expect(siblings([0], [1])).toBe(true)
    expect(siblings([0], [1, 0])).toBe(false)
    expect(swappable([0], [1, 0])).toBe(true)
    expect(swappable([1], [1, 0])).toBe(false)
    expect(swappable([], [0])).toBe(false)
    expect(neighbor(t, [1, 0], 1)).toEqual([1, 1])
    expect(neighbor(t, [1, 0], -1)).toBeNull()
    expect(write(reorderSiblings(t, [0], [1]))).toBe('⿰⿱七木亻')
    expect(write(reorderSiblings(tree('⿲亻木口'), [2], [0]))).toBe('⿲口亻木')
    expect(write(swapParts(t, [0], [1, 1]))).toBe('⿰木⿱七亻')
    expect(swapParts(t, [1], [1, 0])).toBe(t)
  })
  it('put a dragged part in the place of a node that holds it, dropping only empty slots', () => {
    const lone = tree('⿰亻⿱⿰⬚木⬚')
    expect(dropAction(lone, [1, 0, 1], [1, 0])).toBe('promote')
    expect(write(promote(lone, [1, 0, 1], [1, 0]))).toBe('⿰亻⿱木⬚')
    expect(write(promote(lone, [1, 0, 1], [1]))).toBe('⿰亻木')
    expect(write(promote(tree('⿾⿱七木'), [0], []))).toBe('⿱七木')
    expect(write(promote(tree('⿰木⿱⬚⬚'), [0], []))).toBe('木')
    // 亻 would be lost with the root, and an empty slot has nothing to put there.
    expect(dropAction(lone, [1, 0, 1], [])).toBeNull()
    expect(promote(lone, [1, 0, 1], [])).toBe(lone)
    expect(dropAction(lone, [1, 0, 0], [1, 0])).toBeNull()
    // Not onto itself, nor onto a part inside it.
    expect(dropAction(lone, [1, 0], [1, 0])).toBeNull()
    expect(dropAction(lone, [1], [1, 0])).toBeNull()
  })
  it('name what any other drop does', () => {
    expect(dropAction(t, [0], [1])).toBe('reorder')
    expect(dropAction(t, [0], [1, 1])).toBe('swap')
    expect(dropAction(tree('⿲亻木⬚'), [0], [2])).toBe('swap')
  })
  it('map a sequence field selection to its smallest covering tree part', () => {
    const seq = '⿰𠤕⿱龴疋'
    const spans = tokenize(seq)
    // ⿰ (0..1), 𠤕 (1..3, surrogate pair), ⿱ (3..4), 龴 (4..5), 疋 (5..6)
    expect(rangeToken(spans, 1, 3)?.path).toEqual([0])
    expect(rangeToken(spans, 5, 6)?.path).toEqual([1, 1])
    expect(rangeToken(spans, 3, 6)?.path).toEqual([1])
    expect(rangeToken(spans, 3, 4)?.path).toEqual([1])
    expect(rangeToken(spans, 2, 2)).toBeNull()
    const ivs = '⿺辶\u{E0101}禺\u{E0101}'
    expect(rangeToken(tokenize(ivs), 1, 4)?.path).toEqual([0])
    // Hangul jamo stay aligned with parse() rather than grouping into syllables
    const jamo = '⿰\u1100\u1161'
    expect(rangeToken(tokenize(jamo), 2, 3)?.path).toEqual([1])
  })
  it('remove one level, keeping the first part that is filled', () => {
    expect(write(unwrap(t, [1]))).toBe('⿰亻七')
    expect(write(unwrap(tree('⿰⬚木'), []))).toBe('木')
    expect(unwrap(tree('⿰⬚⬚'), [])).toBeNull()
    expect(unwrap(t, [0])).toBe(t)
  })
  it('clear a slot', () => {
    expect(write(clear(t, [1, 0]))).toBe('⿰亻⿱⬚木')
    expect(clear(t, [])).toBeNull()
  })
})

describe('moving through a tree', () => {
  const t = tree('⿰⬚⿱七⬚')
  it('steps through every part in reading order', () => {
    expect(paths(t)).toEqual([[], [0], [1], [1, 0], [1, 1]])
    expect(leaves(t).map(leaf => leaf.char)).toEqual([null, '七', null])
    expect(partAt(t, [1, 1])).toBeNull()
  })
  it('finds the next empty slot, coming round', () => {
    expect(nextEmpty(t)).toEqual([0])
    expect(nextEmpty(t, [0])).toEqual([1, 1])
    expect(nextEmpty(t, [1, 1])).toEqual([0])
    expect(nextEmpty(tree('⿰亻木'))).toBeNull()
  })
})

describe('operator keys', () => {
  it('run along the number row, then q to y', () => {
    expect(KEYS['1']).toBe('⿰')
    expect(KEYS['=']).toBe('⿻')
    expect(KEYS.t).toBe('㇯')
    expect(KEYS.y).toBe('〾')
    expect(Object.keys(KEYS)).toHaveLength(OPERATORS.length)
    expect(CODES.Digit1).toBe('⿰')
    expect(CODES.Equal).toBe('⿻')
    expect(CODES.KeyY).toBe('〾')
    expect(Object.values(CODES).sort()).toEqual(Object.values(KEYS).sort())
  })
})

it('keeps each named 幺 and numbered operand together at its UTF-16 path', () => {
  const text = '⿰𦃃⿳亠⿴{11}&VR-5E7A-02;十'
  expect(write(tree(text))).toBe(text)
  const part = tokenize(text).find(t => t.path.join('.') === '1.1.1')
  expect(text.slice(part.start, part.end)).toBe('&VR-5E7A-02;')
  expect(parse('⿱&VR-missing;木').problem).toBe('component')
})
