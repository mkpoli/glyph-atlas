import { describe, expect, it } from 'bun:test'
import { matchesLayerFilter } from '../src/lib/unknownStates.js'
import { consumeEditedCrops, rememberEditedCrop } from '../src/lib/keptViews.js'

describe('matchesLayerFilter', () => {
  const assigned = { id: 'a', label: '漢', written_character: '漢', grapheme: 'U+6F22', identity_status: 'assigned' }
  const unassigned = { id: 'b', label: 'Unassigned', written_character: null, grapheme: 'U+6F22', identity_status: 'unassigned' }
  const unlabelled = { id: 'c', label: '', written_character: null, grapheme: null, identity_status: 'unassigned' }
  const structureOnly = { id: 'd', label: '漢', written_character: '漢', grapheme: 'U+6F22', identity_status: 'assigned',
    structure: { status: 'asserted', values: [{ structure: 'st:1', label: '⿰氵𦰩' }] } }
  const withForm = { ...structureOnly, id: 'e', form: { status: 'asserted', values: [{ form: 'fm:1', text: '漢' }] } }
  const unknownG = { id: 'f', label: '', written_character: null, grapheme: null, identity_status: 'unassigned',
    grapheme_claim: { status: 'asserted', values: [{ state: 'unresolved' }] } }

  it('distinguishes assigned, unassigned, unlabelled, structure-only, and unknown crops', () => {
    expect(matchesLayerFilter(assigned, { g: 'has', fm: 'has' })).toBe(true)
    expect(matchesLayerFilter(assigned, { g: 'has', fm: 'none' })).toBe(false)

    expect(matchesLayerFilter(unassigned, { g: 'has', fm: 'none' })).toBe(true)
    expect(matchesLayerFilter(unassigned, { g: 'has', fm: 'has' })).toBe(false)

    expect(matchesLayerFilter(unlabelled, { g: 'none', fm: 'none' })).toBe(true)
    expect(matchesLayerFilter(unlabelled, { g: 'has' })).toBe(false)

    expect(matchesLayerFilter(structureOnly, { st: 'has', fm: 'none' })).toBe(true)
    expect(matchesLayerFilter(structureOnly, { st: 'has', fm: 'unknown' })).toBe(true)
    expect(matchesLayerFilter(structureOnly, { st: 'has', fm: 'has' })).toBe(false)

    expect(matchesLayerFilter(withForm, { st: 'has', fm: 'has' })).toBe(true)
    expect(matchesLayerFilter(withForm, { st: 'has', fm: 'none' })).toBe(false)

    expect(matchesLayerFilter(unknownG, { g: 'unknown' })).toBe(true)
    expect(matchesLayerFilter(unknownG, { g: 'has' })).toBe(false)
  })
})

describe('edited crop tracking across snapshot restores', () => {
  it('remembers and consumes edited crop ids once', () => {
    consumeEditedCrops()
    rememberEditedCrop('c1')
    rememberEditedCrop('c2')
    rememberEditedCrop('c1')
    expect(consumeEditedCrops()).toEqual(['c1', 'c2'])
    expect(consumeEditedCrops()).toEqual([])
  })
})
