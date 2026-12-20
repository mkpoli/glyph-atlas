import { isTypeface, typefaceSheet } from './typeface.js'

/** Where character and interface fonts come from: site web fonts, OS system fonts, or the browser's defaults. */
export const FONT_SOURCES = ['web', 'system', 'browser']
export const FONT_SOURCE_COOKIE = 'atlas.fontSource'
export const isFontSource = value => FONT_SOURCES.includes(value)

const listeners = new Set()

/** Read the active font source from the document root (defaults to `'web'` during SSR or when unset). */
export function getFontSource() {
  if (typeof document === 'undefined') return 'web'
  const value = document.documentElement?.dataset?.fontSource
  return isFontSource(value) ? value : 'web'
}

/** Subscribe to client-side font-source changes; returns an unsubscribe callback. */
export function onFontSourceChange(listener) {
  listeners.add(listener)
  return () => { listeners.delete(listener) }
}

/** Attributes for `<link id="typeface-sheet">`: load the web-font sheet only under `web`. */
export function typefaceSheetAttrs(typeface, fontSource) {
  const href = typefaceSheet(typeface)
  if (fontSource === 'web') return `href="${href}" media="print" onload="if(document.documentElement.dataset.fontSource==='web')this.media='all'"`
  return `data-href="${href}" media="not all"`
}

/** `<noscript>` fallback link for the web-font sheet, omitted when web fonts are not selected. */
export function noscriptTypefaceSheet(typeface, fontSource) {
  if (fontSource !== 'web') return ''
  return `<link rel="stylesheet" href="${typefaceSheet(typeface)}" />`
}

/** Show `value` now and keep it for the next visit; the server reads the cookie to render the page with it. */
export function setFontSource(value) {
  if (!isFontSource(value)) return
  document.documentElement.dataset.fontSource = value
  const sheet = document.getElementById('typeface-sheet')
  if (sheet) {
    if (value === 'web') {
      const face = isTypeface(document.documentElement.dataset.typeface) ? document.documentElement.dataset.typeface : 'sans'
      sheet.media = 'all'
      sheet.setAttribute('href', typefaceSheet(face))
    } else {
      sheet.onload = null
      sheet.removeAttribute?.('onload')
      sheet.media = 'not all'
    }
  }
  document.cookie = `${FONT_SOURCE_COOKIE}=${value}; path=/; max-age=31536000; samesite=lax`
  for (const listener of listeners) listener(value)
}
