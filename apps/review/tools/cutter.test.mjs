import { expect, test } from 'bun:test'
import { beside, divide, insert, join, lettersOf, makeUnit, nameAll } from '../src/lib/cutter/boxes.js'
import { layout } from '../src/lib/cutter/find.js'
import { bring, onText, whole } from '../src/lib/cutter/view.js'
import { nameOf } from '../src/lib/cutter/names.js'
import { foldersOf } from '../src/lib/cutter/export.js'

const unit = (id, x, y, w, h, text = '') => ({ ...makeUnit({ x, y, w, h }, { text }), id })

test('letters leave out spaces and keep a description and a variation sequence whole', () => {
  expect(lettersOf('天 地\n⿰木⿱日月玄')).toEqual(['天', '地', '⿰木⿱日月', '玄'])
  expect(lettersOf('葛󠄀城')).toEqual(['葛󠄀', '城'])
  expect(lettersOf('')).toEqual([])
})

test('a text goes on the boxes in their order and ends where it ends', () => {
  const named = nameAll([unit('a', 0, 0, 9, 9), unit('b', 0, 10, 9, 9), unit('c', 0, 20, 9, 9, '舊')], '天地')
  expect(named.map(u => u.text)).toEqual(['天', '地', ''])
})

test('joined boxes take the first one’s place and hold them all', () => {
  const units = [unit('a', 50, 0, 10, 10, '一'), unit('b', 48, 12, 12, 10, '二'), unit('c', 0, 0, 10, 10)]
  const { units: next, made } = join(units, ['b', 'a'])
  expect(next.map(u => u.id)).toEqual([made.id, 'c'])
  expect(made.box).toEqual({ x: 48, y: 0, w: 12, h: 22 })
  expect(made.text).toBe('一二')
  expect(join(units, ['a']).made).toBeNull()
})

test('a tall box is divided across, a wide one down, the right half first when read right to left', () => {
  const tall = divide([unit('a', 0, 0, 10, 21, '一二')], 'a', true).units
  expect(tall.map(u => [u.box.y, u.box.h, u.text])).toEqual([[0, 11, '一'], [11, 10, '二']])
  const wide = divide([unit('a', 0, 0, 20, 10)], 'a', true).units
  expect(wide.map(u => u.box.x)).toEqual([10, 0])
  expect(divide([unit('a', 0, 0, 20, 10)], 'a', false).units.map(u => u.box.x)).toEqual([0, 10])
})

test('a drawn box goes where it falls in the column', () => {
  const units = [unit('a', 100, 0, 20, 20), unit('c', 100, 60, 20, 20), unit('d', 50, 0, 20, 20)]
  expect(insert(units, unit('b', 100, 30, 20, 20), true).map(u => u.id)).toEqual(['a', 'b', 'c', 'd'])
})

test('a page opens at the size of its writing and starts where the reading starts', () => {
  const page = { width: 3000, height: 1400 }, text = { x: 100, y: 100, w: 2800, h: 1200 }
  const view = onText({ w: 800, h: 700 }, page, { boxes: [], areas: [text], rtl: true })
  expect(text.h * view.scale).toBeCloseTo(676)
  expect(view.x + (text.x + text.w) * view.scale).toBeCloseTo(788)
  expect(onText({ w: 800, h: 700 }, page, { boxes: [], areas: [], rtl: true })).toEqual(whole({ w: 800, h: 700 }, page))
})

test('on a narrow screen a page opens on five columns', () => {
  const boxes = Array.from({ length: 20 }, (_, n) => ({ x: 2800 - n * 135, y: 100, w: 90, h: 90 }))
  const view = onText({ w: 390, h: 60 }, { width: 3000, height: 1400 }, { boxes, areas: [], rtl: true })
  expect(view.scale).toBeCloseTo(366 / 675)
})

test('choosing a small or hidden box brings it into sight, and a good view stays', () => {
  const frame = { w: 800, h: 700 }, view = { scale: 1, x: 0, y: 0 }
  expect(bring(frame, view, { x: 100, y: 100, w: 60, h: 60 })).toBe(view)
  expect(bring(frame, view, { x: 100, y: 100, w: 18, h: 9 })).toEqual({ scale: 4, x: -36, y: -68 })
  expect(bring(frame, view, { x: 2000, y: 100, w: 60, h: 60 }).scale).toBe(1)
})

test('two files of one name get a folder each, and the pages of one file share theirs', () => {
  const book = {}, folders = foldersOf([{ source: '001.png', origin: 1 }, { source: '001.JPG', origin: 2 }, { source: 'a/B.pdf', origin: book }, { source: 'a/B.pdf', origin: book }, { source: 'A_b.png', origin: 3 }])
  expect([...folders.values()]).toEqual(['001', '001-2', 'a_B', 'A_b-2'])
})

test('a kept book is called by its folder, or by its first file', () => {
  expect([nameOf('古今韻會/卷一/001.jpg'), nameOf('母子草.webp'), nameOf('scan')]).toEqual(['卷一', '母子草', 'scan'])
})

test('a page with a box or two still opens on its writing', () => {
  const frame = { w: 800, h: 800 }, page = { width: 1000, height: 1000 }, areas = [{ x: 100, y: 100, w: 800, h: 800 }]
  expect(onText(frame, page, { boxes: [{ x: 10, y: 10, w: 20, h: 20 }], areas, rtl: true })).toEqual(onText(frame, page, { boxes: [], areas, rtl: true }))
})

test('a found box whose middle lies in a drawn one is left out, the others stand in reading order', () => {
  const drawn = [makeUnit({ x: 100, y: 100, w: 50, h: 50 }, { text: '世' })]
  const found = [[100, 200], [110, 110], [100, 10]].map(([x, y]) => makeUnit({ x, y, w: 40, h: 40 }, { kind: 'box' }))
  expect(beside(drawn, found, true)).toEqual([found[2], drawn[0], found[0]])
  expect(beside([], found.slice(0, 2), true)).toEqual([found[1], found[0]])
})

test('planes of a run that are read at the same time never share memory', () => {
  const steps = [
    { op: 'conv', x: 0, y: 1, o: 8, s: 2, free: [0] }, { op: 'conv', x: 1, y: 2, o: 16, s: 2, free: [] },
    { op: 'conv', x: 2, y: 3, o: 8, s: 1, free: [2] }, { op: 'double', x: 3, y: 1, free: [3] }, { op: 'conv', x: 1, y: 4, o: 5, s: 1, free: [1] },
  ]
  const { planes, bytes } = layout(steps, 64, 32), end = i => planes[i].at + planes[i].c * planes[i].w * planes[i].h * 4
  for (const [a, b] of [[0, 1], [1, 2], [2, 3], [1, 3], [1, 4]]) expect(end(a) <= planes[b].at || end(b) <= planes[a].at).toBe(true)
  expect(planes[4]).toMatchObject({ c: 5, w: 32, h: 16 })
  expect(bytes).toBeLessThan([0, 1, 2, 3, 4].reduce((sum, i) => sum + end(i) - planes[i].at, 0))
})

test('a divided box is not found again', () => {
  const whole = makeUnit({ x: 10, y: 10, w: 80, h: 40 }, { kind: 'box' }), { units } = divide([whole], whole.id, true)
  expect(beside(units, [makeUnit({ x: 10, y: 10, w: 80, h: 40 })], true)).toEqual(units)
})
