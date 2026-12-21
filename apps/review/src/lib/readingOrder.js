import { DEFAULT_WRITING_MODE, normalizeWritingMode } from './writingMode.js'

/**
 * Accurate geometric reading-order sorting and manual reordering helpers for page crops.
 *
 * Supports:
 * - `vertical-rl` (`vertical-rtl`): traditional CJK woodblock / manuscript layout (columns
 *   right-to-left, characters top-to-bottom within each column), tolerating slight page skew
 *   and keeping double-column small notes (雙行小注) separated right-before-left.
 * - `vertical-lr`: vertical columns left-to-right, characters top-to-bottom.
 * - `horizontal-tb` (`horizontal-ltr`): horizontal rows top-to-bottom, characters left-to-right.
 * - `horizontal-rl`: horizontal rows top-to-bottom, characters right-to-left.
 */

function median(values) {
  if (!values.length) return 0
  const sorted = [...values].sort((a, b) => a - b)
  const mid = Math.floor(sorted.length / 2)
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2
}

function validBox(box) {
  return Boolean(
    box
    && Number.isFinite(box.x)
    && Number.isFinite(box.y)
    && Number.isFinite(box.w)
    && Number.isFinite(box.h)
    && box.w > 0
    && box.h > 0,
  )
}

function intervalOverlap(a1, a2, b1, b2) {
  return Math.max(0, Math.min(a2, b2) - Math.max(a1, b1))
}

/**
 * Cluster boxes into vertical columns (right-to-left) and sort each column top-to-bottom.
 *
 * Strategy:
 * 1. Process items right-to-left by horizontal center (`cx`), breaking ties top-to-bottom (`cy`).
 * 2. Assign each box to the best matching existing column whose horizontal span overlaps it
 *    significantly (at least 35% of the narrower box/column width, or center within 45% of
 *    the narrower width), preferring the column with the closest horizontal center.
 *    Using `min(box.w, col.avgW)` keeps narrow double-column small notes separated into
 *    distinct right and left sub-columns while tolerating slight skew in regular columns.
 * 3. Order columns by their mean horizontal center descending (right-to-left), and within each
 *    column order boxes by vertical center ascending (top-to-bottom).
 */
function sortVertical(entries, columnDirection = 'rtl') {
  const rtl = columnDirection !== 'ltr'
  const medW = median(entries.map(e => e.box.w)) || 1
  const orderedSeed = [...entries].sort((a, b) =>
    (rtl ? (b.cx - a.cx) : (a.cx - b.cx)) || (a.cy - b.cy) || (a.index - b.index),
  )
  const columns = []

  for (const item of orderedSeed) {
    let bestCol = null
    let bestDist = Infinity
    for (const col of columns) {
      const refW = Math.min(item.box.w, col.avgW, medW * 1.4)
      const overlap = intervalOverlap(item.box.x, item.box.x + item.box.w, col.avgX1, col.avgX2)
      const dist = Math.abs(item.cx - col.meanCx)
      // Require substantial horizontal overlap relative to the narrower width so side-by-side
      // sub-columns (e.g. 雙行小注) stay split, while skewed regular columns stay grouped.
      const sameColumn = overlap >= refW * 0.35 && dist <= Math.max(refW * 0.6, medW * 0.45)
      if (sameColumn && dist < bestDist) {
        bestDist = dist
        bestCol = col
      }
    }
    if (bestCol) {
      bestCol.items.push(item)
      const n = bestCol.items.length
      bestCol.sumCx += item.cx
      bestCol.sumX1 += item.box.x
      bestCol.sumX2 += item.box.x + item.box.w
      bestCol.sumW += item.box.w
      bestCol.meanCx = bestCol.sumCx / n
      bestCol.avgX1 = bestCol.sumX1 / n
      bestCol.avgX2 = bestCol.sumX2 / n
      bestCol.avgW = bestCol.sumW / n
    } else {
      columns.push({
        items: [item],
        sumCx: item.cx,
        sumX1: item.box.x,
        sumX2: item.box.x + item.box.w,
        sumW: item.box.w,
        meanCx: item.cx,
        avgX1: item.box.x,
        avgX2: item.box.x + item.box.w,
        avgW: item.box.w,
      })
    }
  }

  columns.sort((a, b) => (rtl ? (b.meanCx - a.meanCx) : (a.meanCx - b.meanCx)))
  const ordered = []
  for (const col of columns) {
    col.items.sort((a, b) => (a.cy - b.cy) || (rtl ? (b.cx - a.cx) : (a.cx - b.cx)) || (a.index - b.index))
    ordered.push(...col.items)
  }
  return ordered
}

/**
 * Cluster boxes into horizontal rows (top-to-bottom) and sort each row left-to-right or right-to-left.
 */
