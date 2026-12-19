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
})
