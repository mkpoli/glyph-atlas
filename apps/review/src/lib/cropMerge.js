// Helpers for merging split crops on the site (#1487): computing the union bounding box
// of a surviving crop and selected neighbor crops, and building the `/atlas/merges` payload.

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
