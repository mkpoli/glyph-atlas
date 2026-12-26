#!/usr/bin/env bun
// Run through devrun. All review writes use a disposable dataset.
import { join } from 'node:path'
import { mkdirSync, readdirSync } from 'node:fs'
import Browser from './browser.mjs'
import { boot, options, events, units } from './harness.mjs'
import { SLICE } from '../src/lib/slices.js'
const config = options(), service = await boot(config)
const screenshots = '/tmp/atlas-character-shots'
mkdirSync(screenshots, { recursive: true })
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('browser-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  // Deterministic OCR suggestions for synthetic glyphs; real model smoke is a separate read-only check.
  // The crop counts as the site has them: thousands of graphemes, which the browse panel must not draw
  // all at once (the local review service serves none).
  const graphemeCounts = { items: Array.from({ length: 15000 }, (_, i) => {
    const char = String.fromCodePoint(0x4E00 + i)
    return [char, 'U+' + (0x4E00 + i).toString(16).toUpperCase(), 0, 1]
  }) }
  await browser.send('Fetch.enable', { patterns: [{ urlPattern: '*\/suggestions?*' }, { urlPattern: '*\/atlas\/graphemes\/counts*' }] })
  const suggested = { status: 'ready', candidates: [
    { text: 'シヨロ', engine: 'NDLkotenOCR', score: .9 },
    { text: 'カ', engine: 'fixture classifier', score: .7 },
    { text: 'ア', engine: 'fixture classifier', score: .2 },
  ] }
  // A request the page has cancelled meanwhile can no longer be answered, which is no fault.
  const answer = (method, params) => browser.send(method, params)
    .catch(error => { if (!error.message.includes('Invalid InterceptionId')) throw error })
  browser.listeners.push(m => { if (m.method === 'Fetch.requestPaused') answer('Fetch.fulfillRequest', {
    requestId: m.params.requestId, responseCode: 200,
    responseHeaders: [{ name: 'Content-Type', value: 'application/json' }],
    body: Buffer.from(JSON.stringify(m.params.request.url.includes('/atlas/graphemes/counts') ? graphemeCounts : suggested)).toString('base64'),
  }) })
  /** The point to click a control at, once it takes a click there: enabled, still for a tenth of a second
   *  (the gallery moves as its pictures and next rows arrive) and with nothing over it. */
  const settled = selector => browser.evaluate(`new Promise((resolve, reject) => {
    const until = performance.now() + 20000
    let last = '', since = 0
    const look = now => {
      const el = document.querySelector(${JSON.stringify(selector)}), box = el?.getBoundingClientRect()
      const at = box && { x: Math.round(box.left + box.width / 2), y: Math.round(box.top + box.height / 2) }
      const inside = at && at.x >= 0 && at.y >= 0 && at.x < innerWidth && at.y < innerHeight
      if (el && !inside) el.scrollIntoView({ block: 'center', behavior: 'instant' })
      const over = inside && document.elementFromPoint(at.x, at.y)
      const place = over && !el.disabled && el.contains(over) ? at.x + ' ' + at.y : ''
      if (place !== last) { last = place; since = now }
      if (place && now - since >= 100) resolve(at)
      else if (now > until) reject(new Error(${JSON.stringify(selector)} + ' takes no click'))
      else requestAnimationFrame(look)
    }
    document.querySelector(${JSON.stringify(selector)})?.scrollIntoView({ block: 'center', behavior: 'instant' })
    requestAnimationFrame(look)
  })`)
  async function click(selector) {
    // The gallery can still move between the look and the press. A press on anything else is swallowed before
    // the page sees it, and one a control misses, as Shuffle does while it is disabled, is made again.
    // A click that loads another page leaves no mark to read.
    for (let tries = 0; tries < 20; tries++) {
      const at = await settled(selector)
      await browser.evaluate(`(() => {
        const kinds = ['pointerdown', 'mousedown', 'click']
        const guard = event => {
          const meant = document.querySelector(${JSON.stringify(selector)})?.contains(event.target)
          if (!meant) { event.preventDefault(); event.stopImmediatePropagation() }
          if (event.type === 'click') { window.clickTaken = Boolean(meant); window.clickGuardOff() }
        }
        window.clickTaken = false
        window.clickGuardOff = () => { for (const kind of kinds) removeEventListener(kind, guard, true) }
        for (const kind of kinds) addEventListener(kind, guard, true)
      })()`)
      await browser.click(at.x, at.y)
      if (await browser.evaluate('window.clickTaken === false ? (window.clickGuardOff(), false) : true')) return
    }
    throw new Error(`${selector} took no click`)
  }
  async function route(hash, ready) { await browser.evaluate(`visit(${JSON.stringify(hash)})`); await browser.waitFor(ready) }
  const roundReady = 'document.querySelectorAll(".quiz-choice").length > 0 && !document.querySelector(".quiz-submit .primary")?.disabled'
  const inspectorReady = 'document.querySelector("dialog[open] .crop-viewport")?.dataset.ready === "true" && !document.querySelector(".save-character")?.disabled'
  await browser.goto(service.base + '/en', { waitFor: 'document.querySelectorAll(".glyph-tile").length > 0' })
  await browser.waitFor('Array.from(document.querySelectorAll(".glyph-grid img")).slice(0,12).every(i => i.complete && i.naturalWidth)')
  assert(!await browser.evaluate('document.querySelector("nav").innerText.includes("Sources")'), 'old source navigation remains')
  // Two deals can open with the same crop, so the first dozen are compared.
  const dealt = 'Array.from(document.querySelectorAll(".glyph-grid [data-unit]")).slice(0,12).map(i=>i.dataset.unit).join()'
  const before = await browser.evaluate(dealt)
  await click('.shuffle')
  await browser.waitFor(`document.querySelectorAll('.glyph-grid [data-unit]').length >= 12 && ${dealt} !== ${JSON.stringify(before)}`)
  console.log('PASS crop grid and shuffle')

  // The browse panel opens on focus with the collection's and the corpus's graphemes, some fifteen
  // thousand: it draws a slice and the next as it is scrolled toward the end, so a slow computer (the CPU
  // slowed sixfold) opens it in a few seconds rather than freezing for half a minute. The limit leaves room for a busy machine.
  await browser.send('Emulation.setCPUThrottlingRate', { rate: 6 })
  const opening = Date.now()
  await click('.collection-toolbar .character-search input')
  await browser.waitFor(`document.querySelectorAll(".browse-panel .grapheme-tile").length >= ${SLICE}`)
  const opened = Date.now() - opening
  await browser.send('Emulation.setCPUThrottlingRate', { rate: 1 })
  assert(opened < 10000, `the browse panel took ${opened} ms to open on a slow computer`)
  const drawnAtFirst = await browser.evaluate('document.querySelectorAll(".browse-panel .grapheme-tile").length')
  assert(drawnAtFirst <= SLICE * 1.5, `the browse panel drew ${drawnAtFirst} grapheme tiles at once`)
  await browser.evaluate('(() => { const tiles = document.querySelectorAll(".browse-panel .grapheme-tile"); tiles[tiles.length - 1].scrollIntoView({ block: "end" }) })()')
  await browser.waitFor(`document.querySelectorAll(".browse-panel .grapheme-tile").length > ${drawnAtFirst}`)
  await browser.evaluate('document.activeElement?.blur()')
  await browser.waitFor('document.querySelector(".browse-panel") === null')
  console.log(`PASS browse panel opens in ${opened} ms at 6× CPU, draws ${drawnAtFirst} graphemes, then more on scroll`)

  // While the gallery reads its next rows, Shuffle deals anew. The answer to the deal before is handed over late,
  // past its cancelled request, and none of its rows may join the new deal.
  await browser.evaluate(`(() => {
    const send = window.fetch
    window.heldRows = []
    window.fetch = (input, init) => {
      if (!window.heldRows || !/[?&]cursor=/.test(String(input?.url ?? input))) return send(input, init)
      const answer = send(input, { ...init, signal: undefined }).then(async got => new Response(await got.text(), got))
      return new Promise(resolve => window.heldRows.push(async () => resolve(await answer)))
    }
  })()`)
  const galleryIds = 'JSON.stringify([...document.querySelectorAll(".glyph-grid [data-unit]")].map(i => i.dataset.unit))'
  const steadyList = async () => {
    for (let before = null, tries = 0; tries < 40; tries++) {
      const now = await browser.evaluate(galleryIds)
      if (now === before && now !== '[]') return now
      before = now; await Bun.sleep(500)
    }
    throw new Error('the gallery never came to rest')
  }
  await browser.waitFor('!document.querySelector(".shuffle").disabled')
  await browser.evaluate('document.querySelector(".shuffle").click()')
  await browser.waitFor('window.heldRows.length > 0')
  const heldDeal = await steadyList()
  await browser.evaluate('document.querySelector(".shuffle").click()')
  await browser.waitFor(`document.querySelector(".glyph-grid [data-unit]") && ${galleryIds} !== ${JSON.stringify(heldDeal)}`)
  const newDeal = await steadyList()
  assert(newDeal !== heldDeal, 'Shuffle was lost while the next rows loaded')
  await browser.evaluate('window.heldRows.shift()()')
  await Bun.sleep(1000)
  assert(await steadyList() === newDeal, 'rows of the deal before came into the new one')
  await browser.evaluate('(() => { const held = window.heldRows; window.heldRows = null; for (const release of held) release() })()')
  console.log('PASS Shuffle deals anew while the next rows load')

  // On a character's own page Shuffle asks both lists for another deal, and an order by year leaves nothing to shuffle.
  const collection = await browser.evaluate('location.href')
  await browser.goto(service.base + '/en/grapheme/' + encodeURIComponent('カ'), { waitFor: 'document.querySelector(".shuffle") && !document.querySelector(".shuffle").disabled' })
  await browser.evaluate(`(() => {
    const send = window.fetch
    window.dealsAsked = []
    window.fetch = (input, init) => {
      const url = new URL(String(input?.url ?? input), location.href)
      if (/^\\/layers\\/(occurrences|candidates)$/.test(url.pathname) && !url.searchParams.get('after')) window.dealsAsked.push([url.pathname, url.searchParams.get('seed')])
      return send(input, init)
    }
  })()`)
  const asked = 'window.dealsAsked.filter(([, seed]) => Number(seed) > 0)'
  await browser.evaluate('document.querySelector(".shuffle").click()')
  await browser.waitFor(`new Set(${asked}.map(([path]) => path)).size === 2`)
  assert(await browser.evaluate(`new Set(${asked}.map(([, seed]) => seed)).size === 1`), 'the two lists of a character were dealt from different seeds')
  await browser.waitFor('!document.querySelector(".shuffle").disabled')
  await browser.evaluate('document.querySelector(".shuffle").click()')
  await browser.waitFor(`new Set(${asked}.map(([, seed]) => seed)).size === 2`)
  await browser.goto(service.base + '/en/grapheme/' + encodeURIComponent('カ') + '?order=year', { waitFor: 'document.querySelector(".shuffle")' })
  await Bun.sleep(1000)
  assert(await browser.evaluate('document.querySelector(".shuffle").disabled'), 'Shuffle was offered on a list by year')
  await browser.goto(collection, { waitFor: 'document.querySelectorAll(".glyph-tile").length > 0' })
  console.log('PASS Shuffle deals a character\'s crops anew')

  // A crop not already written カ, so the correction to カ below changes it.
  const gridOrder = await browser.evaluate('Array.from(document.querySelectorAll(".glyph-grid [data-unit]")).map(i=>i.dataset.unit)')
  const originalId = gridOrder.slice(9).find(id => units(config.directory)[id]?.unicode !== 'U+30AB')
  await click(`.glyph-grid [data-unit="${originalId}"]`)
  await browser.waitFor(inspectorReady)
  assert(await browser.evaluate('document.querySelector("dialog[open] .record-id code").textContent') === originalId, 'the inspector opened another crop')
  const originalText = units(config.directory)[originalId].text_source
  const order = await browser.evaluate('Array.from(document.querySelectorAll(".glyph-grid [data-unit]")).map(i=>i.dataset.unit)')
  const scroll = await browser.evaluate('scrollY')
  await browser.evaluate('window.sameCollection = document.querySelector(".glyph-grid")')
  assert(!await browser.evaluate('!!document.querySelector("dialog[open] .advanced-edit")'), 'the inspector has no typed character or reading fields')
  await click('dialog .issue-card[data-issue="merged"]')
  await browser.waitFor('document.querySelector("dialog .suggestion-options") !== null')
  assert(await browser.evaluate('document.querySelector(".save-character").innerText.includes("Save problem")'), 'reporting an error must not confirm the wrong label')
  await browser.screenshot(join(screenshots, 'error-review-desktop.png'))
  await click('.save-character')
  await browser.waitFor('document.querySelector("dialog[open]") === null')
  assert(await browser.evaluate('document.querySelector(".glyph-grid") === window.sameCollection'), 'save must not remount the collection')
  assert(await browser.evaluate('JSON.stringify(Array.from(document.querySelectorAll(".glyph-grid [data-unit]")).map(i=>i.dataset.unit))') === JSON.stringify(order), 'save must preserve crop order')
  assert(await browser.evaluate('scrollY') === scroll, 'save must preserve collection scroll position')
  const firstReport = events(config.directory).find(e => e.target_id === originalId && e.field === 'review')
  assert(firstReport?.new === 'disputed' && JSON.parse(firstReport.evidence).issue === 'merged', 'joined report must persist without text')
  const reportedTile = `.glyph-grid [data-unit="${originalId}"]`
  console.log('PASS no typing, correct error save, back to a stable collection')

  await click(reportedTile)
  await browser.waitFor(inspectorReady)
  await click('dialog .issue-card[data-issue="character"]')
  await browser.waitFor('document.querySelector("dialog .suggestion-options button")?.innerText === "カ"')
  await click('dialog .suggestion-options button')
  await click('dialog .no-suggestion')
  assert(!await browser.evaluate('!!document.querySelector("dialog .suggestion-options button[aria-pressed=true]")'),
    'None of these cancels the proposed identity')
  await click('dialog .suggestion-options button')
  await click('.save-character')
  await browser.waitFor('document.querySelector("dialog[open]") === null')
  assert(units(config.directory)[originalId].unicode === 'U+30AB', 'choosing an OCR suggestion updates the written identity')
  assert(units(config.directory)[originalId].text_source === originalText, 'an identity correction keeps the transcribed text')
  console.log('PASS optional correction by clicking a suggestion')

  // One not judged yet: the corrected crop opens again with its correction still chosen beside the bad crop.
  const redrawnId = gridOrder.slice(9).find(id => id !== originalId)
  await click(`.glyph-grid [data-unit="${redrawnId}"]`)
  await browser.waitFor(inspectorReady)
  // A bad crop is redrawn in the view itself: its corner handle is dragged out.
  await click('dialog .issue-card[data-issue="crop"]')
  await browser.waitFor('!!document.querySelector("dialog[open] .box-editor .handle.se")')
  await browser.evaluate('document.querySelector("dialog[open] .crop-viewport").scrollIntoView({block:"center"})')
  const corner = await browser.evaluate('(() => { const r=document.querySelector("dialog[open] .handle.se").getBoundingClientRect();return {x:r.x+r.width/2,y:r.y+r.height/2}; })()')
  await browser.drag(corner, { x: corner.x + 20, y: corner.y + 16 })
  assert(await browser.evaluate('document.querySelector(".crop-change") !== null'), 'dragging adjusts crop')
  assert(await browser.evaluate('document.querySelector(".save-character").innerText.includes("Save & close")'), 'a redrawn crop is saved, not reported')
  await click('.save-character')
  await browser.waitFor('document.querySelector("dialog[open]") === null')
  assert(events(config.directory).some(e => e.target_id === redrawnId && e.field === 'box'), 'crop adjustment saved')
  // The redrawn crop is fixed by the save, so it is reviewed, not left needing fixing.
  assert(events(config.directory).filter(e => e.target_id === redrawnId && e.field === 'review').at(-1)?.new === 'reviewed', 'a redrawn crop stays flagged')
  console.log('PASS optional crop adjustment')

  await route('/en/review/U+3042', roundReady)
  // A round saves only the problems a reviewer picked; crops left unselected are not confirmed.
  // A crop can be picked only once its image has loaded.
  await browser.waitFor('[...document.querySelectorAll(".quiz-tile img")].every(i => i.complete)', 15000)
  const viewable = await browser.evaluate('Array.from(document.querySelectorAll(".quiz-tile:not(.unavailable)")).map(tile => tile.dataset.unit)')
  assert(viewable.length >= 4, 'fixture has four viewable crops')
  const [joinedA, joinedB, skippedId] = viewable
  // Last in grid order, and not already written カ, so the correction to カ changes it.
  const correctedId = viewable.slice(3).find(id => units(config.directory)[id]?.unicode !== 'U+30AB')
  assert(correctedId, 'the fixture has a crop not read か')
  const tile = id => `.quiz-tile[data-unit="${id}"]`
  const beforeCorrection = units(config.directory)[correctedId]
  const roundMark = events(config.directory).length
  // The id on a tile's hover card copies itself and leaves the tile unselected. Headless Chromium has
  // no hovering pointer, so the card never takes pointer events here and the id is clicked directly.
  await browser.send('Browser.grantPermissions', { permissions: ['clipboardReadWrite', 'clipboardSanitizedWrite'], origin: new URL(service.base).origin })
  await browser.evaluate(`document.querySelector('${tile(joinedA)} .copy-inline').click()`)
  await Bun.sleep(100)
  await browser.screenshot(join(screenshots, 'quiz-copy-id-desktop.png'))
  assert(await browser.evaluate('navigator.clipboard.readText()') === joinedA, 'the tile id is copied')
  assert(await browser.evaluate(`document.querySelector('${tile(joinedA)} .copy-inline').textContent === 'Copied'`), 'the tile id says it was copied')
  assert(await browser.evaluate('document.querySelectorAll(".quiz-tile.selected").length === 0'), 'copying the id selects no crop')
  for (const id of [joinedA, joinedB, skippedId, correctedId]) await click(tile(id) + ' .quiz-choice')
  assert(await browser.evaluate('document.querySelectorAll(".quiz-tile.selected").length === 4'), 'multiple crops selected')
  assert(!await browser.evaluate('!!document.querySelector(".issue-picker")'), 'selecting must not ask for a problem yet')
  await click(tile(skippedId) + ' .skip-choice')
  assert(await browser.evaluate(`document.querySelector('${tile(skippedId)}').classList.contains('skipped')`), 'Skip skips the crop')
  await click('.review-selected')
  await browser.waitFor('!!document.querySelector(".issue-picker")')
  const focused = () => browser.evaluate('document.querySelector(".focus-figure").dataset.unit')
  assert(await focused() === joinedA, 'the first selected crop is asked first')
  await click('.quiz-workspace [data-issue="merged"]')
  await click('.next-crop')
  await browser.waitFor(`document.querySelector(".focus-figure")?.dataset.unit === ${JSON.stringify(joinedB)}`)
  // The keyboard path: M is Joined characters, and Ctrl+Enter moves on.
  await browser.key('m')
  // Joined characters offers the suggestions for what the crop reads; the problem is then chosen.
  await browser.waitFor('!!document.querySelector(".quiz-workspace .character-suggestions")')
  await browser.key('Enter', { ctrl: true })
  await browser.waitFor(`document.querySelector(".focus-figure")?.dataset.unit === ${JSON.stringify(correctedId)}`)
  await click('.quiz-workspace [data-issue="character"]')
  await browser.waitFor('document.querySelector(".quiz-workspace .suggestion-options button")?.innerText === "カ"')
  await click('.quiz-workspace .suggestion-options button')
  await click('.quiz-workspace .no-suggestion')
  await click('.quiz-workspace .suggestion-options button')
  await browser.screenshot(join(screenshots, 'error-quiz-desktop.png'))
  await browser.evaluate('document.activeElement.blur()')
  await browser.key('Enter', { ctrl: true })
  await browser.waitFor('document.querySelector(".round-count")?.innerText.includes("3 problems saved")')
  const written = events(config.directory).slice(roundMark)
  const rounds = written.filter(e => e.field === 'review')
  assert(rounds.length === 3, `only the picked problems are saved, got ${rounds.length}`)
  // A skip is recorded as seen, which counts toward "hard to read"; it is never a review.
  const skipRows = written.filter(e => e.target_id === skippedId)
  assert(skipRows.some(e => e.field === 'seen' && e.new === 'skipped'), 'the skip was not recorded')
  assert(skipRows.every(e => e.field === 'seen'), 'Skip wrote a review')
  // Crops shown but not picked are recorded as seen, never judged.
  const unpicked = written.filter(e => ![joinedA, joinedB, skippedId, correctedId].includes(e.target_id))
  assert(unpicked.length > 0 && unpicked.every(e => e.field === 'seen'), 'crops shown but not picked are recorded as seen only')
  assert(rounds.filter(e => e.new === 'disputed' && JSON.parse(e.evidence).issue === 'merged').length === 2, 'joined crops remain flagged')
  assert(rounds.find(e => e.target_id === correctedId)?.new === 'reviewed', 'an explicit correction confirms the crop')
  const corrected = units(config.directory)[correctedId]
  assert(corrected.unicode === 'U+30AB', 'the round changes the selected identity')
  assert(corrected.text_source === beforeCorrection.text_source, 'a corrected kana keeps the transcribed text')
  const exported = await (await fetch(service.base + '/atlas/reviews')).json()
  const correctionReview = exported.reviews.filter(row => row.event.target_id === correctedId).pop()
  assert(correctionReview?.current, 'the round identity correction is current in the export')
  assert(JSON.parse(correctionReview.event.evidence).correction?.unicode === 'U+30AB', 'the export carries the corrected identity')
  console.log('PASS multi-select, one problem per crop, keyboard pick and save, only picked problems saved')

  // The last round survives a reload and can be undone whole: the identity comes back.
  const undoRound = '.undo-round:not([aria-pressed])'
  // The old page can still answer for a moment after the reload is asked for, so it is marked.
  await browser.evaluate('window.beforeReload = true')
  await browser.send('Page.reload')
  await browser.waitFor(`!window.beforeReload && ${roundReady} && document.querySelector('${undoRound}') !== null`)
  const undoMark = events(config.directory).length
  await click(undoRound)
  await browser.waitFor(`document.querySelector('${undoRound}') === null`)
  const undone = events(config.directory).slice(undoMark)
  // Undo compensates everything the round wrote, the seen and skip records included.
  assert(undone.every(e => e.evidence?.startsWith('undo of ')), 'undo writes only compensating events')
  assert(undone.length === written.length, `undo wrote ${undone.length} events for a round of ${written.length}`)
  const restored = units(config.directory)[correctedId]
  assert(restored.unicode === beforeCorrection.unicode, 'undo restores the identity')
  console.log('PASS durable undo restores the identity')

  await browser.waitFor(roundReady)
  // Select all takes every crop whose image has loaded, so the count is compared once every image
  // has either loaded or failed.
  await browser.waitFor('[...document.querySelectorAll(".quiz-tile img")].every(i => i.complete)', 15000)
  const loadedTiles = '[...document.querySelectorAll(".quiz-tile:not(.unavailable):not(.skipped):not(.recorded)")].filter(t => t.querySelector("img")?.complete && t.querySelector("img").naturalWidth).length'
  await click('.stage-toolbar .bulk-toggle')
  const chosen = await browser.evaluate('document.querySelectorAll(".quiz-tile.selected").length')
  assert(chosen > 0 && chosen === await browser.evaluate(loadedTiles), 'select all viewable crops')
  await click('.stage-toolbar .bulk-toggle')
  assert(await browser.evaluate('document.querySelectorAll(".quiz-tile.selected").length === 0'), 'deselect all')
  const staleId = await browser.evaluate('document.querySelector(".quiz-tile:not(.unavailable)").dataset.unit')
  await click(tile(staleId) + ' .quiz-choice')
  await click('.review-selected')
  await browser.waitFor('!!document.querySelector(".issue-picker")')
  await click('.quiz-workspace [data-issue="blank"]')
  const mark = events(config.directory).length
  await fetch(service.base + '/reviews', { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify({ target_type:'unit', target_id:staleId, field:'note', new:'Concurrent edit', client_id:'other' }) })
  await click('.save-round')
  await browser.waitFor('document.querySelector(".quiz-workspace .error-message")?.innerText.includes("round changed")')
  assert(events(config.directory).length === mark + 1, 'stale round has no partial saves')
  assert(await browser.evaluate('document.querySelector(".quiz-workspace [data-issue=blank]")?.getAttribute("aria-pressed") === "true"'), 'stale round keeps choices')
  console.log('PASS conflicts preserve choices without partial saves')

  await browser.setViewport(390, 844)
  await browser.screenshot(join(screenshots, 'error-quiz-mobile.png'))
  assert(await browser.evaluate('document.documentElement.scrollWidth <= innerWidth + 1'), 'quiz mobile overflow')
  await route('/en', 'document.querySelectorAll(".glyph-tile").length > 0')
  await click('.glyph-tile')
  await browser.waitFor(inspectorReady)
  await click('dialog .issue-card[data-issue="merged"]')
  await browser.screenshot(join(screenshots, 'error-review-mobile.png'))
  assert(await browser.evaluate('document.querySelector("dialog").scrollWidth <= innerWidth + 1'), 'reviewer mobile overflow')
  await click('.close-inspector')
  console.log('PASS mobile error choices and continuous reviewer')

  // Saving closes the inspector until the reader turns on "Next after saving"; then a save and a
  // skip both go on to the next crop of the list, and the save button says so.
  await browser.setViewport(1440, 1000)
  await route('/en', 'document.querySelectorAll(".glyph-tile").length > 2')
  const listed = await browser.evaluate('Array.from(document.querySelectorAll(".glyph-grid [data-unit]")).map(i=>i.dataset.unit)')
  const shownId = 'document.querySelector("dialog[open] .record-id code")?.textContent'
  const labels = 'document.querySelector(".save-character").innerText'
  await click(`.glyph-grid [data-unit="${listed[0]}"]`)
  await browser.waitFor(inspectorReady)
  assert(await browser.evaluate('document.querySelector(".advance-switch").getAttribute("aria-checked")') === 'false', 'the inspector goes on to the next crop by default')
  const closing = await browser.evaluate(labels)
  assert(closing.includes('Looks right & close'), 'the save does not say it closes: ' + closing)
  await browser.screenshot(join(screenshots, 'advance-off-light.png'))
  await click('dialog[open] [data-issue="skip"]')
  await browser.waitFor('document.querySelector("dialog[open]") === null')
  await click(`.glyph-grid [data-unit="${listed[0]}"]`)
  await browser.waitFor(inspectorReady)
  await click('.advance-switch')
  const advancing = await browser.evaluate(labels)
  assert(advancing.includes('Looks right & next'), 'the save does not say it goes on: ' + advancing)
  await browser.setColorScheme('dark')
  await browser.screenshot(join(screenshots, 'advance-on-dark.png'))
  await browser.setColorScheme('light')
  await browser.screenshot(join(screenshots, 'advance-on-light.png'))
  const beforeAdvance = events(config.directory).length
  await click('.save-character')
  await browser.waitFor(`${shownId} === ${JSON.stringify(listed[1])}`)
  await browser.waitFor(inspectorReady)
  assert(events(config.directory).length > beforeAdvance, 'the save before going on was not recorded')
  await browser.waitFor('document.activeElement?.classList.contains("save-character")')
  await click('dialog[open] [data-issue="skip"]')
  await browser.waitFor(`${shownId} === ${JSON.stringify(listed[2])}`)
  assert(await browser.evaluate('JSON.parse(localStorage.getItem("atlas.advance"))') === true, 'the choice is not remembered')
  await click('.advance-switch')
  await click('.close-inspector')
  await browser.waitFor('document.querySelector("dialog[open]") === null')
  console.log('PASS saving and skipping go on to the next crop only when asked')


  // The header fits a phone, a tablet and the narrowest full header in every language without
  // widening the page. On a phone it holds the wordmark, Quick review and the menu; the menu leads
  // with the nav's destinations, closes on Escape with focus back on its button and on a tap outside
  // it, and a destination chosen in it closes it.
  for (const [width, height] of [[360, 780], [800, 1000], [1100, 800]]) {
    await browser.setViewport(width, height)
    for (const tag of readdirSync(join(import.meta.dir, '../src/locales')).map(name => name.slice(0, -5))) {
      await browser.goto(`${service.base}/${tag}`)
      assert(await browser.evaluate('document.documentElement.scrollWidth <= innerWidth'), `the header widens the page in ${tag} at ${width} px`)
      assert(await browser.evaluate('[...document.querySelectorAll(".site-header a, .site-header button")].filter(e => e.offsetParent).every(e => { const r = e.getBoundingClientRect(); return r.left >= 0 && r.right <= innerWidth })'),
        `a header control leaves the screen in ${tag} at ${width} px`)
    }
  }
  await browser.setViewport(360, 780)
  await browser.goto(`${service.base}/en`)
  const menuState = 'document.querySelector(".menu-button").getAttribute("aria-expanded") + " " + document.querySelector("#site-menu").hidden'
  assert(await browser.evaluate('document.querySelector(".site-nav").offsetParent === null'), 'the header nav shows on a phone')
  await click('.menu-button')
  await browser.waitFor(`${menuState} === "true false"`)
  assert(await browser.evaluate('JSON.stringify([...document.querySelectorAll(".menu-nav a")].map(a => a.href)) === JSON.stringify([...document.querySelectorAll(".site-nav a")].map(a => a.href))'),
    'the menu lacks a destination of the nav')
  assert(await browser.evaluate('[...document.querySelectorAll("#site-menu a, #site-menu button")].every(e => e.getBoundingClientRect().height >= 44 && e.getBoundingClientRect().right <= innerWidth)'),
    'a menu row is under 44 px or off the screen')
  assert(await browser.evaluate('document.documentElement.scrollWidth <= innerWidth'), 'the open menu widens the page')
  await browser.screenshot(join(screenshots, 'phone-menu.png'))
  await browser.key('Escape')
  await browser.waitFor(`${menuState} === "false true"`)
  assert(await browser.evaluate('document.activeElement === document.querySelector(".menu-button")'), 'Escape leaves focus off the menu button')
  await click('.menu-button')
  await browser.waitFor(`${menuState} === "true false"`)
  await browser.click(175, 36)
  await browser.waitFor(`${menuState} === "false true"`)
  await click('.menu-button')
  await click('.menu-nav a[href$="/history"]')
  await browser.waitFor(`location.pathname === "/en/history" && ${menuState} === "false true"`)
  await browser.setViewport(1440, 1000)
  assert(await browser.evaluate('document.querySelector(".site-nav").offsetParent !== null && document.querySelector(".menu-nav").offsetParent === null'), 'the wide header lost its nav')
  console.log('PASS phone menu: every destination, Escape, a tap outside, no sideways scroll')

  await browser.send('Network.enable')
  await browser.send('Network.setBlockedURLs', { urls: ['*/atlas/media/*', '*/atlas/characters/*/image*'] })
  await browser.send('Network.setCacheDisabled', { cacheDisabled: true })
  await route('/en/review/U+3044', 'document.querySelectorAll(".quiz-tile.unavailable").length > 0')
  await browser.waitFor('document.querySelectorAll(".quiz-tile.unavailable").length === document.querySelectorAll(".quiz-tile").length')
  assert(await browser.evaluate('document.querySelector(".quiz-submit .primary").classList.contains("next-round")'), 'unseen crops offer only Next round')
  const beforeUnavailable = events(config.directory).length
  await click('.next-round')
  await browser.waitFor('document.querySelectorAll(".quiz-tile.unavailable").length > 0')
  assert(events(config.directory).length === beforeUnavailable, 'unseen crops cannot be confirmed')
  assert(errors.length === 0, 'browser exceptions: ' + errors.join(', '))
  console.log('PASS unavailable images and no browser exceptions')
} catch (error) {
  if (browser) { console.log('Failure detail:', await browser.evaluate('Array.from(document.querySelectorAll(".error-message")).map(e=>e.innerText).join("; ")')); await browser.screenshot(join(screenshots, 'failure.png')) }
  console.log('Service failure:', service.log.slice(-8).join('').slice(-10000))
  throw error
} finally { await browser?.close(); await service.stop() }
