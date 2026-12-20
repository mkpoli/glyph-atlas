import { describe, expect, it } from 'bun:test'
import { claimedGrapheme, graphemeState, isGraphemeUnknown, readAs, UNRESOLVED, withGraphemeClaim } from '../src/lib/identity.js'
import { builtAs, formOf, hasSelectedForm, isCheckedCrop, structureState } from '../src/lib/formState.js'
import { groupCropsByStructure } from '../src/lib/structureCrops.js'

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

  it('places built_as unresolved crops in a distinct Unknown structure group ahead of unstructured crops', () => {
    const items = [
      { id: 'c-none', label: '?', written_character: null, identity_status: 'unassigned' },
      { id: 'c-unk', label: '峰', written_character: '峰', structure: { status: 'asserted', values: [{ state: UNRESOLVED, by: ['r'] }] } },
      { id: 'c-named', label: '峰', written_character: '峰' },
    ]
    const structureOf = new Map([['峰', { id: 'st:beside', label: '⿰山夆' }]])
    const sections = groupCropsByStructure(items, structureOf, ['峰'])
    expect(sections.map(s => ({ id: s.structure?.id ?? null, unresolved: Boolean(s.structure?.unresolved), ids: s.items.map(i => i.id) }))).toEqual([
      { id: 'st:beside', unresolved: false, ids: ['c-named'] },
      { id: '__unresolved__', unresolved: true, ids: ['c-unk'] },
      { id: null, unresolved: false, ids: ['c-none'] },
    ])
  })

  it('marks checked crops and explicit form or structure claims as having a selected form state', () => {
    // Checked crop with confirmed character (no explicit form claim)
    expect(isCheckedCrop({ id: 'c1', state: 'checked', written_character: '峰' })).toBe(true)
    expect(hasSelectedForm({ id: 'c1', state: 'checked', written_character: '峰' })).toBe(true)

    // Verified repair (not withheld, and not superseded by flagged/hard/stale) counts as checked
    expect(isCheckedCrop({ id: 'c2', repair: { verified: true }, written_character: '峰' })).toBe(true)
    expect(hasSelectedForm({ id: 'c2', repair: { verified: true }, written_character: '峰' })).toBe(true)
    expect(isCheckedCrop({ id: 'c3', repair: { verified: true, withheld: true }, written_character: '峰' })).toBe(false)
    expect(hasSelectedForm({ id: 'c3', repair: { verified: true, withheld: true }, written_character: '峰' })).toBe(false)
    for (const state of ['flagged', 'hard', 'stale']) {
      expect(isCheckedCrop({ id: `c-${state}`, state, repair: { verified: true }, written_character: '峰' })).toBe(false)
      expect(hasSelectedForm({ id: `c-${state}`, state, repair: { verified: true }, written_character: '峰' })).toBe(false)
    }

    // Checked crop with structure-only or structure-unknown (？) claim
    expect(hasSelectedForm({ id: 'c4', state: 'checked', written_character: '峰', structure: { status: 'asserted', values: [{ structure: 'st:abc', label: '⿱山夆', by: ['r'] }] } })).toBe(true)
    expect(hasSelectedForm({ id: 'c5', state: 'checked', written_character: '峰', structure: { status: 'asserted', values: [{ state: UNRESOLVED, by: ['r'] }] } })).toBe(true)

    // Unchecked crop with explicit form or structure claim reflects that state
    expect(hasSelectedForm({ id: 'c6', state: 'pending', written_character: '峰', form: { status: 'asserted', values: [{ text: '峯' }] } })).toBe(true)
    expect(hasSelectedForm({ id: 'c7', state: 'pending', written_character: '峰', structure: { status: 'asserted', values: [{ state: UNRESOLVED, by: ['r'] }] } })).toBe(true)

    // Unchecked crop with only default character label, disputed form, or unassigned crop does not
    expect(hasSelectedForm({ id: 'c8', state: 'pending', written_character: '峰' })).toBe(false)
    expect(hasSelectedForm({ id: 'c9', state: 'checked', written_character: '峰', form: { status: 'disputed', values: [{ text: '峰' }, { text: '峯' }] } })).toBe(false)
    expect(hasSelectedForm({ id: 'c10', state: 'checked', identity_status: 'unassigned' })).toBe(false)
  })
})
