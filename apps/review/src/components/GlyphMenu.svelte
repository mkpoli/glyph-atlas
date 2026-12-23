<script>
  // What a crop glyph's right-click menu offers: open its crop or whole page, copy its glyph, IDS
  // or id, open it in the IDS Workshop, copy or save its image, and copy its whole-page image.
  // Built on `@glyph-atlas/design-system` `.ga-menu--context` and native `popover="auto"`, mounted
  // inside the active `<dialog>` when opened from one so modals never make the menu inert.
  import { onMount, tick } from 'svelte'
  import '@glyph-atlas/design-system/components.css'
  import { t, localize } from '../lib/i18n.svelte.js'
  import { collectionAddress } from '../lib/addresses.js'
  import { request } from '../lib/client.js'
  import { ids as readIds } from '../lib/layers.js'
  import { pageRecord } from '../lib/pages.js'
  import { glyphImageFilename, glyphMenuPageImage, workshopUrl } from '../lib/glyphMenuData.js'
  import { canCopyImage, copyImageToClipboard, downloadImage } from '../lib/glyphMenuClipboard.js'

  let {
    cropId = '', char = '', ids = '', image = '',
    pageId = '', pageHref = '', pageImage = '', work = '',
    x = 0, y = 0, fromKeyboard = false,
    onnotice = () => {}, onclose = () => {},
  } = $props()

  let anchor = $state(null)
  let root = $state(null)
  let idsText = $state(ids)
  let opened = $state(false)
  let fallbackPlace = $state(null)
  export const element = () => root

  const imageUrl = $derived(image || '')
  const pageImageUrl = $derived(pageImage || '')
  const resolvedPageHref = $derived(
    pageHref || (pageId && cropId
      ? localize('/pages/' + encodeURIComponent(pageId) + '?crop=' + encodeURIComponent(cropId))
      : ''),
  )
  const browseWorkHref = $derived(work ? localize(collectionAddress({ work, order: 'page' })) : '')
  const hasPageImage = $derived(Boolean(pageImageUrl || pageId))
  const workshop = $derived(workshopUrl(idsText || char))
  const hasNav = $derived(Boolean(cropId || resolvedPageHref || workshop || browseWorkHref))
  const imageClipboard = canCopyImage()

  $effect(() => {
    const target = char
    if (idsText || !target) return
    let current = true
    readIds(target).then(found => {
      if (!current) return
      idsText = found?.structure?.label || found?.sequences?.[0] || ''
    }, () => {}).finally(() => { current = false })
    return () => { current = false }
  })

  function close(refocus = false) { onclose(refocus) }

  async function copyText(value) {
    if (!value) return
    try { await navigator.clipboard.writeText(value) } catch { return }
    onnotice(t('copyId.copied'))
    close(true)
  }

  async function resolvePageImageUrl() {
    if (pageImageUrl) return pageImageUrl
    if (pageId) {
      try {
        const page = await pageRecord(pageId)
        if (page?.image_url) return new URL(page.image_url, location.href).href
      } catch {}
    }
    if (cropId) {
      try {
        const detail = await request('/atlas/characters/' + encodeURIComponent(cropId))
        const raw = glyphMenuPageImage(detail)
        if (raw) return new URL(raw, location.href).href
      } catch {}
    }
    throw new Error('No whole page image available')
  }

  function copyImage(resolveUrl) {
    // Call clipboard.write synchronously inside the click handler to keep user activation alive.
    const pending = copyImageToClipboard(resolveUrl)
    close(true)
    pending.then(
      () => onnotice(t('copyId.copied')),
      () => onnotice(t('glyphMenu.copyFailed')),
    )
  }

  function saveCropImage() {
    if (!imageUrl) return
    const filename = glyphImageFilename(cropId, imageUrl)
    close(true)
    downloadImage(imageUrl, filename)
  }

  function focusOnHover(event) {
    const item = event.currentTarget
    if (item.disabled || item.getAttribute('aria-disabled') === 'true') return
    if (document.activeElement !== item) item.focus({ preventScroll: true })
  }

  onMount(() => {
    let alive = true
    const supportsAnchor = typeof CSS !== 'undefined'
      && CSS.supports?.('position-area: block-end')
      && typeof ToggleEvent !== 'undefined'
      && 'source' in ToggleEvent.prototype
    if (!supportsAnchor) {
      const W = 250, H = 380
      fallbackPlace = {
        x: Math.max(8, Math.min(x, innerWidth - W - 8)),
        y: Math.max(8, Math.min(y, innerHeight - H - 8)),
      }
    }
    tick().then(() => {
      if (!alive || !root) return
      if (typeof root.showPopover === 'function' && !root.matches(':popover-open')) {
        try {
          if (supportsAnchor && anchor) root.showPopover({ source: anchor })
          else root.showPopover()
        } catch {
          root.showPopover()
        }
      }
      const r = root.getBoundingClientRect()
      const overflows = r?.width && (r.left < 8 || r.right > innerWidth - 8 || r.top < 8 || r.bottom > innerHeight - 8)
      if ((!supportsAnchor || overflows) && r?.width) {
        fallbackPlace = {
          x: Math.max(8, Math.min(x, innerWidth - r.width - 8)),
          y: Math.max(8, Math.min(y, innerHeight - r.height - 8)),
        }
      }
      opened = true
      if (fromKeyboard) {
        const first = root.querySelector('[role="menuitem"]:not(:disabled)')
        ;(first ?? root).focus({ preventScroll: true })
      } else {
        root.focus({ preventScroll: true })
      }
    })
    const shut = () => close(false)
    window.addEventListener('scroll', shut, true)
    window.addEventListener('resize', shut)
    return () => {
      alive = false
      window.removeEventListener('scroll', shut, true)
      window.removeEventListener('resize', shut)
    }
  })

  function menuKey(event) {
    const items = [...(root?.querySelectorAll('[role="menuitem"]:not(:disabled)') ?? [])]
    const at = items.indexOf(document.activeElement)
    const dir = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key]
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true) }
    else if (event.key === 'Tab') { close(true) }
    else if (dir) {
      event.preventDefault()
      const next = at < 0 ? (dir > 0 ? 0 : items.length - 1) : (at + dir + items.length) % items.length
      items[next]?.focus()
    }
    else if (event.key === 'Home' || event.key === 'End') {
      event.preventDefault()
      items[event.key === 'Home' ? 0 : items.length - 1]?.focus()
    }
  }
