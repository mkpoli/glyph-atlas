import { describe, expect, it } from 'bun:test'
import { readFileSync } from 'node:fs'
import { cropCut, cropPaint, cropShape, cropTone, isPaddedCrop, outgrewCut, pendingCropWindow, windowPixels } from '../src/lib/cropPaint.js'

const box = { x: 10, y: 20, w: 40, h: 50 }

describe('what a crop paints before its image arrives', () => {
  it('is shaped by the image size its record names', () => {
    expect(cropShape({ image: '/atlas/media/a.webp', box, image_size: [47, 58] })).toEqual([47, 58])
  })
  it('falls back to its box with the margin the site cuts its own crops with', () => {
    expect(cropShape({ image: '/atlas/media/a.webp', box })).toEqual([48, 58])
    expect(cropShape({ image: '/atlas/media/a.webp', box, source_scale: [2, 2] })).toEqual([96, 116])
  })
  it('takes a holder\'s image as its box alone', () => {
    expect(cropShape({ image: 'https://example.org/iiif/p/10,20,40,50/480,/0/default.jpg', box })).toEqual([40, 50])
  })
  it('has no shape without a size or a box, and paints a square', () => {
    expect(cropShape({ image: '/atlas/media/a.webp' })).toBeNull()
    expect(cropPaint({})).toContain("viewBox='0 0 1 1'")
  })
  it('carries the record\'s tone, and only a colour', () => {
    expect(cropPaint({ tone: '#d8cfbf', image_size: [47, 58] })).toBe(
      "--tone:#d8cfbf;--crop-shape:url(\"data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 47 58'%3E%3Crect width='47' height='58'/%3E%3C/svg%3E\")")
    expect(cropTone({ tone: 'red;background:url(x)' })).toBe('')
    expect(cropTone({})).toBe('')
    expect(cropPaint({ tone: null, image_size: [1, 2] })).not.toContain('--tone')
  })
  it('lets the loaded image\'s own size reshape it', () => {
    expect(cropPaint({ image_size: [10, 10] }, [30, 40])).toContain("viewBox='0 0 30 40'")
  })
})

describe('crop cut bounds before context arrives', () => {
  it('recognises display crops cut with a margin', () => {
    expect(isPaddedCrop({ image: '/atlas/media/a.webp' })).toBe(true)
    expect(isPaddedCrop({ image: '/atlas/characters/u/image?revision=1' })).toBe(true)
    expect(isPaddedCrop({ image: 'https://example.org/iiif/p/10,20,40,50/480,/0/default.jpg' }, { corpus: true })).toBe(false)
    expect(isPaddedCrop({ image: '/api/corpus/crop?unit_id=x' }, { corpus: true })).toBe(false)
    expect(isPaddedCrop({ image: '/atlas/media/a.webp' }, { corpus: true })).toBe(true)
    expect(isPaddedCrop({ image: '/atlas/media/a.webp' }, { corpus: true, data: { crop_mode: 'remote_iiif' } })).toBe(false)
    expect(isPaddedCrop({ image: '/atlas/media/a.webp' }, { corpus: true, data: { kind: 'glyph-rect' } })).toBe(false)
  })
  it('computes the padded cut bounds matching atlas.crop_bounds', () => {
    expect(cropCut({ x: 548, y: 514, w: 38, h: 81 }, { padded: true })).toEqual({ x: 541, y: 507, w: 51, h: 94 })
    expect(cropCut({ x: 548, y: 514, w: 38, h: 81 }, { padded: false })).toEqual({ x: 548, y: 514, w: 38, h: 81 })
  })
  it('clamps padded cut bounds at page edges using context_box when reached', () => {
    expect(cropCut({ x: 2, y: 3, w: 40, h: 100 }, { padded: true })).toEqual({ x: 0, y: 0, w: 50, h: 111 })
    expect(cropCut({ x: 955, y: 898, w: 40, h: 100 }, {
      padded: true,
      contextBox: { x: 655, y: 398, w: 345, h: 602 },
    })).toEqual({ x: 947, y: 890, w: 53, h: 110 })
  })
})

