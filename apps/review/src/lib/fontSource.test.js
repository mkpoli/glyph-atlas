import { afterEach, describe, expect, test } from 'bun:test'
import {
  FONT_SOURCES,
  FONT_SOURCE_COOKIE,
  getFontSource,
  isFontSource,
  noscriptTypefaceSheet,
  onFontSourceChange,
  setFontSource,
  typefaceSheetAttrs,
} from './fontSource.js'
import { TYPEFACE_COOKIE, setTypeface, typefaceSheet } from './typeface.js'

function mockDocument(initial = {}) {
  const attrs = new Map()
  const sheet = {
    media: initial.media ?? 'all',
    onload: initial.onload ?? null,
    dataset: { ...(initial.sheetDataset ?? {}) },
    setAttribute(name, value) { attrs.set(name, value) },
    getAttribute(name) { return attrs.get(name) ?? null },
    removeAttribute(name) { attrs.delete(name) },
  }
  if (initial.href) attrs.set('href', initial.href)
  const doc = {
    documentElement: {
      dataset: {
        typeface: initial.typeface ?? 'sans',
        fontSource: initial.fontSource ?? 'web',
      },
    },
    cookie: '',
    getElementById(id) { return id === 'typeface-sheet' ? sheet : null },
  }
  return { doc, sheet }
}

describe('fontSource', () => {
  const originalDocument = globalThis.document

  afterEach(() => {
    if (originalDocument === undefined) delete globalThis.document
    else globalThis.document = originalDocument
  })

  test('validates supported font sources', () => {
    expect(FONT_SOURCES).toEqual(['web', 'system', 'browser'])
    for (const value of FONT_SOURCES) expect(isFontSource(value)).toBe(true)
    for (const bad of ['', 'local', 'default', null, undefined]) expect(isFontSource(bad)).toBe(false)
  })

  test('renders typeface sheet attributes only for web font source', () => {
    const sansHref = typefaceSheet('sans')
    const serifHref = typefaceSheet('serif')
    expect(typefaceSheetAttrs('sans', 'web')).toBe(`href="${sansHref}" media="print" onload="if(document.documentElement.dataset.fontSource==='web')this.media='all'"`)
    expect(typefaceSheetAttrs('serif', 'web')).toBe(`href="${serifHref}" media="print" onload="if(document.documentElement.dataset.fontSource==='web')this.media='all'"`)
    expect(typefaceSheetAttrs('sans', 'system')).toBe(`data-href="${sansHref}" media="not all"`)
    expect(typefaceSheetAttrs('serif', 'browser')).toBe(`data-href="${serifHref}" media="not all"`)
    expect(noscriptTypefaceSheet('sans', 'web')).toBe(`<link rel="stylesheet" href="${sansHref}" />`)
    expect(noscriptTypefaceSheet('sans', 'system')).toBe('')
    expect(noscriptTypefaceSheet('serif', 'browser')).toBe('')
  })

  test('pending web-font onload handler does not re-enable sheet after switching away from web', () => {
    const attrs = typefaceSheetAttrs('sans', 'web')
    const onloadCode = attrs.match(/onload="([^"]+)"/)[1]
    const { doc, sheet } = mockDocument({ typeface: 'sans', fontSource: 'web', media: 'print', href: typefaceSheet('sans') })
    globalThis.document = doc

    setFontSource('system')
    expect(sheet.media).toBe('not all')
    Function(onloadCode).call(sheet)
    expect(sheet.media).toBe('not all')
  })

  test('setFontSource updates dataset, cookie, stylesheet media, and notifies subscribers', () => {
    const { doc, sheet } = mockDocument({ typeface: 'sans', fontSource: 'web', href: typefaceSheet('sans') })
    globalThis.document = doc
    const seen = []
    const unsubscribe = onFontSourceChange(value => seen.push(value))

    expect(getFontSource()).toBe('web')
    setFontSource('system')
    expect(getFontSource()).toBe('system')
    expect(doc.documentElement.dataset.fontSource).toBe('system')
    expect(sheet.media).toBe('not all')
    expect(doc.cookie).toContain(`${FONT_SOURCE_COOKIE}=system`)

    setFontSource('browser')
    expect(doc.documentElement.dataset.fontSource).toBe('browser')
    expect(sheet.media).toBe('not all')
    expect(doc.cookie).toContain(`${FONT_SOURCE_COOKIE}=browser`)

    setFontSource('invalid')
    expect(doc.documentElement.dataset.fontSource).toBe('browser')

    setFontSource('web')
    expect(doc.documentElement.dataset.fontSource).toBe('web')
    expect(sheet.media).toBe('all')
    expect(sheet.getAttribute('href')).toBe(typefaceSheet('sans'))
    expect(doc.cookie).toContain(`${FONT_SOURCE_COOKIE}=web`)

    unsubscribe()
    setFontSource('system')
    expect(seen).toEqual(['system', 'browser', 'web'])
  })

  test('setTypeface keeps web font sheet disabled under system/browser and activates matching face when returning to web', () => {
    const { doc, sheet } = mockDocument({ typeface: 'sans', fontSource: 'system', media: 'not all' })
    globalThis.document = doc

    setTypeface('serif')
    expect(doc.documentElement.dataset.typeface).toBe('serif')
    expect(sheet.media).toBe('not all')
    expect(sheet.dataset.href).toBe(typefaceSheet('serif'))
    expect(sheet.getAttribute('href')).toBeNull()
    expect(doc.cookie).toContain(`${TYPEFACE_COOKIE}=serif`)

    setFontSource('web')
    expect(sheet.media).toBe('all')
    expect(sheet.getAttribute('href')).toBe(typefaceSheet('serif'))
  })
})
