import { expect, test } from 'bun:test'
import { damageCause } from '../src/lib/sourceDamage.js'

test('clearing a reader mark on an ordinary crop removes the badge', () => {
  expect(damageCause({})).toBeNull()
  expect(damageCause({ insect_damage: true })).toBe('insect')
  expect(damageCause({ insect_damage: false })).toBeNull()
})

test('a cause decision leaves the source loss and its citation intact', () => {
  const source_damage = Object.freeze({ cause: 'insect', unrecoverable: true, reconstruction: { reading: '鼖' } })
  expect(damageCause({ source_damage })).toBe('insect')
  expect(damageCause({ source_damage, insect_damage: false })).toBe('unknown')
  expect(damageCause({ source_damage, insect_damage: true })).toBe('insect')
  expect(damageCause({ source_damage: { cause: 'unknown' }, insect_damage: true })).toBe('insect')
})
