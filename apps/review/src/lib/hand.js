// How a run's letterforms were made, as the site's `hand_order` groups its first crop (migration 0062):
// shaped by hand, not known, and set from type. A run's page lists them in this order and narrows to one.
export const HAND_GROUPS = ['hand', 'unknown', 'type']
/** The productions (`data/vocab/production.yaml`) in each group; a running or cursive style also places a
 *  crop of any production but type in `hand`. */
export const PRODUCTIONS_IN = {
  hand: ['handwritten', 'inscribed', 'printed', 'printed/woodblock', 'printed/engraved', 'printed/lithograph', 'printed/stencil'],
  unknown: ['unknown', 'mixed'],
  type: ['printed/type', 'printed/phototype', 'printed/digital', 'typewritten'],
}
/** Parse a single or comma-separated `hand` parameter into canonical ordered groups, or '' for all. */
export function handParam(value) {
  if (!value) return ''
  const picked = new Set(String(value).split(',').map(s => s.trim()).filter(v => HAND_GROUPS.includes(v)))
  const ordered = HAND_GROUPS.filter(g => picked.has(g))
  return !ordered.length || ordered.length === HAND_GROUPS.length ? '' : ordered.join(',')
}
/** Selected hand groups as an array (empty means all). */
export const parseHandParam = value => { const norm = handParam(value); return norm ? norm.split(',') : [] }
/** Toggle one hand group in a multi-select `hand` parameter; picking all resets to ''. */
export function toggleHandParam(current, group) {
  if (!HAND_GROUPS.includes(group)) return handParam(current)
  const picked = new Set(parseHandParam(current))
  if (picked.has(group)) picked.delete(group)
  else picked.add(group)
  const ordered = HAND_GROUPS.filter(g => picked.has(g))
  return !ordered.length || ordered.length === HAND_GROUPS.length ? '' : ordered.join(',')
}
