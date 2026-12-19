import { describe, expect, it } from 'bun:test'
import { advanceFrom, createInspectLists, isReviewedItem, nextInspectIndex, placeIn, serializeInspectQueue, showing } from './inspectQueue.js'

function memoryStorage(map = new Map()) {
  return { getItem: k => map.get(k) ?? null, setItem: (k, v) => map.set(k, String(v)), removeItem: k => map.delete(k) }
}
const queueOf = (...ids) => ids.map(id => ({ id }))
const ids = queue => queue?.map(item => item.id)

describe('serializeInspectQueue', () => {
  it('keeps the id, the source id and whether the crop is reviewed', () => {
    expect(serializeInspectQueue([
      { id: 'c1', image: '/big.jpg', extra: 123 },
      { id: 'c2', source_id: 's2', state: 'checked' },
      { id: 'c3', repair: { verified: true } },
      { id: '' },
      null,
    ])).toEqual([{ id: 'c1' }, { id: 'c2', source_id: 's2', reviewed: true }, { id: 'c3', reviewed: true }])
  })

  it('keeps the crop on show and what follows it of a long list', () => {
    const long = queueOf(...Array.from({ length: 1200 }, (_, i) => 'c' + i))
    const kept = ids(serializeInspectQueue(long, 'c700'))
    expect(kept).toHaveLength(500)
    expect(kept).toContain('c700')
    expect(kept).toContain('c1099')
    expect(ids(serializeInspectQueue(long, 'c1199')).at(-1)).toBe('c1199')
    expect(ids(serializeInspectQueue(long, 'c0'))[0]).toBe('c0')
  })
})

describe('createInspectLists', () => {
  it('keeps each list under its own key, so a list opened since replaces none', () => {
    const lists = createInspectLists(memoryStorage())
    const gallery = lists.open(queueOf('a', 'b', 'c'), 'a')
    const onPage = lists.open(queueOf('x', 'a'), 'x')
    expect(gallery).not.toBe(onPage)
    lists.leave(onPage)
    expect(ids(lists.get(gallery))).toEqual(['a', 'b', 'c'])
    expect(ids(lists.get(onPage))).toEqual(['x', 'a'])
  })

  it('a list grows by the rows its view loaded since, keeping the ones the view has dropped and what was reviewed', () => {
    const storage = memoryStorage()
    const lists = createInspectLists(storage)
    const key = lists.open(queueOf('a', 'b', 'c'), 'a')
    lists.review({ id: 'b' })
    // The view hides the reviewed b and has loaded its next page.
    expect(ids(lists.grow(key, queueOf('a', 'c', 'd', 'e')))).toEqual(['a', 'b', 'c', 'd', 'e'])
    expect(lists.get(key)[1].reviewed).toBe(true)
    expect(ids(createInspectLists(storage).get(key))).toEqual(['a', 'b', 'c', 'd', 'e'])
    expect(lists.grow('gone', queueOf('a'))).toBe(null)
  })

  it('a list takes the order its view gives the new rows, which may join anywhere', () => {
    const lists = createInspectLists(memoryStorage())
    const key = lists.open(queueOf('a', 'b', 'c'), 'a')
    // A book's next crops arrive before the next book's; b has been hidden once reviewed.
    expect(ids(lists.grow(key, queueOf('a', 'a2', 'c', 'c2')))).toEqual(['a', 'b', 'a2', 'c', 'c2'])
    // A first row hidden stays first.
    const second = lists.open(queueOf('x', 'y'), 'y')
    expect(ids(lists.grow(second, queueOf('y', 'z')))).toEqual(['x', 'y', 'z'])
    expect(lists.grow(second, queueOf('y'))).toEqual(lists.get(second))
  })

  it('ending the review keeps the lists that history entries name', () => {
    const lists = createInspectLists(memoryStorage())
    const key = lists.open(queueOf('a', 'b'), 'a')
    lists.end()
    expect(lists.find({ id: 'a' })).toBe(null)
    expect(ids(lists.get(key))).toEqual(['a', 'b'])
  })

  it('reads the lists, the reviews and the place back after a reload, and never gives a key twice', () => {
    const map = new Map()
    const before = createInspectLists(memoryStorage(map)), key = before.open(queueOf('a', 'b', 'c'), 'a')
    before.review({ id: 'b' })
    before.visit(key, 'c')
    const after = createInspectLists(memoryStorage(map))
    expect(after.get(key)).toEqual([{ id: 'a' }, { id: 'b', reviewed: true }, { id: 'c' }])
    expect(after.find({ id: 'elsewhere' })).toEqual({ key, at: 'c' })
    expect(after.open(queueOf('z'), 'z')).not.toBe(key)
    expect(ids(after.get(key))).toEqual(['a', 'b', 'c'])
  })

  it('finds a crop named without its list in the latest list that holds it, or goes on from the last place', () => {
    const lists = createInspectLists(memoryStorage())
    const gallery = lists.open(queueOf('a', 'b'), 'a'), onPage = lists.open(queueOf('x', 'a'), 'x')
    expect(lists.find({ id: 'a' })).toEqual({ key: onPage })
    expect(lists.find({ id: 'b' })).toEqual({ key: gallery })
    expect(lists.find({ id: 'similar' })).toEqual({ key: onPage, at: 'x' })
  })

  it('knows a crop opened alone from one whose list is gone', () => {
    const lists = createInspectLists(memoryStorage())
    const alone = lists.open([], 'a')
    expect(lists.get(alone)).toEqual([])
    expect(lists.get('gone')).toBe(null)
    expect(lists.find({ id: 'a' })).toBe(null)
  })

  it('marks a crop reviewed in every list, under any of its ids, without touching the view\'s rows', () => {
    const lists = createInspectLists(memoryStorage()), row = { id: 'old' }
    const one = lists.open([row, { id: 'b' }], 'old'), two = lists.open([{ id: 'new', source_id: 's' }], 'new')
    lists.review({ id: 'new', was: 'old', source: 's' })
    expect(isReviewedItem(lists.get(one)[0])).toBe(true)
    expect(isReviewedItem(lists.get(one)[1])).toBe(false)
    expect(isReviewedItem(lists.get(two)[0])).toBe(true)
    expect(row).toEqual({ id: 'old' })
  })

  it('serves from memory when storage is refused, full, corrupt or absent', () => {
    const refuse = () => { throw new Error('blocked') }
    const corrupt = { getItem: () => '{bad-json', setItem: refuse }
    for (const storage of [{ getItem: refuse, setItem: refuse }, corrupt, null]) {
      const lists = createInspectLists(storage), key = lists.open(queueOf('a', 'b'), 'a')
      lists.review({ id: 'a' })
      expect(lists.get(key)).toEqual([{ id: 'a', reviewed: true }, { id: 'b' }])
    }
  })

  it('holds a handful of lists', () => {
    const lists = createInspectLists(memoryStorage())
    const keys = Array.from({ length: 12 }, (_, i) => lists.open(queueOf('c' + i), 'c' + i))
    expect(lists.get(keys[0])).toBe(null)
    expect(ids(lists.get(keys.at(-1)))).toEqual(['c11'])
  })
})

