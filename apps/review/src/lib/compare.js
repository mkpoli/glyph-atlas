import { graphemeOf, slug, unslug } from './addresses.js'
import { FINE_STYLES, styleParam } from './style.js'

// Pure helpers for side-by-side comparison of two characters or graphemes:
// URL parsing/serialization, relationship classification, counterpart suggestions,
// crop list merging, and style distribution breakdown.

/** Curated pairs offered when both comparison slots are empty. */
export const COMPARE_PRESETS = [
  { a: 'U+4EEE', aChar: '仮', b: 'U+5047', bChar: '假' },
  { a: 'U+570B', aChar: '國', b: 'U+56FD', bChar: '国' },
  { a: 'U+908A', aChar: '邊', b: 'U+8FBA', bChar: '辺' },
  { a: 'U+3042', aChar: 'あ', b: 'U+5B89', bChar: '安' },
]

const querySlug = codePoint => (codePoint ? decodeURIComponent(slug(codePoint)) : '')

/** Build the `/compare` URL for two optional code points and shared filter options. */
export function compareAddress(a = '', b = '', { scope = '', style = '', order = '' } = {}) {
  const cleanStyle = styleParam(style)
  const query = new URLSearchParams(
    Object.entries({
      a: querySlug(a),
      b: querySlug(b),
      scope: scope === 'grapheme' ? 'grapheme' : '',
      style: cleanStyle,
      order: order === 'year' ? 'year' : '',
    }).filter(([, value]) => value),
  )
  return '/compare' + (query.size ? '?' + query : '')
}

/** Parse `/compare` URL search params into validated code points and shared options. */
export function compareOptions(searchParams) {
  const get = key => searchParams?.get?.(key) ?? ''
  const rawA = get('a')
  const rawB = get('b')
  return {
    a: rawA ? (unslug(rawA) ?? '') : '',
    b: rawB ? (unslug(rawB) ?? '') : '',
    scope: get('scope') === 'grapheme' ? 'grapheme' : '',
    style: styleParam(get('style')),
    order: get('order') === 'year' ? 'year' : '',
  }
}

/** Classify the structural/graphemic relationship between two loaded character cards. */
export function compareRelation(cardA, cardB) {
  if (!cardA?.code_point || !cardB?.code_point) return null
  if (cardA.code_point === cardB.code_point) return 'same-form'
  const gA = graphemeOf(cardA)?.code_point
  const gB = graphemeOf(cardB)?.code_point
  if (gA && gB && gA === gB) return 'same-grapheme'
  const variantsA = cardA.variants?.items ?? []
  const variantsB = cardB.variants?.items ?? []
  if (variantsA.some(v => v.code_point === cardB.code_point) || variantsB.some(v => v.code_point === cardA.code_point)) {
    return 'variant'
  }
  const jiboA = cardA.jibo ?? []
  const jiboB = cardB.jibo ?? []
  if (jiboA.some(j => j.code_point === cardB.code_point) || jiboB.some(j => j.code_point === cardA.code_point)) {
    return 'jibo'
  }
  const derivedA = cardA.derived ?? []
  const derivedB = cardB.derived ?? []
  if (derivedA.some(d => d.code_point === cardB.code_point) || derivedB.some(d => d.code_point === cardA.code_point)) {
    return 'derived'
  }
  return 'distinct'
}

/** Suggest up to `limit` counterpart characters to compare against `card` (same-grapheme members, variants, jibo, derived). */
export function suggestCounterparts(card, limit = 8) {
  if (!card?.code_point) return []
  const seen = new Set([card.code_point])
  const out = []
  const push = (item, reason) => {
    if (!item?.code_point || !item?.char || seen.has(item.code_point) || out.length >= limit) return
    seen.add(item.code_point)
    out.push({ char: item.char, code_point: item.code_point, reason })
  }
  const members = [...(graphemeOf(card)?.members ?? [])]
    .sort((x, y) => ((y.count ?? 0) + (y.corpus_count ?? 0)) - ((x.count ?? 0) + (x.corpus_count ?? 0)))
  for (const m of members) push(m, 'grapheme')
  for (const v of card.variants?.items ?? []) push(v, 'variant')
  for (const j of card.jibo ?? []) push(j, 'jibo')
  for (const d of card.derived ?? []) push(d, 'derived')
  return out
}

/** Merge a side's local collection and corpus crops in display order, deduplicating by id. */
export function mergedCrops(gallery) {
  if (!gallery) return []
  const seen = new Set()
  const items = []
  for (const item of [...(gallery.local ?? []), ...(gallery.corpus ?? [])]) {
    if (!item?.id || seen.has(item.id)) continue
    seen.add(item.id)
    items.push(item)
  }
  return items
}

/** Total known crops (collection + corpus) for a loaded comparison gallery. */
export function totalCropCount(gallery) {
  if (!gallery) return 0
  return (gallery.total ?? gallery.local?.length ?? 0) + (gallery.corpusTotal ?? gallery.corpus?.length ?? 0)
}

/** Compute normalized style distribution entries for a loaded comparison gallery. */
export function styleBreakdown(gallery) {
  if (!gallery || (!gallery.localStyles && !gallery.corpusStyles)) return { total: 0, entries: [] }
  const local = gallery.localStyles ?? {}
  const corpus = gallery.corpusStyles ?? {}
  const entries = FINE_STYLES
    .map(style => ({ style, count: (local[style] ?? 0) + (corpus[style] ?? 0) }))
    .filter(e => e.count > 0)
  const total = entries.reduce((sum, e) => sum + e.count, 0)
  return {
    total,
    entries: entries.map(e => ({ ...e, share: total > 0 ? e.count / total : 0 })),
  }
}
