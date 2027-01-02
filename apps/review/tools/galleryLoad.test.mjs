import { describe, expect, it, mock } from 'bun:test'

mock.module('../src/lib/i18n.svelte.js', () => ({ t: key => key, localize: (p, lang) => `/${lang}${p}`, formatNumber: String, number: String }))
mock.module('../src/lib/busy.svelte.js', () => ({ busy: { reads: 0 }, isBusy: () => false, isPaused: () => false, isReload: () => false, pausedFetch: fetch, backoff: () => 0, retryAfter: () => 0, pause: () => Promise.resolve(), waitOut: () => Promise.resolve() }))
mock.module('../src/lib/outbox.svelte.js', () => ({ anyKept: () => false, deliver: () => {}, keep: () => {}, keepable: () => false, offline: () => false, useSender: () => {} }))
const { inferFormGrapheme, loadFormGallery } = await import('../src/lib/galleryLoad.js')

describe('inferFormGrapheme', () => {
  it('picks the most frequent grapheme among form crops', () => {
    expect(inferFormGrapheme({
      id: 'fm:1',
      scheme: 'ivs',
      form: '說\u{E0102}',
      items: [
        { id: '1', grapheme: 'U+8AAC', code_point: 'U+8AAA' },
        { id: '2', grapheme: 'U+8AAC', code_point: 'U+8AAA' },
        { id: '3', grapheme: 'U+8AAA', code_point: 'U+8AAA' },
      ],
    })).toBe('U+8AAC')
  })

  it('falls back to item code_point when grapheme is absent', () => {
    expect(inferFormGrapheme({
      id: 'fm:2',
      scheme: 'ids',
      form: '⿰言兌',
      items: [{ id: '1', code_point: 'U+8AAA' }],
    })).toBe('U+8AAA')
  })

  it('falls back to base character for an IVS form with no crops', () => {
    expect(inferFormGrapheme({
      id: 'fm:3',
      scheme: 'ivs',
      form: '說\u{E0102}',
      items: [],
    })).toBe('U+8AAA')
  })

  it('returns empty string for an unattached IDS form with no crops', () => {
    expect(inferFormGrapheme({
      id: 'fm:4',
      scheme: 'ids',
      form: '⿱日𤴓',
      items: [],
    })).toBe('')
  })
})

