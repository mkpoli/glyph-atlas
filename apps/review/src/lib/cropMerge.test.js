import { describe, expect, it } from 'bun:test'
import { buildMergePayload, unionCropBoxes } from './cropMerge.js'

describe('cropMerge helpers', () => {
  it('computes the integer union bounding box of split crops', () => {
    expect(unionCropBoxes([
      { x: 20, y: 10, w: 40, h: 25 },
      { x: 18, y: 35, w: 44, h: 30 },
    ])).toEqual({ x: 18, y: 10, w: 44, h: 55 })
    expect(unionCropBoxes([null, undefined])).toBeNull()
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
