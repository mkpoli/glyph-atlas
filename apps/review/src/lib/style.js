// The style groups used by the quiz/deal filter (`style_order`, migration 0035): running and cursive
// script, then what nobody has judged, then the formal scripts and print faces.
export const STYLE_GROUPS = ['cursive', 'unassessed', 'formal']
/** The values of `data/vocab/style.yaml` in each group; `mixed` passes nothing down, so it is unjudged. */
export const STYLES_IN = {
  cursive: ['running', 'cursive'],
  unassessed: ['unassessed', 'mixed'],
  formal: ['seal', 'clerical', 'regular', 'ming', 'gothic'],
}
/** Fine-grained script styles in display order for character/form/chronology gallery filtering. */
export const FINE_STYLES = ['regular', 'ming', 'gothic', 'running', 'cursive', 'clerical', 'seal', 'unassessed']
const FINE_STYLE_SET = new Set(FINE_STYLES)
const STYLE_ALIASES = {
  formal: ['regular', 'ming', 'gothic', 'clerical', 'seal'],
  printed: ['ming', 'gothic'],
  mixed: ['unassessed'],
}
const GROUP_OF = Object.fromEntries(Object.entries(STYLES_IN).flatMap(([group, kinds]) => kinds.map(kind => [kind, group])))
/** A crop's canonical fine style. */
export function fineStyleOf(item) {
  const s = typeof item === 'string' ? item : item?.style
  if (!s || s === 'mixed') return 'unassessed'
  if (FINE_STYLE_SET.has(s)) return s
  if (s === 'formal') return 'regular'
  if (s === 'printed') return 'ming'
  return 'unassessed'
}
/**
 * A crop's place in the order: its style group's index. A crop that states no style is unjudged; a
 * style missing from `STYLES_IN` is formal, as migration 0035's `style_order` files it.
 */
export const styleRank = item => STYLE_GROUPS.indexOf(item?.style == null ? 'unassessed' : GROUP_OF[item.style] ?? 'formal')
/** Parse a URL `style` parameter (single or comma-separated fine styles, or legacy group aliases) into a canonical ordered list; empty means all. */
export function parseStyleParam(value) {
  if (!value || value === 'all') return []
  const picked = new Set()
  for (const raw of String(value).split(',')) {
    const term = raw.trim()
    if (!term) continue
    if (FINE_STYLE_SET.has(term)) picked.add(term)
    else if (STYLE_ALIASES[term]) for (const s of STYLE_ALIASES[term]) picked.add(s)
  }
  const ordered = FINE_STYLES.filter(s => picked.has(s))
  return ordered.length === FINE_STYLES.length ? [] : ordered
}
/** Canonical comma-separated URL parameter for a list of fine styles, or '' for all. */
export function formatStyleParam(list) {
  const picked = new Set(list.filter(s => FINE_STYLE_SET.has(s)))
  const ordered = FINE_STYLES.filter(s => picked.has(s))
  return !ordered.length || ordered.length === FINE_STYLES.length ? '' : ordered.join(',')
}
/** Toggle one fine style in a multi-select `style` parameter; selecting every available style resets to '' (all). */
export function toggleStyleParam(current, style, available = FINE_STYLES) {
  if (!FINE_STYLE_SET.has(style)) return styleParam(current)
  const picked = new Set(parseStyleParam(current))
  if (picked.has(style)) picked.delete(style)
  else picked.add(style)
  const avail = available.filter(s => FINE_STYLE_SET.has(s))
  if (!picked.size || (avail.length > 1 && avail.every(s => picked.has(s)))) return ''
  return formatStyleParam([...picked])
}
/** Toggle one style group in a `style` parameter, as the whole groups it names (a fine style stands for its
 *  group); picking every group available resets to '' (all). */
export function toggleStyleGroup(current, group, available = STYLE_GROUPS) {
  if (!STYLES_IN[group]) return styleParam(current)
  const picked = parseStyleParam(current)
  const on = new Set(STYLE_GROUPS.filter(g => STYLES_IN[g].some(s => picked.includes(s))))
  on.has(group) ? on.delete(group) : on.add(group)
  const avail = available.filter(g => STYLES_IN[g])
  if (!on.size || (avail.length > 1 && avail.every(g => on.has(g)))) return ''
  return formatStyleParam([...on].flatMap(g => STYLES_IN[g]))
}
/** The style groups a `style` parameter's fine styles fall in (`cursive,formal`), or '' for all of them: what a listing counted by group filters on. */
export function styleGroupsOf(value) {
  const picked = parseStyleParam(value)
  const groups = STYLE_GROUPS.filter(g => STYLES_IN[g].some(s => picked.includes(s)))
  return !groups.length || groups.length === STYLE_GROUPS.length ? '' : groups.join(',')
}
/** A `style` parameter widened to the whole groups its fine styles fall in: what a listing counted by group shows. */
export function styleWholeGroups(value) {
  const groups = styleGroupsOf(value)
  return groups ? formatStyleParam(groups.split(',').flatMap(g => STYLES_IN[g])) : ''
}
/** Normalized fine-style parameter an address may name (`ming,regular`), or '' for all of them. */
export const styleParam = value => formatStyleParam(parseStyleParam(value))
/** Whether `item` matches a URL `style` filter (empty means all styles match). */
export function matchesStyleFilter(item, value) {
  const wanted = parseStyleParam(value)
  return !wanted.length || wanted.includes(fineStyleOf(item))
}
