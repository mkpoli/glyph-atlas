import { candidates as layerCandidates, occurrences } from './layers.js'
import { writtenLabel } from './identity.js'
import { styleParam } from './style.js'
import { TYPESET_CONCURRENCY, TYPESET_POOL_LIMIT, poolCacheKey } from './typeset.js'

/** Fetch all available crops (collection + corpus) for one character code point; `complete` is false when one of the two failed. */
export async function fetchCharacterPool(codePoint, { style = '', expand = 'none', limit = TYPESET_POOL_LIMIT } = {}, options = {}) {
  const cleanStyle = styleParam(style)
  const scope = expand === 'grapheme' ? 'grapheme' : 'character'
  const [localRes, corpusRes] = await Promise.all([
    occurrences(codePoint, {
      expand: expand === 'grapheme' ? 'grapheme' : 'none',
      limit,
      style: cleanStyle || undefined,
    }, options).catch(() => null),
    layerCandidates(codePoint, limit, null, {
      scope,
      style: cleanStyle || undefined,
    }, options).catch(() => null),
  ])

  const seen = new Set()
  const items = []
  for (const item of localRes?.items ?? []) {
    if (!item?.id || !item.image || seen.has(item.id)) continue
    seen.add(item.id)
    items.push({ ...item, origin: 'collection' })
  }
  for (const item of corpusRes?.items ?? corpusRes?.glyph_items ?? []) {
    if (!item?.id || !item.image || seen.has(item.id)) continue
    seen.add(item.id)
    items.push({ ...item, label: writtenLabel(item), origin: 'corpus' })
  }
  // An empty answer counts only when both collections gave one.
  if (!items.length && (!localRes || !corpusRes)) throw new Error(`Failed to fetch pool for ${codePoint}`)
  return { items, complete: Boolean(localRes && corpusRes) }
}

/**
 * Fetch candidate pools for a list of unique characters with bounded concurrency,
 * invoking `onChar(codePoint, items, complete)` as each resolves; `items` is null for one that failed to load,
 * and `complete` is false when either collection failed.
 */
export async function loadPoolsForChars(
  uniqueChars,
  { style = '', expand = 'none', cache = new Map(), concurrency = TYPESET_CONCURRENCY, signal, onChar } = {},
) {
  const queue = []
  for (const { codePoint } of uniqueChars) {
    const key = poolCacheKey(codePoint, { style, expand })
    if (cache.has(key)) {
      onChar?.(codePoint, cache.get(key), true)
    } else {
      queue.push({ codePoint, key })
    }
  }
  if (!queue.length) return

  let cursor = 0
  const workers = Array.from({ length: Math.min(concurrency, queue.length) }, async () => {
    while (cursor < queue.length) {
      if (signal?.aborted) return
      const job = queue[cursor++]
      try {
        const { items, complete } = await fetchCharacterPool(job.codePoint, { style, expand }, { signal })
        if (signal?.aborted) return
        if (complete) cache.set(job.key, items)
        onChar?.(job.codePoint, items, complete)
      } catch {
        if (signal?.aborted) return
        onChar?.(job.codePoint, null, false)
      }
    }
  })
  await Promise.all(workers)
}
