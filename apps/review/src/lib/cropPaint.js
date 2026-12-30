// What a crop paints before its image arrives: its paper colour, in the rectangle the image will fill.
//
// A crop's record names its paper colour (`tone`) and its image's size in pixels (`image_size`), both
// read from the published image (`glyph_atlas.tone`). The rectangle is drawn as a mask the image's
// own proportions shape, contained and centred in the crop's box as the image itself is
// (`object-fit: contain`), so the box keeps its size and the tone sits exactly under the image. A
// record without a tone is painted in the theme's paper (`--crop-paper`).

const TONE = /^#[0-9a-f]{6}$/i

const validBox = b => Boolean(b && Number.isFinite(b.x) && Number.isFinite(b.y) && b.w > 0 && b.h > 0)
const boxInside = (inner, outer) => inner.x >= outer.x && inner.y >= outer.y
  && inner.x + inner.w <= outer.x + outer.w && inner.y + inner.h <= outer.y + outer.h

/**
 * Source image and CSS crop window for a pending redrawn box (`item.box_pending`) or an active
 * box edit (`boxOverride`, in page pixels), so thumbnails reflect the updated crop before re-cut.
 * Returns null when no pending/override box applies or no covering source image is available.
 */
export function pendingCropWindow(item, boxOverride = null) {
  const rawBox = boxOverride ?? (item?.box_pending ? item.box : null)
  if (!validBox(rawBox)) return null
  const s = Array.isArray(item?.source_scale) && item.source_scale[0] > 0 && item.source_scale[1] > 0 ? item.source_scale : [1, 1]
  const target = { x: rawBox.x * s[0], y: rawBox.y * s[1], w: rawBox.w * s[0], h: rawBox.h * s[1] }
  const hasContext = Boolean(item?.context_image && validBox(item?.context_box))
  const hasPage = Boolean(item?.page_image && validBox(item?.page_box))
  let src = null, bounds = null
  if (hasContext && boxInside(target, item.context_box)) {
    src = item.context_image; bounds = item.context_box
  } else if (hasPage && boxInside(target, item.page_box)) {
    src = item.page_image; bounds = item.page_box
  } else {
    return null
  }
  const padded = isPaddedCrop(item, { corpus: item?.origin === 'corpus', data: item })
  const rawCut = cropCut(target, { padded })
  const left = Math.max(bounds.x, rawCut.x)
  const top = Math.max(bounds.y, rawCut.y)
  const right = Math.min(bounds.x + bounds.w, rawCut.x + rawCut.w)
  const bottom = Math.min(bounds.y + bounds.h, rawCut.y + rawCut.h)
  if (!(right > left && bottom > top)) return null
  const cut = { x: left, y: top, w: right - left, h: bottom - top }
  const imgStyle = [
    'position:absolute',
    `left:${100 * (bounds.x - cut.x) / cut.w}%`,
    `top:${100 * (bounds.y - cut.y) / cut.h}%`,
    `width:${100 * bounds.w / cut.w}%`,
    `height:${100 * bounds.h / cut.h}%`,
    'max-width:none',
    'max-height:none',
    'object-fit:fill',
  ].join(';')
  return { src, bounds, cut, imgStyle }
}

/** The part of `win.src`, opened at `width` by `height` pixels, that shows the window's cut. */
export function windowPixels(win, width, height) {
  const sx = width / win.bounds.w, sy = height / win.bounds.h
  return { x: (win.cut.x - win.bounds.x) * sx, y: (win.cut.y - win.bounds.y) * sy, w: win.cut.w * sx, h: win.cut.h * sy }
}

/** How much of two boxes' joint area both cover for a reading of one to stand for the other. */
const SAME_GLYPH = 0.7

/**
 * Whether `item`'s box, redrawn and not cut again yet, holds something else than the published image
 * its stored readings were made on (`crop_box`, in source pixels). `boxOverride` is an unsaved edit.
 */
export function outgrewCut(item, boxOverride = null) {
  const box = boxOverride ?? (item?.box_pending ? item.box : null), old = item?.crop_box
  if (!validBox(box) || !validBox(old)) return false
  const s = Array.isArray(item.source_scale) && item.source_scale[0] > 0 && item.source_scale[1] > 0 ? item.source_scale : [1, 1]
  const x = box.x * s[0], y = box.y * s[1], w = box.w * s[0], h = box.h * s[1]
  const shared = Math.max(0, Math.min(x + w, old.x + old.w) - Math.max(x, old.x)) * Math.max(0, Math.min(y + h, old.y + old.h) - Math.max(y, old.y))
  return shared / (w * h + old.w * old.h - shared) < SAME_GLYPH
}

