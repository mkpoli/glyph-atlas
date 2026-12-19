#!/usr/bin/env bun
/**
 * Marquee selection on Explore starts wherever a drag over the crops can start: on the page background beside the
 * grid's rows, in a gap between tiles, and on a tile while select mode is off. None of these selects page text, and a
 * drag over the toolbar still does.
 *
 * Run through devrun after `bun run build` in apps/review:
 *   devrun bun apps/review/tools/marquee-check.mjs
 */
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const state = `(() => ({
  text: getSelection().isCollapsed ? '' : getSelection().toString().slice(0, 40),
  chosen: document.querySelectorAll('.glyph-grid .selected').length,
  focused: document.activeElement?.classList?.contains('glyph-tile') ?? false,
}))()`

try {
  browser = await Browser.launch({ width: 1280, height: 900 })
  await browser.writeAs('marquee', { anonymous: false })
  const open = async () => {
    await browser.goto(`${service.base}/en/`, { waitFor: `document.querySelectorAll('.glyph-grid .glyph-tile').length > 6` })
    await browser.waitFor(`document.querySelector('.select-toggle') !== null`)
    return browser.evaluate(`(() => {
      const grid = document.querySelector('.glyph-grid').getBoundingClientRect()
      const tile = document.querySelector('.glyph-grid .glyph-tile').getBoundingClientRect()
      const bar = document.querySelector('.collection-toolbar, .filter-tabs').getBoundingClientRect()
      return { grid: { left: grid.left }, tile: { left: tile.left, top: tile.top, right: tile.right, bottom: tile.bottom }, bar: { left: bar.left, top: bar.top, bottom: bar.bottom } }
    })()`)
  }
  const drag = async (name, from, to) => {
    await browser.evaluate(`getSelection().removeAllRanges()`)
    await browser.drag(from, to)
    const after = await browser.evaluate(state)
    await browser.key('Escape')
    return after
  }

  // The first drag after the page arrives, from the background left of the first row, while more crops may still load.
  let at = await open()
  const gutter = await drag('gutter', { x: Math.max(4, at.grid.left - 20), y: at.tile.top + 10 }, { x: at.tile.right + 60, y: at.tile.bottom + 40 })
  assert(gutter.chosen > 0 && !gutter.text, `a drag from beside the grid selects crops, not text: ${JSON.stringify(gutter)}`)

  at = await open()
  const gap = await drag('gap', { x: at.tile.right + 0.5, y: at.tile.top + 10 }, { x: at.tile.right + 300, y: at.tile.bottom + 40 })
  assert(gap.chosen > 0 && !gap.text, `a drag from a gap between tiles selects crops: ${JSON.stringify(gap)}`)

  at = await open()
  const tile = await drag('tile', { x: (at.tile.left + at.tile.right) / 2, y: (at.tile.top + at.tile.bottom) / 2 }, { x: at.tile.right + 120, y: at.tile.bottom + 60 })
  assert(tile.chosen > 0 && !tile.text && tile.focused, `a drag from a tile out of select mode draws a marquee and keeps the tile focused: ${JSON.stringify(tile)}`)

  at = await open()
  const bar = await drag('toolbar', { x: at.bar.left + 2, y: (at.bar.top + at.bar.bottom) / 2 }, { x: at.bar.left + 400, y: (at.bar.top + at.bar.bottom) / 2 + 2 })
  assert(bar.chosen === 0, `a drag over the toolbar selects no crops: ${JSON.stringify(bar)}`)

  console.log('marquee-check passed')
} finally {
  await browser?.close()
  await service.stop?.()
}
