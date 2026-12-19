import { categoryOf } from '../../../cloudflare/src/category.ts'
import { gatherGraphemes } from './graphemeGroups.js'

export const SCRIPT_GROUPS = ['all', 'kanji', 'kana', 'hangul', 'gugyeol', 'tangut', 'seal', 'odoriji']
export const LENGTH_PRESETS = ['all', '2-', '10-', '5-9', '4', '3', '2', '1']
export const ORDERS = ['desc', 'asc']
export const PER_OPTIONS = [25, 50, 100]
export const DEFAULT_PER = 50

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
  const group = SCRIPT_GROUPS.includes(rawGroup) ? rawGroup : 'all'
  const rawLength = get('length')
  const length = isValidLength(rawLength) ? rawLength : 'all'
  const rawOrder = get('order')
  const order = ORDERS.includes(rawOrder) ? rawOrder : 'desc'
  const rawPer = Number(get('per'))
  const per = PER_OPTIONS.includes(rawPer) ? rawPer : DEFAULT_PER
  const rawPage = Number(get('page'))
  const page = Number.isSafeInteger(rawPage) && rawPage >= 1 ? rawPage : 1
  return { group, length, order, per, page }
}

/** Builds a clean relative URL for `/graphemes`, omitting default parameter values. */
export function graphemeListHref(basePath, { group = 'all', length = 'all', order = 'desc', per = DEFAULT_PER, page = 1 } = {}) {
  const query = new URLSearchParams()
  if (group && group !== 'all' && SCRIPT_GROUPS.includes(group)) query.set('group', group)
  if (length && length !== 'all' && isValidLength(length)) query.set('length', length)
  if (order && order !== 'desc' && ORDERS.includes(order)) query.set('order', order)
  if (per && per !== DEFAULT_PER && PER_OPTIONS.includes(per)) query.set('per', String(per))
  if (Number.isSafeInteger(page) && page > 1) query.set('page', String(page))
  return basePath + (query.size ? `?${query}` : '')
}

/**
 * Groups `/atlas/graphemes/counts` rows into graphemes, computes length bucket counts within the
 * active script group, filters by member-character count, sorts by member count (then crop count
 * descending, then grapheme key), and returns the requested page slice.
 */
export function buildGraphemePage(counts, params = {}) {
  const group = SCRIPT_GROUPS.includes(params.group) ? params.group : 'all'
  const length = isValidLength(params.length ?? 'all') ? (params.length ?? 'all') : 'all'
  const order = ORDERS.includes(params.order) ? params.order : 'desc'
  const per = PER_OPTIONS.includes(params.per) ? params.per : DEFAULT_PER
  const requestedPage = Number.isSafeInteger(params.page) && params.page >= 1 ? params.page : 1

  const allGroups = gatherGraphemes({
    counts: counts ?? [],
    ...(group === 'all' ? {} : { inScript: text => categoryOf(text) === group }),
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
  const dir = order === 'asc' ? -1 : 1
  filtered.sort((a, b) =>
    dir * (b.members.length - a.members.length)
    || (b.count - a.count)
    || a.key.localeCompare(b.key))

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
