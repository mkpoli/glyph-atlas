import { describe, expect, test } from 'bun:test'
import { readFileSync } from 'node:fs'
import { gunzipSync } from 'node:zlib'
import { adjacentGroups, findByStrokes, nextStrokes, parseStrokeOrders, strokesFrom } from '../src/lib/strokeOrder.js'

const palettePath = new URL('../static/palette/ids-parts.json', import.meta.url)
const ordersPath = new URL('../static/palette/stroke-orders.json.gz', import.meta.url)

describe('strokeOrder', () => {
  test('matches stroke prefixes and ranks shortest matches first', () => {
    const orders = parseStrokeOrders({ keys: ['一', '二', '三', '𰀁', '工'], orders: ['h', 'hh', 'hhh', 'hhs', ['hsh', 'hhs']] })
    const parts = ['三', '𰀁', '一', '工', '二'].map(part => ({ part }))
    expect(strokesFrom(orders.get('𰀁'), 'hh')).toBe(3)
    expect(strokesFrom(orders.get('𰀁'), 's')).toBeNull()
    expect(findByStrokes(parts, orders, 'hh').map(hit => hit.part.part)).toEqual(['二', '三', '𰀁', '工'])
    expect([...nextStrokes(parts, orders, 'hh')].sort()).toEqual(['h', 's'])
  })

  test('groups lookalikes adjacent at their first position', () => {
    const parts = [
      { part: '口', group: '口' },
      { part: '木' },
      { part: '囗', group: '口' },
    ]
    expect(adjacentGroups(parts).map(p => p.part)).toEqual(['口', '囗', '木'])
  })

  test('shipped palette and stroke-orders include 𰀁 under 3-stroke 横 and hhs', () => {
    const palette = JSON.parse(readFileSync(palettePath, 'utf8'))
    const cols = palette.columns
    const row = palette.parts.find(r => r[0] === '𰀁')
    expect(row).toBeDefined()
    const entry = Object.fromEntries(cols.map((name, i) => [name, row[i]]))
    expect(entry.strokes).toBe(3)
    expect(entry.first).toBe('横')
    expect(entry.uses).toBeGreaterThanOrEqual(50)

    const orders = parseStrokeOrders(JSON.parse(gunzipSync(readFileSync(ordersPath)).toString('utf8')))
    expect(orders.get('𰀁')).toContain('hhs')
    const hits = findByStrokes(palette.parts.map(r => ({ part: r[0] })), orders, 'hhs')
    expect(hits.some(hit => hit.part.part === '𰀁' && hit.strokes === 3)).toBe(true)
  })
})
