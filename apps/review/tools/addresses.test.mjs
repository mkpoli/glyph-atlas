import { describe, expect, it, mock } from 'bun:test'

mock.module('../src/lib/i18n.svelte.js', () => ({ t: key => key }))
const { UNASSIGNED_READING, canonicalAddress, characterAddress, collectionAddress, displayQuery, expandFor, formAddress, galleryAddress, galleryPage, graphemeAddress, ledTo, readAsParam, readCollectionParams, readDisplayParams, structureAddress, workMatchesDocument } = await import('../src/lib/addresses.js')

const member = char => ({ char, code_point: 'U+' + char.codePointAt(0).toString(16).toUpperCase() })
const grapheme = (members, sole) => ({ ...members[0], members, sole })
const KA = grapheme([member('仮'), member('假'), member('𪝒')], null)
const GU = grapheme([member('遇'), member('𨔆')], 'U+9047')
const ka = { code_point: 'U+5047', char: '假', grapheme: KA }, gu = { code_point: 'U+9047', char: '遇', grapheme: GU }

describe('a key an address names', () => {
  it('leads to its grapheme, and a small seal character\'s to itself', () => {
    const CHUN = grapheme([member('春'), member('\u{3D307}')], null)
    expect([KA.members[0], ka].map(card => ledTo({ ...card, grapheme: KA }))).toEqual(['U+4EEE', 'U+4EEE'])
    expect(ledTo({ ...member('萅'), grapheme: CHUN })).toBe('U+6625')
    expect(ledTo({ ...member('\u{3D307}'), grapheme: CHUN })).toBe('U+3D307')
    expect(ledTo(member('あ'))).toBe('U+3042')
  })
})

describe('an address', () => {
  it('names one subject: a grapheme, a character, or a character with its variants', () => {
    expect(expandFor('grapheme')).toBe('grapheme')
    expect(expandFor('character')).toBe('none')
    expect(expandFor('character', 'variants')).toBe('variants')
  })
  it('reads no other scope, and none on a grapheme', () => {
    for (const scope of ['family', 'exact', '']) expect(expandFor('character', scope)).toBe('none')
    expect(expandFor('grapheme', 'variants')).toBe('grapheme')
  })
  it('is the gallery\'s: the grapheme\'s under its head, the form\'s under its own', () => {
    expect(galleryAddress(ka, 'grapheme', { style: 'cursive', years: '1601-1700' })).toBe('/grapheme/%E4%BB%AE?style=cursive&years=1601-1700')
    expect(galleryAddress(ka, 'grapheme', { work: 'guangyun-jusong:*' })).toBe('/grapheme/%E4%BB%AE?work=guangyun-jusong%3A*')
    expect(galleryAddress(ka, 'none', { order: 'book' })).toBe('/form/%E5%81%87?order=book')
    expect(galleryAddress(ka, 'variants')).toBe('/form/%E5%81%87?scope=variants')
    expect(galleryAddress({ code_point: 'U+9047', char: '遇' }, 'grapheme')).toBe('/grapheme/%E9%81%87')
    expect(galleryAddress({ code_point: 'U+304B U+309A', char: 'か゚' }, 'grapheme')).toBe('/?grapheme=U%2B304B+U%2B309A')
  })
  it('narrows a form to the grapheme its examples are read as', () => {
    expect(characterAddress('U+5BF8', { grapheme: 'U+6642' })).toBe(`/form/${encodeURIComponent('寸')}?grapheme=${encodeURIComponent('時')}`)
    expect(characterAddress('U+5BF8', { grapheme: UNASSIGNED_READING })).toBe(`/form/${encodeURIComponent('寸')}?grapheme=unassigned`)
    // A gallery widened past the one form has no such filter.
    expect(characterAddress('U+5BF8', { grapheme: 'U+6642', scope: 'variants' })).toBe(`/form/${encodeURIComponent('寸')}?scope=variants`)
    expect(graphemeAddress('U+5BF8', '寸', { grapheme: 'U+6642' })).not.toContain('grapheme=')
    expect(['時', 'U+6642', UNASSIGNED_READING, '', 'no such key'].map(readAsParam)).toEqual(['U+6642', 'U+6642', UNASSIGNED_READING, '', ''])
  })
  it('of a grapheme of more than one character narrows the collection', () => {
    expect(graphemeAddress('U+4EEE', '仮')).toBe('/grapheme/%E4%BB%AE')
    expect(graphemeAddress('U+304B U+309A', 'か゚')).toBe('/?grapheme=U%2B304B+U%2B309A')
    expect(characterAddress('U+304B U+309A')).toBe('/form/%E3%81%8B%E3%82%9A')
  })
  it('is read back as what it names', () => {
    expect(galleryPage('/grapheme/%E4%BB%AE')).toEqual({ of: 'grapheme', codePoint: 'U+4EEE' })
    expect(galleryPage('/grapheme/U+4EEE')).toEqual({ of: 'grapheme', codePoint: 'U+4EEE' })
    expect(galleryPage('/form/%E3%81%8B%E3%82%9A')).toEqual({ of: 'character', codePoint: 'U+304B U+309A' })
    expect(galleryPage('/character/U+304B-U+309A')).toEqual({ of: 'character', codePoint: 'U+304B U+309A' })
    for (const path of ['/', '/form/fm%3Aabc', '/form/%E8%AA%AAU+E0102', '/form/%E2%BF%B0%E6%9C%88%E5%85%8A', '/forms/U+4EEE', '/grapheme/U+4EEE/x']) expect(galleryPage(path)).toBe(null)
  })
})

