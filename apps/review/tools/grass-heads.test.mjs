import { describe, expect, it } from 'bun:test'
import { drawnHeads } from '../src/lib/grassHeads.js'

describe('a character\'s sequence beside its glyph', () => {
  it('writes the grass head its Sans glyph splits as the split figure', () => {
    expect(drawnHeads('菄', '⿱艹東')).toBe('⿱艹\u{E0102}東')
  })
  it('keeps a joined head, another sequence, and the Serif face as they are', () => {
    expect(drawnHeads('花', '⿱艹化')).toBe('⿱艹化')
    expect(drawnHeads('菄', '⿱艸東')).toBe('⿱艸東')
    expect(drawnHeads('菄', '⿱艹東', 'serif')).toBe('⿱艹東')
  })
})
