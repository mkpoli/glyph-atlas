import { isSeal } from './cardTiers.js'
import { groupForms } from './formOffers.js'

const defaultProposed = (char, by) => isSeal(char) && !by

/**
 * Convert the `cardStructures` items array (`[{ id, label, chars, claimed, folded }]`) into the
 * `structureOf` map `groupForms` expects, so the grouped view renders immediately before a wider
 * `standing()` lookup finishes.
 */
export function structureMapFromComposed(composed = []) {
  return new Map(
    composed.flatMap(group =>
      (group.chars ?? []).map(char => [
        char,
        {
          id: group.id,
          label: group.label,
          by: group.claimed?.[char] ?? null,
          others: [],
          part: (group.folded ?? []).find(part => part.chars.includes(char)) ?? null,
        },
      ]),
    ),
  )
}

/**
 * Merge a grapheme card's forms (`members`, `written`, `described`, `seals`) with the finer forms
 * read from `listGrapheme` (`chips`: registered IVD figures, regional shapes, variants of other
 * members, and carried forms). Card entries keep their counts, links, and relations; a registered
 * figure or regional shape that crops also carry merges its `form` id and counts so it stays linked.
 * Card members set aside in `alike` (such as a twin encoded for a regional shape) remain listed.
 */
export function mergeGraphemeForms({ members = [], written = [], described = [], seals = [] }, further = null) {
  const memberByChar = new Map(members.map(v => [v.char, v]))
  const writtenByChar = new Map(written.map(v => [v.char, v]))
  const describedByChar = new Map(described.map(v => [v.char, v]))
  const sealByChar = new Map(seals.map(v => [v.char, v]))
  const seen = new Set()
  const merged = []
  const push = item => {
    if (!item?.char || seen.has(item.char)) return
    seen.add(item.char)
    merged.push(item)
  }

  if (further?.chips?.length) {
    for (const chip of further.chips) {
      const char = chip.char
      if (memberByChar.has(char)) {
        push({ ...memberByChar.get(char), kind: 'member' })
      } else if (sealByChar.has(char)) {
        push({ ...sealByChar.get(char), kind: 'seal' })
      } else if (writtenByChar.has(char)) {
        push({ ...writtenByChar.get(char), kind: 'written' })
      } else if (chip.mj) {
        push({ ...(describedByChar.get(char) ?? {}), ...chip, kind: 'figure' })
      } else if (chip.regions) {
        push({ ...(describedByChar.get(char) ?? {}), ...chip, kind: 'shape' })
      } else if (describedByChar.has(char)) {
        push({ ...describedByChar.get(char), kind: 'described' })
      } else if (chip.code_point) {
        push({ ...chip, kind: 'variant' })
      } else {
        push({ ...chip, kind: 'described' })
      }
    }
  }

  for (const v of members) push({ ...v, kind: 'member' })
  for (const v of written) push({ ...v, kind: 'written' })
  for (const v of described) push({ ...v, kind: 'described' })
  for (const v of seals) push({ ...v, kind: 'seal' })
  return merged
}

/**
 * Group a grapheme's merged forms under their 構形 and folded sub-structures (`groupForms`),
 * marking proposed seal structures.
 */
export function groupGraphemeForms(entries, structureOf = new Map(), proposed = defaultProposed) {
  return groupForms(entries, { structureOf, proposed })
}
