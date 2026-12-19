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
    '/fonts/ivd-sans/index.json': { files: [], blocks: ['13'] },
    '/fonts/ivd-sans/map-13.json': { '4EA4:4': ['x', '', ''], '4E08:3': ['x', '', ''] },
  }
  beforeAll(() => {
    globalThis.fetch = async url => {
      const body = answers[String(url)] ?? (String(url).includes('/figures/04e.json') ? { '4EA4': [0, 1, 4] } : null)
      return body ? new Response(JSON.stringify(body)) : new Response('', { status: 404 })
    }
    globalThis.FontFace = class { load() { return Promise.resolve(this) } }
    globalThis.document = { fonts: { add() {}, delete() {} } }
  })
  afterAll(() => Object.assign(globalThis, saved))

  test('draws 交 E0104 from its Serif figure', async () => {
    const info = await figureInfo('交\u{E0104}')
    expect(info.sansHidden).toBe(true)
    expect(info.sansFont).toBeNull()
    expect(info.sans).toBe('MJ Figures')
    expect(info.mj).toBe('MJ006469')
  })

  test('draws 丈 E0103 from its MJ figure', async () => {
    const info = await figureInfo('丈\u{E0103}')
    expect(info.sansHidden).toBe(true)
    expect(info.sansFont).toBeNull()
    expect(info.sans).toBe('MJ Figures')
    expect(info.mj).toBe('MJ006304')
  })

  test('marks 丈 E0103 looks-plain in the built Sans index', () => {
    const map = JSON.parse(readFileSync(new URL('../../static/fonts/ivd-sans/map-13.json', import.meta.url), 'utf8'))
    expect(map['4E08:3']).toEqual(['x', '', ''])
  })
})
