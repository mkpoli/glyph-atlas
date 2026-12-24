import { noteWrite } from './keptViews.js'
import { t } from './i18n.svelte.js'
import { isBusy, isPaused, isReload, retryAfter, waitOut } from './busy.svelte.js'
import { anyKept, deliver, keep, keepable, offline, useSender } from './outbox.svelte.js'

// Whoever keeps records read ahead hears of every write, which may have changed any of them.
const writeListeners = new Set()
export const afterWrite = listener => { writeListeners.add(listener); return () => writeListeners.delete(listener) }

// `options.fetch` is the fetch a page's load function was given, which answers API paths on the
// server as well as in the browser. `wait: false` reports a busy database at once, for a read made
// ahead of the reader.
export async function request(path, body, { fetch: send = fetch, wait = true, ...options } = {}) {
  if (body !== undefined) {
    if (typeof window === 'undefined') return settle(await posted(path, body, send, options))
    // Views kept for Back (`keptViews.js`) are dropped when a write leaves and again when it is answered,
    // so a view kept while it was on its way, or kept in the outbox, is not shown either.
    noteWrite()
    try { return await save(path, body, send, options) } finally { noteWrite() }
  }
  const answer = async () => {
    let response = await send(path, options)
    // An old crop address answers with the crop's public one. A browser follows it; the page server's
    // fetch hands the redirect back, so it is followed here, once: the Worker names the final address.
    const location = [301, 302, 307, 308].includes(response.status) ? response.headers.get('location') : null
    if (location) { const to = new URL(location, 'https://glyphatlas.org'); response = await send(to.pathname + to.search, options) }
    // An answer that is not the API's own (a redirect again, a page) is an error without a body to read.
    const value = response.ok ? await response.json() : await response.json().catch(() => ({}))
    return { response, value }
  }
  let answered = await answer()
  // A read the database is too busy for is asked again in the browser, and the page keeps what it
  // shows meanwhile. A page rendered on the server does not wait: its view reads again itself.
  if (wait && typeof window !== 'undefined' && isBusy(answered.response, answered.value)) answered = await waitOut(answer, answered, options.signal)
  return settle(answered)
}

/** The value of an answer, or the error a view shows for it. */
function settle({ response, value }) {
  if (response.ok) return value
  // FastAPI reports a validation failure as a list of problems; show their messages.
  const listed = Array.isArray(value.detail) ? value.detail.map(problem => problem.msg).filter(Boolean).join('; ') : ''
  const paused = isPaused(response, value)
  const error = new Error(isBusy(response, value) ? t('client.busy') : paused ? t('client.paused') : isReload(response, value) ? t('client.reload') : value.code === 'ids-broad' ? t('form.ids.broad') : typeof value.detail === 'string' ? value.detail : listed ? listed
    : response.status === 409 ? t('client.changed') : t('client.saveFailed'))
  error.code = paused ? 'paused' : value.code
  error.status = response.status
  // A batch the site refused names the crops it refused.
  if (Array.isArray(value.targets)) error.targets = value.targets
  throw error
}

async function posted(path, body, send, options) {
  const response = await send(path, { ...options, method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) })
  return { response, value: await response.json() }
}

/**
 * One write, made by the signed-in user: a browser without a session starts an anonymous one first,
 * and one whose session has lapsed starts another and sends the write again.
 */
async function write(path, body, { send = fetch, options = {} } = {}) {
  const { ensureSignedIn, sessionStarted } = await import('./session.svelte.js')
  await sessionStarted()
  const post = () => posted(path, body, send, options)
  let me = await ensureSignedIn()
  let answered = await post()
  for (const listener of writeListeners) listener()
  if (answered.response.status === 401) { me = await ensureSignedIn({ again: true }); answered = await post() }
  return { ...answered, user: me ?? null }
}

