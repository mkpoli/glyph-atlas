#!/usr/bin/env bun
/**
 * "Save & view next" in a real browser, against a disposable dataset: a save goes on through the list a
 * crop was opened from, whatever the reader did between opening it and saving it.
 *
 * Run through devrun:
 *   devrun bun apps/review/tools/advance-return-check.mjs
 */
import Browser from './browser.mjs'
import { boot, events, options } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser, failures = 0
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const shown = 'document.querySelector("dialog[open] .record-id code")?.textContent'
const closed = 'document.querySelector("dialog[open]") === null'
const ready = `${shown} && document.querySelector("dialog[open] .save-character")?.disabled === false`
const hydrated = 'document.documentElement.dataset.hydrated !== undefined'
const path = () => browser.evaluate('location.pathname + location.search')
const js = JSON.stringify

async function list(address = '/en') {
  await browser.goto(service.base + address, { waitFor: 'document.querySelectorAll(".glyph-grid [data-unit]").length > 6', timeout: 90000 })
  await browser.waitFor(hydrated, 60000)
  return browser.evaluate('[...document.querySelectorAll(".glyph-grid [data-unit], .glyph-grid [data-corpus]")].map(t => t.dataset.unit ?? t.dataset.corpus)')
}
async function open(id) {
  await browser.evaluate(`document.querySelector('.glyph-grid [data-unit=${js(id)}]').click()`)
  await browser.waitFor(`${shown} === ${js(id)} && ${ready}`, 60000)
}
async function reload() {
  await browser.evaluate('delete document.documentElement.dataset.hydrated, setTimeout(() => location.reload()), 1')
  await Bun.sleep(500)
  await browser.waitFor(hydrated, 60000)
}
async function toPage() {
  await browser.evaluate('document.querySelector("dialog[open] .crop-page a").click()')
  await browser.waitFor(`location.pathname.startsWith("/en/pages/") && ${closed}`, 60000)
  await Bun.sleep(400)
}
async function back(id) {
  await browser.evaluate('history.back()')
  await browser.waitFor(`${shown} === ${js(id)} && ${ready}`, 60000)
  await Bun.sleep(400)
}
/** Save the crop on show; the next one must open, and stay open. */
async function saveTo(next, from = null) {
  const before = from ?? await browser.evaluate(shown)
  await browser.evaluate('document.querySelector("dialog[open] .save-character").click()')
  await browser.waitFor(`${closed} || ${shown} !== ${js(before)}`, 60000)
  await Bun.sleep(500)
  const now = await browser.evaluate(`${shown} ?? null`)
  assert(now === next, `saving ${before} should show ${next}, not ${now} at ${await path()}`)
  assert(await path() === `/en/crop/${encodeURIComponent(next)}`, `the address is ${await path()}`)
  await browser.waitFor(ready, 60000)
}
/** A crop of the page, opened from the page. */
async function openOnPage() {
  const before = await path()
  await browser.waitFor('document.querySelectorAll("main button .box-seq").length > 1', 60000)
  await browser.evaluate('document.querySelectorAll("main button .box-seq")[1].closest("button").click()')
  await browser.waitFor(ready, 60000)
  return before
}
async function check(name, body) {
  try { await body(); console.log('PASS ' + name) }
  catch (e) { failures += 1; console.log(`FAIL ${name}: ${e.message}`) }
}

