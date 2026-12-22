import { describe, expect, it } from 'bun:test'
import { isPlaceholderChar } from './identity.js'
import { mergeStanding } from './formState.js'
import { groupForms } from './formOffers.js'

describe('isPlaceholderChar', () => {
  it('flags transcription placeholder symbols that are not real graphemes', () => {
    for (const ch of ['■', '□', '〓', '\uFFFD', ' ■ ']) {
      expect(isPlaceholderChar(ch)).toBe(true)
    }
  })

  it('allows real characters and IDS descriptions', () => {
    for (const ch of ['観', '觀', '𣁐', '⿰文見', 'あ', '']) {
      expect(isPlaceholderChar(ch)).toBe(false)
    }
    expect(isPlaceholderChar(null)).toBe(false)
  })
})

describe('mergeStanding', () => {
  it('preserves added board forms, folds, links, and order when merging live StructureDialog updates', () => {
    const prev = new Map([['观', { id: 'st:parent', label: '⿰又見', by: null, part: null }]])
    prev.order = ['st:parent']
    const live = new Map([
      ['观', { id: 'st:parent', label: '⿰又見', by: null, part: { id: 'st:child1', label: '⿰又见', by: ['u1'] } }],
      ['𣁐', { id: 'st:parent', label: '⿰又見', by: ['u1'], part: { id: 'st:child2', label: '⿰文見', by: ['u1'] } }],
    ])
    live.added = ['𣁐']
    live.folds = [
      { id: 'st:child1', label: '⿰又见', head: 'st:parent', root: 'st:parent', rootLabel: '⿰又見', by: ['u1'] },
      { id: 'st:child2', label: '⿰文見', head: 'st:parent', root: 'st:parent', rootLabel: '⿰又見', by: ['u1'] },
    ]
    const merged = mergeStanding(prev, live)
    expect(merged.get('𣁐')?.part?.label).toBe('⿰文見')
    expect(merged.added).toEqual(['𣁐'])
    expect(merged.folds).toHaveLength(2)
    expect(merged.order).toEqual(['st:parent'])
  })

  it('clears added forms when live StructureDialog explicitly empties added', () => {
    const prev = new Map([['𣁐', { id: 'st:child2', label: '⿰文見', by: null, part: null }]])
    prev.added = ['𣁐']
    const live = new Map()
    live.added = []
    const merged = mergeStanding(prev, live)
    expect(merged.added).toBeUndefined()
  })

  it('renders a board-added nested form under its parent structure group in groupForms', () => {
    const structureOf = new Map([
      ['观', { id: 'st:parent', label: '⿰又見', by: null, part: { id: 'st:child1', label: '⿰又见', by: ['u1'] } }],
      ['𣁐', { id: 'st:parent', label: '⿰又見', by: ['u1'], part: { id: 'st:child2', label: '⿰文見', by: ['u1'] } }],
    ])
    structureOf.added = ['𣁐']
    const bar = [{ char: '观' }, ...structureOf.added.map(char => ({ char }))]
    const groups = groupForms(bar, { structureOf })
    expect(groups).toHaveLength(1)
    expect(groups[0].label).toBe('⿰又見')
    expect(groups[0].blocks.map(b => b.label)).toEqual(['⿰又見', '⿰又见', '⿰文見'])
    expect(groups[0].blocks[2].forms.map(f => f.char)).toEqual(['𣁐'])
  })
})
