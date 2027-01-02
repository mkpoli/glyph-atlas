// Where a page stands in its frame: `scale` in screen pixels a page pixel, `x` and `y` the page's corner.
const PAD = 12, NARROW = 600
/** On a narrow screen a page opens on this many columns of its writing. */
const COLUMNS = 5
/** A chosen box under `SMALL` screen pixels is brought to `READABLE`, or `READABLE_NARROW` on a narrow screen. */
const SMALL = 40, READABLE = 72, READABLE_NARROW = 88

/** Fewer boxes than this do not show where the writing of a page stands. */
const FEW = 12

export const MOST = 8

export const few = boxes => boxes.length < FEW

export function around(boxes) {
  if (!boxes.length) return null
  const x = Math.min(...boxes.map(b => b.x)), y = Math.min(...boxes.map(b => b.y))
  return { x, y, w: Math.max(...boxes.map(b => b.x + b.w)) - x, h: Math.max(...boxes.map(b => b.y + b.h)) - y }
}

const middle = values => values.sort((a, b) => a - b)[values.length >> 1]
const centred = (frame, at, length, scale) => frame / 2 - (at + length / 2) * scale

/** The whole sheet. */
export function whole(frame, page) {
  const scale = Math.min(frame.w / page.width, frame.h / page.height)
  return { scale, x: centred(frame.w, 0, page.width, scale), y: centred(frame.h, 0, page.height, scale) }
}

/**
 * The page at the size of its writing: its height fills the frame, and on a narrow screen a few columns fill
 * the width. What does not fit across starts where the reading starts.
 */
export function onText(frame, page, { boxes, areas, rtl }) {
  if (few(boxes) && areas.length) boxes = []
  const text = around(boxes) ?? around(areas)
  if (!text) return whole(frame, page)
  const width = frame.w - 2 * PAD, height = frame.h - 2 * PAD
  let scale = height / text.h
  if (frame.w < NARROW) {
    const column = boxes.length ? middle(boxes.map(b => b.w)) * 1.5 : text.w / 8
    scale = Math.max(scale, width / Math.min(text.w, column * COLUMNS))
  } else if (!boxes.length && !rtl) scale = Math.min(scale, width / text.w)
  scale = Math.min(MOST, Math.max(scale, whole(frame, page).scale))
  const across = text.w * scale, down = text.h * scale
  const x = across <= width ? centred(frame.w, text.x, text.w, scale) : rtl ? frame.w - PAD - (text.x + text.w) * scale : PAD - text.x * scale
  const y = down <= height + 1 ? centred(frame.h, text.y, text.h, scale) : PAD - text.y * scale
  return { scale, x, y }
}

/** The view that shows `box` well: `view` itself where the box is already in sight and large enough. */
export function bring(frame, view, box) {
  const side = Math.max(box.w, box.h)
  const small = side * view.scale < SMALL
  const scale = small ? Math.min(MOST, (frame.w < NARROW ? READABLE_NARROW : READABLE) / side) : view.scale
  const left = view.x + box.x * scale, top = view.y + box.y * scale
  const seen = left >= PAD && top >= PAD && left + box.w * scale <= frame.w - PAD && top + box.h * scale <= frame.h - PAD
  if (!small && seen) return view
  return { scale, x: centred(frame.w, box.x, box.w, scale), y: centred(frame.h, box.y, box.h, scale) }
}
