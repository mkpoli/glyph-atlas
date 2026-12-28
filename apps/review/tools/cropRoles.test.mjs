import { expect, test, mock } from 'bun:test'
import { bookDefaultRoles, cropRole, defaultRoles, defaultRolesFor, hasRoles, inRoles, isAuxiliary, offeredRoles, roleCounts, roleName, readRoles, roleGroups, roleParam, toggleRole } from '../src/lib/cropRoles.js'
mock.module('../src/lib/i18n.svelte.js', () => ({ t: key => key }))
const { characterAddress, collectionAddress, graphemeAddress, structureAddress } = await import('../src/lib/addresses.js')

const heads = [{ role: 'headword' }]
const body = ['gloss', 'note', 'toc', 'heading', 'section-label', 'other'].map(role => ({ role }))
const unknown = [{}, { role: null }, { role: 'future' }]
const type = ['main', 'warichu', 'ruby', 'header'].map(role => ({ role }))
const all = [...heads, ...body, ...type, ...unknown]
const none = { headword: 0, nonheadword: 0, main: 0, warichu: 0, ruby: 0, header: 0, unclassified: 0 }

test('unfiltered explore shows all roles by default; book-filtered hides explicit non-headwords', () => {
  expect(roleCounts(all)).toEqual({ headword: 1, nonheadword: 6, main: 1, warichu: 1, ruby: 1, header: 1, unclassified: 3 })
  expect(unknown.map(cropRole)).toEqual(unknown.map(() => 'unclassified'))
  expect(defaultRolesFor(false)).toEqual(roleGroups)
  expect(defaultRolesFor(true)).toEqual(bookDefaultRoles)
  expect(all.filter(item => inRoles(item, readRoles(null)))).toEqual(all)
  expect(all.filter(item => inRoles(item, readRoles(null, true)))).toEqual([...heads, ...type.slice(0, 2), ...unknown])
  expect(all.filter(item => inRoles(item, ['nonheadword']))).toEqual(body)
  expect(all.filter(item => inRoles(item, roleGroups))).toEqual(all)
})

test('a mixed run respects all of its crop roles', () => {
  const run = { origin: 'run', crops: [...heads, ...body] }
  expect(roleCounts([], [run])).toEqual({ ...none, headword: 1, nonheadword: 6 })
  expect(inRoles(run, bookDefaultRoles)).toBe(false)
  expect(inRoles(run, defaultRoles)).toBe(true)
})

test('gallery links preserve role choices and keep default URLs clean', () => {
  expect(readRoles('headword,invalid')).toEqual(defaultRoles)
  expect(readRoles('headword,invalid', true)).toEqual(bookDefaultRoles)
  expect(roleParam([...defaultRoles].reverse())).toBe('')
  expect(roleParam([...bookDefaultRoles].reverse(), true)).toBe('')
  expect(roleParam(roleGroups, true)).toBe('all')
  for (let mask = 1; mask < 1 << roleGroups.length; mask++) {
    const selected = roleGroups.filter((_, i) => mask & (1 << i))
    const shown = { roles: roleParam(selected) }
    for (const path of [collectionAddress(shown), characterAddress('U+6728', shown),
      graphemeAddress('U+6728', '木', shown), structureAddress('tree', '', shown)]) {
      const query = new URL(path, 'https://example.org').searchParams
      expect(readRoles(query.get('roles'))).toEqual(selected)
    }
    const bookShown = { work: 'dict:1', roles: roleParam(selected, true) }
    const bookQuery = new URL(collectionAddress(bookShown), 'https://example.org').searchParams
    expect(readRoles(bookQuery.get('roles'), true)).toEqual(selected)
  }
})

test('a list offers the roles of its kind of book', () => {
  const of = (...roles) => offeredRoles(roleCounts(roles.map(role => ({ role }))))
  expect(of('headword', null)).toEqual(['headword', 'nonheadword', 'unclassified'])
  expect(of('ruby')).toEqual(['main', 'warichu', 'ruby', 'unclassified'])
  expect(of('main', 'header')).toEqual(['main', 'warichu', 'ruby', 'header', 'unclassified'])
  expect(of('header')).toEqual(['header', 'unclassified'])
  expect(of(null)).toEqual(roleGroups)
  expect(hasRoles(roleCounts(unknown))).toBe(false)
  expect(hasRoles(roleCounts([{ role: 'ruby' }]))).toBe(true)
})

test('turning over an offered role keeps addresses to the choices on show', () => {
  const dictionary = ['headword', 'nonheadword', 'unclassified'], type = ['main', 'warichu', 'ruby', 'unclassified']
  expect(toggleRole(bookDefaultRoles, 'unclassified', dictionary, bookDefaultRoles)).toEqual(['headword'])
  expect(toggleRole(['headword'], 'unclassified', dictionary, bookDefaultRoles)).toEqual(bookDefaultRoles)
  expect(toggleRole(bookDefaultRoles, 'ruby', type, bookDefaultRoles)).toEqual(roleGroups)
  expect(toggleRole(roleGroups, 'main', type)).toEqual(['warichu', 'ruby', 'unclassified'])
  expect(toggleRole(['ruby'], 'ruby', type)).toEqual(['ruby'])
})

test('body text and type roles are framed as text, headers and notes beside it', () => {
  expect(roleName({ role: 'gloss' })).toBe('gloss')
  expect(roleName({ role: 'ruby' })).toBe('ruby')
  expect([...heads, ...type, ...body].filter(isAuxiliary).map(item => item.role))
    .toEqual(['header', 'note', 'toc', 'heading', 'section-label', 'other'])
})