/**
 * A kept save, sent as the reader it was made by. One made by an account waits until that account is
 * signed in again, and the outbox never starts a session to send it: only a save made anonymously
 * may go out under a new anonymous session, as a direct write would after one lapses.
 */
async function resend(entry) {
  const { ensureSignedIn, sessionStarted, signedInUser } = await import('./session.svelte.js')
  await sessionStarted()
  const me = signedInUser()
  if (!mine(entry, me)) return { skip: true }
  if (!me) { try { await ensureSignedIn() } catch (error) { return later(error) } }
  let answered = await posted(entry.path, entry.body, fetch, {})
  for (const listener of writeListeners) listener()
  if (answered.response.status === 401) {
    // An account whose session ended is asked to sign in again; the save waits for it.
    if (!entry.anonymous) { try { await ensureSignedIn({ again: true }) } catch { /* The sign-in form is open. */ } return { wait: true } }
    try { await ensureSignedIn({ again: true }) } catch (error) { return later(error) }
    answered = await posted(entry.path, entry.body, fetch, {})
  }
  return answered
}
/** A kept save waits; a sign-in refused while writes are paused is not asked again before its `Retry-After`. */
const later = error => error?.code === 'paused' ? { wait: true, paused: true, retryAfter: error.retryAfter } : { wait: true, retryAfter: 0 }
/** Whether the reader signed in now (or nobody yet) may send a kept save. */
function mine(entry, me) {
  if (!entry.user) return true
  if (!me) return entry.anonymous
  return me.id === entry.user || (entry.anonymous && me.anonymous)
}
/** What a caller hears of a save kept while writes are paused: it is not lost, and goes once they resume. */
const kept = () => Object.assign(new Error(t('client.pausedKept')), { code: 'paused', status: 503, kept: true })
useSender({ send: resend, settle, mine: entry => mine(entry, currentUser()), known: () => readerKnown(), kept })
let currentUser = () => null, readerKnown = () => false
if (typeof window !== 'undefined') import('./session.svelte.js').then(session => { currentUser = session.signedInUser; readerKnown = session.readerKnown }).catch(() => {})

// A save the site cannot take yet (the database is busy, the browser is offline, writes are paused,
// the address has asked too often) is kept on this device and sent in order when it can be; a save made while others wait joins the
// end of the line, so none overtakes one made before it. A save that names no submission is never
// kept: sending it twice could record it twice. One kept while writes are paused throws `kept()` at
// once, since the pause may outlast the page.
async function save(path, body, send, options) {
  const canKeep = keepable(path, body)
  if (canKeep && await anyKept()) return deliver(path, body, await reader())
  let answered
  try { answered = await write(path, body, { send, options }) }
  catch (error) {
    if (canKeep && offline(error)) return deliver(path, body, await reader(), 0)
    // Nobody was signed in, and the site refused to start a session for an address that asks too often.
    if (canKeep && error?.status === 429) return deliver(path, body, null, error.retryAfter ?? 0)
    // Nobody was signed in, and starting a session is a write too.
    if (canKeep && error?.code === 'paused') { await keep(path, body, null, error.retryAfter); throw kept() }
    throw error
  }
  // A busy database, or an address that asks too often (429): the save is kept and sent after the wait the site names.
  if (canKeep && (isBusy(answered.response, answered.value) || answered.response.status === 429)) return deliver(path, body, answered.user, retryAfter(answered.response))
  if (canKeep && isPaused(answered.response, answered.value)) { await keep(path, body, answered.user, retryAfter(answered.response)); throw kept() }
  return settle(answered)
}
/** Who a save is made by, once the page knows; signing in anonymously if nobody is, as a write does. */
async function reader() {
  try {
    const { ensureSignedIn, sessionStarted } = await import('./session.svelte.js')
    await sessionStarted()
    return await ensureSignedIn()
  } catch { return null }
}
// `purpose` says what the collection is being read for: `browse` is the gallery and keeps every
// record, including the ones a review round withholds; `review` asks for the records a round may
// put in front of a reviewer. It is sent on every call rather than defaulted by the server, so a
// caller that wants round items says so.
export const catalogue = ({ purpose = 'browse', ...params } = {}, options = {}) =>
  request('/atlas?' + new URLSearchParams(Object.entries({ purpose, ...params }).filter(([, v]) => v !== '' && v != null)), undefined, options)
