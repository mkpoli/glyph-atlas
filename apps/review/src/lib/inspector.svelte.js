import { getContext, setContext } from 'svelte'
import { pushState, replaceState } from '$app/navigation'
import { page } from '$app/state'
import { delocalize, localize } from './i18n.svelte.js'
import { clearCropReturn, isCropPath, rememberCropReturn } from './cropReturn.js'
import { createInspectLists, placeIn, showing } from './inspectQueue.js'

const KEY = Symbol('inspector')

/** A crop's own page, which draws it over the collection when it is loaded directly. */
export const cropAddress = id => localize('/crop/' + encodeURIComponent(id))

/** The inspector's state in the browser's own copy of the history entry, which SvelteKit does not give back after a reload. */
const storedEntry = () => typeof history === 'undefined' ? null : history.state?.['sveltekit:states']?.inspect ?? null

/**
 * The crop inspector every view opens: which crop is shown, the collection it steps through, and who
 * hears about a save. Every view gets the same editor, saving the same way. The layout owns it and draws the dialog; views only call `inspect`.
 *
 * The crop on show is kept in the history entry (`page.state.inspect`) and the address bar shows its
 * page. Opening a crop adds an entry over the list, stepping to another replaces it, and closing goes
 * back to the list's entry, so Back and Forward close and reopen it and the list keeps its scroll.
 * The entry names its list by key (`createInspectLists`), so whichever entry is on show, however it was
 * reached, brings the list its crop was opened from. Only the callback belongs to the page: a navigation drops it.
 */
