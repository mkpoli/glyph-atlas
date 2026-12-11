import { handleClientError } from '$lib/errorPage.js'

/**
 * Preserve browser network and chunk-load messages that SvelteKit otherwise collapses to
 * `"Internal Error"`, and do a one-shot hard reload on stale deploy chunks when online.
 */
export function handleError({ error, event, message }) {
  console.error(error)
  return handleClientError({
    error,
    url: event?.url?.href ?? '',
    message,
    online: typeof navigator === 'undefined' ? true : navigator.onLine,
    storage: typeof sessionStorage === 'undefined' ? null : sessionStorage,
    reload: typeof location === 'undefined' ? null : href => location.assign(href),
  })
}
