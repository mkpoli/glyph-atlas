import { describe, expect, test } from 'bun:test'
import { DIVISIONS, STAGES, tally, detailedTally, editionManifests, editionStats, editionVolumes, editionYearTargets, filterStagesByQuery, groupStagesByDivision, isPartOfBook, mergeSubmissions, parseCommunityNote, publishedTotals, roadmapItemKey, workVoteTotal, sortWorksByNewest, sortWorksByVotes, filterStagesByStatus, ZHENGSHI_ORDER, zhengshiRank } from './roadmap.js'

describe('roadmap stats', () => {
  test('all six contributor uploads from #3162 are tracked with verified metadata and no private Reference IDs', () => {
    const dictionaries = STAGES.find(stage => stage.key === 'dictionaries').works
    const miscellanies = STAGES.find(stage => stage.key === 'miscellanies').works
    const technical = STAGES.find(stage => stage.key === 'technical').works

    // 1. Naikaku Bunko 鉅宋廣韻 cut-box dataset
    const gyNaj = dictionaries.find(w => w.title === '廣韻').editions.find(e => e.source === 'guangyun-naj')
    expect(gyNaj).toMatchObject({ volumes: '5冊', pageCount: 194, status: 'published' })
    expect(gyNaj.sources).toContain('#3162 (玄晖allen, 2026-12-20)')

    // 2. 題韻直音篇
    const zhiyin = dictionaries.find(w => w.title === '直音篇').editions.find(e => e.edition.includes('題韻直音篇'))
    expect(zhiyin).toMatchObject({ volumes: '7冊', pageCount: 674, status: 'planned' })
    expect(zhiyin.sources).toContain('#3162 (玄晖allen, 2026-12-13)')

    // 3. 類篇 景抄宋刊大字本
    const leipianNpm = dictionaries.find(w => w.title === '類篇').editions.find(e => e.source === 'leipian-npm')
    expect(leipianNpm).toMatchObject({ volumes: '7冊', pageCount: 1127, status: 'published' })
    expect(leipianNpm.sources).toContain('#3162 (玄晖allen, 2026-12-06)')

    // 4. 1908 中國化學會歐洲支會記錄 + 1910 有機化學命名例
    const chem1908 = technical.find(w => w.title === '中國化學會歐洲支會記錄')
    expect(chem1908.sources).toContain('#3162 (MethylOrange, 2026-12-06)')
    expect(chem1908.editions[0]).toMatchObject({ pageCount: 70, status: 'planned' })

    const chem1910 = technical.find(w => w.title === '有機化學命名例')
    expect(chem1910).toMatchObject({ by: '李景鎬譯訂', volumes: '1冊', credit: 'MethylOrange' })
    expect(chem1910.sources).toContain('#3162 (MethylOrange, 2026-12-06)')
    expect(chem1910.editions).toHaveLength(1)
    expect(chem1910.editions[0]).toMatchObject({
      holder: '上海圖書館',
      pageCount: 113,
      credit: 'MethylOrange',
      status: 'planned',
    })
    for (const query of ['有机化学命名例', '李景镐']) {
      expect(filterStagesByQuery(filterStagesByStatus(STAGES, 'planned'), query)
        .flatMap(stage => stage.works)).toContainEqual(chem1910)
    }

    // 5. 夏壽田殿試卷
    const xia = miscellanies.find(w => w.title === '明清試卷').editions.find(e => e.edition.includes('夏壽田'))
    expect(xia).toMatchObject({ pageCount: 1, status: 'planned' })
    expect(xia.sources).toContain('#3162 (Syzygy, 2026-12-15)')

    // 6. 洪武正韻 明萬曆刻本
    const hongwu = dictionaries.find(w => w.title === '洪武正韻').editions.find(e => e.holder === '天一閣博物院')
    expect(hongwu).toMatchObject({ pageCount: 478, status: 'planned' })
    expect(hongwu.sources).toContain('#3162 (千千结, 2026-12-18)')

    for (const entry of [gyNaj, zhiyin, leipianNpm, chem1908, chem1908.editions[0], chem1910, chem1910.editions[0], xia, hongwu]) {
      expect((entry.sources ?? []).join('\n')).not.toMatch(/Reference ID|[0-9a-f]{8}-[0-9a-f]{4}-/i)
    }
  })

  test('文獻通考 lists 明嘉靖三年司禮監刻本 (08868, 100冊) and deduplicates Commons submission', () => {
    const institutions = STAGES.find(stage => stage.key === 'institutions').works
    const work = institutions.find(item => item.title === '文獻通考')
    expect(work).toMatchObject({ by: '馬端臨', volumes: '348卷', credit: '千千结' })
    expect(work.editions).toHaveLength(1)
    const [edition] = work.editions
    expect(edition).toMatchObject({
      edition: '明嘉靖三年（1524）司禮監刻本（三百四十八卷，一百冊，善本書號08868）',
      holder: '中國國家圖書館',
      volumes: '100冊',
      credit: 'Syzygy',
      status: 'planned',
    })
    expect(decodeURIComponent(edition.href)).toBe('https://commons.wikimedia.org/wiki/File:NLC892-411999015552-1551_文獻通考_第1冊.pdf')
    expect(edition.links).toEqual([
      { label: '各冊掃描（100冊）', href: 'https://commons.wikimedia.org/wiki/Category:%E6%96%87%E7%8D%BB%E9%80%9A%E8%80%83' },
    ])
    for (const query of ['文献通考', '08868', '司礼监']) {
      expect(filterStagesByQuery(filterStagesByStatus(STAGES, 'planned'), query)
        .flatMap(stage => stage.works)).toContainEqual(work)
    }
    const merged = mergeSubmissions(STAGES, [{
      id: 'wenxian-tongkao-nlc-08868',
      stage: 'institutions',
      title: '文獻通考',
      edition: '明嘉靖三年司禮監刻本',
      source_url: edition.href,
      status: 'planned',
    }])
    const mergedWork = merged.find(stage => stage.key === 'institutions').works.find(item => item.title === '文獻通考')
    expect(mergedWork.editions).toHaveLength(1)
  })

  test('97c8a630 duplicate upload links are tracked under vulgarForms and modern 字海 is omitted', () => {
    const vulgarForms = STAGES.find(stage => stage.key === 'vulgarForms').works
    expect(STAGES.flatMap(stage => stage.works).some(work => work.title === '字海')).toBe(false)
    for (const title of ['常用簡體字彙', '簡筆字']) {
      const work = vulgarForms.find(item => item.title === title)
      expect(work.sources).toContain('Reference ID: 97c8a630-0e30-4247-be51-09f869073d3d-Files')
      expect(work.editions[0].sources).toContain('Reference ID: 97c8a630-0e30-4247-be51-09f869073d3d-Files')
    }
  })

  test('1920s–1950s simplification and variant dictionaries from #3116 and #3117 are planned under 小學 stages', () => {
    const xiaoxue = STAGES.filter(stage => ['dictionaries', 'vulgarForms'].includes(stage.key)).flatMap(stage => stage.works)
    const vulgarForms = STAGES.find(stage => stage.key === 'vulgarForms').works
    const ziku = vulgarForms.find(work => work.title === '字庫·異體字表')
    expect(ziku).toMatchObject({ by: '鍾紀主編，謝唯敬、吳楚、徐秉丞編輯', credit: '渚' })
    expect(ziku.sources).toContain('#3117 (渚, 2026-12-21)')
    expect(ziku.sources).toContain('Reference ID: f8147423-4786-4551-ba4a-602685dcda59-Files')
    expect(ziku.editions).toHaveLength(1)
    expect(ziku.editions[0]).toMatchObject({ year: '1952', pageCount: 17, credit: '渚', status: 'planned' })

    const titles3116 = [
      '平民字典', '宋元以來俗字譜', '國音常用字彙', '字辨（顧雄藻）', '小朋友字辨',
      '白話字辨', '字別辭典', '簡體字典', '簡體字表', '國民大字典', '少年字典',
      '實用大眾字典', '寫話求解兩用字典', '萬字學生字典', '大眾字典', '人民新字典',
      '大眾語字典', '常用簡體字彙', '簡筆字', '學文化字典', '大眾學習字典',
    ]
    for (const title of titles3116) {
      const matches = STAGES.flatMap(stage => stage.works).filter(work => work.title === title)
      expect(matches).toHaveLength(1)
      expect(xiaoxue).toContain(matches[0])
      expect(matches[0].credit).toBe('渚')
      expect(matches[0].sources).toContain('#3116 (渚, 2026-12-21)')
      expect(matches[0].sources).toContain('Reference ID: d2b05109-0412-47e5-8ba1-82529d1dce27-Files')
      expect(matches[0].editions.length).toBeGreaterThanOrEqual(1)
      for (const edition of matches[0].editions) {
        expect(edition.status).toBe('planned')
        expect(edition.pageCount).toBeGreaterThan(0)
      }
    }
    for (const query of ['字库', '宋元以来俗字谱', '顾雄藻', '学文化字典']) {
      expect(filterStagesByQuery(filterStagesByStatus(STAGES, 'planned'), query)
        .flatMap(stage => stage.works).length).toBeGreaterThanOrEqual(1)
    }
  })

  test('玉函山房輯佚書 is planned under astronomy with its CADAL source (#3126)', () => {
    const works = STAGES.flatMap(stage => stage.works).filter(work => work.title === '玉函山房輯佚書')
    expect(works).toHaveLength(1)
    const work = works[0]
    expect(STAGES.find(stage => stage.key === 'astronomy').works).toContain(work)
    expect(work).toMatchObject({ by: '馬國翰輯', credit: '千千结' })
    expect(work.sources).toContain('#3126 (千千结, 2026-12-22)')
    expect(work.desc).toContain('《靈憲》')
    expect(work.desc).toContain('《渾儀》')
    expect(work.editions).toHaveLength(1)
    expect(work.editions[0]).toMatchObject({
      edition: 'CADAL掃描本（刊本待考）',
      status: 'planned',
      href: 'https://commons.wikimedia.org/wiki/File:CADAL02097567_%E7%8E%89%E5%87%BD%E5%B1%B1%E6%88%BF%E8%BC%AF%E4%BD%9A%E6%9B%B8%EF%BC%88%E4%B8%80%EF%BC%89.djvu',
      links: [{ label: '各冊掃描', href: 'https://commons.wikimedia.org/wiki/Category:玉函山房輯佚書' }],
    })
    for (const query of ['玉函山房輯佚書', '玉函山房辑佚书']) {
      expect(filterStagesByQuery(filterStagesByStatus(STAGES, 'planned'), query)
        .flatMap(stage => stage.works)).toContainEqual(work)
    }
  })

  test('崇玄曆 is a separate planned calendar preserved in 新唐書 (#3124)', () => {
    const work = STAGES.find(stage => stage.key === 'astronomy').works.find(work => work.title === '崇玄曆')
    expect(work).toMatchObject({ by: '邊岡', credit: '千千结' })
    expect(work.desc).toContain('景福崇玄曆')
    expect(work.sources).toContain('#3124 (千千结, 2026-12-22)')
    expect(work.editions).toHaveLength(1)
    const [edition] = work.editions
    expect(edition).toMatchObject({
      holder: '國立臺灣大學圖書館',
      credit: '千千结',
      status: 'planned',
    })
    expect(decodeURIComponent(edition.href)).toBe('https://commons.wikimedia.org/wiki/File:NTUL-9910008931_新唐書_二百二十五卷_v.17_no.5.pdf')
    expect(edition.edition).toContain('1936')
    expect(edition.brief).toContain('卷三十下')
    expect(edition.brief).toContain('未見單行本')
    for (const query of ['崇玄曆', '景福崇玄曆', '崇玄历', '景福崇玄历']) {
      const matches = filterStagesByQuery(filterStagesByStatus(STAGES, 'planned'), query)
      expect(matches).toHaveLength(1)
      expect(matches[0].key).toBe('astronomy')
      expect(matches[0].works).toEqual([work])
    }
  })

  test('文紀 collections remain individually searchable with credit and edition gaps (#3121)', () => {
    const expected = [
      ['皇霸文紀', '13卷'], ['西漢文紀', '24卷'], ['東漢文紀', '32卷'],
      ['三國文紀', '魏18卷、蜀漢2卷、吳4卷'], ['西晉文紀', '20卷'],
      ['宋文紀', '18卷'], ['南齊文紀', '10卷'], ['梁文紀', '14卷'],
      ['陳文紀', '8卷'], ['北齊文紀', '3卷'], ['後周文紀', '8卷'],
      ['隋文紀', '8卷'], ['釋文紀', '45卷'],
    ]
    const anthologies = STAGES.find(stage => stage.key === 'anthologies').works
    for (const [title, volumes] of expected) {
      const matches = STAGES.flatMap(stage => stage.works).filter(work => work.title === title)
      expect(matches).toHaveLength(1)
      const [work] = matches
      expect(anthologies).toContain(work)
      expect(work).toMatchObject({ by: '梅鼎祚', volumes, credit: '千千结' })
      expect(work.sources).toContain('#3121 (千千结, 2026-12-22)')
      for (const query of [title, '历代文纪', '梅鼎祚']) {
        expect(filterStagesByQuery(STAGES, query).flatMap(stage => stage.works)).toContain(work)
      }
    }
    const open = filterStagesByQuery(filterStagesByStatus(STAGES, 'open'), '历代文纪')
      .flatMap(stage => stage.works).map(work => work.title)
    expect(open).toEqual(['東漢文紀', '宋文紀', '南齊文紀', '陳文紀', '北齊文紀', '後周文紀', '釋文紀'])
    const huangba = anthologies.find(work => work.title === '皇霸文紀')
    for (const candidate of ['CADAL06070502', 'NLC892-411999011166', '天一閣']) {
      expect(huangba.sources.some(source => source.includes(candidate))).toBe(true)
    }
  })

  test('文紀 Harvard records attach only to the six held collections and deduplicate submissions (#3121)', () => {
    const records = [
      ['皇霸文紀', '990077779540203941'], ['西漢文紀', '990077779560203941'],
      ['三國文紀', '990077779570203941'], ['西晉文紀', '990077779580203941'],
      ['梁文紀', '990077779600203941'], ['隋文紀', '990077779610203941'],
    ]
    const submissions = records.map(([title, record]) => ({
      id: record, stage: 'collections', title, edition: '崇禎本',
      source_url: `https://id.lib.harvard.edu/alma/${record}/catalog`, status: 'planned',
    }))
    const merged = mergeSubmissions(STAGES, submissions).find(stage => stage.key === 'anthologies').works
    for (const { title, source_url } of submissions) {
      const matches = merged.filter(work => work.title === title)
      expect(matches).toHaveLength(1)
      expect(matches[0].editions).toHaveLength(1)
      expect(matches[0].editions[0]).toMatchObject({
        holder: 'Harvard-Yenching Library', href: source_url, credit: '千千结', status: 'planned',
      })
      expect(matches[0].editions[0].iiif).toBeUndefined()
      expect(matches[0].editions[0].pageCount).toBeUndefined()
    }
  })

  test('retains every volume on new and curated submissions and matches secondary manifests', () => {
    const urls = [1, 2, 3].map(n => `https://example.org/${n}/manifest.json`)
    urls[2] = 'https://example.org/presentation/third'
    const item = { id: 'volumes', stage: 'dictionaries', title: 'Volumes', edition: 'Copy', manifest_url: urls[0], volume_manifests: urls }
    for (const works of [[], [{ title: 'Volumes', editions: [{ edition: 'Copy', iiif: urls[0] }] }]]) {
      const stages = [{ key: 'dictionaries', works }]
      const merged = mergeSubmissions(stages, [item, { ...item, id: 'sibling', manifest_url: urls[2], volume_manifests: undefined }])
      expect(merged[0].works).toHaveLength(1)
      expect(merged[0].works[0].editions).toHaveLength(1)
      expect(editionManifests(merged[0].works[0].editions[0])).toEqual(urls)
      expect(stages[0].works).toEqual(works)
    }
    expect(editionManifests({ iiif: urls[0] })).toEqual([urls[0]])
    expect(editionManifests({})).toEqual([])
    const onko = STAGES.flatMap(s => s.works).find(w => w.title === '温故知新書')
    expect(editionManifests(onko.editions[0])).toEqual([1144163, 1144167, 1144171].map(id => `https://dl.ndl.go.jp/api/iiif/${id}/manifest.json`))
  })

  test('神奇秘譜 lists the 3-volume NLC Ming print, notes 減字譜 deferral, and deduplicates live submission', () => {
    const misc = STAGES.find(s => s.key === 'miscellanies').works
    const work = misc.find(w => w.title === '神奇秘譜')
    expect(work).toMatchObject({
      by: '朱權',
      volumes: '3卷',
      credit: '宇宙微光',
    })
    expect(work.editions).toHaveLength(1)
    expect(work.editions[0]).toMatchObject({
      holder: '中國國家圖書館',
      volumes: '3冊',
      credit: '宇宙微光',
      status: 'planned',
    })
    expect(work.editions[0].links).toHaveLength(3)
    expect(work.editions[0].brief).toContain('減字譜')
    expect(filterStagesByQuery(STAGES, '神奇秘谱').flatMap(s => s.works)).toContain(work)

    const merged = mergeSubmissions(STAGES, [{
      id: 'a84712c2-65d8-47e8-b24a-9163b413b643',
      stage: 'miscellanies',
      title: '神奇秘譜',
      edition: '明刻本（三冊）',
      holder: '中國國家圖書館',
      source_url: 'https://commons.wikimedia.org/wiki/File:NLC892-1274-206126_%E8%87%9E%E4%BB%99%E7%A5%9E%E5%A5%87%E7%A7%98%E8%AD%9C_%E7%AC%AC1%E5%86%8A.pdf',
      status: 'planned',
      credit: { name: '宇宙微光', image: null },
    }])
    const mergedWork = merged.find(s => s.key === 'miscellanies').works.find(w => w.title === '神奇秘譜')
    expect(mergedWork.editions).toHaveLength(1)
  })

  test('the six literature proposals remain searchable with editions open (#3097)', () => {
    const proposals = [
      ['anthologies', '全上古三代秦漢三國六朝文', '全上古三代秦汉三国六朝文'],
      ['miscellanies', '太平廣記', '太平广记'],
      ['anthologies', '元曲選', '元曲选'],
      ['anthologies', '明詩綜', '明诗综'],
      ['anthologies', '晚晴簃詩匯', '晚晴簃诗汇'],
      ['anthologies', '中州集', '中州'],
    ]
    for (const [stageKey, title, query] of proposals) {
      const works = STAGES.flatMap(stage => stage.works).filter(work => work.title === title)
      expect(works).toHaveLength(1)
      expect(STAGES.find(stage => stage.key === stageKey).works).toContain(works[0])
      expect(works[0]).toMatchObject({
        credit: '千千结',
        sources: ['#3097 (千千结, 2026-12-21)'],
        editions: [],
      })
      for (const search of [title, query]) {
        const matches = filterStagesByQuery(filterStagesByStatus(STAGES, 'open'), search)
          .flatMap(stage => stage.works)
        expect(matches).toContain(works[0])
      }
    }
  })

  test('列朝詩集 lists both 汲古閣 copies and deduplicates the live Commons PDF submission (#3077)', () => {
    const anthologies = STAGES.find(s => s.key === 'anthologies').works
    const work = anthologies.find(w => w.title === '列朝詩集')
    expect(work).toMatchObject({
      by: '錢謙益',
      volumes: '81卷',
      credit: '千千结',
    })
    expect(work.editions).toHaveLength(2)
    expect(work.editions[0]).toMatchObject({
      holder: '中國國家圖書館',
      volumes: '36冊',
      credit: '千千结',
      status: 'planned',
    })
    expect(work.editions[1]).toMatchObject({
      holder: '宮内庁書陵部',
      volumes: '40冊',
      credit: '千千结',
      status: 'planned',
    })
    expect(filterStagesByQuery(STAGES, '列朝诗集').flatMap(s => s.works)).toContain(work)

    const merged = mergeSubmissions(STAGES, [{
      id: 'liechao-zhsy-live',
      stage: 'collections',
      title: '列朝詩集',
      edition: '清順治九年（1652）毛氏汲古閣刻本（《中華再造善本》影印本）',
      holder: '中國國家圖書館',
      source_url: 'https://upload.wikimedia.org/wikipedia/commons/1/1b/ZHSY100164_%E5%88%97%E6%9C%9D%E8%A9%A9%E9%9B%86_%E6%B8%85%E9%8C%A2%E8%AC%99%E7%9B%8A%E8%BC%AF_%E6%B8%85%E9%A0%86%E6%B2%BB%E4%B9%9D%E5%B9%B4%E6%AF%9B%E6%B0%8F%E6%B1%B2%E5%8F%A4%E9%96%A3%E5%88%BB%E6%9C%AC.pdf',
      status: 'planned',
      credit: { name: '千千结', image: null },
    }])
    const mergedWork = merged.find(s => s.key === 'anthologies').works.find(w => w.title === '列朝詩集')
    expect(mergedWork.editions).toHaveLength(2)
  })

  test('玉臺新詠 lists the Tang manuscript fragment and Harvard-Yenching 1633 print and deduplicates submissions (#3073)', () => {
    const works = STAGES.flatMap(stage => stage.works).filter(work => work.title === '玉臺新詠')
    expect(works).toHaveLength(1)
    const [work] = works
    expect(STAGES.find(stage => stage.key === 'anthologies').works).toContain(work)
    expect(work.editions).toHaveLength(2)
    const [tang, harvardEd] = work.editions
    expect(tang).toMatchObject({
      edition: '唐寫本殘卷（敦煌，Pelliot chinois 2503）',
      holder: 'Bibliothèque nationale de France',
      href: 'https://gallica.bnf.fr/ark:/12148/btv1b83041131',
      credit: '千千结',
      status: 'planned',
    })
    expect(tang.iiif).toBeUndefined()
    expect(tang.pageCount).toBeUndefined()
    expect(tang.sources).toContain('#3073 (千千结, 2026-12-21; Gallica link: allen)')
    expect(harvardEd).toMatchObject({
      edition: '明崇禎六年（1633）趙均刊本（十卷，二冊，T 5237.0329 74b）',
      holder: 'Harvard-Yenching Library',
      volumes: '2冊',
      pageCount: 93,
      credit: '千千结',
      status: 'planned',
    })
    expect(decodeURIComponent(harvardEd.href)).toBe('https://commons.wikimedia.org/wiki/File:Harvard_drs_48743770_玉臺新詠_v.1卷一至卷五.pdf')
    expect(harvardEd.links).toHaveLength(3)
    for (const query of ['玉台新咏', 'Pelliot chinois 2503', '48743770']) {
      const results = filterStagesByQuery(filterStagesByStatus(STAGES, 'planned'), query)
      expect(results).toHaveLength(1)
      expect(results[0].works).toEqual([work])
    }
    expect(filterStagesByQuery(filterStagesByStatus(STAGES, 'planned'), '赵均')
      .flatMap(stage => stage.works)).toContainEqual(work)
    const merged = mergeSubmissions(STAGES, [
      {
        id: 'pelliot-chinois-2503',
        stage: 'collections',
        title: '玉臺新詠',
        edition: '唐寫本殘卷',
        source_url: tang.href,
        status: 'planned',
      },
      {
        id: '618b325f-d16e-4802-b6de-9c43c0d3cf7d',
        stage: 'collections',
        title: '玉臺新詠',
        edition: '明崇禎六年趙均小宛堂覆宋刻本（十卷）',
        holder: '哈佛燕京圖書館',
        source_url: 'https://commons.wikimedia.org/wiki/File:Harvard_drs_48743770_%E7%8E%89%E8%87%BA%E6%96%B0%E8%A9%A0_v.1%E5%8D%B7%E4%B8%80%E8%87%B3%E5%8D%B7%E4%BA%94.pdf',
        status: 'planned',
      },
      {
        id: 'harvard-48743770',
        stage: 'collections',
        title: '玉臺新詠',
        edition: '明崇禎六年趙均刊本',
        source_url: 'https://id.lib.harvard.edu/alma/990080981430203941/catalog',
        status: 'planned',
      },
    ])
    const mergedWorks = merged.flatMap(stage => stage.works).filter(work => work.title === '玉臺新詠')
    expect(mergedWorks).toHaveLength(1)
    expect(mergedWorks[0].editions).toHaveLength(2)
  })

  test('改併五音類聚四聲篇海 lists 明成化內府刊本 and deduplicates the NPM submission (#3059)', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const pianhai = dicts.find(w => w.title === '改併五音類聚四聲篇海')
    const neifu = pianhai.editions.find(e => e.edition.includes('故善012362-012371'))
    expect(neifu).toMatchObject({
      edition: '明成化內府刊本（故善012362-012371）',
      holder: '國立故宮博物院',
      href: 'https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf',
      credit: 'allen',
      source: 'pianhai-npm-neifu',
      status: 'published',
    })
    expect(neifu.sources).toContain('#3059 (玄晖allen, 2026-12-21)')
    expect(neifu.sources).toContain('Reference ID: c79adc96-9595-49ac-ace6-d309ee2b8518-篇海成化内府本原书与切框数据.zip')

    const merged = mergeSubmissions(STAGES, [{
      id: '0c372e1b-f65a-4987-a995-ee16ecb6ae51',
      stage: 'dictionaries',
      title: '改併五音類聚四聲篇海',
      edition: '明成化內府刊本（故善012362-012371）',
      holder: '國立故宮博物院',
      source_url: 'https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf',
      canonical_url: 'https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf',
      manifest_url: 'https://rarebooks-maps.npm.edu.tw/index.php?act=Display/image/159396mUPaYqf',
      status: 'planned',
      credit: { name: 'allen', image: null },
    }])
    const mergedPianhai = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '改併五音類聚四聲篇海')
    expect(mergedPianhai.editions).toHaveLength(pianhai.editions.length)
  })

  test('all calligraphy works have descriptions and audited works expose attested authors and volumes (#3098)', () => {
    const calligraphy = STAGES.find(s => s.key === 'calligraphy').works
    for (const work of calligraphy) {
      expect(typeof work.desc, `missing desc on ${work.title}`).toBe('string')
      expect(work.desc.length, `short desc on ${work.title}`).toBeGreaterThan(6)
    }
    const allWorks = new Map(STAGES.flatMap(s => s.works).map(w => [w.title, w]))
    expect(allWorks.get('漢魏六朝一百三家集')).toMatchObject({ by: '張溥', volumes: '118卷' })
    expect(allWorks.get('春秋地名考略')).toMatchObject({ by: '高士奇', volumes: '14卷' })
    expect(allWorks.get('古史')).toMatchObject({ by: '蘇轍', volumes: '60卷' })
    expect(allWorks.get('蒙古字韻')).toMatchObject({ by: '朱宗文校訂', volumes: '2卷' })
    expect(allWorks.get('爾雅義疏')).toMatchObject({ by: '郝懿行', volumes: '20卷' })
    expect(allWorks.get('欽定音韻述微')).toMatchObject({ by: '梁國治等', volumes: '106卷' })
  })
  test('omits the redundant 爾雅注 proposal while retaining 爾雅注疏 editions (#2304)', () => {
    const works = STAGES.flatMap(stage => stage.works)
    expect(works.some(work => work.title === '爾雅注')).toBe(false)
    const erya = works.find(work => work.title === '爾雅')
    expect(erya.editions.filter(edition => edition.edition.includes('爾雅注疏'))).toHaveLength(4)
    expect(erya.editions).toHaveLength(5)
  })

  test('釋名 shelfmark 04994 links to its NLC record and deduplicates the Commons scan (#2307)', () => {
    const work = STAGES.find(stage => stage.key === 'glossaries').works.find(work => work.title === '釋名')
    expect(work.editions).toHaveLength(2)
    const edition = work.editions.find(edition => edition.edition.includes('善04994'))
    const commonsUrl = 'https://commons.wikimedia.org/wiki/File:NLC892-411999010864-33654_%E9%87%8B%E5%90%8D.pdf'
    expect(edition).toMatchObject({
      href: 'http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=411999010864',
      aliases: [commonsUrl],
      holder: '中國國家圖書館',
      credit: 'Syzygy',
      sources: ['#1838 (Syzygy)', '#2307 (玄晖allen, 2026-12-15)'],
      status: 'planned',
    })
    expect(work.editions.find(edition => edition.edition.includes('善09257')).href).toContain('NLC892-411999013576-39730')
    const merged = mergeSubmissions(STAGES, [{
      id: 'commons-shiming-04994',
      stage: 'dictionaries',
      title: '釋名',
      edition: '明嘉靖刻本',
      source_url: commonsUrl,
      status: 'planned',
    }])
    const mergedWork = merged.find(stage => stage.key === 'glossaries').works.find(w => w.title === '釋名')
    expect(mergedWork.editions).toHaveLength(2)
  })

  test('links the 1631 說文長箋 edition to the Naikaku Bunko copy (#2308)', () => {
    const work = STAGES.flatMap(stage => stage.works).find(work => work.title === '說文長箋')
    const editions = work.editions.filter(edition => edition.edition === '明崇禎四年（1631）趙均小宛堂重刻本')
    expect(editions).toHaveLength(1)
    expect(editions[0]).toMatchObject({
      holder: '国立公文書館（内閣文庫）',
      href: 'https://www.digital.archives.go.jp/file/1070655',
      credit: 'Syzygy',
      sources: ['#1831 (Syzygy)', '#2308 (玄晖allen, 2026-12-15)'],
      status: 'planned',
    })
  })

  test('孟法師碑 lists the corrected NDL facsimile edition once and deduplicates NDL PID submissions (#2294)', () => {
    const works = STAGES.flatMap(stage => stage.works).filter(work => work.title === '孟法師碑')
    expect(works).toHaveLength(1)
    expect(STAGES.find(stage => stage.key === 'calligraphy').works).toContain(works[0])
    const matches = works[0].editions.filter(edition => edition.href === 'https://commons.wikimedia.org/wiki/File:NDL924688_%E5%AD%9F%E6%B3%95%E5%B8%AB%E7%A2%91.pdf')
    expect(matches).toHaveLength(1)
    expect(matches[0]).toMatchObject({
      edition: '影印本（影印剪裱唐拓本）',
      holder: '国立国会図書館',
      href: 'https://commons.wikimedia.org/wiki/File:NDL924688_%E5%AD%9F%E6%B3%95%E5%B8%AB%E7%A2%91.pdf',
      aliases: ['https://dl.ndl.go.jp/pid/924688'],
      credit: 'Syzygy',
      sources: ['#2294 (Syzygy, 2026-12-15)'],
      status: 'planned',
    })
    const merged = mergeSubmissions(STAGES, [{
      id: 'ndl-924688',
      stage: 'calligraphy',
      title: '孟法師碑',
      edition: '剪裱唐拓本',
      holder: '国立国会図書館',
      source_url: 'https://dl.ndl.go.jp/pid/924688',
      manifest_url: 'https://dl.ndl.go.jp/api/iiif/924688/manifest.json',
      status: 'planned',
    }])
    const mergedWork = merged.find(stage => stage.key === 'calligraphy').works.find(work => work.title === '孟法師碑')
    expect(mergedWork.editions).toHaveLength(works[0].editions.length)
  })

  test('字貫 includes both NAJ holdings and matches 字貫提要 search (#2283)', () => {
    const works = STAGES.flatMap(s => s.works).filter(w => w.title === '字貫')
    expect(works).toHaveLength(1)
    expect(STAGES.flatMap(s => s.works).filter(w => w.title === '字貫提要')).toHaveLength(0)
    const [work] = works
    expect(work).toMatchObject({
      title: '字貫',
      by: '王錫侯',
      volumes: '40卷',
      sources: ['#2283 (你家胡妹, 2026-12-14)', '#2283 (玄晖allen, 2026-12-14)'],
      credit: 'mkpoli',
    })
    expect(work.editions).toEqual([
      {
        edition: '江戸刊本（10冊，請求番号 278-0122）',
        holder: '国立公文書館（内閣文庫）',
        href: 'https://www.digital.archives.go.jp/file/1070253',
        volumes: '40卷',
        year: '1603/1868',
        brief: '簿冊標題：字貫；関連事項：字貫提要。',
        credit: 'allen',
        sources: ['#2283 (玄晖allen, 2026-12-14)', 'https://www.digital.archives.go.jp/file/1070253'],
        status: 'planned',
      },
      {
        edition: '清乾隆刊本（40冊，請求番号 経048-0003）',
        holder: '国立公文書館（内閣文庫）',
        href: 'https://www.digital.archives.go.jp/file/1070262',
        volumes: '40卷（検具12卷・首1卷）',
        year: '1736/1795',
        brief: '旧蔵者：豊後佐伯藩主毛利高標献上本。',
        credit: 'allen',
        sources: ['#2283 (玄晖allen, 2026-12-14)', 'https://www.digital.archives.go.jp/file/1070262'],
        status: 'planned',
      },
    ])
    const allHrefs = STAGES.flatMap(s => s.works).flatMap(w => w.editions).map(e => e.href)
    expect(allHrefs.filter(h => h === 'https://www.digital.archives.go.jp/file/1070253')).toHaveLength(1)
    expect(allHrefs.filter(h => h === 'https://www.digital.archives.go.jp/file/1070262')).toHaveLength(1)
    const planned = filterStagesByStatus(STAGES, 'planned')
    for (const query of ['字貫', '字貫提要', '王錫侯']) {
      const results = filterStagesByQuery(planned, query)
      expect(results).toHaveLength(1)
      expect(results[0].key).toBe('dictionaries')
      expect(results[0].works).toEqual([work])
    }
    expect(filterStagesByStatus(STAGES, 'open').flatMap(s => s.works).filter(w => w.title === '字貫')).toHaveLength(0)
    for (const edition of work.editions) {
      expect(edition.edition).not.toMatch(/#\d+/)
      expect(edition.sources.join('\n')).not.toMatch(/\.zip/i)
    }
  })

  test('集王聖教序 uses Taipei Palace 0012 with the retouching caution (#2291)', () => {
    const work = STAGES.flatMap(stage => stage.works).find(work => work.title === '集王聖教序')
    const editions = work.editions.filter(edition => edition.holder === '國立故宮博物院')
    expect(editions).toHaveLength(1)
    expect(editions[0].edition).toContain('南宋拓')
    expect(editions[0].edition).toContain('故帖000012')
    expect(decodeURIComponent(editions[0].href)).toBe('https://commons.wikimedia.org/wiki/File:NPM-故帖000012_宋拓聖教序_冊.pdf')
    expect(editions[0].brief).toContain('墨描補')
    expect(editions[0].brief).toContain('仿北宋拓本特徵')
    expect(editions[0].brief).toContain('使用宜慎')
    expect(editions[0].sources).toContain('#2291 (Syzygy, 2026-12-14; 展覽說明20081012，轉引)')
    expect(editions[0].status).toBe('planned')
    expect(JSON.stringify(work)).not.toContain('000013')
    expect(work.editions.find(edition => edition.holder === '東京国立博物館').href).toBe('https://colbase.nich.go.jp/collection_items/tnm/TB-1633')
  })

  test('小學 candidates from #2201 retain credit with editions undecided', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    for (const title of ['字彙數求聲', '諧聲品字箋']) {
      const matches = STAGES.flatMap(s => s.works).filter(w => w.title === title)
      expect(matches).toHaveLength(1)
      expect(dicts).toContain(matches[0])
      expect(matches[0]).toMatchObject({
        title,
        sources: ['#2201 (千千结, 2026-12-11)'],
        credit: '千千结',
        editions: [],
      })
    }
  })

  test('lists the NDL Genna edition once with all eight IIIF manifests and deduplicates live volume submissions (#2233)', () => {
    const work = STAGES.flatMap(stage => stage.works).find(work => work.title === '龍龕手鏡')
    const editions = work.editions.filter(edition => edition.edition.includes('WA7-110'))
    expect(editions).toHaveLength(1)
    expect(editions[0]).toMatchObject({
      holder: '国立国会図書館',
      href: 'https://dl.ndl.go.jp/pid/2605561',
      iiif: 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
      credit: 'allen',
      sources: ['#2233'],
      status: 'planned',
    })
    expect(editions[0].edition).toContain('八冊')
    expect(editions[0].edition).toContain('27.8×20.1cm')
    expect(editions[0].links).toEqual(Array.from({ length: 8 }, (_, i) => ({
      label: `冊${i + 1}`,
      href: `https://dl.ndl.go.jp/pid/${2544303 + i}`,
    })))
    expect(editions[0].aliases).toEqual([
      'https://dl.ndl.go.jp/api/iiif/2544304/manifest.json',
      'https://dl.ndl.go.jp/api/iiif/2544305/manifest.json',
      'https://dl.ndl.go.jp/api/iiif/2544306/manifest.json',
      'https://dl.ndl.go.jp/api/iiif/2544307/manifest.json',
      'https://dl.ndl.go.jp/api/iiif/2544308/manifest.json',
      'https://dl.ndl.go.jp/api/iiif/2544309/manifest.json',
      'https://dl.ndl.go.jp/api/iiif/2544310/manifest.json',
    ])
    expect(work.editions.some(edition => edition.source === 'longkan-goryeo')).toBe(true)

    const merged = mergeSubmissions(STAGES, [
      {
        id: '04c67341-ada7-4b9b-9a33-da51c9333ae3',
        manifest_url: 'https://dl.ndl.go.jp/api/iiif/2544310/manifest.json',
        canonical_url: 'https://dl.ndl.go.jp/api/iiif/2544310/manifest.json',
        source_url: 'https://dl.ndl.go.jp/pid/2544310',
        title: '龍龕手鏡',
        edition: '増廣龍龕手鑑八卷（元和年間古活字印本，八冊，WA7-110）',
        holder: '国立国会図書館',
        stage: 'dictionaries',
        status: 'planned',
        created_at: '2026-12-12T13:19:54.463Z',
        credit: { user: null, name: '玄晖allen', image: null, anonymous: false },
      },
      {
        id: 'c88233ee-7f3a-4888-a7fe-b7942bd7055d',
        manifest_url: 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
        canonical_url: 'https://dl.ndl.go.jp/api/iiif/2544303/manifest.json',
        source_url: 'https://dl.ndl.go.jp/pid/2544303',
        title: '龍龕手鏡',
        edition: '増廣龍龕手鑑八卷（元和年間古活字印本，八冊，27.8×20.1cm，WA7-110）',
        holder: '国立国会図書館',
        stage: 'dictionaries',
        status: 'planned',
        created_at: '2026-12-12T12:09:56.838Z',
        credit: { user: null, name: '玄晖allen', image: null, anonymous: false },
      },
      {
        id: 'mid-vol-test',
        manifest_url: 'https://dl.ndl.go.jp/api/iiif/2544307/manifest.json',
        canonical_url: 'https://dl.ndl.go.jp/api/iiif/2544307/manifest.json',
        source_url: 'https://dl.ndl.go.jp/pid/2544307',
        title: '龍龕手鏡',
        edition: '増廣龍龕手鑑 8卷. [5]',
        holder: '国立国会図書館',
        stage: 'dictionaries',
        status: 'planned',
        created_at: '2026-12-13T00:00:00.000Z',
        credit: { user: null, name: '玄晖allen', image: null, anonymous: false },
      },
    ])
    const mergedLongkan = merged.flatMap(stage => stage.works).find(w => w.title === '龍龕手鏡')
    expect(mergedLongkan.editions.filter(e => e.edition.includes('WA7-110') || e.href?.includes('254430') || e.href?.includes('2605561'))).toHaveLength(1)
  })

  test('Zihui Bu credits the linked Peking University copy and retains published counts', () => {
    const work = STAGES.flatMap(stage => stage.works).find(work => work.title === '字彙補')
    const edition = work.editions.find(edition => edition.href === 'https://archive.org/details/02076801.cn')
    expect(edition.holder).toBe('北京大學圖書館')
    expect(edition.source).toBe('zihuibu-hyl')
    // Cut in part and mostly unread, so it is not shown as finished (#3436).
    expect(edition.status).toBe('underway')
    const counts = { books: 12, pages: 100, crops: 1000 }
    expect(editionStats(edition, { by_prefix: { 'zihuibu-hyl': counts } })).toEqual(counts)
  })

  test('the seven Yupian Commons scans retain their Siku Huiyao edition identity (#3618)', () => {
    const work = STAGES.flatMap(stage => stage.works).find(work => work.title === '大廣益會玉篇')
    const editions = work.editions.filter(edition => edition.source === 'yupian-songben')
    expect(editions).toHaveLength(1)
    expect(editions[0].edition).toBe('欽定四庫全書薈要本（清乾隆間摛藻堂寫本影印，三十卷，七冊）')
    expect(decodeURIComponent(editions[0].href)).toBe('https://commons.wikimedia.org/wiki/File:玉篇卷一~卷三.pdf')
    expect(editions[0].status).toBe('published')
  })

  test('新修累音引證群籍玉篇 lists the NLC 11540 Jin print alongside the published ZHSY edition (#2273)', () => {
    const works = STAGES.find(stage => stage.key === 'dictionaries').works
      .filter(work => work.title === '新修累音引證群籍玉篇')
    expect(works).toHaveLength(1)
    expect(works[0].credit).toBe('千千结')
    expect(works[0].editions.find(edition => edition.source === 'yupian-jin')?.status).toBe('published')
    const nlc = works[0].editions.find(edition => edition.credit === 'allen')
    expect(nlc).toMatchObject({
      edition: '金刻本（十二冊，存二十九卷，國圖索書號11540，珍貴古籍00355）',
      holder: '中國國家圖書館',
      source: 'yupian-jin-nlc',
      status: 'published',
      sources: ['#2273 (玄晖allen, 2026-12-14)'],
    })
    expect(nlc.sources.some(source => /\.zip$/i.test(source))).toBe(false)
    expect(nlc.brief).toContain('陳昂批註')
    expect(nlc.href).toBeUndefined()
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
        credit: { name: 'allen', image: 'https://example.com/a.png' },
      },
      {
        id: 'proposal-sample-1',
        title: '奇字雑録',
        edition: '写本（国書データベース 300099999）',
        holder: '国文学研究資料館',
        source_key: null,
        source_url: 'https://kokusho.nijl.ac.jp/biblio/300099999/1?ln=ja',
        manifest_url: 'https://kokusho.nijl.ac.jp/biblio/300099999/manifest',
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
    const sample = miscellanies.works.find(w => w.title === '奇字雑録')
    expect(sample).toBeTruthy()
    expect(sample.credit).toBe('ammonia')
    expect(sample.editions[0].pageCount).toBe(38)
    expect(sample.editions[0].status).toBe('planned')

    const calligraphy = merged.find(s => s.key === 'calligraphy')
    expect(calligraphy.works.filter(w => w.credit != null).map(w => [w.title, w.credit])).toEqual([
      ['篆書千字文殘卷', 'Syzygy'],
      ['虞恭公溫彥博碑', 'Syzygy'],
      ['豐樂亭記', 'Syzygy'],
      ['醉翁亭記', 'Syzygy'],
      ['蕭山大成殿記', 'Syzygy'],
      ['大般涅槃經', '老赵'],
      ['薛廷珪撰潁川郡王韓遜生祠文', 'Syzygy'],
      ['王勃集巻第二十九残巻', 'Syzygy'],
      ['AncientDoc 子部・藝術類（哈佛藏刻本）', 'mkpoli'],
    ])

    const corpora = merged.find(s => s.key === 'corpora')
    expect(corpora).toBeTruthy()
    expect(corpora.works.some(w => w.editions.some(e => e.source === 'codh'))).toBe(true)
    expect(corpora.works.some(w => w.editions.some(e => e.source === 'hng'))).toBe(true)
  })

  test('mergeSubmissions keeps community notes visible on the edition and parseCommunityNote lists volume links', () => {
    const note = '菅原為長；請求記号 せ-29；和装，印記「和学講談所」「温故堂文庫」；NDL書誌ID 000007295216\n10 volumes: https://www.digital.archives.go.jp/api/iiif/1/manifest.json, https://www.digital.archives.go.jp/api/iiif/2/manifest.json'
    const merged = mergeSubmissions(STAGES, [{
      id: 'proposal-notes-1',
      title: '字鏡集',
      edition: '写本（20巻4冊）',
      holder: '国立国会図書館',
      note,
      source_url: 'https://dl.ndl.go.jp/pid/2609442',
      manifest_url: 'https://dl.ndl.go.jp/api/iiif/2574204/manifest.json',
      page_count: 583,
      stage: 'dictionaries',
      status: 'planned',
      credit: { name: 'allen', image: null },
    }])
    const work = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '字鏡集')
    const edition = work.editions.find(e => e.edition === '写本（20巻4冊）')
    expect(edition.note).toBe(note)

    const parsed = parseCommunityNote(note)
    expect(parsed.text).toBe('菅原為長；請求記号 せ-29；和装，印記「和学講談所」「温故堂文庫」；NDL書誌ID 000007295216')
    expect(parsed.links).toEqual([
      { label: '1', href: 'https://www.digital.archives.go.jp/api/iiif/1/manifest.json' },
      { label: '2', href: 'https://www.digital.archives.go.jp/api/iiif/2/manifest.json' },
    ])
    expect(parseCommunityNote('Note\nAdditional volumes (2 total): javascript:alert(1)')).toEqual({
      text: 'Note\nAdditional volumes (2 total): javascript:alert(1)',
      links: [],
    })
    expect(parseCommunityNote('Additional volumes (3 total): https://example.org/2, https://example.org/3').links).toEqual([
      { label: '2', href: 'https://example.org/2' },
      { label: '3', href: 'https://example.org/3' },
    ])
    expect(parseCommunityNote('Additional volumes (4 total): https://example.org/2, https://example.org/2, https://example.org/3').links).toEqual([
      { label: '2', href: 'https://example.org/2' },
      { label: '3', href: 'https://example.org/3' },
    ])
    expect(parseCommunityNote('2 volumes: https://example.org/a,b.pdf, https://example.org/c.pdf').links).toEqual([
      { label: '1', href: 'https://example.org/a,b.pdf' },
      { label: '2', href: 'https://example.org/c.pdf' },
    ])

    const matched = mergeSubmissions(STAGES, [
      {
        id: 'backfill-matched-note',
        title: '集韻',
        edition: '清影宋抄本',
        source_key: 'jiyun-tianyige',
        stage: 'dictionaries',
        status: 'published',
        note: 'Backfilled from static Roadmap credits',
      },
      {
        id: 'community-matched-note',
        title: '集韻',
        edition: '清影宋抄本',
        source_key: 'jiyun-tianyige',
        stage: 'dictionaries',
        status: 'published',
        note: '附校記',
      },
    ])
    const tianyige = matched.find(s => s.key === 'dictionaries').works.find(w => w.title === '集韻')
      .editions.find(e => e.source === 'jiyun-tianyige')
    expect(tianyige.note).toBe('附校記')
  })

  test('mergeSubmissions hydrates static contributor handles with linked accounts', () => {
    const merged = mergeSubmissions(STAGES, [], {
      mkpoli: { user: 'u-mk', name: '♪ まくぽり ☆彡', image: 'https://example.com/mk.png' },
      allen: { user: 'u-allen', name: 'allen', image: null },
      '玄晖allen': { user: 'u-allen', name: 'allen', image: null },
    })
    const krm = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '類聚名義抄')
    expect(krm.credit).toBe('♪ まくぽり ☆彡')
    expect(krm.creditImage).toBe('https://example.com/mk.png')
    expect(krm.creditUser).toBe('u-mk')

    const jiyun = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '集韻')
    const tianyige = jiyun.editions.find(e => e.source === 'jiyun-tianyige')
    expect(tianyige.credit).toBe('allen')
    expect(tianyige.creditUser).toBe('u-allen')
  })

  test('mergeSubmissions deduplicates backfilled static roadmap:// entries by stage, title, and edition', () => {
    const histories = STAGES.find(s => s.key === 'histories')
    const sgz = histories.works.find(w => w.title === '三國志')
    const beforeEditions = sgz.editions.length
    const merged = mergeSubmissions(STAGES, [
      {
        id: 'static-histories-0-0',
        manifest_url: 'roadmap://histories/0/0',
        canonical_url: 'roadmap://histories/0/0',
        source_url: null,
        title: '三國志',
        edition: sgz.editions[0].edition,
        stage: 'histories',
        status: 'planned',
        credit: { user: 'u-syz', name: 'Syzygy', image: null, anonymous: false },
      },
      {
        id: 'static-dictionaries-5',
        manifest_url: 'roadmap://dictionaries/5',
        canonical_url: 'roadmap://dictionaries/5',
        source_url: null,
        title: '番漢合時掌中珠',
        edition: null,
        stage: 'dictionaries',
        status: 'planned',
        credit: { user: null, name: 'Misura', image: null, anonymous: false },
      },
    ])
    const mergedSgz = merged.find(s => s.key === 'histories').works.find(w => w.title === '三國志')
    expect(mergedSgz.editions.length).toBe(beforeEditions)
    const mergedDict = merged.find(s => s.key === 'dictionaries')
    expect(mergedDict.works.filter(w => w.title === '番漢合時掌中珠').length).toBe(1)
  })

  test('mergeSubmissions does not resurrect a removed row from its static backfill entry', () => {
    const stages = STAGES.map(stage => ({
      ...stage,
      works: stage.works.map(work => ({
        ...work,
        editions: work.editions.filter(edition => edition.source !== 'jiyun-qing'),
      })),
    }))
    const merged = mergeSubmissions(stages, [{
      id: 'static-dictionaries-15-4',
      title: '集韻',
      edition: '清康熙四十五年（1706）揚州使院刊本',
      holder: '國家圖書館（臺北）',
      source_key: 'jiyun-qing',
      source_url: 'https://commons.wikimedia.org/wiki/File:NCL-01074_01_集韻.pdf',
      stage: 'dictionaries',
      status: 'published',
      credit: { name: '千千结', image: null },
    }])
    const jiyun = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '集韻')
    expect(jiyun.editions.some(edition => edition.source === 'jiyun-qing')).toBe(false)
    expect(jiyun.editions.filter(edition => edition.holder === '國家圖書館（臺北）')).toHaveLength(0)
  })

  test('credits match attested proposals only', () => {
    const xiaoxueKeys = new Set(['dictionaries', 'glossaries', 'vulgarForms'])
    const dictionaries = STAGES.filter(s => xiaoxueKeys.has(s.key)).flatMap(s => s.works)
    const qqjTitles = new Set(dictionaries.filter(w => w.credit === '千千结').map(w => w.title))
    expect([...qqjTitles].sort()).toEqual([
      '字鏡（世尊寺本）',
      '音訓篇立',
      '龍龕手鏡',
      '改併五音類聚四聲篇海',
      '新修累音引證群籍玉篇',
      '大廣益會玉篇',
      '倭玉篇',
      '改正増補新撰字林玉篇',
      '広益字林大成',
      '四声音訓明治字林玉篇大成',
      '類篇',
      '唐韻',
      '廣韻',
      '集韻',
      '集韻考正',
      '改併五音集韻',
      '古今韻會舉要',
      '古今韻會舉要小補',
      '韻補',
      '新校經史海篇直音',
      '翰林重攷字義韻律大版海篇',
      '海篇羣玉',
      '重校古本五音類聚四聲切韻直音海篇大全',
      '刻太古遺蹤海篇集韻大全',
      '玉堂釐正字義韻律海篇心鏡',
      '翰林筆削字義韻律鰲頭海篇心鏡',
      '鼎鍥木天考正鼇頭海篇栖鵠',
      '鼎刻台閣攷正遵古韻律海篇大成',
      '新鍥閣老台山葉先生訂釋龍頭切韻海篇心鏡',
      '篇海類編',
      '鐫玉堂釐正竜頭字林備攷韻海全書',
      '全補切義玉篇廣韻',
      '直音篇',
      '經史通用古今直音',
      '元聲韻學大成',
      '字學集要',
      '字學正本',
      '字學一覽',
      '字學指南',
      '隸書正譌',
      '六書正義',
      '六書溯原直音',
      '諧聲指南',
      '音聲紀元',
      '聲韻雜著',
      '文韻考衷六聲會編',
      '五先堂字學元元',
      '字孿',
      '韻表',
      '聲表',
      '元韻譜',
      '從古正文',
      '六書索隱',
      '經子難字',
      '轉注古音略',
      '石鼓文正誤',
      '字考啟蒙',
      '古今字考',
      '字辨',
      '經籍纂詁',
      '古今文字通釋',
      '經典文字辨證書',
      '金石文字辨異',
      '字辨證篆',
      '隸通',
      '六書音韻表',
      '六朝別字記',
      '六書類纂',
      '字學尋源',
      '漢隸辨體',
      '古籀餘論',
      '古籀拾遺',
      '倉頡篇輯本',
      '倉頡篇補本',
      '欽定音韻述微',
      '韻徵',
      '古韻譜',
      '書文音義便考私編',
      '難字直音',
      '韻略易通',
      '併音連聲韻學集成',
      '古俗字略',
      '合併字學篇韻便覽',
      '音韻正訛',
      '書學正韻',
      '大明同文集舉要',
      '同文備考',
      '古文奇字',
      '俗書刊誤',
      '字義總略',
      '音韻日月燈',
      '字韻合璧',
      '字孳補',
      '古今韻略',
      '古今通韻',
      '字彙',
      '正字通',
      '爾雅義疏',
      '方言箋疏',
      '方言疏證',
      '續方言',
      '續方言新校補',
      '續方言又補',
      '續方言疏證',
      '廣續方言',
      '蜀方言',
      '吳下方言考',
      '越諺',
      '新方言',
      '廣雅疏證',
      '博雅音',
      '正名要錄',
      '駢雅訓纂',
      '新集藏經音義隨函錄',
      '新譯大方廣佛華嚴經音義',
      '紹興重雕大藏音',
      '說文長箋',
      '說文通詁',
      '說文解字攷異',
      '說文解字注',
      '說文段注訂',
      '說文句讀',
      '說文新附',
      '說文新附考',
      '說文通訓定聲',
      '說文解字義證',
      '說文解字音韻表',
      '說文諧聲孳生述',
      '復古編',
      '字鑑',
      '班馬字類',
      '字通',
      '倭楷正訛',
      '正楷録',
      '同文通考',
      '漢隸字源',
      '廣金石韻府',
      '增廣金石韻府',
      '奇字韻',
      '奇字名',
      '通志·六書略',
      '六書統',
      '六書統溯源',
      '六書正譌',
      '六書彙編',
      '六書精蘊',
      '六書通',
      '六書賦音義',
      '字彙數求聲',
      '諧聲品字箋',
      '字典考證',
      '康熙字典考異正誤',
      '康熙字典音讀訂誤',
      '訓蒙字會',
      '漢書古字類',
    ].sort())

    const yupian = dictionaries.find(w => w.title === '大廣益會玉篇')
    expect(yupian.editions.find(e => e.source === 'yupian-shoryobu').credit).toBe('allen')
    expect(yupian.editions.find(e => e.edition === '宋刊本（殘本）').credit).toBe('千千结')
    expect(yupian.editions.find(e => e.source === 'yupian-zecuntang').credit).toBe('allen')
    expect(yupian.editions.find(e => e.source === 'yupian-songben').credit).toBeUndefined()

    const gyujang = dictionaries.find(w => w.title === '奎章全韻')
    expect(gyujang.credit).toBe('Misura')
    expect(gyujang.editions.some(e => e.holder === '國家圖書館（臺北）')).toBe(true)

    const chongjiao = dictionaries.find(w => w.title === '重校經史海篇直音')
    expect(chongjiao.credit).toBe('allen')
    expect(chongjiao.editions[0].holder).toBe('浙江圖書館')

    const quanbu = dictionaries.find(w => w.title === '重校全補海篇直音')
    expect(quanbu.credit).toBe('allen')
    expect(quanbu.editions[0].holder).toBe('浙江圖書館')

    const yinyun = dictionaries.find(w => w.title === '音韻正訛')
    expect(yinyun.credit).toBe('千千结')
    expect(yinyun.editions[0].credit).toBe('allen')

    const technical = STAGES.find(s => s.key === 'technical').works
    const chem = technical.find(w => w.title === '中國化學會歐洲支會記錄')
    expect(chem.credit).toBe('MethylOrange')
    expect(chem.editions[0].credit).toBe('allen')
    expect(chem.editions[0].holder).toBe('中國國家圖書館')

    const pianhai = dictionaries.find(w => w.title === '改併五音類聚四聲篇海')
    expect(pianhai.editions.some(e => e.edition.includes('故善004077-004086') && e.status === 'published')).toBe(true)
    expect(pianhai.editions.some(e => e.edition.includes('故善012372-012376'))).toBe(true)
    expect(pianhai.editions.some(e => e.holder === '京都大学人文科学研究所' && e.edition.includes('1515'))).toBe(true)

    const jiyun = dictionaries.find(w => w.title === '集韻')
    expect(jiyun.editions.some(e => e.edition === '宋刻金州本' && e.credit === 'Syzygy')).toBe(true)

    const wuyin = dictionaries.find(w => w.title === '改併五音集韻')
    expect(wuyin.editions.some(e => e.edition.includes('故善012377-012381') && e.holder === '國立故宮博物院')).toBe(true)

    const kangxi = dictionaries.find(w => w.title === '康熙字典')
    expect(kangxi.editions.find(e => e.source === 'kangxi-zidian-wul').edition).toContain('清坊刻本')
    const kangxiNlc = kangxi.editions.find(e => e.edition.includes('A02130'))
    expect(kangxiNlc).toMatchObject({
      edition: '清康熙五十五年（1716）內府刻本（A02130，故宮同版，巳集上缺第百十三葉）',
      holder: '中國國家圖書館',
      href: 'https://commons.wikimedia.org/wiki/File:NLC892-412000002824-15244_%E5%BA%B7%E7%86%99%E5%AD%97%E5%85%B8%E5%8D%81%E4%BA%8C%E9%9B%86_%E7%AC%AC1%E5%86%8A.pdf',
      volumes: '38冊',
      credit: 'Syzygy',
      status: 'planned',
    })
    expect(kangxiNlc.aliases).toHaveLength(38)
    expect(kangxiNlc.aliases).toContain('http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=412000002824')
    expect(kangxiNlc.sources).toContain('#2311 (玄晖allen, 2026-12-15)')
    expect(kangxiNlc.sources).toContain('#2310 (玄晖allen, 2026-12-18)')
    expect(kangxiNlc.edition).not.toMatch(/#\d+/)

    const dedupedKangxi = mergeSubmissions(STAGES, [{
      id: 'sub-kangxi-nlc-a02130',
      stage: 'dictionaries',
      title: '康熙字典',
      edition: '康熙字典十二集',
      holder: '中國國家圖書館',
      credit: 'allen',
      source_url: 'http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=412000002824',
      status: 'planned',
    }]).find(s => s.key === 'dictionaries').works.find(w => w.title === '康熙字典')
    expect(dedupedKangxi.editions).toHaveLength(kangxi.editions.length)
    expect(dedupedKangxi.editions.find(e => e.edition.includes('A02130'))).toMatchObject({
      edition: kangxiNlc.edition,
      holder: '中國國家圖書館',
      href: kangxiNlc.href,
      credit: 'Syzygy',
      brief: '康熙殿版初刻本，與故宮藏本同版。',
      status: 'planned',
    })

    const miscellanies = STAGES.find(s => s.key === 'miscellanies').works
    const bapu = miscellanies.find(w => w.title === '八譜')
    expect(bapu.credit).toBe('MethylOrange')
    expect(bapu.editions[0].holder).toBe('静嘉堂文庫')
  })

  test('Wuyin Jiyun includes the planned Kyoto Zhengde combined volume', () => {
    const dictionaries = STAGES.find(s => s.key === 'dictionaries').works
    const wuyin = dictionaries.find(w => w.title === '改併五音集韻')
    const editions = wuyin.editions.filter(e => e.edition.includes('正德'))
    expect(editions).toHaveLength(1)
    const edition = editions[0]
    const pianhai = dictionaries.find(w => w.title === '改併五音類聚四聲篇海')
    const companion = pianhai.editions.find(e => e.holder === '京都大学人文科学研究所')
    expect(edition.edition).toBe('明正德十年（1515）刊本（篇韻合訂）')
    expect(edition.holder).toBe(companion.holder)
    expect(edition.href).toBe(companion.href)
    expect(edition.status).toBe('planned')
    expect(edition.credit).toBe('Syzygy')
    expect(edition.sources).toContain('#2244 (Syzygy, 玄晖allen, 2026-12-13)')
    expect(edition.source).toBeUndefined()
  })

  test('roadmapItemKey generates unique bounded keys for every non-published row and sortWorksByVotes orders stably', () => {
    const seen = new Set()
    for (const stage of STAGES) {
      for (const work of stage.works) {
        if (!work.editions.length) {
          const key = roadmapItemKey(work)
          expect(key.length).toBeGreaterThan(0)
          expect(key.length).toBeLessThanOrEqual(240)
          expect(seen.has(key)).toBe(false)
          seen.add(key)
        } else {
          for (const edition of work.editions) {
            if (edition.status === 'published') continue
            const key = roadmapItemKey(work, edition)
            expect(key.length).toBeGreaterThan(0)
            expect(key.length).toBeLessThanOrEqual(240)
            expect(key).not.toMatch(/%[0-9a-fA-F]?$/)
            expect(seen.has(key)).toBe(false)
            seen.add(key)
          }
        }
      }
    }

    const wA = { title: '甲', editions: [{ edition: 'A1', status: 'planned' }] }
    const wB = { title: '乙', editions: [] }
    const wC = { title: '丙', editions: [{ edition: 'C1', status: 'published', source: 'c-pub' }, { edition: 'C2', status: 'underway', source: 'c-uw' }] }
    const counts = {
      [roadmapItemKey(wA, wA.editions[0])]: 2,
      [roadmapItemKey(wB)]: 5,
      [roadmapItemKey(wC, wC.editions[0])]: 99,
      [roadmapItemKey(wC, wC.editions[1])]: 2,
    }
    expect(workVoteTotal(wC, counts)).toBe(2)
    expect(sortWorksByVotes([wA, wB, wC], counts).map(w => w.title)).toEqual(['乙', '甲', '丙'])
  })

  test('2026-12-07 consolidated roadmap additions and edition updates are present', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works

    const haipian = dicts.find(w => w.title === '新校經史海篇直音')
    expect(haipian.editions.some(e => e.href === 'https://gj.tianyige.com.cn/#/SearchPage/eb9122734a2bd487ead993c983958cd7')).toBe(true)

    const jeonun = dicts.find(w => w.title === '全韻玉篇')
    expect(jeonun.editions.some(e => e.edition.includes('楊紹和舊藏') && e.credit === 'Syzygy')).toBe(true)
    expect(jeonun.editions.some(e => e.edition.includes('己卯新刊春坊藏板'))).toBe(true)
    expect(jeonun.editions.some(e => e.edition.includes('乙巳新刊完山藏板'))).toBe(true)

    const xiangjiao = dicts.find(w => w.title === '重刊詳校篇海')
    expect(xiangjiao.credit).toBe('Syzygy')
    expect(xiangjiao.editions[0].href).toBe('https://dl.ndl.go.jp/pid/2609259')
    expect(xiangjiao.editions[0].credit).toBe('allen')

    const wuhouqing = dicts.find(w => w.title === '五侯鯖字海')
    expect(wuhouqing.credit).toBe('Kushim Jiang')
    expect(wuhouqing.editions[0].href).toContain('NAJDA-278-0107')

    const leibian = dicts.find(w => w.title === '篇海類編')
    expect(leibian.credit).toBe('千千结')
    expect(leibian.editions[0].href).toContain('NLC892-411999032211-163685')

    const wuyin = dicts.find(w => w.title === '重刊許氏說文解字五音韻譜')
    expect(wuyin.editions.some(e => e.edition.includes('善000804') && e.href.includes('6264eb870aa54158f394117c'))).toBe(true)
    expect(wuyin.editions.some(e => e.edition.includes('021-37-12') && e.holder === '龍谷大学図書館')).toBe(true)
  })

  test('2026-12-09 consolidated roadmap additions and partial-volume status updates', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works

    const yupianYuan = dicts.find(w => w.title === '大廣益會玉篇').editions.find(e => e.source === 'yupian-yuan')
    expect(yupianYuan.status).toBe('underway')
    const yunhui = dicts.find(w => w.title === '古今韻會舉要')
    expect(yunhui.editions.find(e => e.source === 'yunhui-zhsy').status).toBe('underway')
    expect(yunhui.editions.find(e => e.source === 'yunhui-ncl').status).toBe('underway')

    const bianlan = dicts.find(w => w.title === '合併字學篇韻便覽')
    expect(bianlan.editions).toHaveLength(3)
    const jipian = bianlan.editions.find(e => e.edition.includes('奎中4205-v.1-9'))
    expect(jipian?.edition).toContain('集篇')
    expect(jipian?.edition).not.toContain('集韻')
    expect(jipian?.brief).not.toContain('集韻')
    expect(bianlan.editions.some(e => e.edition.includes('奎中3569-v.1-5') && e.edition.includes('集韻'))).toBe(true)
    expect(bianlan.editions[0].holder).toBe('西北師範大學圖書館')
    expect(bianlan.editions[0].edition).toContain('NCL-01151')
    expect(bianlan.editions[0].edition).toContain('CBM0512')

    const iroha = dicts.find(w => w.title === '色葉字類抄')
    expect(iroha.editions[0].edition).toContain('三巻本')
    expect(iroha.editions[0].edition).toContain('缺中巻')
    const gorui = dicts.find(w => w.title === '和漢音釈書言字考節用集')
    expect(gorui.editions.some(e => e.href === 'https://www.digital.archives.go.jp/file/1226569')).toBe(true)

    const ganlu = dicts.find(w => w.title === '干祿字書')
    expect(ganlu.editions.filter(e => e.edition.startsWith('宋重刻石拓本'))).toHaveLength(3)
    expect(ganlu.editions.every(e => !e.edition.includes('版權'))).toBe(true)

    expect(dicts.some(w => w.title === '番漢合時掌中珠' && w.credit === 'Misura')).toBe(true)
    expect(dicts.find(w => w.title === '洪武正韻').editions.some(e => e.edition.includes('16636'))).toBe(true)
    expect(STAGES.find(s => s.key === 'collections').works.some(w => w.title === '李太白文集')).toBe(true)
  })

  test('filterStagesByStatus filters editions and open works cleanly without mutating STAGES', () => {
    const basic = tally()
    const underwayStages = filterStagesByStatus(STAGES, 'underway')
    const underwayEditions = underwayStages.flatMap(s => s.works.flatMap(w => w.editions))
    expect(underwayEditions.length).toBe(basic.underway)
    expect(underwayEditions.every(e => e.status === 'underway')).toBe(true)

    const openStages = filterStagesByStatus(STAGES, 'open')
    const openWorks = openStages.flatMap(s => s.works)
    expect(openWorks.length).toBe(detailedTally().editions.open)
    expect(openWorks.every(w => w.editions.length === 0)).toBe(true)

    expect(filterStagesByStatus(STAGES, null)).toBe(STAGES)
  })

  test('editionVolumes filters by source prefix, sorts naturally, and disambiguates duplicate labels', () => {
    const books = [
      { id: 'yupian-yuan:10', title: '大廣益會玉篇卷第十（元延祐二年圓沙書院刻本）', page_count: 5, box_count: 209 },
      { id: 'yupian-yuan:2', title: '大廣益會玉篇卷第二（元延祐二年圓沙書院刻本）', page_count: 18, box_count: 278 },
      { id: 'yupian-yuan:1', title: '大廣益會玉篇卷第一（元延祐二年圓沙書院刻本）', page_count: 3, box_count: 138 },
      { id: 'yupian-yuan-other:1', title: 'unrelated', page_count: 1, box_count: 1 },
    ]
    const vols = editionVolumes(books, 'yupian-yuan', '大廣益會玉篇')
    expect(vols.map(v => [v.id, v.label, v.pages, v.crops])).toEqual([
      ['yupian-yuan:1', '卷第一', 3, 138],
      ['yupian-yuan:2', '卷第二', 18, 278],
      ['yupian-yuan:10', '卷第十', 5, 209],
    ])

    const zihui = editionVolumes([
      { id: 'zihui-hyl:6', title: '字彙丑集（明萬曆四十三年（1615）刊本）', page_count: 35, box_count: 117 },
      { id: 'zihui-hyl:5', title: '字彙丑集（明萬曆四十三年（1615）刊本）', page_count: 38, box_count: 100 },
    ], 'zihui-hyl', '字彙')
    expect(zihui.map(v => v.label)).toEqual(['丑集 (5)', '丑集 (6)'])
  })

  test('Tongwen Beikao links the Naikaku copy and deduplicates the live NAJ submission (#2327)', () => {
    const work = STAGES.flatMap(stage => stage.works).find(work => work.title === '同文備考')
    expect(work.editions).toHaveLength(2)
    const tianyige = work.editions.find(edition => edition.holder === '天一閣博物院')
    expect(tianyige.brief).toBe('缺卷六、卷七、卷八下。')
    expect(tianyige.href).toContain('Tianyige-330000-1705-0000321')
    expect(tianyige.status).toBe('planned')
    expect(tianyige.sources).toContain('#2216 (千千结, 2026-12-12)')
    const naikaku = work.editions.find(edition => edition.edition === '內閣文庫藏本')
    expect(naikaku).toMatchObject({
      holder: '国立公文書館（内閣文庫）',
      href: 'https://www.digital.archives.go.jp/file/1072002',
      iiif: 'https://www.digital.archives.go.jp/api/iiif/4440277/manifest.json',
      pageCount: 596,
      status: 'planned',
      credit: '千千结',
    })
    expect(naikaku.sources).toEqual(['#2216 (千千结, 2026-12-12)', '#2327 (玄晖allen, 2026-12-15)'])
    const merged = mergeSubmissions(STAGES, [{
      id: '940ad5f2-cfcc-4d3d-afa2-a17f6957ba3f',
      manifest_url: 'https://www.digital.archives.go.jp/api/iiif/4440277/manifest.json',
      canonical_url: 'https://www.digital.archives.go.jp/api/iiif/4440277/manifest.json',
      source_url: 'https://www.digital.archives.go.jp/file/1072002',
      title: '同文備考',
      edition: '内閣文庫藏本（国立公文書館デジタルアーカイブ）',
      holder: '国立公文書館（内閣文庫）',
      stage: 'dictionaries',
      status: 'planned',
    }], null)
    expect(merged.flatMap(stage => stage.works).find(work => work.title === '同文備考').editions).toHaveLength(2)
  })

  test('works and editions expose structured volumes, descriptions, version briefs, and sources', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const guangyun = dicts.find(w => w.title === '廣韻')
    expect(guangyun.volumes).toBe('5卷')
    expect(guangyun.desc).toContain('206韻')
    const yunhui = dicts.find(w => w.title === '古今韻會舉要')
    expect(yunhui.editions.find(e => e.source === 'yunhui-zhsy').totalVolumes).toBe(30)
    expect(yunhui.editions.find(e => e.source === 'yunhui-zhsy').brief).toContain('29卷')
    const shiming = STAGES.find(s => s.key === 'glossaries').works.find(w => w.title === '釋名')
    expect(shiming.editions[0].sources).toEqual(['#1838 (Syzygy)'])

    const juyao = dicts.filter(w => w.title === '大明同文集舉要')
    expect(juyao).toHaveLength(1)
    expect(juyao[0].editions).toEqual([])
    expect(juyao[0].credit).toBe('千千结')
    expect(juyao[0].sources).toEqual(['#2214 (千千结, 2026-12-12)'])

    const tongwen = dicts.find(w => w.title === '同文備考')
    expect(tongwen.editions[0].edition).toContain('明嘉靖刻本')
    expect(tongwen.editions[0].brief ?? '').not.toContain('同文集舉要')

    const merged = mergeSubmissions(STAGES, [], null)
    const mergedGuangyun = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '廣韻')
    expect(mergedGuangyun.volumes).toBe('5卷')
    expect(mergedGuangyun.desc).toBe(guangyun.desc)
  })

  test('consolidated backlog additions (#1603, #1720, #1725, #1735, #1743, #1762, #1780, #1861) are present', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    expect(dicts.find(w => w.title === '廣韻').editions.find(e => e.source === 'guangyun-chongxiu').edition).toContain('四庫全書本')
    expect(dicts.find(w => w.title === '增修互注禮部韻略').editions.some(e => e.edition.includes('754016-21') && e.status === 'underway')).toBe(true)
    expect(dicts.find(w => w.title === '字孳補').editions[0].href).toBe('https://data.onb.ac.at/rep/10387DB9')
    expect(dicts.find(w => w.title === '集篆古文韻海').credit).toBe('Syzygy')
    const glossaries = STAGES.find(s => s.key === 'glossaries').works
    expect(glossaries.find(w => w.title === '爾雅').editions[0].status).toBe('underway')
    expect(glossaries.find(w => w.title === '方言').editions[0].status).toBe('underway')
    expect(glossaries.find(w => w.title === '經典釋文').editions[0].status).toBe('underway')
    expect(dicts.find(w => w.title === '說文解字').editions.some(e => e.edition.includes('09588') && e.status === 'underway')).toBe(true)
    expect(STAGES.find(s => s.key === 'calligraphy').works.some(w => w.title === '大般涅槃經' && w.credit === '老赵')).toBe(true)
    expect(STAGES.find(s => s.key === 'miscellanies').works.some(w => w.title === '解観左券')).toBe(true)
  })

  test('the 三國志 history sample (#1882) lists the Ming/Qing official and Jiguge editions', () => {
    const sanguozhi = STAGES.find(s => s.key === 'histories').works.find(w => w.title === '三國志')
    const editions = sanguozhi.editions.map(e => e.edition)
    for (const label of ['南監本', '北監本', '汲古閣刻《十七史》本', '武英殿', '金陵書局', '五省官書局'])
      expect(editions.some(e => e.includes(label))).toBe(true)
    expect(sanguozhi.editions.every(e => e.status === 'planned' && e.sources[0] === '#1882 (Syzygy)')).toBe(true)
  })

  test('editions with library scans link them with a year and holder', () => {
    const works = STAGES.flatMap(stage => stage.works)
    const found = (title, label) => works.find(w => w.title === title).editions.find(e => e.edition.includes(label))
    for (const [title, label, year, scan] of [
      ['爾雅', '廣東書局', '1871', 'CADAL06210040'],
      ['三國志', '汲古閣', '1644', 'Harvard_drs_17829674'],
      ['三國志', '金陵書局活字本', '1867', 'NLC892-411999000033'],
      ['金石韻府', '俞顯謨刊朱印本', '1368/1644', 'NCL-01023'],
      ['六書正譌', '十竹齋', '1634', 'NCL-01009'],
      ['續方言又補', '南陵徐氏', '1895', 'NLC892-312002085616'],
      ['蜀方言', '清刻本', '1644/1911', 'NLC892-312002115670'],
      ['字體辨訛', '道光十三年', '1834?', 'NLC892-GBZX0301013058'],
      ['陵陽先生詩', '宣統二年', '1910', 'NLC892-411999024375'],
      ['松陵集', '國圖17182', '1502', 'NLC892-411999029156'],
      ['賈誼新書', '沈頡', '1505', 'Shanghai_'],
      ['孝順事實', '永樂十八年', '1420', 'NCL-05562'],
    ]) {
      const edition = found(title, label)
      expect(edition.year).toBe(year)
      expect(edition.href).toContain(scan)
      expect(edition.holder).not.toBe('')
    }
  })

  test('no curated text holds a compatibility ideograph a search would miss (#3390)', () => {
    const texts = value => typeof value === 'string' ? [value] : value && typeof value === 'object' ? Object.values(value).flatMap(texts) : []
    const stray = text => [...text].filter(c => /[\uF900-\uFAFF\u{2F800}-\u{2FA1F}]/u.test(c) && c.normalize('NFC') !== c)
    expect(stray('\uF9D0合﨑')).toEqual(['\uF9D0'])
    expect(texts(STAGES).filter(text => stray(text).length)).toEqual([])
  })

  test('facsimiles carry the year of the edition they reproduce and quote the page that names it', () => {
    const works = STAGES.flatMap(stage => stage.works)
    for (const [title, label, year, quote] of [
      ['附釋文互註禮部韻略', '《四部叢刊續編》影印本', '960/1279', '宋刊本'],
      ['文選', '《四部叢刊》影印本', '960/1279', '宋刊本'],
      ['孟子', '宋刊大字本', '960/1279', '宋刊本'],
      ['新唐書', '百衲本', '960/1279', '北宋嘉祐刊本'],
      ['崇玄曆', '百衲本', '960/1279', '北宋嘉祐刊本'],
      ['宋史', '中華再造善本金元編', '1346', '元至正六年'],
      ['漢紀', '《四部叢刊》影印本', '1548?', '嘉靖歲戊申'],
      ['九章算術', '微波榭', '1736/1795', '微波榭本'],
      ['水經注', '武英殿聚珍版', '1774?', '乾隆三十九年十月'],
    ]) {
      const edition = works.find(w => w.title === title).editions.find(e => e.edition.includes(label))
      expect(edition.year).toBe(year)
      expect(edition.sources.some(s => s.includes('（') && s.includes(quote))).toBe(true)
    }
  })

  test('editions dated from an imprint, preface or library record quote it (#3302)', () => {
    const works = STAGES.flatMap(s => s.works)
    for (const [title, label, year, quote] of [
      ['龍龕手鏡', 'CNTS-00047969657', '960/1279', '宋刊本'],
      ['古今韻會舉要小補', 'CADAL', '1606?', '萬曆丙午'],
      ['洛陽伽藍記', '津逮秘書', '1628/1644', 'between 1628 and 1644'],
      ['島夷志略', '國學文庫', '1936', '中華民國二十五年'],
    ]) {
      const edition = works.find(w => w.title === title).editions.find(e => e.edition.includes(label))
      expect(edition.year).toBe(year)
      expect(edition.sources.some(s => s.includes('（') && s.includes(quote))).toBe(true)
    }
  })

  test('圖註八十一難經 links the four volumes of the 1510 printing in order (#3603)', () => {
    const works = mergeSubmissions(STAGES).find(stage => stage.key === 'medicine').works
    expect(works.filter(w => w.title === '圖註八十一難經')).toHaveLength(1)
    const [edition] = works.find(w => w.title === '圖註八十一難經').editions
    expect(edition).toMatchObject({ year: '1510', holder: '不列顛哥倫比亞大學圖書館', pageCount: 344, status: 'planned' })
    expect(edition.links.map(l => [l.label, l.href.split('/').at(-1)])).toEqual([
      ['卷一至二', '1.0368541'], ['卷三至四', '1.0368542'], ['卷五至六', '1.0368522'], ['卷七至八', '1.0368536']])
  })

  test('宋史 lists the printings of its 宗室世系表 in date order', () => {
    const work = mergeSubmissions(STAGES).flatMap(stage => stage.works).find(w => w.title === '宋史')
    expect(work.editions.map(e => e.year)).toEqual(['1346', '1346', '1480', '1522/1566', '1392/1897'])
    const [, zhizheng, chenghua, yongle, korean] = work.editions
    // 表二十五, the only table of this fragment, is 卷234.
    expect(zhizheng).toMatchObject({ part: '宗室世系表（卷234）', holder: '中國國家圖書館', pageCount: 27 })
    expect(decodeURIComponent(chenghua.href)).toContain('NCL-01592_34_宋史')
    expect(yongle.links.map(l => l.label)).toEqual(['卷13017', '卷13018', '卷13019', '卷13020'])
    for (const { label, href } of yongle.links) expect(href).toContain(label.slice(1))
    // The archive counts the tables: 表四 is 卷213, so a file's first table is 209 less than its first 卷.
    for (const { label, href } of korean.links) {
      const [from, to] = label.match(/\d+/g).map(Number)
      expect(decodeURIComponent(href)).toContain(`表第${from - 209}-${to - 209}.pdf`)
    }
    // Each is taken in for the clan tables alone, so none of them finishes the work.
    expect([zhizheng, chenghua, yongle, korean].every(isPartOfBook)).toBe(true)
    // 表六 to 表三十二 are 卷215 to 卷241; 卷227 to 卷229 are handwritten and stay out.
    const spans = korean.links.map(l => l.label.match(/\d+/g).map(Number))
    expect([spans[0][0], spans.at(-1)[1]]).toEqual([213, 241])
    const covered = spans.flatMap(([from, to]) => Array.from({ length: to - from + 1 }, (_, i) => from + i))
    expect(covered).toEqual(Array.from({ length: 29 }, (_, i) => 213 + i).filter(n => n < 227 || n > 229))
  })

  test('the 三國志 Wuyingdian edition links the Harvard scan (#2248)', () => {
    const work = STAGES.find(s => s.key === 'histories').works.find(w => w.title === '三國志')
    const editions = work.editions.filter(e => e.edition.includes('武英殿'))
    expect(editions).toHaveLength(1)
    expect(editions[0]).toMatchObject({
      holder: 'Harvard Library',
      href: 'https://iiif.lib.harvard.edu/manifests/view/drs:24091909',
      credit: 'Syzygy',
      sources: ['#1882 (Syzygy)', '#2248 (Syzygy)'],
      status: 'planned',
    })
  })

  test('Jiangnan Shuju Sanguozhi links both holdings without changing its edition or status (#2249)', () => {
    const work = STAGES.find(stage => stage.key === 'histories').works.find(work => work.title === '三國志')
    const edition = work.editions.find(edition => edition.edition === '清五省官書局合刻《二十四史》本（江南書局刻）')
    expect(edition.links).toEqual([
      { label: '首爾大學奎章閣', href: 'https://kyudb.snu.ac.kr/book/view.do?book_cd=GG43710_00' },
      { label: 'HathiTrust', href: 'https://catalog.hathitrust.org/Record/100057428' },
    ])
    expect(edition.href).toBe(edition.links[0].href)
    expect(edition.holder).toBe('首爾大學奎章閣')
    expect(edition.status).toBe('planned')
    expect(edition.credit).toBe('Syzygy')
    expect(edition.sources).toContain('#2249 (Syzygy, 2026-12-13)')
    expect(work.volumes).toBe('65卷')
  })

  test('范文正公集 incorporates the NLC scan and catalogue follow-ups (#2287)', () => {
    const works = STAGES.flatMap(s => s.works).filter(w => w.title === '范文正公集')
    expect(works).toHaveLength(1)
    const [work] = works
    expect(work.volumes).toBe('20卷')
    expect(work.editions).toHaveLength(1)
    const [edition] = work.editions
    expect(edition).toMatchObject({
      edition: '北宋刻本',
      holder: '中國國家圖書館',
      href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011084&type=ziyuan',
      volumes: '9冊',
      credit: 'Syzygy',
      sources: ['#1885 (Syzygy)', '#2287 (Syzygy, 2026-12-14)', '#2287 (玄晖allen, 2026-12-14)'],
      status: 'planned',
    })
    for (const detail of ['范文正公文集', '二十卷', '960–1127', '卷一抄配', '01079', '11393', '線裝', '19.2×30.5cm', '9行18字', '白口', '左右雙邊']) {
      expect(edition.brief).toContain(detail)
    }
    expect(edition.pageCount).toBeUndefined()
    expect(edition.edition).not.toMatch(/#\d+/)
    expect(edition.sources.join('\n')).not.toMatch(/Reference ID|\.zip/i)
  })

  test('2026-12-09 evening roadmap batch (#1877, #1879, #1880, #1885, #1887, #1892) is present', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const glossaries = STAGES.find(s => s.key === 'glossaries').works
    const erya = glossaries.find(w => w.title === '爾雅').editions
    for (const label of ['南監本', '北監本', '武英殿本', '廣雅書局'])
      expect(erya.some(e => e.edition.includes(label) && e.status === 'planned')).toBe(true)
    expect(glossaries.find(w => w.title === '方言疏證').editions[0].brief).not.toContain('戴氏遺書')
    expect(glossaries.find(w => w.title === '新集藏經音義隨函錄').by).toBe('可洪')
    expect(dicts.find(w => w.title === '字林考逸').credit).toBe('Syzygy')
    expect(dicts.find(w => w.title === '六書統').editions.some(e => e.holder === '南京圖書館' && e.href.includes('NJlib-0112127-0001'))).toBe(true)
    expect(dicts.find(w => w.title === '孝經')).toBeUndefined()
    expect(STAGES.find(s => s.key === 'classics').works.find(w => w.title === '孝經').editions.some(e => e.edition === '北宋刻本')).toBe(true)
    expect(STAGES.find(s => s.key === 'collections').works.find(w => w.title === '范文正公集').editions[0].edition).toBe('北宋刻本')
    expect(STAGES.find(s => s.key === 'miscellanies').works.find(w => w.title === '通典')).toBeUndefined()
    expect(STAGES.find(s => s.key === 'institutions').works.find(w => w.title === '通典').editions[0].edition).toBe('北宋刻本')
  })

  test('六書統 links NLC 03294 Commons scan (#1905) and Korean dictionaries 新字典 / 字典釋要 are listed (#1899)', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const nlc = dicts.find(w => w.title === '六書統').editions.find(e => e.edition.includes('03294'))
    expect(nlc.href).toContain('NLC892-412004000216-117813')
    const xinzidian = dicts.find(w => w.title === '新字典')
    expect(xinzidian.editions[0].href).toBe('https://dl.ndl.go.jp/pid/1086132')
    expect(dicts.find(w => w.title === '字典釋要').credit).toBe('Syzygy')
  })

  test('聚分韻略 consolidates the 1481 and 1674 editions under one work and deduplicates live submissions', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const jubun = dicts.find(w => w.title === '聚分韻略')
    expect(jubun).toBeDefined()
    expect(jubun.editions.map(e => e.edition)).toEqual([
      '文明十三年（1481年）薩陽和泉莊本',
      '延寶二年（1674年）洛下書林本',
    ])
    const merged = mergeSubmissions(STAGES, [
      {
        id: 'sub-1',
        stage: 'dictionaries',
        title: '聚分韻略（文明十三年本）',
        edition: null,
        source_url: 'https://dl.ndl.go.jp/pid/2532112',
        manifest_url: 'https://dl.ndl.go.jp/api/iiif/2532112/manifest.json',
        canonical_url: 'https://dl.ndl.go.jp/api/iiif/2532112/manifest.json',
        status: 'planned',
        credit: { name: '小隹', image: '/api/avatars/test.webp' },
      },
      {
        id: 'sub-2',
        stage: 'dictionaries',
        title: '聚分韻略（延寶二年本）',
        edition: null,
        source_url: 'https://kokusho.nijl.ac.jp/biblio/100334589/',
        manifest_url: 'https://kokusho.nijl.ac.jp/biblio/100334589/manifest',
        canonical_url: 'https://kokusho.nijl.ac.jp/biblio/100334589/manifest',
        status: 'planned',
        credit: { name: '小隹', image: '/api/avatars/test.webp' },
      },
      {
        id: 'sub-3',
        stage: 'dictionaries',
        title: 'File:Tianyige-330000-1705-0000321_同文備攷八卷首三卷聲韻會通_韻要粗釋四卷_明王應電撰_明嘉靖刻本',
        edition: null,
        source_url: 'https://commons.wikimedia.org/wiki/File:Tianyige-330000-1705-0000321_%E5%90%8C%E6%96%87%E5%82%99%E6%94%B7%E5%85%AB%E5%8D%B7%E9%A6%96%E4%B8%89%E5%8D%B7%E8%81%B2%E9%9F%BB%E6%9C%83%E9%80%9A_%E9%9F%BB%E8%A6%81%E7%B2%97%E9%87%8B%E5%9B%9B%E5%8D%B7_%E6%98%8E%E7%8E%8B%E6%87%89%E9%9B%BB%E6%92%B0_%E6%98%8E%E5%98%89%E9%9D%96%E5%88%BB%E6%9C%AC.pdf',
        manifest_url: 'https://commons.wikimedia.org/wiki/File:Tianyige-330000-1705-0000321_%E5%90%8C%E6%96%87%E5%82%99%E6%94%B7%E5%85%AB%E5%8D%B7%E9%A6%96%E4%B8%89%E5%8D%B7%E8%81%B2%E9%9F%BB%E6%9C%83%E9%80%9A_%E9%9F%BB%E8%A6%81%E7%B2%97%E9%87%8B%E5%9B%9B%E5%8D%B7_%E6%98%8E%E7%8E%8B%E6%87%89%E9%9B%BB%E6%92%B0_%E6%98%8E%E5%98%89%E9%9D%96%E5%88%BB%E6%9C%AC.pdf',
        canonical_url: 'https://commons.wikimedia.org/wiki/File:Tianyige-330000-1705-0000321_%E5%90%8C%E6%96%87%E5%82%99%E6%94%B7%E5%85%AB%E5%8D%B7%E9%A6%96%E4%B8%89%E5%8D%B7%E8%81%B2%E9%9F%BB%E6%9C%83%E9%80%9A_%E9%9F%BB%E8%A6%81%E7%B2%97%E9%87%8B%E5%9B%9B%E5%8D%B7_%E6%98%8E%E7%8E%8B%E6%87%89%E9%9B%BB%E6%92%B0_%E6%98%8E%E5%98%89%E9%9D%96%E5%88%BB%E6%9C%AC.pdf',
        status: 'planned',
        credit: { name: '玄晖allen', image: null },
      },
    ])
    const mergedDicts = merged.find(s => s.key === 'dictionaries').works
    expect(mergedDicts.filter(w => w.title.includes('聚分韻略'))).toHaveLength(1)
    expect(mergedDicts.filter(w => w.title.includes('同文備'))).toHaveLength(1)
  })

  test('倭玉篇 lists verified NDL and Kokusho DB editions', () => {
    const wagyokuhen = STAGES.find(s => s.key === 'dictionaries').works.find(w => w.title === '倭玉篇')
    expect(wagyokuhen).toBeDefined()
    expect(wagyokuhen.credit).toBe('千千结')
    expect(wagyokuhen.editions).toHaveLength(8)
    expect(wagyokuhen.editions.every(e => e.status === 'planned' && /^https:\/\//.test(e.href))).toBe(true)
  })

  test('groupStagesByDivision maps every stage into the 四部 hierarchy plus corpora (#1930)', () => {
    const summary = detailedTally(STAGES)
    const grouped = groupStagesByDivision(STAGES, summary)
    expect(grouped.map(d => d.key)).toEqual(DIVISIONS.map(d => d.key))
    expect(grouped.find(d => d.key === 'jing').stages.map(s => s.key)).toEqual(['dictionaries', 'glossaries', 'vulgarForms', 'classics'])
    expect(grouped.find(d => d.key === 'shi').stages.map(s => s.key)).toEqual(['histories', 'annals', 'otherHistories', 'geography', 'gazetteers', 'institutions'])
    expect(STAGES.map(s => s.key).filter(k => grouped.find(d => d.key === 'shi').stages.some(s => s.key === k))).toEqual(['histories', 'annals', 'otherHistories', 'geography', 'gazetteers', 'institutions'])
    expect(grouped.find(d => d.key === 'zi').stages.map(s => s.key)).toEqual(['calligraphy', 'medicine', 'agriculture', 'astronomy', 'mathematics', 'engineering', 'technical', 'miscellanies'])
    expect(grouped.find(d => d.key === 'ji').stages.map(s => s.key)).toEqual(['collections', 'anthologies', 'criticism'])
    expect(grouped.find(d => d.key === 'corpora').stages.map(s => s.key)).toEqual(['corpora'])
    const totalWorks = grouped.reduce((acc, d) => acc + d.stats.works, 0)
    expect(totalWorks).toBe(summary.works.total)
    expect(grouped.find(d => d.key === 'jing').defaultOpen).toBe(true)
    expect(grouped.find(d => d.key === 'zi').defaultOpen).toBe(false)
    const found = filterStagesByQuery(STAGES, '孝經')
    expect(found).toHaveLength(1)
    expect(found[0].key).toBe('classics')
    expect(filterStagesByQuery(STAGES, '不存在的書名xyz')).toHaveLength(0)
  })

  test('御定駢字類編 records the requested Siku edition pending a scan (#2234)', () => {
    const matches = STAGES.flatMap(stage => stage.works).filter(work => work.title === '御定駢字類編')
    expect(matches).toHaveLength(1)
    const work = matches[0]
    expect(STAGES.find(stage => stage.key === 'miscellanies').works).toContain(work)
    expect(work.volumes).toBe('240卷')
    expect(work.credit).toBe('千千结')
    expect(work.sources).toContain('#2234 (千千结)')
    expect(work.editions).toEqual([
      { edition: '四庫全書本', holder: '', totalVolumes: 240, status: 'planned' },
    ])
  })

  test('增續大廣益會玉篇大全 and 日本大玉篇 list verified Edo/Meiji Japanese Yupian editions', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const taizen = dicts.find(w => w.title === '增續大廣益會玉篇大全')
    const nihon = dicts.find(w => w.title === '日本大玉篇')
    expect(taizen?.credit).toBe('allen')
    expect(taizen?.editions).toHaveLength(2)
    expect(nihon?.credit).toBe('allen')
    expect(nihon?.editions).toHaveLength(2)
    expect([...taizen.editions, ...nihon.editions].every(e => e.status === 'planned' && /^https:\/\//.test(e.href))).toBe(true)
  })

  test('六書彙編, 六書精蘊, and 六書通 (#1945) list verified Commons/NDL scans', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    for (const title of ['六書彙編', '六書精蘊', '六書通']) {
      const work = dicts.find(w => w.title === title)
      expect(work?.credit).toBe('千千结')
      expect(work?.editions.length).toBeGreaterThanOrEqual(1)
      expect(work?.editions.every(e => e.status === 'planned' && /^https:\/\//.test(e.href))).toBe(true)
    }
  })

  test('normalizeUrl deduplicates www.dl.ndl.go.jp IIIF manifests and open dictionaries link verified Commons scans', () => {
    const merged = mergeSubmissions(STAGES, [{
      id: 'sub-ndl-www',
      stage: 'dictionaries',
      title: '古本節用集 文明本（室町中期写本）',
      edition: null,
      source_url: 'https://www.dl.ndl.go.jp/api/iiif/1286982/manifest.json',
      manifest_url: 'https://www.dl.ndl.go.jp/api/iiif/1286982/manifest.json',
      canonical_url: 'https://www.dl.ndl.go.jp/api/iiif/1286982/manifest.json',
      status: 'planned',
      credit: { name: '玄晖allen', image: null },
    }])
    const dicts = merged.find(s => s.key === 'dictionaries').works
    expect(dicts.filter(w => w.title.includes('古本節用集'))).toHaveLength(3)
    for (const title of ['番漢合時掌中珠', '玉堂釐正字義韻律海篇心鏡', '字韻合璧', '字林考逸', '說文解字注', '字典釋要']) {
      const work = dicts.find(w => w.title === title)
      expect(work?.editions.length).toBeGreaterThanOrEqual(1)
      expect(work?.editions[0].href).toContain('commons.wikimedia.org')
    }
  })

  test('non-calligraphy roadmap descriptions are concise when present and omit unverified guesses (#2185)', () => {
    for (const stage of STAGES) {
      if (stage.key === 'calligraphy') continue
      for (const work of stage.works) {
        if (work.desc === undefined) continue
        expect(typeof work.desc).toBe('string')
        expect(work.desc.length).toBeGreaterThan(4)
      }
    }
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const quanbu = dicts.find(w => w.title === '全補切義玉篇廣韻')
    expect(quanbu.desc).toBeUndefined()
  })

  test('古本節用集 lists verified NDL witnesses across 伊勢本, 印度本, and 乾本 lineages', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const ise = dicts.find(w => w.title === '古本節用集（伊勢本）')
    const indo = dicts.find(w => w.title === '古本節用集（印度本）')
    const inui = dicts.find(w => w.title === '古本節用集（乾本）')
    expect(ise?.editions).toHaveLength(6)
    expect(ise?.editions.some(e => e.edition.includes('明応五年本') && e.href === 'https://dl.ndl.go.jp/pid/2607001')).toBe(true)
    expect(indo?.editions).toHaveLength(4)
    expect(indo?.editions.some(e => e.edition.includes('永禄二年本') && e.href === 'https://kokusho.nijl.ac.jp/biblio/300086181')).toBe(true)
    expect(indo?.editions.some(e => e.edition.includes('永禄五年本') && e.href === 'https://kokusho.nijl.ac.jp/biblio/100270211')).toBe(true)
    expect(inui?.editions).toHaveLength(1)
    const allEditions = [...ise.editions, ...indo.editions, ...inui.editions]
    for (const pid of ['1286982', '2532120', '1185934', '2540645', '2532232', '3439535', '1112421']) {
      expect(allEditions.some(e => e.href === `https://dl.ndl.go.jp/pid/${pid}`)).toBe(true)
    }
  })

  test('下學集 lists five verified NDL editions (#2245)', () => {
    const stages = filterStagesByQuery(STAGES, '下學集')
    expect(stages).toHaveLength(1)
    expect(stages[0].key).toBe('dictionaries')
    expect(stages[0].works).toHaveLength(1)
    const work = stages[0].works[0]
    expect(work.by).toBe('東麓破衲')
    expect(work.lang).toBe('ja')
    expect(work.volumes).toBe('2巻')
    expect(work.credit).toBe('allen')
    expect(work.sources).toContain('#2245 (玄晖allen, 2026-12-13)')
    expect(work.editions.filter(e => e.holder === '国立国会図書館')).toHaveLength(5)
    for (const pid of ['2538644', '2532290', '2533068', '2533037', '13706497']) {
      expect(work.editions.some(e => e.href === `https://dl.ndl.go.jp/pid/${pid}` && e.holder === '国立国会図書館' && e.status === 'planned')).toBe(true)
    }
  })

  test('下學集 includes the three manuscript copies from #2302', () => {
    const work = filterStagesByQuery(STAGES, '下學集')[0].works[0]
    expect(work.editions).toHaveLength(8)
    const copies = [
      ['東京教育大本', '筑波大学附属図書館', 'チ320-7', 83, '2巻1冊',
        'https://dc.tulips.tsukuba.ac.jp/s/pub_ja/document/rb_10076700088',
        'https://dc.tulips.tsukuba.ac.jp/iiif/3/rb_10076700088/manifest'],
      ['文明十一年本', '静嘉堂文庫', '104函51架 18604', 65, '2巻1冊',
        'https://kokusho.nijl.ac.jp/biblio/300082458',
        'https://kokusho.nijl.ac.jp/biblio/300082458/manifest'],
      ['文明十七年本', '筑波大学附属図書館', 'チ320-8', 47, '下巻1冊',
        'https://kokusho.nijl.ac.jp/biblio/100001020',
        'https://kokusho.nijl.ac.jp/biblio/100001020/manifest'],
    ]
    for (const [name, holder, shelfmark, pageCount, volumes, href, iiif] of copies) {
      const edition = work.editions.find(e => e.edition.includes(name))
      expect(edition).toMatchObject({ holder, pageCount, volumes, href, iiif, credit: 'allen', status: 'planned' })
      expect(edition.edition).toContain(shelfmark)
      expect(edition.sources).toContain('#2302 (玄晖allen, 2026-12-15)')
      expect(filterStagesByQuery(STAGES, shelfmark)[0].works).toContain(work)
    }
    expect(work.editions.find(e => e.edition.includes('東京教育大本')).aliases)
      .toContain('https://kokusho.nijl.ac.jp/biblio/100000565')
  })

  test('roadmap credits and sources use canonical contributor names instead of raw chat aliases', () => {
    const forbidden = ['クリス', '千千結', '玄暉allen', 'NGWU YOH', '苑師', '苑师', '苑先生', 'syzygyyuan', '雀師', '雀师']
    for (const stage of STAGES) {
      for (const work of stage.works) {
        const fields = [
          work.credit,
          ...(work.sources ?? []),
          ...work.editions.flatMap(e => [e.credit, ...(e.sources ?? [])]),
        ].filter(Boolean)
        for (const text of fields) {
          for (const alias of forbidden) {
            expect(text, `alias "${alias}" leaked in ${work.title}`).not.toContain(alias)
          }
        }
      }
    }
  })

  test('sortWorksByNewest surfaces recent community proposals newest-first and ignores static backfills (#1969)', () => {
    const merged = mergeSubmissions(STAGES, [
      {
        id: 'new-2',
        stage: 'dictionaries',
        title: '最新提議書二',
        edition: null,
        source_url: 'https://example.org/new-2',
        manifest_url: 'https://example.org/new-2/manifest',
        canonical_url: 'https://example.org/new-2/manifest',
        created_at: '2026-12-10T01:00:00.000Z',
        status: 'planned',
        credit: { name: '玄晖allen', image: null },
      },
      {
        id: 'new-1',
        stage: 'dictionaries',
        title: '較早提議書一',
        edition: null,
        source_url: 'https://example.org/new-1',
        manifest_url: 'https://example.org/new-1/manifest',
        canonical_url: 'https://example.org/new-1/manifest',
        created_at: '2026-12-09T12:00:00.000Z',
        status: 'planned',
        credit: { name: '千千结', image: null },
      },
      {
        id: 'static-dictionaries-0-0',
        stage: 'dictionaries',
        title: '類聚名義抄',
        edition: '観智院本（貴重図書複製会、1937）',
        source_url: null,
        manifest_url: 'roadmap://dictionaries/0/0',
        canonical_url: 'roadmap://dictionaries/0/0',
        created_at: '2026-12-01T00:00:00.000Z',
        status: 'published',
        credit: { name: 'mkpoli', image: null },
      },
    ])
    const dicts = merged.find(s => s.key === 'dictionaries').works
    const sorted = sortWorksByNewest(dicts)
    expect(sorted[0].title).toBe('最新提議書二')
    expect(sorted[1].title).toBe('較早提議書一')
    expect(sorted[2].title).toBe('類聚名義抄')
  })

  test('倭玉篇 includes the Yonezawa Bunko manuscript (米沢善本180, #1999)', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const wagokuhen = dicts.find(w => w.title === '倭玉篇')
    expect(wagokuhen).toBeTruthy()
    const yonezawa = wagokuhen.editions.find(e => e.href === 'https://www.library.yonezawa.yamagata.jp/dg/AA180.html')
    expect(yonezawa).toMatchObject({
      holder: '市立米沢図書館',
      credit: 'allen',
      status: 'planned',
    })
    expect(yonezawa.edition).toContain('米沢善本180')
  })

  test('Ming/Meiji 字林 and 玉篇 additions (#2004) are listed under dictionaries', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    for (const title of [
      '改正増補新撰字林玉篇',
      '広益字林大成',
      '四声音訓明治字林玉篇大成',
      '鐫玉堂釐正竜頭字林備攷韻海全書',
      '全補切義玉篇廣韻',
    ]) {
      const work = dicts.find(w => w.title === title)
      expect(work?.credit).toBe('千千结')
      expect(work?.editions).toHaveLength(1)
      expect(work?.editions[0].status).toBe(title === '全補切義玉篇廣韻' ? 'published' : 'planned')
    }
  })

  test('直音篇 includes the Library of Congress 題韻直音篇 edition without creating a duplicate work (#2232)', () => {
    const dictionaries = STAGES.find(s => s.key === 'dictionaries').works
    expect(dictionaries.filter(w => w.title === '題韻直音篇')).toHaveLength(0)
    const matches = filterStagesByQuery(STAGES, '題韻')
    expect(matches).toHaveLength(1)
    expect(matches[0].key).toBe('dictionaries')
    expect(matches[0].works.map(w => w.title)).toEqual(['直音篇'])
    const loc = matches[0].works[0].editions.find(e => e.href === 'https://www.loc.gov/item/2012402113/')
    expect(loc).toMatchObject({
      edition: '題韻直音篇 明成化間刻本（自序署天順四年）',
      holder: 'Library of Congress',
      iiif: 'https://www.loc.gov/item/2012402113/manifest.json',
      credit: 'allen',
      status: 'planned',
    })
    expect(loc.sources).toContain('#2232 (千千结, 玄晖allen, 2026-12-12)')
  })

  test('俗書刊誤 and 六書本義 link NAJ 1071998 and 說文解字注 specifies the 1930 Commercial Press Wuhan University copy', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const sushu = STAGES.find(s => s.key === 'vulgarForms').works.find(w => w.title === '俗書刊誤')
    const liushu = dicts.find(w => w.title === '六書本義')
    const duanzhu = dicts.find(w => w.title === '說文解字注')
    expect(sushu?.editions[0].href).toBe('https://www.digital.archives.go.jp/file/1071998')
    expect(liushu?.editions[0].href).toBe('https://www.digital.archives.go.jp/file/1071998')
    expect(duanzhu?.editions[0].holder).toBe('武漢大學圖書館')
    expect(duanzhu?.editions[0].edition).toContain('1930')
  })

  test('金石韻府 editions plus 廣金石韻府 and 增廣金石韻府 (#2014) are listed under dictionaries', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const jinshi = dicts.find(w => w.title === '金石韻府')
    const guang = dicts.find(w => w.title === '廣金石韻府')
    const zeng = dicts.find(w => w.title === '增廣金石韻府')
    expect(jinshi?.editions).toHaveLength(2)
    expect(jinshi?.editions.map(e => e.holder)).toEqual(['天一閣博物院', '國家圖書館（臺北）'])
    expect(guang?.editions[0].edition).toContain('GJ2303956')
    expect(zeng?.editions[0].edition).toContain('1857')
  })

  test('2026-12-10 afternoon roadmap batch (#2019, #2022–#2026) is present', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const xiaoxue = STAGES.filter(s => ['dictionaries', 'glossaries'].includes(s.key)).flatMap(s => s.works)
    for (const title of [
      '新方言', '廣雅疏證', '說文段注訂', '說文句讀', '說文新附',
      '說文通訓定聲', '吳下方言考', '說文新附考', '集韻考正',
    ]) {
      const work = xiaoxue.find(w => w.title === title)
      expect(work?.credit).toBe('千千结')
    }
    expect(dicts.find(w => w.title === '改併五音集韻')?.editions.some(e => e.href === 'https://www.digital.archives.go.jp/file/1071824')).toBe(true)
    expect(dicts.find(w => w.title === '廣韻')?.editions.some(e => e.edition.includes('11277'))).toBe(true)
    expect(dicts.find(w => w.title === '篇海類編')?.editions.some(e => e.href === 'https://www.digital.archives.go.jp/file/1070069')).toBe(true)
    const shogen = dicts.find(w => w.title === '和漢音釈書言字考節用集')
    expect(shogen?.editions[0].href).toBe('https://www.digital.archives.go.jp/file/1226569')
    expect(shogen?.editions[0].edition).toContain('208-0007')
    const gorui = dicts.find(w => w.title === '合類節用集')
    expect(gorui?.editions[0].href).toBe('https://kokusho.nijl.ac.jp/biblio/300070548')
  })

  test('Hongzhi Suzhou prints (#2033), Ming Neifu prints (#2034), and 明応五年本 (#2035) are listed', () => {
    const byStage = key => STAGES.find(s => s.key === key).works
    expect(byStage('anthologies').some(w => w.title === '松陵集' && w.credit === 'Syzygy')).toBe(true)
    expect(byStage('miscellanies').some(w => w.title === '龍筋鳳髓判')).toBe(true)
    expect(byStage('miscellanies').some(w => w.title === '賈誼新書')).toBe(true)
    expect(byStage('miscellanies').some(w => w.title === '孝順事實')).toBe(true)
    expect(byStage('medicine').some(w => w.title === '飲膳正要')).toBe(true)
    expect(byStage('otherHistories').some(w => w.title === '御製大誥')).toBe(true)
    expect(byStage('gazetteers').some(w => w.title === '震澤編')).toBe(true)
  })

  test('2026-12-10 evening roadmap batch (#2041–#2044, #2047, #2052, #2054, #2056) is present', () => {
    const byStage = key => STAGES.find(s => s.key === key).works
    const dicts = byStage('dictionaries')
    const calli = byStage('calligraphy')

    // #2054: no redundant negation notes or scan-tech labels on 合類節用集, 和漢音釈書言字考節用集, 增修互注禮部韻略
    expect(dicts.find(w => w.title === '合類節用集')?.desc).not.toContain('別書')
    expect(dicts.find(w => w.title === '和漢音釈書言字考節用集')?.desc).not.toContain('別書')
    expect(dicts.find(w => w.title === '和漢音釈書言字考節用集')?.editions[0].edition).not.toContain('スキャン')
    expect(dicts.find(w => w.title === '增修互注禮部韻略')?.editions[0].brief).not.toContain('不同版')

    // #2056: 六藝之一錄 (子部)
    expect(byStage('miscellanies').find(w => w.title === '六藝之一錄')?.credit).toBe('Syzygy')

    // 龍龕手鏡: NLC 卷二汲古閣鈔補 note + NPM Song copy + NLK (新修)龍龕手鑑 (#2230 neutral label)
    const longkan = dicts.find(w => w.title === '龍龕手鏡')
    const longkanNlk = longkan.editions.find(e => e.source === 'longkan-cnts')
    expect(longkanNlk).toMatchObject({ edition: '(新修)龍龕手鑑（三冊，CNTS-00047969657）', holder: '국립중앙도서관', status: 'published' })
    expect(longkanNlk.edition).not.toContain('朝鮮')
    expect(longkan?.editions.some(e => e.source === 'longkan-song' && e.edition.includes('汲古閣'))).toBe(true)
    expect(longkan?.editions.some(e => e.holder === '國立故宮博物院')).toBe(true)

    // #2052: audit bibliography corrections & scholar feedback
    expect(dicts.find(w => w.title === '廣金石韻府')?.desc).toContain('1636')
    expect(byStage('glossaries').find(w => w.title === '廣續方言')?.editions[0].edition).toContain('木活字本')
    expect(byStage('glossaries').find(w => w.title === '四分律音義')?.credit).toBeUndefined()
    expect(dicts.find(w => w.title === '龍龕手鏡')?.editions.filter(e => e.source === 'longkan-goryeo')).toHaveLength(1)
    expect(dicts.find(w => w.title === '龍龕手鏡')?.editions.some(e => e.links?.some(l => l.href === 'https://dl.ndl.go.jp/pid/1194520'))).toBe(true)
    expect(byStage('miscellanies').find(w => w.title === '解観左券')?.editions[0].holder).toBe('国際日本文化研究センター（宗田文庫）')
    expect(byStage('collections').find(w => w.title === '李太白文集')?.editions[0].edition).toContain('A01021')

    // #2041–#2044, #2047: calligraphy stele updates
    expect(calli.find(w => w.title === '皇甫誕碑')?.editions).toHaveLength(3)
    expect(calli.find(w => w.title === '九成宮醴泉銘')?.editions.some(e => e.edition.includes('NDL1145008'))).toBe(true)
    expect(calli.find(w => w.title === '九成宮醴泉銘')?.editions.some(e => e.edition.includes('1656') && e.edition.includes('參考'))).toBe(true)
    expect(calli.find(w => w.title === '化度寺碑')?.editions.some(e => e.edition.includes('4510'))).toBe(true)
    expect(calli.find(w => w.title === '化度寺碑')?.editions.some(e => e.edition.includes('5791'))).toBe(true)
    expect(calli.find(w => w.title === '張猛龍碑')?.editions).toHaveLength(2)
    expect(calli.find(w => w.title === '屏風土代')?.editions[0].holder).toBe('皇居三の丸尚蔵館')
    expect(calli.find(w => w.title === '離洛帖')?.editions[0].holder).toBe('畠山記念館')

    // #2054: no chat narration ("經群友核定", "原曾誤題") or redundant negations in edition briefs
    for (const stage of STAGES) {
      for (const work of stage.works) {
        for (const ed of work.editions ?? []) {
          expect(ed.brief ?? '').not.toMatch(/群友|誤題|而非|不在此組|非內府本|待入庫|已上傳|上傳包|所傳掃描|国書データベース公開|Wikimedia Commons|国立公文書館 file\/|国立公文書館 IIIF|\d+コマ|藏本與掃描待定/)
          expect(ed.href ?? '').not.toMatch(/\/api\/iiif\/.*manifest\.json|\.json$/i)
          expect(ed.holder ?? '').not.toMatch(/^(?:https?:\/\/|mxc:\/\/|www\.|[a-z0-9-]+(?:\.[a-z0-9-]+)+(?:\/|$))|https?:\/\//i)
        }
      }
    }
  })

  test('separates catalogue href from IIIF manifest links and deduplicates live IIIF submissions', () => {
    const merged = mergeSubmissions(STAGES, [
      {
        id: 'sub-naj-dedup',
        stage: 'dictionaries',
        title: '鼎刻台閣攷正遵古韻律海篇大成',
        edition: '内閣文庫藏本',
        holder: 'National Archives of JAPAN',
        manifest_url: 'https://www.digital.archives.go.jp/api/iiif/4031490/manifest.json',
        status: 'planned',
      },
      {
        id: 'sub-naj-new',
        stage: 'dictionaries',
        title: '新収試作字書',
        edition: '明刊本',
        holder: '国立公文書館（内閣文庫）',
        manifest_url: 'https://www.digital.archives.go.jp/api/iiif/9999999/manifest.json',
        status: 'planned',
      },
    ])
    const dicts = merged.find(s => s.key === 'dictionaries').works
    const dacheng = dicts.find(w => w.title === '鼎刻台閣攷正遵古韻律海篇大成')
    expect(dacheng.editions).toHaveLength(1)
    expect(dacheng.editions[0].href).toBe('https://www.digital.archives.go.jp/file/1071409')
    expect(dacheng.editions[0].iiif).toBe('https://www.digital.archives.go.jp/api/iiif/4031490/manifest.json')
    expect(dacheng.editions[0].brief).toBeUndefined()

    const longtou = dicts.find(w => w.title === '新鍥閣老台山葉先生訂釋龍頭切韻海篇心鏡')
    expect(longtou.editions).toHaveLength(1)
    expect(longtou.editions[0].href).toBe('https://www.digital.archives.go.jp/file/1071072')
    expect(longtou.editions[0].iiif).toBe('https://www.digital.archives.go.jp/api/iiif/4051610/manifest.json')
    expect(longtou.editions[0].brief).toBeUndefined()

    const fresh = dicts.find(w => w.title === '新収試作字書')
    expect(fresh.editions[0].href).toBe('https://www.digital.archives.go.jp/item/9999999')
    expect(fresh.editions[0].iiif).toBe('https://www.digital.archives.go.jp/api/iiif/9999999/manifest.json')
  })

  test('filters temporary file.mkpo.li upload submissions and updates #2150 / #2143', () => {
    const merged = mergeSubmissions(STAGES, [
      {
        id: 'f641c00c-e247-453b-adfc-81d770d2716e',
        stage: 'dictionaries',
        title: '龍龕手鏡',
        edition: '宋高宗時浙江刻本（臺北故宮藏，故善001281–001286）',
        holder: 'file.mkpo.li',
        source_url: 'https://file.mkpo.li/2586aae0-5215-40dd-97e2-9c5a9d43b4cd',
        manifest_url: 'https://file.mkpo.li/2586aae0-5215-40dd-97e2-9c5a9d43b4cd',
        status: 'planned',
        credit: { name: '玄晖allen', image: null },
      },
    ])
    const dicts = merged.find(s => s.key === 'dictionaries').works
    const longkan = dicts.find(w => w.title === '龍龕手鏡')
    const npmRows = longkan.editions.filter(e => e.holder === '國立故宮博物院')
    expect(npmRows).toHaveLength(1)
    expect(npmRows[0].edition).toBe('宋高宗時浙江刻本（六冊，故善001281–001286）')
    expect(longkan.editions.some(e => e.holder === 'file.mkpo.li' || (e.href ?? '').includes('file.mkpo.li'))).toBe(false)

    const haipian = dicts.find(w => w.title === '翰林筆削字義韻律鰲頭海篇心鏡')
    expect(haipian.credit).toBe('千千结')
    expect(haipian.editions).toHaveLength(1)
    expect(haipian.editions[0]).toMatchObject({
      holder: 'Library of Congress',
      href: 'https://www.loc.gov/item/2012402854/',
      iiif: 'https://www.loc.gov/item/2012402854/manifest.json',
      credit: '千千结',
      status: 'planned',
    })
  })

  test('海篇羣玉 records the proposed Harvard Chongzhen edition (#2215)', () => {
    const works = STAGES.find(s => s.key === 'dictionaries').works.filter(w => w.title === '海篇羣玉')
    expect(works).toHaveLength(1)
    expect(works[0].editions).toHaveLength(1)
    expect(works[0].editions[0]).toMatchObject({
      edition: '明崇禎間書林劉欽恩藜光堂刻本',
      holder: 'Harvard-Yenching Library',
      href: 'https://nrs.lib.harvard.edu/URN-3:FHCL:4319337',
      volumes: '20卷',
      credit: '千千结',
      status: 'planned',
    })
    expect(works[0].editions[0].sources).toContain('#2215 (千千结, 2026-12-12)')
    expect(works[0].editions[0].brief).toBe('合收《海篇群玉》二十卷、《篆林肆考》十五卷、《大藏直音》三卷。')
  })

  test('strips URL/domain holders from live submissions and records #2187/#2191 WUL 刻太古遺蹤海篇集韻大全', () => {
    const merged = mergeSubmissions(STAGES, [
      {
        id: 'sub-url-holder',
        stage: 'dictionaries',
        title: '測試字書',
        edition: '明刊本',
        holder: 'commons.wikimedia.org',
        source_url: 'https://commons.wikimedia.org/wiki/File:Example.pdf',
        manifest_url: 'https://commons.wikimedia.org/wiki/File:Example.pdf',
        status: 'planned',
      },
      {
        id: 'sub-taigu-dup',
        stage: 'dictionaries',
        title: '刻太古遺蹤海篇集韻大全',
        edition: '明刊本',
        holder: 'commons.wikimedia.org',
        source_url: 'https://commons.wikimedia.org/wiki/File:WUL-ho04_02056_%E5%88%BB%E5%A4%AA%E5%8F%A4%E9%81%BA%E8%B8%AA%E6%B5%B7%E7%AF%87%E9%9B%86%E9%9F%BB%E5%A4%A7%E5%85%A8_1.pdf',
        manifest_url: 'https://commons.wikimedia.org/wiki/File:WUL-ho04_02056_%E5%88%BB%E5%A4%AA%E5%8F%A4%E9%81%BA%E8%B8%AA%E6%B5%B7%E7%AF%87%E9%9B%86%E9%9F%BB%E5%A4%A7%E5%85%A8_1.pdf',
        status: 'planned',
      },
    ])
    const dicts = merged.find(s => s.key === 'dictionaries').works
    const testWork = dicts.find(w => w.title === '測試字書')
    expect(testWork.editions[0].holder).toBe('')

    const taigu = dicts.find(w => w.title === '刻太古遺蹤海篇集韻大全')
    expect(taigu.editions).toHaveLength(1)
    expect(taigu.editions[0].holder).toBe('早稲田大学図書館')
    expect(taigu.editions[0].href).toContain('WUL-ho04_02056')

    const zihui = dicts.find(w => w.title === '字彙')
    const sbb = zihui.editions.find(e => e.holder === 'Staatsbibliothek zu Berlin')
    expect(sbb).toMatchObject({
      href: 'https://digital.staatsbibliothek-berlin.de/werkansicht?PPN=PPN334366863X',
      iiif: 'https://content.staatsbibliothek-berlin.de/dc/334366863X/manifest',
      credit: 'allen',
      status: 'planned',
    })

    const daquan = dicts.find(w => w.title === '重校古本五音類聚四聲切韻直音海篇大全')
    const bsb = daquan.editions.find(e => e.holder === 'Bayerische Staatsbibliothek')
    expect(bsb).toMatchObject({
      href: 'https://ostasien.digitale-sammlungen.de/view/bsb00067064?locale=zh_TW&page=1',
      iiif: 'https://api.digitale-sammlungen.de/iiif/presentation/v2/bsb00067064/manifest',
      credit: 'allen',
      status: 'planned',
    })
  })

  test('原本玉篇殘卷 lists 得能良介翻刻本 (NDL 1087734) and deduplicates NDL PID/IIIF submissions (#2317)', () => {
    const works = STAGES.flatMap(stage => stage.works).filter(work => work.title === '原本玉篇殘卷')
    expect(works).toHaveLength(1)
    const [work] = works
    expect(STAGES.find(stage => stage.key === 'dictionaries').works).toContain(work)
    const tokuno = work.editions.find(edition => edition.href === 'https://dl.ndl.go.jp/pid/1087734')
    expect(tokuno).toMatchObject({
      edition: '得能良介翻刻本（卷廿七，明治十六年・1883印刷局藏版，題箋「玉篇零本高山寺本」，34丁，R823-Ko11ウ）',
      holder: '国立国会図書館',
      href: 'https://dl.ndl.go.jp/pid/1087734',
      iiif: 'https://dl.ndl.go.jp/api/iiif/1087734/manifest.json',
      pageCount: 37,
      credit: 'Syzygy',
      status: 'planned',
    })
    expect(tokuno.edition).not.toMatch(/#\d+/)
    expect(tokuno.brief).toContain('卷廿七前半')
    expect(tokuno.brief).toContain('高山寺')
    expect(tokuno.sources).toContain('#2317 (Syzygy, 2026-12-15)')

    const planned = filterStagesByStatus(STAGES, 'planned')
    for (const query of ['得能良介', '玉篇零本高山寺本', 'R823-Ko11ウ']) {
      const results = filterStagesByQuery(planned, query)
      expect(results.flatMap(stage => stage.works)).toContainEqual(work)
    }
    expect(filterStagesByStatus(STAGES, 'open').flatMap(stage => stage.works).filter(w => w.title === '原本玉篇殘卷')).toHaveLength(0)

    const merged = mergeSubmissions(STAGES, [
      {
        id: 'ndl-1087734-info-pid',
        stage: 'dictionaries',
        title: '原本玉篇殘卷',
        edition: '玉篇. 第27巻',
        holder: '国立国会図書館',
        source_url: 'https://dl.ndl.go.jp/info:ndljp/pid/1087734',
        status: 'planned',
      },
      {
        id: 'ndl-1087734-www-pid',
        stage: 'dictionaries',
        title: '原本玉篇殘卷',
        edition: '得能良介翻刻本',
        holder: '国立国会図書館',
        source_url: 'https://www.dl.ndl.go.jp/pid/1087734',
        status: 'planned',
      },
      {
        id: 'ndl-1087734-iiif-only',
        stage: 'dictionaries',
        title: '原本玉篇殘卷',
        edition: '玉篇零本高山寺本',
        holder: '国立国会図書館',
        manifest_url: 'https://dl.ndl.go.jp/api/iiif/1087734/manifest.json',
        status: 'planned',
      },
    ])
    const mergedWork = merged.find(stage => stage.key === 'dictionaries').works.find(w => w.title === '原本玉篇殘卷')
    expect(mergedWork.editions).toHaveLength(work.editions.length)
  })

  test('records kangxi-zidian-nlk2 as the 文久三年 (1863) Japanese reprint', () => {
    const dictionaries = STAGES.find(s => s.key === 'dictionaries').works
    const kangxi = dictionaries.find(w => w.title === '康熙字典')
    const nlk2 = kangxi.editions.find(e => e.source === 'kangxi-zidian-nlk2')
    expect(nlk2).toMatchObject({
      edition: '文久三年（1863）和刻本（三十九冊，上欄附篆文）',
      holder: '국립중앙도서관',
      status: 'published',
    })
    expect(nlk2.edition).not.toContain('清刻本')
    expect(nlk2.brief).toContain('1863')
    expect(nlk2.brief).toContain('考槃莊')
    expect(nlk2.sources).toContain('#2314 (Syzygy, 2026-12-15)')

    const filtered = filterStagesByQuery(STAGES, '文久')
    const match = filtered.flatMap(s => s.works).find(w => w.title === '康熙字典')
    expect(match).toBeDefined()
    expect(match.editions.some(e => e.source === 'kangxi-zidian-nlk2')).toBe(true)
  })

  test('records the NPM 玉篇 upload reference and credit (#2907)', () => {
    const yupian = STAGES.find(s => s.key === 'dictionaries').works.find(w => w.title === '大廣益會玉篇')
    const npm = yupian.editions.find(e => e.edition.includes('故善012346-012353'))
    expect(npm).toMatchObject({
      holder: '國立故宮博物院',
      credit: 'allen',
      status: 'underway',
    })
    expect(npm.sources).toContain('#2907 (allen, 2026-12-20)')
    expect(npm.sources).toContain('Reference ID: 00fbea1d-a383-459d-b119-397bbb4072bc-大广益会玉篇 明司礼监刊本 故善012346-012353.zip')
    expect(npm.href).toContain('rarebooks-maps.npm.edu.tw')
  })

  test('links NAJ records for 大廣益會玉篇 宋刊本（殘本）, 改正増補新撰字林玉篇, and 広益字林大成 (#2330)', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const yupian = dicts.find(w => w.title === '大廣益會玉篇')
    const songFrag = yupian.editions.find(e => e.edition === '宋刊本（殘本）')
    expect(songFrag).toMatchObject({
      holder: '国立公文書館（内閣文庫）',
      href: 'https://www.digital.archives.go.jp/file/3003219',
      iiif: 'https://www.digital.archives.go.jp/api/iiif/3218419/manifest.json',
      pageCount: 176,
    })
    const merged = mergeSubmissions(STAGES, [{
      id: '610ee604-2d19-408a-b48a-389d820e1f99',
      manifest_url: 'https://www.digital.archives.go.jp/api/iiif/3218419/manifest.json',
      canonical_url: 'https://www.digital.archives.go.jp/api/iiif/3218419/manifest.json',
      source_url: 'https://www.digital.archives.go.jp/file/3003219',
      title: '大廣益會玉篇',
      edition: '宋刊本（殘本）',
      holder: '国立公文書館（内閣文庫）',
      stage: 'dictionaries',
      status: 'planned',
    }], null)
    const mergedYupian = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '大廣益會玉篇')
    expect(mergedYupian.editions.filter(e => e.edition === '宋刊本（殘本）')).toHaveLength(1)

    expect(dicts.find(w => w.title === '改正増補新撰字林玉篇').editions[0].href)
      .toBe('https://www.digital.archives.go.jp/file/1236681')
    expect(dicts.find(w => w.title === '広益字林大成').editions[0]).toMatchObject({
      href: 'https://www.digital.archives.go.jp/file/1236685',
      iiif: 'https://www.digital.archives.go.jp/api/iiif/5237108/manifest.json',
      pageCount: 560,
    })
    expect(dicts.find(w => w.title === '四声音訓明治字林玉篇大成').editions[0]).toMatchObject({
      href: 'https://www.digital.archives.go.jp/file/1236682',
      iiif: 'https://www.digital.archives.go.jp/api/iiif/1236682/manifest.json',
      pageCount: 520,
    })
    expect(dicts.find(w => w.title === '切韻').editions.find(e => e.edition === 'S.2071（切三）')).toMatchObject({
      href: 'https://idp.bl.uk/collection/7F4760132FFA4017ABBD62A5572DBDAF/',
      iiif: 'https://data.idp.bl.uk/iiif/3/manifest/7F4760132FFA4017ABBD62A5572DBDAF',
    })
    expect(dicts.find(w => w.title === '刊謬補缺切韻').editions.find(e => e.edition === 'P.2011（王一）')).toMatchObject({
      href: 'https://gallica.bnf.fr/ark:/12148/btv1b8300232g',
      iiif: 'https://gallica.bnf.fr/iiif/ark:/12148/btv1b8300232g/manifest.json',
    })
    expect(dicts.find(w => w.title === '廣韻').editions.find(e => e.edition.includes('國圖藏11277'))).toMatchObject({
      href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011109&type=ziyuan',
      volumes: '3冊',
    })
    expect(dicts.find(w => w.title === '全補切義玉篇廣韻').editions[0]).toMatchObject({
      href: 'https://guji.nlc.cn/resource/resourceDetail?id=1002618&type=ziyuan',
      volumes: '4冊',
    })
  })

  test('說文通詁 names its author and its manuscript in the Shanghai Library', () => {
    const work = STAGES.flatMap(s => s.works).find(w => w.title === '說文通詁')
    expect(work.by).toBe('杜肇綸')
    expect(work.editions).toHaveLength(1)
    expect(work.editions[0]).toMatchObject({ year: '1949/1958', holder: '上海圖書館', volumes: '4冊', pageCount: 346, status: 'planned' })
    expect(decodeURIComponent(work.editions[0].href)).toBe('https://commons.wikimedia.org/wiki/File:Shanghai_說文通詁十四卷.pdf')
  })

  test('書學正韻 names the Nanjing Library copy as the base, with two copies for its gaps (#2339)', () => {
    const work = STAGES.find(s => s.key === 'dictionaries').works.find(w => w.title === '書學正韻')
    expect(work.editions[0]).toMatchObject({
      holder: '南京圖書館',
      href: 'https://guji.nlc.cn/resource/resourceDetail?id=1401372&type=ziyuan',
      volumes: '16冊',
      status: 'planned',
    })
    expect(work.editions[0].brief).toContain('擬作裁切底本')
    expect(work.editions[1]).toMatchObject({ holder: '静嘉堂文庫', volumes: '36冊', pageCount: 1741 })
    expect(work.editions[2]).toMatchObject({
      href: 'https://commons.wikimedia.org/wiki/File:ZHSY000538_%E6%9B%B8%E5%AD%B8%E6%AD%A3%E9%9F%BB_%E4%BA%8C%E5%8D%81%E5%9B%9B%E5%86%8A_%E5%85%83%E6%A5%8A%E6%A1%93%E6%92%B0_%E5%85%83%E5%88%BB%E6%98%8E%E4%BF%AE%E6%9C%AC.pdf',
      volumes: '24冊',
      status: 'planned',
    })

    const fangyan = STAGES.find(s => s.key === 'glossaries').works.find(w => w.title === '方言')
    expect(fangyan.editions[0]).toMatchObject({
      href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011202&type=ziyuan',
      volumes: '2冊',
      status: 'underway',
    })
    expect(fangyan.editions[0].brief).toContain('00343')
  })

  test('奇字韻 NLC 1002486 and 書譜 太清樓本 (故宮 234584) are listed (#2346)', () => {
    const qiziyun = STAGES.find(s => s.key === 'dictionaries').works.find(w => w.title === '奇字韻')
    expect(qiziyun.editions[0]).toMatchObject({
      holder: '中國國家圖書館',
      href: 'https://guji.nlc.cn/resource/resourceDetail?id=1002486&type=ziyuan',
      volumes: '2冊',
      status: 'planned',
    })
    expect(qiziyun.editions[0].edition).toContain('75603')

    const shupu = STAGES.find(s => s.key === 'calligraphy').works.find(w => w.title === '書譜')
    const taiqinglou = shupu.editions.find(e => e.href === 'https://www.dpm.org.cn/collection/impres/234584.html')
    expect(taiqinglou).toMatchObject({
      holder: '故宮博物院',
      credit: 'Syzygy',
      status: 'planned',
    })
    expect(taiqinglou.edition).toContain('太清樓本')
  })

  test('normalizes National Archives of JAPAN submission holders to 国立公文書館（内閣文庫）', () => {
    const merged = mergeSubmissions(STAGES, [
      {
        id: '0951f35f-01d3-480b-9de7-538b7d7d8af4',
        title: '字彙數求聲',
        edition: '清康熙刊本（内閣文庫藏昌平坂學問所舊藏，請求番號 278-0259，4冊）',
        holder: 'National Archives of JAPAN',
        source_url: 'https://www.digital.archives.go.jp/file/1070696',
        manifest_url: 'https://www.digital.archives.go.jp/api/iiif/4034406/manifest.json',
        stage: 'dictionaries',
        status: 'planned',
      },
      {
        id: '9f6c1c7a-b9ad-4bf9-bf5d-5bc7c6b5a6d2',
        title: '諧聲品字箋',
        edition: '清刊本（内閣文庫藏昌平坂學問所舊藏，請求番號 278-0263，10冊）',
        holder: 'National Archives of JAPAN',
        source_url: 'https://www.digital.archives.go.jp/file/1071644',
        manifest_url: 'https://www.digital.archives.go.jp/api/iiif/4034576/manifest.json',
        stage: 'dictionaries',
        status: 'planned',
      },
    ], null)
    const dicts = merged.find(s => s.key === 'dictionaries').works
    expect(dicts.find(w => w.title === '字彙數求聲').editions[0].holder).toBe('国立公文書館（内閣文庫）')
    expect(dicts.find(w => w.title === '諧聲品字箋').editions[0].holder).toBe('国立公文書館（内閣文庫）')
  })

  test('includes landmark East Asian dictionaries, Kaicheng Stone Classics, #2206, #2363, and #2231', () => {
    const xiaoxue = STAGES.filter(s => ['dictionaries', 'glossaries', 'vulgarForms'].includes(s.key)).flatMap(s => s.works)
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const classics = STAGES.find(s => s.key === 'classics').works
    const calligraphy = STAGES.find(s => s.key === 'calligraphy').works
    for (const title of [
      '和名類聚抄',
      '異体字弁',
      '復古編',
      '字鑑',
      '漢隸字源',
      '隸辨',
      '訓蒙字會',
      '三韻聲彙',
      '指南玉音解義',
      'Dictionarium Anamitico-Latinum',
    ]) {
      const work = xiaoxue.find(w => w.title === title)
      expect(work, `missing ${title}`).toBeTruthy()
      expect(work.editions.length).toBeGreaterThan(0)
      expect(work.editions.every(e => e.href && e.status === 'planned')).toBe(true)
    }
    // #2206 東國正韻 (NLK 國寶第142號, uploaded by 玄晖allen)
    const dongguk = dicts.find(w => w.title === '東國正韻')
    expect(dongguk.editions[0]).toMatchObject({ holder: '국립중앙도서관', credit: 'allen', status: 'planned' })
    expect(dongguk.editions[0].edition).toContain('國寶第142號')
    // #2363 & #2371 書譜 停雲館帖本 (故宮 + 東京大学附属図書館 IIIF)
    const shupu = calligraphy.find(w => w.title === '書譜')
    const tingyun = shupu.editions.find(e => e.edition.includes('停雲館帖本') && e.holder === '故宮博物院')
    expect(tingyun).toMatchObject({ holder: '故宮博物院', credit: 'Syzygy', status: 'planned' })
    const todai = shupu.editions.find(e => e.edition.includes('A006100-03'))
    expect(todai).toMatchObject({
      holder: '東京大学附属図書館',
      href: 'https://da.dl.itc.u-tokyo.ac.jp/portal/assets/0a6affac-a19f-40ed-b0c8-9aa4fb18a800',
      iiif: 'https://da.dl.itc.u-tokyo.ac.jp/portal/repo/iiif/0a6affac-a19f-40ed-b0c8-9aa4fb18a800/manifest',
      credit: 'Syzygy',
      status: 'planned',
    })
    // #2231 字鏡（世尊寺本） + 23 confirmed works credited to 千千结
    const jikyo = dicts.find(w => w.title === '字鏡（世尊寺本）')
    expect(jikyo.editions[0].href).toBe('https://dl.ndl.go.jp/pid/8799776')
    expect(jikyo.editions[0].aliases).toContain('https://dl.ndl.go.jp/pid/8799777')
    for (const title of ['爾雅義疏', '方言箋疏', '說文解字義證', '博雅音', '正名要錄', '音訓篇立', '班馬字類', '字通', '韻補', '古今韻會舉要小補', '六書統溯源', '難字直音', '韻略易通']) {
      const w = xiaoxue.find(x => x.title === title)
      expect(w, `missing #2231 ${title}`).toBeTruthy()
      expect(w.credit).toBe('千千结')
    }
    expect(dicts.find(w => w.title === '韻略易通').editions[0].href).toBe('https://www.loc.gov/item/2014514473/')
    // 和名類聚抄 4 NDL witnesses from 玄晖allen
    const wamyo = dicts.find(w => w.title === '和名類聚抄')
    for (const pid of ['2605380', '2605646', '2606770', '2605230']) {
      expect(wamyo.editions.some(e => e.href === `https://dl.ndl.go.jp/pid/${pid}`)).toBe(true)
    }
    // #2365 Kyoto University full rubbings on 開成石經, 孝經, 五經文字, 九經字樣
    const kaicheng = classics.find(w => w.title === '開成石經')
    expect(kaicheng).toBeTruthy()
    expect(kaicheng.editions[0].holder).toBe('京都大学人文科学研究所')
    expect(kaicheng.editions[1].holder).toBe('國立故宮博物院')
    const xiaojing = classics.find(w => w.title === '孝經')
    expect(xiaojing.editions[0].href).toContain('tou1549a.html')
    expect(dicts.find(w => w.title === '五經文字').editions.some(e => e.href?.includes('tou1544a.html'))).toBe(true)
    expect(dicts.find(w => w.title === '九經字樣').editions.some(e => e.href?.includes('tou1544a.html'))).toBe(true)
  })

  test('covers #2316 原本玉篇續四庫本, #2315 handwritten documents, #2288 Yuansha ref, and 6 verified Commons scans', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const misc = STAGES.find(s => s.key === 'miscellanies').works
    const yuanben = dicts.find(w => w.title === '原本玉篇殘卷')
    expect(yuanben.editions.some(e => e.edition.includes('續修四庫全書本') && e.sources?.some(s => s.includes('c5d7ab32-7fd8-441f-b1b8-03c88acf92b6')))).toBe(true)
    const yupian = dicts.find(w => w.title === '大廣益會玉篇')
    expect(yupian.editions.find(e => e.source === 'yupian-yuan').sources?.some(s => s.includes('e25fb6c1-60d8-4999-be5d-a472c7489994'))).toBe(true)
    const handwritten = misc.find(w => w.title === '明清試卷')
    expect(handwritten).toBeTruthy()
    expect(handwritten.credit).toBe('Syzygy')
    const xiaoxue = STAGES.filter(s => ['dictionaries', 'glossaries'].includes(s.key)).flatMap(s => s.works)
    for (const title of ['古今韻會舉要小補', '爾雅義疏', '廣雅疏證', '說文通訓定聲', '說文解字義證', '班馬字類']) {
      const w = xiaoxue.find(x => x.title === title)
      expect(w.editions.length, `expected linked edition for ${title}`).toBeGreaterThan(0)
      expect(w.editions[0].href).toContain('commons.wikimedia.org')
    }
  })

  test('switches 龍龕手鏡, 集韻, 古今韻會舉要 to NLC 古籍平台 (#2271) and updates 韻海全書, 字學集要, 元聲韻學大成 (#2391, #2392)', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    expect(dicts.find(w => w.title === '龍龕手鏡').editions.find(e => e.source === 'longkan-song').href).toBe('https://guji.nlc.cn/resource/resourceDetail?id=1011206&type=ziyuan')
    expect(dicts.find(w => w.title === '集韻').editions.find(e => e.source === 'jiyun-song').href).toBe('https://guji.nlc.cn/resource/resourceDetail?id=1011216&type=ziyuan')
    expect(dicts.find(w => w.title === '古今韻會舉要').editions.find(e => e.source === 'yunhui-zhsy').href).toBe('https://guji.nlc.cn/resource/resourceDetail?id=1011219&type=ziyuan')
    const yunhai = dicts.find(w => w.title === '鐫玉堂釐正竜頭字林備攷韻海全書')
    expect(yunhai.editions[0].edition).toBe('明刊本')
    expect(yunhai.editions[0].href).toBe('https://www.digital.archives.go.jp/file/1071465')
    expect(yunhai.editions[0].brief).toContain('278-0210')
    const zixue = dicts.find(w => w.title === '字學集要')
    expect(zixue.editions[0]).toMatchObject({ edition: '明萬曆刊本', href: 'https://www.digital.archives.go.jp/file/1070354', pageCount: 383 })
    const yuansheng = dicts.find(w => w.title === '元聲韻學大成')
    expect(yuansheng.editions[0]).toMatchObject({ edition: '明萬曆刊本', href: 'https://www.digital.archives.go.jp/file/1071829', pageCount: 416 })
    const histories = STAGES.find(s => s.key === 'histories').works
    const zizhi = STAGES.find(s => s.key === 'annals').works.find(w => w.title === '資治通鑑殘稿')
    expect(zizhi).toBeTruthy()
    expect(zizhi.editions[0]).toMatchObject({ edition: '北宋司馬光手稿本', holder: '中國國家圖書館', credit: 'Syzygy', status: 'planned' })
    const zhengming = STAGES.find(s => s.key === 'vulgarForms').works.find(w => w.title === '正名要錄')
    expect(zhengming.editions[0]).toMatchObject({ holder: 'British Library', iiif: 'https://data.idp.bl.uk/iiif/3/manifest/835AF4522AE74C76B4D302750FB55298', pageCount: 72 })
    const misc = STAGES.find(s => s.key === 'miscellanies').works
    const neigedaku = misc.find(w => w.title === '內閣大庫奏檔')
    expect(neigedaku.editions[0]).toMatchObject({ edition: '清寫本（第1冊）', holder: '中國國家圖書館', pageCount: 4 })
    const liuyi = misc.find(w => w.title === '六藝之一錄')
    expect(liuyi.editions[0].href).toContain('SSID-12326985')
    expect(STAGES.find(s => s.key === 'classics').works.some(w => w.title === '春秋地名考略')).toBe(true)
    expect(STAGES.find(s => s.key === 'otherHistories').works.some(w => w.title === '古史')).toBe(true)
    expect(misc.some(w => w.title === '揚子法言')).toBe(true)
    expect(STAGES.find(s => s.key === 'anthologies').works.some(w => w.title === '漢魏六朝一百三家集')).toBe(true)
    const calligraphy = STAGES.find(s => s.key === 'calligraphy').works
    for (const title of ['本願寺本三十六人家集', '西狹頌', '喪亂帖', '龍門二十品', '古詩四帖', '顏勤禮碑', '神策軍碑', '韭花帖', '洛神賦卷']) {
      const w = calligraphy.find(x => x.title === title)
      expect(w.editions.length, `expected linked edition for ${title}`).toBeGreaterThan(0)
      expect(w.editions[0].href).toBeTruthy()
    }
    const zhenggu = dicts.find(w => w.title === '新鍥玉堂補訂海篇正鵠')
    expect(zhenggu).toBeTruthy()
    expect(zhenggu.editions[0]).toMatchObject({ edition: '明萬曆元年濬發堂余祥我刊本', holder: '国立国会図書館', href: 'https://dl.ndl.go.jp/pid/14902584', credit: 'allen', status: 'planned' })
    expect(zhenggu.editions[0].links).toHaveLength(10)
    const xizhao = dicts.find(w => w.title === '新刻黃石齋先生彙輯辯疑正韻海篇犀炤')
    expect(xizhao.editions[0]).toMatchObject({ edition: '明崇禎十七年序鄭尚玄刊本', holder: '国立国会図書館', href: 'https://dl.ndl.go.jp/pid/14902593', credit: 'allen', status: 'planned' })
    expect(xizhao.editions[0].links).toHaveLength(2)
    const yunbu = dicts.find(w => w.title === '韻補')
    expect(yunbu.editions[0]).toMatchObject({ edition: '宋刻本', holder: '中國國家圖書館', href: 'http://read.nlc.cn/allSearch/searchDetail?searchType=10024&showType=1&indexName=data_892&fid=0117', status: 'planned' })
    const zixuezhengben = dicts.find(w => w.title === '字學正本')
    expect(zixuezhengben.editions[0]).toMatchObject({ holder: '北京大學圖書館', credit: '千千结', status: 'planned' })
    expect(zixuezhengben.editions[0].href).toContain('CADAL02046438')
    const zixuesanzheng = dicts.find(w => w.title === '字學三正')
    expect(zixuesanzheng).toMatchObject({ by: '郭一經', volumes: '4卷', credit: 'Syzygy' })
    expect(zixuesanzheng.editions[0]).toMatchObject({ edition: '明萬曆二十九年（1601）山東曹縣公署刊本', holder: '國家圖書館（臺北）', volumes: '8冊', pageCount: 386, status: 'planned' })
    expect(zixuesanzheng.editions[0].href).toContain('NCL-01202')
    expect(zixuesanzheng.editions[1]).toMatchObject({ edition: '明萬曆刻本', holder: '中國國家圖書館', volumes: '4冊', status: 'planned' })
    const handwritten = misc.find(w => w.title === '明清試卷')
    expect(handwritten.editions.length).toBeGreaterThanOrEqual(7)
    expect(handwritten.editions[0]).toMatchObject({ edition: '明翁正春殿試卷', holder: '上海圖書館', pageCount: 13 })
    expect(handwritten.editions.find(e => e.edition === '清道光十五年殿試卷')).toMatchObject({ holder: '早稲田大学図書館', pageCount: 17 })
    expect(dicts.find(w => w.title === '字學指南').editions[0].href).toContain('CADAL02046193')
    expect(dicts.find(w => w.title === '音聲紀元').editions[0]).toMatchObject({ holder: '國家圖書館（臺北）', pageCount: 158 })
    expect(STAGES.find(s => s.key === 'glossaries').works.find(w => w.title === '經籍纂詁')).toMatchObject({ by: '阮元', volumes: '106卷', credit: '千千结' })
    expect(STAGES.find(s => s.key === 'medicine').works.find(w => w.title === '本草綱目')).toMatchObject({ by: '李時珍', volumes: '52卷', credit: '千千结' })
    expect(misc.find(w => w.title === '群芳譜')).toMatchObject({ by: '王象晉', volumes: '30卷', credit: '千千结' })
    expect(misc.find(w => w.title === '廣群芳譜')).toMatchObject({ by: '汪灝等', volumes: '100卷', credit: '千千结' })
    const yinyunchanwei = dicts.find(w => w.title === '音韻闡微')
    expect(yinyunchanwei).toMatchObject({ by: '李光地', credit: 'allen' })
    expect(yinyunchanwei.editions[0]).toMatchObject({ edition: '清雍正間武英殿刻本', holder: '中國國家圖書館', href: 'https://guji.nlc.cn/resource/resourceDetail?id=1002531&type=ziyuan', volumes: '10冊', status: 'planned' })
    const ucla = handwritten.editions.find(e => e.edition === '清順治六年蕭世蕡殿試卷')
    expect(ucla).toMatchObject({ holder: 'UCLA Library', iiif: 'https://iiif.library.ucla.edu/ark%3A%2F21198%2Fzz0019p79f/manifest', pageCount: 4, credit: '小隹', status: 'planned' })
    const sgzNanjian = histories.find(w => w.title === '三國志').editions.find(e => e.edition.includes('南監本'))
    expect(sgzNanjian).toMatchObject({ holder: 'Harvard-Yenching Library', status: 'planned' })
    expect(sgzNanjian.href).toContain('Harvard_drs_18213008')
    expect(liuyi.editions).toHaveLength(2)
    expect(liuyi.editions[1]).toMatchObject({ edition: '清抄本', holder: '上海圖書館', pageCount: 85 })
    const mergedLiuyi = mergeSubmissions(STAGES, [{
      id: '8da6ab52-1c14-498b-8c94-0a9dadf78b8f',
      title: '六藝之一錄',
      edition: '清抄本（四百六卷續編十四卷，GJ2305437）',
      holder: '上海圖書館',
      source_url: 'https://commons.wikimedia.org/wiki/File:Shanghai_%E5%85%AD%E8%97%9D%E4%B9%8B%E4%B8%80%E9%8C%84%E5%9B%9B%E7%99%BE%E5%85%AD%E5%8D%B7%E7%BA%8C%E7%B7%A8%E5%8D%81%E5%9B%9B%E5%8D%B7.pdf',
      manifest_url: 'https://commons.wikimedia.org/wiki/File:Shanghai_%E5%85%AD%E8%97%9D%E4%B9%8B%E4%B8%80%E9%8C%84%E5%9B%9B%E7%99%BE%E5%85%AD%E5%8D%B7%E7%BA%8C%E7%B7%A8%E5%8D%81%E5%9B%9B%E5%8D%B7.pdf',
      stage: 'calligraphy',
      status: 'planned',
    }], null)
    expect(mergedLiuyi.flatMap(s => s.works).filter(w => w.title === '六藝之一錄')).toHaveLength(1)
    const mergedLiuyiNewEd = mergeSubmissions(STAGES, [{
      id: 'liuyi-cross-stage-new-ed',
      title: '六藝之一錄',
      edition: '清刻本（跨類別補錄測試）',
      holder: 'Test Library',
      source_url: 'https://example.org/liuyi-new-ed',
      manifest_url: 'https://example.org/liuyi-new-ed',
      stage: 'calligraphy',
      status: 'planned',
    }], null)
    const liuyiWorks = mergedLiuyiNewEd.flatMap(s => s.works).filter(w => w.title === '六藝之一錄')
    expect(liuyiWorks).toHaveLength(1)
    expect(liuyiWorks[0].editions.some(e => e.edition === '清刻本（跨類別補錄測試）')).toBe(true)
    const kangxi = dicts.find(w => w.title === '康熙字典')
    expect(kangxi.editions.some(e => e.edition.includes('安永本'))).toBe(true)
    expect(kangxi.editions.some(e => e.edition.includes('渡部溫本'))).toBe(true)
    expect(dicts.find(w => w.title === '字典考證')).toMatchObject({ by: '王引之', credit: '千千结' })
    expect(dicts.find(w => w.title === '康熙字典考異正誤')).toMatchObject({ by: '渡部溫', lang: 'ja', credit: '千千结' })
    expect(dicts.find(w => w.title === '康熙字典音讀訂誤')).toMatchObject({ by: '王力', credit: '千千结' })
    const wamyo = dicts.find(w => w.title === '和名類聚抄')
    expect(wamyo.editions.find(e => e.href === 'https://kokusho.nijl.ac.jp/biblio/100390164/1?ln=ja')).toMatchObject({ holder: '神戸大学附属図書館', pageCount: 451, credit: 'allen', status: 'planned' })
    expect(wamyo.editions.find(e => e.href === 'https://kokusho.nijl.ac.jp/biblio/100302154/1?ln=ja')).toMatchObject({ holder: '広島大学図書館', pageCount: 444, credit: 'allen', status: 'planned' })
    for (const title of ['抱朴子', '博物志', '夢溪筆談', '北夢瑣言', '草木子', '吹劍錄']) {
      expect(misc.find(w => w.title === title).editions.length).toBeGreaterThan(0)
    }
    const shanhai = misc.find(w => w.title === '山海經')
    expect(shanhai.editions[0]).toMatchObject({ edition: '宋淳熙七年（1180）池陽郡齋刻本', holder: '中國國家圖書館', href: 'https://guji.nlc.cn/resource/resourceDetail?id=1&type=ziyuan', credit: 'allen', status: 'planned' })
    // 史部地理類 and 史部政書類 (#2727).
    expect(STAGES.find(s => s.key === 'geography').works.find(w => w.title === '水經注')).toMatchObject({ by: '酈道元', credit: '千千结' })
    expect(STAGES.find(s => s.key === 'institutions').works.find(w => w.title === '文獻通考')).toMatchObject({ by: '馬端臨', credit: '千千结' })
    expect(histories.some(w => ['水經注', '通典', '文獻通考'].includes(w.title))).toBe(false)
    expect(STAGES.find(s => s.key === 'criticism').works.find(w => w.title === '觀林詩話')).toMatchObject({ by: '吳聿', credit: '千千结' })
    expect(STAGES.find(s => s.key === 'criticism').works.find(w => w.title === '隨園詩話')).toMatchObject({ by: '袁枚', credit: '千千结' })
    for (const s of STAGES) {
      if (s.key === 'calligraphy' || s.key === 'corpora') continue
      for (const w of s.works) {
        if (w.title === '全補切義玉篇廣韻') continue
        expect(w.desc, `missing desc for ${w.title}`).toBeTruthy()
      }
    }
  })

  test('mergeSubmissions applies live roadmap_overrides (rename work, edit desc/edition, delete, merge_work)', () => {
    const merged = mergeSubmissions(STAGES, [], null, [
      {
        id: 'ov-1',
        target_type: 'work',
        work_title: '三國志',
        edition_match: '',
        op: 'patch',
        patch: { title: '三國志（改名測試）', desc: '更新後簡介' },
      },
      {
        id: 'ov-2',
        target_type: 'edition',
        work_title: '三國志（改名測試）',
        edition_match: '南監本',
        op: 'patch',
        patch: { edition: '明南京國子監本（已改）', holder: 'Harvard-Yenching Library' },
      },
    ])
    const allWorks = merged.flatMap(s => s.works)
    expect(allWorks.find(w => w.title === '三國志')).toBeUndefined()
    const renamed = allWorks.find(w => w.title === '三國志（改名測試）')
    expect(renamed).toBeTruthy()
    expect(renamed.desc).toBe('更新後簡介')
    expect(renamed.editions.some(e => e.edition === '明南京國子監本（已改）')).toBe(true)
  })

  test('a work is found by its other titles, which an override replaces, clears, or carries into a merge', () => {
    const stages = [{ key: 'dictionaries', works: [
      { title: '甲書', aliases: ['甲書舊題'], editions: [] },
      { title: '乙書', editions: [] },
    ] }]
    const work = (target, op, patch) => ({ target_type: 'work', work_title: target, edition_match: '', op, patch })
    const found = (overrides, query) => filterStagesByQuery(mergeSubmissions(stages, [], null, overrides), query)
      .flatMap(s => s.works).map(w => w.title)
    expect(found([], '甲书旧题')).toEqual(['甲書'])
    expect(found([work('甲書', 'patch', { aliases: ['甲書提要'] })], '甲書提要')).toEqual(['甲書'])
    expect(found([work('甲書', 'patch', { aliases: ['甲書提要'] })], '舊題')).toEqual([])
    expect(found([work('甲書', 'patch', { aliases: [] })], '舊題')).toEqual([])
    expect(found([work('甲書', 'patch', { desc: '簡介' })], '舊題')).toEqual(['甲書'])
    expect(found([work('甲書', 'merge_work', { merge_into: '乙書' })], '舊題')).toEqual(['乙書'])
    expect(found([work('丙書', 'add_work', { stage: 'dictionaries', aliases: ['丙書別題'] })], '別題')).toEqual(['丙書'])
    const [renamed] = mergeSubmissions(stages, [], null, [work('甲書', 'patch', { title: '甲書舊題' })])[0].works
    expect(renamed).toMatchObject({ title: '甲書舊題' })
    expect(renamed).not.toHaveProperty('aliases')
    const submitted = { id: 's', title: '丁書', stage: 'dictionaries', manifest_url: 'https://a.example/manifest.json', status: 'planned' }
    const proposed = mergeSubmissions(stages, [submitted], null, [work('丁書', 'patch', { aliases: ['丁書別題'] })])
    expect(filterStagesByQuery(proposed, '丁書別題')[0].works[0].title).toBe('丁書')
    expect(stages[0].works[0].aliases).toEqual(['甲書舊題'])
  })

  test('graduates live-only D1 submissions, links 6 Commons scans, and adds IRG WS2024 + Nom OCR Dataset', () => {
    const byStage = key => STAGES.find(s => s.key === key).works
    const dicts = byStage('dictionaries')
    const corpora = byStage('corpora')
    const calli = byStage('calligraphy')
    const colls = byStage('collections')
    const misc = byStage('miscellanies')
    const classics = byStage('classics')
    const histories = byStage('histories')

    // 6 newly linked Wikimedia Commons scans
    expect(byStage('glossaries').find(w => w.title === '經籍纂詁').editions[0]).toMatchObject({ year: '1812', href: 'https://guji.nlc.cn/resource/resourceDetail?id=1003376&type=ziyuan' })
    expect(byStage('vulgarForms').find(w => w.title === '經典文字辨證書').editions[0]).toMatchObject({ holder: '上海圖書館', pageCount: 102 })
    expect(byStage('vulgarForms').find(w => w.title === '金石文字辨異').editions[0].href).toContain('%E9%87%91%E7%9F%B3%E6%96%87%E5%AD%97%E8%BE%A8%E7%95%B0')
    expect(dicts.find(w => w.title === '六書音韻表').editions[0].links).toHaveLength(2)
    expect(dicts.find(w => w.title === '字典考證').editions[0].href).toContain('CADAL02040855')
    expect(STAGES.find(s => s.key === 'agriculture').works.find(w => w.title === '農政全書').editions[0].href).toContain('CADAL01021326')

    // 10 graduated works
    expect(byStage('glossaries').find(w => w.title === '通俗編')).toMatchObject({ by: '翟灝', credit: 'Syzygy' })
    expect(calli.find(w => w.title === '王勃集巻第二十九残巻').editions[0].iiif).toBe('https://emuseum.nich.go.jp/iiifapi/100857001/manifest.json')
    expect(colls.find(w => w.title === '長沙馬王堆漢墓簡帛集成').editions[0].links).toHaveLength(2)
    expect(byStage('anthologies').find(w => w.title === '楚辭章句')).toMatchObject({ by: '王逸注', credit: 'Syzygy' })
    expect(misc.find(w => w.title === '越縵堂日記')).toMatchObject({ by: '李慈銘', credit: 'Syzygy' })
    expect(misc.find(w => w.title === '莊子注')).toMatchObject({ by: '郭象注', credit: 'Syzygy' })
    expect(misc.find(w => w.title === '南京條約').editions[0]).toMatchObject({ holder: '國立故宮博物院', pageCount: 43 })
    expect(misc.find(w => w.title === '中日講和條約（馬關條約）').editions[0].links).toHaveLength(2)
    expect(classics.find(w => w.title === '毛詩講義')).toMatchObject({ by: '林岊', credit: 'Syzygy' })
    expect(histories.find(w => w.title === '舊五代史')).toMatchObject({ by: '薛居正等', credit: 'Syzygy' })

    // Deduplication check against live IIIF submission for 王勃集巻第二十九残巻
    const merged = mergeSubmissions(STAGES, [{
      id: 'sub-wangbo',
      title: '王勃集巻第二十九残巻',
      edition: '唐時代・7～8世紀 紙本墨書',
      holder: '東京国立博物館',
      manifest_url: 'https://emuseum.nich.go.jp/iiifapi/100857001/manifest.json',
      stage: 'calligraphy',
      status: 'planned',
    }])
    expect(merged.find(s => s.key === 'calligraphy').works.filter(w => w.title === '王勃集巻第二十九残巻')).toHaveLength(1)
    expect(merged.find(s => s.key === 'calligraphy').works.find(w => w.title === '王勃集巻第二十九残巻').editions).toHaveLength(1)

    // 2 new corpora entries
    expect(corpora.find(w => w.title === 'IRG Working Set 2024').editions[0]).toMatchObject({ source: 'irg-ws2024', status: 'published' })
    expect(corpora.find(w => w.title === 'Nom OCR Dataset').editions[0]).toMatchObject({ source: 'nom-ocr-data', status: 'published' })

    // #2479, #2480, #2300, #2447
    expect(dicts.find(w => w.title === '集韻考正').editions[0]).toMatchObject({ edition: '清光緒五年刊本（十卷）', credit: '千千结', status: 'planned' })
    expect(dicts.find(w => w.title === '同文千字文').editions[0]).toMatchObject({ holder: '国立国会図書館', credit: 'Syzygy', status: 'planned' })
    expect(calli.find(w => w.title === '篆書千字文殘卷').editions[0]).toMatchObject({ holder: '黑龍江省博物館', credit: 'Syzygy', status: 'planned' })
    expect(dicts.find(w => w.title === '古文四聲韻').editions.find(e => e.edition === '集古文韻（殘卷）')).toMatchObject({ credit: 'allen', status: 'planned' })
    expect(corpora.find(w => w.title === 'Unicode IVD (Ideographic Variation Database)').editions[0]).toMatchObject({ holder: 'Unicode Consortium', credit: '渚', status: 'planned' })
    expect(dicts.find(w => w.title === '新鍥玉堂補訂海篇正鵠').editions[0].brief).toBe('請求記号181-323。')

    // #2486: all static credits use 'allen' (never '玄晖allen'), and live submissions hydrate aliases
    for (const s of STAGES) {
      for (const w of s.works) {
        expect(w.credit).not.toBe('玄晖allen')
        for (const e of w.editions) expect(e.credit).not.toBe('玄晖allen')
      }
    }
    const hydratedLive = mergeSubmissions(STAGES, [{
      id: 'sub-allen-alias',
      title: '測試古籍條目',
      edition: '測試刊本',
      holder: '測試館藏',
      manifest_url: 'https://example.org/test-allen-alias',
      stage: 'dictionaries',
      status: 'planned',
      credit: { name: '玄晖allen', image: null },
    }], { '玄晖allen': { user: 'u-allen', name: 'allen', image: null } })
    const liveWork = hydratedLive.find(s => s.key === 'dictionaries').works.find(w => w.title === '測試古籍條目')
    expect(liveWork.credit).toBe('allen')
    expect(liveWork.creditUser).toBe('u-allen')
    expect(liveWork.editions[0].credit).toBe('allen')

    // 丹鉛總錄 (Syzygy, 2026-12-16)
    const danqian = misc.find(w => w.title === '丹鉛總錄')
    expect(danqian).toMatchObject({ by: '楊慎', volumes: '27卷', credit: 'Syzygy' })
    expect(danqian.editions[0]).toMatchObject({ holder: '國家圖書館（臺北）', pageCount: 554, status: 'planned' })

    // #2524 山海經 3 Qing commentary editions
    const shj = misc.find(w => w.title === '山海經')
    expect(shj.editions).toHaveLength(4)
    expect(shj.editions.filter(e => e.holder === '早稲田大学図書館')).toHaveLength(3)
  })

  test('filterStagesByQuery matches Traditional and Kyujitai entries from Simplified Chinese and Shinjitai queries (#2588)', () => {
    const titlesFor = (q) => filterStagesByQuery(STAGES, q).flatMap(s => s.works).map(w => w.title)
    expect(titlesFor('广韵')).toContain('廣韻')
    expect(titlesFor('広韻')).toContain('廣韻')
    expect(titlesFor('说文解字')).toContain('說文解字')
    expect(titlesFor('龙龛手镜')).toContain('龍龕手鏡')
    expect(titlesFor('海篇群玉')).toContain('海篇羣玉')
    expect(titlesFor('山海经笺疏')).toContain('山海經')
    expect(titlesFor('丹铅总录')).toContain('丹鉛總錄')
    expect(titlesFor('内阁文库 广韵')).toContain('廣韻')
    expect(titlesFor('早稻田大学图书馆 山海经')).toContain('山海經')
  })

  test('records uploaded NLC scan Reference IDs for #2700 集韻 and #2701 大廣益會玉篇', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const yupian10506 = dicts.find(w => w.title === '大廣益會玉篇').editions.find(e => e.edition.includes('10506'))
    expect(yupian10506.sources.some(s => s.includes('84b5f40e-6fd5-487c-8bac-ed5bfba9fcb3'))).toBe(true)
    const jiyun12357 = dicts.find(w => w.title === '集韻').editions.find(e => e.source === 'jiyun-song')
    expect(jiyun12357.sources.some(s => s.includes('d846bf5f-0805-4ecf-87cb-141a37998ea0'))).toBe(true)
  })

  test('lists the Wenzhou Library 六書故 copy alongside the NLC scan (#2213)', () => {
    const work = STAGES.find(s => s.key === 'dictionaries').works.find(w => w.title === '六書故')
    expect(work.editions).toHaveLength(2)
    const wenzhou = work.editions.find(e => e.holder === '溫州市圖書館')
    expect(wenzhou).toMatchObject({
      edition: '清影元抄本（二十冊，善000080，帶補配）',
      volumes: '20冊',
      status: 'planned',
    })
    expect(wenzhou.sources.some(s => s.includes('5d62bc9e-75da-4c6b-bbaf-fe967cd5b4b1'))).toBe(true)
    expect(work.editions.some(e => e.holder === '中國國家圖書館')).toBe(true)
  })
})

