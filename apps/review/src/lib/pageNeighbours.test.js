import { describe, expect, it } from 'bun:test'
import { barePlaces, neighbourBoxes, neighbourOf, nextSide } from './pageNeighbours.js'

// Boxes in reading order: `columns` columns of `per` characters each.
const columns = (count, per, { rtl = true } = {}) => Array.from({ length: count * per }, (_, i) => {
  const column = Math.floor(i / per), row = i % per
  return { x: rtl ? 900 - column * 60 : 100 + column * 60, y: 100 + row * 50, w: 40, h: 40 }
})
const rows = (count, per, { rtl = false } = {}) => Array.from({ length: count * per }, (_, i) => {
  const line = Math.floor(i / per), place = i % per
  return { x: rtl ? 900 - place * 50 : 100 + place * 50, y: 100 + line * 60, w: 40, h: 40 }
})

describe('nextSide', () => {
  it('turns to the left for columns read right to left', () => {
    expect(nextSide(columns(6, 12))).toBe('left')
  })
  it('turns to the right for columns read left to right', () => {
    expect(nextSide(columns(6, 12, { rtl: false }))).toBe('right')
  })
  it('turns to the right for rows written left to right', () => {
    expect(nextSide(rows(8, 10))).toBe('right')
  })
  it('turns to the left for rows written right to left', () => {
    expect(nextSide(rows(8, 10, { rtl: true }))).toBe('left')
  })
  it('stays left for columns whose order wanders between columns', () => {
    const boxes = columns(6, 12)
    // Glosses in two lines read in a rough order: some moves to the next column go right.
    ;[11, 23, 35].forEach((at, i) => { boxes[at + 1] = { ...boxes[at + 1], x: boxes[at].x + 40 * (i + 1) } })
    expect(nextSide(boxes)).toBe('left')
  })
  it('turns to the left when there are too few boxes to tell', () => {
    expect(nextSide([])).toBe('left')
    expect(nextSide(undefined)).toBe('left')
    expect(nextSide(columns(1, 3))).toBe('left')
  })
})

describe('neighbourBoxes', () => {
  it('sets each page at the crop page height, a gutter apart, nearest first', () => {
    const page = { w: 1000, h: 2000 }
    const { left, right } = neighbourBoxes(page, {
      left: [{ width: 500, height: 1000 }, { width: 2000, height: 2000 }],
      right: [{ width: 3000, height: 4000 }],
    })
    expect(left[0]).toEqual({ x: -40 - 1000, y: 0, w: 1000, h: 2000 })
    expect(left[1]).toEqual({ x: -1040 - 40 - 2000, y: 0, w: 2000, h: 2000 })
    expect(right[0]).toEqual({ x: 1040, y: 0, w: 1500, h: 2000 })
  })
})

describe('barePlaces', () => {
  it('names the sides where the view runs past the pages', () => {
    expect(barePlaces({ x0: -10, x1: 500 }, { x0: 0, x1: 1000 })).toEqual({ left: true, right: false })
    expect(barePlaces({ x0: 10, x1: 1200 }, { x0: 0, x1: 1000 })).toEqual({ left: false, right: true })
  })
})

describe('neighbourOf', () => {
  it('keeps a page with a photograph and a size', () => {
    expect(neighbourOf({ id: 'b:2', image_url: '/p.jpg', width: 10, height: 20, previous: 'b:1', next: null }))
      .toEqual({ id: 'b:2', src: '/p.jpg', width: 10, height: 20, previous: 'b:1', next: null })
  })
  it('drops a page with no photograph or no size', () => {
    expect(neighbourOf({ id: 'b:2', image_url: null, width: 10, height: 20 })).toBeNull()
    expect(neighbourOf({ id: 'b:2', image_url: '/p.jpg', width: 0, height: 20 })).toBeNull()
    expect(neighbourOf(null)).toBeNull()
  })
})
