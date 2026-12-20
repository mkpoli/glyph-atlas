import { describe, expect, it } from 'bun:test'
const {
  glyphImageFilename,
  glyphMenuChar,
  glyphMenuIds,
  glyphMenuPageImage,
  workshopUrl,
} = await import('../src/lib/glyphMenuData.js')
const { blobToPng, canCopyImage } = await import('../src/lib/glyphMenuClipboard.js')

describe('a crop glyph context menu', () => {
  it('copies the glyph a crop is shown as, and nothing for an unassigned crop', () => {
    expect(glyphMenuChar({ label: '後', written_character: '后' })).toBe('后')
    expect(glyphMenuChar({ label: '後' })).toBe('後')
    expect(glyphMenuChar({ label: '後', identity_status: 'unassigned' })).toBe('')
    expect(glyphMenuChar(null)).toBe('')
  })
  it('reads its IDS from a built structure, a described form, or an unencoded description', () => {
    expect(glyphMenuIds({ structure: { status: 'asserted', values: [{ structure: 's', label: '⿰山夆' }] } })).toBe('⿰山夆')
    expect(glyphMenuIds({ form: { status: 'asserted', values: [{ text: '⿰日寺', scheme: 'ids' }] } })).toBe('⿰日寺')
    expect(glyphMenuIds({ label: 'A' })).toBe('')
    expect(glyphMenuIds({ label: '⿰木木' })).toBe('⿰木木')
    expect(glyphMenuIds({ label: '⿰木木', identity_status: 'unassigned' })).toBe('⿰木木')
  })
  it('leaves out a disputed structure or form', () => {
    expect(glyphMenuIds({ structure: { status: 'disputed', values: [{ structure: 's', label: '⿰山夆' }] } })).toBe('')
    expect(glyphMenuIds({ form: { status: 'disputed', values: [{ text: '⿰日寺', scheme: 'ids' }] } })).toBe('')
  })
  it('resolves whole-page image addresses from page_image or full-page sha256', () => {
    expect(glyphMenuPageImage({ page_image: '/atlas/media/abc.webp' })).toBe('/atlas/media/abc.webp')
    expect(glyphMenuPageImage({ image_sha256: 'deadbeef', full_page_available: true })).toBe('/images/deadbeef')
    expect(glyphMenuPageImage({ image_sha256: 'deadbeef', full_page_available: false })).toBe('')
    expect(glyphMenuPageImage({ origin: 'corpus', image_sha256: 'deadbeef' })).toBe('')
    expect(glyphMenuPageImage(null)).toBe('')
  })
  it('builds safe download filenames with inferred image extensions', () => {
    expect(glyphImageFilename('avwg0000', '/atlas/media/abc.webp')).toBe('avwg0000.webp')
    expect(glyphImageFilename('avwg0000', 'https://example.org/p.jpeg?q=1', { suffix: 'page' })).toBe('avwg0000-page.jpg')
    expect(glyphImageFilename('', '/images/deadbeef')).toBe('glyph.png')
    expect(glyphImageFilename('foo/bar:1', '/atlas/media/x.PNG')).toBe('foo_bar_1.png')
  })
  it('passes PNG blobs through unchanged and reports clipboard availability safely', async () => {
    const png = new Blob([new Uint8Array([137, 80, 78, 71])], { type: 'image/png' })
    expect(await blobToPng(png)).toBe(png)
    expect(typeof canCopyImage()).toBe('boolean')
  })
  it('links the Workshop to a description or a character, escaping the unsafe parts', () => {
    expect(workshopUrl('龍')).toBe('https://ids.mkpo.li/?ids=%E9%BE%8D')
    expect(workshopUrl('⿰木木')).toBe('https://ids.mkpo.li/%E2%BF%B0%E6%9C%A8%E6%9C%A8')
    expect(workshopUrl('⿰/木')).toBe(`https://ids.mkpo.li/?ids=${encodeURIComponent('⿰/木')}`)
    expect(workshopUrl('')).toBe('')
  })
})
