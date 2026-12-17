import { getContext, setContext } from 'svelte'
import { pushState, replaceState } from '$app/navigation'
import { page } from '$app/state'
import { delocalize, localize } from './i18n.svelte.js'
import { clearCropReturn, rememberCropReturn } from './cropReturn.js'
import { clearInspectQueue, readInspectQueue, rememberInspectQueue, showing } from './inspectQueue.js'

const KEY = Symbol('inspector')

/** A crop's own page, which draws it over the collection when it is loaded directly. */
export const cropAddress = id => localize('/crop/' + encodeURIComponent(id))

/**
 * The crop inspector every view opens: which crop is shown, the collection it steps through, and who
 * hears about a save. Every view gets the same editor, saving the same way. The layout owns it and draws the dialog; views only call `inspect`.
 *
 * The crop on show is kept in the history entry (`page.state.inspect`) and the address bar shows its
 * page. Opening a crop adds an entry over the list, stepping to another replaces it, and closing goes
 * back to the list's entry, so Back and Forward close and reopen it and the list keeps its scroll.
 * The queue and the callbacks cannot be stored in an entry; they stay here under the key of the
 * `inspect` that set them, and an entry with another key (Forward to a crop opened before) has none.
 */
export function createInspector() {
  const state = $state({ queue: [], key: 0, opening: null, opened: null, standaloneQueue: false })
  let dialog = $state.raw(null)
  let updateItem = null, lastFocus = null, closing = false
  // What this page saved for each crop, so stepping back to one shows the decision it was given.
  const decisions = {}
  const current = () => page.state.inspect?.key === state.key
  function show(id, push) {
    closing = false
    const standalone = !push && (!page.state.inspect || Boolean(page.state.inspect.standalone))
    const entry = { ...page.state, inspect: { id, key: state.key, ...(standalone ? { standalone: true } : {}) } }
    if (push) pushState(cropAddress(id), entry)
    else replaceState(cropAddress(id), entry)
  }
  return {
    state,
    /** The crop dialog component, registered synchronously by `/crop/[id]` or lazy-loaded on demand. */
    get dialog() { return dialog },
    registerDialog(component) { if (!dialog) dialog = component },
    /** The crop on show, as `{ id }`, or null. */
    get shown() { return page.state.inspect ?? null },
    get queue() { return current() || (!page.state.inspect && state.standaloneQueue) ? state.queue : [] },
    indexFor(target) { return target ? this.queue.findIndex(item => showing(item, target)) : -1 },
    get index() { return this.indexFor(page.state.inspect) },
    // A save may land after the inspector has closed; until another crop is opened or the page changes, it
    // still reaches the list that opened it.
    get update() { return current() || !page.state.inspect ? updateItem : null },
    /** The problem the crop was opened to fix, for the crop it was opened on. */
    get opening() { return current() && page.state.inspect?.id === state.opened ? state.opening : null },
    /** `update(id, record, how, was)` hears what happened to a crop, and the record it was saved from: `saved` when a write decided it (a review, or
     *  a line correction that moved its label), `changed` for a field (style, reading, word) that leaves the
     *  decision as it was, and `skipped`, with no record, when the reader declined to judge it. `opening` opens it with those problems
     *  chosen, as a round's Bad crop opens the box editor. */
    inspect(id, collection = [], update = null, opening = null) {
      // A crop opened from inside the inspector takes the open one's entry rather than stacking another.
      const open = Boolean(page.state.inspect)
      if (!open) {
        lastFocus = document.activeElement
        if (typeof location !== 'undefined') {
          rememberCropReturn(location.pathname + location.search, p => delocalize(p).path)
        }
      }
      Object.assign(state, { queue: [...collection], key: state.key + 1, opening, opened: id, standaloneQueue: false })
      rememberInspectQueue(collection)
      updateItem = update
      show(id, !open)
    },
    /** Rehydrate the persisted inspect queue after a `/pages/...` detour or reload when the shown crop belongs to it. */
    restore(target) {
      if (!target || this.queue.length) return false
      const saved = readInspectQueue()
      if (!saved.length || saved.findIndex(item => showing(item, target)) < 0) return false
      state.queue = saved
      if (target.key != null) {
        state.key = target.key
        state.standaloneQueue = false
      } else {
        state.standaloneQueue = true
      }
      return true
    },
    step(direction) {
      const item = state.queue[this.index + direction]
      if (item) show(item.id, false)
    },
    stepTo(targetIndex) {
      const item = state.queue[targetIndex]
      if (item) show(item.id, false)
    },
    /** Open a contextual neighbor crop in place without altering the gallery queue or breaking close(). */
    visit(id) {
      closing = false
      const standalone = !page.state.inspect || Boolean(page.state.inspect.standalone)
      const entry = { ...page.state, inspect: { id, key: state.key, ...(standalone ? { standalone: true } : {}) } }
      replaceState(cropAddress(id), entry)
    },
    /** Back to the list's entry; the layout returns the focus once the dialog has gone. */
    close() {
      // A second close before the first Back lands would leave the list too.
      if (!page.state.inspect || closing) return
      closing = true
      clearCropReturn()
      clearInspectQueue()
      history.back()
    },
    /** The crop on show opened as another id (an old one, or a retired crop's replacement); the entry names
     *  the one on screen, `source` its source id, and keeps the id the list asked for. */
    replaced(id, source = null) {
      const inspect = page.state.inspect
      if (inspect) {
        replaceState(cropAddress(id), { ...page.state, inspect: { ...inspect, id, was: inspect.was ?? inspect.id, source } })
      } else replaceState(cropAddress(id), page.state)
    },
    /** A new page has nothing of the last one's to step through. */
    forget() { Object.assign(state, { queue: [], key: state.key + 1, opening: null, opened: null, standaloneQueue: false }); updateItem = null; lastFocus = null },
    /** The entry changed (a close landed, or Forward reopened a crop): a close may go back again. */
    settle() { closing = false },
    restoreFocus() { if (lastFocus?.isConnected) lastFocus.focus() },
    remember(id, decision) { decisions[id] = decision },
    decided(id) { return decisions[id] ?? null },
  }
}

export const provideInspector = inspector => setContext(KEY, inspector)
export const useInspector = () => getContext(KEY)
