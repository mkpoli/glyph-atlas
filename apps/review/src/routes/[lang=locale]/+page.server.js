import { redirect } from '@sveltejs/kit'
import { catalogue, layerFilterListing, request, shuffleSeed, unknownListing } from '$lib/client.js'
import { characterAddress, collectionAddress, graphemeAddress, readCollectionParams } from '$lib/addresses.js'
import { keyText } from '$lib/codePoints.js'
import { localize } from '$lib/i18n.svelte.js'
import { hasCharacterPage, pointOf } from '$lib/issues.js'
import { KEPT, frequent } from '$lib/frequentRuns.js'
import { REVIEWED_COOKIE, hidesReviewed } from '$lib/reviewedFilter.js'
import { styleGroupsOf, styleParam } from '$lib/style.js'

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
export async function load({ cookies, fetch, params, url }) {
  const { q, grapheme, work, group, style: listed, order, unknown, g, st, fm, ids, flagged, reported } = readCollectionParams(url.searchParams, { defaultOrder: '' })
  const style = styleParam(url.searchParams.get('style') ?? '')
  const display = { reviewed: url.searchParams.get('reviewed') ?? '', withheld: url.searchParams.get('withheld') ?? '', layout: url.searchParams.get('layout') ?? '', ink: url.searchParams.get('ink') ?? '' }
  const withheldShown = display.withheld === 'show'
  const hasLayerFilter = Boolean(g || st || fm)
  const soleUnknown = !flagged && ((g === 'unknown' && !st && !fm) ? 'grapheme' : (st === 'unknown' && !g && !fm) ? 'structure' : (fm === 'unknown' && !g && !st) ? 'form' : '')
  const hideReviewed = hidesReviewed(display.reviewed, cookies.get(REVIEWED_COOKIE))
  const listedState = flagged ? 'attention' : !soleUnknown && hideReviewed ? 'open' : 'all'
  // One character opens its grapheme by default; an explicit `U+XXXX` code point opens that form.
  // Under a work a search stays in the collection listing, narrowed to that work.
  const explicitCode = keyText(q)
  const written = explicitCode ?? q
  const point = !work && !flagged && !hasLayerFilter && hasCharacterPage(written) ? pointOf(written) : null
  if (point) {
    const target = explicitCode
      ? characterAddress(point, { style, ...display })
      : graphemeAddress(point, written, { style, ...display })
    redirect(307, localize(target, params.lang))
  }
  const seed = shuffleSeed()
  const sampled = !flagged && !q && !grapheme && !work && !hasLayerFilter && !ids, bare = sampled && group === 'all' && !listed
  const activeOrder = !flagged && order && order !== 'random' && (order === 'page' ? Boolean(work) : !grapheme) ? order : null
  const [result, collection, runs, groupStats] = await Promise.all([
    // The rows are on the path to the first byte, so a collection that stalls must not hold the page
    // open: the view loads and reports them itself, with the same filters.
    // An address or a kept choice that hides the reviewed crops lists those still to review alone, and says so beside its rows.
    soleUnknown && !activeOrder ? unknownListing({ layer: soleUnknown, document: work, q: written, grapheme, group, style: styleGroupsOf(listed) || null, state: listedState, withheld: withheldShown ? 'show' : null, limit: 60 }, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) })
      .then(found => found && { ...found, listed_state: listedState }).catch(() => null)
    : hasLayerFilter ? layerFilterListing({ g, st, fm, document: work, q: written, grapheme, group, style: styleGroupsOf(listed) || null, state: listedState, withheld: flagged || withheldShown ? 'show' : null, order: activeOrder, seed, limit: 60 }, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) })
      .then(found => found && { ...found, listed_state: listedState }).catch(() => null)
    // The counts by character run to megabytes, so the view reads them once the rows show; the Flagged view
    // lists its characters from them. The counts by work name the chosen work, and come only with one.
    // An IDS pattern's search is long and its memory comes on top of the page's own, so the view asks for it itself.
    : sampled || ids ? null : catalogue({ q: written, grapheme, document: work, group, style: styleGroupsOf(listed) || null, state: listedState, reported: flagged ? reported : null, withheld: flagged || withheldShown ? 'show' : null, seed, order: activeOrder, limit: 60, facets: flagged ? null : work ? 'documents' : 'counts' }, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) })
      .then(found => found && { ...found, listed_state: listedState }).catch(() => null),
    request('/atlas/collection/status', undefined, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) }).catch(() => null),
    // The most frequent pairs, shown above the collection; the view reads them itself if they do not come.
    bare ? frequent('pair', { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) }).then(items => items.slice(0, KEPT)).catch(() => null) : null,
    request('/atlas/groups/stats', undefined, { fetch, signal: AbortSignal.timeout(READ_TIMEOUT) }).catch(() => null),
  ])
  // A key of a grapheme's member leads to the grapheme, which the listing names.
  const named = grapheme && result?.head
  if (named && named !== grapheme) {
    const [path, query] = collectionAddress({ q: written, grapheme: named, work, group, style: listed, order, unknown, g, st, fm, ids, flagged: flagged ? '1' : '', reported: flagged && reported === 'show' ? 'show' : '', ...display }).split('?')
    redirect(307, localize(path, params.lang) + (query ? '?' + query : ''))
  }
  return { explore: { seed, order, q: written, grapheme, work, group, style: listed, unknown, g, st, fm, ids, flagged, withheldShown, hideReviewed, collection, result, runs, groupStats } }
}
