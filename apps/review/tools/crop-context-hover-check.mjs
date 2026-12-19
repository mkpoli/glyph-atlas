#!/usr/bin/env bun
/**
 * A crop's surroundings open beside its tile after a short rest on a large screen; a quick pass loads
 * nothing, and leaving, Escape and narrower screens keep the preview closed.
 *
 * Against the disposable dataset (needs a build of apps/review):
 *   bun apps/review/tools/crop-context-hover-check.mjs
 */
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options(), service = await boot(config)
const sleep = ms => Bun.sleep(ms)
const assert = (ok, message) => { if (!ok) throw new Error(message) }
let browser
const characterRequests = []

const move = (x, y) => browser.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: Math.round(x), y: Math.round(y) })
const tipOpen = `!!document.querySelector('.crop-context-tip:popover-open img')`
const requestsTo = id => characterRequests.filter(url => new URL(url).pathname === '/atlas/characters/' + encodeURIComponent(id)).length
const tilePoint = id => browser.evaluate(`(() => {
  const el = document.querySelector('[data-unit="${id}"]'), r = el.getBoundingClientRect()
  return { x: r.left + r.width / 2, y: r.top + r.height / 2, left: r.left, right: r.right, top: r.top, bottom: r.bottom }
})()`)

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.goto(service.base + '/en', { waitFor: 'document.querySelectorAll(".glyph-tile").length > 0', timeout: 60000 })
  await browser.send('Network.enable')
  browser.listeners.push(message => { if (message.method === 'Network.requestWillBeSent') characterRequests.push(message.params.request.url) })
  const ids = await browser.evaluate(`[...document.querySelectorAll('.glyph-tile[data-unit]')].slice(0, 4).map(el => el.dataset.unit)`)
  assert(ids.length >= 2, 'the fixture has fewer than two crops')
  const [first, second] = await Promise.all(ids.slice(0, 2).map(tilePoint))

  // Quick pass: no preview and no record read.
  await move(first.x, first.y); await sleep(150)
  assert(!await browser.evaluate(tipOpen), 'the context preview opened before the dwell')
  await move(10, 10); await sleep(250)
  await move(second.x, second.y); await sleep(120)
  await move(10, 10); await sleep(750)
  assert(!await browser.evaluate(tipOpen), 'a quick pass left the context preview open')
  assert(requestsTo(ids[1]) === 0, 'a quick pass read the crop record')

  // A resting hover loads the record and context image, then places the preview beside the tile.
  await move(first.x, first.y)
  await browser.waitFor(tipOpen, 5000)
  assert(requestsTo(ids[0]) === 1, 'the resting hover did not load the crop record once')
  const placed = await browser.evaluate(`(() => {
    const t = document.querySelector('.crop-context-tip:popover-open'), r = t.getBoundingClientRect(), img = t.querySelector('img')
    return { loaded: img.complete && img.naturalWidth > 0, inside: r.left >= 0 && r.top >= 0 && r.right <= innerWidth && r.bottom <= innerHeight,
      beside: r.left >= ${first.right} || r.right <= ${first.left}, role: t.getAttribute('role'), popover: t.getAttribute('popover'),
      pointer: getComputedStyle(t).pointerEvents }
  })()`)
  assert(placed.loaded && placed.inside && placed.beside, `the preview is not shown properly: ${JSON.stringify(placed)}`)
  assert(placed.role === 'tooltip' && placed.popover === 'hint' && placed.pointer === 'auto', 'the preview is not a dismissible hint tooltip')

  // Escape closes it without waiting for the pointer to move.
  await browser.key('Escape'); await sleep(80)
  assert(!await browser.evaluate(tipOpen), 'Escape did not close the preview')

  // Moving onto the preview dismisses it so the tile underneath stays reachable.
  await move(10, 10); await sleep(200)
  await move(first.x, first.y); await browser.waitFor(tipOpen, 5000)
  const tipPoint = await browser.evaluate(`(() => { const r = document.querySelector('.crop-context-tip:popover-open').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 } })()`)
  await move(tipPoint.x, tipPoint.y); await sleep(100)
  assert(!await browser.evaluate(tipOpen), 'moving onto the preview did not dismiss it')

  // Leaving the tile closes it after a moment.
  await move(10, 10); await sleep(200)
  await move(first.x, first.y); await browser.waitFor(tipOpen, 5000)
  await move(10, 10); await sleep(260)
  assert(!await browser.evaluate(tipOpen), 'the preview remained after the pointer left the tile')

  // A smaller screen never schedules the preview.
  await browser.setViewport(800, 900)
  await browser.goto(service.base + '/en', { waitFor: 'document.querySelectorAll(".glyph-tile").length > 0', timeout: 60000 })
  await sleep(300)
  characterRequests.length = 0
  const narrow = await browser.evaluate(`(() => { const r = document.querySelector('.glyph-tile[data-unit]').getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 } })()`)
  await move(narrow.x, narrow.y); await sleep(1500)
  assert(!await browser.evaluate(tipOpen), 'the preview opened on a narrow screen')
  assert(characterRequests.length === 0, 'the narrow screen read a crop record')
  console.log('PASS crop context hover preview: dwell, placement, Escape, leave, narrow screen')
} finally {
  await browser?.close()
  await service.stop?.()
}
