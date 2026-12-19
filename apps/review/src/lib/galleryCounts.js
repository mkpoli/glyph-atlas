import { claimedGrapheme, graphemeState, writtenLabel } from './identity.js'
import { builtAs, formNames } from './formState.js'
import { fineStyleOf } from './style.js'

const reviewBucket = item => item?.state === 'checked' ? 'checked'
  : item?.state === 'flagged' || item?.state === 'hard' ? 'fixing' : 'open'
// The state values a save can move between an unknown layer and a known one: a form unresolved or
// unreadable names no form, and structure-only names no form either.
const formValues = form => (form?.values ?? []).map(value => value.form ?? value.state ?? '').join('\0')
const structureValues = crop => `${crop?.structure?.status ?? ''}\0${builtAs(crop).map(value => value.structure ?? value.state ?? '').join('\0')}`

// Keeping a gallery's counts true to what a save did, without reading the gallery again.

/** A list's tile as a save left it: the saved record over the tile, less what the record no longer says. */
export function savedTile(tile, record) {
  const { issue: _issue, box_pending: _boxPending, written_character: _written, identity_status: _status, identity_basis: _basis, ...rest } = tile ?? {}
  return { ...rest, ...record }
}

/**
 * What of the counts a save moved, from a crop as it was to as it is: `totals`, when it changed characters
 * or graphemes; `facets`, when its style or review bucket changed; or null. A crop
 * nothing was known of before may have changed either. A list's tile states no grapheme claim, so only a
 * record that does is compared by it.
 */
export function countsMoved(before, after) {
  if (!before || writtenLabel(before) !== writtenLabel(after)) return 'totals'
  if (Object.hasOwn(before, 'grapheme_claim') && claimedGrapheme(before) !== claimedGrapheme(after)) return 'totals'
  if (graphemeState(before) !== graphemeState(after)) return 'totals'
  if (formNames(before?.form).join('\0') !== formNames(after?.form).join('\0')) return 'totals'
  if (formValues(before?.form) !== formValues(after?.form)) return 'totals'
  if (structureValues(before) !== structureValues(after)) return 'totals'
  return fineStyleOf(before) === fineStyleOf(after) && reviewBucket(before) === reviewBucket(after) ? null : 'facets'
}

/** The catalogue's counts after a save, taken into what a view shows: an open gallery keeps its own
 *  total, which the catalogue's answer for its search is not. */
export const withSummary = (data, summary, gallery) => ({ ...(data ?? {}), counts: summary.counts, categories: summary.categories, documents: summary.documents,
  ...(gallery ? {} : { total: summary.total, available: summary.available,
    ...(summary.styles !== undefined ? { styles: summary.styles } : {}),
    ...(summary.styles_reviewed !== undefined ? { styles_reviewed: summary.styles_reviewed } : {}),
    ...(summary.styles_flagged !== undefined ? { styles_flagged: summary.styles_flagged } : {}) }),
  reported_count: summary.reported_count, withheld_count: summary.withheld_count,
  ...(summary.reviewed_count !== undefined ? { reviewed_count: summary.reviewed_count } : {}) })

/** Whether a list of crops read a page at a time has no more to bring: its last page named no next one, or
 *  it holds as many as it may. Its count says nothing of it, as a save moves the count and not the pages. */
export const listDone = (answered, after, held = 0, cap = Infinity) => answered && (!after || held >= cap)

/** What has moved and not been read again. `begin` starts a read: whether something is `due`, and `done`,
 *  by which what had moved as it began is read. A read that failed, or that a later one superseded, leaves
 *  it due. */
export function owed() {
  let moved = 0, read = 0
  return { mark() { moved += 1 }, begin() { const at = moved; return { due: at > read, done() { read = Math.max(read, at) } } } }
}

/** Reads of one thing, of which only the latest begun is taken: `begin` answers whether it still is. */
export function latest() {
  let last = 0
  return () => { const read = ++last; return () => read === last }
}

/** `run` once, `wait` milliseconds after the last call of a burst. */
export function afterBurst(run, wait) {
  let timer
  return Object.assign(() => { clearTimeout(timer); timer = setTimeout(run, wait) }, { cancel: () => clearTimeout(timer) })
}
