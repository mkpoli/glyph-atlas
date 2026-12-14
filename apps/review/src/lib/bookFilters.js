/**
 * Structured filters for the Books catalogue: script style / typeface (書體),
 * production medium (製作方式), witness/composition century (年代), tags (標籤), and openable pages.
 */
import { bookMatchesQuery, groupGenreHierarchy } from './bookHierarchy.js'
import { BOOK_TAGS, BOOK_TAG_GROUPS, KNOWN_BOOK_TAGS, bookTags, groupBookTags, normalizeTag, sortBookTags } from './bookTags.js'

export { BOOK_TAGS, BOOK_TAG_GROUPS, KNOWN_BOOK_TAGS, bookTags, groupBookTags, sortBookTags }

/** Assessed script styles in calligraphic/typographic order, followed by mixed and unassessed. */
export const BOOK_STYLES = [
  'regular',
  'running',
  'cursive',
  'ming',
  'gothic',
  'seal',
  'clerical',
  'mixed',
  'unassessed',
]

const ASSESSED_STYLES = new Set(BOOK_STYLES.filter(s => s !== 'unassessed'))
const ALL_STYLES = new Set(BOOK_STYLES)

/** Grouped production media matching `data/vocab/production.yaml` top-level / print families. */
export const BOOK_PRODUCTIONS = [
  'printed/woodblock',
  'printed/type',
  'printed',
  'handwritten',
  'inscribed',
  'typewritten',
  'mixed',
  'unknown',
]

const ALL_PRODUCTIONS = new Set(BOOK_PRODUCTIONS)
const PERIOD_KEY_RE = /^(-?\d+)-(-?\d+)$/

/** All assessed script styles on a book item (ordered as reported), excluding `unassessed`. */
export function bookStyles(item) {
  const out = []
  const seen = new Set()
  if (Array.isArray(item?.styles)) {
    for (const raw of item.styles) {
      if (typeof raw === 'string' && ASSESSED_STYLES.has(raw) && !seen.has(raw)) {
        seen.add(raw)
        out.push(raw)
      }
    }
  }
  if (!out.length && typeof item?.style === 'string' && ASSESSED_STYLES.has(item.style)) {
    out.push(item.style)
  }
  return out
}

/** Primary assessed script style of a book item, or `null` if unassessed. */
export function bookPrimaryStyle(item) {
  return bookStyles(item)[0] ?? null
}

/** Bucket a book item's `production` path into one of `BOOK_PRODUCTIONS`. */
export function bookProduction(item) {
  const raw = typeof item?.production === 'string' ? item.production.trim() : ''
  if (!raw || raw === 'unknown') return 'unknown'
  if (raw === 'printed/woodblock' || raw.startsWith('printed/woodblock/')) return 'printed/woodblock'
  if (raw === 'printed/type' || raw.startsWith('printed/type/')) return 'printed/type'
  if (raw === 'printed' || raw.startsWith('printed/')) return 'printed'
  if (raw === 'handwritten' || raw.startsWith('handwritten/')) return 'handwritten'
  if (raw === 'inscribed' || raw.startsWith('inscribed/')) return 'inscribed'
  if (raw === 'typewritten' || raw.startsWith('typewritten/')) return 'typewritten'
  if (raw === 'mixed') return 'mixed'
  return 'unknown'
}

/** Century bucket key (`"1700-1799"`) from witness date (falling back to composed), or `"undated"`. */
export function bookCentury(item) {
  const dating = item?.dating
  const date = dating?.witness?.start != null || dating?.witness?.end != null
    ? dating.witness
    : (dating?.composed?.start != null || dating?.composed?.end != null ? dating.composed : null)
  if (!date) return 'undated'
  const year = date.start ?? date.end
  if (typeof year !== 'number' || !Number.isFinite(year)) return 'undated'
  const start = Math.floor(year / 100) * 100
  return `${start}-${start + 99}`
}

/** Parse a century bucket key into a `dateLabel`-compatible object, or `null` for `"undated"`. */
export function parsePeriodKey(key) {
  const match = PERIOD_KEY_RE.exec(String(key ?? ''))
  if (!match) return null
  return { start: Number(match[1]), end: Number(match[2]), precision: 'years' }
}

/** Whether a book item has openable pages (honors explicit `has_pages`, else checks `page_count > 0`). */
export const bookHasPages = item => typeof item?.has_pages === 'boolean'
  ? item.has_pages
  : Number(item?.page_count ?? 0) > 0

export function bookMatchesStyles(item, styles) {
  if (!styles?.length) return true
  const own = bookStyles(item)
  if (!own.length) return styles.includes('unassessed')
  return own.some(s => styles.includes(s))
}

export function bookMatchesProductions(item, productions) {
  if (!productions?.length) return true
  return productions.includes(bookProduction(item))
}

export function bookMatchesPeriods(item, periods) {
  if (!periods?.length) return true
  return periods.includes(bookCentury(item))
}

export function bookMatchesPages(item, pagesOnly) {
  return !pagesOnly || bookHasPages(item)
}

export function bookMatchesTags(item, tags) {
  if (!tags?.length) return true
  const own = bookTags(item)
  if (!own.length) return false
  return tags.every(tag => own.includes(tag))
}

