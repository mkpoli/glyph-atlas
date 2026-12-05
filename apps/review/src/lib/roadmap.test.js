import { describe, expect, test } from 'bun:test'
import { STAGES, tally, detailedTally, editionStats, publishedTotals } from './roadmap.js'

describe('roadmap stats', () => {
  test('Guangyun includes the published Siku Quanshu edition and its counts', () => {
    const work = STAGES.flatMap(stage => stage.works).find(work => work.title === '廣韻')
    const editions = work.editions.filter(edition => edition.source === 'guangyun-siku')
    expect(editions.length).toBe(1)
    const [edition] = editions
    expect(edition.edition).toBe('原本廣韻（四庫全書本，五卷）')
    expect(edition.holder).toBe('')
    expect(decodeURIComponent(edition.href)).toBe('https://commons.wikimedia.org/wiki/File:原本廣韻卷一.pdf')
    expect(edition.status).toBe('published')
    const counts = { books: 5, pages: 100, crops: 1000 }
    const published = { by_prefix: { 'guangyun-siku': counts } }
    expect(editionStats(edition, published)).toEqual(counts)
    expect(publishedTotals(STAGES, published)).toEqual({ editions: 1, ...counts })
  })

  test('Zihui Bu credits the linked Peking University copy and retains published counts', () => {
    const work = STAGES.flatMap(stage => stage.works).find(work => work.title === '字彙補')
    const edition = work.editions.find(edition => edition.href === 'https://archive.org/details/02076801.cn')
    expect(edition.holder).toBe('北京大學圖書館')
    expect(edition.source).toBe('zihuibu-hyl')
    expect(edition.status).toBe('published')
    const counts = { books: 12, pages: 100, crops: 1000 }
    expect(editionStats(edition, { by_prefix: { 'zihuibu-hyl': counts } })).toEqual(counts)
  })

  test('detailedTally matches tally and tracks works, holders and stages', () => {
    const basic = tally()
    const full = detailedTally()
    expect(full.editions.published).toBe(basic.published)
    expect(full.editions.underway).toBe(basic.underway)
    expect(full.editions.planned).toBe(basic.planned)
    expect(full.editions.chosen + full.editions.open).toBe(full.editions.total)
    expect(full.works.published + full.works.underway + full.works.planned).toBe(full.works.total)
    expect(full.holders).toBeGreaterThan(5)
    expect(full.byStage.dictionaries.editions.published).toBeGreaterThanOrEqual(25)
  })

  test('editionStats and publishedTotals resolve prefix and per-book counts', () => {
    const published = {
      by_prefix: { 'jiyun-song': { books: 10, pages: 134, crops: 32994 } },
      by_book: { 'ecang-heishuicheng:inv-207': { books: 1, pages: 28, crops: 4263 } },
    }
    expect(editionStats({ source: 'jiyun-song' }, published)).toEqual({ books: 10, pages: 134, crops: 32994 })
    expect(editionStats({ source: 'ecang-heishuicheng:inv-207' }, published)).toEqual({ books: 1, pages: 28, crops: 4263 })
    expect(editionStats({ source: 'missing' }, published)).toBeNull()
    const totals = publishedTotals(STAGES, published)
    expect(totals).toEqual({ editions: 2, books: 11, pages: 162, crops: 37257 })
  })
})
