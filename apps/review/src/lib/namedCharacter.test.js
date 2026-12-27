import { expect, test } from 'bun:test'
import { namedCharacter } from './idsVariations.js'

test('a named form gives its character, and any other part gives none', () => {
  expect(['&VR-544A-02;', '&VR-5902-06;', '&VR-793B-01;'].map(namedCharacter)).toEqual(['告', '夂', '礻'])
  expect(['告', '&X-00050;', '&GW-cdp-89cc;', '', null, { op: '⿰', parts: [] }].map(namedCharacter)).toEqual(['', '', '', '', '', ''])
})