describe('placeIn and advanceFrom', () => {
  const queue = [{ id: 'a' }, { id: 'b', state: 'checked' }, { id: 'c', source_id: 'src-c' }, { id: 'd' }]

  it('finds a crop by its id, the id it was opened by, or its source id', () => {
    expect(placeIn(queue, { id: 'c' })).toEqual({ index: 2, anchor: 2 })
    expect(placeIn(queue, { id: 'new', was: 'a' })).toEqual({ index: 0, anchor: 0 })
    expect(placeIn(queue, { id: 'new', source: 'src-c' })).toEqual({ index: 2, anchor: 2 })
    expect(placeIn(queue, { id: 'new' })).toEqual({ index: -1, anchor: -1 })
    expect(placeIn(queue, null)).toEqual({ index: -1, anchor: -1 })
  })

  it('goes on from a crop of the list, past the reviewed ones when asked', () => {
    expect(advanceFrom(queue, placeIn(queue, { id: 'a' }))).toBe(1)
    expect(advanceFrom(queue, placeIn(queue, { id: 'a' }), { skipReviewed: true })).toBe(2)
    expect(advanceFrom(queue, placeIn(queue, { id: 'd' }))).toBe(-1)
  })

  it('from a crop outside the list returns to the one it was reached from, or goes past it once reviewed', () => {
    expect(advanceFrom(queue, placeIn(queue, { id: 'neighbour', at: 'a' }))).toBe(0)
    expect(advanceFrom(queue, placeIn(queue, { id: 'neighbour', at: 'b' }))).toBe(2)
    expect(advanceFrom(queue, placeIn(queue, { id: 'neighbour' }))).toBe(-1)
  })

  it('nextInspectIndex answers -1 outside the list', () => {
    expect(nextInspectIndex(queue, -1)).toBe(-1)
    expect(showing({ id: 'a' }, null)).toBe(false)
  })
})
