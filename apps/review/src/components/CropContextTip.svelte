<script>
  import { onMount } from 'svelte'
  import { t } from '../lib/i18n.svelte.js'
  import { contextPreviewPlace } from '../lib/cropContextPreview.js'
  import { cropContextAnchor, cropContextTip, dismissCropContext } from '../lib/cropContextHover.svelte.js'

  const TIP_W = 280, TIP_H = 220
  let popup = $state(null), placed = $state(false)
  const preview = $derived(cropContextTip.preview)
  const size = $derived.by(() => {
    if (!preview) return null
    const ratio = preview.context.w / preview.context.h
    return ratio * TIP_H <= TIP_W ? { width: ratio * TIP_H, height: TIP_H } : { width: TIP_W, height: TIP_W / ratio }
  })
  const spot = $derived.by(() => {
    if (!preview) return null
    const { context, crop } = preview
    return {
      left: `${(crop.x - context.x) / context.w * 100}%`,
      top: `${(crop.y - context.y) / context.h * 100}%`,
      width: `${crop.w / context.w * 100}%`,
      height: `${crop.h / context.h * 100}%`,
    }
  })
  const shade = $derived.by(() => {
    if (!preview) return ''
    const { context: c, crop: b } = preview, x = b.x - c.x, y = b.y - c.y
    return `M0 0H${c.w}V${c.h}H0Z M${x} ${y}h${b.w}v${b.h}h${-b.w}Z`
  })

  $effect(() => {
    const current = cropContextTip.id, el = popup
    if (!el) return
    if (current === null) {
      placed = false
      if (el.matches(':popover-open')) el.hidePopover()
      return
    }
    if (typeof el.showPopover !== 'function') return
    if (!el.matches(':popover-open')) el.showPopover()
    const box = el.getBoundingClientRect()
    const position = contextPreviewPlace(cropContextAnchor().getBoundingClientRect(), box, { width: innerWidth, height: innerHeight })
    el.style.left = `${Math.round(position.left)}px`
    el.style.top = `${Math.round(position.top)}px`
    placed = true
    return () => {
      placed = false
      if (el.matches(':popover-open')) el.hidePopover()
    }
  })

  onMount(() => {
    const escape = event => {
      if (event.key !== 'Escape' || cropContextTip.id === null) return
      event.preventDefault()
      event.stopImmediatePropagation()
      dismissCropContext()
    }
    window.addEventListener('keydown', escape, true)
    return () => window.removeEventListener('keydown', escape, true)
  })
</script>

<svelte:window onscrollcapture={() => dismissCropContext()} onresize={() => dismissCropContext()} onpointerdown={() => dismissCropContext()} />

<div class="crop-context-tip" class:placed popover="hint" role="tooltip" aria-label={t('forms.context.label')} bind:this={popup}
     onpointerenter={() => dismissCropContext()}>
  {#if preview && size && spot}
    <figure class="context-figure" style:width={`${size.width}px`} style:height={`${size.height}px`}>
      <img src={preview.src} alt="" draggable="false" onerror={() => dismissCropContext()} />
      <svg viewBox={`0 0 ${preview.context.w} ${preview.context.h}`} preserveAspectRatio="none" aria-hidden="true">
        <path d={shade} fill-rule="evenodd" />
      </svg>
      <span class="crop-spot" style:left={spot.left} style:top={spot.top} style:width={spot.width} style:height={spot.height} aria-hidden="true"></span>
    </figure>
  {/if}
</div>

<style>
  .crop-context-tip{position:fixed;inset:auto;margin:0;padding:6px;border:1px solid var(--line);border-radius:12px;background:var(--surface);box-shadow:0 12px 32px var(--shadow-menu);opacity:0;pointer-events:auto;max-width:calc(100vw - 16px)}
  .crop-context-tip.placed{opacity:1}
  .crop-context-tip:popover-open{display:block;overflow:visible}
  .context-figure{position:relative;display:block;margin:0;border-radius:8px;overflow:hidden;line-height:0;background:light-dark(#ebe8e3,#ebe8e3)}
  .context-figure img{display:block;width:100%;height:100%;max-width:none;object-fit:fill;user-select:none;pointer-events:none}
  .context-figure svg{position:absolute;inset:0;width:100%;height:100%;pointer-events:none;fill:light-dark(rgb(24 20 17 / 42%), rgb(24 20 17 / 42%))}
  .crop-spot{position:absolute;pointer-events:none;box-shadow:0 0 12px 3px light-dark(rgb(24 20 17 / 24%), rgb(24 20 17 / 24%))}
</style>
