import { error, redirect } from '@sveltejs/kit'
import { expandFor, formAddress, graphemeAddress, graphemeOf, unslug } from './addresses.js'
import { cardGallery, galleryCard } from './gallery.js'
import { structureDetail } from './layers.js'
import { formGlyphs } from './forms.js'
import { writtenLabel } from './identity.js'
import { keyText } from './codePoints.js'
import { hasCharacterPage, pointOf } from './issues.js'
import { runsWith } from './frequentRuns.js'
import { localize } from './i18n.svelte.js'
import { isSequence, typed } from '../../../cloudflare/src/representation.ts'
import { decodeGlyphSlug, isIvsText } from '../../../cloudflare/src/urlSlug.ts'

/**
 * Server loader of a character's page and a grapheme's (`of`): its gallery with the scope, visual group,
 * style group, order and years the address asks for. A grapheme has one page, under its head, and an
 * address naming another of its members leads there. A grapheme of more than one character has none.
 */
export async function loadGallery(of, { fetch, params, url }) {
  const codePoint = unslug(params.code)
  if (!codePoint) error(404, 'Not a character address.')
  const asked = name => url.searchParams.get(name) ?? ''
  // A busy database is named, so the page loads itself again once it is back.
  const refused = e => error(e.status === 404 ? 404 : 503, { message: e.message, code: e.code === 'busy' ? 'busy' : undefined })
  const card = await galleryCard(codePoint, { fetch }).catch(refused), head = graphemeOf(card)
  const narrowed = { roles: asked('roles'), visual: asked('visual'), style: asked('style'), order: asked('order'), sort: asked('sort'), per: asked('per'), years: asked('years'), work: asked('work'), reviewed: asked('reviewed'), withheld: asked('withheld'), layout: asked('layout'), ink: asked('ink') }
  if (of === 'grapheme' && !(head.code_point === card.code_point && hasCharacterPage(head.char))) {
    const [path, query] = graphemeAddress(head.code_point, head.char, narrowed).split('?')
    redirect(307, localize(path, params.lang) + (query ? '?' + query : ''))
  }
  const [gallery, runs] = await Promise.all([
    cardGallery(card, expandFor(of, asked('scope')), narrowed, { fetch }).catch(refused),
    // The frequent runs the character is part of, shown with its gallery; the view reads them itself if they do not come.
    runsWith(keyText(codePoint), { fetch, signal: AbortSignal.timeout(5000) }).catch(() => null),
  ])
  return { gallery: { ...gallery, runs } }
}

/**
 * Server loader of a structure's (構形) page: reuses the same gallery shape as grapheme and character
 * pages, keeping the header intact while filtering the gallery crops to that structure alone.
 */
export async function loadStructureGallery({ fetch, params, url }) {
  const refused = e => error(e.status === 404 ? 404 : 503, { message: e.message, code: e.code === 'busy' ? 'busy' : undefined })
  const graphemeCode = url.searchParams.get('grapheme') ?? ''
  const found = await structureDetail(params.id, graphemeCode, { fetch }).catch(refused)
  const headCode = found.grapheme?.code_point ?? ''
  const [card, runs] = await Promise.all([
    headCode
      ? galleryCard(headCode, { fetch }).catch(refused)
      : Promise.resolve({ char: found.label, code_point: '', characters: [], derived: [], jibo: [], expansions: [], candidates: null }),
    headCode ? runsWith(keyText(headCode), { fetch, signal: AbortSignal.timeout(5000) }).catch(() => null) : Promise.resolve(null),
  ])
  const local = (found.items ?? []).filter(item => item.origin !== 'corpus').map(item => ({ ...item, origin: 'collection' }))
  const corpus = (found.items ?? []).filter(item => item.origin === 'corpus').map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
  return {
    gallery: {
      picked: card,
      expand: 'grapheme',
      structure: { id: found.id, label: found.label, parent: found.parent ?? null, folded: found.folded ?? [] },
      visual: '', style: '', order: '', years: '', styled: false,
      localStyles: null, corpusStyles: null, localStylesReviewed: null, corpusStylesReviewed: null, localStylesFlagged: null, corpusStylesFlagged: null,
      local, localAfter: null, total: local.length, available: local.length, withheld: 0,
      corpus, corpusTotal: corpus.length, corpusAfter: null, corpusFault: null,
      analysis: card.visual_analysis ?? null, familyTotal: found.count ?? local.length + corpus.length, unassignedCount: 0,
      runs,
    },
  }
}

const isVariationSelector = code => (code >= 0xFE00 && code <= 0xFE0F) || (code >= 0xE0100 && code <= 0xE01EF)

/** Infers the grapheme (or character) code point to display in the header for a described form:
 *  prefers the most frequent grapheme among its crops, falling back to the base character of an
 *  IVS or single-character form when the form currently has no crops. */
export function inferFormGrapheme(found) {
  const counts = new Map()
  for (const item of found?.items ?? []) {
    const code = item.grapheme || item.code_point
    if (code) counts.set(code, (counts.get(code) ?? 0) + 1)
  }
  if (counts.size) {
    let best = '', max = 0
    for (const [code, n] of counts) if (n > max) { best = code; max = n }
    return best
  }
  const chars = [...(found?.form ?? '')]
  if (chars.length === 1 && hasCharacterPage(chars[0])) return pointOf(chars[0])
  if (chars.length === 2 && hasCharacterPage(chars[0]) && isVariationSelector(chars[1].codePointAt(0))) return pointOf(chars[0])
  return ''
}