export function createInspector() {
  // `version` moves with the lists, which are plain data. They are read from the browser once the page
  // has hydrated (`live`), since the server cannot know them.
  const state = $state({ version: 0, live: false, linked: false, opening: null, opened: null })
  let dialog = $state.raw(null), reloaded = $state.raw(null)
  let update = null, updateKey = null, lastFocus = null, closing = false
  // A list that goes on past the rows its view has loaded (`follow`): the view's own rows as they grow,
  // whether it has more, and a call for its next page. It belongs to the page, like the callback.
  let follow = null, grownTo = ''
  const lists = createInspectLists()
  // What this page saved for each crop, so stepping back to one shows the decision it was given.
  const decisions = {}
  /** A crop page's own crop, where no entry names one: loaded at its address, or reached by a link. */
  function routed() {
    const { data, state: entry, params, url } = page
    if (!data.record || entry.closed || entry.inspect || !isCropPath(delocalize(url.pathname).path)) return null
    const { key, at } = reloaded ?? {}
    return { id: params.id, was: data.record.id, source: data.record.source_id, ...(key ? { key, at } : {}) }
  }
  const shown = () => page.state.inspect ?? routed()
  /** The list of the crop on show, and the crop's place in it. */
  function place() {
    void state.version
    const target = shown()
    if (!target || !state.live) return { key: null, queue: [], index: -1, anchor: -1 }
    let { key, at } = target, queue = key ? lists.get(key) : null
    if (!queue) {
      const found = lists.find(target)
      if (found && (found.at == null || state.linked)) { ({ key, at } = found); queue = lists.get(key) }
    }
    // Rows the view has loaded since the crop was opened join its list.
    if (queue && follow && key === updateKey) {
      const items = follow.items(), mark = items.length + ':' + (items.at(-1)?.id ?? '')
      if (mark !== grownTo) { grownTo = mark; queue = lists.grow(key, items) ?? queue }
    }
    return { key: key ?? null, queue: queue ?? [], ...placeIn(queue ?? [], { ...target, at }) }
  }
  function show(inspect, push = false) {
    closing = false
    const prevDepth = page.state.inspect ? (page.state.inspect.depth ?? 1) : 0
    const depth = push ? prevDepth + 1 : prevDepth
    const standalone = !push && (!page.state.inspect || Boolean(page.state.inspect.standalone))
    const entry = { ...page.state, inspect: { ...inspect, ...(depth ? { depth } : {}), ...(standalone ? { standalone: true } : {}) } }
    ;(push ? pushState : replaceState)(cropAddress(inspect.id), entry)
  }
  return {
    /** The crop dialog component, registered synchronously by `/crop/[id]` or lazy-loaded on demand. */
    get dialog() { return dialog },
    registerDialog(component) { if (!dialog) dialog = component },
    /** The crop on show, as `{ id }`, or null: the one its entry names, or a crop page's own (`routed`). */
    get shown() { return shown() },
    get routed() { return routed() },
    /** `{ key, queue, index, anchor }`: the list of the crop on show and its place there (`placeIn`). */
    get place() { return place() },
    // A save may land after the inspector has closed; until another crop is opened or the page changes, it
    // still reaches the list that opened it.
    get update() { return !page.state.inspect || page.state.inspect.key === updateKey ? update : null },
    /** Whether the list of the crop on show goes on past its last row, once its view loads more. */
    get growing() { return Boolean(follow && page.state.inspect?.key === updateKey && follow.more()) },
    /** Ask the list's view for its next page; true when one was asked for. */
    more() { return Boolean(follow && page.state.inspect?.key === updateKey && follow.load()) },
    /** The problem the crop was opened to fix, for the crop it was opened on. */
    get opening() { return page.state.inspect && page.state.inspect.key === updateKey && page.state.inspect.id === state.opened ? state.opening : null },
    /** `update(id, record, how, was)` hears what happened to a crop, and the record it was saved from: `saved` when a write decided it (a review, or
     *  a line correction that moved its label), `changed` for a field (style, reading, word) that leaves the
     *  decision as it was, and `skipped`, with no record, when the reader declined to judge it. `opening` opens it with those problems
     *  chosen, as a round's Bad crop opens the box editor. `follows`, from a view that loads its list a page at a time,
     *  is `{ items, more, load }`: its rows now, whether it has more, and a call that loads the next page. */
    inspect(id, collection = [], onupdate = null, opening = null, follows = null) {
      // A crop opened from inside the inspector takes the open one's entry rather than stacking another.
      const open = Boolean(page.state.inspect)
      if (!open) {
        lastFocus = document.activeElement
        rememberCropReturn(location.pathname + location.search, p => delocalize(p).path)
      }
      const key = lists.open(collection, id)
      Object.assign(state, { version: state.version + 1, live: true, opening, opened: id })
      update = onupdate; updateKey = key
      follow = follows; grownTo = ''
      show({ id, key }, !open)
    },
    /** Show the crop at `index` of the list. */
    stepTo(index) {
      const { key, queue } = place(), item = queue[index]
      if (item) show({ id: item.id, key })
    },
    /** Open a contextual neighbour crop in a new history entry so browser Back returns to the previous crop. */
    visit(id) {
      const { key, queue, anchor } = place()
      show({ id, ...(key ? { key } : {}), ...(anchor >= 0 ? { at: queue[anchor].id } : {}) }, true)
    },
    /** The list's crop on show is where the review has got to, should the reader leave for a page and come back by a link. */
    track() {
      const { key, queue, index } = place()
      if (index >= 0) lists.visit(key, queue[index].id)
    },
    /** Crop `id` was reviewed: no list asks for it again. */
    reviewed(id) {
      const target = shown()
      // A crop opened by an old id is saved under its own; its list may hold either.
      lists.review(target && showing({ id }, target) ? { ...target, id } : { id })
      state.version += 1
    },
    /** Back to the list's entry; the layout returns the focus once the dialog has gone. */
    close() {
      // A second close before the first Back lands would leave the list too.
      if (!page.state.inspect || closing) return
      closing = true
      clearCropReturn()
      if (page.state.inspect.key) lists.leave(page.state.inspect.key)
      const depth = page.state.inspect.depth ?? 1
      if (depth > 1 && typeof history.go === 'function') history.go(-depth)
      else history.back()
    },
    /** The crop on show opened as another id (an old one, or a retired crop's replacement); the entry names
     *  the one on screen, `source` its source id, and keeps the id the list asked for. */
    replaced(id, source = null) {
      const inspect = page.state.inspect
      if (inspect) {
        replaceState(cropAddress(id), { ...page.state, inspect: { ...inspect, id, was: inspect.was ?? inspect.id, source } })
      } else replaceState(cropAddress(id), page.state)
    },
    /** A page was reached: the callback and the focus were the last one's. `type` is SvelteKit's navigation type. */
    arrived(type) {
      update = null; updateKey = null; lastFocus = null; follow = null
      reloaded = type === 'enter' ? storedEntry() : null
      Object.assign(state, { version: state.version + 1, live: true, linked: type !== 'enter', opening: null, opened: null })
    },
    /** The reader left the crops and their pages: the next crop page belongs to no list. Entries keep theirs. */
    finish() { lists.end(); state.version += 1 },
    /** The entry changed (a close landed, or Forward reopened a crop): a close may go back again. */
    settle() { closing = false },
    restoreFocus() { if (lastFocus?.isConnected) lastFocus.focus() },
    remember(id, decision) { decisions[id] = decision },
    decided(id) { return decisions[id] ?? null },
  }
}

export const provideInspector = inspector => setContext(KEY, inspector)
export const useInspector = () => getContext(KEY)
