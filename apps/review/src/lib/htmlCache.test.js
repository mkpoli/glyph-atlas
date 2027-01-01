import { describe, expect, test } from 'bun:test'
import {
  DYNAMIC_HTML_EDGE_TTL_SECONDS,
  HTML_EDGE_TTL_SECONDS,
  htmlCacheKey,
  htmlEdgeTtlSeconds,
  isCacheableHtmlRequest,
  isCacheableHtmlResponse,
  toClientHitResponse,
  toEdgeCachedResponse,
} from './htmlCache.js'

const req = (url = 'https://glyphatlas.org/zh-Hant/books', init = {}) => new Request(url, init)

describe('htmlCache', () => {
  test('allows anonymous GET requests on public deterministic routes', () => {
    for (const path of ['/books', '/books/hl:123', '/pages/hl:123:1', '/crop/ze0003k', '/character/一', '/forms', '/forms/abc', '/roadmap', '/ranking', '/changelog']) {
      expect(isCacheableHtmlRequest(req(), path)).toBe(true)
    }
  })

  test('rejects signed-in, recent-writer, authorized, non-GET, and private/dynamic routes', () => {
    expect(isCacheableHtmlRequest(req('https://glyphatlas.org/zh-Hant/books', { method: 'POST' }), '/books')).toBe(false)
    expect(isCacheableHtmlRequest(req('https://glyphatlas.org/zh-Hant/books', { headers: { cookie: '__Secure-better-auth.session_token=abc' } }), '/books')).toBe(false)
    expect(isCacheableHtmlRequest(req('https://glyphatlas.org/zh-Hant/books', { headers: { cookie: 'atlas.theme=dark; atlas-wrote=1' } }), '/books')).toBe(false)
    expect(isCacheableHtmlRequest(req('https://glyphatlas.org/zh-Hant/books', { headers: { authorization: 'Bearer tok' } }), '/books')).toBe(false)
    expect(isCacheableHtmlRequest(req('https://glyphatlas.org/zh-Hant/books/__data.json?x-sveltekit-invalidated=11'), '/books')).toBe(false)
    for (const path of ['/', '/account', '/admin', '/favourites', '/review', '/sign-in', '/history', '/flagged', '/books/__data.json']) {
      expect(isCacheableHtmlRequest(req(), path)).toBe(false)
    }
  })

  test('leaves the collection out, whose first rows follow the reader\'s own cookie', () => {
    expect(isCacheableHtmlRequest(req('https://glyphatlas.org/en/?work=a', { headers: { cookie: 'atlas.hideReviewed=1' } }), '/')).toBe(false)
    expect(isCacheableHtmlRequest(req('https://glyphatlas.org/en?work=a'), '/')).toBe(false)
  })

  test('allows non-auth preference cookies (theme, typeface, fontSource, locale)', () => {
    const r = req('https://glyphatlas.org/zh-Hant/books', { headers: { cookie: 'atlas.theme=dark; atlas.typeface=serif; atlas.fontSource=system; atlas.locale=zh-Hant' } })
    expect(isCacheableHtmlRequest(r, '/books')).toBe(true)
  })

  test('isolates cache keys by buildVersion, pubVersion, theme, typeface, fontSource, pathname, and search', () => {
    const base = { theme: 'system', typeface: 'sans', fontSource: 'web', buildVersion: 'b1', pubVersion: 'p1' }
    const u1 = new URL('https://glyphatlas.org/zh-Hant/pages/hl:1:1?crop=a')
    const u2 = new URL('https://glyphatlas.org/zh-Hant/pages/hl:1:1?crop=b')
    const k1 = htmlCacheKey(u1, base).url
    expect(k1).not.toBe(htmlCacheKey(u2, base).url)
    expect(k1).not.toBe(htmlCacheKey(u1, { ...base, theme: 'dark' }).url)
    expect(k1).not.toBe(htmlCacheKey(u1, { ...base, typeface: 'serif' }).url)
    expect(k1).not.toBe(htmlCacheKey(u1, { ...base, fontSource: 'system' }).url)
    expect(k1).not.toBe(htmlCacheKey(u1, { ...base, fontSource: 'browser' }).url)
    expect(k1).not.toBe(htmlCacheKey(u1, { ...base, buildVersion: 'b2' }).url)
    expect(k1).not.toBe(htmlCacheKey(u1, { ...base, pubVersion: 'p2' }).url)
  })

  test('only caches 200 text/html responses without set-cookie', () => {
    expect(isCacheableHtmlResponse(new Response('<html/>', { status: 200, headers: { 'content-type': 'text/html; charset=utf-8' } }))).toBe(true)
    expect(isCacheableHtmlResponse(new Response('<html/>', { status: 404, headers: { 'content-type': 'text/html' } }))).toBe(false)
    expect(isCacheableHtmlResponse(new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } }))).toBe(false)
    expect(isCacheableHtmlResponse(new Response('<html/>', { status: 200, headers: { 'content-type': 'text/html', 'set-cookie': 'a=1' } }))).toBe(false)
  })

  test('stores with default 21600s public max-age and serves hits with private, no-cache and x-html-cache: HIT', async () => {
    expect(HTML_EDGE_TTL_SECONDS).toBe(21600)
    expect(DYNAMIC_HTML_EDGE_TTL_SECONDS).toBe(300)
    const orig = new Response('<html>ok</html>', { status: 200, headers: { 'content-type': 'text/html', 'cache-control': 'private, no-cache' } })
    const stored = toEdgeCachedResponse(orig)
    expect(stored.headers.get('cache-control')).toBe('public, max-age=21600')
    const dynamicStored = toEdgeCachedResponse(new Response('<html>ok</html>', { status: 200, headers: { 'content-type': 'text/html' } }), htmlEdgeTtlSeconds('/changelog'))
    expect(dynamicStored.headers.get('cache-control')).toBe('public, max-age=300')
    const hit = toClientHitResponse(stored)
    expect(hit.headers.get('cache-control')).toBe('private, no-cache')
    expect(hit.headers.get('x-html-cache')).toBe('HIT')
    expect(await hit.text()).toBe('<html>ok</html>')
  })

  test('uses 300s edge TTL for non-pubVersion dynamic routes and 21600s for pubVersion-keyed routes', () => {
    for (const path of ['/changelog', '/roadmap', '/ranking', '/timeline']) {
      expect(htmlEdgeTtlSeconds(path)).toBe(300)
    }
    for (const path of ['/books', '/books/hl:123', '/pages/hl:123:1', '/crop/ze0003k', '/character/一', '/forms', '/forms/abc', '/datasets', '/blog']) {
      expect(htmlEdgeTtlSeconds(path)).toBe(21600)
    }
  })
})
