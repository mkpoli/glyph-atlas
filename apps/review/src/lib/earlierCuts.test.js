import { describe, expect, it } from 'bun:test'
import { earlierVersions, hasCutDate } from './earlierCuts.js'

describe('hasCutDate', () => {
  it('accepts valid date strings and rejects null, empty, boolean, and invalid values', () => {
    expect(hasCutDate('2026-10-03T15:27:32.712Z')).toBe(true)
    expect(hasCutDate(null)).toBe(false)
    expect(hasCutDate(undefined)).toBe(false)
    expect(hasCutDate('')).toBe(false)
    expect(hasCutDate(false)).toBe(false)
    expect(hasCutDate('not-a-date')).toBe(false)
  })
})

describe('earlierVersions', () => {
  it('returns every version before the last one, oldest first', () => {
    const first = { id: 'c@a@1,2,3,4', image: '/a.webp', at: '2026-10-01T00:00:00.000Z' }
    const second = { id: 'c@b@1,2,3,4', image: '/b.webp', at: null }
    const current = { id: 'c@c@1,2,3,4', image: '/c.webp', at: '2026-10-03T00:00:00.000Z' }
    expect(earlierVersions({ versions: [first, second, current] })).toEqual([first, second])
  })

  it('returns an empty list when only the current cut or no versions exist', () => {
    expect(earlierVersions({ versions: [{ id: 'c@c@1,2,3,4', image: '/c.webp', at: null }] })).toEqual([])
    expect(earlierVersions({ versions: [] })).toEqual([])
    expect(earlierVersions(null)).toEqual([])
  })
})
