import { matchedCodes, RARE_SITE, rareNewUrl } from './rareLink.js'
import { glyphSlug } from '../../../cloudflare/src/urlSlug.ts'

export const IDC_PREFIXES = ['⿰', '⿱', '⿲', '⿳', '⿴', '⿵', '⿶', '⿷', '⿸', '⿹', '⿺', '⿻', '㇯']
export const PAGE_LIMIT = 24
export const RCC_CONCURRENCY = 6
const RCC_TIMEOUT = 5000
const FORM_OF_RELS = new Set(['variant', 'simplified', 'erroneous'])

const singleChar = value => {
  const text = typeof value === 'string' ? value.normalize('NFC') : ''
  return [...text].length === 1 && !/[\p{Co}\u2FF0-\u2FFF\u31EF]/u.test(text) ? text : null
}

/** Build the `/api/unencoded` request URL for the given filters and optional keyset cursor. */
export function unencodedQueryUrl({ sightings = 'all', reviewed = 'all', evidence = 'all', prefix = '', after = '', limit = PAGE_LIMIT } = {}) {
  const q = new URLSearchParams()
  if (sightings && sightings !== 'all') q.set('sightings', sightings)
  if (reviewed && reviewed !== 'all') q.set('reviewed', reviewed)
  if (evidence && evidence !== 'all') q.set('evidence', evidence)
  const cleanPrefix = typeof prefix === 'string' ? prefix.trim() : ''
  if (cleanPrefix) q.set('prefix', cleanPrefix)
  if (after) q.set('after', after)
  if (limit && limit !== PAGE_LIMIT) q.set('limit', String(limit))
  const qs = q.toString()
  return qs ? `/api/unencoded?${qs}` : '/api/unencoded'
}

/** Parse RCC `/api/match` rows into codes, optional encoded Unicode char, and optional variant-of grapheme. */
export function parseRccMatchRows(rows) {
  const codes = matchedCodes(rows)
  let encoded = null
  let formOf = null
  if (Array.isArray(rows)) {
    for (const row of rows) {
      const rels = Array.isArray(row?.relations) ? row.relations : []
      const directEncoded = singleChar(row?.encoded)
      const unified = directEncoded ? null : rels.map(r => r?.relationship === 'unifiable' ? singleChar(r?.character) : null).find(Boolean) ?? null
      const rowEncoded = directEncoded ?? unified
      if (!encoded && rowEncoded) encoded = rowEncoded
      // Match rare.ts: a record unifiable with an encoded character files nowhere else as a variant.
      if (!unified && !formOf) {
        const candidate = rels.map(r => FORM_OF_RELS.has(r?.relationship) ? singleChar(r?.character) : null).find(Boolean) ?? null
        if (candidate && candidate !== rowEncoded) formOf = candidate
      }
    }
  }
  return { codes, encoded, formOf: formOf && formOf !== encoded ? formOf : null }
}

/** Lookup RCC records for an IDS string (falling back to radical-normalized IDS when different),
 *  distinguishing confirmed absence (`status: 'ok', codes: []`) from network/HTTP errors (`status: 'error'`). */
export async function lookupRcc(ids, read = fetch, normalizedIds = '') {
  const queries = [...new Set([ids, normalizedIds].filter(Boolean))]
  try {
    let anyError = false
    const mergedRows = []
    for (const q of queries) {
      const response = await read(`${RARE_SITE}/api/match?ids=${encodeURIComponent(q)}`, {
        headers: { accept: 'application/json' },
        signal: AbortSignal.timeout(RCC_TIMEOUT),
      })
      if (!response.ok) {
        anyError = true
        continue
      }
      const rows = await response.json()
      if (Array.isArray(rows)) mergedRows.push(...rows)
      if (mergedRows.length) break
    }
    if (!mergedRows.length && anyError) return { status: 'error', codes: [], encoded: null, formOf: null }
    return { status: 'ok', ...parseRccMatchRows(mergedRows) }
  } catch {
    return { status: 'error', codes: [], encoded: null, formOf: null }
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
  const header = ['ids', 'variant_of', 'total_sightings', 'reviewed_sightings', 'rcc_codes', 'irg_codes', 'sample_crop', 'book', 'page', 'line', 'atlas_url', 'rcc_new_url']
  const rows = [header.join('\t')]
  for (const item of items) {
    const entry = rccMap.get(item.ids)
    const codes = entry?.status === 'ok' ? entry.codes : []
    const variantOf = item.grapheme || entry?.formOf || ''
    const irgCodes = Array.isArray(item.irg) ? item.irg.map(r => r.code).join(',') : ''
    const sample = item.sample ?? {}
    const atlasUrl = `${origin}/${loc}/form/${glyphSlug(item.ids)}`
    const rccUrl = rareNewUrl({ ids: item.normalized_ids || item.ids, cropId: sample.id ?? '', grapheme: variantOf, loc }) ?? ''
    rows.push([
      item.ids,
      variantOf,
      item.total_count,
      item.checked_count,
      codes.join(','),
      irgCodes,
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

/** Resolve RCC matches for a list of items (`{ ids, normalized_ids? }` or string) with bounded concurrency. */
export async function resolveRccBatch(itemsList, onEach, { concurrency = RCC_CONCURRENCY, lookup = lookupRcc, signal = null } = {}) {
  const seen = new Set()
  const queue = []
  for (const entry of itemsList) {
    const ids = typeof entry === 'string' ? entry : entry?.ids
    const norm = typeof entry === 'string' ? '' : (entry?.normalized_ids ?? '')
    if (!ids || seen.has(ids)) continue
    seen.add(ids)
    queue.push({ ids, norm })
  }
  let cursor = 0
  const worker = async () => {
    while (cursor < queue.length) {
      if (signal?.aborted) return
      const { ids, norm } = queue[cursor++]
      const result = await lookup(ids, undefined, norm).catch(() => ({ status: 'error', codes: [], encoded: null, formOf: null }))
      if (signal?.aborted) return
      onEach(ids, result && typeof result === 'object' && 'status' in result ? result : { status: 'error', codes: [], encoded: null, formOf: null })
    }
  }
  const count = Math.min(concurrency, queue.length)
  await Promise.all(Array.from({ length: count }, worker))
}
