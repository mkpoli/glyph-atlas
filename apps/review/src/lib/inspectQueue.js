const LISTS_KEY = 'glyph-atlas:inspect-lists'
const TRAIL_KEY = 'glyph-atlas:inspect-trail'
const MAX_LISTS = 8
const MAX_STORED = 500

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

/** Whether a queue item is already reviewed (confirmed, flagged, hard to read, or saved from this list). */
export function isReviewedItem(item) {
  if (!item) return false
  const state = item.state
  return Boolean(item.reviewed) || state === 'checked' || state === 'flagged' || state === 'hard' || Boolean(item.repair?.verified)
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

/**
 * Where a crop stands in its list: `index`, or -1 for one the list does not hold (a neighbour on the page,
 * a similar crop), and `anchor`, the place in the list it was reached from.
 */
export function placeIn(queue, target) {
  const index = target ? queue.findIndex(item => showing(item, target)) : -1
  const anchor = index >= 0 ? index : target?.at != null ? queue.findIndex(item => item.id === target.at) : -1
  return { index, anchor }
}

/** The index a save goes on to, or -1. From a crop outside the list it is the crop the reader left to see it,
 *  while that one still waits for a review, and otherwise the one after. */
export function advanceFrom(queue, { index, anchor }, options = {}) {
  if (index < 0 && anchor >= 0 && !isReviewedItem(queue[anchor])) return anchor
  return nextInspectIndex(queue, anchor, options)
}

function defaultStorage() {
  try { return typeof sessionStorage !== 'undefined' ? sessionStorage : null } catch { return null }
}

/** What a reload needs of a list: its ids and which are reviewed. A long list keeps the part around `at`, mostly what follows it. */
export function serializeInspectQueue(queue, at = null) {
  const entries = []
  for (const item of queue ?? []) {
    if (typeof item?.id !== 'string' || !item.id) continue
    entries.push({ id: item.id, ...(typeof item.source_id === 'string' && item.source_id ? { source_id: item.source_id } : {}),
      ...(isReviewedItem(item) ? { reviewed: true } : {}) })
  }
  if (entries.length <= MAX_STORED) return entries
  const place = Math.max(0, entries.findIndex(entry => entry.id === at))
  const start = Math.min(Math.max(0, place - MAX_STORED / 5), entries.length - MAX_STORED)
  return entries.slice(start, start + MAX_STORED)
}

/**
 * The lists crops were opened from, each under a key of its own that its history entries carry. Opening
 * another crop elsewhere adds a list and takes none away, so Back and Forward find the list they left.
 * The tab's storage holds a compact copy for a reload; where it is full or refused, memory still serves.
 *
 * The trail is the lists of the review under way, each with the crop last shown of it (`at`): it goes with
 * the reader over crop pages and whole pages, which link to each other without a key, and ends elsewhere.
 */
export function createInspectLists(storage = defaultStorage()) {
  let lists = null, trail = null
  const read = key => { try { return JSON.parse(storage?.getItem(key) ?? 'null') } catch { return null } }
  const write = (key, value) => { try { storage?.setItem(key, JSON.stringify(value)) } catch { /* Private mode or quota. */ } }
  function load() {
    if (lists) return
    const stored = read(LISTS_KEY), walked = read(TRAIL_KEY)
    lists = new Map((Array.isArray(stored) ? stored : []).filter(list => typeof list?.key === 'string' && Array.isArray(list.queue))
      .map(list => [list.key, list.queue.filter(item => typeof item?.id === 'string' && item.id)]))
    trail = (Array.isArray(walked) ? walked : []).filter(step => typeof step?.key === 'string')
  }
  const atOf = key => trail.find(step => step.key === key)?.at ?? null
  const saveLists = () => write(LISTS_KEY, [...lists].map(([key, queue]) => ({ key, queue: serializeInspectQueue(queue, atOf(key)) })))
  const saveTrail = () => write(TRAIL_KEY, trail)
  return {
    /** Keep `collection`, opened at `id`, and answer its key. An empty one is kept too: its crop was opened alone. */
    open(collection, id) {
      load()
      const key = crypto.randomUUID()
      lists.set(key, [...collection])
      while (lists.size > MAX_LISTS) lists.delete(lists.keys().next().value)
      trail = [...trail.filter(step => lists.has(step.key)), { key, at: id }]
      saveLists(); saveTrail()
      return key
    },
    get(key) { load(); return lists.get(key) ?? null },
    /** The list under `key` gained rows (`items`, the whole list as its view now holds it). It takes the view's order,
     *  which a new page may join anywhere, and keeps each row the view has dropped (a crop hidden once reviewed) after the row it followed. */
    grow(key, items) {
      load()
      const queue = lists.get(key)
      if (!queue) return null
      const held = new Map(queue.map(item => [item.id, item])), rows = items.filter(item => item?.id)
      if (rows.every(item => held.has(item.id))) return queue
      const shown = new Set(rows.map(item => item.id)), dropped = new Map()
      let before = null
      for (const item of queue) {
        if (shown.has(item.id)) before = item.id
        else dropped.set(before, [...dropped.get(before) ?? [], item])
      }
      const grown = [...dropped.get(null) ?? []]
      for (const item of rows) grown.push(held.get(item.id) ?? item, ...dropped.get(item.id) ?? [])
      lists.set(key, grown)
      saveLists()
      return grown
    },
    /** The crop `at` of a list is on show. */
    visit(key, at) {
      load()
      const last = trail.at(-1)
      if (!lists.has(key) || last?.key === key && last.at === at) return
      trail = [...trail.filter(step => step.key !== key), { key, at }]
      if (lists.get(key).length > MAX_STORED) saveLists()
      saveTrail()
    },
    /** A crop named without its list: the trail's latest list that holds it, or the place the trail had reached. */
    find(target) {
      load()
      const step = trail.findLast(step => lists.get(step.key)?.some(item => showing(item, target)))
      if (step) return { key: step.key }
      const last = trail.at(-1)
      return last && lists.get(last.key)?.length ? { key: last.key, at: last.at } : null
    },
    /** The reader closed a list's crop; the list stays for Forward. */
    leave(key) { load(); trail = trail.filter(step => step.key !== key); saveTrail() },
    /** The review is over: the next crop page belongs to no list. */
    end() { load(); if (trail.length) { trail = []; saveTrail() } },
    /** `target` was reviewed, in every list that holds it. */
    review(target) {
      load()
      let changed = false
      for (const [key, queue] of lists) {
        if (!queue.some(item => showing(item, target) && !item.reviewed)) continue
        lists.set(key, queue.map(item => showing(item, target) ? { ...item, reviewed: true } : item))
        changed = true
      }
      if (changed) saveLists()
    },
  }
}
