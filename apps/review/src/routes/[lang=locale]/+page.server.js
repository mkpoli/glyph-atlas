import { redirect } from '@sveltejs/kit'
import { catalogue, request, shuffleSeed, unknownListing } from '$lib/client.js'
import { LISTING_ORDERS, characterAddress, collectionAddress, graphemeAddress } from '$lib/addresses.js'
import { keyText } from '$lib/codePoints.js'
import { localize } from '$lib/i18n.svelte.js'
import { hasCharacterPage, pointOf } from '$lib/issues.js'
import { KEPT, frequent } from '$lib/frequentRuns.js'
import { styleGroupsOf, styleParam, styleWholeGroups } from '$lib/style.js'

const GROUPS = ['all', 'kana', 'kanji', 'hangul', 'gugyeol', 'tangut', 'seal']
/** How long the homepage waits on one of its own reads before the view loads it itself. */
const READ_TIMEOUT = 15000

// The collection as its view first shows it: the progress line, the most frequent pairs above it, and,
// for a search, a grapheme or a work, one shuffle of the rows they select. Unnarrowed, the rows and the
// corpus sample behind them are a shuffle of the whole collection, whose crops lie on dozens of pages
// each read whole, so the page does not wait for them: the view deals them with the seed rendered here
// once it shows, with placeholders until they come. The rows are the crops this atlas itself collected
// and read, and they lead, because a corpus record's label is the source's own transcription and is
// mostly right already. A collection that cannot answer leaves the view to load and report it itself,
// with the same filters.
export async function load({ fetch, params, url }) {
  const q = url.searchParams.get('q')?.trim() ?? '', grapheme = url.searchParams.get('grapheme') ?? '', work = url.searchParams.get('work') ?? ''
  const group = GROUPS.includes(url.searchParams.get('group')) ? url.searchParams.get('group') : 'all'
  const style = styleParam(url.searchParams.get('style') ?? '')
  const rawOrder = url.searchParams.get('order')
  const order = rawOrder === 'random' ? 'random'
    : LISTING_ORDERS.includes(rawOrder) && (rawOrder !== 'page' || Boolean(work)) ? rawOrder
    : (work && !rawOrder ? 'page' : '')
  const flagged = url.searchParams.get('flagged') === '1'
  const reported = url.searchParams.get('reported') === 'show' ? 'show' : 'hide'
  const unknown = flagged ? '' : (['grapheme', 'structure', 'form'].includes(url.searchParams.get('unknown') ?? '') ? url.searchParams.get('unknown') : '')
  const display = { reviewed: url.searchParams.get('reviewed') ?? '', withheld: url.searchParams.get('withheld') ?? '', layout: url.searchParams.get('layout') ?? '', ink: url.searchParams.get('ink') ?? '' }
  const withheldShown = display.withheld === 'show'
  const listedState = flagged ? 'attention' : display.reviewed === 'hide' ? 'open' : 'all'
  // One character opens its grapheme by default; an explicit `U+XXXX` code point opens that form.
  // Under a work a search stays in the collection listing, narrowed to that work.
  const explicitCode = keyText(q)
  const written = explicitCode ?? q
  const point = !work && !flagged && !unknown && hasCharacterPage(written) ? pointOf(written) : null
  if (point) {
    const target = explicitCode
      ? characterAddress(point, { style, ...display })
      : graphemeAddress(point, written, { style, ...display })
    redirect(307, localize(target, params.lang))
  }
  // The collection is listed by style group, so its address names whole groups (`regular` reads as every formal style).
  const listed = styleWholeGroups(style)
  const seed = shuffleSeed()
  const sampled = !flagged && !q && !grapheme && !work && !unknown, bare = sampled && group === 'all' && !listed
  const [result, collection, runs, groupStats] = await Promise.all([
    // The rows are on the path to the first byte, so a collection that stalls must not hold the page
    // open: the view loads and reports them itself, with the same filters.
    // An address that hides the reviewed crops lists those still to review alone, and says so beside its rows.
    unknown ? unknownListing({ layer: unknown, document: work, q: written, grapheme, group, style: styleGroupsOf(listed) || null, state: listedState, withheld: withheldShown ? 'show' : null, limit: 60 }, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) })
      .then(found => found && { ...found, listed_state: listedState }).catch(() => null)
    : sampled ? null : catalogue({ q: written, grapheme, document: work, group, style: styleGroupsOf(listed) || null, state: listedState, reported: flagged ? reported : null, withheld: flagged || withheldShown ? 'show' : null, seed, order: !flagged && order && order !== 'random' && (order === 'page' ? Boolean(work) : !grapheme) ? order : null, limit: 60 }, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) })
      .then(found => found && { ...found, listed_state: listedState }).catch(() => null),
    request('/atlas/collection/status', undefined, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) }).catch(() => null),
    // The most frequent pairs, shown above the collection; the view reads them itself if they do not come.
    bare ? frequent('pair', { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) }).then(items => items.slice(0, KEPT)).catch(() => null) : null,
    request('/atlas/groups/stats', undefined, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) }).catch(() => null),
  ])
  // A key of a grapheme's member leads to the grapheme, which the listing names.
  const named = grapheme && result?.head
  if (named && named !== grapheme) {
    const [path, query] = collectionAddress({ q: written, grapheme: named, work, group, style: listed, order, unknown, flagged: flagged ? '1' : '', reported: flagged && reported === 'show' ? 'show' : '', ...display }).split('?')
    redirect(307, localize(path, params.lang) + (query ? '?' + query : ''))
  }
  return { explore: { seed, order, q: written, grapheme, work, group, style: listed, unknown, flagged, withheldShown, collection, result, runs, groupStats } }
}
