#!/usr/bin/env bun
/**
 * A sequence being edited in a crop's IDS editor is saved with the crop, in a real browser against a
 * disposable dataset: an unfinished one stops the save and stays on screen, and a whole one is saved
 * as the crop's written form without its own Use button, also when the save goes on to the next crop.
 *
 *   devrun bun apps/review/tools/ids-draft-save-check.mjs
 */
import { Database } from 'bun:sqlite'
import { join } from 'node:path'
import Browser from './browser.mjs'
import { boot, options, units } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const ready = 'document.querySelector("dialog[open] .crop-viewport")?.dataset.ready === "true" && !document.querySelector(".save-character")?.disabled'
const claimed = id => {
  const db = new Database(join(config.directory, 'review.sqlite'), { readonly: true })
  try {
    return db.query(`SELECT r.value FROM assertions a JOIN forms f ON f.id=a.object JOIN representations r ON r.id=f.anchor
      WHERE a.subject=? AND a.predicate='has_form' AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract')
      ORDER BY a.rowid`).all(id).map(row => row.value)
  } finally { db.close() }
}
const value = () => browser.evaluate(`document.querySelector('dialog[open] .ids-field input').value`)
const becomes = text => browser.waitFor(`document.querySelector('dialog[open] .ids-field input').value === ${JSON.stringify(text)}`)
  .catch(async () => { throw new Error(`the sequence is ${JSON.stringify(await value())}, not ${JSON.stringify(text)}`) })
const typeSequence = text => browser.evaluate(`(() => { const i = document.querySelector('dialog[open] .ids-field input'); i.focus(); i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input', { bubbles: true })); i.blur() })()`)

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('ids-draft-save-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  const id = Object.entries(units(config.directory)).find(([, unit]) => unit.active && unit.unicode === 'U+3042')[0]
  await browser.goto(`${service.base}/en/crop/${encodeURIComponent(id)}`, { waitFor: ready, timeout: 90000 })
  // The crop is named 疑 first, as a review of it.
  const renamed = await browser.evaluate(`(async () => {
    const crop = await (await fetch('/atlas/characters/${encodeURIComponent(id)}')).json()
    const response = await fetch('/layers/units/${encodeURIComponent(id)}', { method: 'POST', headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ id: crypto.randomUUID(), revision: crop.revision, image_sha256: crop.image_sha256, verdict: 'wrong', issue: 'character', character: '疑' }) })
    return response.status
  })()`)
  assert(renamed === 200, `the crop could not be named 疑: ${renamed}`)
  const card = await fetch(`${service.base}/layers/characters/U%2B7591?expand=none`)
  assert(card.ok, `疑's card could not be read: ${card.status}`)
  const save = () => browser.evaluate('document.querySelector(".save-character").click()')
  const composer = async () => {
    await browser.waitFor('document.querySelector(".form-add-ids") && !document.querySelector(".form-add-ids").disabled')
    await browser.evaluate('document.querySelector(".form-add-ids").click()')
    await browser.waitFor(`!!document.querySelector('dialog[open] .ids-field input')?.value`, 30000)
  }
  const compose = async () => {
    await browser.goto(`${service.base}/en/crop/${encodeURIComponent(id)}`, { waitFor: ready, timeout: 90000 })
    await composer()
  }

  await compose()
  await typeSequence('⿰糸⿱幺')
  await save()
  await browser.waitFor('!!document.querySelector("dialog[open] .error-message")')
  assert((await value()).startsWith('⿰糸⿱幺'), 'an unfinished sequence was dropped by the save: ' + await value())
  assert(!claimed(id).length, 'an unfinished sequence was saved: ' + claimed(id))
  console.log('PASS an unfinished sequence stops the save and stays on screen')

  await typeSequence('⿰糸⿱幺十')
  await becomes('⿰糸⿱幺十')
  await save()
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  assert(claimed(id).includes('⿰糸⿱幺十'), 'the edited sequence was not saved with the crop: ' + claimed(id))
  assert(units(config.directory)[id].unicode === 'U+7591', "the form changed the crop's character")
  console.log('PASS saving takes the sequence being edited')

  // Opened and left as it was, the editor adds nothing to the save.
  const before = claimed(id).length
  await compose()
  await save()
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  assert(claimed(id).length === before, 'an untouched editor saved a form: ' + claimed(id))
  console.log('PASS an untouched editor saves no form')

  // Opened from a list with Save and next on, the save goes on to the crop after it.
  await browser.goto(`${service.base}/en`, { waitFor: 'document.querySelectorAll("button[data-unit]").length > 1', timeout: 60000 })
  await browser.evaluate('localStorage.setItem("atlas.advance", "true")')
  await browser.goto(`${service.base}/en`, { waitFor: 'document.querySelectorAll("button[data-unit]").length > 1', timeout: 60000 })
  const listed = await browser.evaluate('[...document.querySelectorAll("button[data-unit]")].map(tile => tile.dataset.unit)')
  assert(listed.indexOf(id) >= 0 && listed.indexOf(id) < listed.length - 1, 'the crop has no other after it in the list')
  await browser.evaluate(`document.querySelector('button[data-unit="${id}"]').click()`)
  await browser.waitFor(ready, 60000)
  await composer()
  await typeSequence('⿰糸⿱幺土')
  await becomes('⿰糸⿱幺土')
  await save()
  await browser.waitFor(`location.pathname.includes(${JSON.stringify(encodeURIComponent(listed[listed.indexOf(id) + 1]))})`, 30000)
  assert(claimed(id).includes('⿰糸⿱幺土'), 'the edited sequence was lost by a save that goes on: ' + claimed(id))
  console.log('PASS a save that goes on to the next crop takes it too')
  assert(!errors.length, 'page errors: ' + errors.join('; '))
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
