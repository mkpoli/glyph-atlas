import { describe, expect, it, mock } from 'bun:test'

const asked = []
mock.module('$lib/client.js', () => ({
  catalogue: async query => { asked.push(query); return { items: [], documents: [], categories: [] } },
  layerFilterListing: async () => null, unknownListing: async () => null, request: async () => null, shuffleSeed: () => 1,
}))
mock.module('../src/lib/i18n.svelte.js', () => ({ t: key => key, localize: (path, lang) => `/${lang}${path}`, formatNumber: String, number: String }))
mock.module('$lib/addresses.js', () => import('../src/lib/addresses.js'))
mock.module('$lib/codePoints.js', () => import('../src/lib/codePoints.js'))
mock.module('$lib/issues.js', () => import('../src/lib/issues.js'))
mock.module('$lib/style.js', () => import('../src/lib/style.js'))
mock.module('$lib/reviewedFilter.js', () => import('../src/lib/reviewedFilter.js'))
mock.module('$lib/i18n.svelte.js', () => ({ localize: (path, lang) => `/${lang}${path}` }))
mock.module('$lib/frequentRuns.js', () => ({ KEPT: 1, frequent: async () => [] }))
const { load } = await import('../src/routes/[lang=locale]/+page.server.js')

const read = async (query, chosen) => {
  asked.length = 0
  const { explore } = await load({ cookies: { get: name => name === 'atlas.hideReviewed' ? chosen : undefined }, fetch, params: { lang: 'en' }, url: new URL(`https://x/en?${query}`) })
  return { explore, asked: [...asked] }
}

const facets = async query => (await read(query)).asked.map(query => query.facets)

describe('the counts Explore renders with its first rows', () => {
  it('leaves the counts by character out of a work and of a search', async () => {
    expect(await facets('work=pianhai-npm-jin%3A*')).toEqual(['documents'])
    expect(await facets('q=%E4%B8%80%E4%BA%8C')).toEqual(['counts'])
  })

  it('keeps every count for the Flagged view', async () => {
    expect(await facets('flagged=1')).toEqual([null])
  })
})

describe('the first rows of a reader who hides reviewed crops', () => {
  const work = 'work=pianhai-npm-jin%3A*'
  const states = async (query, chosen) => (await read(query, chosen)).asked.map(query => query.state)

  it('are the crops still to review when the cookie says so', async () => {
    expect(await states(work, '1')).toEqual(['open'])
    expect((await read(work, '1')).explore).toMatchObject({ hideReviewed: true, result: { listed_state: 'open' } })
  })

  it('are every crop without the cookie, or with the choice taken back', async () => {
    expect(await states(work)).toEqual(['all'])
    expect(await states(work, '0')).toEqual(['all'])
    expect(await states(work, 'anything else')).toEqual(['all'])
  })

  it('follow the address before the cookie', async () => {
    expect(await states(`${work}&reviewed=show`, '1')).toEqual(['all'])
    expect(await states(`${work}&reviewed=hide`, '0')).toEqual(['open'])
  })

  it('stay the reported crops in the Flagged view', async () => {
    expect(await states('flagged=1', '1')).toEqual(['attention'])
  })
})
