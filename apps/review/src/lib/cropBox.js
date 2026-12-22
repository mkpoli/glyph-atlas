// A crop's box in two spaces. The API stores and validates a box in page pixels; the context view
// measures source pixels, which are the same rectangle only when the cached image is the page's own size,
// so `source_scale` converts between them. `data` is the crop's record.
const scaleOf = data => data?.source_scale || [1, 1]

/** A page-pixel box in source pixels. */
export function toSource(data, b) {
  const [sx, sy] = scaleOf(data)
  return { x: b.x * sx, y: b.y * sy, w: b.w * sx, h: b.h * sy }
}

/** The page/context rectangle in page pixels, which is what a drag is bounded by. */
export function pageBounds(data) {
  const c = data.page_box ?? data.context_box, [sx, sy] = scaleOf(data)
  return { x: c.x / sx, y: c.y / sy, w: c.w / sx, h: c.h / sy }
}

/** Keep a rectangle inside the context, at least two pixels each way. */
export function bounded(data, { x, y, w, h }) {
  const limits = pageBounds(data), right = limits.x + limits.w, bottom = limits.y + limits.h
  // Whole pixels, the position first, so the rounded box never reaches past the page view.
  x = Math.round(Math.max(Math.ceil(limits.x), Math.min(x, right - 2))); y = Math.round(Math.max(Math.ceil(limits.y), Math.min(y, bottom - 2)))
  return { x, y, w: Math.round(Math.max(2, Math.min(w, Math.floor(right) - x))), h: Math.round(Math.max(2, Math.min(h, Math.floor(bottom) - y))) }
}

/** A box the page view drew, in its source pixels, as the crop's page box inside the page view. */
export function fromEdit(data, source, mode = 'resize') {
  const [sx, sy] = scaleOf(data)
  const next = { x: source.x / sx, y: source.y / sy, w: source.w / sx, h: source.h / sy }
  // A move stops at the page view's edge with its size kept; only a resize changes the size.
  if (mode === 'move') {
    const limits = pageBounds(data), w = Math.round(next.w), h = Math.round(next.h)
    next.x = Math.max(limits.x, Math.min(next.x, limits.x + limits.w - w)); next.y = Math.max(limits.y, Math.min(next.y, limits.y + limits.h - h))
  }
  return bounded(data, next)
}

/** The crop's rectangle in page pixels: the one given, else the one it was cut with. */
export function currentBox(data, box = null) {
  if (box) return box
  if (data.box) return data.box
  const b = data.crop_box, [sx, sy] = scaleOf(data)
  return b ? { x: Math.round(b.x / sx), y: Math.round(b.y / sy), w: Math.round(b.w / sx), h: Math.round(b.h / sy) } : null
}

/** The saved box awaiting re-cut, in source pixels, when present on the record. */
export function pendingSourceBox(data) {
  if (!data?.box_pending || !data?.box) return null
  const box = toSource(data, data.box)
  return box.w > 0 && box.h > 0 ? box : null
}

/** The crop rectangle currently shown on the page, in source pixels: an edit, a pending redraw, else the cut box. */
export function displayedBox(data, cropBox = null) {
  return cropBox || pendingSourceBox(data) || data?.crop_box || null
}

/** Whether two rectangles name the same position and size. */
export function sameBox(a, b) {
  if (a === b) return true
  if (!a || !b) return false
  return a.x === b.x && a.y === b.y && a.w === b.w && a.h === b.h
}

/** Whether `inner` fits completely inside `outer`. */
export function boxInside(inner, outer) {
  if (!inner || !outer) return false
  return inner.x >= outer.x && inner.y >= outer.y
    && inner.x + inner.w <= outer.x + outer.w
    && inner.y + inner.h <= outer.y + outer.h
}

/** Whether two rectangles share any positive area. */
export function boxOverlaps(a, b) {
  if (!a || !b) return false
  return a.x < b.x + b.w && a.x + a.w > b.x && a.y < b.y + b.h && a.y + a.h > b.y
}

/**
 * Target box to frame in the crop viewport: prefer `crop`, except when the viewport has only a
 * context snippet (full page unavailable or failed) and `crop` does not overlap it, in which case
 * fall back to `fallback` (the published cut box covered by the cached context).
 */
export function frameTargetBox({ crop, fallback = null, contextBox = null, contextual = false, fullPageAvailable = false }) {
  if (!crop) return fallback
  if (!contextual || fullPageAvailable || boxOverlaps(crop, contextBox)) return crop
  return fallback ?? crop
}

/**
 * Next framing state for the crop viewport: while editing, keep `pinned` fixed so dragging moves
 * only the box outline; once editing ends (or when a non-editing box changes), frame on `crop`
 * and recenter whenever the framed box moved.
 */
export function nextFrameState({ editing, crop, pinned, settled }) {
  if (editing) {
    return { pinned: pinned ?? crop ?? null, settled, recenter: false }
  }
  const previous = pinned ?? settled
  return {
    pinned: null,
    settled: crop ?? null,
    recenter: Boolean(previous && crop && !sameBox(previous, crop)),
  }
}

