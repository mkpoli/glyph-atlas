import { version as buildVersion } from '$app/environment'
import { navigating, updated } from '$app/state'
import { handleClientError, tryRecoverOnce } from '$lib/errorPage.js'

function safeSessionStorage() {
  try {
    return typeof globalThis.sessionStorage === 'undefined' ? null : globalThis.sessionStorage
  } catch {
    return null
  }
}

const fullReload = typeof location === 'undefined' ? null : href => location.assign(href)

// Vite fires `vite:preloadError` when a preloaded CSS or JS chunk 404s after a deploy. Only
// recover during an active navigation (never on speculative hover/tap preloads) and navigate to
// the intended destination rather than reloading the previous page.
if (typeof window !== 'undefined' && !window.__atlasPreloadGuard) {
  window.__atlasPreloadGuard = true
  window.addEventListener('vite:preloadError', event => {
    const target = navigating.to?.url.href ?? ''
    if (!target) return
    const recovered = tryRecoverOnce({
      url: target,
      build: buildVersion,
      online: navigator.onLine,
      canRecover: true,
      storage: safeSessionStorage(),
      reload: fullReload,
    })
    if (recovered) event.preventDefault()
  })
}

/**
 * Preserve browser network and chunk-load messages that SvelteKit otherwise collapses to
 * `"Internal Error"`, do a one-shot hard reload per `(build, url)` on stale deploy chunks or an
 * outdated client build, and attach a short diagnostic ref for 5xx bug reports.
 */
export function handleError({ error, event, message }) {
  const url = event?.url?.href ?? ''
  const currentHref = typeof location === 'undefined' ? '' : location.href
  const canRecover = Boolean(url) && (navigating.to?.url.href === url || url === currentHref)
  const online = typeof navigator === 'undefined' ? true : navigator.onLine
  const storage = safeSessionStorage()
  const result = handleClientError({
    error,
    url,
    message,
    build: buildVersion,
    outdated: updated.current,
    online,
    canRecover,
    storage,
    reload: fullReload,
  })
  console.error('[client]', { ref: result.ref, reason: result.reason, build: buildVersion, path: event?.url?.pathname ?? '' }, error)
  // If the 5-minute version poll has not run yet, check immediately so deploy skew that surfaces
  // as a non-chunk error (such as a mismatched `__data.json` shape) still auto-recovers once,
  // provided the user has not already navigated away to another page.
  if (canRecover && online && result.reason !== 'chunk' && !updated.current) {
    updated.check().then(stale => {
      const stillOnTarget = navigating.to?.url.href === url || (typeof location !== 'undefined' && location.href === url)
      if (stale && stillOnTarget) {
        tryRecoverOnce({ url, build: buildVersion, online: navigator.onLine, canRecover: true, storage, reload: fullReload })
      }
    }).catch(() => {})
  }
  return result
}
