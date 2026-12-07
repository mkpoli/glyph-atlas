import { describe, expect, it } from 'bun:test'
import { cropRanking } from '../src/lib/graphemeGroups.js'

describe('crop-count ranking', () => {
  const rows = [
    ['仮', 'U+4EEE', 10, 2], ['假', 'U+4EEE', 0, 7], ['', 'U+4EEE', 1, 0],
    ['か', 'U+304B', 1, 0, 1], ['か', 'U+52A0', 0, 3, 1],
    ['あ', 'U+3042', 1, 0], ['', 'U+3044', 0, 2],
  ]

  it('combines collection, corpus and unlabelled crops under their filed grapheme', () => {
    expect(cropRanking(rows)).toEqual([
      { key: 'U+4EEE', char: '仮', count: 20 },
      { key: 'U+52A0', char: '加', count: 3 },
      { key: 'U+3044', char: 'い', count: 2 },
      { key: 'U+3042', char: 'あ', count: 1 },
      { key: 'U+304B', char: 'か', count: 1 },
    ])
  })

  it('puts rare graphemes first and breaks ties the same way in either direction', () => {
    expect(cropRanking(rows, true).map(row => row.key)).toEqual(['U+3042', 'U+304B', 'U+3044', 'U+52A0', 'U+4EEE'])
    for (const fewest of [false, true]) {
      expect(cropRanking([...rows].reverse(), fewest)).toEqual(cropRanking(rows, fewest))
    }
  })

  it('keeps IDS and supplementary characters without normalizing their keys', () => {
    expect(cropRanking([['⿰木木', 'U+2FF0 U+6728 U+6728', 1, 0], ['𠀀', 'U+20000', 2, 0]]))
      .toEqual([{ key: 'U+20000', char: '𠀀', count: 2 }, { key: 'U+2FF0 U+6728 U+6728', char: '⿰木木', count: 1 }])
  })

  it('handles an empty collection and omits unfiled and zero-count entries', () => {
    expect(cropRanking([])).toEqual([])
    expect(cropRanking([['', '', 3, 0], ['無', 'U+7121', 0, 0]])).toEqual([])
  })

  it('leaves the source rows intact', () => {
    const copy = structuredClone(rows)
    cropRanking(rows); cropRanking(rows, true)
    expect(rows).toEqual(copy)
  })
})
