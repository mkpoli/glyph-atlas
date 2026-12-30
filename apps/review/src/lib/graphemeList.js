import { categoryOf } from '../../../cloudflare/src/category.ts'
import { byCodePoint, gatherGraphemes } from './graphemeGroups.js'

export const SCRIPT_GROUPS = ['all', 'kanji', 'kana', 'seal', 'tangut', 'hangul', 'gugyeol']
const SCRIPT_GROUP_ITEMS = SCRIPT_GROUPS.filter(g => g !== 'all')
const SCRIPT_GROUP_SET = new Set(SCRIPT_GROUP_ITEMS)

/** Normalize a single or comma-separated `group` param into `'all'` or canonical comma-separated script groups. */
export function parseScriptGroupParam(value) {
  if (!value || value === 'all') return 'all'
  const picked = new Set()
  for (const raw of String(value).split(',')) {
    const term = raw.trim()
    if (term === 'all') return 'all'
    if (SCRIPT_GROUP_SET.has(term)) picked.add(term)
  }
  const ordered = SCRIPT_GROUP_ITEMS.filter(g => picked.has(g))
  return !ordered.length || ordered.length === SCRIPT_GROUP_ITEMS.length ? 'all' : ordered.join(',')
}

/** Toggle one script group in a multi-select `group` param; picking `'all'` or all groups resets to `'all'`. */
export function toggleScriptGroupParam(current, group) {
  if (!group || group === 'all' || !SCRIPT_GROUP_SET.has(group)) return 'all'
  const cur = parseScriptGroupParam(current)
  const picked = new Set(cur === 'all' ? [] : cur.split(','))
  if (picked.has(group)) picked.delete(group)
  else picked.add(group)
  const ordered = SCRIPT_GROUP_ITEMS.filter(g => picked.has(g))
  return !ordered.length || ordered.length === SCRIPT_GROUP_ITEMS.length ? 'all' : ordered.join(',')
}
export const LENGTH_PRESETS = ['all', '2-', '10-', '5-9', '4', '3', '2', '1']
export const SORTS = ['crops', 'forms', 'code']
export const ORDERS = ['desc', 'asc']
export const PER_OPTIONS = [25, 50, 100]
export const DEFAULT_PER = 50
export const DEFAULT_SORT = 'crops'
export const SAMPLE_CROP_LIMIT = 12

/** Picks a new shuffle seed distinct from `current` when possible. */
export function pickNextSeed(current, pick) {
  let next = pick()
  for (let attempt = 0; attempt < 8 && next === current; attempt++) {
    next = pick()
  }
  return next
}

/**
 * Selects up to `limit` unique renderable crops from `items`, optionally shuffling them
 * with Fisher-Yates (used for corpus fallback pools that do not accept a server seed).
 */
export function sampleRandomCrops(items, limit = SAMPLE_CROP_LIMIT, { shuffle = false, rng = Math.random } = {}) {
  const seen = new Set()
  const pool = []
  for (const item of items ?? []) {
    if (!item?.id || !item.image) continue
    if (item.origin === 'corpus' && !item.proxyable) continue
    if (seen.has(item.id)) continue
    seen.add(item.id)
    pool.push(item)
  }
  if (shuffle && pool.length > 1) {
    for (let i = pool.length - 1; i > 0; i--) {
      const j = Math.floor(rng() * (i + 1))
      ;[pool[i], pool[j]] = [pool[j], pool[i]]
    }
  }
  return pool.slice(0, Math.max(0, limit))
}

const EXACT_LENGTH = /^[1-9]\d{0,2}$/

/** Whether a length filter parameter is valid (`all`, `2-`, `5-9`, `10-`, or an exact positive integer). */
export function isValidLength(value) {
  return LENGTH_PRESETS.includes(value) || EXACT_LENGTH.test(value)
}

/** Whether a grapheme with `memberCount` attested member characters matches `length`. */
export function matchesLength(memberCount, length) {
  if (length === 'all') return true
  if (length === '2-') return memberCount >= 2
  if (length === '5-9') return memberCount >= 5 && memberCount <= 9
  if (length === '10-') return memberCount >= 10
  if (EXACT_LENGTH.test(length)) return memberCount === Number(length)
  return true
}

/** Parses `/graphemes` query parameters into normalized filter, sort, and paging values. */
export function parseGraphemeListParams(searchParams) {
  const get = name => (searchParams?.get?.(name) ?? '').trim()
  const rawGroup = get('group')
  const group = parseScriptGroupParam(rawGroup)
  const rawLength = get('length')
  const length = isValidLength(rawLength) ? rawLength : 'all'
  const rawSort = get('sort')
  const sort = SORTS.includes(rawSort) ? rawSort : DEFAULT_SORT
  const rawOrder = get('order')
  const order = sort === 'code' ? 'asc' : ORDERS.includes(rawOrder) ? rawOrder : 'desc'
  const rawPer = Number(get('per'))
  const per = PER_OPTIONS.includes(rawPer) ? rawPer : DEFAULT_PER
  const rawPage = Number(get('page'))
  const page = Number.isSafeInteger(rawPage) && rawPage >= 1 ? rawPage : 1
  return { group, length, sort, order, per, page }
}

