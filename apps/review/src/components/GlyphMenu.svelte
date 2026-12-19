<script>
  // What a crop glyph's right-click menu offers: open its page, copy its glyph, IDS or id, open it in
  // the IDS Workshop, and the image's own browser actions the custom menu replaces. It lives inside
  // the open dialog when the glyph is in one, so a modal does not leave the menu inert.
  import { onMount, tick } from 'svelte'
  import { t, localize } from '../lib/i18n.svelte.js'
  import { ids as readIds } from '../lib/layers.js'
  import { workshopUrl } from '../lib/glyphMenuData.js'
  let { cropId = '', char = '', ids = '', image = '', x = 0, y = 0, onclose = () => {} } = $props()
  let root = $state(null)
  let idsText = $state(ids)
  let place = $state({ x: 8, y: 8 })
  let opened = $state(false)
  export const element = () => root

  const imageUrl = $derived(image || '')
  const workshop = $derived(workshopUrl(idsText || char))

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
  async function copy(value) {
    if (!value) return
    try { await navigator.clipboard.writeText(value) } catch { return }
    close(true)
  }

  onMount(() => {
    let alive = true
    const W = 240, H = 320
    place = { x: Math.max(8, Math.min(x, innerWidth - W - 8)), y: Math.max(8, Math.min(y, innerHeight - H - 8)) }
    tick().then(() => {
      if (!alive) return
      if (root && typeof root.showPopover === 'function' && !root.matches(':popover-open')) root.showPopover()
      const r = root?.getBoundingClientRect()
      if (r?.width) place = {
        x: Math.max(8, Math.min(x, innerWidth - r.width - 8)),
        y: Math.max(8, Math.min(y, innerHeight - r.height - 8)),
      }
      opened = true
      root?.focus({ preventScroll: true })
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
    const items = [...(root?.querySelectorAll('[role="menuitem"]:not([disabled])') ?? [])]
    const at = items.indexOf(document.activeElement)
    const dir = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }[event.key]
    if (event.key === 'Escape') { event.preventDefault(); event.stopPropagation(); close(true) }
    else if (event.key === 'Tab') { close(true) }
    else if (dir) {
      event.preventDefault()
      const next = at < 0 ? (dir > 0 ? 0 : items.length - 1) : (at + dir + items.length) % items.length
      items[next]?.focus()
    }
    else if (event.key === 'Home' || event.key === 'End') { event.preventDefault(); items[event.key === 'Home' ? 0 : items.length - 1]?.focus() }
  }
</script>

<div class="glyph-menu" popover="auto" role="menu" tabindex="-1" aria-label={t('app.menu')} bind:this={root}
  style:left={place.x ? `${place.x}px` : undefined} style:top={opened ? `${place.y}px` : undefined}
  ontoggle={event => { if (event.newState === 'closed' && opened) close(false) }} onkeydown={menuKey}>
  {#if cropId}
    <a class="glyph-menu-item" role="menuitem" href={localize('/crop/' + encodeURIComponent(cropId))} target="_blank" rel="noopener" onclick={() => close(true)}>
      {t('glyphMenu.openCrop')}
    </a>
  {/if}
  <button type="button" role="menuitem" class="glyph-menu-item" disabled={!char} onclick={() => copy(char)}>{t('glyphMenu.copyGlyph')}</button>
  <button type="button" role="menuitem" class="glyph-menu-item" disabled={!idsText} onclick={() => copy(idsText)}>{t('glyphMenu.copyIds')}</button>
  {#if workshop}
    <a class="glyph-menu-item" role="menuitem" href={workshop} target="_blank" rel="noopener" onclick={() => close(true)}>
      {t('glyphMenu.workshop')}
    </a>
  {/if}
  {#if cropId}
    <hr class="glyph-menu-sep" />
    <button type="button" role="menuitem" class="glyph-menu-item" onclick={() => copy(cropId)}>{t('copyId.copy')}</button>
  {/if}
  {#if imageUrl}
    <hr class="glyph-menu-sep" />
    <a class="glyph-menu-item" role="menuitem" href={imageUrl} target="_blank" rel="noopener" onclick={() => close(true)}>
      {t('glyphMenu.openImage')}
    </a>
    <button type="button" role="menuitem" class="glyph-menu-item" onclick={() => copy(imageUrl)}>{t('glyphMenu.copyImage')}</button>
  {/if}
</div>

<style>
  .glyph-menu{position:fixed;inset:auto;margin:0;padding:6px;width:max-content;min-width:190px;max-width:min(280px,calc(100vw - 16px));
    border:1px solid var(--line);border-radius:10px;background:var(--surface);color:var(--ink);box-shadow:0 10px 30px var(--shadow-menu);
    font-size:13px}
  .glyph-menu:focus{outline:none}
  .glyph-menu:popover-open{display:flex;flex-direction:column;gap:2px}
  .glyph-menu-item{display:flex;align-items:center;gap:8px;width:100%;padding:7px 9px;border:0;border-radius:7px;background:none;
    color:inherit;font:inherit;text-align:left;text-decoration:none;cursor:pointer}
  .glyph-menu-item:not(:disabled):hover,.glyph-menu-item:not(:disabled):focus-visible{background:var(--surface-selected);outline:none}
  .glyph-menu-item:disabled{opacity:.42;cursor:default}
  .glyph-menu-sep{border:0;height:1px;margin:4px 2px;background:var(--line)}
</style>
