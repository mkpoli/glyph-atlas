import { describe, expect, test } from 'bun:test'
import { MILESTONES, axisDays, corpusIndex, corpusRanking, dailySeries, dayNumber, dayOf, layoutFlags, monthGroups, niceScale } from './siteTimeline.js'

describe('site timeline', () => {
  test('milestones run in date order under their months', () => {
    expect(MILESTONES.map(item => item.date)).toEqual(MILESTONES.map(item => item.date).sort())
    const groups = monthGroups(MILESTONES)
    expect(groups.map(group => group.key)).toEqual(['2026-09', '2026-10', '2026-11', '2026-12'])
    expect(groups.reduce((sum, group) => sum + group.items.length, 0)).toBe(MILESTONES.length)
    expect(MILESTONES.filter(item => item.major).map(item => item.id)).toContain('founded')
  })

  test('a daily series fills the days between records and runs on to the last day asked for', () => {
    const series = dailySeries([
      { day: '2026-10-19', value: 2, delta: 2 },
      { day: '2026-10-22', value: 5, delta: 3 },
    ], '2026-10-23')
    expect(series.map(point => [point.day, point.value, point.delta])).toEqual([
      ['2026-10-19', 2, 2], ['2026-10-20', 2, 0], ['2026-10-21', 2, 0], ['2026-10-22', 5, 3], ['2026-10-23', 5, 0],
    ])
    expect(dayOf(dayNumber('2026-12-06'))).toBe('2026-12-06')
    expect(dailySeries([])).toEqual([])
    expect(dailySeries([{ day: '2026-10-19', value: 1, delta: 1 }], '2026-10-01')).toHaveLength(1)
  })

  test('a count axis has whole steps and covers the largest value', () => {
    expect(niceScale(87).ticks).toEqual([0, 25, 50, 75, 100])
    expect(niceScale(6572).ticks).toEqual([0, 2000, 4000, 6000, 8000])
    expect(niceScale(3).ticks).toEqual([0, 1, 2, 3])
    expect(niceScale(0).max).toBe(1)
    for (const most of [1, 7, 49, 131, 2500, 99999]) {
      const scale = niceScale(most)
      expect(scale.max).toBeGreaterThanOrEqual(most)
      expect(scale.ticks.every(Number.isInteger)).toBe(true)
    }
  })

  test('a date axis keeps both ends and the month starts that have room', () => {
    const first = dayNumber('2026-10-20'), last = dayNumber('2026-12-06')
    const wide = axisDays(first, last, 1200).map(dayOf)
    expect(wide[0]).toBe('2026-10-20')
    expect(wide.at(-1)).toBe('2026-12-06')
    expect(wide).toContain('2026-11-01')
    expect(wide).toContain('2026-12-01')
    expect(axisDays(first, last, 120).map(dayOf)).toEqual(['2026-10-20', '2026-12-06'])
  })

  test('chart labels never overlap, and a major milestone is placed first', () => {
    const flags = [
      { id: 'a', x: 100, width: 80 },
      { id: 'b', x: 110, width: 80 },
      { id: 'c', x: 120, width: 80, major: true },
      { id: 'd', x: 600, width: 80 },
    ]
    const places = layoutFlags(flags, { lanes: 2, min: 0, max: 700 })
    expect(places.has('c')).toBe(true)
    expect(places.get('d')).toMatchObject({ lane: 1, side: 'right' })
    const placed = [...places.values()]
    for (const one of placed) for (const other of placed) {
      if (one !== other && one.lane === other.lane) expect(one.to <= other.from || other.to <= one.from).toBe(true)
    }
    expect(layoutFlags([{ id: 'wide', x: 10, width: 500 }], { lanes: 3, min: 0, max: 200 }).size).toBe(0)
  })

  test('corpora are named from the roadmap and ranked with their share of all crops', () => {
    const names = corpusIndex()
    expect(names.get('codh')).toMatchObject({ title: '日本古典籍くずし字データセット', lang: 'ja' })
    expect(names.get('jiyun-song').title).toBe('集韻')
    expect(names.has('no-such-corpus')).toBe(false)

    const { rows, rest } = corpusRanking([
      { key: 'codh', crops: 600, pages: 10, books: 2 },
      { key: 'hl', crops: 300, pages: 5, books: 1 },
      { key: 'ws', crops: 50, pages: 1, books: 1 },
    ], 1000, 5, 2)
    expect(rows.map(row => [row.rank, row.key, row.share, row.width])).toEqual([[1, 'codh', .6, 1], [2, 'hl', .3, .5]])
    expect(rest).toEqual({ count: 3, crops: 100, share: .1, width: 100 / 600 })
    expect(corpusRanking([{ key: 'codh', crops: 10, pages: 1, books: 1 }], 10, 1).rest).toBeNull()
  })
})
