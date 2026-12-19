import { describe, expect, it } from 'bun:test'
import { REPAIR_COOKIE, repairAssetCache } from './assetCache'

const request = (path: string, cookie = '') => new Request('https://glyphatlas.org' + path, { headers: cookie ? { cookie } : {} })
const missing = () => new Response(null, { status: 404, headers: { 'cache-control': 'public, immutable, max-age=31536000', 'x-robots-tag': 'noindex' } })
const page = () => new Response('<h1>Atlas</h1>', { status: 200, headers: { 'content-type': 'text/html; charset=utf-8', 'cache-control': 'private, no-cache' } })

describe('repairAssetCache', () => {
  it('keeps a missing built file out of every cache', async () => {
    const response = repairAssetCache(request('/_app/immutable/chunks/gone.js'), missing())
    expect([response.status, response.headers.get('cache-control'), response.headers.get('x-robots-tag')]).toEqual([404, 'no-store', 'noindex'])
    expect(await response.text()).toBe('')
  })

  it('leaves a built file that was found, and another missing file, alone', () => {
    const found = new Response('export {}', { status: 200, headers: { 'cache-control': 'public, immutable, max-age=31536000' } })
    expect(repairAssetCache(request('/_app/immutable/chunks/a.js'), found).headers.get('cache-control')).toBe('public, immutable, max-age=31536000')
    const other = repairAssetCache(request('/missing.png'), missing())
    expect(other.headers.get('cache-control')).toBe('public, immutable, max-age=31536000')
  })

  it('asks a browser once to drop its cache when it opens a page', () => {
    const first = repairAssetCache(request('/en/forms'), page())
    expect([first.headers.get('clear-site-data'), first.headers.get('set-cookie')]).toEqual(['"cache"', `${REPAIR_COOKIE}=1; Path=/; Max-Age=31536000; SameSite=Lax; Secure; HttpOnly`])
    expect(first.headers.get('cache-control')).toBe('private, no-cache')
    const again = repairAssetCache(request('/en/forms', `${REPAIR_COOKIE}=1`), page())
    expect(again.headers.has('clear-site-data')).toBe(false)
    expect(again.headers.has('set-cookie')).toBe(false)
  })

  it('does not touch JSON, error pages, or responses that set their own cookie', () => {
    const json = new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } })
    expect(repairAssetCache(request('/layers/ids?c=丸'), json).headers.has('clear-site-data')).toBe(false)
    const error = new Response('<h1>Not found</h1>', { status: 404, headers: { 'content-type': 'text/html' } })
    expect(repairAssetCache(request('/en/missing'), error).headers.has('clear-site-data')).toBe(false)
    const auth = new Response('<h1>Signed in</h1>', { status: 200, headers: { 'content-type': 'text/html', 'set-cookie': 'better-auth.session=abc; Path=/' } })
    const untouched = repairAssetCache(request('/en/sign-in'), auth)
    expect([untouched.headers.get('set-cookie'), untouched.headers.has('clear-site-data')]).toEqual(['better-auth.session=abc; Path=/', false])
  })
})
