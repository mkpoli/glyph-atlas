#!/usr/bin/env bun
/**
 * The 構形 board of 事, in a real browser, against a disposable dataset.
 *
 * On a wide screen the board opens as a dialog in the middle of the page; on a phone it rises from
 * the bottom as a drawer whose header stays in view, and a swipe down on that header closes it.
 *
 * Run through devrun:
 *   devrun bun apps/review/tools/structure-drawer-check.mjs [--shots DIR]
 */
import { join } from 'node:path'
import { mkdirSync } from 'node:fs'
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options()
const service = await boot(config)
const shotsAt = process.argv.indexOf('--shots')
const screenshots = shotsAt >= 0 ? process.argv[shotsAt + 1] : '/tmp/atlas-structure-drawer-shots'
mkdirSync(screenshots, { recursive: true })
let browser
const failures = []
const expect = (condition, message) => { if (!condition) failures.push(message) }
const board = `document.querySelector('.structure-dialog[open]')`

async function viewport(width, height, mobile) {
  await browser.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 2, mobile })
  await browser.send('Emulation.setTouchEmulationEnabled', { enabled: mobile, maxTouchPoints: mobile ? 5 : 1 })
}
async function shoot(name) {
  for (const scheme of ['light', 'dark']) {
    await browser.setColorScheme(scheme)
    await Bun.sleep(500)
    const shot = await browser.send('Page.captureScreenshot', { format: 'png' })
    await Bun.write(join(screenshots, `${name}-${scheme}.png`), Buffer.from(shot.data, 'base64'))
  }
  await browser.setColorScheme('light')
}
async function open() {
  await browser.evaluate('document.querySelector(".arrange").scrollIntoView({ block: "center", behavior: "instant" })')
  const at = await browser.centre('.arrange')
  await browser.click(at.x, at.y)
  await browser.waitFor(`!!${board} && !!${board}.querySelector('.tray')`, 20000)
  await Bun.sleep(400)
}

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('structure-drawer-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  await viewport(1440, 1000, false)
  await browser.goto(`${service.base}/en/character/U+4E8B`, { waitFor: '!!document.querySelector(".character-members")', timeout: 90000 })
  await browser.waitFor('!!document.querySelector(".arrange")', 30000)
  await open()
  const centred = await browser.evaluate(`(() => { const r = ${board}.getBoundingClientRect(); return { left: r.left, right: innerWidth - r.right } })()`)
  expect(Math.abs(centred.left - centred.right) < 2, `the desktop dialog is not centred: ${JSON.stringify(centred)}`)
  await shoot('desktop')
  await browser.evaluate(`${board}.close()`)

  for (const width of [390, 320]) {
    await viewport(width, 844, true)
    await open()
    const box = await browser.evaluate(`(() => { const r = ${board}.getBoundingClientRect(); return { left: r.left, width: r.width, bottom: r.bottom, top: r.top, innerWidth, innerHeight } })()`)
    expect(box.left === 0 && Math.abs(box.width - box.innerWidth) < 1 && Math.abs(box.bottom - box.innerHeight) < 1,
      `at ${width}px the board is not a drawer along the bottom: ${JSON.stringify(box)}`)
    const overflow = await browser.evaluate(`${board}.querySelector('header').scrollWidth - ${board}.querySelector('header').clientWidth`)
    expect(overflow <= 0, `at ${width}px the drawer's header overflows by ${overflow}px`)
    await shoot(`drawer-${width}`)
    // A board taller than the drawer, whatever forms the test data gives the character, so the drawer scrolls.
    await browser.evaluate(`${board}.querySelector('.board').style.paddingTop = '120vh'`)
    expect(await browser.evaluate(`${board}.scrollHeight > ${board}.clientHeight`), `at ${width}px the drawer does not scroll`)
    // Scrolled to its end, the header is still at the drawer's top.
    await browser.evaluate(`${board}.scrollTop = ${board}.scrollHeight`)
    await Bun.sleep(200)
    const header = await browser.evaluate(`Math.round(${board}.querySelector('header').getBoundingClientRect().top - ${board}.getBoundingClientRect().top)`)
    expect(header <= 1, `at ${width}px the header scrolls away (${header}px)`)
    if (width === 390) await shoot('drawer-390-scrolled')
    // A form held up against the header scrolls the board up, drawn above the header.
    const piece = await browser.evaluate(`(() => { const all = [...${board}.querySelectorAll('.piece:not([aria-disabled="true"])')]
      const el = all.at(-1); if (!el) return null; const r = el.getBoundingClientRect(); return { x: r.left + r.width / 2, y: r.top + r.height / 2 } })()`)
    const headerBottom = await browser.evaluate(`${board}.querySelector('header').getBoundingClientRect().bottom`)
    if (piece) {
      const before = await browser.evaluate(`${board}.scrollTop`)
      const mouse = (type, y, buttons = 1) => browser.send('Input.dispatchMouseEvent', { type, x: Math.round(piece.x), y: Math.round(y), button: 'left', buttons, clickCount: 1 })
      await mouse('mousePressed', piece.y)
      for (let step = 1; step <= 10; step++) { await mouse('mouseMoved', piece.y + (headerBottom - 10 - piece.y) * step / 10); await Bun.sleep(16) }
      await Bun.sleep(700)
      const held = await browser.evaluate(`(() => { const token = ${board}.querySelector('.token.dragging'); const at = document.elementFromPoint(${Math.round(piece.x)}, ${Math.round(headerBottom - 10)})
        return { scrolled: ${board}.scrollTop, above: !!token && !!at && token.contains(at) } })()`)
      await mouse('mouseReleased', headerBottom - 10, 0)
      await browser.key('Escape').catch(() => {})
      expect(held.scrolled < before, `at ${width}px a form held against the header does not scroll the board (${before} → ${held.scrolled})`)
      expect(held.above, `at ${width}px a form held against the header is hidden under it`)
      await browser.waitFor(`!!document.querySelector('.structure-dialog[open]')`, 2000).catch(async () => { await open() })
    }
    // A swipe down on the grip closes the drawer.
    const grip = await browser.centre('.structure-dialog[open] .grip')
    await browser.send('Input.dispatchTouchEvent', { type: 'touchStart', touchPoints: [{ x: grip.x, y: grip.y }] })
    for (let step = 1; step <= 8; step++) {
      await browser.send('Input.dispatchTouchEvent', { type: 'touchMove', touchPoints: [{ x: grip.x, y: grip.y + step * 30 }] })
      await Bun.sleep(16)
    }
    await browser.send('Input.dispatchTouchEvent', { type: 'touchEnd', touchPoints: [] })
    const closed = await browser.waitFor(`!document.querySelector('.structure-dialog[open]')`, 3000).then(() => true, () => false)
    expect(closed, `at ${width}px a swipe down on the grip does not close the drawer`)
    if (!closed) await browser.evaluate(`${board}?.close()`)
  }
  expect(!errors.length, 'page errors: ' + errors.join('; '))
  if (failures.length) throw new Error(failures.join('\n'))
  console.log('PASS the 構形 board is a drawer on a phone')
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
