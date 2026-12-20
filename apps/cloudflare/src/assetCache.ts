// A build's files are named by their content and served as immutable for a year. A file missing from
// the build a tab asks for is answered 404, and a browser would keep that 404 as long as any good
// file. Missing built files therefore never enter a cache, and each browser is asked once to drop the
// HTTP cache that may still hold a 404 for a file served again.

const IMMUTABLE_PREFIX = '/_app/immutable/'

/** The cookie marking a browser that has already dropped its cached files once. */
export const REPAIR_COOKIE = 'atlas.cache-repaired'
const REPAIR_SET_COOKIE = `${REPAIR_COOKIE}=1; Path=/; Max-Age=31536000; SameSite=Lax; Secure; HttpOnly`

function repaired(request: Request): boolean {
  const cookie = request.headers.get('cookie')
  return Boolean(cookie && cookie.split(';').some(part => part.trim() === `${REPAIR_COOKIE}=1`))
}

function withHeaders(response: Response, add: (headers: Headers) => void): Response {
  const headers = new Headers(response.headers)
  add(headers)
  return new Response(response.body, { status: response.status, statusText: response.statusText, headers })
}

/**
 * Keep a missing built file out of caches. On a page's first visit since this repair, also ask the
 * browser to drop its HTTP cache once. Responses that set a cookie of their own are left alone.
 */
export function repairAssetCache(request: Request, response: Response): Response {
  const { pathname } = new URL(request.url)
  if (pathname.startsWith(IMMUTABLE_PREFIX) && response.status >= 400) {
    return withHeaders(response, headers => headers.set('cache-control', 'no-store'))
  }
  if (request.method !== 'GET' && request.method !== 'HEAD') return response
  const type = response.headers.get('content-type') ?? ''
  if (response.status >= 400 || !type.toLowerCase().startsWith('text/html') || response.headers.has('set-cookie') || repaired(request)) {
    return response
  }
  return withHeaders(response, headers => {
    headers.set('clear-site-data', '"cache"')
    headers.set('set-cookie', REPAIR_SET_COOKIE)
  })
}
