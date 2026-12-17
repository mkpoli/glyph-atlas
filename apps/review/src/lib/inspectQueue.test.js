import { describe, expect, it } from 'bun:test'
import {
  clearInspectQueue,
  isReviewedItem,
  markInspectQueueReviewed,
  nextInspectIndex,
  readInspectQueue,
  rememberInspectQueue,
  serializeInspectQueue,
  showing,
} from './inspectQueue.js'

function memoryStorage() {
  const map = new Map()
  return {
    getItem: k => map.get(k) ?? null,
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: k => map.delete(k),
    clear: () => map.clear(),
  }
}

describe('inspectQueue persistence', () => {
  it('serializes compact entries with id, optional source_id, and reviewed state', () => {
    const entries = serializeInspectQueue([
      { id: 'c1', image: '/big.jpg', extra: 123 },
      { id: 'c2', source_id: 's2', state: 'checked' },
      { id: 'c3', repair: { verified: true } },
      { id: '' },
      null,
    ])
    expect(entries).toEqual([
      { id: 'c1' },
      { id: 'c2', source_id: 's2', state: 'checked' },
      { id: 'c3', state: 'checked' },
    ])
  })

  it('remembers, reads, marks reviewed, and clears the queue across storage', () => {
    const storage = memoryStorage()
    const collection = [
      { id: '6rd0000i', state: 'checked' },
      { id: '6rd0000j' },
      { id: '6rd0000k', state: 'checked' },
      { id: '6rd0000l' },
    ]
    rememberInspectQueue(collection, storage)
    const restored = readInspectQueue(storage)
    expect(restored.map(i => i.id)).toEqual(['6rd0000i', '6rd0000j', '6rd0000k', '6rd0000l'])
    expect(restored.findIndex(item => showing(item, { id: '6rd0000j' }))).toBe(1)

    // With skipReviewed enabled, next after 6rd0000j skips 6rd0000k (checked) and lands on 6rd0000l
    expect(nextInspectIndex(restored, 1, { skipReviewed: true })).toBe(3)
    expect(nextInspectIndex(restored, 1, { skipReviewed: false })).toBe(2)

    // Marking 6rd0000j reviewed updates persisted storage
    expect(markInspectQueueReviewed('6rd0000j', storage)).toBe(true)
    const afterMark = readInspectQueue(storage)
    expect(isReviewedItem(afterMark[1])).toBe(true)

    clearInspectQueue(storage)
    expect(readInspectQueue(storage)).toEqual([])
  })

  it('handles corrupt JSON and broken storage gracefully', () => {
    const storage = memoryStorage()
    storage.setItem('glyph-atlas:inspect-queue', '{bad-json')
    expect(readInspectQueue(storage)).toEqual([])

    const brokenStorage = {
      getItem: () => { throw new Error('blocked') },
      setItem: () => { throw new Error('blocked') },
      removeItem: () => { throw new Error('blocked') },
    }
    rememberInspectQueue([{ id: 'a1' }, { id: 'a2' }], brokenStorage)
    expect(readInspectQueue(brokenStorage)).toEqual([{ id: 'a1' }, { id: 'a2' }])
    expect(markInspectQueueReviewed('a1', brokenStorage)).toBe(true)
    expect(readInspectQueue(brokenStorage)[0].state).toBe('checked')
    clearInspectQueue(brokenStorage)
    expect(readInspectQueue(brokenStorage)).toEqual([])

    // When writes fail (quota exceeded) but reads still succeed, prefer newer memory fallback
    const backing = memoryStorage()
    rememberInspectQueue([{ id: 'old' }], backing)
    const quotaStorage = {
      getItem: k => backing.getItem(k),
      setItem: () => { throw new Error('QuotaExceededError') },
      removeItem: k => backing.removeItem(k),
    }
    rememberInspectQueue([{ id: 'a' }, { id: 'b' }], quotaStorage)
    expect(readInspectQueue(quotaStorage).map(i => i.id)).toEqual(['a', 'b'])
    expect(markInspectQueueReviewed('b', quotaStorage)).toBe(true)
    expect(readInspectQueue(quotaStorage)[1].state).toBe('checked')
    clearInspectQueue(backing)
  })
})
