/**
 * Visual 2D spatial focus candidate selection for grid/composite widgets.
 * Uses live bounding rects of visible candidates, edge-based direction filtering,
 * perpendicular overlap preference, and a weighted fallback so wrapped or
 * asymmetrical rows navigate predictably. Returns `null` at boundaries so the
 * caller leaves native viewport scrolling unblocked.
 */
const TOLERANCE = 2
const FALLBACK_WEIGHT = 2.5

export function findSpatialCandidate(current, candidates, direction) {
  const origin = current.getBoundingClientRect()
  const originCx = (origin.left + origin.right) / 2
  const originCy = (origin.top + origin.bottom) / 2
  let bestAligned = null
  let bestFallback = null

  for (const el of candidates) {
    if (el === current) continue
    if (typeof el.checkVisibility === 'function' && !el.checkVisibility()) continue
    const rect = el.getBoundingClientRect()
    if (rect.width === 0 && rect.height === 0) continue

    let gap = -1
    let overlaps = false
    let perpOffset = 0
    const cx = (rect.left + rect.right) / 2
    const cy = (rect.top + rect.bottom) / 2

    if (direction === 'ArrowRight') {
      if (rect.left < origin.right - TOLERANCE) continue
      gap = Math.max(0, rect.left - origin.right)
      overlaps = rect.bottom > origin.top + TOLERANCE && rect.top < origin.bottom - TOLERANCE
      perpOffset = Math.abs(cy - originCy)
    } else if (direction === 'ArrowLeft') {
      if (rect.right > origin.left + TOLERANCE) continue
      gap = Math.max(0, origin.left - rect.right)
      overlaps = rect.bottom > origin.top + TOLERANCE && rect.top < origin.bottom - TOLERANCE
      perpOffset = Math.abs(cy - originCy)
    } else if (direction === 'ArrowDown') {
      if (rect.top < origin.bottom - TOLERANCE) continue
      gap = Math.max(0, rect.top - origin.bottom)
      overlaps = rect.right > origin.left + TOLERANCE && rect.left < origin.right - TOLERANCE
      perpOffset = Math.abs(cx - originCx)
    } else if (direction === 'ArrowUp') {
      if (rect.bottom > origin.top + TOLERANCE) continue
      gap = Math.max(0, origin.top - rect.bottom)
      overlaps = rect.right > origin.left + TOLERANCE && rect.left < origin.right - TOLERANCE
      perpOffset = Math.abs(cx - originCx)
    } else {
      return null
    }

    if (overlaps) {
      if (!bestAligned || gap < bestAligned.gap - TOLERANCE || (Math.abs(gap - bestAligned.gap) <= TOLERANCE && perpOffset < bestAligned.perp)) {
        bestAligned = { el, gap, perp: perpOffset }
      }
    } else {
      const score = gap + FALLBACK_WEIGHT * perpOffset
      if (!bestFallback || score < bestFallback.score) {
        bestFallback = { el, score }
      }
    }
  }

  return bestAligned?.el ?? bestFallback?.el ?? null
}
