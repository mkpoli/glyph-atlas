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

test('strokes of an inner part drawn past its box stay with it', () => {
  // ⿺走亶 as the composer cuts it from 𧾍: the lowest stroke of 亶 begins left of the box the layout gives 亶.
  const walk = box(83, 171, 190, 752), body = box(438, 207, 464, 270), foot = box(388, 774, 545, 49)
  const ink = inkByLeaf([{ d: walk + body + foot, box: [38, 40, 928, 922] }], [leaf(30, 38, 938, 919), leaf(412, 38, 544, 778)])
  expect(ink.get(0)).toBe(walk)
  expect(ink.get(1)).toBe(body + foot)
})
test('a stroke about the edge goes with the ink it meets', () => {
  const frame = box(100, 100, 100, 800), arm = box(180, 500, 230, 40), post = box(600, 420, 60, 360), middle = box(480, 560, 300, 50), top = box(420, 355, 420, 70)
  const ink = inkByLeaf([{ d: frame + arm + post + middle + top, box: [100, 100, 800, 800] }], [leaf(100, 100, 800, 800), leaf(400, 400, 460, 400)])
  expect(ink.get(0)).toBe(frame + arm)
  expect(ink.get(1)).toBe(post + middle + top)
})
test('strokes that cross meet, and a stroke in the hollow of a frame does not meet it', () => {
  const pole = box(380, 100, 30, 800), arm = box(360, 375, 440, 20), post = box(600, 500, 60, 250)
  const crossed = inkByLeaf([{ d: pole + arm + post, box: [100, 100, 800, 800] }], [leaf(100, 100, 800, 800), leaf(400, 400, 460, 400)])
  expect(crossed.get(0)).toBe(pole + arm)
  const body = box(400, 400, 200, 200), foot = box(240, 740, 500, 40)
  const hollow = inkByLeaf([{ d: frame + body + foot, box: [0, 0, 1000, 1000] }], [leaf(0, 0, 1000, 1000), leaf(250, 250, 500, 500)])
  expect(hollow.get(0)).toBe(frame)
  expect(hollow.get(1)).toBe(body + foot)
})
test('strokes that meet only one another go to one part', () => {
  const ring = box(0, 0, 1000, 1000) + hole(100, 100, 800, 800), post = box(370, 400, 40, 300), top = box(340, 330, 300, 80)
  const ink = inkByLeaf([{ d: ring + post + top, box: [0, 0, 1000, 1000] }], [leaf(0, 0, 1000, 1000), leaf(400, 400, 400, 400)])
  expect([ink.get(0), ink.get(1)]).toEqual([ring, post + top])
})
test('of two inner parts beside each other each keeps its own strokes', () => {
  const ring = box(0, 0, 1000, 1000) + hole(20, 20, 960, 960), left = box(350, 400, 30, 200), right = box(510, 400, 30, 200)
  const ink = inkByLeaf([{ d: ring + left + right, box: [0, 0, 1000, 1000] }], [leaf(0, 0, 1000, 1000), leaf(250, 250, 250, 500), leaf(500, 250, 250, 500)])
  expect([ink.get(0), ink.get(1), ink.get(2)]).toEqual([ring, left, right])
})
test('a stroke that runs into a frame from its hollow meets it, wherever its outline begins', () => {
  const ring = box(0, 0, 1000, 1000) + hole(100, 100, 800, 800), body = box(300, 300, 300, 300)
  for (const stroke of ['M160 400L160 440L60 440L60 400Z', 'M60 400L160 400L160 440L60 440Z']) {
    const ink = inkByLeaf([{ d: ring + body + stroke, box: [0, 0, 1000, 1000] }], [leaf(0, 0, 1000, 1000), leaf(100, 250, 650, 500)])
    expect([ink.get(0), ink.get(1)]).toEqual([ring + stroke, body])
  }
})
