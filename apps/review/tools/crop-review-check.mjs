#!/usr/bin/env bun
/**
 * One crop review panel, in a real browser, against a disposable dataset.
 *
 * The inspector and Quick Review's review step judge a crop with the same panel: the problem cards
 * answer W, M, B and X, S skips, ← and → step through the inspector's list, and another character is
 * picked from the search rather than typed.
 *
 * Run through devrun:
 *   devrun bun apps/review/tools/crop-review-check.mjs
 */
import { Database } from 'bun:sqlite'
import { join } from 'node:path'
import Browser from './browser.mjs'
import { boot, events, options, units } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const shown = 'document.querySelector("dialog[open] .record-id code")?.textContent'
const ready = 'document.querySelector("dialog[open] .crop-viewport")?.dataset.ready === "true" && !document.querySelector(".save-character")?.disabled'
const pressed = issue => `document.querySelector('dialog[open] [data-issue="${issue}"]')?.getAttribute('aria-pressed') === 'true'`

// A crop's standing form claims in the ledger, oldest first, by the value each names.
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
  await browser.writeAs('crop-review-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  await browser.goto(`${service.base}/en`, { waitFor: 'document.querySelectorAll(".glyph-grid [data-unit]").length > 3', timeout: 90000 })
  const ids = await browser.evaluate('[...document.querySelectorAll(".glyph-grid [data-unit]")].map(t => t.dataset.unit)')
  const id = ids.find(each => units(config.directory)[each]?.unicode !== 'U+30AB')
  await browser.evaluate(`document.querySelector('.glyph-grid [data-unit="${id}"]').click()`)
  await browser.waitFor(ready, 60000)

  for (const [key, issue] of [['w', 'character'], ['m', 'merged'], ['b', 'crop'], ['x', 'blank']]) {
    await browser.key(key)
    await browser.waitFor(pressed(issue))
  }
  assert(!await browser.evaluate('!!document.querySelector("dialog[open] .skip-character")'), 'the inspector keeps a second Skip in its footer')
  assert(await browser.evaluate('!!document.querySelector("dialog[open] .crop-review [data-issue=skip]")'), 'the inspector has no Skip card')
  console.log('PASS W M B X choose the problem cards')

  // A bad crop stands beside a wrong or joined character; a blank stands alone; a card pressed again is taken back.
  {
    const chosen = () => browser.evaluate(`[...document.querySelectorAll('dialog[open] .issue-card[aria-pressed="true"]')].map(card => card.dataset.issue).join(' ')`)
    const adding = () => browser.evaluate(`[...document.querySelectorAll('dialog[open] .issue-card:has(.issue-adds)')].map(card => card.dataset.issue).join(' ')`)
    const press = async (key, expected) => {
      await browser.evaluate('document.activeElement?.blur()')
      await browser.key(key)
      await browser.waitFor(`[...document.querySelectorAll('dialog[open] .issue-card[aria-pressed="true"]')].map(card => card.dataset.issue).join(' ') === ${JSON.stringify(expected)}`)
    }
    await press('x', '')
    assert(await adding() === '', 'a card offers to add with nothing chosen')
    await press('w', 'character')
    assert(await adding() === 'crop', 'a wrong character offers no bad crop beside it')
    await press('b', 'character crop')
    assert(await chosen() === 'character crop', 'a wrong character and a bad crop are not both chosen')
    await press('m', 'merged crop')
    await press('b', 'merged')
    await press('b', 'merged crop')
    await press('x', 'blank')
    await press('x', '')
    console.log('PASS a bad crop stands beside a wrong or joined character')
  }

  const position = await browser.evaluate(shown)
  // B took the keyboard into the page view to redraw the crop, where the arrows belong to the view.
  await browser.evaluate('document.activeElement?.blur()')
  await browser.key('ArrowRight')
  await browser.waitFor(`${shown} && ${shown} !== ${JSON.stringify(position)}`)
  await browser.key('ArrowLeft')
  await browser.waitFor(`${shown} === ${JSON.stringify(position)}`)
  await browser.waitFor(ready, 60000)
  console.log('PASS ← and → step through the list')

  // A crop saved as looking right shows that decision when the reader steps back to it, and its
  // chosen button moves on without writing again.
  {
    const firstId = await browser.evaluate(shown)
    const advance = on => browser.evaluate(`document.querySelector('dialog[open] .advance-switch[aria-checked="${!on}"]')?.click()`)
    await advance(true)
    await browser.evaluate('document.querySelector(".save-character").click()')
    await browser.waitFor(`${shown} && ${shown} !== ${JSON.stringify(firstId)}`, 30000)
    await browser.waitFor(ready, 60000)
    assert(!await browser.evaluate('document.querySelector(".save-character").classList.contains("chosen")'), 'a crop not yet decided shows a decision')
    await browser.key('ArrowLeft')
    await browser.waitFor(`${shown} === ${JSON.stringify(firstId)}`)
    await browser.waitFor(ready, 60000)
    assert(await browser.evaluate('document.querySelector(".save-character").classList.contains("chosen")'), 'the saved decision is not shown on stepping back')
    const mark = events(config.directory).length
    await browser.evaluate('document.querySelector(".save-character").click()')
    await browser.waitFor(`${shown} !== ${JSON.stringify(firstId)}`, 30000)
    assert(events(config.directory).length === mark, 'the chosen decision was saved a second time')
    await browser.key('ArrowLeft')
    await browser.waitFor(`${shown} === ${JSON.stringify(firstId)}`)
    await browser.waitFor(ready, 60000)
    await browser.key('w')
    await browser.waitFor(pressed('character'))
    assert(!await browser.evaluate('document.querySelector(".save-character").classList.contains("chosen")'), 'a changed decision still shows as chosen')
    await advance(false)
    console.log('PASS a saved decision is shown on stepping back and is not saved again')

    // Written since by something other than this dialog, the crop no longer shows the old decision.
    await browser.evaluate('document.querySelector("dialog[open] .close-inspector").click()')
    await browser.waitFor('document.querySelector("dialog[open]") === null')
    const status = await browser.evaluate(`(async () => {
      const crop = await (await fetch('/atlas/characters/' + encodeURIComponent(${JSON.stringify(firstId)}))).json()
      const response = await fetch('/atlas/characters/' + encodeURIComponent(crop.id), { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ id: crypto.randomUUID(), revision: crop.revision, image_sha256: crop.image_sha256, verdict: 'wrong', issue: 'blank', correction: null }) })
      return response.status
    })()`)
    assert(status === 200, `the outside write was refused: ${status}`)
    // What the page read ahead of the write expires first.
    await new Promise(resolve => setTimeout(resolve, 21000))
    await browser.evaluate(`document.querySelector('.glyph-grid [data-unit="${firstId}"]').click()`)
    // The redrawn page view is not needed here; the save button is enabled once the record is read.
    await browser.waitFor(`${shown} === ${JSON.stringify(firstId)} && !document.querySelector(".save-character")?.disabled`, 60000)
    assert(!await browser.evaluate('document.querySelector(".save-character").classList.contains("chosen")'), 'a decision overtaken by another write still shows as chosen')
    console.log('PASS a decision overtaken by another write is not shown')
  }

  // The title's picker opens the same wrong-character workflow as the problem card.
  await browser.evaluate('document.querySelector("dialog[open] .glyph-button").click()')
  await browser.waitFor('!!document.querySelector("dialog[open] .grapheme-picker .quiet-link")')
  await browser.evaluate('document.querySelector("dialog[open] .grapheme-picker .quiet-link").click()')
  await browser.waitFor(pressed('character'))
  await browser.waitFor('!!document.querySelector("dialog[open] .suggestion-pick input")')
  assert(!await browser.evaluate('!!document.querySelector(".grapheme-picker")'), 'the title picker stayed open')
  assert(!await browser.evaluate('!!document.querySelector("dialog[open] .typed-choice")'), 'a free text field is still offered')
  await browser.evaluate('document.querySelector("dialog[open] [data-issue=character]").click()')

  // Choosing カ through the title keeps that form, although か heads its grapheme, and enables Save.
  await browser.evaluate('document.querySelector("dialog[open] .glyph-button").click()')
  await browser.waitFor('!!document.querySelector("dialog[open] .grapheme-picker input")')
  await browser.evaluate(`(() => { const i = document.querySelector('dialog[open] .grapheme-picker input'); i.focus(); i.value = 'カ'; i.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  await browser.waitFor(`[...document.querySelectorAll('dialog[open] .grapheme-picker .candidate')].some(c => c.textContent.includes('U+30AB'))`, 20000)
  await browser.evaluate(`[...document.querySelectorAll('dialog[open] .grapheme-picker .candidate')].find(c => c.textContent.includes('U+30AB')).click()`)
  await browser.waitFor('document.querySelector("dialog[open] .suggestion-choice.picked")?.textContent.includes("カ")')
  await browser.waitFor('document.querySelector("dialog[open] .form-chip.chosen[aria-label=カ]")?.getAttribute("aria-pressed") === "true"')
  await browser.waitFor(ready, 60000)
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  assert(units(config.directory)[id].unicode === 'U+30AB', `the picked character was not saved: ${units(config.directory)[id].unicode}`)
  console.log('PASS another character is picked from the search and saved')

  // Under joined characters the characters are picked one after another.
  const other = ids.find(each => each !== id)
  await browser.evaluate(`document.querySelector('.glyph-grid [data-unit="${other}"]').click()`)
  await browser.waitFor(ready, 60000)
  await browser.key('m')
  await browser.waitFor('!!document.querySelector("dialog[open] .suggestion-pick input")')
  for (const [char, point] of [['ア', 'U+30A2'], ['カ', 'U+30AB']]) {
    await browser.evaluate(`(() => { const i = document.querySelector('dialog[open] .suggestion-pick input'); i.focus(); i.value = '${char}'; i.dispatchEvent(new Event('input', { bubbles: true })) })()`)
    await browser.waitFor(`[...document.querySelectorAll('dialog[open] .suggestion-pick .candidate')].some(c => c.textContent.includes('${point}'))`, 20000)
    await browser.evaluate(`[...document.querySelectorAll('dialog[open] .suggestion-pick .candidate')].find(c => c.textContent.includes('${point}')).click()`)
  }
  await browser.waitFor('document.querySelector("dialog[open] .suggestion-choice.picked")?.textContent.includes("アカ")')
  assert(await browser.evaluate(pressed('merged')), 'picking a character left joined characters')
  await browser.evaluate('document.querySelector("dialog[open] .close-inspector").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null')
  console.log('PASS joined characters are picked one after another')

  // The Skip card closes without writing.
  await browser.evaluate(`document.querySelector('.glyph-grid [data-unit="${other}"]').click()`)
  await browser.waitFor(ready, 60000)
  const skipMark = events(config.directory).length
  await browser.key('s')
  await browser.waitFor('document.querySelector("dialog[open]") === null')
  assert(events(config.directory).length === skipMark, 'Skip wrote something')
  console.log('PASS S skips without writing')

  // A character named beside a bad crop is written, and the crop stays reported for its box.
  {
    await browser.evaluate(`document.querySelector('.glyph-grid [data-unit="${ids[3]}"]').click()`)
    await browser.waitFor(ready, 60000)
    await browser.key('w')
    await browser.waitFor('document.querySelectorAll("dialog[open] .suggestion-options button").length > 0', 60000)
    const named = await browser.evaluate('document.querySelector("dialog[open] .suggestion-options button").textContent.trim()')
    await browser.evaluate('document.querySelector("dialog[open] .suggestion-options button").click()')
    await browser.evaluate('document.activeElement?.blur()')
    await browser.key('b')
    await browser.waitFor(`${pressed('character')} && ${pressed('crop')}`)
    const mark = events(config.directory).length
    await browser.evaluate('document.querySelector(".save-character").click()')
    await browser.waitFor(`document.querySelector("dialog[open]") === null || document.querySelector(".save-character").classList.contains("chosen")`, 30000)
    const review = events(config.directory).slice(mark).find(event => event.field === 'review')
    assert(review, `nothing was saved for ${named}`)
    const evidence = JSON.parse(review.evidence)
    assert(evidence.kept_issue === 'crop' && evidence.issue === 'character', `the bad crop was not kept: ${review.evidence.slice(0, 200)}`)
    assert(review.new === 'disputed', `a crop still reported for its box became ${review.new}`)
    await browser.evaluate('document.querySelector("dialog[open] .close-inspector")?.click()')
    await browser.waitFor('document.querySelector("dialog[open]") === null')
    console.log('PASS a character named beside a bad crop is saved with the crop still reported')
  }

  // Quick Review's review step answers the same keys.
  await browser.goto(`${service.base}/en/review?grapheme=U%2B3042`, { waitFor: 'document.querySelectorAll(".quiz-tile img").length > 1 && !document.querySelector(".quiz-submit .primary")?.disabled', timeout: 90000 })
  await browser.waitFor('[...document.querySelectorAll(".quiz-tile img")].every(i => i.complete)', 30000)
  await browser.evaluate('document.querySelectorAll(".quiz-choice")[0].click()')
  await browser.evaluate('document.querySelectorAll(".quiz-choice")[1].click()')
  await browser.evaluate('document.querySelector(".review-selected").click()')
  await browser.waitFor('!!document.querySelector(".quiz-focus .crop-review")')
  await browser.key('m')
  await browser.waitFor(`document.querySelector('.quiz-focus [data-issue="merged"]')?.getAttribute('aria-pressed') === 'true'`)
  await browser.key('s')
  await browser.waitFor(`document.querySelector('.quiz-focus [data-issue="skip"]')?.getAttribute('aria-pressed') === 'true' || document.querySelector('.focus-thumb.skipped') !== null`)
  console.log('PASS Quick Review answers the same keys with the same panel')
  await browser.key('w')
  await browser.waitFor(`document.querySelector('.quiz-focus [data-issue="character"]')?.getAttribute('aria-pressed') === 'true'`)
  await browser.evaluate('document.activeElement?.blur()')
  await browser.key('b')
  await browser.waitFor(`document.querySelector('.quiz-focus [data-issue="character"]')?.getAttribute('aria-pressed') === 'true' && document.querySelector('.quiz-focus [data-issue="crop"]')?.getAttribute('aria-pressed') === 'true'`)
  assert(await browser.evaluate('!!document.querySelector(".quiz-focus .adjust-crop")'), 'a bad crop beside a wrong character offers no way to redraw it')
  await browser.key('b')
  await browser.key('w')
  console.log('PASS Quick Review keeps a bad crop beside a wrong character')

  // Its form bar marks the crop on show, with the same number keys as the inspector's.
  await browser.waitFor('document.querySelectorAll(".quiz-focus .crop-form .form-chip").length > 1', 30000)
  const marked = await browser.evaluate('document.querySelector(".focus-figure").dataset.unit')
  const before = units(config.directory)[await browser.evaluate('document.querySelector(".focus-figure").dataset.unit')].unicode
  const second = await browser.evaluate('document.querySelectorAll(".quiz-focus .crop-form .form-chip")[1].querySelector(".script-text").textContent')
  await browser.key('2')
  await browser.waitFor(`document.querySelector(".focus-figure")?.dataset.unit !== ${JSON.stringify(marked)} || !document.querySelector(".quiz-focus")`, 30000)
  const point = 'U+' + second.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')
  assert(units(config.directory)[marked].unicode === point, `the form key did not mark the crop as ${second}: ${units(config.directory)[marked].unicode}`)
  assert(JSON.stringify(claimed(marked)) === JSON.stringify([second]), `the marking was not claimed as the crop's form: ${claimed(marked)}`)
  await browser.waitFor('!!document.querySelector(".quiz-focus .mark-done button")')
  await browser.evaluate('document.querySelector(".quiz-focus .mark-done button").click()')
  await browser.waitFor('!document.querySelector(".quiz-focus .mark-done")', 30000)
  assert(units(config.directory)[marked].unicode === before, `Undo did not mark the crop back to ${before}: ${units(config.directory)[marked].unicode}`)
  assert(!claimed(marked).length, `Undo left a form claim the reader never made: ${claimed(marked)}`)
  console.log(`PASS Quick Review's form bar marks the crop on show as ${second}, and Undo marks it back`)

  assert(!errors.length, 'page errors: ' + errors.join('; '))
  console.log('PASS crop review')
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
