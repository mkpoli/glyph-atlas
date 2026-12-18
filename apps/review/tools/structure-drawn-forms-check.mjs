#!/usr/bin/env bun
/**
 * The 構形 board of 事, in a real browser, against a disposable dataset: it lists 事's drawn forms
 * (docs/decisions/0014-drawn-forms.md) beside its encoded ones, so a reader can file each under a 構形.
 *
 * Run through devrun, after `bun run build` in apps/review:
 *   devrun bun apps/review/tools/structure-drawn-forms-check.mjs [--shots DIR]
 */
import { join } from 'node:path'
import { mkdirSync } from 'node:fs'
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'
import { DRAWN } from '../../cloudflare/src/drawnFormsData.ts'

const config = options()
const service = await boot(config)
const shotsAt = process.argv.indexOf('--shots')
const screenshots = shotsAt >= 0 ? process.argv[shotsAt + 1] : '/tmp/atlas-structure-drawn-forms-shots'
mkdirSync(screenshots, { recursive: true })
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const board = `document.querySelector('.structure-dialog[open]')`
const drawn = Object.keys(DRAWN).filter(char => DRAWN[char].for === '事').sort()

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('structure-drawn-forms-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 2, mobile: false })
  await browser.goto(`${service.base}/en/character/U+4E8B`, { waitFor: '!!document.querySelector(".character-members")', timeout: 90000 })
  await browser.waitFor('!!document.querySelector(".arrange")', 30000)
  await browser.evaluate('document.querySelector(".arrange").scrollIntoView({ block: "center", behavior: "instant" })')
  const at = await browser.centre('.arrange')
  await browser.click(at.x, at.y)
  await browser.waitFor(`!!${board} && !!${board}.querySelector('.tray')`, 20000)
  const listed = await browser.evaluate(`[...${board}.querySelectorAll('[data-form]')].map(chip => chip.dataset.form)`)
  assert(drawn.length && drawn.every(char => listed.includes(char)), `the board does not list 事's drawn forms: ${JSON.stringify(listed)}`)
  for (const scheme of ['light', 'dark']) {
    await browser.setColorScheme(scheme)
    await Bun.sleep(500)
    const shot = await browser.send('Page.captureScreenshot', { format: 'png' })
    await Bun.write(join(screenshots, `board-${scheme}.png`), Buffer.from(shot.data, 'base64'))
  }
  assert(!errors.length, 'page errors: ' + errors.join('; '))
  console.log('PASS 事\'s 構形 board lists its drawn forms')
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
