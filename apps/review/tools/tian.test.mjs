import { describe, expect, it } from 'bun:test'
import { tianFamily } from 'han-compose/variants'
import { componentDrawing, componentRecord } from 'han-compose/component-forms'
import { descriptionEnd, isDescription, isTianComponent, parse, usesTianForms, write } from '../src/lib/ids.js'
import { scriptParts } from '../src/lib/identity.js'
import { composerText } from '../src/lib/composer/parts.js'
import { tokens } from '../src/lib/decompose.js'

const short = tianFamily.reference, long = '天\u{E0100}', alias = '&GW-u5929-g;'

describe('explicit 天 components', () => {
  it('keeps each spelling atomic through the editor and ScriptText', async () => {
    for (const form of tianFamily.forms.flatMap(item => [item.text, ...(item.aliases ?? [])])) {
      expect(isTianComponent(form)).toBe(true)
      expect(write(parse(form, { open: true }).tree)).toBe(form)
      const text = `⿰${form}木`
      expect(isDescription(text)).toBe(true)
      expect(tokens(text)).toEqual(['⿰', form, '木'])
      expect(descriptionEnd([...text])).toBe([...text].length)
      expect(scriptParts(form).map(p => [p.text, p.key])).toEqual([[form, 'kanji']])
      expect(scriptParts(`${text}。`).map(p => p.text)).toEqual([text, '。'])
      expect(await composerText(text)).toBe(text)
      expect(await composerText(`⿰${form}⿹&X-00028;止`)).toBe(`⿰${form}武`)
    }
  })

  it('keeps other named variants together when reducing adjacent descriptions', async () => {
    expect(await composerText('⿰&VR-5E7A-02;⿹&X-00028;止')).toBe('⿰&VR-5E7A-02;武')
  })

  it('preserves an explicit 天 when a custom-part description also names an encoded host', async () => {
    const text = await composerText('⿰天&X-00762;')
    expect(text).not.toBe('𡗙')
    expect(text.startsWith('⿰天')).toBe(true)
  })

  it('selects only explicitly written operands for the stored-drawing bypass', () => {
    for (const text of [short, long, alias, `⿱${short}木`, `⿰${long}${alias}`, `⿰⬚${short}`]) expect(usesTianForms(text)).toBe(true)
    for (const text of ['吞', '添', '⿰氵吞', '⿱一大', '天気', '天。', '天\u{E0101}', '&GW-u5929-j;', '⿰天木木']) expect(usesTianForms(text)).toBe(false)
    expect(parse(`⿰${alias}\u{E0100}木`).problem).toBeTruthy()
  })

  it('draws short default and alias identically, with a distinct long form in every bundled face', () => {
    for (const style of ['sans', 'serif', 'pen-writing', 'woodblock', 'fangsong', 'regular']) {
      const base = componentDrawing(short, style)
      expect(base.d.length).toBeGreaterThan(0)
      expect(componentDrawing(alias, style)).toEqual(base)
      expect(componentDrawing(long, style).d).not.toBe(base.d)
      expect(componentRecord(short, style).ink).toBeGreaterThan(0)
    }
    expect(componentDrawing(short, 'sans')).toBeTruthy()
  })
})