describe('loadFormGallery', () => {
  it('loads the inferred grapheme card and splits local and corpus form crops', async () => {
    const requested = []
    const fetch = async url => {
      requested.push(String(url))
      if (String(url).startsWith('/atlas/forms/form/')) {
        return Response.json({
          id: 'fm:abc',
          scheme: 'ivs',
          form: '說\u{E0102}',
          count: 2,
          items: [
            { id: 'c1', origin: 'corpus', grapheme: 'U+8AAC', code_point: 'U+8AAA', char: '說', label: '說' },
            { id: 'l1', origin: 'collection', grapheme: 'U+8AAC', code_point: 'U+8AAA', char: '說', label: '說' },
          ],
        })
      }
      if (String(url).startsWith('/layers/characters/U%2B8AAC')) {
        return Response.json({
          char: '説',
          code_point: 'U+8AAC',
          grapheme: { char: '説', code_point: 'U+8AAC', members: [{ char: '説', code_point: 'U+8AAC' }] },
          variants: { forms: [{ char: '說\u{E0102}', form: 'fm:abc', scheme: 'ivs', count: 1, corpus_count: 1 }] },
        })
      }
      if (String(url).startsWith('/atlas/runs')) return Response.json({ items: [] })
      return new Response('not found', { status: 404 })
    }
    const { gallery } = await loadFormGallery({
      fetch,
      params: { id: '說U+E0102', lang: 'en' },
      url: new URL('https://glyphatlas.org/en/form/%E8%AA%AAU+E0102'),
    })
    expect(gallery.picked.code_point).toBe('U+8AAC')
    expect(gallery.expand).toBe('grapheme')
    expect(gallery.form).toEqual({ id: 'fm:abc', scheme: 'ivs', form: '說\u{E0102}', grapheme: '' })
    expect(gallery.local.map(i => i.id)).toEqual(['l1'])
    expect(gallery.corpus.map(i => i.id)).toEqual(['c1'])
    expect(gallery.familyTotal).toBe(2)
    expect(requested.some(u => u.startsWith('/layers/characters/U%2B8AAC'))).toBe(true)
  })

  it('301-redirects fm: IDs for named IVS/IDS forms to their text-first /form/ slug', async () => {
    const fetch = async url => {
      if (String(url).startsWith('/atlas/forms/form/')) {
        return Response.json({ id: 'fm:abc', scheme: 'ivs', form: '說\u{E0102}', count: 0, items: [] })
      }
      return new Response('not found', { status: 404 })
    }
    let thrown = null
    try {
      await loadFormGallery({
        fetch,
        params: { id: 'fm:abc', lang: 'en' },
        url: new URL('https://glyphatlas.org/en/form/fm%3Aabc'),
      })
    } catch (e) {
      thrown = e
    }
    expect(thrown).toMatchObject({ status: 301, location: '/en/form/%E8%AA%AAU+E0102' })
  })

  it('falls back to a synthetic card when an IDS form has no crops and no grapheme param', async () => {
    const fetch = async url => {
      if (String(url).startsWith('/atlas/forms/form/')) {
        return Response.json({ id: 'fm:empty', scheme: 'ids', form: '⿱日𤴓', count: 0, items: [] })
      }
      return new Response('not found', { status: 404 })
    }
    const { gallery } = await loadFormGallery({
      fetch,
      params: { id: '⿱日𤴓', lang: 'en' },
      url: new URL('https://glyphatlas.org/en/form/%E2%BF%B1%E6%97%A5%F0%A4%B4%93'),
    })
    expect(gallery.picked.code_point).toBe('')
    expect(gallery.picked.variants.forms[0].form).toBe('fm:empty')
    expect(gallery.form).toEqual({ id: 'fm:empty', scheme: 'ids', form: '⿱日𤴓', grapheme: '' })
    expect(gallery.local).toEqual([])
    expect(gallery.corpus).toEqual([])
  })
  it('shows an IDS with no described form as its own character gallery', async () => {
    const requested = []
    const fetch = async url => {
      requested.push(String(url))
      if (String(url).startsWith('/atlas/forms/form/')) return Response.json({ detail: 'No such form.' }, { status: 404 })
      if (String(url).startsWith('/layers/characters/U%2B2FFA%20U%2B8FB6%20U%2B5316')) {
        return Response.json({ char: '⿺辶化', code_point: 'U+2FFA U+8FB6 U+5316', grapheme: { char: '⿺辶化', code_point: 'U+2FFA U+8FB6 U+5316', members: [] } })
      }
      if (String(url).startsWith('/layers/occurrences')) return Response.json({ items: [{ id: 'l1', char: '⿺辶化', code_point: 'U+2FFA U+8FB6 U+5316' }], counts: { total: 1, exact_total: 1 } })
      if (String(url).startsWith('/layers/candidates')) return Response.json({ glyph_items: [{ id: 'c1', char: '⿺辶化', code_point: 'U+2FFA U+8FB6 U+5316' }], glyphs: 1 })
      return Response.json({ items: [], counts: { total: 0, exact_total: 0 } })
    }
    const { gallery } = await loadFormGallery({
      fetch,
      params: { id: '⿺辶化', lang: 'en' },
      url: new URL('https://glyphatlas.org/en/form/%E2%BF%BA%E8%BE%B6%E5%8C%96'),
    })
    expect(gallery.picked.code_point).toBe('U+2FFA U+8FB6 U+5316')
    expect(gallery.form).toBeUndefined()
    expect(gallery.local.map(i => i.id)).toEqual(['l1'])
    expect(gallery.corpus.map(i => i.id)).toEqual(['c1'])
    expect(requested.some(u => u.startsWith('/atlas/forms/form/' + encodeURIComponent('⿺辶化')))).toBe(true)
    expect(requested.some(u => u.startsWith('/layers/characters/U%2B2FFA'))).toBe(true)
  })

  it('looks up an IDS alias by its spelled form before falling back', async () => {
    const requested = []
    const canonical = '⿱&X-00087;龴'
    const fetch = async url => {
      requested.push(String(url))
      if (String(url).startsWith('/atlas/forms/form/' + encodeURIComponent(canonical))) {
        return Response.json({ id: 'f1', scheme: 'ids', form: canonical, count: 0, items: [] })
      }
      return Response.json({ detail: 'No such form.' }, { status: 404 })
    }
    const { gallery } = await loadFormGallery({
      fetch,
      params: { id: '⿱⿵𠆢一龴', lang: 'en' },
      url: new URL('https://glyphatlas.org/en/form/' + encodeURIComponent('⿱⿵𠆢一龴')),
    })
    expect(gallery.form).toEqual({ id: 'f1', scheme: 'ids', form: canonical, grapheme: '' })
    expect(gallery.picked.char).toBe(canonical)
    expect(requested.some(u => u.startsWith('/atlas/forms/form/' + encodeURIComponent(canonical)))).toBe(true)
    expect(requested.some(u => u.startsWith('/layers/characters'))).toBe(false)
  })

  // A site whose descriptions are only characters. As on the real one, their card counts nothing; the lists do.
  const opened = async (text, { crops = 0, corpus = 0, withheld = 0, fault = false, search = '' } = {}) => {
    const code = [...text].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase()).join(' ')
    const list = n => Array.from({ length: n }, (_, i) => ({ id: String(i), char: text, code_point: code }))
    const fetch = async path => {
      const url = new URL(path, 'https://glyphatlas.org'), narrowed = url.searchParams.has('style')
      if (url.pathname.startsWith('/atlas/forms/form/')) return Response.json({ detail: 'No such form.' }, { status: 404 })
      if (url.pathname.startsWith('/layers/characters')) return Response.json({ char: text, code_point: code, occurrence_count: 0, candidates: { status: 'ok', total: 0 } })
      if (url.pathname.startsWith('/layers/occurrences')) {
        const n = narrowed ? 0 : crops + (url.searchParams.get('withheld') === 'show' ? withheld : 0)
        return Response.json({ items: list(n), counts: { total: n, exact_total: n } })
      }
      if (url.pathname.startsWith('/layers/candidates')) {
        if (fault) return Response.json({ detail: 'Busy.' }, { status: 502 })
        return Response.json({ glyph_items: list(narrowed ? 0 : corpus), glyphs: narrowed ? 0 : corpus })
      }
      return Response.json({ items: [] })
    }
    try {
      return (await loadFormGallery({ fetch, params: { id: text, lang: 'en' }, url: new URL(`https://glyphatlas.org/en/form/${encodeURIComponent(text)}${search}`) })).gallery.picked.char
    } catch (e) {
      if (!e.location) throw e
      return [e.status, decodeURIComponent(e.location)]
    }
  }

  it('leads an old spelling with no crops to the one spelling, with what the address asks for', async () => {
    expect(await opened('⿰⿰月月友')).toEqual([307, '/en/form/⿰朋友'])
    expect(await opened('⿱日⿰月月', { search: '?style=running' })).toEqual([307, '/en/form/⿱日朋?style=running'])
  })

  it('keeps an old spelling that has crops, seen, withheld or not counted', async () => {
    for (const held of [{ crops: 1 }, { corpus: 1 }, { withheld: 1 }, { fault: true }]) {
      for (const search of ['', '?style=running', '?withheld=show']) expect(await opened('⿰⿰月月友', { ...held, search })).toBe('⿰⿰月月友')
    }
  })

  it('leaves the one spelling, and descriptions the table does not join, where they are', async () => {
    for (const text of ['⿰朋友', '⿰氵⿱厽尒', '⿰氵㕘', '⿰金⿱厽尒', '⿰金㕘', '⿰氵⿳亡罒⿰羘几', '⿰氵𮊵', '⿱艹夻', '⿱芖口', '⿱雨⿱田八', '⿳雨田八']) {
      expect(await opened(text)).toBe(text)
    }
  })

  it('still 404s a non-sequence form that does not exist', async () => {
    const fetch = async () => Response.json({ detail: 'No such form.' }, { status: 404 })
    let thrown = null
    try {
      await loadFormGallery({ fetch, params: { id: 'fm:missing', lang: 'en' }, url: new URL('https://glyphatlas.org/en/form/fm%3Amissing') })
    } catch (e) {
      thrown = e
    }
    expect(thrown).toMatchObject({ status: 404 })
  })
})
