import { boxInside, displayedBox } from './cropBox.js'

const validBox = box => Boolean(box && Number.isFinite(box.x) && Number.isFinite(box.y) && box.w > 0 && box.h > 0)

/** What a hover preview needs to draw a crop's surroundings: its context image and the crop's rectangle
 *  inside that context window. A pending redraw is outlined where it fits, else the published cut. */
export function contextPreview(record) {
  if (!record || record.context === false || record.proxyable === false) return null
  const src = record.context_image
  if (typeof src !== 'string' || !src || !validBox(record.context_box)) return null
  const context = record.context_box
  const crop = [displayedBox(record), record.crop_box].find(box => validBox(box) && boxInside(box, context))
  return crop ? { src, context, crop } : null
}

/** Where a context preview sits beside its tile: right when it fits, else left, else centred above or
 *  below it. Both axes stay within the viewport margin. */
export function contextPreviewPlace(anchor, size, viewport, { gap = 10, margin = 8 } = {}) {
  const maxLeft = Math.max(margin, viewport.width - margin - size.width)
  const maxTop = Math.max(margin, viewport.height - margin - size.height)
  const clamp = (value, max) => Math.min(Math.max(margin, value), max)
  const right = anchor.right + gap
  const left = anchor.left - gap - size.width
  if (right + size.width <= viewport.width - margin) {
    return { left: right, top: clamp(anchor.top + anchor.height / 2 - size.height / 2, maxTop) }
  }
  if (left >= margin) {
    return { left, top: clamp(anchor.top + anchor.height / 2 - size.height / 2, maxTop) }
  }
  const x = clamp(anchor.left + anchor.width / 2 - size.width / 2, maxLeft)
  const below = anchor.bottom + gap, above = anchor.top - gap - size.height
  const top = below + size.height <= viewport.height - margin ? below
    : above >= margin ? above : clamp(below, maxTop)
  return { left: x, top }
}