/**
 * The crops of a `/similar` answer, both lists in turn and each once. One whose box was redrawn onto
 * something else was matched by its old picture, so its character and its form say nothing here.
 */
export function neighbours(result) {
  const seen = new Set()
  return [...(result?.similar ?? []), ...(result?.filed_differently ?? [])]
    .filter(item => item?.id && !seen.has(item.id) && seen.add(item.id) && !outgrewCut(item))
}

/** The margin the site's display crops are cut with around their box, as a share of its longer side. */
const MARGIN = 0.08

/**
 * Whether `item`'s crop image was cut with the site's display margin (`atlas.crop_bounds`) rather
 * than to its box alone (a holder's IIIF region or an exact local cut).
 */
export function isPaddedCrop(item, { corpus = false, data = null } = {}) {
  const image = String(item?.image ?? '')
  if (!corpus) return image.startsWith('/atlas/')
  return image.startsWith('/atlas/media/') && data?.crop_mode !== 'remote_iiif' && data?.kind !== 'glyph-rect'
}

/**
 * The rectangle in source pixels that `item`'s crop image was cut from (`atlas.crop_bounds`), so
 * the early crop view can scale it to match the page view and clip it to `box`.
 */
export function cropCut(box, { padded = false, contextBox = null } = {}) {
  if (!box) return null
  if (!padded) return box
  const longer = Math.max(box.w, box.h), pad = MARGIN * longer
  const left = Math.max(0, Math.floor(box.x - pad))
  const top = Math.max(0, Math.floor(box.y - pad))
  let right = Math.floor(box.x + box.w + pad)
  let bottom = Math.floor(box.y + box.h + pad)
  if (contextBox) {
    // `CONTEXT_REACH` is (3, 5): if the context window stopped short of that reach, the page ended there.
    if (contextBox.x + contextBox.w < Math.floor(box.x + box.w + 3 * longer)) right = Math.min(right, contextBox.x + contextBox.w)
    if (contextBox.y + contextBox.h < Math.floor(box.y + box.h + 5 * longer)) bottom = Math.min(bottom, contextBox.y + contextBox.h)
  }
  return { x: left, y: top, w: Math.max(1, right - left), h: Math.max(1, bottom - top) }
}

/**
 * The crop image's width and height, or their proportions: its recorded size, else its box with the
 * margin a display crop of the site's own is cut with (a holder's image is the box itself), else null.
 */
export function cropShape(item) {
  const size = item?.image_size
  if (!item?.box_pending && Array.isArray(size) && size[0] > 0 && size[1] > 0) return [size[0], size[1]]
  const box = item?.box, [sx, sy] = item?.source_scale ?? [1, 1]
  if (!(box?.w > 0 && box?.h > 0)) return Array.isArray(size) && size[0] > 0 && size[1] > 0 ? [size[0], size[1]] : null
  const w = box.w * sx, h = box.h * sy
  const margin = String(item.image ?? '').startsWith('/atlas/media/') ? 2 * MARGIN * Math.max(w, h) : 0
  return [w + margin, h + margin]
}

/** The mask that shapes the tone: a rectangle in the crop's proportions, as an image `contain` can fit. */
function mask([w, h]) {
  const r = n => Math.round(n * 100) / 100
  return `url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 ${r(w)} ${r(h)}'%3E%3Crect width='${r(w)}' height='${r(h)}'/%3E%3C/svg%3E")`
}

/**
 * The inline style of a crop's box: its tone and the mask of its shape. `shape` overrides the record's,
 * once the image has come and its own size is known. With no shape at all, the tone is a centred square.
 */
export function cropPaint(item, shape = null) {
  return [cropTone(item), `--crop-shape:${mask(shape ?? cropShape(item) ?? [1, 1])}`].filter(Boolean).join(';')
}

/** Only the tone, for a box already in the crop's shape; nothing when the record names none. */
export function cropTone(item) {
  return TONE.test(item?.tone ?? '') ? `--tone:${item.tone}` : ''
}
