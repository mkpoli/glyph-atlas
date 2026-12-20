import { describe, expect, it } from 'bun:test'
import { dragSelection, normalizeRect, rectsIntersect, rememberedRows } from '../src/lib/selection.js'

describe('remembering selected rows across filters', () => {
  it('refreshes selected rows from the gallery and keeps rows it no longer shows', () => {
    const old = new Map([['a', { id: 'a', revision: 1 }], ['b', { id: 'b', revision: 1 }]])
    const seen = new Map([['a', { id: 'a', revision: 2 }], ['c', { id: 'c', revision: 1 }]])
    const next = rememberedRows(new Set(['a', 'b', 'c', 'gone']), old, seen)
    expect([...next.keys()]).toEqual(['a', 'b', 'c'])
    expect(next.get('a').revision).toBe(2)
    expect(next.get('b').revision).toBe(1)
    expect(next.get('c').revision).toBe(1)
  })

  it('drops a row once its id is deselected', () => {
    const old = new Map([['a', { id: 'a' }], ['b', { id: 'b' }]])
    expect([...rememberedRows(new Set(['b']), old, new Map()).keys()]).toEqual(['b'])
    expect(rememberedRows(new Set(), old, new Map()).size).toBe(0)
  })
})

describe('drag and marquee selection', () => {
  it('normalizes marquee rectangles regardless of drag direction', () => {
    expect(normalizeRect(120, 200, 40, 80)).toEqual({
      left: 40, top: 80, right: 120, bottom: 200, width: 80, height: 120,
    })
  })

  it('detects overlapping rectangles and rejects disjoint or edge-touching ones', () => {
    const marquee = { left: 10, top: 10, right: 100, bottom: 100 }
    expect(rectsIntersect(marquee, { left: 50, top: 50, right: 150, bottom: 150 })).toBe(true)
    expect(rectsIntersect(marquee, { left: 100, top: 10, right: 140, bottom: 50 })).toBe(false)
    expect(rectsIntersect(marquee, { left: 120, top: 120, right: 160, bottom: 160 })).toBe(false)
  })

  it('computes marquee replace, marquee additive, paint-add, and paint-remove selections', () => {
    const base = new Set(['a', 'b'])
    expect([...dragSelection(base, ['b', 'c'], { mode: 'marquee', additive: false })]).toEqual(['b', 'c'])
    expect([...dragSelection(base, ['b', 'c'], { mode: 'marquee', additive: true })]).toEqual(['a', 'b', 'c'])
    expect([...dragSelection(base, ['c', 'd'], { mode: 'paint-add' })]).toEqual(['a', 'b', 'c', 'd'])
    expect([...dragSelection(base, ['b', 'c'], { mode: 'paint-remove' })]).toEqual(['a'])
  })
})
