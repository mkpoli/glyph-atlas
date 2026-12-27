import { describe, expect, test } from 'bun:test'
import { foldCjkForSearch } from './cjkSearchFold.js'

describe('foldCjkForSearch', () => {
  test('folds Traditional Chinese, HK/TW variants, and Japanese Shinjitai to matching forms', () => {
    expect(foldCjkForSearch('廣韻')).toBe(foldCjkForSearch('广韵'))
    expect(foldCjkForSearch('広韻')).toBe(foldCjkForSearch('广韵'))
    expect(foldCjkForSearch('龍龕手鏡')).toBe(foldCjkForSearch('龙龛手镜'))
    expect(foldCjkForSearch('說文解字')).toBe(foldCjkForSearch('说文解字'))
    expect(foldCjkForSearch('説文解字')).toBe(foldCjkForSearch('说文解字'))
    expect(foldCjkForSearch('海篇羣玉')).toBe(foldCjkForSearch('海篇群玉'))
    expect(foldCjkForSearch('綫裝')).toBe(foldCjkForSearch('线装'))
    expect(foldCjkForSearch('\uF9D0合')).toBe(foldCjkForSearch('類合'))
    expect(foldCjkForSearch('Cafe\u0301')).toContain(foldCjkForSearch('Cafe'))
    expect(foldCjkForSearch('臺北故宮')).toBe(foldCjkForSearch('台北故宫'))
    expect(foldCjkForSearch('早稲田大学図書館')).toBe(foldCjkForSearch('早稻田大学图书馆'))
    expect(foldCjkForSearch('国立公文書館（内閣文庫）')).toContain(foldCjkForSearch('内阁文库'))
  })

  test('folds Latin case and handles empty or nullish inputs', () => {
    expect(foldCjkForSearch('NAJ 経044')).toBe(foldCjkForSearch('naj 经044'))
    expect(foldCjkForSearch('')).toBe('')
    expect(foldCjkForSearch(null)).toBe('')
    expect(foldCjkForSearch(undefined)).toBe('')
  })
})