/** Apply text query and all structured filters to raw book items. */
export function filterBookItems(items, {
  query = '',
  styles = [],
  productions = [],
  periods = [],
  tags = [],
  pagesOnly = false,
} = {}) {
  const q = String(query ?? '').trim()
  return items.filter(item =>
    (!q || bookMatchesQuery(item, q)) &&
    bookMatchesStyles(item, styles) &&
    bookMatchesProductions(item, productions) &&
    bookMatchesPeriods(item, periods) &&
    bookMatchesTags(item, tags) &&
    bookMatchesPages(item, pagesOnly),
  )
}

function genreBooksOf(items, activeGenre) {
  const genres = groupGenreHierarchy(items, { countOf: b => b.box_count ?? 0 })
  const effective = activeGenre && genres.some(g => g.key === activeGenre) ? activeGenre : ''
  const selected = effective ? genres.filter(g => g.key === effective) : genres
  return selected.flatMap(g => g.books)
}

function collectVolumeValues(bookNode, extract) {
  const out = new Set()
  for (const ver of bookNode.versions) {
    for (const vol of ver.volumes) {
      for (const value of extract(vol.item)) out.add(value)
    }
  }
  return out
}

/**
 * Compute faceted book-level counts for styles, productions, periods, and tags.
 * Each facet reflects all OTHER active filters (including query and genre), so counts
 * match the number of books shown if that option is chosen. For AND-combined tags,
 * each tag's count reflects books matching all currently active tags plus that tag.
 */
export function countBookFacets(items, {
  query = '',
  genre = '',
  styles = [],
  productions = [],
  periods = [],
  tags = [],
  pagesOnly = false,
} = {}) {
  const styleCounts = {}
  for (const book of genreBooksOf(filterBookItems(items, { query, productions, periods, tags, pagesOnly }), genre)) {
    const values = collectVolumeValues(book, item => {
      const own = bookStyles(item)
      return own.length ? own : ['unassessed']
    })
    for (const value of values) styleCounts[value] = (styleCounts[value] ?? 0) + 1
  }

  const productionCounts = {}
  for (const book of genreBooksOf(filterBookItems(items, { query, styles, periods, tags, pagesOnly }), genre)) {
    const values = collectVolumeValues(book, item => [bookProduction(item)])
    for (const value of values) productionCounts[value] = (productionCounts[value] ?? 0) + 1
  }

  const periodCounts = {}
  for (const book of genreBooksOf(filterBookItems(items, { query, styles, productions, tags, pagesOnly }), genre)) {
    const values = collectVolumeValues(book, item => [bookCentury(item)])
    for (const value of values) periodCounts[value] = (periodCounts[value] ?? 0) + 1
  }

  const tagCounts = {}
  for (const book of genreBooksOf(filterBookItems(items, { query, styles, productions, periods, tags, pagesOnly }), genre)) {
    const values = collectVolumeValues(book, item => bookTags(item))
    for (const value of values) tagCounts[value] = (tagCounts[value] ?? 0) + 1
  }

  return { styleCounts, productionCounts, periodCounts, tagCounts }
}

/** Sort period keys chronologically (oldest century first), placing `"undated"` last. */
export function sortPeriodKeys(keys) {
  return [...keys].sort((a, b) => {
    if (a === 'undated') return 1
    if (b === 'undated') return -1
    const pa = parsePeriodKey(a)
    const pb = parsePeriodKey(b)
    return (pa?.start ?? 0) - (pb?.start ?? 0)
  })
}

export function parseStyleParam(raw) {
  if (!raw) return []
  const seen = new Set()
  const out = []
  for (const part of String(raw).split(',')) {
    const v = part.trim()
    if (ALL_STYLES.has(v) && !seen.has(v)) { seen.add(v); out.push(v) }
  }
  return out
}

export function parseProductionParam(raw) {
  if (!raw) return []
  const seen = new Set()
  const out = []
  for (const part of String(raw).split(',')) {
    const v = part.trim()
    if (ALL_PRODUCTIONS.has(v) && !seen.has(v)) { seen.add(v); out.push(v) }
  }
  return out
}

export function parsePeriodParam(raw) {
  if (!raw) return []
  const seen = new Set()
  const out = []
  for (const part of String(raw).split(',')) {
    const v = part.trim()
    if ((v === 'undated' || PERIOD_KEY_RE.test(v)) && !seen.has(v)) { seen.add(v); out.push(v) }
  }
  return out
}

export function parseTagParam(raw) {
  if (!raw) return []
  const seen = new Set()
  const out = []
  for (const part of String(raw).split(',')) {
    const v = normalizeTag(part)
    if (v && /^[a-z0-9][a-z0-9_-]{0,47}$/.test(v) && !seen.has(v)) {
      seen.add(v)
      out.push(v)
    }
  }
  return sortBookTags(out)
}

export function serializeBookParams({
  q = '',
  genre = '',
  styles = [],
  productions = [],
  periods = [],
  tags = [],
  pagesOnly = false,
} = {}) {
  const params = new URLSearchParams()
  if (q) params.set('q', q)
  if (genre) params.set('genre', genre)
  if (styles.length) params.set('style', styles.join(','))
  if (productions.length) params.set('production', productions.join(','))
  if (periods.length) params.set('period', periods.join(','))
  if (tags.length) params.set('tag', tags.join(','))
  if (pagesOnly) params.set('pages', '1')
  return params
}
