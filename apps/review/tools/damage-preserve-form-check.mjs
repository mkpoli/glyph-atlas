#!/usr/bin/env bun
/**
 * Toggling 虫損 (Worm damage) in the review inspector must preserve newly added IDS forms
 * and other unsaved inspector selections (issue #3180).
 *
 * Run through devrun:
 *   devrun bun apps/review/tools/damage-preserve-form-check.mjs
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
const chips = 'document.querySelectorAll("dialog[open] .crop-form .form-chip")'
const claimed = id => {
  const db = new Database(join(config.directory, 'review.sqlite'), { readonly: true })
  try {
    return db.query(`SELECT r.value FROM assertions a JOIN forms f ON f.id=a.object JOIN representations r ON r.id=f.anchor
      WHERE a.subject=? AND a.predicate='has_form' AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract')
      ORDER BY a.rowid`).all(id).map(row => row.value)
  } finally { db.close() }
}

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('damage-preserve-form-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })

  for (const point of ['U+3042']) await fetch(`${service.base}/layers/characters/${encodeURIComponent(point)}?expand=none`)

  const stored = units(config.directory)
  const targetId = Object.entries(stored).find(([, unit]) => unit.active && unit.unicode === 'U+3042')?.[0]
  assert(targetId, 'the fixture has an active crop written as あ')

  await browser.goto(`${service.base}/en/crop/${encodeURIComponent(targetId)}`, { waitFor: ready, timeout: 90000 })
  await browser.waitFor(`${chips}.length > 2`, 30000)

  // Add a new IDS form via +IDS.
  const idsForm = '⿰⿱匕失⿱コ疋'
  const hasChip = `[...${chips}].some(c => c.dataset.form === ${JSON.stringify(idsForm)} && c.getAttribute('aria-pressed') === 'true')`
  await browser.evaluate('document.querySelector("dialog[open] .form-add-ids").click()')
  await browser.waitFor('!!document.querySelector("dialog[open] .ids-field input")', 20000)
  await browser.evaluate(`(() => { const i = document.querySelector('dialog[open] .ids-field input'); i.focus(); i.value = ${JSON.stringify(idsForm)}; i.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  await browser.waitFor('!document.querySelector("dialog[open] .ids-pending") && !!document.querySelector("dialog[open] .ids-tree") && (() => { const b = document.querySelector("dialog[open] .ids-use"); return Boolean(b && !b.disabled) })()', 15000)
  await browser.evaluate('document.querySelector("dialog[open] .ids-use").click()')
  try {
    await browser.waitFor(hasChip, 10000)
  } catch (e) {
    const debug = await browser.evaluate(`({
      chips: [...${chips}].map(c => ({ form: c.dataset.form, pressed: c.getAttribute('aria-pressed'), text: c.textContent })),
      composing: Boolean(document.querySelector('dialog[open] .form-composer')),
      input: document.querySelector('dialog[open] .ids-field input')?.value,
      useDisabled: document.querySelector('dialog[open] .ids-use')?.disabled,
    })`)
    throw new Error(`${e.message}\ndebug: ${JSON.stringify(debug)}`)
  }

  // Also pick an unsaved style selection.
  const pickedStyle = await browser.evaluate(`(() => {
    const btn = [...document.querySelectorAll('dialog[open] .style-field button')].find(b => b.getAttribute('aria-pressed') !== 'true')
    if (!btn) return null
    btn.click()
    return btn.textContent.trim()
  })()`)
  assert(pickedStyle, 'could not pick an unsaved style')
  await browser.waitFor(`[...document.querySelectorAll('dialog[open] .style-field button')].some(b => b.textContent.trim() === ${JSON.stringify(pickedStyle)} && b.getAttribute('aria-pressed') === 'true')`, 5000)

  // Toggle 虫損 (Worm damage) ON.
  assert(await browser.evaluate('document.querySelector("dialog[open] .damage-toggle")?.getAttribute("aria-checked")') === 'false', 'worm damage starts off')
  await browser.evaluate('document.querySelector("dialog[open] .damage-toggle").click()')
  await browser.waitFor('document.querySelector("dialog[open] .damage-toggle")?.getAttribute("aria-checked") === "true" && !document.querySelector("dialog[open] .damage-toggle")?.disabled', 15000)
  // Wait a beat so any asynchronous form-bar reload effect would settle.
  await new Promise(resolve => setTimeout(resolve, 400))

  const hasIdsAfterOn = await browser.evaluate(hasChip)
  assert(hasIdsAfterOn, `toggling Worm damage ON dropped the newly added IDS form ${idsForm}`)
  const styleKeptAfterOn = await browser.evaluate(`[...document.querySelectorAll('dialog[open] .style-field button')].some(b => b.textContent.trim() === ${JSON.stringify(pickedStyle)} && b.getAttribute('aria-pressed') === 'true')`)
  assert(styleKeptAfterOn, `toggling Worm damage ON dropped the unsaved style selection ${pickedStyle}`)

  // Toggle 虫損 (Worm damage) OFF again and confirm state is still preserved.
  await browser.evaluate('document.querySelector("dialog[open] .damage-toggle").click()')
  await browser.waitFor('document.querySelector("dialog[open] .damage-toggle")?.getAttribute("aria-checked") === "false" && !document.querySelector("dialog[open] .damage-toggle")?.disabled', 15000)
  await new Promise(resolve => setTimeout(resolve, 400))

  const hasIdsAfterOff = await browser.evaluate(hasChip)
  assert(hasIdsAfterOff, `toggling Worm damage OFF dropped the newly added IDS form ${idsForm}`)

  // Save and verify the newly added IDS form is persisted.
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  assert(JSON.stringify(claimed(targetId)) === JSON.stringify([idsForm]), `the IDS form was not persisted after toggling Worm damage: ${claimed(targetId)}`)

  assert(!errors.length, 'page errors: ' + errors.join('; '))
  console.log('PASS toggling Worm damage preserves newly added IDS form and unsaved inspector selections')
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
