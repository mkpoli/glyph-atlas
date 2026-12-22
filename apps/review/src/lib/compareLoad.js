import { cardGallery, corpusScope, galleryCard } from './gallery.js'
import { candidates as layerCandidates, occurrences } from './layers.js'
import { writtenLabel } from './identity.js'
import { styleParam } from './style.js'

/** Load one side of a comparison (character card + first page of occurrences and corpus leads). */
export async function loadCompareSide(codePoint, { scope = '', style = '', order = '' } = {}, options = {}) {
  if (!codePoint) return null
  const card = await galleryCard(codePoint, options)
  const expand = scope === 'grapheme' ? 'grapheme' : 'none'
  const gallery = await cardGallery(card, expand, { style: styleParam(style), order }, options)
  return { card, gallery }
}

/** Load the next page of collection occurrences and/or corpus leads for one comparison side. */
export async function loadMoreCompareCrops(side, { scope = '', style = '', order = '' } = {}, options = {}) {
  if (!side?.card?.code_point || !side?.gallery) return side
  const { card, gallery } = side
  const expand = scope === 'grapheme' ? 'grapheme' : 'none'
  const cleanStyle = styleParam(style)
  const dated = { order: order === 'year' ? 'year' : undefined }
  const tasks = []
  if (gallery.localAfter) {
    tasks.push(
      occurrences(card.code_point, { expand, limit: 60, after: gallery.localAfter, style: cleanStyle || undefined, ...dated }, options)
        .then(found => ({ kind: 'local', items: found.items.map(item => ({ ...item, origin: 'collection' })), after: found.next ?? null })),
    )
  }
  if (gallery.corpusAfter) {
    tasks.push(
      layerCandidates(card.code_point, 60, gallery.corpusAfter, { scope: corpusScope(expand), style: cleanStyle || undefined, ...dated }, options)
        .then(leads => ({ kind: 'corpus', items: (leads.glyph_items ?? []).map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' })), after: leads.next ?? null })),
    )
  }
  if (!tasks.length) return side
  const results = await Promise.all(tasks)
  let nextGallery = { ...gallery }
  for (const res of results) {
    if (res.kind === 'local') {
      nextGallery = { ...nextGallery, local: [...nextGallery.local, ...res.items], localAfter: res.after }
    } else {
      nextGallery = { ...nextGallery, corpus: [...nextGallery.corpus, ...res.items], corpusAfter: res.after }
    }
  }
  return { card, gallery: nextGallery }
}
