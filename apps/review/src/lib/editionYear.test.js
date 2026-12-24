import { describe, expect, test } from 'bun:test'
import { composeEditionYear, formatEditionYear, parseEditionYear, sortEditionsByYear, statedEditionYear } from './editionYear.js'
import { STAGES, editionYearTargets, mergeSubmissions } from './roadmap.js'

describe('edition years', () => {
  test('parses and formats years, spans and uncertain dates', () => {
    expect(parseEditionYear('1573/1620?')).toEqual({ start: 1573, end: 1620, uncertain: true })
    expect(formatEditionYear('1573/1620?')).toBe('1573–1620?')
    expect(formatEditionYear('837')).toBe('837')
    for (const bad of [null, undefined, '', '明', '1620/1573', '15011', '1501-1502']) expect(parseEditionYear(bad)).toBeNull()
  })

  test('places spans by their closing year and undated editions last, keeping ties in order', () => {
    const years = [undefined, '1644/1911', '1884', '1368/1644', '1501', null, '1573/1620', '1501?']
    expect(sortEditionsByYear(years.map((year, id) => ({ id, year }))).map(e => e.id)).toEqual([4, 7, 6, 3, 2, 1, 0, 5])
  })

  test.each([
    ['明弘治十四年（1501）劉氏文明書堂刊本（二冊）', '1501'],
    ['清道光刻本（館方著錄1850年，十二集，六冊，Sin 696-C）', '1850'],
    ['西貢華昌號1929年版', '1929'],
    ['西貢 Rey, Curiol & Cie 鉛印本（1895–1896，二卷）', '1895/1896'],
    ['唐開成石經本（837）', '837'],
    ['明弘治十七年馮允中刊本（十卷）', '1504'],
    ['宋紹興二年至三年兩浙東路茶鹽司公使庫刻本', '1132/1133'],
    ['清嘉慶6年刻本', '1801'],
    ['明嘉靖癸丑唐堯臣刊本', '1553'],
    ['明万暦刊本', '1573/1620'],
    ['慶長刊本（覆元至正二十六年刊本，三十卷，五冊）', '1596/1615'],
    ['元後至元五年刻明修本', '1339'],
    ['宋慶元間刊嘉定五年修補本', '1195/1200'],
    ['南宋前期刊，宋、元、明弘治4年、嘉靖8-10年遞修', '1127/1279'],
    ['元至大間江浙行省刊後至元二年（1336）余謙及明代遞修本', '1308/1311'],
    ['明正德十四年（1519）詹氏進德堂刊後代修補本', '1519'],
    ['明景泰七年（1456）刊本', '1456'],
    ['唐寫本說文解字木部箋異（光緒十三年長洲張氏儀許廬刊本）', '1887'],
    ['明刊本（請求番号278-0207）', '1368/1644'],
    ['明覆刊宋乾道二年（1166）本', '1368/1644'],
  ])('reads the date of %s', (label, year) => expect(statedEditionYear(label)).toBe(year))

  test('marks preface dates and 頃 as uncertain', () => {
    expect(statedEditionYear('清康熙四十三年（1704）序張氏澤存堂刊本')).toBe('1704?')
    expect(statedEditionYear('明萬曆三十三年（1605）序刊本')).toBe('1605?')
    expect(statedEditionYear('元和三年（1617）頃那波道円古活字版')).toBe('1617?')
  })

  test('dates a photographic reproduction by its original, or not at all', () => {
    expect(statedEditionYear('宋咸淳廖氏世綵堂刻本（中華再造善本影印，ZHSY000304）')).toBe('1265/1274')
    expect(statedEditionYear('宋本（日本古典全集刊行會影印，1934）')).toBe('960/1279')
    expect(statedEditionYear('観智院本（貴重図書複製会、1937）')).toBeNull()
    expect(statedEditionYear('百衲本二十四史本（商務印書館，1936，四十冊）')).toBeNull()
  })

  test('takes no date from shelfmarks, sizes, places or names', () => {
    for (const label of ['NCL-1520', 'S.2071（切三）', 'Pelliot chinois 4510', '抄本（馮善1336）', '抄本（1132頁）', '天文算法本', '清雅堂本', '四庫全書本', '清道光以後整拓本', 'IIIF', '', null]) {
      expect(statedEditionYear(label)).toBeNull()
    }
  })

  test('reads 至元, an era name of two reigns, as the dynasty only', () => {
    expect(statedEditionYear('元至元刊本')).toBe('1271/1368')
  })
})

