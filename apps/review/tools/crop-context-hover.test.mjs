import { describe, expect, it } from 'bun:test'
import { contextPreview, contextPreviewPlace } from '../src/lib/cropContextPreview.js'

const context = { x: 100, y: 200, w: 400, h: 600 }
const crop = { x: 180, y: 320, w: 90, h: 120 }
const record = { id: 'abc', context: true, context_image: '/atlas/media/ctx.webp', context_box: context, crop_box: crop, image: '/atlas/media/crop.webp' }

describe('crop context preview', () => {
  it('draws the context image around the crop rectangle', () => {
    expect(contextPreview(record)).toEqual({ src: '/atlas/media/ctx.webp', context, crop })
  })

  it('outlines a pending redraw when it fits, else the published cut', () => {
    const pending = { x: 200, y: 400, w: 100, h: 100 }
    expect(contextPreview({ ...record, box_pending: true, box: pending, source_scale: [1, 1] }).crop).toEqual(pending)
    expect(contextPreview({ ...record, box_pending: true, box: { x: 600, y: 400, w: 100, h: 100 }, source_scale: [1, 1] }).crop).toEqual(crop)
  })

  it('skips records without a usable context window or crop inside it', () => {
    expect(contextPreview(null)).toBeNull()
    expect(contextPreview({ ...record, context: false })).toBeNull()
    expect(contextPreview({ ...record, proxyable: false })).toBeNull()
    expect(contextPreview({ ...record, context_image: '' })).toBeNull()
    expect(contextPreview({ ...record, context_box: null })).toBeNull()
    expect(contextPreview({ ...record, context_box: { ...context, w: 0 } })).toBeNull()
    expect(contextPreview({ ...record, crop_box: { x: 20, y: 20, w: 10, h: 10 } })).toBeNull()
  })
})

describe('crop context preview placement', () => {
  const viewport = { width: 1440, height: 1000 }
  const size = { width: 200, height: 150 }

  it('sits to the right of a tile when there is room, centred on it', () => {
    const anchor = { left: 100, top: 100, right: 220, bottom: 260, width: 120, height: 160 }
    expect(contextPreviewPlace(anchor, size, viewport)).toEqual({ left: 230, top: 105 })
  })

  it('flips to the left near the right edge', () => {
    const anchor = { left: 1200, top: 200, right: 1320, bottom: 360, width: 120, height: 160 }
    expect(contextPreviewPlace(anchor, size, viewport)).toEqual({ left: 990, top: 205 })
  })

  it('keeps the preview inside the viewport margin', () => {
    const anchor = { left: 100, top: 0, right: 220, bottom: 160, width: 120, height: 160 }
    expect(contextPreviewPlace(anchor, size, viewport).top).toBe(8)
    const low = { left: 100, top: 920, right: 220, bottom: 980, width: 120, height: 60 }
    expect(contextPreviewPlace(low, size, viewport).top).toBe(842)
  })

  it('centres above or below when neither side fits', () => {
    const small = { width: 400, height: 1000 }, wide = { width: 260, height: 200 }
    const top = { left: 80, top: 100, right: 200, bottom: 260, width: 120, height: 160 }
    expect(contextPreviewPlace(top, wide, small)).toEqual({ left: 10, top: 270 })
    const low = { left: 80, top: 800, right: 200, bottom: 960, width: 120, height: 160 }
    expect(contextPreviewPlace(low, wide, small)).toEqual({ left: 10, top: 590 })
    const mid = { left: 80, top: 200, right: 200, bottom: 360, width: 120, height: 160 }
    expect(contextPreviewPlace(mid, wide, { width: 400, height: 500 })).toEqual({ left: 10, top: 292 })
  })
})
