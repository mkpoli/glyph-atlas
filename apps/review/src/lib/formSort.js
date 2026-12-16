import { isDescription } from './ids.js'

/** Build a lookup from written form character/IDS to its IDS sort key from `cardStructures` items. */
export function buildIdsMap(composed = [], twins = [], cardChar = '') {
  const map = new Map()
  for (const group of composed ?? []) {
    if (!group?.label) continue
    for (const part of group.folded ?? []) {
      if (!part?.label) continue
      for (const ch of part.chars ?? []) {
        if (!map.has(ch)) map.set(ch, `${group.label}\0${part.label}`)
      }
    }
    for (const ch of group.chars ?? []) {
      if (!map.has(ch)) map.set(ch, group.label)
    }
  }
  const ownKey = cardChar ? map.get(cardChar) : ''
  if (ownKey) {
    for (const twin of twins ?? []) {
      if (!map.has(twin)) map.set(twin, ownKey)
    }
  }
  return map
}

/** Return the IDS sort key for a form item, or empty string when none is known. */
export function idsKeyOf(item, idsMap) {
  const ch = item?.char ?? ''
  if (!ch) return ''
  const mapped = idsMap?.get(ch)
  if (mapped) return mapped
  return isDescription(ch) ? ch : ''
}

function compareStrings(a, b) {
  return a < b ? -1 : a > b ? 1 : 0
}

/**
 * Sort a list of form entries either by most crops descending (`'crops'`, default)
 * or by IDS structure (`'ids'`, with IDS-bearing forms grouped lexicographically by IDS,
 * breaking ties by crop count descending and original order).
 * Pass `itemOf` when entries are wrapped (e.g. `{ kind, item }`).
 */
export function sortFormList(
  items,
  mode = 'crops',
  idsMap = null,
  countOf = v => (v?.count ?? 0) + (v?.corpus_count ?? 0),
  itemOf = v => v,
) {
  if (!Array.isArray(items) || items.length <= 1) return items ?? []
  const indexed = items.map((entry, index) => ({
    entry,
    index,
    count: countOf(entry),
    ids: mode === 'ids' ? idsKeyOf(itemOf(entry), idsMap) : '',
  }))
  indexed.sort((a, b) => {
    if (mode === 'ids') {
      if (a.ids && !b.ids) return -1
      if (!a.ids && b.ids) return 1
      if (a.ids !== b.ids) return compareStrings(a.ids, b.ids)
    }
    if (b.count !== a.count) return b.count - a.count
    return a.index - b.index
  })
  return indexed.map(x => x.entry)
}
