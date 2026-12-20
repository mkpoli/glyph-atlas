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
  for (const queryText of [char, 'U+3042']) {
    const typed = await fetch(`${service.base}/en?${queryOf(queryText, work)}`, { redirect: 'manual' })
    assert(typed.status === 200, `a character search (${queryText}) under a work renders its listing (${typed.status})`)
    const typedHtml = await typed.text()
    const shown = (typedHtml.match(/class="glyph-tile/g) ?? []).length
    assert(shown === 17, `the server listed the work's 17 crops of ${char} for ${queryText} (got ${shown})`)
  }

  browser = await Browser.launch({ width: 1440, height: 1000 })
  const input = '.collection-toolbar .character-search input'
  const pickWorkOption = async (labelSubstring) => {
    await browser.evaluate(`document.querySelector('.work-toggle').click()`)
    await browser.waitFor(`[...document.querySelectorAll('.work-menu .work-list button')].some(button => button.textContent.includes(${JSON.stringify(labelSubstring)}))`, 20000)
    const chosen = await browser.evaluate(`(() => {
      const button = [...document.querySelectorAll('.work-menu .work-list button')].find(button => button.textContent.includes(${JSON.stringify(labelSubstring)}))
      button?.click()
      return Boolean(button)
    })()`)
    assert(chosen, `the work menu offers ${labelSubstring}`)
  }

  // 1. Work selected -> typing a character keeps both work and query.
  await browser.goto(`${service.base}/en?work=${work}`, { waitFor: `document.querySelectorAll('.glyph-tile').length > 0`, timeout: 60000 })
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
    ids: [...document.querySelectorAll('.glyph-tile')].map(tile => tile.dataset.unit ?? ''),
  })`)
  assert(kept.value === char, `the search box kept ${char}: ${JSON.stringify(kept.value)}`)
  assert(kept.work === 'Calibration book A', `the work filter kept its work: ${JSON.stringify(kept.work)}`)
  assert(kept.labels.length === 17 && kept.labels.every(label => label === char), `the grid lists only ${char}: ${JSON.stringify(kept.labels)}`)
  assert(kept.ids.every(id => id.startsWith(`${work}:`)), `every crop belongs to ${work}: ${JSON.stringify(kept.ids)}`)
  console.log('PASS a work-scoped search keeps the query and the work, and lists only its crops')

  // 2. Clearing the work filter ("All works") opens the character's grapheme gallery, matching reload.
  await pickWorkOption('All works')
  await browser.waitFor(`decodeURIComponent(location.pathname) === '/en/grapheme/${char}'`, 30000)
  console.log('PASS clearing the work filter opens the grapheme gallery')

  // 3. Choosing a work from both /grapheme/ and /form/ galleries leaves the gallery and keeps the query.
  for (const kind of ['grapheme', 'form']) {
    await browser.goto(`${service.base}/en/${kind}/${encodeURIComponent(char)}`, {
      waitFor: `document.querySelector(${JSON.stringify(input)})?.value === ${JSON.stringify(char)}`,
      timeout: 30000,
    })
    // Clicking "All works" while already in the gallery keeps the gallery open.
    await pickWorkOption('All works')
    await Bun.sleep(300)
    const stayed = await browser.evaluate(`decodeURIComponent(location.pathname)`)
    assert(stayed === `/en/${kind}/${char}`, `All works on /${kind}/ kept the gallery (got ${stayed})`)

    await pickWorkOption('Calibration book A')
    await browser.waitFor(`location.pathname === '/en'
      && new URLSearchParams(location.search).get('work') === ${JSON.stringify(work)}
      && new URLSearchParams(location.search).get('q') === ${JSON.stringify(char)}
      && document.querySelectorAll('.glyph-tile').length === 17`, 30000)
    const fromGallery = await browser.evaluate(`({
      value: document.querySelector(${JSON.stringify(input)})?.value,
      work: document.querySelector('.work-toggle .work-name')?.textContent,
      ids: [...document.querySelectorAll('.glyph-tile')].map(tile => tile.dataset.unit ?? ''),
    })`)
    assert(fromGallery.value === char && fromGallery.work === 'Calibration book A' && fromGallery.ids.every(id => id.startsWith(`${work}:`)),
      `choosing a work from /${kind}/ kept the search and listed only its crops: ${JSON.stringify(fromGallery)}`)
    console.log(`PASS choosing a work from /${kind}/ keeps the search`)
  }

  // 4. Switching between works keeps the search query.
  const other = 'doc-2'
  await browser.goto(`${service.base}/en?work=${other}&q=${encodeURIComponent(char)}`, { waitFor: `document.querySelector(${JSON.stringify(input)})?.value === ${JSON.stringify(char)}`, timeout: 30000 })
  await pickWorkOption('Calibration book A')
  await browser.waitFor(`new URLSearchParams(location.search).get('work') === ${JSON.stringify(work)}
    && document.querySelectorAll('.glyph-tile').length === 17`, 30000)
  const afterWork = await browser.evaluate(`({
    value: document.querySelector(${JSON.stringify(input)})?.value,
    q: new URLSearchParams(location.search).get('q'),
    work: document.querySelector('.work-toggle .work-name')?.textContent,
  })`)
  assert(afterWork.q === char && afterWork.value === char && afterWork.work === 'Calibration book A',
    `switching works kept the search and listed its crops: ${JSON.stringify(afterWork)}`)
  console.log('PASS switching works keeps the search')
} finally {
  await browser?.close?.()
  await service?.stop()
  if (!config.keep && !config.external) rmSync(config.directory, { recursive: true, force: true })
}
