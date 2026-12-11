import { describe, expect, it } from 'bun:test'
import { codeCells, errorCase, formatServerError, handleClientError, isChunkLoadError, isNetworkError, sampleCrops, suggestion } from '../src/lib/errorPage.js'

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
    expect(errorCase({ status: 500, message: 'TypeError: Failed to fetch' })).toBe('offline')
    expect(errorCase({ status: 500, message: 'Importing a module script failed.' })).toBe('offline')
    expect(errorCase({ status: 500, message: 'error loading dynamically imported module: /_app/immutable/nodes/5.abc.js' })).toBe('offline')
    expect(errorCase({ status: 404, online: false })).toBe('offline')
    expect(errorCase({ status: 403 })).toBe('other')
  })

  it('distinguishes chunk-load and network errors from runtime errors', () => {
    expect(isChunkLoadError('Failed to fetch dynamically imported module: https://glyphatlas.org/_app/immutable/nodes/5.js')).toBe(true)
    expect(isChunkLoadError('Importing a module script failed.')).toBe(true)
    expect(isChunkLoadError('error loading dynamically imported module')).toBe(true)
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

  it('preserves network error messages so errorCase classifies them as offline', () => {
    const out = handleClientError({
      error: new TypeError('Failed to fetch'),
      url: 'https://glyphatlas.org/zh-Hant/review',
      message: 'Internal Error',
    })
    expect(out).toEqual({ message: 'Failed to fetch' })
    expect(errorCase({ status: 500, message: out.message })).toBe('offline')
  })

  it('reloads once on a stale chunk error when online and guards against loops', () => {
    const storage = memoryStorage()
    const reloaded = []
    const url = 'https://glyphatlas.org/zh-Hant/review'
    const err = new TypeError('Failed to fetch dynamically imported module: https://glyphatlas.org/_app/immutable/nodes/5.old.js')
    const first = handleClientError({ error: err, url, online: true, storage, reload: href => reloaded.push(href) })
    const second = handleClientError({ error: err, url, online: true, storage, reload: href => reloaded.push(href) })
    expect(reloaded).toEqual([url])
    expect(errorCase({ status: 500, message: first.message })).toBe('offline')
    expect(errorCase({ status: 500, message: second.message })).toBe('offline')
  })

  it('does not reload during preload, when offline, or when sessionStorage is blocked', () => {
    const reloaded = []
    const url = 'https://glyphatlas.org/zh-Hant/review'
    const err = new TypeError('Importing a module script failed.')
    handleClientError({ error: err, url, online: true, canRecover: false, storage: memoryStorage(), reload: href => reloaded.push(href) })
    handleClientError({ error: err, url, online: false, canRecover: true, storage: memoryStorage(), reload: href => reloaded.push(href) })
    const blocked = { getItem() { throw new Error('denied') }, setItem() { throw new Error('denied') } }
    handleClientError({ error: err, url, online: true, canRecover: true, storage: blocked, reload: href => reloaded.push(href) })
    expect(reloaded).toEqual([])
  })

  it('keeps the safe default message for ordinary runtime errors', () => {
    const out = handleClientError({
      error: new TypeError('Cannot read properties of undefined'),
      url: 'https://glyphatlas.org/zh-Hant/review',
      message: 'Internal Error',
    })
    expect(out).toEqual({ message: 'Internal Error' })
    expect(errorCase({ status: 500, message: out.message })).toBe('server')
  })
})

describe('server error formatting', () => {
  it('captures status, method, pathname, route, and error without query strings or headers', () => {
    const err = new Error('boom')
    const formatted = formatServerError({
      error: err,
      status: 500,
      event: {
        request: { method: 'GET', headers: new Headers({ cookie: 'secret=1' }) },
        url: new URL('https://glyphatlas.org/zh-Hant/review?token=abc'),
        route: { id: '/[lang=locale]/review/[[grapheme=grapheme]]' },
      },
    })
    expect(formatted.status).toBe(500)
    expect(formatted.method).toBe('GET')
    expect(formatted.path).toBe('/zh-Hant/review')
    expect(formatted.route).toBe('/[lang=locale]/review/[[grapheme=grapheme]]')
    expect(formatted.error.name).toBe('Error')
    expect(formatted.error.message).toBe('boom')
    expect(JSON.stringify(formatted)).not.toContain('secret=1')
    expect(JSON.stringify(formatted)).not.toContain('token=abc')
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
