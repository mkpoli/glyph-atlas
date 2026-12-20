import { afterAll, describe, expect, it, mock } from 'bun:test'

mock.module('../src/lib/i18n.svelte.js', () => ({
  t: key => key,
  localize: path => path,
}))
const { sourceLinks } = await import('../src/lib/licence.js')
afterAll(() => mock.restore())

describe('a crop\'s IIIF region link', () => {
  it('is its direct Image API URL when the record has one over HTTPS', () => {
    const url = 'https://iiif.example/p/10,20,30,40/30,/0/default.jpg'
    expect(sourceLinks({ iiif_region_url: url }, false).iiif)
      .toEqual({ href: url, label: 'character.sourceIIIF', copy: true })
    expect(sourceLinks({ iiif_region_url: 'http://iiif.example/p/10,20,30,40/30,/0/default.jpg' }, false).iiif).toBeNull()
    expect(sourceLinks({}, false).iiif).toBeNull()
  })
})
