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

/** A record's public code: its id in hexadecimal, at least four digits (R+1929 is record 6441). */
export const rareCode = id => 'R+' + id.toString(16).toUpperCase().padStart(4, '0')

/** The page of a Compendium record by its code. */
export const rareRecordUrl = (code, loc = 'en') => `${RARE_SITE}/${rareLocale(loc)}/${code}`

/** The codes of the records an answer of the Compendium's `/api/match` lists, in its order. */
export const matchedCodes = rows => Array.isArray(rows)
  ? [...new Set(rows.flatMap(row => Number.isSafeInteger(row?.id) && row.id > 0 ? [rareCode(row.id)] : []))]
  : []

// The codes of each description that has records, read once a page. A description with none is asked again
// next time, since a reader may have just added it; so is one whose read failed or took too long.
const matched = new Map()
const MATCH_TIMEOUT = 5000
/** The codes of the Compendium records with this description sequence; none when it is no description or
 *  the Compendium does not answer. */
export function rareRecords(ids, read = fetch) {
  if (typeof ids !== 'string' || !isDescription(ids)) return Promise.resolve([])
  if (!matched.has(ids)) {
    const asked = read(`${RARE_SITE}/api/match?ids=${encodeURIComponent(ids)}`,
      { headers: { accept: 'application/json' }, signal: AbortSignal.timeout(MATCH_TIMEOUT) })
      .then(response => response.ok ? response.json() : Promise.reject(new Error(String(response.status))))
      .then(matchedCodes)
      .catch(() => [])
      .then(codes => { if (!codes.length && matched.get(ids) === asked) matched.delete(ids); return codes })
    matched.set(ids, asked)
  }
  return matched.get(ids)
}
