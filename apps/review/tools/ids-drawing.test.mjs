import { describe, expect, it } from 'bun:test'
import { createHash } from 'node:crypto'
import { drawn, loadDrawing } from '../src/lib/ids.js'

// A stand-in for fetch: a drawing loads with 200 image/svg+xml unless its URL is listed as missing (204).
const requested = [], missing = new Set()
globalThis.fetch = async url => {
  requested.push(url)
  if (missing.has(url)) return new Response(null, { status: 204 })
  return new Response('<svg xmlns="http://www.w3.org/2000/svg"/>', { status: 200, headers: { 'content-type': 'image/svg+xml' } })
}
const address = text => `/atlas/ids/${createHash('sha256').update(text.normalize('NFC')).digest('hex')}.svg?optional=1`

describe('a description drawing', () => {
  it('is served under the sha256 of the NFC text and loads once a page', async () => {
    expect(drawn('⿰亻⿱七木')).toBeUndefined()
    const [first, second] = await Promise.all([loadDrawing('⿰亻⿱七木'), loadDrawing('⿰亻⿱七木')])
    expect(first).toBe(address('⿰亻⿱七木'))
    expect(second).toBe(first)
    expect(await loadDrawing('⿰亻⿱七木')).toBe(first)
    expect(drawn('⿰亻⿱七木')).toBe(first)
    expect(requested.filter(url => url === first)).toHaveLength(1)
  })
  it('is null where none is made, and is not asked for again', async () => {
    missing.add(address('⿱龴疋'))
    expect(await loadDrawing('⿱龴疋')).toBeNull()
    expect(await loadDrawing('⿱龴疋')).toBeNull()
    expect(drawn('⿱龴疋')).toBeNull()
    expect(requested.filter(url => url === address('⿱龴疋'))).toHaveLength(1)
  })
})
