#!/usr/bin/env bun
/**
 * The Structure row on a character's page filters the gallery with selectable buttons, and the
 * rename controls live on the Arrange structures board rather than in the filter row.
 *
 * Run through devrun, against the last build:
 *   devrun bun apps/review/tools/structure-filter-check.mjs
 */
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser
const assert = (condition, message) => { if (!condition) throw new Error(message) }
const board = `document.querySelector('.structure-dialog[open]')`

try {
  browser = await Browser.launch({ width: 1440, height: 1000 })
  await browser.writeAs('structure-filter-check', { anonymous: false })
  // The local review service has no structure detail route; the filter only needs its answer shape.
  await browser.send('Fetch.enable', { patterns: [{ urlPattern: '*/layers/structures/*' }] })
  browser.listeners.push(m => {
    if (m.method !== 'Fetch.requestPaused') return
    const path = new URL(m.params.request.url).pathname
    const id = decodeURIComponent(path.slice(path.lastIndexOf('/') + 1))
    const body = JSON.stringify({ id, label: 'structure', items: [], count: 0 })
    browser.send('Fetch.fulfillRequest', { requestId: m.params.requestId, responseCode: 200, responseHeaders: [{ name: 'Content-Type', value: 'application/json' }], body: Buffer.from(body).toString('base64') })
  })

  await browser.goto(`${service.base}/en/character/U%2B4E8B`, { waitFor: '!!document.querySelector(".character-layers")', timeout: 90000 })
  await browser.waitFor('document.querySelectorAll(".structure-select").length > 1', 30000)
  const row = await browser.evaluate(`({
    buttons: [...document.querySelectorAll('.character-layers .structure-select')].map(button => button.tagName),
    pressed: [...document.querySelectorAll('.character-layers .structure-select')].map(button => button.getAttribute('aria-pressed')),
    links: document.querySelectorAll('.character-layers a.structure-link').length,
    pencils: document.querySelectorAll('.character-layers .structure-rename-btn').length,
    pills: document.querySelectorAll('.character-layers .variant.structure .structure-select[aria-pressed]').length,
    arrange: document.querySelectorAll('.character-layers .arrange').length,
  })`)
  assert(row.buttons.length > 1 && row.buttons.every(tag => tag === 'BUTTON'), `Structure chips are ${JSON.stringify([...new Set(row.buttons)])}`)
  assert(row.pressed.every(value => value === 'false'), `Structure chips start pressed: ${JSON.stringify(row.pressed)}`)
  assert(row.links === 0, `${row.links} structure links remain`)
  assert(row.pencils === 0, `${row.pencils} rename buttons remain in the Structure row`)
  assert(row.pills === row.buttons.length && row.arrange === 1, 'Structure row has no Arrange structures control')

  const style = `(() => {
    const button = document.querySelector('.character-layers .structure-select')
    const chip = button.closest('.variant.structure')
    const probe = document.createElement('span')
    probe.style.color = 'var(--line-strong)'
    const surface = document.createElement('span')
    surface.style.color = 'var(--line)'
    document.body.append(probe, surface)
    const found = {
      decoration: getComputedStyle(button).textDecorationLine,
      color: getComputedStyle(button).color,
      border: getComputedStyle(chip).borderColor,
      hoverBorder: getComputedStyle(probe).color,
      baseBorder: getComputedStyle(surface).color,
    }
    probe.remove(); surface.remove()
    return found
  })()`
  const plain = await browser.evaluate(style)
  const hoverAt = await browser.centre('.character-layers .structure-select')
  await browser.send('Input.dispatchMouseEvent', { type: 'mouseMoved', x: Math.round(hoverAt.x), y: Math.round(hoverAt.y) })
  await Bun.sleep(150)
  const hovered = await browser.evaluate(style)
  assert(plain.decoration === 'none' && hovered.decoration === 'none', `Structure IDS is underlined: ${plain.decoration} → ${hovered.decoration}`)
  assert(hovered.color === plain.color, `Structure IDS text changes on hover: ${plain.color} → ${hovered.color}`)
  assert(plain.border === plain.baseBorder && hovered.border === hovered.hoverBorder, `Structure chip border hover differs from filter chips: ${JSON.stringify({ plain, hovered })}`)

  const at = await browser.centre('.character-layers .structure-select')
  const pressed = `document.querySelectorAll('.character-layers .structure-select[aria-pressed="true"]').length`
  await browser.click(at.x, at.y)
  await browser.waitFor(`location.pathname.startsWith('/en/structure/') && ${pressed} === 1`)
  assert(await browser.evaluate(`document.querySelector('.character-layers .variant.structure.active .structure-select[aria-pressed="true"]') !== null`), 'selected structure is not marked active')
  await browser.click(at.x, at.y)
  await browser.waitFor(`location.pathname === '/en/form/%E4%BA%8B' && ${pressed} === 0`)

  await browser.evaluate(`document.querySelector('.character-layers .arrange').scrollIntoView({ block: 'center', behavior: 'instant' })`)
  const arrange = await browser.centre('.character-layers .arrange')
  await browser.click(arrange.x, arrange.y)
  await browser.waitFor(`!!${board} && ${board}.querySelectorAll('.tray-actions .tray-act').length > 0`, 20000)
  const rename = await browser.evaluate(`[...${board}.querySelectorAll('.tray-actions .tray-act')].filter(button => button.getAttribute('aria-label')?.startsWith('Rename')).length`)
  assert(rename > 0, 'Arrange structures board offers no rename control')
  await browser.evaluate(`${board}.close()`)

  await browser.goto(`${service.base}/en/character/U%2B3042`, { waitFor: '!!document.querySelector(".character-layers")', timeout: 90000 })
  await browser.waitFor('document.querySelectorAll(".structure-select").length > 0', 30000)
  const kana = await browser.evaluate(`({
    links: document.querySelectorAll('.character-layers a.structure-link').length,
    buttons: [...document.querySelectorAll('.character-layers .structure-select')].map(button => button.tagName),
  })`)
  assert(kana.links === 0 && kana.buttons.length > 0 && kana.buttons.every(tag => tag === 'BUTTON'), `Jibo row keeps links: ${JSON.stringify(kana)}`)
  const jibo = await browser.centre('.character-layers .structure-select')
  await browser.click(jibo.x, jibo.y)
  await browser.waitFor(`location.pathname.startsWith('/en/structure/') && ${pressed} === 1`)
  await browser.click(jibo.x, jibo.y)
  await browser.waitFor(`location.pathname.startsWith('/en/form/') && ${pressed} === 0`)
  console.log('PASS structure chips filter the gallery as buttons and rename lives on the arrange board')
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
