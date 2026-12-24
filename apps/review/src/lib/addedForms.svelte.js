import { normaliseParts } from '../../../cloudflare/src/customParts.ts'
import { indexAdded } from './addedForms.js'

// The component forms readers added to the IDS editor's lists. Read when an editor opens, and again
// when somebody else is signed in, since the list marks the forms the reader may take away.
let current = $state.raw(new Map()), rows = [], reads = 0, saves = 0

function hold(list) { rows = list; current = indexAdded(list) }

export const addedFormsOf = part => current.get(part) ?? []

/** Read the list afresh; one that a save or a later read overtook is dropped, and after a save read again. */
export async function loadAddedForms() {
  const read = ++reads, before = saves
  try {
    const response = await fetch('/api/component-forms')
    if (!response.ok) return
    const { forms } = await response.json()
    if (read !== reads) return
    if (saves !== before) return loadAddedForms()
    hold(forms.map(row => ({ ...row, base: normaliseParts(row.base), form: normaliseParts(row.form) })))
  } catch { /* The next editor opened reads it. */ }
}

/** Add a form to a component, or take it away. */
export async function setAddedForm(base, form, added) {
  const response = await fetch('/api/component-forms', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ base, form, added }) })
  if (!response.ok) throw Object.assign(new Error(response.statusText), { status: response.status })
  const saved = await response.json()
  saves++
  const row = { base: normaliseParts(saved.base), form: normaliseParts(saved.form), mine: true }
  // The saved spelling may differ from the one typed.
  const others = rows.filter(had => had.base !== row.base || had.form !== row.form)
  hold(saved.added ? [...others, row] : others)
}
