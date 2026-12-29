/**
 * A page picture stored as square tiles: `{ src, size, width, height }`, the picture `width`×`height`
 * pixels cut into tiles of `size`, row by row from the top left, tile n at `src/n.webp`. The last tile
 * of a row or column is as small as what is left. `box` is where the picture lies, in source pixels.
 */
export const tileSrc = (tiles, n) => `${tiles.src}/${n}.webp`

export function tileGrid(tiles, box) {
  const { size, width, height } = tiles ?? {}
  if (!(size > 0 && width > 0 && height > 0 && box?.w > 0 && box?.h > 0)) return null
  return { size, width, height, box, across: Math.ceil(width / size), down: Math.ceil(height / size) }
}

/** The tiles a view shows, as inclusive columns and rows; null where the picture is out of view. */
export function tileRange(grid, { origin, scale, view }) {
  const { box, size, width, height, across, down } = grid
  const place = (from, extent, length) => value => ((value - from) / scale - extent[0]) * length / extent[1]
  const x = place(origin.x, [box.x, box.w], width), y = place(origin.y, [box.y, box.h], height)
  const left = Math.max(0, x(0)), right = Math.min(width, x(view.width))
  const top = Math.max(0, y(0)), bottom = Math.min(height, y(view.height))
  if (!(right > left && bottom > top)) return null
  return {
    x0: Math.floor(left / size), x1: Math.min(across, Math.ceil(right / size)) - 1,
    y0: Math.floor(top / size), y1: Math.min(down, Math.ceil(bottom / size)) - 1,
  }
}

/** The numbers of a range's tiles, those nearest its middle first. */
export function tileNumbers(grid, range) {
  if (!range) return []
  const mx = (range.x0 + range.x1) / 2, my = (range.y0 + range.y1) / 2, found = []
  for (let y = range.y0; y <= range.y1; y++) for (let x = range.x0; x <= range.x1; x++) found.push({ n: y * grid.across + x, d: Math.hypot(x - mx, y - my) })
  return found.sort((a, b) => a.d - b.d || a.n - b.n).map(tile => tile.n)
}

/**
 * How far a canvas may be drawn below the picture's own size: the smallest halving that still gives a
 * screen pixel one of its own, so a whole page zoomed out needs no canvas larger than the view asks for.
 */
export function tileReduction(grid, { scale, density = 1 }) {
  const shown = scale * density * grid.box.w / grid.width
  let reduction = 1
  while (reduction / 2 >= shown && grid.size * reduction / 2 >= 1 && Number.isInteger(grid.size * reduction / 2)) reduction /= 2
  return reduction
}

/** The canvas of a range: its pixel size, its place in source pixels, and each tile's place on it. */
export function tileCanvas(grid, range, reduction = 1) {
  const step = grid.size * reduction, { box } = grid
  const x = range.x0 * grid.size, y = range.y0 * grid.size
  const w = Math.min(grid.width, (range.x1 + 1) * grid.size) - x, h = Math.min(grid.height, (range.y1 + 1) * grid.size) - y
  const width = Math.max(1, Math.round(w * reduction)), height = Math.max(1, Math.round(h * reduction))
  return {
    width, height,
    left: box.x + x * box.w / grid.width, top: box.y + y * box.h / grid.height,
    w: w * box.w / grid.width, h: h * box.h / grid.height,
    place(n) {
      const cx = (n % grid.across - range.x0) * step, cy = (Math.floor(n / grid.across) - range.y0) * step
      return { x: cx, y: cy, w: Math.min(step, width - cx), h: Math.min(step, height - cy) }
    },
  }
}

/** The tiles to hold: those needed now, and before them the last others asked for, up to `most` in all. */
export function keptTiles(held, needed, most = 128) {
  const now = new Set(needed), others = held.filter(n => !now.has(n)), room = Math.max(0, most - needed.length)
  return [...others.slice(Math.max(0, others.length - room)), ...needed]
}
