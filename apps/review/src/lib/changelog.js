// Pure helpers for the /changelog page: category definitions, query URL building, and month grouping.

export const CHANGELOG_KINDS = ['all', 'feat', 'fix', 'data', 'perf', 'docs']
export const CHANGELOG_SOURCES = ['all', 'pr', 'pre-pr']

/**
 * Build `/api/changelog` query URL from UI filter state.
 * @param {{
 *   project?: string,
 *   lang?: string,
 *   kind?: string,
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
  if (params.kind && params.kind !== 'all') sp.set('kind', params.kind)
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
