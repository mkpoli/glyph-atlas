import { describe, expect, test } from 'bun:test'
import {
  bookCentury,
  bookPrimaryStyle,
  bookProduction,
  bookStyles,
  bookTags,
  countBookFacets,
  filterBookItems,
  groupBookTags,
  parsePeriodKey,
  parsePeriodParam,
  parseProductionParam,
  parseStyleParam,
  parseTagParam,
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
    expect(parseTagParam('rhyme-book, chinese, bad tag!, chinese, custom_1')).toEqual(['chinese', 'rhyme-book', 'custom_1'])
    const params = serializeBookParams({
      q: '康熙',
      genre: 'dictionaries',
      styles: ['ming', 'regular'],
      productions: ['printed/woodblock'],
      periods: ['1800-1899'],
      tags: ['chinese', 'character-book'],
      pagesOnly: true,
    })
    expect(params.toString()).toBe(
      'q=%E5%BA%B7%E7%86%99&genre=dictionaries&style=ming%2Cregular&production=printed%2Fwoodblock&period=1800-1899&tag=chinese%2Ccharacter-book&pages=1',
    )
  })
})

describe('bookTags and tag filtering', () => {
  test('derives tradition, category, and series tags and preserves explicit item tags', () => {
    expect(bookTags({
      id: 'guangyun-jusong:1',
      title: '鉅宋廣韻卷一（宋乾道五年刻本）',
      production: 'printed/woodblock',
    })).toEqual(['chinese', 'rhyme-book', 'zhsy'])

    // Exact 四庫全書 tag excludes 四庫薈要 (#1636), and appended 玉篇廣韻指南 does not misclassify 玉篇 as a rhyme book.
    const huiyao = bookTags({
      id: 'yupian-huiyao:1',
      title: '大廣益會玉篇（清乾隆間摛藻堂四庫全書薈要寫本）附玉篇廣韻指南',
    })
    expect(huiyao).toContain('siku-huiyao')
    expect(huiyao).toContain('character-book')
    expect(huiyao).not.toContain('siku-quanshu')
    expect(huiyao).not.toContain('rhyme-book')

    const siku = bookTags({
      id: 'leipian-siku:1',
      title: '類篇（文淵閣四庫全書本）',
    })
    expect(siku).toContain('siku-quanshu')
    expect(siku).not.toContain('siku-huiyao')

    // Wakokubon carries both Chinese work tradition and Japanese/wakokubon edition tags.
    const wakoku = bookTags({
      id: 'zihui-edo:1',
      title: '字彙子集（天明七年和刻本）',
    })
    expect(wakoku).toContain('chinese')
    expect(wakoku).toContain('japanese')
    expect(wakoku).toContain('wakokubon')
    expect(wakoku).toContain('character-book')

    // Explicit item.tags (including non-ASCII custom tags) are preserved and round-trip via parseTagParam.
    const custom = bookTags({
      id: 'hl:123',
      title: '折帖画帖',
      tags: ['Edo-Classic', 'japanese', '善本'],
    })
    expect(custom).toEqual(['japanese', 'edo-classic', '善本'])
    expect(custom).not.toContain('rubbing')
    expect(parseTagParam('善本,chinese,bad tag!')).toEqual(['chinese', '善本'])

    // Tangut EAP140 is tagged tangut, not chinese.
    expect(bookTags({ id: 'eap140:1', title: 'The Tangut Collection (EAP140)' })).toEqual(['tangut'])

    // Chinese prints held in Korean libraries are not misclassified as korean; Goryeo Longkan carries both.
    const kangxiNlk = bookTags({ id: 'kangxi-zidian-nlk:1', title: '康熙字典（清刻本）', holder: '韓國國立中央圖書館' })
    expect(kangxiNlk).toContain('chinese')
    expect(kangxiNlk).toContain('character-book')
    expect(kangxiNlk).not.toContain('korean')
    expect(bookTags({ id: 'longkan-goryeo:1', title: '龍龕手鏡（高麗本）' })).toEqual(['chinese', 'korean', 'character-book'])

    // Exact source keys containing `:` match roadmap entries directly, and bare `inscribed` maps to rubbing.
    const shuowenCodh = bookTags({ id: 'codh-tensho:TE00039', title: '說文解字' })
    expect(shuowenCodh).toContain('chinese')
    expect(shuowenCodh).toContain('character-book')
    expect(bookTags({ id: 'stone:1', title: '殘石', production: 'inscribed' })).toContain('rubbing')
  })

  test('filters with AND semantics across selected tags and computes faceted tagCounts', () => {
    const items = [
      { id: 'guangyun-jusong:1', title: '廣韻卷一', production: 'printed/woodblock', box_count: 10 },
      { id: 'zihui-edo:1', title: '字彙子集（和刻本）', production: 'printed/woodblock', box_count: 20 },
      { id: 'hl:1', title: '源氏物語', production: 'printed/woodblock', box_count: 30 },
      { id: 'dainam-quac-am-tu-vi:1', title: '大南國音字彙', production: 'printed/type', box_count: 40 },
    ]

    expect(filterBookItems(items, { tags: ['chinese'] }).map(b => b.id)).toEqual([
      'guangyun-jusong:1',
      'zihui-edo:1',
    ])
    expect(filterBookItems(items, { tags: ['chinese', 'wakokubon'] }).map(b => b.id)).toEqual([
      'zihui-edo:1',
    ])

    const facets = countBookFacets(items, { tags: ['chinese'] })
    expect(facets.tagCounts.chinese).toBe(2)
    expect(facets.tagCounts['rhyme-book']).toBe(1)
    expect(facets.tagCounts.wakokubon).toBe(1)
    expect(facets.tagCounts.vietnamese).toBeUndefined()

    expect(groupBookTags(['wakokubon', 'custom-x', 'chinese', 'rhyme-book'])).toEqual([
      { key: 'tradition', tags: ['chinese'] },
      { key: 'category', tags: ['rhyme-book'] },
      { key: 'series', tags: ['wakokubon'] },
      { key: 'custom', tags: ['custom-x'] },
    ])
  })
})
