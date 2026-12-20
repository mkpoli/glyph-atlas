#!/usr/bin/env bun
/**
 * A joined crop's characters, typed as a run, in a real browser against a disposable dataset.
 *
 * A reader with a Chinese or Japanese IME commits characters into the box and presses Enter at
 * once: what was typed is taken whether or not the search has answered, and Backspace in the empty
 * box takes the last character back.
 *
 * Run through devrun:
 *   devrun bun apps/review/tools/joined-run-check.mjs
 */
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const ready = 'document.querySelector("dialog[open] .crop-viewport")?.dataset.ready === "true" && !document.querySelector(".save-character")?.disabled'
const box = 'dialog[open] .suggestion-pick input'
const pickedText = `(document.querySelector('dialog[open] .suggestion-choice.picked button')?.textContent.replace('×', '').trim() ?? '')`

/** What an IME does: a composition shown in the box, then the committed text. */
async function compose(reading, text) {
  for (let i = 1; i <= reading.length; i++) {
    const part = reading.slice(0, i)
    await browser.send('Input.imeSetComposition', { text: part, selectionStart: part.length, selectionEnd: part.length })
    await Bun.sleep(30)
  }
  await browser.send('Input.insertText', { text })
}

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('joined-run-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  await browser.goto(`${service.base}/zh-Hans`, { waitFor: 'document.querySelectorAll(".glyph-grid [data-unit]").length > 3', timeout: 90000 })
  await browser.evaluate(`document.querySelector('.glyph-grid [data-unit]').click()`)
  await browser.waitFor(ready, 60000)
  await browser.key('m')
  await browser.waitFor(`!!document.querySelector('${box}')`)

  // Two characters committed one after another, and Enter straight after the second: the search
  // for the run has not answered yet.
  await browser.evaluate(`document.querySelector('${box}').focus()`)
  await compose('sa', '卅')
  await compose('san', '三')
  await browser.key('Enter')
  await browser.waitFor(`${pickedText} === '卅三'`, 3000)
  assert(await browser.evaluate(`document.querySelector('${box}').value`) === '', 'the box keeps the run it took')
  await Bun.sleep(600)
  assert(!await browser.evaluate(`!!document.querySelector('dialog[open] .suggestion-pick .candidate-list')`), 'the rows stay open under the emptied box')
  console.log('PASS Enter takes a typed run before the search answers')

  // A character typed after the run is added to it.
  await compose('yi', '一')
  await browser.key('Enter')
  await browser.waitFor(`${pickedText} === '卅三一'`, 3000)
  console.log('PASS a character typed after the run joins it')

  // Backspace in the empty box takes back the last character, and the last one clears the run.
  await browser.key('Backspace')
  await browser.waitFor(`${pickedText} === '卅三'`, 3000)
  await browser.key('Backspace')
  await browser.key('Backspace')
  await browser.waitFor(`${pickedText} === ''`, 3000)
  console.log('PASS Backspace in the empty box takes back the last character')

  // One character committed and Enter at once is taken as typed too.
  await compose('san', '三')
  await browser.key('Enter')
  await browser.waitFor(`${pickedText} === '三'`, 5000)
  console.log('PASS Enter takes one typed character before the search answers')

  // Latin letters are a reading: Enter on one that finds nothing keeps the run as it was.
  await browser.send('Input.insertText', { text: 'qxq' })
  await browser.key('Enter')
  await Bun.sleep(1500)
  assert(await browser.evaluate(pickedText) === '三', 'Enter on a reading put its letters into the run')
  console.log('PASS Enter on a reading never adds its letters')

  assert(!errors.length, `page errors: ${errors.join('; ')}`)
} finally {
  await browser?.close()
  await service.stop?.()
}
