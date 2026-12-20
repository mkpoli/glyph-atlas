import { t, localize } from './i18n.svelte.js'

// The name a reader sees for a licence id the records carry (data/vocab/licences.yaml), never the id.
// Creative Commons and the other standard licences go by their short names, which are the same in
// every language; the rest are named in the reader's language. An id with no name says nothing.
const NAMES = { 'CC0-1.0': 'CC0 1.0', 'KOGL-1': 'KOGL Type 1', 'Unicode-3.0': 'Unicode License v3', 'Apache-2.0': 'Apache 2.0' }
const OWN = { PD: () => t('licence.pd'), 'PDM-1.0': () => t('licence.pdm'), 'bespoke-free': () => t('licence.bespoke'),
  'RS-NOC-CR': () => t('licence.rsNocCr'), restricted: () => t('licence.restricted') }

export function licenceName(id) {
  if (!id || id === 'unknown') return null
  if (NAMES[id]) return NAMES[id]
  if (OWN[id]) return OWN[id]()
  const cc = /^CC-(BY(?:-(?:NC|ND|SA))*)-(\d\.\d)(?:-([A-Z]{2}))?$/.exec(id)
  if (cc) return `CC ${cc[1]} ${cc[2]}${cc[3] ? ' ' + cc[3] : ''}`
  return null
}

/** A holder as a reader sees it: the source's name, without the parenthetical note a statement's label carries. */
export const holderName = text => (text ?? '').replace(/\s*[(（][^()（）]*[)）]\s*$/, '').trim() || null

/** The records a source line links to: its source record (a corpus glyph's record in its dataset, a
 *  crop's or page's rights record), the holder's catalogue record of the book where the record names
 *  one, and, for a page transcribed on みんなで翻刻, its page there. */
export function sourceLinks(item, corpus = item?.origin === 'corpus') {
  const record = corpus
    ? (/^https?:\/\//i.test(item.record_url ?? '') ? { href: item.record_url, label: t('corpus.sourceRecord') } : null)
    : (item.rights_url ? { href: item.rights_url, label: t('character.sourceRights') } : null)
  const catalogue = !corpus && /^https?:\/\//i.test(item.catalogue_url ?? '') ? { href: item.catalogue_url, label: t('character.sourceCatalogue') } : null
  const honkoku = /^https:\/\/app\.honkoku\.org\//.test(item.honkoku_url ?? '') ? { href: item.honkoku_url, label: t('character.sourceHonkoku') } : null
  const iiif = /^https:\/\//i.test(item.iiif_region_url ?? '') ? { href: item.iiif_region_url, label: t('character.sourceIIIF'), copy: true } : null
  return { record, catalogue, honkoku, iiif }
}

/** The page view of the page a crop was cut from, with the crop marked on it. */
export function pageLink(item) {
  if (!item?.page_id || !item.id) return null
  return { href: localize('/pages/' + encodeURIComponent(item.page_id) + '?crop=' + encodeURIComponent(item.id)),
    label: item.page_number ? t('tile.page', { page: item.page_number }) : t('books.pages.heading'), internal: true }
}
