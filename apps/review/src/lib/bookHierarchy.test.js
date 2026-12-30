import { describe, expect, it } from 'bun:test'
import {
  GENRE_ORDER,
  bookFilterKey,
  bookMatchesQuery,
  classifyBookCorpus,
  classifyBookGenre,
  findWorkLabel,
  findWorkNode,
  genreLabelKey,
  groupBookHierarchy,
  groupGenreHierarchy,
  neighbourVolumes,
  nextUnfinishedVolume,
  parseBookEntry,
  roadmapWorkAnchor,
  splitMidParens,
  splitTrailingParens,
  versionFilterKey,
  workProgress,
  workReviewed,
} from './bookHierarchy.js'

describe('bookHierarchy', () => {
  it('balances nested parentheses in trailing edition info', () => {
    const res = splitTrailingParens('字彙補寅集（清康熙五年（1666）刊本（十二冊），Harvard-Yenching Library 藏）')
    expect(res).toEqual({
      head: '字彙補寅集',
      inner: '清康熙五年（1666）刊本（十二冊），Harvard-Yenching Library 藏',
    })
  })

  it('keeps Dunhuang manuscripts of one work as separate editions', () => {
    const [book] = groupBookHierarchy([
      { id: 'dunhuang:P.2528', title: '文選卷第二（敦煌寫本 P.2528）', page_count: 20 },
      { id: 'dunhuang:P.2527', title: '文選（敦煌寫本 P.2527）', page_count: 7 },
      { id: 'dunhuang:P.2658', title: '文選（敦煌寫本 P.2658）', page_count: 1 },
    ])
    expect(book.title).toBe('文選')
    expect(book.versions.map(v => [v.label, v.volumes.map(vol => vol.id)])).toEqual([
      ['敦煌寫本 P.2527', ['dunhuang:P.2527']],
      ['敦煌寫本 P.2528', ['dunhuang:P.2528']],
      ['敦煌寫本 P.2658', ['dunhuang:P.2658']],
    ])
  })

  it('splits mid-title edition parens followed by volume', () => {
    expect(splitMidParens('類聚名義抄（観智院本）仏上')).toEqual({
      book: '類聚名義抄',
      version: '観智院本',
      volume: '仏上',
    })
  })

  it('groups multi-version, multi-volume books into BOOK → VERSION → VOLUME', () => {
    const items = [
      { id: 'guangyun-naj:1', title: '廣韻卷一　上平聲（宋乾道五年刻本，國立公文書館（內閣文庫）藏）', count: 2000 },
      { id: 'guangyun-naj:2', title: '廣韻卷二　下平聲（宋乾道五年刻本，國立公文書館（內閣文庫）藏）', count: 1800 },
      { id: 'guangyun-jusong:1', title: '廣韻卷一　上平聲（宋乾道五年刻本，上海圖書館藏）', count: 1500 },
      // Volume 4 replacement printing still merges under guangyun-jusong version
      { id: 'guangyun-jusong:4', title: '廣韻卷四　去聲（元刻配補本，上海圖書館藏）', count: 500 },
      { id: 'guangyun-jusong:5', title: '廣韻卷五　入聲（宋乾道五年刻本，上海圖書館藏）', count: 1600 },
      { id: 'yayu-zilanguan:1', title: '雅余 雅余１（明萬曆二十五年滋蘭館刊本，內閣文庫藏）', count: 22708 },
      { id: 'yayu-zilanguan:2', title: '雅余 雅余２（明萬曆二十五年滋蘭館刊本，內閣文庫藏）', count: 26080 },
      { id: 'hk:butsurui', title: '物類品隲', count: 310 },
    ]
    const tree = groupBookHierarchy(items)
    const byTitle = new Map(tree.map(b => [b.title, b]))

    const gy = byTitle.get('廣韻')
    expect(gy.standalone).toBe(false)
    expect(gy.versions).toHaveLength(2)
    expect(gy.count).toBe(7400)
    expect(gy.volumeCount).toBe(5)
    // guangyun-naj has 3800, guangyun-jusong has 3600
    expect(gy.versions[0].label).toBe('宋乾道五年刻本，國立公文書館（內閣文庫）藏')
    expect(gy.versions[0].volumes.map(v => v.label)).toEqual(['卷一　上平聲', '卷二　下平聲'])
    expect(gy.versions[1].label).toBe('宋乾道五年刻本，上海圖書館藏')
    expect(gy.versions[1].volumes.map(v => v.id)).toEqual(['guangyun-jusong:1', 'guangyun-jusong:4', 'guangyun-jusong:5'])

    const yy = byTitle.get('雅余')
    expect(yy.standalone).toBe(false)
    expect(yy.versions).toHaveLength(1)
    expect(yy.versions[0].label).toBe('明萬曆二十五年滋蘭館刊本，內閣文庫藏')
    expect(yy.versions[0].volumes.map(v => v.label)).toEqual(['雅余１', '雅余２'])

    const solo = byTitle.get('物類品隲')
    expect(solo.standalone).toBe(true)
    expect(solo.versions[0].volumes[0].id).toBe('hk:butsurui')
  })

  it('parses Honkoku multi-volume titles without edition parens', () => {
    expect(parseBookEntry({ id: 'hl:123', title: '諸士系譜　巻之59　と之部2' })).toEqual({
      book: '諸士系譜',
      version: '',
      versionKey: '',
      volume: '巻之59　と之部2',
    })
  })

  it('keeps unrelated standalone documents with identical generic titles separate', () => {
    const tree = groupBookHierarchy([
      { id: 'hl:101', title: '書状', count: 50 },
      { id: 'hl:202', title: '書状', count: 80 },
    ])
    expect(tree).toHaveLength(2)
    expect(tree.every(b => b.standalone)).toBe(true)
    expect(tree.map(b => b.versions[0].volumes[0].id)).toEqual(['hl:101', 'hl:202'])
  })

  it('disambiguates duplicate volume labels within a single version', () => {
    const tree = groupBookHierarchy([
      { id: 'zhengzitong-hy:1', title: '正字通子集（清康熙九年刊本，Harvard-Yenching Library 藏）', count: 100 },
      { id: 'zhengzitong-hy:2', title: '正字通子集（清康熙九年刊本，Harvard-Yenching Library 藏）', count: 120 },
      { id: 'zhengzitong-hy:3', title: '正字通丑集（清康熙九年刊本，Harvard-Yenching Library 藏）', count: 90 },
    ])
    expect(tree).toHaveLength(1)
    expect(tree[0].versions).toHaveLength(1)
    expect(tree[0].versions[0].volumes.map(v => v.label)).toEqual(['子集 (1)', '子集 (2)', '丑集'])
  })

  it('handles unclosed trailing edition parentheses (e.g. 雅余)', () => {
    const tree = groupBookHierarchy([
      { id: 'yayu-zilanguan:1', title: '雅余 雅余１（明萬曆二十五年滋蘭館刊本，國立公文書館（內閣文庫）藏', count: 22708 },
      { id: 'yayu-zilanguan:2', title: '雅余 雅余２（明萬曆二十五年滋蘭館刊本，國立公文書館（內閣文庫）藏', count: 26080 },
    ])
    expect(tree).toHaveLength(1)
    expect(tree[0].title).toBe('雅余')
    expect(tree[0].standalone).toBe(false)
    expect(tree[0].versions).toHaveLength(1)
    expect(tree[0].versions[0].label).toBe('明萬曆二十五年滋蘭館刊本，國立公文書館（內閣文庫）藏')
    expect(tree[0].versions[0].volumes.map(v => v.label)).toEqual(['雅余１', '雅余２'])
  })

  it('handles unclosed outer parens ending with a closed inner pair', () => {
    expect(splitTrailingParens('書名卷一（清康熙五年（1666）')).toEqual({
      head: '書名卷一',
      inner: '清康熙五年（1666）',
    })
  })

  it('splits volumes without edition parens even without whitespace', () => {
    const tree = groupBookHierarchy([
      { id: 'book-a:1', title: '書名卷一', count: 10 },
      { id: 'book-a:2', title: '書名卷二', count: 20 },
    ])
    expect(tree).toHaveLength(1)
    expect(tree[0].title).toBe('書名')
    expect(tree[0].versions[0].volumes.map(v => v.label)).toEqual(['卷一', '卷二'])
  })

  it('does not sort generic catalogue IDs by numeric item ID', () => {
    const tree = groupBookHierarchy([
      { id: 'hl:202', title: '諸士系譜　巻之2', count: 10 },
      { id: 'hl:900', title: '諸士系譜　巻之1', count: 10 },
    ])
    expect(tree[0].versions[0].volumes.map(v => v.label)).toEqual(['巻之1', '巻之2'])
  })

  it('groups books into roadmap genres in canonical order with corpus sub-groups and other fallback', () => {
    const genres = groupGenreHierarchy([
      { id: 'hl:101', title: '書状', count: 50 },
      { id: 'codh:20001', title: '虚南留別志', count: 120 },
      { id: 'yayu-zilanguan:1', title: '雅余 雅余１（明萬曆二十五年滋蘭館刊本，國立公文書館（內閣文庫）藏', count: 22000 },
      { id: 'guangyun-naj:1', title: '廣韻卷一　上平聲（宋乾道五年刻本，國立公文書館（內閣文庫）藏）', count: 2000 },
      { id: 'misc:unknown', title: '斉民要術', genre: ['agriculture'], count: 400 },
      { id: 'unmatched:1', title: '未知古籍', count: 10 },
    ])
    expect(genres.map(g => g.key)).toEqual(['dictionaries', 'corpora', 'miscellanies', 'agriculture', 'other'])
    expect(genres[0].books.map(b => b.title)).toEqual(['廣韻'])
    expect(genres[0].books[0].roadmapTitle).toBe('廣韻')
    expect(roadmapWorkAnchor(genres[0].books[0].roadmapTitle)).toBe('work-廣韻')
    expect(roadmapWorkAnchor('一切經音義', '玄應')).toBe('work-一切經音義-玄應')
    expect(roadmapWorkAnchor('一切經音義', '慧琳')).toBe('work-一切經音義-慧琳')
    expect(genres[1].corpora.map(c => c.title)).toEqual(['日本古典籍くずし字データセット', 'みんなで翻刻'])
    expect(genres[2].books.map(b => b.title)).toEqual(['雅余'])
    expect(genres[2].books[0].roadmapTitle).toBe('雅余')
    expect(genres[3].books.map(b => b.title)).toEqual(['斉民要術'])
    expect(genres[4].books.map(b => b.title)).toEqual(['未知古籍'])
    expect(genreLabelKey('dictionaries')).toBe('roadmap.stage.dictionaries')
    expect(genreLabelKey('other')).toBe('books.genre.other')
    expect(bookMatchesQuery({ id: 'hl:101', title: '書状' }, '翻刻')).toBe(true)
    expect(bookMatchesQuery({ id: 'codh:20001', title: '虚南留別志' }, 'CODH')).toBe(true)
    expect(bookMatchesQuery({ id: 'hk:1', title: '和歌集', genre: ['poetry'] }, 'poetry')).toBe(true)
    expect(GENRE_ORDER[0]).toBe('dictionaries')
    expect(GENRE_ORDER.at(-1)).toBe('other')
  })

  it('keeps same-titled volumes from different corpora under their own corpus', () => {
    const genres = groupGenreHierarchy([
      { id: 'codh:1', title: '書状 巻一', count: 10 },
      { id: 'hk:2', title: '書状 巻二', count: 20 },
    ])
    expect(genres).toHaveLength(1)
    expect(genres[0].key).toBe('corpora')
    expect(genres[0].corpora.map(c => c.key)).toEqual(['hl', 'codh'])
    expect(genres[0].corpora[0].books[0].versions[0].volumes.map(v => v.id)).toEqual(['hk:2'])
    expect(genres[0].corpora[1].books[0].versions[0].volumes.map(v => v.id)).toEqual(['codh:1'])
  })

  it('builds book-level and edition-level filter keys and resolves readable labels', () => {
    const genres = groupGenreHierarchy([
      { id: 'guangyun-naj:1', title: '廣韻卷一　上平聲（宋乾道五年刻本，國立公文書館（內閣文庫）藏）', count: 2000 },
      { id: 'guangyun-naj:2', title: '廣韻卷二　下平聲（宋乾道五年刻本，國立公文書館（內閣文庫）藏）', count: 1800 },
      { id: 'guangyun-jusong:1', title: '廣韻卷一　上平聲（宋乾道五年刻本，上海圖書館藏）', count: 1500 },
      { id: 'guangyun-jusong:2', title: '廣韻卷二　下平聲（宋乾道五年刻本，上海圖書館藏）', count: 1400 },
      { id: 'hl:1', title: '諸士系譜　巻之1', count: 10 },
      { id: 'hl:2', title: '諸士系譜　巻之2', count: 10 },
    ])
    const gy = genres[0].books[0]
    expect(versionFilterKey(gy.versions[0])).toBe('guangyun-naj:*')
    expect(versionFilterKey(gy.versions[1])).toBe('guangyun-jusong:*')
    expect(bookFilterKey(gy)).toBe('guangyun-naj:*,guangyun-jusong:*')
    expect(findWorkLabel(genres, 'guangyun-naj:*')).toBe('廣韻（宋乾道五年刻本，國立公文書館（內閣文庫）藏）')
    expect(findWorkLabel(genres, 'guangyun-naj:*,guangyun-jusong:*')).toBe('廣韻')
    const shoshi = genres[1].books[0]
    expect(shoshi.filterKey).toBe('hl:1,hl:2')
    // Shared prefix across two mid-title editions must not emit an overmatching `shared:*` glob.
    const shared = groupBookHierarchy([
      { id: 'shared:1', title: '書名（甲本）上', count: 10 },
      { id: 'shared:2', title: '書名（甲本）下', count: 10 },
      { id: 'shared:3', title: '書名（乙本）上', count: 10 },
      { id: 'shared:4', title: '書名（乙本）下', count: 10 },
    ])
    const byLabel = new Map(shared[0].versions.map(v => [v.label, v.filterKey]))
    expect(byLabel.get('甲本')).toBe('shared:1,shared:2')
    expect(byLabel.get('乙本')).toBe('shared:3,shared:4')
    expect(shared[0].filterKey).toBe('shared:3,shared:4,shared:1,shared:2')
  })

  it('groups Chinese Sibu Congkan titles by work, edition, and volume', () => {
    const books = groupBookHierarchy([
      { id: 'ws:zh:scan:00be5f8f65ae0117c6c56e4b', title: '羣書治要　第1冊（四部叢刊本）', count: 4666 },
      { id: 'ws:zh:scan:7c80bf21b8466a2782a4617d', title: '羣書治要　第2冊（四部叢刊本）', count: 7300 },
      { id: 'ws:zh:scan:b1d1bf28a13107d398779df1', title: '竹書紀年（四部叢刊本）', count: 5247 },
      { id: 'ws:zh:scan:9bfab864b0f4324ae29bdda0', title: '忠愍公詩集（四部叢刊三編本）', count: 8363 },
    ])
    const byTitle = new Map(books.map(b => [b.title, b]))
    expect([...byTitle.keys()]).toEqual(['羣書治要', '竹書紀年', '忠愍公詩集'])
    expect(byTitle.get('羣書治要').versions).toHaveLength(1)
    expect(byTitle.get('羣書治要').versions[0].label).toBe('四部叢刊本')
    expect(byTitle.get('羣書治要').versions[0].volumes.map(v => v.label)).toEqual(['第1冊', '第2冊'])
    expect(byTitle.get('竹書紀年').standalone).toBe(true)
    expect(byTitle.get('忠愍公詩集').versions[0].label).toBe('四部叢刊三編本')
  })

  it('tells a fully reviewed work from one with crops left', () => {
    expect(workProgress({ total: 10, checked: 6, flagged: 1, hard: 1, pending: 1, seen: 0, skipped: 1 })).toEqual({ reviewed: 8, left: 2 })
    expect(workReviewed({ total: 8, checked: 7, flagged: 1, pending: 0, seen: 0, skipped: 0 })).toBe(true)
    expect(workReviewed({ total: 8, checked: 7, pending: 1 })).toBe(false)
    // Nothing collected yet is not reviewed, even with nothing left.
    expect(workReviewed({ total: 5 })).toBe(false)
    // Aggregated book/edition nodes carry summed reviewed/left counts.
    const genres = groupGenreHierarchy([
      { id: 'zzt:1', title: '正字通子集（白鹿書院刊本）', count: 100, checked: 100, pending: 0 },
      { id: 'zzt:2', title: '正字通丑集（白鹿書院刊本）', count: 120, checked: 40, flagged: 10, pending: 70 },
    ])
    const book = genres[0].books[0]
    const ver = book.versions[0]
    expect(workProgress(ver)).toEqual({ reviewed: 150, left: 70 })
    expect(workProgress(book)).toEqual({ reviewed: 150, left: 70 })
    expect(workReviewed(ver)).toBe(false)
    expect(findWorkNode(genres, book.filterKey)).toBe(book)
  })

  it('finds the volumes before and after one within its edition', () => {
    const genres = groupGenreHierarchy([
      { id: 'zzt:2', title: '正字通丑集（白鹿書院刊本）', count: 117 },
      { id: 'zzt:1', title: '正字通子集（白鹿書院刊本）', count: 100 },
      { id: 'zzt:3', title: '正字通寅集（白鹿書院刊本）', count: 90 },
      { id: 'other', title: '竹書紀年', count: 5 },
    ])
    expect(neighbourVolumes(genres, 'zzt:2')).toEqual({
      prev: { id: 'zzt:1', title: '正字通子集（白鹿書院刊本）', count: 100 },
      next: { id: 'zzt:3', title: '正字通寅集（白鹿書院刊本）', count: 90 },
    })
    expect(neighbourVolumes(genres, 'zzt:1').prev).toBeNull()
    expect(neighbourVolumes(genres, 'zzt:3').next).toBeNull()
    expect(neighbourVolumes(genres, 'other')).toEqual({ prev: null, next: null })
    expect(neighbourVolumes(genres, '')).toEqual({ prev: null, next: null })
  })

  it('finds the next unfinished volume within the same edition, skipping finished ones', () => {
    const genres = groupGenreHierarchy([
      { id: 'zzt:1', title: '正字通子集（白鹿書院刊本）', count: 100, checked: 40, pending: 60 },
      { id: 'zzt:2', title: '正字通丑集（白鹿書院刊本）', count: 117, checked: 117, pending: 0 },
      { id: 'zzt:3', title: '正字通寅集（白鹿書院刊本）', count: 90, checked: 10, pending: 80 },
      { id: 'zzt:4', title: '正字通卯集（白鹿書院刊本）', count: 50, checked: 50, pending: 0 },
      { id: 'zzt-alt:1', title: '正字通子集（清畏堂刊本）', count: 80, checked: 0, pending: 80 },
    ])
    // Regression case: 子集 → 寅集 when 丑集 is finished.
    expect(nextUnfinishedVolume(genres, 'zzt:1')?.id).toBe('zzt:3')
    // From 丑集, next unfinished is 寅集.
    expect(nextUnfinishedVolume(genres, 'zzt:2')?.id).toBe('zzt:3')
    // From 寅集, 卯集 is finished and another edition (清畏堂刊本) must not be crossed into.
    expect(nextUnfinishedVolume(genres, 'zzt:3')).toBeNull()
    expect(nextUnfinishedVolume(genres, 'zzt:4')).toBeNull()
    expect(nextUnfinishedVolume(genres, '')).toBeNull()
  })

  it('matches Simplified, Traditional, and Japanese Shinjitai book queries via CJK folding', () => {
    const gy = { id: 'guangyun-jusong:1', title: '廣韻卷一　上平聲（宋乾道五年刻本）' }
    expect(bookMatchesQuery(gy, '广韵')).toBe(true)
    expect(bookMatchesQuery(gy, '廣韻')).toBe(true)
    expect(bookMatchesQuery(gy, '広韻')).toBe(true)
    expect(bookMatchesQuery(gy, '广韵 上平声')).toBe(true)
    expect(bookMatchesQuery(gy, '康熙字典')).toBe(false)
  })
})
