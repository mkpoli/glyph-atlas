import { describe, expect, it } from 'bun:test'
import {
  boxEdgeDistance,
  buildMergePayload,
  canAddToMerge,
  checkMergeProximity,
  evaluateMergeSelection,
  unionCropBoxes,
} from './cropMerge.js'

describe('cropMerge helpers', () => {
  it('computes the integer union bounding box of split crops', () => {
    expect(unionCropBoxes([
      { x: 20, y: 10, w: 40, h: 25 },
      { x: 18, y: 35, w: 44, h: 30 },
    ])).toEqual({ x: 18, y: 10, w: 44, h: 55 })
    expect(unionCropBoxes([null, undefined])).toBeNull()
  })

  it('computes edge-to-edge distance between boxes', () => {
    // Overlapping or touching boxes have distance 0.
    expect(boxEdgeDistance({ x: 10, y: 10, w: 30, h: 30 }, { x: 40, y: 10, w: 20, h: 30 })).toBe(0)
    expect(boxEdgeDistance({ x: 10, y: 10, w: 30, h: 30 }, { x: 25, y: 20, w: 30, h: 30 })).toBe(0)
    // Horizontal gap of 12px.
    expect(boxEdgeDistance({ x: 10, y: 10, w: 30, h: 30 }, { x: 52, y: 10, w: 30, h: 30 })).toBe(12)
    // Diagonal gap of (3, 4) -> 5px.
    expect(boxEdgeDistance({ x: 0, y: 0, w: 10, h: 10 }, { x: 13, y: 14, w: 10, h: 10 })).toBe(5)
  })

  it('allows nearby split halves and 3-part characters', () => {
    // Left + right split of a ~60px character.
    const lr = checkMergeProximity([
      { x: 100, y: 100, w: 22, h: 58 },
      { x: 126, y: 102, w: 34, h: 56 },
    ])
    expect(lr.ok).toBe(true)
    expect(lr.reason).toBeNull()

    // Top + middle + bottom split of a ~55px character.
    const tmb = checkMergeProximity([
      { x: 100, y: 100, w: 54, h: 20 },
      { x: 102, y: 124, w: 50, h: 18 },
      { x: 100, y: 146, w: 54, h: 22 },
    ])
    expect(tmb.ok).toBe(true)
  })

  it('rejects far-apart crops and overly long chains', () => {
    // Two crops far apart in the same column.
    const farColumn = checkMergeProximity([
      { x: 100, y: 100, w: 50, h: 50 },
      { x: 100, y: 260, w: 50, h: 50 },
    ])
    expect(farColumn.ok).toBe(false)
    expect(farColumn.reason).toBe('too_far')

    // Two crops in different columns across a wide gutter.
    const farColumns = checkMergeProximity([
      { x: 100, y: 100, w: 50, h: 50 },
      { x: 240, y: 100, w: 50, h: 50 },
    ])
    expect(farColumns.ok).toBe(false)
    expect(farColumns.reason).toBe('too_far')

    // A chain of 5 adjacent full characters exceeds max span ratio.
    const chain = checkMergeProximity([
      { x: 100, y: 0, w: 50, h: 50 },
      { x: 100, y: 60, w: 50, h: 50 },
      { x: 100, y: 120, w: 50, h: 50 },
      { x: 100, y: 180, w: 50, h: 50 },
      { x: 100, y: 240, w: 50, h: 50 },
    ])
    expect(chain.ok).toBe(false)
    expect(chain.reason).toBe('too_far')
  })

  it('evaluates full merge selection eligibility', () => {
    const u1 = { id: 'a', box: { x: 10, y: 10, w: 24, h: 50 }, manual: false }
    const u2 = { id: 'b', box: { x: 38, y: 12, w: 28, h: 48 }, manual: false }
    const uManual = { id: 'mc:1', box: { x: 40, y: 12, w: 28, h: 48 }, manual: true }
    const uFar = { id: 'c', box: { x: 400, y: 400, w: 50, h: 50 }, manual: false }

    expect(evaluateMergeSelection([u1]).reason).toBe('too_few')
    expect(evaluateMergeSelection([u1, uManual], { isMergeable: u => !u.manual }).reason).toBe('unmergeable')
    expect(evaluateMergeSelection([u1, uFar], { isMergeable: u => !u.manual }).reason).toBe('too_far')
    const ok = evaluateMergeSelection([u1, u2], { isMergeable: u => !u.manual })
    expect(ok.ok).toBe(true)
    expect(ok.union).toEqual({ x: 10, y: 10, w: 56, h: 50 })

    expect(canAddToMerge([u1.box], u2.box)).toBe(true)
    expect(canAddToMerge([u1.box], uFar.box)).toBe(false)
    expect(canAddToMerge([u1.box], null)).toBe(false)
  })

  it('builds a clean /atlas/merges payload with revisions and fallback union box', () => {
    const payload = buildMergePayload({
      id: '11111111-1111-4111-8111-111111111111',
      target: { id: '4e00016', revision: 2, box: { x: 20, y: 10, w: 40, h: 25 } },
      sources: [
        { id: '4e00017', revision: 0, box: { x: 18, y: 35, w: 44, h: 30 } },
        { id: '4e00016', revision: 2, box: { x: 20, y: 10, w: 40, h: 25 } },
      ],
      character: ' 千 ',
    })
    expect(payload).toEqual({
      id: '11111111-1111-4111-8111-111111111111',
      target: '4e00016',
      sources: ['4e00017'],
      box: { x: 18, y: 10, w: 44, h: 55 },
      character: '千',
      revisions: { '4e00016': 2, '4e00017': 0 },
    })
  })
})
