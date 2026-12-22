import { describe, expect, it } from 'bun:test'
import { boxInside, boxOverlaps, canOpenPageOnDoubleClick, clipInset, displayedBox, DOUBLE_CLICK_DRAG_GUARD_MS, frameTargetBox, nextFrameState, pendingSourceBox, pixelDensity, redrawable, sameBox, shouldLayerImage, wheelFactor, ZOOM_MAX, ZOOM_MIN, zoomAbout, zoomFloor } from '../src/lib/cropBox.js'
import { cropPixels } from '../src/lib/identity.js'

const box = { x: 10, y: 20, w: 30, h: 40 }
const contextBox = { x: 0, y: 0, w: 200, h: 200 }

describe('redrawable crop detection', () => {
  it('allows redrawing collected and corpus crops that carry source context bounds', () => {
    expect(redrawable({ context: true, context_image: '/atlas/media/ctx.webp', context_box: contextBox, crop_box: box })).toBe(true)
    expect(redrawable({ origin: 'corpus', context_image: 'https://example.org/ctx.jpg', context_box: contextBox, crop_box: box, proxyable: true })).toBe(true)
  })

  it('refuses crops lacking context, disabled explicitly, unproxyable, or marked non-editable', () => {
    expect(redrawable({ origin: 'corpus', box, proxyable: true })).toBe(false)
    expect(redrawable({ context: true, context_box: contextBox, crop_box: box })).toBe(false)
    expect(redrawable({ context: false, context_image: 'https://example.org/ctx.jpg', context_box: contextBox, crop_box: box })).toBe(false)
    expect(redrawable({ origin: 'corpus', context_image: 'https://example.org/ctx.jpg', context_box: contextBox, crop_box: box, proxyable: false })).toBe(false)
    expect(redrawable({ context: true, context_image: '/atlas/media/ctx.webp', context_box: contextBox, crop_box: box, crop_editable: false })).toBe(false)
    expect(redrawable({ origin: 'corpus', context_image: 'https://example.org/ctx.jpg', context_box: contextBox, crop_box: box, source_scale: [0, 1] })).toBe(false)
    expect(redrawable(null)).toBe(false)
  })
})

describe('crop pixel identity helper', () => {
  it('keys exclusively by origin instead of guessing from mixed fields', () => {
    expect(cropPixels({ origin: 'corpus', source_revision: 'rev1', image_sha256: 'hash1' })).toEqual({ source_revision: 'rev1' })
    expect(cropPixels({ origin: 'local', source_revision: 'rev1', image_sha256: 'hash1' })).toEqual({ image_sha256: 'hash1' })
    expect(cropPixels({ origin: 'local', image: '/i.webp' }, { withImage: true })).toEqual({ image: '/i.webp' })
    expect(cropPixels({ origin: 'corpus' })).toEqual({})
  })
})

