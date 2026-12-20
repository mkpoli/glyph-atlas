import { describe, expect, it } from 'bun:test'

const { UNKNOWN_LAYERS, unknownLayerLabel, isUnknownLayer } = await import('../src/lib/unknownStates.js')
const crop = extra => ({ id: 'a', label: 'あ', ...extra })

describe('unknown layers', () => {
  it('names the three layers with existing interface strings', () => {
    expect(UNKNOWN_LAYERS).toEqual(['grapheme', 'structure', 'form'])
    expect(UNKNOWN_LAYERS.map(unknownLayerLabel)).toEqual(['grapheme.unknown', 'form.structureUnknown', 'form.structureOnly'])
  })

  it('matches each layer by its current claim and keeps named forms in charge', () => {
    const grapheme = crop({ grapheme_claim: { status: 'asserted', values: [{ state: 'unresolved' }] } })
    const structure = crop({ structure: { status: 'asserted', values: [{ state: 'unresolved' }] } })
    const structureOnly = crop({ structure: { status: 'asserted', values: [{ structure: 'st:x', label: '⿰口口' }] } })
    const formUnknown = crop({ form: { status: 'asserted', values: [{ state: 'unreadable' }] } })
    const named = crop({ structure: { status: 'asserted', values: [{ structure: 'st:x' }] },
      form: { status: 'asserted', values: [{ form: 'fm:y', text: 'あ' }] } })
    const disputed = crop({ structure: { status: 'disputed', values: [{ structure: 'st:x' }] } })
    expect(isUnknownLayer(grapheme, 'grapheme')).toBe(true)
    expect(isUnknownLayer(grapheme, 'structure')).toBe(false)
    expect(isUnknownLayer(structure, 'structure')).toBe(true)
    expect(isUnknownLayer(structure, 'form')).toBe(false)
    expect(isUnknownLayer(structureOnly, 'structure')).toBe(false)
    expect(isUnknownLayer(structureOnly, 'form')).toBe(true)
    expect(isUnknownLayer(formUnknown, 'form')).toBe(true)
    expect(isUnknownLayer(named, 'structure')).toBe(false)
    expect(isUnknownLayer(named, 'form')).toBe(false)
    expect(isUnknownLayer(disputed, 'structure')).toBe(false)
  })
})
