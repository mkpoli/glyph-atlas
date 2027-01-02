import { character as layerCharacter, occurrences, candidates as layerCandidates, bookGallery } from './layers.js'
import { bookPerParam } from './bookGallery.js'
import { writtenLabel } from './identity.js'
import { FINE_STYLES, STYLE_GROUPS, styleParam } from './style.js'

// The gallery of a character (字体) or of a grapheme (字種): the occurrences this collection holds and the
// located glyphs the corpus index knows about. The page server renders it and the collection view loads
// it the same way.

/** The corpus side of a widening: the grapheme family, the character and its variants, or the character. */
export const corpusScope = expand => expand === 'grapheme' ? 'grapheme' : expand === 'variants' ? 'variants' : 'character'

const bare = { char: '', characters: [], derived: [], jibo: [], expansions: [], candidates: null }

/** The crops of each style in the two lists together, or null when either list gave none. */
export function styleCounts(...lists) {
  if (lists.some(counts => !counts)) return null
  const fine = lists.some(counts => FINE_STYLES.some(s => s in counts && !(s === 'cursive' || s === 'unassessed')))
  const keys = fine ? FINE_STYLES : STYLE_GROUPS
  return Object.fromEntries(keys.map(key => [key, lists.reduce((sum, counts) => sum + (counts[key] ?? 0), 0)]))
}

/** An address's order (`year`, oldest first, `book`, grouped by book, or `structure`, grouped by 構形 and form on a grapheme page) and year range (`1601-1700`, or `undated`), or '' for none. */
export const orderParam = value => ['year', 'book', 'structure'].includes(value) ? value : ''
/** The sort order of books in by-book view (`fewest`, `year`, `year_desc`), or '' for most glyphs first. */
export const bookSortParam = value => ['fewest', 'year', 'year_desc'].includes(value) ? value : ''
export function yearsParam(value) {
  if (!value) return ''
  const tokens = String(value).split(',').map(s => s.trim()).filter(Boolean)
  if (!tokens.length) return ''
  const out = []
  let undated = false
  for (const token of tokens) {
    if (token === 'undated') { undated = true; continue }
    const found = /^(-?\d{1,4})-(-?\d{1,4})$/.exec(token)
    if (!found || Number(found[1]) > Number(found[2])) return ''
    if (!out.includes(token)) out.push(token)
  }
  if (undated) out.push('undated')
  return out.join(',')
}

export { BOOK_MORE_PER, BOOK_AUTO_LOAD_LIMIT, BOOK_PER_OPTIONS, BOOK_PER_DEFAULT, BOOK_PER_KEY, bookPerParam, bookRemaining, nextEmptyBook, removeFromBooks } from './bookGallery.js'

/** The scope a gallery grouped by book is read in. */
export const bookScope = expand => expand === 'grapheme' ? 'grapheme' : undefined
/** A page of a gallery grouped by book as its tiles, the collection's and the corpus's apart, and its
 *  books, each with how many crops it holds and the cursor of its next ones. */
export function bookPage(found) {
  const crops = found.groups.flatMap(group => group.items)
  return {
    local: crops.filter(item => item.origin !== 'corpus'),
    corpus: crops.filter(item => item.origin === 'corpus').map(item => ({ ...item, label: writtenLabel(item) })),
    books: found.groups.map(({ items, ...book }) => book),
  }
}

/** A character's card, with the fields the view reads where the card states none. */
export const galleryCard = async (codePoint, options = {}) => ({ ...bare, ...await layerCharacter(codePoint, 'none', options) })

/**
 * Everything the collection view shows for a card: its first page of occurrences and of corpus leads,
 * and the counts beside them. A corpus that cannot answer leaves `corpusFault` set and the occurrences
 * still shown.
 */
