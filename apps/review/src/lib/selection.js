// Choosing many tiles of a gallery at once: one at a time, a range in the order they are shown, and the
// tile an arrow key moves to.

/** `selected` with `id` added, or taken out when it was there. */
export function toggled(selected, id) {
  const next = new Set(selected)
  if (next.has(id)) next.delete(id)
  else next.add(id)
  return next
}

/** `selected` with every tile of `order` from index `from` to index `to` (either way round) that `can` allows. */
export function withRange(selected, order, from, to, can = () => true) {
  const next = new Set(selected)
  const [start, end] = from < to ? [from, to] : [to, from]
  for (const item of order.slice(Math.max(0, start), end + 1)) if (can(item)) next.add(item.id)
  return next
}

/** The rows chosen for `selected`: each newly seen row from `rows`, else the record already kept for it.
 *  Rows a filter leaves out of the gallery stay in the map, and only ids no longer selected are dropped. */
export function rememberedRows(selected, previous, rows) {
  const next = new Map()
  for (const id of selected) {
    const row = rows.get(id) ?? previous.get(id)
    if (row) next.set(id, row)
  }
  return next
}

/** How much of a section is chosen: `all` of the tiles its box takes (`offered`), `some` of its tiles, or `none`. */
export function sectionChosen(selected, tiles, offered) {
  if (offered.length && offered.every(item => selected.has(item.id))) return 'all'
  return tiles.some(item => selected.has(item.id)) ? 'some' : 'none'
}

/** `selected` after a section's box is pressed: every tile it takes, or none of the section's once it has them all or there are none to take. */
export function withSection(selected, tiles, offered) {
  const next = new Set(selected)
  if (!offered.length || sectionChosen(selected, tiles, offered) === 'all') for (const item of tiles) next.delete(item.id)
  else for (const item of offered) next.add(item.id)
  return next
}

/**
 * The index of the tile an arrow key moves to from the tile at `index`, or null when there is none that
 * way. `boxes` are the tiles' rectangles (`{ left, top, width, height }`) in display order. Left and
 * Right step through the display order. Up and Down go to the nearest row above or below, then to the
 * tile in it whose centre is nearest across. A collage's rows are not aligned, so a tile counts as
 * above or below when its centre is by more than a quarter of the tile's own height, and as in the
 * nearest row when its centre is within half that height of the nearest one's.
 */
export function arrowTarget(boxes, index, key) {
  if (key === 'ArrowLeft') return index > 0 ? index - 1 : null
  if (key === 'ArrowRight') return index < boxes.length - 1 ? index + 1 : null
  if (key !== 'ArrowUp' && key !== 'ArrowDown') return null
  const from = boxes[index]
  if (!from) return null
  const centre = box => [box.left + box.width / 2, box.top + box.height / 2]
  const [x, y] = centre(from), sign = key === 'ArrowDown' ? 1 : -1
  const beyond = boxes.map((box, i) => { const [cx, cy] = centre(box); return { i, dy: (cy - y) * sign, dx: Math.abs(cx - x) } })
    .filter(entry => entry.i !== index && entry.dy > from.height / 4)
  if (!beyond.length) return null
  const nearest = Math.min(...beyond.map(entry => entry.dy))
  return beyond.filter(entry => entry.dy <= nearest + from.height / 2).reduce((a, b) => (b.dx < a.dx ? b : a)).i
}

/** Normalised axis-aligned rectangle from two corner points. */
export function normalizeRect(ax, ay, bx, by) {
  const left = Math.min(ax, bx), right = Math.max(ax, bx)
  const top = Math.min(ay, by), bottom = Math.max(ay, by)
  return { left, top, right, bottom, width: right - left, height: bottom - top }
}

/** Whether two `{ left, top, right, bottom }` rectangles overlap with non-zero area. */
export function rectsIntersect(a, b) {
  return a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top
}

/**
 * Next selection set for a drag gesture:
 * - `'marquee'`: replaces `base` with `hit`, or unions with `base` when `additive` is true.
 * - `'paint-add'`: adds every id in `hit` to `base`.
 * - `'paint-remove'`: removes every id in `hit` from `base`.
 */
export function dragSelection(base, hit, { mode = 'marquee', additive = false } = {}) {
  if (mode === 'marquee') {
    const next = additive ? new Set(base) : new Set()
    for (const id of hit) next.add(id)
    return next
  }
  const next = new Set(base)
  if (mode === 'paint-remove') {
    for (const id of hit) next.delete(id)
  } else {
    for (const id of hit) next.add(id)
  }
  return next
}
