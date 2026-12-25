import { expect, test } from 'bun:test'
import { nearestForms } from './nearForms.js'
import { parse } from './ids.js'

const tree = text => parse(text, { open: true }).tree
const inside = { 單: '⿱吅甲', 真: '⿱十具' }
const describe = part => inside[part] ? tree(inside[part]) : null
const near = (form, listed) => nearestForms(tree(form), listed.map(text => ({ text, tree: tree(text) })), describe).map(item => item.text)

test('the closest forms come first and unrelated ones are left out', () => {
  expect(near('⿱吅甲', ['眞', '⿱口甲', '⿱⿱吅田十'])).toEqual(['⿱口甲', '⿱⿱吅田十'])
})

test('a component is compared by its own description', () => {
  expect(near('⿱吅甲', ['⿱口甲', '單'])[0]).toBe('單')
  expect(near('真', ['⿱十具'])).toEqual(['⿱十具'])
})
