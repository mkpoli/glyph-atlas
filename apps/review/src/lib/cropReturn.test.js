import { describe, expect, it } from 'bun:test'
import {
  PERSIST_TTL_MS,
  clearCropReturn,
  consumeCropReturn,
  isBrowseReturnPath,
  isCropPath,
  isPagePath,
  readLastBrowse,
  relocalizeReturnTarget,
  rememberCropReturn,
  rememberLastBrowse,
  safeReturnTarget,
  sameOriginReferrerTarget,
  shouldClearReturn,
} from './cropReturn.js'

const stripLocale = p => p.replace(/^\/(?:zh-Hans|zh-Hant|en|ja|ko)(?=\/|$)/, '') || '/'

function memoryStorage() {
  const map = new Map()
  return {
    getItem: k => map.get(k) ?? null,
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: k => map.delete(k),
    clear: () => map.clear(),
  }
}

describe('cropReturn helpers', () => {
  it('classifies crop, page, and browse routes accurately', () => {
    expect(isCropPath('/crop/6rf0000b')).toBe(true)
    expect(isCropPath('/crop')).toBe(true)
    expect(isCropPath('/crops')).toBe(false)
    expect(isPagePath('/pages/jiyun-song:29')).toBe(true)
    expect(isPagePath('/books/jiyun-song:1')).toBe(false)

    expect(shouldClearReturn('/crop/6rf0000b')).toBe(false)
    expect(shouldClearReturn('/pages/jiyun-song:29')).toBe(false)
    expect(shouldClearReturn('/')).toBe(true)
    expect(shouldClearReturn('/review')).toBe(true)
    expect(shouldClearReturn('/books/jiyun-song:1')).toBe(true)

    expect(isBrowseReturnPath('/')).toBe(true)
    expect(isBrowseReturnPath('/grapheme/U+8492')).toBe(true)
    expect(isBrowseReturnPath('/character/U+8492')).toBe(true)
    expect(isBrowseReturnPath('/form/12')).toBe(true)
    expect(isBrowseReturnPath('/forms/U+8492')).toBe(true)
    expect(isBrowseReturnPath('/structure/42')).toBe(true)
    expect(isBrowseReturnPath('/books/jiyun-song:1')).toBe(true)
    expect(isBrowseReturnPath('/review/U+8492')).toBe(true)
    expect(isBrowseReturnPath('/flagged')).toBe(true)
    expect(isBrowseReturnPath('/favourites')).toBe(true)
    expect(isBrowseReturnPath('/history')).toBe(true)
    expect(isBrowseReturnPath('/sequence/abc')).toBe(true)
    expect(isBrowseReturnPath('/chronology/U+8492')).toBe(true)
    expect(isBrowseReturnPath('/stemma')).toBe(true)

    expect(isBrowseReturnPath('/crop/6rf0000b')).toBe(false)
    expect(isBrowseReturnPath('/pages/jiyun-song:29')).toBe(false)
    expect(isBrowseReturnPath('/sign-in')).toBe(false)
    expect(isBrowseReturnPath('/account')).toBe(false)
    expect(isBrowseReturnPath('/admin')).toBe(false)
    expect(isBrowseReturnPath('/about')).toBe(false)
    expect(isBrowseReturnPath('/privacy')).toBe(false)
    expect(isBrowseReturnPath('/bookshelf')).toBe(false)
  })

  it('accepts same-origin filtered URLs and rejects unsafe or crop targets', () => {
    expect(safeReturnTarget('/zh-Hans?work=jiyun-song%3A1&reviewed=hide', stripLocale))
      .toBe('/zh-Hans?work=jiyun-song%3A1&reviewed=hide')
    expect(safeReturnTarget('/zh-Hans/grapheme/U+8492?style=regular&order=book', stripLocale))
      .toBe('/zh-Hans/grapheme/U+8492?style=regular&order=book')
    expect(safeReturnTarget('/zh-Hans/review?style=regular', stripLocale))
      .toBe('/zh-Hans/review?style=regular')
    expect(safeReturnTarget('/zh-Hans/crop/6rf0000b', stripLocale)).toBeNull()
    expect(safeReturnTarget('/en/../en/crop/6rf0000b', stripLocale)).toBeNull()
    expect(safeReturnTarget('/\\evil.example/path', stripLocale)).toBeNull()
    expect(safeReturnTarget('//evil.example/zh-Hans', stripLocale)).toBeNull()
    expect(safeReturnTarget('https://evil.example/zh-Hans', stripLocale)).toBeNull()
    expect(safeReturnTarget('', stripLocale)).toBeNull()
    expect(safeReturnTarget(null, stripLocale)).toBeNull()
  })

  it('relocalizes a remembered return path to the current locale while keeping its query', () => {
    expect(relocalizeReturnTarget('/en?work=jiyun-song%3A1&reviewed=hide', stripLocale, p => (p === '/' ? '/ja' : '/ja' + p)))
      .toBe('/ja?work=jiyun-song%3A1&reviewed=hide')
    expect(relocalizeReturnTarget('/en/grapheme/U+8492?style=regular', stripLocale, p => (p === '/' ? '/zh-Hans' : '/zh-Hans' + p)))
      .toBe('/zh-Hans/grapheme/U+8492?style=regular')
  })

  it('extracts same-origin browse referrers and rejects external, crop, page, or non-browse referrers', () => {
    const origin = 'https://glyphatlas.org'
    expect(sameOriginReferrerTarget('https://glyphatlas.org/zh-Hans/grapheme/U+8492?style=regular', origin, stripLocale))
      .toBe('/zh-Hans/grapheme/U+8492?style=regular')
    expect(sameOriginReferrerTarget('https://glyphatlas.org/en?work=jiyun-song%3A1', origin, stripLocale))
      .toBe('/en?work=jiyun-song%3A1')
    expect(sameOriginReferrerTarget('https://evil.example/zh-Hans/grapheme/U+8492', origin, stripLocale)).toBeNull()
    expect(sameOriginReferrerTarget('https://glyphatlas.org/zh-Hans/crop/6rf0000b', origin, stripLocale)).toBeNull()
    expect(sameOriginReferrerTarget('https://glyphatlas.org/zh-Hans/pages/jiyun-song:29', origin, stripLocale)).toBeNull()
    expect(sameOriginReferrerTarget('https://glyphatlas.org/zh-Hans/sign-in', origin, stripLocale)).toBeNull()
    expect(sameOriginReferrerTarget('', origin, stripLocale)).toBeNull()
  })

  it('persists last browse URL with TTL and ignores non-browse or corrupt entries', () => {
    const persist = memoryStorage()
    const now = 1_700_000_000_000
    const graphemeUrl = '/zh-Hans/grapheme/U+8492?style=regular&work=jiyun-song%3A1'

    expect(rememberLastBrowse(graphemeUrl, stripLocale, persist, now)).toBe(graphemeUrl)
    expect(readLastBrowse(stripLocale, persist, now + 60_000)).toBe(graphemeUrl)

    // Non-browse routes never overwrite the persisted browse URL
    expect(rememberLastBrowse('/zh-Hans/sign-in', stripLocale, persist, now + 1000)).toBeNull()
    expect(rememberLastBrowse('/zh-Hans/pages/jiyun-song:29', stripLocale, persist, now + 1000)).toBeNull()
    expect(readLastBrowse(stripLocale, persist, now + 60_000)).toBe(graphemeUrl)

    // Expires after TTL
    expect(readLastBrowse(stripLocale, persist, now + PERSIST_TTL_MS + 1)).toBeNull()

    // Corrupt JSON returns null cleanly
    persist.setItem('glyph-atlas:last-browse', '{broken')
    expect(readLastBrowse(stripLocale, persist, now)).toBeNull()

    // Clearing storage clears readLastBrowse immediately
    rememberLastBrowse(graphemeUrl, stripLocale, persist, now)
    persist.clear()
    expect(readLastBrowse(stripLocale, persist, now)).toBeNull()
  })

  it('resolves return target in priority order: sessionStorage -> persisted localStorage -> same-origin referrer', () => {
    const session = memoryStorage()
    const persist = memoryStorage()
    const now = 1_700_000_000_000
    const origin = 'https://glyphatlas.org'

    const persistedUrl = '/zh-Hans/grapheme/U+8492?style=regular&reviewed=hide'
    const referrerUrl = '/zh-Hans/character/U+8492?work=jiyun-song%3A1'
    const sessionUrl = '/zh-Hans?work=jiyun-song%3A1'

    rememberLastBrowse(persistedUrl, stripLocale, persist, now)
    rememberCropReturn(sessionUrl, stripLocale, session, persist, now)
    // rememberCropReturn also updated localStorage to sessionUrl; reset persist to persistedUrl to test precedence
    rememberLastBrowse(persistedUrl, stripLocale, persist, now)

    // 1. sessionStorage wins over localStorage and referrer, and is consumed
    expect(consumeCropReturn(stripLocale, session, {
      persistStorage: persist,
      referrer: origin + referrerUrl,
      origin,
      now,
    })).toBe(sessionUrl)

    // 2. Once sessionStorage is empty, fresh persisted localStorage wins over a stale SPA document.referrer
    // and remains available for repeated closes
    expect(consumeCropReturn(stripLocale, session, {
      persistStorage: persist,
      referrer: origin + referrerUrl,
      origin,
      now,
    })).toBe(persistedUrl)
    expect(consumeCropReturn(stripLocale, session, {
      persistStorage: persist,
      referrer: origin + '/zh-Hans/pages/jiyun-song:29',
      origin,
      now,
    })).toBe(persistedUrl)

    // 3. When both sessionStorage and localStorage are empty, same-origin browse referrer still recovers
    persist.clear()
    expect(consumeCropReturn(stripLocale, session, {
      persistStorage: persist,
      referrer: origin + referrerUrl,
      origin,
      now,
    })).toBe(referrerUrl)
  })

  it('prefers newer memory fallback when localStorage write fails (quota exceeded) but reads still succeed', () => {
    const backing = memoryStorage()
    const now = 1_700_000_000_000
    rememberLastBrowse('/zh-Hans?work=old', stripLocale, backing, now)
    const quotaStorage = {
      getItem: k => backing.getItem(k),
      setItem: () => { throw new Error('QuotaExceededError') },
      removeItem: k => backing.removeItem(k),
    }
    rememberLastBrowse('/zh-Hans?work=new', stripLocale, quotaStorage, now + 10)
    expect(readLastBrowse(stripLocale, quotaStorage, now + 20)).toBe('/zh-Hans?work=new')
    // Reset memory fallback via a successful write
    rememberLastBrowse('/zh-Hans?work=reset', stripLocale, backing, now + 30)
  })

  it('survives broken sessionStorage and localStorage via memory fallbacks', () => {
    const brokenStorage = {
      getItem: () => { throw new Error('blocked') },
      setItem: () => { throw new Error('blocked') },
      removeItem: () => { throw new Error('blocked') },
    }
    const url = '/zh-Hans/grapheme/U+8492?work=jiyun-song%3A1'
    const now = 1_700_000_000_000

    expect(rememberCropReturn(url, stripLocale, brokenStorage, brokenStorage, now)).toBe(url)
    expect(consumeCropReturn(stripLocale, brokenStorage, {
      persistStorage: brokenStorage,
      referrer: '',
      origin: '',
      now,
    })).toBe(url)
    // Even after session fallback is consumed, persisted memory fallback still recovers
    expect(consumeCropReturn(stripLocale, brokenStorage, {
      persistStorage: brokenStorage,
      referrer: '',
      origin: '',
      now,
    })).toBe(url)
    clearCropReturn(brokenStorage)
  })
})
