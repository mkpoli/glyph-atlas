// What the error page says and draws: which case an error is, the address it may have meant, the
// status code as a grid of cells, and the crops dealt into the code's cells. It holds no interface
// strings, so tests import it bare.
import { runText } from './runs.js'

/** Each digit as five rows of three cells, a lit cell `1`. */
const DIGITS = {
  0: ['111', '101', '101', '101', '111'], 1: ['010', '110', '010', '010', '111'], 2: ['111', '001', '111', '100', '111'],
  3: ['111', '001', '111', '001', '111'], 4: ['101', '101', '111', '001', '001'], 5: ['111', '100', '111', '001', '111'],
  6: ['111', '100', '111', '101', '111'], 7: ['111', '001', '001', '001', '001'], 8: ['111', '101', '111', '101', '111'],
  9: ['111', '101', '111', '001', '111'],
}

/**
 * The status code as one grid: `columns` across five rows, a blank column between digits, and
 * `cells` in reading order, each `{ row, column, lit }`. Lit cells are numbered (`slot`) in the
 * order crops are dealt into them.
 */
export function codeCells(status) {
  const digits = String(status).replace(/\D/g, '').split('').filter(d => DIGITS[d])
  const columns = Math.max(0, digits.length * 4 - 1), cells = []
  let slot = 0
  for (let row = 0; row < 5; row++) digits.forEach((digit, i) => {
    for (let x = 0; x < 3; x++) {
      const lit = DIGITS[digit][row][x] === '1'
      cells.push({ row: row + 1, column: i * 4 + x + 1, lit, slot: lit ? slot++ : -1 })
    }
  })
  return { columns, cells, lit: slot }
}

const CHUNK_ERROR = /failed to fetch dynamically imported module|importing a module script failed|error loading dynamically imported module|chunkloaderror|unable to preload css|failed to load module script|expected a javascript(?:-or-wasm)? module script|strict mime type checking/i
const NETWORK_ERROR = /failed to fetch|networkerror|load failed|network connection/i
const CHUNK_RELOAD_KEY = 'atlas:chunk-reload'

/** Short correlation reference for server/client 5xx diagnostics (no PII or request data). */
export function makeErrorRef(prefix = 'e', random = null) {
  if (!random && typeof globalThis.crypto?.getRandomValues === 'function') {
    const bytes = new Uint8Array(4)
    globalThis.crypto.getRandomValues(bytes)
    return `${prefix}-${Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('')}`
  }
  const rng = random ?? Math.random
  return `${prefix}-${Math.floor(rng() * 0x100000000).toString(16).padStart(8, '0')}`
}

/** Plain message text from an unknown thrown value. */
export function errorMessage(error) {
  if (typeof error === 'string') return error
  if (error && typeof error === 'object' && typeof error.message === 'string') return error.message
  return ''
}

/** Whether a message describes a stale dynamic-import chunk or CSS preload failure across a deploy. */
export const isChunkLoadError = message => CHUNK_ERROR.test(message)

/** Whether a message describes a browser network or module-fetch failure. */
export const isNetworkError = message => NETWORK_ERROR.test(message) || CHUNK_ERROR.test(message)

/**
 * Reload once per `(build, url)` pair when recovering from deploy skew.
 * Keying by build version lets long-lived tabs recover across multiple deploys while still
 * preventing reload loops within a single build.
 */
export function tryRecoverOnce({ url = '', build = '', online = true, canRecover = true, storage = null, reload = null }) {
  if (!canRecover || !online || !url || !storage || !reload) return false
  const token = `${build}:${url}`
  let canReload = false
  try {
    if (storage.getItem(CHUNK_RELOAD_KEY) !== token) {
      storage.setItem(CHUNK_RELOAD_KEY, token)
      canReload = true
    }
  } catch {
    // Blocked storage cannot guard against reload loops; fall through to the error view.
  }
  if (canReload) reload(url)
  return canReload
}

/** What an error is, as the page tells it. */
export function errorCase({ status, code, message = '', routeId = '', online = true }) {
  if (!online) return 'offline'
  // Online, a file that did not arrive is a load that failed, which trying again usually mends.
  if (status >= 500 && isNetworkError(message)) return 'load'
  if (status === 503 && code === 'busy') return 'busy'
  if (status >= 500) return 'server'
  if (status === 404) {
    if (/\/crop\/\[id\]$/.test(routeId)) return 'crop'
    if (/\/(character|grapheme|chronology)\/\[code\]$/.test(routeId)) return 'character'
    if (/\/forms\/\[\[family\]\]$/.test(routeId)) return 'forms'
    return 'notFound'
  }
  return 'other'
}

/**
 * Client `handleError` policy: recover once per `(build, url)` on stale deploy chunks or a
 * known-outdated build when online, keep network/chunk messages so `errorCase` classifies them as
 * `load` (`offline` while the browser has no connection), and keep SvelteKit's safe default message
 * for unexpected runtime errors while attaching non-sensitive diagnostic fields (`ref`, `source`,
 * `reason`, `build`).
 */