describe('正史 order (#2853)', () => {
  test('keeps 正史 in the twenty-four histories sequence and files other titles under 其他史籍', () => {
    const items = [
      { id: 'a', title: '史記', edition: '宋建安黃善夫家塾刻本', stage: 'histories', status: 'planned', manifest_url: 'https://example.org/shiji' },
      { id: 'b', title: '南齊書', edition: '宋刻本', stage: 'histories', status: 'planned', manifest_url: 'https://example.org/nanqi' },
      { id: 'c', title: '內閣檔案', edition: '寫本', stage: 'histories', status: 'planned', manifest_url: 'https://example.org/dang' },
    ]
    const merged = mergeSubmissions(STAGES, items)
    const zheng = merged.find(s => s.key === 'histories').works.map(w => w.title)
    expect(zheng[0]).toBe('史記')
    expect(zheng.indexOf('南齊書')).toBeGreaterThan(zheng.indexOf('晉書'))
    expect(zheng.indexOf('南齊書')).toBeLessThan(zheng.indexOf('梁書'))
    expect(zheng.at(-1)).toBe('清史稿')
    expect(zheng.every(title => zhengshiRank(title) < ZHENGSHI_ORDER.length)).toBe(true)
    expect(merged.find(s => s.key === 'otherHistories').works.map(w => w.title)).toContain('內閣檔案')
  })

  test('moves a work an override files under 正史 to 其他史籍', () => {
    const merged = mergeSubmissions(STAGES, [], null, [{ id: 'o', work_title: '通志', edition_match: '', patch: { stage: 'histories' } }])
    expect(merged.find(s => s.key === 'histories').works.some(w => w.title === '通志')).toBe(false)
    expect(merged.find(s => s.key === 'otherHistories').works.some(w => w.title === '通志')).toBe(true)
  })

  test('ranks a title by its leading standard history', () => {
    expect(zhengshiRank('後漢書')).toBe(ZHENGSHI_ORDER.indexOf('後漢書'))
    expect(zhengshiRank('漢書注')).toBe(ZHENGSHI_ORDER.indexOf('漢書'))
    expect(zhengshiRank('通志')).toBe(ZHENGSHI_ORDER.length)
  })
})

