#!/usr/bin/env bun
/**
 * On desktop viewports (>= 1000px), the review inspector sizes the page context viewer relative to
 * the viewport height so both the context viewer and the full left-hand neighbor thumbnail strip
 * (including tile labels) sit cleanly above the sticky bottom action bar at scrollTop = 0.
 *
 * Against a running preview server (e.g. `ATLAS_REVIEW_API=https://glyphatlas.org devrun bunx vite preview --host 127.0.0.1 --port <port>`):
 *   bun apps/review/tools/inspector-layout-check.mjs --server http://127.0.0.1:<port> --crop c390004p
 */
import Browser from './browser.mjs'
import { boot, options, units } from './harness.mjs'

const config = options()
const argv = process.argv.slice(2)
const cropFlag = argv.includes('--crop') ? argv[argv.indexOf('--crop') + 1] : null
const service = await boot(config)
const assert = (ok, message) => { if (!ok) throw new Error(message) }

const viewports = [
  { width: 1440, height: 820 },
  { width: 1280, height: 720 },
  { width: 1440, height: 900 },
]

const measure = `(() => {
  const dialog = document.querySelector('dialog.character-dialog[open]')
  const viewport = dialog?.querySelector('.crop-viewport')
  const strip = dialog?.querySelector('.neighbor-strip')
  const tile = dialog?.querySelector('.neighbor-tile.current')
  const savebar = dialog?.querySelector('.inspector-savebar')
  const r = el => el ? el.getBoundingClientRect() : null
  const vr = r(viewport), sr = r(strip), tr = r(tile), br = r(savebar)
  return {
    innerWidth: window.innerWidth,
    innerHeight: window.innerHeight,
    scrollTop: dialog?.scrollTop ?? null,
    overflowX: dialog ? dialog.scrollWidth - dialog.clientWidth : null,
    viewportHeight: vr ? Math.round(vr.height) : null,
    stripBottom: sr ? Math.round(sr.bottom) : null,
    tileBottom: tr ? Math.round(tr.bottom) : null,
    savebarTop: br ? Math.round(br.top) : null,
    savebarHeight: br ? Math.round(br.height) : null,
    hasTerms: Boolean(dialog?.querySelector('.contribution-terms')),
    stripClearance: (sr && br) ? Math.round(br.top - sr.bottom) : null,
    tileClearance: (tr && br) ? Math.round(br.top - tr.bottom) : null,
  }
})()`

let browser
try {
  let cropId = cropFlag
  if (!cropId) {
    assert(!config.external, '--server needs --crop <id>')
    const stored = units(config.directory)
    cropId = Object.entries(stored).find(([, unit]) => unit.active && unit.box && unit.page_id === 'doc-1:p1')?.[0]
  }
  assert(cropId, 'no crop id available to inspect')

  for (const mode of [{ name: 'signed-in', anonymous: false }, { name: 'anonymous', anonymous: true }]) {
    browser = await Browser.launch({ width: 1440, height: 820 })
    if (!mode.anonymous) await browser.writeAs('layout-check', { anonymous: false })
    await browser.goto(`${service.base}/en/crop/${encodeURIComponent(cropId)}`, {
      waitFor: `document.querySelector('dialog[open] .crop-viewport')?.dataset.ready === 'true' && document.querySelector('dialog[open] .neighbor-tile.current') !== null`,
      timeout: 45000,
    })
    for (const vp of viewports) {
      await browser.setViewport(vp.width, vp.height)
      await browser.evaluate(`document.querySelector('dialog.character-dialog[open]')?.scrollTo(0, 0)`)
      await Bun.sleep(150)
      const m = await browser.evaluate(measure)
      assert(m.viewportHeight >= 260 && m.viewportHeight <= 560, `${mode.name} ${vp.width}x${vp.height}: unexpected viewport height ${JSON.stringify(m)}`)
      assert(m.stripClearance >= 8, `${mode.name} ${vp.width}x${vp.height}: neighbor strip overlaps savebar ${JSON.stringify(m)}`)
      assert(m.tileClearance >= 8, `${mode.name} ${vp.width}x${vp.height}: active neighbor tile overlaps savebar ${JSON.stringify(m)}`)
      assert(m.overflowX <= 0, `${mode.name} ${vp.width}x${vp.height}: horizontal overflow ${JSON.stringify(m)}`)
      console.log(`ok   ${mode.name} ${vp.width}x${vp.height}: viewport=${m.viewportHeight}px stripClearance=+${m.stripClearance}px savebar=${m.savebarHeight}px`)
    }
    await browser.close()
    browser = null
  }
} finally {
  await browser?.close()
  await service.stop({ keep: config.keep })
}
console.log('inspector layout check passed')
