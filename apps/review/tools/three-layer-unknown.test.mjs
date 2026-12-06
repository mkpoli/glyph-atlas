import { describe, expect, it } from 'bun:test'
import { claimedGrapheme, graphemeState, isGraphemeUnknown, readAs, UNRESOLVED, withGraphemeClaim } from '../src/lib/identity.js'
import { builtAs, formOf, structureState } from '../src/lib/formState.js'

describe('three-layer unknown states', () => {
  it('recognises an unresolved grapheme claim without filing a named grapheme', () => {
    const crop = { id: 'c1', label: '峰', written_character: '峰', grapheme: 'U+5CF0' }
    const claim = { status: 'asserted', values: [{ state: UNRESOLVED, by: ['reader'] }], by: ['reader'] }
    const updated = withGraphemeClaim(crop, claim, 'U+5CF0')
    expect(claimedGrapheme(updated)).toBeNull()
    expect(graphemeState(updated)).toBe(UNRESOLVED)
    expect(isGraphemeUnknown(updated)).toBe(true)
    expect(readAs(updated)).toBeNull()
    expect(updated.grapheme).toBe('U+5CF0')
  })

  it('treats built_as unresolved as a structure-layer state that clears formOf until a form is named', () => {
    const crop = {
      id: 'c1',
      label: '峰',
      written_character: '峰',
      structure: { status: 'asserted', values: [{ state: UNRESOLVED, by: ['reader'] }], by: ['reader'] },
    }
    expect(builtAs(crop)).toEqual([{ state: UNRESOLVED, by: ['reader'] }])
    expect(structureState(crop)).toBe(UNRESOLVED)
    expect(formOf(crop)).toBe('')

    // Once a concrete form is claimed on has_form, it takes precedence over built_as unresolved.
    const formed = { ...crop, form: { status: 'asserted', values: [{ form: 'fm:1', text: '峯' }], by: ['other'] } }
    expect(builtAs(formed)).toEqual([])
    expect(structureState(formed)).toBeNull()
    expect(formOf(formed)).toBe('峯')
  })

  it('distinguishes named structure (form unknown) from structure unresolved', () => {
    const crop = {
      id: 'c1',
      label: '峰',
      written_character: '峰',
      structure: { status: 'asserted', values: [{ structure: 'st:abc', label: '⿱山夆', by: ['reader'] }], by: ['reader'] },
    }
    expect(builtAs(crop)).toEqual([{ structure: 'st:abc', label: '⿱山夆', by: ['reader'] }])
    expect(structureState(crop)).toBeNull()
    expect(formOf(crop)).toBe('')
  })
})