describe('edition override on empty editions (#2986)', () => {
  test('populates an open 版本待定 work when an edition patch targets (版本待定)', () => {
    const merged = mergeSubmissions(STAGES, [], null, [
      {
        id: 'ov-2986-1',
        target_type: 'edition',
        work_title: '諧聲品字箋',
        edition_match: '(版本待定)',
        op: 'patch',
        patch: {
          edition: '清刊本（十冊，請求番号 278-0263）',
          holder: '国立公文書館（内閣文庫）',
          href: 'https://www.digital.archives.go.jp/file/1071644',
          iiif: 'https://www.digital.archives.go.jp/api/iiif/1071644/manifest.json',
          status: 'planned',
        },
      },
    ])
    const work = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '諧聲品字箋')
    expect(work.editions).toHaveLength(1)
    expect(work.editions[0]).toMatchObject({
      edition: '清刊本（十冊，請求番号 278-0263）',
      holder: '国立公文書館（内閣文庫）',
      href: 'https://www.digital.archives.go.jp/file/1071644',
      iiif: 'https://www.digital.archives.go.jp/api/iiif/1071644/manifest.json',
      credit: '千千结',
      status: 'planned',
    })
  })
})


describe('add_work and add_edition roadmap overrides', () => {
  test('a part stands beside the whole book and other parts of the same scan', () => {
    const href = 'https://a.example/scan'
    const edition = (op, patch, edition_match = '') => ({ target_type: 'edition', work_title: '甲書', edition_match, op, patch })
    const stages = () => [{ key: 'dictionaries', works: [
      { title: '甲書', editions: [{ edition: '明刻本', holder: '', href, status: 'planned' }] },
      { title: '乙書', editions: [{ edition: '明刻本', holder: '', href, part: '隸書序', status: 'planned' }] },
    ] }]
    const parts = result => result[0].works[0].editions.map(e => e.part ?? '')
    const adds = [
      edition('add_edition', { edition: '明刻本', href, part: '隸書序', pages: '3-8' }),
      edition('add_edition', { edition: '明刻本', href, part: '隸書跋' }),
      edition('add_edition', { edition: '明刻本', href, part: '隸書跋', pages: '90' }),
    ]
    const listed = mergeSubmissions(stages(), [], null, adds)
    expect(parts(listed)).toEqual(['', '隸書序', '隸書跋'])
    const work = listed[0].works[0]
    expect(new Set(work.editions.map(e => roadmapItemKey(work, e))).size).toBe(3)
    const targets = editionYearTargets(listed)
    const matches = work.editions.map(e => targets.get(e).edition_match)
    expect(matches).toEqual(['明刻本', '明刻本（隸書序）', '明刻本（隸書跋）'])
    matches.forEach((match, index) => {
      const dated = mergeSubmissions(stages(), [], null, [...adds, edition('patch', { year: '1501' }, match)])[0].works[0]
      expect(dated.editions.filter(e => e.year === '1501').map(e => e.part ?? '')).toEqual([['', '隸書序', '隸書跋'][index]])
    })
    const merge = (from, into) => ({ target_type: 'work', work_title: from, edition_match: '', op: 'merge_work', patch: { merge_into: into } })
    expect(parts(mergeSubmissions(stages(), [], null, [merge('乙書', '甲書')]))).toEqual(['', '隸書序'])
    expect(parts(mergeSubmissions(stages(), [], null, [merge('甲書', '乙書')]))).toEqual(['隸書序', ''])
    const partOnly = [{ key: 'dictionaries', works: [stages()[0].works[1]] }]
    const whole = { id: 's', title: '乙書', edition: '明刻本', stage: 'dictionaries', source_url: href, manifest_url: `${href}/manifest.json`, status: 'planned' }
    expect(parts(mergeSubmissions(partOnly, [whole])).sort()).toEqual(['', '隸書序'])
    const unnamed = mergeSubmissions(partOnly, [{ ...whole, edition: null, source_url: 'https://a.example/other' }])
    expect(parts(unnamed).sort()).toEqual(['', '隸書序'])
    const long = n => ({ edition: '明刻本', part: '序', href: `https://a.example/${'a'.repeat(230)}${n}` })
    const keys = [1, 2].map(n => roadmapItemKey({ title: '甲書' }, long(n)))
    expect(new Set(keys).size).toBe(2)
    expect(Math.max(...keys.map(key => key.length))).toBe(240)
    const narrowed = edition('patch', { part: '隸書序' }, '明刻本')
    expect(parts(mergeSubmissions(stages(), [{ ...whole, title: '甲書' }], null, [narrowed]))).toEqual(['隸書序'])
  })

  test.each([
    ['another edition bears the label of a part', [{ edition: '明刻本' }, { edition: '明刻本', part: '序' }, { edition: '明刻本（序）' }], ['明刻本', 'https://a.example/1', '明刻本（序）']],
    ['two copies share a label and a part', [{ edition: '刊本', part: '序' }, { edition: '刊本', part: '序' }], ['https://a.example/0', 'https://a.example/1']],
    ['the label with its part is too long to store', [{ edition: '刊'.repeat(250) }, { edition: '刊'.repeat(250), part: '序'.repeat(60) }], ['刊'.repeat(250), 'https://a.example/1']],
    ['its label alone is too long to store', [{ edition: '刊'.repeat(301) }], ['刊'.repeat(300)]],
  ])('a new year reaches its own edition when %s', (_, rows, names) => {
    const stages = () => [{ key: 'dictionaries', works: [
      { title: '甲書', editions: rows.map((row, i) => ({ holder: '', href: `https://a.example/${i}`, status: 'planned', ...row })) },
    ] }]
    const listed = stages()
    const targets = editionYearTargets(listed)
    expect(listed[0].works[0].editions.map(e => targets.get(e)?.edition_match)).toEqual(names)
    names.forEach((edition_match, index) => {
      const year = { target_type: 'edition', work_title: '甲書', edition_match, op: 'patch', patch: { year: '1501' } }
      expect(mergeSubmissions(stages(), [], null, [year])[0].works[0].editions.filter(e => e.year === '1501').map(e => e.href)).toEqual([`https://a.example/${index}`])
    })
  })

  test('an edition limited to one part keeps its range and does not finish the work', () => {
    const edition = (op, patch, edition_match = '') => ({ target_type: 'edition', work_title: '甲書', edition_match, op, patch })
    const stages = [{ key: 'dictionaries', works: [{ title: '甲書', editions: [] }] }]
    const add = edition('add_edition', { edition: '明刻本', part: '隸書序', pages: '3-8', status: 'published' })
    const partial = mergeSubmissions(stages, [], null, [add])
    expect(partial[0].works[0].editions[0]).toMatchObject({ part: '隸書序', pages: '3-8' })
    expect(detailedTally(partial)).toMatchObject({ editions: { published: 1 }, works: { published: 0, underway: 1 } })
    expect(filterStagesByQuery(partial, '隶书序')[0].works[0].title).toBe('甲書')
    const whole = mergeSubmissions(stages, [], null, [add, edition('patch', { part: '', pages: '' }, '明刻本')])
    expect(whole[0].works[0].editions[0]).not.toHaveProperty('part')
    expect(whole[0].works[0].editions[0]).not.toHaveProperty('pages')
    expect(detailedTally(whole).works).toMatchObject({ published: 1, underway: 0 })
  })

  test('adds a new planned work and attaches non-IIIF editions without duplicating', () => {
    const merged = mergeSubmissions(STAGES, [], null, [
      {
        id: 'ov-add-work-1',
        target_type: 'work',
        work_title: '測試新書',
        edition_match: '',
        op: 'add_work',
        patch: {
          stage: 'dictionaries',
          by: '某氏',
          volumes: '四卷',
          desc: '測試用字書。',
          credit: 'Syzygy',
        },
      },
      {
        id: 'ov-add-ed-1',
        target_type: 'edition',
        work_title: '測試新書',
        edition_match: '',
        op: 'add_edition',
        patch: {
          edition: '明刊本（四冊）',
          holder: '國立故宮博物院',
          href: 'https://example.org/work/1',
          status: 'planned',
        },
      },
      {
        id: 'ov-add-ed-dup',
        target_type: 'edition',
        work_title: '測試新書',
        edition_match: '',
        op: 'add_edition',
        patch: {
          edition: '明刊本（四冊）',
          holder: '國立故宮博物院',
          href: 'https://example.org/work/1',
          status: 'planned',
        },
      },
    ])
    const work = merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '測試新書')
    expect(work).toMatchObject({
      title: '測試新書',
      by: '某氏',
      volumes: '四卷',
      desc: '測試用字書。',
      credit: 'Syzygy',
    })
    expect(work.editions).toHaveLength(1)
    expect(work.editions[0]).toMatchObject({
      edition: '明刊本（四冊）',
      holder: '國立故宮博物院',
      href: 'https://example.org/work/1',
      credit: 'Syzygy',
      status: 'planned',
    })
  })
})

