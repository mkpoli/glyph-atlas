import { navigating } from '$app/state'
import { handleClientError } from '$lib/errorPage.js'

function safeSessionStorage() {
  try {
    return typeof globalThis.sessionStorage === 'undefined' ? null : globalThis.sessionStorage
  } catch {
    return null
  }
}

/**
 * Preserve browser network and chunk-load messages that SvelteKit otherwise collapses to
 * `"Internal Error"`, and do a one-shot hard reload on stale deploy chunks during real navigation.
 */
export function handleError({ error, event, message }) {
  console.error(error)
  const url = event?.url?.href ?? ''
  const currentHref = typeof location === 'undefined' ? '' : location.href
  const canRecover = Boolean(url) && (navigating.to?.url.href === url || url === currentHref)
  return handleClientError({
    error,
    url,
    message,
    online: typeof navigator === 'undefined' ? true : navigator.onLine,
    canRecover,
    storage: safeSessionStorage(),
    reload: typeof location === 'undefined' ? null : href => location.assign(href),
  })
}
