// Edge caching for anonymous SSR HTML pages in Cloudflare's `caches.default`.
// The collection (`/`) must stay out: its first rows follow the reader's `atlas.hideReviewed` cookie, which is no part of the key.
// Only public, deterministic, read-only localized pages are cached, keyed by build version,
// publication/catalogue version, theme, typeface, pathname (including locale), and search string.
// Browsers still receive `Cache-Control: private, no-cache` so signing in never shows a stale
// anonymous page from the browser cache.

export const HTML_EDGE_TTL_SECONDS = 21600
export const DYNAMIC_HTML_EDGE_TTL_SECONDS = 300

// Explicit allowlist of localized paths (after stripping `/<locale>`) whose SSR HTML depends only
// on the URL, theme, typeface, build version, and published catalogue state.
const PUBLIC_HTML_PATH = /^\/(books(\/[^/]+)?|pages\/[^/]+|crop\/[^/]+|character\/[^/]+|grapheme\/[^/]+|form\/[^/]+|forms(\/[^/]+)?|structure\/[^/]+|chronology\/[^/]+|sequence\/[^/]+|blog(\/[^/]+)?|roadmap|datasets|privacy|design|timeline|ranking|changelog)$/

// Routes whose data updates independently of `pubVersion` (R2 changelog, dynamic D1 roadmap,
// live contributor rankings, project timeline) use a shorter edge TTL so changes appear within minutes.
const DYNAMIC_HTML_PATH = /^\/(changelog|roadmap|ranking|timeline)$/

/** Edge cache TTL in seconds for an allowed stripped path. */
export function htmlEdgeTtlSeconds(strippedPath) {
  return DYNAMIC_HTML_PATH.test(strippedPath) ? DYNAMIC_HTML_EDGE_TTL_SECONDS : HTML_EDGE_TTL_SECONDS
}

/** Whether an incoming request is eligible for the anonymous SSR HTML edge cache. */
export function isCacheableHtmlRequest(request, strippedPath) {
  if (request.method !== 'GET') return false
  if (strippedPath.endsWith('/__data.json') || new URL(request.url).pathname.endsWith('/__data.json')) return false
  if (!PUBLIC_HTML_PATH.test(strippedPath)) return false
  if (request.headers.has('authorization')) return false
  const cookie = request.headers.get('cookie') ?? ''
  if (cookie.includes('better-auth.') || /(?:^|;\s*)atlas-wrote=/.test(cookie)) return false
  return true
}

/** Synthetic `caches.default` key isolating build, catalogue version, theme, typeface, font source, and URL. */
export function htmlCacheKey(url, { theme, typeface, fontSource = 'web', buildVersion, pubVersion }) {
  const prefix = `/__html_cache/${encodeURIComponent(buildVersion)}/${encodeURIComponent(pubVersion)}/${theme}/${typeface}/${fontSource}`
  return new Request(`${url.origin}${prefix}${url.pathname}${url.search}`, { method: 'GET' })
}

/** Whether a rendered SSR response is safe to store in the shared anonymous edge cache. */
export function isCacheableHtmlResponse(response) {
  if (response.status !== 200) return false
  if (response.headers.has('set-cookie')) return false
  const type = response.headers.get('content-type') ?? ''
  return type.toLowerCase().startsWith('text/html')
}

/** Clone a 200 HTML response with public edge TTL headers for `caches.default.put()`. */
export function toEdgeCachedResponse(response, ttl = HTML_EDGE_TTL_SECONDS) {
  const headers = new Headers(response.headers)
  headers.set('cache-control', `public, max-age=${ttl}`)
  headers.delete('set-cookie')
  return new Response(response.body, { status: response.status, statusText: response.statusText, headers })
}

/** Convert an edge cache HIT into a client response that stays `private, no-cache` in browsers. */
export function toClientHitResponse(cached) {
  const headers = new Headers(cached.headers)
  headers.set('cache-control', 'private, no-cache')
  headers.set('x-html-cache', 'HIT')
  return new Response(cached.body, { status: cached.status, statusText: cached.statusText, headers })
}