describe('published sources coverage and 四部 categorization', () => {
  test('links previously published dictionaries, datasets, and Harvard AncientDoc sets into their matching 四部 stages', () => {
    const bySource = new Map()
    for (const stage of STAGES) {
      for (const work of stage.works) {
        for (const ed of work.editions ?? []) {
          if (ed.source) bySource.set(ed.source, { stage: stage.key, work, ed })
        }
      }
    }
    const expected = [
      ['daijiten', 'dictionaries', 'published'],
      ['guangyun-shaoxing', 'dictionaries', 'published'],
      ['longkan-npm', 'dictionaries', 'published'],
      ['wuyin-jiyun-npm-chenghua', 'dictionaries', 'published'],
      ['leipian-npm', 'dictionaries', 'published'],
      ['leipian-zhsy', 'dictionaries', 'published'],
      ['pianhai-npm-jin', 'dictionaries', 'published'],
      ['yupian-jin-nlc', 'dictionaries', 'published'],
      ['yupian-ncl-yuansha', 'dictionaries', 'published'],
      ['yupian-quanbu', 'dictionaries', 'published'],
      ['irg-ws-archive', 'corpora', 'published'],
      ['rare-compendium', 'corpora', 'published'],
      ['ndl', 'collections', 'published'],
      ['daio-kokushi-goroku', 'miscellanies', 'published'],
      ['ancientdoc-chuci:chuci-zhuzhu', 'anthologies', 'published'],
      ['ancientdoc-chuci:chuci-jizhu', 'anthologies', 'published'],
      ['ancientdoc-chuci:chuci-xinzhu', 'anthologies', 'published'],
      ['ancientdoc-bieji', 'collections', 'published'],
      ['ancientdoc-zongji', 'anthologies', 'published'],
      ['ancientdoc-shiwenping', 'criticism', 'published'],
      ['ancientdoc-zhuanji', 'otherHistories', 'published'],
      ['ancientdoc-yishu', 'calligraphy', 'published'],
      ['ancientdoc-yijia', 'medicine', 'published'],
      ['ancientdoc-tianwen', 'astronomy', 'published'],
      ['ancientdoc-rujia', 'miscellanies', 'published'],
      ['ancientdoc-bingjia', 'miscellanies', 'published'],
      ['ancientdoc-zajia', 'miscellanies', 'published'],
      ['ancientdoc-leishu:yiwenleiju', 'miscellanies', 'published'],
      ['ancientdoc-leishu:cefuyuangui', 'miscellanies', 'published'],
      ['ancientdoc-leishu:yuhaizuan', 'miscellanies', 'published'],
      ['ancientdoc-leishu:boyabeikao', 'miscellanies', 'published'],
      ['ancientdoc-pulu', 'miscellanies', 'published'],
      ['ancientdoc-xiaoshuo', 'miscellanies', 'published'],
    ]
    for (const [src, stage, status] of expected) {
      const hit = bySource.get(src)
      expect(hit, `missing source ${src}`).toBeTruthy()
      expect(hit.stage).toBe(stage)
      expect(hit.ed.status).toBe(status)
    }
  })

  test('lists verified Harvard-Yenching editions for ancientdoc-chuci and ancientdoc-leishu (#3620)', () => {
    const bySource = new Map()
    for (const stage of STAGES) {
      for (const work of stage.works) {
        for (const ed of work.editions ?? []) {
          if (ed.source) bySource.set(ed.source, { stage: stage.key, work, ed })
        }
      }
    }
    const verified = [
      ['ancientdoc-chuci:chuci-zhuzhu', '楚辭章句', '1465/1620', 'T 5240 1133', '990077790690203941'],
      ['ancientdoc-chuci:chuci-jizhu', '楚辭集註', '1465/1620', 'T 5240 2943', '990077794380203941'],
      ['ancientdoc-chuci:chuci-xinzhu', '楚辭新註', '1738', 'T 5240 7724', '990080703310203941'],
      ['ancientdoc-leishu:yiwenleiju', '藝文類聚', '1527/1528', 'T 9296 7870', '990079059000203941'],
      ['ancientdoc-leishu:cefuyuangui', '冊府元龜', '1754', 'T 9297 1184', '990080842120203941'],
      ['ancientdoc-leishu:yuhaizuan', '玉海纂', '1647?', 'T 9297 1100.7', '990080845150203941'],
      ['ancientdoc-leishu:boyabeikao', '博雅備考', '1726?', 'T 9155 1301', '990080818550203941'],
    ]
    for (const [src, title, year, shelf, hollis] of verified) {
      const hit = bySource.get(src)
      expect(hit, `missing ${src}`).toBeTruthy()
      expect(hit.work.title).toBe(title)
      expect(hit.ed.year).toBe(year)
      expect(hit.ed.edition).toContain(shelf)
      expect(hit.ed.edition).not.toContain('AncientDoc 哈佛藏刻本')
      expect(hit.ed.href).toMatch(/^https:\/\/nrs\.lib\.harvard\.edu\/URN-3:FHCL:\d+$/)
      expect((hit.ed.sources ?? []).join(' ')).toContain(hollis)
    }
  })
})

