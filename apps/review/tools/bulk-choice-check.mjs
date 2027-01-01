#!/usr/bin/env bun
/**
 * The character chosen in the selection bar, or the bar of a quiz round, holds for one selection: after a save, and after the selection is emptied,
 * the next crops are not given it until it is chosen again.
 *
 * Run through devrun, against the last build:
 *   devrun bun apps/review/tools/bulk-choice-check.mjs
 */
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const BOX = '.bulk-assign input'
const tap = n => browser.evaluate(`document.querySelectorAll('.glyph-grid .glyph-tile')[${n}].click()`)
const apply = () => browser.evaluate(`(b => ({ text: b.innerText.trim(), off: b.disabled }))(document.querySelector('.bulk-apply'))`)
const box = () => browser.evaluate(`document.querySelector('${BOX}').value`)
const count = n => browser.waitFor(`document.querySelector('.bulk-count')?.innerText === '${n} selected'`)
const button = text => browser.evaluate(`[...document.querySelectorAll('.bulk-bar button')].find(b => b.textContent.trim() === '${text}').click()`)
const choose = async char => {
  await browser.evaluate(`(() => { const field = document.querySelector('${BOX}'); field.focus()
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, '${char}')
    field.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: '${char}' })) })()`)
  await browser.waitFor(`document.querySelector('.bulk-assign .candidate') !== null`)
  await browser.evaluate(`document.querySelector('.bulk-assign .candidate').click()`)
  await browser.waitFor(`!document.querySelector('.bulk-apply').disabled`)
}

try {
  browser = await Browser.launch({ width: 1280, height: 900 })
  await browser.writeAs('bulk-choice', { anonymous: false })
  const sent = []
  browser.listeners.push(m => { if (m.method === 'Network.requestWillBeSent' && m.params.request.url.endsWith('/atlas/corrections')) sent.push(JSON.parse(m.params.request.postData)) })
  await browser.send('Network.enable')
  await browser.goto(`${service.base}/en`, { waitFor: `document.querySelectorAll('.glyph-grid .glyph-tile').length > 3` })
  await browser.waitFor(`document.querySelector('.select-toggle') !== null`)
  await browser.evaluate(`document.querySelector('.select-toggle').click()`)
  await browser.waitFor(`document.querySelector('.bulk-bar') !== null`)

  await tap(0); await count(1)
  await choose('勤')
  assert((await apply()).text.includes('勤'), 'the button does not name the character')
  await tap(1); await count(2)
  assert(!(await apply()).off, 'a second crop dropped the choice')
  await browser.evaluate(`document.querySelector('.bulk-apply').click()`)
  await browser.waitFor(`document.querySelector('.bulk-bar').innerText.includes('Undo')`)
  assert(sent.length === 1 && sent[0].character === '勤', `the save sent ${JSON.stringify(sent)}`)

  await button('Clear'); await count(0)
  await tap(2); await count(1)
  let now = await apply()
  assert(now.off && !now.text.includes('勤') && await box() === '', `the next crop would be given the last character: ${JSON.stringify(now)}, the box holds “${await box()}”`)
  assert(await browser.evaluate(`[...document.querySelectorAll('.bulk-choice')].some(b => b.textContent.includes('勤') && b.getAttribute('aria-pressed') === 'false')`),
    'the last character is not among the choices')
  await browser.evaluate(`[...document.querySelectorAll('.bulk-choice')].find(b => b.textContent.includes('勤')).click()`)
  await browser.waitFor(`document.querySelector('.bulk-apply').innerText.includes('勤')`)

  // Chosen and not saved: emptying the selection lets go of it too.
  await button('Clear'); await count(0)
  await tap(3); await count(1)
  now = await apply()
  assert(now.off, `a character chosen for crops since dropped is still set: ${JSON.stringify(now)}`)
  assert(sent.length === 1, 'something was saved without a press on the button')

  // The bar of a quiz round.
  const FIELD = '.form-bar .character-search input'
  const pick = n => browser.evaluate(`document.querySelectorAll('.quiz-tile .quiz-choice')[${n}].click()`)
  const searched = () => browser.evaluate(`(b => ({ off: b.disabled, box: document.querySelector('${FIELD}').value }))(document.querySelector('.assign-searched'))`)
  await browser.goto(`${service.base}/en/review`, { waitFor: `document.querySelectorAll('.quiz-tile .quiz-choice').length > 3` })
  await pick(0)
  await browser.waitFor(`document.querySelector('${FIELD}') !== null`)
  await browser.evaluate(`(() => { const field = document.querySelector('${FIELD}'); field.focus()
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(field, '勤')
    field.dispatchEvent(new InputEvent('input', { bubbles: true, inputType: 'insertText', data: '勤' })) })()`)
  await browser.waitFor(`document.querySelector('.form-bar .candidate') !== null`)
  await browser.evaluate(`document.querySelector('.form-bar .candidate').click()`)
  await browser.waitFor(`!document.querySelector('.assign-searched').disabled`)
  await browser.evaluate(`document.querySelector('.assign-searched').click()`)
  await browser.waitFor(`document.querySelector('.form-done') !== null`)
  await pick(1)
  await browser.waitFor(`document.querySelector('.assign-searched') !== null`)
  const next = await searched()
  assert(next.off && !next.box, `the next crop of a quiz would be given the last character: ${JSON.stringify(next)}`)
  console.log('bulk-choice-check passed')
} finally {
  await browser?.close()
  await service.stop()
}
