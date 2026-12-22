import { cardGallery, corpusScope, galleryCard } from './gallery.js'
import { candidates as layerCandidates, occurrences, structureDetail, structures as fetchStructures } from './layers.js'
import { formGlyphs } from './forms.js'
import { writtenLabel } from './identity.js'
import { graphemeOf } from './addresses.js'
import { matchesStyleFilter, styleParam } from './style.js'
import { normalizeTarget } from './compare.js'

const emptyCard = label => ({
  char: label,
  code_point: '',
  characters: [],
  derived: [],
  jibo: [],
  expansions: [],
  candidates: null,
})

function filterAndSortItems(items, style, order) {
  let list = style ? items.filter(item => matchesStyleFilter(item, style)) : items
  if (order === 'year') {
    list = [...list].sort((a, b) => {
      const ya = a.dating?.witness?.start ?? Number.POSITIVE_INFINITY
      const yb = b.dating?.witness?.start ?? Number.POSITIVE_INFINITY
      return ya - yb
    })
  }
  return list
}

async function loadStructuresForCard(card, options = {}) {
  if (!card?.code_point) return []
  const g = graphemeOf(card)
  const chars = [...new Set([card.char, ...(g?.members ?? []).map(m => m.char)].filter(Boolean))].join('')
  if (!chars) return []
  try {
    const res = await fetchStructures(chars, card.char, g?.char || card.char, false, options)
    return (res?.items ?? []).map(s => ({ id: s.id, label: s.label, chars: s.chars ?? [] }))
  } catch {
    return []
  }
}

/** Load one side of a comparison for any target kind (form, grapheme, structure, or described form). */
export async function loadCompareSide(rawTarget, { style = '', order = '' } = {}, options = {}) {
  const target = normalizeTarget(rawTarget)
  if (!target) return null
  const cleanStyle = styleParam(style)

  if (target.kind === 'structure') {
    const found = await structureDetail(target.id, target.grapheme || '', options)
    const headCode = found.grapheme?.code_point || target.grapheme || ''
    const card = headCode
      ? await galleryCard(headCode, options).catch(() => emptyCard(found.label))
      : emptyCard(found.label)
    const rawLocal = (found.items ?? []).filter(item => item.origin !== 'corpus').map(item => ({ ...item, origin: 'collection' }))
    const rawCorpus = (found.items ?? []).filter(item => item.origin === 'corpus').map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
    const local = filterAndSortItems(rawLocal, cleanStyle, order)
    const corpus = filterAndSortItems(rawCorpus, cleanStyle, order)
    const structuresList = await loadStructuresForCard(card, options)
    return {
      target,
      label: found.label,
      card,
      structure: { id: found.id, label: found.label, parent: found.parent ?? null, folded: found.folded ?? [] },
      described: null,
      structures: structuresList,
      gallery: {
        picked: card,
        expand: 'grapheme',
        local,
        localAfter: null,
        total: local.length,
        corpus,
        corpusTotal: corpus.length,
        corpusAfter: null,
        localStyles: null,
        corpusStyles: null,
      },
    }
  }

  if (target.kind === 'described') {
    const found = await formGlyphs(target.id, options)
    const headCode = target.grapheme || ''
    const card = headCode
      ? await galleryCard(headCode, options).catch(() => emptyCard(found.form))
      : emptyCard(found.form)
    const rawLocal = (found.items ?? []).filter(item => item.origin !== 'corpus').map(item => ({ ...item, origin: 'collection' }))
    const rawCorpus = (found.items ?? []).filter(item => item.origin === 'corpus').map(item => ({ ...item, label: writtenLabel(item), origin: 'corpus' }))
    const local = filterAndSortItems(rawLocal, cleanStyle, order)
    const corpus = filterAndSortItems(rawCorpus, cleanStyle, order)
    const structuresList = await loadStructuresForCard(card, options)
    return {
      target,
      label: found.form,
      card,
      structure: null,
      described: { id: found.id, form: found.form, scheme: found.scheme, grapheme: headCode },
      structures: structuresList,
      gallery: {
        picked: card,
        expand: 'grapheme',
        local,
        localAfter: null,
        total: local.length,
        corpus,
        corpusTotal: corpus.length,
        corpusAfter: null,
        localStyles: null,
        corpusStyles: null,
      },
    }
  }

  // Encoded form or grapheme
  const card = await galleryCard(target.codePoint, options)
  const expand = target.kind === 'grapheme' ? 'grapheme' : 'none'
  const [gallery, structuresList] = await Promise.all([
    cardGallery(card, expand, { style: cleanStyle, order }, options),
    loadStructuresForCard(card, options),
  ])
  const label = target.kind === 'grapheme' ? (graphemeOf(card)?.char || card.char) : card.char
  return {
    target,
    label,
    card,
    structure: null,
    described: null,
    structures: structuresList,
    gallery,
  }
}

/** Load the next page of collection occurrences and/or corpus leads for one comparison side. */
export async function loadMoreCompareCrops(side, { style = '', order = '' } = {}, options = {}) {
  if (!side?.card?.code_point || !side?.gallery) return side
  const { target, card, gallery } = side
  if (target?.kind !== 'form' && target?.kind !== 'grapheme') return side
  const expand = target.kind === 'grapheme' ? 'grapheme' : 'none'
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
  return { ...side, gallery: nextGallery }
}
