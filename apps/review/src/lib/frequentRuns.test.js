import { beforeEach, describe, expect, mock, test } from 'bun:test'

let mockNgramCounts = async () => ({ items: [] })
mock.module('./ngrams.js', () => ({
  ngramCounts: (...args) => mockNgramCounts(...args),
}))

const { clearFrequentServerCache, frequent, runsWith } = await import('./frequentRuns.js')

describe('frequentRuns SSR isolate cache', () => {
  beforeEach(() => {
    clearFrequentServerCache()
  })

  test('reuses resolved ngram lists across SSR calls without sharing request-scoped fetch', async () => {
    let calls = 0
    mockNgramCounts = async (kind) => {
      calls += 1
      return {
        items: kind === 'pair'
          ? [{ text: '近世', n: 42, vertical: 40 }]
          : [{ text: '近代史', n: 15, vertical: 12 }],
      }
    }

    const first = await runsWith('近')
    expect(calls).toBe(2)
    expect(first.map(r => r.text)).toEqual(['近世', '近代史'])

    const second = await runsWith('世')
    expect(calls).toBe(2)
    expect(second.map(r => r.text)).toEqual(['近世'])
  })

  test('does not cache failed SSR fetches', async () => {
    let calls = 0
    mockNgramCounts = async () => {
      calls += 1
      throw new Error('unavailable')
    }
    await expect(frequent('pair')).rejects.toThrow('unavailable')
    expect(calls).toBe(1)

    mockNgramCounts = async () => {
      calls += 1
      return { items: [{ text: '天下', n: 99, vertical: 90 }] }
    }
    const items = await frequent('pair')
    expect(calls).toBe(2)
    expect(items).toEqual([{ text: '天下', n: 99, vertical: 90 }])
  })
})