describe('pending redrawn crop window for thumbnails', () => {
  const base = {
    image: '/atlas/media/old.webp',
    image_size: [40, 40],
    box: { x: 100, y: 100, w: 50, h: 50 },
    context_image: '/atlas/media/ctx.webp',
    context_box: { x: 50, y: 50, w: 200, h: 200 },
    page_image: '/atlas/media/page.webp',
    page_box: { x: 0, y: 0, w: 1000, h: 1000 },
  }

  it('returns null when no pending redraw or override box is present', () => {
    expect(pendingCropWindow(base)).toBeNull()
  })

  it('uses context_image when the pending box fits inside context_box', () => {
    const item = { ...base, box: { x: 100, y: 100, w: 50, h: 50 }, box_pending: true }
    const win = pendingCropWindow(item)
    expect(win).not.toBeNull()
    expect(win.src).toBe('/atlas/media/ctx.webp')
    expect(win.cut).toEqual({ x: 96, y: 96, w: 58, h: 58 })
    expect(win.imgStyle).toContain('position:absolute')
    expect(win.imgStyle).toContain('object-fit:fill')
    expect(win.imgStyle).toContain(`width:${100 * 200 / 58}%`)
    expect(win.imgStyle).toContain(`left:${100 * (50 - 96) / 58}%`)
  })

  it('uses page_image when the pending box moves outside context_box', () => {
    const item = { ...base, box: { x: 400, y: 500, w: 100, h: 100 }, box_pending: true }
    const win = pendingCropWindow(item)
    expect(win).not.toBeNull()
    expect(win.src).toBe('/atlas/media/page.webp')
    expect(win.cut).toEqual({ x: 392, y: 492, w: 116, h: 116 })
    expect(win.imgStyle).toContain(`width:${100 * 1000 / 116}%`)
  })

  it('supports live box overrides and source_scale conversion', () => {
    const item = { ...base, source_scale: [2, 2], box_pending: false }
    const win = pendingCropWindow(item, { x: 60, y: 60, w: 25, h: 25 })
    expect(win).not.toBeNull()
    expect(win.src).toBe('/atlas/media/ctx.webp')
    expect(win.cut).toEqual({ x: 116, y: 116, w: 58, h: 58 })
  })

  it('clamps padded cut bounds to the source image bounds', () => {
    const item = { ...base, box: { x: 0, y: 0, w: 100, h: 100 }, box_pending: true }
    const win = pendingCropWindow(item)
    expect(win).not.toBeNull()
    expect(win.src).toBe('/atlas/media/page.webp')
    expect(win.cut).toEqual({ x: 0, y: 0, w: 108, h: 108 })
  })

  it('returns null when the pending box is only partially covered by available source bounds', () => {
    const item = {
      image: '/atlas/media/old.webp',
      box: { x: 245, y: 100, w: 40, h: 40 },
      box_pending: true,
      context_image: '/atlas/media/ctx.webp',
      context_box: { x: 50, y: 50, w: 200, h: 200 },
    }
    expect(pendingCropWindow(item)).toBeNull()
  })

  it('prefers the pending redrawn box over stale image_size in cropShape', () => {
    const item = { ...base, box: { x: 100, y: 100, w: 80, h: 40 }, box_pending: true }
    expect(cropShape(item)).toEqual([92.8, 52.8])
  })
})

describe('a box redrawn since its crop was read', () => {
  // A crop cut to the upper half of 鸚, whose box a reviewer drew over the whole character.
  const half = { image: '/atlas/media/a.webp', crop_box: { x: 1408, y: 2699, w: 148, h: 133 }, box: { x: 1408, y: 2699, w: 148, h: 271 }, box_pending: true,
    context_image: 'https://images.test/context.jpg', context_box: { x: 964, y: 1959, w: 1036, h: 1613 } }
  it('holds something else than the readings are of', () => {
    expect(outgrewCut(half)).toBe(true)
    expect(outgrewCut({ ...half, box: half.crop_box, box_pending: false }, { x: 1408, y: 2699, w: 148, h: 271 })).toBe(true)
    expect(outgrewCut({ ...half, crop_box: { x: 2816, y: 5398, w: 296, h: 542 }, source_scale: [2, 2] })).toBe(false)
  })
  it('keeps the readings when it was only nudged, or never redrawn', () => {
    expect(outgrewCut({ ...half, box: { x: 1404, y: 2694, w: 152, h: 142 } })).toBe(false)
    expect(outgrewCut({ ...half, box: half.crop_box, box_pending: false })).toBe(false)
    expect(outgrewCut({ ...half, crop_box: null })).toBe(false)
  })
  it('is read from its place in the picture it is shown in', () => {
    const win = pendingCropWindow(half), at = windowPixels(win, 900, 1401)
    expect(at.x).toBeCloseTo((win.cut.x - 964) * 900 / 1036)
    expect(at.y).toBeCloseTo((win.cut.y - 1959) * 1401 / 1613)
    expect(at.h).toBeGreaterThan(271 * 1401 / 1613 - 0.001)
  })
})

describe('crop-paint img sizing invariants', () => {
  it('does not override .crop-paint img dimensions with width/height:auto in CropNeighbors', () => {
    const source = readFileSync(new URL('../src/components/CropNeighbors.svelte', import.meta.url), 'utf8')
    const style = source.match(/<style>([\s\S]*?)<\/style>/)?.[1] ?? ''
    expect(style).not.toMatch(/\.neighbor-thumb\s+:global\(img\)/)
  })
})