describe('roadmap editions in date order', () => {
  const editions = STAGES.flatMap(stage => stage.works.flatMap(work => work.editions.map(edition => ({ work: work.title, ...edition }))))
  const catalogue = editions => [{ key: 'dictionaries', works: [{ title: '玉篇', editions }] }]
  const labels = stages => stages[0].works[0].editions.map(e => e.edition)

  test('every curated year is well formed, and a label stating a date carries a year', () => {
    expect(editions.filter(e => e.year != null && !parseEditionYear(e.year)).map(e => e.edition)).toEqual([])
    expect(editions.filter(e => e.year === undefined && statedEditionYear(e.edition)).map(e => `${e.work}: ${e.edition}`)).toEqual([])
  })

  test('the year a stone was cut is well formed and leaves the rubbing where its own date puts it', () => {
    const stones = STAGES.flatMap(stage => stage.works.flatMap(work => work.editions)).filter(edition => edition.stone !== undefined)
    expect(stones.length).toBeGreaterThan(20)
    for (const edition of stones) expect(parseEditionYear(edition.stone)).not.toBeNull()
    const rubbings = [{ edition: '整拓本', stone: '631' }, { edition: '宋拓本', year: '960/1279' }]
    expect(sortEditionsByYear(rubbings).map(edition => edition.edition)).toEqual(['宋拓本', '整拓本'])
  })

  test('composes the years typed in a form, with a doubt mark', () => {
    expect(composeEditionYear('1501', '', false)).toBe('1501')
    expect(composeEditionYear('1573', '1620', true)).toBe('1573/1620?')
    expect(composeEditionYear('１５０１', '1501', true)).toBe('1501?')
    expect(composeEditionYear(' ', '', true)).toBe('')
    for (const [first, last] of [['', '1620'], ['1620', '1573'], ['萬曆', ''], ['1501', '2101']]) expect(composeEditionYear(first, last, false)).toBeNull()
  })

  test('each year target redates its own edition alone', () => {
    const stages = catalogue([
      { edition: '刊本', holder: '甲', href: 'https://example.org/1', status: 'planned' },
      { edition: '刊本', holder: '乙', href: 'https://example.org/2', status: 'planned' },
      { edition: '抄本', holder: '', status: 'planned' },
      { edition: '抄本', holder: '', status: 'planned' },
      { edition: '活字本', holder: '', status: 'planned' },
    ])
    const items = [{ id: 's', stage: 'dictionaries', title: '玉篇', edition: '活字本', manifest_url: 'https://example.org/s/manifest.json', source_url: 'https://example.org/s', status: 'planned' },
      { id: 't', stage: 'dictionaries', title: '玉篇', edition: '館藏本', manifest_url: 'https://example.org/t/manifest.json', status: 'planned' }]
    const merged = mergeSubmissions(stages, items)
    const targets = editionYearTargets(merged)
    const editions = merged[0].works[0].editions
    expect(editions.filter(edition => !targets.has(edition)).map(edition => edition.edition)).toEqual(['抄本', '抄本'])
    expect(targets.get(editions.find(edition => edition.edition === '館藏本')).submission).toBe('t')
    for (const edition of editions.filter(edition => targets.get(edition)?.edition_match)) {
      const { work_title, edition_match } = targets.get(edition)
      const dated = mergeSubmissions(stages, items, null, [{ target_type: 'edition', op: 'patch', work_title, edition_match, patch: { year: '1573/1620?' } }])[0].works[0].editions
      expect(dated.filter(other => other.year).map(other => [other.edition, other.holder])).toEqual([[edition.edition, edition.holder]])
    }
  })

  test('sorts curated, override and submitted editions together', () => {
    const stages = catalogue([
      { edition: '無年刊本', holder: '', status: 'planned' },
      { edition: '清康熙四十三年（1704）序刊本', year: '1704?', holder: '', status: 'planned' },
    ])
    const overrides = [{ target_type: 'edition', work_title: '玉篇', op: 'add_edition', patch: { edition: '明弘治十四年（1501）刊本' } }]
    const submission = (id, edition, extra) => ({
      id, stage: 'dictionaries', title: '玉篇', edition, manifest_url: `https://example.org/${id}/manifest.json`, status: 'planned', ...extra,
    })
    const items = [submission('a', '館藏本', { year: '1604' }), submission('b', '清道光刻本（館方著錄1850年）')]
    expect(labels(mergeSubmissions(stages, items, null, overrides)))
      .toEqual(['明弘治十四年（1501）刊本', '館藏本', '清康熙四十三年（1704）序刊本', '清道光刻本（館方著錄1850年）', '無年刊本'])
    expect(stages[0].works[0].editions[0].edition).toBe('無年刊本')
  })

  test('a submission dates an undated edition but not one an override marked undated', () => {
    const href = 'https://example.org/x/manifest.json'
    const submission = { id: 'x', stage: 'dictionaries', title: '玉篇', edition: '館藏本', year: '1850', manifest_url: href, status: 'planned' }
    const merge = overrides => mergeSubmissions(catalogue([{ edition: '木板本', holder: '', href, status: 'planned' }]), [submission], null, overrides)[0].works[0].editions
    expect(merge([]).map(e => e.year)).toEqual(['1850'])
    expect(merge([{ target_type: 'edition', work_title: '玉篇', edition_match: '木板本', op: 'patch', patch: { year: '' } }]).map(e => e.year)).toEqual([null])
  })

  test('an override sets, clears or follows the date of a relabelled edition', () => {
    const year = patch => mergeSubmissions(catalogue([{ edition: '刊本', year: '1700', holder: '', status: 'planned' }]), [], null, [
      { target_type: 'edition', work_title: '玉篇', edition_match: '刊本', op: 'patch', patch },
    ])[0].works[0].editions[0].year
    expect(year({ year: '1501' })).toBe('1501')
    expect(year({ year: '' })).toBeNull()
    expect(year({ edition: '清嘉慶6年刻本' })).toBe('1801')
    expect(year({ edition: '木板本' })).toBe('1700')
  })
})
