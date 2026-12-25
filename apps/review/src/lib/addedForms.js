/**
 * The added forms of each component. A form is also a way back: it lists its component and the other
 * forms added to that component.
 * @param {{ base: string, form: string, mine?: boolean }[]} list
 */
export function indexAdded(list) {
  const groups = new Map()
  for (const { base, form, mine = false } of list) {
    const held = groups.get(base)
    if (held) held.push({ char: form, base, mine }); else groups.set(base, [{ char: form, base, mine }])
  }
  const of = new Map(groups)
  for (const [base, forms] of groups) for (const { char } of forms) {
    const others = [{ char: base }, ...forms.filter(form => form.char !== char)]
    const seen = new Set()
    of.set(char, [...of.get(char) ?? [], ...others].filter(form => form.char !== char && !seen.has(form.char) && seen.add(form.char)))
  }
  return of
}
