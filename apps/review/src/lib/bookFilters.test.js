import { describe, expect, test } from 'bun:test'
import {
  bookCentury,
  bookPrimaryStyle,
  bookProduction,
  bookStyles,
  countBookFacets,
  filterBookItems,
  parsePeriodKey,
  parsePeriodParam,
  parseProductionParam,
  parseStyleParam,
  serializeBookParams,
  sortPeriodKeys,
} from './bookFilters.js'

const SAMPLE_BOOKS = [
  {
    id: 'codh:100249371',
    title: '好色一代男',
    style: 'cursive',
    styles: ['cursive'],
    production: 'printed/woodblock',
    dating: { witness: { kind: 'printed', start: 1682, end: 1682 } },
    box_count: 500,
    page_count: 40,
    has_pages: true,
  },
  {
    id: 'codh:200003076',
    title: '源氏物語',
    style: 'running',
    styles: ['running', 'cursive'],
    production: 'handwritten',
    dating: { witness: { kind: 'copied', start: 1750, end: 1750 } },
    box_count: 800,
    page_count: 0,
    has_pages: false,
  },
  {
    id: 'kangxi-zidian-wul:1',
    title: '康熙字典子集上（清道光七年重刊本）',
    style: 'ming',
    styles: ['ming'],
    production: 'printed/woodblock',
    dating: { witness: { kind: 'printed', start: 1827, end: 1827 } },
    box_count: 1200,
    page_count: 80,
    has_pages: true,
  },
  {
    id: 'kangxi-zidian-wul:2',
    title: '康熙字典子集下（清道光七年重刊本）',
    style: 'ming',
    styles: ['ming'],
    production: 'printed/woodblock',
    dating: { witness: { kind: 'printed', start: 1827, end: 1827 } },
    box_count: 1100,
    page_count: 75,
    has_pages: true,
  },
  {
    id: 'codh-tensho:1',
    title: '新撰篆書字典',
    style: 'seal',
    styles: ['seal', 'regular'],
    production: 'printed/type/wood',
    dating: {},
    box_count: 3000,
    page_count: 0,
    has_pages: false,
  },
  {
    id: 'hl:unassessed',
    title: '無題草稿',
    style: null,
    styles: [],
    production: null,
    dating: { composed: { kind: 'composed', start: 1912, end: 1912 } },
    box_count: 120,
    page_count: 10,
    has_pages: true,
  },
]

describe('bookStyles and bookPrimaryStyle', () => {
  test('reads assessed styles array and ignores unassessed/unknown values', () => {
    expect(bookStyles({ styles: ['running', 'unassessed', 'cursive', 'running', 'bogus'] })).toEqual(['running', 'cursive'])
    expect(bookStyles({ style: 'regular' })).toEqual(['regular'])
    expect(bookStyles({ style: 'unassessed', styles: [] })).toEqual([])
    expect(bookPrimaryStyle({ styles: ['ming', 'regular'] })).toBe('ming')
    expect(bookPrimaryStyle({ styles: [] })).toBeNull()
  })
})

describe('bookProduction', () => {
  test('buckets production subpaths cleanly', () => {
    expect(bookProduction({ production: 'printed/woodblock' })).toBe('printed/woodblock')
    expect(bookProduction({ production: 'printed/type/wood' })).toBe('printed/type')
    expect(bookProduction({ production: 'printed/type/metal/lead' })).toBe('printed/type')
    expect(bookProduction({ production: 'printed/lithograph' })).toBe('printed')
    expect(bookProduction({ production: 'inscribed/stone' })).toBe('inscribed')
    expect(bookProduction({ production: 'handwritten' })).toBe('handwritten')
    expect(bookProduction({ production: null })).toBe('unknown')
  })
})

