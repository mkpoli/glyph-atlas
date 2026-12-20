import { describe, expect, it } from 'bun:test'
import { selectionChars } from './identity.js'

describe('selectionChars', () => {
  it('reads one character per crop, its claimed grapheme first', () => {
    expect(selectionChars([{ label: '率' }, { written_character: '率' }, { label: '卛', grapheme: { code_point: 'U+7387' } }])).toEqual(['率'])
  })
  it('keeps each written character apart', () => {
    expect(selectionChars([{ label: '率' }, { label: '卒' }])).toEqual(['率', '卒'])
  })
  it('reads an unassigned crop with no grapheme as unshared', () => {
    expect(selectionChars([{ label: '率' }, { identity_status: 'unassigned' }])).toEqual(['率', ''])
  })
})
