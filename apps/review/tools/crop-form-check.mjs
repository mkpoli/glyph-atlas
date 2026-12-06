#!/usr/bin/env bun
/**
 * The inspector's form bar, in a real browser, against a disposable dataset.
 *
 * The bar offers the crop's grapheme's forms with number keys. Choosing one changes the save to
 * "Save", choosing it again drops it, and the save marks the crop: a member of
 * its grapheme becomes its character, and a form picked from the add-form picker is claimed as its
 * form in the ledger while the crop keeps its character. Each marking is the reader's form claim.
 * Nothing typed is saved as it stands.
 *
 * Run through devrun:
 *   devrun bun apps/review/tools/crop-form-check.mjs
 */
import { Database } from 'bun:sqlite'
import { join } from 'node:path'
import { mkdirSync } from 'node:fs'
import Browser from './browser.mjs'
import { boot, events, options, units } from './harness.mjs'

const config = options()
const service = await boot(config)
const shotsAt = process.argv.indexOf('--shots')
const screenshots = shotsAt >= 0 ? process.argv[shotsAt + 1] : '/tmp/atlas-character-shots'
mkdirSync(screenshots, { recursive: true })
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const ready = 'document.querySelector("dialog[open] .crop-viewport")?.dataset.ready === "true" && !document.querySelector(".save-character")?.disabled'
const label = () => browser.evaluate('document.querySelector(".save-character").innerText')
const chips = 'document.querySelectorAll("dialog[open] .crop-form .form-chip")'
// A crop's standing form claims, oldest first, with the value each names.
const claimed = id => {
  const db = new Database(join(config.directory, 'review.sqlite'), { readonly: true })
  try {
    return db.query(`SELECT r.value FROM assertions a JOIN forms f ON f.id=a.object JOIN representations r ON r.id=f.anchor
      WHERE a.subject=? AND a.predicate='has_form' AND NOT EXISTS (SELECT 1 FROM assertion_actions x WHERE x.assertion=a.id AND x.action='retract')
      ORDER BY a.rowid`).all(id).map(row => row.value)
  } finally { db.close() }
}
const point = char => 'U+' + char.codePointAt(0).toString(16).toUpperCase().padStart(4, '0')

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('crop-form-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  // A cold service builds a character's card, derived variants and all, slower than the page waits
  // for it; the cards the check opens are built first.
  for (const point of ['U+3042', 'U+6240']) await fetch(`${service.base}/layers/characters/${encodeURIComponent(point)}?expand=none`)
  const open = async id => {
    await browser.goto(`${service.base}/en/crop/${encodeURIComponent(id)}`, { waitFor: ready, timeout: 90000 })
    await browser.waitFor(`${chips}.length > 1`, 30000)
  }
  // Two crops written as あ: one is marked as another member of its grapheme, one as a picked form.
  const stored = units(config.directory)
  const [first, second] = Object.entries(stored).filter(([, unit]) => unit.active && unit.unicode === 'U+3042').map(([id]) => id)
  assert(first && second, 'the fixture has two crops written as あ')

  await open(first)
  const forms = await browser.evaluate(`[...${chips}].map(c => c.querySelector('.script-text').textContent)`)
  assert(forms[0] === 'あ' && forms.length > 1, `the bar does not lead with the grapheme's forms: ${forms.join(' ')}`)
  assert(await browser.evaluate(`${chips}[0].getAttribute('aria-pressed')`) === 'true', 'the crop\'s own form is not shown as current')
  assert(!await browser.evaluate('!!document.querySelector("dialog[open] .form-input, dialog[open] .form-field")'), 'a typed form field remains')
  assert((await label()).includes('Looks right'), 'an untouched crop does not offer Looks right')
  await browser.key('2')
  await browser.waitFor(`${chips}[1].getAttribute('aria-pressed') === 'true'`)
  assert((await label()).startsWith('Save'), `choosing a form does not turn the button into Save: ${await label()}`)
  await browser.screenshot(join(screenshots, 'form-bar-chosen-light.png'))
  await browser.key('2')
  await browser.waitFor(`${chips}[1].getAttribute('aria-pressed') !== 'true'`)
  assert((await label()).includes('Looks right'), 'choosing the chosen form again does not undo the change')
  await browser.key('2')
  const mark = events(config.directory).length
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  const marked = units(config.directory)[first]
  assert(marked.unicode === point(forms[1]), `the crop was not marked as ${forms[1]}: ${marked.unicode}`)
  assert(events(config.directory).slice(mark).some(e => e.target_id === first && e.field === 'review'), 'the save recorded no review')
  assert(JSON.stringify(claimed(first)) === JSON.stringify([forms[1]]), `the form was not claimed: ${claimed(first)}`)
  console.log(`PASS a member chosen with its number key marks the crop as ${forms[1]}`)

  // The crop, now checked, can be marked again: back to あ, in one review.
  await open(first)
  const again = events(config.directory).length
  await browser.evaluate(`[...${chips}].find(c => c.textContent.includes('あ')).click()`)
  assert((await label()).startsWith('Save'), 'choosing あ on a crop marked otherwise does not offer Save')
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  assert(units(config.directory)[first].unicode === 'U+3042', `a checked crop could not be marked again: ${units(config.directory)[first].unicode}`)
  const reviews = events(config.directory).slice(again).filter(e => e.target_id === first && e.field === 'review')
  assert(reviews.length === 1, `marking a form wrote ${reviews.length} reviews`)
  assert(JSON.stringify(claimed(first)) === JSON.stringify(['あ']), `the new claim did not replace the reader's own: ${claimed(first)}`)
  console.log('PASS a checked crop is marked again, with one review')

  // Another form comes from the picker: its sections and the character search. It is claimed as the
  // crop's form; the crop keeps its character.
  await open(second)
  await browser.evaluate('document.querySelector("dialog[open] .form-add").click()')
  await browser.waitFor('!!document.querySelector("dialog[open] .form-picker .character-search input")')
  await browser.screenshot(join(screenshots, 'form-picker-light.png'))
  await browser.key('Escape')
  await browser.waitFor('!document.querySelector("dialog[open] .form-picker")')
  assert(await browser.evaluate('!!document.querySelector("dialog[open]")'), 'Escape in the picker closed the inspector')
  await browser.evaluate('document.querySelector("dialog[open] .form-add").click()')
  await browser.waitFor('!!document.querySelector("dialog[open] .form-picker .character-search input")')
  await browser.evaluate(`(() => { const i = document.querySelector('dialog[open] .form-picker input'); i.focus(); i.value = 'ゑ'; i.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  await browser.waitFor(`[...document.querySelectorAll('dialog[open] .form-picker .candidate')].some(c => c.textContent.includes('U+3091'))`, 20000)
  await browser.evaluate(`[...document.querySelectorAll('dialog[open] .form-picker .candidate')].find(c => c.textContent.includes('U+3091')).click()`)
  await browser.waitFor(`[...${chips}].some(c => c.textContent.includes('ゑ') && c.getAttribute('aria-pressed') === 'true')`)
  assert(!await browser.evaluate('!!document.querySelector("dialog[open] .form-picker")'), 'the picker stays open after a pick')
  assert((await label()).startsWith('Save'), 'a picked form does not turn the button into Save')
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  const formed = units(config.directory)[second]
  assert(JSON.stringify(claimed(second)) === JSON.stringify(['ゑ']) && formed.unicode === 'U+3042', `the picked form was not claimed alone: ${claimed(second)} ${formed.unicode}`)
  console.log('PASS a form picked from the picker is claimed as the crop\'s form, the character kept')

  // The crop's claimed form leads the bar's own forms when it is none of them, and is current.
  await open(second)
  assert(await browser.evaluate(`[...${chips}].some(c => c.textContent.includes('ゑ') && c.getAttribute('aria-pressed') === 'true')`), 'the recorded form is not shown as current')
  await browser.setViewport(390, 844)
  assert(await browser.evaluate('document.querySelector("dialog").scrollWidth <= innerWidth + 1'), 'the form bar overflows on a phone')
  await browser.screenshot(join(screenshots, 'form-bar-phone-light.png'))
  await browser.setColorScheme('dark')
  await browser.screenshot(join(screenshots, 'form-bar-phone-dark.png'))
  await browser.setColorScheme('light')
  console.log('PASS the claimed form shows as current, and the bar fits a phone')

  // A shape Unicode lacks is written as a description: typed, checked as typed, a part chosen in its
  // structure and replaced through the component search, then claimed as the crop's form.
  await browser.setViewport(1440, 1000)
  await open(second)
  await browser.evaluate('document.querySelector("dialog[open] .form-add").click()')
  await browser.waitFor('!!document.querySelector("dialog[open] .form-compose")')
  await browser.evaluate('document.querySelector("dialog[open] .form-compose").click()')
  await browser.waitFor('!!document.querySelector("dialog[open] .ids-field input")')
  const typeIds = text => browser.evaluate(`(() => { const i = document.querySelector('dialog[open] .ids-field input'); i.focus(); i.value = ${JSON.stringify(text)}; i.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  await typeIds('⿰⿱匕矢')
  await browser.waitFor('!!document.querySelector("dialog[open] .ids-pending")')
  assert(await browser.evaluate('document.querySelector("dialog[open] .ids-use").disabled'), 'an unfinished description can be used')
  await typeIds('⿰⿱匕矢⿱コ疋')
  await browser.waitFor('!document.querySelector("dialog[open] .ids-pending") && !!document.querySelector("dialog[open] .ids-tree")')
  await browser.evaluate(`[...document.querySelectorAll('dialog[open] .ids-part')].find(b => b.textContent === '矢').click()`)
  await browser.waitFor(`document.querySelector('dialog[open] .ids-part.chosen')?.textContent === '矢'`)
  await browser.evaluate(`(() => { const i = document.querySelector('dialog[open] .ids-search input'); i.focus(); i.value = '失'; i.dispatchEvent(new Event('input', { bubbles: true })) })()`)
  await browser.waitFor(`[...document.querySelectorAll('dialog[open] .ids-search .candidate')].some(c => c.textContent.includes('U+5931'))`, 20000)
  await browser.evaluate(`[...document.querySelectorAll('dialog[open] .ids-search .candidate')].find(c => c.textContent.includes('U+5931')).click()`)
  await browser.waitFor(`document.querySelector('dialog[open] .ids-field input').value === '⿰⿱匕失⿱コ疋'`)
  await browser.screenshot(join(screenshots, 'ids-composer-light.png'))
  await browser.setColorScheme('dark')
  await browser.screenshot(join(screenshots, 'ids-composer-dark.png'))
  await browser.setColorScheme('light')
  await browser.evaluate('document.querySelector("dialog[open] .ids-use").click()')
  await browser.waitFor(`[...${chips}].some(c => c.textContent.includes('⿰⿱匕失⿱コ疋') && c.querySelector('.ids-tag') && c.getAttribute('aria-pressed') === 'true')`)
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  assert(JSON.stringify(claimed(second)) === JSON.stringify(['⿰⿱匕失⿱コ疋']), `the description was not claimed: ${claimed(second)}`)
  assert(units(config.directory)[second].unicode === 'U+3042', 'a description changed the crop\'s character')
  console.log('PASS a form written as a description is composed, checked and claimed')

  // A character's variants and related characters follow its members on the bar inline under their 構形.
  // The IVD's figures come with their MJ figure and drawn in MJ Figures: 所 as 所󠄂 (MJ012120) and 所󠄃
  // (MJ012119), followed by its regional shapes ⿰戶斤 (GHTKPV) and ⿰戸斤 (J), and related characters
  // such as 数. Another crop written as あ, one with an image to name, is renamed 所.
  const others = Object.entries(units(config.directory)).filter(([id, unit]) => unit.active && unit.unicode === 'U+3042' && id !== first && id !== second).map(([id]) => id)
  const [third, renamed] = await browser.evaluate(`(async () => {
    for (const id of ${JSON.stringify(others)}) {
      const crop = await (await fetch('/atlas/characters/' + encodeURIComponent(id))).json()
      if (!crop.image_sha256) continue
      const response = await fetch('/layers/units/' + encodeURIComponent(id), { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ id: crypto.randomUUID(), client_id: 'crop-form-check', revision: crop.revision, image_sha256: crop.image_sha256, verdict: 'wrong', issue: 'character', character: '所' }) })
      return [id, response.status + ' ' + await response.text()]
    }
    return [null, 'no other crop written as あ has an image']
  })()`)
  assert(third && renamed.startsWith('2'), `no crop could be renamed to 所: ${renamed}`)
  await browser.goto(`${service.base}/en/crop/${encodeURIComponent(third)}`, { waitFor: ready, timeout: 90000 })
  await browser.waitFor(`${chips}.length > 10`, 20000)
  const card = await (await fetch(`${service.base}/layers/characters/U%2B6240?expand=none`)).json()
  const members = card.grapheme.members.map(member => member.char)
  const section = title => `[...document.querySelectorAll('dialog[open] .form-picker .form-section')].find(s => s.querySelector('.form-section-title').textContent === '${title}')?.querySelectorAll('.form-option')`
  const titles = await browser.evaluate(`[...${chips}].map(c => c.title)`)
  assert(members.every(member => titles.includes(member)), `the bar lacks some of the grapheme's members: ${JSON.stringify({ members, titles })}`)
  for (const expected of ['所\u{E0102} MJ012120', '所\u{E0103} MJ012119', '⿰戶斤 GHTKPV', '⿰戸斤 J', '数']) {
    assert(titles.includes(expected), `the bar lacks ${expected}: ${JSON.stringify(titles)}`)
  }
  assert(titles.indexOf('所\u{E0102} MJ012120') < titles.indexOf('⿰戶斤 GHTKPV') && members.every(member => titles.indexOf(member) < titles.indexOf('数')),
    `the figures do not lead the regional shapes, or 数 does not follow 所's forms: ${JSON.stringify(titles)}`)
  assert(await browser.evaluate('document.querySelector("dialog[open] .form-add").textContent.trim()') === '+⌕', 'the add button still counts forms')
  await browser.evaluate('document.querySelector("dialog[open] .form-add").click()')
  await browser.waitFor('!!document.querySelector("dialog[open] .form-picker .character-search input")', 20000)
  for (const hidden of ['Forms', 'Variants', 'Related']) {
    assert(!await browser.evaluate(`(${section(hidden)})?.length > 0`), `the picker still has a ${hidden} section`)
  }
  await browser.waitFor(`[...document.fonts].some(f => f.family.replaceAll('"', '') === 'MJ Figures' && f.status === 'loaded')`, 20000)
  await browser.screenshot(join(screenshots, 'form-picker-variants-light.png'))
  await browser.setColorScheme('dark')
  await browser.screenshot(join(screenshots, 'form-picker-variants-dark.png'))
  await browser.setColorScheme('light')
  console.log('PASS variants and related characters appear inline on the bar under their structures')

  // A variant chosen from the bar is claimed alone: the crop keeps its character.
  await browser.key('Escape')
  await browser.waitFor('!document.querySelector("dialog[open] .form-picker")')

  // Hovering a non-IDS form chip opens a card showing both the encoded character and its IDS
  // structure (each with a copy button) plus a "Create IDS from this" button that opens the
  // composer seeded with that structure. Hovering an IDS chip also offers "Create IDS from this".
  const hoverChip = async predicate => {
    const pos = await browser.evaluate(`(() => {
      const chip = [...${chips}].find(${predicate})
      if (!chip) return null
      chip.scrollIntoView({ block: 'center', inline: 'nearest' })
      const r = chip.getBoundingClientRect()
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 }
    })()`)
    assert(pos, 'could not locate chip for hover check')
    await browser.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: pos.x, y: pos.y })
    await browser.waitFor('!!document.querySelector(".ids-card:popover-open")', 5000)
  }
  await hoverChip(`c => c.title === '所'`)
  const nonIdsCard = await browser.evaluate(`(() => {
    const card = document.querySelector('.ids-card:popover-open')
    const copies = [...card.querySelectorAll('.copy-value')].map(b => b.getAttribute('aria-label'))
    return {
      char: card.querySelector('.encoded-char')?.textContent?.trim() ?? '',
      meta: card.querySelector('.char-meta')?.textContent?.trim() ?? '',
      seq: card.querySelector('.sequence')?.getAttribute('aria-label') ?? '',
      boxes: Boolean(card.querySelector('.boxes')),
      copies,
      compose: card.querySelector('.compose-from')?.textContent?.trim() ?? '',
    }
  })()`)
  assert(nonIdsCard.char === '所', `non-IDS hover card did not show encoded char: ${JSON.stringify(nonIdsCard)}`)
  assert(nonIdsCard.meta.includes('U+6240'), `non-IDS hover card did not show code point: ${JSON.stringify(nonIdsCard)}`)
  assert(nonIdsCard.seq.startsWith('⿰') && nonIdsCard.boxes, `non-IDS hover card did not show IDS structure: ${JSON.stringify(nonIdsCard)}`)
  assert(nonIdsCard.copies.length === 2 && nonIdsCard.copies[0].includes('所') && nonIdsCard.copies[1].includes(nonIdsCard.seq),
    `non-IDS hover card does not have copy buttons for both char and IDS: ${JSON.stringify(nonIdsCard)}`)
  assert(nonIdsCard.compose === 'Create IDS from this', `non-IDS hover card lacks Create IDS button: ${JSON.stringify(nonIdsCard)}`)
  await browser.screenshot(join(screenshots, 'form-hover-non-ids-light.png'))
  await browser.setColorScheme('dark')
  await browser.screenshot(join(screenshots, 'form-hover-non-ids-dark.png'))
  await browser.setColorScheme('light')
  await browser.evaluate('document.querySelector(".ids-card:popover-open .compose-from").click()')
  await browser.waitFor(`document.querySelector('dialog[open] .ids-field input')?.value === ${JSON.stringify(nonIdsCard.seq)}`, 20000)
  assert(!await browser.evaluate('!!document.querySelector(".ids-card:popover-open")'), 'hover card stayed open after clicking Create IDS from this')
  console.log('PASS non-IDS form hover card shows encoded char, IDS structure, both copy buttons, and Create IDS from this')

  await hoverChip(`c => Boolean(c.querySelector('.ids-tag'))`)
  const idsHoverCard = await browser.evaluate(`(() => {
    const card = document.querySelector('.ids-card:popover-open')
    return {
      hasCharLine: Boolean(card.querySelector('.char-line')),
      seq: card.querySelector('.sequence')?.getAttribute('aria-label') ?? '',
      compose: card.querySelector('.compose-from')?.textContent?.trim() ?? '',
    }
  })()`)
  assert(!idsHoverCard.hasCharLine && Boolean(idsHoverCard.seq) && idsHoverCard.compose === 'Create IDS from this',
    `IDS hover card did not match expected layout: ${JSON.stringify(idsHoverCard)}`)
  await browser.screenshot(join(screenshots, 'form-hover-ids-light.png'))
  await browser.setColorScheme('dark')
  await browser.screenshot(join(screenshots, 'form-hover-ids-dark.png'))
  await browser.setColorScheme('light')
  await browser.evaluate('document.querySelector(".ids-card:popover-open .compose-from").click()')
  await browser.waitFor(`document.querySelector('dialog[open] .ids-field input')?.value === ${JSON.stringify(idsHoverCard.seq)}`, 20000)
  await browser.key('Escape')
  await browser.waitFor('!document.querySelector("dialog[open] .form-picker")')
  console.log('PASS IDS form hover card offers Create IDS from this and reloads the composer')

  await browser.evaluate(`[...${chips}].find(c => c.querySelector('.script-text').textContent === '所\u{E0102}').click()`)
  await browser.waitFor(`[...${chips}].some(c => c.classList.contains('chosen') && c.querySelector('.script-text').textContent === '所\u{E0102}')`)
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  assert(JSON.stringify(claimed(third)) === JSON.stringify(['所\u{E0102}']) && units(config.directory)[third].unicode === 'U+6240',
    `a variant from the bar was not claimed alone: ${claimed(third)} ${units(config.directory)[third].unicode}`)
  console.log('PASS a variant chosen from the bar is claimed as the crop\'s form, the character kept')

  // The crop's own form is a choice like any other: chosen, it is claimed with the review that confirms
  // the crop; chosen again, it is dropped.
  const confirmed = await browser.evaluate(`(async () => {
    for (const id of ${JSON.stringify(others.filter(id => id !== third))}) {
      if ((await (await fetch('/atlas/characters/' + encodeURIComponent(id))).json()).image_sha256) return id
    }
    return null
  })()`)
  assert(confirmed, 'no other crop written as あ has an image')
  await open(confirmed)
  await browser.key('1')
  await browser.waitFor(`${chips}[0].classList.contains('chosen') && ${chips}[0].getAttribute('aria-pressed') === 'true'`)
  assert((await label()).startsWith('Save'), `choosing the crop's own form does not turn the button into Save: ${await label()}`)
  await browser.key('1')
  await browser.waitFor(`!${chips}[0].classList.contains('chosen')`)
  assert((await label()).includes('Looks right'), 'choosing the crop\'s own form again does not drop it')
  await browser.evaluate(`${chips}[0].click()`)
  await browser.waitFor(`${chips}[0].classList.contains('chosen')`)
  const confirming = events(config.directory).length
  await browser.evaluate('document.querySelector(".save-character").click()')
  await browser.waitFor('document.querySelector("dialog[open]") === null', 30000)
  assert(units(config.directory)[confirmed].unicode === 'U+3042', 'confirming the crop\'s own form changed its character')
  assert(JSON.stringify(claimed(confirmed)) === JSON.stringify(['あ']), `the crop's own form was not claimed: ${claimed(confirmed)}`)
  const confirmations = events(config.directory).slice(confirming).filter(e => e.target_id === confirmed && e.field === 'review')
  assert(confirmations.length === 1, `confirming the crop's own form wrote ${confirmations.length} reviews`)
  console.log('PASS the crop\'s own form is chosen, dropped, and claimed with its review')

  // Forms past ten (苽) and related characters (⽠ 蝸 鈲 𤓰) appear inline on 瓜's bar and in its
  // 構形 dialog.
  const gua = await browser.evaluate(`(async () => {
    for (const id of ${JSON.stringify(others.filter(id => id !== third && id !== confirmed))}) {
      const crop = await (await fetch('/atlas/characters/' + encodeURIComponent(id))).json()
      if (!crop.image_sha256) continue
      const response = await fetch('/layers/units/' + encodeURIComponent(id), { method: 'POST', headers: { 'content-type': 'application/json' },
        body: JSON.stringify({ id: crypto.randomUUID(), client_id: 'crop-form-check', revision: crop.revision, image_sha256: crop.image_sha256, verdict: 'wrong', issue: 'character', character: '瓜' }) })
      if (response.ok) return id
    }
    return null
  })()`)
  assert(gua, 'no crop could be renamed to 瓜')
  await browser.goto(`${service.base}/en/crop/${encodeURIComponent(gua)}`, { waitFor: ready, timeout: 90000 })
  await browser.waitFor(`${chips}.length >= 15 && !!document.querySelector('dialog[open] .form-arrange')`, 30000)
  const guaTitles = await browser.evaluate(`[...${chips}].map(c => c.title)`)
  for (const expected of ['瓜', '苽', '\u2F60', '蝸', '鈲', '𤓰']) {
    assert(guaTitles.includes(expected), `瓜 bar lacks ${expected}: ${JSON.stringify(guaTitles)}`)
  }
  assert(['\u2F60', '蝸', '鈲', '𤓰'].every(related => guaTitles.indexOf(related) > guaTitles.indexOf('苽')),
    `瓜's related characters do not follow its forms: ${JSON.stringify(guaTitles)}`)
  assert(await browser.evaluate('document.querySelector("dialog[open] .form-add").textContent.trim()') === '+⌕', '瓜 add button hides forms')
  await browser.evaluate('document.querySelector("dialog[open] .form-arrange").click()')
  await browser.waitFor('!!document.querySelector(".structure-dialog[open] .tray")', 20000)
  const boardForms = await browser.evaluate(`[...document.querySelectorAll('.structure-dialog[open] [data-form]')].map(f => f.dataset.form)`)
  for (const expected of ['瓜', '苽', '\u2F60', '蝸', '鈲', '𤓰']) {
    assert(boardForms.includes(expected), `瓜 構形 dialog lacks ${expected}: ${JSON.stringify(boardForms)}`)
  }
  await browser.key('Escape')
  await browser.waitFor('!document.querySelector(".structure-dialog")')
  console.log('PASS 瓜 lists forms past ten and related characters inline on both the bar and the 構形 board')

  assert(!errors.length, 'page errors: ' + errors.join('; '))
  console.log('PASS crop form')
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
