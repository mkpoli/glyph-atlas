import { describe, expect, it, mock } from 'bun:test'

let updatedState = { current: false, check: async () => false }
mock.module('$app/state', () => ({ updated: updatedState }))

const { loadLazyComponent, reloadIfOutdated } = await import('../src/lib/lazyComponent.js')

function memoryStorage() {
  const map = new Map()
  return {
    getItem: k => map.has(k) ? map.get(k) : null,
    setItem: (k, v) => { map.set(k, String(v)) },
  }
}

describe('reloadIfOutdated', () => {
  it('returns false without reloading when app version is current', async () => {
    let reloaded = 0
    const did = await reloadIfOutdated({
      check: async () => false,
      reload: () => { reloaded++ },
      storage: memoryStorage(),
      path: '/en/character/U+6240',
    })
    expect(did).toBe(false)
    expect(reloaded).toBe(0)
  })

  it('reloads once when outdated, then suppresses a second reload within the cooldown window', async () => {
    let reloaded = 0, clock = 1000
    const storage = memoryStorage()
    const opts = {
      check: async () => true,
      reload: () => { reloaded++ },
      storage,
      path: '/en/character/U+6240',
      now: () => clock,
      cooldownMs: 30_000,
    }
    expect(await reloadIfOutdated(opts)).toBe(true)
    expect(reloaded).toBe(1)

    clock = 5000
    expect(await reloadIfOutdated(opts)).toBe(false)
    expect(reloaded).toBe(1)

    clock = 35_000
    expect(await reloadIfOutdated(opts)).toBe(true)
    expect(reloaded).toBe(2)
  })

  it('returns false when version check itself fails', async () => {
    let reloaded = 0
    const did = await reloadIfOutdated({
      check: async () => { throw new Error('offline') },
      reload: () => { reloaded++ },
      storage: memoryStorage(),
      path: '/en/character/U+6240',
    })
    expect(did).toBe(false)
    expect(reloaded).toBe(0)
  })
})

describe('loadLazyComponent', () => {
  it('returns the default export on success', async () => {
    const FakeDialog = () => {}
    const loaded = await loadLazyComponent(async () => ({ default: FakeDialog }))
    expect(loaded).toBe(FakeDialog)
  })

  it('returns named-export modules such as bookHierarchy intact and recovers on retry', async () => {
    const fakeHierarchy = { groupGenreHierarchy: () => [], bookMatchesQuery: () => true }
    let attempts = 0
    const loader = async () => {
      attempts++
      if (attempts === 1) throw new TypeError('Failed to fetch dynamically imported module')
      return fakeHierarchy
    }
    await expect(loadLazyComponent(loader, { onOutdated: async () => false })).rejects.toThrow('Failed to fetch')
    expect(await loadLazyComponent(loader, { onOutdated: async () => false })).toBe(fakeHierarchy)
    expect(attempts).toBe(2)
  })

  it('returns null when a failed import triggers an outdated-version reload', async () => {
    const loaded = await loadLazyComponent(
      async () => { throw new TypeError('Failed to fetch dynamically imported module') },
      { onOutdated: async () => true },
    )
    expect(loaded).toBeNull()
  })

  it('rethrows on transient failure so callers can recover and retry cleanly', async () => {
    const FakeDialog = () => {}
    let attempts = 0
    const loader = async () => {
      attempts++
      if (attempts === 1) throw new TypeError('Failed to fetch dynamically imported module')
      return { default: FakeDialog }
    }
    await expect(loadLazyComponent(loader, { onOutdated: async () => false })).rejects.toThrow('Failed to fetch')
    expect(await loadLazyComponent(loader, { onOutdated: async () => false })).toBe(FakeDialog)
    expect(attempts).toBe(2)
  })

  it('re-fetches a failed preloaded chunk stylesheet on retry', async () => {
    const FakeDialog = () => {}
    const cssUrl = '/_app/immutable/assets/StructureDialog.test.css'
    const appended = []
    let removed = 0
    const brokenLink = {
      href: cssUrl,
      sheet: null,
      getAttribute: attr => attr === 'href' ? cssUrl : null,
      remove: () => { removed++ },
    }
    const fakeDoc = {
      querySelectorAll: () => [brokenLink],
      createElement: () => {
        const listeners = {}
        const el = {
          rel: '',
          crossOrigin: '',
          href: '',
          addEventListener: (ev, fn) => { listeners[ev] = fn },
          emit: ev => listeners[ev]?.(),
        }
        return el
      },
      head: {
        append: el => {
          appended.push(el)
          queueMicrotask(() => el.emit('load'))
        },
      },
    }
    let attempts = 0
    const loader = async () => {
      attempts++
      if (attempts === 1) throw new Error(`Unable to preload CSS for ${cssUrl}`)
      return { default: FakeDialog }
    }
    await expect(loadLazyComponent(loader, { onOutdated: async () => false, doc: fakeDoc })).rejects.toThrow('Unable to preload CSS')
    expect(await loadLazyComponent(loader, { onOutdated: async () => false, doc: fakeDoc })).toBe(FakeDialog)
    expect(removed).toBe(1)
    expect(appended).toHaveLength(1)
    expect(appended[0].href).toBe(cssUrl)
  })
})
