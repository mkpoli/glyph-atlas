// The pages either side of a crop's page, laid beside it in the crop viewer once the reader pans past
// its edge, so writing that runs on across a page turn can be read in place. Boxes are in the
// viewer's source pixels: the crop's page spans `{ x, y, w, h }`, and each neighbour is drawn at
// that height, a small gutter away.

/** The gutter between two pages, as a share of the page's height. */
export const GUTTER = 0.02

/** The fewest steps between boxes `nextSide` reads a direction from. */
const FEWEST = 12
/** The share of the steps that must agree before `nextSide` turns from its default. */
const CLEAR = 0.7

/**
 * The side of a page its next page lies on, from the page's boxes in their reading order: `right`
 * where the writing clearly runs left to right (rows written left to right, or columns read left to
 * right), else `left`, the way books in vertical columns turn. The order a cutter gives is rough on
 * crowded pages, so only a clear majority of steps turns it right; with too few boxes it is `left`.
 */
export function nextSide(boxes) {
  const centres = (boxes ?? []).filter(b => b && b.w > 0 && b.h > 0).map(b => ({ x: b.x + b.w / 2, y: b.y + b.h / 2 }))
  const steps = centres.slice(1).map((c, i) => ({ dx: c.x - centres[i].x, dy: c.y - centres[i].y }))
  if (steps.length < FEWEST) return 'left'
  const down = steps.filter(s => s.dy > 0 && s.dy > Math.abs(s.dx))
  // In columns most steps go down a column and the moves to the next column go back up; in rows the
  // steps across the page run the way the writing does.
  const runs = down.length * 2 > steps.length
    ? steps.filter(s => s.dy < 0 && -s.dy > Math.abs(s.dx)).map(s => s.dx)
    : steps.filter(s => Math.abs(s.dx) >= Math.abs(s.dy)).map(s => s.dx)
  const moving = runs.filter(dx => dx !== 0)
  if (!moving.length) return 'left'
  return moving.filter(dx => dx > 0).length >= CLEAR * moving.length ? 'right' : 'left'
}

/**
 * The boxes of the pages beside the crop's page (`{ x, y, w, h }`, `x` and `y` 0 when left out):
 * `pages` lists each side's loaded pages nearest first as `{ width, height }`. Answers
 * `{ left: [box], right: [box] }`.
 */
export function neighbourBoxes(page, pages) {
  const gutter = page.h * GUTTER, x0 = page.x ?? 0, y = page.y ?? 0
  const place = (list, side) => {
    let edge = side === 'left' ? x0 : x0 + page.w
    return list.map(({ width, height }) => {
      const w = width * page.h / height
      const x = side === 'left' ? edge - gutter - w : edge + gutter
      edge = side === 'left' ? x : x + w
      return { x, y, w, h: page.h }
    })
  }
  return { left: place(pages.left, 'left'), right: place(pages.right, 'right') }
}

/**
 * The sides on which the view shows bare canvas beyond the pages drawn: `view` is the part of the
 * plane on screen (`{ x0, x1 }`), `span` the pages' extent (`{ x0, x1 }`).
 */
export function barePlaces(view, span) {
  return { left: view.x0 < span.x0, right: view.x1 > span.x1 }
}

/** A page record as a neighbour: its id, photograph and size, or null where it has no photograph. */
export function neighbourOf(record) {
  const width = Number(record?.width), height = Number(record?.height)
  if (!record?.id || !record.image_url || !(width > 0) || !(height > 0)) return null
  return { id: record.id, src: record.image_url, width, height, previous: record.previous ?? null, next: record.next ?? null }
}