/** Builds a clean relative URL for `/graphemes`, omitting default parameter values. */
export function graphemeListHref(basePath, { group = 'all', length = 'all', sort = DEFAULT_SORT, order, per = DEFAULT_PER, page = 1 } = {}) {
  const query = new URLSearchParams()
  const normalizedSort = SORTS.includes(sort) ? sort : DEFAULT_SORT
  const normalizedOrder = normalizedSort === 'code' ? 'asc' : ORDERS.includes(order) ? order : 'desc'
  const normalizedGroup = parseScriptGroupParam(group)
  if (normalizedGroup && normalizedGroup !== 'all') query.set('group', normalizedGroup)
  if (length && length !== 'all' && isValidLength(length)) query.set('length', length)
  if (normalizedSort !== DEFAULT_SORT) query.set('sort', normalizedSort)
  if (normalizedSort !== 'code' && normalizedOrder !== 'desc') query.set('order', normalizedOrder)
  if (per && per !== DEFAULT_PER && PER_OPTIONS.includes(per)) query.set('per', String(per))
  if (Number.isSafeInteger(page) && page > 1) query.set('page', String(page))
  return basePath + (query.size ? `?${query}` : '')
}

/** The order kept when switching sort controls: Unicode has no direction, and leaving it returns to most first. */
export function sortOrderAfterChange(from, to, order) {
  if (to === 'code') return 'asc'
  if (from === 'code') return 'desc'
  return ORDERS.includes(order) ? order : 'desc'
}

/**
 * Groups `/atlas/graphemes/counts` rows into graphemes, computes length bucket counts within the
 * active script group, filters by member-character count, sorts by crop count, member-character count
 * (forms), or Unicode code point, and returns the requested page slice.
 */
export function buildGraphemePage(counts, params = {}) {
  const group = parseScriptGroupParam(params.group)
  const selectedGroupSet = group === 'all' ? null : new Set(group.split(','))
  const length = isValidLength(params.length ?? 'all') ? (params.length ?? 'all') : 'all'
  const sort = SORTS.includes(params.sort) ? params.sort : DEFAULT_SORT
  const order = sort === 'code' ? 'asc' : ORDERS.includes(params.order) ? params.order : 'desc'
  const per = PER_OPTIONS.includes(params.per) ? params.per : DEFAULT_PER
  const requestedPage = Number.isSafeInteger(params.page) && params.page >= 1 ? params.page : 1

  const allGroups = gatherGraphemes({
    counts: counts ?? [],
    ...(selectedGroupSet ? { inScript: text => selectedGroupSet.has(categoryOf(text)) } : {}),
  }).map(item => ({
    ...item,
    // `gatherGraphemes` inserts a zero-count placeholder when only unlabelled crops exist;
    // keep the grapheme, but count and display only genuinely attested character forms.
    members: item.members.filter(member => member.count > 0),
  }))

  const lengthCounts = Object.fromEntries(LENGTH_PRESETS.map(preset => [preset, 0]))
  let maxLength = 0
  for (const item of allGroups) {
    const n = item.members.length
    if (n > maxLength) maxLength = n
    lengthCounts.all += 1
    if (n >= 2) lengthCounts['2-'] += 1
    if (n >= 10) lengthCounts['10-'] += 1
    else if (n >= 5) lengthCounts['5-9'] += 1
    else if (n === 4) lengthCounts['4'] += 1
    else if (n === 3) lengthCounts['3'] += 1
    else if (n === 2) lengthCounts['2'] += 1
    else if (n === 1) lengthCounts['1'] += 1
  }

  const filtered = length === 'all' ? allGroups : allGroups.filter(item => matchesLength(item.members.length, length))
  const byKey = (a, b) => byCodePoint(a.char, b.char) || byCodePoint(a.key, b.key)
  if (sort === 'code') {
    filtered.sort(byKey)
  } else {
    const dir = order === 'asc' ? -1 : 1
    const primary = sort === 'forms'
      ? (a, b) => b.members.length - a.members.length
      : (a, b) => b.count - a.count
    const secondary = sort === 'forms'
      ? (a, b) => b.count - a.count
      : (a, b) => b.members.length - a.members.length
    filtered.sort((a, b) => dir * primary(a, b) || secondary(a, b) || byKey(a, b))
  }

  const total = filtered.length
  const pages = Math.max(1, Math.ceil(total / per))
  const page = Math.min(requestedPage, pages)
  const offset = (page - 1) * per
  const items = filtered.slice(offset, offset + per)
  const start = total ? offset + 1 : 0
  const end = total ? offset + items.length : 0

  return { items, total, page, pages, per, start, end, lengthCounts, maxLength }
}

/**
 * Compact page-number sequence with `'…'` gaps: always keeps page 1, the last page, and up to
 * `radius` neighbors around `current`, never emitting an ellipsis for a single skipped page.
 */
export function pageWindow(current, total, radius = 2) {
  if (total <= 1) return [1]
  const kept = new Set([1, total])
  for (let p = Math.max(1, current - radius); p <= Math.min(total, current + radius); p++) kept.add(p)
  const sorted = [...kept].sort((a, b) => a - b)
  const out = []
  for (let i = 0; i < sorted.length; i++) {
    const prev = sorted[i - 1], next = sorted[i]
    if (i > 0) {
      if (next - prev === 2) out.push(prev + 1)
      else if (next - prev > 2) out.push('…')
    }
    out.push(next)
  }
  return out
}
