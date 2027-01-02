import { expect, test } from 'bun:test'
import { parseChain } from 'han-compose/src/stroke-chain.js'
import { STROKE_CHAINS } from 'han-compose/src/tree.js'
import strokeNames from '../../../../data/vocab/stroke-names.json'
import { isStrokeChain } from '../../../cloudflare/src/idsOperators.ts'
import { isDescription, parse, unalias } from './ids.js'

const WAVE = '#(-◟-◞◜◝-◟-◞)'

test('a stroke chain is one part of a description', () => {
  expect(parse(`⿱⿰力乚${WAVE}`)).toEqual({ tree: { op: '⿱', parts: [{ op: '⿰', parts: ['力', '乚'] }, WAVE] } })
  for (const chain of ['#(-㇀)', '#(HS)', '#(HS一)', `#(${'一'.repeat(45)})`]) expect(isDescription(`⿰木${chain}`)).toBe(true)
  expect(parse('⿰木#(口一)')).toEqual({ problem: 'component' })
})

test('the letters of a chain are no operator names', () => {
  expect(unalias('LR木#(LRSU)')).toBe('⿰木#(LRSU)')
})

// 〇 is no component of a description here, so its chain keeps its own spelling.
test('the chains that name a character are those of the composer', () => {
  const { '◟◜◝◞z': zero, ...named } = STROKE_CHAINS
  expect(zero).toBe('〇')
  expect(strokeNames).toEqual(named)
})

test('the chains a description may hold are those the composer reads', () => {
  const pieces = [...'一丨丿乀丶乁乙乚乛亅𠃊𠃋𠃌𠃍𠃑𠄌𠄎⺄◝◞◟◜木口-bzxHSPNDTZJWQgwabcd',
    ...Array.from({ length: 0x31E6 - 0x31C0 }, (_, i) => String.fromCodePoint(0x31C0 + i)), 'x1', 'x0', ...Object.keys(strokeNames)]
  let seed = 7
  const pick = n => { seed = seed * 48271 % 2147483647; return seed % n }
  const differ = []
  let read = 0
  for (let i = 0; i < 20000; i++) {
    const chain = `#(${Array.from({ length: 1 + pick(5) }, () => pieces[pick(pieces.length)]).join('')})`
    const drawn = parseChain(chain) !== null
    if (drawn) read++
    if (isStrokeChain(chain) !== drawn) differ.push(chain)
  }
  expect(differ).toEqual([])
  expect(read).toBeGreaterThan(1000)
})
