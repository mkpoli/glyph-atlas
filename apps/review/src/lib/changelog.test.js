import { describe, expect, test } from 'bun:test'
import { buildChangelogUrl, creditInitial, groupChangelogByMonth } from './changelog.js'

describe('buildChangelogUrl', () => {
  test('omits default values and encodes active filters', () => {
    expect(buildChangelogUrl({ project: 'glyph-atlas', lang: 'en', kind: 'all', source: 'all' }))
      .toBe('/api/changelog?project=glyph-atlas&lang=en')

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
