import { afterAll, beforeAll, describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { figureInfo } from './figures.js'

describe('a sequence whose Sans glyphs look like the plain character', () => {
  const saved = { fetch: globalThis.fetch, FontFace: globalThis.FontFace, document: globalThis.document }
  const answers = {
    '/fonts/mj/figures.json': { files: [['mj-figures-08', 0x4D34, 0x4EB6]] },
    '/fonts/mj/mj-figures-08.json': {
      交: [['交\u{E0102}', 'MJ006467', true, '⿱亠父'], ['交\u{E0104}', 'MJ006469', false, '⿱亠父']],
      丈: [['丈\u{E0102}', 'MJ006303', true, '⿻𠂇乀'], ['丈\u{E0103}', 'MJ006304', false, '⿻𠂇乀']],
    },
    '/fonts/ivd-sans/index.json': { files: [['regional-00', 0x4E08, 0x4E08], ['regional-02', 0x65A7, 0x65A7]], blocks: ['13', '19'] },
    '/fonts/ivd-sans/map-13.json': { '4EA4:4': ['x', '', ''], '4E08:1': ['h', 'regional-00', 'Noto Sans cut'], '4E08:3': ['h', 'regional-00', 'Noto Sans cut'] },
    '/fonts/ivd-sans/map-19.json': { '65A7:0': ['h', 'regional-02', 'Noto Sans cut'] },
  }
  beforeAll(() => {
    globalThis.fetch = async url => {
      const s = String(url)
      const body = answers[s] ?? (s.includes('/figures/04e.json') ? { '4EA4': [0, 1, 4] } : s.includes('/figures/065.json') ? { '65A7': [0, 1] } : null)
      return body ? new Response(JSON.stringify(body)) : new Response('', { status: 404 })
    }
    globalThis.FontFace = class { load() { return Promise.resolve(this) } }
    globalThis.document = { fonts: { add() {}, delete() {} } }
  })
  afterAll(() => Object.assign(globalThis, saved))

  test('draws an x entry from its Serif figure', async () => {
    const info = await figureInfo('交\u{E0104}')
    expect(info.sansHidden).toBe(true)
    expect(info.sansFont).toBeNull()
    expect(info.sans).toBe('MJ Figures')
    expect(info.mj).toBe('MJ006469')
  })

  test('draws 丈 E0101 and E0103 in Sans from a Noto Sans cut', async () => {
    for (const selector of ['\u{E0101}', '\u{E0103}']) {
      const info = await figureInfo(`丈${selector}`)
      expect(info.sansHidden).toBe(false)
      expect(info.sansFont).toBe('Atlas Sans Regional')
      expect(info.sansSource).toBe('Noto Sans cut')
      expect(info.sans).toBe('Atlas Sans Regional')
    }
    expect((await figureInfo('丈\u{E0103}')).mj).toBe('MJ006304')
  })

  test('prefers a Noto Sans cut override over a blind direct Atlas Sans Figures IVS', async () => {
    const info = await figureInfo('斧\u{E0100}')
    expect(info.sansHidden).toBe(false)
    expect(info.sansFont).toBe('Atlas Sans Regional')
    expect(info.sansSource).toBe('Noto Sans cut')
    expect(info.sans).toBe('Atlas Sans Regional')
  })

  test('maps 交 E0104 and 廷 E0104 to Noto Sans cuts and 肺 E0101 to native Noto Sans regional in the built Sans index', () => {
    const map = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-13.json', import.meta.url), 'utf8'))
    expect(map['4EA4:4']?.[0]).toBe('h')
    expect(map['4EA4:4']?.[2]).toBe('Noto Sans cut')
    expect(map['4E08:1']?.[0]).toBe('h')
    expect(map['4E08:1']?.[2]).toBe('Noto Sans cut')
    expect(map['4E08:3']?.[0]).toBe('h')
    expect(map['4E08:3']?.[2]).toBe('Noto Sans cut')
    const laterMap = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-17.json', import.meta.url), 'utf8'))
    expect(laterMap['5EF7:4']?.[0]).toBe('h')
    expect(laterMap['5EF7:4']?.[2]).toBe('Noto Sans cut')
    const regionalMap = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-20.json', import.meta.url), 'utf8'))
    expect(regionalMap['80BA:1']?.[0]).toBe('r')
    expect(regionalMap['80BA:1']?.[2]).toBe('SC/KR')
  })

  test('maps 更-family returning-hook IVSs to Noto Sans cuts and 粳 E0102 to plain JP char', () => {
    const map19 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-19.json', import.meta.url), 'utf8'))
    expect(map19['66F4:1']?.[0]).toBe('h')
    expect(map19['66F4:1']?.[2]).toBe('Noto Sans cut')
    expect(map19['66F4:3']?.[0]).toBe('h')
    const map1f = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-1f.json', import.meta.url), 'utf8'))
    expect(map1f['7CB3:0']?.[0]).toBe('h')
    expect(map1f['7CB3:0']?.[2]).toBe('Noto Sans cut')
    expect(map1f['7CB3:1']?.[0]).toBe('h')
    expect(map1f['7CB3:2']?.[0]).toBe('c')
    expect(map1f['7CB3:2']?.[1]).toBe('粳')
    const map20 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-20.json', import.meta.url), 'utf8'))
    expect(map20['8384:0']?.[0]).toBe('h')
    expect(map20['8384:0']?.[2]).toBe('Noto Sans cut')
  })

  test('maps 啫/琽/蝫 dotted 者 IVSs to Noto Sans cuts and no-dot 者 counterparts to plain JP char', () => {
    const map15 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-15.json', import.meta.url), 'utf8'))
    expect(map15['556B:1']?.[0]).toBe('h')
    expect(map15['556B:1']?.[2]).toBe('Noto Sans cut')
    expect(map15['556B:0']?.[0]).toBe('c')
    expect(map15['556B:0']?.[1]).toBe('啫')
    const map1d = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-1d.json', import.meta.url), 'utf8'))
    expect(map1d['743D:0']?.[0]).toBe('h')
    expect(map1d['743D:0']?.[2]).toBe('Noto Sans cut')
    expect(map1d['743D:1']?.[0]).toBe('c')
    expect(map1d['743D:1']?.[1]).toBe('琽')
    const map21 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-21.json', import.meta.url), 'utf8'))
    expect(map21['876B:0']?.[0]).toBe('h')
    expect(map21['876B:0']?.[2]).toBe('Noto Sans cut')
    expect(map21['876B:1']?.[0]).toBe('c')
    expect(map21['876B:1']?.[1]).toBe('蝫')
  })

  test('maps 誕 returning-hook 廴 IVSs to Noto Sans cuts', () => {
    const map22 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-22.json', import.meta.url), 'utf8'))
    expect(map22['8A95:1']?.[0]).toBe('h')
    expect(map22['8A95:1']?.[2]).toBe('Noto Sans cut')
    expect(map22['8A95:5']?.[0]).toBe('h')
  })

  test('maps 隻 and 雙 returning-hook 又 IVSs to Noto Sans cuts', () => {
    const map25 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-25.json', import.meta.url), 'utf8'))
    expect(map25['96BB:1']?.[0]).toBe('h')
    expect(map25['96BB:1']?.[2]).toBe('Noto Sans cut')
    expect(map25['96BB:3']?.[0]).toBe('h')
    expect(map25['96D9:1']?.[0]).toBe('h')
    expect(map25['96D9:1']?.[2]).toBe('Noto Sans cut')
    expect(map25['96D9:2']?.[0]).toBe('h')
  })

  test('maps 𧃰 E0103 crossing 夊 to Noto Sans cut and E0102 non-crossing 夂 to plain JP char', () => {
    const map9c = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-9c.json', import.meta.url), 'utf8'))
    expect(map9c['270F0:3']?.[0]).toBe('h')
    expect(map9c['270F0:3']?.[2]).toBe('Noto Sans cut')
    expect(map9c['270F0:2']?.[0]).toBe('c')
    expect(map9c['270F0:2']?.[1]).toBe('𧃰')
  })

  test('maps 夐 E0103 and 朡 E0101 crossing 夊 to Noto Sans cuts and 朡 E0100 non-crossing 夂 to plain JP char', () => {
    const map16 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-16.json', import.meta.url), 'utf8'))
    expect(map16['5910:3']?.[0]).toBe('h')
    expect(map16['5910:3']?.[2]).toBe('Noto Sans cut')
    const map19 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-19.json', import.meta.url), 'utf8'))
    expect(map19['6721:1']?.[0]).toBe('h')
    expect(map19['6721:1']?.[2]).toBe('Noto Sans cut')
    expect(map19['6721:0']?.[0]).toBe('c')
    expect(map19['6721:0']?.[1]).toBe('朡')
  })

  test('maps 靑 (円) IVSs for 䝼/埥/碃/輤/𩇕 to Noto Sans cuts and 月 counterparts to plain JP char', () => {
    const cases = [
      ['11', '477C:0', '477C:1', '䝼'],
      ['15', '57E5:0', '57E5:1', '埥'],
      ['1e', '7883:0', '7883:1', '碃'],
      ['23', '8F24:1', '8F24:0', '輤'],
      ['a4', '291D5:0', '291D5:1', '𩇕'],
    ]
    for (const [blk, yuanKey, yueKey, ch] of cases) {
      const map = JSON.parse(readFileSync(new URL(`../../static/fonts/ivd-sans/map-${blk}.json`, import.meta.url), 'utf8'))
      expect(map[yuanKey]?.[0]).toBe('h')
      expect(map[yuanKey]?.[2]).toBe('Noto Sans cut')
      expect(map[yueKey]?.[0]).toBe('c')
      expect(map[yueKey]?.[1]).toBe(ch)
    }
  })

  test('maps 吿 (piercing 牛, disconnected) and 告 (non-piercing) IVSs for 㬶/勂/峼/悎/祰 cleanly', () => {
    const cases = [
      ['0e', '3B36:0', '3B36:1', '㬶'],
      ['14', '52C2:0', '52C2:1', '勂'],
      ['17', '5CFC:0', '5CFC:1', '峼'],
      ['1e', '7970:0', '7970:3', '祰'],
    ]
    for (const [blk, gaoKey, plainKey, ch] of cases) {
      const map = JSON.parse(readFileSync(new URL(`../../static/fonts/ivd-sans/map-${blk}.json`, import.meta.url), 'utf8'))
      expect(map[gaoKey]?.[0]).toBe('h')
      expect(map[gaoKey]?.[2]).toBe('Noto Sans cut')
      expect(map[plainKey]?.[0]).toBe('c')
      expect(map[plainKey]?.[1]).toBe(ch)
    }
    const map18 = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-18.json', import.meta.url), 'utf8'))
    expect(map18['608E:2']?.[0]).toBe('h')
    expect(map18['608E:2']?.[2]).toBe('Noto Sans cut')
  })
})
