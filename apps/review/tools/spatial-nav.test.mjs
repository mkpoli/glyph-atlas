import { describe, expect, it } from 'bun:test'
import { findSpatialCandidate } from '../src/lib/spatialNav.js'

const tile = (id, left, top, width = 80, height = 80, visible = true) => ({
  id,
  checkVisibility: () => visible,
  getBoundingClientRect: () => ({ left, top, right: left + width, bottom: top + height, width, height }),
})

describe('findSpatialCandidate', () => {
  const r0c0 = tile('0,0', 0, 0)
  const r0c1 = tile('0,1', 90, 0)
  const r0c2 = tile('0,2', 180, 0)
  const r1c0 = tile('1,0', 0, 90)
  const r1c1 = tile('1,1', 90, 90)
  const hidden = tile('hidden', 90, 0, 0, 0, false)
  const all = [r0c0, r0c1, r0c2, r1c0, r1c1, hidden]

  it('moves to aligned neighbours in each direction and ignores hidden elements', () => {
    expect(findSpatialCandidate(r0c0, all, 'ArrowRight')?.id).toBe('0,1')
    expect(findSpatialCandidate(r0c1, all, 'ArrowLeft')?.id).toBe('0,0')
    expect(findSpatialCandidate(r0c1, all, 'ArrowDown')?.id).toBe('1,1')
    expect(findSpatialCandidate(r1c1, all, 'ArrowUp')?.id).toBe('0,1')
  })

  it('returns null at grid boundaries so native scrolling stays unblocked', () => {
    expect(findSpatialCandidate(r0c0, all, 'ArrowLeft')).toBeNull()
    expect(findSpatialCandidate(r0c0, all, 'ArrowUp')).toBeNull()
    expect(findSpatialCandidate(r0c2, all, 'ArrowRight')).toBeNull()
    expect(findSpatialCandidate(r1c0, all, 'ArrowDown')).toBeNull()
  })

  it('falls back to nearest weighted candidate when a row is shorter', () => {
    expect(findSpatialCandidate(r0c2, all, 'ArrowDown')?.id).toBe('1,1')
  })
})
