#!/usr/bin/env bun
/**
 * The 構形 board treats every form alike, in a real browser, against a disposable dataset: 事's board
 * lists its drawn forms (docs/decisions/0014-drawn-forms.md) beside its encoded ones, and あ, whose
 * forms have no 構形 yet, offers a signed-in reader the board with all of its forms on it.
 *
 * Run through devrun, after `bun run build` in apps/review:
 *   devrun bun apps/review/tools/structure-form-parity-check.mjs [--shots DIR]
 */
import { join } from 'node:path'
import { mkdirSync } from 'node:fs'
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'
import { DRAWN } from '../../cloudflare/src/drawnFormsData.ts'

const config = options()
const service = await boot(config)
const shotsAt = process.argv.indexOf('--shots')
const screenshots = shotsAt >= 0 ? process.argv[shotsAt + 1] : '/tmp/atlas-structure-form-parity-shots'
mkdirSync(screenshots, { recursive: true })
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const board = `document.querySelector('.structure-dialog[open]')`
const drawn = Object.keys(DRAWN).filter(char => DRAWN[char].for === '事').sort()

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('structure-form-parity-check')
  const errors = []
  browser.listeners.push(m => { if (m.method === 'Runtime.exceptionThrown') errors.push(m.params.exceptionDetails?.text) })
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 2, mobile: false })
  // The board of a character's page, with the forms on it.
  const boardOf = async code => {
    await browser.goto(`${service.base}/en/character/${code}`, { waitFor: '!!document.querySelector(".character-members")', timeout: 90000 })
    await browser.waitFor('!!document.querySelector(".arrange")', 30000)
    await browser.evaluate('document.querySelector(".arrange").scrollIntoView({ block: "center", behavior: "instant" })')
    const at = await browser.centre('.arrange')
    await browser.click(at.x, at.y)
    await browser.waitFor(`!!${board} && !!${board}.querySelector('[data-form]')`, 20000)
    return browser.evaluate(`[...${board}.querySelectorAll('[data-form]')].map(chip => chip.dataset.form)`)
  }
  const shoot = async name => {
    for (const scheme of ['light', 'dark']) {
      await browser.setColorScheme(scheme)
      await Bun.sleep(500)
      const shot = await browser.send('Page.captureScreenshot', { format: 'png' })
      await Bun.write(join(screenshots, `${name}-${scheme}.png`), Buffer.from(shot.data, 'base64'))
    }
    await browser.setColorScheme('light')
  }
  const shi = await boardOf('U+4E8B')
  assert(drawn.length && drawn.every(char => shi.includes(char)), `the board does not list 事's drawn forms: ${JSON.stringify(shi)}`)
  await shoot('board')
  const card = await (await fetch(`${service.base}/layers/characters/U%2B3042?expand=none`)).json()
  const kana = (card.grapheme?.members ?? []).map(member => member.char)
  const a = await boardOf('U+3042')
  assert(a.includes('あ') && kana.every(char => a.includes(char)), `あ's board does not list its forms ${JSON.stringify(kana)}: ${JSON.stringify(a)}`)
  console.log(`PASS あ's board lists its ${kana.length} forms`)
  await shoot('board-kana')
  assert(!errors.length, 'page errors: ' + errors.join('; '))
  console.log('PASS 事\'s 構形 board lists its drawn forms')
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
