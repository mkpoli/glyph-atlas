import { expect, test } from 'bun:test'
import { keptTiles, tileCanvas, tileGrid, tileNumbers, tileRange, tileReduction, tileSrc } from './pageTiles.js'

const tiles = { src: '/t/a', size: 256, width: 1000, height: 600 }
const box = { x: 0, y: 0, w: 2000, h: 1200 }
const grid = tileGrid(tiles, box)

test('a picture is cut row by row, the last tiles smaller', () => {
  expect([grid.across, grid.down]).toEqual([4, 3])
  expect(tileSrc(tiles, 5)).toBe('/t/a/5.webp')
  expect(tileGrid({ ...tiles, size: 0 }, box)).toBeNull()
  expect(tileGrid(tiles, null)).toBeNull()
})

test('only the tiles in view are named, the middle ones first', () => {
  // A view of 400 × 400 source pixels at 1000, 500 is 200 × 200 pixels of the picture at 500, 250.
  const range = tileRange(grid, { origin: { x: -1000, y: -500 }, scale: 1, view: { width: 400, height: 400 } })
  expect(range).toEqual({ x0: 1, x1: 2, y0: 0, y1: 1 })
  expect(tileNumbers(grid, range).sort((a, b) => a - b)).toEqual([1, 2, 5, 6])
  expect(tileNumbers(grid, { x0: 0, x1: 2, y0: 0, y1: 2 })[0]).toBe(5)
})

test('a view on a tile edge does not ask for the tile beyond it', () => {
  const range = tileRange(grid, { origin: { x: 0, y: 0 }, scale: 1, view: { width: 512, height: 512 } })
  expect(range).toEqual({ x0: 0, x1: 0, y0: 0, y1: 0 })
})

test('a view past the picture shows no tile', () => {
  expect(tileRange(grid, { origin: { x: 500, y: 0 }, scale: 1, view: { width: 400, height: 400 } })).toBeNull()
  expect(tileNumbers(grid, null)).toEqual([])
})

test('a box that does not begin at the corner moves the tiles with it', () => {
  const moved = tileGrid(tiles, { x: 100, y: 50, w: 2000, h: 1200 })
  expect(tileRange(moved, { origin: { x: -1100, y: -550 }, scale: 1, view: { width: 400, height: 400 } })).toEqual({ x0: 1, x1: 2, y0: 0, y1: 1 })
  expect(tileCanvas(moved, { x0: 1, x1: 1, y0: 0, y1: 0 })).toMatchObject({ left: 612, top: 50, w: 512, h: 512 })
})

test('tiles meet on the canvas without a gap and end with the picture', () => {
  for (const reduction of [1, .5, .25]) {
    const canvas = tileCanvas(grid, { x0: 1, x1: 3, y0: 1, y1: 2 }, reduction), step = 256 * reduction
    expect(canvas.place(5)).toEqual({ x: 0, y: 0, w: step, h: step })
    expect(canvas.place(6).x).toBe(canvas.place(5).x + canvas.place(5).w)
    const last = canvas.place(11)
    expect([last.x + last.w, last.y + last.h]).toEqual([canvas.width, canvas.height])
  }
})

test('the canvas shrinks by halves only as far as the screen allows', () => {
  expect(tileReduction(grid, { scale: 1 })).toBe(1)
  expect(tileReduction(grid, { scale: .25 })).toBe(.5)
  expect(tileReduction(grid, { scale: .2 })).toBe(.5)
  expect(tileReduction(grid, { scale: .1, density: 3 })).toBe(1)
  expect(tileReduction(grid, { scale: .1 })).toBe(.25)
})

test('the tiles in view are always held, the oldest others let go', () => {
  expect(keptTiles([1, 2, 3], [3, 4], 4)).toEqual([1, 2, 3, 4])
  expect(keptTiles([1, 2, 3, 4], [5, 6], 4)).toEqual([3, 4, 5, 6])
  expect(keptTiles([1, 2], [3, 4, 5], 2)).toEqual([3, 4, 5])
})
