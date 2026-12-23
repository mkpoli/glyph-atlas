// What a gallery showed when the reader left it, kept in this tab's memory so Back returns to the same
// crops in the same places, with the page's scroll position restored over them. A link or a reload opens
// the gallery afresh: only a Back or Forward navigation (`popstate`) reads what was kept here.
//
// Views are kept by history entry (SvelteKit's index in `history.state`), so two visits to the same
// address keep a view each. Any write the site is sent drops them all: what they show may have changed.
const HISTORY_INDEX = 'sveltekit:history'
const views = new Map()
let returning = false

/** The history entry the browser is on. */
export const entry = () => typeof history === 'undefined' ? null : history.state?.[HISTORY_INDEX] ?? null

/** Called before every navigation, with SvelteKit's navigation type. */
export function noteNavigation(type) { returning = type === 'popstate' }

/** Called after every navigation that is not Back or Forward: the entries past the one it reached were
 *  left behind, and their numbers are given again. */
export function noteArrival(type) {
  if (type === 'popstate' || type === 'enter') return
  const at = entry()
  if (at != null) for (const key of [...views.keys()]) if (key >= at) views.delete(key)
}

/** Called on every write to the site. */
export function noteWrite() { views.clear() }

/** Keeps what the gallery shows under each of `entries`; `null` keeps nothing there, dropping what was. */
export function keepView(entries, state) {
  for (const key of new Set(entries)) {
    if (key == null) continue
    views.delete(key)
    if (state) views.set(key, state)
  }
  // A visit holds a handful of galleries; the oldest go first.
  while (views.size > 8) views.delete(views.keys().next().value)
}

/** What the gallery on the current history entry showed, when the reader came back to it. */
export function keptView() { return returning ? views.get(entry()) ?? null : null }

const EDITED_KEY = 'glyph-atlas:edited-crops'
const editedMemory = new Set()

/** Record a crop id edited in the inspector so a restored Explore snapshot refreshes it immediately. */
export function rememberEditedCrop(id) {
  if (!id) return
  editedMemory.add(id)
  while (editedMemory.size > 32) editedMemory.delete(editedMemory.values().next().value)
  try {
    if (typeof sessionStorage !== 'undefined') sessionStorage.setItem(EDITED_KEY, JSON.stringify([...editedMemory]))
  } catch { /* ignore */ }
}

/** Read and clear crop ids edited since the last Explore view sync. */
export function consumeEditedCrops() {
  const out = new Set(editedMemory)
  editedMemory.clear()
  try {
    if (typeof sessionStorage !== 'undefined') {
      const raw = sessionStorage.getItem(EDITED_KEY)
      sessionStorage.removeItem(EDITED_KEY)
      if (raw) for (const id of JSON.parse(raw)) if (typeof id === 'string') out.add(id)
    }
  } catch { /* ignore */ }
  return [...out]
}
