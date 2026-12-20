#!/usr/bin/env bun
/**
 * Explore keeps its multiselect mode and chosen crops when a filter hides them and when the browser
 * returns to the view.
 *
 * Run through devrun, against the last build:
 *   devrun bun apps/review/tools/explore-selection-memory-check.mjs
 */
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }

const chosen = selector => browser.evaluate(`[...document.querySelectorAll(${JSON.stringify(selector)})]
  .map(tile => tile.dataset.unit ?? tile.dataset.corpus)`).then(ids => ids.filter(Boolean))
const bulkCount = () => browser.evaluate(`document.querySelector('.bulk-count')?.innerText ?? ''`)
const activeGroup = () => browser.evaluate(`document.querySelector('.filter-tabs button[aria-pressed="true"]')?.dataset.group ?? ''`)
const selectMode = () => browser.evaluate(`document.querySelector('.select-toggle')?.getAttribute('aria-pressed') === 'true'`)
const waitGroup = group => browser.waitFor(`document.querySelector('.filter-tabs button[data-group="${group}"]').getAttribute('aria-pressed') === 'true'
  && document.querySelector('.glyph-grid')?.getAttribute('aria-busy') === 'false'`)

try {
  browser = await Browser.launch({ width: 1280, height: 900 })
  await browser.writeAs('explore-selection-memory', { anonymous: false })
  const errors = []
  browser.listeners.push(event => {
    if (event.method === 'Runtime.exceptionThrown') errors.push(event.params.exceptionDetails?.exception?.description ?? event.params.exceptionDetails?.text)
  })

  await browser.goto(`${service.base}/en`, { waitFor: `document.querySelectorAll('.glyph-grid .glyph-tile').length > 2` })
  await browser.waitFor(`document.querySelector('.select-toggle') !== null`)
  await browser.evaluate(`document.querySelector('.select-toggle').click()`)
  await browser.waitFor(`document.querySelector('.bulk-bar') !== null`)
  await browser.evaluate(`(() => {
    const tiles = [...document.querySelectorAll('.glyph-grid .glyph-tile')]
    tiles[0].click(); tiles[1].click()
  })()`)
  await browser.waitFor(`document.querySelector('.bulk-count')?.innerText === '2 selected'`)
  const picked = await chosen('.glyph-grid .glyph-tile.selected')
  assert(picked.length === 2, `two crops chosen: ${JSON.stringify(picked)}`)

  // A filter that leaves out the chosen crops keeps both the mode and the choice.
  await browser.evaluate(`document.querySelector('.filter-tabs button[data-group="kanji"]').click()`)
  await waitGroup('kanji')
  await browser.waitFor(`document.querySelectorAll('.glyph-grid .glyph-tile').length < 5`)
  assert(await bulkCount() === '2 selected', 'hiding a chosen crop with a filter dropped the selection')
  assert(await selectMode(), 'changing a filter left multiselect mode')
  assert((await chosen('.glyph-grid .glyph-tile.selected')).length === 0, 'a hidden chosen crop was still drawn as selected')

  await browser.evaluate(`document.querySelector('.filter-tabs button[data-group="all"]').click()`)
  await waitGroup('all')
  await browser.waitFor(`document.querySelectorAll('.glyph-grid .glyph-tile.selected').length === 2`)
  assert(JSON.stringify(await chosen('.glyph-grid .glyph-tile.selected')) === JSON.stringify(picked), 'returning to the filter lost the chosen crops')

  // Going away and coming back with browser Back restores the mode, the filter and the chosen crops.
  await browser.evaluate(`document.querySelector('.filter-tabs button[data-group="kanji"]').click()`)
  await waitGroup('kanji')
  await browser.waitFor(`document.querySelectorAll('.glyph-grid .glyph-tile').length < 5`)
  await browser.evaluate(`window.visit('/en/books')`)
  await browser.waitFor(`location.pathname === '/en/books'`)
  await browser.waitFor(`document.querySelector('.books-find') !== null`)
  await Bun.sleep(200)
  await browser.evaluate('history.back()')
  await browser.waitFor(`location.pathname === '/en'`)
  await browser.waitFor(`!document.querySelector('.books') && document.querySelectorAll('.glyph-grid .glyph-tile').length > 0`)
  assert(await bulkCount() === '2 selected', 'browser Back lost the selection count')
  assert(await selectMode(), 'browser Back left multiselect mode')
  assert(await activeGroup() === 'kanji', 'browser Back lost the active filter')
  await browser.evaluate(`document.querySelector('.filter-tabs button[data-group="all"]').click()`)
  await browser.waitFor(`document.querySelector('.glyph-grid')?.getAttribute('aria-busy') === 'false'
    && document.querySelectorAll('.glyph-grid .glyph-tile.selected').length === 2`)
  assert(JSON.stringify(await chosen('.glyph-grid .glyph-tile.selected')) === JSON.stringify(picked), 'browser Back restored different chosen crops')

  // Select all shown adds the visible crops without dropping crops hidden by the active filter.
  await browser.evaluate(`document.querySelector('.filter-tabs button[data-group="kanji"]').click()`)
  await waitGroup('kanji')
  await browser.waitFor(`document.querySelectorAll('.glyph-grid .glyph-tile').length < 5`)
  const shownKanji = await browser.evaluate(`document.querySelectorAll('.glyph-grid .glyph-tile').length`)
  await browser.evaluate(`[...document.querySelectorAll('.bulk-bar button')].find(b => b.textContent.trim() === 'Select all shown')?.click()`)
  await browser.waitFor(`document.querySelector('.bulk-count')?.innerText === '${2 + shownKanji} selected'`)
  assert(await bulkCount() === `${2 + shownKanji} selected`, 'Select all shown dropped hidden selected crops')

  // Starting a new search clears selections from the previous view.
  await browser.evaluate(`(() => {
    const input = document.querySelector('.character-search input')
    input.value = 'a'
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })()`)
  await browser.waitFor(`document.querySelector('.bulk-count')?.innerText === '0 selected'`)
  assert(await selectMode(), 'searching left multiselect mode')
  assert(!errors.length, errors.join(' | '))
  console.log('explore-selection-memory-check passed')
} finally {
  await browser?.close()
  await service.stop()
}
