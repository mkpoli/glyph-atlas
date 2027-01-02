import { sealsLast } from './cardTiers.js'
import { formsOf, sortForms } from './formOffers.js'
import { isFigure } from './mjFigures.js'

// The forms a crop of a grapheme (字種) with no character of its own may be, from what the site answers of the
// whole grapheme (`layers.graphemeForms`) and the figures the client holds of each member.

const pointOf = char => [...char].map(c => 'U+' + c.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')).join(' ')
// The language whose fonts draw a BabelStone region's shape (U+6236 戶 is drawn as 戸 under `ja`).
const REGION_LANG = { G: 'zh-Hans', H: 'zh-HK', M: 'zh-MO', T: 'zh-Hant', J: 'ja', K: 'ko', P: 'ko-KP', V: 'vi' }
export const langOf = regions => [...regions].map(region => REGION_LANG[region]).find(Boolean) ?? ''

/**
 * The bar of a grapheme: `chips`, the members in the order they are to stand (`focal` first, the characters
 * its source names it by, and the small seal characters last), each followed by its registered figures
 * (`figures`, by member) and its regional shapes; then the variants of any member, those of a focal one
 * first, and the forms the grapheme's crops carry. Every chip names the member choosing it assigns
 * (`base`): itself, a figure's or a shape's own, and none for a shape two members share, a character
 * outside the grapheme or a description of none. What stands for a form the bar leaves out is in `alike`,
 * as `sortForms` sets it apart member by member. `related` and `derived` are the focal members', for the picker, `bases` each
 * offered form's base and `shaped` the members with regional shapes on the bar.
 */
export function graphemeChips(found, figures, focal = []) {
  const family = found.members.map(member => member.char), own = new Set(family)
  const first = [...new Set([...focal, found.head])].filter(char => own.has(char))
  const ordered = sealsLast([...first.map(char => found.members.find(member => member.char === char)), ...found.members.filter(member => !first.includes(member.char))])
  const sorted = new Map(ordered.map(member => [member.char, sortForms(member.char, figures.get(member.char) ?? [], member.shapes)]))
  const twins = new Set([...sorted.values()].flatMap(forms => forms.alike.chars).filter(char => !first.includes(char)))
  const figure = (member, { char, mj, ids }) => ({ char, code_point: pointOf(char), script: '', mj, ...(ids ? { ids } : {}), base: member.char, of: member.char })
  const shape = (member, { text, regions, base }) => ({ char: text, code_point: null, script: '', encoded: false, regions, lang: langOf(regions), base, of: base })
  const entry = member => ({ char: member.char, code_point: member.code_point, script: member.script ?? '', base: member.char, of: member.char })
  const alike = ordered.flatMap(member => {
    const apart = sorted.get(member.char).alike
    return [...apart.figures.map(each => figure(member, each)), ...apart.shapes.map(each => shape(member, each)), ...twins.has(member.char) ? [entry(member)] : []]
  })
  const apart = new Set([...alike.map(form => form.char), ...ordered.flatMap(member => sorted.get(member.char).alike.described ?? [])])
  const ofFocal = row => row.via.some(char => first.includes(char))
  const outside = row => ({ char: row.char, code_point: row.code_point, script: '', base: null, of: null })
  const carried = form => ({
    char: form.char,
    code_point: null,
    script: 'han',
    lang: '',
    base: isFigure(form.char) && own.has([...form.char][0]) ? [...form.char][0] : null,
    of: null,
    ...(form.count != null ? { count: form.count } : {}),
    ...(form.corpus_count != null ? { corpus_count: form.corpus_count } : {}),
    ...(form.checked_count != null ? { checked_count: form.checked_count } : {}),
    ...(form.flagged_count != null ? { flagged_count: form.flagged_count } : {}),
  })
  const seen = new Set()
  const chips = [
    ...ordered.filter(member => !twins.has(member.char)).flatMap(member => [entry(member),
      ...sorted.get(member.char).figures.map(each => figure(member, each)), ...sorted.get(member.char).shapes.map(each => shape(member, each))]),
    ...[...found.variants.filter(ofFocal), ...found.variants.filter(row => !ofFocal(row))].filter(row => !apart.has(row.char)).map(outside),
    ...found.forms.filter(form => !apart.has(form.char)).map(carried),
  ].filter(chip => !seen.has(chip.char) && seen.add(chip.char))
  const bases = new Map([...alike, ...chips].map(chip => [chip.char, chip.base]))
  const picked = rows => rows.filter(row => ofFocal(row) && !seen.has(row.char) && !apart.has(row.char))
  return { of: found.head, chips, alike, family, bases, focal: first, apart: [...apart],
    shaped: ordered.filter(member => chips.some(chip => chip.regions && chip.of === member.char)).map(member => member.char),
    related: picked(found.related).map(outside),
    derived: picked(found.derived).map(row => ({ ...outside(row), encoded: row.encoded, routes: [row.route.map(([was, became]) => ({ was, became }))] })) }
}

/** A bar no form has been read for. */
export const NO_FORMS = { members: [], variants: [], related: [], derived: [], alike: [] }
/** What a crop's bar is read for, as one string: its character `char`, or with no character of its own (`whole`) the
 *  crop itself, and the characters its source names its grapheme by (`focal`). */
export const barKey = (id, char, whole, focal) => JSON.stringify(whole ? [char, id, focal] : [char])
const alone = char => ({ ...NO_FORMS, of: char, chips: [{ char, code_point: pointOf(char), script: '', base: char, of: char }], family: [char], bases: new Map([[char, char]]), focal: [char], shaped: [] })
/** What a crop's bar lists of the forms last read (`offered`): those read for its `key`, or until then its character
 *  `char` alone. A crop with no character (`whole`) lists nothing until then, and is not `ready`: what choosing a
 *  form assigns is not known. One given another character (`subject`) lists that character until then. */
export function listedOf(offered, key, char, whole, subject = null) {
  const read = offered.key === key
  return { ready: read || !whole, listed: read ? offered : subject ? alone(subject) : { ...NO_FORMS, members: whole ? [] : [{ char }] } }
}

/** Whether a form has recorded crop/corpus attestations, or carries no count metadata. */
export function isAttestedForm(form) {
  if (!form || (form.count == null && form.corpus_count == null)) return true
  return (form.count ?? 0) + (form.corpus_count ?? 0) > 0
}

/** Whether a 構形 group contains at least one attested form. */
export const isAttestedGroup = group => formsOf(group).some(isAttestedForm)

/** The 構形 groups a bar shows, and those it folds away: every group with a form in `keep` or a 構形
 *  in `structures` (by id) is always kept; when `attestedOnly` is set, unattested non-kept groups are
 *  hidden; of the remaining groups, as many from the start as fit within `limit` chips and `maxGroups`
 *  groups are shown, whole. */
export function foldGroups(groups, { keep = new Set(), structures = new Set(), limit = 40, attestedOnly = false, maxGroups = Infinity } = {}) {
  const size = group => formsOf(group).length
  const kept = group => formsOf(group).some(form => keep.has(form.char)) || group.blocks.some(block => structures.has(block.id))
  const candidates = attestedOnly ? groups.filter(group => kept(group) || isAttestedGroup(group)) : groups
  const fitsAll = candidates.length <= maxGroups && candidates.reduce((n, group) => n + size(group), 0) <= limit
  let shown
  if (fitsAll) {
    shown = new Set(candidates)
  } else {
    const keptGroups = candidates.filter(kept)
    let n = keptGroups.reduce((sum, group) => sum + size(group), 0)
    let count = keptGroups.length
    let full = false
    shown = new Set(candidates.filter(group => {
      if (kept(group)) return true
      if (full) return false
      if (count + 1 <= maxGroups && n + size(group) <= limit) {
        n += size(group)
        count += 1
        return true
      }
      full = true
      return false
    }))
  }
  return { shown: groups.filter(group => shown.has(group)), hidden: groups.filter(group => !shown.has(group)) }
}

/**
 * Given measured visual rects `{ top, bottom, groupIndex }` of items inside `.form-chips` in DOM order
 * (`groupIndex` is the 0-based index in `shownGroups`, or `null` for trailing controls like Unknown/Copy),
 * returns `{ rows, fitGroups }` where `rows` is the number of wrapped visual rows and `fitGroups` is the
 * number of leading groups that fit within `maxRows` (or `null` when everything already fits).
 */
export function measureRowFit(items, maxRows = 3) {
  if (!items.length) return { rows: 0, fitGroups: null }
  let rows = 1
  let rowBottom = items[0].bottom
  let totalGroups = 0
  let fitGroups = 0
  let overflowGroup = null
  for (const item of items) {
    if (item.top >= rowBottom - 2) {
      rows += 1
      rowBottom = item.bottom
    } else {
      rowBottom = Math.max(rowBottom, item.bottom)
    }
    if (item.groupIndex != null) {
      if (item.groupIndex + 1 > totalGroups) totalGroups = item.groupIndex + 1
      if (rows <= maxRows && overflowGroup == null) {
        if (item.groupIndex + 1 > fitGroups) fitGroups = item.groupIndex + 1
      } else if (overflowGroup == null) {
        overflowGroup = item.groupIndex
        if (fitGroups > item.groupIndex) fitGroups = item.groupIndex
      }
    }
  }
  if (rows <= maxRows) return { rows, fitGroups: null }
  const next = overflowGroup != null ? fitGroups : Math.max(0, totalGroups - 1)
  return { rows, fitGroups: next }
}
