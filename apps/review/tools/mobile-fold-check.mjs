#!/usr/bin/env bun
/**
 * On phones (<= 700px), Explore folds secondary filters (order, script tabs, script styles, unknown
 * states) and display options behind compact disclosure toggles, and keeps frequent sequences on a
 * single horizontally scrollable row so the search box and glyph gallery appear above the fold.
 * On wider screens (> 700px), the toggles stay hidden and every control remains expanded.
 *
 * Against a running preview server (e.g. `devrun bunx vite preview --host 127.0.0.1 --port <port>`):
 *   bun apps/review/tools/mobile-fold-check.mjs --server http://127.0.0.1:<port>
 */
import Browser from './browser.mjs'
import { boot, options } from './harness.mjs'

const config = options()
const service = await boot(config)
let browser
const assert = (ok, message) => { if (!ok) throw new Error(message) }

try {
  browser = await Browser.launch({ width: 390, height: 844 })
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
  await browser.goto(`${service.base}/zh-Hant?seed=2937`, {
    waitFor: `document.querySelectorAll('.glyph-tile').length > 0`,
    timeout: 60000,
  })
  await Bun.sleep(400)

  const initial = await browser.evaluate(`(() => {
    const buttons = [...document.querySelectorAll('.mobile-fold-toggle')]
    const [filtersBtn, viewBtn] = buttons
    const search = document.querySelector('.collection-toolbar .find input')?.getBoundingClientRect()
    const filtersPanel = document.querySelector('.toolbar-filters')?.getBoundingClientRect()
    const filterStrip = document.querySelector('.filter-strip')?.getBoundingClientRect()
    const viewBar = document.querySelector('.toolbar-view')?.getBoundingClientRect()
    const chips = document.querySelector('.run-strip .run-chips')?.getBoundingClientRect()
    const tile = document.querySelector('.glyph-tile')?.getBoundingClientRect()
    return {
      sw: document.documentElement.scrollWidth,
      iw: window.innerWidth,
      toggles: buttons.map(b => ({
        expanded: b.getAttribute('aria-expanded'),
        controls: (b.getAttribute('aria-controls') ?? '').trim().split(' ').filter(Boolean),
        controlsExist: (b.getAttribute('aria-controls') ?? '').trim().split(' ').filter(Boolean).every(id => document.getElementById(id) !== null),
        w: b.getBoundingClientRect().width,
        h: b.getBoundingClientRect().height,
      })),
      searchW: search?.width ?? 0,
      filtersH: filtersPanel?.height ?? 0,
      stripH: filterStrip?.height ?? 0,
      viewH: viewBar?.height ?? 0,
      chipsH: chips?.height ?? 0,
      tileTop: tile?.top ?? Infinity,
    }
  })()`)
  assert(initial.sw <= initial.iw, `phone 390px overflows horizontally: ${JSON.stringify(initial)}`)
  assert(initial.searchW >= 220, `phone search input too narrow: ${initial.searchW}px`)
  assert(initial.toggles.length === 2 && initial.toggles.every(t => t.expanded === 'false' && t.controls.length > 0 && t.controlsExist && t.w > 0 && t.h >= 34),
    `expected two collapsed mobile fold toggles with valid aria-controls: ${JSON.stringify(initial.toggles)}`)
  assert(initial.filtersH === 0 && initial.stripH === 0, `filters should start folded on phone: ${JSON.stringify(initial)}`)
  assert(initial.viewH === 0, `display bar should start folded on phone: ${JSON.stringify(initial)}`)
  assert(initial.chipsH > 0 && initial.chipsH <= 56, `run chips should stay on one row on phone: ${initial.chipsH}px`)
  assert(initial.tileTop < 600, `first glyph tile should appear above the fold on 390x844 phone (got top=${initial.tileTop}px)`)
  console.log(`PASS phone 390x844 folded: first tile at ${Math.round(initial.tileTop)}px, run-chips ${Math.round(initial.chipsH)}px, search ${Math.round(initial.searchW)}px`)

  // Expand Filters and verify controls appear without overflow, then pick a script to check active badge.
  await browser.evaluate(`document.querySelectorAll('.mobile-fold-toggle')[0].click()`)
  await Bun.sleep(200)
  const expandedFilters = await browser.evaluate(`(() => {
    const btn = document.querySelectorAll('.mobile-fold-toggle')[0]
    return {
      expanded: btn.getAttribute('aria-expanded'),
      sw: document.documentElement.scrollWidth,
      iw: window.innerWidth,
      filtersH: document.querySelector('.toolbar-filters')?.getBoundingClientRect().height ?? 0,
      stripH: document.querySelector('.filter-strip')?.getBoundingClientRect().height ?? 0,
    }
  })()`)
  assert(expandedFilters.expanded === 'true' && expandedFilters.filtersH > 40 && expandedFilters.stripH > 20,
    `expanding Filters should show filter controls: ${JSON.stringify(expandedFilters)}`)
  assert(expandedFilters.sw <= expandedFilters.iw, `expanded Filters overflows horizontally: ${JSON.stringify(expandedFilters)}`)

  await browser.evaluate(`document.querySelector('.filter-tabs button[data-group="kana"]')?.click()`)
  await Bun.sleep(200)
  await browser.evaluate(`document.querySelectorAll('.mobile-fold-toggle')[0].click()`)
  await Bun.sleep(200)
  const badge = await browser.evaluate(`document.querySelectorAll('.mobile-fold-toggle')[0].querySelector('.fold-badge')?.textContent?.trim() ?? ''`)
  assert(badge === '1', `active filter badge should read 1 while folded (got ${JSON.stringify(badge)})`)
  console.log('PASS phone Filters toggle expands, stays in viewport, and shows active badge when re-folded')

  // Expand Display and verify .toolbar-view appears without overflow.
  await browser.evaluate(`document.querySelectorAll('.mobile-fold-toggle')[1].click()`)
  await Bun.sleep(200)
  const expandedView = await browser.evaluate(`(() => {
    const btn = document.querySelectorAll('.mobile-fold-toggle')[1]
    return {
      expanded: btn.getAttribute('aria-expanded'),
      sw: document.documentElement.scrollWidth,
      iw: window.innerWidth,
      viewH: document.querySelector('.toolbar-view')?.getBoundingClientRect().height ?? 0,
      gap: (document.querySelector('.toolbar-view')?.getBoundingClientRect().top ?? Infinity) - btn.getBoundingClientRect().bottom,
      tiles: (document.querySelector('.glyph-tile')?.getBoundingClientRect().top ?? Infinity) - (document.querySelector('.toolbar-view')?.getBoundingClientRect().bottom ?? 0),
    }
  })()`)
  assert(expandedView.gap >= 0 && expandedView.gap <= 12 && expandedView.tiles >= 0 && expandedView.tiles <= 24, `Display should open between its button and the tiles: ${JSON.stringify(expandedView)}`)
  assert(expandedView.expanded === 'true' && expandedView.viewH > 40 && expandedView.sw <= expandedView.iw,
    `expanding Display should show toolbar-view without overflow: ${JSON.stringify(expandedView)}`)
  console.log('PASS phone Display toggle expands toolbar-view without overflow')

  // Check 320px narrow phone has no horizontal overflow both collapsed and with panels expanded.
  await browser.send('Emulation.setDeviceMetricsOverride', { width: 320, height: 568, deviceScaleFactor: 1, mobile: true })
  await Bun.sleep(200)
  const narrowDisplayOpen = await browser.evaluate(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })`)
  assert(narrowDisplayOpen.sw <= narrowDisplayOpen.iw, `320px phone overflows with Display expanded: ${JSON.stringify(narrowDisplayOpen)}`)
  await browser.evaluate(`document.querySelectorAll('.mobile-fold-toggle')[0].click()`)
  await Bun.sleep(200)
  const narrowBothOpen = await browser.evaluate(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })`)
  assert(narrowBothOpen.sw <= narrowBothOpen.iw, `320px phone overflows with Filters and Display expanded: ${JSON.stringify(narrowBothOpen)}`)
  await browser.evaluate(`document.querySelectorAll('.mobile-fold-toggle')[0].click(); document.querySelectorAll('.mobile-fold-toggle')[1].click()`)
  await Bun.sleep(200)
  const narrow = await browser.evaluate(`({ sw: document.documentElement.scrollWidth, iw: window.innerWidth })`)
  assert(narrow.sw <= narrow.iw, `320px phone overflows horizontally: ${JSON.stringify(narrow)}`)
  console.log('PASS 320px narrow phone fits without horizontal overflow (collapsed and expanded)')

  // Wider screens (701px breakpoint boundary, 844px landscape, and 1440px desktop) hide fold toggles and keep all controls visible.
  for (const [width, height] of [[701, 800], [844, 390], [1440, 900]]) {
    await browser.send('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 1, mobile: false })
    await Bun.sleep(200)
    const wide = await browser.evaluate(`(() => ({
      sw: document.documentElement.scrollWidth,
      iw: window.innerWidth,
      toggleW: document.querySelector('.mobile-fold-toggle')?.getBoundingClientRect().width ?? 0,
      tabsH: document.querySelector('.filter-tabs')?.getBoundingClientRect().height ?? 0,
      stripH: document.querySelector('.filter-strip')?.getBoundingClientRect().height ?? 0,
      viewH: document.querySelector('.toolbar-view')?.getBoundingClientRect().height ?? 0,
    }))()`)
    assert(wide.toggleW === 0 && wide.tabsH > 0 && wide.stripH > 0 && wide.viewH > 0,
      `wide viewport ${width}x${height} should hide mobile toggles and show full toolbar: ${JSON.stringify(wide)}`)
    if (width >= 844) assert(wide.sw <= wide.iw, `wide viewport ${width}x${height} overflows horizontally: ${JSON.stringify(wide)}`)
    console.log(`PASS ${width}x${height}: mobile toggles hidden, full toolbar visible`)
  }
} finally {
  if (browser) await browser.close()
  await service.stop()
}
