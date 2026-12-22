/** Crops fetched per "Show more" on one book, and how many consecutive auto-loads an empty book tries. */
export const BOOK_MORE_PER = 120
export const BOOK_AUTO_LOAD_LIMIT = 5
/** Choices for how many crops each book shows initially in by-book view. */
export const BOOK_PER_OPTIONS = [12, 24, 60, 120]
export const BOOK_PER_DEFAULT = 60
export const BOOK_PER_KEY = 'atlas.bookPer'

/** Parses a `per` URL or stored value into one of `BOOK_PER_OPTIONS`, or null when absent/invalid. */
export function bookPerParam(value) {
  if (value === null || value === undefined || value === '') return null
  const n = Number(value)
  return BOOK_PER_OPTIONS.includes(n) ? n : null
}

/** How many crops of a book are still unloaded on the server. */
export function bookRemaining(book, loadedCount = 0) {
  const total = (book?.count?.local ?? 0) + (book?.count?.corpus ?? 0)
  return Math.max(0, total - loadedCount)
}

/** The first book section whose loaded crops are all hidden (e.g. reviewed) while the server still has
 *  more, skipping a book that failed or already hit its auto-load cap. */
export function nextEmptyBook(sections, { failedBook = '', autoLoads = new Map(), limit = BOOK_AUTO_LOAD_LIMIT } = {}) {
  for (const section of sections) {
    const book = section.head?.book
    if (!book?.next || section.tiles.length) continue
    if (book.document === failedBook) continue
    if ((autoLoads.get(book.document) ?? 0) >= limit) continue
    return book
  }
  return null
}

/** Adjust loaded by-book counts immediately when tiles leave the gallery (e.g. headword edits),
 *  dropping books that reach zero with no remaining pages on the server. */
export function removeFromBooks(books, removed) {
  if (!books?.length || !removed?.length) return books
  const byRecord = new Map()
  books.forEach((book, index) => {
    byRecord.set(book.document, index)
    for (const record of book.records ?? []) byRecord.set(record, index)
  })
  const deltas = new Map()
  for (const item of removed) {
    const index = byRecord.get(item?.document)
    if (index === undefined) continue
    const delta = deltas.get(index) ?? { local: 0, corpus: 0 }
    if (item.origin === 'corpus') delta.corpus += 1
    else delta.local += 1
    deltas.set(index, delta)
  }
  if (!deltas.size) return books
  const next = []
  books.forEach((book, index) => {
    const delta = deltas.get(index)
    if (!delta) { next.push(book); return }
    const count = {
      local: Math.max(0, (book.count?.local ?? 0) - delta.local),
      corpus: Math.max(0, (book.count?.corpus ?? 0) - delta.corpus),
    }
    if (count.local + count.corpus > 0 || book.next) next.push({ ...book, count })
  })
  return next
}
