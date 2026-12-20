import { describe, expect, it } from 'bun:test'
import { codeCells, errorCase, formatErrorStamp, formatServerError, handleClientError, isChunkLoadError, isNetworkError, makeErrorRef, sampleCrops, suggestion, tryRecoverOnce } from '../src/lib/errorPage.js'

describe('the status code', () => {
  it('is drawn as three-by-five digits with a blank column between them', () => {
    const { columns, cells, lit } = codeCells(404)
    expect(columns).toBe(11)
    expect(cells.length).toBe(45)
    expect(lit).toBe(9 + 12 + 9)
    expect(cells.filter(cell => cell.lit).map(cell => cell.slot)).toEqual([...Array(lit).keys()])
    expect(cells.some(cell => cell.column % 4 === 0)).toBe(false)
  })
})

describe('an error', () => {
  it('is told by its status, its route and the connection', () => {
    expect(errorCase({ status: 404 })).toBe('notFound')
    expect(errorCase({ status: 404, routeId: '/[lang=locale]/crop/[id]' })).toBe('crop')
    for (const page of ['character', 'grapheme']) expect(errorCase({ status: 404, routeId: `/[lang=locale]/${page}/[code]` })).toBe('character')
    expect(errorCase({ status: 404, routeId: '/[lang=locale]/forms/[[family]]' })).toBe('forms')
    expect(errorCase({ status: 503, code: 'busy' })).toBe('busy')
    expect(errorCase({ status: 500 })).toBe('server')
    expect(errorCase({ status: 500, message: 'TypeError: Failed to fetch' })).toBe('load')
    expect(errorCase({ status: 500, message: 'Importing a module script failed.' })).toBe('load')
    expect(errorCase({ status: 500, message: 'error loading dynamically imported module: /_app/immutable/nodes/5.abc.js' })).toBe('load')
    expect(errorCase({ status: 404, online: false })).toBe('offline')
    expect(errorCase({ status: 500, message: 'TypeError: Failed to fetch', online: false })).toBe('offline')
    expect(errorCase({ status: 403 })).toBe('other')
  })

  it('distinguishes chunk-load and network errors from runtime errors', () => {
    expect(isChunkLoadError('Failed to fetch dynamically imported module: https://glyphatlas.org/_app/immutable/nodes/5.js')).toBe(true)
    expect(isChunkLoadError('Importing a module script failed.')).toBe(true)
    expect(isChunkLoadError('error loading dynamically imported module')).toBe(true)
    expect(isChunkLoadError('Unable to preload CSS for /_app/immutable/assets/0.abc.css')).toBe(true)
    expect(isChunkLoadError('Failed to load module script: Expected a JavaScript-or-Wasm module script')).toBe(true)
    expect(isChunkLoadError('TypeError: Failed to fetch')).toBe(false)
    expect(isNetworkError('TypeError: Load failed')).toBe(true)
    expect(isNetworkError('NetworkError when attempting to fetch resource.')).toBe(true)
    expect(isNetworkError('Importing a module script failed.')).toBe(true)
    expect(isNetworkError('Cannot read properties of undefined')).toBe(false)
  })
})