describe('modern copyrighted publication guard', () => {
  const ISBN_RE = /\bISBN(?:-1[03])?[:：\s-]*[0-9X-]{10,}/i
  const COPYRIGHT_NOTICE_RE = /(?:©|\bcopyright\b|版權所有|版权所有|all\s+rights\s+reserved)/i
  const RECENT_COMMERCIAL_PRESS_RE = /(?:(?:19[89]\d|20[0-2]\d)\s*年?[^\n]{0,20}(?:出版社|書店|书店|印書館|印书馆|Publishing\s+House)|(?:出版社|書店|书店|印書館|印书馆|Publishing\s+House)[^\n]{0,20}(?:19[89]\d|20[0-2]\d)\s*年?)/i
  const FACSIMILE_OR_REPRINT_RE = /(?:影印|複製|复制|翻刻|再造善本|叢刊|丛刊|叢書|丛书|四庫全書|四库全書|四库全书|縮印|缩印|影本)/

  test('non-corpora Roadmap entries exclude modern copyrighted publications (ISBN / recent commercial press)', () => {
    const violations = []
    for (const stage of STAGES) {
      if (stage.key === 'corpora') continue
      for (const work of stage.works) {
        if (work.title === '字海') violations.push(`forbidden work: ${work.title}`)
        const workText = [work.title, work.desc].filter(Boolean).join(' ')
        if (ISBN_RE.test(workText) || COPYRIGHT_NOTICE_RE.test(workText)) {
          violations.push(`work ${work.title}: modern copyright marker`)
        }
        if (RECENT_COMMERCIAL_PRESS_RE.test(workText) && !FACSIMILE_OR_REPRINT_RE.test(workText)) {
          violations.push(`work ${work.title}: recent commercial press`)
        }
        for (const ed of work.editions ?? []) {
          const edText = [ed.edition, ed.brief, ed.note].filter(Boolean).join(' ')
          if (ISBN_RE.test(edText) || COPYRIGHT_NOTICE_RE.test(edText)) {
            violations.push(`edition ${work.title} / ${ed.edition}: modern copyright marker`)
          }
          if (RECENT_COMMERCIAL_PRESS_RE.test(edText) && !FACSIMILE_OR_REPRINT_RE.test(edText)) {
            violations.push(`edition ${work.title} / ${ed.edition}: recent commercial press`)
          }
        }
      }
    }
    expect(violations).toEqual([])
  })
})

