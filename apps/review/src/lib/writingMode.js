/**
 * Book-level writing-mode metadata with optional page and page-range overrides.
 *
 * Canonical modes:
 * - `vertical-rl`: traditional CJK vertical columns right-to-left, characters top-to-bottom (default).
 * - `vertical-lr`: vertical columns left-to-right, characters top-to-bottom.
 * - `horizontal-tb`: horizontal rows top-to-bottom, characters left-to-right.
 * - `horizontal-rl`: horizontal rows top-to-bottom, characters right-to-left.
 *
 * Registry entries are keyed by exact `document_id` (e.g. `guangyun-song:1`) or book prefix
 * (e.g. `guangyun-song`), with shape:
 * `{ mode: WritingMode, pages?: Array<{ pageId?: string, page?: number, from?: number, to?: number, mode: WritingMode }> }`
 * where `page`, `from`, and `to` are 1-based page numbers (`page_number ?? seq + 1`).
 */

export const DEFAULT_WRITING_MODE = 'vertical-rl'

const MODE_ALIASES = {
  'vertical-rl': 'vertical-rl',
  'vertical-rtl': 'vertical-rl',
  'vertical-lr': 'vertical-lr',
  'vertical-ltr': 'vertical-lr',
  'horizontal-tb': 'horizontal-tb',
  'horizontal-ltr': 'horizontal-tb',
  'horizontal-rl': 'horizontal-rl',
  'horizontal-rtl': 'horizontal-rl',
}

/**
 * Normalize a writing-mode or reading-direction string to a canonical writing mode, or null if invalid.
 *
 * @param {unknown} value
 * @returns {'vertical-rl' | 'vertical-lr' | 'horizontal-tb' | 'horizontal-rl' | null}
 */
export function normalizeWritingMode(value) {
  if (typeof value !== 'string') return null
  return MODE_ALIASES[value.trim().toLowerCase()] ?? null
}

/**
 * Declarative per-book writing-mode metadata (with optional per-page / page-range overrides).
 * Books absent from this map default to `vertical-rl`.
 *
 * @type {Record<string, { mode?: string, pages?: Array<{ pageId?: string, page?: number, from?: number, to?: number, mode: string }> }>}
 */
export const BOOK_WRITING_MODES = {
  // Horizontal-layout reference editions / modern tables can be registered here with optional
  // `pages: [{ page: 1, mode: 'horizontal-tb' }, { from: 2, to: 5, mode: 'vertical-rl' }]`.
}

function pageNumberOf(page) {
  if (!page || typeof page !== 'object') return null
  if (Number.isInteger(page.page_number) && page.page_number >= 1) return page.page_number
  if (Number.isInteger(page.seq) && page.seq >= 0) return page.seq + 1
  return null
}

function findBookEntry(documentId, registry) {
  if (!documentId || typeof documentId !== 'string' || !registry || typeof registry !== 'object') return null
  if (Object.prototype.hasOwnProperty.call(registry, documentId)) return registry[documentId]
  const colon = documentId.indexOf(':')
  if (colon > 0) {
    const prefix = documentId.slice(0, colon)
    if (Object.prototype.hasOwnProperty.call(registry, prefix)) return registry[prefix]
  }
  let bestKey = null
  for (const key of Object.keys(registry)) {
    if (documentId.startsWith(`${key}:`) || documentId.startsWith(`${key}-`)) {
      if (!bestKey || key.length > bestKey.length) bestKey = key
    }
  }
  return bestKey ? registry[bestKey] : null
}

function resolvePageOverride(overrides, pageId, pageNumber) {
  if (!Array.isArray(overrides) || !overrides.length) return null
  if (pageId) {
    for (const rule of overrides) {
      if (rule?.pageId && rule.pageId === pageId) {
        const mode = normalizeWritingMode(rule.mode)
        if (mode) return mode
      }
    }
  }
  if (pageNumber !== null) {
    for (const rule of overrides) {
      if (Number.isInteger(rule?.page) && rule.page === pageNumber) {
        const mode = normalizeWritingMode(rule.mode)
        if (mode) return mode
      }
    }
    let bestMode = null
    let bestSpan = Infinity
    for (const rule of overrides) {
      const from = Number.isInteger(rule?.from) ? rule.from : null
      const to = Number.isInteger(rule?.to) ? rule.to : null
      if (from !== null && to !== null && from <= pageNumber && pageNumber <= to) {
        const mode = normalizeWritingMode(rule.mode)
        const span = to - from
        if (mode && span <= bestSpan) {
          bestSpan = span
          bestMode = mode
        }
      }
    }
    if (bestMode) return bestMode
  }
  return null
}

/**
 * Resolve the effective writing mode for a page record using:
 * 1. Explicit `page.writing_mode` from server metadata (when present and valid),
 * 2. Exact `pageId` override in the matched book entry,
 * 3. Exact 1-based `page` number override,
 * 4. Narrowest inclusive `[from, to]` 1-based page-range override,
 * 5. Book default `entry.mode`,
 * 6. Global fallback (`vertical-rl`).
 *
 * @param {{ id?: string, document_id?: string | null, seq?: number, page_number?: number, writing_mode?: string | null } | null | undefined} page
 * @param {typeof BOOK_WRITING_MODES} [registry=BOOK_WRITING_MODES]
 * @returns {'vertical-rl' | 'vertical-lr' | 'horizontal-tb' | 'horizontal-rl'}
 */
export function resolvePageWritingMode(page, registry = BOOK_WRITING_MODES) {
  const explicit = normalizeWritingMode(page?.writing_mode)
  if (explicit) return explicit
  const entry = findBookEntry(page?.document_id ?? '', registry)
  if (!entry) return DEFAULT_WRITING_MODE
  const override = resolvePageOverride(entry.pages, page?.id ?? null, pageNumberOf(page))
  if (override) return override
  return normalizeWritingMode(entry.mode) ?? DEFAULT_WRITING_MODE
}