/** A page of crops in one unknown layer, shaped as a catalogue listing. */
export const unknownListing = ({ layer, ...params } = {}, options = {}) =>
  request('/atlas/unknown?' + new URLSearchParams(Object.entries({ layer, ...params }).filter(([, v]) => v !== '' && v != null)), undefined, options)
/** A page of crops matching composable grapheme/structure/form layer filters (`g`, `st`, `fm`). */
export const layerFilterListing = (params = {}, options = {}) =>
  request('/atlas/filter?' + new URLSearchParams(Object.entries(params ?? {}).filter(([, v]) => v !== '' && v != null)), undefined, options)
/** How many crops each unknown layer holds: `{ grapheme, structure, form }`. */
export const unknownCounts = (params = {}, options = {}) => {
  const qs = new URLSearchParams(Object.entries(params ?? {}).filter(([, v]) => v !== '' && v != null))
  return request('/atlas/unknown/counts' + (qs.size ? '?' + qs : ''), undefined, options)
}
/** Every crop the site holds, by character and grapheme: `[label, grapheme, collected, corpus]`, the label '' for crops with no character. */
export const graphemeCounts = async options => (await request('/atlas/graphemes/counts', undefined, options)).items
export const character = (id, options) => request('/atlas/characters/' + encodeURIComponent(id), undefined, options)
/** Take a checked crop back to unreviewed, its data kept. Answers the crop as it now stands. */
export const reopenCrop = item => request('/atlas/characters/' + encodeURIComponent(item.id) + '/reopen', { id: crypto.randomUUID(), revision: item.revision })
export const mergeCrops = (body, options) => request('/atlas/merges', body, options)
export const undoMerge = (id, options) => request('/atlas/merges/' + encodeURIComponent(id) + '/undo', {}, options)
/** A crop's neighbours on its line, four either side in reading order or as many as `reach`: `{ items: [{ id, offset, label, image, revision, image_sha256, crop_version, box, state }] }`, empty when it has none. */
export const line = (id, { reach = null, ...options } = {}) => request('/atlas/characters/' + encodeURIComponent(id) + '/line' + (reach ? '?reach=' + reach : ''), undefined, options)
// A crop's look-alikes are read once by the similar-crops section and the suggestions together; a
// write may relabel any of them, so it empties the cache.
const similarAsked = new Map()
afterWrite(() => similarAsked.clear())
export function similar(id) {
  if (!similarAsked.has(id)) {
    const asked = request('/atlas/characters/' + encodeURIComponent(id) + '/similar')
    asked.catch(() => { if (similarAsked.get(id) === asked) similarAsked.delete(id) })
    similarAsked.set(id, asked)
    if (similarAsked.size > 50) similarAsked.delete(similarAsked.keys().next().value)
  }
  return similarAsked.get(id)
}
export const history = (params = {}, options = {}) =>
  request('/atlas/history?' + new URLSearchParams(Object.entries(params).filter(([, v]) => v !== '' && v != null)), undefined, options)
import { cropPixels } from './cropPixels.js'
export { cropPixels }
export const randomSeed = () => Math.floor(Math.random() * 2147483647)
/** How many shuffles the collection is dealt in. A listing someone was dealt before is kept at the edge
 *  and answered without reading its crops again, so the seeds are few, spread over the whole range by a
 *  multiplier, as the shuffle starts where the seed falls in it. */