describe('#3160 and #3163 roadmap additions', () => {
  test('#3160 fills verified editions for the six 小學類 works', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const expected = [
      ['聲韻雜著', '北京大學圖書館', '聲韻襍箸.djvu', 95],
      ['聲表', '北京大學圖書館', '聲表(一).djvu', 241],
      ['元韻譜', '北京大學圖書館', '元韻譜(一).djvu', 2315],
      ['古今字考', '北京大學圖書館', 'CADAL02033103', 965],
      ['字辨', '北京大學圖書館', 'CADAL02046387', 376],
    ]
    for (const [title, holder, hrefPart, pageCount] of expected) {
      const work = dicts.find(w => w.title === title && (title !== '字辨' || w.by === '熊文登'))
      expect(work.editions).toHaveLength(1)
      expect(work.editions[0]).toMatchObject({ holder, pageCount, status: 'planned', credit: '千千结' })
      expect(decodeURIComponent(work.editions[0].href)).toContain(hrefPart)
    }
    const yunbiao = dicts.find(w => w.title === '韻表')
    expect(yunbiao.editions).toHaveLength(2)
    expect(decodeURIComponent(yunbiao.editions[0].href)).toContain('NAJDA-278-0232')
    expect(decodeURIComponent(yunbiao.editions[1].href)).toContain('韻表(一).djvu')
  })

  test('#3163 records all Dec 8–19 Matrix works and editions with canonical credits', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    expect(dicts.find(w => w.title === '訓蒙字會')).toMatchObject({ credit: '千千结' })
    expect(STAGES.find(s => s.key === 'glossaries').works.find(w => w.title === '通俗編').sources).toContain('#3163 (Syzygy, 2026-12-12)')

    const yunxue = dicts.find(w => w.title === '併音連聲韻學集成')
    const idxNaj = yunxue.editions.findIndex(e => e.href === 'https://www.digital.archives.go.jp/file/1070355')
    const idx1606 = yunxue.editions.findIndex(e => e.href === 'https://www.digital.archives.go.jp/file/1071464')
    expect(idxNaj).toBeGreaterThan(-1)
    expect(idx1606).toBeGreaterThan(idxNaj)

    const zixue = dicts.find(w => w.title === '字學大全')
    expect(zixue.editions[0].href).toBe('https://guji.nlc.cn/resource/resourceDetail?id=1012130&type=ziyuan')

    expect(dicts.find(w => w.title === '五經文字').editions.some(e => decodeURIComponent(e.href ?? '').includes('ZHSY100012'))).toBe(true)
    expect(dicts.find(w => w.title === '九經字樣').editions.some(e => e.edition.includes('清抄本'))).toBe(true)
    expect(dicts.find(w => w.title === '草書韻會').editions.length).toBeGreaterThanOrEqual(2)
    expect(dicts.find(w => w.title === '草字彙').editions).toHaveLength(1)

    const misc = STAGES.find(s => s.key === 'miscellanies').works
    expect(misc.find(w => w.title === '永樂大典').editions[0].links[0].href).toContain('Category:Yongle_Encyclopedia_(original_scans)')
    expect(misc.find(w => w.title === '方氏墨譜').editions.length).toBeGreaterThanOrEqual(2)

    const collections = STAGES.find(s => s.key === 'collections').works
    expect(collections.find(w => w.title === '歐陽文忠公集').editions).toHaveLength(2)
    expect(collections.find(w => w.title === '昌黎先生集').editions[0].edition).toContain('世綵堂')
    expect(collections.find(w => w.title === '河東先生集').editions[0].edition).toContain('世綵堂')

    const classics = STAGES.find(s => s.key === 'classics').works
    expect(classics.find(w => w.title === '三體石經')).toMatchObject({ credit: 'Misura' })
    expect(decodeURIComponent(classics.find(w => w.title === '三體石經').editions[0].href)).toContain('NPM-購拓000441')
    expect(classics.find(w => w.title === '漢石經集存')).toMatchObject({ by: '馬衡', credit: 'Misura' })

    const calligraphy = STAGES.find(s => s.key === 'calligraphy').works
    for (const title of ['虞恭公溫彥博碑', '蕭山大成殿記', '豐樂亭記', '醉翁亭記']) {
      const work = calligraphy.find(w => w.title === title)
      expect(work).toMatchObject({ credit: 'Syzygy' })
      expect(work.editions.length).toBeGreaterThanOrEqual(1)
    }
    expect(decodeURIComponent(calligraphy.find(w => w.title === '虞恭公溫彥博碑').editions[0].href)).toContain('NDL1182115')
    expect(decodeURIComponent(calligraphy.find(w => w.title === '豐樂亭記').editions[0].href)).toContain('NDL853167')
    expect(decodeURIComponent(calligraphy.find(w => w.title === '醉翁亭記').editions[0].href)).toContain('SSID-12800254')
    expect(decodeURIComponent(calligraphy.find(w => w.title === '蕭山大成殿記').editions[0].href)).toContain('CNTS-00047978095')
  })
})

