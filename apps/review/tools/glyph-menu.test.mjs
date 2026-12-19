import { describe, expect, it } from 'bun:test'
const { glyphMenuChar, glyphMenuIds, workshopUrl } = await import('../src/lib/glyphMenuData.js')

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
  it('links the Workshop to a description or a character, escaping the unsafe parts', () => {
    expect(workshopUrl('龍')).toBe('https://ids.mkpo.li/?ids=%E9%BE%8D')
    expect(workshopUrl('⿰木木')).toBe('https://ids.mkpo.li/%E2%BF%B0%E6%9C%A8%E6%9C%A8')
    expect(workshopUrl('⿰/木')).toBe(`https://ids.mkpo.li/?ids=${encodeURIComponent('⿰/木')}`)
    expect(workshopUrl('')).toBe('')
  })
})