const SHUFFLES = 32
export const HOME_FIRST_LIMIT = 24
export const HOME_SAMPLE_LIMIT = 36
export const shuffleSeed = () => Math.floor(Math.random() * SHUFFLES) * 2654435761 % 2147483647
export { formatNumber as number } from './i18n.svelte.js'
export function stored(key, fallback) {
  try { return JSON.parse(localStorage.getItem(key)) ?? fallback } catch { return fallback }
}
export function remember(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* Server records remain available. */ }
}
export function forget(key) {
  try { localStorage.removeItem(key) } catch { /* Nothing was stored. */ }
}
/** Hand the reader `blob` as a file called `name`. */
export function saveFile(blob, name) {
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url; link.download = name; link.style.display = 'none'
  document.body.append(link)
  link.click()
  link.remove()
  setTimeout(() => URL.revokeObjectURL(url), 60_000)
}
export function download(value, name) {
  saveFile(new Blob([JSON.stringify(value, null, 2) + '\n'], { type: 'application/json' }), name)
}

const suggestionCache = new Map()
export function suggestionsFor(item, source = 'visual') {
  const pixels = cropPixels(item, { withImage: true })
  const key = source + ':' + item.id + ':' + item.revision + ':' + Object.values(pixels)[0]
  if (!suggestionCache.has(key)) {
    if (suggestionCache.size > 256) suggestionCache.delete(suggestionCache.keys().next().value)
    const query = new URLSearchParams({ revision: item.revision, ...pixels })
    const suffix = source === 'context' ? '/context' : ''
    const promise = request('/atlas/characters/' + encodeURIComponent(item.id) + '/suggestions' + suffix + '?' + query,
      undefined, { signal: AbortSignal.timeout(source === 'context' ? 8000 : 30000) })
      .catch(() => ({ status: 'unavailable', candidates: [] }))
      .then(result => {
        // Context changes with neighboring edits. Share in-flight calls only; failures can retry.
        if (source === 'context' || result.status !== 'ready') {
          if (suggestionCache.get(key) === promise) suggestionCache.delete(key)
        }
        return result
      })
    suggestionCache.set(key, promise)
  }
  return suggestionCache.get(key)
}

let inlineContext = true
const inflightContext = new Map()
/** Read visual and context suggestions in one Worker round-trip; falls back to concurrent `/suggestions/context` when an upstream omits `.context`. */
export function suggestionsBoth(item) {
  if (!inlineContext) return { visual: suggestionsFor(item), context: suggestionsFor(item, 'context') }
  const pixels = cropPixels(item, { withImage: true })
  const baseKey = item.id + ':' + item.revision + ':' + Object.values(pixels)[0]
  const visualKey = 'visual:' + baseKey
  const cachedVisual = suggestionCache.get(visualKey)
  if (cachedVisual) {
    return { visual: cachedVisual, context: inflightContext.get(baseKey) ?? suggestionsFor(item, 'context') }
  }
  const query = new URLSearchParams({ revision: item.revision, ...pixels, include: 'context' })
  const combined = request('/atlas/characters/' + encodeURIComponent(item.id) + '/suggestions?' + query,
    undefined, { signal: AbortSignal.timeout(30000) })
    .catch(() => ({ status: 'unavailable', candidates: [] }))
  const visual = combined.then(result => {
    const { context: _ctx, ...rest } = result ?? {}
    if (rest.status !== 'ready' && suggestionCache.get(visualKey) === visual) suggestionCache.delete(visualKey)
    return rest
  })
  if (suggestionCache.size > 256) suggestionCache.delete(suggestionCache.keys().next().value)
  suggestionCache.set(visualKey, visual)
  const context = combined.then(result => {
    if (result?.context !== undefined) return result.context
    inlineContext = false
    return suggestionsFor(item, 'context')
  }).finally(() => { if (inflightContext.get(baseKey) === context) inflightContext.delete(baseKey) })
  inflightContext.set(baseKey, context)
  return { visual, context }
}
