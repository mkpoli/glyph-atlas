// The inspector over SvelteKit's history, as `kit/src/runtime/client/client.js` keeps it: a shallow entry
// remembers the URL of the page beneath, Back from another page loads that page and gives `page.state`
// back before `afterNavigate`, and a reload starts with an empty `page.state`.
import { afterAll, beforeEach, describe, expect, it, mock } from 'bun:test'

const globals = ['$state', 'history', 'location', 'document', 'sessionStorage'].map(name => [name, Object.getOwnPropertyDescriptor(globalThis, name)])
const define = (name, value) => Object.defineProperty(globalThis, name, { value, configurable: true, writable: true })
define('$state', Object.assign(value => value, { raw: value => value }))

const page = { url: null, params: {}, data: {}, state: {} }
let entries, at, storage, inspector
const ORIGIN = 'https://atlas.local', STATES = 'sveltekit:states'
const here = () => entries[at]
const write = (url, state, push) => {
  const entry = { address: new URL(url, ORIGIN), page: page.url, nav: here().nav, state: structuredClone(state) }
  if (push) entries = [...entries.slice(0, ++at), entry]
  else entries[at] = entry
  page.state = entry.state
}
mock.module('$app/state', () => ({ page }))
mock.module('$app/navigation', () => ({ pushState: (url, state) => write(url, state, true), replaceState: (url, state) => write(url, state, false) }))
mock.module('./i18n.svelte.js', () => ({ t: key => key, localize: path => '/zh-Hans' + (path === '/' ? '' : path),
  delocalize: path => ({ tag: 'zh-Hans', path: path.replace(/^\/zh-Hans/, '') || '/' }) }))
const { createInspector } = await import('./inspector.svelte.js')
const { rewriteAddress } = await import('./listAddress.js')
const { advanceFrom } = await import('./inspectQueue.js')
const { shouldClearReturn } = await import('./cropReturn.js')
afterAll(() => { for (const [name, was] of globals) if (was) Object.defineProperty(globalThis, name, was); else delete globalThis[name] })

/** Load the page of an entry, as `navigate` does, then run the layout's `afterNavigate`. */
function arrive(type, state) {
  const { pathname } = page.url, crop = /\/crop\/(.+)$/.exec(pathname)?.[1]
  page.params = crop ? { id: decodeURIComponent(crop) } : {}
  page.data = crop ? { record: { id: page.params.id, source_id: 'src-' + page.params.id } } : pathname.includes('/pages/') ? { record: { id: 'page' } } : {}
  page.state = state
  inspector.track()
  inspector.arrived(type)
  if (shouldClearReturn(location.pathname.replace(/^\/zh-Hans/, '') || '/')) inspector.finish()
  inspector.settle()
  inspector.track()
}
let navs = 0
function follow(url) {
  page.url = new URL(url, ORIGIN)
  entries = [...entries.slice(0, ++at), { address: page.url, page: page.url, nav: ++navs, state: {} }]
  arrive('link', here().state)
}
function go(delta) {
  const from = here().nav
  at += delta
  if (here().nav === from) { page.state = here().state; inspector.settle(); inspector.track(); return }
  page.url = here().page
  arrive('popstate', here().state)
}
function reload() {
  inspector = createInspector()
  page.url = here().address
  here().page = page.url
  here().nav = ++navs
  arrive('enter', {})
}
/** What the layout does with a save while "save & view next" is on. */
function save({ skipReviewed = false } = {}) {
  inspector.track()
  const { queue, index, anchor } = inspector.place, id = inspector.shown.id
  const next = advanceFrom(queue, { index, anchor }, { skipReviewed })
  inspector.reviewed(id)
  inspector.update?.(id, {}, 'saved')
  if (next < 0) return null
  inspector.stepTo(next)
  inspector.track()
  return inspector.shown.id
}
const LIST = '/zh-Hans?work=jiyun-song%3A1', PAGE = '/zh-Hans/pages/jiyun-song%3A16?crop=b'
const list = ['a', 'b', 'c', 'd', 'e'].map(id => ({ id }))

beforeEach(() => {
  storage = new Map(); navs = 0; at = 0
  page.url = new URL(LIST, ORIGIN); page.params = {}; page.data = {}; page.state = {}
  entries = [{ address: page.url, page: page.url, nav: 0, state: {} }]
  define('sessionStorage', { getItem: k => storage.get(k) ?? null, setItem: (k, v) => storage.set(k, v), removeItem: k => storage.delete(k) })
  define('history', { back: () => go(-1), go: delta => go(delta), get state() { return { [STATES]: here().state } } })
  define('location', { get pathname() { return here().address.pathname }, get search() { return here().address.search }, origin: ORIGIN })
  define('document', { activeElement: null, referrer: '' })
  inspector = createInspector()
  arrive('enter', {})
})

describe('a list its view loads a page at a time', () => {
  it('takes in the rows loaded since the crop was opened, and asks for more only while the view has them', () => {
    const rows = [{ id: 'a' }, { id: 'b' }]
    let asked = 0, ending = false
    inspector.inspect('b', rows, null, null, { items: () => rows, more: () => !ending, load: () => { if (ending) return false; asked++; return true } })
    expect(inspector.place.queue.map(item => item.id)).toEqual(['a', 'b'])
    expect(inspector.growing).toBe(true)
    expect(inspector.more()).toBe(true)
    rows.push({ id: 'c' })
    expect(inspector.place.queue.map(item => item.id)).toEqual(['a', 'b', 'c'])
    inspector.stepTo(2)
    expect(location.pathname).toBe('/zh-Hans/crop/c')
    ending = true
    expect([inspector.growing, inspector.more(), asked]).toEqual([false, false, 1])
  })

  it('stops following once the reader leaves for another page', () => {
    const rows = [{ id: 'a' }]
    inspector.inspect('a', rows, null, null, { items: () => rows, more: () => true, load: () => true })
    follow(PAGE)
    expect([inspector.growing, inspector.more()]).toEqual([false, false])
  })
})

