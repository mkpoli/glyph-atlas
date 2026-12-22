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
})
