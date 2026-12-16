import { expect, test, mock } from 'bun:test'
import { cropRole, inRoles, defaultRoles, roleCounts, readRoles, roleGroups, roleParam } from '../src/lib/cropRoles.js'
mock.module('../src/lib/i18n.svelte.js', () => ({ t: key => key }))
const { characterAddress, collectionAddress, graphemeAddress, structureAddress } = await import('../src/lib/addresses.js')

const heads = [{ role: 'headword' }]
const body = ['gloss', 'note', 'header', 'toc', 'heading', 'section-label', 'other'].map(role => ({ role }))
const unknown = [{}, { role: null }, { role: 'future' }]
const all = [...heads, ...body, ...unknown]

test('only explicit non-headwords are hidden on first visit', () => {
  expect(roleCounts(all)).toEqual({ headword: 1, nonheadword: 7, unclassified: 3 })
  expect(unknown.map(cropRole)).toEqual(unknown.map(() => 'unclassified'))
  expect(all.filter(item => inRoles(item, readRoles(null)))).toEqual([...heads, ...unknown])
  expect(all.filter(item => inRoles(item, ['nonheadword']))).toEqual(body)
  expect(all.filter(item => inRoles(item, roleGroups))).toEqual(all)
})

test('a mixed run respects all of its crop roles', () => {
  const run = { origin: 'run', crops: [...heads, ...body] }
  expect(roleCounts([], [run])).toEqual({ headword: 1, nonheadword: 7, unclassified: 0 })
  expect(inRoles(run, defaultRoles)).toBe(false)
  expect(inRoles(run, roleGroups)).toBe(true)
})

test('gallery links preserve role choices and keep default URLs clean', () => {
  expect(readRoles('headword,invalid')).toEqual(defaultRoles)
  expect(roleParam([...defaultRoles].reverse())).toBe('')
  for (let mask = 1; mask < 8; mask++) {
    const selected = roleGroups.filter((_, i) => mask & (1 << i))
    const shown = { roles: roleParam(selected) }
    for (const path of [collectionAddress(shown), characterAddress('U+6728', shown),
      graphemeAddress('U+6728', '木', shown), structureAddress('tree', '', shown)]) {
      const query = new URL(path, 'https://example.org').searchParams
      expect(readRoles(query.get('roles'))).toEqual(selected)
    }
  }
})
