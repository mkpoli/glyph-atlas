import { describe, expect, it } from 'bun:test'
import { matchedCodes, rareCode, rareLocale, rareNewUrl, rareRecords, rareRecordUrl } from './rareLink.js'

describe('rareLink', () => {
  it('maps Glyph Atlas locales to Rare Character Compendium locales', () => {
    expect(rareLocale('zh-Hant')).toBe('zh-Hant')
    expect(rareLocale('lzh')).toBe('zh-Hant')
    expect(rareLocale('zh-Hans')).toBe('zh-Hans')
    expect(rareLocale('ja-x-classical')).toBe('ja')
    expect(rareLocale('ko-Kore')).toBe('ko')
    expect(rareLocale('vi-Hani')).toBe('vi')
    expect(rareLocale('unknown')).toBe('en')
  })

  it('returns null for encoded single characters or invalid IDS strings', () => {
    expect(rareNewUrl({ ids: '脫' })).toBeNull()
    expect(rareNewUrl({ ids: '' })).toBeNull()
    expect(rareNewUrl({ ids: '⿰' })).toBeNull()
  })

  it('builds a prefilled /new URL with ids, crop id, and optional parent grapheme', () => {
    expect(rareNewUrl({ ids: '⿰月兊', cropId: '3dh00001', grapheme: '脫', loc: 'zh-Hant' }))
      .toBe('https://rare.glyphatlas.org/zh-Hant/new?atlas_ids=%E2%BF%B0%E6%9C%88%E5%85%8A&atlas_crop=3dh00001&atlas_grapheme=%E8%84%AB')
    expect(rareNewUrl({ ids: '⿱艹𠂉', loc: 'en' }))
      .toBe('https://rare.glyphatlas.org/en/new?atlas_ids=%E2%BF%B1%E8%89%B9%F0%A0%82%89')
  })

  it('omits grapheme when it is an IDS or empty', () => {
    expect(rareNewUrl({ ids: '⿰月兊', grapheme: '⿰月兊', loc: 'ja' }))
      .toBe('https://rare.glyphatlas.org/ja/new?atlas_ids=%E2%BF%B0%E6%9C%88%E5%85%8A')
  })

  it('writes record codes and their pages as the Compendium does', () => {
    expect(rareCode(6441)).toBe('R+1929')
    expect(rareCode(0xA1)).toBe('R+00A1')
    expect(rareRecordUrl('R+1929', 'lzh')).toBe('https://rare.glyphatlas.org/zh-Hant/R+1929')
    expect(matchedCodes([{ id: 6441 }, { id: 6441 }, { id: 0 }, { id: 'x' }, null])).toEqual(['R+1929'])
    expect(matchedCodes({ error: 'x' })).toEqual([])
  })

  it('reads the records of a description once, and asks again after a failure', async () => {
    const asked = []
    let up = false
    const read = async url => {
      asked.push(url)
      return up ? Response.json([{ id: 6441, ids: '⿰石解' }]) : new Response('', { status: 503 })
    }
    expect(await rareRecords('石', read)).toEqual([])
    expect(asked).toEqual([])
    expect(await rareRecords('⿰石解', read)).toEqual([])
    up = true
    expect(await rareRecords('⿰石解', read)).toEqual(['R+1929'])
    expect(await rareRecords('⿰石解', read)).toEqual(['R+1929'])
    expect(asked).toEqual(Array(2).fill('https://rare.glyphatlas.org/api/match?ids=%E2%BF%B0%E7%9F%B3%E8%A7%A3'))
  })

  it('asks again for a description that had no record, or whose answer was not a list', async () => {
    let answer = []
    const asked = []
    const read = async url => { asked.push(url); return Response.json(answer) }
    expect(await rareRecords('⿰土土', read)).toEqual([])
    answer = { error: 'x' }
    expect(await rareRecords('⿰土土', read)).toEqual([])
    answer = [{ id: 9 }]
    expect(await rareRecords('⿰土土', read)).toEqual(['R+0009'])
    expect(asked).toHaveLength(3)
  })

  it('gives up on a read that does not answer in time', async () => {
    const read = (url, { signal }) => new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason)))
    expect(await rareRecords('⿰水水', read)).toEqual([])
  }, 8000)
})
