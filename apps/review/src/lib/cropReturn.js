// Remembers the filtered list/review URL a reader opened a crop inspector from, so jumping out to
// the full-page review view (`/pages/...`) and returning via Back still closes back to that exact
// filtered view instead of resetting to the bare Explore home page.

const STORAGE_KEY = 'glyph-atlas:crop-return'
let memoryFallback = null

/** Whether a delocalized path is a crop inspector route. */
export const isCropPath = path => /^\/crop(?:\/|$)/.test(path)

/** Whether a delocalized path is a full-page review route. */
export const isPagePath = path => /^\/pages(?:\/|$)/.test(path)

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

/** Whether arriving at a delocalized path should clear the remembered return address. */
export function shouldClearReturn(logicalPath) {
  return !isCropPath(logicalPath) && !isPagePath(logicalPath)
}

function defaultStorage() {
  try { return typeof sessionStorage !== 'undefined' ? sessionStorage : null } catch { return null }
}

export function rememberCropReturn(target, delocalizePath = p => p, storage = defaultStorage()) {
  const safe = safeReturnTarget(target, delocalizePath)
  if (!safe) return null
  memoryFallback = safe
  try { storage?.setItem(STORAGE_KEY, safe) } catch { /* private mode or quota */ }
  return safe
}

export function clearCropReturn(storage = defaultStorage()) {
  memoryFallback = null
  try { storage?.removeItem(STORAGE_KEY) } catch { /* ignore */ }
}

export function consumeCropReturn(delocalizePath = p => p, storage = defaultStorage()) {
  let raw = memoryFallback
  try { raw = storage?.getItem(STORAGE_KEY) ?? raw } catch { /* ignore */ }
  clearCropReturn(storage)
  return safeReturnTarget(raw, delocalizePath)
}