/** Whether a gallery lists and counts no crop at all. A corpus that did not answer is not an empty one.
 *  The card of an unencoded description carries no counts of its own, so only its gallery tells. */
const isEmpty = gallery => !gallery.corpusFault
  && ![gallery.total, gallery.available, gallery.withheld, gallery.corpusTotal, gallery.local.length, gallery.corpus.length].some(Boolean)

/**
 * Server loader of a described form's page: reuses the same gallery shape as grapheme, character
 * and structure pages, keeping the grapheme header intact with the form highlighted while showing
 * only the crops carrying that form. A sequence that names no described form is shown as a character.
 * One with no crops, in another spelling than the site's own (`typed`), leads to the page of that spelling.
 */
export async function loadFormGallery({ fetch, params, url }) {
  const decoded = decodeGlyphSlug(params.id)
  if (decoded && !isIvsText(decoded.text) && !isSequence(decoded.text) && (hasCharacterPage(decoded.text) || /^\P{M}\p{M}+$/u.test(decoded.text))) {
    return loadGallery('character', { fetch, params: { ...params, code: params.id }, url })
  }
  const refused = e => error(e.status === 404 ? 404 : 503, { message: e.message, code: e.code === 'busy' ? 'busy' : undefined })
  const rawGrapheme = url.searchParams.get('grapheme') ?? ''
  const askedGrapheme = rawGrapheme ? (unslug(rawGrapheme) ?? rawGrapheme) : ''
  // A sequence with no described form is still a character of its own (an unencoded IDS with crops): its page is its gallery.
  const spelling = decoded && isSequence(decoded.text) ? typed(decoded.text) : null
  const spelled = spelling?.scheme === 'ids' && spelling.value !== decoded.text ? spelling.value : ''
  let found
  try {
    found = await formGlyphs(decoded ? decoded.text : params.id, { fetch })
  } catch (e) {
    if (e.status !== 404 || !decoded || !isSequence(decoded.text)) throw refused(e)
    if (spelled) {
      found = await formGlyphs(spelled, { fetch }).catch(err => (err.status === 404 ? null : refused(err)))
    }
  }
  if (!found) {
    const at = { fetch, params: { ...params, code: params.id } }
    const shown = await loadGallery('character', { ...at, url })
    if (spelled && isEmpty(shown.gallery)) {
      // The address may narrow the page, so what stands there is asked for whole, withheld crops included.
      const whole = await loadGallery('character', { ...at, url: new URL('?withheld=show', url) })
      // Crops can be put back under the old spelling, so the address is not moved for good.
      if (isEmpty(whole.gallery)) redirect(307, localize(formAddress('', '', {}, spelled), params.lang) + url.search)
    }
    return shown
  }
  if (/^fm:/i.test(params.id) && found.scheme !== 'unicode' && found.form) {
    const [path, query] = formAddress(found.id, rawGrapheme, {}, found.form).split('?')
    const extra = new URLSearchParams(url.searchParams)
    if (query) for (const [k, v] of new URLSearchParams(query)) extra.set(k, v)
    redirect(301, localize(path, params.lang) + (extra.size ? '?' + extra : ''))
  }
  const local = (found.items ?? []).filter(item => item.origin !== 'corpus').map(item => ({ ...item, origin: 'collection' }))
  const corpus = (found.items ?? []).filter(item => item.origin === 'corpus').map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
  const headCode = askedGrapheme || inferFormGrapheme(found)
  const fallbackCard = {
    char: found.form, code_point: '', characters: [], derived: [], jibo: [], expansions: [], candidates: null,
    grapheme: { char: found.form, code_point: '', members: [] },
    variants: { forms: [{ char: found.form, code_point: null, form: found.id, scheme: found.scheme, count: local.length, corpus_count: corpus.length }] },
  }
  const [card, runs] = await Promise.all([
    headCode
      ? galleryCard(headCode, { fetch }).catch(e => (e.status === 404 ? fallbackCard : refused(e)))
      : Promise.resolve(fallbackCard),
    headCode && keyText(headCode) ? runsWith(keyText(headCode), { fetch, signal: AbortSignal.timeout(5000) }).catch(() => null) : Promise.resolve(null),
  ])
  return {
    gallery: {
      picked: card,
      expand: 'grapheme',
      form: { id: found.id, scheme: found.scheme, form: found.form, grapheme: rawGrapheme },
      visual: '', style: '', order: '', years: '', styled: false,
      localStyles: null, corpusStyles: null, localStylesReviewed: null, corpusStylesReviewed: null, localStylesFlagged: null, corpusStylesFlagged: null,
      local, localAfter: null, total: local.length, available: local.length, withheld: 0,
      corpus, corpusTotal: corpus.length, corpusAfter: null, corpusFault: null,
      analysis: card.visual_analysis ?? null, familyTotal: found.count ?? local.length + corpus.length, unassignedCount: 0,
      runs,
    },
  }
}
