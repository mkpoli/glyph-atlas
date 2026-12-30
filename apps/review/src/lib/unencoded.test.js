import { describe, expect, it } from 'bun:test'
import { filterByRcc, formatBatchTsv, lookupRcc, parseRccMatchRows, resolveRccBatch, unencodedQueryUrl } from './unencoded.js'

describe('unencoded helpers', () => {
  it('builds clean /api/unencoded query URLs', () => {
    expect(unencodedQueryUrl()).toBe('/api/unencoded')
    expect(unencodedQueryUrl({ sightings: '1', reviewed: 'unchecked', prefix: '⿰氵', after: '⿰氵A' }))
      .toBe('/api/unencoded?sightings=1&reviewed=unchecked&prefix=%E2%BF%B0%E6%B0%B5&after=%E2%BF%B0%E6%B0%B5A')
  })

  it('parses RCC match rows for codes, encoded char, and variant-of grapheme', () => {
    expect(parseRccMatchRows([
      { id: 6441, relations: [{ character: '脫', relationship: 'variant' }] },
    ])).toEqual({ codes: ['R+1929'], encoded: null, formOf: '脫' })
    expect(parseRccMatchRows([
      { id: 10, encoded: '滑', relations: [{ character: '滑', relationship: 'variant' }] },
    ])).toEqual({ codes: ['R+000A'], encoded: '滑', formOf: null })
    // Unifiable record does not carry a conflicting variant-of badge
    expect(parseRccMatchRows([
      { id: 11, relations: [{ character: '巖', relationship: 'unifiable' }, { character: '嵌', relationship: 'variant' }] },
    ])).toEqual({ codes: ['R+000B'], encoded: '巖', formOf: null })
  })

  it('filters loaded rows by resolved RCC status and excludes error/pending entries from missing', () => {
    const items = [{ ids: '⿰月兊' }, { ids: '⿰木火' }, { ids: '⿱艹𠂉' }, { ids: '㇯木一' }]
    const rcc = new Map([
      ['⿰月兊', { status: 'ok', codes: ['R+1929'], encoded: null, formOf: null }],
      ['⿰木火', { status: 'ok', codes: [], encoded: null, formOf: null }],
      ['⿱艹𠂉', { status: 'error', codes: [], encoded: null, formOf: null }],
    ])
    expect(filterByRcc(items, rcc, 'all').map(i => i.ids)).toEqual(['⿰月兊', '⿰木火', '⿱艹𠂉', '㇯木一'])
    expect(filterByRcc(items, rcc, 'in_rcc').map(i => i.ids)).toEqual(['⿰月兊'])
    expect(filterByRcc(items, rcc, 'missing').map(i => i.ids)).toEqual(['⿰木火'])
  })

  it('distinguishes confirmed RCC absence from errors and falls back to normalized IDS', async () => {
    const okEmpty = await lookupRcc('⿰木火', async () => new Response('[]', { status: 200 }))
    expect(okEmpty).toEqual({ status: 'ok', codes: [], encoded: null, formOf: null })
    const asked = []
    const fallbackHit = await lookupRcc('⿰⺘⿱翟又', async url => {
      asked.push(url)
      return url.includes(encodeURIComponent('⿰扌⿱翟又'))
        ? new Response(JSON.stringify([{ id: 6441, relations: [{ character: '摧', relationship: 'variant' }] }]), { status: 200 })
        : new Response('[]', { status: 200 })
    }, '⿰扌⿱翟又')
    expect(asked).toHaveLength(2)
    expect(fallbackHit).toEqual({ status: 'ok', codes: ['R+1929'], encoded: null, formOf: '摧' })
    const httpErr = await lookupRcc('⿰木火', async () => new Response('err', { status: 503 }))
    expect(httpErr).toEqual({ status: 'error', codes: [], encoded: null, formOf: null })
    // Partial failure (raw 200 [] + normalized 503) must return error, not confirmed absence
    let call = 0
    const partialErr = await lookupRcc('⿰⺘⿱翟又', async () => (++call === 1 ? new Response('[]', { status: 200 }) : new Response('err', { status: 503 })), '⿰扌⿱翟又')
    expect(partialErr).toEqual({ status: 'error', codes: [], encoded: null, formOf: null })
  })

  it('formats TSV handoff with variant_of, irg_codes, and prefilled rare.glyphatlas.org/new URLs', () => {
    const items = [{
      ids: '⿰⺘⿱翟又',
      normalized_ids: '⿰扌⿱翟又',
      grapheme: '脫',
      total_count: 3,
      checked_count: 2,
      irg: [{ code: 'WS2024-01234', url: 'https://hc.jsecs.org/irg/ws2024/app/index.php?id=01234', sources: ['GZ-1'] }],
      sample: { id: '3dh00001', document: 'hk:book1', title: 'Book One', page_id: 'hk:book1:p1', line_id: 'L2' },
    }]
    const rcc = new Map([['⿰⺘⿱翟又', { status: 'ok', codes: [], encoded: null, formOf: null }]])
    const tsv = formatBatchTsv(items, rcc, { origin: 'https://glyphatlas.org', loc: 'zh-Hant' })
    const lines = tsv.split('\n')
    expect(lines).toHaveLength(2)
    expect(lines[1]).toContain('⿰⺘⿱翟又\t脫\t3\t2\t\tWS2024-01234\t3dh00001\tBook One\thk:book1:p1\tL2')
    expect(lines[1]).toContain('https://rare.glyphatlas.org/zh-Hant/new?atlas_ids=')
    expect(lines[1]).toContain('atlas_crop=3dh00001')
  })

  it('resolves RCC lookups with bounded concurrency', async () => {
    let active = 0
    let peak = 0
    const seen = new Map()
    await resolveRccBatch([{ ids: '⿰AB' }, { ids: '⿰CD' }, { ids: '⿰EF' }, { ids: '⿰GH' }, { ids: '⿰AB' }], (ids, res) => seen.set(ids, res), {
      concurrency: 2,
      lookup: async ids => {
        active++
        peak = Math.max(peak, active)
        await new Promise(r => setTimeout(r, 5))
        active--
        return ids === '⿰AB' ? { status: 'ok', codes: ['R+0001'], encoded: null, formOf: null } : { status: 'ok', codes: [], encoded: null, formOf: null }
      },
    })
    expect(peak).toBeLessThanOrEqual(2)
    expect(seen.get('⿰AB')).toEqual({ status: 'ok', codes: ['R+0001'], encoded: null, formOf: null })
    expect(seen.get('⿰GH')).toEqual({ status: 'ok', codes: [], encoded: null, formOf: null })
  })
})
