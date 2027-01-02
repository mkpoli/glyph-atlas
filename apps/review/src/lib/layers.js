import { t } from './i18n.svelte.js'
import { isBusy, isReload, waitOut } from './busy.svelte.js'
import { afterWrite } from './client.js'

/** How long a read may take, and how many may run out of it before the reader hears of it. */
const TIMEOUT = 15000, TIMEOUTS = 3

/**
 * The character layer's API: candidate search, exact characters, graphemes and ligatures. While the
 * database takes an import a read is refused as busy or gets no answer in time; in the browser it is then
 * asked again, as `request` asks, unless the caller holds the read to a `signal` of its own.
 */
async function get(path, params = {}, { fetch: send = fetch, signal, ...options } = {}) {
  const query = new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null))
  let late = 0
  const answer = async () => {
    try {
      const response = await send(path + (query.size ? '?' + query : ''), {
        headers: { accept: 'application/json' }, priority: 'high', signal: signal ?? AbortSignal.timeout(TIMEOUT), ...options,
      })
      return { response, value: await response.json().catch(error => { if (error?.name === 'TimeoutError') throw error; return {} }) }
    } catch (error) {
      if (signal || error?.name !== 'TimeoutError') throw error
      return { response: new Response(null, { status: 503 }), value: { code: ++late < TIMEOUTS ? 'busy' : 'late' } }
    }
  }
  let { response, value } = await answer()
  if (!signal && typeof window !== 'undefined' && isBusy(response, value)) ({ response, value } = await waitOut(answer, { response, value }))
  if (!response.ok) {
    // A page this tab asked for in a way the site no longer answers asks for a reload.
    const error = new Error(isReload(response, value) ? t('client.reload') : isBusy(response, value) || value.code === 'late' ? t('client.busy')
      : typeof value.detail === 'string' ? value.detail : t('layers.readError'))
    error.status = response.status
    error.code = value.code === 'late' ? 'busy' : value.code
    throw error
  }
  return value
}

/** The candidate list the search box shows: characters, with their own counts, for a typed query. */
export const suggest = (q, limit = 8, signal) => q ? get('/layers/suggest', { q, limit }, { signal, priority: 'high' }) : Promise.resolve(null)
export const search = (q, expand = 'none') => get('/layers/search', { q, expand })
/** What the IDS editor starts from: a character's descriptions and the substitutes of their components. */
export const ids = char => get('/layers/ids', { c: char })
const inflightStructures = new Map()
afterWrite(() => inflightStructures.clear())
/** The 構形 groups of these characters: `{ items: [{ id, label, chars, claimed, folded }], filed }`,
 *  `claimed` naming who filed a form there, `folded` the 構形 that stand under the group's, folded by a
 *  reader (`by`) or as a layout of it (⿰辵禺 of ⿺辶禺, nobody named), and `filed` the other 構形 readers filed a form under. `of` are the characters whose regional shapes are
 *  among the names. */
export function structures(chars, of = '', grapheme = '', derived = false, options = {}) {
  const params = { c: chars, of, ...(grapheme ? { grapheme } : {}), ...(derived ? { derived: '1' } : {}) }
  if (options?.fetch) return get('/layers/structures', params, options)
  const key = `${chars}\0${of}\0${grapheme}\0${derived ? 1 : 0}`
  if (!inflightStructures.has(key)) {
    const req = get('/layers/structures', params, options).finally(() => {
      if (inflightStructures.get(key) === req) inflightStructures.delete(key)
    })
    inflightStructures.set(key, req)
  }
  return inflightStructures.get(key)
}
/** One structure's page data: its label, forms, folded layouts and filtered crops. */
export const structureDetail = (id, grapheme = '', options) =>
  get('/layers/structures/' + encodeURIComponent(id), { grapheme: grapheme || undefined }, options)
export const character = (codePoint, expand = 'none', { derived, ...options } = {}) =>
  get('/layers/characters/' + encodeURIComponent(codePoint), { expand, ...(derived === false ? { derived: '0' } : {}) }, options)
export const occurrences = (codePoint, params = {}, options) => get('/layers/occurrences', { code_point: codePoint, ...params }, options)
/** What a crop of a grapheme with no character of its own may be: `{ head, members, variants, related, derived, forms }`
 *  (`graphemeBar.js`). */
export const graphemeForms = codePoint => get('/layers/graphemes/' + encodeURIComponent(codePoint) + '/forms')
export const graphemes = (params = {}) => get('/layers/graphemes', params)
export const ligatures = () => get('/layers/ligatures')
/** Copies of corpus glyphs from a seed's point of their shuffle, of one script group or of every one ('all'), optionally narrowed to one style group. */
export const gallery = (limit = 24, seed = 0, group = 'all', style = '', options) => get('/layers/gallery', { limit, seed, group: group === 'all' ? '' : group, style }, options)
/** A page of a character's corpus glyphs, from the cursor the page before named (`next`), or the first. */
export const candidates = (codePoint, limit = 24, after = null, params = {}, options) => get('/layers/candidates', { code_point: codePoint, limit, after, ...params }, options)
export const decades = (codePoint, params = {}, options) => get('/layers/decades', { code_point: codePoint, ...params }, options)
/** A page of the books a character's crops come from, each with its first crops; with `document`, more of that book's. */
export const bookGallery = (codePoint, params = {}, options) => get('/layers/books', { code_point: codePoint, ...params }, options)
export const layerSummary = () => get('/layers/summary')

/** `2 crops · 212 line matches` — the two evidence kinds, never added into one number. */
export function countsLabel(counts) {
  if (!counts) return ''
  const parts = []
  if (counts.glyphs != null) parts.push(t('layers.crops.count', { count: counts.glyphs }))
  if (counts.lines) parts.push(t('layers.lineMatches.count', { count: counts.lines }))
  if (counts.pages) parts.push(t('layers.pageMatches.count', { count: counts.pages }))
  if (!parts.length && counts.imported) parts.push(t('layers.inCollection.count', { count: counts.imported }))
  return parts.join(' · ')
}

/** The evidence of a character that is no crop of it: the lines and pages it is transcribed on. */
export const matchesLabel = counts => [counts?.lines && t('layers.lineMatches.count', { count: counts.lines }), counts?.pages && t('layers.pageMatches.count', { count: counts.pages })]
  .filter(Boolean).join(' · ')

/** What a row's own collection holds, when the corpus knows nothing about the character. */
export function ownLabel(row) {
  return row?.occurrence_count ? t('layers.inCollection.count', { count: row.occurrence_count }) : t('layers.noOccurrenceYet')
}
