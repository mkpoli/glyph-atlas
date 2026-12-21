import { describe, expect, it, mock } from 'bun:test'

mock.module('../src/lib/i18n.svelte.js', () => ({ t: key => key, number: String, formatNumber: String, localize: (path, lang) => `/${lang}${path}` }))
mock.module('../src/lib/busy.svelte.js', () => ({ isBusy: () => false, isPaused: () => false, isReload: () => false, retryAfter: () => 0, waitOut: () => Promise.resolve() }))
mock.module('../src/lib/outbox.svelte.js', () => ({ anyKept: () => false, deliver: () => {}, keep: () => {}, keepable: () => false, offline: () => false, useSender: () => {} }))
for (const name of ['client', 'addresses', 'codePoints', 'i18n.svelte', 'issues', 'frequentRuns', 'style']) {
  const module = await import(`../src/lib/${name}.js`)
  mock.module(`$lib/${name}.js`, () => module)
}
const { load } = await import('../src/routes/[lang=locale]/+page.server.js')

async function open(query, fail = false) {
  const requests = []
  const result = await load({
    params: { lang: 'en' },
    url: new URL(`https://atlas.test/en?${query}`),
    fetch: async path => {
      const url = new URL(path, 'https://atlas.test')
      requests.push(url)
      if (url.pathname === '/atlas') {
        if (fail) return Response.json({ detail: 'Unavailable' }, { status: 503 })
        return Response.json({ items: [{ id: 'pending', state: 'pending' }], total: 1, next: null })
      }
      return Response.json({})
    },
  })
  return { explore: result.explore, listings: requests.filter(url => url.pathname === '/atlas') }
}

describe('document review loading', () => {
  it.each(['', '&reviewed=', '&reviewed=invalid'])('leaves the first document batch to the browser when its saved review filter is unknown (%s)', async extra => {
    const { explore, listings } = await open(`work=book&q=two&group=kanji&order=code${extra}`)
    expect(listings).toHaveLength(0)
    expect(explore.result).toBeNull()
    expect(explore).toMatchObject({ work: 'book', q: 'two', group: 'kanji', order: 'code' })
  })

  it.each([['hide', 'open'], ['show', 'all']])('loads an explicit reviewed=%s filter on the server', async (reviewed, state) => {
    const { explore, listings } = await open(`work=book&reviewed=${reviewed}&withheld=show`)
    expect(listings).toHaveLength(1)
    expect(listings[0].searchParams.get('state')).toBe(state)
    expect(listings[0].searchParams.get('document')).toBe('book')
    expect(listings[0].searchParams.get('withheld')).toBe('show')
    expect(explore.result.listed_state).toBe(state)
    expect(explore.result.items).toHaveLength(1)
  })

  it('still renders search results outside a document', async () => {
    const { explore, listings } = await open('q=two')
    expect(listings).toHaveLength(1)
    expect(explore.result.listed_state).toBe('all')
  })

  it('leaves a failed explicit listing for the browser to retry', async () => {
    const { explore, listings } = await open('work=book&reviewed=hide', true)
    expect(listings).toHaveLength(1)
    expect(explore.result).toBeNull()
  })
})
