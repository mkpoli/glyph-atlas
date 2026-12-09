import { drawnForm } from './drawnForms.js'
import { isDescription } from './ids.js'

export const RARE_SITE = 'https://rare.glyphatlas.org'

const LOCALE_MAP = {
  en: 'en',
  ja: 'ja',
  'ja-x-classical': 'ja',
  'zh-Hant': 'zh-Hant',
  lzh: 'zh-Hant',
  'zh-Hans': 'zh-Hans',
  ko: 'ko',
  'ko-Kore': 'ko',
  vi: 'vi',
  'vi-Hani': 'vi',
}

/** Map a Glyph Atlas UI locale to the matching locale segment on rare.glyphatlas.org. */
export const rareLocale = loc => LOCALE_MAP[loc] ?? 'en'

/** Build a prefilled Rare Character Compendium `/new` URL for an unencoded IDS description, or null if not an IDS. */
export function rareNewUrl({ ids = '', cropId = '', grapheme = '', loc = 'en' } = {}) {
  if (typeof ids !== 'string' || !isDescription(ids)) return null
  const params = new URLSearchParams({ atlas_ids: ids })
  if (typeof cropId === 'string' && cropId.trim()) params.set('atlas_crop', cropId.trim())
  if (typeof grapheme === 'string' && [...grapheme].length === 1 && !drawnForm(grapheme) && grapheme !== ids) {
    params.set('atlas_grapheme', grapheme)
  }
  return `${RARE_SITE}/${rareLocale(loc)}/new?${params.toString()}`
}
