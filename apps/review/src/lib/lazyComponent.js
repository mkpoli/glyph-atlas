import { updated } from '$app/state'

const RELOAD_KEY = 'atlas.chunkReload'
const RELOAD_COOLDOWN_MS = 30_000
const CSS_PRELOAD_ERROR = /Unable to preload CSS for (.+)$/
const failedStylesheets = new Set()

function collectFailedStylesheets(error, doc = typeof document === 'undefined' ? null : document) {
  const match = typeof error?.message === 'string' ? CSS_PRELOAD_ERROR.exec(error.message) : null
  if (match?.[1]) failedStylesheets.add(match[1])
  if (!doc) return
  for (const link of doc.querySelectorAll('link[rel="stylesheet"]')) {
    const href = link.getAttribute('href')
    if (!href) continue
    try {
      if (!link.sheet) failedStylesheets.add(href)
    } catch { /* Cross-origin stylesheet already loaded. */ }
  }
}

async function retryFailedStylesheets(doc = typeof document === 'undefined' ? null : document) {
  if (!doc || !failedStylesheets.size) return
  const pending = [...failedStylesheets]
  await Promise.all(pending.map(href => new Promise(resolve => {
    for (const existing of doc.querySelectorAll('link[rel="stylesheet"]')) {
      if (existing.getAttribute('href') === href || existing.href === href) existing.remove()
    }
    const fresh = doc.createElement('link')
    fresh.rel = 'stylesheet'
    fresh.crossOrigin = ''
    fresh.href = href
    fresh.addEventListener('load', () => { failedStylesheets.delete(href); resolve() }, { once: true })
    fresh.addEventListener('error', () => { resolve() }, { once: true })
    doc.head.append(fresh)
  })))
}

/**
 * Reloads once when a lazy chunk fails because a newer app version was deployed while the tab
 * stayed open. A short per-path cooldown in sessionStorage prevents reload loops if the browser
 * keeps failing after reloading.
 */
export async function reloadIfOutdated({
  check = async () => updated.current || await updated.check(),
  reload = () => window.location.reload(),
  storage = typeof sessionStorage === 'undefined' ? null : sessionStorage,
  path = typeof location === 'undefined' ? '' : location.pathname,
  now = () => Date.now(),
  cooldownMs = RELOAD_COOLDOWN_MS,
} = {}) {
  let outdated = false
  try { outdated = Boolean(await check()) } catch { return false }
  if (!outdated) return false
  const ts = now()
  try {
    const raw = storage?.getItem(RELOAD_KEY)
    if (raw) {
      const prev = JSON.parse(raw)
      if (prev?.path === path && typeof prev.at === 'number' && ts - prev.at < cooldownMs) return false
    }
    storage?.setItem(RELOAD_KEY, JSON.stringify({ path, at: ts }))
  } catch { /* Private browsing or blocked storage still allows a one-shot reload check. */ }
  reload()
  return true
}

/**
 * Loads a dynamically imported Svelte component (`() => import('./Foo.svelte')`).
 * Returns the default export on success, `null` when a stale deployment triggered a page reload,
 * or rethrows the load error so callers can reset state and offer a retry.
 * Also retries any preloaded chunk stylesheets that failed on an earlier attempt, since Vite's
 * preload helper caches seen CSS URLs even after a failed fetch.
 */
export async function loadLazyComponent(loader, { onOutdated = reloadIfOutdated, doc } = {}) {
  try {
    const [mod] = await Promise.all([loader(), retryFailedStylesheets(doc)])
    return mod?.default ?? mod
  } catch (error) {
    collectFailedStylesheets(error, doc)
    if (await onOutdated()) return null
    throw error
  }
}
