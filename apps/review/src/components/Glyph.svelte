<script>
  // A crop image. Its box shows the crop's paper colour in the crop's shape from the first paint
  // (`cropPaint`), and the image fades in over it once its pixels arrive. Layout classes go on the box
  // (`class`), which takes the place and size an image would, with any style of its own (`frame`); the
  // image fills it, contained.
  import { untrack } from 'svelte'
  import { t } from '../lib/i18n.svelte.js'
  import { cropPaint, pendingCropWindow } from '../lib/cropPaint.js'
  import { RETRY_DELAY_MS, nextErrorAction, settledOutcome } from '../lib/glyphLoad.js'
  import { pageLink } from '../lib/licence.js'
  import { glyphMenuChar, glyphMenuIds, glyphMenuPageImage, glyphMenuWork } from '../lib/glyphMenuData.js'
  import '../lib/glyphMenu.js'
  let { item, src = item.image, cropBox = null, useWindow = true, alt = t('character.glyph.alt', { label: item.label }), class: kind = 'glyph-image', frame = '', eager = false,
    onload = () => {}, onerror = () => {}, ...rest } = $props()
  // What came of each image is kept by its address, so a record given a new image (a crop cut again)
  // starts over: painted in its own shape, faded in once it is here.
  let came = $state({ src: null, shape: null }), lostWin = $state(null), lostSrc = $state(null)
  let attempt = $state(0)
  let retryTimer = null
  const rawWin = $derived(useWindow && src === item.image ? pendingCropWindow(item, cropBox) : null)
  const win = $derived(rawWin && lostWin !== rawWin.src ? rawWin : null)
  const activeSrc = $derived(win ? win.src : src)
  const imgKey = $derived(`${activeSrc ?? ''}#${attempt}`)
  const loaded = $derived(came.src === activeSrc), failed = $derived(!win && lostSrc === activeSrc)
  // Reset transient error/retry state whenever the active image URL changes, and cancel pending timers on unmount.
  $effect(() => {
    void activeSrc
    if (retryTimer !== null) { clearTimeout(retryTimer); retryTimer = null }
    untrack(() => {
      if (lostSrc !== null && lostSrc !== activeSrc) lostSrc = null
      attempt = 0
    })
    return () => {
      if (retryTimer !== null) { clearTimeout(retryTimer); retryTimer = null }
    }
  })
  // Its own size once it is here, so the tone's shape is exact even for a record that does not name it.
  const shape = $derived(win ? [win.cut.w, win.cut.h] : loaded ? came.shape : null)
  const menuChar = $derived(item?.id ? glyphMenuChar(item) : '')
  const menuIds = $derived(item?.id ? glyphMenuIds(item) : '')
  const menuPageHref = $derived(item?.id ? (pageLink(item)?.href ?? '') : '')
  const menuPageImage = $derived(item?.id ? glyphMenuPageImage(item) : '')
  const menuWork = $derived(item?.id ? glyphMenuWork(item) : '')
  const arrived = image => {
    const srcAttr = image.getAttribute('src')
    if (retryTimer !== null) { clearTimeout(retryTimer); retryTimer = null }
    if (lostSrc === srcAttr) lostSrc = null
    if (came.src === srcAttr) return
    came = { src: srcAttr, shape: image.naturalWidth && image.naturalHeight ? [image.naturalWidth, image.naturalHeight] : null }
    onload(item.id)
  }
  const broke = image => {
    const srcAttr = image.getAttribute('src')
    const action = nextErrorAction({ srcAttr, rawWinSrc: rawWin?.src ?? null, attempt })
    if (action.kind === 'fallback-window') { lostWin = srcAttr; return }
    if (action.kind === 'retry') {
      if (retryTimer === null) {
        retryTimer = setTimeout(() => {
          retryTimer = null
          if (activeSrc === srcAttr) attempt = 1
        }, RETRY_DELAY_MS)
      }
      return
    }
    lostSrc = srcAttr
    onerror(item.id)
  }
  // A server-rendered image may have loaded, or failed, before the page hydrated.
  const settled = image => untrack(() => {
    const outcome = settledOutcome(image)
    if (outcome === 'arrived') arrived(image)
    else if (outcome === 'broken') broke(image)
  })
</script>
{#if failed}<span class="missing-glyph {kind}" aria-label={t('character.image.unavailable')}>—</span>
{:else}<span class="crop-paint {kind}" class:crop-recut={Boolean(win)} class:loaded style={[cropPaint(item, shape), frame].filter(Boolean).join(';')} data-crop-id={item?.id ?? undefined} data-glyph={menuChar || undefined} data-glyph-ids={menuIds || undefined} data-glyph-image={src || undefined} data-page-id={item?.page_id ?? undefined} data-page-href={menuPageHref || undefined} data-page-image={menuPageImage || undefined} data-work={menuWork || undefined}>{#if win}<span class="crop-recut-stage"><span class="crop-recut-frame" style={`--cw:${win.cut.w};--ch:${win.cut.h}`}>{#key imgKey}<img src={activeSrc} {alt} loading={eager ? 'eager' : 'lazy'} fetchpriority={eager ? 'high' : 'auto'}
  decoding="async" style={win.imgStyle} {...rest} onload={event => arrived(event.currentTarget)} onerror={event => broke(event.currentTarget)} {@attach settled} />{/key}</span></span>{:else}{#key imgKey}<img src={activeSrc} {alt} loading={eager ? 'eager' : 'lazy'} fetchpriority={eager ? 'high' : 'auto'}
  decoding="async" {...rest} onload={event => arrived(event.currentTarget)} onerror={event => broke(event.currentTarget)} {@attach settled} />{/key}{/if}</span>{/if}
