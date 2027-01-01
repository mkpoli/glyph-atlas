import { env } from '$env/dynamic/private'
import { version as buildVersion } from '$app/environment'
import { PASS_HEADER } from '../../cloudflare/src/rateLimit.ts'
import { canonicalRedirectPath } from '../../cloudflare/src/urlSlug.ts'
import { LOCALES, LOCALE_COOKIE, isLocale, loadLocale, localize, negotiate } from '$lib/i18n.svelte.js'
import { THEME_COOKIE, colorScheme, isTheme, themeColorMedia } from '$lib/theme.js'
import { TYPEFACE_COOKIE, isTypeface } from '$lib/typeface.js'
import { FONT_SOURCE_COOKIE, isFontSource, noscriptTypefaceSheet, typefaceSheetAttrs } from '$lib/fontSource.js'
import { htmlCacheKey, htmlEdgeTtlSeconds, isCacheableHtmlRequest, isCacheableHtmlResponse, toClientHitResponse, toEdgeCachedResponse } from '$lib/htmlCache.js'
import { formatServerError, makeErrorRef } from '$lib/errorPage.js'
import sealFontSheet from './seal-font.css?url'
import tangutFontSheet from './tangut-font.css?url'

/** Headers that describe one connection, not the request, and are not passed on. */
const HOP = ['connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailer', 'transfer-encoding', 'upgrade']

/** The paths the API owns; every other path is a page. Accounts (`/api`) are always the Worker's. */
const API = /^\/(api|atlas|layers|images|reviews)(\/|$)|^\/health$/

/**
 * Answer an API path. `ATLAS_REVIEW_API` names the local review service, which owns the journal and
 * the page photos; without it the request goes to the Worker's own API over its D1 and R2 bindings.
 * Pages fetch through here during server rendering too, so neither backend is ever called over the
 * network from the page server itself on Cloudflare.
 */
async function api(event) {
  const upstream = env.ATLAS_REVIEW_API
  const bridge = globalThis.__GLYPH_ATLAS_API__
  if (!upstream || event.url.pathname.startsWith('/api/')) {
    if (!bridge?.worker) return Response.json({ detail: 'The API worker is not attached.' }, { status: 503 })
    return bridge.worker.fetch(event.request, event.platform.env, event.platform.ctx)
  }
  const headers = new Headers(event.request.headers)
  // The page server's fetch asks for an encoding it can decode; passing the browser's own list on can
  // bring back one it cannot (zstd), whose bytes would then reach the browser labelled as plain.
  for (const name of ['host', 'accept-encoding', ...HOP]) headers.delete(name)
  // The deployed site counts requests by address; a page server that holds its pass goes uncounted.
  if (env.RATE_LIMIT_PASS) headers.set(PASS_HEADER, env.RATE_LIMIT_PASS)
  let body = ['GET', 'HEAD'].includes(event.request.method) ? undefined : event.request.body
  // The local service names a write's reviewer in its body; here that is the signed-in user.
  if (body && bridge?.viewer && headers.get('content-type')?.startsWith('application/json')) {
    const user = await bridge.viewer(event.platform.env, event.request).catch(() => null)
    if (user) { body = JSON.stringify({ ...await event.request.json(), client_id: user.id }); headers.delete('content-length') }
  }
  let response
  try {
    response = await fetch(new URL(event.url.pathname + event.url.search, upstream), {
      method: event.request.method, headers, body, duplex: 'half', redirect: 'manual',
    })
  } catch {
    return Response.json({ detail: 'The review service did not answer.' }, { status: 502 })
  }
  // The body arrives decoded, so the encoding and length it was sent with no longer describe it.
  const out = new Headers(response.headers)
  for (const name of ['content-encoding', 'content-length', ...HOP]) out.delete(name)
  return new Response(response.body, { status: response.status, statusText: response.statusText, headers: out })
}

/** The files served beside the pages, which have no language. */
const UNLOCALIZED = /^\/(robots\.txt|\.well-known\/matrix\/(server|client)|sitemap\.xml|sitemaps\/pages\/[^/]+\.xml|sitemaps\/characters\/[^/]+\/[1-9]\d*\.xml)$/

/** The language a reader wants: the one they chose, else the first their browser asks for that exists. */
function preferred(event) {
  const chosen = event.cookies.get(LOCALE_COOKIE)
  if (chosen && isLocale(chosen)) return chosen
  const wanted = (event.request.headers.get('accept-language') ?? '').split(',')
    .map(part => { const [tag, ...rest] = part.trim().split(';'); const q = rest.find(p => p.trim().startsWith('q='))
      return { tag, q: q ? Number(q.trim().slice(2)) : 1 } })
    .filter(entry => entry.tag && entry.tag !== '*' && entry.q > 0)
    .sort((a, b) => b.q - a.q)
    .map(entry => entry.tag)
  return negotiate(wanted)
}

/** A first path segment shaped like a language tag: fr, pt-BR, zh-TW, ja-x-classical. */
const LANGUAGE_TAG = /^[a-z]{2,3}(-[a-z0-9]{1,8})*$/i

// Every page: another site may not frame it under its own buttons, a response is read as the type it is
// sent as, the browser keeps to HTTPS, and a link out names this site without the page's address.
const PAGE_HEADERS = [
  ['content-security-policy', "frame-ancestors 'self'"], ['x-frame-options', 'SAMEORIGIN'], ['x-content-type-options', 'nosniff'],
  ['strict-transport-security', 'max-age=31536000'], ['referrer-policy', 'strict-origin-when-cross-origin'],
]