describe('client handleError policy', () => {
  const memoryStorage = () => {
    const map = new Map()
    return { getItem: k => map.get(k) ?? null, setItem: (k, v) => map.set(k, String(v)) }
  }

  it('preserves network error messages so errorCase classifies them as a failed load', () => {
    const out = handleClientError({
      error: new TypeError('Failed to fetch'),
      url: 'https://glyphatlas.org/zh-Hant/review',
      message: 'Internal Error',
      build: '1797507716146',
      ref: 'c-12345678',
    })
    expect(out).toEqual({ message: 'Failed to fetch', ref: 'c-12345678', source: 'client', reason: 'network', build: '1797507716146' })
    expect(errorCase({ status: 500, message: out.message })).toBe('load')
  })

  it('reloads once per (build, url) on stale chunks and recovers again after a later deploy', () => {
    const storage = memoryStorage()
    const reloaded = []
    const url = 'https://glyphatlas.org/zh-Hant/review'
    const err = new TypeError('Failed to fetch dynamically imported module: https://glyphatlas.org/_app/immutable/nodes/5.old.js')
    const first = handleClientError({ error: err, url, build: 'b1', online: true, storage, reload: href => reloaded.push(href), ref: 'c-1' })
    const second = handleClientError({ error: err, url, build: 'b1', online: true, storage, reload: href => reloaded.push(href), ref: 'c-2' })
    const nextDeploy = handleClientError({ error: err, url, build: 'b2', online: true, storage, reload: href => reloaded.push(href), ref: 'c-3' })
    expect(reloaded).toEqual([url, url])
    expect(first.reason).toBe('chunk')
    expect(nextDeploy.build).toBe('b2')
    expect(errorCase({ status: 500, message: first.message })).toBe('load')
    expect(errorCase({ status: 500, message: second.message })).toBe('load')
  })

  it('reloads once when an outdated client build hits a non-chunk error', () => {
    const storage = memoryStorage()
    const reloaded = []
    const url = 'https://glyphatlas.org/zh-Hans'
    const out = handleClientError({
      error: new TypeError('Cannot read properties of undefined'),
      url,
      build: 'b1',
      outdated: true,
      online: true,
      storage,
      reload: href => reloaded.push(href),
      ref: 'c-stale001',
    })
    expect(reloaded).toEqual([url])
    expect(out).toEqual({ message: 'Internal Error', ref: 'c-stale001', source: 'client', reason: 'stale', build: 'b1' })
  })

  it('does not reload during preload, when offline, or when sessionStorage is blocked', () => {
    const reloaded = []
    const url = 'https://glyphatlas.org/zh-Hant/review'
    const err = new TypeError('Importing a module script failed.')
    handleClientError({ error: err, url, build: 'b1', online: true, canRecover: false, storage: memoryStorage(), reload: href => reloaded.push(href) })
    handleClientError({ error: err, url, build: 'b1', online: false, canRecover: true, storage: memoryStorage(), reload: href => reloaded.push(href) })
    const blocked = { getItem() { throw new Error('denied') }, setItem() { throw new Error('denied') } }
    handleClientError({ error: err, url, build: 'b1', online: true, canRecover: true, storage: blocked, reload: href => reloaded.push(href) })
    expect(reloaded).toEqual([])
  })

  it('keeps the safe default message for ordinary runtime errors while attaching diagnostics', () => {
    const out = handleClientError({
      error: new TypeError('Cannot read properties of undefined'),
      url: 'https://glyphatlas.org/zh-Hant/review',
      message: 'Internal Error',
      build: 'b1',
      ref: 'c-deadbeef',
    })
    expect(out).toEqual({ message: 'Internal Error', ref: 'c-deadbeef', source: 'client', reason: 'runtime', build: 'b1' })
    expect(errorCase({ status: 500, message: out.message })).toBe('server')
  })

  it('tryRecoverOnce returns whether a reload fired', () => {
    const storage = memoryStorage()
    const reloaded = []
    expect(tryRecoverOnce({ url: 'https://glyphatlas.org/zh-Hans', build: 'b1', storage, reload: u => reloaded.push(u) })).toBe(true)
    expect(tryRecoverOnce({ url: 'https://glyphatlas.org/zh-Hans', build: 'b1', storage, reload: u => reloaded.push(u) })).toBe(false)
    expect(reloaded).toEqual(['https://glyphatlas.org/zh-Hans'])
  })
})

describe('server error formatting and diagnostic stamp', () => {
  it('captures status, ref, build, method, pathname, route, and error without query strings or headers', () => {
    const err = new Error('boom')
    const formatted = formatServerError({
      error: err,
      status: 500,
      ref: 'a6b5b84abde77635-NRT',
      build: '1797507716146',
      event: {
        request: { method: 'GET', headers: new Headers({ cookie: 'secret=1' }) },
        url: new URL('https://glyphatlas.org/zh-Hant/review?token=abc'),
        route: { id: '/[lang=locale]/review/[[grapheme=grapheme]]' },
      },
    })
    expect(formatted.status).toBe(500)
    expect(formatted.ref).toBe('a6b5b84abde77635-NRT')
    expect(formatted.build).toBe('1797507716146')
    expect(formatted.method).toBe('GET')
    expect(formatted.path).toBe('/zh-Hant/review')
    expect(formatted.route).toBe('/[lang=locale]/review/[[grapheme=grapheme]]')
    expect(formatted.error.name).toBe('Error')
    expect(formatted.error.message).toBe('boom')
    expect(JSON.stringify(formatted)).not.toContain('secret=1')
    expect(JSON.stringify(formatted)).not.toContain('token=abc')
  })

  it('formats a compact stamp only for 5xx errors', () => {
    expect(formatErrorStamp({ status: 404, error: { ref: 'x' }, build: '123' })).toBe(null)
    expect(formatErrorStamp({ status: 500, error: { source: 'server', ref: 'a6b5-NRT', build: '1797507716146' } }))
      .toBe('500 · server · v1797507716146 · a6b5-NRT')
    expect(formatErrorStamp({ status: 500, error: { source: 'client', reason: 'runtime', ref: 'c-01020304' }, build: '1797507716146' }))
      .toBe('500 · client/runtime · v1797507716146 · c-01020304')
    expect(makeErrorRef('s', () => 0)).toBe('s-00000000')
  })
})

