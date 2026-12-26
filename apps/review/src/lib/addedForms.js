/** The context key under which a crop's form editor hands down the crop on show, as a function. */
export const SHOWN_CROP = 'shown-crop'

/**
 * The added forms of each component. A form is also a way back: it lists its component and the other
 * forms added to that component.
 * @param {{ base: string, form: string, mine?: boolean, evidence?: boolean }[]} list
 */
export function indexAdded(list) {
  const groups = new Map()
  for (const { base, form, mine = false, evidence = false } of list) {
    const added = { char: form, base, mine, ...(evidence ? { evidence } : {}) }
    const held = groups.get(base)
    if (held) held.push(added); else groups.set(base, [added])
  }
  const of = new Map(groups)
  for (const [base, forms] of groups) for (const { char } of forms) {
    const others = [{ char: base }, ...forms.filter(form => form.char !== char)]
    const seen = new Set()
    of.set(char, [...of.get(char) ?? [], ...others].filter(form => form.char !== char && !seen.has(form.char) && seen.add(form.char)))
  }
  return of
}