describe('crop framing after moving a box', () => {
  const cut = { x: 20, y: 40, w: 60, h: 80 }
  const movedPage = { x: 50, y: 60, w: 30, h: 40 }
  const movedSource = { x: 100, y: 120, w: 60, h: 80 }
  const record = { crop_box: cut, box: movedPage, box_pending: true, source_scale: [2, 2] }

  it('converts a pending box into source pixels and ignores non-pending or degenerate boxes', () => {
    expect(pendingSourceBox(record)).toEqual(movedSource)
    expect(pendingSourceBox({ ...record, box_pending: false })).toBeNull()
    expect(pendingSourceBox({ ...record, box: { x: 1, y: 2, w: 0, h: 10 } })).toBeNull()
    expect(pendingSourceBox(null)).toBeNull()
  })

  it('prefers an active edit, then a pending redraw, then the published cut box', () => {
    const edited = { x: 140, y: 160, w: 50, h: 70 }
    expect(displayedBox(record, edited)).toEqual(edited)
    expect(displayedBox(record, null)).toEqual(movedSource)
    expect(displayedBox({ crop_box: cut, box: movedPage, box_pending: false }, null)).toEqual(cut)
    expect(displayedBox(null, null)).toBeNull()
  })

  it('compares box coordinates and dimensions', () => {
    expect(sameBox(cut, { ...cut })).toBe(true)
    expect(sameBox(cut, movedSource)).toBe(false)
    expect(sameBox(cut, null)).toBe(false)
  })

  it('keeps the frame pinned while editing and recenters once editing ends on a moved box', () => {
    // Entering edit mode pins the current box without recentering.
    const started = nextFrameState({ editing: true, crop: cut, pinned: null, settled: cut })
    expect(started).toEqual({ pinned: cut, settled: cut, recenter: false })

    // Dragging the box keeps the frame pinned so the page does not jump under the pointer.
    const dragged = nextFrameState({ editing: true, crop: movedSource, pinned: started.pinned, settled: started.settled })
    expect(dragged).toEqual({ pinned: cut, settled: cut, recenter: false })

    // Exiting edit mode unpins and recenters onto the moved box.
    const finished = nextFrameState({ editing: false, crop: movedSource, pinned: dragged.pinned, settled: dragged.settled })
    expect(finished).toEqual({ pinned: null, settled: movedSource, recenter: true })
  })

  it('does not recenter when exiting edit mode without moving the box or after Home already pinned it', () => {
    const unchanged = nextFrameState({ editing: false, crop: cut, pinned: cut, settled: cut })
    expect(unchanged).toEqual({ pinned: null, settled: cut, recenter: false })

    const afterHome = nextFrameState({ editing: false, crop: movedSource, pinned: movedSource, settled: cut })
    expect(afterHome).toEqual({ pinned: null, settled: movedSource, recenter: false })
  })

  it('recenters when a non-editing box resets back to the original crop', () => {
    const reset = nextFrameState({ editing: false, crop: cut, pinned: null, settled: movedSource })
    expect(reset).toEqual({ pinned: null, settled: cut, recenter: true })
  })

  it('checks containment and overlap against context bounds', () => {
    const ctx = { x: 0, y: 0, w: 200, h: 200 }
    expect(boxInside(cut, ctx)).toBe(true)
    expect(boxInside({ x: 180, y: 180, w: 40, h: 40 }, ctx)).toBe(false)
    expect(boxOverlaps({ x: 180, y: 180, w: 40, h: 40 }, ctx)).toBe(true)
    expect(boxOverlaps({ x: 250, y: 250, w: 40, h: 40 }, ctx)).toBe(false)
    expect(boxInside(null, ctx)).toBe(false)
    expect(boxOverlaps(cut, null)).toBe(false)
  })

  it('falls back to the covered crop when a disjoint pending box has no full-page image', () => {
    const ctx = { x: 0, y: 0, w: 200, h: 200 }
    const disjoint = { x: 250, y: 50, w: 20, h: 20 }
    const partial = { x: 180, y: 50, w: 40, h: 20 }
    expect(frameTargetBox({ crop: disjoint, fallback: cut, contextBox: ctx, contextual: true, fullPageAvailable: true })).toEqual(disjoint)
    expect(frameTargetBox({ crop: disjoint, fallback: cut, contextBox: ctx, contextual: true, fullPageAvailable: false })).toEqual(cut)
    expect(frameTargetBox({ crop: partial, fallback: cut, contextBox: ctx, contextual: true, fullPageAvailable: false })).toEqual(partial)
    expect(frameTargetBox({ crop: disjoint, fallback: cut, contextBox: ctx, contextual: false, fullPageAvailable: false })).toEqual(disjoint)
    expect(frameTargetBox({ crop: null, fallback: cut, contextBox: ctx, contextual: true, fullPageAvailable: false })).toEqual(cut)
  })
})

describe('double-clicking a crop image to open its full-page view', () => {
  const pageHref = '/en/pages/doc-1%3Ap1?crop=doc-1%3Ap1%3Al1%3Au0'

  it('opens the page view for any crop with a page link when not editing or dragging', () => {
    expect(canOpenPageOnDoubleClick({ pageHref })).toBe(true)
  })

  it('ignores double-clicks while disabled, editing, after a drag, on controls, or without a page link', () => {
    expect(canOpenPageOnDoubleClick({ pageHref, disabled: true })).toBe(false)
    expect(canOpenPageOnDoubleClick({ pageHref, editing: true })).toBe(false)
    expect(canOpenPageOnDoubleClick({ pageHref, dragged: true })).toBe(false)
    expect(canOpenPageOnDoubleClick({ pageHref, interactiveTarget: true })).toBe(false)
    expect(canOpenPageOnDoubleClick({ pageHref: null })).toBe(false)
  })

  it('suppresses navigation when a drag on the first click is followed by a stationary second click, then allows later double-clicks', () => {
    // Click 1 drags and releases at t=1000; click 2 is stationary at t=1250 (dragged reset on pointerdown).
    expect(canOpenPageOnDoubleClick({ pageHref, dragged: false, lastDragAt: 1000, now: 1250 })).toBe(false)
    // After the double-click guard window expires, a fresh double-click opens the page view.
    expect(canOpenPageOnDoubleClick({ pageHref, dragged: false, lastDragAt: 1000, now: 1000 + DOUBLE_CLICK_DRAG_GUARD_MS })).toBe(true)
  })
})

