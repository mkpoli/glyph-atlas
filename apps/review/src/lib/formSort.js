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

/** Build a lookup from written form character/IDS to its 構型 group/layout order from `cardStructures` items. */
export function buildStructureMap(composed = [], twins = [], cardChar = '') {
  const map = new Map()
  for (let groupIndex = 0; groupIndex < (composed ?? []).length; groupIndex += 1) {
    const group = composed[groupIndex]
    if (!group) continue
    const folded = group.folded ?? []
    for (let partIndex = 0; partIndex < folded.length; partIndex += 1) {
      for (const ch of folded[partIndex]?.chars ?? []) {
        if (!map.has(ch)) map.set(ch, { groupIndex, partIndex: partIndex + 1 })
      }
    }
    for (const ch of group.chars ?? []) {
      if (!map.has(ch)) map.set(ch, { groupIndex, partIndex: 0 })
    }
  }
  const ownOrder = cardChar ? map.get(cardChar) : null
  if (ownOrder) {
    for (const twin of twins ?? []) {
      if (!map.has(twin)) map.set(twin, ownOrder)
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
 * Sort a list of form entries by:
 * - `'crops'` (default): most crops descending
 * - `'ids'`: IDS lexicographically (ties broken by crop count descending and original order)
 * - `'structure'`: 構型 group order matching the Structure row (own forms before folded layouts,
 *   ties broken by crop count descending and original order; forms with no 構型 placed last)
 * Pass `itemOf` when entries are wrapped (e.g. `{ kind, item }`).
 */
export function sortFormList(
  items,
  mode = 'crops',
  idsMap = null,
  countOf = v => (v?.count ?? 0) + (v?.corpus_count ?? 0),
  itemOf = v => v,
  structureMap = null,
) {
  if (!Array.isArray(items) || items.length <= 1) return items ?? []
  const indexed = items.map((entry, index) => {
    const item = itemOf(entry)
    return {
      entry,
      index,
      count: countOf(entry),
      ids: mode === 'ids' ? idsKeyOf(item, idsMap) : '',
      structure: mode === 'structure' ? structureMap?.get(item?.char ?? '') ?? null : null,
    }
  })
  indexed.sort((a, b) => {
    if (mode === 'structure') {
      if (a.structure && !b.structure) return -1
      if (!a.structure && b.structure) return 1
      if (a.structure && b.structure) {
        if (a.structure.groupIndex !== b.structure.groupIndex) return a.structure.groupIndex - b.structure.groupIndex
        if (a.structure.partIndex !== b.structure.partIndex) return a.structure.partIndex - b.structure.partIndex
      }
    } else if (mode === 'ids') {
      if (a.ids && !b.ids) return -1
      if (!a.ids && b.ids) return 1
      if (a.ids !== b.ids) return compareStrings(a.ids, b.ids)
    }
    if (b.count !== a.count) return b.count - a.count
    return a.index - b.index
  })
  return indexed.map(x => x.entry)
}

/**
 * Group a list of form entries by their 構型 from `composed` (preserving the Structure row's group
 * order, with ungrouped forms in a trailing `{ id: null, label: '', items }` group when present).
 * Items within each group are sorted according to `mode` (`'crops'`, `'ids'`, or `'structure'`).
 */
export function groupFormList(
  items,
  composed = [],
  mode = 'crops',
  idsMap = null,
  countOf = v => (v?.count ?? 0) + (v?.corpus_count ?? 0),
  itemOf = v => v,
  structureMap = null,
) {
  if (!Array.isArray(items) || !items.length) return []
  const map = structureMap ?? buildStructureMap(composed)
  const buckets = new Map()
  const ungrouped = []
  for (const entry of items) {
    const ch = itemOf(entry)?.char ?? ''
    const pos = ch ? map.get(ch) : null
    if (pos && composed[pos.groupIndex]) {
      const group = composed[pos.groupIndex]
      let bucket = buckets.get(pos.groupIndex)
      if (!bucket) buckets.set(pos.groupIndex, bucket = { id: group.id, label: group.label ?? '', index: pos.groupIndex, items: [] })
      bucket.items.push(entry)
    } else {
      ungrouped.push(entry)
    }
  }
  const ordered = [...buckets.values()]
    .sort((a, b) => a.index - b.index)
    .map(({ id, label, items: list }) => ({
      id,
      label,
      items: sortFormList(list, mode, idsMap, countOf, itemOf, map),
    }))
  if (ungrouped.length) {
    ordered.push({ id: null, label: '', items: sortFormList(ungrouped, mode, idsMap, countOf, itemOf, map) })
  }
  return ordered
}
