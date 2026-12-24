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
mock.module('$lib/i18n.svelte.js', () => ({ localize: (path, lang) => `/${lang}${path}` }))
mock.module('$lib/frequentRuns.js', () => ({ KEPT: 1, frequent: async () => [] }))
const { load } = await import('../src/routes/[lang=locale]/+page.server.js')

const facets = async query => {
  asked.length = 0
  await load({ fetch, params: { lang: 'en' }, url: new URL(`https://x/en?${query}`) })
  return asked.map(query => query.facets)
}

describe('the counts Explore renders with its first rows', () => {
  it('leaves the counts by character out of a work and of a search', async () => {
    expect(await facets('work=pianhai-npm-jin%3A*')).toEqual(['documents'])
    expect(await facets('q=%E4%B8%80%E4%BA%8C')).toEqual(['counts'])
  })

  it('keeps every count for the Flagged view', async () => {
    expect(await facets('flagged=1')).toEqual([null])
  })
})