describe('crop viewer zoom', () => {
  const size = { width: 400, height: 300 }

  it('keeps the page under the pointer in place', () => {
    const point = { x: 300, y: 60 }, pan = { x: 12, y: -8 }
    const next = zoomAbout({ zoom: 1, pan, factor: 2, point, size })
    // A page point sits at centre + pan + offset × zoom; the one under the pointer stays there.
    const offset = { x: (point.x - size.width / 2 - pan.x) / 1, y: (point.y - size.height / 2 - pan.y) / 1 }
    expect(next.zoom).toBe(2)
    expect(size.width / 2 + next.pan.x + offset.x * 2).toBeCloseTo(point.x)
    expect(size.height / 2 + next.pan.y + offset.y * 2).toBeCloseTo(point.y)
  })

  it('zooms about the centre without a point, and clamps to the range', () => {
    expect(zoomAbout({ zoom: 1, pan: { x: 10, y: 4 }, factor: 1.25, size })).toEqual({ zoom: 1.25, pan: { x: 12.5, y: 5 } })
    expect(zoomAbout({ zoom: 3.5, pan: { x: 0, y: 0 }, factor: 2, size }).zoom).toBe(ZOOM_MAX)
    expect(zoomAbout({ zoom: .7, pan: { x: 0, y: 0 }, factor: .5, size }).zoom).toBe(ZOOM_MIN)
  })

  it('lets a loaded page zoom out until all of it shows', () => {
    const view = { width: 600, height: 400 }
    // A crop framed at 2 screen pixels a source pixel, on a 3000 × 2000 page: the page fits at 0.2.
    expect(zoomFloor({ w: 3000, h: 2000 }, view, 2)).toBeCloseTo(.9 * .2 / 2)
    expect(zoomFloor(null, view, 2)).toBe(ZOOM_MIN)
    // A page already in view at the usual floor keeps it.
    expect(zoomFloor({ w: 100, h: 100 }, view, 2)).toBe(ZOOM_MIN)
    expect(zoomAbout({ zoom: .2, pan: { x: 0, y: 0 }, factor: .5, size: view, min: .09 }).zoom).toBe(.1)
    expect(zoomAbout({ zoom: .1, pan: { x: 0, y: 0 }, factor: .5, size: view, min: .09 }).zoom).toBe(.09)
  })

  it('steps a mouse-wheel notch about as far as a button and follows a pinch finely', () => {
    expect(wheelFactor({ deltaY: -100 })).toBeCloseTo(1.25, 1)
    expect(wheelFactor({ deltaY: 100 })).toBeCloseTo(1 / 1.25, 1)
    expect(wheelFactor({ deltaY: -3, deltaMode: 1 })).toBeGreaterThan(1)
    expect(wheelFactor({ deltaY: -5, ctrlKey: true })).toBeCloseTo(Math.exp(.05))
    expect(wheelFactor({ deltaY: 0 })).toBe(1)
  })
})

describe('crop and context pixel-density layering', () => {
  it('computes natural pixels per source pixel and guards invalid dimensions', () => {
    expect(pixelDensity({ width: 90, height: 96 }, { w: 90, h: 96 })).toBe(1)
    expect(pixelDensity({ width: 3000, height: 2000 }, { w: 5616, h: 3744 })).toBeCloseTo(3000 / 5616)
    expect(pixelDensity({ width: 0, height: 96 }, { w: 90, h: 96 })).toBe(0)
    expect(pixelDensity(null, { w: 90, h: 96 })).toBe(0)
  })

  it('layers a sharper crop cutout over a downscaled page_photo context', () => {
    expect(shouldLayerImage(
      { width: 90, height: 96 }, { w: 90, h: 96 },
      { width: 3000, height: 2000 }, { w: 5616, h: 3744 },
    )).toBe(true)
  })

  it('layers a sharper local context over a coarser full-page photo', () => {
    expect(shouldLayerImage(
      { width: 900, height: 2026 }, { w: 782, h: 1760 },
      { width: 1900, height: 3000 }, { w: 1942, h: 3067 },
    )).toBe(true)
  })

  it('skips layering when the base image is already as sharp or sharper, or when aspect ratios disagree', () => {
    // Native 1:1 page photo: no gain from overlaying a same-density cutout.
    expect(shouldLayerImage(
      { width: 90, height: 96 }, { w: 90, h: 96 },
      { width: 2000, height: 1500 }, { w: 2000, h: 1500 },
    )).toBe(false)
    // Huge glyph whose thumbnail was capped at 240×280 while page photo is 1:1.
    expect(shouldLayerImage(
      { width: 240, height: 270 }, { w: 400, h: 450 },
      { width: 2000, height: 3000 }, { w: 2000, h: 3000 },
    )).toBe(false)
    // Mismatched aspect ratio (e.g. differently cropped external image).
    expect(shouldLayerImage(
      { width: 120, height: 60 }, { w: 90, h: 96 },
      { width: 3000, height: 2000 }, { w: 5616, h: 3744 },
    )).toBe(false)
  })

  it('computes CSS inset clipping from padded cut bounds to the exact crop box', () => {
    expect(clipInset({ x: 3760, y: 2107, w: 77, h: 83 }, { x: 3753, y: 2100, w: 90, h: 96 }))
      .toBe('inset(7px 6px 6px 7px)')
    expect(clipInset({ x: 10, y: 20, w: 30, h: 40 }, { x: 10, y: 20, w: 30, h: 40 })).toBe('')
    expect(clipInset(null, { x: 10, y: 20, w: 30, h: 40 })).toBe('')
  })
})