export function handleClientError({
  error,
  url = '',
  message = 'Internal Error',
  build = '',
  outdated = false,
  online = true,
  canRecover = true,
  storage = null,
  reload = null,
  ref = makeErrorRef('c'),
}) {
  const raw = errorMessage(error)
  const chunk = isChunkLoadError(raw)
  const network = !chunk && isNetworkError(raw)
  const reason = chunk ? 'chunk' : outdated ? 'stale' : network ? 'network' : 'runtime'
  const meta = { ref, source: 'client', reason, ...(build ? { build } : {}) }
  if (chunk || outdated) {
    tryRecoverOnce({ url, build, online, canRecover, storage, reload })
  }
  if (chunk || network) return { message: raw, ...meta }
  return { message, ...meta }
}

/** Structured server error payload for Worker logs (no headers, cookies, or query strings). */
export function formatServerError({ error, event, status, ref = null, build = '' }) {
  return {
    status,
    ref,
    build: build || null,
    method: event?.request?.method ?? '',
    path: event?.url?.pathname ?? '',
    route: event?.route?.id ?? null,
    error: error instanceof Error ? { name: error.name, message: error.message, stack: error.stack } : String(error),
  }
}

/** Compact non-sensitive diagnostic stamp shown on 5xx error pages for user bug reports. */
export function formatErrorStamp({ status, error = null, build = '' }) {
  if (!(status >= 500)) return null
  const parts = [String(status)]
  const source = error?.source
  const reason = error?.reason
  if (source) parts.push(reason ? `${source}/${reason}` : source)
  const version = error?.build || build
  if (version) parts.push(`v${version}`)
  if (error?.ref) parts.push(error.ref)
  return parts.join(' · ')
}

const graphemes = new Intl.Segmenter('ja', { granularity: 'grapheme' })
const pointOf = char => [...char].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join('-')

/**
 * The page a missing address may have meant, from its last part (the path without its language):
 * a character (`字`, `U+5B57`) or the grapheme it names, a sequence of two to eight characters, or a crop id (`codh:…`).
 * `{ kind, path, text }`, or null. A path the router already took for that kind is not offered again.
 */
export function suggestion(path, kind = 'notFound') {
  const parts = path.split('/').filter(Boolean)
  let last = parts.at(-1) ?? ''
  try { last = decodeURIComponent(last) } catch { return null }
  last = last.trim()
  if (!last) return null
  const page = parts.at(-2) === 'grapheme' ? 'grapheme' : 'character'
  // A code point as a character's address writes it (`addresses.js` slug), in any case.
  if (/^u\+[0-9a-f]{4,6}(-u\+[0-9a-f]{4,6})*$/i.test(last)) {
    const point = last.toUpperCase(), values = point.split('-').map(p => parseInt(p.slice(2), 16))
    if (values.some(value => value > 0x10ffff)) return null
    return kind === 'character' && point === last ? null : { kind: 'character', path: `/${page}/` + point, text: String.fromCodePoint(...values) }
  }
  if (/^[^\s\x00-\x7f]+$/u.test(last) && [...graphemes.segment(last)].length === 1) return { kind: 'character', path: `/${page}/` + pointOf(last), text: last }
  if (runText(last)) return { kind: 'sequence', path: '/sequence/' + encodeURIComponent(last), text: last }
  if (kind !== 'crop' && /^[a-z][a-z0-9-]*:[^\s/]+$/i.test(last)) return { kind: 'crop', path: '/crop/' + encodeURIComponent(last), text: last }
  return null
}

/** How many of the most frequent pairs the crops are drawn from, and how many pairs are read. */
const PAIRS_FROM = 12, PAIRS_READ = 2

/**
 * Crops for the code's cells: two of the site's most frequent pairs, picked at random, and the first
 * page of each pair's occurrences. Both reads are ones Explore and a sequence page make, which the
 * Worker keeps at the edge per catalogue version, and a sequence page asks for the same first page,
 * so a reader here shares its copy. One try each, no waiting on a busy database: the page is whole
 * without them. `{ crops: [{ id, origin, image, label, … }], runs: [text] }`.
 */
export async function sampleCrops({ send = fetch, signal, random = Math.random } = {}) {
  const read = async path => {
    const response = await send(path, { signal, headers: { accept: 'application/json' } })
    if (!response.ok) throw new Error(`${path}: ${response.status}`)
    return response.json()
  }
  const pairs = ((await read('/atlas/ngrams/2')).items ?? []).slice(0, PAIRS_FROM).map(item => item.text)
  const runs = shuffle(pairs, random).slice(0, PAIRS_READ)
  const pages = await Promise.allSettled(runs.map(text => read('/atlas/runs?' + new URLSearchParams({ text, offset: '0' }))))
  const seen = new Set(), crops = []
  const kept = runs.filter((_, i) => pages[i].status === 'fulfilled')
  for (const result of pages) if (result.status === 'fulfilled') for (const occurrence of result.value.items ?? [])
    for (const crop of occurrence.crops ?? []) if (crop.image && !seen.has(crop.id)) { seen.add(crop.id); crops.push(crop) }
  return { crops: shuffle(crops, random), runs: kept }
}

/** A copy of `list` in random order. */
export function shuffle(list, random = Math.random) {
  const out = [...list]
  for (let i = out.length - 1; i > 0; i--) { const j = Math.floor(random() * (i + 1)); [out[i], out[j]] = [out[j], out[i]] }
  return out
}