describe('the address search engines keep', () => {
  it('is a page\'s own where its gallery is its own', () => {
    expect(canonicalAddress(ka, 'grapheme')).toBe('/grapheme/%E4%BB%AE')
    expect(canonicalAddress(ka, 'none')).toBe('/form/%E5%81%87')
    expect(canonicalAddress(ka, 'variants')).toBe('/form/%E5%81%87')
  })
  it('keeps the grapheme page canonical even when one form holds every crop', () => {
    expect(canonicalAddress(gu, 'grapheme')).toBe('/grapheme/%E9%81%87')
    expect(canonicalAddress({ code_point: 'U+9047', char: '遇', grapheme: grapheme(GU.members, 'U+28506') }, 'grapheme')).toBe('/grapheme/%E9%81%87')
    expect(canonicalAddress({ code_point: 'U+9047', char: '遇' }, 'grapheme')).toBe('/grapheme/%E9%81%87')
  })
})

describe('display options in addresses', () => {
  it('omits defaults and serializes non-default display options across gallery, collection, and structure URLs', () => {
    expect(displayQuery({ reviewed: 'show', withheld: 'hide', layout: 'collage', ink: 'original' }))
      .toEqual({ reviewed: '', withheld: '', layout: '', ink: '' })
    expect(galleryAddress(ka, 'none', { order: 'book', sort: 'year_desc', per: 24, reviewed: 'hide', withheld: 'show', layout: 'grid', ink: 'bw' }))
      .toBe('/form/%E5%81%87?order=book&sort=year_desc&per=24&reviewed=hide&withheld=show&layout=grid&ink=bw')
    expect(galleryAddress(ka, 'none', { order: 'book', per: 60 }))
      .toBe('/form/%E5%81%87?order=book')
    expect(galleryAddress(ka, 'none', { order: 'year', sort: 'year_desc', per: 24 }))
      .toBe('/form/%E5%81%87?order=year')
    expect(collectionAddress({ q: 'あ', reviewed: 'hide', layout: 'grid' }))
      .toBe('/?q=%E3%81%82&reviewed=hide&layout=grid')
    expect(collectionAddress({ group: 'kanji', style: 'cursive' }))
      .toBe('/?group=kanji&style=cursive')
    expect(collectionAddress({ group: 'all', style: '' }))
      .toBe('/')
    expect(collectionAddress({ group: 'kana', order: 'code' }))
      .toBe('/?group=kana&order=code')
    expect(collectionAddress({ order: 'random' }))
      .toBe('/')
    expect(collectionAddress({ order: 'most' })).toBe('/?order=most')
    expect(collectionAddress({ group: 'kanji', order: 'fewest' })).toBe('/?group=kanji&order=fewest')
    expect(collectionAddress({ order: 'sideways' })).toBe('/')
    expect(collectionAddress({ unknown: 'grapheme' })).toBe('/?unknown=grapheme')
    expect(collectionAddress({ unknown: 'structure', reviewed: 'hide' })).toBe('/?unknown=structure&reviewed=hide')
    expect(collectionAddress({ work: 'couvreur-1911:main', order: 'page', unknown: 'form', reviewed: 'hide' }))
      .toBe('/?work=couvreur-1911%3Amain&order=page&unknown=form&reviewed=hide')
    expect(collectionAddress({ work: 'couvreur-1911:main', order: 'page', flagged: '1', reviewed: 'hide' }))
      .toBe('/?work=couvreur-1911%3Amain&order=page&flagged=1&reviewed=hide')
    expect(collectionAddress({ work: 'couvreur-1911:main', flagged: '1', unknown: 'grapheme', reported: 'show' }))
      .toBe('/?work=couvreur-1911%3Amain&flagged=1&reported=show')
    expect(collectionAddress({ work: 'couvreur-1911:main', reported: 'show' }))
      .toBe('/?work=couvreur-1911%3Amain&reported=show')
    expect(collectionAddress({ unknown: 'other' })).toBe('/')
    expect(structureAddress('s1', 'U+5047', { reviewed: 'hide', ink: 'bw' }))
      .toBe('/structure/s1?grapheme=U%2B5047&reviewed=hide&ink=bw')
    expect(formAddress('fm:abc', 'U+8AAC', { reviewed: 'hide', ink: 'bw' }))
      .toBe('/form/fm%3Aabc?grapheme=U%2B8AAC&reviewed=hide&ink=bw')
    expect(formAddress('fm:abc', 'U+8AAC', {}, '說\u{E0102}'))
      .toBe('/form/%E8%AA%AAU+E0102?grapheme=U%2B8AAC')
    expect(formAddress('fm:abc'))
      .toBe('/form/fm%3Aabc')
    expect(canonicalAddress(ka, 'grapheme')).toBe('/grapheme/%E4%BB%AE')
  })

  it('parses valid display params and ignores unknown or missing values', () => {
    expect(readDisplayParams(new URLSearchParams('reviewed=hide&withheld=show&reported=show&layout=grid&ink=bw')))
      .toEqual({ reviewed: 'hide', withheld: 'show', reported: 'show', layout: 'grid', ink: 'bw' })
    expect(readDisplayParams(new URLSearchParams('reviewed=show&withheld=hide&layout=collage&ink=original')))
      .toEqual({ reviewed: 'show', withheld: 'hide', reported: null, layout: 'collage', ink: 'original' })
    expect(readDisplayParams(new URLSearchParams('reviewed=maybe&layout=list&ink=sepia')))
      .toEqual({ reviewed: null, withheld: null, reported: null, layout: null, ink: null })
  })

  it('parses and round-trips collection filter params consistently across routes', () => {
    const parsed = readCollectionParams(new URLSearchParams('work=couvreur-1911%3Amain&order=page&unknown=structure&group=kanji&style=cursive&q=%E6%B2%99'))
    expect(parsed).toEqual({
      q: '沙', grapheme: '', work: 'couvreur-1911:main', group: 'kanji',
      style: 'cursive', order: 'page', unknown: 'structure', g: '', st: 'unknown', fm: '', ids: '', flagged: false, reported: 'hide',
    })
    const url = collectionAddress({ ...parsed, reviewed: 'hide' })
    expect(url).toBe('/?q=%E6%B2%99&work=couvreur-1911%3Amain&group=kanji&style=cursive&order=page&st=unknown&reviewed=hide')
    expect(readCollectionParams(new URLSearchParams(url.split('?')[1]))).toEqual({ ...parsed, unknown: '' })

    // Multi-select script groups and fine styles round-trip cleanly.
    const multiFilter = readCollectionParams(new URLSearchParams('group=kanji,kana&style=seal,clerical'))
    expect(multiFilter).toMatchObject({ group: 'kana,kanji', style: 'clerical,seal' })
    expect(collectionAddress(multiFilter)).toBe('/?group=kana%2Ckanji&style=clerical%2Cseal')

    // Composable multi-layer params round-trip cleanly (e.g. grapheme yes, no form).
    const multi = readCollectionParams(new URLSearchParams('work=couvreur-1911%3Amain&g=has&fm=none'))
    expect(multi).toMatchObject({ work: 'couvreur-1911:main', g: 'has', st: '', fm: 'none', order: 'page' })
    expect(collectionAddress(multi)).toBe('/?work=couvreur-1911%3Amain&order=page&g=has&fm=none')

    // Flagged overrides unknown, defaults to true on /flagged, and ignores page order without work.
    expect(readCollectionParams(new URLSearchParams('order=page&unknown=form&group=bogus&reported=show'), { defaultFlagged: true }))
      .toEqual({ q: '', grapheme: '', work: '', group: 'all', style: '', order: 'random', unknown: '', g: '', st: '', fm: '', ids: '', flagged: true, reported: 'show' })
    expect(readCollectionParams(new URLSearchParams('work=couvreur-1911%3Amain'), { defaultOrder: '' }).order).toBe('page')
    expect(readCollectionParams(new URLSearchParams('work=couvreur-1911%3Amain&order=random'), { defaultOrder: '' }).order).toBe('random')
  })

  it('carries an IDS pattern, whole, in place of a search, a grapheme and the layer filters', () => {
    const read = query => readCollectionParams(new URLSearchParams(query)).ids
    expect(read('ids=⿰衤X')).toBe('⿰衤X')
    expect(readCollectionParams(new URLSearchParams('ids=⿰衤X')).order).toBe('code')
    expect(readCollectionParams(new URLSearchParams('ids=⿰衤X&work=hk:a&order=random')).order).toBe('page')
    expect(read('ids=⿰衤')).toBe('⿰衤⬚')
    expect(read('ids=衤')).toBe('衤')
    expect(read('ids=衤X')).toBe('')
    expect(read('ids=⿰衤X&q=初')).toBe('')
    expect(read('ids=⿰衤X&g=none')).toBe('')
    const url = collectionAddress({ ids: '⿰衤X', order: 'code' })
    expect(url).toBe('/?ids=%E2%BF%B0%E8%A1%A4X&order=code')
    expect(collectionAddress({ ids: '衤X' })).toBe('/')
  })

  it('matches work filters against document ids (exact, comma-separated, and prefix glob)', () => {
    expect(workMatchesDocument('couvreur-1911:main', 'couvreur-1911:main')).toBe(true)
    expect(workMatchesDocument('couvreur-1911:main', 'couvreur-1911:other')).toBe(false)
    expect(workMatchesDocument('couvreur-1911:*', 'couvreur-1911:main')).toBe(true)
    expect(workMatchesDocument('hk:a, couvreur-1911:main', 'couvreur-1911:main')).toBe(true)
    expect(workMatchesDocument('', 'couvreur-1911:main')).toBe(false)
  })
})
