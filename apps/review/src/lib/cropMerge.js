// Helpers for merging split crops on the site (#1487): computing the union bounding box
// of a surviving crop and selected neighbor crops, validating spatial proximity so far-apart
// crops cannot be merged into one giant box, and building the `/atlas/merges` payload.

export const MERGE_MAX_CROPS = 9
export const MERGE_MAX_GAP_RATIO = 1.5
export const MERGE_MAX_SPAN_RATIO = 3.5

const validBox = box => Boolean(
  box
  && Number.isFinite(box.x)
  && Number.isFinite(box.y)
  && Number.isFinite(box.w)
  && Number.isFinite(box.h)
  && box.w > 0
  && box.h > 0,
)

/** Union bounding box in whole page pixels for a list of `{ x, y, w, h }` boxes, or `null` if none are valid. */
export function unionCropBoxes(boxes) {
  const valid = (boxes ?? []).filter(validBox)
  if (!valid.length) return null
  const x0 = Math.min(...valid.map(b => b.x))
  const y0 = Math.min(...valid.map(b => b.y))
  const x1 = Math.max(...valid.map(b => b.x + b.w))
  const y1 = Math.max(...valid.map(b => b.y + b.h))
  return {
    x: Math.round(x0),
    y: Math.round(y0),
    w: Math.max(2, Math.round(x1 - x0)),
    h: Math.max(2, Math.round(y1 - y0)),
  }
}

/** Euclidean edge-to-edge distance in page pixels between two boxes (0 when touching or overlapping). */
export function boxEdgeDistance(a, b) {
  const dx = Math.max(0, a.x - (b.x + b.w), b.x - (a.x + a.w))
  const dy = Math.max(0, a.y - (b.y + b.h), b.y - (a.y + a.h))
  return Math.hypot(dx, dy)
}

/**
 * Verify that selected boxes are spatially close enough to belong to one split character:
 * - They form a single connected cluster where neighboring edges are within `MERGE_MAX_GAP_RATIO × S`
 * - Their combined union bounding box does not exceed `MERGE_MAX_SPAN_RATIO × S` in width or height
 * where `S = max(16, max_i max(w_i, h_i))` is the characteristic character size.
 */
export function checkMergeProximity(boxes) {
  const valid = (boxes ?? []).filter(validBox)
  const union = unionCropBoxes(valid)
  if (valid.length < 2) return { ok: false, reason: 'too_few', union }

  const scale = Math.max(16, ...valid.map(b => Math.max(b.w, b.h)))
  const maxGap = scale * MERGE_MAX_GAP_RATIO
  const visited = new Set([0])
  const queue = [0]
  while (queue.length) {
    const i = queue.shift()
    for (let j = 0; j < valid.length; j++) {
      if (visited.has(j)) continue
      if (boxEdgeDistance(valid[i], valid[j]) <= maxGap) {
        visited.add(j)
        queue.push(j)
      }
    }
  }
  if (visited.size !== valid.length) {
    return { ok: false, reason: 'too_far', union }
  }
  if (union && Math.max(union.w, union.h) > scale * MERGE_MAX_SPAN_RATIO) {
    return { ok: false, reason: 'too_far', union }
  }
  return { ok: true, reason: null, union }
}

/** Evaluate a multi-selection of page units for merge eligibility. */
export function evaluateMergeSelection(units, { getBox = u => u?.box, isMergeable = null } = {}) {
  const list = units ?? []
  if (list.length < 2) return { ok: false, reason: 'too_few', units: list, union: null }
  if (list.length > MERGE_MAX_CROPS) return { ok: false, reason: 'too_many', units: list, union: null }
  if (isMergeable && list.some(u => !isMergeable(u))) {
    return { ok: false, reason: 'unmergeable', units: list, union: null }
  }
  const boxes = list.map(getBox)
  if (boxes.some(b => !validBox(b))) {
    return { ok: false, reason: 'missing_box', units: list, union: null }
  }
  const prox = checkMergeProximity(boxes)
  return { ok: prox.ok, reason: prox.reason, units: list, union: prox.union }
}

/** Return true when `candidateBox` can be added to `baseBoxes` without exceeding proximity or crop limits. */
export function canAddToMerge(baseBoxes, candidateBox) {
  const base = (baseBoxes ?? []).filter(validBox)
  if (!base.length || !validBox(candidateBox)) return false
  if (base.length + 1 > MERGE_MAX_CROPS) return false
  return checkMergeProximity([...base, candidateBox]).ok
}

/** Build the request body for `POST /atlas/merges`. */
export function buildMergePayload({ id, target, sources, box = null, character = '', note = '' }) {
  const revisions = {}
  if (target?.id && Number.isSafeInteger(target.revision)) revisions[target.id] = target.revision
  const sourceIds = []
  for (const src of sources ?? []) {
    if (!src?.id || src.id === target?.id || sourceIds.includes(src.id)) continue
    sourceIds.push(src.id)
    if (Number.isSafeInteger(src.revision)) revisions[src.id] = src.revision
  }
  const mergedBox = validBox(box)
    ? { x: Math.round(box.x), y: Math.round(box.y), w: Math.max(2, Math.round(box.w)), h: Math.max(2, Math.round(box.h)) }
    : unionCropBoxes([target?.box, ...(sources ?? []).map(s => s?.box)])
  const trimmedChar = typeof character === 'string' ? character.trim() : ''
  const trimmedNote = typeof note === 'string' ? note.trim() : ''
  return {
    id,
    target: target.id,
    sources: sourceIds,
    ...(mergedBox ? { box: mergedBox } : {}),
    ...(trimmedChar ? { character: trimmedChar } : {}),
    ...(trimmedNote ? { note: trimmedNote } : {}),
    ...(Object.keys(revisions).length ? { revisions } : {}),
  }
}
