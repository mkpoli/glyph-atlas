#!/usr/bin/env bun
// A search inside a chosen work stays in the collection listing, and choosing a work keeps the search.
//
// Run through devrun:
//   devrun bun apps/review/tools/work-search-check.mjs
import { rmSync } from 'node:fs'
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options()
if (config.external) throw new Error('This check creates a disposable fixture.')
let service, browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const queryOf = (text, work) => new URLSearchParams({ q: text, work })
const work = 'doc-1', char = 'あ'

try {
  service = await boot(config)
  const typed = await fetch(`${service.base}/en?${queryOf(char, work)}`, { redirect: 'manual' })
  assert(typed.status === 200, `a character search under a work renders its listing (${typed.status})`)
  const typedHtml = await typed.text()
  const shown = (typedHtml.match(/class="glyph-tile/g) ?? []).length
  assert(shown === 17, `the server listed the work's 17 crops of ${char} (got ${shown})`)

  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.goto(`${service.base}/en?work=${work}`, { waitFor: `document.querySelectorAll('.glyph-tile').length > 0`, timeout: 60000 })
  const input = '.collection-toolbar .character-search input'
  const centre = await browser.centre(input)
  await browser.click(centre.x, centre.y)
  await browser.send('Input.insertText', { text: char })
  await browser.waitFor(`new URLSearchParams(location.search).get('q') === ${JSON.stringify(char)}
    && new URLSearchParams(location.search).get('work') === ${JSON.stringify(work)}
    && document.querySelectorAll('.glyph-tile').length === 17`, 30000)
  const kept = await browser.evaluate(`({
    value: document.querySelector(${JSON.stringify(input)})?.value,
    work: document.querySelector('.work-toggle .work-name')?.textContent,
    labels: [...document.querySelectorAll('.glyph-tile')].map(tile => tile.querySelector('.tile-label')?.textContent),
  })`)
  assert(kept.value === char, `the search box kept ${char}: ${JSON.stringify(kept.value)}`)
  assert(kept.work === 'Calibration book A', `the work filter kept its work: ${JSON.stringify(kept.work)}`)
  assert(kept.labels.length === 17 && kept.labels.every(label => label === char), `the grid lists only ${char}: ${JSON.stringify(kept.labels)}`)
  console.log('PASS a work-scoped search keeps the query and the work, and lists only its crops')

  // A listing narrowed to another work keeps its query when this work is chosen.
  const other = 'doc-2'
  await browser.goto(`${service.base}/en?work=${other}&q=${encodeURIComponent(char)}`, { waitFor: `document.querySelector(${JSON.stringify(input)})?.value === ${JSON.stringify(char)}`, timeout: 30000 })
  await browser.evaluate(`document.querySelector('.work-toggle').click()`)
  await browser.waitFor(`[...document.querySelectorAll('.work-menu .work-list button')].some(button => button.textContent.includes('Calibration book A'))`, 20000)
  const chosen = await browser.evaluate(`(() => {
    const button = [...document.querySelectorAll('.work-menu .work-list button')].find(button => button.textContent.includes('Calibration book A'))
    button?.click()
    return Boolean(button)
  })()`)
  assert(chosen, 'the work menu offers the fixture work')
  await browser.waitFor(`new URLSearchParams(location.search).get('work') === ${JSON.stringify(work)}
    && document.querySelectorAll('.glyph-tile').length === 17`, 30000)
  const afterWork = await browser.evaluate(`({
    value: document.querySelector(${JSON.stringify(input)})?.value,
    q: new URLSearchParams(location.search).get('q'),
    work: document.querySelector('.work-toggle .work-name')?.textContent,
  })`)
  assert(afterWork.q === char && afterWork.value === char && afterWork.work === 'Calibration book A',
    `choosing a work kept the search and listed its crops: ${JSON.stringify(afterWork)}`)
  console.log('PASS choosing a work keeps the search')
} finally {
  await browser?.close?.()
  await service?.stop()
  if (!config.keep && !config.external) rmSync(config.directory, { recursive: true, force: true })
}
