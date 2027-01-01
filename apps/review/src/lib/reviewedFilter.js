/** The name a reader's choice to leave reviewed crops out is kept under, in the browser's storage and in a cookie. */
export const REVIEWED_COOKIE = 'atlas.hideReviewed'

/** Whether reviewed crops are left out: as the address says, else as the reader last chose. */
export const hidesReviewed = (asked, chosen) => asked === 'hide' || asked !== 'show' && chosen === '1'

/** Tell the server the choice, so that the first rows it sends fit it. */
export function sendReviewedChoice(value) {
  document.cookie = `${REVIEWED_COOKIE}=${value ? 1 : 0}; path=/; max-age=31536000; samesite=lax`
}
