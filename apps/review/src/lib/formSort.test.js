import { describe, expect, it } from 'bun:test'
import { buildIdsMap, buildStructureMap, groupFormList, idsKeyOf, sortFormList } from './formSort.js'
import { cardTargets } from './cardTiers.js'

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

  it('maps twins to cardChar structure and prefers idsMap over raw described IDS', () => {
    const withFoldedDesc = [
      { id: 's1', label: '⿺辶禺', chars: ['遇', '⿰辵禺'], folded: [{ id: 'f1', label: '⿰辵禺', chars: ['⿰辵禺'] }] },
    ]
    const map = buildIdsMap(withFoldedDesc, ['𦤀'], '遇')
    expect(idsKeyOf({ char: '𦤀' }, map)).toBe('⿺辶禺')
    expect(idsKeyOf({ char: '⿰辵禺' }, map)).toBe('⿺辶禺\0⿰辵禺')
  })

  it('sorts wrapped mixed-tier entries (members, written, described, seals) in one unified order', () => {
    const wrapped = [
      { kind: 'member', item: { char: '器', count: 523 } },
      { kind: 'member', item: { char: '𠾓', count: 0 } },
      { kind: 'written', item: { char: '噐', count: 51 } },
      { kind: 'described', item: { char: '⿰日土', count: 25 } },
      { kind: 'seal', item: { char: '𽙟', count: 6 } },
    ]
    const byCrops = sortFormList(wrapped, 'crops', idsMap, e => e.item.count, e => e.item)
    expect(byCrops.map(e => [e.kind, e.item.count])).toEqual([
      ['member', 523],
      ['written', 51],
      ['described', 25],
      ['seal', 6],
      ['member', 0],
    ])
  })

  it('sorts by 構型 group order matching the Structure row, own forms before folded layouts, ungrouped last', () => {
    const structureMap = buildStructureMap(composed, ['𦤀'], '時')
    const items = [
      { char: 'あ', count: 999, corpus_count: 0 },
      { char: '吋', count: 2, corpus_count: 0 },
      { char: '时', count: 50, corpus_count: 0 },
      { char: '旹', count: 200, corpus_count: 0 },
      { char: '時', count: 100, corpus_count: 0 },
      { char: '𦤀', count: 5, corpus_count: 0 },
    ]
    // Group 0 (s1): own ['時' (100), '𦤀' (5)], then folded ['旹' (200)]; Group 1 (s2): ['时' (50), '吋' (2)]; Ungrouped: ['あ' (999)]
    expect(sortFormList(items, 'structure', idsMap, undefined, undefined, structureMap).map(v => v.char))
      .toEqual(['時', '𦤀', '旹', '时', '吋', 'あ'])
  })

  it('groups forms by 構型 in Structure row order with trailing ungrouped bucket and sorts within each group', () => {
    const items = [
      { char: 'あ', count: 500, corpus_count: 0 },
      { char: '吋', count: 2, corpus_count: 0 },
      { char: '时', count: 50, corpus_count: 0 },
      { char: '旹', count: 10, corpus_count: 0 },
      { char: '時', count: 100, corpus_count: 0 },
    ]
    const grouped = groupFormList(items, composed, 'crops', idsMap)
    expect(grouped.map(g => [g.id, g.label, g.items.map(v => v.char)])).toEqual([
      ['s1', '⿰日寺', ['時', '旹']],
      ['s2', '⿰日寸', ['时', '吋']],
      [null, '', ['あ']],
    ])
  })

  it('prefers individual member counts over grapheme aggregate totals in cardTargets', () => {
    const card = {
      char: '時',
      code_point: 'U+6642',
      grapheme: {
        char: '時',
        code_point: 'U+6642',
        count: 11,
        members: [
          { char: '時', code_point: 'U+6642', count: 1, corpus_count: 0 },
          { char: '时', code_point: 'U+65F6', count: 10, corpus_count: 0 },
        ],
      },
    }
    const sorted = sortFormList(cardTargets(card), 'crops')
    expect(sorted.map(v => [v.char, v.count])).toEqual([['时', 10], ['時', 1]])
  })
})