</script>

<span class="ga-menu__anchor" bind:this={anchor} style:left={`${x}px`} style:top={`${y}px`} aria-hidden="true"></span>
<div class="ga-menu ga-menu--context" popover="auto" role="menu" tabindex="-1" aria-label={t('app.menu')} bind:this={root}
  style:position-area={fallbackPlace ? 'none' : undefined}
  style:left={fallbackPlace ? `${fallbackPlace.x}px` : undefined}
  style:top={fallbackPlace ? `${fallbackPlace.y}px` : undefined}
  ontoggle={event => { if (event.newState === 'closed' && opened) close(false) }} onkeydown={menuKey}>
  {#if cropId}
    <a class="ga-menu__item" role="menuitem" href={localize('/crop/' + encodeURIComponent(cropId))} target="_blank" rel="noopener"
      onpointermove={focusOnHover} onclick={() => close(true)}>
      <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M6.5 3.5H3.5v9h9v-3M9 3.5h3.5V7M12.5 3.5 7 9"/></svg></span>
      <span class="ga-menu__text">{t('glyphMenu.openCrop')}</span>
      <span class="ga-menu__hint" aria-hidden="true">↗</span>
    </a>
  {/if}
  {#if resolvedPageHref}
    <a class="ga-menu__item" role="menuitem" href={resolvedPageHref} target="_blank" rel="noopener"
      onpointermove={focusOnHover} onclick={() => close(true)}>
      <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M4 2.5h5.5L12.5 5.5v8h-8.5zM9.5 2.5v3h3"/></svg></span>
      <span class="ga-menu__text">{t('glyphMenu.openPage')}</span>
      <span class="ga-menu__hint" aria-hidden="true">↗</span>
    </a>
  {/if}
  {#if workshop}
    <a class="ga-menu__item" role="menuitem" href={workshop} target="_blank" rel="noopener"
      onpointermove={focusOnHover} onclick={() => close(true)}>
      <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><rect x="2.5" y="2.5" width="4.5" height="11" rx=".8"/><rect x="9" y="2.5" width="4.5" height="4.5" rx=".8"/><rect x="9" y="9" width="4.5" height="4.5" rx=".8"/></svg></span>
      <span class="ga-menu__text">{t('glyphMenu.workshop')}</span>
      <span class="ga-menu__hint" aria-hidden="true">↗</span>
    </a>
  {/if}
  {#if browseWorkHref}
    <a class="ga-menu__item" role="menuitem" href={browseWorkHref} target="_blank" rel="noopener"
      onpointermove={focusOnHover} onclick={() => close(true)}>
      <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><rect x="2.5" y="2.5" width="4.5" height="4.5" rx=".8"/><rect x="9" y="2.5" width="4.5" height="4.5" rx=".8"/><rect x="2.5" y="9" width="4.5" height="4.5" rx=".8"/><rect x="9" y="9" width="4.5" height="4.5" rx=".8"/></svg></span>
      <span class="ga-menu__text">{t('glyphMenu.browseBook')}</span>
      <span class="ga-menu__hint" aria-hidden="true">↗</span>
    </a>
  {/if}

  {#if hasNav}
    <hr class="ga-menu__sep" aria-hidden="true" />
  {/if}

  <button type="button" role="menuitem" class="ga-menu__item" disabled={!char}
    onpointermove={focusOnHover} onclick={() => copyText(char)}>
    <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><rect x="5.5" y="5.5" width="7" height="7" rx="1.2"/><path d="M10.5 5.5V4a1 1 0 0 0-1-1H4a1 1 0 0 0-1 1v5.5a1 1 0 0 0 1 1h1.5"/></svg></span>
    <span class="ga-menu__text">{t('glyphMenu.copyGlyph')}</span>
    {#if char}<span class="ga-menu__hint" aria-hidden="true">{char}</span>{/if}
  </button>
  <button type="button" role="menuitem" class="ga-menu__item" disabled={!idsText}
    onpointermove={focusOnHover} onclick={() => copyText(idsText)}>
    <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M3 4.5h10M3 8h10M3 11.5h6"/></svg></span>
    <span class="ga-menu__text">{t('glyphMenu.copyIds')}</span>
    {#if idsText}<span class="ga-menu__hint" aria-hidden="true">{idsText}</span>{/if}
  </button>
  {#if cropId}
    <button type="button" role="menuitem" class="ga-menu__item"
      onpointermove={focusOnHover} onclick={() => copyText(cropId)}>
      <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M5.5 3v10M10.5 3v10M3 6h10M3 10h10"/></svg></span>
      <span class="ga-menu__text">{t('copyId.copy')}</span>
      <span class="ga-menu__hint" aria-hidden="true">{cropId}</span>
    </button>
  {/if}

  {#if imageUrl || hasPageImage}
    <hr class="ga-menu__sep" aria-hidden="true" />
    {#if imageUrl}
      <button type="button" role="menuitem" class="ga-menu__item" disabled={!imageClipboard}
        onpointermove={focusOnHover} onclick={() => copyImage(imageUrl)}>
        <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><rect x="2.5" y="3" width="11" height="10" rx="1.5"/><circle cx="6" cy="6.5" r="1"/><path d="m3.5 11.5 3-3 2.2 2.2 1.8-1.8 2 2.6"/></svg></span>
        <span class="ga-menu__text">{t('glyphMenu.copyImage')}</span>
      </button>
    {/if}
    {#if hasPageImage}
      <button type="button" role="menuitem" class="ga-menu__item" disabled={!imageClipboard}
        onpointermove={focusOnHover} onclick={() => copyImage(resolvePageImageUrl)}>
        <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M4 2.5h5.5L12.5 5.5v8h-8.5zM9.5 2.5v3h3"/><rect x="6" y="8" width="4" height="3.5" rx=".5"/></svg></span>
        <span class="ga-menu__text">{t('glyphMenu.copyPageImage')}</span>
      </button>
    {/if}
    {#if imageUrl}
      <button type="button" role="menuitem" class="ga-menu__item"
        onpointermove={focusOnHover} onclick={() => copyText(imageUrl)}>
        <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M6.8 9.2 9.2 6.8M5.2 10.8l-1 1a2.2 2.2 0 1 1-3.1-3.1l1.5-1.5a2.2 2.2 0 0 1 3.1 0M10.8 5.2l1-1a2.2 2.2 0 1 1 3.1 3.1l-1.5 1.5a2.2 2.2 0 0 1-3.1 0"/></svg></span>
        <span class="ga-menu__text">{t('glyphMenu.copyImageAddress')}</span>
      </button>
      <a class="ga-menu__item" role="menuitem" href={imageUrl} target="_blank" rel="noopener"
        onpointermove={focusOnHover} onclick={() => close(true)}>
        <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M6.5 3.5H3.5v9h9v-3M9 3.5h3.5V7M12.5 3.5 7 9"/></svg></span>
        <span class="ga-menu__text">{t('glyphMenu.openImage')}</span>
        <span class="ga-menu__hint" aria-hidden="true">↗</span>
      </a>
      <button type="button" role="menuitem" class="ga-menu__item"
        onpointermove={focusOnHover} onclick={saveCropImage}>
        <span class="ga-menu__icon" aria-hidden="true"><svg viewBox="0 0 16 16"><path d="M8 2.5v7.5m0 0-2.8-2.8M8 10l2.8-2.8M3 12.5h10"/></svg></span>
        <span class="ga-menu__text">{t('glyphMenu.saveImage')}</span>
      </button>
    {/if}
  {/if}
</div>