describe('bookCentury and period sorting', () => {
  test('derives century from witness date, falling back to composed or undated', () => {
    expect(bookCentury(SAMPLE_BOOKS[0])).toBe('1600-1699')
    expect(bookCentury(SAMPLE_BOOKS[4])).toBe('undated')
    expect(bookCentury(SAMPLE_BOOKS[5])).toBe('1900-1999')
    expect(parsePeriodKey('1600-1699')).toEqual({ start: 1600, end: 1699, precision: 'years' })
    expect(parsePeriodKey('undated')).toBeNull()
    expect(sortPeriodKeys(['1900-1999', 'undated', '1600-1699', '1800-1899'])).toEqual([
      '1600-1699', '1800-1899', '1900-1999', 'undated',
    ])
  })
})

describe('filterBookItems', () => {
  test('filters by single and multiple styles including unassessed', () => {
    expect(filterBookItems(SAMPLE_BOOKS, { styles: ['ming'] }).map(b => b.id)).toEqual([
      'kangxi-zidian-wul:1',
      'kangxi-zidian-wul:2',
    ])
    expect(filterBookItems(SAMPLE_BOOKS, { styles: ['cursive'] }).map(b => b.id)).toEqual([
      'codh:100249371',
      'codh:200003076',
    ])
    expect(filterBookItems(SAMPLE_BOOKS, { styles: ['unassessed'] }).map(b => b.id)).toEqual([
      'hl:unassessed',
    ])
  })

  test('combines style, production, period, and pagesOnly filters', () => {
    expect(filterBookItems(SAMPLE_BOOKS, {
      styles: ['ming', 'cursive'],
      productions: ['printed/woodblock'],
      periods: ['1800-1899'],
      pagesOnly: true,
    }).map(b => b.id)).toEqual(['kangxi-zidian-wul:1', 'kangxi-zidian-wul:2'])

    expect(filterBookItems(SAMPLE_BOOKS, { productions: ['printed/type'] }).map(b => b.id)).toEqual([
      'codh-tensho:1',
    ])

    expect(filterBookItems(SAMPLE_BOOKS, { pagesOnly: true }).map(b => b.id)).toEqual([
      'codh:100249371',
      'kangxi-zidian-wul:1',
      'kangxi-zidian-wul:2',
      'hl:unassessed',
    ])

    // Local records without explicit `has_pages` fall back to `page_count > 0`.
    expect(filterBookItems([
      { id: 'local:0', page_count: 0 },
      { id: 'local:5', page_count: 5 },
    ], { pagesOnly: true }).map(b => b.id)).toEqual(['local:5'])
  })
})

describe('countBookFacets', () => {
  test('counts grouped books rather than raw volumes and excludes the facet own selection', () => {
    const facets = countBookFacets(SAMPLE_BOOKS, { styles: ['ming'] })
    // Two Kangxi volumes collapse into one grouped book.
    expect(facets.styleCounts.ming).toBe(1)
    expect(facets.styleCounts.cursive).toBe(2)
    expect(facets.styleCounts.unassessed).toBe(1)
    // Production and period facets respect the active style=['ming'] filter.
    expect(facets.productionCounts).toEqual({ 'printed/woodblock': 1 })
    expect(facets.periodCounts).toEqual({ '1800-1899': 1 })
  })
})

describe('URL param parsing and serialization', () => {
  test('round-trips valid params and drops invalid entries', () => {
    expect(parseStyleParam('running,cursive,bogus,running')).toEqual(['running', 'cursive'])
    expect(parseProductionParam('printed/woodblock,unknown,nope')).toEqual(['printed/woodblock', 'unknown'])
    expect(parsePeriodParam('1700-1799,undated,bad')).toEqual(['1700-1799', 'undated'])
    const params = serializeBookParams({
      q: '康熙',
      genre: 'dictionaries',
      styles: ['ming', 'regular'],
      productions: ['printed/woodblock'],
      periods: ['1800-1899'],
      pagesOnly: true,
    })
    expect(params.toString()).toBe(
      'q=%E5%BA%B7%E7%86%99&genre=dictionaries&style=ming%2Cregular&production=printed%2Fwoodblock&period=1800-1899&pages=1',
    )
  })
})