function sortHorizontal(entries, rowDirection = 'ltr') {
  const rtl = rowDirection === 'rtl'
  const medH = median(entries.map(e => e.box.h)) || 1
  const byTop = [...entries].sort((a, b) =>
    (a.cy - b.cy) || (rtl ? (b.cx - a.cx) : (a.cx - b.cx)) || (a.index - b.index),
  )
  const rows = []

  for (const item of byTop) {
    let bestRow = null
    let bestDist = Infinity
    for (const row of rows) {
      const refH = Math.min(item.box.h, row.avgH, medH * 1.4)
      const overlap = intervalOverlap(item.box.y, item.box.y + item.box.h, row.avgY1, row.avgY2)
      const dist = Math.abs(item.cy - row.meanCy)
      const sameRow = overlap >= refH * 0.35 && dist <= Math.max(refH * 0.6, medH * 0.45)
      if (sameRow && dist < bestDist) {
        bestDist = dist
        bestRow = row
      }
    }
    if (bestRow) {
      bestRow.items.push(item)
      const n = bestRow.items.length
      bestRow.sumCy += item.cy
      bestRow.sumY1 += item.box.y
      bestRow.sumY2 += item.box.y + item.box.h
      bestRow.sumH += item.box.h
      bestRow.meanCy = bestRow.sumCy / n
      bestRow.avgY1 = bestRow.sumY1 / n
      bestRow.avgY2 = bestRow.sumY2 / n
      bestRow.avgH = bestRow.sumH / n
    } else {
      rows.push({
        items: [item],
        sumCy: item.cy,
        sumY1: item.box.y,
        sumY2: item.box.y + item.box.h,
        sumH: item.box.h,
        meanCy: item.cy,
        avgY1: item.box.y,
        avgY2: item.box.y + item.box.h,
        avgH: item.box.h,
      })
    }
  }

  rows.sort((a, b) => a.meanCy - b.meanCy)
  const ordered = []
  for (const row of rows) {
    row.items.sort((a, b) => (rtl ? (b.cx - a.cx) : (a.cx - b.cx)) || (a.cy - b.cy) || (a.index - b.index))
    ordered.push(...row.items)
  }
  return ordered
}

/**
 * Sort page units into reading order using their effective bounding boxes.
 * Units without a valid box are appended in their original relative order (never dropped).
 *
 * @template T
 * @param {T[]} units
 * @param {(unit: T) => { x: number, y: number, w: number, h: number } | null} getBox
 * @param {'vertical-rl' | 'vertical-rtl' | 'vertical-lr' | 'horizontal-tb' | 'horizontal-ltr' | 'horizontal-rl'} [direction='vertical-rl']
 * @returns {T[]}
 */
export function sortUnitsByReadingOrder(units, getBox = u => u?.box ?? null, direction = DEFAULT_WRITING_MODE) {
  if (!Array.isArray(units) || units.length < 2) return [...(units ?? [])]
  const mode = normalizeWritingMode(direction) ?? DEFAULT_WRITING_MODE
  const withBox = []
  const withoutBox = []
  for (let i = 0; i < units.length; i++) {
    const unit = units[i]
    const box = getBox(unit)
    if (validBox(box)) {
      withBox.push({
        unit,
        box,
        cx: box.x + box.w / 2,
        cy: box.y + box.h / 2,
        index: i,
      })
    } else {
      withoutBox.push(unit)
    }
  }
  if (withBox.length < 2) return [...withBox.map(e => e.unit), ...withoutBox]
  let sorted
  if (mode === 'horizontal-tb') sorted = sortHorizontal(withBox, 'ltr')
  else if (mode === 'horizontal-rl') sorted = sortHorizontal(withBox, 'rtl')
  else if (mode === 'vertical-lr') sorted = sortVertical(withBox, 'ltr')
  else sorted = sortVertical(withBox, 'rtl')
  return [...sorted.map(e => e.unit), ...withoutBox]
}

/**
 * Guess the best 0-based insertion index for a newly added box within `existingUnits`
 * using the page's writing mode, WITHOUT re-sorting `existingUnits`.
 *
 * Finds `newUnit`'s geometric reading-order predecessor (or successor if it belongs at the start)
 * among `existingUnits` and returns the index right after that predecessor (or right before that
 * successor) in `existingUnits`. Units without a valid box are appended at the end.
 *
 * @template T
 * @param {T[]} existingUnits
 * @param {T} newUnit
 * @param {(unit: T) => { x: number, y: number, w: number, h: number } | null} [getBox]
 * @param {string} [writingMode='vertical-rl']
 * @returns {number}
 */
export function guessInsertIndex(existingUnits, newUnit, getBox = u => u?.box ?? null, writingMode = DEFAULT_WRITING_MODE) {
  if (!Array.isArray(existingUnits) || !existingUnits.length) return 0
  if (!validBox(getBox(newUnit))) return existingUnits.length
  const sorted = sortUnitsByReadingOrder([...existingUnits, newUnit], getBox, writingMode)
  const pos = sorted.indexOf(newUnit)
  if (pos < 0) return existingUnits.length
  const existingSet = new Set(existingUnits)
  for (let i = pos - 1; i >= 0; i--) {
    if (existingSet.has(sorted[i])) {
      const idx = existingUnits.indexOf(sorted[i])
      if (idx >= 0) return idx + 1
    }
  }
  for (let i = pos + 1; i < sorted.length; i++) {
    if (existingSet.has(sorted[i])) {
      const idx = existingUnits.indexOf(sorted[i])
      if (idx >= 0) return idx
    }
  }
  return existingUnits.length
}

