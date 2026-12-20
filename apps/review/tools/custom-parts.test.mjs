import { describe, expect, it } from 'bun:test'
import { readFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'
import { descriptionEnd, isDescription, parse, tokenize, units } from '../src/lib/ids.js'
import { scriptParts } from '../src/lib/identity.js'
import { lookupChar, tokens } from '../src/lib/decompose.js'
import { parseDescription, tooLarge } from 'han-compose'
import { composerText } from '../src/lib/composer/parts.js'
import drawings, { characters } from '../src/lib/customPartDrawings.js'

describe('a saved form holding a part no code point names', () => {
  it('reads the part as one component', () => {
    expect(isDescription('⿱&X-00087;龴')).toBe(true)
    expect(parse('⿱&X-00087;龴').tree).toEqual({ op: '⿱', parts: ['&X-00087;', '龴'] })
    expect(tokenize('⿱&X-00087;龴').map(token => [token.start, token.end])).toEqual([[0, 11], [1, 10], [10, 11]])
    expect(tokens('⿱&X-00087;龴')).toEqual(['⿱', '&X-00087;', '龴'])
    expect(parse('⿱&X-0087;龴').problem).toBe('component')
    expect(parse('⿱&X-00087;\uFE00龴').problem).toBe('component')
  })
  it('stands as one part of a text', () => {
    expect(scriptParts('⿱&X-00087;龴令').map(part => part.text)).toEqual(['⿱&X-00087;龴', '令'])
    expect(scriptParts('&X-00047;').map(part => [part.text, part.key])).toEqual([['&X-00047;', 'kanji']])
  })
  it('takes no variation selector after it, wherever a description is read', () => {
    const text = '⿱&X-00087;\uFE00龴令'
    expect(descriptionEnd(units(text), 0)).toBe(-1)
    expect(scriptParts(text).some(part => part.text.startsWith('⿱&X-00087;\uFE00'))).toBe(false)
    expect(tokens('⿱&X-00087;\uFE00龴')).toEqual(['⿱', '&X-00087;', '\uFE00', '龴'])
  })
  it('asks the character route nothing about it', () => {
    expect(lookupChar('&X-00087;')).toBe('')
    expect(lookupChar('令\uFE00')).toBe('令')
  })
  it('gives the composer the best drawing it holds for the part, and an empty slot for a part with none', async () => {
    // The composer's own native `&X-NNNNN;` cut from a real glyph, else the drawing checked in characters holding it.
    expect(await composerText('⿹&X-00028;女')).toBe('⿹&X-00028;女')
    expect(await composerText('⿱&X-00087;女')).toBe('⿱&X-00087;女')
    expect(await composerText('⿰&X-00865;木')).toBe('⿰勹木')
    expect(await composerText('⿺辶𦊷')).toBe('⿺辶𦊷')
    expect(await composerText('⿰&X-00053;又')).toBe('⿰又')
    expect(await composerText('⿹{47}山')).toBe('島')
    expect(await composerText('⿹{47}女')).toBe('⿹&X-00047;女')
    expect(await composerText('⿹{53}女')).toBe('⿹女')
    expect(await composerText('⿹&X-00043;山')).toBe('⿹&X-00043;山')
    expect(await composerText('⿱&X-99999;マ')).toBe('⿱⬚マ')
    expect(await composerText('⿰&X-00002;⿱&X-00783;一')).toBe('⿰㇯免儿⿱〢一')
  })
  it('gives a form, or a piece of one, that is exactly a character\'s description as that character', async () => {
    expect(await composerText('⿹&X-00028;止')).toBe('武')
    expect(await composerText('⿱&X-00067;灬')).toBe('黑')
    // A part with no drawing of its own draws inside the character it describes.
    expect(await composerText('⿱一⿻&X-00783;口')).toBe('𬻇')
    expect(await composerText('⿰亻⿹&X-00028;止')).toBe('⿰亻武')
    // Regional variants that differ from the JP font glyph resolve to host outlines (native regional Noto CJK or host swap).
    expect(await composerText('⿱⿰&X-00067;犬灬')).toBe('&R-9ED9-M;')
    expect(await composerText('⿰亻⿱⿰&X-00067;犬灬')).toBe('⿰亻&R-9ED9-M;')
    expect(await composerText('⿱&X-00087;龴')).toBe('&R-4EE4-H;')
    expect(await composerText('⿱&X-00087;𰆊')).toBe('令')
    expect(await composerText('⿰日⿱&X-00002;儿')).toBe('&R-6669-K;')
    expect(await composerText('⿰亻⿱&X-00783;一')).toBe('⿰亻⿱〢一')
    expect(await composerText('⿰亻⿱&X-99999;一')).toBe('⿰亻⿱⬚一')
  })
  it('measures a description as the composer is given it', async () => {
    // Each part draws as several components, so the description is too large only once they are written out.
    const part = '&X-00438;', text = `⿰⿰⿰${part}${part}⿰${part}${part}⿰⿰${part}${part}⿰${part}${part}`
    expect(tooLarge(parse(text, { open: true }).tree)).toBe(false)
    expect(tooLarge(parseDescription(await composerText(text)))).toBe(true)
  })
  it('names only parts the composer holds a cut or outline of', () => {
    const read = name => JSON.parse(gunzipSync(readFileSync(new URL(`../node_modules/han-compose/data/${name}`, import.meta.url))).toString('utf8'))
    const cf = read('custom-forms.json.gz')
    const sans = new Set(Object.keys(cf.forms.sans))
    const aliases = Object.entries(cf.aliases ?? {}).filter(([, target]) => sans.has(target)).map(([alias]) => alias)
    const held = new Set([...sans, ...aliases, ...Object.keys(read('numbered-sans-outlines.json.gz').records)])
    for (const drawing of Object.values(drawings)) {
      expect(drawing).not.toMatch(/[？{]/u)
      if (/^&[^;]+;$|^#\(|^[\uE000-\uF8FF]$/u.test(drawing)) expect(held.has(drawing)).toBe(true)
    }
    const hostRecords = new Set(Object.keys(JSON.parse(gunzipSync(readFileSync(new URL('../src/lib/hostOutlines.json.gz', import.meta.url))).toString('utf8')).records))
    for (const target of Object.values(characters)) {
      if (target.startsWith('&')) expect(hostRecords.has(target)).toBe(true)
    }
  })
})
