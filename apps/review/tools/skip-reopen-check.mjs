#!/usr/bin/env bun
/**
 * Skip on a crop that was already checked, in a real browser against a disposable dataset: the crop
 * goes back to unreviewed with its character kept, and the page says so. A crop nobody has checked
 * is still skipped with nothing written.
 *
 *   devrun bun apps/review/tools/skip-reopen-check.mjs [--shots DIR]
 */
import { join } from 'node:path'
import { mkdirSync } from 'node:fs'
import Browser from './browser.mjs'
import { boot, events, options, units } from './harness.mjs'

const config = options()
const service = await boot(config)
const shotsAt = process.argv.indexOf('--shots'), shots = shotsAt >= 0 ? process.argv[shotsAt + 1] : null
if (shots) mkdirSync(shots, { recursive: true })
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const ready = 'document.querySelector("dialog[open] .crop-viewport")?.dataset.ready === "true" && !document.querySelector(".save-character")?.disabled'
const closed = 'document.querySelector("dialog[open]") === null'
const skip = 'document.querySelector("dialog[open] .skip-card")'

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('skip-reopen-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  const [id, unit] = Object.entries(units(config.directory)).find(([, each]) => each.active && each.unicode === 'U+3042')
  const open = () => browser.goto(`${service.base}/en/crop/${encodeURIComponent(id)}`, { waitFor: ready, timeout: 90000 })
  const shown = () => browser.evaluate(`fetch('/atlas/characters/${encodeURIComponent(id)}').then(r => r.json())`)
  const count = () => events(config.directory).length

  await open()
  const start = count(), first = await browser.evaluate(`${skip}.querySelector('.issue-hint').textContent`)
  await browser.evaluate(`${skip}.click()`)
  await browser.waitFor(closed, 30000)
  assert(count() === start, 'skipping an unchecked crop wrote an event')
  console.log('PASS skipping an unchecked crop writes nothing')

  await open()
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor(closed, 30000)
  const checked = await shown()
  assert(checked.state === 'checked', `the crop is ${checked.state}, not checked`)
  await open()
  const hint = await browser.evaluate(`${skip}.querySelector('.issue-hint').textContent`)
  assert(hint !== first && /not checked/.test(hint), `Skip does not say what it does to a checked crop: ${hint}`)
  await browser.evaluate(`${skip}.click()`)
  await browser.waitFor('/not checked/.test(document.querySelector(".save-toast")?.textContent ?? "")', 30000)
  await browser.waitFor(closed, 30000)
  if (shots) await Bun.write(join(shots, 'skip-reopened.png'), Buffer.from((await browser.send('Page.captureScreenshot', { format: 'png' })).data, 'base64'))
  const now = await shown()
  assert(now.state === 'pending', `the crop is ${now.state}, not unreviewed`)
  assert(now.written_character === checked.written_character && JSON.stringify(now.box) === JSON.stringify(checked.box), 'the crop lost its data')
  assert(units(config.directory)[id].unicode === unit.unicode, 'the crop lost its character')

  // With Next after saving on, the dialog stays open on the next crop, and the notice shows over it.
  const listed = `document.documentElement.dataset.hydrated !== undefined && !!document.querySelector('button[data-unit="${id}"]')`
  await open()
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor(closed, 30000)
  await browser.evaluate('localStorage.setItem("atlas.advance", "true")')
  await browser.goto(`${service.base}/en?work=${encodeURIComponent(unit.document_id)}`, { waitFor: listed, timeout: 60000 })
  await browser.evaluate(`document.querySelector('button[data-unit="${id}"]').click()`)
  await browser.waitFor(ready, 60000)
  await browser.evaluate(`${skip}.click()`)
  await browser.waitFor('/not checked/.test(document.querySelector(".save-toast")?.textContent ?? "")', 30000)
  await browser.waitFor(`!location.pathname.includes(${JSON.stringify(encodeURIComponent(id))}) && !!document.querySelector('dialog[open]')`, 30000)
  assert(await browser.evaluate('document.querySelector(".save-toast").matches(":popover-open")'), 'the notice is under the dialog')
  if (shots) await Bun.write(join(shots, 'skip-reopened-next.png'), Buffer.from((await browser.send('Page.captureScreenshot', { format: 'png' })).data, 'base64'))
  assert((await shown()).state === 'pending', 'the crop is still checked')
  assert(!errors.length, 'page errors: ' + errors.join('; '))
  console.log('PASS skipping a checked crop makes it unreviewed, keeps its data and says so')
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
