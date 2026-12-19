import { describe, expect, it } from 'bun:test'
import { keepCurrentRecord } from '../src/lib/inspectQueue.js'

describe('keepCurrentRecord', () => {
  const preview = { id: '29sg001h', revision: 1, label: '所' }
  const loaded = {
    id: '29sg001h',
    revision: 0,
    label: '所',
    crop_version: '29sg001h@84b511f303c6efb4dbefc8eddb60a1d72c70fa8aa61d59fa2bb7b8161ccdd9ab@1442,841,84,134',
  }

  it('replaces a gallery preview even when its raw revision exceeds the settled revision', () => {
    expect(keepCurrentRecord(preview, loaded, false)).toBe(false)
  })

  it('keeps a fresh record that already moved past the fetched revision', () => {
    const newer = { ...loaded, revision: 1 }
    expect(keepCurrentRecord(newer, loaded, true)).toBe(true)
  })

  it('replaces a fresh record when the fetched revision is equal or newer, or for another crop', () => {
    expect(keepCurrentRecord(loaded, loaded, true)).toBe(false)
    expect(keepCurrentRecord(loaded, { ...loaded, revision: 1 }, true)).toBe(false)
    expect(keepCurrentRecord({ ...loaded, id: 'other', revision: 5 }, loaded, true)).toBe(false)
  })
})
