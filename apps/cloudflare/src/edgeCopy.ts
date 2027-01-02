// An answer's `cache-control` is for two readers: the edge cache and the browser. The edge writes the
// zone's Browser Cache TTL (four hours) over a shorter `max-age` on every copy it serves, so the value
// meant for the browser travels beside the copy in a header of its own and is put back on the way out.
// SvelteKit's Cloudflare adapter also stores every public answer under its address and serves it ahead
// of the site's own code; an answer whose copy is kept under a version must stay out of that store.

export const BROWSER_POLICY = 'x-browser-cache'

const STORED = /^(?!.*\b(?:private|no-store|no-cache)\b).*\bpublic\b/i

function withHeaders(response: Response, change: (headers: Headers) => void): Response {
  const headers = new Headers(response.headers)
  change(headers)
  return new Response(response.body, { status: response.status, statusText: response.statusText, headers })
}

const noted = (response: Response) => withHeaders(response, headers =>
  headers.set(BROWSER_POLICY, headers.get('cache-control') ?? ''))

/** The copy of an answer to put in the edge cache, carrying the browser's value with it. */
export const edgeCopy = (response: Response): Response => noted(response.clone())

/** An answer the adapter must not store; the browser is told `policy`. */
export const unstored = (response: Response, policy: string): Response => withHeaders(response, headers => {
  headers.set(BROWSER_POLICY, policy)
  headers.set('cache-control', 'no-store')
})

/** An answer as the site's adapter is to see it: a fresh public one may be stored with the browser's
 *  value beside it, and one already read from the edge is not stored a second time. */
export function toSite(response: Response): Response {
  if (response.headers.has(BROWSER_POLICY)) return withHeaders(response, headers => headers.set('cache-control', 'no-store'))
  const fresh = !response.headers.has('cf-cache-status') && STORED.test(response.headers.get('cache-control') ?? '')
  return fresh ? noted(response) : response
}

/** An answer as the browser gets it. */
export function toBrowser(response: Response): Response {
  const policy = response.headers.get(BROWSER_POLICY)
  if (policy === null) return response
  return withHeaders(response, headers => {
    headers.set('cache-control', policy)
    headers.delete(BROWSER_POLICY)
  })
}

/** A read by a browser that has just written goes past the adapter's copies. */
export function pastCopies(request: Request): Request {
  const headers = new Headers(request.headers)
  headers.set('cache-control', 'no-cache')
  return new Request(request, { headers })
}