export async function cardGallery(card, expand, { visual = '', style = '', order = '', sort = '', per = '', years = '', work = '', withheld = '', grapheme = '' } = {}, options = {}) {
  const codePoint = card.code_point
  style = styleParam(style)
  // One form's examples can be narrowed to the grapheme they are read as; a widening's cannot.
  const readAs = expand === 'none' ? grapheme : ''
  // A variants widening lists each character in turn, and is placed by style alone.
  const rawOrder = orderParam(order)
  order = expand === 'variants' ? '' : rawOrder === 'structure' && expand !== 'grapheme' ? '' : rawOrder
  work = expand === 'variants' ? '' : String(work ?? '').trim()
  const bookMode = order === 'book' || Boolean(work)
  sort = bookMode ? bookSortParam(sort) : ''
  const bookPer = bookMode ? bookPerParam(per) : null
  years = expand === 'variants' ? '' : yearsParam(years)
  if (order === 'structure' || work) visual = ''
  const dated = { order: order === 'year' ? 'year' : undefined, years: years || undefined }, withheldShown = withheld === 'show'
  if (bookMode) {
    const effectiveSort = sort || (order === 'year' ? 'year' : '')
    const found = await bookGallery(codePoint, { scope: bookScope(expand), document: work || undefined, style: style || undefined, sort: effectiveSort || undefined, grapheme: readAs || undefined, attributions: expand === 'none' && work ? 1 : undefined, per: bookPer ?? undefined, years: dated.years, withheld: withheldShown ? 'show' : undefined }, options)
    const { books, local, corpus } = bookPage(found)
    return { picked: card, expand, visual: '', style, order, sort, per: bookPer, years, work, styled: true, localStyles: found.styles.local, corpusStyles: found.styles.corpus,
      localStylesReviewed: found.styles_reviewed?.local ?? null, corpusStylesReviewed: found.styles_reviewed?.corpus ?? null,
      localStylesFlagged: found.styles_flagged?.local ?? null, corpusStylesFlagged: found.styles_flagged?.corpus ?? null,
      local, localAfter: null, total: found.listed.local, available: found.listed.local, withheld: found.withheld, withheldShown, corpus, corpusTotal: found.listed.corpus,
      corpusAfter: null, corpusFault: null, analysis: card.visual_analysis ?? null, familyTotal: null, unassignedCount: null, readAs: found.grapheme ?? readAs, attributions: found.attributions ?? [], books, booksAfter: found.next }
  }
  const [found, leads] = await Promise.all([
    occurrences(codePoint, { expand, limit: 60, grapheme: readAs || undefined, style: style || undefined, withheld: withheldShown ? 'show' : undefined, ...dated }, options),
    layerCandidates(codePoint, 60, null, { scope: corpusScope(expand), grapheme: readAs || undefined, visual_group: visual || undefined, style: style || undefined, ...dated }, options)
      .catch(error => ({ fault: error.status === 502 ? 'error' : 'not-loaded' })),
  ])
  const corpus = (leads.glyph_items ?? []).map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
  return {
    picked: card,
    expand,
    visual,
    style,
    order,
    years,
    // Only a server that files crops by style names its groups; the local review server does not.
    styled: Boolean(found.style_groups),
    localStyles: found.styles ?? null,
    corpusStyles: leads.fault ? {} : leads.styles ?? null,
    localStylesReviewed: found.styles_reviewed ?? null,
    corpusStylesReviewed: leads.fault ? {} : leads.styles_reviewed ?? null,
    localStylesFlagged: found.styles_flagged ?? null,
    corpusStylesFlagged: leads.fault ? {} : leads.styles_flagged ?? null,
    local: found.items.map(item => ({ ...item, origin: 'collection' })),
    localAfter: found.next ?? null,
    total: found.counts.total,
    available: found.counts.exact_total,
    withheld: found.withheld ?? null,
    withheldShown,
    corpus,
    corpusTotal: leads.glyphs ?? 0,
    corpusAfter: leads.next ?? null,
    corpusFault: leads.fault ?? null,
    analysis: leads.visual_analysis ?? card.visual_analysis ?? null,
    familyTotal: leads.family_total ?? null,
    unassignedCount: leads.unassigned_count ?? null,
    readAs: found.grapheme ?? readAs,
    attributions: found.attributions ?? [],
  }
}
