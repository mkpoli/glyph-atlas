import { describe, expect, it } from 'bun:test'
import { claimedGrapheme, defaultFormForGraphemeClaim, graphemeSuggestions, readAs, withGraphemeClaim } from '../src/lib/identity.js'

const AFTER = 'U+5F8C', QUEEN = 'U+540E'
const crop = { id: 'crop', label: '后', grapheme: QUEEN, grapheme_claim: null }
const slot = status => ({ status, values: [{ grapheme: AFTER, char: '後', by: ['reader'] }], by: ['reader'] })

describe('a crop\'s grapheme claim', () => {
  it('files the crop under the grapheme it holds, and under its character\'s once none does', () => {
    const filed = withGraphemeClaim(crop, slot('asserted'), QUEEN)
    expect([filed.grapheme, claimedGrapheme(filed)]).toEqual([AFTER, AFTER])
    expect(withGraphemeClaim(filed, null, QUEEN).grapheme).toBe(QUEEN)
    const disputed = withGraphemeClaim(crop, slot('disputed'), QUEEN)
    expect([disputed.grapheme, claimedGrapheme(disputed)]).toEqual([QUEEN, null])
    expect(withGraphemeClaim(crop, null).grapheme).toBe(QUEEN)
    // Passing own=null (e.g. while naming another character) keeps the crop's own grapheme intact.
    const whileNaming = withGraphemeClaim(crop, slot('asserted'), null)
    expect([whileNaming.grapheme, whileNaming.own_grapheme]).toEqual([AFTER, QUEEN])
    expect(readAs(whileNaming)).toMatchObject({ grapheme: AFTER, char: '後' })
  })
  it('reads the crop as another grapheme than its character\'s, while it holds', () => {
    const filed = withGraphemeClaim(crop, slot('asserted'))
    expect(readAs(filed)).toMatchObject({ grapheme: AFTER, char: '後' })
    expect(withGraphemeClaim(filed, null).grapheme).toBe(QUEEN)
    expect([crop, withGraphemeClaim(crop, slot('disputed')), { ...filed, own_grapheme: AFTER }, { ...filed, identity_status: 'unassigned' }].map(readAs)).toEqual([null, null, null, null])
  })

  it('extracts deduplicated single-character candidates for the grapheme picker', () => {
    const list = graphemeSuggestions({
      result: { candidates: [{ text: '后', script: 'han' }, { text: '後', script: 'han' }, { text: '前後', script: 'han' }, { text: '石', script: 'han' }] },
      contextResult: { candidates: [{ text: '石', script: 'han' }, { text: '右', script: 'han' }] },
      label: '后',
      exclude: ['後'],
    })
    expect(list).toEqual([{ text: '石', script: 'han' }, { text: '右', script: 'han' }])
  })

  it('defaults the form after a grapheme claim to the typed character or the grapheme head', () => {
    const claim = { grapheme: AFTER, char: '後' }
    expect(defaultFormForGraphemeClaim('后', claim, '石')).toBe('后')
    expect(defaultFormForGraphemeClaim(null, claim, '石')).toBe('後')
    expect(defaultFormForGraphemeClaim('前後', claim, '石')).toBe('後')
    expect(defaultFormForGraphemeClaim('後\u{E0100}', claim, '石')).toBe('後\u{E0100}')
    expect(defaultFormForGraphemeClaim('石', claim, '石')).toBeNull()
    expect(defaultFormForGraphemeClaim('後', claim, '後')).toBeNull()
    expect(defaultFormForGraphemeClaim('後', null, '石')).toBeNull()
  })
})
