import { isSeal } from './cardTiers.js'
import { hasCharacterPage } from './issues.js'
import { styleParam } from './style.js'
import { idsPattern } from '../../../cloudflare/src/idsPattern.ts'
import { isSequence } from '../../../cloudflare/src/representation.ts'
import { decodeGlyphSlug, glyphSlug, isIvsText, slugFromCodePoint } from '../../../cloudflare/src/urlSlug.ts'

// The addresses of the collection, of a form (字体) and of a grapheme (字種). A page is of one of the
// three, and its address says which.

/** A code point or a sequence (`U+304B U+309A`) as it reads in an address: literal NFC text (`仮`, `か゚`),
 *  with `U+XXXX` only for variation selectors, PUA, compatibility ideographs, lone ASCII, or lone marks. */
export const slug = codePoint => slugFromCodePoint(codePoint)
const isEncodedSlugText = text => !isIvsText(text) && (hasCharacterPage(text) || /^\P{M}\p{M}+$/u.test(text))
const isCharacterSlugText = text => isEncodedSlugText(text) || isSequence(text)
/** An address's code points (from text-first or legacy `U+XXXX` slug), or null when it names none. */
export const unslug = value => {
  const decoded = decodeGlyphSlug(value)
  return decoded && isCharacterSlugText(decoded.text) ? decoded.codePoint : null
}

/** Non-default display options serialized into gallery and collection URLs. */
export function displayQuery({ roles = '', reviewed = '', withheld = '', layout = '', ink = '' } = {}) {
  return {
    ...(roles ? { roles } : {}),
    reviewed: reviewed === 'hide' ? 'hide' : '',
    withheld: withheld === 'show' ? 'show' : '',
    layout: layout === 'grid' ? 'grid' : '',
    ink: ink === 'bw' ? 'bw' : '',
  }
}

/** Parses explicit display options from URL search params; absent or unknown values return null. */
export function readDisplayParams(searchParams) {
  const get = name => searchParams?.get?.(name) ?? ''
  const pick = (name, allowed) => { const v = get(name); return allowed.includes(v) ? v : null }
  return {
    reviewed: pick('reviewed', ['hide', 'show']),
    withheld: pick('withheld', ['show', 'hide']),
    reported: pick('reported', ['show', 'hide']),
    layout: pick('layout', ['grid', 'collage']),
    ink: pick('ink', ['bw', 'original']),
  }
}

/** What a form's page asks for the examples no claim names a grapheme for. */
export const UNASSIGNED_READING = 'unassigned'
/** The grapheme a form's page is narrowed to (`grapheme=時`, or `U+6642`) as its key, the word for the
 *  unassigned, or '' for none. */
export const readAsParam = value => !value ? '' : value === UNASSIGNED_READING ? value : unslug(value) ?? ''
const readAsSlug = key => !key || key === UNASSIGNED_READING ? key : decodeURIComponent(slug(key))

/** The widening a page is shown with: a grapheme's page gathers every form of it, and a character's shows
 *  the character alone, or with its 異体字 (`scope=variants`). */
export const expandFor = (of, scope = null) => of === 'grapheme' ? 'grapheme' : scope === 'variants' ? 'variants' : 'none'
const pageAddress = (of, codePoint, { scope = null, grapheme = '', visual = '', style = '', order = '', sort = '', per = '', years = '', work = '', roles = '', reviewed = '', withheld = '', layout = '', ink = '' } = {}) => {
  const perNum = Number(per)
  const perValue = (order === 'book' || work) && [12, 24, 120].includes(perNum) ? String(perNum) : ''
  const sortValue = (order === 'book' || work) && ['fewest', 'year', 'year_desc'].includes(sort) ? sort : ''
  const query = new URLSearchParams(Object.entries({ scope, grapheme: of === 'form' && scope !== 'variants' ? readAsSlug(grapheme) : '', visual, style, order, sort: sortValue, per: perValue, years, work, ...displayQuery({ roles, reviewed, withheld, layout, ink }) }).filter(([, value]) => value))
  return `/${of}/${slug(codePoint)}` + (query.size ? '?' + query : '')
}
/** The page of one encoded form, with the scope (`variants`), the grapheme its examples are read as
 *  (`grapheme`), style group, order and years it is shown with. */
export const characterAddress = (codePoint, shown = {}) => pageAddress('form', codePoint, shown)

/** The page of a structure (構形), optionally scoped to one grapheme's forms and crops. */
export const structureAddress = (id, grapheme = '', shown = {}) => {
  const query = new URLSearchParams(Object.entries({ grapheme, ...displayQuery(shown) }).filter(([, value]) => value))
  return `/structure/${encodeURIComponent(id)}` + (query.size ? '?' + query : '')
}

