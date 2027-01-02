import { describe, expect, test } from 'bun:test'
import {
  buildChangelogUrl,
  creditInitial,
  groupChangelogByMonth,
  parseChangelogKinds,
  serializeChangelogKinds,
  toggleChangelogKind,
} from './changelog.js'

describe('changelog multi-select kinds', () => {
  test('parses comma-separated kinds in canonical order and preserves internal deep links', () => {
    expect(parseChangelogKinds('fix,feat')).toEqual(['feat', 'fix'])
    expect(parseChangelogKinds('feat,fix,feat,bogus')).toEqual(['feat', 'fix'])
    expect(parseChangelogKinds('internal')).toEqual(['internal'])
    expect(parseChangelogKinds('feat,internal')).toEqual(['feat', 'internal'])
    expect(parseChangelogKinds('all')).toEqual([])
    expect(parseChangelogKinds('feat,all')).toEqual([])
    expect(parseChangelogKinds('')).toEqual([])
  })

  test('toggles categories, resets on all, and preserves explicit 5-kind filter when internal is included', () => {
    let kinds = []
    kinds = toggleChangelogKind(kinds, 'feat')
    expect(kinds).toEqual(['feat'])
    kinds = toggleChangelogKind(kinds, 'fix')
    expect(kinds).toEqual(['feat', 'fix'])
    kinds = toggleChangelogKind(kinds, 'feat')
    expect(kinds).toEqual(['fix'])
    kinds = toggleChangelogKind(kinds, 'fix')
    expect(kinds).toEqual([])

    // Selecting all five collapses to All ([]) when internal is off, but stays explicit when internal is on
    expect(toggleChangelogKind(['feat', 'fix', 'data', 'perf'], 'docs')).toEqual([])
    expect(toggleChangelogKind(['feat', 'fix', 'data', 'perf'], 'docs', { includeInternal: true }))
      .toEqual(['feat', 'fix', 'data', 'perf', 'docs'])

    // Explicit All resets
    expect(toggleChangelogKind(['feat', 'data'], 'all')).toEqual([])
    expect(serializeChangelogKinds(['fix', 'feat'])).toBe('feat,fix')
    expect(serializeChangelogKinds([])).toBe('')
  })
})

describe('buildChangelogUrl', () => {
  test('omits default values and encodes active single and multi-select filters', () => {
    expect(buildChangelogUrl({ project: 'glyph-atlas', lang: 'en', kind: 'all', source: 'all' }))
      .toBe('/api/changelog?project=glyph-atlas&lang=en')

    expect(buildChangelogUrl({ project: 'glyph-atlas', lang: 'en', kinds: ['fix', 'feat'] }))
      .toBe('/api/changelog?project=glyph-atlas&lang=en&kind=feat%2Cfix')

    expect(buildChangelogUrl({
      project: 'unencoded-db',
      lang: 'zh-Hant',
      kind: 'feat',
      source: 'pre-pr',
      includeInternal: true,
      credit: '千千结',
      month: '2026-12',
      q: '玉篇',
      offset: 50,
      limit: 50,
    })).toBe('/api/changelog?project=unencoded-db&lang=zh-Hant&kind=feat&source=pre-pr&include_internal=1&credit=%E5%8D%83%E5%8D%83%E7%BB%93&month=2026-12&q=%E7%8E%89%E7%AF%87&offset=50&limit=50')
  })
})

describe('creditInitial', () => {
  test('extracts leading grapheme and strips @ prefix', () => {
    expect(creditInitial('@GengoJiro')).toBe('G')
    expect(creditInitial('千千结')).toBe('千')
    expect(creditInitial('Syzygy')).toBe('S')
    expect(creditInitial('')).toBe('?')
  })
})

describe('groupChangelogByMonth', () => {
  test('groups descending entries into contiguous month buckets', () => {
    const groups = groupChangelogByMonth([
      { id: '1', date: '2026-12-11' },
      { id: '2', date: '2026-12-09' },
      { id: '3', date: '2026-11-30' },
    ])
    expect(groups.map(g => [g.key, g.items.length])).toEqual([
      ['2026-12', 2],
      ['2026-11', 1],
    ])
  })
})
