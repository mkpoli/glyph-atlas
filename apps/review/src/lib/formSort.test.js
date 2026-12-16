import { describe, expect, it } from 'bun:test'
import { buildIdsMap, idsKeyOf, sortFormList } from './formSort.js'

describe('formSort', () => {
  const composed = [
    { id: 's1', label: '⿰日寺', chars: ['時', '旹'], folded: [{ id: 'f1', label: '⿱日寺', chars: ['旹'] }] },
    { id: 's2', label: '⿰日寸', chars: ['时', '吋'] },
  ]
  const idsMap = buildIdsMap(composed)

  it('builds IDS map with folded layouts grouped under parent structure', () => {
    expect(idsMap.get('時')).toBe('⿰日寺')
    expect(idsMap.get('旹')).toBe('⿰日寺\0⿱日寺')
    expect(idsMap.get('时')).toBe('⿰日寸')
    expect(idsKeyOf({ char: '⿰日土' }, idsMap)).toBe('⿰日土')
    expect(idsKeyOf({ char: 'あ' }, idsMap)).toBe('')
  })

  it('sorts by most crops descending by default, preserving original order on ties', () => {
    const items = [
      { char: '旹', count: 10, corpus_count: 5 },
      { char: '時', count: 100, corpus_count: 50 },
      { char: '时', count: 15, corpus_count: 0 },
      { char: '吋', count: 0, corpus_count: 0 },
    ]
    expect(sortFormList(items, 'crops', idsMap).map(v => v.char)).toEqual(['時', '旹', '时', '吋'])
  })

  it('sorts by IDS lexicographically, breaking ties by crop count descending and placing non-IDS last', () => {
    const items = [
      { char: 'あ', count: 500, corpus_count: 0 },
      { char: '時', count: 100, corpus_count: 0 },
      { char: '吋', count: 2, corpus_count: 0 },
      { char: '时', count: 50, corpus_count: 0 },
      { char: '旹', count: 10, corpus_count: 0 },
    ]
    // ⿰日寸 (U+5BF8) < ⿰日寺 (U+5BFA) < ⿰日寺\0⿱日寺 < ''
    expect(sortFormList(items, 'ids', idsMap).map(v => v.char)).toEqual(['时', '吋', '時', '旹', 'あ'])
  })
})