/** The page of a described form (e.g. an IVS or IDS form), preferring text-first slugs over `fm:` IDs. */
export const formAddress = (id, grapheme = '', shown = {}, text = '') => {
  const segment = text ? glyphSlug(text) : /^fm:/i.test(id) ? encodeURIComponent(id) : glyphSlug(id)
  const query = new URLSearchParams(Object.entries({ grapheme, ...displayQuery(shown) }).filter(([, value]) => value))
  return `/form/${segment}` + (query.size ? '?' + query : '')
}

/** The page of a grapheme, by its key and the text it is shown as, with the visual group, style group,
 * order and years it is shown with; a member's key leads to its grapheme's page. A grapheme of more than
 * one character has no page of its own, so its address narrows the collection to it. */
export const graphemeAddress = (key, text, shown = {}) => hasCharacterPage(text) ? pageAddress('grapheme', key, shown) : collectionAddress({ grapheme: key, ...displayQuery(shown) })

/** The grapheme a card's character is a form of: a card that names none is its own. */
export const graphemeOf = card => card.grapheme ?? card
/** The grapheme key an address leads to when it names a card's character, for a round or a listing: its
 *  grapheme's, which a key that was a head's before a table filed it under another leads to as well. A small
 *  seal character's is its own (docs/decisions/0015-small-seal-forms.md). */
export const ledTo = card => isSeal(card.char) ? card.code_point : graphemeOf(card).code_point
/** The page a card's gallery is on, as it is widened. */
export const galleryAddress = (card, expand, shown = {}) => expand === 'grapheme' ? graphemeAddress(graphemeOf(card).code_point, graphemeOf(card).char, shown)
  : characterAddress(card.code_point, { ...shown, scope: expand === 'variants' ? 'variants' : null })
/** The page a path names, `{ of: 'character' | 'grapheme', codePoint }`, or null.
 *  Excludes IVS and IDS `/form/` pages, which are loaded by `formGlyphs` rather than `/layers/characters/`. */
export function galleryPage(path) {
  const [, of, value] = /^\/(form|character|grapheme)\/([^/]+)$/.exec(path) ?? []
  const decoded = of ? decodeGlyphSlug(value) : null
  return decoded && isEncodedSlugText(decoded.text)
    ? { of: of === 'grapheme' ? 'grapheme' : 'character', codePoint: decoded.codePoint }
    : null
}

/** The address search engines keep for a page, without its language: a grapheme page is always
 *  canonical for the grapheme, and a form page is canonical for the form (without variant widening). */
export function canonicalAddress(card, expand) {
  return galleryAddress(card, expand === 'variants' ? 'none' : expand)
}

/** The collection with a search and filters: a grapheme key, a work's document id, a script group, a style group, the
 *  order (one of `LISTING_ORDERS`, else dealt from a seed) and display options. */
/** Script groups accepted by the collection listing. */
export const COLLECTION_GROUPS = ['all', 'kana', 'kanji', 'hangul', 'gugyeol', 'tangut', 'seal']
const COLLECTION_GROUP_ITEMS = COLLECTION_GROUPS.filter(g => g !== 'all')
const COLLECTION_GROUP_SET = new Set(COLLECTION_GROUP_ITEMS)

/** Parse a `group` query parameter (single or comma-separated script groups) into `'all'` or canonical comma-separated list. */
export function parseGroupParam(value) {
  if (!value || value === 'all') return 'all'
  const picked = new Set()
  for (const raw of String(value).split(',')) {
    const term = raw.trim()
    if (term === 'all') return 'all'
    if (COLLECTION_GROUP_SET.has(term)) picked.add(term)
  }
  const ordered = COLLECTION_GROUP_ITEMS.filter(g => picked.has(g))
  return !ordered.length || ordered.length === COLLECTION_GROUP_ITEMS.length ? 'all' : ordered.join(',')
}

/** Selected individual script groups from a `group` parameter (empty array means `'all'`). */
export function selectedGroups(value) {
  const norm = parseGroupParam(value)
  return norm === 'all' ? [] : norm.split(',')
}