describe('小學類 and 集部 splits (#3159)', () => {
  test('splits 小學類 into 字書・韻書, 訓詁・音義, 俗字簡字 and 集部 into 別集, 總集, 詩文評', () => {
    const byStage = key => STAGES.find(s => s.key === key).works.map(w => w.title)
    expect(byStage('dictionaries')).toContain('說文解字')
    expect(byStage('dictionaries')).toContain('大廣益會玉篇')
    expect(byStage('dictionaries')).toContain('廣韻')
    expect(byStage('dictionaries')).toContain('集韻')
    expect(byStage('glossaries')).toContain('爾雅')
    expect(byStage('glossaries')).toContain('方言')
    expect(byStage('glossaries')).toContain('釋名')
    expect(byStage('glossaries')).toContain('經典釋文')
    expect(byStage('glossaries').filter(t => t === '一切經音義')).toHaveLength(2)
    expect(byStage('vulgarForms')).toContain('宋元以來俗字譜')
    expect(byStage('vulgarForms')).toContain('簡體字典')
    expect(byStage('vulgarForms')).toContain('俗書刊誤')
    expect(byStage('collections')).toContain('李太白文集')
    expect(byStage('collections')).toContain('杜工部集')
    expect(byStage('anthologies')).toContain('文選')
    expect(byStage('anthologies')).toContain('列朝詩集')
    expect(byStage('criticism')).toContain('隨園詩話')
    expect(byStage('criticism')).toContain('唐詩紀事')
  })

  test('legacy dictionaries/collections submissions still attach to works in split stages', () => {
    const merged = mergeSubmissions(STAGES, [
      { id: 'legacy-glossary', stage: 'dictionaries', title: '爾雅', edition: '測試新本', source_url: 'https://example.org/ey-test', status: 'planned' },
      { id: 'legacy-anthology', stage: 'collections', title: '文選', edition: '測試新本', source_url: 'https://example.org/wx-test', status: 'planned' },
    ])
    expect(merged.find(s => s.key === 'glossaries').works.find(w => w.title === '爾雅').editions.some(e => e.href === 'https://example.org/ey-test')).toBe(true)
    expect(merged.find(s => s.key === 'dictionaries').works.some(w => w.title === '爾雅')).toBe(false)
    expect(merged.find(s => s.key === 'anthologies').works.find(w => w.title === '文選').editions.some(e => e.href === 'https://example.org/wx-test')).toBe(true)
    expect(merged.find(s => s.key === 'collections').works.some(w => w.title === '文選')).toBe(false)
  })
})