// The book cutter runs its models on several threads, which a browser allows an isolated page only. No other page is
// isolated: there, a sign-in window or a picture from another site could stop working.
const ISOLATED = /^\/cutter\/?$/
const ISOLATION_HEADERS = [['cross-origin-opener-policy', 'same-origin'], ['cross-origin-embedder-policy', 'credentialless']]

const moved = (status, location) => new Response(null, { status, headers: { location, vary: 'Accept-Language, Cookie' } })

/** Ensure every 5xx response disables caching and carries a correlation reference header. */
function finalizeServerError(response, event) {
  if (response.status < 500) return response
  const ref = event?.locals?.errorRef || event?.request?.headers?.get('cf-ray') || makeErrorRef('s')
  const headers = new Headers(response.headers)
  headers.set('cache-control', 'no-store')
  if (!headers.has('x-error-ref')) headers.set('x-error-ref', ref)
  return new Response(response.body, { status: response.status, statusText: response.statusText, headers })
}

export async function handle({ event, resolve }) {
  const { pathname, search } = event.url
  if (API.test(pathname)) return finalizeServerError(await api(event), event)
  if (UNLOCALIZED.test(pathname)) return finalizeServerError(await resolve(event), event)
  const [, first, ...rest] = pathname.split('/')
  if (isLocale(first)) {
    event.locals.locale = first
    await loadLocale(first)
    const theme = isTheme(event.cookies.get(THEME_COOKIE)) ? event.cookies.get(THEME_COOKIE) : 'system'
    const typeface = isTypeface(event.cookies.get(TYPEFACE_COOKIE)) ? event.cookies.get(TYPEFACE_COOKIE) : 'sans'
    const fontSource = isFontSource(event.cookies.get(FONT_SOURCE_COOKIE)) ? event.cookies.get(FONT_SOURCE_COOKIE) : 'web'
    const strippedPath = '/' + rest.join('/')
    if (!event.isDataRequest) {
      const redirected = canonicalRedirectPath(strippedPath)
      if (redirected) return new Response(null, { status: 301, headers: { location: localize(redirected, first) + search, 'cache-control': 'public, max-age=86400' } })
    }
    const bridge = globalThis.__GLYPH_ATLAS_API__
    const htmlVersion = bridge?.publicationVersion ?? bridge?.catalogueVersion
    const edgeCache = typeof caches !== 'undefined' && !env.ATLAS_REVIEW_API && !event.isDataRequest && !event.isSubRequest && event.platform?.env && event.platform?.ctx && htmlVersion && isCacheableHtmlRequest(event.request, strippedPath)
      ? caches.default
      : null
    let cacheKey = null
    if (edgeCache) {
      const pubVersion = await htmlVersion(event.platform.env).catch(() => null)
      if (pubVersion) {
        cacheKey = htmlCacheKey(event.url, { theme, typeface, fontSource, buildVersion, pubVersion })
        const hit = await edgeCache.match(cacheKey).catch(() => null)
        if (hit) return toClientHitResponse(hit)
      }
    }
    const response = await resolve(event, { transformPageChunk: ({ html }) => html.replace('%lang%', first).replace('%theme%', theme)
      .replace('%typeface%', typeface).replace('%font-source%', fontSource)
      .replace('%typeface-sheet-attrs%', typefaceSheetAttrs(typeface, fontSource))
      .replace('%noscript-typeface-sheet%', noscriptTypefaceSheet(typeface, fontSource))
      .replaceAll('%seal-font-sheet%', sealFontSheet).replaceAll('%tangut-font-sheet%', tangutFontSheet)
      .replace('%color-scheme%', colorScheme(theme))
      .replace('%theme-color-light%', themeColorMedia(theme, 'light')).replace('%theme-color-dark%', themeColorMedia(theme, 'dark')) })
    // Never let browsers or proxies store 5xx error pages; normal pages carry auth state so stay private.
    if (response.status >= 500) {
      for (const [name, value] of PAGE_HEADERS) if (!response.headers.has(name)) response.headers.set(name, value)
      return finalizeServerError(response, event)
    }
    if (!response.headers.has('cache-control')) response.headers.set('cache-control', 'private, no-cache')
    if (ISOLATED.test(strippedPath)) for (const [name, value] of ISOLATION_HEADERS) response.headers.set(name, value)
    for (const [name, value] of PAGE_HEADERS) if (!response.headers.has(name)) response.headers.set(name, value)
    if (edgeCache && cacheKey && isCacheableHtmlResponse(response)) {
      event.platform.ctx.waitUntil(edgeCache.put(cacheKey, toEdgeCachedResponse(response.clone(), htmlEdgeTtlSeconds(strippedPath))).catch(() => {}))
      response.headers.set('x-html-cache', 'MISS')
    }
    return response
  }
  // Every other address is sent to a language's address: a site language written in other case to that
  // language, and an unknown language or an unprefixed address to the page in the reader's language.
  // Leading slashes are collapsed so the target stays on this site (`//example.com` would leave it).
  const known = LANGUAGE_TAG.test(first) && LOCALES.find(locale => locale.tag.toLowerCase() === first.toLowerCase())
  const page = '/' + (LANGUAGE_TAG.test(first) ? rest : [first, ...rest]).join('/').replace(/^[/\\]+/, '')
  const canonical = canonicalRedirectPath(page) ?? page
  return moved(302, localize(canonical, known ? known.tag : preferred(event)) + search)
}

export function handleError({ error, event, status, message }) {
  const ref = event?.request?.headers?.get('cf-ray') || makeErrorRef('s')
  if (event?.locals) event.locals.errorRef = ref
  console.error('[ssr]', JSON.stringify(formatServerError({ error, event, status, ref, build: buildVersion })))
  return { message, ref, source: 'server', build: buildVersion }
}
