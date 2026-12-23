import { expect, test } from 'bun:test'
import { inkByLeaf } from '../src/lib/composer/partInk.js'

const box = (x, y, w, h) => `M${x} ${y}L${x + w} ${y}L${x + w} ${y + h}L${x} ${y + h}Z`
const hole = (x, y, w, h) => `M${x} ${y}L${x} ${y + h}L${x + w} ${y + h}L${x + w} ${y}Z`
const leaf = (...box) => ({ box, empty: false })
const frame = box(0, 0, 1000, 1000) + hole(100, 100, 800, 800), mouth = box(300, 300, 400, 400) + hole(400, 400, 200, 200)

test('a stroke reaching over a neighbour stays whole with the part it mostly lies in', () => {
  const left = box(0, 0, 420, 100), right = box(450, 0, 500, 100)
  const ink = inkByLeaf([{ d: left + right, box: [0, 0, 950, 100] }], [leaf(0, 0, 400, 1000), leaf(400, 0, 600, 1000)])
  expect([ink.get(0), ink.get(1)]).toEqual([left, right])
})

test('a piece of its own is one part, wherever the layout guessed it', () => {
  const ink = inkByLeaf([{ d: frame, box: [0, 0, 1000, 1000] }, { d: mouth, box: [300, 300, 400, 400] }], [leaf(0, 0, 1000, 1000), leaf(100, 100, 200, 200)])
  expect([ink.get(0), ink.get(1)]).toEqual([frame, mouth])
})

test('in one piece, what a frame encloses is not the frame, and a counter goes with its outline', () => {
  const ink = inkByLeaf([{ d: frame + mouth, box: [0, 0, 1000, 1000] }], [leaf(0, 0, 1000, 1000), leaf(250, 250, 500, 500)])
  expect([ink.get(0), ink.get(1)]).toEqual([frame, mouth])
})

test('an empty slot and what is cut away own no ink', () => {
  const one = box(0, 0, 400, 1000)
  expect([...inkByLeaf([{ d: one, box: [0, 0, 400, 1000] }], [leaf(0, 0, 400, 1000), { box: [400, 0, 600, 1000], empty: true }]).keys()]).toEqual([0])
  expect([...inkByLeaf([{ d: frame, box: [0, 0, 1000, 1000] }, { d: mouth, box: [300, 300, 400, 400], cut: true }], [leaf(0, 0, 1000, 1000), leaf(300, 300, 400, 400)]).keys()]).toEqual([0])
})

test('a stored drawing takes its own outlines', () => {
  const left = box(0, 0, 400, 100), right = box(450, 0, 500, 100), moved = box(3, 0, 400, 100)
  const ink = inkByLeaf([{ d: left + right, box: [0, 0, 950, 100] }], [leaf(0, 0, 400, 1000), leaf(400, 0, 600, 1000)], right + moved)
  expect([ink.get(0), ink.get(1)]).toEqual([moved, right])
})

test('parts laid over each other in one box are not told apart', () => {
  expect(inkByLeaf([{ d: mouth, box: [300, 300, 400, 400] }], [leaf(0, 0, 1000, 1000), leaf(0, 0, 1000, 1000)]).size).toBe(0)
})

test('a path that cannot be read owns nothing', () => {
  expect(inkByLeaf([{ d: 'M0 0A1 1 0 0 0 5 5Z', box: [0, 0, 5, 5] }], [leaf(0, 0, 10, 10)]).size).toBe(0)
  expect(inkByLeaf([], [leaf(0, 0, 10, 10)]).size).toBe(0)
})
