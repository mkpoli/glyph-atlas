import { matchedCodes, RARE_SITE, rareNewUrl } from './rareLink.js'
import { formAddress } from './addresses.js'

export const IDC_PREFIXES = ['⿰', '⿱', '⿲', '⿳', '⿴', '⿵', '⿶', '⿷', '⿸', '⿹', '⿺', '⿻', '㇯']
export const PAGE_LIMIT = 24
export const RCC_CONCURRENCY = 6
const RCC_TIMEOUT = 5000

/** Build the `/api/unencoded` request URL for the given filters and optional keyset cursor. */
export function unencodedQueryUrl({ sightings = 'all', reviewed = 'all', prefix = '', after = '', limit = PAGE_LIMIT } = {}) {
  const q = new URLSearchParams()
  if (sightings && sightings !== 'all') q.set('sightings', sightings)
  if (reviewed && reviewed !== 'all') q.set('reviewed', reviewed)
  const cleanPrefix = typeof prefix === 'string' ? prefix.trim() : ''
  if (cleanPrefix) q.set('prefix', cleanPrefix)
  if (after) q.set('after', after)
  if (limit && limit !== PAGE_LIMIT) q.set('limit', String(limit))
  const qs = q.toString()
  return qs ? `/api/unencoded?${qs}` : '/api/unencoded'
}

/** Lookup RCC records for an IDS string, distinguishing confirmed absence (`status: 'ok', codes: []`)
 *  from network/HTTP errors (`status: 'error', codes: []`). */
export async function lookupRcc(ids, read = fetch) {
  try {
    const response = await read(`${RARE_SITE}/api/match?ids=${encodeURIComponent(ids)}`, {
      headers: { accept: 'application/json' },
      signal: AbortSignal.timeout(RCC_TIMEOUT),
    })
    if (!response.ok) return { status: 'error', codes: [] }
    const rows = await response.json()
    return { status: 'ok', codes: matchedCodes(rows) }
  } catch {
    return { status: 'error', codes: [] }
  }
}

/** Filter loaded items by their resolved RCC status (`all` | `missing` | `in_rcc`).
 *  Failed or pending lookups are never classified as confirmed missing or present. */
export function filterByRcc(items, rccMap, filter = 'all') {
  if (filter === 'all') return items
  return items.filter(item => {
    const entry = rccMap.get(item.ids)
    if (!entry || entry.status !== 'ok') return false
    return filter === 'in_rcc' ? entry.codes.length > 0 : entry.codes.length === 0
  })
}

const tsvCell = value => String(value ?? '').replace(/[\t\r\n]+/g, ' ').trim()

/** Format selected unencoded items as a TSV table for human review and batch promotion to RCC. */
export function formatBatchTsv(items, rccMap, { origin = 'https://glyphatlas.org', loc = 'zh-Hant' } = {}) {
  const header = ['ids', 'total_sightings', 'reviewed_sightings', 'rcc_codes', 'sample_crop', 'book', 'page', 'line', 'atlas_url', 'rcc_new_url']
  const rows = [header.join('\t')]
  for (const item of items) {
    const entry = rccMap.get(item.ids)
    const codes = entry?.status === 'ok' ? entry.codes : []
    const sample = item.sample ?? {}
    const atlasUrl = `${origin}/${loc}${formAddress(item.ids)}`
    const rccUrl = rareNewUrl({ ids: item.ids, cropId: sample.id ?? '', grapheme: item.grapheme ?? '', loc }) ?? ''
    rows.push([
      item.ids,
      item.total_count,
      item.checked_count,
      codes.join(','),
      sample.id ?? '',
      sample.title || sample.document || '',
      sample.page_id ?? '',
      sample.line_id ?? '',
      atlasUrl,
      rccUrl,
    ].map(tsvCell).join('\t'))
  }
  return rows.join('\n')
}

/** Resolve RCC matches for a list of IDS strings with bounded concurrency, invoking `onEach(ids, result)` as each settles. */
export async function resolveRccBatch(idsList, onEach, { concurrency = RCC_CONCURRENCY, lookup = lookupRcc, signal = null } = {}) {
  const queue = [...new Set(idsList.filter(Boolean))]
  let cursor = 0
  const worker = async () => {
    while (cursor < queue.length) {
      if (signal?.aborted) return
      const ids = queue[cursor++]
      const result = await lookup(ids).catch(() => ({ status: 'error', codes: [] }))
      if (signal?.aborted) return
      onEach(ids, result && typeof result === 'object' && 'status' in result ? result : { status: 'error', codes: [] })
    }
  }
  const count = Math.min(concurrency, queue.length)
  await Promise.all(Array.from({ length: count }, worker))
}