describe('a missing address', () => {
  it('offers the character, sequence or crop it looks like', () => {
    expect(suggestion('/字')).toEqual({ kind: 'character', path: '/character/U+5B57', text: '字' })
    expect(suggestion('/glyph/u+5b57')).toEqual({ kind: 'character', path: '/character/U+5B57', text: '字' })
    expect(suggestion('/' + encodeURIComponent('か\u3099'))).toEqual({ kind: 'character', path: '/character/U+304B-U+3099', text: 'か\u3099' })
    expect(suggestion('/runs/' + encodeURIComponent('申候'))).toEqual({ kind: 'sequence', path: '/sequence/' + encodeURIComponent('申候'), text: '申候' })
    expect(suggestion('/crops/codh:200005598:x:B0001:C0118')).toEqual({ kind: 'crop', path: '/crop/' + encodeURIComponent('codh:200005598:x:B0001:C0118'), text: 'codh:200005598:x:B0001:C0118' })
    expect(suggestion('/corpus/codh:200005598:x:B0001:C0118')).toEqual({ kind: 'crop', path: '/crop/' + encodeURIComponent('codh:200005598:x:B0001:C0118'), text: 'codh:200005598:x:B0001:C0118' })
  })
  it('offers nothing for words, broken escapes or the page already tried', () => {
    for (const path of ['/', '/nope', '/about/team', '/%E0%A4%A', '/U+110000']) expect(suggestion(path)).toBe(null)
    expect(suggestion('/character/U+5B57', 'character')).toBe(null)
    expect(suggestion('/character/u+5b57', 'character')).toEqual({ kind: 'character', path: '/character/U+5B57', text: '字' })
    expect(suggestion('/grapheme/u+5b57', 'character')).toEqual({ kind: 'character', path: '/grapheme/U+5B57', text: '字' })
    expect(suggestion('/crop/ar:x:1', 'crop')).toBe(null)
  })
})

describe('the crops', () => {
  const crop = (id, image = `/atlas/media/${id}.webp`) => ({ id, image, label: 'ん' })
  const answers = {
    '/atlas/ngrams/2': { items: [{ text: 'んべ' }, { text: 'しや' }, { text: 'かし' }] },
    'んべ': { items: [{ crops: [crop('a'), crop('b')] }, { crops: [crop('a'), crop('c', null)] }] },
    'しや': { items: [{ crops: [crop('d'), crop('e')] }] },
  }
  const send = async path => {
    const url = new URL(path, 'https://glyphatlas.org')
    const body = url.pathname === '/atlas/runs' ? answers[url.searchParams.get('text')] : answers[url.pathname]
    expect(url.pathname === '/atlas/runs' ? url.searchParams.get('offset') : '0').toBe('0')
    return body ? Response.json(body) : new Response('{}', { status: 500 })
  }
  it('come from the first page of two frequent pairs, each once and with an image', async () => {
    const { crops, runs } = await sampleCrops({ send, random: () => 0.99 })
    expect(runs).toEqual(['んべ', 'しや'])
    expect(crops.map(c => c.id).sort()).toEqual(['a', 'b', 'd', 'e'])
    expect(crops.every(c => c.image)).toBe(true)
  })
  it('leave out a pair that cannot be read', async () => {
    const { crops, runs } = await sampleCrops({ send, random: () => 0 })
    expect(runs).toEqual(['しや'])
    expect(crops.map(c => c.id).sort()).toEqual(['d', 'e'])
  })
})
