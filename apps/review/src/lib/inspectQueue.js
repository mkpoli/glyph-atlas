const QUEUE_STORAGE_KEY = 'glyph-atlas:inspect-queue'
const MAX_PERSISTED_QUEUE = 500
let queueMemoryFallback = null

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

function defaultQueueStorage() {
  try { return typeof sessionStorage !== 'undefined' ? sessionStorage : null } catch { return null }
}

/** Compact serializable queue entries for persisting across `/pages/...` detours and reloads. */
export function serializeInspectQueue(collection) {
  if (!Array.isArray(collection) || !collection.length) return []
  const out = []
  for (const item of collection) {
    if (!item || typeof item.id !== 'string' || !item.id) continue
    const entry = { id: item.id }
    if (typeof item.source_id === 'string' && item.source_id) entry.source_id = item.source_id
    if (isReviewedItem(item)) entry.state = 'checked'
    out.push(entry)
    if (out.length >= MAX_PERSISTED_QUEUE) break
  }
  return out
}

/** Save the active inspect queue to sessionStorage so advance-on-save and prev/next survive `/pages/...` detours. */
export function rememberInspectQueue(collection, storage = defaultQueueStorage()) {
  const entries = serializeInspectQueue(collection)
  if (!entries.length) {
    clearInspectQueue(storage)
    return []
  }
  let stored = false
  try {
    if (storage) {
      storage.setItem(QUEUE_STORAGE_KEY, JSON.stringify(entries))
      stored = true
    }
  } catch { /* private mode or quota */ }
  queueMemoryFallback = stored ? null : entries
  return entries
}

/** Read the persisted inspect queue from sessionStorage (or memory fallback). */
export function readInspectQueue(storage = defaultQueueStorage()) {
  let raw = null
  let readOk = false
  if (storage) {
    try {
      raw = storage.getItem(QUEUE_STORAGE_KEY)
      readOk = true
    } catch { /* fall back to memory */ }
  }
  let parsed = null
  if (readOk && raw !== null) {
    try { parsed = JSON.parse(raw) } catch { parsed = null }
  } else if (!readOk || queueMemoryFallback) {
    parsed = queueMemoryFallback
  }
  if (!Array.isArray(parsed)) return []
  return parsed.filter(item => item && typeof item.id === 'string' && item.id)
}

/** Mark a crop id as reviewed inside the persisted inspect queue so `skipReviewed` stays accurate. */
export function markInspectQueueReviewed(id, storage = defaultQueueStorage()) {
  if (typeof id !== 'string' || !id) return false
  const entries = readInspectQueue(storage)
  if (!entries.length) return false
  let changed = false
  for (const item of entries) {
    if (item.id === id || item.source_id === id) {
      if (item.state !== 'checked') {
        item.state = 'checked'
        changed = true
      }
    }
  }
  if (!changed) return false
  let stored = false
  try {
    if (storage) {
      storage.setItem(QUEUE_STORAGE_KEY, JSON.stringify(entries))
      stored = true
    }
  } catch { /* private mode or quota */ }
  queueMemoryFallback = stored ? null : entries
  return true
}

/** Clear the persisted inspect queue when leaving the crop/page review flow. */
export function clearInspectQueue(storage = defaultQueueStorage()) {
  queueMemoryFallback = null
  try { storage?.removeItem(QUEUE_STORAGE_KEY) } catch { /* ignore */ }
}
