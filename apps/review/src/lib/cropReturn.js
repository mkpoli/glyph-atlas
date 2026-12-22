// Remembers the filtered list/grapheme/review URL a reader opened a crop inspector from, so
// closing or saving a crop returns to that exact filtered view instead of resetting to bare `/`,
// even after jumping to `/pages/...`, refreshing `/crop/[id]`, opening in a new tab, or losing
// sessionStorage.

const SESSION_KEY = 'glyph-atlas:crop-return'
const PERSIST_KEY = 'glyph-atlas:last-browse'
export const PERSIST_TTL_MS = 7 * 24 * 60 * 60 * 1000

let memoryFallback = null
let lastBrowseMemory = null

/** Whether a delocalized path is a crop inspector route. */
export const isCropPath = path => /^\/crop(?:\/|$)/.test(path)

/** Whether a delocalized path is a full-page review route. */
export const isPagePath = path => /^\/pages(?:\/|$)/.test(path)

const BROWSE_PREFIX = /^\/(?:grapheme|graphemes|character|form|forms|structure|books|review|flagged|favourites|history|sequence|chronology|compare|stemma|timeline|hierarchy)(?:\/|$)/

/** Whether a delocalized path is a browse/gallery/review page worth persisting across refreshes. */
export const isBrowseReturnPath = path => path === '/' || BROWSE_PREFIX.test(path)

/** Validate and normalize a same-origin relative return path, rejecting external, backslash, or crop targets. */
export function safeReturnTarget(target, delocalizePath = p => p) {
  if (typeof target !== 'string' || !target.startsWith('/') || target.startsWith('//') || target.includes('\\')) return null
  let parsed
  try { parsed = new URL(target, 'https://atlas.local') } catch { return null }
  if (parsed.origin !== 'https://atlas.local') return null
  if (isCropPath(delocalizePath(parsed.pathname))) return null
  return parsed.pathname + parsed.search + parsed.hash
}

/** Relocalize a validated return path to the active locale while preserving its query and hash. */
export function relocalizeReturnTarget(target, delocalizePath, localizePath) {
  const safe = safeReturnTarget(target, delocalizePath)
  if (!safe) return null
  const parsed = new URL(safe, 'https://atlas.local')
  return localizePath(delocalizePath(parsed.pathname)) + parsed.search + parsed.hash
}

/** Whether arriving at a delocalized path should clear the per-tab crop return address. */
export function shouldClearReturn(logicalPath) {
  return !isCropPath(logicalPath) && !isPagePath(logicalPath)
}

function defaultStorage() {
  try { return typeof sessionStorage !== 'undefined' ? sessionStorage : null } catch { return null }
}

function defaultPersistStorage() {
  try { return typeof localStorage !== 'undefined' ? localStorage : null } catch { return null }
}

function defaultReferrer() {
  try { return typeof document !== 'undefined' ? document.referrer : '' } catch { return '' }
}

function defaultOrigin() {
  try { return typeof location !== 'undefined' ? location.origin : '' } catch { return '' }
}

function isSafeBrowseTarget(target, delocalizePath) {
  const safe = safeReturnTarget(target, delocalizePath)
  if (!safe) return null
  const parsed = new URL(safe, 'https://atlas.local')
  return isBrowseReturnPath(delocalizePath(parsed.pathname)) ? safe : null
}

/** Extract a safe same-origin browse URL from `document.referrer` (e.g. crop opened in a new tab). */
export function sameOriginReferrerTarget(referrer = defaultReferrer(), origin = defaultOrigin(), delocalizePath = p => p) {
  if (typeof referrer !== 'string' || !referrer || typeof origin !== 'string' || !origin) return null
  let refUrl, originUrl
  try {
    refUrl = new URL(referrer)
    originUrl = new URL(origin)
  } catch {
    return null
  }
  if (refUrl.origin !== originUrl.origin) return null
  return isSafeBrowseTarget(refUrl.pathname + refUrl.search + refUrl.hash, delocalizePath)
}

/** Persist the last visited/filtered browse URL to localStorage so state survives refreshes and new tabs. */
export function rememberLastBrowse(
  target,
  delocalizePath = p => p,
  persistStorage = defaultPersistStorage(),
  now = Date.now(),
) {
  const safe = isSafeBrowseTarget(target, delocalizePath)
  if (!safe) return null
  const entry = { target: safe, at: now }
  let stored = false
  try {
    if (persistStorage) {
      persistStorage.setItem(PERSIST_KEY, JSON.stringify(entry))
      stored = true
    }
  } catch { /* private mode or quota */ }
  lastBrowseMemory = stored ? null : entry
  return safe
}

/** Read the persisted last browse URL if present and within TTL. */
export function readLastBrowse(
  delocalizePath = p => p,
  persistStorage = defaultPersistStorage(),
  now = Date.now(),
) {
  let storedEntry = null
  if (persistStorage) {
    try {
      const raw = persistStorage.getItem(PERSIST_KEY)
      if (raw !== null) storedEntry = JSON.parse(raw)
    } catch { /* ignore */ }
  }
  const entry = lastBrowseMemory && (!storedEntry || typeof storedEntry.at !== 'number' || lastBrowseMemory.at >= storedEntry.at)
    ? lastBrowseMemory
    : storedEntry
  if (!entry || typeof entry.target !== 'string' || typeof entry.at !== 'number') return null
  if (now - entry.at > PERSIST_TTL_MS) return null
  return isSafeBrowseTarget(entry.target, delocalizePath)
}

export function rememberCropReturn(
  target,
  delocalizePath = p => p,
  storage = defaultStorage(),
  persistStorage = defaultPersistStorage(),
  now = Date.now(),
) {
  const safe = safeReturnTarget(target, delocalizePath)
  if (!safe) return null
  let stored = false
  try {
    if (storage) {
      storage.setItem(SESSION_KEY, safe)
      stored = true
    }
  } catch { /* private mode or quota */ }
  memoryFallback = stored ? null : safe
  rememberLastBrowse(safe, delocalizePath, persistStorage, now)
  return safe
}

export function clearCropReturn(storage = defaultStorage()) {
  memoryFallback = null
  try { storage?.removeItem(SESSION_KEY) } catch { /* ignore */ }
}

/**
 * Resolve the return URL when closing a standalone/reloaded crop page:
 * 1. Exact per-tab return address from sessionStorage (consumed once).
 * 2. Persisted last browse/filter URL from localStorage (kept current across SPA navigations and reloads).
 * 3. Same-origin browse `document.referrer` (fallback when storage is empty/unavailable).
 */
export function consumeCropReturn(
  delocalizePath = p => p,
  storage = defaultStorage(),
  {
    persistStorage = defaultPersistStorage(),
    referrer = defaultReferrer(),
    origin = defaultOrigin(),
    now = Date.now(),
  } = {},
) {
  let raw = memoryFallback
  if (raw === null && storage) {
    try { raw = storage.getItem(SESSION_KEY) } catch { /* ignore */ }
  }
  clearCropReturn(storage)
  const fromSession = safeReturnTarget(raw, delocalizePath)
  if (fromSession) return fromSession
  const fromPersist = readLastBrowse(delocalizePath, persistStorage, now)
  if (fromPersist) return fromPersist
  return sameOriginReferrerTarget(referrer, origin, delocalizePath)
}