/** Toggle one script group in a multi-select `group` parameter; picking `'all'` or every group resets to `'all'`. */
export function toggleGroupParam(current, group) {
  if (!group || group === 'all' || !COLLECTION_GROUP_SET.has(group)) return 'all'
  const picked = new Set(selectedGroups(current))
  if (picked.has(group)) picked.delete(group)
  else picked.add(group)
  const ordered = COLLECTION_GROUP_ITEMS.filter(g => picked.has(g))
  return !ordered.length || ordered.length === COLLECTION_GROUP_ITEMS.length ? 'all' : ordered.join(',')
}
/** Unknown-state layers accepted by the collection listing. */
export const COLLECTION_UNKNOWN_LAYERS = ['grapheme', 'structure', 'form']
/** Composable layer filter states (`has`, `none`, `unknown`) for `g`, `st`, and `fm`. */
export const LAYER_FILTER_STATES = ['has', 'none', 'unknown']
/** The character orders the collection lists its crops in character by character. */
export const CHARACTER_ORDERS = ['code', 'strokes', 'most', 'fewest']
/** All orders the collection listing supports, including original page typesetting order (`page`) for a work. */
export const LISTING_ORDERS = ['page', ...CHARACTER_ORDERS]
export function collectionAddress({ q = '', grapheme = '', work = '', group = 'all', style = '', order = '', unknown = '', g = '', st = '', fm = '', ids = '', flagged = '', reported = '', roles = '', reviewed = '', withheld = '', layout = '', ink = '' } = {}) {
  const validOrder = LISTING_ORDERS.includes(order) && (order !== 'page' || Boolean(work)) ? order
    : (work && order === 'random' ? 'random' : '')
  const validG = LAYER_FILTER_STATES.includes(g) ? g : ''
  const validSt = LAYER_FILTER_STATES.includes(st) ? st : ''
  const validFm = LAYER_FILTER_STATES.includes(fm) ? fm : ''
  const hasLayerParams = Boolean(validG || validSt || validFm)
  const validUnknown = !hasLayerParams && !flagged && COLLECTION_UNKNOWN_LAYERS.includes(unknown) ? unknown : ''
  const query = new URLSearchParams(Object.entries({ q, grapheme, ids: idsPattern(ids) ?? '', work, group: group === 'all' ? '' : group, style, order: validOrder, unknown: validUnknown,
    g: validG, st: validSt, fm: validFm,
    flagged: flagged ? '1' : '', reported: reported === 'show' ? 'show' : '',
    ...displayQuery({ roles, reviewed, withheld, layout, ink }) }).filter(([, value]) => value))
  return '/' + (query.size ? '?' + query : '')
}

/** Parses and validates collection filter parameters from URL search params (shared by SSR, mount, and history sync). */
export function readCollectionParams(searchParams, { defaultFlagged = false, defaultOrder = 'random' } = {}) {
  const get = name => searchParams?.get?.(name) ?? ''
  const q = get('q').trim()
  const grapheme = get('grapheme')
  const work = get('work')
  const rawGroup = get('group')
  const group = parseGroupParam(rawGroup)
  const style = styleParam(get('style'))
  const flagged = defaultFlagged || get('flagged') === '1'
  const reported = get('reported') === 'show' ? 'show' : 'hide'
  const pickLayer = name => { const v = get(name); return LAYER_FILTER_STATES.includes(v) ? v : '' }
  let g = pickLayer('g'), st = pickLayer('st'), fm = pickLayer('fm')
  const rawUnknown = get('unknown')
  const unknown = flagged ? '' : (COLLECTION_UNKNOWN_LAYERS.includes(rawUnknown) ? rawUnknown : '')
  // Map legacy `?unknown=<layer>` into the unified `(g, st, fm)` layer state when not explicitly set.
  if (unknown && !g && !st && !fm) {
    if (unknown === 'grapheme') g = 'unknown'
    else if (unknown === 'structure') st = 'unknown'
    else if (unknown === 'form') fm = 'unknown'
  }
  // An IDS pattern takes the place of a search, a grapheme and the layer filters, which each take its place.
  const ids = q || grapheme || g || st || fm ? '' : idsPattern(get('ids')) ?? ''
  const rawOrder = get('order')
  const given = rawOrder === 'random' ? 'random'
    : LISTING_ORDERS.includes(rawOrder) && (rawOrder !== 'page' || Boolean(work)) ? rawOrder
    : (work && !rawOrder ? 'page' : defaultOrder)
  // The characters a pattern finds are listed one after another, or in a work's page order, never dealt.
  const order = ids && !flagged && (!given || given === 'random') ? (work ? 'page' : 'code') : given
  return { q, grapheme, work, group, style, order, unknown, g, st, fm, ids, flagged, reported }
}

/** Matches a `work` filter string (exact id, comma-separated ids, or `prefix:*` glob) against a document id. */
export function workMatchesDocument(work, docId) {
  if (!work || !docId) return false
  for (const raw of work.split(',')) {
    const token = raw.trim()
    if (!token) continue
    if (token.endsWith(':*') && token.length > 2) {
      if (docId.startsWith(token.slice(0, -1))) return true
    } else if (docId === token) {
      return true
    }
  }
  return false
}
