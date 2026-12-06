/**
 * Whether a list's item is the crop the inspector shows (`inspect`, its history entry). An address swap
 * (an old id, or a retired crop, opened as the crop it names now) keeps the id the list asked for (`was`)
 * and the source id of the crop on screen (`source`), so the list still finds its place: by the id it
 * holds, the old id it was written with, or its own source id.
 */
export const showing = (item, inspect) => Boolean(inspect) && (item.id === inspect.id
  || (inspect.was != null && item.id === inspect.was)
  || (inspect.source != null && (item.id === inspect.source || item.source_id === inspect.source)))

/** Whether the record already on screen is a newer full record than the one `readCrop` just returned.
 *  A gallery preview (`fresh === false`) is never kept over a fetched record, even when its raw
 *  revision (including trailing mark events) is higher than the inspector record's settled revision. */
export const keepCurrentRecord = (current, loaded, fresh) =>
  Boolean(fresh && current?.id === loaded.id && current.revision > loaded.revision)

/** Whether a queue item is already reviewed (confirmed, flagged, or hard to read). */
export function isReviewedItem(item) {
  if (!item) return false
  const state = item.state
  return state === 'checked' || state === 'flagged' || state === 'hard' || Boolean(item.repair?.verified)
}

/** Next index in `queue` after `fromIndex`, optionally skipping already-reviewed items. Returns -1 if none. */
export function nextInspectIndex(queue, fromIndex, { skipReviewed = false, isReviewed = isReviewedItem } = {}) {
  if (fromIndex < 0 || fromIndex + 1 >= queue.length) return -1
  if (!skipReviewed) return fromIndex + 1
  for (let i = fromIndex + 1; i < queue.length; i++) {
    if (!isReviewed(queue[i])) return i
  }
  return -1
}
