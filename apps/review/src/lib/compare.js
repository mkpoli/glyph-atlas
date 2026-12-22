import { graphemeOf, slug, unslug } from './addresses.js'
import { FINE_STYLES, styleParam } from './style.js'

// Pure helpers for side-by-side comparison of any two targets across Glyph Atlas layers:
// encoded forms, graphemes, structures (構形), and described forms (IVS/IDS).

/** Curated pairs offered when both comparison slots are empty. */
export const COMPARE_PRESETS = [
  {
    a: { kind: 'form', codePoint: 'U+4EEE' },
    aLabel: '仮',
    b: { kind: 'form', codePoint: 'U+5047' },
    bLabel: '假',
  },
  {
    a: { kind: 'grapheme', codePoint: 'U+570B' },
    aLabel: '國',
    b: { kind: 'form', codePoint: 'U+56FD' },
    bLabel: '国',
  },
  {
    a: { kind: 'form', codePoint: 'U+908A' },
    aLabel: '邊',
    b: { kind: 'form', codePoint: 'U+8FBA' },
    bLabel: '辺',
  },
  {
    a: { kind: 'form', codePoint: 'U+3042' },
    aLabel: 'あ',
    b: { kind: 'form', codePoint: 'U+5B89' },
    bLabel: '安',
  },
]

const querySlug = codePoint => (codePoint ? decodeURIComponent(slug(codePoint)) : '')

/** Normalize a string code point or target object into a typed CompareTarget, or null. */
export function normalizeTarget(input, fallbackKind = 'form') {
  if (!input) return null
  if (typeof input === 'string') {
    const parsed = parseTargetParam(input)
    if (parsed) return parsed
    const cp = unslug(input)
    if (!cp) return null
    return { kind: fallbackKind === 'grapheme' ? 'grapheme' : 'form', codePoint: cp }
  }
  const kind = input.kind
  if (kind === 'grapheme' || kind === 'form') {
    const cp = input.codePoint ? (unslug(input.codePoint) ?? input.codePoint) : ''
    return cp ? { kind, codePoint: cp } : null
  }
  if (kind === 'structure' || kind === 'described') {
    const id = String(input.id ?? '').trim()
    if (!id) return null
    const rawG = String(input.grapheme ?? '').trim()
    const grapheme = rawG ? (unslug(rawG) ?? rawG) : ''
    return grapheme ? { kind, id, grapheme } : { kind, id }
  }
  return null
}

/** Serialize one CompareTarget into a compact query parameter string. */
export function formatTargetParam(target) {
  const norm = normalizeTarget(target)
  if (!norm) return ''
  if (norm.kind === 'form') return querySlug(norm.codePoint)
  if (norm.kind === 'grapheme') return `grapheme:${querySlug(norm.codePoint)}`
  if (norm.kind === 'structure') {
    return norm.grapheme ? `structure:${norm.id}@${querySlug(norm.grapheme)}` : `structure:${norm.id}`
  }
  if (norm.kind === 'described') {
    return norm.grapheme ? `described:${norm.id}@${querySlug(norm.grapheme)}` : `described:${norm.id}`
  }
  return ''
}

/** Parse a query parameter string into a typed CompareTarget, or null if invalid. */
export function parseTargetParam(raw) {
  const value = String(raw ?? '').trim()
  if (!value) return null
  if (value.startsWith('grapheme:')) {
    const cp = unslug(value.slice('grapheme:'.length))
    return cp ? { kind: 'grapheme', codePoint: cp } : null
  }
  if (value.startsWith('structure:')) {
    const rest = value.slice('structure:'.length)
    const at = rest.lastIndexOf('@')
    const id = (at > 0 ? rest.slice(0, at) : rest).trim()
    const rawG = at > 0 ? rest.slice(at + 1).trim() : ''
    if (!id) return null
    const grapheme = rawG ? (unslug(rawG) ?? rawG) : ''
    return grapheme ? { kind: 'structure', id, grapheme } : { kind: 'structure', id }
  }
  if (value.startsWith('described:')) {
    const rest = value.slice('described:'.length)
    const at = rest.lastIndexOf('@')
    const id = (at > 0 ? rest.slice(0, at) : rest).trim()
    const rawG = at > 0 ? rest.slice(at + 1).trim() : ''
    if (!id) return null
    const grapheme = rawG ? (unslug(rawG) ?? rawG) : ''
    return grapheme ? { kind: 'described', id, grapheme } : { kind: 'described', id }
  }
  if (/^fm:/i.test(value)) {
    return { kind: 'described', id: value }
  }
  const cp = unslug(value)
  return cp ? { kind: 'form', codePoint: cp } : null
}

