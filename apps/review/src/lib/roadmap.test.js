import { describe, expect, test } from 'bun:test'
import { STAGES, tally, detailedTally, editionStats, mergeSubmissions, publishedTotals, filterEditionTag } from './roadmap.js'

describe('roadmap stats', () => {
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

  test('mergeSubmissions categorizes new proposals into matching stages and deduplicates static editions', () => {
    const merged = mergeSubmissions(STAGES, [
      {
        id: 'backfill-1468',
        title: '集韻',
        edition: '清影宋抄本',
        holder: '天一閣博物院',
        source_key: 'jiyun-tianyige',
        source_url: 'https://commons.wikimedia.org/wiki/File:Tianyige.pdf',
        manifest_url: 'https://commons.wikimedia.org/wiki/File:Tianyige.pdf',
        stage: 'dictionaries',
        status: 'published',
        credit: { name: '玄晖allen', image: 'https://example.com/a.png' },
      },
      {
        id: 'backfill-1603',
        title: '解観左券',
        edition: '海上随鷗（国書データベース 300080902）',
        holder: '国文学研究資料館',
        source_key: null,
        source_url: 'https://kokusho.nijl.ac.jp/biblio/300080902/1?ln=ja',
        manifest_url: 'https://kokusho.nijl.ac.jp/biblio/300080902/manifest',
        page_count: 38,
        stage: 'miscellanies',
        status: 'planned',
        credit: { name: 'ammonia', image: null },
      },
    ])

    const jiyun = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '集韻')
    expect(jiyun.credit).toBe('千千结')
    expect(jiyun.editions.filter(e => e.source === 'jiyun-tianyige')).toHaveLength(1)
    expect(jiyun.editions.find(e => e.source === 'jiyun-tianyige').creditImage).toBe('https://example.com/a.png')

    const miscellanies = merged.find(s => s.key === 'miscellanies')
    const kaikan = miscellanies.works.find(w => w.title === '解観左券')
    expect(kaikan).toBeTruthy()
    expect(kaikan.credit).toBe('ammonia')
    expect(kaikan.editions[0].pageCount).toBe(38)
    expect(kaikan.editions[0].status).toBe('planned')

    const calligraphy = merged.find(s => s.key === 'calligraphy')
    expect(calligraphy.works.every(w => w.credit === 'mkpoli')).toBe(true)
  })
})

test('Siku filtering counts editions and keeps other copies out of their works', () => {
  const filtered = filterEditionTag(mergeSubmissions(), 'siku')
  const editions = filtered.flatMap(stage => stage.works.flatMap(work => work.editions))
  expect(editions.map(edition => edition.source)).toEqual(['guangyun-siku', 'hongwu-zhengyun-commons'])
  expect(detailedTally(filtered).editions).toMatchObject({ total: 2, published: 2, open: 0 })
  expect(editions.every(edition => edition.book === edition.source + ':')).toBe(true)
  expect(filterEditionTag(STAGES, 'unknown').every(stage => !stage.works.length)).toBe(true)
  expect(STAGES.find(stage => stage.key === 'dictionaries').works.find(work => work.title === '廣韻').editions.length).toBeGreaterThan(1)
})