describe('#3210 滄浪詩話 and 原詩 Roadmap additions', () => {
  test('lists 滄浪詩話 (Harvard DRS 47750194) and 原詩 (NLC 01896) under criticism and deduplicates live submissions', () => {
    const criticism = STAGES.find(s => s.key === 'criticism').works

    const canglang = criticism.find(w => w.title === '滄浪詩話')
    expect(canglang).toMatchObject({ by: '嚴羽', credit: '千千结' })
    expect(canglang.editions[0]).toMatchObject({
      holder: 'Harvard-Yenching Library',
      href: 'https://nrs.lib.harvard.edu/URN-3:FHCL:11691885',
      iiif: 'https://nrs.lib.harvard.edu/URN-3:FHCL:11691885:MANIFEST:2',
      pageCount: 136,
      status: 'planned',
    })
    expect(canglang.editions[0].links).toHaveLength(2)

    const yuanshi = criticism.find(w => w.title === '原詩')
    expect(yuanshi).toMatchObject({ by: '葉燮', volumes: '4卷', credit: '千千结' })
    expect(yuanshi.editions[0]).toMatchObject({
      holder: '中國國家圖書館',
      href: 'http://read.nlc.cn/allSearch/searchDetail?searchType=all&showType=1&indexName=data_892&fid=411999004456',
      status: 'planned',
    })
    expect(yuanshi.editions[0].links).toHaveLength(4)

    const merged = mergeSubmissions(STAGES, [
      {
        id: 'sub-canglang',
        stage: 'criticism',
        title: '滄浪詩話',
        edition: '閩杉易一石軒刊後印本',
        manifest_url: 'https://iiif.lib.harvard.edu/manifests/drs:47750194',
        status: 'planned',
      },
      {
        id: 'sub-yuanshi',
        stage: 'criticism',
        title: '原詩',
        edition: '清康熙二棄草堂刻本',
        source_url: 'https://commons.wikimedia.org/wiki/File:NLC892-411999004456-104684_%E5%B7%B2%E7%95%A6%E9%9B%86_%E7%AC%AC1%E5%86%8A.pdf',
        status: 'planned',
      },
    ])
    expect(merged.find(s => s.key === 'criticism').works.find(w => w.title === '滄浪詩話').editions).toHaveLength(1)
    expect(merged.find(s => s.key === 'criticism').works.find(w => w.title === '原詩').editions).toHaveLength(1)
  })
})

describe('美華書館 and #3228 Roadmap additions', () => {
  test('includes 漢英韻府 (1874 IA IIIF), 耶蘇降世伝 (1870 Bodleian), and 附釋文互註禮部韻略 (#3228) without duplicating D1 overrides', () => {
    const dicts = STAGES.find(s => s.key === 'dictionaries').works
    const misc = STAGES.find(s => s.key === 'miscellanies').works

    const williams = dicts.find(w => w.title === '漢英韻府')
    expect(williams).toBeTruthy()
    expect(williams.editions[0]).toMatchObject({
      href: 'https://archive.org/details/syllabicdictiona00willrich',
      iiif: 'https://iiif.archive.org/iiif/syllabicdictiona00willrich/manifest.json',
      pageCount: 1346,
    })

    const yesu = misc.find(w => w.title === '耶蘇降世伝')
    expect(yesu).toBeTruthy()
    expect(yesu.editions[0]).toMatchObject({
      holder: 'Bodleian Library, University of Oxford',
      status: 'planned',
    })
    expect(yesu.editions[0].brief).toContain('前40丁')

    const libu = dicts.find(w => w.title === '附釋文互註禮部韻略')
    expect(libu).toBeTruthy()
    expect(libu.editions).toHaveLength(3)
    expect(libu.editions[1].links).toHaveLength(5)
    expect(libu.editions[2].href).toContain('Sibu_Congkan_Xubian075')

    // Live D1 overrides for 耶蘇降世伝 and 附釋文互註禮部韻略 deduplicate cleanly.
    const merged = mergeSubmissions(STAGES, [], null, [
      { target_type: 'work', work_title: '耶蘇降世伝', op: 'add_work', patch: { stage: 'miscellanies', volumes: '1冊' } },
      { target_type: 'work', work_title: '附釋文互註禮部韻略', op: 'add_work', patch: { stage: 'dictionaries' } },
      { target_type: 'edition', work_title: '附釋文互註禮部韻略', op: 'add_edition', patch: {
        edition: '宋紹定三年（1230）刻本（五卷，韻略條式一卷，六冊）',
        holder: '中國國家圖書館',
        href: 'https://guji.nlc.cn/resource/resourceDetail?id=1011217&type=ziyuan',
      } },
      { target_type: 'edition', work_title: '附釋文互註禮部韻略', op: 'add_edition', patch: {
        edition: '清光緒二年（1876）川東官舍刻本（五冊）',
        holder: '早稻田大學圖書館',
        href: 'https://commons.wikimedia.org/wiki/File:WUL-ho04_00047_%E9%99%84%E9%87%8B%E6%96%87%E4%BA%92%E8%A8%BB%E7%A6%AE%E9%83%A8%E9%9F%BB%E7%95%A5_1.pdf',
      } },
    ])
    expect(merged.find(s => s.key === 'miscellanies').works.filter(w => w.title === '耶蘇降世伝')).toHaveLength(1)
    expect(merged.find(s => s.key === 'dictionaries').works.filter(w => w.title === '附釋文互註禮部韻略')).toHaveLength(1)
    expect(merged.find(s => s.key === 'dictionaries').works.find(w => w.title === '附釋文互註禮部韻略').editions).toHaveLength(3)
  })

  test('names the dated print of 鮑氏國策 beside the later print of 戰國策', () => {
    const work = STAGES.flatMap(s => s.works).find(w => w.title === '戰國策')
    expect(work.editions).toHaveLength(2)
    const print = work.editions.find(e => e.href.includes('id=1402677'))
    expect(print).toMatchObject({ year: '1191', holder: '中國國家圖書館', volumes: '8冊', pageCount: 842, credit: 'allen', status: 'planned' })
    expect(print.brief).toContain('刊之會稽郡齋')
  })
})

describe('類篇', () => {
  test('gives the 再造善本 reproduction to the library that holds the manuscript', () => {
    const { editions } = STAGES.find(stage => stage.key === 'dictionaries').works.find(work => work.title === '類篇')
    const holder = source => editions.find(edition => edition.source === source).holder
    expect(holder('leipian-zhsy')).toBe('上海圖書館')
    expect(holder('leipian-zhsy')).toBe(holder('leipian-shanghai'))
  })
})

describe('皇明經世實用編', () => {
  test('takes in the pages on 書學 alone and stays unfinished once they are published (#3463)', () => {
    const work = STAGES.find(stage => stage.key === 'institutions').works.find(w => w.title === '皇明經世實用編')
    expect(work.editions).toHaveLength(1)
    const [edition] = work.editions
    expect(edition).toMatchObject({ part: '卷二十四書學', pages: '2-59', year: '1604', holder: '国立公文書館（内閣文庫）', credit: '小隹', status: 'planned' })
    expect(edition.iiif).toContain('/4406867/')
    const published = [{ key: 'institutions', works: [{ ...work, editions: [{ ...edition, status: 'published' }] }] }]
    expect(detailedTally(published).works.published).toBe(0)
  })
})

describe('春秋左傳 NLC 宋刻本 and live submission overrides (#3622)', () => {
  const ZHSY_URL = 'https://commons.wikimedia.org/wiki/File:ZHSY000042_%E6%98%A5%E7%A7%8B%E7%B6%93%E5%82%B3%E9%9B%86%E8%A7%A3%E4%B8%89%E5%8D%81%E5%8D%B7_%28%E6%99%89%29%E6%9D%9C%E9%A0%90_%E6%92%B0%28%E5%94%90%29%E9%99%B8%E5%BE%B7%E6%98%8E_%E9%87%8B%E6%96%87_%E5%AE%8B%E5%88%BB%E6%9C%AC.pdf'
  const NLC_URL = 'https://guji.nlc.cn/resource/resourceDetail?id=1011115&type=ziyuan'
  const liveSubmission = {
    id: '889c0229-29e6-4437-8be4-565ce35fdddc',
    manifest_url: ZHSY_URL,
    canonical_url: ZHSY_URL,
    source_url: ZHSY_URL,
    title: '春秋左傳',
    edition: '宋刻本',
    holder: '中國國家圖書館（中華再造善本影印）',
    stage: 'classics',
    status: 'planned',
    note: '杜預集解、陸德明釋文，三十卷，764 頁',
    created_at: '2026-12-19T06:03:34.167Z',
    credit: { name: '千千结' },
  }

  test('lists the verified NLC 1011115 Song edition and deduplicates the ZHSY000042 submission', () => {
    const merged = mergeSubmissions(STAGES, [liveSubmission])
    const work = merged.find(s => s.key === 'classics').works.find(w => w.title === '春秋左傳')
    const song = work.editions.filter(e => e.edition.includes('宋刻本'))
    expect(song).toHaveLength(1)
    expect(song[0].href).toBe(NLC_URL)
    expect(song[0].holder).toBe('中國國家圖書館')
    expect(song[0].edition).toContain('08641')
    expect(song[0].brief).toContain('09926')
    expect(song[0].year).toBe('960/1279')
  })

  test('applies post-creation edition delete and patch overrides to live submissions', () => {
    const overrides = [
      {
        target_type: 'edition',
        work_title: '春秋左傳',
        edition_match: '宋刻本',
        op: 'delete',
        patch: {},
        updated_at: '2026-12-30T04:38:42.303Z',
      },
      {
        target_type: 'edition',
        work_title: '春秋左傳',
        edition_match: '',
        op: 'add_edition',
        patch: {
          edition: '宋刻本（三十卷，附《春秋總要》一卷，三十冊）',
          holder: '中國國家圖書館',
          href: NLC_URL,
          brief: '國家珍貴古籍名錄號09926；索書號08641。',
          credit: '千千结',
          status: 'planned',
        },
        updated_at: '2026-12-30T04:56:20.676Z',
      },
    ]
    const merged = mergeSubmissions(STAGES, [liveSubmission], null, overrides)
    const work = merged.find(s => s.key === 'classics').works.find(w => w.title === '春秋左傳')
    const song = work.editions.filter(e => e.edition.includes('宋刻本'))
    expect(song).toHaveLength(1)
    expect(song[0].href).toBe(NLC_URL)
    expect(song[0].holder).toBe('中國國家圖書館')
    expect(work.editions.some(e => e.holder.includes('中華再造善本影印'))).toBe(false)
  })

  test('patches live submissions when a newer edition patch override matches, and ignores older deletes', () => {
    const sub = {
      ...liveSubmission,
      id: 'sub-2',
      manifest_url: 'https://example.org/unknown-book',
      canonical_url: 'https://example.org/unknown-book',
      source_url: 'https://example.org/unknown-book',
      created_at: '2026-12-30T05:00:00.000Z',
      title: '未知古籍',
      edition: '明刻本',
    }
    const merged = mergeSubmissions(STAGES, [sub], null, [
      { target_type: 'edition', work_title: '未知古籍', edition_match: '明刻本', op: 'delete', patch: {}, updated_at: '2026-12-30T04:00:00.000Z' },
      { target_type: 'edition', work_title: '未知古籍', edition_match: '明刻本', op: 'patch', patch: { holder: '中國國家圖書館', href: 'https://example.org/unknown-book-nlc' }, updated_at: '2026-12-30T06:00:00.000Z' },
    ])
    const work = merged.find(s => s.key === 'classics').works.find(w => w.title === '未知古籍')
    expect(work.editions).toHaveLength(1)
    expect(work.editions[0].holder).toBe('中國國家圖書館')
    expect(work.editions[0].href).toBe('https://example.org/unknown-book-nlc')
  })

  test('preserves exact-match precedence over substring matches and deduplicates URL-patched submissions', () => {
    const customStages = [{
      key: 'classics',
      works: [{
        title: '甲書',
        editions: [{ edition: '宋刻本', holder: 'Original', href: 'https://example.org/static', status: 'planned' }],
      }],
    }]
    const sub = {
      id: 'sub-3',
      stage: 'classics',
      title: '甲書',
      edition: '覆宋刻本',
      holder: 'Other',
      source_url: 'https://example.org/live',
      manifest_url: 'https://example.org/live',
      canonical_url: 'https://example.org/live',
      status: 'planned',
      created_at: '2026-12-19T00:00:00.000Z',
    }
    // Exact-label patch for 宋刻本 must not bleed onto live 覆宋刻本.
    const exactOnly = mergeSubmissions(customStages, [sub], null, [
      { target_type: 'edition', work_title: '甲書', edition_match: '宋刻本', op: 'patch', patch: { holder: 'Changed' }, updated_at: '2026-12-30T00:00:00.000Z' },
    ])
    expect(exactOnly[0].works[0].editions.find(e => e.edition === '宋刻本').holder).toBe('Changed')
    expect(exactOnly[0].works[0].editions.find(e => e.edition === '覆宋刻本').holder).toBe('Other')

    // Patching a live submission's href to match an existing static edition deduplicates it.
    const urlPatched = mergeSubmissions(customStages, [sub], null, [
      { target_type: 'edition', work_title: '甲書', edition_match: '覆宋刻本', op: 'patch', patch: { href: 'https://example.org/static' }, updated_at: '2026-12-30T00:00:00.000Z' },
    ])
    expect(urlPatched[0].works[0].editions).toHaveLength(1)
  })
})
