import { normaliseParts } from '../../../cloudflare/src/customParts.ts'
import { indexAdded } from './addedForms.js'
import { signedInUser } from './session.svelte.js'

// The component forms readers added to the IDS editor's lists. Read when an editor opens, and again
// when somebody else is signed in, since the list marks the forms the reader may take away.
let current = $state.raw(new Map()), rows = [], reader, reading = null

function hold(list) { rows = list; current = indexAdded(list) }

export const addedFormsOf = part => current.get(part) ?? []

export function loadAddedForms() {
  const id = signedInUser()?.id ?? null
  if (reading && reader === id) return reading
  reader = id
  const asked = fetch('/api/component-forms').then(async response => {
    if (!response.ok) throw new Error(response.statusText)
    const { forms } = await response.json()
    if (reading === asked) hold(forms.map(row => ({ ...row, base: normaliseParts(row.base), form: normaliseParts(row.form) })))
  }).catch(() => { if (reading === asked) reading = null })
  reading = asked
  return asked
}

/** Add a form to a component, or take it away. */
export async function setAddedForm(base, form, added) {
  const response = await fetch('/api/component-forms', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ base, form, added }) })
  if (!response.ok) throw Object.assign(new Error(response.statusText), { status: response.status })
  const saved = await response.json()
  const row = { base: normaliseParts(saved.base), form: normaliseParts(saved.form), mine: true }
  // The saved spelling may differ from the one typed.
  const others = rows.filter(had => had.base !== row.base || had.form !== row.form)
  hold(saved.added ? [...others, row] : others)
}