const validScale = s => !s || (Array.isArray(s) && s[0] > 0 && s[1] > 0)

/** Whether a record's box can be redrawn here. */
export const redrawable = data => Boolean(data?.context !== false && data?.proxyable !== false && data?.context_image && data.context_box && data.crop_box && data.crop_editable !== false && validScale(data?.source_scale))

/** Window after a pan drag during which a follow-up click cannot trigger double-click navigation. */
export const DOUBLE_CLICK_DRAG_GUARD_MS = 600

/** Whether a double-click on the crop viewport should jump to the crop's full-page review view. */
export function canOpenPageOnDoubleClick({ disabled = false, editing = false, dragged = false, lastDragAt = -Infinity, now = 0, pageHref = null, interactiveTarget = false }) {
  const recentDrag = Number.isFinite(lastDragAt) && now - lastDragAt < DOUBLE_CLICK_DRAG_GUARD_MS
  return Boolean(!disabled && !editing && !dragged && !recentDrag && !interactiveTarget && pageHref)
}

/** The crop viewer's zoom range, relative to the crop's opening frame. */
export const ZOOM_MIN = .6
export const ZOOM_MAX = 4

/** Lines and pages of a wheel event, in pixels, so every mouse and trackpad turns the zoom alike. */
const WHEEL_UNIT = [1, 16, 400]

/**
 * The zoom factor of one wheel event: a notch of a mouse wheel is about 1.25×, as the buttons step,
 * and a trackpad pinch (which browsers send as a wheel with Ctrl held) follows the fingers.
 */
export function wheelFactor({ deltaY = 0, deltaMode = 0, ctrlKey = false }) {
  const pixels = deltaY * (WHEEL_UNIT[deltaMode] ?? 1)
  return Math.exp(-Math.max(-200, Math.min(200, pixels)) * (ctrlKey ? .01 : .0022))
}

/**
 * The least zoom of a viewer showing a whole page of `page` source pixels (`{ w, h }`, or null while
 * it has not loaded) in a view of `size`, the crop framed at `scale`: low enough for the page to fit
 * with a margin, and never above `ZOOM_MIN`.
 */
export function zoomFloor(page, size, scale) {
  if (!page?.w || !page?.h || !(scale > 0)) return ZOOM_MIN
  return Math.min(ZOOM_MIN, .9 * Math.min(size.width / page.w, size.height / page.h) / scale)
}

/**
 * Zoom and pan after zooming by `factor` about `point`, a point of the view, so the page under it
 * stays under it. Pan is the offset from the view's centre, the zoom clamped to the viewer's range,
 * whose floor is `min`.
 */
export function zoomAbout({ zoom, pan, factor, point, size, min = ZOOM_MIN }) {
  const next = Math.max(min, Math.min(ZOOM_MAX, zoom * factor))
  const k = next / zoom
  const at = point ?? { x: size.width / 2, y: size.height / 2 }
  return {
    zoom: next,
    pan: {
      x: k * pan.x + (1 - k) * (at.x - size.width / 2),
      y: k * pan.y + (1 - k) * (at.y - size.height / 2),
    },
  }
}

/** Natural pixels per source pixel of an image covering `box`, or 0 when either size is missing. */
export function pixelDensity(natural, box) {
  if (!(natural?.width > 0 && natural?.height > 0 && box?.w > 0 && box?.h > 0)) return 0
  return Math.min(natural.width / box.w, natural.height / box.h)
}

/**
 * Whether an overlay image (e.g. the crop cutout or local context) should stay layered above a
 * coarser base image (e.g. a downscaled page photo): true when its aspect ratio matches its source
 * box and its linear pixel density exceeds the base image's by more than `minGain`.
 */
export function shouldLayerImage(overlayNatural, overlayBox, baseNatural, baseBox, { minGain = 1.05, aspectTolerance = 0.08 } = {}) {
  const overlayDensity = pixelDensity(overlayNatural, overlayBox)
  const baseDensity = pixelDensity(baseNatural, baseBox)
  if (!(overlayDensity > 0 && baseDensity > 0)) return false
  const ratioDiff = Math.abs((overlayNatural.width / overlayNatural.height) / (overlayBox.w / overlayBox.h) - 1)
  if (ratioDiff > aspectTolerance) return false
  return overlayDensity > baseDensity * minGain
}

/** CSS `inset(...)` in source pixels clipping an `outer` image rectangle down to `inner`. */
export function clipInset(inner, outer) {
  if (!(inner?.w > 0 && inner?.h > 0 && outer?.w > 0 && outer?.h > 0)) return ''
  const top = Math.max(0, inner.y - outer.y)
  const right = Math.max(0, (outer.x + outer.w) - (inner.x + inner.w))
  const bottom = Math.max(0, (outer.y + outer.h) - (inner.y + inner.h))
  const left = Math.max(0, inner.x - outer.x)
  if (!(top || right || bottom || left)) return ''
  return `inset(${top}px ${right}px ${bottom}px ${left}px)`
}
