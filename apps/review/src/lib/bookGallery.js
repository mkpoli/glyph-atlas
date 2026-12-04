/** Crops fetched per "Show more" on one book, and how many consecutive auto-loads an empty book tries. */
export const BOOK_MORE_PER = 120
export const BOOK_AUTO_LOAD_LIMIT = 5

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