/** Stable string key for comparing two CompareTarget objects. */
export function targetKey(target) {
  return formatTargetParam(target)
}

/** Build the `/compare` URL for two optional targets (string code points or CompareTarget objects) and shared filters. */
export function compareAddress(a = null, b = null, { scope = '', style = '', order = '' } = {}) {
  const fallbackKind = scope === 'grapheme' ? 'grapheme' : 'form'
  const normA = normalizeTarget(a, fallbackKind)
  const normB = normalizeTarget(b, fallbackKind)
  const cleanStyle = styleParam(style)
  const query = new URLSearchParams(
    Object.entries({
      a: formatTargetParam(normA),
      b: formatTargetParam(normB),
      style: cleanStyle,
      order: order === 'year' ? 'year' : '',
    }).filter(([, value]) => value),
  )
  return '/compare' + (query.size ? '?' + query : '')
}

/** Parse `/compare` URL search params into validated targets and shared options. */
export function compareOptions(searchParams) {
  const get = key => searchParams?.get?.(key) ?? ''
  const legacyGrapheme = get('scope') === 'grapheme'
  const parse = raw => {
    const target = parseTargetParam(raw)
    if (!target) return null
    if (legacyGrapheme && target.kind === 'form') return { kind: 'grapheme', codePoint: target.codePoint }
    return target
  }
  return {
    a: parse(get('a')),
    b: parse(get('b')),
    style: styleParam(get('style')),
    order: get('order') === 'year' ? 'year' : '',
  }
}

/** Classify the structural/graphemic relationship between two loaded comparison sides. */
export function compareRelation(sideA, sideB) {
  if (!sideA || !sideB) return null
  const tA = sideA.target
  const tB = sideB.target
  const cardA = sideA.card
  const cardB = sideB.card
  if (tA && tB && targetKey(tA) === targetKey(tB)) return 'same-target'

  const gA = cardA?.code_point ? graphemeOf(cardA)?.code_point : (tA?.grapheme ?? '')
  const gB = cardB?.code_point ? graphemeOf(cardB)?.code_point : (tB?.grapheme ?? '')

  if (tA?.kind === 'structure' && tB?.kind === 'structure') {
    if (tA.id === tB.id) return 'same-structure'
    if (gA && gB && gA === gB) return 'same-grapheme'
    return 'distinct'
  }
  if (gA && gB && gA === gB) {
    if (tA?.kind === 'form' && tB?.kind === 'form' && cardA?.code_point === cardB?.code_point) return 'same-target'
    return 'same-grapheme'
  }
  if (!cardA?.code_point || !cardB?.code_point) return 'distinct'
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

/** Suggest up to `limit` counterpart targets (structures, grapheme members, whole grapheme, variants, jibo) to compare against `side`. */
export function suggestCounterparts(side, limit = 8) {
  const card = side?.card
  const currentKey = targetKey(side?.target)
  if (!card) return []
  const seen = new Set(currentKey ? [currentKey] : [])
  const out = []
  const push = (target, label, meta = '') => {
    const key = targetKey(target)
    if (!key || !label || seen.has(key) || out.length >= limit) return
    seen.add(key)
    out.push({ target, label, meta })
  }

  const g = card.code_point ? graphemeOf(card) : null
  // Offer other structures when available
  for (const s of side?.structures ?? []) {
    if (!s?.id || !s?.label) continue
    push({ kind: 'structure', id: s.id, grapheme: g?.code_point || '' }, s.label, 'structure')
  }
  // Offer other grapheme members sorted by crop count
  const members = [...(g?.members ?? [])]
    .sort((x, y) => ((y.count ?? 0) + (y.corpus_count ?? 0)) - ((x.count ?? 0) + (x.corpus_count ?? 0)))
  for (const m of members) {
    if (m.code_point && m.char) push({ kind: 'form', codePoint: m.code_point }, m.char, m.code_point)
  }
  // Offer the whole grapheme if comparing a single form or structure
  if (g?.code_point && g?.char && side?.target?.kind !== 'grapheme') {
    push({ kind: 'grapheme', codePoint: g.code_point }, g.char, 'grapheme')
  }
  for (const v of card.variants?.items ?? []) {
    if (v.code_point && v.char) push({ kind: 'form', codePoint: v.code_point }, v.char, v.code_point)
  }
  for (const j of card.jibo ?? []) {
    if (j.code_point && j.char) push({ kind: 'form', codePoint: j.code_point }, j.char, j.code_point)
  }
  for (const d of card.derived ?? []) {
    if (d.code_point && d.char) push({ kind: 'form', codePoint: d.code_point }, d.char, d.code_point)
  }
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
