import { isUnassigned, UNRESOLVED } from './identity.js'
import { structureState } from './formState.js'
import { isDescription } from './ids.js'
import { isFigure } from './mjFigures.js'
import { isSeal } from './cardTiers.js'
import { drawnForm } from './drawnForms.js'

const HAN = /^[\p{Script=Han}\u{323B0}-\u{3347F}]/u
const composable = char => HAN.test(char ?? '') || isSeal(char) || isDescription(char) || isFigure(char ?? '') || Boolean(drawnForm(char))

/** The standing form string a crop carries, matching `cropForms.formOf` without pulling in client imports. */
export function cropForm(item) {
  const values = item?.form?.values
  if (values?.length) {
    const standing = values.find(v => v.status !== 'disputed') ?? values[0]
    if (standing?.text || standing?.value) return standing.text ?? standing.value
  }
  if (typeof item?.form === 'string' && item.form) return item.form
  if (structureState(item) === UNRESOLVED || cropBuiltStructure(item)) return ''
  if (isUnassigned(item)) return ''
  return item?.written_character || item?.label || item?.char || ''
}

/** The standing `built_as` structure on a crop, if any (`{ id, label }`). */
export function cropBuiltStructure(item) {
  const values = item?.structure?.values
  if (!values?.length) return null
  const standing = values.find(v => v.status !== 'disputed') ?? values[0]
  return standing?.structure ? { id: standing.structure, label: standing.label ?? standing.structure } : null
}

/** Distinct composable form strings present across `items`, for `standing()` lookup. */
export function cropStructureNames(items = []) {
  const names = new Set()
  for (const item of items) {
    const form = cropForm(item)
    if (form && composable(form)) names.add(form)
  }
  return [...names]
}

/**
 * Group a grapheme gallery's crops into two levels: first by 構形 (`structure`), then by further
 * form (folded layout + written form, IVD figure, or described IDS). Returns a flat list of
 * `{ key, structure, structureStart, layout, form, count, items }` sections ready for `Explore`.
 *
 * Structures containing earlier `memberOrder` forms come first, then by crop count descending, with
 * unstructured crops last. Within a structure, direct forms precede folded layouts, and forms follow
 * `memberOrder`, then crop count descending, with structure-only / unassigned crops last.
 */
export function groupCropsByStructure(items = [], structureOf = new Map(), memberOrder = []) {
  const rank = new Map(memberOrder.map((ch, i) => [ch, i]))
  const rankOf = ch => rank.has(ch) ? rank.get(ch) : Number.MAX_SAFE_INTEGER

  // Map<structureKey, { id, label, unresolved, total, minRank, subgroups: Map<subKey, { layout, form, items }> }>
  const structures = new Map()
  for (const item of items) {
    const form = cropForm(item)
    const found = form ? structureOf.get(form) : null
    const built = !found ? cropBuiltStructure(item) : null
    const unresolved = !found && !built && structureState(item) === UNRESOLVED
    const id = found?.id ?? built?.id ?? (unresolved ? '__unresolved__' : '')
    const label = found?.label ?? built?.label ?? ''
    const layout = found?.part ? { id: found.part.id, label: found.part.label } : null
    const stKey = id || ''
    let group = structures.get(stKey)
    if (!group) {
      group = { id, label, unresolved, total: 0, minRank: Number.MAX_SAFE_INTEGER, subgroups: new Map() }
      structures.set(stKey, group)
    }
    group.total += 1
    if (form) group.minRank = Math.min(group.minRank, rankOf(form))

    const subKey = `${layout?.id ?? ''}\0${form}`
    let sub = group.subgroups.get(subKey)
    if (!sub) {
      sub = { layout, form, items: [] }
      group.subgroups.set(subKey, sub)
    }
    sub.items.push(item)
  }

  const bucketRank = g => g.unresolved ? 1 : g.id ? 0 : 2
  const orderedStructures = [...structures.values()].sort((a, b) => {
    if (bucketRank(a) !== bucketRank(b)) return bucketRank(a) - bucketRank(b)
    if (a.minRank !== b.minRank) return a.minRank - b.minRank
    if (b.total !== a.total) return b.total - a.total
    return a.id < b.id ? -1 : a.id > b.id ? 1 : 0
  })

  const sections = []
  for (const group of orderedStructures) {
    const subs = [...group.subgroups.values()].sort((a, b) => {
      if (Boolean(a.layout) !== Boolean(b.layout)) return a.layout ? 1 : -1
      if (a.layout?.id !== b.layout?.id) return (a.layout?.id ?? '') < (b.layout?.id ?? '') ? -1 : 1
      if (!a.form !== !b.form) return a.form ? -1 : 1
      const ra = rankOf(a.form), rb = rankOf(b.form)
      if (ra !== rb) return ra - rb
      if (b.items.length !== a.items.length) return b.items.length - a.items.length
      return a.form < b.form ? -1 : a.form > b.form ? 1 : 0
    })
    const structure = group.unresolved
      ? { id: '__unresolved__', unresolved: true, count: group.total }
      : group.id ? { id: group.id, label: group.label, count: group.total } : null
    subs.forEach((sub, idx) => {
      sections.push({
        key: `st:${group.id}|${sub.layout?.id ?? ''}|${sub.form}`,
        structure,
        structureStart: idx === 0,
        structureCount: group.total,
        layout: sub.layout,
        form: sub.form,
        count: sub.items.length,
        items: sub.items,
      })
    })
  }
  return sections
}
