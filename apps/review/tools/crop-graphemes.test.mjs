import { describe, expect, it } from 'bun:test'
import { claimedGrapheme, dedupeGraphemeItems, dedupeGraphemeSuggestions, defaultFormForGraphemeClaim, graphemeSelection, graphemeSuggestions, readAs, withGraphemeClaim } from '../src/lib/identity.js'
import { knownGraphemeHead } from '../../cloudflare/src/graphemeLabel.ts'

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

  it('drops non-Tangut candidates from the grapheme picker on Tangut crops', () => {
    const list = graphemeSuggestions({
      result: { candidates: [{ text: '衛' }, { text: '市' }, { text: '□' }, { text: '斷' }, { text: '𗊠' }] },
      label: '𘂆',
      script: 'tangut',
    })
    expect(list).toEqual([{ text: '𗊠', script: '' }])
    // Falls back to the label's script when `script` is missing or 'unknown'.
    expect(graphemeSuggestions({
      result: { candidates: [{ text: '衛' }, { text: '𗊠' }] },
      label: '𘂆',
      script: 'unknown',
    })).toEqual([{ text: '𗊠', script: '' }])
  })

  it('defaults the form after a grapheme claim to the typed character or the grapheme head', () => {
    const claim = { grapheme: AFTER, char: '後' }
    expect(defaultFormForGraphemeClaim('后', claim, '石')).toBe('后')
    expect(defaultFormForGraphemeClaim(null, claim, '石')).toBe('後')
    expect(defaultFormForGraphemeClaim('前後', claim, '石')).toBe('後')
    expect(defaultFormForGraphemeClaim('後\u{E0100}', claim, '石')).toBe('後\u{E0100}')
    expect(defaultFormForGraphemeClaim('石', claim, '石')).toBeNull()
    expect(defaultFormForGraphemeClaim('⿰礻密', { grapheme: 'U+7955', char: '祕' }, '石')).toBe('⿰礻密')
    expect(defaultFormForGraphemeClaim('後', claim, '後')).toBeNull()
    expect(defaultFormForGraphemeClaim('後', null, '石')).toBeNull()
  })

  it('collapses same-grapheme inline suggestions (e.g. 総, 認, 總) into one chip per grapheme', () => {
    expect(knownGraphemeHead('總')).toBe('総')
    expect(knownGraphemeHead('总')).toBe('総')
    expect(knownGraphemeHead('総')).toBe('総')
    const out = dedupeGraphemeSuggestions(
      [{ text: '総', script: 'han' }, { text: '認', script: 'han' }, { text: '總', script: 'han' }, { text: '总', script: 'han' }],
      { chips: [{ char: '絶', code_point: 'U+7D76' }], written: '絶', knownHead: knownGraphemeHead },
    )
    expect(out).toEqual([
      { text: '総', script: 'han', headChar: '総', code_point: 'U+7DCF' },
      { text: '認', script: 'han', headChar: '認', code_point: 'U+8A8D' },
    ])
  })

  it('collapses resolved non-standard variants and excludes graphemes already in chips', () => {
    const out = dedupeGraphemeSuggestions(
      [{ text: '緫', script: 'han' }, { text: '總', script: 'han' }, { text: '認', script: 'han' }],
      {
        chips: [{ char: '総', code_point: 'U+7DCF' }],
        written: '総',
        resolved: { '緫': { char: '総', code_point: 'U+7DCF' }, '總': { char: '総', code_point: 'U+7DCF' } },
        knownHead: knownGraphemeHead,
      },
    )
    expect(out).toEqual([{ text: '認', script: 'han', headChar: '認', code_point: 'U+8A8D' }])
  })

  it('deduplicates grapheme search results to one row per grapheme', () => {
    const items = [
      { char: '総', code_point: 'U+7DCF', grapheme: { code_point: 'U+7DCF', char: '総', character_count: 17 } },
      { char: '認', code_point: 'U+8A8D', grapheme: { code_point: 'U+8A8D', char: '認', character_count: 2 } },
      { char: '總', code_point: 'U+7E3D', grapheme: { code_point: 'U+7DCF', char: '総', character_count: 17 } },
      { char: '縂', code_point: 'U+7E02', grapheme: { code_point: 'U+7DCF', char: '総', character_count: 17 } },
    ]
    expect(dedupeGraphemeItems(items).map(item => item.char)).toEqual(['総', '認'])
  })

  it('highlights the signed-in reviewer\'s own pick on disputed grapheme claims', () => {
    const BANG = 'U+5E47', BEN = 'U+755A', ME = '77817473-3b96-4101-acd7-c40263b902bb'
    const disputed = {
      status: 'disputed',
      values: [
        { grapheme: BANG, char: '幇', by: ['dict-gloss'] },
        { grapheme: BEN, char: '畚', by: [ME] },
      ],
      by: ['dict-gloss', ME],
    }
    // Reviewer who picked 畚 sees 畚 as active (not 幇).
    expect(graphemeSelection(disputed, BANG, ME)).toEqual({ current: BEN, unknownCurrent: false })
    // Supports multiple owned actor keys as an iterable.
    expect(graphemeSelection(disputed, BANG, ['other-alias', ME])).toEqual({ current: BEN, unknownCurrent: false })
    // Uninvolved viewer or signed-out visitor sees neither competing chip highlighted as settled.
    expect(graphemeSelection(disputed, BANG, 'other-user')).toEqual({ current: null, unknownCurrent: false })
    expect(graphemeSelection(disputed, BANG, null)).toEqual({ current: null, unknownCurrent: false })
    // Reviewer who picked unresolved in a dispute sees ？ as active.
    const disputedUnknown = {
      status: 'disputed',
      values: [
        { grapheme: BANG, char: '幇', by: ['dict-gloss'] },
        { state: 'unresolved', by: [ME] },
      ],
      by: ['dict-gloss', ME],
    }
    expect(graphemeSelection(disputedUnknown, BANG, ME)).toEqual({ current: null, unknownCurrent: true })
    // Settled and unclaimed states keep existing behavior.
    expect(graphemeSelection({ status: 'asserted', values: [{ grapheme: BEN, char: '畚', by: [ME] }] }, BANG, ME)).toEqual({ current: BEN, unknownCurrent: false })
    expect(graphemeSelection({ status: 'asserted', values: [{ state: 'unresolved', by: [ME] }] }, BANG, ME)).toEqual({ current: null, unknownCurrent: true })
    expect(graphemeSelection(null, BANG, ME)).toEqual({ current: BANG, unknownCurrent: false })
  })
})