describe('a save goes on to the next crop', () => {
  it('straight from the list', () => {
    inspector.inspect('b', list)
    expect([save(), save()]).toEqual(['c', 'd'])
    expect(location.pathname).toBe('/zh-Hans/crop/d')
  })

  it('after Back from the whole page, though the navigation lands on the list beneath the crop', () => {
    inspector.inspect('b', list)
    follow(PAGE)
    expect(inspector.shown).toBe(null)
    go(-1)
    expect(page.url.pathname).toBe('/zh-Hans')
    expect(save()).toBe('c')
    follow(PAGE); go(-1)
    expect(save()).toBe('d')
    inspector.close()
    expect(location.pathname + location.search).toBe(LIST)
    expect(inspector.shown).toBe(null)
  })

  it('past the crops reviewed before and since, after the detour', () => {
    inspector.inspect('a', [{ id: 'a' }, { id: 'b' }, { id: 'c', state: 'checked' }, { id: 'd' }])
    inspector.reviewed('b')
    follow(PAGE); go(-1)
    expect(save({ skipReviewed: true })).toBe('d')
  })

  it('after a crop of the whole page was opened there, and closed or left open', () => {
    for (const leave of [() => inspector.close(), () => go(-1)]) {
      inspector.inspect('b', list)
      follow(PAGE)
      inspector.inspect('x', [{ id: 'x' }, { id: 'b' }, { id: 'y' }])
      leave()
      go(-1)
      expect(save()).toBe('c')
      inspector.close()
    }
  })

  it('after a reload of the crop, of a crop stepped to, and of the whole page', () => {
    inspector.inspect('a', list)
    reload()
    expect(save()).toBe('b')
    reload()
    expect(save()).toBe('c')
    follow(PAGE); reload(); go(-1)
    expect(save()).toBe('d')
  })

  it('from an older entry once a reload has begun its lists again', () => {
    inspector.inspect('b', list)
    follow(PAGE); reload()
    inspector.inspect('x', [{ id: 'x' }, { id: 'b' }, { id: 'y' }])
    go(-1); go(-1)
    expect(save()).toBe('c')
  })

  it('from a crop page reached by a link from the whole page', () => {
    inspector.inspect('b', list)
    follow(PAGE); follow('/zh-Hans/crop/b')
    expect(save()).toBe('c')
  })

  it('from a neighbour the list does not hold, back to the crop it was reached from', () => {
    inspector.inspect('b', list)
    inspector.visit('n1'); inspector.visit('n2')
    expect(save()).toBe('b')
    expect(save()).toBe('c')
    inspector.visit('n1')
    reload()
    expect(save()).toBe('c')
  })

  it('from a crop that opened under another id', () => {
    inspector.inspect('b', list)
    inspector.replaced('b2', 'src-b2')
    follow(PAGE); go(-1)
    expect(save()).toBe('c')
    expect(inspector.place.queue[1].reviewed).toBe(true)
  })

  it('though the list reads itself again and rewrites its address on hearing of the save', () => {
    inspector.inspect('b', list, () => rewriteAddress('/zh-Hans/chronology/U+6771', {}))
    expect(save()).toBe('c')
    expect(location.pathname).toBe('/zh-Hans/crop/c')
    inspector.close()
    expect(rewriteAddress('/zh-Hans/chronology/U+6771', {})).toBe(true)
    expect(location.pathname).toBe('/zh-Hans/chronology/U+6771')
  })

  it('on Forward to a crop that was closed', () => {
    inspector.inspect('b', list)
    inspector.close()
    go(1)
    expect(save()).toBe('c')
  })

  it('steps Back through visited neighbour crops and closes straight back to the list', () => {
    inspector.inspect('b', list)
    inspector.visit('n1')
    inspector.visit('n2')
    expect(location.pathname).toBe('/zh-Hans/crop/n2')
    go(-1)
    expect(location.pathname).toBe('/zh-Hans/crop/n1')
    expect(inspector.shown?.id).toBe('n1')
    go(-1)
    expect(location.pathname).toBe('/zh-Hans/crop/b')
    expect(inspector.shown?.id).toBe('b')
    // Visit two neighbours again and close straight back to the list in one action.
    inspector.visit('n1')
    inspector.visit('n2')
    inspector.close()
    expect(location.pathname + location.search).toBe(LIST)
    expect(inspector.shown).toBe(null)
  })
})

describe('a crop of no list has nowhere to go on to', () => {
  it('at the end of the list, or opened alone', () => {
    inspector.inspect('e', list)
    expect(save()).toBe(null)
    inspector.close()
    inspector.inspect('b')
    expect(save()).toBe(null)
  })

  it('opened by a link once the review ended', () => {
    inspector.inspect('b', list)
    follow('/zh-Hans/history'); follow('/zh-Hans/crop/b')
    expect(save()).toBe(null)
  })
})