/**
 * Insert one or more units into `baseUnits` at their guessed reading-order positions without
 * disturbing the relative order of `baseUnits`.
 *
 * @template T
 * @param {T[]} baseUnits
 * @param {T[]} insertedUnits
 * @param {(unit: T) => { x: number, y: number, w: number, h: number } | null} [getBox]
 * @param {string} [writingMode='vertical-rl']
 * @returns {T[]}
 */
export function insertUnitsInReadingOrder(baseUnits, insertedUnits, getBox = u => u?.box ?? null, writingMode = DEFAULT_WRITING_MODE) {
  const base = [...(baseUnits ?? [])]
  if (!Array.isArray(insertedUnits) || !insertedUnits.length) return base
  if (!base.length) return sortUnitsByReadingOrder(insertedUnits, getBox, writingMode)
  const withBox = []
  const withoutBox = []
  for (const unit of insertedUnits) {
    if (validBox(getBox(unit))) withBox.push(unit)
    else withoutBox.push(unit)
  }
  if (!withBox.length) return [...base, ...withoutBox]
  const baseIndex = new Map(base.map((u, idx) => [u, idx]))
  const sorted = sortUnitsByReadingOrder([...base, ...withBox], getBox, writingMode)
  const leading = []
  const afterBuckets = Array.from({ length: base.length }, () => [])
  let firstBaseIdx = null
  let lastBaseIdx = -1
  for (const unit of sorted) {
    const idx = baseIndex.get(unit)
    if (idx !== undefined) {
      if (firstBaseIdx === null) firstBaseIdx = idx
      lastBaseIdx = idx
    } else if (lastBaseIdx < 0) {
      leading.push(unit)
    } else {
      afterBuckets[lastBaseIdx].push(unit)
    }
  }
  const result = []
  for (let i = 0; i < base.length; i++) {
    if (i === firstBaseIdx) result.push(...leading)
    result.push(base[i], ...afterBuckets[i])
  }
  if (firstBaseIdx === null) result.push(...leading)
  result.push(...withoutBox)
  return result
}

/**
 * Return a new array with the element at `fromIndex` moved to `toIndex` (clamped to bounds).
 *
 * @template T
 * @param {T[]} list
 * @param {number} fromIndex
 * @param {number} toIndex
 * @returns {T[]}
 */
export function moveUnitOrder(list, fromIndex, toIndex) {
  if (!Array.isArray(list) || list.length < 2) return [...(list ?? [])]
  const from = Math.max(0, Math.min(list.length - 1, Math.trunc(fromIndex)))
  const to = Math.max(0, Math.min(list.length - 1, Math.trunc(toIndex)))
  if (from === to) return [...list]
  const next = [...list]
  const [moved] = next.splice(from, 1)
  next.splice(to, 0, moved)
  return next
}

/** Return true when two ordered ID lists differ in length or at any position. */
export function orderChanged(baselineIds, currentIds) {
  if (!Array.isArray(baselineIds) || !Array.isArray(currentIds)) return false
  if (baselineIds.length !== currentIds.length) return true
  for (let i = 0; i < baselineIds.length; i++) {
    if (baselineIds[i] !== currentIds[i]) return true
  }
  return false
}

/** Merge independent page and archive sequences using the saved boxes, before any drag edits. */
export function mixedPageOrder(units, rankedIds, writingMode) {
  if (!rankedIds) return sortUnitsByReadingOrder(units, u => u.box, writingMode)
  const ranked = new Set(rankedIds)
  const existing = units.filter(u => ranked.has(u.id))
  const additions = units.filter(u => !ranked.has(u.id))
  return insertUnitsInReadingOrder(existing, additions, u => u.box, writingMode)
}

/**
 * Compute the default display order for a page's units before any manual drag edits:
 * - Mixed pages or pages with a partial custom `ranked_ids` preserve the saved order of ranked
 *   units and insert newly published unranked units at their geometric reading-order positions.
 * - Unordered pages (no custom order and no `line_id` on any unit, e.g. detector-cut dictionary
 *   pages) are sorted geometrically in reading order.
 * - Line-sequenced pages and complete custom orders keep their server order verbatim.
 */
export function baselinePageOrder(data, writingMode) {
  const units = data?.units ?? []
  if (units.length < 2) return units
  if (data?.mixed) return mixedPageOrder(units, data.ranked_ids, writingMode)
  if (Array.isArray(data?.ranked_ids) && data.ranked_ids.length) {
    const ranked = new Set(data.ranked_ids)
    if (units.some(u => !ranked.has(u.id))) {
      return mixedPageOrder(units, data.ranked_ids, writingMode)
    }
    return units
  }
  if (!data?.order_custom) {
    const lined = []
    const unlined = []
    for (const u of units) {
      if (u.line_id) lined.push(u)
      else unlined.push(u)
    }
    if (!unlined.length) return units
    if (!lined.length) return sortUnitsByReadingOrder(units, u => u.box, writingMode)
    return insertUnitsInReadingOrder(lined, unlined, u => u.box, writingMode)
  }
  return units
}