try {
  browser = await Browser.launch({ width: 1280, height: 900 })
  // The fixture's account services never answer, and a browser holds six connections to a host. Its crops
  // name no neighbours on the page, so each is given the one the check asks for.
  await browser.send('Page.addScriptToEvaluateOnNewDocument', { source: `(() => {
    const send = window.fetch
    window.fetch = async (input, init) => {
      if (String(input).startsWith('/api/')) return new Response('{}', { status: 404 })
      const answer = await send(input, init), neighbour = localStorage.getItem('check.neighbour')
      if (!neighbour || !answer.ok || !/\\/atlas\\/characters\\/[^/]+$/.test(String(input))) return answer
      return Response.json({ ...await answer.json(), context_crops: { previous: [], next: [{ id: neighbour, label: '' }] } })
    }
  })()` })
  await browser.writeAs('advance-return-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.exception?.description ?? m.params.exceptionDetails?.text) })
  await list()
  await browser.evaluate('localStorage.setItem("atlas.advance", "true")')
  const work = (await (await fetch(`${service.api}/documents`)).json().then(d => d.items ?? d.documents ?? d))[0].id
  const filtered = `/en?work=${encodeURIComponent(work)}`

  await check('saving straight away goes on', async () => {
    const ids = await list(filtered)
    await open(ids[0]); await saveTo(ids[1]); await saveTo(ids[2])
  })
  await check('Back from the whole page', async () => {
    const ids = await list(filtered)
    await open(ids[3]); await toPage(); await back(ids[3]); await saveTo(ids[4]); await saveTo(ids[5])
    await browser.evaluate('document.querySelector("dialog[open] .close-inspector").click()')
    await browser.waitFor(closed)
    await browser.waitFor(`location.pathname + location.search === ${js(filtered)}`)
  })
  await check('Back after editing the crop\'s box on the whole page', async () => {
    const ids = await list(filtered)
    await open(ids[3]); await toPage()
    await browser.waitFor('document.querySelector("main button.focused .box-seq")')
    await browser.evaluate('[...document.querySelectorAll("main .draw-toggle")].find(b => b.querySelector("kbd")?.textContent === "E").click()')
    await browser.evaluate('document.querySelector("main button.focused").click()')
    await Bun.sleep(200)
    for (let i = 0; i < 3; i++) await browser.key('ArrowRight')
    await browser.waitFor('document.querySelector("main .batch-save")')
    await browser.evaluate('document.querySelector("main .batch-save").click()')
    await browser.waitFor('!document.querySelector("main .batch-save")')
    await Bun.sleep(500)
    await back(ids[3]); await saveTo(ids[4])
  })
  await check('Back from the whole page, stepped and twice over', async () => {
    const ids = await list(filtered)
    await open(ids[3]); await toPage(); await back(ids[3]); await saveTo(ids[4])
    await toPage(); await back(ids[4]); await saveTo(ids[5])
  })
  await check('Back from the whole page, past the crops already reviewed', async () => {
    await browser.evaluate('localStorage.setItem("atlas.advance.skipReviewed", "true")')
    try {
      const ids = await list(filtered)
      const done = await browser.evaluate('[...document.querySelectorAll(".decided-checked[data-unit]")].map(t => t.dataset.unit)')
      const from = ids.findIndex((id, i) => i && done.includes(id)) - 1
      assert(from >= 0, 'the checks before this one left reviewed crops in the list')
      await open(ids[from]); await toPage(); await back(ids[from])
      await saveTo(ids.find((id, i) => i > from && !done.includes(id)))
    } finally { await browser.evaluate('localStorage.setItem("atlas.advance.skipReviewed", "false")') }
  })
  await check('Back after opening and closing a crop on the whole page', async () => {
    const ids = await list(filtered)
    await open(ids[3]); await toPage(); await openOnPage()
    await browser.evaluate('document.querySelector("dialog[open] .close-inspector").click()')
    await browser.waitFor(`${closed} && location.pathname.startsWith("/en/pages/")`)
    await Bun.sleep(300)
    await back(ids[3]); await saveTo(ids[4])
  })
  await check('a crop reloaded at its own address', async () => {
    const ids = await list(filtered)
    await open(ids[3]); await reload(); await browser.waitFor(ready); await saveTo(ids[4])
    await reload(); await browser.waitFor(ready); await saveTo(ids[5])
    await toPage(); await back(ids[5]); await saveTo(ids[6])
  })
  await check('the whole page reloaded, then Back', async () => {
    const ids = await list(filtered)
    await open(ids[3]); await toPage(); await reload(); await back(ids[3]); await saveTo(ids[4])
  })
  await check('an older crop entry after a reload and a new list', async () => {
    const ids = await list(filtered)
    await open(ids[3]); await toPage(); await reload()
    await openOnPage()
    await browser.evaluate('history.back()')
    await browser.waitFor(closed)
    await back(ids[3]); await saveTo(ids[4])
  })
  await check('a neighbour on the page opened in place', async () => {
    // A character's own list, beside a crop of another character.
    const all = await list(filtered), ids = await list('/en/character/U+3044')
    await Bun.sleep(1500)
    const read = await browser.evaluate('[...document.querySelectorAll(".glyph-grid [data-unit]")].map(t => t.dataset.unit)')
    const target = all.find(id => !read.includes(id))
    assert(target, 'the character\'s list holds every crop')
    await browser.evaluate(`localStorage.setItem('check.neighbour', ${js(target)})`)
    try {
      await open(ids[2])
      await browser.waitFor('document.querySelector("dialog[open] a.neighbor-tile")')
      await browser.evaluate('document.querySelector("dialog[open] a.neighbor-tile").click()')
      await browser.waitFor(`${shown} === ${js(target)} && ${ready}`)
      await saveTo(ids[2]); await saveTo(ids[3])
    } finally { await browser.evaluate('localStorage.removeItem("check.neighbour")') }
  })
  await check('a round of Quick Review, Back from the whole page', async () => {
    await browser.goto(service.base + '/en/review', { waitFor: 'document.querySelectorAll(".quiz-tile").length > 2', timeout: 90000 })
    await browser.waitFor(hydrated)
    const ids = await browser.evaluate('[...document.querySelectorAll(".quiz-tile")].map(t => t.dataset.unit)')
    const before = await browser.evaluate('[...document.querySelectorAll(".quiz-tile")][0].outerHTML.match(/<button[^>]*>/g).join("\\n")')
    await browser.evaluate('(document.querySelector(".quiz-tile .quiz-inspect, .quiz-tile .inspect, .quiz-tile [class*=inspect], .quiz-tile [class*=open]") ?? { click() { throw new Error("no inspect button") } }).click()').catch(e => { throw new Error(e.message + before) })
    await browser.waitFor(ready)
    const first = await browser.evaluate(shown), at = ids.indexOf(first)
    await toPage(); await back(first); await Bun.sleep(1500)
    assert(await browser.evaluate(`${shown} ?? null`) === first, `the round closed the crop at ${await path()}`)
    await saveTo(ids[at + 1])
  })
  if (errors.length) { failures += 1; console.log('FAIL page errors: ' + errors.join('; ')) }
  console.log(`${events(config.directory).length} reviews recorded; ${failures} failed`)
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
process.exit(failures ? 1 : 0)
