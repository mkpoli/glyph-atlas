// Pure helpers for the /changelog page: category definitions, query URL building, and month grouping.

export const CHANGELOG_KINDS = ['all', 'feat', 'fix', 'data', 'perf', 'docs']
export const CHANGELOG_SPECIFIC_KINDS = CHANGELOG_KINDS.filter(k => k !== 'all')
const KNOWN_KIND_ORDER = [...CHANGELOG_SPECIFIC_KINDS, 'internal']
const KNOWN_KIND_SET = new Set(KNOWN_KIND_ORDER)
const SPECIFIC_KIND_SET = new Set(CHANGELOG_SPECIFIC_KINDS)
export const CHANGELOG_SOURCES = ['all', 'pr', 'pre-pr']

/**
 * Normalize a kind filter value (comma-separated string, array, or Set) into a deduplicated,
 * canonically ordered list of specific kinds. Preserves `'internal'` for deep links (`?kind=internal`).
 * Returns `[]` for "all" (unfiltered).
 * @param {string | Iterable<string> | null | undefined} raw
 * @returns {string[]}
 */
export function parseChangelogKinds(raw) {
  if (!raw) return []
  const tokens = typeof raw === 'string'
    ? raw.split(',').map(s => s.trim()).filter(Boolean)
    : [...raw].map(s => String(s).trim()).filter(Boolean)
  if (!tokens.length || tokens.includes('all')) return []
  const selected = new Set(tokens.filter(k => KNOWN_KIND_SET.has(k)))
  if (!selected.size) return []
  return KNOWN_KIND_ORDER.filter(k => selected.has(k))
}

/**
 * Toggle one category in the multi-select changelog kind filter.
 * Selecting `'all'` clears all specific kinds; toggling every visible category on collapses to `[]`
 * ("all") unless `includeInternal` is enabled (where selecting all 5 visible kinds still excludes internal).
 * @param {Iterable<string> | string | null | undefined} current
 * @param {string} next
 * @param {{ includeInternal?: boolean }} [options]
 * @returns {string[]}
 */
export function toggleChangelogKind(current, next, { includeInternal = false } = {}) {
  if (next === 'all') return []
  const active = new Set(parseChangelogKinds(current))
  if (!SPECIFIC_KIND_SET.has(next)) return KNOWN_KIND_ORDER.filter(k => active.has(k))
  if (active.has(next)) active.delete(next)
  else active.add(next)
  if (!active.size) return []
  if (!includeInternal && !active.has('internal') && active.size === CHANGELOG_SPECIFIC_KINDS.length) return []
  return KNOWN_KIND_ORDER.filter(k => active.has(k))
}

/**
 * Serialize selected changelog kinds for URL query parameters (`''` when All).
 * @param {Iterable<string> | string | null | undefined} kinds
 * @returns {string}
 */
export function serializeChangelogKinds(kinds) {
  return parseChangelogKinds(kinds).join(',')
}

/**
 * Build `/api/changelog` query URL from UI filter state.
 * @param {{
 *   project?: string,
 *   lang?: string,
 *   kind?: string | Iterable<string>,
 *   kinds?: Iterable<string> | string,
 *   source?: string,
 *   includeInternal?: boolean,
 *   credit?: string,
 *   month?: string,
 *   q?: string,
 *   offset?: number,
 *   limit?: number,
 * }} params
 */
export function buildChangelogUrl(params = {}) {
  const sp = new URLSearchParams()
  if (params.project) sp.set('project', params.project)
  if (params.lang) sp.set('lang', params.lang)
  const serializedKinds = serializeChangelogKinds(params.kinds ?? params.kind)
  if (serializedKinds) sp.set('kind', serializedKinds)
  if (params.source && params.source !== 'all') sp.set('source', params.source)
  if (params.includeInternal) sp.set('include_internal', '1')
  if (params.credit) sp.set('credit', params.credit)
  if (params.month) sp.set('month', params.month)
  if (params.q && params.q.trim()) sp.set('q', params.q.trim())
  if (params.offset && params.offset > 0) sp.set('offset', String(params.offset))
  if (params.limit && params.limit > 0) sp.set('limit', String(params.limit))
  const qs = sp.toString()
  return qs ? `/api/changelog?${qs}` : '/api/changelog'
}

/**
 * Extract the display initial for a contributor avatar fallback (strips leading `@`).
 * @param {string | null | undefined} name
 * @returns {string}
 */
export function creditInitial(name) {
  const clean = (name || '').replace(/^@+/, '').trim()
  return clean ? [...clean][0].toUpperCase() : '?'
}

/**
 * Group changelog entries by `YYYY-MM` while preserving order.
 * @template {{ date: string }} T
 * @param {T[]} entries
 * @returns {{ key: string, items: T[] }[]}
 */
export function groupChangelogByMonth(entries) {
  const groups = []
  for (const entry of entries) {
    if (!entry?.date) continue
    const key = entry.date.slice(0, 7)
    if (groups.at(-1)?.key !== key) groups.push({ key, items: [] })
    groups.at(-1).items.push(entry)
  }
  return groups
}
