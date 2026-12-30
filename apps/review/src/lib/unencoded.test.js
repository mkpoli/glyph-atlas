import { describe, expect, it } from 'bun:test'
import { filterByRcc, formatBatchTsv, lookupRcc, resolveRccBatch, unencodedQueryUrl } from './unencoded.js'

describe('unencoded helpers', () => {
  it('builds clean /api/unencoded query URLs', () => {
    expect(unencodedQueryUrl()).toBe('/api/unencoded')
    expect(unencodedQueryUrl({ sightings: '1', reviewed: 'unchecked', prefix: '⿰氵', after: '⿰氵A' }))
      .toBe('/api/unencoded?sightings=1&reviewed=unchecked&prefix=%E2%BF%B0%E6%B0%B5&after=%E2%BF%B0%E6%B0%B5A')
  })

  it('filters loaded rows by resolved RCC status and excludes error/pending entries from missing', () => {
    const items = [{ ids: '⿰月兊' }, { ids: '⿰木火' }, { ids: '⿱艹𠂉' }, { ids: '㇯木一' }]
    const rcc = new Map([
      ['⿰月兊', { status: 'ok', codes: ['R+1929'] }],
      ['⿰木火', { status: 'ok', codes: [] }],
      ['⿱艹𠂉', { status: 'error', codes: [] }],
    ])
    expect(filterByRcc(items, rcc, 'all').map(i => i.ids)).toEqual(['⿰月兊', '⿰木火', '⿱艹𠂉', '㇯木一'])
    expect(filterByRcc(items, rcc, 'in_rcc').map(i => i.ids)).toEqual(['⿰月兊'])
    expect(filterByRcc(items, rcc, 'missing').map(i => i.ids)).toEqual(['⿰木火'])
  })

  it('distinguishes confirmed RCC absence from network/HTTP errors in lookupRcc', async () => {
    const okEmpty = await lookupRcc('⿰木火', async () => new Response('[]', { status: 200 }))
    expect(okEmpty).toEqual({ status: 'ok', codes: [] })
    const okHit = await lookupRcc('⿰月兊', async () => new Response(JSON.stringify([{ id: 6441 }]), { status: 200 }))
    expect(okHit).toEqual({ status: 'ok', codes: ['R+1929'] })
    const httpErr = await lookupRcc('⿰木火', async () => new Response('err', { status: 503 }))
    expect(httpErr).toEqual({ status: 'error', codes: [] })
    const netErr = await lookupRcc('⿰木火', async () => { throw new Error('offline') })
    expect(netErr).toEqual({ status: 'error', codes: [] })
  })

  it('formats TSV handoff with prefilled rare.glyphatlas.org/new URLs', () => {
    const items = [{
      ids: '⿰月兊',
      grapheme: '脫',
      total_count: 3,
      checked_count: 2,
      sample: { id: '3dh00001', document: 'hk:book1', title: 'Book One', page_id: 'hk:book1:p1', line_id: 'L2' },
    }]
    const rcc = new Map([['⿰月兊', { status: 'ok', codes: [] }]])
    const tsv = formatBatchTsv(items, rcc, { origin: 'https://glyphatlas.org', loc: 'zh-Hant' })
    const lines = tsv.split('\n')
    expect(lines).toHaveLength(2)
    expect(lines[1]).toContain('⿰月兊\t3\t2\t\t3dh00001\tBook One\thk:book1:p1\tL2')
    expect(lines[1]).toContain('https://rare.glyphatlas.org/zh-Hant/new?atlas_ids=')
    expect(lines[1]).toContain('atlas_crop=3dh00001')
  })

  it('resolves RCC lookups with bounded concurrency', async () => {
    let active = 0
    let peak = 0
    const seen = new Map()
    await resolveRccBatch(['⿰AB', '⿰CD', '⿰EF', '⿰GH', '⿰AB'], (ids, res) => seen.set(ids, res), {
      concurrency: 2,
      lookup: async ids => {
        active++
        peak = Math.max(peak, active)
        await new Promise(r => setTimeout(r, 5))
        active--
        return ids === '⿰AB' ? { status: 'ok', codes: ['R+0001'] } : { status: 'ok', codes: [] }
      },
    })
    expect(peak).toBeLessThanOrEqual(2)
    expect(seen.get('⿰AB')).toEqual({ status: 'ok', codes: ['R+0001'] })
    expect(seen.get('⿰GH')).toEqual({ status: 'ok', codes: [] })
  })
})
