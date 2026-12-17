import { describe, expect, it } from 'bun:test'
import {
  clearCropReturn,
  consumeCropReturn,
  isCropPath,
  isPagePath,
  relocalizeReturnTarget,
  rememberCropReturn,
  safeReturnTarget,
  shouldClearReturn,
} from './cropReturn.js'

const stripLocale = p => p.replace(/^\/(?:zh-Hans|zh-Hant|en|ja)(?=\/|$)/, '') || '/'

function memoryStorage() {
  const map = new Map()
  return {
    getItem: k => map.get(k) ?? null,
    setItem: (k, v) => map.set(k, String(v)),
    removeItem: k => map.delete(k),
  }
}

describe('cropReturn helpers', () => {
  it('classifies crop and page routes and clears return URLs only outside them', () => {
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
  })

  it('accepts same-origin filtered URLs and rejects unsafe or crop targets', () => {
    expect(safeReturnTarget('/zh-Hans?work=jiyun-song%3A1&reviewed=hide', stripLocale))
      .toBe('/zh-Hans?work=jiyun-song%3A1&reviewed=hide')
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
    expect(relocalizeReturnTarget('/en/review?style=regular', stripLocale, p => (p === '/' ? '/zh-Hans' : '/zh-Hans' + p)))
      .toBe('/zh-Hans/review?style=regular')
  })

  it('remembers, consumes once, and clears across storage and memory fallback', () => {
    const storage = memoryStorage()
    const url = '/zh-Hans?work=jiyun-song%3A1'
    expect(rememberCropReturn(url, stripLocale, storage)).toBe(url)
    expect(consumeCropReturn(stripLocale, storage)).toBe(url)
    expect(consumeCropReturn(stripLocale, storage)).toBeNull()

    rememberCropReturn(url, stripLocale, storage)
    clearCropReturn(storage)
    expect(consumeCropReturn(stripLocale, storage)).toBeNull()

    const brokenStorage = {
      getItem: () => { throw new Error('blocked') },
      setItem: () => { throw new Error('blocked') },
      removeItem: () => { throw new Error('blocked') },
    }
    expect(rememberCropReturn(url, stripLocale, brokenStorage)).toBe(url)
    expect(consumeCropReturn(stripLocale, brokenStorage)).toBe(url)
    expect(consumeCropReturn(stripLocale, brokenStorage)).toBeNull()
  })
})
